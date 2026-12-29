"""Conservative Siege HUD cues at 960x540. Keep only timestamps and counts."""
from __future__ import annotations

import cv2
import numpy as np

from r6vision import _banner, _SCORES


def _fallen_mark():
    # A softly shaded X sits below each eliminated operator.
    y, x = np.mgrid[-4.5:5.5, -5.5:6.5]
    diagonals = np.exp(-((abs(x) - 1.35 * abs(y)) / 1.35) ** 2)
    return (diagonals * np.clip(1.05 - .18 * abs(y), 0, 1)).astype(np.float32)


_FALLEN = _fallen_mark()
_BONUS = cv2.GaussianBlur(np.array([
    [0, 0, 0, 0,  1, 1, 1, 0,  0, 1, 1, 0],
    [0, 1, 1, 0,  0, 0, 1, 1,  1, 0, 1, 1],
    [1, 1, 1, 1,  0, 1, 1, 0,  1, 0, 0, 1],
    [0, 1, 1, 0,  1, 1, 0, 0,  1, 0, 1, 1],
    [0, 0, 0, 0,  1, 1, 1, 1,  0, 1, 1, 0],
], np.float32), (3, 3), .45)


def _clutch(frame):
    # On the supported blue-vs-red HUD, the highlighted fifth slot is ours.
    if frame[75:81, 378:389, 0].mean() < 110:
        return 0
    alive = 0
    for x in (281, 307, 332, 358, 383, 578, 603, 629, 654, 680):
        side = 0 if x < 480 else 2
        patch = frame[73:83, x-6:x+6].astype(np.float32)
        band = patch[:, :, side]
        tint = float((band - patch[:, :, 2-side]).mean())
        if tint < (24 if side == 0 else 42):
            return 0
        similarity = cv2.matchTemplate(band, _FALLEN, cv2.TM_CCOEFF_NORMED)[0, 0]
        if similarity > .66 and band.max() - band.min() > 65:
            if x == 383:
                return 0
        elif similarity < .35 and (x == 383 or side == 2):
            if side == 2:
                if band[5:8].mean() < 120:
                    return 0
                alive += 1
        else:
            return 0
    return alive


def _round_result(frame):
    # Both LOST and WON show a large white result and a blue team name.
    # Require the three strokes / two feet of W and the open center of O.
    if not _banner(frame):
        return None
    word = frame[229:252, 385:451].min(axis=2) > 205
    for dx in (0, 1, 2):
        top = word[2:6, dx:].mean(axis=0)
        low = word[16:20, dx:].mean(axis=0)
        if (min(top[2:5].mean(), top[11:14].mean(), top[22:25].mean(),
                low[6:9].mean(), low[17:20].mean()) > .72
                and low[11:15].mean() < .28 and word[7:15, dx+33:dx+38].mean() < .25
                and word[8:15, dx+28:dx+32].mean() > .72):
            return "win"
        # LOST has a vertical left bar, a wide foot, the O nearer the left
        # edge and a tall T towards the center. A missing W is not a loss.
        glyph = word[:, dx:]
        if (glyph[2:21, 1:5].mean() > .8 and glyph[2:16, 7:14].mean() < .2
                and glyph[20:22, 6:13].mean() > .75
                and glyph[7:16, 17:20].mean() > .75 and glyph[7:16, 22:26].mean() < .2
                and glyph[7:16, 29:32].mean() > .75
                and glyph[2:5, 56:65].mean() > .7 and glyph[6:21, 59:62].mean() > .75):
            return "loss"
    return None


def _planted(frame):
    """A red timer plate with a centered yellow objective diamond.

    Return the visible side, not credit for personally planting or disabling.
    A normal low-clock warning only changes the color of the digits.
    """
    plate = frame[54:83, 452:510]
    b, g, r = cv2.split(plate)
    if np.count_nonzero((r > 150) & (g < 65) & (b < 120)) < 1270:
        return None
    diamond = (r > 158) & (g > 112) & (b < 94)
    icon = diamond[9:20, 24:34]
    if not (32 <= icon.sum() <= 84 and diamond.sum() - icon.sum() < 12
            and icon[:3, 3:7].sum() >= 4 and icon[-3:, 3:7].sum() >= 4
            and icon[3:8, :2].sum() >= 3 and icon[3:8, -2:].sum() >= 3):
        return None
    side = frame[61:75, 402:423].min(axis=2) > 148
    # Tower on the left = defending. Crossed swords = attacking.
    if side[8:13, 7:14].mean() > .78 and side[:, :4].sum() < 4:
        return "defense"
    if (side[:4, :6].sum() >= 5 and side[:4, -6:].sum() >= 5
            and side[5:9, 8:13].sum() > 9 and side[-4:, 8:13].sum() < 4):
        return "attack"
    return None


def _health(frame):
    """Approximate remaining health from the highlighted operator's bar."""
    # Only the local operator has a light background above the portrait.
    top = frame[55:57, 376:391].mean((0, 1))
    if top.min() < 108 or top.max() - top.min() > 35:
        return None
    b, g, r = frame[80:82, 376:391].mean((0, 1))
    if b < 110 or b - r < 36 or g - r < 20:
        return None
    strip = frame[77, 374:392].astype(np.int16)
    light = (strip.min(axis=1) >= 140) & (strip.max(axis=1) - strip.min(axis=1) < 50)
    critical = (strip[:, 2] > 130) & (strip[:, 2] - strip[:, 1] > 80)
    if not (light[0] or critical[0]) or (critical.any() and light.any()):
        return None
    filled = light | critical
    length = np.flatnonzero(filled)[-1] + 1
    # A tick mark may interrupt a bright bar. Reject scattered pixels,
    # nonempty backgrounds or an implausibly long critical red segment.
    if (length - filled.sum() > 1 or (critical[0] and length > 7)
            or (length < 17 and strip[length+1:].max() > 120)):
        return None
    return 5 * round(20 * int(length) / len(strip))


def _penetration(gray, x, y):
    """English Penetration +10. Reject a longer Carrier Denied +10."""
    if x < 51 or y + 5 > gray.shape[0]:
        return False
    bonus = gray[y:y+5, x+10:x+22]
    # Plus, upright 1 and hollow zero. Avoid a +20 or a floating +10
    # elsewhere on screen. The second bonus line is one pixel higher.
    if (bonus[:4, 6].mean() < 168 or bonus[:4, 6].mean() - bonus[:4, 7].mean() < 33
            or bonus[1:3, 3].mean() - bonus[1:3, 0].mean() < 57
            or min(bonus[1:3, 8].mean(), bonus[1:3, 10].mean()) - bonus[1:3, 9].mean() < 30):
        return False
    text = gray[y:y+5, x-51:x+10]
    ink = text > gray[y-3:y-1, x-51:x+10].mean(axis=0) + 21
    # Leading P and a continuous word spanning approximately 42 pixels.
    return (ink[:, :13].sum() < 10 and ink[:, 14:17].sum(axis=0).max() >= 3
            and ink[:, 15:24].sum() >= 9 and ink[:, 24:43].sum() >= 14
            and ink[:, 43:57].sum() >= 11 and ink[:, 57:].sum() < 8)


def _bonuses(frame):
    """Require a labeled bonus under our +100 kill, never a generic +10."""
    found = set()
    panel = frame[190:330, 716:]
    gray = cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY).astype(np.float32)
    scores = cv2.matchTemplate(gray[:-22, 35:], _SCORES[100], cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(scores >= .79)
    for y, x in zip(ys.tolist(), xs.tolist()):
        x += 35
        if x + 27 > gray.shape[1]:
            continue
        b, g, r, _ = cv2.mean(panel[y+1:y+16, x+25:x+27])
        if b - r < 45 or g - r < 15 or b < 145:
            continue
        label = gray[y+11:y+16, x-21:x+21]
        bg = gray[y+8:y+11, x-21:x+21].mean(axis=0)
        letters = (label > 160) & (label > bg + 30)
        if letters[:, :28].sum() > 10 or letters[:, 30:].sum() < 13:
            continue
        if _penetration(gray, x, y + 24):
            found.add("penetration")
        bonus = gray[y+24:y+29, x+10:x+22]
        if len(bonus) < 5:
            continue
        if bonus.max() < 174 or bonus.max() - bonus.min() < 42:
            continue
        if cv2.matchTemplate(bonus, _BONUS, cv2.TM_CCOEFF_NORMED)[0, 0] < .62:
            continue
        text = gray[y+24:y+29, x-34:x+9]
        ink = text > gray[y+21:y+23, x-34:x+9].mean(axis=0) + 24
        if (ink[:, :13].sum() >= 13 and ink[:, 20:36].sum() >= 13
                and ink[:, 37:].sum() < 10):
            found.add("headshot")
            if _penetration(gray, x, y + 33):
                found.add("penetration")
    return found


class SiegeIntel:
    """Debounce same-round changes without retaining any video frames."""

    def __init__(self):
        self._tracks = {}
        self._events = []
        self._minimum = None

    def _observe(self, kind, value, t, cooldown, reason):
        previous, start, last, count, sent = self._tracks.get(kind, (0, 0, -10, 0, -1000))
        if value != previous or t - last > .55:
            start, count = t, 0
        count += 1
        if count == 3 and t - sent > cooldown:
            event = dict(kind=kind, t=round(start, 3), score=.94, reason=reason)
            if kind in ("clutch", "health"):
                event["value"] = value
            elif kind == "plant":
                event["defending"] = value == "defense"
            if kind == "health":
                if self._minimum is None or value < self._minimum["value"]:
                    self._minimum = event
            else:
                self._events.append(event)
            if kind in ("win", "loss"):
                self._tracks.pop("clutch", None)
            sent = t
        self._tracks[kind] = value, start, t, count, sent

    def feed(self, t, frame):
        planted = _planted(frame)
        if planted:
            self._observe("plant", planted, t, 45, "顶部计时器连续显示红底拆弹器启动图标")
        n = _clutch(frame)
        if n:
            self._observe("clutch", n, t, 150, f"顶部面板显示己方仅剩一人，对方剩 {n} 人")
        outcome = _round_result(frame)
        if outcome:
            text = "WON 回合胜利" if outcome == "win" else "LOST 回合失败"
            self._observe(outcome, 1, t, 12, f"连续多帧出现 {text}横幅")
        else:
            value = _health(frame)
            if value is not None:
                self._observe("health", value, t, 0, "按本人干员头像下方血条长度估算剩余百分比")
        bonuses = _bonuses(frame)
        if "headshot" in bonuses:
            self._observe("headshot", 1, t, 5, "个人击杀提示下方出现爆头 +20 奖励")
        if "penetration" in bonuses:
            self._observe("penetration", 1, t, 5, "个人击杀后出现穿透 +10 奖励")

    def events(self):
        events = self._events + ([self._minimum] if self._minimum else [])
        return sorted((dict(event) for event in events), key=lambda e: e["t"])
