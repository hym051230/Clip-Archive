"""Auxiliary evidence. Neither movement nor audio can award a kill."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import deque
from statistics import median

import av
import cv2
import numpy as np

from fightvision import _menu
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
        self.reset()

    def reset(self):
        """Discard partial evidence when replaying the demux pass on another decoder."""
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


def _pulse(before, center, after):
    """A local red/white hit marker or warm muzzle flash, bright for one sample.

    Compare the *same pixels* on both sides, so a newly raised weapon,
    persistent dot, or a single flash turning off is not a second pulse.
    """
    b, g, r = cv2.split(center)
    rise = cv2.subtract(r, cv2.max(before, after))
    if cv2.countNonZero(cv2.inRange(rise, 56, 255)) < 10:
        return False
    warm = (cv2.subtract(r, b) >= 52) & (r >= g)
    white = (b >= 155) & (g >= 165)
    peaks = (rise >= 56) & (r >= 182) & (warm | white)
    middle = peaks[24:72, 24:72]
    count = np.count_nonzero(middle)
    if not 10 <= count <= 1300:
        return False
    total = np.count_nonzero(peaks)
    # Hit feedback tends to straddle the reticle in several quadrants.
    # Ignore the exact center dot, a moving cursor and small bright edges.
    if count <= 340 and total <= count * 1.65:
        y, x = np.nonzero(middle[7:41, 7:41])
        y, x = y - 17, x - 17
        arms = (np.minimum(abs(x), abs(y)) >= 3) & (abs(abs(x) - abs(y)) <= 3)
        if np.count_nonzero(arms) >= max(9, count * .48):
            quadrants = (x[arms] > 0) + 2 * (y[arms] > 0)
            if np.count_nonzero(np.bincount(quadrants) >= 2) >= 3:
                return True
    # During a turn the background can also produce bright pixels. Judge
    # the *warm* component separately: at least double the density in the
    # middle quarter, with a close, concentrated core around the sight.
    if count < 42 or total > count * 2.5:
        return False
    colored = peaks & warm
    central = np.count_nonzero(colored[24:72, 24:72])
    core = colored[33:63, 33:63]
    return (central >= count * .55 and np.count_nonzero(colored) <= central * 2.5
            and np.count_nonzero(core) >= max(18, central * .34)
            and np.count_nonzero(core & (g[33:63, 33:63] >= 85)) >= 10)


class Crossfire:
    """Time repeated, localized flashes on the existing 4 Hz video pass.

    Retain only a tiny scene thumbnail, two center crops and candidate
    times. Nothing becomes evidence until matched to a separate contact.
    """

    def __init__(self, game):
        self._apex = game == "apex"
        self._scene = self._center = self._before = None
        self._last = None
        self._window = [0., None]
        self._run = None
        self._runs = []

    def _break(self, t):
        self._window[1] = t
        self._window = [t, None]
        self._scene = self._center = self._before = self._run = None

    def feed(self, t, frame):
        h, w = frame.shape[:2]
        if self._apex and (h, w) == (540, 960) and _menu(frame):
            self._break(t)
            return
        # Reject scene cuts, widespread camera motion and screen-wide
        # flashes even when a few bright pixels happen to land on target.
        scene = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_NEAREST)
        if self._scene is not None:
            delta = cv2.absdiff(self._scene, scene)
            # A camera turn changes individual pixels quickly at 4 Hz,
            # but a screen flash or panel also shifts the scene average.
            shift = max(abs(a-b) for a, b in zip(cv2.mean(self._scene), cv2.mean(scene)))
            if (not 0 < t - self._last <= .55 or shift > 27 or max(cv2.mean(delta)) > 54
                    or cv2.countNonZero(cv2.inRange(delta, (0, 0, 0), (56, 56, 56))) < 1152):
                self._break(t)
        # Samples already use the calibrated HUD layout. Take just the
        # relative center if the caller supplies a native-aspect frame.
        dy, dx = max(1, round(h * 48 / 540)), max(1, round(w * 48 / 960))
        crop = frame[h//2-dy:h//2+dy, w//2-dx:w//2+dx]
        center = crop.copy() if crop.shape[:2] == (96, 96) else cv2.resize(crop, (96, 96))
        if self._before is not None and _pulse(self._before, self._center, center[:, :, 2]):
            self._observe(self._last)
        self._before = self._center[:, :, 2] if self._center is not None else None
        self._last, self._scene, self._center = t, scene, center

    def _observe(self, t):
        if self._run is None or t - self._run[1] > 1.25 or t - self._run[0] > 6:
            self._run = [t, t, 1, self._window]
        elif t - self._run[1] >= .3:
            self._run[1] = t
            self._run[2] += 1
            if self._run[2] == 2 and len(self._runs) < 12000:
                self._runs.append(self._run)

    def evidence(self, events, duration):
        contacts, boundaries = [], []
        for event in events:
            kind, t = event["kind"], event["t"]
            if not 0 <= t < duration:
                continue
            if kind in ("menu", "death", "round_end", "victory", "squad_wipe", "win", "loss"):
                boundaries.append(t)
            elif kind in ("damage", "armor_break", "knockdown", "kill"):
                origin = event.get("origin")
                score = event.get("score", 1 if origin == "recorder" else 0)
                threshold = .92 if kind == "kill" else .82
                if origin in ("manual", "both") or (
                        origin in (None, "recorder", "vision") and type(score) in (int, float)
                        and threshold <= score <= 1):
                    contacts.append(t)
        if not contacts:
            return []
        contacts.sort()
        boundaries.sort()
        cues = []
        for first, last, count, (left, right) in self._runs:
            # A brief lag between hit and HUD credit is common. Do not
            # borrow a contact from the other side of a panel or round.
            i = bisect_left(boundaries, first)
            if i and boundaries[i-1] >= left:
                left = boundaries[i-1]
            stop = min(duration, right if right is not None else duration)
            if i < len(boundaries):
                stop = min(stop, boundaries[i])
            j = bisect_left(contacts, max(left, first - .35))
            if (last >= stop or j == len(contacts) or contacts[j] >= stop
                    or contacts[j] > last + 1.5):
                continue
            cues.append(dict(kind="crossfire", t=round(first, 3), end=min(duration, round(last, 3)),
                             score=(.82 if count == 2 else .86 if count == 3 else .90),
                             reason="准星附近连续出现短促的局部闪动"))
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
