"""Local-only backgrounds and HUD-safe composition for the studio."""
from __future__ import annotations

import base64
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import re
from uuid import uuid4

import av
import cv2
import numpy as np

import acceleration


def image_key(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
        raise ValueError("请选择背景图片。")
    return value


class Backgrounds:
    """Only address local, re-encoded pictures, never filenames supplied by drafts."""
    def __init__(self, root):
        self.root = Path(root) / "studio-backgrounds"

    def path(self, key):
        path = self.root / (image_key(key) + ".jpg")
        if not path.is_file() or path.is_symlink():
            raise ValueError("图片不可用，请重新选择。")
        return path

    def cover(self, body, folder):
        text = body.get("copy")
        if not isinstance(text, str) or len(text)>18000 or "\0" in text:
            raise ValueError("请检查文字长度或特殊字符。")
        data = self._picture(body)
        name = "Clip Archive-" + uuid4().hex[:8]
        target = Path(folder) / (name + ".jpg")
        with target.open("xb") as stream:
            stream.write(data)
        with target.with_suffix(".txt").open("x", encoding="utf-8-sig") as stream:
            stream.write(text)
        return dict(file=target.name)

    def _picture(self, body):
        raw = body.get("jpeg")
        try:
            if not isinstance(raw, str) or len(raw) > 1000000:
                raise ValueError
            data = base64.b64decode(raw, validate=True)
            if not data.startswith(b"\xff\xd8\xff"):
                raise ValueError
            # Read dimensions before allocating decoded buffers.
            import struct
            i = 2
            while i < len(data) - 9 and data[i] == 255:
                tag = data[i + 1]
                n = int.from_bytes(data[i+2:i+4], "big")
                if tag in (0xc0, 0xc2):
                    h, w = struct.unpack_from(">HH", data, i + 5)
                    if not (1 <= h <= 2048 and 1 <= w <= 2048):
                        raise ValueError
                    break
                if n < 2 or tag == 0xda:
                    raise ValueError
                i += n + 2
            else:
                raise ValueError
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
            if frame is None or frame.shape[:2] != (h, w):
                raise ValueError
            ok, clean = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
            if not ok:
                raise ValueError
        except (ValueError, cv2.error):
            raise ValueError("图片不可用，请重新选择。") from None
        return clean.tobytes()

    def store(self, body):
        clean = self._picture(body)
        key = hashlib.sha256(clean).hexdigest()
        self.root.mkdir(exist_ok=True, parents=True)
        tmp = self.root / (uuid4().hex + ".tmp")
        try:
            tmp.write_bytes(clean)
            os.replace(tmp, self.root / (key + ".jpg"))
        finally:
            tmp.unlink(missing_ok=True)
        return dict(key=key)


def adapt(i, ratio, size, fit, focus="0.5"):
    from media import _fit
    w, h = size
    fw, fh = _fit(w, h, ratio)
    front = f"scale={fw}:{fh}:flags=bicubic,setsar=1"
    if (fw, fh) == size:
        return front
    if fit == "image":
        # Pad the moving layer to the full canvas. The still image is the
        # secondary input, so it cannot extend the finite gameplay timeline.
        return (f"split[base{i}][main{i}];movie=studio-bg.jpg:dec_threads=1,format=yuv420p,"
                f"scale={w}:{h},setsar=1[img{i}];[base{i}]scale={w}:{h},setsar=1[pad{i}];"
                f"[pad{i}][img{i}]overlay=eof_action=repeat[bg{i}];[main{i}]{front}[fg{i}];"
                f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2:shortest=1")
    if w >= h or ratio <= 1:
        return f"{front},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
    # Full-width top and bottom rails preserve both corners and the scoreboard.
    # Keep the reticle within the middle third of the main panel at all times.
    band = max(2, 2*round(fh*.265/2))
    middle = h - 2*band
    cw, ch = _fit(w, middle, ratio, cover=True)
    return (f"split[action{i}][ui{i}];[ui{i}]{front},split[top{i}][bottom{i}];"
            f"[top{i}]crop={w}:{band}:0:0[up{i}];[bottom{i}]crop={w}:{band}:0:ih-oh[low{i}];"
            f"[action{i}]scale={cw}:{ch},setsar=1,crop={w}:{middle}:"
            f"x='clip(iw*({focus})-ow/2,0,iw-ow)':y=(ih-oh)/2[mid{i}];"
            f"[up{i}][mid{i}][low{i}]vstack=inputs=3:shortest=1,setsar=1")


def _point(previous, gray):
    """Use local movement near the crosshair, avoiding camera pans and HUD motion."""
    diff = cv2.absdiff(previous, gray)[23:70, 36:124].astype(np.float32)
    weights = np.maximum(0, diff - np.median(diff, axis=1, keepdims=True) - 18).sum(axis=0)
    if weights.sum() < 1800:
        return .5
    center = float(np.average(np.arange(len(weights)) + 36, weights=weights)) / 160
    return float(np.clip(center, .431, .569))


def _focus(part, cancel):
    """Bound tracking to short samples and cap expression size, with a static fallback."""
    if part.ratio <= 1 or part.frames < 18:
        return "0.5"
    try:
        values = [(0., .5)]
        with av.open(part.path, options={"protocol_whitelist": "file"}) as media:
            video = media.streams.video[0]
            video.codec_context.thread_count = 2
            zero = float((video.start_time or 0) * video.time_base)
            media.seek(int((zero + part.start) / video.time_base), stream=video)
            last = None
            # Nearby frames estimate a spatial focus without decoding a long match twice.
            for f in media.decode(video):
                acceleration.check_cancel(cancel)
                if f.time is None:
                    continue
                t = (f.time - zero - part.start) / part.speed
                if t > min(30., part.frames/60):
                    break
                if t < 0 or (last is not None and t < values[-1][0]+.48):
                    continue
                gray = f.reformat(width=160, height=90, format="gray").to_ndarray()
                if last is not None:
                    x = values[-1][1]*.46 + _point(last, gray)*.54
                    values.append((t, x))
                last = gray
        if len(values) < 2:
            return "0.5"
        if part.frames/60 > 31:
            values.append((31., .5))
        result = ".5"
        for (t0, a), (t1, b) in zip(values, values[1:]):
            if abs(b-a) > .00001:
                result += f"{b-a:+.6f}*clip((t-{t0:.3f})/{t1-t0:.3f},0,1)"
        return result
    except (OSError, av.error.FFmpegError, ValueError):
        return "0.5"


def prepare(parts, settings, work, size, cancel):
    fit = settings.get("fit")
    if fit == "image":
        from media import _fit
        try:
            data = Path(settings["_background"]).read_bytes()
            img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR) if data else None
        except (OSError, KeyError, cv2.error):
            img = None
        if img is None:
            raise ValueError("图片不可用，请重新选择。")
        w, h = size
        cw, ch = _fit(w, h, img.shape[1]/img.shape[0], True)
        # Crop first to bound memory for extremely tall or wide images.
        a, b = img.shape[:2]
        rw, rh = max(1, round(b*w/cw)), max(1, round(a*h/ch))
        left, top = (b-rw)//2, (a-rh)//2
        img = cv2.resize(img[top:top+rh, left:left+rw], (w, h))
        (work / "studio-bg.jpg").write_bytes(cv2.imencode(".jpg", img)[1].tobytes())
    if fit == "hud" and size[0] < size[1]:
        return [replace(p, focus=_focus(p, cancel)) for p in parts]
    return parts
