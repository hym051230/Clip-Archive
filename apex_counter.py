"""Optional Apex fallback for a visible single-digit personal kill counter.

Detect sustained glyph changes, never infer the value or count of a jump.
Results are suggestions only, including when a change resembles a multikill.
"""

import cv2
import numpy as np


# Geometric locator for a bright rounded head, two sockets and a narrow jaw.
_LOCATOR = np.array([[int(v) for v in row] for row in (
    "000000000000", "002666665200", "059999999950", "089999999980",
    "089999999980", "074469964470", "051146641150", "047764467740",
    "002677776200", "000144441000", "000000000000",
)], dtype=np.float32)


def _counter(frame):
    strip = frame[35:46, 686:905].min(axis=2).astype(np.float32)
    scores = cv2.matchTemplate(strip, _LOCATOR, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x, _) = cv2.minMaxLoc(scores)
    if peak < 0.83 or x + 23 > strip.shape[1]:
        return None
    digit = strip[2:9, x + 12:x + 23]
    signal = digit - digit[:, [0, -1]].mean(axis=1, keepdims=True)
    if signal.max() < 55 or digit.max() < 165 or signal[:, [0, -1]].max() > 45:
        return None
    ink = np.flatnonzero(signal.max(axis=0) > signal.max() * 0.4)
    if len(ink) < 2 or ink[-1] - ink[0] > 6:
        return None
    return np.pad(signal.clip(min=0), ((0, 0), (2, 2)))


def _similar(a, b):
    # Kerning and rank updates shift the digit by a pixel or two.
    return cv2.matchTemplate(a, b[:, 2:-2], cv2.TM_CCOEFF_NORMED).max()


class CounterDetector:
    def __init__(self):
        self._events = []
        self._candidate = self._stable = None
        self._seen = self._last = self._last_event = -100.0
        self._count = 0

    def feed(self, t, frame):
        digit = _counter(frame)
        if digit is None:
            return
        gap = t - self._seen
        self._seen = t
        if self._candidate is None or gap > 0.75 or _similar(self._candidate, digit) < 0.83:
            self._start, self._candidate, self._count = t, digit, 1
            return
        self._count += 1
        if self._count < 4:
            return
        if (self._count == 4 and self._stable is not None and self._start - self._last <= 3.25
                and self._start - self._last_event > 3 and _similar(self._stable, digit) < 0.77):
            self._events.append({"kind": "kill", "t": round(self._start, 3), "score": 0.79,
                                 "reason": "个人击杀计数发生持续变化，请核对"})
            self._last_event = self._start
        self._stable, self._last = digit, t

    def events(self):
        return list(self._events)
