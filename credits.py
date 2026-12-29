"""Reconcile recording-local credits, shared by search, reels and the cut planner."""

from __future__ import annotations

from bisect import bisect_left
from collections import deque


def needs_feed(clip):
    """Refresh older bilingual HUD results once, even with imported bookmarks."""
    return (clip.get("game") == "apex" and not clip.get("feedChecked")
            and not clip.get("killsEdited") and "eventEdits" not in clip
            and not blocked(clip) and (clip.get("matchType") in ("ranked", "unranked")
            or any(e.get("kind") == "knockdown" for e in clip.get("events", []))))


def verified_feed(clip, visual):
    return (clip.get("game") == "apex" and "eventEdits" not in clip and not clip.get("killsEdited")
            and any(isinstance(e, dict) and (
                (e.get("kind") == "squad_wipe" and e.get("verifiedWipe") is True)
                or (e.get("kind") == "kill" and e.get("personalFeed") is True)
                or (e.get("kind") == "assist" and e.get("feedAssist") is True)) for e in visual))


def _timed(events, duration, origin):
    for item in events:
        if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
            continue
        stamp = item.get("t")
        if type(stamp) not in (int, float) or not 0 <= stamp < duration:
            continue
        score = item.get("score", 0 if origin == "vision" else 1)
        if type(score) not in (int, float) or not 0 <= score <= 1:
            continue
        if item["kind"] == "kill" and (item.get("origin") in ("intel", "audio")
                                       or (origin == "recorder" and score < .92)):
            continue
        event = dict(item, origin=origin)
        if origin == "vision":
            event["score"] = score
        yield event


def reconcile(clip, visual):
    """Do not double count an event just because both sources observed it."""
    duration = clip.get("duration", 24 * 3600)
    if isinstance(clip.get("eventEdits"), list):
        return sorted(_timed(clip["eventEdits"], duration, "manual"), key=lambda e: e["t"]), []
    recorded = list(_timed(clip.get("events", []), duration, "recorder"))
    seen = list(_timed(visual, duration, "vision"))
    warnings = []
    if clip["game"] == "apex":
        if verified_feed(clip, seen) and any(e.get("personalFeed") or e.get("feedAssist") for e in seen):
            # In pubs the HUD may only be readable for part of a recording.
            # Replace overlapping bookmarks, preserving independent fights.
            stamps = [e["t"] for e in seen if e.get("personalFeed")]
            delayed = [e["replacesAt"] for e in seen if e.get("personalFeed") and "replacesAt" in e]
            assists = [e["t"] for e in seen if e.get("feedAssist")]
            marks = [e for e in recorded if e["kind"] == "kill"]
            def keep(e):
                if e["kind"] == "squad_wipe":
                    return False
                if e["kind"] != "kill":
                    return True
                return (e["t"] not in delayed and all(abs(e["t"]-t) > 2 for t in stamps) and
                        all(not -.75 <= t-e["t"] <= 3.5 for t in assists))
            recorded = [e for e in recorded if keep(e)]
            seen = [e for e in seen if e.get("personalFeed") or e.get("verifiedWipe")
                    or (keep(e) and not (e["kind"] == "kill" and marks))]
            return sorted(recorded + seen, key=lambda e: e["t"]), warnings
        if verified_feed(clip, seen):
            recorded = [e for e in recorded if e["kind"] not in ("kill", "knockdown", "squad_wipe")]
            seen = [e for e in seen if e["kind"] != "kill" or e.get("personalRP")]
        if recorded:
            # Outplayed supplies clip-level, simultaneous credits. Use the
            # picture for the approach and first damage that are not logged.
            kinds = {e["kind"] for e in recorded}
            seen = [e for e in seen if e["kind"] not in kinds
                    and (e["kind"] in ("damage", "push", "low_health", "menu", "armor_break",
                                       "reload", "reposition", "squad_wipe") or e["score"] >= .92
                         or (e["kind"] == "knockdown" and e["score"] >= .82))]
        merged = recorded + seen
    else:
        merged = []
        hits = deque(sorted((e for e in seen if e["kind"] == "kill" and e["score"] >= .92),
                            key=lambda e: e["t"]))
        other = sorted(e["t"] for e in seen if e["kind"] in ("assist", "victory") and e["score"] >= .92)
        marks = sorted(e["t"] for e in recorded if e["kind"] == "kill")
        for mark in sorted(recorded, key=lambda e: e["t"]):
            if mark["kind"] != "kill":
                merged.append(mark)
                continue
            # Match in chronological order, one-to-one. Taking the closest
            # flash first can steal the next marker's only match in a streak.
            stamp = mark["t"]
            while hits and hits[0]["t"] < stamp - 2:
                merged.append(hits.popleft())
            conflict = bisect_left(other, stamp - 1.8)
            if hits and hits[0]["t"] <= stamp + 2:
                near = hits.popleft()
                mark.update(origin="both", reason="录制标记与击杀画面相符")
                for tag in ("headshot", "penetration"):
                    if near.get(tag):
                        mark[tag] = True
            elif conflict < len(other) and other[conflict] <= stamp + 1.8:
                warnings.append("录制标记附近出现助攻或回合胜利提示，已排除此处疑似击杀。")
                continue
            elif clip.get("source") == "Medal":
                mark.update(score=.75, reason="仅有 Medal 击杀标记，请确认")
            merged.append(mark)
        merged.extend(hits)
        # A weak +100 flash can't overrule an assist or duplicate a bookmark.
        for event in seen:
            if event["kind"] == "kill" and .82 <= event["score"] < .92:
                i = bisect_left(marks, event["t"] - 2)
                if i == len(marks) or marks[i] > event["t"] + 2:
                    merged.append(event)
        merged.extend(e for e in seen if e["kind"] in ("menu", "push", "low_health", "round_end", "death")
                      or (e["kind"] == "victory" and e["score"] >= .92))
        if any(e.get("score", 1) < .92 and e["kind"] == "kill" for e in merged):
            warnings.append("部分击杀仅有录制标记或短暂得分提示，请预览确认。")
    return sorted(merged, key=lambda e: e["t"]), list(dict.fromkeys(warnings))


def blocked(clip):
    """An explicit zero/cleared count or an edited timeline without kills is final."""
    manual = clip.get("eventEdits")
    if isinstance(manual, list):
        if not any(isinstance(e, dict) and e.get("kind") == "kill" for e in manual):
            return True
        if not clip.get("killsEdited"):
            return False
    return clip.get("kills") == 0 or (clip.get("killsEdited", False) and clip.get("kills") is None)


def credited(clip, events):
    """Select reliable kills from reconciled events, retaining same-tick credits."""
    if blocked(clip):
        return []
    # A first-frame Apex popup may linger from before the recording began.
    # Recorder bookmarks and user corrections have actual clip-relative times,
    # even when the exact timestamp is zero. A lone Medal marker is still a
    # recorder credit, but its lower planner score keeps safe mode conservative.
    hits = [e for e in events if e["kind"] == "kill" and (
        e["origin"] != "vision" or
        (e["score"] >= .92 and (clip["game"] != "apex" or e["t"] > 0)))]
    if clip.get("killsEdited") and len(hits) > clip["kills"]:
        # A corrected total cannot tell us which remaining timestamps to drop.
        return []
    return hits


def kill_times(clip, analysis=None):
    """Return confirmed timestamps in [0, duration). A total alone supplies none."""
    if blocked(clip):
        return []
    events, _ = reconcile(clip, (analysis or {}).get("events", []))
    return [e["t"] for e in credited(clip, events)]
