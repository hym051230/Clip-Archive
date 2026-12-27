"""Offline Apex weapon hints from the active gun and ammunition HUD.

The two inventory captions may be covered by a recorder watermark, and the
first caption need not be the equipped weapon. Use the *large* icon above
the captions. Rules describe coarse geometry at 960x540, not image assets.
"""

from __future__ import annotations

import cv2
import numpy as np


def _ammo(badge):
    """Classify the colored badge beside the magazine, ignoring white text."""
    hsv = cv2.cvtColor(badge, cv2.COLOR_BGR2HSV)
    hue = hsv[..., 0][(hsv[..., 1] > 49) & (hsv[..., 2] > 64)].astype(int)
    if hue.size < 85:
        return None
    hue[hue > 173] -= 180
    for kind, low, high in (("light", 7, 21), ("energy", 22, 45),
                            ("heavy", 65, 95), ("shotgun", -6, 6),
                            ("sniper", 105, 152), ("supply", 155, 173)):
        if np.count_nonzero((hue >= low) & (hue <= high)) >= .68 * hue.size:
            return kind
    return None


def _classify(ammo, x, width, height, shape):
    """Separate similar guns by where the magazine/stock extends below the barrel."""
    w, h = width, height
    if not 10 <= h <= 19 or not 30 <= w <= 86:
        return None
    fill = shape.mean()
    if not .28 <= fill <= .77:
        return None
    lower = shape[h//2:]
    left = lower[:, :w//3].mean()
    middle = lower[:, w//3:2*w//3].mean()
    right = lower[:, 2*w//3:].mean()
    upper_left = shape[:h//2, :w//3].mean()
    # These weapons have appeared with different ammunition or supply
    # drop variants; the icon must still satisfy the same shape tests.
    if (ammo in ("light", "heavy") and 44 <= x <= 48 and 59 <= w <= 63
            and .47 <= fill <= .67 and left > .26 and middle > .4 and right > .25):
        return "C.A.R."
    if (ammo in ("light", "supply") and 38 <= x <= 42 and 72 <= w <= 75
            and left < .14 and middle < .35 and right > .23):
        return "G7 Scout"
    if ammo == "light":
        if (49 <= x <= 53 and 56 <= w <= 60 and h >= 14 and .30 <= fill <= .48
                and left < .16 and .27 <= middle <= .55 and .07 <= right < .26):
            return "R-99"
        if (44 <= x <= 48 and 61 <= w <= 64 and .32 <= fill <= .49
                and left < .11 and .15 <= middle <= .38 and right < .24):
            return "R-301"
        if 61 <= x <= 65 and w <= 34 and fill >= .53 and upper_left > .73 and right > .4:
            return "Alternator"
        if 40 <= x <= 44 and 69 <= w <= 73 and .38 <= fill <= .56 and middle > .35 and right > .34:
            return "Spitfire"
    elif ammo == "heavy":
        if 58 <= x <= 62 and 38 <= w <= 42 and fill > .55 and left > .38 and middle > .4 and right > .45:
            return "Prowler"
        if (45 <= x <= 49 and 59 <= w <= 62 or 39 <= x <= 43 and 68 <= w <= 72):
            if left < .18 and .29 <= middle <= .52 and .10 <= right < .38 and .34 <= fill <= .51:
                return "Hemlok"
    elif ammo == "energy":
        if 59 <= x <= 63 and w <= 35 and left < .15 and middle < .22 and right > .47:
            return "RE-45"
        if 48 <= x <= 52 and 50 <= w <= 54 and left < .2 and .28 < middle < .58 and right < .31:
            return "Volt"
        if 46 <= x <= 51 and 55 <= w <= 60 and fill > .55 and left > .3 and middle > .5 and right > .59:
            return "L-STAR"
        if 41 <= x <= 45 and 62 <= w <= 66 and fill > .46 and left < .29 and right > .45:
            return "HAVOC"
        if 38 <= x <= 42 and 71 <= w <= 75 and upper_left < .48 and left < .24 and .12 < right < .31:
            return "Devotion"
        if 37 <= x <= 41 and 72 <= w <= 76 and upper_left > .52 and middle > .34 and right > .31:
            return "Nemesis"
        if 34 <= x <= 38 and 76 <= w <= 80 and left < .08 and middle < .13 and right > .32:
            return "Triple Take"
    elif ammo == "shotgun":
        if 42 <= x <= 47 and 66 <= w <= 70 and left < .12 and middle > .24 and right < .26:
            return "EVA-8"
        if 40 <= x <= 44 and 69 <= w <= 73 and h <= 14 and left < .18 and middle < .32 and right > .63:
            return "Peacekeeper"
        if 32 <= x <= 36 and 81 <= w <= 85 and upper_left > .67 and left > .2 and right > .35:
            return "Mastiff"
    elif ammo == "sniper":
        if 57 <= x <= 61 and 35 <= w <= 39 and .5 <= fill <= .7 and upper_left > .8 and right > .45:
            return "Wingman"
        if 35 <= x <= 39 and 77 <= w <= 81 and h <= 13 and .06 < left < .2 and .2 < right < .42:
            return "Longbow"
    elif ammo == "supply":
        if 34 <= x <= 38 and 79 <= w <= 83 and h <= 13 and left < .06 and middle < .4 and right > .32:
            return "30-30"
        if 30 <= x <= 34 and w >= 83 and upper_left < .3 and middle > .46 and right > .58:
            return "Kraber"
    return None


def _weapon(frame):
    if frame.shape[:2] != (540, 960):
        frame = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    hud = frame[480:537, 740:960]
    ammo = _ammo(hud[15:31, 164:181])
    if not ammo:
        return None
    # Require illuminated magazine digits and contrast against the HUD panel.
    digits = hud[15:30, 124:151].min(axis=2)
    if not .06 <= (digits >= 152).mean() <= .88 or digits.std() < 21:
        return None
    area = hud[12:31, 28:117]
    gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
    low, high = np.percentile(gray, (20, 92))
    if high - low < 48:
        return None
    threshold = max(145, (low + high) * .5)
    # Both white and gold icons have a bright red channel.
    mask = ((gray >= threshold) & (area[..., 2] >= 160)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n < 2:
        return None
    idx = stats[1:, cv2.CC_STAT_AREA].argmax() + 1
    x, y, width, height, _ = stats[idx]
    if not 1 <= y <= 7:
        return None
    shape = labels[y:y+height, x:x+width] == idx
    return _classify(ammo, x + 28, int(width), int(height), shape)


class WeaponDetector:
    """Emit confirmed runs, never interpolating through a different weapon."""

    def __init__(self, game, quick=False):
        self.enabled = game == "apex"
        self.quick = quick
        self._events = []
        self._last = None
        self._count = 0

    def feed(self, t, frame):
        if not self.enabled:
            return
        name = _weapon(frame)
        if not name:
            return
        t = float(t)
        if self._last and t <= self._last["end"]:
            return
        if not self._last or self._last["value"] != name or (
                not self.quick and t - self._last["end"] > 1.0):
            self._last = {"kind": "weapon", "t": t, "value": name}
            self._count = 0
        self._count += 1
        self._last.update(end=t, score=.82 if self._count == 1 else .94,
                          reason=f"{self._count} 帧右下角当前武器轮廓与弹药类型相符")
        if self._count == (1 if self.quick else 2):
            self._events.append(self._last)

    def events(self):
        return [event.copy() for event in self._events]
