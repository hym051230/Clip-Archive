"""Opt-in local jobs for newly recorded clips. Never enumerate desktop windows."""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time

from autoclip import suggestions
from audio_profiles import AudioProfiles
from credits import blocked, needs_battle
from queue_store import Estimate, LowSpace, PROFILES, Store, check_space


_APEX = {"r5apex.exe", "r5apex_dx12.exe", "r5apex_dx11.exe"}
_SIEGE = {"rainbowsix.exe", "rainbowsix_dx11.exe", "rainbowsix_dx12.exe", "rainbowsix_vulkan.exe",
          "rainbowsix_be.exe", "rainbowsix_dx11_be.exe", "rainbowsix_dx12_be.exe",
          "rainbowsix_vulkan_be.exe", "rainbowsixsiege.exe", "rainbowsixsiegex.exe"}
_DEFAULTS = {"autoAnalyze": False, "autoClip": False}


def _game_name(executable):
    name = executable.casefold()
    if name in _APEX:
        return "Apex Legends"
    return "Rainbow Six Siege" if name in _SIEGE else ""


@lru_cache(maxsize=1)
def _windows_api():
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
                    ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
                    ("name", w.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes, snapshot.restype = [w.DWORD, w.DWORD], w.HANDLE
    first, more = kernel.Process32FirstW, kernel.Process32NextW
    for f in (first, more):
        f.argtypes, f.restype = [w.HANDLE, ctypes.POINTER(Entry)], w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetCurrentThread.restype = w.HANDLE
    kernel.SetThreadPriority.argtypes = [w.HANDLE, ctypes.c_int]
    return kernel, Entry


def running_game():
    """Read executable names only. No process handles, paths, titles or command lines."""
    if os.name != "nt":
        return ""
    kernel, Entry = _windows_api()
    handle = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        ok = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while ok:
            game = _game_name(entry.name)
            if game:
                return game
            ok = kernel.Process32NextW(handle, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(ctypes.get_last_error())
        return ""
    finally:
        kernel.CloseHandle(handle)


@dataclass(frozen=True)
class _Job:
    key: str
    version: tuple
    analyze: bool
    export: bool
    title: str = ""
    signature: str = ""
    observed: float = 0
    stable: bool = False
    weight: float = 1
    error: str = ""

    def row(self, current):
        kind = "both" if self.analyze and self.export else "export" if self.export else "analyze"
        return dict(ticket=self.key, title=self.title, kind=kind, current=current,
                    error=self.error, waiting=not self.stable and not self.error)


def _signature(clip):
    # Compare two independent recorder reads, not transient analysis output.
    data = [clip.get(k) for k in ("duration", "events", "source", "title", "eventEdits")]
    for key in ("kills", "map", "character"):
        data.append(clip.get(key) or None if key not in clip.get("vision", {}) else None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()



class Automation:
    """One monitor and one low-priority worker with durable queue checkpoints."""

    def __init__(self, analysis, archive, media, data_dir, changed, get_encoder=lambda: "auto", rescan=None,
                 get_profile=None, audio_profiles=None, recorders=None):
        self.analysis, self.archive, self.media = analysis, archive, media
        self.on_export = None
        self.recorders = recorders
        self.audio_profiles = audio_profiles if audio_profiles is not None else AudioProfiles(data_dir)
        self.get_profile = get_profile
        self.changed, self.get_encoder = changed, get_encoder
        self.path = Path(data_dir) / "automation.json"
        self.options = _DEFAULTS.copy()
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for name in self.options:
                    self.options[name] = saved.get(name) is True
        except (OSError, ValueError):
            pass
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.wake = threading.Event()
        self.threads = []
        self.game = ""
        self.roots = None
        self.seen = set()
        self.pending = {}
        self.since = dict.fromkeys(_DEFAULTS, time.time())
        self.state = "idle"
        self.error = self.last = ""
        self.progress = 0.
        self.store = Store(data_dir, "automatic")
        meta, items = self.store.load()
        self.mode = meta.get("mode", "low")
        self.analysis.mode = self.mode
        self.held = meta.get("paused", False)
        self.last = meta.get("last", "")
        self.done = meta.get("done", 0)
        self.completed = self.store.receipts()
        self.failed = {}
        self.estimate = Estimate()
        self.current = None
        self.maintenance = False
        self.rescan = rescan
        self.next_scan = 0
        for key, item in items.items():
            item.update(version=tuple(item["version"]), stable=False)
            job = self._enabled(_Job(**item))
            if job and (key, *job.version) not in self.completed:
                (self.failed if job.error else self.pending)[key] = job
        if self.pending or self.failed:
            self.roots = tuple(meta.get("roots", ()))
            self.state = "waiting" if self.pending else "error"

    def _enabled(self, job, clip=None):
        policy = self.recorders.get(clip["source"]) if self.recorders and clip else {}
        adjusted = replace(job, analyze=job.analyze and self.options["autoAnalyze"] and policy.get("autoAnalyze", True),
                           export=job.export and self.options["autoClip"] and policy.get("autoClip", True))
        if not adjusted.analyze and not adjusted.export:
            return None
        return job if adjusted == job else adjusted

    def reconcile(self):
        with self.lock:
            keys = list(self.pending) + list(self.failed)
        clips = {key: self.archive.get(key) for key in keys}
        with self.lock:
            for group in (self.pending, self.failed):
                for key in list(group):
                    if clips.get(key):
                        job = self._enabled(group[key], clips[key])
                        if job:
                            group[key] = job
                        else:
                            del group[key]
            if not self.pending:
                self.state = "error" if self.failed else "idle"
            self._save()
            self.wake.set()

    def _meta(self):
        return dict(mode=self.mode, paused=self.held, last=self.last, done=self.done,
                    roots=self.roots or ())

    def _save(self, receipt=None):
        items = {k: asdict(v) for group in (self.pending, self.failed) for k, v in group.items()}
        self.store.save(self._meta(), items, reset=True, receipt=receipt)
        if receipt:
            self.completed.add(receipt)

    def discard_sources(self, ids):
        """Prune both idle queues under Management._maintenance, retaining export receipts."""
        keys = frozenset(ids)
        if not keys:
            return
        self.analysis.discard_sources(keys)
        with self.lock:
            removed = (keys & self.pending.keys()) | (keys & self.failed.keys())
            if not removed:
                return
            self.store.save(self._meta(), remove=removed)
            for key in removed:
                self.pending.pop(key, None)
                self.failed.pop(key, None)
            self.state = "waiting" if self.pending else "error" if self.failed else "idle"
            if not self.failed:
                self.error = ""
            self.wake.set()

    def start(self):
        if self.threads:
            return
        self._poll()
        # A game may delay the first scan until the end of a match. Record the
        # existing index now, retaining our startup time as a second boundary.
        # An unavailable index falls back to a baseline on the first good scan.
        try:
            roots = self._roots()
            self.seen = set(self.archive.recording_versions())
            if self.roots is not None and self.roots != roots:
                self.pending.clear()
                self.failed.clear()
                self.state = "idle"
                self._save()
            self.roots = roots
        except (OSError, ValueError, sqlite3.Error):
            logging.warning("Background baseline unavailable; waiting for a successful scan")
        self.analysis.restore()
        for target in (self._watch, self._worker):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.closed.set()
        self.wake.set()
        for thread in self.threads:
            thread.join(timeout=2)

    def busy(self):
        with self.lock:
            return any(self.options.values()) and not self.closed.is_set()

    def status(self):
        with self.lock:
            return dict(self.options, gamePaused=bool(self.game), game=self.game,
                        pending=len(self.pending), state="paused" if self.game or self.held else self.state,
                        progress=self.progress, last=self.last, error=self.error)

    def queue_status(self):
        batch = self.analysis.queue_status()
        with self.lock:
            rows = [j.row(self.current is j) for group in (self.failed, self.pending)
                    for j in group.values()]
            weight = sum(j.weight for j in self.pending.values())
            eta = self.estimate.seconds(weight, self.current.weight if self.current else 0,
                                        self.progress)
            auto = dict(rows=rows, failed=len(self.failed), paused=self.held,
                        pending=len(self.pending), progress=self.progress, done=self.done,
                        total=self.done+len(rows), eta=eta, active=bool(rows) or self.busy())
            return dict(mode=self.mode, game=self.game, batch=batch, automatic=auto)

    def control(self, body):
        if not isinstance(body, dict):
            raise ValueError("无效的任务操作。")
        action, lane, ticket = (body.get(k) for k in ("action", "lane", "ticket"))
        if action == "mode":
            mode = body.get("mode")
            if not isinstance(mode, str) or mode not in PROFILES:
                raise ValueError("无效的性能模式。")
            with self.lock:
                self.analysis.mode = self.mode = mode
                self._save()
        else:
            if action not in ("cancel", "retry", "pause", "resume") or (
                    action in ("cancel", "retry") and not isinstance(ticket, str)):
                raise ValueError("无效的任务操作。")
            if lane == "batch":
                self.analysis.control(action, ticket)
            elif lane == "automatic":
                with self.lock:
                    if action in ("pause", "resume"):
                        self.held = action == "pause"
                    elif action == "cancel" and ticket in self.pending:
                        del self.pending[ticket]
                    elif action == "cancel" and ticket in self.failed:
                        del self.failed[ticket]
                    elif action == "retry" and ticket in self.failed:
                        self.pending[ticket] = replace(self.failed.pop(ticket), error="",
                                                       stable=False, observed=0)
                    else:
                        raise ValueError("任务已更改，请刷新后重试。")
                    if not self.current:
                        self.state = "waiting" if self.pending else "error" if self.failed else "idle"
                    if not self.failed:
                        self.error = ""
                    self._save()
            else:
                raise ValueError("无效的任务队列。")
        self.wake.set()
        return self.queue_status()

    def configure(self, options):
        if not isinstance(options, dict) or not options or any(
                k not in _DEFAULTS or type(v) is not bool for k, v in options.items()):
            raise ValueError("自动任务设置无效。")
        with self.lock:
            values = {**self.options, **options}
            if self.options == values:
                return self.status()
            # Atomic replacement keeps old settings intact across a failed write.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(json.dumps(values).encode())
            try:
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
            for name in values:
                if values[name] and not self.options[name]:
                    self.since[name] = time.time()
            self.options = values
            for group in (self.failed, self.pending):
                for key, job in list(group.items()):
                    updated = self._enabled(job)
                    if updated:
                        group[key] = updated
                    else:
                        del group[key]
            self._save()
            if not self.pending:
                self.state, self.progress, self.error = "idle", 0., ""
            self.wake.set()
            return self.status()

    def _roots(self):
        return tuple(sorted({os.path.normcase(p) for p in self.archive.roots()}))

    def scanned(self):
        """New files need two stable, separated file and recorder snapshots."""
        roots = self._roots()
        versions = self.archive.recording_versions()
        with self.lock:
            if self.roots != roots:
                self.roots = roots
                self.seen = set(versions)
                self.pending.clear()
                self.failed.clear()
                self.state, self.progress = "idle", 0.
                self.since = dict.fromkeys(_DEFAULTS, time.time())
                self._save()
                return
            if self.closed.is_set():
                return
            candidates = set(self.pending)
            if self.busy():
                candidates.update(k for k, v in versions.items() if k not in self.seen
                                  and v[0] >= min(self.since.values()))
        # Never query the archive while blocking the status endpoint.
        details = {key: self.archive.get(key) for key in candidates if key in versions}
        with self.lock:
            if self.closed.is_set() or roots != self.roots:
                return
            dirty = False
            now = time.time()
            for key in candidates:
                job = self.pending.get(key)
                version = versions.get(key)
                clip = details.get(key)
                if not version or not clip:
                    if job:
                        self.failed[key] = replace(job, error="source")
                        del self.pending[key]
                        dirty = True
                    continue
                if (key, *version) in self.completed:
                    if job:
                        del self.pending[key]
                        dirty = True
                    continue
                if not job:
                    if key in self.seen or key in self.failed:
                        continue
                    analyze = self.options["autoAnalyze"] and version[0] >= self.since["autoAnalyze"]
                    export = self.options["autoClip"] and version[0] >= self.since["autoClip"]
                    if not analyze and not export:
                        continue
                    job = _Job(key, version, analyze, export)
                job = self._enabled(job, clip)
                if not job:
                    if self.pending.pop(key, None):
                        dirty = True
                    continue
                signature = _signature(clip)
                if job.version != version or job.signature != signature:
                    updated = replace(job, version=version, title=clip["title"], signature=signature,
                                      weight=max(1, clip["duration"]), observed=now, stable=False)
                elif not job.stable and now - job.observed >= 10 and now - version[0] >= 5:
                    updated = replace(job, stable=True)
                else:
                    updated = job
                if self.pending.get(key) != updated:
                    self.pending[key] = updated
                    dirty = True
            self.seen.update(versions)
            if not self.current:
                self.state = "waiting" if self.pending else "error" if self.failed else "idle"
            if dirty:
                self._save()
            self.wake.set()

    def _poll(self):
        try:
            game = running_game()
        except OSError:
            # If Windows cannot enumerate games, suspend work until the next poll.
            game = "暂时无法读取游戏状态"
        with self.lock:
            if game == self.game:
                return
            self.game = game
            self.estimate.pause(bool(game))
            self.analysis.set_game(bool(game))
            self.wake.set()

    def _watch(self):
        while not self.closed.wait(1):
            self._poll()

    def _worker(self):
        if os.name == "nt":
            # THREAD_MODE_BACKGROUND_BEGIN lowers CPU, memory and I/O priority
            # for this worker only. Do not lower the server or player priority.
            kernel, _ = _windows_api()
            kernel.SetThreadPriority(kernel.GetCurrentThread(), 0x10000)
        while not self.closed.is_set():
            self.wake.clear()
            with self.lock:
                if self.closed.is_set():
                    return
                now = time.time()
                eligible = [j for j in self.pending.values() if j.version[0] <= now - 5]
                job = next((j for j in eligible if j.stable), None)
                verify = now >= self.next_scan and any(
                    not j.stable and now - j.observed >= 10 for j in eligible)
                if self.held or self.game or self.maintenance:
                    job, verify = None, False
                active = bool(self.pending)
            if verify:
                self.next_scan = now + 10
                try:
                    (self.rescan or self.scanned)()
                except (OSError, ValueError, sqlite3.Error):
                    logging.exception("Could not verify pending recordings")
            if not job or self.analysis.status()["state"] == "running":
                self.wake.wait(1 if active else None)
                continue
            self._run(job)

    def _cancel(self, job):
        with self.lock:
            stale = self.closed.is_set() or self.held or self.pending.get(job.key) is not job or bool(self.game)
        return stale or self.analysis.status()["state"] == "running"

    def _run(self, job):
        def progress(value):
            # Yield between analysis frames. Suspend the decoder in place
            # while gaming, but release the slot for a foreground request.
            self.closed.wait(PROFILES[self.mode])
            while self.game and not self.closed.wait(.25):
                with self.lock:
                    stale = self.held or self.pending.get(job.key) is not job
                if stale or self.analysis.status()["state"] == "running":
                    raise InterruptedError
            if self._cancel(job):
                raise InterruptedError
            with self.lock:
                self.progress = round(value * (.7 if job.export else 1), 3)

        retry, failure, receipt = False, "", None
        with self.lock:
            if self.maintenance:
                return
            self.current = job
            self.estimate.start()
            self.state, self.progress, self.error = "analyzing", 0., ""
        try:
            if self._cancel(job):
                raise InterruptedError
            clip = self.archive.get(job.key)
            if not clip:
                raise FileNotFoundError
            info = Path(clip["path"]).stat()
            if (info.st_mtime_ns/1e9, info.st_size) != job.version:
                # The file is still being written. Let the next scan read
                # its final duration before admitting it again.
                with self.lock:
                    self.seen.discard(job.key)
                return
            if _signature(clip) != job.signature:
                with self.lock:
                    if self.pending.get(job.key) is job:
                        self.pending[job.key] = replace(job, signature=_signature(clip),
                                                        stable=False, observed=time.time())
                return
            # No decoding or export-space reservation for a deliberate zero.
            # An independently enabled analysis job may still update the HUD.
            if not job.analyze and blocked(clip):
                receipt = (job.key, *job.version)
                return
            result = self.archive.analysis(job.key)
            if needs_battle(clip) or (not clip.get("indexedCombat") and (job.analyze or not self._cuts(clip, result))):
                check_space(self.path.parent)
                result = self.analysis.automatic(clip, progress, save=job.analyze)
            if self._cancel(job):
                raise InterruptedError
            if job.export:
                self._export(job, result)
            receipt = (job.key, *job.version)
        except InterruptedError:
            retry = True
        except LowSpace:
            failure = "space"
        except Exception:
            logging.exception("Background clip task failed for %s", job.key)
            failure = "source"
        finally:
            with self.lock:
                self.current = None
                if receipt:
                    self.estimate.finish(job.weight)
                    self.done += 1
                    current = self.pending.get(job.key)
                    # A concurrent options change or rescan may have replaced
                    # the in-memory object just after FFmpeg published a file.
                    if current and current.version == job.version:
                        del self.pending[job.key]
                if self.pending.get(job.key) is job and not retry:
                    del self.pending[job.key]
                    if failure:
                        self.failed[job.key] = replace(job, error=failure)
                        self.error = ("磁盘空间不足，请清理后重试。" if failure == "space"
                                      else "自动任务未完成，请检查录像和可用空间。")
                self.state = "waiting" if self.pending else "error" if self.failed else "idle"
                self.progress = 0.
                self._save(receipt)
            if receipt:
                self.changed()

    def _cuts(self, clip, result):
        profile = self.get_profile(clip["game"]) if self.get_profile else None
        # Single-file background exports accept at most 16 intervals.
        # Leave a longer sequence intact for Auto Edit instead of cutting off kills.
        return [c for c in suggestions(clip, result, profile=profile, automatic=True)["cuts"]
                if c["kills"] > 0 and not c.get("preserved") and len(c["ranges"]) <= 16]

    def _export(self, job, result):
        clip = self.archive.get(job.key)
        if not clip or (clip["mtime"], clip["size"]) != job.version:
            raise ValueError("录像已更改，请重新扫描。")
        cuts = self._cuts(clip, result)
        if not cuts:
            return
        check_space(self.path.parent, True)
        best = max(cuts, key=lambda c: (c["kills"], c["rating"]))
        kills = best["kills"]  # confirmed in the retained ranges, never the source total
        selection = self.audio_profiles.for_export(self.media, clip)
        if self._cancel(job):
            raise InterruptedError
        with self.lock:
            start = self.progress
            self.state = "exporting"

        def report(value):
            with self.lock:
                self.progress = round(start + (1 - start) * value, 3)

        policy = self.recorders.get(clip["source"]) if self.recorders else {}
        if policy.get("destination"):
            check_space(self.recorders.destination(clip["source"]), True)
        path = self.media.export(dict(clip, export_kills=kills), best["start"], best["end"], policy.get("limit") or 25,
                                 report, selection["audio"], mix=selection["mix"], normalize=True, ranges=best["ranges"],
                                 encoder=self.get_encoder(), cancel=lambda: self._cancel(job))
        with self.lock:
            self.last = Path(path).name
        if self.on_export:
            try:
                self.on_export(clip, best, path)
            except Exception:
                # The MP4 was committed. Never encode a duplicate if indexing fails.
                logging.exception("Could not index the automatic export")
