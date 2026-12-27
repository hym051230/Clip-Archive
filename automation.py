"""Opt-in local jobs for newly recorded clips. Never enumerate desktop windows."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time

from autoclip import selected_kills, suggestions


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


class Automation:
    """One monitor and one low-priority worker. Jobs belong to this watch session."""

    def __init__(self, analysis, archive, media, data_dir, changed, get_encoder=lambda: "auto"):
        self.analysis, self.archive, self.media = analysis, archive, media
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
            self.roots = roots
        except (OSError, ValueError, sqlite3.Error):
            logging.warning("Background baseline unavailable; waiting for a successful scan")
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
                        pending=len(self.pending), state="paused" if self.game else self.state,
                        progress=self.progress, last=self.last, error=self.error)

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
            for key, job in list(self.pending.items()):
                updated = replace(job, analyze=job.analyze and values["autoAnalyze"],
                                  export=job.export and values["autoClip"])
                if not updated.analyze and not updated.export:
                    del self.pending[key]
                elif updated != job:
                    self.pending[key] = updated
            if not self.pending:
                self.state, self.progress, self.error = "idle", 0., ""
            self.wake.set()
            return self.status()

    def _roots(self):
        return tuple(sorted({os.path.normcase(p) for p in self.archive.roots()}))

    def scanned(self):
        """Called only after a successful scan. First scan and root changes are baselines."""
        roots = self._roots()
        versions = self.archive.recording_versions()
        with self.lock:
            if self.roots != roots:
                self.roots = roots
                self.seen = set(versions)
                self.pending.clear()
                self.state, self.progress = "idle", 0.
                self.since = dict.fromkeys(_DEFAULTS, time.time())
                return
            for key, job in list(self.pending.items()):
                if key not in versions:
                    del self.pending[key]
                elif versions[key] != job.version:
                    self.pending[key] = replace(job, version=versions[key])
            if self.busy():
                for key, version in versions.items():
                    # Reconnected drives and old recordings copied into a
                    # watched folder should not cause a batch of old exports.
                    if key in self.seen:
                        continue
                    analyze = self.options["autoAnalyze"] and version[0] >= self.since["autoAnalyze"]
                    export = self.options["autoClip"] and version[0] >= self.since["autoClip"]
                    if analyze or export:
                        self.pending[key] = _Job(key, version, analyze, export)
            self.seen.update(versions)
            if self.pending and self.state in ("idle", "error"):
                self.state = "waiting"
            elif not self.pending:
                self.state, self.progress = "idle", 0.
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
                cutoff = time.time() - 5
                job = next((j for j in self.pending.values() if j.version[0] <= cutoff), None)
                active = bool(self.pending)
            if not job or self.game or self.analysis.status()["state"] == "running":
                self.wake.wait(1 if active else None)
                continue
            self._run(job)

    def _cancel(self, job):
        with self.lock:
            stale = self.closed.is_set() or self.pending.get(job.key) is not job or bool(self.game)
        return stale or self.analysis.status()["state"] == "running"

    def _run(self, job):
        def progress(value):
            # Yield between analysis frames. Suspend the decoder in place
            # while gaming, but release the slot for a foreground request.
            self.closed.wait(.025)
            while self.game and not self.closed.wait(.25):
                with self.lock:
                    stale = self.pending.get(job.key) is not job
                if stale or self.analysis.status()["state"] == "running":
                    raise InterruptedError
            if self._cancel(job):
                raise InterruptedError
            with self.lock:
                self.progress = round(value, 3)

        retry = False
        with self.lock:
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
            result = self.archive.analysis(job.key)
            if not clip.get("indexedCombat") and (job.analyze or not suggestions(clip, result)["cuts"]):
                result = self.analysis.automatic(clip, progress, save=job.analyze)
            if self._cancel(job):
                raise InterruptedError
            if job.export:
                self._export(job, result)
        except InterruptedError:
            retry = True
        except Exception:
            logging.exception("Background clip task failed for %s", job.key)
            with self.lock:
                self.error = "自动任务未完成，请检查录像和可用空间。"
        finally:
            with self.lock:
                if self.pending.get(job.key) is job and not retry:
                    del self.pending[job.key]
                self.state = "waiting" if self.pending else "error" if self.error else "idle"
                self.progress = 0.

    def _export(self, job, result):
        clip = self.archive.get(job.key)
        if not clip or (clip["mtime"], clip["size"]) != job.version:
            return
        cuts = suggestions(clip, result)["cuts"]
        if not cuts:
            return
        best = max(cuts, key=lambda c: (c["rating"], c["kills"]))
        kills = selected_kills(clip, result, best["start"], best["end"], best["ranges"])
        options = self.media.audio_options(clip)
        track = next((x["index"] for x in options if x["recommended"]), 0 if options else -1)
        if self._cancel(job):
            raise InterruptedError
        with self.lock:
            self.state, self.progress = "exporting", 0.

        def report(value):
            with self.lock:
                self.progress = round(value, 3)

        path = self.media.export(dict(clip, export_kills=kills), best["start"], best["end"], 25,
                                 report, track, normalize=True, ranges=best["ranges"],
                                 encoder=self.get_encoder(), cancel=lambda: self._cancel(job))
        with self.lock:
            self.last = Path(path).name
        self.changed()
