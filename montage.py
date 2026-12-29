"""Select local highlights and turn a reviewed timeline into render inputs."""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, datetime, timedelta
import re

import studio
import rhythm
import studio_plus
from integrity import annotate
import workbench
from autoclip import selected_kills, suggestions
from credits import kill_times
from montage_render import (MAX_DURATION, MAX_PARTS, SPEEDS, TRANSITIONS, _timeline,
                            montage_duration, overlay_span, render_montage)


LENGTHS = (60, 30, *range(120, MAX_DURATION + 1, 60))


def _volume(value):
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("音量应为 0 到 100 的整数。")
    return value


def _validate(body):
    opts = {}
    for key, allowed in {
        "preset": ("custom", "today", "week", "character", "selection"),
        "game": ("all", "apex", "r6"), "duration": LENGTHS,
        "aspect": ("16:9", "9:16", "source", "4:3"), "fit": ("blur", "contain", "cover", "stretch", "hud", "image"),
        "quality": ("1080", "720"),
    }.items():
        value = body.get(key, allowed[0])
        if type(value) is not type(allowed[0]) or value not in allowed:
            raise ValueError("请检查合集选项。")
        opts[key] = value
    if opts["fit"] == "image":
        opts["backdrop"] = studio_plus.image_key(body.get("backdrop"))
    opts["transition"] = body.get("transition", "cut")
    if opts["transition"] not in TRANSITIONS:
        raise ValueError("不支持的转场。")
    ms = body.get("transitionMs", 350)
    if type(ms) is not int or not 150 <= ms <= 1000:
        raise ValueError("转场时长应为 150 到 1000 毫秒的整数。")
    opts["transitionMs"] = ms
    for key, limit in (("musicAt", MAX_DURATION), ("musicStart", 86400)):
        value = body.get(key, 0)
        if type(value) not in (int, float) or not 0 <= value < limit:
            raise ValueError("请检查配乐起点和插入位置。")
        opts[key] = value
    for key, limit in (("intro", 48), ("watermark", 32), ("character", 128)):
        text = body.get(key, "")
        if not isinstance(text, str) or len(text) > limit or re.search(r"[\x00-\x1f\ud800-\udfff]", text):
            raise ValueError("请检查文字长度或特殊字符。")
        opts[key] = text.strip()
    for key, default in (("gameVolume", 75), ("musicVolume", 40)):
        opts[key] = _volume(body.get(key, default))
    for key in ("favorite", "sync", "filtered"):
        opts[key] = body.get(key, False)
        if type(opts[key]) is not bool:
            raise ValueError("无效的开关。")
    if opts["preset"] == "character" and not opts["character"]:
        raise ValueError("请选择角色或干员。")
    # Explicit IDs are also used by the dashboard and the filtered library.
    # Only a hand-picked list may use excerpts without a timed elimination.
    opts["manual"] = opts["preset"] == "selection" and not opts["filtered"]
    return opts


def _priority(clip):
    count = clip.get("clipKills")
    if count is None:
        count = len(kill_times(clip))
    delta = clip.get("damageDelta") if clip["game"] == "apex" else 0
    return count, delta or 0, clip.get("rating") or 0, bool(clip.get("favorite")), clip["recordedAt"]


def _scope(archive, body, opts, analyses):
    """Look up an explicit timeline and any off-list overlays in one snapshot."""
    if opts["preset"] != "selection":
        return archive.clips()
    ids = body.get("ids", [])
    if (not isinstance(ids, list) or len(ids) > 20000 or
            any(not isinstance(k, str) or not re.fullmatch("[a-f0-9]{24}", k) for k in ids)):
        raise ValueError("请从本地录像库选片。")
    if not hasattr(type(archive), "selection"):
        return archive.clips()
    keys = set(ids)
    overlays = body.get("overlays", [])
    if isinstance(overlays, list) and len(overlays) <= 6:
        keys.update(row["id"] for row in overlays if isinstance(row, dict)
                    and isinstance(row.get("id"), str) and re.fullmatch("[a-f0-9]{24}", row["id"]))
    # Very large filtered selections may contain thousands of unchosen clips.
    # Keep analyses only for small previews, never for a reviewed export.
    clips = []
    for clip, analysis in archive.selection(keys):
        clips.append(clip)
        if analyses is not None and len(keys) <= MAX_PARTS + 6:
            analyses[clip["id"]] = analysis
    return clips


def _candidates(clips, body, opts, today):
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
    if preset == "selection":
        ids = body.get("ids", [])
        index = {c["id"]: c for c in clips}
        clips = [index[k] for k in dict.fromkeys(ids) if k in index]
    if not opts["manual"]:
        # Skip empty detections before loading per-file analyses, particularly
        # for large collections. Reviewed ranges keep the same duplicate order
        # but never require kills, so players can still move either endpoint.
        if "parts" not in body:
            clips = [c for c in clips if c.get("clipKills") != 0]
        clips = sorted(clips, key=_priority, reverse=True)
    found, seen = {}, set()
    for c in clips:
        if opts["game"] not in ("all", c["game"]) or (opts["favorite"] and not c["favorite"]):
            continue
        if opts["character"] and (c.get("character") or "").casefold() != opts["character"].casefold():
            continue
        if not first <= datetime.fromtimestamp(c["recordedAt"]).date() <= last:
            continue
        identity = c.get("duplicate") or c["id"]
        if identity not in seen and .1 <= (c.get("duration") or 0) <= 86401:
            found[c["id"]] = c
            seen.add(identity)
    return found


def _range(raw, library):
    key = raw.get("id") if isinstance(raw, dict) else None
    if not isinstance(key, str) or key not in library:
        raise ValueError("选段不在当前范围，请重新选片。")
    a, b = raw.get("start"), raw.get("end")
    duration = library[key].get("duration") or 0
    if (type(a) not in (int, float) or type(b) not in (int, float)
            or not 0 <= a < b <= duration <= 86401 or b-a < .099999999):
        raise ValueError("请检查选段的起止位置。")
    return key, a, b


def _overlays(posted, clips, total, export):
    if not isinstance(posted, list) or len(posted) > 6:
        raise ValueError("画中画最多可添加 6 段。")
    if not posted:
        return []
    library = {c["id"]: c for c in clips}
    items, spans = [], []
    for raw in posted:
        key, a, b = _range(raw, library)
        start, stop = overlay_span(raw, total, spans)
        spans.append((start, stop))
        item = dict(id=key, start=a, end=b, at=start/60, width=raw["width"], corner=raw["corner"])
        clip = library[key]
        if export:
            item.update(path=clip["path"])
        else:
            item.update(title=clip["title"], game=clip["game"], frames=stop-start)
        items.append(item)
    return items


def _window(times, lo, hi, span, tail):
    """Keep the most kills possible, preferring a tighter streak on ties."""
    if hi - lo <= span:
        return lo, hi
    start, left, best = lo, 0, (0, 0)
    for right, stamp in enumerate(times):
        while stamp - times[left] >= span:  # [start, end)
            left += 1
        spread = stamp - times[left]
        score = (right - left + 1, -spread)
        if score > best:
            best = score
            # Keep room for the approach as well as the kill confirmation.
            after = min(tail, .3 * (span - spread))
            start = max(lo, min(hi - span, stamp + after - span))
    return start, min(hi, start + span)


def _sequence_pick(choices, times, budget, slots):
    """Keep an R6 round or a grouped Apex fight together, including distant kills."""
    best = max(choices, key=lambda c: (bool(c.get("wipePlan")), c["kills"], c["rating"]), default=None)
    if not best:
        return None
    fallback = best.get("killFallback")
    wipe = best.get("wipePlan")
    if not wipe and not fallback and ("roundStart" not in best or best["kills"] < 2):
        return None

    def frames(parts):
        return sum(round((p["end"] - p["start"]) * 60) for p in parts)

    ranges = best["ranges"]
    protected = best.get("protectedRanges") if wipe else None
    if wipe and (not protected or len(protected) != len(ranges) or
                 any(not p["start"] <= zone["start"] < zone["end"] <= p["end"]
                     for p, zone in zip(ranges, protected))):
        return []
    if (wipe or fallback) and frames(ranges) > budget:
        # Trim shared padding by encounter, not by kill count. A rapid double
        # needs almost the same space as a single. Use the available time
        # before splitting a longer streak into per-hit windows.
        padding = []
        for i, p in enumerate(ranges):
            a, b = p["start"], p["end"]
            hits = times[bisect_left(times, a):bisect_left(times, b)]
            if not hits:
                return []
            if wipe:
                zone = protected[i]
                padding.append((a, b, zone["start"], zone["end"]))
            else:
                padding.append((a, b, max(a, hits[0]-1), min(b, hits[-1]+.6)))
        minimum = sum(round((hi-lo)*60) for _, _, lo, hi in padding)
        if minimum <= budget:
            spare = budget - minimum
            extra = frames(ranges) - minimum
            trimmed = []
            for a, b, lo, hi in padding:
                gain = round((b-a)*60) - round((hi-lo)*60)
                length = (round((hi-lo)*60) + gain * spare // extra) / 60
                margin = (lo-a) + (b-hi)
                keep = min(1., max(0., length-(hi-lo)) / margin) if margin else 0.
                trimmed.append(dict(start=lo-(lo-a)*keep, end=hi+(b-hi)*keep))
            ranges = trimmed
    if frames(ranges) > budget:
        if wipe:
            # Never split the knockdown-to-settlement interval into per-kill windows.
            return []
        # Trim padding before dropping a fight. Never use the bounding box,
        # which can contain minutes of downtime between two short duels.
        per_hit = budget // best["kills"]
        if per_hit < 120:
            return []
        span = per_hit / 60
        compact = []
        for part in ranges:
            lo, hi = part["start"], part["end"]
            for t in times[bisect_left(times, lo):bisect_left(times, hi)]:
                a, b = _window([t], lo, hi, span, 3 if fallback else 1.5)
                if compact and a <= compact[-1]["end"]:
                    compact[-1]["end"] = max(compact[-1]["end"], b)
                else:
                    compact.append(dict(start=a, end=b))
        ranges = compact
    if (len(ranges) > slots or frames(ranges) > budget
            or any(p["end"] - p["start"] < .1 - 1e-8 for p in ranges)
            or sum(bisect_left(times, p["end"]) - bisect_left(times, p["start"])
                   for p in ranges) != best["kills"]):
        return []
    result = [dict(p, reason=best["reason"], rating=best["rating"]) for p in ranges]
    if wipe:
        for part, zone in zip(result, protected):
            part["_protected"] = zone  # Internal guard for music alignment only.
    return result


def _picks(clip, analysis, opts, remaining, slots, profile=None):
    times = sorted(kill_times(clip, analysis))
    if not times and not opts["manual"]:
        return []
    choices = suggestions(clip, analysis, profile=profile, automatic=not opts["manual"])["cuts"] if times else []
    if choices and all(c.get("preserved") for c in choices):
        # A safety fallback must never become a truncated highlight.
        if opts["manual"] and round(clip["duration"] * 60) <= remaining:
            return [dict(id=clip["id"], start=0, end=clip["duration"], reason="保留原片", rating=clip.get("rating"))]
        return []
    if not choices:
        if not opts["manual"]:
            return []
        length = min(remaining / 60, 8, clip["duration"])
        start = (clip["duration"] - length) / 2
        return [dict(id=clip["id"], start=start, end=start + length, reason="无时间标记 · 居中取段",
                     rating=clip.get("rating"))]
    apex = clip["game"] == "apex"
    if any(c.get("wipePlan") for c in choices) or (
            not opts["manual"] and (not apex or any(c.get("killFallback") for c in choices))):
        sequence = _sequence_pick(choices, times, remaining, slots)
        if sequence is not None:
            return [dict(p, id=clip["id"]) for p in sequence]
    span = min(remaining / 60, 18 if apex else 16)
    best, part = None, None
    for cut in choices:
        if cut.get("roundSummary"):
            continue
        lo, hi = cut["start"], cut["end"]
        marks = times[bisect_left(times, lo):bisect_left(times, hi)]
        if not marks or cut.get("preserved") or hi - lo < .1 - 1e-8:
            continue
        start, end = _window(marks, lo, hi, span, 3 if apex else 1.5)
        kept = marks[bisect_left(marks, start):bisect_left(marks, end)]
        if not kept:
            continue
        score = (len(kept), kept[0] - kept[-1], cut["rating"])
        if best is None or score > best:
            best = score
            reason = cut["reason"] if (start, end) == (lo, hi) else f"{len(kept)} 击杀"
            part = dict(id=clip["id"], start=start, end=end, reason=reason, rating=cut["rating"])
    return [part] if part else []


def _align(parts, opts, track, library, analyses):
    """Move a join while keeping the combined duration and both kill counts."""
    if not (opts["sync"] and track and track["beats"]):
        return 0
    count = 0
    for i, (left, right) in enumerate(zip(parts, parts[1:])):
        _, overlaps, total = _timeline(parts, opts)
        # Align the midpoint of the actual overlap, including shortened joins.
        boundary = montage_duration(parts[:i+1], opts) - overlaps[i]/120
        if boundary < opts["musicAt"]:
            continue
        boundary += opts["musicStart"] - opts["musicAt"]
        offset = boundary % track["duration"]
        near = min((t + loop*track["duration"] for t in track["beats"] for loop in (-1, 0, 1)),
                   key=lambda t: abs(t-offset))
        shift = round((near-offset)*60)/60
        if abs(shift) > .32 or boundary + shift < opts["musicStart"]:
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
            zone = part.get("_protected")
            if (start < 0 or length < .8 or
                    (zone and (start > zone["start"] or end < zone["end"])) or
                    any((a <= t < b) != (start <= t < end) for t in kill_times(clip, analysis)) or
                    selected_kills(clip, analysis, a, b) != selected_kills(clip, analysis, start, end)):
                break
            adjusted.append(dict(part, start=start, end=end))
        if len(adjusted) == 2:
            candidate = parts[:i] + adjusted + parts[i+2:]
            # A short segment may force an adjoining transition to shrink.
            if _timeline(candidate, opts)[1:] == (overlaps, total):
                parts[i:i+2] = adjusted
                count += 1
    return count


def plan_montage(archive, tracks, body, *, export=False, today=None, get_profile=None):
    opts = _validate(body)
    opts["music"], track = tracks.get(body.get("music", ""))
    today = today or date.today()
    parts, analyses = [], {}
    clips = _scope(archive, body, opts, None if export else analyses)
    library = _candidates(clips, body, opts, today)
    reviewed = "parts" in body or export
    if reviewed:
        posted = body.get("parts")
        if not isinstance(posted, list) or not 1 <= len(posted) <= MAX_PARTS:
            raise ValueError(f"请选择 1 至 {MAX_PARTS} 个片段。")
        for raw in posted:
            key, a, b = _range(raw, library)
            clip = library[key]
            speed = raw.get("speed", 1)
            if type(speed) not in (int, float) or speed not in SPEEDS:
                raise ValueError("不支持的播放速度。")
            part = dict(id=key, start=a, end=b, reason="已选片段", rating=clip.get("rating"),
                        speed=speed, volume=_volume(raw.get("volume", 100)))
            if "transition" in raw:
                if raw["transition"] not in TRANSITIONS:
                    raise ValueError("不支持的转场。")
                part["transition"] = raw["transition"]
            parts.append(part)
            if not export and key not in analyses:
                analyses[key] = archive.analysis(key)
    else:
        for key, clip in library.items():
            elapsed = montage_duration(parts, opts) if parts else (2 if opts["intro"] else 0)
            remaining = round((opts["duration"]-elapsed)*60)
            if remaining < 120 or len(parts) == MAX_PARTS:
                break
            if parts and opts["transition"] not in ("cut", "fade"):
                remaining += min(round(opts["transitionMs"]*.06),
                                 round((parts[-1]["end"]-parts[-1]["start"])*60)//2)
            if key not in analyses:
                analyses[key] = archive.analysis(key)
            chosen = _picks(clip, analyses[key], opts, remaining, MAX_PARTS - len(parts),
                            get_profile(clip["game"]) if get_profile else None)
            if chosen and montage_duration(parts + chosen, opts) <= opts["duration"]:
                parts.extend(chosen)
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
        warning = ("没有合适的选段，请调整日期、先分析录像或手选片段。" if opts["manual"] else
                   "未找到可安全选取的击杀，请调整范围、分析录像或手选片段。")
        if not opts["manual"] and any(c.get("clipKills") for c in library.values()):
            warning = "已确认击杀，但交战边界不确定或选段超出时长。请分析画面、延长目标时长或手选原片。"
        return dict(parts=[], overlays=[], keyframes=[], captions=[], effects=[],
                    matched=len(library), duration=0, synced=0,
                    warning=warning)
    # A one-shot command produces ordinary, fully reviewable ranges and a
    # soundtrack offset. Exports and subsequent edits never realign silently.
    if "rhythm" in body:
        if export or not reviewed:
            raise ValueError("请检查合集选项。")
        rhythm_report = rhythm.apply(parts, opts, track, library, analyses, body)
        synced = rhythm_report["aligned"]
    else:
        rhythm_report = None
        synced = 0 if reviewed else _align(parts, opts, track, library, analyses)
    frames, overlaps, total = _timeline(parts, opts)
    duration = total/60
    if duration > MAX_DURATION:
        raise ValueError(f"成片最长为 {MAX_DURATION // 60} 分钟。")
    if ((not track and (opts["musicStart"] or opts["musicAt"])) or
            (track and (opts["musicStart"] >= track["duration"] or opts["musicAt"] >= duration))):
        raise ValueError("请检查配乐起点和插入位置。")
    opts["overlays"] = _overlays(body.get("overlays", []), clips, total, export)
    if body.get("audioDesk") is not None:
        opts["audioDesk"] = workbench.validate(body["audioDesk"],
                                               {p["id"] for p in parts} if export else None)
    edits = studio.validate(body, total)
    opts.update(edits)
    if export:
        # Render exactly the reviewed timestamps. Never accept paths from a draft.
        opts["name"] = "Clip Archive-" + today.isoformat()
        return [dict(p, path=library[p["id"]]["path"]) for p in parts], opts
    cursor = total - sum(frames) + sum(overlaps)
    for p, length, overlap in zip(parts, frames, [0] + overlaps):
        p.pop("_protected", None)
        cursor -= overlap
        clip = library[p["id"]]
        analysis = analyses[p["id"]]
        count = (selected_kills(clip, analysis, p["start"], p["end"]) if reviewed or opts["manual"] else
                 sum(p["start"] <= t < p["end"] for t in kill_times(clip, analysis)))
        p.update(title=clip["title"], game=clip["game"], frames=length, overlap=overlap,
                 offset=cursor/60, speed=p.get("speed", 1), volume=p.get("volume", 100),
                 kills=count)
        cursor += length
    warnings = []
    if any("居中" in p["reason"] for p in parts):
        warnings.append("部分录像缺少事件时间，已居中取段，请预览。")
    if opts["duration"]-duration >= 1:
        warnings.append("保留实际选段长度，不重复填充。")
    if duration > opts["duration"]:
        warnings.append("手动剪辑超出目标时长，将按实际时长导出。")
    annotate(parts, library, analyses)
    return dict(parts=parts, overlays=opts["overlays"], duration=duration, synced=synced, matched=len(library),
                warning=" ".join(warnings), **({"rhythm": rhythm_report} if rhythm_report else {}), **edits)


def produce(media, archive, parts, settings, progress):
    rows = parts + settings.get("overlays", [])
    keys = {row["id"] for row in rows}
    if hasattr(type(archive), "media_sources"):
        sources = archive.media_sources(keys)
    else:
        sources = {key: archive.get(key) for key in keys}
    for row in rows:
        clip = sources.get(row["id"])
        if not clip or clip["path"] != row["path"]:
            raise ValueError("录像来源已变化，请重新选片。")
    # Repeated kills in the same round share a track preference. Muted
    # excerpts must never override another excerpt's choice from this source.
    audio = {}
    desk = workbench.validate(settings.get("audioDesk"), {p["id"] for p in parts})
    if desk:
        # An override bypasses recorder defaults but must still check the
        # file's current size, modification time and stream count.
        for key, row in desk["clips"].items():
            if len(media.export_tracks(sources[key], "custom")) != len(row["levels"]):
                raise ValueError("录像音轨已变化，请重新打开。")
    for p in parts:
        key = p["id"]
        if not settings["gameVolume"] or not p.get("volume", 100):
            p["audio"], p["mix"] = -1, None
            continue
        if desk and key in desk["clips"]:
            p["audio"], p["mix"], _ = workbench.route(desk["clips"][key])
            continue
        if key not in audio:
            clip = sources[key]
            audio[key] = media.audio_profiles.for_export(media, clip)
        selection = audio[key]
        p["audio"], p["mix"] = selection["audio"], selection["mix"]
    # Muted or picture-in-picture sources bypass the audio probe. Check
    # their file versions too, especially after waiting behind a long job.
    probed = set(audio) | (set(desk["clips"]) if desk else set())
    for key in keys - probed:
        media.export_tracks(sources[key], "mute")
    if settings.get("fit") == "image":
        folder = getattr(media, "data_dir", media.exports.parent)
        settings["_background"] = studio_plus.Backgrounds(folder).path(settings["backdrop"])
    return render_montage(media.exports, parts, settings, progress)
