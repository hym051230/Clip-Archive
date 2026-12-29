"""Per-game preferences with local timing, correction and selection learning."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from statistics import median
import threading

import correction_learning as learning


DEFAULTS = {
    "apex": dict(mode="full", before=5, after=3, merge=True, safe=True, learn=False),
    "r6": dict(mode="highlights", before=4, after=1.5, merge=True, safe=False, learn=False),
}
LIMITS = {"before": 20, "after": 15}
WINDOW = 12
MIN_SAMPLES = 3
SCENES = {"apex": ("duel", "streak", "extended"), "r6": ("duel", "streak", "clutch")}
# Shared names for the review filters and the preference categories.
FEATURE_TAGS = {
    "headshot": {"爆头", "headshot", "hs"},
    "wallbang": {"穿墙", "穿墙候选", "穿透", "wallbang", "penetration", "possible wallbang"},
    "clutch": {"残局", "翻盘", "残血反杀", "clutch", "low health clutch"},
    "wipe": {"团灭", "团灭候选", "灭队", "squad wipe", "possible squad wipe"},
    "ace": {"ace", "ace 候选", "possible ace", "五杀"},
    "close": {"贴脸秒人", "贴脸", "close range"},
    "streak": {"连杀", "快速连杀", "kill streak", "rapid streak"},
}
# Only built-in gameplay categories may be written to the preference file.
# A custom tag, filename, clip ID or player name must never become a key.
_ACTIONS = {
    "apex": {
        "headshot": FEATURE_TAGS["headshot"],
        "wipe": FEATURE_TAGS["wipe"],
        "close": FEATURE_TAGS["close"] | {"close"},
        "push": ("前压", "push"),
        "armor": ("破甲", "armor break"),
        "comeback": FEATURE_TAGS["clutch"] | {"comeback"},
        "longFight": ("多阶段交战",),
    },
    "r6": {
        "headshot": FEATURE_TAGS["headshot"],
        "wallbang": FEATURE_TAGS["wallbang"],
        "longshot": ("远距候选", "longshot"),
        "preaim": ("预瞄候选", "preaim"),
        "ace": FEATURE_TAGS["ace"],
        "lastStand": FEATURE_TAGS["clutch"] | {f"1v{i}{suffix}" for i in range(1, 6)
                                             for suffix in ("", " 翻盘", " clutch")},
    },
}


def _categories(game, scene, tags):
    # A rejected wallbang should not also demote every ordinary duel.
    if not isinstance(tags, (list, tuple, set)):
        tags = ()
    labels = {t.casefold().replace("-", " ").replace("_", " ") for t in tags if isinstance(t, str)}
    actions = [key for key, aliases in _ACTIONS[game].items() if not labels.isdisjoint(aliases)]
    return actions or ([scene] if scene in SCENES[game] else [])


def _score(votes):
    # True means kept. An acceptance offsets a rejection, even after the
    # adjustment has saturated. Never promote a clip over its base rating.
    excess = len(votes) - 2 * sum(votes)
    return -min(8, max(0, excess - MIN_SAMPLES + 1) * 2)


def _read_selection(game, raw=None):
    state = dict(enabled=False, votes={})
    if not isinstance(raw, dict):
        return state
    state["enabled"] = raw.get("enabled") is True
    votes = raw.get("votes")
    if isinstance(votes, dict):
        for key in (*SCENES[game], *_ACTIONS[game]):
            rows = votes.get(key)
            if isinstance(rows, list) and rows and all(type(value) is bool for value in rows):
                state["votes"][key] = rows[-WINDOW:]
    return state


def padding(profile, scene):
    """Use the scene's handles before the planner enforces round and safety limits."""
    return {key: profile.get("scenes", {}).get(scene, {}).get(key, profile[key]) for key in LIMITS}


def corrected_padding_profile(profile, clip):
    """Apply source-specific extensions after the existing per-scene estimates."""
    if not profile or "corrections" not in profile:
        return profile
    active = profile["corrections"].get(clip.get("source"), {})
    result = {k: v for k, v in profile.items() if k != "corrections"}
    if not any(k in active for k in LIMITS):
        return result
    result["scenes"] = deepcopy(profile["scenes"])
    for scene, learned in result["scenes"].items():
        base = padding(profile, scene)
        for key, limit in LIMITS.items():
            if key in active:
                learned[key] = min(limit, round(base[key] + active[key], 2))
    return result


def personalize(profile, clip, events, *, automatic=False):
    """Adjust future suggestions only. Never change an event time or kill credit."""
    if not profile or "corrections" not in profile:
        return profile, events, []
    active = profile["corrections"].get(clip.get("source"), {})
    result = corrected_padding_profile(profile, clip)
    notes = []
    if result.get("scenes") != profile.get("scenes"):
        notes.append("已根据本机时间轴纠错延长交战留时。")
    if (active.get("discount") and not isinstance(clip.get("eventEdits"), list)
            and any(learning.weak(e) for e in events)):
        # Credited events are deliberately invariant across preview and export.
        events = [dict(e, score=max(0., round(e["score"] - active["discount"], 3)))
                  if learning.weak(e) else e for e in events]
        notes.append("已根据本机纠错降低弱画面提示的可信度。")
    return result, events, notes


def _estimate(samples):
    if len(samples) < MIN_SAMPLES:
        return None
    center = median(samples)
    # Widely scattered trims are not a preference. A stable majority can
    # still outweigh one unusual export, without letting it shift the cut.
    if sum(abs(x - center) <= 1 for x in samples) * 5 < len(samples) * 3:
        return None
    return round(center, 2)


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


def _read_samples(raw):
    result = empty()
    if isinstance(raw, dict):
        for key, limit in LIMITS.items():
            items = raw.get(key)
            if isinstance(items, list) and all(type(n) in (int, float) and 0 <= n <= limit for n in items):
                result[key] = items[-WINDOW:]
    return result


class CutProfiles:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "cut-profiles.json"
        self.lock = threading.RLock()
        self.values = deepcopy(DEFAULTS)
        self.history = {game: empty() for game in DEFAULTS}
        self.scenes = {g: {s: empty() for s in SCENES[g]} for g in DEFAULTS}
        self.selection = {game: _read_selection(game) for game in DEFAULTS}
        self.corrections = {game: [] for game in DEFAULTS}
        self._actions = {game: [] for game in DEFAULTS}
        # Never persist recording IDs. Bound repeat-export suppression to this session.
        self.recent = {game: [] for game in DEFAULTS}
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
                self.selection[game] = _read_selection(game, data[game].get("selection"))
                if self.values[game]["learn"]:
                    self.corrections[game] = learning.read(
                        data[game].get("corrections"), SCENES[game], LIMITS)
                    self.history[game] = _read_samples(data[game].get("samples"))
                    scenes = data[game].get("scenes")
                    if isinstance(scenes, dict):
                        self.scenes[game] = {s: _read_samples(scenes.get(s)) for s in SCENES[game]}
        except (OSError, ValueError, RecursionError):
            pass

    def _save(self, game=None, profile=None, samples=None, scenes=None, *, selection=None, records=None):
        if selection is None:
            selection = self.selection
        data = {key: dict(profile=self.values[key], samples=self.history[key], scenes=self.scenes[key],
                          selection=selection[key], corrections=self.corrections[key])
                for key in DEFAULTS}
        if game is not None:
            data[game].update(profile=profile, samples=samples, scenes=scenes)
            if records is not None:
                data[game]["corrections"] = records[-learning.LOG_SIZE:]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        tmp.replace(self.path)
        self.selection = selection
        if game is not None:
            self.values[game], self.history[game] = profile, samples
            self.scenes[game] = scenes
            self.corrections[game] = data[game]["corrections"]

    def preference(self, game, scene, tags=()):
        """Return a small rating adjustment within the same kill/damage tier."""
        with self.lock:
            if game not in DEFAULTS or not self.selection[game]["enabled"]:
                return 0
            votes = self.selection[game]["votes"]
            return min((_score(votes.get(k, [])) for k in _categories(game, scene, tags)), default=0)

    def feedback(self, items):
        """Record only reviewed decisions after a project has been saved.

        One vote per game and category per project. A large reel cannot train
        the model in one go. An even split tells us nothing about preference.
        """
        with self.lock:
            balances = {}
            for item in items:
                game, kept = item.get("game"), item.get("selected")
                if (game not in ("apex", "r6") or type(kept) is not bool
                        or not self.selection[game]["enabled"]):
                    continue
                for key in _categories(game, item.get("scene"), item.get("tags")):
                    ref = game, key
                    balances[ref] = balances.get(ref, 0) + (1 if kept else -1)
            if not any(balances.values()):
                return
            updated = deepcopy(self.selection)
            for (game, key), balance in balances.items():
                if balance:
                    votes = updated[game]["votes"]
                    votes[key] = (votes.get(key, []) + [balance > 0])[-WINDOW:]
            self._save(selection=updated)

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

    def planner(self, game, overrides=None):
        """A manual change or a comparison with the base style takes priority."""
        with self.lock:
            profile = self.effective(game, overrides)
            if (self.values[game]["learn"] and profile == self.effective(game)
                    and (not overrides or overrides.get("personalize", True) is True)):
                profile["scenes"] = {
                    scene: {k: estimate for k, seq in history.items()
                            if (estimate := _estimate(seq)) is not None}
                    for scene, history in self.scenes[game].items()
                }
                if active := learning.rules(self.corrections[game]):
                    profile["corrections"] = active
            return profile

    def _scene_status(self, game):
        active = self.planner(game)
        return {s: dict(count={k: len(seq) for k, seq in history.items()},
                        learned=list(active.get("scenes", {}).get(s, {})), effective=padding(active, s))
                for s, history in self.scenes[game].items()}

    def _selection_status(self, game):
        state = self.selection[game]
        weights = {key: dict(kept=sum(row), removed=len(row) - sum(row), score=_score(row))
                   for key, row in state["votes"].items()}
        return dict(enabled=state["enabled"], weights=weights)

    def status(self):
        with self.lock:
            return {game: dict(profile=self.values[game].copy(), effective=self.effective(game),
                               defaults=DEFAULTS[game].copy(),
                               scenes=self._scene_status(game),
                               selection=self._selection_status(game),
                               corrections=dict(records=deepcopy(self.corrections[game]),
                                                rules=learning.rules(self.corrections[game])),
                               count={k: len(v) for k, v in self.history[game].items()})
                    for game in DEFAULTS}

    def configure(self, body):
        game = body.get("game")
        flags = ("forget", "learnSelection", "forgetSelection", "undoCorrection", "forgetCorrections")
        if (game not in ("apex", "r6") or set(body) - {"game", "profile", "resetScenes", "expectedCorrections", *flags}
                or not isinstance(body.get("resetScenes", []), list)
                or any(s not in SCENES[game] for s in body.get("resetScenes", []))
                or any(type(body.get(k, False)) is not bool for k in flags)):
            raise ValueError("无效的剪辑偏好。")
        profile = validate(body.get("profile"))
        with self.lock:
            samples = deepcopy(self.history[game])
            scenes = deepcopy(self.scenes[game])
            records = list(self.corrections[game])
            if "expectedCorrections" in body and body["expectedCorrections"] != records:
                raise ValueError("学习记录已变化，请重新打开剪辑偏好。")
            if body.get("undoCorrection") and records and not body.get("forgetCorrections"):
                learning.undo_trim(records.pop(), scenes, LIMITS)
            if body.get("forgetCorrections") or not profile["learn"]:
                records = [r for r in records if r["action"] == "trim"]
            for scene in body.get("resetScenes", []):
                scenes[scene] = empty()
            if (body.get("forget") or not profile["learn"] or
                    any(self.values[game][k] != profile[k] for k in ("mode", "merge", "safe"))):
                samples = empty()
                scenes = {s: empty() for s in SCENES[game]}
                records = [r for r in records if r["action"] != "trim"]
            records = [r for r in records if r.get("scene") not in body.get("resetScenes", [])]
            for key in LIMITS:
                if profile[key] != self.values[game][key]:
                    samples[key] = []
                    for history in scenes.values():
                        history[key] = []
                    records = [{name: value for name, value in r.items() if name not in (key, "prior_" + key)}
                               if r["action"] == "trim" else r for r in records]
                    records = [r for r in records if r["action"] != "trim" or any(k in r for k in LIMITS)]
                    records = [r for r in records if r["action"] != "move" or
                               (r["delta"] < 0) != (key == "before")]
            # Pausing selection learning preserves the votes but suspends
            # both ranking and feedback. Trim settings remain independent.
            updated = deepcopy(self.selection)
            if "learnSelection" in body:
                updated[game]["enabled"] = body["learnSelection"]
            if body.get("forgetSelection"):
                updated[game]["votes"].clear()
            timing_changed = (profile != self.values[game] or body.get("forget") or body.get("resetScenes"))
            self._save(game, profile, samples, scenes, selection=updated, records=records)
            if body.get("forgetCorrections") or not profile["learn"]:
                self._actions[game].clear()
            if timing_changed or body.get("undoCorrection"):
                self.recent[game].clear()
            return self.status()

    def correct(self, clip, previous, revised, *, target=None, history=None):
        """Called after a successful timeline save, never on preview or rescan."""
        game, source = clip.get("game"), clip.get("source")
        if game not in ("apex", "r6") or source not in learning.SOURCES or not clip.get("id"):
            return
        with self.lock:
            if not self.values[game]["learn"]:
                return
            actions = self._actions[game]
            records = list(self.corrections[game])
            key = (clip["id"], clip.get("mtime"))
            start = learning.signature(clip, clip.get("eventEdits"))
            end = learning.signature(clip, revised)
            if history in ("undo", "redo"):
                undo = history == "undo"
                match = (end, start) if undo else (start, end)
                action = next((a for a in reversed(actions) if a["clip"] == key and
                               a["pair"] == match and a["active"] == undo), None)
                if action is None:
                    return
                row = action["row"]
                if undo:
                    if not any(r is row for r in records):
                        return
                    records = [r for r in records if r is not row]
                else:
                    records.append(row)
            else:
                if history is not None or start == end:
                    return
                row = learning.change(source, previous, revised, target)
                if not row:
                    return
                # Repeated fiddling with one recording is not independent
                # evidence. Keep the deduplication key in this session only.
                if any(a["clip"] == key and a["active"] and a["row"]["action"] == row["action"]
                       and any(r is a["row"] for r in records) for a in actions):
                    return
                records.append(row)
            self._save(game, self.values[game], self.history[game], self.scenes[game], records=records)
            if history:
                action["active"] = not undo
            else:
                actions.append(dict(clip=key, pair=(start, end), active=True, row=row))
                del actions[:-64]

    def observe(self, game, duration, options, *, play=None, source=None):
        """Accept small adjustments of a continuous suggestion only after successful export."""
        basis = options.get("adjustedFrom")
        if (not isinstance(basis, dict) or options.get("ranges") or not duration or
                any(type(basis.get(k)) not in (int, float) for k in ("start", "end")) or
                not 0 <= basis["start"] < basis["end"] <= duration + .01):
            return
        with self.lock:
            profile = self.values[game]
            scene = basis.get("scene")
            if not profile["learn"] or basis.get("profile") != self.effective(game):
                return
            current = self.effective(game)
            row = dict(action="trim", scene=scene, source=source)
            if scene is not None:
                if scene not in SCENES[game] or play is None or play in self.recent[game]:
                    return
                plan = self.planner(game)
                current = padding(plan, scene)
                adjusted = corrected_padding_profile(plan, {"source": source})
                if basis.get("padding") != padding(adjusted, scene):
                    return
            start, end = options["start"], options["end"]
            if not 0 <= start < end <= duration + .01:
                return
            # Large shifts imply a different play. Clipped edges have unknown padding.
            shifts = {"before": basis["start"] - start, "after": end - basis["end"]}
            if (min(end, basis["end"]) <= max(start, basis["start"]) or
                    max(abs(delta) for delta in shifts.values()) > 5):
                return
            old = self.scenes[game][scene] if scene is not None else self.history[game]
            samples = deepcopy(old)
            for key, delta in shifts.items():
                if abs(delta) < .05:
                    continue
                if (key == "before" and min(start, basis["start"]) < .01 or
                        key == "after" and max(end, basis["end"]) >= duration - .01):
                    continue
                target = round(current[key] + delta, 2)
                if 0 <= target <= LIMITS[key]:
                    row[key] = target
                    if len(samples[key]) == WINDOW:
                        row["prior_" + key] = samples[key][0]
                    samples[key] = (samples[key] + [target])[-WINDOW:]
            if samples != old:
                if scene is None:
                    self._save(game, profile, samples, self.scenes[game])
                else:
                    records = self.corrections[game] + [row] if source in learning.SOURCES else None
                    self._save(game, profile, self.history[game], {**self.scenes[game], scene: samples},
                               records=records)
                    self.recent[game] = (self.recent[game] + [play])[-64:]
