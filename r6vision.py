"""Read a player's own Siege score notifications from 960×540 BGR samples.

The shared log can only corroborate a finishing blow when the player's
operator icon is on the attacking side. No player names are retained.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from r6feed import SiegeFeed


def _points(value: int) -> np.ndarray:
    """Draw small +100 and +75 stencils using simple strokes at analysis scale."""
    mask = np.zeros((9, 22), np.float32)
    plus = 3 if value == 100 else 8
    mask[2:7, plus] = 1
    mask[4, plus - 2:plus + 3] = 1
    if value == 100:
        mask[1, 6:9] = 1
        mask[1:8, 7:9] = 1
        for x in (10, 16):
            mask[1:8, x:x + 5] = 1
            mask[2:7, x + 2] = 0
            mask[[1, 7], x] = mask[[1, 7], x + 4] = 0.5
    else:
        mask[1, 11:16] = 1
        for y, x in enumerate((14, 14, 13, 12, 12, 11), 2):
            mask[y, x:x + 2] = 1
        mask[[1, 3, 7], 16:21] = 1
        mask[2, 16:18] = mask[6, 16:18] = 1
        mask[4:7, 19:21] = 1
    mask[7] *= 0.5
    return cv2.GaussianBlur(mask, (3, 3), 0.5)


def _cross(size: int) -> np.ndarray:
    mask = np.eye(size, dtype=np.float32)
    return cv2.GaussianBlur(np.pad(np.maximum(mask, mask[:, ::-1]), 2), (7, 7), 0.9)


_SCORES = {v: _points(v) for v in (100, 75)}
_CROSSES = [_cross(s) for s in (7, 11, 17)]
_NEIGHBORHOOD = np.ones((7, 13), np.uint8)


def _red_cross(frame):
    # The short-lived hit marker helps align timestamps. On its own it does
    # not prove a kill, even when it is centered and bright red.
    center = frame[258:282, 468:492].astype(np.float32)
    red = center[:, :, 2] - center[:, :, :2].max(axis=2)
    if red[10:14, 10:14].max() < 85:
        return False
    for cross in _CROSSES:
        radius = len(cross) // 2
        region = red[10 - radius:14 + radius, 10 - radius:14 + radius]
        if cv2.matchTemplate(region, cross, cv2.TM_CCOEFF_NORMED).max() >= 0.68:
            return True
    return False


def _banner(frame):
    # Large centered white round result, with a gap above and below the line.
    white = cv2.inRange(frame[220:260, 400:560], (205, 205, 205), (255, 255, 255))
    middle = cv2.countNonZero(white[10:31]) / (21 * 160)
    edges = (cv2.countNonZero(white[:7]) + cv2.countNonZero(white[33:])) / (14 * 160)
    return 0.28 < middle < 0.82 and middle - edges > 0.18


def _own_credit(frame, icon):
    """Match the player's operator on the left of the newest blue-on-red row."""
    strip = frame[166:180, 586:702]
    match = cv2.matchTemplate(strip, icon, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(match)
    if score < .73:
        return False
    x += 586
    y += 166
    left = frame[y+1:y+9, x+16:x+45].astype(np.float32)
    right = frame[y+1:y+9, 786:806].astype(np.float32)
    return (left[:, :, 0] - left[:, :, 2]).mean() > 22 and (
        right[:, :, 2] - right[:, :, 0]).mean() > 30


def _rows(frame):
    """Check the points, colored score bar, and label width below each score."""
    panel = frame[160:322, 680:960]
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY).astype(np.float32)
    for value, stencil in _SCORES.items():
        scores = cv2.matchTemplate(gray[:145, 21:-7], stencil, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where((scores >= 0.76) & (scores == cv2.dilate(scores, _NEIGHBORHOOD)))
        for y, col in zip(ys.tolist(), xs.tolist()):
            x = col + 21
            blue, green, red, _ = cv2.mean(panel[y + 1:y + 16, x + 25:x + 27])
            if blue - red < 45 or green - red < 15 or blue < 145:
                continue
            label = gray[y + 11:y + 16, x - 21:x + 21]
            background = gray[y + 8:y + 11, x - 21:x + 21].mean(axis=0)
            ink = (label > 160) & (label > background + 30)
            # The short personal kill label (e.g. "Kill" or two Chinese
            # characters) ends here. "Round Win" extends farther to the left.
            left_ink = np.count_nonzero(ink[:, :28])
            if np.count_nonzero(ink[:, 30:]) < 13:
                continue
            match = float(scores[y, col])
            if value == 75:
                if match >= 0.80:
                    yield "assist", match
            elif left_ink <= 10:
                yield "kill", match
            elif left_ink >= 28 and _banner(frame):
                yield "victory", match


@dataclass
class _Notice:
    kind: str
    start: float
    last: float
    peak: float = 0
    hits: int = 0


class R6Detector:
    """Track stacked score rows, including rapid kills visible in one sample."""

    def __init__(self):
        self._first = None
        self._notices: list[_Notice] = []
        self._active = {"kill": [], "assist": [], "victory": []}
        self._markers: list[float] = []
        self._icon = None
        self._icon_time = -10
        self._last_credit = -10
        self._finishes = []
        self._feed = SiegeFeed()

    def feed(self, t: float, frame: np.ndarray) -> None:
        if self._first is None:
            self._first = t
        if _red_cross(frame):
            self._markers.append(t)
        # A teammate can down an enemy before the player's finishing blow.
        # In that case the personal score can be +75 despite a kill-feed
        # credit. Require a NEW row, not one lingering from a previous kill.
        banner = _banner(frame)
        if not banner:
            b, _, r, _ = cv2.mean(frame[75:81, 377:390])
            if b > 110 and b - r > 28:
                icon = frame[59:73, 374:393]
                if icon.std(axis=(0, 1)).max() > 24:
                    self._icon = cv2.resize(icon, (14, 10), interpolation=cv2.INTER_AREA)
                    self._icon_time = t
        icon_ready = self._icon is not None and t - self._icon_time <= 2.2
        if icon_ready:
            self._feed.feed(t, frame, self._icon)
        if icon_ready and _own_credit(frame, self._icon):
            if banner:
                if t - self._last_credit > 1.25:
                    self._finishes.append([t, 1])
                elif self._finishes and t - self._finishes[-1][0] <= 1.5:
                    self._finishes[-1][1] += 1
            self._last_credit = t
        rows = {kind: [] for kind in self._active}
        for kind, score in _rows(frame):
            rows[kind].append(score)
        for kind, matches in rows.items():
            # Rows slide up and the oldest disappears first. Match bottom-up,
            # bridging brief occlusions and the entrance animation of a new row.
            if kind == "victory" and matches:
                matches = [max(matches)]
            hold = 5.0 if kind == "victory" else 1.25
            active = [n for n in self._active[kind] if t - n.last <= hold]
            while len(active) < len(matches):
                notice = _Notice(kind, t, t)
                self._notices.append(notice)
                active.append(notice)
            for notice, score in zip(reversed(active), reversed(matches)):
                notice.last = t
                notice.peak = max(notice.peak, score)
                notice.hits += 1
            self._active[kind] = active

    def events(self) -> list[dict]:
        events = []
        last_kill = -1.0
        reasons = {"kill": "个人 +100 击杀提示", "assist": "个人 +75 助攻提示",
                   "victory": "回合胜利横幅和 +100 得分"}
        for notice in self._notices:
            kind = notice.kind
            t = max(self._first, notice.start - 0.4)
            reason = reasons[kind]
            marker = None
            if kind == "kill":
                nearby = [m for m in self._markers if m > last_kill + 0.14 and
                          notice.start - 1.8 <= m <= notice.start]
                if nearby:
                    marker = min(nearby, key=lambda m: abs(m - t))
                    t = marker
                    reason += "和红色命中标记"
                t = max(last_kill + 0.2, t)
                last_kill = t
            repeated = notice.hits >= 3 or (marker is not None and notice.hits >= 2)
            # A row already present in the opening frame could have been
            # awarded before this recording began. Keep it for review only.
            if repeated and notice.start > self._first and notice.peak >= 0.82:
                confidence = 0.98 if marker is not None else 0.95
            else:
                confidence = 0.86 if notice.hits > 1 else 0.68
            events.append(dict(kind=kind, t=round(t, 3), score=confidence, reason=reason))
        self._feed.confirm(events, self._first, self._markers)
        for stamp, votes in self._finishes:
            nearby = {e["kind"] for e in events if e["score"] >= .82 and abs(e["t"] - stamp) <= 1.5}
            if votes >= 3 and {"assist", "victory"} <= nearby and "kill" not in nearby:
                events.append(dict(kind="kill", t=round(max(self._first, stamp - .25), 3),
                                   score=.89, reason="胜利时击杀栏出现本方当前干员，个人得分为助攻，请核对补枪"))
        return sorted(events, key=lambda event: event["t"])
