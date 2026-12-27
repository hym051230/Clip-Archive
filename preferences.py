"""Local preferences and opt-out, metadata-only GitHub release checks."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import threading
import time
from urllib.request import Request, urlopen

import acceleration


LATEST = "https://api.github.com/repos/hym051230/Clip-Archive/releases/latest"
ENCODERS = ("auto", "cpu", "nvenc", "qsv", "amf")
INTERVAL = 86400


def version_key(tag):
    if isinstance(tag, str) and re.fullmatch(r"v?\d{1,5}\.\d{1,5}\.\d{1,5}", tag):
        return tuple(map(int, tag.lstrip("v").split(".")))
    return ()


def latest_version(current):
    request = Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                      "User-Agent": "Clip-Archive/" + current})
    with urlopen(request, timeout=8) as response:
        if response.geturl() != LATEST:
            raise ValueError("unexpected endpoint")
        info = json.loads(response.read(128 * 1024))
    tag = info.get("tag_name")
    if not version_key(tag) or info.get("draft") or info.get("prerelease"):
        raise ValueError("not a stable version")
    return tag.lstrip("v")


class Preferences:
    def __init__(self, data_dir, version):
        self.path = Path(data_dir) / "preferences.json"
        self.version = version
        self.lock = threading.RLock()
        self.checking = self.probing = self.failed = False
        self.capabilities = None
        self.attempt = 0
        try:
            data = json.loads(self.path.read_text("utf-8"))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        self.encoder = data.get("encoder") if data.get("encoder") in ENCODERS else "auto"
        self.auto_update = data.get("autoUpdate") is not False
        self.latest = data["latest"] if version_key(data.get("latest")) else ""
        stamp = data.get("checked")
        self.checked = stamp if type(stamp) is int and 0 <= stamp <= time.time() else 0

    def _save(self):
        data = dict(encoder=self.encoder, autoUpdate=self.auto_update, latest=self.latest, checked=self.checked)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.path)

    def configure(self, body):
        with self.lock:
            encoder = body.get("encoder", self.encoder)
            auto = body.get("autoUpdate", self.auto_update)
            if encoder not in ENCODERS or type(auto) is not bool:
                raise ValueError("无效的编码或更新设置。")
            previous = self.encoder, self.auto_update
            self.encoder, self.auto_update = encoder, auto
            try:
                self._save()
            except OSError:
                self.encoder, self.auto_update = previous
                raise
        if auto and not previous[1]:
            self.check()

    def status(self):
        with self.lock:
            return dict(encoder=self.encoder, autoUpdate=self.auto_update, latest=self.latest, checked=self.checked,
                        checking=self.checking, updateError=self.failed, probing=self.probing,
                        capabilities=self.capabilities, newer=version_key(self.latest) > version_key(self.version))

    def check(self, manual=False):
        with self.lock:
            now = time.time()
            if self.checking or (not manual and (not self.auto_update or
                    now-self.checked < INTERVAL or now-self.attempt < 3600)):
                return
            self.attempt = now
            self.checking = True
            threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            tag = latest_version(self.version)
            with self.lock:
                self.latest, self.checked = tag, int(time.time())
                self.failed = False
                self._save()
        except (OSError, ValueError, AttributeError, TypeError):
            with self.lock:
                self.failed = True
        finally:
            with self.lock:
                self.checking = False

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
