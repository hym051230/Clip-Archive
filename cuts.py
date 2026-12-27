"""Plan highlights from accepted, clip-relative evidence."""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass


_COMBAT = {"damage", "knockdown", "kill", "assist"}
_CONTEXT = {"push", "low_health"}
_BOUNDARY = {"death", "victory", "round_end", "menu"}
_MENU_LEAD = 0.2
_MAX_RANGES = 16
_STREAK_SECONDS = 8.0
_APEX_BREAK = 20.0
_PUSH_BREAK = 32.0
_APEX_LEAD = 2.0
_APEX_FALLBACK = 9.0
_APEX_TAIL = 3.0
_CREDIT_GRACE = 0.5


@dataclass(frozen=True)
class _Event:
    kind: str
    t: float
    score: float
    headshot: bool = False


def _number(value):
    return type(value) in (int, float) and abs(value) <= 2 ** 53


def _accepted(events, duration):
    markers = []
    for item in events:
        if not isinstance(item, dict):
            continue
        kind, t = item.get("kind"), item.get("t")
        if not isinstance(kind, str) or kind not in _COMBAT | _BOUNDARY | _CONTEXT:
            continue
        if not _number(t) or not 0 <= t < duration:
            continue
        score = item.get("score", 0.5 if item.get("origin") == "vision" else 1.0)
        if _number(score) and 0 <= score <= 1:
            markers.append(_Event(kind, float(t), float(score), item.get("headshot") is True))
    # Two credited kills can legitimately arrive in the same game tick.
    # Keep them both and process any round boundary at that tick last.
    return sorted(markers, key=lambda e: (e.t, e.kind in _BOUNDARY))


def _sustained_damage(group):
    """Ignore duplicate timestamps and isolated hits many seconds apart."""
    first = None
    for event in group:
        if event.kind != "damage":
            continue
        if first is None or event.t - first > 5:
            first = event.t
        elif event.t - first >= .25:
            return True
    return False


def _rate(group, context):
    """Rank the action separately from the confidence in its detection."""
    counts = Counter(e.kind for e in group)
    kills = [e.t for e in group if e.kind == "kill"]
    tags = []
    if kills:
        points = 46 + min(24, 10 * (len(kills) - 1))
        gaps = [b - a for a, b in zip(kills, kills[1:])]
        if any(0 < gap <= 3 for gap in gaps):
            points += 20
            tags.append("快速连杀")
        elif gaps and min(gaps) <= _STREAK_SECONDS:
            points += 12
            tags.append("连杀")
        else:
            tags.append("多次击杀" if gaps else "击杀")
    else:
        points = 24 if counts["knockdown"] else 15
    if any(e.kind == "kill" and e.headshot for e in group):
        points += 12
        tags.append("爆头")
    if counts["knockdown"]:
        points += min(18, 8 * counts["knockdown"])
        tags.append("多次击倒" if counts["knockdown"] > 1 else "击倒")
    if _sustained_damage(group):
        points += 5
        tags.append("连续命中")
    if counts["assist"] and not tags:
        tags.append("助攻")
    cues = {e.kind for e in context}
    if "push" in cues:
        points += 7
        tags.append("前压")
    if "low_health" in cues:
        points += 26 if kills or counts["knockdown"] else 8
        tags.append("低血量")
    return min(points, 100), tags


def _compact(group, context, start, end, mode):
    """Keep each contact and its setup. Skip only the silence between windows."""
    if mode == "full":
        return [{"start": start, "end": end}]
    clutch = mode == "clutch"
    windows = []
    previous_kill = None
    for event in group:
        if event.kind in {"kill", "knockdown"}:
            lead = 5 if clutch else 4
        else:
            lead = 1.5 if clutch else 2
        a = max(start, event.t - lead)
        if event.kind == "kill":
            if previous_kill is not None and event.t - previous_kill <= _STREAK_SECONDS:
                a = max(start, min(a, previous_kill))
            previous_kill = event.t
        tail = 2 if event is group[-1] else 1.25
        windows.append((a, min(end, event.t + tail)))
    for cue in context:
        # Preserve a little more of the setup when the HUD shows a close call.
        lead = 2.5 if clutch and cue.kind == "low_health" else 1
        windows.append((max(start, cue.t - lead), min(end, cue.t + 1.5)))
    spans = []
    for a, b in sorted(windows):
        if spans and a - spans[-1]["end"] <= 1.5:
            spans[-1]["end"] = max(spans[-1]["end"], b)
        else:
            spans.append({"start": a, "end": b})
    if len(spans) <= _MAX_RANGES:
        return spans
    # Keeping the largest gaps is equivalent to merging the smallest gaps.
    gaps = [(spans[i]["start"] - spans[i - 1]["end"], i) for i in range(1, len(spans))]
    breaks = sorted(i for _, i in sorted(gaps, reverse=True)[:_MAX_RANGES - 1])
    return [{"start": spans[a]["start"], "end": spans[b - 1]["end"]}
            for a, b in zip([0] + breaks, breaks + [len(spans)])]


def _segment(group, start, end, reason, context=(), mode="full"):
    ranges = _compact(group, context, start, end, mode)
    rating, tags = _rate(group, context)
    return {
        "start": ranges[0]["start"],
        "end": ranges[-1]["end"],
        "kills": sum(e.kind == "kill" for e in group),
        "reason": reason,
        "score": round(sum(e.score for e in group) / len(group), 3),
        "rating": rating,
        "tags": tags,
        "ranges": ranges,
    }


def _limit(boundary, last):
    if boundary.kind == "menu":
        # Avoid the first frames of the transition without trimming the kill.
        return min(boundary.t, max(last + .1, boundary.t - _MENU_LEAD))
    return boundary.t


def _siege(duration, events, before, after):
    result, group = [], []
    floor = 0.0

    def finish(limit):
        if not group:
            return
        start = max(floor, group[0].t - before)
        end = min(limit, group[-1].t + after)
        reason = f"{len(group)} 连杀" if len(group) > 1 else "单次击杀"
        if end > start:
            result.append(_segment(group, start, end, reason))
        group.clear()

    for event in events:
        if event.kind in _BOUNDARY:
            if group:
                # A final victory banner belongs to the play. Keep the chosen
                # tail unless another round or an intervening menu follows.
                finish(duration if event.kind == "victory" and event is events[-1]
                       else _limit(event, group[-1].t))
            floor = event.t
        elif event.kind == "kill":
            # Measure from the previous kill, not the start of a streak.
            if group and event.t - group[-1].t > _STREAK_SECONDS:
                finish(duration)
            group.append(event)
    finish(duration)
    return result


def _apex_reason(group):
    counts = Counter(e.kind for e in group)
    labels = [
        f"{counts[kind]} {label}" for kind, label in
        (("knockdown", "击倒"), ("kill", "击杀"), ("assist", "助攻")) if counts[kind]
    ]
    if not labels:
        # A lone hit without a fight outcome is insufficient for a highlight.
        return "连续命中" if _sustained_damage(group) else ""
    labels.insert(0, "首次命中" if group[0].kind == "damage" else "缺少起手命中信号")
    return " · ".join(labels)


def _apex(duration, events, mode):
    result = []
    group = []
    floor = 0.0
    context = [e for e in events if e.kind in _CONTEXT]
    times = [e.t for e in context]
    pushes = [e.t for e in context if e.kind == "push"]
    events = [e for e in events if e.kind not in _CONTEXT]

    def finish(limit):
        if not group:
            return
        reason = _apex_reason(group)
        if reason:
            lead = _APEX_LEAD if group[0].kind == "damage" else _APEX_FALLBACK
            start = max(floor, group[0].t - lead)
            end = min(limit, group[-1].t + _APEX_TAIL)
            if end > start:
                # A low-health warning after the final hit cannot explain that fight.
                cues = context[bisect_left(times, start):bisect_right(times, group[-1].t)]
                result.append(_segment(group, start, end, reason, cues, mode))
        group.clear()

    def contact(e):
        # Follow successive contacts back to the earliest hit, including
        # repositioning pauses. Use extra context if the first hit is unknown.
        if group and e.t - group[-1].t > _APEX_BREAK:
            last = group[-1].t
            # Movement alone cannot start a clip or extend it indefinitely.
            pushing = bisect_right(pushes, last) < bisect_left(pushes, e.t)
            if not pushing or e.t - last > _PUSH_BREAK:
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
        limit = _limit(e, group[-1].t) if group else e.t
        if e.kind == "victory":
            while (i < len(events) and events[i].kind in {"kill", "assist"}
                   and events[i].t - e.t <= _CREDIT_GRACE):
                contact(events[i])
                i += 1
                limit = _limit(events[i], group[-1].t) if i < len(events) else duration
        finish(limit)
        floor = max(e.t, result[-1]["end"] if result else 0.0)
    finish(duration)
    if mode == "clutch":
        result.sort(key=lambda cut: -cut["rating"])
    return result


def plan(game: str, duration: float, events: list[dict],
         before: float = 4, after: float = 1.5, mode: str = "full") -> list[dict]:
    """Return proposed ranges. The caller reconciles recorder and vision hits."""
    if not _number(duration) or duration <= 0 or game not in ("r6", "apex"):
        return []
    if mode not in ("full", "highlights", "clutch"):
        raise ValueError("请选择完整交战、精彩瞬间或极限操作。")
    if game == "apex":
        # Opening the map during a push or revive is part of the play. Read
        # both new typed cues and the ones cached by the v0.2.0 detector.
        markers = _accepted((e for e in (events or []) if not (
            isinstance(e, dict) and e.get("kind") == "menu"
            and (e.get("panel") == "map" or e.get("reason") == "地图面板")
        )), duration)
        return _apex(float(duration), markers, mode)
    markers = _accepted(events or [], duration)
    if not _number(before) or not _number(after):
        raise ValueError("请输入有效的前后保留时间。")
    before = min(5.0, max(3.0, float(before)))
    after = min(2.0, max(1.0, float(after)))
    return _siege(float(duration), markers, before, after)
