"""One local, disposable Auto Edit plan. Clients choose IDs and server-produced cut styles."""
from __future__ import annotations

from bisect import bisect_left
from random import shuffle

import autoedit
import integrity
from autoclip import suggestions
from credits import kill_times
from cut_profiles import FEATURE_TAGS as FEATURES
from edit_projects import _Selection
from montage_render import MAX_PARTS


STALE = "预览已失效，请重新选片。"
INVALID = "请检查智能筛选条件。"
LIMIT = "选段超出时长或段数上限，请取消部分选择或缩短选段。"


def filters(raw):
    opts = dict(minKills=1, damage=0, character="", matchType="all", feature="all",
                sort="best", excludeUsed=False)
    if not isinstance(raw, dict) or raw.keys() - opts.keys():
        raise ValueError(INVALID)
    opts.update(raw)
    if (type(opts["minKills"]) is not int or not 1 <= opts["minKills"] <= 5
            or type(opts["damage"]) is not int or not 0 <= opts["damage"] <= 99999
            or not isinstance(opts["character"], str) or len(opts["character"]) > 80
            or opts["matchType"] not in ("all", "ranked", "unranked", "unknown")
            or opts["feature"] not in ("all", *FEATURES)
            or opts["sort"] not in ("best", "oldest", "newest", "shuffle")
            or type(opts["excludeUsed"]) is not bool):
        raise ValueError(INVALID)
    return opts


def _stamp(c):
    return c["id"], c["size"], c["mtime"]


class Used:
    def __init__(self, archive, versions):
        self.versions = versions
        self.copies = set()
        if versions and hasattr(archive, "duplicate_versions"):
            self.copies = {digest for version, digest in archive.duplicate_versions().items()
                           if version in versions and digest}

    def __contains__(self, clip):
        return _stamp(clip) in self.versions or clip.get("duplicate") in self.copies


def excluded(c, opts, used, *, before_analysis=False):
    if opts["excludeUsed"] and c in used:
        return "used"
    if (opts["matchType"] != "all" and
            (c["game"] != "apex" or c.get("matchType", "unknown") != opts["matchType"])):
        if not before_analysis or c["game"] != "apex" or c.get("matchType") != "unknown":
            return "mode"
    if opts["character"] and (c.get("character") or "").casefold() != opts["character"].casefold():
        if not before_analysis or c.get("character"):
            return "character"
    if before_analysis:
        return ""
    if opts["damage"] and (c["game"] != "apex" or (c.get("damageDelta") or 0) < opts["damage"]):
        return "damage"
    if opts["feature"] != "all":
        tags = {t.casefold().replace("-", " ") for t in c.get("tags", [])}
        if any(t.startswith("1v") and (t.endswith(("翻盘", "clutch")) or len(t) == 3) for t in tags):
            tags.add("clutch")
        if not tags.intersection(FEATURES[opts["feature"]]):
            return "feature"
    if c.get("clipKills") == 0:
        return "zero"
    if (c.get("clipKills") or 0) < opts["minKills"] and c.get("clipKills") is not None:
        return "kills"
    if not .1 <= (c.get("duration") or 0) <= 86401:
        return "invalid"
    return ""


def frames(parts):
    return sum(round((p["end"] - p["start"]) * 60) for p in parts)


def _styles(parts, marks, game, protected=None):
    """Trim only padding, keeping credited hits and complete knockdown-to-wipe spans."""
    styles = {"auto": [dict(start=p["start"], end=p["end"]) for p in parts]}
    for name, lead, tail in (("tight", 2 if game == "r6" else 4, 1), ("fast", 1, .6)):
        shorter = []
        for i, p in enumerate(parts):
            a, b = p["start"], p["end"]
            hits = marks[bisect_left(marks, a):bisect_left(marks, b)]
            start, end = max(a, round(hits[0]-lead, 3)), min(b, round(hits[-1]+tail, 3))
            if protected:
                # The protected lead-in already includes one second. Measure each
                # style's extra context from the opener, not the final elimination.
                start = max(a, min(start, protected[i]["start"] - (lead - 1)))
                end = max(end, protected[i]["end"])
            shorter.append(dict(start=start, end=end) if end-start >= .1 else dict(start=a, end=b))
        if shorter not in styles.values():
            styles[name] = shorter
    return styles


def _metadata(c):
    return (c["game"], c.get("matchType"), c.get("character"), c.get("damageDelta"),
            c.get("favorite"), c.get("duplicate"), tuple(c.get("tags", ())))


def _screened(archive, clips, opts, used, checkpoint):
    """Resolve only eligible rows, closing each short read before pausing for a game."""
    cached = getattr(clips, "analyses", {})
    for i in range(0, len(clips), 32):
        checkpoint()
        batch = [(c, excluded(c, opts, used)) for c in clips[i:i+32]]
        missing = [c["id"] for c, why in batch if not why and c["id"] not in cached]
        if missing and hasattr(type(archive), "analyses"):
            loaded = archive.analyses(missing)
        else:
            loaded = {key: archive.analysis(key) for key in missing}
        for c, why in batch:
            key = c["id"]
            yield c, why, cached[key] if key in cached else loaded.get(key)


class Review:
    """Hold only a bounded set of fields per candidate, never a video or a full analysis."""

    def __init__(self, body, opts):
        self.body = body
        self.opts = opts
        self.limit = body.get("duration", 60)
        self.single = body["mode"] == "single"
        self.rows = []
        self.eligible = {}

    def public(self):
        return dict(rows=self.rows, duration=self.limit, mode=self.body["mode"],
                    maxParts=MAX_PARTS, filters=self.opts, integrity=self.audit())

    def audit(self, projects=None):
        """Count credits across all screened sources, including protected footage."""
        intervals = {}
        if projects is None:
            intervals = {row["id"]: row["styles"][row["style"]] for row in self.rows if row["selected"]}
        else:
            for result in projects:
                for part in result["edit"]["body"]["parts"]:
                    intervals.setdefault(part["id"], []).append(part)
        counts = dict(total=0, kept=0, missed=0, repeated=0)
        for row in self.rows:
            if row.get("marks"):
                for key, value in integrity.coverage(row["marks"], intervals.get(row["id"], [])).items():
                    counts[key] += value
        return counts

    def prepare(self, archive, clips, profiles, used, checkpoint):
        rejected, ranked, reserves, unsafe = [], [], [], []
        rules = {}
        for c, why, analysis in _screened(archive, clips, self.opts, used, checkpoint):
            key, game = c["id"], c["game"]
            if not why:
                marks = kill_times(c, analysis)
                if not marks:
                    why = "zero"
                elif len(marks) < self.opts["minKills"]:
                    why = "kills"
            if why:
                rejected.append(dict(id=key, selected=False, reason=why))
                continue
            if game not in rules:
                rules[game] = profiles.planner(game)
            cuts = suggestions(c, analysis, profile=rules[game], automatic=True)["cuts"]
            wipe = next((cut for cut in cuts if cut.get("wipePlan")), None)
            flags = dict(wipePlan=True, verifiedWipes=wipe.get("verifiedWipes", 0)) if wipe else {}
            if wipe and wipe.get("feedMode") in ("ranked", "unranked"):
                flags["feedMode"] = wipe["feedMode"]
            if wipe and wipe.get("teamFinish") is True:
                flags["teamFinish"] = True
            parts, count = autoedit.pick(c, marks, cuts, self.limit*60, MAX_PARTS,
                                         single=self.single, first=False)
            if not parts or count < self.opts["minKills"]:
                # Keep the automatic round filter. An explicit recovery can
                # still meet the minimum across separate approved encounters.
                if any(cut.get("preserved") and "map" in cut.get("decisions", []) for cut in cuts):
                    flags["mapProtected"] = True
                recovery = integrity.recover(cuts, marks, game, [])
                if recovery and integrity.coverage(marks, recovery["complete"])["kept"] >= self.opts["minKills"]:
                    reserves.append((c, marks, recovery, flags, "kills" if parts else "limit"))
                elif parts:
                    rejected.append(dict(id=key, selected=False, reason="kills"))
                else:
                    unsafe.append((c, dict(id=key, selected=False, reason="limit" if wipe else "unsafe",
                                           marks=marks, **flags)))
                continue
            best = wipe or max(cuts, key=lambda item: (item["kills"], item["rating"]))
            if best.get("killFallback"):
                flags["killFallback"] = True
            feedback = dict(game=game, scene=best.get("scene", "duel"), tags=c.get("tags", []))
            penalty = profiles.preference(**feedback)
            # Personalization never promotes a lower kill count or smaller damage gain.
            priority = (count, c.get("damageDelta") or 0, (c.get("rating") or 0)+penalty,
                        bool(c.get("favorite")), c["recordedAt"])
            styles = _styles(parts, marks, game, wipe["protectedRanges"] if wipe else None)
            recovery = integrity.recover(cuts, marks, game, parts)
            if recovery:
                flags["recovery"] = recovery
            ranked.append((priority, c, marks, styles, feedback, penalty, flags))

        order = self.opts["sort"]
        if order == "shuffle":
            shuffle(ranked)
        else:
            ranked.sort(key=lambda row: row[0] if order == "best" else row[0][-1], reverse=order != "oldest")
        left, slots, seen = self.limit*60, MAX_PARTS, set()
        # A fixed half budget can reject a long ace that fits with a short second source.
        costs = sorted((min(map(frames, styles.values())), c.get("duplicate") or c["id"])
                       for _, c, _, styles, _, _, _ in ranked)
        other = next((cost for cost, key in costs if key != costs[0][1]), 0)
        for _, c, marks, styles, feedback, penalty, flags in ranked:
            key = c["id"]
            identity = c.get("duplicate") or key
            if identity in seen:
                rejected.append(dict(id=key, selected=False, reason="duplicate"))
                continue
            seen.add(identity)
            reserve = other if identity == costs[0][1] else costs[0][0]
            budget = left - reserve if not self.single and left == self.limit*60 else left
            style = next((name for name, spans in styles.items() if frames(spans) <= budget), None)
            parts = styles[style or "auto"]
            selected = bool(style and slots >= len(parts))
            if selected:
                left -= frames(styles[style])
                slots -= len(parts)
            hits = [t for t in marks if any(p["start"] <= t < p["end"] for p in parts)]
            row = dict(id=key, selected=selected, reason="" if selected else "limit",
                       style=style or "auto", styles=styles, kills=len(hits), adjustment=penalty, marks=marks, **flags)
            self.rows.append(row)
            self.eligible[key] = (row, dict(id=key, mtime=c["mtime"], size=c["size"]),
                                  _metadata(c), marks, feedback)
        for c, marks, recovery, flags, reason in reserves:
            key = c["id"]
            identity = c.get("duplicate") or key
            if identity in seen:
                rejected.append(dict(id=key, selected=False, reason="duplicate"))
                continue
            seen.add(identity)
            row = dict(id=key, selected=False, reason=reason, marks=marks, recovery=recovery, **flags)
            rejected.append(row)
            info = dict(game=c["game"], scene="duel", tags=c.get("tags", []))
            self.eligible[key] = (row, dict(id=key, mtime=c["mtime"], size=c["size"]),
                                  _metadata(c), marks, info)
        for c, row in unsafe:
            identity = c.get("duplicate") or c["id"]
            if identity in seen:
                rejected.append(dict(id=c["id"], selected=False, reason="duplicate"))
            else:
                seen.add(identity)
                rejected.append(row)
        self.rows.extend(rejected)
        return self

    def initial(self):
        return [dict(id=row["id"], style=row["style"]) for row in self.rows if row["selected"]]

    def _ranges(self, item):
        if (not isinstance(item, dict) or item.keys() != {"id", "style"}
                or not isinstance(item["id"], str) or not isinstance(item["style"], str)
                or item["id"] not in self.eligible):
            raise ValueError(STALE)
        row = self.eligible[item["id"]][0]
        spans = row.get("styles", {}).get(item["style"]) or row.get("recovery", {}).get(item["style"])
        if not spans:
            raise ValueError(STALE)
        return spans

    def batch(self, archive, tracks, request, used):
        """Check an explicit time extension or divide a reel at source boundaries."""
        if isinstance(request, list):
            result, votes = self.confirm(archive, tracks, request, used)
            return [result], votes
        if (not isinstance(request, dict) or request.keys() != {"choices", "duration", "split"}
                or type(request["duration"]) is not int or request["duration"] not in autoedit.LENGTHS
                or request["duration"] < self.limit or type(request["split"]) is not bool
                or not isinstance(request["choices"], list) or not 1 <= len(request["choices"]) <= 720):
            raise ValueError(autoedit._INVALID)
        items, limit = request["choices"], request["duration"]
        if not request["split"]:
            result, votes = self.confirm(archive, tracks, items, used, limit=limit)
            return [result], votes
        if self.single or len(items) < 2:
            raise ValueError(autoedit._TOO_FEW)
        groups, keys = [[]], set()
        span = size = 0
        for item in items:
            ranges = self._ranges(item)
            if item["id"] in keys:
                raise ValueError(STALE)
            keys.add(item["id"])
            length = frames(ranges)
            if length > limit*60 or len(ranges) > MAX_PARTS:
                raise ValueError(LIMIT)
            if span+length > limit*60 or size+len(ranges) > MAX_PARTS:
                if len(groups) == 20:
                    raise ValueError(LIMIT)
                groups.append([])
                span = size = 0
            groups[-1].append(item)
            span += length
            size += len(ranges)
        if len(groups) < 2:
            raise ValueError(autoedit._INVALID)
        projects = [self.confirm(archive, tracks, episode, used, episode=True, limit=limit)[0]
                    for episode in groups]
        return projects, self._votes(keys)

    def _votes(self, keys):
        return [dict(info, selected=key in keys) for key, (row, _, _, _, info) in self.eligible.items()
                if row["selected"] or key in keys]

    def confirm(self, archive, tracks, items, used, *, episode=False, limit=None):
        limit = limit or self.limit
        if not isinstance(items, list) or len(items) > MAX_PARTS:
            raise ValueError(autoedit._INVALID)
        if self.single and len(items) != 1:
            if self.rows[0]["reason"] == "limit":
                raise ValueError(LIMIT)
            raise ValueError(autoedit._UNSAFE if self.rows[0]["reason"] == "unsafe" else autoedit._NO_KILL)
        if not self.single and not episode and len(items) < 2:
            raise ValueError(autoedit._TOO_FEW)
        parts, stamps, keys = [], [], set()
        for item in items:
            spans = self._ranges(item)
            key = item["id"]
            if key in keys:
                raise ValueError(STALE)
            row, stamp, *_ = self.eligible[key]
            keys.add(key)
            stamps.append(stamp)
            parts.extend(dict(p, id=key, speed=1, volume=100) for p in spans)
            if len(parts) > MAX_PARTS:
                raise ValueError(LIMIT)
        if frames(parts) > limit*60:
            raise ValueError(LIMIT)
        library = _Selection(archive, stamps)
        count = 0
        for key in keys:
            c = library.rows[key]
            row, _, metadata, marks, _ = self.eligible[key]
            if _metadata(c) != metadata or excluded(c, self.opts, used):
                raise ValueError(STALE)
            kept = [p for p in parts if p["id"] == key]
            current = kill_times(c, library.analysis(key))
            hits = [t for t in current if any(p["start"] <= t < p["end"] for p in kept)]
            if (not hits or current != marks or len(hits) < self.opts["minKills"]
                    or integrity.coverage(current, kept)["repeated"]):
                raise ValueError(STALE)
            count += len(hits)
        # grid_rows returns database order. The reviewed order is authoritative.
        library.rows = {s["id"]: library.rows[s["id"]] for s in stamps}
        result = autoedit.assemble(library, tracks, dict(self.body, duration=limit), parts, count, len(self.rows))
        return result, [] if episode else self._votes(keys)
