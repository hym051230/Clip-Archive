"""Temporal Apex HUD cues. No bundled screenshots, game artwork or player IDs."""

from collections import Counter

import cv2
import numpy as np

from apex_counter import CounterDetector


def _glyph(green):
    """Classify the shape inside an Outplayed notification, ignoring its text."""
    # A white crossed icon has a dark gap between its two lower arms.
    y, x = green.shape
    body = green[2:y-2, 1:x-1]
    left, top, w, h = cv2.boundingRect((body > 88).astype(np.uint8))
    if w < 4 or h < 4 or w > x * .84 or h > y * .78:
        return
    patch = cv2.resize(body[top:top+h, left:left+w], (7, 5)).astype(float)
    peak = float(patch.max())
    if peak < 135:
        return
    patch /= peak
    legs = min(patch[3:, :2].max(), patch[3:, -2:].max())
    if (w >= h-1 and legs > .38 and patch[3:, 3].mean() < .42 and
            patch[1:3, 2:5].mean() > .42 and patch[0, :3].max() > .32 and
            patch[0, 4:].max() > .32):
        return "kill"
    if h > w and patch[1:4, 1:5].mean() > .73 and patch[1:4, 3].mean() > .77:
        return "knockdown"


def _notices(frame):
    # The saved-event stack moves as a new item pushes an earlier one down.
    # Count visible symbols simultaneously instead of tracking their row.
    corner = frame[18:190, 720:958]
    pink = cv2.inRange(corner, (24, 0, 166), (166, 68, 255))
    hits = Counter()
    for x, y, w, h, area in cv2.connectedComponentsWithStats(pink)[2][1:]:
        if not (9 <= w <= 22 and 10 <= h <= 24 and .61 < w/h < 1.24 and area > w*h*.44):
            continue
        adjacent = corner[y+2:y+h-2, x+w+2:x+w+29]
        if adjacent.shape[1] < 16 or np.median(adjacent) > 86 or adjacent.max() < 96:
            continue
        kind = _glyph(corner[y:y+h, x:x+w, 1])
        # Knockdown notifications have a long caption. Exclude compact
        # assist icons which otherwise resemble them after downscaling.
        if kind and (kind != "knockdown" or x < 158):
            hits[kind] += 1
    return hits


def _armor_break(frame):
    """Match the Chinese enemy-shield line, not arbitrary orange ping text."""
    # Seven pale characters ending in a short horizontal dash, followed by
    # an orange legend name. The feed is right-aligned and slides in rows.
    for y in range(79, 140, 12):
        color = frame[y:y+8, 870:895].astype(np.int16)
        amber = ((color[..., 2] - color[..., 0] > 32)
                 & (color[..., 2] - color[..., 1] > 18) & (color[..., 2] > 105))
        if amber.sum() < 30:
            continue
        for length in (2, 3, 4, 5):
            x = round(814 - length * 10.5)
            row = frame[y:y+8, x:x+81].min(2).astype(np.float32)
            dash = row[:, 74:]
            if dash[4:6].mean() - dash[[0, 1, 2, 7]].mean() < 13:
                continue
            background = frame[[y-1, y+9], x:x+81].min(2).mean(0)
            ink = row - background
            blocks = ink[:, :72].reshape(8, 6, 12).mean((0, 2))
            if blocks.min() < 12 or blocks.mean() < 24:
                continue
            # The second glyph (人) has a narrow stem and two feet.
            stem = ink[1:4, 14:17].mean()
            gap = ink[1:4, [11, 12, 18, 19]].mean()
            feet = ink[5:7, [12, 13, 17, 18]].mean()
            if stem - gap > 25 and feet - gap > 14 and ink[5:7, 15].mean() < stem - 12:
                return True
    return False


def _damage_signature(frame):
    # Read changes in the damage digits, not in the neighbouring RP or kill counters.
    # Ignore nonstandard overlays and red spectating/death banners.
    hud = frame[33:48, 846:882]
    grey = hud.min(axis=2).astype(np.float32)
    if grey[1].mean() < max(96., grey[3].mean()+28) or grey[13].mean() < grey[11].mean()+14:
        return
    digits = grey[4:11, 10:33]
    if digits.std() < 29 or np.count_nonzero(digits > 185) < 9:
        return
    signal = digits.ravel()-digits.mean()
    return signal / np.linalg.norm(signal)


class ApexDetector:
    """Corroborate recurring frame signals. Scores are heuristic, not probabilities."""

    def __init__(self):
        self._counter = CounterDetector()
        self._recent = []
        self._found = []
        self._visible = {}
        self._last_seen = {}
        self._previous = None
        self._stable = None
        self._last_damage = -10.
        self._shield = -10.
        self._last_break = -10.

    def feed(self, t, frame):
        self._counter.feed(t, frame)
        if _armor_break(frame):
            if t - self._shield <= .55 and t - self._last_break > 1.25:
                self._found.append({"kind": "armor_break", "t": round(self._shield, 3),
                                    "score": .86, "reason": "右上角出现敌人破甲提示"})
            if t - self._shield <= .55:
                self._last_break = t
            self._shield = t
        notices = _notices(frame)
        self._recent = [(at, items) for at, items in self._recent if t-at <= 1.55]
        self._recent.append((t, notices))
        for kind in ("kill", "knockdown"):
            # Require persistence, then count the extra copy in stacked multikills.
            counts = sorted((rows[kind] for _, rows in self._recent), reverse=True)
            count = counts[1] if len(counts) >= 2 else 0
            visible = self._visible.get(kind, 0)
            if count >= visible:
                self._last_seen[kind] = t
            if count > visible:
                stamp = next(at for at, rows in self._recent if rows[kind] >= count)
                for _ in range(count-visible):
                    self._found.append({"kind": kind, "t": round(stamp, 3),
                                        "score": .96 if kind == "kill" else .84,
                                        "reason": "画面中持续出现的 Outplayed 事件图标"})
                self._visible[kind] = count
            elif t - self._last_seen.get(kind, t) > .9:
                self._visible[kind] = count
        sig = None if notices["knockdown"] else _damage_signature(frame)
        if sig is None:
            self._previous = None
            return
        previous = self._previous
        self._previous = (t, sig)
        if previous is None or t - previous[0] > .55 or float(previous[1] @ sig) < .87:
            return
        stable = self._stable
        self._stable = (t, sig)
        if stable is None:
            # In BR the panel appears after the first damage. Exclude the clip's
            # opening frames where an already visible total is not evidence.
            if t < 2:
                return
            score = .58
        elif t-stable[0] > 5 or float(stable[1] @ sig) >= .79:
            return
        else:
            score = .82
        if t - self._last_damage > .68:
            self._found.append({"kind": "damage", "t": round(previous[0], 3),
                                "score": score, "reason": "伤害统计栏出现或数值变化"})
            self._last_damage = t

    def events(self):
        # The counter is only a hint. Never add it to a detected notification.
        extra = [] if any(e["kind"] in ("kill", "knockdown") for e in self._found) else self._counter.events()
        return sorted(self._found + extra, key=lambda e: e["t"])
