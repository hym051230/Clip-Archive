"""Small local readers for the player's health bar and cumulative damage."""

from collections import Counter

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


def _digit(patch):
    h, w = patch.shape
    if not 4 <= w <= 11 or h != 10:
        return None
    if w <= 6:
        return "1" if patch[:, -3:].mean() > .58 and patch[3:, :2].mean() < .38 else None
    scores = _DIGITS @ _normalize(patch)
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
    if scores[best] - scores[runner_up] < .025:
        return None
    return str(best)


def _damage(strip):
    if strip.shape != (29, 96):
        return None
    base = np.median(strip[5:8, 32:72])
    if base > 191 or strip[9:19, 63:74].max() < max(170, base + 35):
        return None
    ink = np.clip((strip[9:19].astype(np.float32) - base) / (227 - base), 0, 1)
    active = (ink > .55).sum(axis=0) >= 2
    runs = np.flatnonzero(np.diff(np.r_[False, active, False])).reshape(-1, 2)
    ends = [(a, b) for a, b in runs if 70 <= b <= 75]
    if len(ends) != 1:
        return None
    digits = ""
    cursor = ends[0][1]
    for a, b in reversed(runs):
        if b > cursor:
            continue
        if cursor - b >= 4:
            break
        if len(digits) >= 4:
            return None
        digit = _digit(ink[:, a:b])
        if digit is None:
            return None
        digits = digit + digits
        cursor = a
    if not digits or digits.startswith("0"):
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
        self.hits = Counter()
        self.minimum = None
        self.previous = None

    def observe(self, frame, layout=None):
        field = damage_strip(frame, layout)
        if field is not None:
            value = _damage(field)
            if value:
                self.hits[value] += 1

    def feed(self, frame):
        hp = health_percent(frame)
        if hp and self.previous and abs(hp - self.previous) <= 4:
            value = max(hp, self.previous)
            self.minimum = min(self.minimum or 100, value)
        self.previous = hp

    def summary(self):
        stable = [v for v, n in self.hits.items() if n >= 3]
        return {"health": self.minimum, "damage": max(stable, default=None)}
