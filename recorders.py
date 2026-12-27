"""Recorder preferences, thumbnail accounting and low-cost Windows change notifications."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import time

from archive import RECORDERS, _folder_hints
from discovery import _directory, config_roots


def _default():
    return dict(watch=True, autoAnalyze=True, autoClip=True, limit=0, height=1080, destination="")


def _validate(value):
    if (not isinstance(value, dict) or value.keys() != _default().keys()
            or any(type(value[k]) is not bool for k in ("watch", "autoAnalyze", "autoClip"))
            or type(value["limit"]) is not int or value["limit"] not in (0, 10, 25, 50, 100, 500)
            or type(value["height"]) is not int or value["height"] not in (720, 1080)
            or not isinstance(value["destination"], str) or len(value["destination"]) > 32767):
        raise ValueError("无效的录制来源设置。")
    return value.copy()


def _folder(value):
    p = Path(value)
    if not _directory(p):
        raise ValueError("请选择现有的本地导出目录。")
    p = p.resolve()
    if p.drive.startswith("\\") or p == Path(p.anchor):
        raise ValueError("请选择现有的本地导出目录。")
    return p


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


class Recorders:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.path = self.data / "recorder-options.json"
        self.values = {name: _default() for name in RECORDERS}
        self.lock = threading.RLock()
        self.revision = 0
        try:
            raw = json.loads(self.path.read_text("utf8"))
            if isinstance(raw, dict):
                for name in RECORDERS:
                    if name in raw:
                        try:
                            self.values[name] = _validate(raw[name])
                        except ValueError:
                            continue
        except (OSError, ValueError, RecursionError):
            pass

    def get(self, source):
        with self.lock:
            return self.values.get(source, _default()).copy()

    def status(self):
        with self.lock:
            return {k: v.copy() for k, v in self.values.items()}

    def validate_roots(self, roots):
        paths = []
        for root in roots:
            try:
                path = Path(root.strip()).expanduser() if isinstance(root, str) else None
                if path is None or not _directory(path):
                    raise ValueError
                paths.append(path.resolve())
            except (RuntimeError, ValueError, OSError):
                raise ValueError("请指定已存在的本地目录绝对路径") from None
        for profile in self.status().values():
            if profile["destination"] and any(_overlap(Path(profile["destination"]), p) for p in paths):
                raise ValueError("录像目录与导出目录不能重叠。")

    def configure(self, body, roots):
        if (not isinstance(body, dict) or set(body) != {"source", "options"} or body.get("source") not in RECORDERS
                or not isinstance(body["options"], dict) or not body["options"]):
            raise ValueError("无效的录制来源设置。")
        name = body["source"]
        with self.lock:
            profile = _validate({**self.values[name], **body["options"]})
            if profile["destination"]:
                dest = _folder(profile["destination"])
                if (_overlap(dest, self.data) or any(_overlap(Path(root).resolve(), dest) for root in roots)):
                    raise ValueError("录像目录与导出目录不能重叠。")
                profile["destination"] = str(dest)
            updated = {**self.values, name: profile}
            with tempfile.NamedTemporaryFile(dir=self.data, delete=False) as tmp:
                path = Path(tmp.name)
            try:
                path.write_text(json.dumps(updated), "utf8")
                path.replace(self.path)
            finally:
                path.unlink(missing_ok=True)
            self.values = updated
            self.revision += 1
            return self.status()

    def destination(self, source):
        dest = self.get(source)["destination"]
        if not dest:
            return self.data / "exports"
        path = _folder(dest)
        if path != Path(dest) or _overlap(path, self.data):
            raise ValueError("请选择现有的本地导出目录。")
        return path


class Changes:
    """Nonblocking notifications. No per-file polling or per-folder threads."""
    def __init__(self):
        self.kernel = None
        self.handles = {}
        if os.name == "nt":
            import ctypes
            from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR
            dll = ctypes.WinDLL("kernel32", use_last_error=True)
            for name, args, result in [
                ("FindFirstChangeNotificationW", (LPCWSTR, BOOL, DWORD), HANDLE),
                ("FindNextChangeNotification", (HANDLE,), BOOL),
                ("FindCloseChangeNotification", (HANDLE,), BOOL),
                ("WaitForSingleObject", (HANDLE, DWORD), DWORD),
            ]:
                func = getattr(dll, name)
                func.argtypes, func.restype = args, result
            self.kernel = dll
            self.invalid = HANDLE(-1).value

    def reset(self, paths=()):
        self.close()
        if self.kernel:
            for path in dict.fromkeys(paths):
                if len(self.handles) == 128:
                    break
                # File and directory names, length and last write time.
                handle = self.kernel.FindFirstChangeNotificationW(str(path), True, 0x1b)
                if handle and handle != self.invalid:
                    self.handles[path] = handle

    def poll(self):
        dirty = False
        for path, handle in list(self.handles.items()):
            code = self.kernel.WaitForSingleObject(handle, 0)
            if code == 258:  # WAIT_TIMEOUT
                continue
            dirty = True
            if code or not self.kernel.FindNextChangeNotification(handle):
                self.kernel.FindCloseChangeNotification(handle)
                del self.handles[path]
        return dirty

    def close(self):
        for handle in self.handles.values():
            self.kernel.FindCloseChangeNotification(handle)
        self.handles.clear()


class Watcher:
    def __init__(self, server):
        self.server = server
        self.stop = threading.Event()
        self.refresh = threading.Event()
        self.thread = None
        self.count = 0
        self.candidates = []
        self.ignored = set()

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)

    def paths(self):
        app = self.server
        explicit = app.archive.root_sources()
        profiles = app.media.recorders.status()
        paths = []
        for path in app.archive.roots():
            root = Path(path)
            if not _directory(root):
                continue
            source = explicit.get(path) or _folder_hints(root)[1]
            if (profiles[source]["watch"] if source in profiles else any(p["watch"] for p in profiles.values())):
                paths.append(path)
        return paths

    def _run(self):
        app = self.server
        listener = Changes()
        refresh_at = detect_at = due = first = 0.
        try:
            while not self.stop.wait(.75):
                now = time.monotonic()
                paused = app.automation.status()["gamePaused"]
                app.discovery.pause(paused)
                if paused or app.onboarding or app.closing.is_set():
                    continue
                try:
                    if self.refresh.is_set() or now >= refresh_at:
                        self.refresh.clear()
                        listener.reset(self.paths())
                        self.count = len(listener.handles)
                        refresh_at = now + 300
                        detect_at = 0.
                    if listener.poll():
                        if not first:
                            first = now
                        due = min(now + 2, first + 15)
                    if due and now >= due and not app.scanning and not app.management.busy:
                        app.rescan()
                        due = first = 0.
                    if now >= detect_at:
                        detect_at = now + 300
                        roots = [Path(p) for p in app.archive.roots()]
                        self.candidates = [p for p in dict.fromkeys(app.archive.discover() + config_roots())
                                           if p not in self.ignored and
                                           not any(_overlap(Path(p), q) for q in roots)]
                except (OSError, ValueError, RuntimeError):
                    refresh_at = now + 30
        finally:
            listener.close()
