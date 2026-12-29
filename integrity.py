"""Source-time kill coverage for Auto Edit and Studio. No player IDs or media paths."""
from __future__ import annotations

from bisect import bisect_left

from credits import kill_times
from montage_render import MAX_PARTS


def annotate(parts, library, analyses):
    """Expose immutable evidence once per source, only on a preview response."""
    seen = set()
    for part in parts:
        key = part["id"]
        if key not in seen:
            part["killMarks"] = kill_times(library[key], analyses.get(key))
            seen.add(key)


def coverage(marks, parts):
    """Count by occurrence, not timestamp. Two kills on one tick remain two."""
    starts = sorted(p["start"] for p in parts)
    ends = sorted(p["end"] for p in parts)
    left = right = kept = repeated = 0
    for t in marks:
        while left < len(starts) and starts[left] <= t:
            left += 1
        while right < len(ends) and ends[right] <= t:
            right += 1
        kept += int(left > right)
        repeated += max(0, left - right - 1)
    return dict(total=len(marks), kept=kept, missed=len(marks)-kept, repeated=repeated)


def _join(ranges, gap=0):
    result = []
    for a, b in sorted(ranges):
        if result and a <= result[-1]["end"] + gap:
            result[-1]["end"] = max(b, result[-1]["end"])
        elif b - a >= .1 - 1e-8:
            result.append(dict(start=a, end=b))
            if len(result) > MAX_PARTS:
                return []
    return result


def recover(cuts, marks, game, chosen):
    """Offer alternate, server-owned ranges only inside approved encounters.

    Don't use the span between encounters or the whole-file safety fallback.
    Never split the protected knockdown-to-settlement interval or a clutch.
    """
    if not cuts or any(c.get("preserved") for c in cuts):
        return {}
    wipe = next((c for c in cuts if c.get("wipePlan")), None)
    if wipe:
        spans, core = wipe["ranges"], wipe.get("protectedRanges")
        if (chosen or not core or len(core) != len(spans) or
                not all(s["start"] <= p["start"] < p["end"] <= s["end"]
                        for p, s in zip(core, spans))):
            return {}
        full = _join((s["start"], s["end"]) for s in spans)
        compact = _join((p["start"], p["end"]) for p in core)
    else:
        normal, short = [], []
        for cut in cuts:
            if cut.get("roundSummary"):
                continue
            for p in cut["ranges"]:
                a, b = p["start"], p["end"]
                hits = marks[bisect_left(marks, a):bisect_left(marks, b)]
                if not hits or b-a < .1 - 1e-8:
                    continue
                normal.append((a, b))
                if cut.get("scene") == "clutch":
                    short.append((a, b))
                else:
                    lead, tail = (1.8, .8) if game == "r6" else (3., 1.5)
                    local = _join(((max(a, t-lead), min(b, t+tail)) for t in hits), .65)
                    short.extend((p["start"], p["end"]) for p in local)
        full, compact = _join(normal), _join(short)
    if not full:
        return {}
    wanted = coverage(marks, full)["kept"]
    result = {}
    if not wanted:
        return {}
    if wanted > coverage(marks, chosen)["kept"]:
        result["complete"] = full
    # Only offer a gap-removal recut if it saves time and retains every kill.
    if (compact and coverage(marks, compact)["kept"] == wanted
            and sum(p["end"]-p["start"] for p in compact) + .1 <
                sum(p["end"]-p["start"] for p in full)):
        result["packed"] = compact
    return result
