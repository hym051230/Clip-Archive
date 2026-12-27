"""Read-only recorder folder discovery. No video decoding or library writes."""
from __future__ import annotations

from collections import deque
from itertools import islice
import json
import logging
import os
from pathlib import Path
import re
import stat
import threading
import time

import archive


# Only explicit recorder preference files and recording location fields qualify.
# Logs, browser profiles, accounts, cookies and the recorder databases are ignored.
_SETTINGS = (
    ("Medal", "APPDATA", "Medal/store/settings.json"),
    ("Medal", "LOCALAPPDATA", "Medal/store/settings.json"),
    ("Outplayed", "LOCALAPPDATA", "Overwolf/Outplayed/settings.json"),
    ("Outplayed", "LOCALAPPDATA", "Outplayed/settings.json"),
    ("Outplayed", "APPDATA", "Outplayed/settings.json"),
    ("Outplayed", "APPDATA", "Overwolf/Outplayed/settings.json"),
    ("NVIDIA", "LOCALAPPDATA", "NVIDIA Corporation/NVIDIA Overlay/settings.json"),
    ("NVIDIA", "LOCALAPPDATA", "NVIDIA Corporation/NVIDIA App/ShadowPlay/settings.json"),
)
_CONTAINERS = {"settings", "config", "general", "preferences", "recorder", "recording", "recordings",
               "capture", "clips", "media", "videos", "video", "library", "storage", "shadowplay"}
_LOCATION = re.compile(
    r"(?:custom)?(?:capture|clips?|recordings?|gameclips?|videos?|media|storage|library|output|save)"
    r"(?:save|storage)?(?:folder|location|path|directory|dir)(?:path)?"
)
_PRUNE = archive._SKIP | {
    "windows", "windows.old", "system volume information", "recovery", "program files",
    "program files (x86)", "programdata", "msocache", "windowsapps", "appdata", "perflogs",
    "node_modules", "cache", "caches", "shadercache", "logs", "posters", "backups",
    "steamapps", "winsxs", "tempstate", "临时文件", "回收站", "导出",
}
_MAX_BYTES = 1024 * 1024
_MAX_DIRS = 100_000
_MAX_ENTRIES = 1_500_000
_MAX_DEPTH = 14
_MAX_RESULTS = 400
_MAX_PENDING = 24_000
_MAX_VIDEO_CHILDREN = 20_000
_MAX_HINTS = 512
_MAX_QUICK_DIRS = 12_000
_MAX_QUICK_ENTRIES = 250_000
_UNSAFE = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE | stat.FILE_ATTRIBUTE_SYSTEM


def _local(path):
    if (not path.is_absolute() or ".." in path.parts or str(path).startswith(("\\", "//"))
            or any(ord(c) < 32 for c in str(path))):
        return False
    if os.name == "nt":
        from ctypes import windll
        if (not re.fullmatch(r"[A-Za-z]:", path.drive) or ":" in str(path)[2:]
                or any(p.endswith((" ", ".")) for p in path.parts)):
            return False
        # Never stat a remote share, including a mapped drive letter.
        return windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3)
    return True


def _directory(path):
    """Check each component before descending. resolve() would follow junctions."""
    if not _local(path):
        return False
    current = Path(path.anchor)
    try:
        for part in path.parts[1:]:
            current /= part
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & _UNSAFE:
                return False
        return True
    except (ValueError, OSError):
        return False


def _json(path):
    if not _directory(path.parent):
        return {}
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & _UNSAFE
                or info.st_size > _MAX_BYTES):
            return {}
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BYTES + 1)
        if len(raw) <= _MAX_BYTES:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _fields(values, depth=0, parent=""):
    for key, value in values.items():
        key = re.sub("[ _-]", "", key.casefold())
        if isinstance(value, dict) and depth < 4 and key in _CONTAINERS:
            yield from _fields(value, depth + 1, key)
        elif isinstance(value, str) and (_LOCATION.fullmatch(key) or _LOCATION.fullmatch(parent + key)):
            yield value


def _shadowplay():
    if os.name != "nt":
        return
    import winreg
    key = r"Software\NVIDIA Corporation\Global\ShadowPlay"
    for subkey, field in ((key, "VideoPath"), (key + r"\NVSPCAPS", "DefaultPathW")):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as handle:
                value, kind = winreg.QueryValueEx(handle, field)
            if kind == winreg.REG_BINARY and field == "DefaultPathW" and len(value) <= 8192:
                yield value.decode("utf-16-le").rstrip("\0")
            elif kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                yield value
        except (OSError, ValueError):
            continue


def _settings():
    for source, variable, suffix in _SETTINGS:
        base = os.environ.get(variable)
        if base:
            for value in islice(_fields(_json(Path(base) / suffix)), 32):
                yield source, value
    for value in _shadowplay():
        yield "NVIDIA", value


def _pruned(name):
    return name.startswith((".", "$")) or name.casefold() in _PRUNE


def _forbidden(path, excluded):
    return (any(p.casefold() in {".clip-archive-hold", "exports", "$recycle.bin", "recently deleted",
                                "system volume information", "windows", "program files", "program files (x86)"}
                for p in path.parts)
            or any(path == root or root in path.parents for root in excluded))


def _config():
    seen = set()
    for source, raw in _settings():
        if len(raw) > 4096 or not raw.strip():
            continue
        value = re.sub(r"^%userprofile%(?=[\\/])", lambda m: str(Path.home()), raw.strip(), flags=re.I)
        path = Path(value)
        # A recorder may point at Videos itself. Its relevant game folders are
        # handled separately, never add the whole user profile or volume.
        if (not path.name or path == Path.home() or path.name.casefold() in {
                "users", "documents", "desktop", "pictures", "downloads", "videos", "视频", "桌面", "文档"
        } or _pruned(path.name) or _forbidden(path, ()) or not _directory(path)):
            continue
        child = {"Medal": "Clips", "Outplayed": "Outplayed"}.get(source)
        if child and (source == "Outplayed" or path.name.casefold() != "clips") and _directory(path / child):
            path /= child
        if (source, path) not in seen:
            seen.add((source, path))
            yield source, path
            if len(seen) >= 32:
                return


def config_roots():
    """Existing dedicated recorder directories only, with no recursive scans."""
    return list(dict.fromkeys(str(path) for _, path in _config()))


def _common(videos, drive=False):
    for name, source in (("Medal", "Medal"), ("Overwolf/Outplayed", "Outplayed"),
                         ("Outplayed", "Outplayed")):
        folder = videos / name
        if _directory(folder):
            child = folder / ("Clips" if source == "Medal" else "Outplayed")
            yield source, child if _directory(child) else folder
    if drive:
        for name in ("NVIDIA", "NVIDIA App", "NVIDIA Highlights", "ShadowPlay", "GeForce Experience",
                     "Instant Replay", "即时重放"):
            if _directory(videos / name):
                yield "NVIDIA", videos / name
    elif _directory(videos):
        # Only look at the first level under Videos. An old system may have
        # years of unrelated recordings in this folder.
        try:
            with os.scandir(videos) as entries:
                for index, entry in enumerate(entries):
                    if index >= _MAX_VIDEO_CHILDREN:
                        yield None, None
                        break
                    nvidia = archive._NVIDIA_FOLDER.fullmatch(entry.name)
                    if nvidia or archive._GAME_FOLDER.fullmatch(entry.name):
                        yield "NVIDIA" if nvidia else "", Path(entry.path)
        except OSError:
            return


def _standard():
    for videos in archive._video_dirs():
        yield from _common(videos)
    for drive in archive._fixed_drives():
        yield from _common(drive, drive=True)
        for sub in ("Videos", "视频"):
            yield from _common(drive / sub)


def _exclusions(data):
    excluded = {data}
    options = _json(data / "recorder-options.json")
    for name in archive.RECORDERS:
        item = options.get(name)
        value = item.get("destination") if isinstance(item, dict) else None
        if isinstance(value, str) and value.strip():
            path = Path(value.strip())
            if _local(path):
                excluded.add(path)
    return excluded


def _selected(roots, excluded):
    if not isinstance(roots, list) or not 1 <= len(roots) <= 32:
        raise ValueError("请选择有效的本地搜索目录。")
    result = []
    for raw in roots:
        path = Path(raw.strip()) if isinstance(raw, str) else None
        if (not path or _pruned(path.name) or _forbidden(path, excluded) or not _directory(path)):
            raise ValueError("请选择有效的本地搜索目录。")
        if path not in result:
            result.append(path)
    return [p for p in result if not any(parent in result for parent in p.parents)]


class _Results:
    def __init__(self):
        self.rows = {}
        self.visited = self.found = self.entries = 0
        self.truncated = False
        self.current = ""

    def add(self, folder, source, game, size, reason):
        row = self.rows.get(folder)
        if row is None:
            if len(self.rows) >= _MAX_RESULTS:
                self.truncated = True
                return
            row = self.rows[folder] = dict(path=str(folder), sources=set(), games=set(),
                                           count=0, size=0, reason=reason)
        row["sources"].add(source)
        row["games"].add(game)
        row["count"] += 1
        row["size"] += size
        self.found += 1

    def snapshot(self):
        # If a parent also has loose matching videos, only offer it once.
        merged = {}
        for folder, row in sorted(self.rows.items(), key=lambda i: len(i[0].parts)):
            owner = next((merged[p] for p in folder.parents if p in merged), None)
            if owner is None:
                merged[folder] = dict(row, sources=row["sources"].copy(), games=row["games"].copy())
            else:
                owner["sources"].update(row["sources"])
                owner["games"].update(row["games"])
                owner["size"] += row["size"]
                owner["count"] += row["count"]
        rows = []
        for row in merged.values():
            sources = [s for s in archive.RECORDERS if s in row["sources"]]
            source = sources[0] if sources and len(row["sources"]) == 1 else ""
            rows.append(dict(row, source=source, sources=sources, games=sorted(row["games"])))
        rows.sort(key=lambda r: (-r["count"], r["path"].casefold()))
        return dict(current=self.current, visited=self.visited, found=self.found,
                    truncated=self.truncated, results=rows)


class Discovery:
    """One background search at a time. Search results never modify the index."""
    def __init__(self, data_dir):
        self.data = Path(data_dir)
        self.lock = threading.Condition()
        self.worker = None
        self.stopping = self.paused = self.closed = False
        self.info = dict(state="idle", deep=False, **_Results().snapshot())

    def status(self):
        with self.lock:
            return dict(self.info, paused=self.paused and self.info["state"] == "running")

    def start(self, deep=False, roots=None):
        if type(deep) is not bool or (roots is not None and not deep):
            raise ValueError("请选择有效的搜索方式。")
        excluded = _exclusions(self.data)
        selected = _selected(roots, excluded) if roots is not None else None
        with self.lock:
            if self.closed or self.info["state"] == "running":
                return self.status()
            self.stopping = False
            self.info = dict(state="running", deep=deep, **_Results().snapshot())
            self.worker = threading.Thread(target=self._run, args=(deep, selected, excluded),
                                           name="RecorderDiscovery", daemon=True)
            self.worker.start()
            return self.status()

    def pause(self, enabled):
        with self.lock:
            self.paused = bool(enabled)
            self.lock.notify_all()

    def cancel(self):
        with self.lock:
            self.stopping = True
            self.lock.notify_all()
            return self.status()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel()
            worker = self.worker
        if worker:
            worker.join(timeout=2)

    def _checkpoint(self, deep):
        with self.lock:
            while self.paused and not self.stopping:
                self.lock.wait()
            if self.stopping:
                raise InterruptedError

    def _run(self, deep, selected, excluded):
        state, progress = "done", _Results()
        try:
            self._checkpoint(deep)
            self._walk(progress, deep, selected, excluded)
        except InterruptedError:
            state = "cancelled"
        except Exception:
            logging.exception("Recorder folder discovery failed")
            state = "error"
        with self.lock:
            progress.current = ""
            self.info = dict(state="cancelled" if self.stopping else state, deep=deep, **progress.snapshot())

    def _walk(self, progress, deep, selected, excluded):
        hints = {}
        if selected is None:
            for source, path in _standard():
                self._checkpoint(deep)
                if not path or len(hints) >= _MAX_HINTS:
                    progress.truncated = True
                    if not path:
                        continue
                    break
                hints[path] = (source, "standard")
            for source, path in _config():
                if path in hints and hints[path][0] not in (source, ""):
                    source = ""  # Conflicting recorder settings need per-file detection.
                hints[path] = (source, "config")
        starts = list(hints)
        if deep:
            starts.extend(selected or archive._fixed_drives())
        starts = [p for p in dict.fromkeys(starts) if _directory(p) and not _forbidden(p, excluded)]
        queue = deque((p, 0, None, "", "deep") for p in starts)
        # Without junctions every directory has a unique parent. Only the
        # initial seeds can overlap. Do not retain all visited Path objects.
        seeds = set(starts)
        too_broad = {Path.home(), *(p for item in excluded for p in item.parents)}
        limits = (_MAX_DIRS, _MAX_ENTRIES) if deep else (_MAX_QUICK_DIRS, _MAX_QUICK_ENTRIES)
        next_report = 0.

        def checkpoint():
            nonlocal next_report
            self._checkpoint(deep)
            if time.monotonic() >= next_report:
                with self.lock:
                    self.info.update(progress.snapshot())
                next_report = time.monotonic() + .2

        while queue:
            if progress.visited >= limits[0]:
                progress.truncated = True
                return
            path, depth, group, hint, reason = queue.popleft()
            if path in hints:
                hint, reason = hints[path]
                group = path
            elif (group == path.parent and
                  (group.name.casefold(), path.name.casefold()) in (("medal", "clips"), ("outplayed", "outplayed"))):
                group = path
            elif not group and (path.name.casefold() in ("medal", "outplayed") or
                                archive._NVIDIA_FOLDER.fullmatch(path.name) or archive._GAME_FOLDER.fullmatch(path.name)):
                group = path
            progress.visited += 1
            progress.current = str(path)
            checkpoint()
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        progress.entries += 1
                        if progress.entries > limits[1]:
                            progress.truncated = True
                            return
                        if progress.entries % 64 == 0:
                            checkpoint()
                        if _pruned(entry.name):
                            continue
                        try:
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & _UNSAFE:
                                    continue
                                folder = Path(entry.path)
                                if folder in excluded or folder in seeds:
                                    continue
                                if (depth >= _MAX_DEPTH or len(queue) >= _MAX_PENDING or
                                        progress.visited + len(queue) >= limits[0]):
                                    progress.truncated = True
                                    continue
                                queue.append((folder, depth + 1, group, hint, reason))
                            elif entry.name.casefold().endswith((".mp4", ".mov", ".m4v")):
                                info = entry.stat(follow_symlinks=False)
                                if (not stat.S_ISREG(info.st_mode) or not info.st_size or
                                        getattr(info, "st_file_attributes", 0) & _UNSAFE):
                                    continue
                                clip = archive._classify(Path(entry.path))
                                if not clip:
                                    continue
                                game, source, _ = clip
                                if source not in archive.RECORDERS:
                                    source = hint
                                root = group if group and group not in too_broad else path
                                if (source or group) and root.name and root not in too_broad:
                                    progress.add(root, source, game, info.st_size, reason)
                        except (OSError, ValueError):
                            continue
            except InterruptedError:
                raise
            except OSError:
                continue
