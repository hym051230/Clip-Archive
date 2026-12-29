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
_STRIPE_Y = np.arange(498, 518)[:, None]
_STRIPE_X = np.rint(34 + (_STRIPE_Y - 503) * .7).astype(int) + np.arange(-1, 2)


def _local_color(frame):
    """Sample only the sloping squad-color trim, never health or statistics."""
    stripe = frame[_STRIPE_Y, _STRIPE_X].astype(np.int16)
    inside = frame[_STRIPE_Y, _STRIPE_X + 7].astype(np.int16)
    if np.median(np.max(np.abs(stripe - inside), axis=2)) < 45:
        return None
    b, g, r = np.moveaxis(stripe, -1, 0)
    vivid = (g > 103) & (g < 218)
    for name, mask in (
        ("gold", (r-g > 26) & (r-g < 98) & (g-b > 46)),
        ("lime", (g-r > 11) & (g-r < 72) & (r-b > 35)),
        ("cyan", (np.minimum(g, b)-r > 50) & (np.abs(b-g) < 55)),
    ):
        if np.count_nonzero(mask & vivid) >= 43:
            return name
    return None


def _letter_mask(text):
    """Small Latin reference shapes rendered offline by OpenCV."""
    mask = np.zeros((40, 700), np.uint8)
    cv2.putText(mask, text, (3, 27), cv2.FONT_HERSHEY_SIMPLEX, 1, 255, 3, cv2.LINE_AA)
    x, y, w, h = cv2.boundingRect(mask)
    return cv2.resize(mask[y:y+h, x:x+w], (round(w * .30), 8), interpolation=cv2.INTER_AREA)


_BLEEDS = tuple(map(_letter_mask, ("[Bleed Out]", "[Bleedout]", "[Bleed out]", "[BLEED OUT]")))
_WIPES = tuple(map(_letter_mask, ("Squad Eliminated", "Squad Wiped", "You eliminated a squad",
                                 "You eliminated an enemy squad")))


def _matches(mask, references):
    x, y, w, h = cv2.boundingRect(mask.astype(np.uint8))
    if h < 5:
        return False
    for ref in references:
        if .80 <= w / ref.shape[1] <= 1.22:
            image = cv2.resize(mask[y:y+h, x:x+w].astype(np.uint8) * 255,
                               ref.shape[::-1], interpolation=cv2.INTER_AREA)
            # Ignore the common brackets and horizontal baseline. Otherwise
            # unrelated damage labels of similar length correlate strongly.
            image = image[:, 5:-5].astype(np.float32)
            reference = ref[:, 5:-5].astype(np.float32)
            image -= image.mean(axis=1, keepdims=True)
            reference -= reference.mean(axis=1, keepdims=True)
            if cv2.matchTemplate(image, reference, cv2.TM_CCOEFF_NORMED)[0, 0] >= .53:
                return True
    return False


def _wipe_text(line, right):
    """Match either the ten-character green sentence or a known Latin label."""
    # 你消灭了一支敌方小队 has a distinctive horizontal 一 in the fifth cell.
    ink = line[:, right-106:right]
    one = ink[:, 43:52]
    if (ink[:, :39].sum() >= 82 and ink[:, 54:].sum() >= 98 and
            6 <= one.sum() <= 18 and one.sum(axis=1).max() >= 6 and
            line[:, right-117:right-106].sum() <= 12):
        return True
    return _matches(line[:, right-170:right], _WIPES)


def _bleed_text(line, start):
    """Find the closing bracket, excluding other bracketed death causes."""
    w = line.sum(axis=0)
    # Test the full word before the shorter layout. A tall 't' can look
    # like a closing bracket and shift every subsequent identity crop.
    for end in np.flatnonzero(w[start+40:start+64] >= 5) + start + 40:
        if w[end+1] == 0 and w[end+2] <= 1 and _matches(line[:, start:end+1], _BLEEDS):
            return int(end + 1 - start)
    # The Chinese four-character label has two tall brackets and dense
    # interior strokes. The two English forms differ in word spacing.
    if (w[start] >= 6 and w[start + 44:start + 49].max() >= 5
            and w[start:start + 48].sum() >= 122 and
            w[start + 4:start + 13].sum() > 20 and w[start + 36:start + 43].sum() > 17
            and w[start+2:start+4].min() <= 1 and line[1, start:start+48].sum() >= 6
            and w[start+23:start+25].min() <= 1 and w[start+33:start+36].min() <= 2):
        return 48
    return 0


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


def _faded_down(y, red, text, gold, sky):
    """Bright scenes wash out the amber name before the red down marker."""
    band = slice(y-5, y+4)
    w = text[band].sum(axis=0)
    if w[297:310].sum() < 15:
        return None
    for start in _weapons(w, 253):
        icon = red[band, start+27:start+41]
        if (10 <= icon.sum() <= 60 and w[start+27:start+41].sum() < 10
                and w[start+45:start+57].sum() >= 20
                and gold[band, start-43:start-9].sum() >= 30
                and sky[band, start-43:start-9].sum() >= 55):
            return start + 36
    return None


def _settlement_row(white, amber, line):
    """Return cue and target start, skipping the intervening rank emblem."""
    if white[256:278].sum() < 25:
        return None
    # Search for a bracketed bleed-out label. At the standard HUD scale
    # [失血过多] is ~48 px wide, bounded by two tall bracket strokes.
    for start in np.flatnonzero(white[40:204] >= 5) + 40:
        start = int(start)
        if 45 <= amber[start - 36:start - 2].sum() < 250:
            width = _bleed_text(line, start)
            end = start + width
            if width and white[end+1:end+13].sum() < 21:
                return "bleedout", end + 17

    # Final direct elimination has a weapon followed by a gold skull.
    # A yellow badge on its own, or merely a green points suffix, is weak.
    for left in np.flatnonzero(amber[76:239] >= 6) + 76:
        left = int(left)
        if (amber[left:left + 10].sum() >= 58 and
                40 <= white[left - 33:left - 7].sum() < 155 and
                45 <= amber[left - 74:left - 40].sum() < 250):
            return "elimination", left + 29
    # Some seasons omit the skull. The weapon then leads directly to
    # the opponent's rank emblem, still followed by the target and RP.
    for start in _weapons(white, 224):
        if (43 <= amber[start-43:start-10].sum() < 240 and amber[start-20:start-8].sum() >= 7
                and amber[start:start+22].sum() < 18 and
                white[start+26:start+41].sum() < 28 and white[start+45:start+58].sum() >= 18):
            return "elimination", start + 45
    return None


def _weapons(w, limit):
    # Weapons have a short horizontal silhouette separated from both names.
    for x in np.flatnonzero(w[45:limit] >= 2) + 45:
        x = int(x)
        if (w[x] < 6 and w[x-4:x].sum() <= 3 and 39 <= w[x:x+22].sum() <= 119 and
                np.count_nonzero(w[x:x+22]) >= 13 and w[x+23:x+26].sum() <= 5):
            yield x


def _actor(names, end):
    # Require actual colored letters all the way up to the spacer. Avoid
    # picking up the beginning of a different label further to the left.
    section = names[end-32:end]
    gold, lime, cyan = section.sum(axis=0)
    if gold + lime >= 34 and gold + lime > 1.5 * cyan and section[-11:, :2].sum() >= 5:
        return "gold" if gold > lime else "lime"
    if cyan >= 44 and cyan > 1.5 * (gold + lime) and section[-11:, 2].sum() >= 7:
        return "cyan"
    return None


def _casual_row(line, w, names, red, gold, right):
    for start in np.flatnonzero(w[40:right-59] >= 5) + 40:
        start = int(start)
        actor = _actor(names, start - 2)
        if not actor or w[start-2:start].sum() > 4:
            continue
        width = _bleed_text(line, start)
        target = start + width + 2
        if width and target <= right-11 and w[target:target+12].sum() >= 11:
            return "bleedout", target, actor
    for x in _weapons(w, right-39):
        actor = _actor(names, x - 9)
        if not actor:
            continue
        icon = slice(x+28, x+41)
        if red[icon].sum() >= 13:
            if x+55 <= right and w[x+45:x+57].sum() >= 16 and w[icon].sum() < 20:
                return "knockdown", x+45, actor
            continue
        if gold[icon].sum() >= 46:
            if x+55 <= right and w[x+45:x+57].sum() >= 16:
                return "elimination", x+45, actor
            continue
        # Ordinary finishes have no icon. A missing/redacted down glyph
        # leaves a gap, so require white target letters in its exact place.
        if w[icon].sum() >= 20 and np.count_nonzero(w[icon]) >= 6:
            return "elimination", x+29, actor
    return None


def _casual(t, right, text, names, red, gold, green):
    for y in _ROWS:
        band = slice(y-5, y+4)
        lime = green[band]
        if lime[:, right-50:right].sum() >= 73 and _wipe_text(lime, right):
            yield dict(_observation("wipe_bonus", t, y, right-106, right), unranked=True)
            continue
        line = text[band]
        if line[:, right-10:right].sum() < 12 or line[:, right-22:right].sum() < 25:
            continue
        if lime[:, 280:309].sum() >= 36:
            continue
        cue = _casual_row(line, line.sum(axis=0), names[band].sum(axis=0), red[band].sum(axis=0),
                          gold[band].sum(axis=0), right)
        if cue:
            kind, left, actor = cue
            row = dict(_observation(kind, t, y, left, right), unranked=True, actorColor=actor)
            if actor == "cyan":
                row["teammate"] = True
            yield row


def _rewards(t, green, white, amber):
    personal, bonuses = {}, set()
    for y in _ROWS:
        band = slice(y - 5, y + 4)
        rp = green[band, 279:310]
        if not (45 <= rp.sum() <= 160 and rp[:, :13].sum() >= 14 and rp[:, 16:].sum() >= 15):
            continue
        w = white[band].sum(axis=0)
        a = amber[band].sum(axis=0)
        cue = _settlement_row(w, a, white[band])
        if cue is not None:
            kind, start = cue
            # Single-digit +RP values take four fewer pixels.
            right = 282 if rp[:, :5].sum() < 3 and w[278:281].sum() >= 4 else 278
            personal[y] = _observation(kind, t, y, start, right)
        elif (100 <= w[225:278].sum() <= 265 and w[206:223].sum() < 22
              and white[y-4, 225:278].sum() >= 9 and w[227:232].max() >= 6):
            bonuses.add(y)
        elif _matches(white[band, 108:278], _WIPES):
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
    def __init__(self, mode="unknown"):
        self.mode = mode
        self._tracks = []
        self._events = []
        self._pending = None
        self._last_wipe = -float("inf")

    def _down(self, t, x, y):
        # A revived target can be knocked again. A fresh top-row hit after
        # the normal display interval and a gap starts a new observation.
        track = next((item for item in reversed(self._tracks) if abs(item["x"] - x) <= 2
                      and not (y == _ROWS[0] and t - item["first"] > 8.5
                               and t - item["last"] >= 1.25)), None)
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
        # The translucent feed picks up gold scenery. Require local glyph
        # contrast, allowing the white text itself to take on a warm tint.
        lum = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        contrast = cv2.morphologyEx(lum, cv2.MORPH_TOPHAT, _TEXT_KERNEL)
        letters = (lum > 120) & (contrast > 25) & (spread < 80)
        if self.mode != "ranked":
            personal = ((r > 60) & (g > 76) & (g-b > 25) & (r-b > 9)
                        & (g-r < 57) & (r-g < 102) & (contrast > 11))
            team = (np.minimum(g, b)-r > 31) & (g-b < 39) & (g > 75) & (contrast > 10)
            names = np.dstack((personal & (r-g > 16), personal & (r-g <= 16), team))
            local = _local_color(frame)
            for row in _casual(t, 322, letters, names, red,
                               amber & (contrast > 15), green & (contrast > 14)):
                if local:
                    row["localColor"] = local
                if row["kind"] == "knockdown" and not row.get("teammate"):
                    x, y = row["box"][:2]
                    self._down(t, x - _LEFT - 9, y - _TOP + 5)
                observations.append(row)
            if self.mode == "unranked":
                return observations
        seen = {row["box"][1] for row in observations}
        for x, y in _downs(red, white, amber):
            if _TOP + y - 5 in seen:
                continue
            self._down(t, x, y)
            observations.append(_observation("knockdown", t, y, x + 9, 310))
            seen.add(_TOP + y - 5)
        if red.sum() >= 10:
            warm = (r-g > 7) & (r-b > 6) & (g > 90)
            glow = warm & (cv2.morphologyEx(r, cv2.MORPH_TOPHAT, _TEXT_KERNEL) > 22)
            sky = (b > 130) & (b-r > 18)
            for y in _ROWS:
                if _TOP + y - 5 in seen or red[y-5:y+4].sum() < 10:
                    continue
                x = _faded_down(y, red, letters, glow, sky)
                if x is not None:
                    self._down(t, x, y)
                    observations.append(_observation("knockdown", t, y, x + 9, 310))
        if np.count_nonzero(green[:, 279:310]) < 45:
            return observations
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
