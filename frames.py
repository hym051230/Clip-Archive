"""Stream BGR analysis samples, optionally sharing demux with the audio pass."""

from __future__ import annotations

import subprocess
from contextlib import closing
from pathlib import Path

import numpy as np
import av

from media import _command, _HIDDEN
from hudlayout import FIT_FILTER, HudNormalizer


def _gpu_options():
    # Keep older PyAV installations on CPU. Downloading every frame of a
    # 60–240 fps recording defeats the purpose of sampling at 4 fps.
    from av.codec.hwaccel import HWAccel, hwdevices_available

    if not hasattr(av.VideoFrame, "sw_format") or "d3d11va" not in hwdevices_available():
        raise RuntimeError("Hardware frame transfer unavailable")
    return {"hwaccel": HWAccel("d3d11va", allow_software_fallback=False, is_hw_owned=True)}


def _decode(clip, fps, count, threads, normalizer, audio, gpu):
    kwargs = _gpu_options() if gpu else {}
    with av.open(clip["path"], options={"protocol_whitelist": "file"}, **kwargs) as container:
        stream = container.streams.video[0]
        codec = stream.codec_context
        if gpu and not codec.is_hwaccel:
            raise RuntimeError("No hardware decoder for this stream")
        codec.thread_count = 1 if gpu else threads
        if not gpu:
            codec.thread_type = "AUTO"
        codec.skip_frame = "NONREF"
        start = None
        resume_until, checkpoint = count / fps, 0.
        source = container.decode(stream) if audio is None else audio.frames(container, stream)
        for frame in source:
            if frame.time is None:
                continue
            if start is None:
                start = frame.time
            stamp = frame.time - start
            if stamp + 0.001 < count / fps:
                if stamp < resume_until and stamp >= checkpoint:
                    # Rebuild audio while allowing cancellation even during
                    # a long catch-up. Do not feed the same HUD sample twice.
                    yield None
                    checkpoint = stamp + 1
                continue
            if gpu:
                # Never pass a device surface to the HUD/luma readers. Transfer
                # just the sampled frame at its original resolution and depth.
                if frame.sw_format is None or frame.is_corrupt:
                    raise RuntimeError("Invalid hardware frame")
                frame = frame.reformat(format=frame.sw_format, threads=1)
            count = int((stamp + 0.001) * fps) + 1
            yield count, stamp, frame, normalizer.normalize(frame)
        if gpu:
            # A device can silently drop the tail. Use the video stream's
            # own length where possible so longer audio doesn't force a retry.
            expected = clip["duration"]
            if getattr(stream, "duration", None) and stream.time_base:
                expected = min(expected, float(stream.duration * stream.time_base))
            if count / fps < expected - .05:
                raise RuntimeError("Incomplete hardware decode")


def samples(clip, fps=4, observe=None, *, background=False, audio=None):
    """Return evenly spaced 960x540 frames with times relative to the clip."""
    if not Path(clip["path"]).is_file():
        raise FileNotFoundError("源录像已移动，请重新扫描。")
    if not 0 < clip["duration"] <= 24 * 3600:
        raise ValueError("无法读取录像时长。")
    count = 0
    threads = 2 if background else 6
    minimum = clip["duration"] - max(2, .05 * clip["duration"])
    normalizer = HudNormalizer(clip.get("game"), clip.get("_hud"))
    report, replay = clip.get("_onDecoder"), clip.get("_onReplay")
    position = 0.
    for gpu in ((True, False) if clip.get("_gpuDecode") else (False,)):
        if report and not gpu:
            report("cpu")
        with closing(_decode(clip, fps, count, threads, normalizer, audio, gpu)) as source:
            while True:
                try:
                    sample = next(source)
                except StopIteration:
                    if count and count / fps >= minimum:
                        return
                    if count and not gpu:
                        raise ValueError("录像不完整，请等待录制结束。")
                    break
                except InterruptedError:
                    raise
                except (OSError, ValueError, IndexError, av.error.FFmpegError):
                    if not gpu and count:
                        raise ValueError("录像解码中断，请检查原片。") from None
                    break
                except (ImportError, AttributeError, RuntimeError, TypeError, MemoryError):
                    if not gpu:
                        raise
                    break
                if sample is None:
                    if replay:
                        replay(position)
                    continue
                if report and gpu and not count:
                    report("d3d11va")
                count, stamp, frame, image = sample
                position = min(1., stamp / clip["duration"])
                if observe is not None:
                    observe(frame, normalizer.layout)
                yield stamp, image
        # Retry from the start to retain exact time bases and audio cues.
        # 'count' skips all samples already sent to the vision detectors.
        if audio is not None:
            audio.reset()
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
            if p.wait() or not i or i / fps < minimum:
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
