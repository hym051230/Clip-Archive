"""Local preferences, opt-out release checks and user-requested installer downloads."""
from __future__ import annotations

import json
from http.client import HTTPException
import logging
import re
from pathlib import Path
import threading
import time

import acceleration
import updater
from updater import LATEST, open_url as urlopen, version_key


ENCODERS = ("auto", "cpu", "nvenc", "qsv", "amf")
INTERVAL = 86400
UPDATE_ERRORS = (OSError, ValueError, HTTPException, RecursionError)


def _notes(value):
    if not isinstance(value, str):
        return ""
    # Plain text only, with no external images, links or control characters.
    value = "".join(c for c in value[:12000] if c.isprintable() or c == "\n")
    value = re.sub(r"!?\[([^\]\n]{0,180})\]\([^\n)]*\)", r"\1", value)
    return value.replace("**", "").replace("`", "").strip()[:4500]


def latest_version(current, notes=None):
    info = updater.stable_release(current, urlopen)
    if notes is not None:
        notes.append(_notes(info.get("body")))
    return info["tag_name"].lstrip("v")


class Preferences:
    def __init__(self, data_dir, version):
        self.path = Path(data_dir) / "preferences.json"
        self.version = version
        self.lock = threading.RLock()
        self.checking = self.probing = self.failed = False
        self.capabilities = None
        self.attempt = 0
        self.updates = self.path.parent / "updates"
        self.installer = None
        self.transfer = dict(state="idle", version="", bytes=0, total=0)
        try:
            data = json.loads(self.path.read_text("utf-8"))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError, RecursionError):
            data = {}
        self.encoder = data.get("encoder") if data.get("encoder") in ENCODERS else "auto"
        self.gpu_analysis = data.get("gpuAnalysis") is True
        self.auto_update = data.get("autoUpdate") is not False
        self.close_to_tray = data.get("closeToTray") is True
        self.latest = data["latest"].lstrip("v") if version_key(data.get("latest")) else ""
        self.notes = _notes(data.get("releaseNotes")) if self.latest else ""
        stamp = data.get("checked")
        self.checked = stamp if type(stamp) is int and 0 <= stamp <= time.time() else 0

    def _save(self):
        data = dict(encoder=self.encoder, autoUpdate=self.auto_update, closeToTray=self.close_to_tray,
                    latest=self.latest, checked=self.checked)
        if self.gpu_analysis:
            data["gpuAnalysis"] = True
        if self.notes and version_key(self.latest) > version_key(self.version):
            data["releaseNotes"] = self.notes
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.path)

    def configure(self, body):
        with self.lock:
            encoder = body.get("encoder", self.encoder)
            gpu = body.get("gpuAnalysis", self.gpu_analysis)
            auto = body.get("autoUpdate", self.auto_update)
            tray = body.get("closeToTray", self.close_to_tray)
            if encoder not in ENCODERS or type(auto) is not bool or type(gpu) is not bool:
                raise ValueError("无效的编码或更新设置。")
            if type(tray) is not bool:
                raise ValueError("无效的关闭窗口设置。")
            previous = self.encoder, self.auto_update, self.close_to_tray, self.gpu_analysis
            self.encoder, self.auto_update, self.close_to_tray, self.gpu_analysis = encoder, auto, tray, gpu
            try:
                self._save()
            except OSError:
                self.encoder, self.auto_update, self.close_to_tray, self.gpu_analysis = previous
                raise
        if auto and not previous[1]:
            self.check()

    def status(self):
        with self.lock:
            return dict(encoder=self.encoder, autoUpdate=self.auto_update, closeToTray=self.close_to_tray,
                        gpuAnalysis=self.gpu_analysis, latest=self.latest, checked=self.checked,
                        checking=self.checking, updateError=self.failed, probing=self.probing,
                        download=self.transfer.copy(), capabilities=self.capabilities,
                        releaseNotes=self.notes if version_key(self.latest) > version_key(self.version) else "",
                        newer=version_key(self.latest) > version_key(self.version))

    def check(self, manual=False):
        with self.lock:
            now = time.time()
            if self.checking or self.transfer["state"] == "running":
                return
            if not manual:
                if not self.auto_update:
                    return
                if not self.attempt:
                    # Refresh on launch, but share a recent check across rapid restarts.
                    if now - self.checked < 60:
                        self.attempt = self.checked
                        return
                elif now - self.attempt < (3600 if self.failed else INTERVAL):
                    return
            self.attempt = now
            self.checking = True
            threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            notes = []
            tag = latest_version(self.version, notes)
            with self.lock:
                self.latest, self.checked = tag, int(time.time())
                self.notes = notes[0] if notes else ""
                if self.transfer["version"] != tag:
                    self.transfer = dict(state="idle", version="", bytes=0, total=0)
                    self.installer = None
                self.failed = False
                self._save()
        except UPDATE_ERRORS:
            with self.lock:
                self.failed = True
        finally:
            with self.lock:
                self.checking = False

    def download(self):
        with self.lock:
            if self.checking or version_key(self.latest) <= version_key(self.version):
                raise ValueError("请先检查更新，确认有可用的新版本。")
            if self.transfer["state"] not in ("running", "done"):
                self.transfer = dict(state="running", version=self.latest, bytes=0, total=0)
                threading.Thread(target=self._download, args=(self.latest,), daemon=True).start()
            return self.status()

    def _download(self, version):
        def progress(count):
            with self.lock:
                self.transfer["bytes"] = count
        try:
            asset = updater.latest_installer(self.version, version)
            with self.lock:
                self.transfer["total"] = asset.size
            updater.download_installer(self.updates, asset, progress)
            with self.lock:
                self.installer = asset
                self.transfer.update(state="done", bytes=asset.size)
        except UPDATE_ERRORS:
            with self.lock:
                self.transfer["state"] = "error"

    def downloaded_file(self):
        with self.lock:
            asset = self.installer
            if asset is None or self.transfer["state"] != "done":
                raise ValueError("还没有通过校验的安装包。")
        try:
            path = updater.verified_file(self.updates, asset)
        except UPDATE_ERRORS as exc:
            with self.lock:
                if self.installer is asset:
                    self.installer = None
                    self.transfer["state"] = "error"
            raise ValueError("安装包校验失败，请重新下载。") from exc
        with self.lock:
            if self.installer is not asset:
                raise ValueError("版本已变更，请重新下载。")
            return path

    def probe(self):
        with self.lock:
            if self.probing or self.capabilities is not None:
                return
            self.probing = True
            threading.Thread(target=self._probe, daemon=True).start()

    def _probe(self):
        try:
            result = acceleration.capabilities()
            with self.lock:
                self.capabilities = result
        except Exception:
            logging.exception("Encoder probe failed")
        finally:
            with self.lock:
                self.probing = False
