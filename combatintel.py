"""Auxiliary evidence. Neither movement nor audio can award a kill."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import deque
from statistics import median

import av
import cv2
import numpy as np

from media import _audio_hints, _audio_role, _sample_audio


def _track(streams, clip=None):
    """Prefer a labelled game stream. Don't guess between separate unknown tracks."""
    roles = [_audio_role(stream) for stream in streams]
    for label in ("游戏", "系统声音", "混音"):
        if label in roles:
            return streams[roles.index(label)]
    unknown = [stream for stream, role in zip(streams, roles) if not role]
    if len(unknown) == 1:
        return unknown[0]
    if not clip or not 2 <= len(unknown) <= 6:
        return None
    source = clip.get("source")
    if source in ("NVIDIA", "Medal"):
        hints = _audio_hints(clip["path"], clip.get("mtime"), clip.get("size"),
                             clip["duration"], source, len(streams))
        return next((stream for stream, (_, _, game) in zip(streams, hints) if game), None)
    if source == "Outplayed" and len(streams) == len(unknown):
        # Some Outplayed recordings carry multiple copies of the same mix.
        # Probe separately: seeking the main container would lose video frames.
        try:
            with av.open(clip["path"], options={"protocol_whitelist": "file"}) as probe:
                windows = _sample_audio(probe, list(probe.streams.audio), clip["duration"])
            if windows is None or len(windows) != len(streams) or not windows.shape[-1]:
                return None
            level = np.sqrt(np.mean(windows[0] ** 2))
            if (level > .0003 and np.std(windows[0, 0] - windows[0, 1]) > .12 * level
                    and np.max(np.sqrt(np.mean((windows[1:] - windows[0]) ** 2, axis=(1, 2)))) < .01 * level):
                return unknown[0]
        except (av.error.FFmpegError, OSError, ValueError, IndexError, TypeError, OverflowError):
            pass
    return None


class AudioBursts:
    """Stream short, broadband transients from the same demux pass as the video.

    Decode in small batches and discard PCM immediately. Repeated sharp attacks
    may help time a fight but can come from other players, UI sounds or music.
    Never emit a cue without an independent combat marker.
    """

    def __init__(self, clip=None):
        self._clip = clip
        self._history = deque(maxlen=20)
        self._previous = self._first = self._last = None
        self._runs = []
        self._video_start = None

    def _process(self, at, signal):
        # 20 ms bins, mono 8 kHz. Use local history, not a global volume.
        width = 160
        if len(signal) < width:
            return
        bins = signal[:len(signal) // width * width].reshape(-1, width)
        rms = np.sqrt(np.mean(bins * bins, axis=1))
        delta = np.sqrt(np.mean(np.diff(bins, axis=1) ** 2, axis=1))
        for index, (level, edge) in enumerate(zip(rms.tolist(), delta.tolist())):
            stamp = at + index * .02
            if self._previous is not None and not .005 < stamp - self._previous < .04:
                self._history.clear()
                self._first = self._last = None
            self._previous = stamp
            attack = (len(self._history) >= 4 and level > .006 and edge > .5 * level
                      and level > 1.8 * self._history[-1] and level > 2.1 * median(self._history))
            self._history.append(level)
            if not attack:
                continue
            if self._first is None or stamp - self._last > .65 or stamp - self._first > 3:
                self._first = self._last = stamp
            elif stamp - self._last >= .055:
                if self._first == self._last:
                    if len(self._runs) >= 12000:
                        return
                    self._runs.append([self._first, stamp])
                else:
                    self._runs[-1][1] = stamp
                self._last = stamp

    def frames(self, container, video):
        audio = _track(container.streams.audio, self._clip)
        if audio is None:
            yield from container.decode(video)
            return
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=8000, frame_size=3200)
        for packet in container.demux(video, audio):
            if packet.stream.index == video.index:
                for frame in packet.decode():
                    if self._video_start is None and frame.time is not None:
                        self._video_start = frame.time
                    yield frame
            elif resampler is not None:
                try:
                    for raw in packet.decode():
                        for frame in resampler.resample(raw):
                            if frame.time is not None:
                                self._process(frame.time, frame.to_ndarray()[0])
                    if not packet.size:
                        for frame in resampler.resample(None):
                            if frame.time is not None:
                                self._process(frame.time, frame.to_ndarray()[0])
                except (av.error.FFmpegError, OSError, ValueError, TypeError, OverflowError):
                    # Corrupt/missing audio must never discard valid video detections.
                    resampler = None
                    self._runs.clear()

    def evidence(self, contacts, duration):
        if self._video_start is None:
            return []
        cues = []
        for first, last in self._runs:
            a, b = max(0., first - self._video_start), min(duration, last - self._video_start)
            if a < b and bisect_left(contacts, a - .3) < bisect_right(contacts, b + .9):
                cues.append(dict(kind="burst", t=round(a, 3), end=round(b, 3), score=.82,
                                 reason="交战标记附近出现连续短促的宽频声音", origin="audio"))
        return cues


def swaps(weapons, contacts):
    """Keep stable changes around combat, not HUD flicker while looting."""
    cues = []
    for previous, current in zip(weapons, weapons[1:]):
        if (previous["value"] != current["value"]
                and bisect_left(contacts, current["t"] - 6) < bisect_right(contacts, current["t"] + 8)
                and min(previous["score"], current["score"]) >= .9
                and min(previous["end"] - previous["t"], current["end"] - current["t"]) >= .49
                and 0 < current["t"] - previous["end"] <= 1.75):
            cues.append(dict(kind="swap", t=current["t"], score=.9, value=current["value"],
                             reason="前后多帧显示不同的当前武器"))
    return cues


def _reticle(frame):
    # A small, saturated dot or cross near the center. Reject broad colored
    # surfaces and untextured backgrounds. Unsupported sight colors abstain.
    patch = frame[258:282, 468:492].astype(np.int16)
    b, g, r = cv2.split(patch)
    magenta = (r > 130) & (b > 100) & (np.minimum(b, r) - g > 45)
    spot = ((r > 155) & (r - np.maximum(b, g) > 65)) | ((g > 155) & (g - np.maximum(b, r) > 65)) | magenta
    return 2 <= spot[8:16, 8:16].sum() <= 36 and spot.sum() <= 115


def _moving(previous, current):
    """Coherent movement of textured surroundings, excluding the center sight."""
    points = cv2.goodFeaturesToTrack(previous, 48, .025, 4, blockSize=3)
    if points is None or len(points) < 12:
        return False
    shifted, ok, error = cv2.calcOpticalFlowPyrLK(previous, current, points, None,
                                                  winSize=(9, 9), maxLevel=1)
    valid = (ok[:, 0] > 0) & (error[:, 0] < 22) & (np.abs(points[:, 0, 0] - 48) > 8)
    if valid.sum() < 10:
        return False
    flow = (shifted - points)[valid, 0]
    direction = np.median(flow, axis=0)
    speed = np.linalg.norm(direction)
    alignment = flow @ direction
    return 1 <= speed <= 16 and (alignment > .55 * speed * np.maximum(1, np.linalg.norm(flow, axis=1))).mean() > .6


class Approach:
    """Track a held sight line or a moving approach, then match it to a frag."""

    def __init__(self):
        self._last = -1.
        self._view = None
        self._start = self._kind = None
        self._runs = []

    def feed(self, t, frame):
        view = cv2.resize(frame[105:435, 150:810], (96, 48), interpolation=cv2.INTER_AREA)
        view = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        kind = None
        if self._view is not None and 0 < t - self._last <= .55 and view.std() > 15:
            # A frozen frame is not a held angle. Require some live change and
            # a stationary background or a coherent translation between views.
            diff = cv2.absdiff(view, self._view).mean()
            if .08 < diff < 12 and _reticle(frame):
                kind = "preaim"
            elif 7 <= diff < 70 and _moving(self._view, view):
                kind = "approach"
        if kind != self._kind:
            self._kind, self._start = kind, self._last
        if kind and t - self._start >= .7:
            if self._runs and self._runs[-1]["t"] == round(self._start, 3):
                self._runs[-1]["end"] = round(t, 3)
            else:
                reason = ("击杀前准星稳定，画面仅有小幅变化" if kind == "preaim"
                          else "击杀前画面连续移动")
                self._runs.append(dict(kind=kind, score=.82, reason=reason,
                                       t=round(self._start, 3), end=round(t, 3)))
        self._view, self._last = view, t

    def evidence(self, kills):
        cues = []
        for run in self._runs:
            # The final stretch of a long hold is sufficient. A delayed HUD
            # credit can arrive shortly after the sight moves or disappears.
            idx = bisect_left(kills, run["t"] + .7)
            if idx < len(kills) and kills[idx] <= run["end"] + 1.4:
                cues.append(dict(run, t=max(run["t"], round(kills[idx] - 7, 3)),
                                 end=min(run["end"], kills[idx])))
        return cues
