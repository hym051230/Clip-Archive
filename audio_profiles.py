"""Recorder-specific export defaults. Only mode and numbered levels are persisted."""
from __future__ import annotations

from copy import copy, deepcopy
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import threading


SOURCES = ("Medal", "Outplayed", "NVIDIA")
MODES = ("auto", "first", "game", "custom", "mute")
MAX_TRACKS = 12
INVALID = "无效的音轨偏好。"


def _defaults(mode="auto"):
    return {name: dict(mode=mode, levels=[100, 0]) for name in SOURCES}


def _profile(value):
    if (not isinstance(value, dict) or set(value) != {"mode", "levels"}
            or value["mode"] not in MODES or not isinstance(value["levels"], list)
            or not 2 <= len(value["levels"]) <= MAX_TRACKS
            or any(type(n) is not int or not 0 <= n <= 150 for n in value["levels"])):
        raise ValueError(INVALID)
    return dict(mode=value["mode"], levels=value["levels"].copy())


def _load(path):
    # A damaged mute/game-only setting must never silently enable a mixed track.
    try:
        with path.open("rb") as file:
            raw = file.read(16385)
        if len(raw) > 16384:
            return _defaults("mute")
        data = json.loads(raw.decode("utf-8-sig"))
    except FileNotFoundError:
        return _defaults()
    except (OSError, ValueError, RecursionError):
        return _defaults("mute")
    result = _defaults("mute")
    if isinstance(data, dict):
        for source in SOURCES:
            try:
                result[source] = _profile(data.get(source))
            except ValueError:
                continue
    return result


def _role(track):
    if "role" in track:
        return track["role"]
    # Older audio_options results carry the same generic role in their label.
    prefix = f"音轨 {track['index'] + 1} · "
    label = track.get("label")
    return label[len(prefix):] if isinstance(label, str) and label.startswith(prefix) else ""


class AudioProfiles:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "audio-profiles.json"
        self.lock = threading.RLock()
        self._values = _load(self.path)

    def status(self):
        with self.lock:
            return deepcopy(self._values)

    def snapshot(self):
        # configure swaps the entire mapping. Existing jobs retain the mapping
        # that was in use when the user confirmed their export.
        with self.lock:
            return copy(self)

    def configure(self, body):
        """Validate the entire patch before changing any source."""
        if (not isinstance(body, dict) or set(body) != {"profiles"}
                or not isinstance(body["profiles"], dict) or not body["profiles"]
                or any(k not in SOURCES for k in body["profiles"])):
            raise ValueError(INVALID)
        changes = {k: _profile(v) for k, v in body["profiles"].items()}
        with self.lock:
            values = {**self._values, **changes}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = None
            try:
                with NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False,
                                        encoding="utf-8", prefix="audio-profiles-", suffix=".tmp") as output:
                    tmp = Path(output.name)
                    json.dump(values, output)
                    output.flush()
                    os.fsync(output.fileno())
                tmp.replace(self.path)
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)
            self._values = values
            return self.status()

    def _snapshot(self, source):
        with self.lock:
            # configure() replaces whole profiles, never mutating a running export.
            return self._values.get(source, {"mode": "auto"})

    def for_export(self, media, clip):
        """Take one preference snapshot before deciding which audio probes are needed."""
        profile = self._snapshot(clip.get("source"))
        tracks = (media.export_tracks(clip, profile["mode"]) if hasattr(type(media), "export_tracks")
                  else media.audio_options(clip))
        return self._resolve(profile, tracks)

    def resolve(self, source, tracks):
        """Resolve the visible track list. All stream numbers here are zero-based."""
        return self._resolve(self._snapshot(source), tracks)

    @staticmethod
    def _resolve(profile, tracks):
        mode = profile["mode"]

        def choice(reason, audio=-1, mix=None):
            return dict(mode=mode, audio=audio, mix=mix, reason=reason)

        if not tracks:
            return choice("noAudio")
        if mode == "mute":
            return choice("mute")
        if mode == "game":
            # A recommended system/mixed stream may include a separate microphone.
            # Prefer an explicit game label and never fall back to track 1 by index.
            for role, reason in (("游戏", "game"), ("疑似游戏", "likelyGame")):
                for track in tracks:
                    if _role(track) == role:
                        return choice(reason, track["index"])
            return choice("noGame")
        if mode == "custom":
            count = len(tracks)
            if count > MAX_TRACKS:
                return choice("tooMany")
            levels = profile["levels"][:count]
            levels.extend([0] * (count - len(levels)))
            for index, level in enumerate(levels):
                if level:
                    return choice("custom", index, levels)
            return choice("silentMix")
        if mode == "auto":
            for track in tracks:
                if track.get("recommended") is True:
                    return choice("recommended", track["index"])
        return choice("first", 0)
