"""Anonymous correction history. Only the bounded summaries go to disk."""

from collections import Counter
from statistics import median


SOURCES = ("Medal", "Outplayed", "NVIDIA")
LOG_SIZE = 24
WINDOW = 12
_ACTIONS = ("added", "removed", "confirmed", "rejected", "move", "trim")


def read(raw, scenes, limits):
    """Whitelist every field, including when migrating or restoring settings."""
    result = []
    if not isinstance(raw, list):
        return result
    for item in raw[-LOG_SIZE:]:
        if not isinstance(item, dict) or item.get("source") not in SOURCES:
            continue
        action = item.get("action")
        if action not in _ACTIONS:
            continue
        row = dict(source=item["source"], action=action)
        if action == "move":
            delta = item.get("delta")
            if type(delta) not in (int, float) or not .1 <= abs(delta) <= 5:
                continue
            row["delta"] = round(delta, 2)
        if action == "trim":
            if item.get("scene") not in scenes:
                continue
            row["scene"] = item["scene"]
            for key, limit in limits.items():
                target = item.get(key)
                if type(target) in (int, float) and 0 <= target <= limit:
                    row[key] = target
                    old = item.get("prior_" + key)
                    if type(old) in (int, float) and 0 <= old <= limit:
                        row["prior_" + key] = old
            if not any(k in row for k in limits):
                continue
        result.append(row)
    return result


def weak(event):
    score = event.get("score")
    return (event.get("kind") == "kill" and event.get("origin") == "vision"
            and type(score) in (int, float) and 0 <= score < .92
            and not any(event.get(k) for k in ("personalFeed", "personalRP", "confirmed")))


def _stamp(event):
    return round(event["t"], 3)


def change(source, previous, revised, target):
    """Learn a single unambiguous edit. Same-tick kills retain multiplicity."""
    if not isinstance(revised, list):
        return
    old = Counter(_stamp(e) for e in previous if e["kind"] == "kill" and not weak(e))
    new = Counter(_stamp(e) for e in revised if e["kind"] == "kill")
    removed, added = old - new, new - old
    # The timeline omits *all* pending detections when saving an unrelated
    # correction. Only an explicit edit to that weak marker is feedback.
    if (isinstance(target, dict) and target.get("kind") == "kill" and
            type(target.get("t")) in (float, int) and
            any(weak(e) and _stamp(e) == _stamp(target) for e in previous)):
        if not removed and sum(added.values()) <= 1 and not old[_stamp(target)]:
            return dict(action="confirmed" if added else "rejected", source=source)
        return
    if max(sum(removed.values()), sum(added.values())) != 1:
        return
    if not removed or not added:
        return dict(action="added" if added else "removed", source=source)
    delta = round(next(iter(added)) - next(iter(removed)), 2)
    if .1 <= abs(delta) <= 5:
        return dict(action="move", source=source, delta=delta)


def rules(history):
    result = {}
    for source in SOURCES:
        rows = [r for r in history if r["source"] == source]
        deltas = [r["delta"] for r in rows if r["action"] == "move"][-WINDOW:]
        votes = [r["action"] for r in rows if r["action"] in ("confirmed", "rejected")][-WINDOW:]
        effects = {}
        if len(deltas) >= 3:
            center = median(deltas)
            consistent = sum(d * center > 0 and abs(d - center) <= .75 for d in deltas)
            if consistent >= 3 and 3 * consistent >= 2 * len(deltas):
                # Only extend a handle. Never shift an event or trim out a kill.
                effects["before" if center < 0 else "after"] = min(2., round(abs(center), 2))
        net = votes.count("rejected") - votes.count("confirmed")
        if net >= 3:
            effects["discount"] = min(.2, round(.05 * (net - 2), 2))
        if effects:
            result[source] = effects
    return result


def signature(clip, events):
    """Session-only comparison for timeline undo. No clip identifiers on disk."""
    if not isinstance(events, list):
        return None
    return hash((clip.get("id"), clip.get("mtime"),
                 tuple((e["kind"], _stamp(e), bool(e.get("headshot")),
                        bool(e.get("penetration")), bool(e.get("longshot"))) for e in events)))


def undo_trim(row, scenes, limits):
    if row["action"] != "trim":
        return
    for key in limits:
        values = scenes[row["scene"]][key]
        if key in row and values and values[-1] == row[key]:
            values.pop()
            if "prior_" + key in row:
                values.insert(0, row["prior_" + key])
