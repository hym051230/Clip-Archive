"""Build chronological cut suggestions from accepted, clip-relative evidence."""

from collections import Counter
from dataclasses import dataclass


_COMBAT = {"damage", "knockdown", "kill", "assist"}
_BOUNDARY = {"death", "victory"}
_R6_CHAIN = 8.0
_APEX_BREAK = 20.0
_APEX_LEAD = 2.0
_APEX_FALLBACK = 9.0
_APEX_TAIL = 3.0
_CREDIT_GRACE = 0.5


@dataclass(frozen=True)
class _Event:
    kind: str
    t: float
    score: float


def _number(value):
    return type(value) in (int, float) and abs(value) <= 2 ** 53


def _accepted(events, duration):
    markers = []
    for item in events:
        if not isinstance(item, dict):
            continue
        kind, t = item.get("kind"), item.get("t")
        if not isinstance(kind, str) or kind not in _COMBAT | _BOUNDARY:
            continue
        if not _number(t) or not 0 <= t < duration:
            continue
        score = item.get("score", 0.5 if item.get("origin") == "vision" else 1.0)
        if _number(score) and 0 <= score <= 1:
            markers.append(_Event(kind, float(t), float(score)))
    # Two credited kills can legitimately arrive in the same game tick.
    # Keep them both and process any round boundary at that tick last.
    return sorted(markers, key=lambda e: (e.t, e.kind in _BOUNDARY))


def _segment(group, start, end, reason):
    return {
        "start": start,
        "end": end,
        "kills": sum(e.kind == "kill" for e in group),
        "reason": reason,
        "score": round(sum(e.score for e in group) / len(group), 3),
    }


def _siege(duration, events, before, after):
    groups = []
    for hit in events:
        if hit.kind != "kill":
            continue
        # Compare to the previous kill, not the first one in a streak.
        if not groups or hit.t - groups[-1][-1].t > max(_R6_CHAIN, before + after):
            groups.append([])
        groups[-1].append(hit)
    return [
        _segment(group, max(0.0, group[0].t - before), min(duration, group[-1].t + after),
                 f"{len(group)} 连杀" if len(group) > 1 else "单次击杀")
        for group in groups
    ]


def _apex_reason(group):
    counts = Counter(e.kind for e in group)
    labels = [
        f"{counts[kind]} {label}" for kind, label in
        (("knockdown", "击倒"), ("kill", "击杀"), ("assist", "助攻")) if counts[kind]
    ]
    if not labels:
        # A lone hit without a fight outcome is insufficient for a highlight.
        first = group[0].t
        for event in group[1:]:
            if event.t - first > 5:
                first = event.t
            elif event.t - first >= 0.25:
                return "连续命中"
        return ""
    labels.insert(0, "首次命中" if group[0].kind == "damage" else "缺少起手命中信号")
    return " · ".join(labels)


def _apex(duration, events):
    result = []
    group = []
    floor = 0.0

    def finish(limit):
        if not group:
            return
        reason = _apex_reason(group)
        if reason:
            lead = _APEX_LEAD if group[0].kind == "damage" else _APEX_FALLBACK
            start = max(floor, group[0].t - lead)
            end = min(limit, group[-1].t + _APEX_TAIL)
            if end > start:
                result.append(_segment(group, start, end, reason))
        group.clear()

    def contact(e):
        # Follow successive contacts back to the earliest hit, including
        # repositioning pauses. Use extra context if the first hit is unknown.
        if group and e.t - group[-1].t > _APEX_BREAK:
            finish(duration)
        group.append(e)

    i = 0
    while i < len(events):
        e = events[i]
        i += 1
        if e.kind not in _BOUNDARY:
            contact(e)
            continue
        # Outplayed can post victory just before crediting the final kills.
        # Keep their timestamps and tail in this fight, never in the next one.
        limit = e.t
        if e.kind == "victory":
            while (i < len(events) and events[i].kind in {"kill", "assist"}
                   and events[i].t - e.t <= _CREDIT_GRACE):
                contact(events[i])
                i += 1
                limit = events[i].t if i < len(events) else duration
        finish(limit)
        floor = max(e.t, result[-1]["end"] if result else 0.0)
    finish(duration)
    return result


def plan(game: str, duration: float, events: list[dict],
         before: float = 4, after: float = 1.5) -> list[dict]:
    """Return proposed ranges. The caller reconciles recorder and vision hits."""
    if not _number(duration) or duration <= 0 or game not in ("r6", "apex"):
        return []
    markers = _accepted(events or [], duration)
    if game == "apex":
        return _apex(float(duration), markers)
    if not _number(before) or not _number(after):
        raise ValueError("请输入有效的前后保留时间。")
    before = min(5.0, max(3.0, float(before)))
    after = min(2.0, max(1.0, float(after)))
    return _siege(float(duration), markers, before, after)
