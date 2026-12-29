"""Apply an explicit Studio style to reviewed footage, once, before export."""
from bisect import bisect_left
from collections import Counter

from credits import kill_times
from montage_render import MAX_DURATION, _timeline


# global transition, original gain, music gain, optional highlight speed
STYLES = {
    "competitive": ("cut", 100, 18, 1),
    "montage": ("cut", 65, 60, .75),
    "cinematic": ("crossfade", 50, 55, .5),
    "funny": ("fade", 100, 22, 1),
    "minimal": ("cut", 85, 30, 1),
}


def _clock(parts, opts):
    frames, overlaps, total = _timeline(parts, opts)
    cursor = total - sum(frames) + sum(overlaps)
    offsets = []
    for length, overlap in zip(frames, [0]+overlaps):
        cursor -= overlap
        offsets.append(cursor/60)
        cursor += length
    return offsets, overlaps, total


def _hits(part, times):
    return [t for t in times if part["start"] <= t < part["end"]]


def _moment(part, offset, hit):
    return offset + (hit - part["start"]) / part.get("speed", 1)


def _distance(t, beats, duration):
    i = bisect_left(beats, t)
    return min((beats[i] if i < len(beats) else beats[0]+duration)-t,
               t-(beats[i-1] if i else beats[-1]-duration))


def _safe_transition(parts, opts, hits, transition, limit):
    """Don't introduce a fade over a hit or move it before the music starts."""
    if transition == opts["transition"]:
        return transition
    before, _, _ = _clock(parts, opts)
    proposed = dict(opts, transition=transition)
    after, joins, length = _clock(parts, proposed)
    if length > limit or opts["musicAt"] >= length/60:
        return opts["transition"]
    fade = round(opts.get("transitionMs", 350)*.06)
    for i, p in enumerate(parts):
        speed = p.get("speed", 1)
        if any(_moment(p, after[i], t) < opts["musicAt"] <= _moment(p, before[i], t)
               for t in hits[i]):
            return opts["transition"]
        if i == 0 or "transition" in p or transition == "cut":
            continue
        span = (fade if transition == "fade" else joins[i-1])/60
        left = parts[i-1]
        if (any((t-p["start"])/speed < span for t in hits[i])
                or any((left["end"]-t)/left.get("speed", 1) <= span for t in hits[i-1])):
            return opts["transition"]
    return transition


def _extend(parts, opts, index, delta, limit, times, clip, *, tail):
    """Only add unused footage. Return the change in output duration in frames."""
    part = parts[index]
    _, joins, total = _clock(parts, opts)
    if not 0 < delta <= 22 or total+delta > limit:
        return 0
    adjusted = dict(part)
    key = "end" if tail else "start"
    adjusted[key] = round(part[key] + (1 if tail else -1)*delta*part.get("speed", 1)/60, 8)
    a, b = sorted((part[key], adjusted[key]))
    if a < 0 or b > clip["duration"] or any(a <= t < b for t in times):
        return 0
    if any(p["id"] == part["id"] and p["start"] < b and a < p["end"] for p in parts):
        return 0
    trial = parts[:index]+[adjusted]+parts[index+1:]
    _, changed, end = _clock(trial, opts)
    if joins != changed or end-total != delta:
        return 0
    parts[index] = adjusted
    return delta


def apply(parts, opts, track, library, analyses, body):
    """Plan on the final 60 Hz clock, accounting for title, overlaps and looped audio."""
    config = body["rhythm"]
    if (not isinstance(config, dict) or set(config) != {"style", "peak", "slow"} or
            not isinstance(config["style"], str) or config["style"] not in STYLES or
            any(type(config[k]) is not bool for k in ("slow", "peak"))):
        raise ValueError("请检查合集选项。")
    transition, game, bed, speed = STYLES[config["style"]]
    _, _, initial = _clock(parts, opts)
    limit = min(MAX_DURATION*60, max(initial, opts["duration"]*60))
    fixed = any(body.get(k) for k in ("keyframes", "overlays", "captions", "effects"))
    sources = {p["id"] for p in parts}
    times = {k: kill_times(library[k], analyses[k]) for k in sources}
    hits = [_hits(p, times[p["id"]]) for p in parts]
    if not fixed:
        opts["transition"] = _safe_transition(parts, opts, hits, transition, limit)
    # Preserve intentional silence.
    if opts["gameVolume"]:
        opts["gameVolume"] = game
    if opts["musicVolume"] and track:
        opts["musicVolume"] = bed
    report = dict(style=config["style"], hits=0, aligned=0, accents=0, slowed=0,
                  fixed=fixed, peak=False, transition=opts["transition"],
                  musicStart=opts["musicStart"], gameVolume=opts["gameVolume"],
                  musicVolume=opts["musicVolume"])
    report["hits"] = sum(map(len, hits))
    offsets, _, _ = _clock(parts, opts)
    start, at = opts["musicStart"], opts["musicAt"]
    if not track or not opts["sync"] or not track.get("beats") or start >= track["duration"]:
        return report
    duration = track["duration"]
    beats = [t for t in track["beats"] if 0 <= t < duration]
    if not beats:
        return report
    strong = [t for t in track.get("accents", []) if 0 <= t < duration]
    climax = track.get("climax")
    # Prefer the decisive kill, without reordering rounds or breaking up a streak.
    def priority(i):
        clip = library[parts[i]["id"]]
        bonus = bool(set(clip.get("automaticTags", ())) & {"ACE", "团灭", "拆弹反杀"})
        return (bonus and len(hits[i]) >= 2, len(hits[i]), clip.get("rating") or 0, i)

    eligible = [i for i, p in enumerate(parts)
                if hits[i] and _moment(p, offsets[i], hits[i][-1]) >= at]
    if not eligible:
        return report
    pivot = max(eligible, key=priority)
    high = parts[pivot]
    # Avoid retiming captions, keyframes and overlays, or re-slowing a custom clip.
    if (config["slow"] and speed < 1 and not fixed and high.get("speed", 1) == 1
            and high["end"]-high["start"] <= 12):
        trial = parts.copy()
        trial[pivot] = dict(high, speed=speed)
        changed = _clock(trial, opts)
        if changed[2] <= limit:
            parts[pivot] = high = trial[pivot]
            offsets = changed[0]
            report["slowed"] = pivot+1
    anchor = _moment(high, offsets[pivot], hits[pivot][-1])
    if config["peak"]:
        target = (climax["beat"] if climax else
                  min(strong or beats, key=lambda t: abs(t-(anchor-at+start) % duration)))
        start = (target-anchor+at) % duration
    # Align other finishers. Growing the tail before the pivot means every
    # later hit moves equally. Counter-shift the music so those matches persist.
    def extend(i, tail):
        nonlocal start
        p = parts[i]
        offset = _clock(parts, opts)[0][i]
        stamp = _moment(p, offset, hits[i][-1])
        position = (stamp-at+start) % duration
        if _distance(position, beats, duration) <= 1/60:
            return
        for candidates in (strong, beats):
            if not candidates:
                continue
            j = bisect_left(candidates, position)
            distance = ((position-candidates[j-1]) if tail else
                        (candidates[j % len(candidates)]-position)) % duration
            frames = round(distance*60)
            if _extend(parts, opts, i, frames, limit, times[p["id"]], library[p["id"]], tail=tail):
                if tail:
                    start = (start-frames/60) % duration
                return

    if not fixed:
        if config["peak"]:
            for i in reversed(eligible):
                if i < pivot:
                    extend(i, True)
        for i in eligible:
            if i > pivot or not config["peak"]:
                extend(i, False)
    opts["musicStart"] = report["musicStart"] = round(start, 4) % duration
    offsets, _, _ = _clock(parts, opts)
    for i, part in enumerate(parts):
        for t, count in Counter(hits[i]).items():
            stamp = _moment(part, offsets[i], t)
            if stamp < at:
                continue
            pos = (stamp-at+opts["musicStart"]) % duration
            if _distance(pos, beats, duration) <= 1/60:
                report["aligned"] += count
            if strong and _distance(pos, strong, duration) <= 1/60:
                report["accents"] += count
            if i == pivot and t == hits[i][-1]:
                report["anchor"] = round(stamp, 3)
                report["peak"] = bool(climax and _distance(pos, [climax["beat"]], duration) <= 1/60)
    return report
