"""Test local H.264 encoders and run bounded, interruptible FFmpeg jobs."""
from __future__ import annotations

from functools import lru_cache
from queue import Empty, SimpleQueue
import subprocess
import threading
import time

import imageio_ffmpeg


HARDWARE = ("nvenc", "qsv", "amf")
ENCODERS = ("auto", "cpu", *HARDWARE)
_LOCK = threading.Lock()
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BACKGROUND = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def _system_times():
    """Windows CPU counters, in 100 ns units. No resident monitoring thread."""
    import ctypes
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    try:
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
    except (AttributeError, OSError):
        return None
    if ok:
        return idle.value, kernel.value + user.value


class InteractiveBudget:
    """Yield on a busy machine, without adding fixed sleeps to every sample."""
    def __init__(self):
        self.previous = _system_times()
        self.next = time.monotonic() + 1
        self.busy = self.previous is None

    def delay(self, normal):
        now = time.monotonic()
        if now >= self.next:
            before, self.previous = self.previous, _system_times()
            self.next = now + 1
            if before and self.previous and self.previous[1] > before[1]:
                idle = (self.previous[0] - before[0]) / (self.previous[1] - before[1])
                # Hysteresis avoids switching on and off near the threshold.
                self.busy = idle < (.30 if self.busy else .15)
            else:
                self.busy = True
        return max(normal, .008) if self.busy else 0.


class EncodingError(RuntimeError):
    """An encoder failed. A software retry is safe unless the caller cancels."""


def check_cancel(cancel):
    if cancel is not None and cancel():
        raise InterruptedError("已暂停本次导出。")


def codec(backend, *, quality=19, kbps=None):
    """Video options for the probe and for real exports, including VBV caps."""
    limit = [] if kbps is None else ["-maxrate", f"{kbps}k", "-bufsize", f"{kbps}k"]
    if backend == "cpu":
        return ["-c:v", "libx264", "-threads", "6", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-crf", str(quality), *limit]
    if backend not in HARDWARE:
        raise ValueError("不支持的视频编码器。")
    target = round(kbps * .9) if kbps is not None else (30000 if quality < 19 else 18000)
    options = {
        "nvenc": ["-preset", "p4", "-rc", "vbr", "-cq", str(quality), "-pix_fmt", "yuv420p"],
        "qsv": ["-preset", "fast", "-pix_fmt", "nv12"],
        "amf": ["-quality", "balanced", "-rc", "vbr_peak", "-pix_fmt", "yuv420p"],
    }
    return ["-c:v", "h264_" + backend, "-threads", "2", *options[backend],
            "-b:v", f"{target}k", *limit]


@lru_cache(maxsize=len(HARDWARE))
def _probe(backend):
    # An encoder listed by FFmpeg may still lack a usable device or driver.
    try:
        result = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
             "-filter_threads", "1", "-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=0.2",
             "-an", "-frames:v", "6", *codec(backend, kbps=1900), "-f", "h264", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4,
            creationflags=_HIDDEN | _BACKGROUND,
        )
    except (OSError, subprocess.TimeoutExpired, RuntimeError):
        return False
    return (result.returncode == 0 and len(result.stdout) > 64
            and result.stdout.startswith((b"\x00\x00\x01", b"\x00\x00\x00\x01")))


def capabilities():
    """Return fresh containers. No GPU probing until the first request."""
    devices = []
    for name in HARDWARE:
        with _LOCK:
            if _probe(name):
                devices.append(name)
    return {"available": ["cpu", *devices], "auto": devices[0] if devices else "cpu"}


def resolve(encoder, cancel=None):
    if encoder not in ENCODERS:
        raise ValueError("不支持的视频编码器。")
    check_cancel(cancel)
    if encoder == "cpu":
        return "cpu"
    for candidate in HARDWARE if encoder == "auto" else (encoder,):
        with _LOCK:
            ready = _probe(candidate)
        check_cancel(cancel)
        if ready:
            return candidate
    return "cpu"


def with_fallback(backend, attempt, progress, cancel=None):
    """Only retry FFmpeg failures. Keep the progress bar monotone on retry."""
    highest = 0.

    def report(value):
        nonlocal highest
        if value > highest:
            highest = value
            progress(value)

    check_cancel(cancel)
    try:
        attempt(backend, report)
    except EncodingError:
        if backend == "cpu":
            raise
        check_cancel(cancel)
        backend = "cpu"
        attempt(backend, report)
    check_cancel(cancel)
    return backend


def encode(command, seconds, progress, *, cancel=None, cwd=None):
    """Read FFmpeg status in the foreground unless cancellation needs polling.

    A decoder may block without writing any progress. In that case a lightweight
    pipe reader leaves the owner free to poll its own cancellation callback.
    """
    check_cancel(cancel)
    flags = _HIDDEN | (_BACKGROUND if cancel is not None else 0)
    with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          creationflags=flags) as process:
        frames = 0

        def update(line):
            nonlocal frames
            key, _, value = line.strip().partition(b"=")
            if key == b"frame" and value.isdigit():
                frames = int(value)
            if key == b"out_time_us" and value.isdigit():
                progress(min(1., int(value) / 1_000_000 / seconds))

        reader = None
        try:
            if cancel is None:
                for line in process.stdout:
                    update(line)
            else:
                pending = SimpleQueue()

                def pump():
                    try:
                        for line in process.stdout:
                            if line.startswith((b"out_time_us=", b"frame=")):
                                pending.put(line)
                    finally:
                        pending.put(None)

                reader = threading.Thread(target=pump, name="ffmpeg-progress", daemon=True)
                reader.start()
                next_check = time.monotonic() + .25
                while True:
                    if time.monotonic() >= next_check:
                        check_cancel(cancel)
                        next_check = time.monotonic() + .25
                    try:
                        line = pending.get(timeout=.25)
                    except Empty:
                        continue
                    if line is None:
                        break
                    update(line)
                while process.poll() is None:
                    check_cancel(cancel)
                    try:
                        process.wait(timeout=.25)
                    except subprocess.TimeoutExpired:
                        continue
                check_cancel(cancel)
            if process.wait() or not frames:
                raise EncodingError("转码失败，请检查源视频、音轨、选段范围及剩余磁盘空间。")
        except BaseException:
            if process.poll() is None:
                process.kill()
                process.wait()
            raise
        finally:
            if reader is not None:
                reader.join(timeout=2)
