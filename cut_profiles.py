"""Per-game cut preferences. Learning uses durations only, never clip identities."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from statistics import median
import threading


DEFAULTS = {
    "apex": dict(mode="full", before=5, after=3, merge=True, safe=True, learn=False),
    "r6": dict(mode="highlights", before=4, after=1.5, merge=True, safe=False, learn=False),
}
LIMITS = {"before": 20, "after": 15}
WINDOW = 12
MIN_SAMPLES = 3


def validate(profile):
    if (not isinstance(profile, dict) or profile.keys() != DEFAULTS["apex"].keys()
            or profile["mode"] not in ("full", "highlights", "clutch")
            or any(type(profile[k]) is not bool for k in ("merge", "safe", "learn"))
            or any(type(profile[k]) not in (int, float) or not 0 <= profile[k] <= limit
                   for k, limit in LIMITS.items())):
        raise ValueError("请检查剪辑偏好中的模式和时间。")
    return {**profile, **{k: round(profile[k], 2) for k in LIMITS}}


def empty():
    return {k: [] for k in LIMITS}


class CutProfiles:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "cut-profiles.json"
        self.lock = threading.RLock()
        self.values = deepcopy(DEFAULTS)
        self.history = {game: empty() for game in DEFAULTS}
        try:
            if self.path.stat().st_size > 32768:
                return
            data = json.loads(self.path.read_text("utf-8"))
            for game in DEFAULTS:
                if not isinstance(data, dict) or not isinstance(data.get(game), dict):
                    continue
                try:
                    self.values[game] = validate(data[game].get("profile"))
                except ValueError:
                    continue
                samples = data[game].get("samples")
                if self.values[game]["learn"] and isinstance(samples, dict):
                    for key, limit in LIMITS.items():
                        items = samples.get(key)
                        if isinstance(items, list) and all(type(n) in (int, float) and 0 <= n <= limit
                                                          for n in items):
                            self.history[game][key] = items[-WINDOW:]
        except (OSError, ValueError, RecursionError):
            pass

    def _save(self, game, profile, samples):
        data = {key: dict(profile=self.values[key], samples=self.history[key]) for key in DEFAULTS}
        data[game] = dict(profile=profile, samples=samples)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        tmp.replace(self.path)
        self.values[game], self.history[game] = profile, samples

    def effective(self, game, overrides=None):
        with self.lock:
            result = self.values[game].copy()
            for key, items in self.history[game].items():
                if result["learn"] and len(items) >= MIN_SAMPLES:
                    result[key] = round(median(items), 2)
            if overrides:
                result.update({k: overrides[k] for k in ("before", "after", "mode") if k in overrides})
            result = validate(result)
            result.pop("learn")
            return result

    def status(self):
        with self.lock:
            return {game: dict(profile=self.values[game].copy(), effective=self.effective(game),
                               defaults=DEFAULTS[game].copy(),
                               count={k: len(v) for k, v in self.history[game].items()})
                    for game in DEFAULTS}

    def configure(self, body):
        game = body.get("game")
        if (game not in ("apex", "r6") or set(body) - {"game", "profile", "forget"}
                or type(body.get("forget", False)) is not bool):
            raise ValueError("无效的剪辑偏好。")
        profile = validate(body.get("profile"))
        with self.lock:
            samples = deepcopy(self.history[game])
            if (body.get("forget") or not profile["learn"] or
                    any(self.values[game][k] != profile[k] for k in ("mode", "merge", "safe"))):
                samples = empty()
            for key in LIMITS:
                if profile[key] != self.values[game][key]:
                    samples[key] = []
            self._save(game, profile, samples)
            return self.status()

    def observe(self, game, duration, options):
        """Accept small adjustments of a continuous suggestion only after successful export."""
        basis = options.get("adjustedFrom")
        if (not isinstance(basis, dict) or options.get("ranges") or not duration or
                any(type(basis.get(k)) not in (int, float) for k in ("start", "end")) or
                not 0 <= basis["start"] < basis["end"] <= duration + .01):
            return
        with self.lock:
            profile = self.values[game]
            current = self.effective(game)
            if not profile["learn"] or basis.get("profile") != current:
                return
            start, end = options["start"], options["end"]
            if not 0 <= start < end <= duration + .01:
                return
            # Large shifts imply a different play. Clipped edges have unknown padding.
            shifts = {"before": basis["start"] - start, "after": end - basis["end"]}
            if (min(end, basis["end"]) <= max(start, basis["start"]) or
                    max(abs(delta) for delta in shifts.values()) > 5):
                return
            samples = deepcopy(self.history[game])
            for key, delta in shifts.items():
                if abs(delta) < .05:
                    continue
                if (key == "before" and min(start, basis["start"]) < .01 or
                        key == "after" and max(end, basis["end"]) >= duration - .01):
                    continue
                target = round(current[key] + delta, 2)
                if 0 <= target <= LIMITS[key]:
                    samples[key] = (samples[key] + [target])[-WINDOW:]
            if samples != self.history[game]:
                self._save(game, profile, samples)
