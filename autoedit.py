"""Create editable, path-free Studio projects from local recording timestamps."""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, datetime
import re

from autoclip import suggestions
from credits import kill_times
from montage import LENGTHS, _priority, _sequence_pick, _window, plan_montage
from montage_render import MAX_PARTS


_INVALID = "请检查自动剪辑选项。"
_DATES = "请选择有效的起止日期。"
_NO_KILL = "没有可靠的击杀时间，请先分析画面或标记击杀。"
_UNSAFE = "无法安全截取该片段，请延长时长或手动剪辑。"
_TOO_FEW = "合集至少需要两条有可靠击杀且能安全剪辑的不同录像，请调整时间范围或先分析画面。"
_WINDOWS = {"24h": 1, "7d": 7, "30d": 30}


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(_DATES)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(_DATES) from None


class _Scope(list):
    """A request-local analysis cache, separate from the clip dictionaries."""

    def __init__(self):
        super().__init__()
        self.analyses = {}


def candidates(archive, body, *, now=None):
    """Validate every input before scheduling analysis. Keep unanalysed clips in scope."""
    if (not isinstance(body, dict) or body.get("mode") not in ("single", "recent")
            or type(body.get("duration", 60)) is not int or body.get("duration", 60) not in LENGTHS
            or body.get("aspect", "16:9") not in ("16:9", "9:16", "4:3", "source")
            or body.get("fit", "blur") not in ("blur", "contain", "stretch", "cover", "hud")
            or body.get("transition", "cut") not in ("cut", "fade")):
        raise ValueError(_INVALID)
    extra = body.keys() - {"mode", "duration", "aspect", "transition", "fit"}
    if body["mode"] == "single":
        key = body.get("id")
        if extra != {"id"} or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{24}", key):
            raise ValueError(_INVALID)
        rows = _Scope()
        if hasattr(type(archive), "selection"):
            for clip, data in archive.selection([key]):
                rows.append(clip)
                rows.analyses[key] = data
        elif clip := archive.get(key):
            rows.append(clip)
        if not rows:
            raise ValueError("找不到这条录像，请重新扫描。")
        return rows

    period = body.get("period", "7d")
    game, favorite = body.get("game", "all"), body.get("favorite", False)
    extra -= {"period", "game", "favorite"}
    if (extra - ({"from", "to"} if period == "custom" else set())
            or game not in ("all", "apex", "r6") or type(favorite) is not bool
            or period not in ("today", "custom", *_WINDOWS)):
        raise ValueError(_INVALID)
    now = now or datetime.now()
    current = now.timestamp()
    if period == "custom":
        first, last = _day(body.get("from")), _day(body.get("to"))
        if first > last:
            raise ValueError(_DATES)
    elif period == "today":
        first = last = now.date()

    def in_window(stamp):
        if period in _WINDOWS:
            return current - _WINDOWS[period] * 86400 <= stamp <= current
        return first <= datetime.fromtimestamp(stamp, now.tzinfo).date() <= last and stamp <= current

    rows = _Scope()
    if hasattr(type(archive), "edit_candidates"):
        rows.extend(archive.edit_candidates(game, favorite, in_window, rows.analyses))
    else:
        rows.extend(c for c in archive.iter_clips() if game in ("all", c["game"])
                    and (not favorite or c["favorite"]) and in_window(c["recordedAt"]))
    rows.sort(key=_priority, reverse=True)
    return rows


def _ranges(clip, cuts, times, budget):
    """Prioritize confirmed kills within each disjoint range, never its bounding box."""
    choices = []
    for cut in cuts:
        if cut.get("preserved") or cut.get("roundSummary"):
            continue
        for part in cut["ranges"]:
            a, b = part["start"], part["end"]
            hits = times[bisect_left(times, a):bisect_left(times, b)]
            if not hits or b - a < .1 - 1e-8:
                continue
            start, end = _window(hits, a, b, budget / 60, 3 if clip["game"] == "apex" else 1.5)
            count = bisect_left(times, end) - bisect_left(times, start)
            if count:
                choices.append((count, cut["rating"], start, end))
    return sorted(choices, key=lambda row: (-row[0], -row[1], row[2]))


class _Selection:
    """Give Studio only the selected source snapshot, without re-reading the entire library."""
    def __init__(self):
        self.rows = {}
        self.analyses = {}

    def clips(self):
        return list(self.rows.values())

    def analysis(self, key):
        return self.analyses[key]


def pick(clip, times, cuts, frames, slots, *, single, first):
    """Return the exact disjoint ranges used by both Quick Create and review."""
    key = clip["id"]
    parts, kills = [], 0
    # Reserve room for a second source even on a 30-second reel.
    budget = frames // 2 if not single and first else frames
    sequence = None
    # A single-recording edit can include several distinct rounds. Keep
    # its existing chronological assembly when one round cannot cover it.
    if any(c.get("wipePlan") or c.get("killFallback") for c in cuts) or (
            clip["game"] == "r6" and (not single or any(c["kills"] == len(times) for c in cuts))):
        sequence = _sequence_pick(cuts, times, budget, slots)
    if sequence is not None:
        choices = [(bisect_left(times, p["end"]) - bisect_left(times, p["start"]),
                    p["rating"], p["start"], p["end"]) for p in sequence]
    else:
        choices = _ranges(clip, cuts, times, frames if single else min(budget, 18 * 60))
    for count, _, start, end in choices:
        length = round((end - start) * 60)
        if length > frames or any(p["id"] == key and p["start"] < end and start < p["end"] for p in parts):
            continue
        parts.append(dict(id=key, start=start, end=end, speed=1, volume=100))
        frames -= length
        kills += count
        if sequence is None and (not single or len(parts) == slots or frames < 120):
            break
    if single:
        parts.sort(key=lambda p: p["start"])
    return parts, kills


def assemble(selected, tracks, body, parts, kills, matched):
    limit = body.get("duration", 60)
    draft = dict(preset="selection", ids=list(selected.rows), parts=parts, overlays=[],
                 keyframes=[], captions=[], effects=[], duration=limit, aspect=body.get("aspect", "16:9"),
                 fit=body.get("fit", "blur"), quality="1080", transition=body.get("transition", "cut"), transitionMs=350,
                 intro="", watermark="", gameVolume=100, musicVolume=40)
    review = plan_montage(selected, tracks, draft)
    stamps = [{field: clip[field] for field in ("id", "size", "mtime")} for clip in selected.clips()]
    return dict(edit=dict(body=draft, head=0, music=None), sources=stamps, duration=review["duration"],
                kills=kills, matched=matched, skipped=matched - len(stamps))


def generate(archive, tracks, body, *, get_profile=None, now=None, rows=None, checkpoint=None):
    """Return a reviewed, editable Studio draft. No paths, music tokens or output files.

    Only a worker's own unmodified candidates() result from the same validated
    request can be reused. If an analysis changed, read a fresh snapshot.
    """
    if rows is None:
        rows = candidates(archive, body, now=now)
    single = body["mode"] == "single"
    limit = body.get("duration", 60)
    frames = limit * 60
    selected, parts, seen = _Selection(), [], set()
    cached = getattr(rows, "analyses", {})
    kills = 0
    for clip in rows:
        if len(parts) >= MAX_PARTS or frames < 120:
            break
        if checkpoint:
            checkpoint()
        key = clip["id"]
        identity = clip.get("duplicate") or key
        if identity in seen or clip.get("clipKills") == 0 or not .1 <= (clip.get("duration") or 0) <= 86401:
            continue
        analysis = cached[key] if key in cached else archive.analysis(key)
        times = kill_times(clip, analysis)
        if not times:
            continue
        profile = get_profile(clip["game"]) if get_profile else None
        cuts = suggestions(clip, analysis, profile=profile, automatic=True)["cuts"]
        chosen, count = pick(clip, times, cuts, frames, MAX_PARTS - len(parts),
                             single=single, first=not seen)
        if not chosen:
            if single:
                raise ValueError(_UNSAFE)
            continue
        selected.rows[key] = clip
        selected.analyses[key] = analysis
        seen.add(identity)
        parts.extend(chosen)
        frames -= sum(round((p["end"] - p["start"]) * 60) for p in chosen)
        kills += count

    if single and not parts:
        raise ValueError(_NO_KILL)
    if not single and len(seen) < 2:
        raise ValueError(_TOO_FEW)
    return assemble(selected, tracks, body, parts, kills, len(rows))
