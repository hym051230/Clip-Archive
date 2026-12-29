"""Session render queue and reusable, version-bound first-pass blocks."""
from __future__ import annotations

from collections import deque
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from uuid import uuid4

import av


class RenderQueue:
    """One consumer, shared with the normal single-job lock. No saved media tokens."""
    def __init__(self, server):
        self.server = server
        self.pending = deque()
        self.finished = deque(maxlen=8)
        self.worker = None

    def status(self):
        return dict(items=[row[0] for row in self.pending], recent=list(self.finished))

    def action(self, body):
        s = self.server
        action = body.get("action")
        if action == "remove":
            with s.lock:
                self.pending = deque(row for row in self.pending if row[0]["id"] != body.get("id"))
                return self.status()
        if action != "add" or not isinstance(body.get("edit"), dict):
            raise ValueError("请检查导出任务。")
        edit = body["edit"]
        from montage import plan_montage
        parts, settings = plan_montage(s.archive, s.tracks, edit, export=True)
        # Keep reviewed ranges fixed if a date, filter or favorite changes
        # while the project waits. Revalidate these sources on dispatch.
        edit = dict(edit, preset="selection", ids=list(dict.fromkeys(p["id"] for p in parts)),
                    game="all", character="", favorite=False, filtered=False)
        keys = {p["id"] for p in parts + settings["overlays"]}
        stamps = s.archive.recording_versions()
        if not keys <= stamps.keys():
            raise ValueError("录像已更改，请重新扫描。")
        title = settings["intro"] or settings["name"]
        if "autoProject" in edit:
            project = s.workspace.store.get(edit["autoProject"])
            title = project["name"]
            if project["revision"] != edit.get("autoRevision"):
                raise ValueError("作品已在其他窗口更新或移除，请刷新后再试。")
        with s.lock:
            if len(self.pending) >= 12 or s.closing.is_set():
                raise ValueError("导出队列已满或正在关闭。")
            row = dict(id=uuid4().hex, title=title, parts=len(parts))
            self.pending.append((row, edit, {k: stamps[k] for k in keys}, s.audio_profiles.snapshot()))
            if self.worker is None:
                self.worker = threading.Thread(target=self._consume, daemon=True)
                self.worker.start()
            return self.status()

    def _consume(self):
        s = self.server
        while not s.closing.wait(.45):
            with s.lock:
                if not self.pending:
                    self.worker = None
                    return
                if s.job.get("state") == "running" or s.automation.game or s.management.busy:
                    continue
                row, edit, versions, profiles = self.pending[0]
            entered = False
            try:
                with s.management.serial():
                    entered = True
                    with s.lock:
                        if s.closing.is_set():
                            return
                        if (not self.pending or self.pending[0][0] is not row or
                                s.job.get("state") == "running" or s.automation.game):
                            continue
                        stamps = s.archive.recording_versions()
                        if any(stamps.get(k) != v for k, v in versions.items()):
                            raise ValueError("录像已更改，请重新扫描。")
                        s.montage(edit, profiles=profiles)
                        s.job["queueId"] = row["id"]
                        self.pending.popleft()
            except Exception as exc:
                if not entered:
                    continue
                with s.lock:
                    if self.pending and self.pending[0][0] is row:
                        self.pending.popleft()
                        self.finished.appendleft(dict(row, failed=True, error=str(exc) if isinstance(exc, ValueError) else "导出失败"))

    def complete(self, job):
        if job.get("queueId"):
            self.finished.appendleft(dict(id=job["queueId"], title=job["title"],
                                          failed=job["state"] != "done", error=job.get("error", ""),
                                          file=Path(job.get("path", "")).name))


class Blocks:
    """Restart from complete batches. Only finished, verified MOV files are reused."""
    def __init__(self, root):
        self.root = Path(root) if root else None
        self.used = set()
        if self.root:
            try:
                self.root.mkdir(exist_ok=True, parents=True)
                self.prune()
            except OSError:
                self.root = None

    def prune(self, clear=False):
        if not self.root:
            return
        total = 0
        for file in sorted((p for p in self.root.glob("*.mov") if re.fullmatch(
                r"[0-9a-f]{64}\.mov", p.name) and not p.is_symlink()), key=lambda p:p.stat().st_mtime, reverse=True):
            stamp = file.stat()
            total += stamp.st_size
            if clear or total > 3*1024**3 or time.time()-stamp.st_mtime > 48*3600:
                file.unlink(missing_ok=True)

    def target(self, group, joins, size, fit, settings, backend, direct):
        if not self.root:
            return None
        files = []
        for p in group:
            stamp = Path(p.path).stat()
            files.append((asdict(p), stamp.st_mtime_ns, stamp.st_size))
        key = [240, files, joins, size, fit, settings.get("backdrop"), settings.get("performance"),
               settings.get("audioDesk"), backend, direct]
        name = hashlib.sha256(json.dumps(key,sort_keys=True,ensure_ascii=True).encode()).hexdigest()
        path = self.root / (name + ".mov")
        self.used.add(path)
        return path

    @staticmethod
    def recover(saved, output, length, signatures, signature):
        if not saved or saved.is_symlink() or not saved.is_file():
            return False
        try:
            with av.open(str(saved), options={"protocol_whitelist":"file"}) as m:
                v, a = m.streams.video[0], m.streams.audio[0]
                if v.frames != length or abs(float(a.duration*a.time_base)-length/60) > .03:
                    return False
                mark = signature(v, a)
                if mark is None:
                    return False
            try:
                os.link(saved, output)
            except OSError:
                shutil.copyfile(saved, output)
            if signatures is not None:
                signatures.add(mark)
            return True
        except (OSError, IndexError, TypeError, ValueError, av.error.FFmpegError):
            return False

    @staticmethod
    def remember(saved, output):
        if saved:
            try:
                # The cache and exports may live on separate drives.
                if saved.exists():
                    saved.unlink()
                try:
                    os.link(output, saved)
                except OSError:
                    if shutil.disk_usage(saved.parent).free > output.stat().st_size + 1024**3:
                        tmp = saved.with_suffix(".partial")
                        try:
                            shutil.copyfile(output, tmp)
                            tmp.replace(saved)
                        finally:
                            tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def done(self):
        for path in self.used:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
