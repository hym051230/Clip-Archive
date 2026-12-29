"""Local library maintenance jobs and coordination with scanning and export."""

from contextlib import closing, contextmanager
import logging
import os
from pathlib import Path
import re
import threading

import similarity
from backup import Backups
from cleanup import Cleanup, _plain

_BUSY = "录像库正在处理任务，请完成或暂停扫描、分析和导出后重试。"
_INVALID = "无效的录像管理操作。"
_EMPTY = dict(state="idle", done=0, total=0, pairs=[], skipped=0, processed=0, cached=0, truncated=False)


class _Cancelled(Exception):
    pass


class SimilarityJob:
    def __init__(self, archive, directory, playing):
        self.archive = archive
        self.directory = directory
        self.playing = playing
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.pause = threading.Event()
        self.worker = None
        self.info = _EMPTY.copy()
        self.matches = {}
        self.versions = {}

    def active(self):
        return self.worker is not None and self.worker.is_alive()

    def status(self):
        with self.lock:
            result = dict(self.info, gamePaused=self.playing.is_set())
            if result["state"] == "running" and (self.pause.is_set() or result["gamePaused"]):
                result["state"] = "paused"
            return result

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=4)

    def command(self, body):
        action = body.get("action")
        if set(body) - ({"action", "ids"} if action == "start" else {"action"}):
            raise ValueError(_INVALID)
        if action == "start":
            ids = body.get("ids")
            if ids is not None and (not isinstance(ids, list) or not 1 <= len(ids) <= 20000 or any(
                    not isinstance(k, str) or not re.fullmatch("[a-f0-9]{24}", k) for k in ids)):
                raise ValueError("请先选择录像。")
            if self.active():
                raise ValueError("相似检测已在运行。")
            self.pause.clear()
            self.stop.clear()
            with self.lock:
                self.matches = {}
                self.versions = {}
                self.info = dict(_EMPTY, state="running")
            self.worker = threading.Thread(target=self._work, args=(ids,), name="similarity", daemon=True)
            self.worker.start()
        elif action in ("pause", "resume", "cancel"):
            if self.active():
                {"pause": self.pause.set, "resume": self.pause.clear, "cancel": self.stop.set}[action]()
        else:
            raise ValueError(_INVALID)
        return self.status()

    def _checkpoint(self):
        while self.pause.is_set() or self.playing.is_set():
            if self.stop.wait(.2):
                raise _Cancelled()
        if self.stop.is_set():
            raise _Cancelled()

    def _progress(self, done, total):
        with self.lock:
            self.info.update(done=done, total=total)

    def _versions(self):
        with closing(self.archive._connect()) as db:
            return {r["id"]: (r["modified"], r["size"]) for r in
                    db.execute("SELECT id,modified,size FROM clips WHERE active=1")}

    def _work(self, ids):
        try:
            if os.name == "nt":
                from automation import _windows_api
                kernel, _ = _windows_api()
                kernel.SetThreadPriority(kernel.GetCurrentThread(), 0x10000)
            self._checkpoint()
            before = self._versions()
            data = similarity.find(self.archive, self.directory, self._progress, self._checkpoint, ids)
            self._checkpoint()
            after = self._versions()
            stable = {k: v for k, v in before.items() if v == after.get(k)}
            pairs = [p for p in data["pairs"] if p["a"] in stable and p["b"] in stable]
            with self.lock:
                self.versions = stable
                self.matches = {frozenset((p["a"], p["b"])): p for p in pairs}
                self.info.update(data, state="done", pairs=pairs)
        except _Cancelled:
            with self.lock:
                self.info.update(state="cancelled")
        except Exception:
            logging.exception("Local similarity scan failed")
            with self.lock:
                self.info.update(state="error", error="相似检测失败，请检查录像和可用空间。")

    def verified(self, first, second):
        with self.lock:
            return (frozenset((first["id"], second["id"])) in self.matches and
                    all(self.versions.get(c["id"]) == (c["modified"], c["size"]) for c in (first, second)))

    def prune(self):
        # A decision is only valid for the versions reviewed in this session.
        versions = self._versions()
        with self.lock:
            self.matches = {keys: pair for keys, pair in self.matches.items()
                            if all(versions.get(k) == self.versions.get(k) for k in keys)}
            self.info["pairs"] = list(self.matches.values())


class Management:
    def __init__(self, server, data_dir):
        self.server = server
        self.gate = threading.RLock()
        self.clean = Cleanup(server.archive, server.media)
        self.copies = Backups(server.archive, data_dir)
        self.search = SimilarityJob(server.archive, Path(data_dir), server.analysis.game)
        self.busy = False

    def close(self):
        with self.gate:
            self.search.close()

    @contextmanager
    def serial(self):
        if not self.gate.acquire(blocking=False):
            raise ValueError(_BUSY)
        try:
            if self.server.closing.is_set():
                raise ValueError(_BUSY)
            yield
        finally:
            self.gate.release()

    @contextmanager
    def _maintenance(self):
        # Avoid touching a recording while either queue or an export owns it.
        s = self.server
        with s.automation.lock:
            if (s.scanning or s.media.playback_busy() or s.automation.current or s.job.get("state") == "running" or
                    s.analysis.status()["state"] == "running" or
                    (getattr(s, "workspace", None) and s.workspace.active())):
                raise ValueError(_BUSY)
            self.busy = s.automation.maintenance = True
        try:
            yield
        finally:
            with s.automation.lock:
                self.busy = s.automation.maintenance = False
                s.automation.wake.set()

    def folder(self):
        path = self.copies.directory
        path.mkdir(exist_ok=True)
        if not _plain(path, True):
            raise ValueError("备份写入失败，请检查目录权限、目录链接和磁盘空间。")
        return path

    def summary(self):
        backups = []
        folder = self.copies.directory
        if _plain(folder, True):
            for path in folder.glob("*.cliparchive"):
                if not _plain(path):
                    continue
                try:
                    info = path.stat()
                    backups.append(dict(name=path.name, size=info.st_size, when=info.st_mtime))
                except OSError:
                    continue
        backups.sort(key=lambda b: b["when"], reverse=True)
        return dict(groups=self.clean.groups(), held=self.clean.held(), cache=self.clean.cache(),
                    backups=backups, busy=self.busy or self.server.scanning)

    def action(self, path, body):
        s = self.server
        with self.serial():
            if path == "/api/similarity":
                if body.get("action") == "start" and s.scanning:
                    raise ValueError("请等待目录扫描结束。")
                return self.search.command(body)
            if path == "/api/clear-cache" and not body:
                with s.media._workers, s.media._workers:
                    return self.clean.cache(clear=True)
            with self._maintenance():
                if path == "/api/backup" and not body:
                    return self.copies.create()
                if path == "/api/backup-preview":
                    return self.copies.inspect(body)
                if path == "/api/backup-apply" and set(body) == {"token", "overwrite"}:
                    result = self.copies.apply(body["token"], body["overwrite"])
                elif path == "/api/removal-apply":
                    if self.search.active():
                        raise ValueError("请先结束或取消相似检测。")
                    if set(body) != {"token", "ids", "includeFavorites", "includeUsed"}:
                        raise ValueError(_INVALID)
                    result = s.removal.apply(**body)
                    if result["deleted"]:
                        s.automation.discard_sources(result["deleted"])
                        self.search.prune()
                elif path in ("/api/hold", "/api/restore-held"):
                    if self.search.active():
                        raise ValueError("请先结束或取消相似检测。")
                    if path == "/api/hold" and set(body) == {"items"}:
                        result = self.clean.hold(body["items"], self.search.verified)
                    elif path == "/api/restore-held" and set(body) == {"ids"}:
                        result = self.clean.restore(body["ids"])
                    else:
                        raise ValueError(_INVALID)
                    self.search.prune()
                else:
                    raise ValueError(_INVALID)
                s.analysis._trained = None
                s.refresh()
                return result
