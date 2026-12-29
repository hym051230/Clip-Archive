"""Session-only local soundtrack handles and offline onset detection."""
from __future__ import annotations

import math
from pathlib import Path
import secrets
import subprocess
from threading import Lock

import av
import imageio_ffmpeg
import numpy as np

RATE = 11025
STEP = 110
AUDIO = (".wav", ".mp3", ".ogg", ".opus", ".m4a", ".aac", ".flac")


def pulse(samples):
    """Estimate tempo from onset autocorrelation. Only snap to observed transients."""
    if len(samples) < RATE * 1.5:
        return None, []
    windows = np.lib.stride_tricks.sliding_window_view(samples, 512)[::STEP]
    taper = np.hanning(512).astype("f")
    flux = np.empty(len(windows))
    prev = np.zeros(256)
    for i in range(0, len(windows), 512):
        chunk = windows[i:i+512]
        bands = np.log1p(np.abs(np.fft.rfft(chunk * taper))[:, 1:])
        delta = np.diff(bands, axis=0, prepend=prev[None, :])
        flux[i:i+len(chunk)] = np.maximum(delta, 0).mean(axis=1)
        prev = bands[-1]
    peaks = np.maximum(0., flux - np.convolve(flux, np.ones(31)/31, "same"))
    top = peaks.max()
    if not math.isfinite(top) or top < .001:
        return None, []
    candidates = np.flatnonzero((peaks > max(.07*top, 1.5*peaks.mean())) &
                                (peaks >= np.roll(peaks, 1)) & (peaks > np.roll(peaks, -1)))
    beats = []
    for p in candidates:
        if not beats or p - beats[-1] >= 20:
            beats.append(p)
        elif peaks[p] > peaks[beats[-1]]:
            beats[-1] = p
    if len(beats) < 4:
        return None, []
    impulses = np.zeros_like(peaks)
    impulses[beats] = np.sqrt(peaks[beats])
    shape = np.convolve(impulses, np.hanning(9), "same")
    norm = np.dot(shape, shape)
    # Avoid spinning up a BLAS thread pool for short autocorrelation lags.
    scores = [np.sum(shape[:-k]*shape[k:])/norm for k in range(32, 102)]
    if max(scores) < .18:
        return None, []
    period = int(np.argmax(scores)) + 32
    return round(60*RATE/STEP/period), [round(float(p*STEP+320)/RATE, 3) for p in beats]


def accents(samples, bpm, beats):
    """Estimate accents and one high-energy passage. Never invent a beat."""
    if not bpm or not beats:
        return [], None
    # Measure transient and surrounding RMS separately. A solitary loud click
    # may make an accent, but cannot by itself identify the loudest passage.
    n = len(samples) // STEP
    frames = samples[:n*STEP].reshape(n, STEP)
    level = np.sqrt(np.mean(np.square(frames), axis=1))
    points = np.clip(np.rint(np.array(beats)*RATE/STEP).astype(int), 0, n-1)
    loudness = np.array([level[max(0, i-3):i+10].max() for i in points])
    threshold = max(float(np.quantile(loudness, .72)), float(loudness.max())*.35)
    strong = [t for t, x in zip(beats, loudness) if x >= threshold]
    width = round(8 * 60/bpm * RATE/STEP)
    if n < 2*width or len(beats) < 8 or not strong:
        return strong, None
    # An eight-beat energy window evaluated with a cumulative sum, bounded
    # by real song samples. Don't label constant-level test pulses a climax.
    sums = np.cumsum(np.minimum(level, np.quantile(level, .999)), dtype=float)
    energy = sums[width:] - sums[:-width]
    if not energy.max() > max(1e-5, 1.15*np.median(energy)):
        return strong, None
    first = int(energy.argmax())
    a, b = first*STEP/RATE, (first+width)*STEP/RATE
    candidates = [(x, t) for x, t in zip(loudness, beats) if x >= threshold and a <= t < b]
    if len(candidates) < 2:
        return strong, None
    target = max(candidates, key=lambda pair: (pair[0], -abs(pair[1]-(a+b)/2)))[1]
    return strong, dict(start=round(a, 3), end=round(b, 3), beat=target)


def inspect(path):
    try:
        with av.open(str(path), options={"protocol_whitelist": "file"}) as src:
            if not src.streams.audio or not set(src.format.name.split(",")) & {
                    "mp3", "wav", "ogg", "flac", "aac", "mov", "m4a"}:
                raise ValueError
            duration = (src.duration or 0) / av.time_base
            if not 1 <= duration <= 86400:
                raise ValueError
        result = subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            "-i", str(path), "-map", "0:a:0", "-vn", "-t", "900", "-ac", "1", "-ar", str(RATE),
            "-f", "f32le", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=50, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        if len(result.stdout) < RATE:
            raise ValueError
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("请选取能正常解码且时长至少一秒的本地音频。") from exc
    samples = np.frombuffer(result.stdout, dtype="<f4")
    if not np.isfinite(samples).all():
        raise ValueError("请选取能正常解码且时长至少一秒的本地音频。")
    bpm, beats = pulse(samples)
    strong, climax = accents(samples, bpm, beats)
    # Keep the legacy 20 Hz track waveform at full resolution. The separate
    # condensed preview spans the entire analyzed section for longer songs.
    def envelope(signal, bins):
        edges = np.arange(bins, dtype=np.int64)*len(signal)//bins
        peaks = np.maximum.reduceat(np.abs(signal), edges)
        if peaks.max() > 0:
            peaks /= peaks.max()
        return [round(float(x), 4) for x in peaks]

    detailed = samples[:180*RATE]
    peaks = envelope(detailed, max(1, round(len(detailed)*20/RATE)))
    return dict(name=path.name, duration=round(duration, 3), bpm=bpm, beats=beats,
                accents=strong, climax=climax,
                overview=envelope(samples, 3600) if len(samples) > len(detailed) else None,
                analyzed=round(len(samples)/RATE, 3),
                peaks=peaks, peakDuration=round(len(detailed)/RATE, 3))


class Soundtracks:
    """No arbitrary paths from HTTP. A new app session invalidates the handles."""
    def __init__(self):
        self.items = {}
        self.lock = Lock()
        self.dialog = Lock()

    def select(self, picker):
        if not self.dialog.acquire(False):
            raise ValueError("请选择或取消已打开的音乐窗口。")
        try:
            selected = picker()
            if not selected:
                return {"cancelled": True}
            path = Path(selected)
            if not path.is_absolute() or path.as_posix().startswith("//") or path.suffix.lower() not in AUDIO:
                raise ValueError("请选择本地音频文件。")
            path = path.resolve()
            if path.as_posix().startswith("//") or not path.is_file() or path.suffix.lower() not in AUDIO:
                raise ValueError("请选择本地音频文件。")
            stamp = path.stat()
            info = inspect(path)
            token = secrets.token_hex(16)
            with self.lock:
                if len(self.items) >= 16:
                    self.items.pop(next(iter(self.items)))
                self.items[token] = (path, stamp.st_size, stamp.st_mtime_ns, info)
            return dict(info, token=token)
        finally:
            self.dialog.release()

    def get(self, token):
        if token == "":
            return None, None
        with self.lock:
            entry = self.items.get(token) if isinstance(token, str) else None
        if entry:
            path, size, modified, info = entry
            try:
                stamp = path.stat()
                if (size, modified) == (stamp.st_size, stamp.st_mtime_ns) and path.resolve() == path:
                    return str(path), info
            except OSError:
                pass
        raise ValueError("音乐已变化或选择已过期，请重新导入。")
