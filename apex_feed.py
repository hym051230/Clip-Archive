"""Conservative, streaming Apex kill-feed cues for the normalized HUD.

The feed is right-aligned. A red down icon moves with the length of the
victim's name, while the whole row slides down as notifications arrive.
Only the current frame's anonymous bounding boxes leave feed(); the event
history contains neither player names nor images.
"""

import cv2
import numpy as np


_LEFT, _TOP = 585, 70
_ROWS = range(14, 86, 12)
_TEXT_KERNEL = np.ones((5, 5), np.uint8)


def _observation(kind, t, y, left, right):
    return {"kind": kind, "t": t,
            "box": (_LEFT + left, _TOP + y - 5, _LEFT + right, _TOP + y + 5)}


def _downs(red, white, amber):
    # A personal down has a gold name, white weapon, compact red glyph
    # and a white target. Pings and other players' downs lack this sequence.
    stats = cv2.connectedComponentsWithStats(red.astype(np.uint8))[2]
    for x, y, w, h, area in stats[1:]:
        if not (4 <= w <= 12 and 5 <= h <= 12 and 21 <= area <= 78):
            continue
        cx, cy = int(x + w // 2), int(y + h // 2)
        row = min(_ROWS, key=lambda value: abs(value - cy))
        if not (90 <= cx <= 294 and abs(row - cy) <= 3):
            continue
        band = slice(cy - 4, cy + 4)
        weapon = white[band, cx - 36:cx - 14].sum()
        name = amber[band, cx - 75:cx - 40].sum()
        victim = white[band, cx + 9:min(cx + 32, 310)].sum()
        if (44 <= weapon < 135 and 26 <= victim < 165 and
                (38 if w <= 7 else 48) <= name < 245):
            yield cx, row


def _settlement_row(white, amber):
    """Return cue and target start, skipping the intervening rank emblem."""
    if white[256:278].sum() < 25:
        return None
    # Search for a bracketed bleed-out label. At the standard HUD scale
    # [失血过多] is ~48 px wide, bounded by two tall bracket strokes.
    for start in np.flatnonzero(white[40:204] >= 6) + 40:
        start = int(start)
        if (white[start + 44:start + 49].max() >= 6 and
                white[start:start + 48].sum() >= 125 and
                white[start + 49:start + 61].sum() < 21 and
                45 <= amber[start - 36:start - 2].sum() < 250):
            return "bleedout", start + 65

    # Final direct elimination has a weapon followed by a gold skull.
    # A yellow badge on its own, or merely a green points suffix, is weak.
    for left in np.flatnonzero(amber[76:239] >= 6) + 76:
        left = int(left)
        if (amber[left:left + 10].sum() >= 58 and
                40 <= white[left - 33:left - 7].sum() < 155 and
                45 <= amber[left - 74:left - 40].sum() < 250):
            return "elimination", left + 29
    return None


def _rewards(t, green, white, amber):
    personal, bonuses = {}, set()
    for y in _ROWS:
        band = slice(y - 5, y + 4)
        rp = green[band, 279:310]
        if not (45 <= rp.sum() <= 160 and rp[:, :13].sum() >= 14 and rp[:, 16:].sum() >= 15):
            continue
        w = white[band].sum(axis=0)
        a = amber[band].sum(axis=0)
        cue = _settlement_row(w, a)
        if cue is not None:
            kind, start = cue
            personal[y] = _observation(kind, t, y, start, 278)
        elif 100 <= w[225:278].sum() <= 265 and w[206:223].sum() < 22:
            bonuses.add(y)

    # Wipe bonus followed by three structurally verified personal rows.
    # An extra points bonus may sit above it and must never count.
    for y in bonuses:
        rows = [personal.get(y + offset) for offset in (12, 24, 36)]
        if all(rows) and rows[-1]["kind"] == "elimination":
            bleeds = sum(r["kind"] == "bleedout" for r in rows)
            if bleeds:
                for row in rows:
                    row["stack"] = True
                return list(personal.values()), bleeds
    return list(personal.values()), 0


class ApexFeed:
    def __init__(self):
        self._tracks = []
        self._events = []
        self._pending = None
        self._last_wipe = -float("inf")

    def _down(self, t, x, y):
        # A revived target can be knocked again. A fresh top-row hit after
        # the normal display interval and a gap starts a new observation.
        track = next((item for item in reversed(self._tracks) if abs(item["x"] - x) <= 2
                      and not (y == _ROWS[0] and t - item["first"] > 8.5
                               and t - item["last"] > 1.25)), None)
        if track is None:
            self._tracks.append({"x": x, "first": t, "last": t, "confirmed": False})
            return
        if not track["confirmed"] and t - track["last"] > 1.25:
            track["first"] = t
        if not track["confirmed"] and t > track["first"]:
            self._events.append({"kind": "knockdown", "t": track["first"], "score": .88,
                                 "reason": "右上角本人击倒提示连续出现"})
            track["confirmed"] = True
        track["last"] = t

    def feed(self, t, frame):
        """Process one 960×540 BGR frame, returning transient target boxes."""
        roi = frame[_TOP:_TOP + 95, _LEFT:_LEFT + 340]
        b, g, r = cv2.split(roi.astype(np.int16))
        # Keep red icons separate from magenta recording notifications.
        red = (r > 85) & (r - g > 34) & (r - b > 34) & (g - b < 30) & (b - g < 36)
        green = (g > 110) & (g - r > 24) & (g - b > 25)
        amber = (r > 106) & (r - b > 52) & (g - b > 20) & (r - g > 14) & (r - g < 101)
        low = np.minimum(np.minimum(r, g), b)
        spread = np.maximum(np.maximum(r, g), b) - low
        white = (low > 116) & (spread < 46)

        self._tracks = [item for item in self._tracks if t - item["last"] <= 3]
        observations = []
        for x, y in _downs(red, white, amber):
            self._down(t, x, y)
            observations.append(_observation("knockdown", t, y, x + 9, 310))
        if np.count_nonzero(green[:, 279:310]) < 45:
            return observations
        # The translucent feed picks up gold scenery. Require local glyph
        # contrast, allowing the white text itself to take on a warm tint.
        lum = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        contrast = cv2.morphologyEx(lum, cv2.MORPH_TOPHAT, _TEXT_KERNEL)
        text = (lum > 128) & (contrast > 30) & (spread < 115)
        rewards, bleeds = _rewards(t, green, text, amber & (contrast > 15))
        if bleeds and t - self._last_wipe > 9:
            if self._pending is None or t - self._pending[0] > .8:
                self._pending = (t, bleeds)
            elif t > self._pending[0] and bleeds == self._pending[1]:
                self._last_wipe = self._pending[0]
                self._events.append({"kind": "squad_wipe", "t": self._last_wipe,
                                     "score": .97, "rpKills": 3, "bleedouts": bleeds,
                                     "reason": "右上角出现灭队奖励、失血过多及三条本人击杀得分"})
                self._pending = None
        return observations + rewards

    def events(self):
        return sorted(self._events, key=lambda item: item["t"])
