"""Final timeline tracks, independent of source cuts, speed and batching."""
from __future__ import annotations

import io
import re
import unicodedata
import wave

import numpy as np

import acceleration
import soundfx


_FPS = 60
_RATE = 48000
_POS = {"top": .15, "middle": .5, "bottom": .85}
_CAMERA_ERROR = "关键帧最多 32 个，请检查时间、缩放比例和中心位置。"
_CAPTION_ERROR = "字幕最多 48 条，每条至少 0.1 秒，请检查时间、位置和样式。"
_SOUND_ERROR = "音效最多 48 个，请检查时间、类型和音量。"


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def _frame(t):
    # Match the timeline's Math.round for half-frame inputs.
    return int(t * _FPS + .5 + 1e-9)


def _rows(options, key, limit, allowed, error):
    rows = options.get(key, [])
    if (not isinstance(rows, list) or len(rows) > limit
            or any(not isinstance(row, dict) or set(row) - allowed for row in rows)):
        raise ValueError(error)
    return rows


def validate(options, total):
    """Return only known fields. All times refer to the edited reel, including the title."""
    duration = total / _FPS
    keys, captions, effects = [], [], []
    occupied = set()
    for row in _rows(options, "keyframes", 32, {"at", "zoom", "x", "y"}, _CAMERA_ERROR):
        t, zoom = row.get("at"), row.get("zoom")
        x, y = row.get("x", 50), row.get("y", 50)
        if not (_number(t, 0, duration) and _number(zoom, 1, 3)
                and _number(x, 0, 100) and _number(y, 0, 100)):
            raise ValueError(_CAMERA_ERROR)
        frame = _frame(t)
        if frame in occupied:
            raise ValueError("同一帧只能设置一个关键帧。")
        occupied.add(frame)
        keys.append(dict(at=frame / _FPS, zoom=zoom, x=x, y=y))
    keys.sort(key=lambda k: k["at"])

    spans = {pos: [] for pos in _POS}
    fields = {"start", "end", "text", "position", "style"}
    for row in _rows(options, "captions", 48, fields, _CAPTION_ERROR):
        start, end = row.get("start"), row.get("end")
        pos, style = row.get("position", "bottom"), row.get("style", "classic")
        if (not _number(start, 0, duration) or not _number(end, 0, duration)
                or end - start < .1 - 1e-8 or not isinstance(pos, str) or pos not in _POS
                or style not in ("classic", "accent", "boxed")):
            raise ValueError(_CAPTION_ERROR)
        text = row.get("text")
        if isinstance(text, str):
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if (not isinstance(text, str) or not text.strip() or len(text) > 120 or text.count("\n") > 2
                or re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]", text)):
            raise ValueError("字幕不能为空，最多 3 行、120 个字符。")
        a, b = _frame(start), _frame(end)
        if b - a < 6:
            raise ValueError(_CAPTION_ERROR)
        if any(a < right and b > left for left, right in spans[pos]):
            raise ValueError("同一位置的字幕不能重叠。")
        spans[pos].append((a, b))
        captions.append(dict(start=a / _FPS, end=b / _FPS, position=pos, style=style, text=text.strip()))
    captions.sort(key=lambda c: c["start"])

    for row in _rows(options, "effects", 48, {"at", "sound", "volume"}, _SOUND_ERROR):
        t, sound, volume = row.get("at"), row.get("sound"), row.get("volume", 100)
        if (not _number(t, 0, duration) or t >= duration or not isinstance(sound, str)
                or sound not in soundfx.DURATIONS or type(volume) is not int or not 0 <= volume <= 150):
            raise ValueError(_SOUND_ERROR)
        sample = min(round(t * _RATE), total * (_RATE // _FPS) - 1)
        effects.append(dict(at=sample / _RATE, sound=sound, volume=volume))
    effects.sort(key=lambda e: e["at"])
    return dict(keyframes=keys, captions=captions, effects=effects)


def _curve(keys, field):
    # FFmpeg perspective counts input frames from 1. Each linear ramp
    # saturates at either end, so both outer values hold without extrapolation.
    terms = [f"{keys[0][field]:.10f}"]
    for a, b in zip(keys, keys[1:]):
        delta = b[field] - a[field]
        if delta:
            start = round(a["at"] * _FPS)
            length = round(b["at"] * _FPS) - start
            terms.append(f"({delta:.10f})*clip((in-{start+1})/{length},0,1)")
    return "+".join(terms)


def camera(graph, video, keys):
    if not any(key["zoom"] != 1 for key in keys):
        return video
    # Map a rectangle to all four output corners with fractional source
    # coordinates. Integer crop offsets would visibly judder during slow pans.
    zoom = _curve(keys, "zoom")
    options = []
    for axis, side in (("x", "W"), ("y", "H")):
        center = _curve(keys, axis)
        for corner in range(4):
            far = corner % 2 if axis == "x" else corner // 2
            expr = (f"st(0,1/clip({zoom},1,3));"
                    f"{side}*(clip(({center})/100-ld(0)/2,0,1-ld(0))+{far}*ld(0))")
            options.append(f"{axis}{corner}='{expr}'")
    graph.append(f"[{video}]perspective=eval=frame:sense=source:" + ":".join(options) + "[camera]")
    return "camera"


def subtitles(work, graph, video, captions, size):
    """Pass literal UTF-8 files, never user text or paths, to the filter parser."""
    width, height = size
    for i, row in enumerate(captions):
        text = row["text"]
        file = f"caption{i}.txt"
        (work / file).write_text(text, encoding="utf-8", newline="\n")
        units = max(sum(1 if unicodedata.east_asian_width(c) in ("W", "F") or c in "WM@%" else .73
                        for c in line) for line in text.split("\n"))
        font = max(2, int(min(min(size) * .062, width * .88 / units)))
        color = "0x69efbf" if row["style"] == "accent" else "white"
        border = (f"box=1:boxcolor=0x08101b@0.80:boxborderw={max(2, round(font * .24))}"
                  if row["style"] == "boxed" else f"borderw={max(1, round(font / 16))}:bordercolor=black@0.9")
        first, last = round(row["start"] * _FPS), round(row["end"] * _FPS) - 1
        graph.append(
            f"[{video}]drawtext=fontfile=font.ttc:textfile={file}:expansion=none:fontsize={font}:"
            f"text_align=C:line_spacing={round(font*.18)}:fontcolor={color}:{border}:"
            f"x=(w-text_w)/2:y=h*{_POS[row['position']]}-text_h/2:"
            f"enable='between(n,{first},{last})'[caption{i}]")
        video = f"caption{i}"
    return video


def effects_input(work, command, effects, total, cancel):
    """Build one mono float stem instead of 48 long, memory-heavy delay lines."""
    events, sounds = [], {}
    for item in effects:
        if not item["volume"]:
            continue
        name = item["sound"]
        if name not in sounds:
            with wave.open(io.BytesIO(soundfx.wav_bytes(name)), "rb") as source:
                data = source.readframes(source.getnframes())
            sounds[name] = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
        start = round(item["at"] * _RATE)
        events.append((start, sounds[name], item["volume"] / 100))
    if not events:
        return False
    end = min(total * (_RATE // _FPS), max(at + len(samples) for at, samples, _ in events))
    with (work / "effects.f32").open("wb") as output:
        for offset in range(0, end, _RATE):
            acceleration.check_cancel(cancel)
            stop = min(offset + _RATE, end)
            block = np.zeros(stop - offset, dtype="<f4")
            for at, sound, gain in events:
                a, b = max(offset, at), min(stop, at + len(sound))
                if a < b:
                    block[a-offset:b-offset] += sound[a-at:b-at] * gain
            output.write(block.tobytes())
    command += ["-protocol_whitelist", "file", "-f", "f32le", "-ar", str(_RATE), "-ac", "1",
                "-i", "effects.f32"]
    return True


def mix_effects(graph, audio, index):
    graph.append(f"[{index}:a:0]pan=stereo|c0=c0|c1=c0[effects]")
    graph.append(f"[{audio}][effects]amix=inputs=2:duration=first:normalize=0,"
                 "alimiter=level=0:limit=0.94:latency=1[effects_mix]")
    return "effects_mix"
