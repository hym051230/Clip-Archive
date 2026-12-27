"""Scene cues for Apex highlight cuts, from successive 960×540 BGR frames."""

import cv2
import numpy as np


def _key(frame, x, y, w, h):
    """A white keycap on a dark strip, with darker lettering inside."""
    patch = frame[y - 3:y + h + 3, x:x + w].min(axis=2)
    if patch[3].mean() < 165 or patch[-4].mean() < 165:
        return False
    if patch[:2].mean() > 105 or patch[-2:].mean() > 105:
        return False
    inside = patch[5:-5]
    return np.count_nonzero(inside < 165) >= 7 and inside.mean() > 110


def _menu(frame):
    # Death box: the left list has a vertical white thumb and an Esc prompt
    # at the foot of the panel. Tooltips can cover most of the item rows.
    if _key(frame, 273, 429, 22, 10):
        thumb = frame[124:425, 42:45].min(axis=(1, 2))
        if np.count_nonzero(thumb > 180) >= 30:
            return "战利品列表", 0.97
        panel = frame[150:420:5, 50:300:5]
        if panel.mean() < 80:
            return "战利品面板", 0.88
    # Inventory, squad and ranking tabs share the bottom return prompt.
    if _key(frame, 28, 523, 22, 10) and frame[514:538:2, 105:805:5].mean() < 70:
        return "物品栏或队伍面板", 0.94
    if (_key(frame, 32, 518, 15, 12) and _key(frame, 248, 518, 14, 12)
            and frame[512:538:2, 110:230].mean() < 60):
        return "地图面板", 0.94
    return None


def _health_width(frame):
    # Check only the player's health line, below the segmented shield and
    # separate from the yellow knockdown bar. Require both dark borders.
    bar = frame[513:517, 90:206]
    white = bar.min(axis=2).mean(axis=0) > 172
    length = int(np.argmin(white)) if not white.all() else len(white)
    if length < 4 or white[length:].sum() > 2:
        return None
    inner = bar[:, :length].min(axis=2).mean()
    edge = frame[[512, 518], 90:90 + length].min(axis=2).mean()
    tail = bar[:, length + 2:].min(axis=2)
    if inner - edge > 65 and (not tail.size or (tail.mean() < 105 and tail.std() < 35)):
        return length


_CRITERIA = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 10, 0.1)


def _magazine(frame):
    """Read empty vs replenished, not the caliber, ammo pool or gun name."""
    box = frame[497:508, 865:889].min(axis=2).astype(np.float32)
    if box.max() < 185 or box.std() < 24:
        return None
    glyph = box[:, -11:]
    ink = glyph > max(155, (glyph.min() + glyph.max()) * .5)
    if not .15 <= ink.mean() <= .88:
        return None
    # The empty magazine shows one illuminated slashed zero. Ignore the
    # faint leading zero. A reload has to light up a second digit.
    if (box[:, :11] > 168).sum() >= 17:
        empty = False
    elif (min(ink[0, 2:9].mean(), ink[9, 2:9].mean(), ink[1:9, 1].mean(),
              ink[1:9, 9].mean()) >= .7 and ink[4:7, 4:7].mean() > .4
          and ink[1:4, 6:8].mean() < .35 and ink[7:9, 3:5].mean() < .35):
        empty = True
    else:
        return None
    gun = cv2.cvtColor(frame[492:511, 768:856], cv2.COLOR_BGR2GRAY)
    if gun.std() >= 23:
        return empty, gun


def _motion(previous, current):
    """Check outward optical flow on both sides of a small central view.

    Uniform camera turns and strafes are not forward motion. Exclude the
    minimap, lower HUD and weapon corners from the tracking area.
    """
    points = cv2.goodFeaturesToTrack(previous, 72, 0.02, 6, blockSize=4)
    if points is None or len(points) < 14:
        return False
    moved, valid, error = cv2.calcOpticalFlowPyrLK(
        previous, current, points, None, winSize=(11, 11), maxLevel=2, criteria=_CRITERIA,
    )
    keep = (valid[:, 0] > 0) & (error[:, 0] < 22)
    if keep.sum() < 14:
        return False
    origins = points[keep, 0]
    flow = moved[keep, 0] - origins
    left, right = origins[:, 0] < 67, origins[:, 0] > 101
    if min(left.sum(), right.sum()) < 4:
        return False
    dx = np.median(flow[right, 0]) - np.median(flow[left, 0])
    if not 3.5 < abs(dx) < 38:
        return False
    # Compare displacement with the radial direction after removing translation.
    centered = origins - np.median(origins, axis=0)
    relative = flow - np.median(flow, axis=0)
    direction = 1 if dx > 0 else -1
    radial = direction * np.sum(relative * centered, axis=1)
    radius = np.linalg.norm(centered, axis=1)
    consistent = radial > radius * np.maximum(1.0, np.linalg.norm(relative, axis=1) * 0.55)
    return direction if consistent.mean() > 0.47 and np.count_nonzero(consistent) >= 10 else 0


class FightDetector:
    """Emit onsets only. Movement is context for combat, never proof of a hit."""

    def __init__(self, game):
        self.game = game
        self._events = []
        self._view = None
        self._time = -10.0
        self._pending = {}
        self._last = {}
        self._empty = None
        self._advanced = -10.
        self._panel = None
        self._bar = self._confirmed = None
        self._heals = []

    def _health(self, t, width):
        if width is None:
            self._bar = None
            return
        if width <= 38:
            self._observe("low_health", t, "生命条低于约三分之一", 0.88)
        if self._bar and t - self._bar[0] <= .55 and abs(width - self._bar[1]) <= 2:
            if self._confirmed:
                last, old = self._confirmed
                if (width - old >= 16 and .35 <= t - last <= 9
                        and (not self._heals or t - self._heals[-1]["t"] > 3)):
                    self._heals.append(dict(kind="heal", t=round(self._bar[0], 3),
                                            score=.83, reason="本人生命条稳定回升"))
            self._confirmed = t, width
        self._bar = t, width

    def _observe(self, kind, t, reason, score, onset=None):
        # Require two observations. Suppress repeats while a panel stays open
        # or the player continues moving in the same sequence.
        start = t if onset is None else onset
        last = self._last.get(kind, -10.0)
        self._last[kind] = t
        if t - last > (1.5 if kind == "push" else 0.7):
            self._pending[kind] = start
        elif kind in self._pending:
            if t - last > 0.55:
                self._pending[kind] = start
                return
            event = {"kind": kind, "t": round(self._pending.pop(kind), 3),
                     "score": score, "reason": reason}
            if kind == "menu":
                event["panel"] = {"地图面板": "map", "物品栏或队伍面板": "inventory",
                                  "战利品列表": "loot"}.get(reason, "unknown")
            if kind == "push":
                self._advanced = t
            if kind == "reload":
                self._empty = None
            self._events.append(event)

    def feed(self, t, frame):
        if self.game != "apex":
            return
        menu = _menu(frame)
        if menu:
            if menu[0] != self._panel:
                self._last.pop("menu", None)
                self._panel = menu[0]
            self._observe("menu", t, *menu)
            self._view = None
            self._empty = None
            self._bar = self._confirmed = None
            self._advanced = -10.
            for kind in ("push", "low_health", "reposition", "reload"):
                self._last.pop(kind, None)
                self._pending.pop(kind, None)
            return
        self._health(t, _health_width(frame))
        mag = _magazine(frame)
        if mag:
            empty, gun = mag
            if empty:
                if self._empty is None or t - self._empty[1] > .55:
                    self._empty = (t, t, gun)
                else:
                    self._empty = self._empty[0], t, gun
            elif self._empty:
                onset, last, shape = self._empty
                if (last > onset and .4 <= t - onset <= 4.5
                        and cv2.matchTemplate(shape, gun, cv2.TM_CCOEFF_NORMED)[0, 0] >= .82):
                    self._observe("reload", t, "同一武器弹匣耗空后重新装填", .85, onset)
                else:
                    self._empty = None
        # A 168×84 motion view is enough for relative movement at 4 fps.
        view = cv2.resize(frame[60:480, 60:900], (168, 84), interpolation=cv2.INTER_AREA)
        view = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        if self._view is not None and 0 < t - self._time <= 0.55:
            direction = _motion(self._view, view)
            if direction == 1:
                self._observe("push", t, "连续向前移动", 0.76, self._time)
            elif direction == -1 and t - self._advanced < 7:
                self._observe("reposition", t, "前压后连续回撤", .76, self._time)
        self._view, self._time = view, t

    def events(self):
        return sorted(self._events, key=lambda event: event["t"])

    def recoveries(self):
        return self._heals.copy()
