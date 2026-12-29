"""Clip Archive | Local video library for Apex Legends and Rainbow Six Siege."""

from __future__ import annotations

import argparse
from collections import deque
from copy import copy
import errno
import http.client
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from archive import Archive
from library_snapshot import LibrarySnapshot
from auto_workspace import Workspace
from removal import Removal
from backup import MAX_BYTES
from management import Management
from autoclip import AnalysisQueue, selected_kills, suggestions
from media import Media
from montage import plan_montage, produce
from music import AUDIO, Soundtracks
import soundfx
from automation import Automation
from preferences import Preferences
from cut_profiles import CutProfiles, padding, corrected_padding_profile
from diagnostics import save_diagnostics
from updater import version_key
import timeline
import studio_plus
from studio_jobs import RenderQueue
import battle_score
import credits
import audition
from discovery import Discovery
from recorders import Watcher


STATIC = Path(__file__).resolve().parent / "web"
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "ClipArchive"
VERSION = "2.4.0"
PORT = 17877


def reveal(path: Path):
    if not path.exists():
        raise FileNotFoundError
    if os.name != "nt":
        raise ValueError("仅 Windows 支持在资源管理器中定位。")
    if path.is_dir():
        os.startfile(str(path))
    else:
        subprocess.Popen(["explorer.exe", "/select,", str(path)])


def choose_folder(music=False):
    flag = "--choose-music" if music else "--choose"
    message = "无法启动音乐选择器。" if music else "无法启动选择器，请直接粘贴文件夹路径。"
    # The embedded Windows runtime uses the launcher's native folder dialog.
    picker = os.environ.get("CLIP_ARCHIVE_PICKER")
    if os.name == "nt" and picker:
        try:
            result = subprocess.run([picker, flag], stdout=subprocess.PIPE,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=300)
            if result.returncode == 0:
                return result.stdout.decode("utf-8").rstrip("\r\n")
        except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as exc:
            raise ValueError(message) from exc
        raise ValueError(message)

    # A separate interpreter keeps Tk's event loop on its main thread.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        result = Path(tmp) / "folder.txt"
        subprocess.run([sys.executable, str(Path(__file__).resolve()), flag, str(result)],
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=300)
        if not result.exists():
            raise ValueError(message)
        return result.read_text(encoding="utf-8")


def byte_range(value, size):
    """Support one byte range, including open-ended and suffix requests."""
    pair = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value.strip(), re.I)
    if not pair or not any(pair.groups()):
        raise ValueError
    start, end = pair.groups()
    if not start:
        start, end = max(0, size - int(end)), size - 1
    else:
        start, end = int(start), min(size - 1, int(end)) if end else size - 1
    if not 0 <= start <= end < size:
        raise ValueError
    return start, end


class Server(ThreadingHTTPServer):
    request_queue_size = 64
    allow_reuse_address = False

    def __init__(self, data_dir: Path, port: int = PORT):
        self.archive = Archive(data_dir)
        self.media = Media(data_dir)
        self.backgrounds = studio_plus.Backgrounds(data_dir)
        self.recorders = self.media.recorders
        self.discovery = Discovery(data_dir)
        self.watcher = Watcher(self)
        self.onboarding = self.safe_mode = False
        self.archive.exclusions = lambda: {Path(data_dir).resolve(), self.media.exports} | {
            Path(p["destination"]) for p in self.recorders.status().values() if p["destination"]}
        self.audio_profiles = self.media.audio_profiles
        self.tracks = Soundtracks()
        self.lock = threading.RLock()
        self.job = {}
        self.preview_dir = self.preview_file = None
        self.scanning = False
        self.error = ""
        self.revision = 0
        self.epoch = uuid4().hex
        self._edited = deque(maxlen=128)
        self._snapshot_lock = threading.Lock()
        self._snapshot = LibrarySnapshot()
        self.analysis = AnalysisQueue(self.archive, data_dir, self.refresh)
        self.analysis.on_analysis_saved = self.refresh
        self.preferences = Preferences(data_dir, VERSION)
        self.analysis.gpu_analysis = lambda: self.preferences.gpu_analysis
        self.cut_profiles = CutProfiles(data_dir)
        self.automation = Automation(self.analysis, self.archive, self.media, data_dir, self.refresh,
                                     get_encoder=lambda: self.preferences.encoder, rescan=self.rescan,
                                     get_profile=self.cut_profiles.planner, audio_profiles=self.audio_profiles,
                                     recorders=self.recorders)
        self.media.images_paused = lambda: self.safe_mode or bool(self.automation.game)
        self.archive.scan_paused = lambda: bool(self.automation.game) or self.closing.is_set()
        self.management = Management(self, data_dir)
        self.desktop = False
        self.upgrade_channel = False
        self.closing = threading.Event()
        self.workspace = Workspace(self, data_dir)
        self.renders = RenderQueue(self)
        self.removal = Removal(self.archive, self.workspace.store)
        self.automation.on_export = self.workspace.record_background
        self.last_access = time.monotonic()
        self.last_scan = 0
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.host

    def refresh(self, edited=None):
        with self.lock:
            self.revision += 1
            if edited is not None:
                self._edited.append((self.revision, edited))
            self.last_access = time.monotonic()

    def status(self):
        with self.lock:
            analysis, automation = self.analysis.status(), self.automation.status()
            settings = self.preferences.status()
            settings["cutProfiles"] = self.cut_profiles.status()
            settings["battleWeights"] = self.archive.scoring.status()
            settings["audioProfiles"] = self.audio_profiles.status()
            settings["recorders"] = self.recorders.status()
            return {"app": "Clip Archive", "version": VERSION, "scanning": self.scanning, "error": self.error,
                    "welcome": self.onboarding, "safeMode": self.safe_mode, "watching": self.watcher.count,
                    "newFolders": len(self.watcher.candidates),
                    "autoEdit": self.workspace.status(),
                    "renderQueue": self.renders.status(),
                    "revision": self.revision, "epoch": self.epoch, "job": self.job.copy(),
                    "analysis": analysis, "automation": automation, "settings": settings, "desktop": self.desktop,
                    "upgradeReady": self.desktop and self.upgrade_channel and not self.closing.is_set(),
                    "upgradeBusy": bool(self.renders.pending or self.scanning or self.workspace.active() or self.management.busy or self.management.search.active()
                                        or self.discovery.status()["state"] == "running"
                                        or self.job.get("state") == "running" or analysis["state"] == "running"
                                        or self.media.playback_busy() or self.automation.current or automation["gamePaused"]
                                        or settings["checking"] or settings["download"]["state"] == "running")}

    def start_services(self, safe_mode=False):
        self.safe_mode = safe_mode
        self.onboarding = not safe_mode and self.archive.needs_setup()
        self.archive.defer_discovery = self.onboarding or safe_mode
        if safe_mode:
            return
        if self.automation.pending or self.automation.failed:
            self.automation.reconcile()
        self.automation.start()
        self.watcher.start()
        if self.onboarding:
            if not self.automation.status()["gamePaused"]:
                self.discovery.start()
        elif not self.automation.status()["gamePaused"]:
            self.rescan()
            self.preferences.check()

    def watch_window(self):
        # Only the launcher owns this pipe. No HTTP request can start an
        # installer or commit a shutdown. Both replies are bound to the click.
        try:
            for line in sys.stdin:
                command = line.strip()
                if command == "detach":
                    self.desktop = False
                    return
                answer = self.upgrade_request(command)
                print(answer, flush=True)
                if answer == "CLOSING":
                    return
        finally:
            if self.desktop:
                self.closing.set()

    def upgrade_request(self, command):
        match = re.fullmatch(r"UPGRADE ([0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5})(?: ([a-f0-9]{64}))?", command)
        if not match or not self.desktop or not self.upgrade_channel or self.closing.is_set():
            return "INVALID"
        target, confirmed = match.groups()
        if version_key(target) <= version_key(VERSION):
            return "INVALID"
        if not self.management.gate.acquire(blocking=False):
            return "BUSY"
        try:
            with self.lock, self.automation.lock, self.preferences.lock:
                status = self.status()
                if status["upgradeBusy"] or self.closing.is_set():
                    return "BUSY"
                settings = status["settings"]
                asset = self.preferences.installer
                if (not asset or settings["latest"] != target or settings["download"]["version"] != target
                        or asset.name != f"Clip-Archive-v{target}-windows-x64.exe"
                        or (confirmed and confirmed != asset.digest)):
                    return "INVALID"
                try:
                    self.preferences.downloaded_file()
                except (ValueError, OSError):
                    return "INVALID"
                if not confirmed:
                    return f"PACKAGE {asset.digest} {asset.size}"
                # No new jobs or writes between the final check and pipe EOF.
                self.automation.maintenance = True
                self.closing.set()
                return "CLOSING"
        finally:
            self.management.gate.release()

    def server_close(self):
        self.closing.set()
        self.workspace.close()
        self.watcher.close()
        self.discovery.close()
        self.management.close()
        self.analysis.close()
        self.automation.close()
        self.media.close()
        super().server_close()
        with self.lock:
            if self.preview_dir and self.job.get("state") != "running":
                self.preview_dir.cleanup()

    def library_info(self):
        return dict(revision=self.revision, epoch=self.epoch, roots=self.archive.roots(),
                    rootSources=self.archive.root_sources(), exports=str(self.media.exports))

    def library_snapshot(self, since=None):
        """Use targeted reads only when every intervening revision was a single edit."""
        with self._snapshot_lock:
            info = self.library_info()
            start, stop = self._snapshot.revision, info["revision"]
            with self.lock:
                edits = [key for rev, key in self._edited if start < rev <= stop]
                if len(self._edited) == self._edited.maxlen and start + 1 < self._edited[0][0]:
                    # A local edit may already be visible in the window even
                    # when another window has since restored its former value.
                    since = None
            return self._snapshot.render(self.archive, info, since, set(edits),
                                         only_edits=len(edits) == stop - start)

    def rescan(self, roots=None, sources=None):
        if self.automation.game and not (self.onboarding and roots == []):
            if roots is not None:
                raise ValueError("游戏运行中，扫描已暂停。")
            return self.status()
        if self.management.busy and roots is None:
            return self.status()
        with self.management.gate, self.lock:
            if self.closing.is_set():
                return self.status()
            if self.scanning:
                if roots is not None:
                    raise ValueError("扫描完成后再更改目录。")
                return self.status()
            if roots is not None:
                self.recorders.validate_roots(roots)
                self.archive.set_roots(roots, sources)
                if self.onboarding:
                    self.watcher.ignored.update(r["path"] for r in self.discovery.status()["results"])
                self.onboarding = False
                self.watcher.ignored.update(self.watcher.candidates)
                self.watcher.candidates = []
                self.watcher.refresh.set()
                if self.automation.game:
                    self.refresh()
                    return self.status()
            self.scanning, self.error = True, ""
            threading.Thread(target=self._scan, args=(roots is not None,), daemon=True).start()
            return self.status()

    def _scan(self, roots_changed=False):
        changed = False
        try:
            if self.archive.scan() or roots_changed:
                self.refresh()
            self.management.search.prune()
            self.automation.scanned()
            if not self.safe_mode and not self.automation.status()["gamePaused"]:
                changed = self.archive.dedupe()
        except Exception:
            changed = True
            logging.exception("Scan failed")
            self.error = "扫描未能完成，请检查目录和磁盘。"
        finally:
            with self.lock:
                self.last_scan = time.monotonic()
                self.scanning = False
                if changed:
                    self.revision += 1

    def _export_audio(self, clip, options):
        # The editor can override the saved preference for just this clip.
        if "audio" in options:
            return options
        if options.get("mix") is not None:
            raise ValueError("多轨音量设置无效。")
        selection = self.audio_profiles.for_export(self.media, clip)
        return dict(options, audio=selection["audio"], mix=selection["mix"])

    def export(self, clip, options):
        options = self._export_audio(clip, options)
        with self.lock:
            if self.job.get("state") == "running":
                raise ValueError("正在导出上一个片段，请稍候。")
            for key in ("start", "end", "limit", "audio"):
                if type(options.get(key)) not in (int, float) or not -1 <= options[key] <= 10**8:
                    raise ValueError("导出参数无效。")
            if type(options["audio"]) is not int or type(options["limit"]) is not int:
                raise ValueError("音轨或文件大小无效。")
            if type(options.get("normalize", False)) is not bool:
                raise ValueError("音量均衡选项无效。")
            self.media.validate_export(options.get("mix"), options.get("sourceFps", False), options["audio"],
                                       options.get("denoiseTrack"))
            if (options.get("aspect", "source") not in ("source", "4:3", "16:9", "9:16") or
                    options.get("fit", "blur") not in ("blur", "cover", "contain")):
                raise ValueError("画幅设置无效。")
            ranges = options.get("ranges")
            if ranges is not None:
                if not isinstance(ranges, list) or not 1 <= len(ranges) <= 16:
                    raise ValueError("请选择 1 至 16 个时间段。")
                last = options["start"]
                for part in ranges:
                    if not isinstance(part, dict) or any(type(part.get(k)) not in (int, float)
                                                        for k in ("start", "end")):
                        raise ValueError("选段参数无效。")
                    start, end = part["start"], part["end"]
                    if not (0 <= last <= start < end <= options["end"] and end-start >= .099999):
                        raise ValueError("时间段不能重叠或超出选区。")
                    last = end
            self.job = {"id": clip["id"], "title": clip["title"], "progress": 0, "state": "running"}
            threading.Thread(target=self._run_export, args=(self._export, clip, options),
                             kwargs={"sources": [clip]}, daemon=False).start()
            return self.job.copy()

    def montage(self, body, *, preview=False, profiles=None):
        performance = body.get("performance", "balanced")
        if performance not in ("quiet", "balanced", "fast"):
            raise ValueError("请检查导出任务。")
        project = None
        if not preview and "autoProject" in body:
            project = self.workspace.store.get(body["autoProject"])
            if type(body.get("autoRevision")) is not int or project["revision"] != body["autoRevision"]:
                raise ValueError("作品已在其他窗口更新或移除，请刷新后再试。")
            self.workspace.store.validate(project)
            # A linked render uses the saved frame ranges and audio levels.
            # Only the local music handle and offsets live outside the timeline.
            original = project["edit"]
            if any(body.get(k) != original["body"][k] for k in ("parts", "overlays")):
                raise ValueError("作品时间轴无效，请重新检查选段。")
            token = body.get("music")
            body = dict(original["body"])
            if original.get("music"):
                if not token:
                    raise ValueError("请先在声音面板重新选择配乐。")
                offsets = original["music"]
                body.update(music=token, musicAt=offsets["at"], musicStart=offsets["start"],
                            sync=offsets["sync"])
        parts, settings = plan_montage(self.archive, self.tracks, body, export=True)
        settings["performance"] = performance
        if not preview and len(parts) > 5:
            settings["_blocks"] = self.media.data_dir / "render-blocks"
        sources = None
        if not preview:
            if project:
                sources = project["sources"]
            else:
                ids = {p["id"] for p in parts + settings["overlays"]}
                versions = self.archive.recording_versions()
                sources = [dict(id=key, mtime=versions[key][0], size=versions[key][1])
                           for key in ids if key in versions]
        if project:
            title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", project["name"])
            settings["name"] = ("Clip Archive-" + title)[:80].strip(" .")
        settings["encoder"] = self.preferences.encoder
        with self.lock:
            if self.job.get("state") == "running":
                raise ValueError("已有导出任务运行中。")
            media = copy(self.media)
            media.audio_profiles = profiles or self.audio_profiles.snapshot()
            kind = "preview" if preview else "montage"
            if preview:
                # Keep just one temporary proxy outside the user's export folder.
                if self.preview_dir:
                    self.preview_dir.cleanup()
                self.preview_dir = TemporaryDirectory(prefix="clip-preview-", ignore_cleanup_errors=True)
                self.preview_file = None
                media.exports = Path(self.preview_dir.name)
                settings.update(preview=True, name="Preview")
            self.job = dict(id=uuid4().hex if preview else kind, kind=kind,
                            title="合成预览" if preview else "高光合集", state="running", progress=0)
            if project:
                self.job.update(project=project["id"], projectRevision=project["revision"], title=project["name"])
            def on_encoder(backend):
                with self.lock:
                    self.job["encoder"] = backend
            settings["_onEncoder"] = on_encoder
            threading.Thread(target=self._run_export, args=(produce, media, self.archive, parts, settings),
                             kwargs={"sources": sources}, daemon=False).start()
            return self.job.copy()

    def _learn_trim(self, clip, analysis, options):
        basis = options.get("adjustedFrom")
        if not isinstance(basis, dict):
            return
        play = None
        if "scene" in basis:
            # Never learn from a stale draft, a fallback or a temporary style.
            plan = self.cut_profiles.planner(clip["game"])
            if "scenes" not in plan or basis.get("scene") not in plan["scenes"]:
                return
            proposal = suggestions(clip, analysis, profile=plan)
            for i, cut in enumerate(proposal["cuts"]):
                if (not cut.get("preserved") and len(cut["ranges"]) == 1
                        and all(cut.get(k) == basis.get(k) for k in ("start", "end", "scene"))):
                    # A changed set of takedowns is an edit to the play itself,
                    # not a vote for more or less breathing room.
                    for event in proposal["events"]:
                        if event["kind"] not in ("kill", "knockdown", "assist"):
                            continue
                        was_in = cut["start"] <= event["t"] < cut["end"]
                        if was_in != (options["start"] <= event["t"] < options["end"]):
                            return
                    play = (clip["id"], clip["mtime"], i)
                    break
            if play is None:
                return
        self.cut_profiles.observe(clip["game"], clip["duration"], options, play=play, source=clip.get("source"))

    def _export(self, clip, options, progress):
        options = self._export_audio(clip, options)
        analysis = self.archive.analysis(clip["id"])
        kills = selected_kills(clip, analysis, options["start"],
                               options["end"], options.get("ranges"))
        path = self.media.export(dict(clip, export_kills=kills), options["start"], options["end"], options["limit"],
                                progress, options["audio"], normalize=options.get("normalize", False),
                                ranges=options.get("ranges"), aspect=options.get("aspect", "source"),
                                fit=options.get("fit", "blur"), encoder=self.preferences.encoder,
                                mix=options.get("mix"), source_fps=options.get("sourceFps", False),
                                denoise_track=options.get("denoiseTrack"))
        try:
            self._learn_trim(clip, analysis, options)
        except (OSError, ValueError, TypeError):
            logging.warning("Unable to save cut preferences")
        return path

    def _run_export(self, action, *args, sources=None):
        begin = time.monotonic()
        def progress(value):
            with self.lock:
                self.job["progress"] = value
                elapsed = time.monotonic() - begin
                if elapsed > 2 and .02 < value < 1:
                    self.job["eta"] = round(elapsed * (1-value) / value)
        try:
            path = action(*args, progress)
            if self.job.get("project"):
                try:
                    self.workspace.attach(self.job["project"], path, self.job["projectRevision"], sources)
                except Exception:
                    logging.exception("Could not link exported MP4")
                    with self.lock:
                        self.job["unlinked"] = True
            elif sources and self.job.get("kind") != "preview":
                try:
                    self.workspace.store.mark_used(sources)
                    self.workspace.changed()
                except Exception:
                    logging.exception("Could not record exported sources")
            with self.lock:
                self.job.update(state="done", size=path.stat().st_size, progress=1)
                if self.job.get("kind") == "preview":
                    self.preview_file = path
                    self.job["url"] = "/preview/" + self.job["id"]
                else:
                    self.job["path"] = str(path)
                self.renders.complete(self.job)
        except Exception as exc:
            logging.exception("Export failed")
            message = str(exc) if isinstance(exc, (ValueError, RuntimeError, FileNotFoundError)) else ""
            with self.lock:
                self.job.update(state="error", error=message or "导出失败，请检查源文件及可用空间。")
                self.renders.complete(self.job)
        finally:
            self.last_access = time.monotonic()


class Handler(BaseHTTPRequestHandler):
    server: Server
    server_version = "ClipArchive"
    timeout = 30

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def send_json(self, obj, status=200):
        if (isinstance(obj, dict) and obj.get("upgradeReady") and
                f"ClipArchiveDesktop/{VERSION}" not in self.headers.get("User-Agent", "").split()):
            obj = dict(obj, upgradeReady=False)
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_payload(data, status)

    def send_payload(self, data, status=200, compressed=False):
        self.send_response(status)
        if compressed:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_file(self, path: Path, mime: str):
        with path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            seekable = mime.startswith(("video/", "audio/"))
            request = self.headers.get("Range") if seekable else None
            start, end = 0, size - 1
            if request:
                try:
                    start, end = byte_range(request, size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if request else 200)
            if request:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if seekable:
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", mime)
            cache = "private, max-age=86400" if mime == "image/jpeg" else "no-store"
            self.send_header("Cache-Control", cache)
            remaining = end - start + 1
            self.send_header("Content-Length", str(remaining))
            self.end_headers()
            if self.command == "HEAD":
                return
            stream.seek(start)
            while remaining:
                chunk = stream.read(min(remaining, 256 * 1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def clip(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{24}", key):
            raise FileNotFoundError
        clip = self.server.archive.get(key)
        if not clip:
            raise FileNotFoundError
        return clip

    def read(self, path):
        server = self.server
        static = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8"),
                  "/app.js": ("app.js", "application/javascript; charset=utf-8"),
                  "/library.js": ("library.js", "application/javascript; charset=utf-8"),
                  "/desktop.js": ("desktop.js", "application/javascript; charset=utf-8"),
                  "/desktop.css": ("desktop.css", "text/css; charset=utf-8"),
                  "/auto-edit.js": ("auto-edit.js", "application/javascript; charset=utf-8"),
                  "/auto-edit.css": ("auto-edit.css", "text/css; charset=utf-8"),
                  "/edit-review.js": ("edit-review.js", "application/javascript; charset=utf-8"),
                  "/edit-review.css": ("edit-review.css", "text/css; charset=utf-8"),
                  "/removal.js": ("removal.js", "application/javascript; charset=utf-8"),
                  "/removal.css": ("removal.css", "text/css; charset=utf-8"),
                  "/command.js": ("command.js", "application/javascript; charset=utf-8"),
                  "/command.css": ("command.css", "text/css; charset=utf-8"),
                  "/playback.js": ("playback.js", "application/javascript; charset=utf-8"),
                  "/playback.css": ("playback.css", "text/css; charset=utf-8"),
                  "/audition.js": ("audition.js", "application/javascript; charset=utf-8"),
                  "/audition.css": ("audition.css", "text/css; charset=utf-8"),
                  "/sources.js": ("sources.js", "application/javascript; charset=utf-8"),
                  "/sources.css": ("sources.css", "text/css; charset=utf-8"),
                  "/virtual.js": ("virtual.js", "application/javascript; charset=utf-8"),
                  "/drafts.js": ("drafts.js", "application/javascript; charset=utf-8"),
                  "/drafts.css": ("drafts.css", "text/css; charset=utf-8"),
                  "/cut-style.js": ("cut-style.js", "application/javascript; charset=utf-8"),
                  "/audio-profiles.js": ("audio-profiles.js", "application/javascript; charset=utf-8"),
                  "/scoring.js": ("scoring.js", "application/javascript; charset=utf-8"),
                  "/scoring.css": ("scoring.css", "text/css; charset=utf-8"),
                  "/audio-profiles.css": ("audio-profiles.css", "text/css; charset=utf-8"),
                  "/manage.js": ("manage.js", "application/javascript; charset=utf-8"),
                  "/manage.css": ("manage.css", "text/css; charset=utf-8"),
                  "/studio-plus.js": ("studio-plus.js", "application/javascript; charset=utf-8"),
                  "/studio-plus.css": ("studio-plus.css", "text/css; charset=utf-8"),
                  "/integrity.js": ("integrity.js", "application/javascript; charset=utf-8"),
                  "/integrity.css": ("integrity.css", "text/css; charset=utf-8"),
                  "/rhythm.js": ("rhythm.js", "application/javascript; charset=utf-8"),
                  "/rhythm.css": ("rhythm.css", "text/css; charset=utf-8"),
                  "/workbench.js": ("workbench.js", "application/javascript; charset=utf-8"),
                  "/workbench.css": ("workbench.css", "text/css; charset=utf-8"),
                  "/montage.js": ("montage.js", "application/javascript; charset=utf-8"),
                  "/live.js": ("live.js", "application/javascript; charset=utf-8"),
                  "/layers.js": ("layers.js", "application/javascript; charset=utf-8"),
                  "/layers.css": ("layers.css", "text/css; charset=utf-8"),
                  "/tracks.js": ("tracks.js", "application/javascript; charset=utf-8"),
                  "/tracks.css": ("tracks.css", "text/css; charset=utf-8"),
                  "/studio.css": ("studio.css", "text/css; charset=utf-8"),
                  "/i18n.js": ("i18n.js", "application/javascript; charset=utf-8"),
                  "/settings.js": ("settings.js", "application/javascript; charset=utf-8"),
                  "/settings.css": ("settings.css", "text/css; charset=utf-8"),
                  "/calibration.js": ("calibration.js", "application/javascript; charset=utf-8"),
                  "/calibration.css": ("calibration.css", "text/css; charset=utf-8"),
                  "/timeline.js": ("timeline.js", "application/javascript; charset=utf-8"),
                  "/timeline.css": ("timeline.css", "text/css; charset=utf-8"),
                  "/queue.js": ("queue.js", "application/javascript; charset=utf-8"),
                  "/queue.css": ("queue.css", "text/css; charset=utf-8"),
                  "/insights.js": ("insights.js", "application/javascript; charset=utf-8"),
                  "/dashboard.js": ("dashboard.js", "application/javascript; charset=utf-8"),
                  "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
                  "/poster.js": ("poster.js", "application/javascript; charset=utf-8"),
                  "/themes.js": ("themes.js", "application/javascript; charset=utf-8"),
                  "/themes.css": ("themes.css", "text/css; charset=utf-8"),
                  "/mark.svg": ("mark.svg", "image/svg+xml")}
        if path in static:
            file, mime = static[path]
            return self.send_file(STATIC / file, mime)
        background = re.fullmatch(r"/studio-bg/([0-9a-f]{64})", path)
        if background:
            return self.send_file(server.backgrounds.path(background[1]), "image/jpeg")
        music = re.fullmatch(r"/studio-music/([0-9a-f]{32})", path)
        if music:
            try:
                selected, _ = server.tracks.get(music.group(1))
            except ValueError:
                raise FileNotFoundError from None
            audio = Path(selected)
            types = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".opus": "audio/ogg",
                     ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac"}
            if audio.suffix.lower() not in types:
                raise FileNotFoundError
            return self.send_file(audio, types[audio.suffix.lower()])
        effect = re.fullmatch(r"/studio-sound/([a-z]+)", path)
        if effect and effect.group(1) in soundfx.DURATIONS:
            data = soundfx.wav_bytes(effect.group(1))
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
            return
        if path.startswith("/preview/"):
            with server.lock:
                if path != server.job.get("url") or not server.preview_file:
                    raise FileNotFoundError
                preview = server.preview_file
            return self.send_file(preview, "video/mp4")
        if path.startswith("/auto-output/"):
            return self.send_file(server.workspace.store.file(path[len("/auto-output/"):]), "video/mp4")
        if path == "/api/auto-projects":
            return self.send_json(server.workspace.store.list())
        if path == "/api/status":
            return self.send_json(server.status())
        if path == "/api/discovery":
            return self.send_json(server.discovery.status())
        if path == "/api/recorders":
            return self.send_json(dict(server.library_info(), stats=server.archive.source_counts(),
                                       options=server.recorders.status(), cache=server.management.clean.cache(),
                                       candidates=server.watcher.candidates))
        if path == "/api/recent":
            clips = list(server.archive.iter_clips(48))
            for item in clips:
                item.pop("_hud", None)
            return self.send_json(dict(server.library_info(), clips=clips))
        if path == "/api/manage":
            return self.send_json(server.management.summary())
        if path == "/api/similarity":
            return self.send_json(server.management.search.status())
        if path == "/api/queue":
            return self.send_json(server.automation.queue_status())
        if path == "/api/library":
            query = parse_qs(urlsplit(self.path).query, max_num_fields=8, keep_blank_values=True)
            zipped = "gzip" in self.headers.get("Accept-Encoding", "").lower().replace(" ", "").split(",")
            if query.get("view") == ["sync"]:
                since = None
                cursor = query.get("since", [])
                if (query.get("epoch") == [server.epoch] and len(cursor) == 1 and
                        re.fullmatch("[0-9]{1,16}", cursor[0])):
                    since = int(cursor[0])
                payload = server.library_snapshot(since)
                if not zipped:
                    payload = zlib.decompress(payload, wbits=31)
                return self.send_payload(payload, compressed=zipped)
            if query == {"view": ["grid"]} and zipped:
                return self.send_payload(server.library_snapshot(), compressed=True)
            info = dict(server.status(), **server.library_info())
            clips = server.archive.clips()
            for item in clips:
                item.pop("_hud", None)
            return self.send_json(dict(info, clips=clips))
        match = re.fullmatch(r"/(frame|timeline)/([a-f0-9]{24})", path)
        if match:
            clip = self.clip(match[2])
            params = parse_qs(urlsplit(self.path).query, max_num_fields=8)
            if match[1] == "timeline":
                return self.send_json(timeline.waveform(clip, int(params.get("audio", ["0"])[0])))
            data = timeline.jpeg(clip, float(params.get("t", ["0"])[0]), params.get("large") == ["1"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
            return
        match = re.fullmatch(r"/(video|compatible|poster|thumb|tracks|audio-options)/([^/]+)", path)
        if match:
            kind, key = match.groups()
            clip = self.clip(key)
            if kind == "video":
                return self.send_file(Path(clip["path"]), "video/mp4")
            if kind == "compatible":
                return self.send_file(server.media.compatible(clip), "video/mp4")
            if kind == "tracks":
                return self.send_json(server.media.tracks(clip))
            if kind == "audio-options":
                tracks = server.media.audio_options(clip)
                if urlsplit(self.path).query == "selection=1":
                    selection = server.audio_profiles.resolve(clip.get("source"), tracks)
                    return self.send_json(dict(tracks=tracks, selection=selection))
                return self.send_json(tracks)
            method = server.media.poster if kind == "poster" else server.media.thumbnail
            return self.send_file(method(clip), "image/jpeg")
        raise FileNotFoundError

    def write(self, path, body):
        server = self.server
        if path == "/api/removal-review" and set(body) == {"items"}:
            return server.removal.review(body["items"])
        if path == "/api/removal-apply":
            return server.management.action(path, body)
        if path == "/api/auto-edit":
            return server.workspace.start(body)
        if path == "/api/auto-project":
            action, key, rev = body.get("action"), body.get("id"), body.get("revision")
            store = server.workspace.store
            if action == "versions":
                return store.versions(key, rev)
            if action == "revision":
                return store.versions(key, rev, body.get("previous"))
            if action == "preview":
                return server.workspace.preview(body.get("ticket"))
            if action == "confirm":
                return server.workspace.confirm(body.get("ticket"), body.get("items"), body.get("export", False))
            if action == "usage":
                return dict(items=store.usage())
            if action in ("forget-used", "clear-used"):
                count = store.forget(key) if action == "forget-used" else store.clear_usage()
                server.workspace.changed()
                return dict(removed=count)
            if action == "cancel":
                return server.workspace.cancel(body.get("ticket"))
            if action == "use-ready":
                return server.workspace.use_ready(body.get("ticket"))
            if action == "read":
                return store.get(key)
            if action == "reveal":
                reveal(store.file(key))
                return {}
            if action == "export":
                project = store.get(key)
                if type(rev) is not int or project["revision"] != rev:
                    raise ValueError("作品已在其他窗口更新或移除，请刷新后再试。")
                return server.workspace.export(project)
            if action == "rename":
                result = store.rename(key, rev, body.get("name"))
            elif action == "remove":
                result = store.remove(key, rev)
            elif action == "save":
                result = store.save(key, rev, body.get("edit"), body.get("sources"))
            else:
                raise ValueError("请检查自动剪辑选项。")
            server.workspace.changed()
            return result
        if path == "/api/audition":
            return audition.preview(self.clip(body.get("id")), body, paused=bool(server.automation.game))
        if path == "/api/discovery":
            if body == {"action": "cancel"}:
                return server.discovery.cancel()
            if body == {"action": "dismiss"}:
                server.watcher.ignored.update(server.watcher.candidates)
                server.watcher.candidates = []
                return server.status()
            if set(body) - {"action", "roots"} or body.get("action") not in ("quick", "deep"):
                raise ValueError("请选择有效的搜索方式。")
            if server.automation.game:
                raise ValueError("游戏运行中，扫描已暂停。")
            return server.discovery.start(deep=body["action"] == "deep", roots=body.get("roots"))
        if path == "/api/recorders":
            server.recorders.configure(body, server.archive.roots())
            server.automation.reconcile()
            server.watcher.refresh.set()
            return server.status()
        if path in ("/api/hold", "/api/restore-held", "/api/clear-cache", "/api/similarity",
                    "/api/backup", "/api/backup-apply"):
            return server.management.action(path, body)
        if path == "/api/backups-folder":
            reveal(server.management.folder())
            return {}
        if path == "/api/reveal-held":
            reveal(server.management.clean.locate(body.get("id")))
            return {}
        if path == "/api/report":
            from reports import save_report
            return save_report(server.media.exports, body)
        if path == "/api/queue":
            return server.automation.control(body)
        if path == "/api/battle-score":
            server.archive.scoring.configure(body)
            server.refresh()
            return server.status()
        if path == "/api/cut-profile":
            server.cut_profiles.configure(body)
            return server.status()
        if path == "/api/audio-profiles":
            server.audio_profiles.configure(body)
            return server.status()
        if path == "/api/diagnostics":
            if body:
                raise ValueError("无效的诊断请求。")
            return save_diagnostics(server.media.exports, server.status(), server.preferences.path.parent)
        if path == "/api/playback":
            return server.media.playback(self.clip(body.get("id")), paused=server.automation.status()["gamePaused"])
        if path == "/api/settings":
            if not body or set(body) - {"autoAnalyze", "autoClip", "autoUpdate", "encoder", "closeToTray", "gpuAnalysis"}:
                raise ValueError("无效的设置。")
            tasks = {k: v for k, v in body.items() if k in ("autoAnalyze", "autoClip")}
            if tasks and len(tasks) != len(body):
                raise ValueError("请分别保存自动任务和其他设置。")
            if tasks:
                server.automation.configure(tasks)
            else:
                server.preferences.configure(body)
            return server.status()
        if path == "/api/updates":
            server.preferences.check(manual=True)
            return server.status()
        if path in ("/api/download-update", "/api/reveal-update"):
            if body:
                raise ValueError("无效的更新请求。")
            if path == "/api/download-update":
                return server.preferences.download()
            reveal(server.preferences.downloaded_file())
            return {}
        if path == "/api/encoders":
            if not server.automation.status()["gamePaused"]:
                server.preferences.probe()
            return server.status()
        if path == "/api/studio-background":
            return server.backgrounds.store(body)
        if path == "/api/studio-cover":
            return server.backgrounds.cover(body, server.media.exports)
        if path == "/api/studio-queue":
            return server.renders.action(body)
        if path == "/api/music":
            if body:
                raise ValueError("请在本地文件选择器中选择音乐。")
            return server.tracks.select(lambda: choose_folder(music=True))
        if path == "/api/montage-plan":
            return plan_montage(server.archive, server.tracks, body, get_profile=server.cut_profiles.planner)
        if path == "/api/montage":
            return server.montage(body)
        if path == "/api/montage-preview":
            return server.montage(body, preview=True)
        if path == "/api/analyze":
            if body.get("batch") is True:
                if server.scanning:
                    raise ValueError("请等待目录扫描结束。")
                if body.get("damageOnly") is True:
                    return server.analysis.start(damage_only=True)
                return server.analysis.start(rematch=body.get("rematch") is True,
                                             index_all=body.get("indexAll") is True)
            return server.analysis.start(self.clip(body.get("id"))["id"])
        if path == "/api/pause":
            return server.analysis.pause()
        if path == "/api/scan":
            return server.rescan()
        if path == "/api/discover":
            return server.archive.discover()
        if path == "/api/choose":
            return {"path": choose_folder()}
        if path == "/api/roots":
            if not isinstance(body.get("roots"), list):
                raise ValueError("无效的目录列表。")
            return server.rescan(body["roots"], body.get("sources"))
        if path == "/api/exports":
            reveal(server.recorders.destination(body.get("source")) if body.get("source") else server.media.exports)
            return {}
        if path == "/api/result":
            job = server.status()["job"]
            if job.get("state") != "done" or not job.get("path"):
                raise FileNotFoundError
            reveal(Path(job["path"]))
            return {}
        clip = self.clip(body.get("id"))
        if path == "/api/hud":
            result = server.archive.profiles.handle(clip, body)
            if body.get("action", "load") != "load":
                server.analysis._trained = None
                server.refresh()
            return result
        if path == "/api/events":
            if "events" not in body:
                raise ValueError("请提供事件列表。")
            previous, _ = credits.reconcile(clip, (server.archive.analysis(clip["id"]) or {}).get("events", []))
            result = server.archive.correct_events(clip, body["events"])
            try:
                server.cut_profiles.correct(clip, previous, result.get("eventEdits"),
                                            target=body.get("editingTarget"), history=body.get("historyAction"))
            except OSError:
                logging.warning("Timeline saved. Could not persist learning history.")
            result.setdefault("eventEdits", None)
            server.refresh(clip["id"])
            return result
        if path == "/api/cuts":
            analysis = server.archive.analysis(clip["id"])
            if type(body.get("personalize", True)) is not bool:
                raise ValueError("无效的剪辑偏好。")
            profile = server.cut_profiles.planner(clip["game"], body)
            result = suggestions(clip, analysis, profile=profile)
            weights = server.archive.scoring.games[clip["game"]]
            result["battleScore"] = battle_score.score(clip, analysis, weights, result["events"])
            profile = corrected_padding_profile(profile, clip)
            result["profile"] = {k: v for k, v in profile.items() if k not in ("scenes", "corrections")}
            for cut in result["cuts"]:
                scene = cut.get("scene")
                if scene and not cut.get("preserved"):
                    cut["padding"] = padding(profile, scene)
                    cut["learned"] = list(profile.get("scenes", {}).get(scene, {}))
                    cut["learnable"] = "scenes" in profile and len(cut["ranges"]) == 1
            result["evidence"] = timeline.evidence(clip, result, analysis)
            return result
        if path == "/api/edit":
            result = server.archive.update(clip["id"], body.get("fields"))
            if set(body["fields"]) & {"character", "map"}:
                server.analysis._trained = None
            if result is None:
                raise FileNotFoundError
            server.refresh(clip["id"])
            return result
        if path == "/api/export":
            return server.export(clip, body)
        if path == "/api/reveal":
            reveal(Path(clip["path"]))
            return {}
        raise FileNotFoundError

    def handle_request(self):
        try:
            origin = self.headers.get("Origin")
            if (self.headers.get("Host") != self.server.host or
                    (origin and origin != self.server.url) or
                    self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")):
                return self.send_json({"error": "仅限本机访问。"}, 403)
            path = urlsplit(self.path).path
            self.server.last_access = time.monotonic()
            if self.command != "POST":
                return self.read(path)
            if self.server.closing.is_set():
                return self.send_json({"error": "正在退出，请稍后重试。"}, 503)
            preview = path == "/api/backup-preview"
            mime = "application/octet-stream" if preview else "application/json"
            if origin != self.server.url or self.headers.get_content_type() != mime:
                return self.send_json({"error": "拒绝跨站操作。"}, 403)
            length = int(self.headers.get("Content-Length", 0))
            if preview:
                if not 0 < length <= MAX_BYTES:
                    raise ValueError("请求长度无效。")
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError("请求长度无效。")
                return self.send_json(self.server.management.action(path, data))
            limit = 1048576 if path in ("/api/montage-plan", "/api/montage", "/api/montage-preview",
                                        "/api/events", "/api/queue", "/api/studio-background", "/api/studio-queue",
                                        "/api/studio-cover", "/api/auto-project", "/api/similarity") else 65536
            if path == "/api/report":
                limit = 4 * 1024 * 1024
            if not 0 < length <= limit:
                raise ValueError("请求长度无效。")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("请求体无效。")
            if path in ("/api/auto-edit", "/api/auto-project", "/api/studio-queue",
                        "/api/edit", "/api/events", "/api/hud", "/api/analyze", "/api/queue",
                        "/api/settings", "/api/scan", "/api/roots", "/api/montage", "/api/montage-preview",
                        "/api/export", "/api/report", "/api/updates", "/api/download-update",
                        "/api/battle-score", "/api/cut-profile", "/api/audio-profiles", "/api/diagnostics", "/api/playback",
                        "/api/discovery", "/api/recorders"):
                with self.server.management.serial():
                    result = self.write(path, body)
            else:
                result = self.write(path, body)
            self.send_json(result)
        except (ConnectionError, TimeoutError):
            return
        except FileNotFoundError:
            self.send_json({"error": "找不到文件，请重新扫描。"}, 404)
        except (ValueError, RuntimeError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception:
            logging.exception("Request failed")
            self.send_json({"error": "暂时无法处理，请检查源文件是否可用。"}, 500)

    do_GET = do_HEAD = do_POST = handle_request


def existing_library(port):
    """Only reuse a listener that identifies itself as this app."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        if response.status != 200:
            return False
        status = json.loads(response.read(16384))
        return isinstance(status, dict) and status.get("app") == "Clip Archive"
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--port", type=int, default=PORT)
    args.add_argument("--no-browser", action="store_true", help="Start without opening a tab")
    args.add_argument("--stay-open", action="store_true", help="Keep serving after all tabs are closed")
    args.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    args.add_argument("--safe-mode", action="store_true", help="Skip automatic scans, previews and background jobs")
    args.add_argument("--data", type=Path, default=DATA)
    args.add_argument("--choose", type=Path, help=argparse.SUPPRESS)
    args.add_argument("--choose-music", type=Path, help=argparse.SUPPRESS)
    opts = args.parse_args()
    if opts.choose or opts.choose_music:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if opts.choose_music:
            selected = filedialog.askopenfilename(parent=root, title="选择本地音乐",
                filetypes=[("音频", " ".join("*" + suffix for suffix in AUDIO))])
        else:
            selected = filedialog.askdirectory(parent=root, title="选择录像目录", mustexist=True)
        root.destroy()
        (opts.choose_music or opts.choose).write_text(selected or "", encoding="utf-8")
        return
    opts.data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=opts.data / "app.log", encoding="utf-8", level=logging.WARNING)
    try:
        server = Server(opts.data, opts.port)
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, 10048) or opts.no_browser:
            raise
        # Repeated double-clicks should reopen the running library.
        if not opts.desktop and existing_library(opts.port):
            webbrowser.open(f"http://127.0.0.1:{opts.port}/")
            return
        server = Server(opts.data, 0)
    with server:
        if opts.desktop:
            server.desktop = True
            server.upgrade_channel = os.environ.pop("CLIP_ARCHIVE_UPGRADE", "") == "1"
            print(server.url, flush=True)
            threading.Thread(target=server.watch_window, daemon=True).start()
        server.start_services(safe_mode=opts.safe_mode)
        if not opts.no_browser and not opts.desktop:
            webbrowser.open(server.url + "/")
        server.timeout = 1
        while not server.closing.is_set():
            server.handle_request()
            if server.closing.is_set():
                break
            now = time.monotonic()
            if (not opts.stay_open and not server.desktop and now - server.last_access > 600
                    and not server.automation.busy()
                    and not server.workspace.active()
                    and not server.management.search.active()
                    and server.preferences.status()["download"]["state"] != "running"
                    and server.job.get("state") != "running"
                    and server.analysis.status()["state"] != "running"):
                break
            if server.safe_mode or server.automation.status()["gamePaused"]:
                continue
            server.preferences.check()
            if server.onboarding:
                if server.discovery.status()["state"] == "idle":
                    server.discovery.start()
                continue
            if (not server.scanning and now - server.last_scan > 120 and
                    (server.automation.busy() or server.desktop or now - server.last_access < 120)):
                server.rescan()


if __name__ == "__main__":
    main()
