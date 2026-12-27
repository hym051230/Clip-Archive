"""Stream BGR analysis samples, optionally sharing demux with the audio pass."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import av

from media import _command, _HIDDEN
from hudlayout import FIT_FILTER, HudNormalizer


def samples(clip, fps=4, observe=None, *, background=False, audio=None):
    """Return evenly spaced 960x540 frames with times relative to the clip."""
    if not Path(clip["path"]).is_file():
        raise FileNotFoundError("源录像已移动，请重新扫描。")
    if not 0 < clip["duration"] <= 24 * 3600:
        raise ValueError("无法读取录像时长。")
    count = 0
    threads = 2 if background else 6
    normalizer = HudNormalizer(clip.get("game"), clip.get("_hud"))
    try:
        with av.open(clip["path"], options={"protocol_whitelist": "file"}) as container:
            stream = container.streams.video[0]
            codec = stream.codec_context
            codec.thread_count = threads
            codec.thread_type = "AUTO"
            codec.skip_frame = "NONREF"
            start = None
            source = container.decode(stream) if audio is None else audio.frames(container, stream)
            for frame in source:
                if frame.time is None:
                    continue
                if start is None:
                    start = frame.time
                stamp = frame.time - start
                if stamp + 0.001 < count / fps:
                    continue
                image = normalizer.normalize(frame)
                if observe is not None:
                    observe(frame, normalizer.layout)
                yield stamp, image
                count = int((stamp + 0.001) * fps) + 1
    except (OSError, ValueError, IndexError, av.error.FFmpegError):
        if count:
            raise ValueError("录像解码中断，请检查原片。") from None
    if count:
        if count / fps < clip["duration"] - max(2, .05 * clip["duration"]):
            raise ValueError("录像不完整，请等待录制结束。")
        return
    # Fall back to the standalone decoder for codecs missing from this PyAV build.
    command = _command() + [
        "-threads", str(threads), "-skip_frame", "noref", "-skip_loop_filter", "all",
        "-i", clip["path"], "-map", "0:v:0", "-an", "-sn", "-dn",
        "-vf", f"setpts=PTS-STARTPTS,fps={fps},{FIT_FILTER}",
        "-threads", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1",
    ]
    flags = _HIDDEN | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=flags) as p:
        size = 960 * 540 * 3
        i = 0
        try:
            while True:
                data = p.stdout.read(size)
                if len(data) != size:
                    break
                yield i / fps, normalizer.normalize(np.frombuffer(data, np.uint8).reshape(540, 960, 3))
                i += 1
            if p.wait() or not i or i / fps < clip["duration"] - max(2, .05 * clip["duration"]):
                raise ValueError("无法完整解码录像，请检查文件或等待录制结束。")
        finally:
            if p.poll() is None:
                p.kill()


def keyframes(clip, fractions=(.16, .39, .62, .84), timestamps=None):
    """Seek directly to distant keyframes for a quick first pass over the library."""
    with av.open(clip["path"], options={"protocol_whitelist": "file"}) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 2
        stream.codec_context.skip_frame = "NONKEY"
        seen = set()
        normalizer = HudNormalizer(clip.get("game"), clip.get("_hud"))
        for fraction in fractions:
            pos = int(clip["duration"] * fraction / stream.time_base) + (stream.start_time or 0)
            container.seek(pos, stream=stream)
            frame = next(container.decode(stream), None)
            if frame is None or frame.pts in seen:
                continue
            seen.add(frame.pts)
            if timestamps is not None:
                timestamps.append(max(0., float((frame.pts - (stream.start_time or 0)) * stream.time_base)))
            yield normalizer.normalize(frame)
