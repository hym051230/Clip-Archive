"""Plan highlights from accepted, clip-relative evidence."""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, replace

from cut_profiles import LIMITS, SCENES, padding


_CONTACT = {"damage", "armor_break"}
_COMBAT = _CONTACT | {"knockdown", "kill", "assist"}
_SEQUENCE = {"swap", "heal", "burst"}
_SETUP = {"preaim", "approach"}
_EXCHANGE = {"burst", "crossfire"}
_CONTEXT = {"push", "low_health", "reload", "reposition"} | _SEQUENCE | _EXCHANGE
_BOUNDARY = {"death", "victory", "round_end", "menu", "squad_wipe", "win", "loss"}
_BONUS = {"headshot", "penetration", "longshot"}
_OBJECTIVE = {"plant", "defuse"}
_INTEL = _BONUS | {"clutch", "win", "loss"} | _SEQUENCE | _SETUP | _EXCHANGE | _OBJECTIVE
_MENU_LEAD = 0.2
_MAX_RANGES = 16
_STREAK_SECONDS = 8.0
_APEX_BREAK = 20.0
_PUSH_BREAK = 32.0
_TACTICAL_BREAK = 40.0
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
    penetration: bool = False
    longshot: bool = False
    value: int = 0
    origin: str = ""
    end: float = 0.
    verified: bool = False
    defending: bool = False


def _number(value):
    return type(value) in (int, float) and abs(value) <= 2 ** 53


def _accepted(events, duration, overlays=()):
    markers = []
    for item in events:
        if not isinstance(item, dict):
            continue
        kind, t = item.get("kind"), item.get("t")
        if not isinstance(kind, str) or kind not in _COMBAT | _BOUNDARY | _CONTEXT | _INTEL:
            continue
        if not _number(t) or not 0 <= t < duration:
            continue
        score = item.get("score", 0.5 if item.get("origin") == "vision" else 1.0)
        if not _number(score) or not 0 <= score <= 1:
            continue
        if kind in _COMBAT and item.get("origin") in ("audio", "intel"):
            continue
        if kind == "kill" and item.get("origin") == "vision" and score < .75:
            continue
        if kind in _INTEL and score < (.9 if kind in {"clutch", "win", "loss"} | _OBJECTIVE else .8):
            continue
        value = item.get("value")
        if kind == "clutch" and not (type(value) is int and 1 <= value <= 5):
            continue
        end = item.get("end", t)
        if kind in _SETUP | _EXCHANGE and not (_number(end) and t < end <= duration and end - t <= 8):
            continue
        if kind == "crossfire" and ("score" not in item or not .25 <= end - t <= 6):
            continue
        markers.append(_Event(kind, float(t), float(score), item.get("headshot") is True,
                              item.get("penetration") is True, item.get("longshot") is True,
                              value if kind == "clutch" else 0, item.get("origin", ""),
                              float(end) if kind in _SETUP | _EXCHANGE else float(t),
                              item.get("verifiedFeed") is True,
                              item.get("defending") is True))
    # Two credited kills can legitimately arrive in the same game tick.
    # Keep them both and process any round boundary at that tick last.
    markers.sort(key=lambda e: (e.t, e.kind in _BOUNDARY))
    if not any(e.kind == "crossfire" for e in markers):
        return markers
    # Recheck cached cues against the *current* timeline. A flash cannot
    # establish a hit or kill, or carry a setup across a change of round.
    anchors = [e.t for e in markers if (
        (e.kind == "kill" and (e.origin == "both" or e.score >= .92))
        or (e.kind in _CONTACT | {"knockdown"} and e.score >= .82))]
    barriers = sorted([e.t for e in markers if e.kind in _BOUNDARY] + list(overlays))

    def aligned(cue):
        i = bisect_left(barriers, cue.t)
        left = max(cue.t - .35, barriers[i - 1] if i else 0.)
        right = barriers[i] if i < len(barriers) else duration
        if cue.end >= right:
            return False
        pos = bisect_left(anchors, left)
        return pos < len(anchors) and anchors[pos] < right and anchors[pos] <= cue.end + 1.5

    return [e for e in markers if e.kind != "crossfire" or aligned(e)]


def _evidence(events):
    """Keep the first and last anchors and a representative of each phase."""
    ordered = sorted(events, key=lambda e: e.t)
    if len(ordered) > 12:
        chosen = {0, len(ordered) - 1}
        for kinds in ({"map", "menu", "clutch", "win", "squad_wipe", "kill", "crossfire"}, None):
            seen = {ordered[i].kind for i in chosen}
            for i, event in enumerate(ordered):
                if len(chosen) == 12:
                    break
                if event.kind not in seen and (not kinds or event.kind in kinds):
                    chosen.add(i)
                    seen.add(event.kind)
        ordered = [ordered[i] for i in sorted(chosen)]
    return [dict(kind=e.kind, t=e.t, score=e.score, **({"end": e.end} if e.end > e.t else {}))
            for e in ordered]


def _explain(cut, scene, group, cues, *, setup=False, bridge=False, comeback=False, fallback=False):
    decisions = ["manual" if any(e.origin == "manual" for e in group) else
                 "fallback" if fallback else "contact"]
    if setup:
        decisions.append("setup")
    if bridge:
        decisions.append("bridge")
    if cut["kills"] > 1:
        decisions.append("streak")
    if comeback:
        decisions.append("clutch")
    if len(cut["ranges"]) > 1:
        decisions.append("compact")
    cut.update(scene=scene, decisions=decisions, evidence=_evidence([*group, *cues]))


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
    for attr, tag in (("penetration", "穿墙候选"), ("longshot", "远距候选")):
        if any(e.kind == "kill" and getattr(e, attr) for e in group):
            tags.append(tag)
            points += 7
    if counts["armor_break"]:
        tags.append("破甲")
        points += 8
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
        # Timing proxy only. No distance measurement is available in the HUD.
        pushes = [e.t for e in context if e.kind == "push"]
        finishes = [e.t for e in group if e.kind in ("kill", "knockdown")]
        if any(e.kind in _CONTACT
               and bisect_left(pushes, e.t - 3) < bisect_right(pushes, e.t)
               and bisect_left(finishes, e.t) < bisect_right(finishes, e.t + 1.5)
               for e in group):
            tags.append("贴脸秒人")
            points += 6
    if "reload" in cues:
        tags.append("换弹")
    if "reposition" in cues:
        tags.append("拉扯")
    for kind, label in (("swap", "换枪"), ("heal", "恢复生命"), ("burst", "音画吻合"),
                        ("crossfire", "持续交火"),
                        ("preaim", "预瞄候选"), ("approach", "移动接敌")):
        if kind in cues:
            tags.append(label)
    if "low_health" in cues:
        points += 26 if kills or counts["knockdown"] else 8
        tags.append("低血量")
    return min(points, 100), tags


def _compact(group, context, start, end, mode, *, padded=False, links=()):
    """Keep each contact and its setup. Skip only the silence between windows."""
    if mode == "full":
        return [{"start": start, "end": end}]
    clutch = mode == "clutch"
    windows = list(links)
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
        windows.append((start if padded and event is group[0] else a,
                        end if padded and event is group[-1] else min(end, event.t + tail)))
    contacts = [event.t for event in group]
    for cue in context:
        # A long gap can contain ordinary running or reloading. Don't splice
        # it back into a condensed cut unless it flanks a moment of contact.
        if (cue.kind not in {"low_health", "swap", "reposition", "heal"}
                and bisect_left(contacts, cue.t - 6) == bisect_right(contacts, cue.t + 6)):
            continue
        # Preserve a little more of the setup when the HUD shows a close call.
        lead = 2.5 if clutch and cue.kind == "low_health" else 1
        if cue.kind == "heal":
            lead = 5
        tail = 2.5 if cue.kind in {"reload", "swap"} else 1.5
        windows.append((max(start, cue.t - lead), min(end, cue.end + tail)))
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


def _segment(group, start, end, reason, context=(), mode="full", *, padded=False, links=()):
    ranges = _compact(group, context, start, end, mode, padded=padded, links=links)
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


def _handle(start, end, floor, last, duration):
    # Export intervals are half open. Include the picture at a simultaneous
    # kill/result tick and keep at least 100 ms when there is room to do so.
    if end <= last:
        end = min(duration, last + .04)
    return max(floor, min(start, end - .11)), end


def _siege(duration, events, before, after, *, merge=True, mode="highlights", profile=None):
    result, kills, clutch = [], [], None
    floor = 0.0
    # A personal bonus can appear after the result banner. Never turn a bonus
    # into a new kill, or attach it to an earlier round through a later kill.
    bonuses = {key: [] for key in _BONUS}
    for event in events:
        if event.kind in bonuses:
            bonuses[event.kind].append(event.t)
    timeline = [e for e in events if e.kind in _BOUNDARY | {"kill", "clutch"}]
    setup = [e for e in events if e.kind in _SETUP | {"crossfire"}]
    objectives = [e for e in events if e.kind in _OBJECTIVE]
    onsets = [e.t for e in setup]
    stops = [e.t for e in events if e.kind in {"menu", "round_end", "death", "loss"}]
    # The +100 popup can precede the explicit WON or LOST text. The text
    # takes priority, and a generic result alone cannot prove a comeback.
    outcomes = [e.t for e in timeline if e.kind in {"win", "loss"}]

    def explicit(t):
        return bisect_left(outcomes, t - 1.5) < bisect_right(outcomes, t + 1.5)

    timeline = [e for e in timeline if e.kind != "victory" or not explicit(e.t)]
    # A result banner can appear one or two analysis frames before the
    # recorder credits the decisive kill. Move only that boundary, never
    # the actual kill, and never across a death, menu or other round.
    ordered = []
    for event in timeline:
        if (event.kind == "kill" and ordered and ordered[-1].kind in ("victory", "win")
                and event.t - ordered[-1].t <= _CREDIT_GRACE):
            ordered.insert(len(ordered) - 1, event)
        else:
            ordered.append(event)
    timeline = ordered
    starts = [e.t for e in timeline if e.kind == "kill"]
    index = 0

    def lead_in(hit, previous):
        if hit.origin == "manual":
            return []
        nearby = setup[bisect_left(onsets, max(previous, hit.t - 8)):bisect_right(onsets, hit.t + .35)]
        return [e for e in nearby if (
            (e.kind == "crossfire" and hit.t - e.end <= 1.5)
            or (e.kind in _SETUP and hit.t - e.t >= .65 and 0 <= hit.t - e.end <= 1.4))]

    def finish(limit, won=None, outcome=None):
        if not kills:
            return
        # One round only. Five credited kills are an ACE candidate, never
        # proof of a win. Don't join a long unsegmented match into one ACE.
        ace = (merge and len(kills) == 5 and kills[-1].t - kills[0].t <= 180
               and all(e.score >= .75 for e in kills))
        verified_ace = (ace and won is not None and all(
            e.verified or e.origin == "manual" for e in kills))
        # A plant alone is team context. Require the last personal kill,
        # a successful disable and a win in that order, in the same round.
        plant = next((e for e in reversed(objectives) if e.kind == "plant"
                      and max(floor, kills[-1].t - 50) <= e.t <= kills[-1].t
                      and (e.defending or e.origin not in ("vision", "intel"))), None)
        disable = next((e for e in objectives if e.kind == "defuse" and plant and won is not None
                        and kills[-1].t <= e.t <= min(won, kills[-1].t + 15)), None)
        comeback = (merge and won is not None and clutch is not None
                    and 0 <= won - clutch.t <= 180
                    and clutch.t - .4 <= kills[-1].t <= won
                    and sum(hit.t >= clutch.t - .4 for hit in kills) <= clutch.value
                    and any(e.score >= .82 and e.t >= clutch.t - .4 for e in kills))
        groups, setups, bridges = [], [], set()
        streak = (14 if mode == "full" else _STREAK_SECONDS) if merge else .1
        for n, hit in enumerate(kills):
            previous = kills[n - 1] if n else None
            cues = lead_in(hit, previous.t if previous else floor)
            # A short re-peek just beyond the ordinary streak needs both
            # continuous movement/aim and a confirmed exchange at its end.
            bridge = (merge and previous and streak < hit.t - previous.t <= 12
                      and min(previous.score, hit.score) >= .82
                      and any(e.kind in _SETUP and e.t <= previous.t + 4 for e in cues)
                      and any(e.kind == "crossfire" for e in cues))
            if not groups or (hit.t - groups[-1][-1].t > streak and not ace and not bridge
                              and not (comeback and groups[-1][-1].t >= clutch.t - .4)):
                groups.append([])
                setups.append([])
            if bridge:
                bridges.add(len(groups) - 1)
            groups[-1].append(hit)
            setups[-1].append(cues)
        for i, group in enumerate(groups):
            first = group[0]
            final_stand = comeback and i == len(groups) - 1
            retake = disable and i == len(groups) - 1
            scene = "clutch" if ace or final_stand or retake else "streak" if len(group) > 1 else "duel"
            lead, tail = before, after
            if profile:
                handles = padding(profile, scene)
                lead, tail = handles["before"], max(.12, handles["after"])
            start = max(floor, first.t - lead)
            end = min(limit, group[-1].t + tail)
            opening = setups[i][0]
            # For a streak, only the first encounter controls pre-roll.
            # Subsequent setups still explain why the action stayed together.
            if opening and lead > 0:
                setup_start = opening[0].t - .5
                if not any(c.kind in _SETUP for c in opening):
                    # The first visible flash may come well after the approach.
                    setup_start = min(setup_start, start)
                # Compact mode adapts by at most one second. Full mode keeps
                # the entire observed approach and never shortens the lead.
                if mode == "full":
                    start = max(floor, min(start, setup_start))
                else:
                    offset = max(-1., min(1., setup_start - start))
                    start = max(floor, min(first.t - min(1., lead), start + offset))
            if i:
                start = max(start, result[-1]["end"] if result else floor)
            if i + 1 < len(groups):
                # Divide overlapping handles without crediting the next kill
                # twice. Never trim through the time of the hit itself.
                following = groups[i + 1][0].t
                end = min(end, max(group[-1].t + .1, (group[-1].t + following) / 2))
            reason = f"{len(group)} 连杀" if len(group) > 1 else "单次击杀"
            special = []
            if ace:
                special.append("ACE" if verified_ace else "ACE 候选")
            if retake:
                special.append("拆弹反杀")
                end = min(limit, won + tail)
            if final_stand:
                special.append(f"1v{clutch.value} 翻盘")
                # Preserve the change of odds, the entire last-player stand
                # and the outcome even when the final duel took a long time.
                previous = result[-1]["end"] if result else floor
                start = max(floor, previous, min(start, clutch.t - 1))
                end = min(limit, won + tail)
            start, end = _handle(start, end, max(floor, result[-1]["end"] if result else 0.),
                                 group[-1].t, duration)
            if end - start < .1 - 1e-8:
                continue
            if special:
                reason = " · ".join(special)
            cues = [e for batch in setups[i] for e in batch if e.end > start and e.t < end]
            cut = _segment(group, start, end, reason, cues)
            # Keep the round boundary decided here (including late credits).
            # Never infer a whole round just from sharing a recording.
            if merge and len(kills) <= 5 and kills[-1].t - kills[0].t <= 180:
                cut["roundStart"] = kills[0].t
            cut["favoriteCandidate"] = bool(special)
            if special:
                cut["tags"].extend(special)
                cut["rating"] = min(100, cut["rating"] + 32)
            if final_stand:
                cues.extend((clutch, outcome))
            if retake:
                cues.extend((plant, disable))
            adapted = bool(opening and lead and start != max(floor, first.t - lead))
            _explain(cut, scene, group, cues, setup=adapted,
                     bridge=i in bridges, comeback=final_stand)
            result.append(cut)

    for i, event in enumerate(timeline):
        if event.kind == "kill":
            next_hit = starts[index + 1] if index + 1 < len(starts) else duration
            j = bisect_right(stops, event.t)
            if j < len(stops):
                next_hit = min(next_hit, stops[j])
            flags = {}
            if event.origin != "manual":
                for kind, times in bonuses.items():
                    j = bisect_left(times, event.t)
                    if j < len(times) and times[j] < next_hit and times[j] <= event.t + 2.2:
                        flags[kind] = True
            kills.append(replace(event, **flags) if flags else event)
            index += 1
        elif event.kind == "clutch":
            clutch = clutch or event
        else:
            victory = event.kind in {"victory", "win"}
            outcome = event
            if victory and kills and kills[-1].t > event.t:
                event = replace(event, t=kills[-1].t)
            won = event.t if victory and not (event.kind == "victory" and event.origin == "vision") else None
            limit = duration if victory and i == len(timeline) - 1 else (
                _limit(event, kills[-1].t) if kills else event.t)
            if victory and i + 1 < len(timeline):
                upcoming = timeline[i + 1]
                if upcoming.t - event.t > before + after:
                    # Let the winning group's own learned tail fit into the
                    # available space. Reserve the next round's lead-in.
                    limit = upcoming.t - before
            finish(limit, won, outcome)
            floor = max(event.t, result[-1]["end"] if result else 0.)
            clutch, kills = None, []
    finish(duration)
    if mode == "clutch":
        result.sort(key=lambda cut: -cut["rating"])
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
    labels.insert(0, "首次命中" if group[0].kind in _CONTACT else "缺少起手命中信号")
    return " · ".join(labels)


def _tactical_link(left, right, cues):
    """Keep a short reset only when distinct actions explain the time between hits."""
    gap = right.t - left.t
    if not 6 <= gap <= _TACTICAL_BREAK or min(left.score, right.score) < .75:
        return False
    actions = [e for e in cues if e.kind != "low_health" and e.score >= (.7 if e.kind == "push" else .75)]
    kinds = {e.kind for e in actions}
    if not kinds & {"reload", "swap", "heal"} or not kinds & {"push", "reposition", "heal", "crossfire"}:
        return False
    if len(kinds) < 2:
        return False
    # Beyond the usual push window require three phases: weapon handling,
    # recovery or another exchange, and renewed movement. Duplicate detections
    # of the same action cannot keep a match open indefinitely.
    if gap > _PUSH_BREAK and not (kinds & {"reload", "swap"} and kinds & {"heal", "crossfire", "burst"}
                                  and any(e.kind in {"push", "reposition"} and e.t >= right.t - 8
                                          for e in actions)):
        return False
    last = left.t
    for event in actions:
        # Health increases are visible at the end of the heal. Account for
        # the short animation, without inferring a full reset from health alone.
        onset = event.t - (4 if event.kind == "heal" else 0)
        if onset - last > 7.5:
            return False
        last = max(last, event.end)
    return right.t - last <= 7.5


def _apex(duration, events, mode, profile=None):
    result = []
    group = []
    links = []
    floor = 0.0
    context = [e for e in events if e.kind in _CONTEXT]
    times = [e.t for e in context]
    pushes = [e.t for e in context if e.kind == "push" and e.score >= .7]
    movement = [e.t for e in context if e.kind in {"reload", "reposition", "swap", "heal", "burst"}
                and e.score >= .75]
    merge = not profile or profile["merge"]
    events = [e for e in events if e.kind in _BOUNDARY | _COMBAT]

    def finish(limit, wipe=None):
        if not group:
            return
        # A teammate's late shield-break notice while looting should not
        # prolong an otherwise finished fight without any new personal hit.
        if profile and group[-1].kind == "armor_break":
            last = next((i for i in reversed(range(len(group))) if group[i].kind != "armor_break"), None)
            if (last is not None and group[last].kind in {"kill", "assist"}
                    and group[last + 1].t - group[last].t > 5
                    and all(e.origin == "vision" for e in group[last + 1:])):
                del group[last + 1:]
        reason = _apex_reason(group)
        if reason:
            lead = _APEX_LEAD if group[0].kind == "damage" else (
                4 if group[0].kind == "armor_break" else _APEX_FALLBACK)
            first, last = group[0].t, group[-1].t
            counts = Counter(e.kind for e in group)
            scene = ("streak" if max(counts["kill"], counts["knockdown"]) >= 2 else
                     "extended" if last - first >= 12 else "duel")
            tail = _APEX_TAIL
            if profile:
                handles = padding(profile, scene)
                lead, tail = handles["before"], max(.12, handles["after"])
                # Include the attack immediately preceding the damage marker,
                # never use an unrelated loud sound as a new combat event.
                close = context[bisect_left(times, max(floor, first - 7.5)):bisect_right(times, last + .35)]
                for cue in close:
                    if cue.kind not in _EXCHANGE:
                        continue
                    grace = 1.5 if cue.kind == "crossfire" else .9
                    if lead and group[0].t - grace <= cue.end and cue.t <= group[0].t:
                        first = min(first, cue.t)
                    if tail > .12 and cue.t <= group[-1].t + .35 and group[-1].t <= cue.end:
                        last = max(last, min(cue.end, group[-1].t + 1))
            start = max(floor, first - lead)
            end = min(limit, last + tail)
            start, end = _handle(start, end, floor, group[-1].t, duration)
            if end - start >= .1 - 1e-8:
                # A low-health warning after the final hit cannot explain that fight.
                cues = [e for e in context[bisect_left(times, start):bisect_right(times, group[-1].t + .35)]
                        if e.t <= group[-1].t or (e.kind == "crossfire" and e.t < end)]
                kept_links = [pair for pair in links if pair[1] <= group[-1].t]
                cut = _segment(group, start, end, reason, cues, mode, padded=bool(profile), links=kept_links)
                if kept_links:
                    cut["tags"].append("多阶段交战")
                if profile and profile["safe"] and group[0].origin != "manual":
                    reliable = (group[0].kind in _CONTACT and
                                (group[0].score >= .75 or _sustained_damage(group)
                                 or any(c.kind == "burst" and c.t <= group[0].t <= c.end + .9 for c in cues)))
                    # A deliberate split between successive kills can share
                    # the same opening damage, even with safe mode enabled.
                    continuation = (not merge and result and group[0].kind == "kill"
                                    and group[0].t - result[-1]["end"] <= _STREAK_SECONDS
                                    and result[-1]["end"] >= floor)
                    if not reliable and not continuation:
                        cut["uncertain"] = True
                # Simultaneous credits alone don't prove a squad wipe.
                kills = [e.t for e in group if e.kind == "kill"]
                if wipe is not None and kills and -.5 <= wipe.t - kills[-1] <= 3:
                    cues.append(wipe)
                    cut["tags"].append("团灭")
                    cut["rating"] = min(100, cut["rating"] + 14)
                    resolution = max(wipe.t, group[-1].t) + 1.5
                    cut["end"] = cut["ranges"][-1]["end"] = min(limit, max(cut["end"], resolution))
                elif (len(kills) >= 2 and kills[-1] - kills[-2] <= .5
                      and any(e.kind == "knockdown" and 0 <= kills[-1] - e.t <= 8 for e in group)):
                    cut["tags"].append("团灭候选")
                linked = bool(kept_links) or any(b.t - a.t > _APEX_BREAK for a, b in zip(group, group[1:]))
                _explain(cut, scene, group, cues, setup=first < group[0].t,
                         bridge=linked, fallback=group[0].kind not in _CONTACT)
                result.append(cut)
        group.clear()
        links.clear()

    def contact(e):
        nonlocal floor
        # Follow successive contacts back to the earliest hit, including
        # repositioning pauses. Use extra context if the first hit is unknown.
        split = (not merge and group and e.kind != "assist" and e.t - group[-1].t > .1
                 and any(g.kind == "kill" for g in group))
        linked = False
        if group and not split and 6 <= e.t - group[-1].t <= _TACTICAL_BREAK:
            cues = context[bisect_right(times, group[-1].t):bisect_left(times, e.t)]
            linked = _tactical_link(group[-1], e, cues)
        if group and not linked and e.t - group[-1].t > _APEX_BREAK:
            last = group[-1].t
            # Movement alone cannot start a clip or extend it indefinitely.
            pushing = bisect_right(pushes, last) < bisect_left(pushes, e.t)
            # A single reload after a finished fight isn't a bridge. Keep a
            # tactical pause bounded, and require movement near both contacts.
            setup = bisect_left(movement, last)
            resume = bisect_right(movement, e.t) - 1
            active = (setup < resume and movement[setup] <= last + 8
                      and movement[resume] >= e.t - 8)
            if not (pushing or active) or e.t - last > _PUSH_BREAK:
                split = True
        if split:
            last = group[-1].t
            limit = max(last + .1, (last + e.t) / 2) if profile else duration
            finish(limit)
            if profile:
                floor = max(floor, result[-1]["end"] if result else 0.)
        elif linked:
            links.append((group[-1].t, e.t))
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
        if e.kind in {"victory", "squad_wipe"}:
            while (i < len(events) and events[i].kind in {"kill", "assist"}
                   and events[i].t - e.t <= _CREDIT_GRACE):
                contact(events[i])
                i += 1
                limit = _limit(events[i], group[-1].t) if i < len(events) else duration
            if profile and i >= len(events):
                limit = duration
        wipe = None
        if e.kind == "squad_wipe":
            if not group or not any(g.kind == "kill" and -.5 <= e.t - g.t <= 3 for g in group):
                continue
            wipe = e
            limit = _limit(events[i], group[-1].t) if i < len(events) else duration
        finish(limit, wipe)
        floor = max(e.t, result[-1]["end"] if result else 0.0)
    finish(duration)
    if mode == "clutch":
        result.sort(key=lambda cut: -cut["rating"])
    return result


def _preserve(cuts, duration, markers, decision="uncertain", panel=None):
    """Keep the source intact as one editable suggestion, never duplicate it."""
    best = max(cuts, key=lambda cut: cut["rating"])
    return [dict(start=0., end=duration, ranges=[dict(start=0., end=duration)],
                 kills=sum(e.kind == "kill" for e in markers), preserved=True, reason="保留原片",
                 scene=best["scene"], decisions=[decision],
                 evidence=_evidence(markers if panel is None else [*markers, panel]),
                 tags=["保留原片", *best["tags"]], score=best["score"], rating=best["rating"])]


def _knockdown_plan(cuts, markers, events, duration, profile):
    """Keep every linked exchange, even across a revive or a second push."""
    hits = [e.t for e in markers if e.kind == "kill"]
    if not cuts or not hits:
        return None
    totals = Counter(hits)
    wipes, links_by_hit, payouts = {}, {}, {}
    public, teammate = False, False
    for e in events:
        if not isinstance(e, dict) or not _number(e.get("t")):
            continue
        t, links = e.get("t"), e.get("matchedDowns")
        if e.get("kind") == "kill" and e.get("personalFeed") and totals[t]:
            public = True
            if isinstance(links, list) and all(_number(at) and max(0, t-40) <= at < t for at in links):
                links_by_hit[t] = min([links_by_hit.get(t, t), *links])
        if not e.get("verifiedWipe") or e.get("kind") != "squad_wipe":
            continue
        if e.get("feedMode") == "unranked" and totals[t] and e.get("personalKills"):
            wipes[t] = t
            teammate |= e.get("teamFinish") is True
            if _number(e.get("settledAt")) and t <= e["settledAt"] <= t+4:
                payouts[t] = e["settledAt"]
            continue
        if (_number(t) and totals[t] == 3 and e.get("rpKills") == 3
                and isinstance(links, list) and len(links) == 2
                and all(_number(at) and max(0, t - 40) <= at < t for at in links)):
            wipes[t] = min(links)
    # Without an ID match, only extend the uncertain recorder-timed fallback.
    # Do not replace a well-localized encounter or infer another elimination.
    if not public and not wipes and not (profile["safe"] and any(c.get("uncertain") for c in cuts)):
        return None
    best = max(cuts, key=lambda c: (c["kills"], c["rating"]))
    handles = padding(profile, best["scene"])
    ranges, protected = [], []
    contacts = [e.t for e in markers if e.kind in _CONTACT and e.score >= .75]
    moves = [e for e in markers if e.kind in {"swap", "push", "reposition", "reload"} | _EXCHANGE
             and e.score >= .8]
    move_times = [e.t for e in moves]
    downs = [e.t for e in markers if e.kind == "knockdown" and e.score >= .82]
    breaks = [e.t for e in markers if e.kind in _BOUNDARY]
    has_down = False
    previous = 0.
    for t in totals:
        ix = bisect_left(breaks, t)
        floor = max(previous, breaks[ix-1] if ix else 0.)
        first = links_by_hit.get(t, wipes.get(t, t))
        if first == t and t not in links_by_hit:
            for at in reversed(downs[bisect_left(downs, max(floor, t-30)):bisect_left(downs, t)]):
                if first - at > 16:
                    break
                first = at
        elif first < floor and any(e.kind in ("death", "round_end", "victory", "loss")
                                   and first < e.t < t for e in markers):
            return None
        if first < t:
            has_down = True
        # Use changes in damage, not the opening damage total. Trace continuous
        # contact back from the first down, bounded so a remote poke cannot join.
        onset = first
        if first < t or t in links_by_hit:
            for at in reversed(contacts[bisect_left(contacts, max(min(first, floor), first-18)):
                                        bisect_left(contacts, first)]):
                if onset - at > 5:
                    break
                onset = at
        # Protect linked peeks and weapon swaps, but never follow isolated
        # movement back indefinitely or through an earlier round boundary.
        if onset < first:
            for move in reversed(moves[bisect_left(move_times, max(floor, onset-6)):
                                       bisect_left(move_times, onset)]):
                if onset - move.end <= 3:
                    onset = move.t
        a = max(0., min(first-8, onset-handles["before"]))
        payout = payouts.get(t, t)
        b = min(duration, max(t + max(3., handles["after"]), payout + 1.))
        core = dict(start=max(a, onset - 1.), end=min(b, payout + 1.))
        # A late bleed-out may refer to a down before several intervening
        # finishes. Fold in *all* intersecting ranges so no frame is repeated.
        while ranges and a <= ranges[-1]["end"]:
            earlier, zone = ranges.pop(), protected.pop()
            a, b = min(a, earlier["start"]), max(b, earlier["end"])
            core["start"] = min(core["start"], zone["start"])
            core["end"] = max(core["end"], zone["end"])
        ranges.append(dict(start=a, end=b))
        protected.append(core)
        previous = t
    if not has_down and not public:
        return None
    if profile["safe"]:
        for item in events:
            if not isinstance(item, dict) or item.get("kind") != "menu":
                continue
            t, end = item.get("t"), item.get("end")
            if not _number(t) or not 0 <= t < duration:
                continue
            end = end if _number(end) and t <= end <= duration else t
            if item.get("panel") == "map" or item.get("reason") == "地图面板":
                if any(end >= p["start"] and t < p["end"] for p in ranges):
                    return _preserve(cuts, duration, markers, "map", _Event("map", t, 1., end=end))
    flags = dict(feedMode="unranked" if public else "ranked") if public or wipes else {}
    if teammate:
        flags["teamFinish"] = True
    return [dict(start=ranges[0]["start"], end=ranges[-1]["end"], ranges=ranges, **flags,
                 protectedRanges=protected, wipePlan=True, verifiedWipes=len(wipes),
                 kills=len(hits), reason="击倒至灭队" if wipes else "本人淘汰已核实" if public else "回溯击倒",
                 decisions=["streak", "compact"] if len(ranges) > 1 else ["streak"],
                 tags=best["tags"], rating=best["rating"], score=best["score"], scene=best["scene"])]


def _timed_apex(cuts, markers, duration):
    """Preserve known encounters and fill only uncertain ones from credited kills."""
    hits = [e.t for e in markers if e.kind == "kill"]
    if not hits:
        return []
    spans = []
    for cut in cuts:
        if cut.get("uncertain"):
            continue
        for part in cut["ranges"]:
            a, b = part["start"], part["end"]
            if bisect_left(hits, a) < bisect_left(hits, b):
                spans.append((a, b))
    spans.sort()
    starts = [a for a, _ in spans]
    windows = []
    for t in hits:
        i = bisect_right(starts, t) - 1
        if i < 0 or t >= spans[i][1]:
            windows.append((max(0., t - 8), min(duration, t + 3)))
    if not windows:
        return cuts
    # Credits may arrive at exactly the same time. Union the picture only,
    # never de-duplicate the timestamps or include the dead time between fights.
    ranges = []
    for a, b in sorted(spans + windows):
        if ranges and a <= ranges[-1]["end"] + 1e-8:
            ranges[-1]["end"] = max(ranges[-1]["end"], b)
        else:
            ranges.append(dict(start=a, end=b))
    best = max(cuts, key=lambda c: (c["kills"], c["rating"]))
    return [dict(start=ranges[0]["start"], end=ranges[-1]["end"], ranges=ranges,
                 kills=len(hits), killFallback=True, reason="按击杀时间", decisions=["killFallback"],
                 tags=best["tags"], rating=best["rating"], score=best["score"], scene=best["scene"])]


def plan(game: str, duration: float, events: list[dict],
         before: float = 4, after: float = 1.5, mode: str = "full", *, intel=None,
         profile=None, automatic=False) -> list[dict]:
    """Return proposed ranges. The caller reconciles recorder and vision hits."""
    if not _number(duration) or duration <= 0 or game not in ("r6", "apex"):
        return []
    if profile is not None:
        if (not isinstance(profile, dict) or not _number(profile.get("before"))
                or not _number(profile.get("after")) or not 0 <= profile["before"] <= 20
                or not 0 <= profile["after"] <= 15 or type(profile.get("merge")) is not bool
                or type(profile.get("safe")) is not bool):
            raise ValueError("无效的剪辑偏好。")
        scenes = profile.get("scenes", {})
        if not isinstance(scenes, dict) or any(
                scene not in SCENES[game] or not isinstance(values, dict) or
                any(k not in LIMITS or not _number(v) or not 0 <= v <= LIMITS[k]
                    for k, v in values.items()) for scene, values in scenes.items()):
            raise ValueError("无效的剪辑偏好。")
        before, after, mode = profile["before"], profile["after"], profile.get("mode")
    if mode not in ("full", "highlights", "clutch"):
        raise ValueError("请选择完整交战、精彩瞬间或极限操作。")
    events = list(events or [])
    manual = any(isinstance(e, dict) and e.get("origin") == "manual" for e in events)
    allowed = (_SEQUENCE | _EXCHANGE if game == "apex" else _INTEL - _SEQUENCE)
    if manual:
        allowed = allowed - _SEQUENCE - _SETUP - _EXCHANGE - _OBJECTIVE
        events = [e for e in events if isinstance(e, dict) and e.get("kind") != "crossfire"]
    evidence = [dict(e, origin="intel") if e["kind"] in _OBJECTIVE else e
                for e in intel or [] if isinstance(e, dict)
                and isinstance(e.get("kind"), str) and e["kind"] in allowed]
    if game == "apex":
        # Opening the map during a push or revive is part of the play. Read
        # both new typed cues and the ones cached by the v0.2.0 detector.
        def valid(e):
            if not isinstance(e, dict):
                return False
            if e.get("kind") == "menu":
                if (e.get("panel") in ("map", "inventory", "unknown")
                        or e.get("reason") in ("地图面板", "物品栏或队伍面板", "战利品面板")):
                    return False
                if e.get("origin") == "vision" and not (
                        e.get("panel") == "loot" or e.get("reason") == "战利品列表"):
                    return False
            if e.get("kind") in ("menu", "squad_wipe"):
                score = e.get("score", 1)
                return _number(score) and score >= .92
            return True

        # A map/inventory overlay is not a fight boundary, but it breaks
        # visual continuity for any old or re-used crosshair observations.
        overlays = (e["t"] for e in events if isinstance(e, dict) and e.get("kind") == "menu"
                    and _number(e.get("t")) and 0 <= e["t"] < duration and not valid(e))
        markers = _accepted([*filter(valid, events), *evidence], duration, overlays)
        cuts = _apex(float(duration), markers, mode, profile)
        if automatic and profile and not manual:
            linked = _knockdown_plan(cuts, markers, events, duration, profile)
            if linked:
                return linked
        if cuts and profile and profile["safe"] and not manual:
            contacts = [e.t for e in markers if e.kind in _COMBAT]
            # Isolated shield notices after the last credited action can
            # belong to teammates and don't prove another fight after looting.
            final = max(e.t for e in markers if e.kind in _COMBAT and e.kind != "armor_break")
            spans = sorted((p["start"], p["end"]) for c in cuts for p in c["ranges"])
            starts = [a for a, _ in spans]
            # Keep the entire source when a map hides active play. Brief
            # inventory or recovery pauses already covered by a continuous
            # suggestion need no further intervention.
            def in_gap(t):
                i = bisect_right(starts, t) - 1
                return profile["merge"] and contacts[0] < t < final and (i < 0 or spans[i][1] < t)

            gap = None
            for item in events:
                if not isinstance(item, dict) or item.get("kind") != "menu" or valid(item):
                    continue
                t, score = item.get("t"), item.get("score", 1)
                if not (_number(t) and 0 <= t <= final and _number(score) and 0 <= score <= 1):
                    continue
                end = item.get("end", t)
                end = end if _number(end) and t <= end <= duration else t
                if end < contacts[0]:
                    continue
                if item.get("panel") == "map" or item.get("reason") == "地图面板":
                    return _preserve(cuts, duration, markers, "map", _Event("map", t, score, end=end))
                if in_gap(t):
                    gap = _Event("menu", t, score, end=end)
            if gap or any(e.kind == "heal" and in_gap(e.t) for e in markers):
                return _preserve(cuts, duration, markers, "gap", gap)
            if any(cut.get("uncertain") for cut in cuts):
                if automatic:
                    return _timed_apex(cuts, markers, duration)
                return _preserve(cuts, duration, markers)
        return cuts
    markers = _accepted([*(events or []), *evidence], duration)
    if profile:
        cuts = _siege(float(duration), markers, before, max(.12, after),
                      merge=profile["merge"], mode=mode, profile=profile)
        if (cuts and profile["safe"] and not manual and any(
                e.kind == "kill" and (e.origin == "recorder" or e.score < .90) for e in markers)):
            return _preserve(cuts, duration, markers)
        return cuts
    if not _number(before) or not _number(after):
        raise ValueError("请输入有效的前后保留时间。")
    before = min(5.0, max(3.0, float(before)))
    after = min(2.0, max(1.0, float(after)))
    return _siege(float(duration), markers, before, after)
