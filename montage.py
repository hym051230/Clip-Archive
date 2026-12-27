"""Select local highlights and turn a reviewed timeline into render inputs."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import re

from autoclip import selected_kills, suggestions
from montage_render import montage_duration, render_montage


def _validate(body):
    opts = {}
    for key, allowed in {
        "preset": ("custom", "today", "week", "character", "selection"),
        "game": ("all", "apex", "r6"), "duration": (60, 30, 180),
        "aspect": ("16:9", "9:16", "source", "4:3"), "fit": ("blur", "contain", "cover"),
        "quality": ("1080", "720"), "transition": ("cut", "crossfade", "fade"),
    }.items():
        value = body.get(key, allowed[0])
        if type(value) is not type(allowed[0]) or value not in allowed:
            raise ValueError("请检查合集选项。")
        opts[key] = value
    for key, limit in (("intro", 48), ("watermark", 32), ("character", 128)):
        text = body.get(key, "")
        if not isinstance(text, str) or len(text) > limit or re.search(r"[\x00-\x1f\ud800-\udfff]", text):
            raise ValueError("请检查文字长度或特殊字符。")
        opts[key] = text.strip()
    for key, default in (("gameVolume", 75), ("musicVolume", 40)):
        value = body.get(key, default)
        if type(value) is not int or not 0 <= value <= 100:
            raise ValueError("音量应为 0 到 100 的整数。")
        opts[key] = value
    for key in ("favorite", "sync"):
        opts[key] = body.get(key, False)
        if type(opts[key]) is not bool:
            raise ValueError("无效的开关。")
    if opts["preset"] == "character" and not opts["character"]:
        raise ValueError("请选择角色或干员。")
    return opts


def _candidates(archive, body, opts, today):
    preset = opts["preset"]
    first, last = date.min, date.max
    if preset == "today":
        first = last = today
    elif preset == "week":
        first, last = today - timedelta(days=today.weekday()), today
    elif preset == "custom":
        for key in ("from", "to"):
            value = body.get(key, "")
            if not isinstance(value, str) or (value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
                raise ValueError("请检查日期。")
        first = date.fromisoformat(body["from"]) if body.get("from") else first
        last = date.fromisoformat(body["to"]) if body.get("to") else last
        if first > last:
            raise ValueError("起始日期不能晚于结束日期。")
    clips = archive.clips()
    if preset == "selection":
        ids = body.get("ids", [])
        if (not isinstance(ids, list) or len(ids) > 20000 or
                any(not isinstance(k, str) or not re.fullmatch("[a-f0-9]{24}", k) for k in ids)):
            raise ValueError("请从本地录像库选片。")
        index = {c["id"]: c for c in clips}
        clips = [index[k] for k in dict.fromkeys(ids) if k in index]
    else:
        clips.sort(key=lambda c: (c.get("rating") or 0, c.get("kills") or 0,
                                  c.get("favorite"), c["recordedAt"]), reverse=True)
    found, seen = {}, set()
    for c in clips:
        if opts["game"] not in ("all", c["game"]) or (opts["favorite"] and not c["favorite"]):
            continue
        if opts["character"] and (c.get("character") or "").casefold() != opts["character"].casefold():
            continue
        if not first <= datetime.fromtimestamp(c["recordedAt"]).date() <= last:
            continue
        if preset == "week" and not c.get("kills"):
            continue
        identity = c.get("duplicate") or c["id"]
        if identity not in seen and .1 <= (c.get("duration") or 0) <= 86401:
            found[c["id"]] = c
            seen.add(identity)
    return found


def _pick(clip, analysis, opts, remaining):
    choices = suggestions(clip, analysis)["cuts"]
    if opts["preset"] == "week":
        choices = [c for c in choices if c.get("kills")]
    if choices:
        best = max(choices, key=lambda c: (c["rating"], c.get("kills") or 0))
        lo, hi, reason = best["start"], best["end"], best["reason"]
        rating = best["rating"]
    else:
        # Do not invent event times for a whole-file kill count.
        if opts["preset"] == "week":
            return None
        lo, hi, rating, reason = 0, clip["duration"], clip.get("rating"), "无时间标记 · 居中取段"
    limit = min(remaining, 18*60 if clip["game"] == "apex" else 16*60)
    if not choices:
        limit = min(limit, 8*60)
    length = min(round((hi-lo)*60), limit)
    if length < 6 or (length < 120 and hi-lo > 2):
        return None
    if length/60 < hi-lo:
        if choices:
            lo = hi-length/60
        else:
            lo = max(0, (hi+lo-length/60)/2)
            hi = lo+length/60
    return dict(id=clip["id"], start=lo, end=hi, reason=reason, rating=rating)


def _align(parts, opts, track, library, analyses):
    """Move a join while keeping the combined duration and both kill counts."""
    if not (opts["sync"] and track and track["beats"]):
        return 0
    count = 0
    for i, (left, right) in enumerate(zip(parts, parts[1:])):
        boundary = montage_duration(parts[:i+1], opts)
        if opts["transition"] == "crossfade":
            if min(p["end"]-p["start"] for p in (left, right)) < 1.1:
                continue
            boundary -= .175
        offset = boundary % track["duration"]
        near = min((t + loop*track["duration"] for t in track["beats"] for loop in (-1, 0, 1)),
                   key=lambda t: abs(t-offset))
        shift = round((near-offset)*60)/60
        if abs(shift) > .32:
            continue
        # Slide each interval toward available context if it cannot be
        # extended at the seam (e.g. the last frame of the source).
        adjusted = []
        for part, delta in ((left, shift), (right, -shift)):
            clip, analysis = library[part["id"]], analyses[part["id"]]
            a, b = part["start"], part["end"]
            length = b-a+delta
            start = min(max(a if part is left else a-delta, 0), clip["duration"]-length)
            end = min(clip["duration"], start + length)
            if (start < 0 or length < .8 or
                    selected_kills(clip, analysis, a, b) != selected_kills(clip, analysis, start, end)):
                break
            adjusted.append((part, start, end))
        if len(adjusted) == 2:
            for part, start, end in adjusted:
                part.update(start=start, end=end)
            count += 1
    return count


def plan_montage(archive, tracks, body, *, export=False, today=None):
    opts = _validate(body)
    opts["music"], track = tracks.get(body.get("music", ""))
    today = today or date.today()
    library = _candidates(archive, body, opts, today)
    parts, analyses = [], {}
    if "parts" in body or export:
        posted = body.get("parts")
        if not isinstance(posted, list) or not 1 <= len(posted) <= 24:
            raise ValueError("请选择 1 至 24 个片段。")
        for raw in posted:
            key = raw.get("id") if isinstance(raw, dict) else None
            if not isinstance(key, str) or key not in library:
                raise ValueError("选段不在当前范围，请重新选片。")
            clip = library[key]
            a, b = raw.get("start"), raw.get("end")
            if (type(a) not in (int, float) or type(b) not in (int, float)
                    or not 0 <= a < b <= clip["duration"] or b-a < .099999999):
                raise ValueError("请检查选段的起止位置。")
            parts.append(dict(id=key, start=a, end=b, reason="已选片段", rating=clip.get("rating")))
            analyses[key] = archive.analysis(key)
    else:
        for key, clip in library.items():
            elapsed = montage_duration(parts, opts) if parts else (2 if opts["intro"] else 0)
            remaining = round((opts["duration"]-elapsed)*60)
            if remaining < 120 or len(parts) == 24:
                break
            if parts and opts["transition"] == "crossfade":
                remaining += min(21, round((parts[-1]["end"]-parts[-1]["start"])*60)//2)
            analyses[key] = archive.analysis(key)
            part = _pick(clip, analyses[key], opts, remaining)
            if not part:
                continue
            if montage_duration(parts+[part], opts) <= opts["duration"]:
                parts.append(part)
        # A sub-two-second tail is better spent on the preceding play's
        # lead-in than on an unrelated fragment without its context.
        if parts:
            gap = opts["duration"]-montage_duration(parts, opts)
            if 0 < gap < 2:
                tail = parts[-1]
                extra = min(gap, tail["start"])
                tail["start"] -= extra
                tail["end"] = min(library[tail["id"]]["duration"], tail["end"]+gap-extra)
    if not parts:
        return dict(parts=[], matched=len(library), duration=0, synced=0,
                    warning="没有合适的选段，请调整日期、先分析录像或手选片段。")
    if montage_duration(parts, opts) > opts["duration"]:
        raise ValueError("合集超过目标时长，请移除选段或重新生成。")
    if export:
        # Render exactly the reviewed timestamps. Never accept paths from a draft.
        opts["name"] = "Clip Archive-" + today.isoformat()
        return [dict(p, path=library[p["id"]]["path"]) for p in parts], opts
    synced = _align(parts, opts, track, library, analyses)
    for p in parts:
        clip = library[p["id"]]
        p.update(title=clip["title"], game=clip["game"],
                 kills=selected_kills(clip, analyses[p["id"]], p["start"], p["end"]))
    duration = montage_duration(parts, opts)
    warnings = []
    if any("居中" in p["reason"] for p in parts):
        warnings.append("部分录像缺少事件时间，已居中取段，请预览。")
    if opts["duration"]-duration >= 1:
        warnings.append("保留实际选段长度，不重复填充。")
    return dict(parts=parts, duration=duration, synced=synced, matched=len(library),
                warning=" ".join(warnings))


def produce(media, archive, parts, settings, progress):
    for p in parts:
        clip = archive.get(p["id"])
        if not clip or clip["path"] != p["path"]:
            raise ValueError("录像来源已变化，请重新选片。")
        options = media.audio_options(clip) if settings["gameVolume"] else []
        p["audio"] = next((x["index"] for x in options if x["recommended"]), 0 if options else -1)
    return render_montage(media.exports, parts, settings, progress)
