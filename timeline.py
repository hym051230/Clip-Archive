"""Review media and timestamps for the local editor. No derivatives on disk."""
from __future__ import annotations

from functools import lru_cache
import math
import subprocess
import threading

import av
import cv2
import numpy as np

from media import _command, _HIDDEN
from music import RATE, pulse

_FRAMES = threading.BoundedSemaphore(2)
_WAVES = threading.BoundedSemaphore(1)
_KINDS = frozenset(("kill knockdown damage push assist menu death victory round_end low_health "
                    "armor_break reload reposition squad_wipe headshot loss win revive loot plant defuse").split())


def clean_events(items, duration):
    if items is None:
        return None
    if not isinstance(items, list) or len(items) > 2000:
        raise ValueError("事件列表无效。")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("事件格式无效。")
        kind, t = item.get("kind"), item.get("t")
        if (not isinstance(kind, str) or kind not in _KINDS or type(t) not in (int, float)
                or not 0 <= t < duration or type(item.get("headshot", False)) is not bool):
            raise ValueError("请检查事件类型和时间。")
        event = dict(kind=kind, t=t, score=1)
        for flag in ("headshot", "penetration", "longshot"):
            if kind == "kill" and item.get(flag) is True:
                event[flag] = True
        for detail in ("weapon", "panel", "value", "menu", "type"):
            value = item.get(detail)
            if isinstance(value, str) and len(value) <= 50 and value.isprintable():
                event[detail] = value
        result.append(event)
    return sorted(result, key=lambda e: e["t"])


def evidence(clip, result, analysis):
    """Never attach an invented confidence or a made-up frame to an old label."""
    rows = []
    for field, label in result["labels"].items():
        if field == "kills":
            continue
        rows.append(dict(kind=field, field=field, t=label.get("t"), value=label["value"],
                         score=label.get("score"), reason=label.get("reason", "")))
    extras = (analysis or {}).get("intel", [])
    if clip["game"] == "r6" and "eventEdits" not in clip:
        # An assist can explain a rejected kill without becoming a combat
        # marker or being promoted to a manual event on an unrelated edit.
        extras = extras + [e for e in (analysis or {}).get("events", [])
                           if e.get("kind") == "assist" and e.get("score", 0) >= .92 and
                           not any(m["kind"] == "assist" and abs(m["t"] - e["t"]) < 1
                                   for m in result["events"])]
    for item in result["events"] + extras:
        kind = item["kind"]
        origin = item.get("origin", "vision")
        if not 0 <= item.get("t", -1) < clip["duration"]:
            continue
        record = origin in ("manual", "recorder")
        rows.append(dict(kind=kind, t=item["t"], value=item.get("value", item.get("weapon", "")),
                         field="kills" if kind == "kill" else "tags", origin=origin,
                         score=None if record else item.get("score"), reason=item.get("reason", "")))
    return rows


def _stamp(clip, t):
    if type(t) not in (float, int) or not 0 <= t <= clip["duration"]:
        raise ValueError("请检查画面时间。")
    return round(t, 5)


def read_frame(clip, t):
    """Decode the actual source frame at t, in the same coordinates as HUD sampling."""
    t = _stamp(clip, t)
    with _FRAMES, av.open(clip["path"], options={"protocol_whitelist": "file"}) as source:
        video = source.streams.video[0]
        video.codec_context.thread_count = 2
        start = video.start_time or 0
        time_base = float(video.time_base)
        frame = None
        for seek in (max(0, t-.05), max(0, t-3)):
            source.seek(start+int(seek/time_base), stream=video)
            for candidate in source.decode(video):
                if candidate.pts is None:
                    continue
                if frame is not None and (candidate.pts-start)*time_base > t+.00001:
                    break
                frame = candidate
            if frame is not None:
                break
        if frame is None:
            raise ValueError("无法读取这一帧。")
        return frame.to_ndarray(format="bgr24")


def jpeg(clip, t, large=False):
    return _jpeg(clip["path"], clip["mtime"], clip["size"], clip["duration"], _stamp(clip,t), large)


@lru_cache(maxsize=24)
def _jpeg(path, modified, size, duration, t, large):
    frame = read_frame(dict(path=path, duration=duration), t)
    h, w = frame.shape[:2]
    ratio = min(1, (1920 if large else 640)/max(w, h))
    if ratio < 1:
        frame = cv2.resize(frame, (max(1, round(w*ratio)), max(1, round(h*ratio))), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 94 if large else 80])
    if not ok:
        raise ValueError("无法读取这一帧。")
    return data.tobytes()


def waveform(clip, audio=0):
    if type(audio) is not int or not -1 <= audio <= 255:
        raise ValueError("音轨无效。")
    return _wave(clip["path"], clip["mtime"], clip["size"], clip["duration"], audio)


@lru_cache(maxsize=24)
def _wave(path, modified, size, duration, audio):
    with av.open(path, options={"protocol_whitelist": "file"}) as source:
        v = source.streams.video[0]
        fps = float(v.average_rate or v.guessed_rate or 30)
        info = dict(fps=round(fps, 5) if 0 < fps <= 1000 else 30, peaks=[], beats=[])
        if audio < 0 or audio >= len(source.streams.audio) or not 0 < duration <= 86400:
            return info
    # Stream chunks into fixed, evenly spaced bins. Long sessions use a
    # lower sample rate and omit beat detection to keep the editor responsive.
    bins = max(128, min(4096, round(100*duration)))
    rate = RATE if duration <= 900 else 1000
    span = max(1, math.ceil(duration*rate))
    peaks = np.zeros(bins, dtype="f")
    command = _command() + ["-threads", "1", "-i", path, "-map", f"0:a:{audio}",
        "-vn", "-sn", "-dn", "-ac", "1", "-ar", str(rate), "-t", str(duration),
        "-f", "f32le", "pipe:1"]
    with _WAVES, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  creationflags=_HIDDEN | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)) as p:
        timeout = threading.Timer(40, p.kill)
        timeout.daemon = True
        timeout.start()
        try:
            offset = 0
            while True:
                data = p.stdout.read(rate * 4 * 30)
                if not data:
                    break
                wave = np.nan_to_num(np.frombuffer(data, dtype="<f4"))
                if rate == RATE:
                    _, ticks = pulse(wave)
                    info["beats"].extend(round(offset/rate+t, 3) for t in ticks if offset/rate+t < duration)
                indexes = ((np.arange(len(wave), dtype=np.int64)+offset)*bins//span).clip(0,bins-1)
                np.maximum.at(peaks, indexes, np.abs(wave))
                offset += len(wave)
            if p.wait():
                return dict(info, beats=[])
        finally:
            timeout.cancel()
            if p.poll() is None:
                p.kill()
    if peaks.any():
        info["peaks"] = (peaks/max(float(peaks.max()), .001)).astype(float).round(3).tolist()
    return info
