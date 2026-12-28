"""Local HUD readers for health and damage dealt during the recording."""

from collections import deque

import cv2
import numpy as np
from hudlayout import Layout, active_rect, luma_plane


# Generic seven-row digits, matched only within the damage field. At 1080p
# the full-height strokes are ten pixels high and '1' has a narrow advance.
_GLYPHS = (
    "11111 11011 11011 11011 11011 11011 11111",
    "111 011 011 011 011 011 011",
    "11111 10011 00011 00110 01100 11000 11111",
    "11111 00011 00110 00111 00011 10011 11111",
    "00110 01110 01110 10110 11111 00110 00110",
    "11111 11000 11000 11111 00011 10011 11111",
    "11111 11001 11000 11111 11011 11011 11111",
    "11111 00011 00011 00110 00110 01100 01100",
    "11111 11011 11011 11111 11011 11011 11111",
    "11111 11011 11011 11111 00011 10011 11111",
)


def _normalize(img):
    scaled = cv2.resize(img.astype(np.float32), (12, 12))
    scaled -= scaled.mean()
    return scaled.ravel() / max(.001, np.linalg.norm(scaled))


def _template(text):
    mask = np.array([[float(x) for x in row] for row in text.split()], np.float32)
    return _normalize(mask)


_DIGITS = np.stack([_template(text) for text in _GLYPHS])


def _digit(patch, adaptive=False):
    h, w = patch.shape
    if h != 10 or not 3 <= w <= 11 or (w == 3 and not adaptive):
        return None
    if w <= 6:
        if patch[:, -3:].mean() > .58 and patch[3:, :2].mean() < .38:
            return "1"
        if not adaptive:
            return None
    scores = _DIGITS @ _normalize(patch)
    if w <= 6:
        # Resizing a narrow HUD can leave just the bright stem of a 1.
        # A compressed 4 or 7 can also be six pixels wide.
        if w <= 5 and patch[:, -3:].mean() > .58 and scores[1] > .48:
            return "1"
        if w < 6 or max(scores[4], scores[7]) < .68:
            return None
    scores[1] = -1
    runner_up, best = scores.argsort()[-2:]
    if scores[best] < .46:
        return None
    if best in (6, 8, 9):
        if patch[6, :3].mean() < .55:
            return "9"
        if patch[3, -3:].mean() < .56:
            return "6"
        return "8"
    if scores[best] - scores[runner_up] < (.055 if adaptive else .025):
        return None
    return str(best)


def _damage(strip):
    if strip.shape != (29, 96):
        return None
    peak = strip[9:19, 63:74].max()
    if peak < 170:
        return None
    # Keep the fixed baseline first. Broadening the strokes in the
    # adaptive pass can join adjacent digits in tightly spaced counters.
    base = np.median(strip[5:8, 32:72])
    if base <= 191 and peak >= base + 35:
        ink = np.clip((strip[9:19].astype(np.float32) - base) / (227 - base), 0, 1)
        value = _number(strip, ink, (ink > .55).sum(axis=0) >= 2)
        if value is not None:
            return value
    base = np.median(strip[4:7, 32:72])
    if base > 191 or peak < base + 35:
        return None
    # Anchor the ten glyph rows to the rightmost digit. Resampling and
    # manually calibrated 4:3 layouts can shift the baseline by a pixel or two.
    rows = np.clip((strip[7:21].astype(np.float32) - base) / (227 - base), 0, 1)
    sums = np.r_[0, rows[:, 64:75].sum(axis=1).cumsum()]
    top = (sums[10:] - sums[:-10]).argmax()
    ink = rows[top:top+10]
    active = ((ink > .46).sum(axis=0) >= 2) | (ink.max(axis=0) > .61)
    return _number(strip, ink, active, adaptive=True)


def _number(strip, ink, active, adaptive=False):
    runs = np.flatnonzero(np.diff(np.r_[False, active, False])).reshape(-1, 2)
    ends = [(a, b) for a, b in runs if 70 <= b <= 75]
    if len(ends) != 1:
        return None
    digits = ""
    cursor = ends[0][1]
    for a, b in reversed(runs):
        if b > cursor:
            continue
        if cursor - b >= (5 if adaptive else 4):
            break
        if len(digits) >= 4:
            return None
        digit = _digit(ink[:, a:b], adaptive)
        if digit is None:
            return None
        digits = digit + digits
        cursor = a
    if not digits or (len(digits) > 1 and digits.startswith("0")):
        return None
    # The damage icon extends to the left of the number. Reject unrelated
    # HUD captions and partially covered digits.
    if cursor < 26 or strip[8:20, cursor-16:cursor-2].std() < 7:
        return None
    return int(digits)


def health_percent(frame):
    bar = frame[513:517, 90:206]
    strength = bar.min(axis=2).mean(axis=0)
    white = strength > 172
    # Horizontal resampling can blend a single pixel of each endpoint
    # into the dark HUD surround, particularly in 4:3 recordings.
    for i, neighbor in ((0, 1), (-1, -2)):
        if strength[i] > 146 and white[neighbor]:
            white[i] = True
    length = int(np.flatnonzero(~white)[0]) if not white.all() else len(white)
    if length < 3 or white[length:].sum() > 2:
        return None
    inner = bar[:, :length].min(axis=2).mean()
    edge = frame[[512, 518], 90:90 + length].min(axis=2).mean()
    if inner - edge < 65:
        return None
    if length < 112:
        tail = bar[:, length + 2:].min(axis=2)
        if tail.mean() > 108 or tail.std() >= 35:
            return None
    return round(100 * length / len(white))


def damage_strip(frame, layout=None):
    """Crop before reducing resolution. Read just a few luma rows, never the full image."""
    if layout is None:
        luma = luma_plane(frame)
        if luma is None:
            return None
        layout = Layout(active_rect(luma))
    x0, y0, x1, y1 = layout.damage or layout.right_region(1680, 67, 1776, 96)
    if x1 - x0 < 50 or y1 - y0 < 17:
        return None
    field = luma_plane(frame, (x0, y0, x1, y1))
    if field is None or not field.size:
        return None
    return cv2.resize(field, (96, 29), interpolation=cv2.INTER_LINEAR)


class ApexStats:
    def __init__(self):
        self._recent = deque(maxlen=5)
        self._start = self._end = self._peak = None
        self._prior = None
        self._support = 0
        self._reset = False
        self.minimum = None
        self.previous = None

    def observe(self, frame, layout=None):
        field = damage_strip(frame, layout)
        value = _damage(field) if field is not None else None
        # At 4 samples/s, demand three matching readings in a one-second
        # window. Missing samples age out votes but never mean zero damage.
        if value is not None and value == self._end:
            self._support += 1
        self._recent.append(value)
        if value is None or self._recent.count(value) < 3:
            return
        # Evidence from a previous plateau must not be reused to confirm
        # a different value, e.g. one stray low digit on either side.
        self._recent.clear()
        if value == self._end:
            return
        if self._start is None:
            self._start = value
        if self._end is not None and value < self._end:
            if value > 0 and value == self._prior and self._support < 6:
                # Compression can close the loop on a 6 and briefly turn
                # 66 into 68 or 88. Discard the spike on an exact return.
                self._prior = None
            else:
                # A new match, spectator switch or repeated OCR error makes
                # subtraction unsafe. Never count a rebound as fresh damage.
                self._reset = True
        else:
            self._prior = self._end
        self._support = 3
        self._end = value
        self._peak = max(self._peak or 0, value)

    def feed(self, frame):
        hp = health_percent(frame)
        if hp and self.previous and abs(hp - self.previous) <= 4:
            value = max(hp, self.previous)
            self.minimum = min(self.minimum or 100, value)
        self.previous = hp

    def summary(self):
        start = None if self._reset else self._start
        end = None if self._reset else self._end
        # Keep the cumulative peak for legacy readers only.
        return {"health": self.minimum, "damage": self._peak,
                "damageStart": start, "damageEnd": end,
                "damageDelta": end - start if start is not None else None}
