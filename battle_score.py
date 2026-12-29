"""Clip-wide highlight ranking. Credit confidence is separate from the score."""
import json
import os
import threading
from pathlib import Path

from credits import credited, reconcile


DEFAULTS = {
    "apex": dict(kills=30, damage=20, wipe=20, clutch=15, streak=10, technique=5),
    "r6": dict(kills=35, ace=20, clutch=25, streak=10, technique=10),
}


def _weights(game, values):
    if (not isinstance(game, str) or game not in DEFAULTS or not isinstance(values, dict)
            or values.keys() != DEFAULTS[game].keys()
            or any(type(n) is not int or not 0 <= n <= 100 for n in values.values())
            or not sum(values.values())):
        raise ValueError("请设置有效的评分权重，至少保留一项。")
    return {key: values[key] for key in DEFAULTS[game]}


class ScoreWeights:
    def __init__(self, folder):
        self.path = Path(folder) / "battle-weights.json"
        self.lock = threading.Lock()
        self.games = DEFAULTS.copy()
        try:
            data = json.loads(self.path.read_text("utf8"))
            if isinstance(data, dict):
                for game in DEFAULTS:
                    try:
                        self.games[game] = _weights(game, data.get(game))
                    except ValueError:
                        pass
        except (OSError, ValueError):
            pass
        self.stamp = self._stamp()

    def _stamp(self):
        return bytes(n for values in self.games.values() for n in values.values())

    def status(self):
        return dict(games=self.games, defaults=DEFAULTS)

    def configure(self, body):
        if not isinstance(body, dict) or set(body) != {"game", "weights"}:
            raise ValueError("评分设置无效。")
        game = body["game"]
        weights = _weights(game, body["weights"])
        with self.lock:
            data = {**self.games, game: weights}
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, separators=(",", ":")), "utf8")
            os.replace(temp, self.path)
            self.games = data
            self.stamp = self._stamp()


def score(clip, analysis, weights, events=None):
    """Award points from the whole recording, never from the match's starting totals."""
    if events is None:
        events, _ = reconcile(clip, (analysis or {}).get("events", []))
    hits = credited(clip, events)
    points = dict.fromkeys(weights, 0)
    result = dict(weights=weights, components=points, confidence="none", rating=None)
    if not hits:
        return result

    verified = sum(bool(e.get("personalRP") or e.get("personalFeed") or e.get("verifiedFeed")
                        or e["origin"] == "both") for e in hits)
    result["confidence"] = ("manual" if hits[0]["origin"] == "manual" else
                            "confirmed" if verified == len(hits) else "mixed" if verified else "review")
    apex = clip["game"] == "apex"
    tags = set(clip.get("automaticTags", ()))
    # Streaks cannot cross round boundaries. Independent same-tick victims
    # still count, even though no wall-clock time separates them.
    peak = run = 0
    previous = None
    accepted = {id(e) for e in hits}
    for event in events:
        if event["kind"] in ("death", "round_end", "victory", "squad_wipe", "win", "loss"):
            previous = None
        elif id(event) in accepted:
            run = run + 1 if previous is not None and event["t"]-previous <= 8 else 1
            previous = event["t"]
            peak = max(run, peak)
    values = dict(kills=min(1., len(hits) / (3 if apex else 5)),
                  streak=min(1., max(0, peak-1) / 2))
    if apex:
        delta = clip.get("damageDelta")
        values["damage"] = min(1., max(0., delta) / 600) if type(delta) in (int, float) else 0
        values["wipe"] = int(any(e["kind"] == "squad_wipe" and (
            e.get("verifiedWipe") or e["origin"] == "manual") for e in events))
        values["clutch"] = int("残血反杀" in tags)
        values["technique"] = min(1., len(tags & {"贴脸秒人", "换枪", "前压", "持续交火", "多阶段交战"}) / 2)
    else:
        values["ace"] = 1 if "ACE" in tags else .75 if "ACE 候选" in tags else 0
        values["clutch"] = max((.6 + .08*n for n in range(1, 6) if f"1v{n} 翻盘" in tags), default=0.)
        if "拆弹反杀" in tags:
            values["clutch"] = 1.
        values["technique"] = min(1., len(tags & {"爆头", "穿墙候选", "远距候选", "预瞄候选", "移动接敌"}) / 2)
    total = sum(weights.values())
    raw = {key: 100 * weights[key] * values[key] / total for key in weights}
    result["rating"] = round(sum(raw.values()))
    # Largest remainder allocation makes the displayed contributions add up.
    points.update({k: int(v) for k, v in raw.items()})
    order = sorted(raw, key=lambda k: raw[k]-points[k], reverse=True)
    for key in order[:result["rating"] - sum(points.values())]:
        points[key] += 1
    return result
