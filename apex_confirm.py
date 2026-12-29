"""Secondary Apex center-screen evidence. Never infer a personal kill from a wipe.

The text layer queues messages, so even a confirmed timestamp can lag the
action. The caller must correlate it with separate evidence of ownership.
"""

from functools import lru_cache

import cv2
import numpy as np


# Hand-written strokes on a 12 by 12 grid. Each pair of hex digits is one
# (x, y) point. Spaces separate pen strokes. No footage or fonts are loaded.
_STROKES = {
    "已": "22a2a6 26a6 24293a9aa9",
    "消": "1223 1526 1a38 4344 7174 a284 4b45a5aa9b 47a7 49a9",
    "灭": "12b2 626758491b 67799aab 3446 a486",
    "敌": "1251 1454 4347 17575a1a17 817354 73b3 a38677695b 75889aab",
    "方": "5162 13b3 434637291a 4696998b7a",
    "小": "616a5b4a 443719 8497aa",
    "队": "1b1142233447465838 7277684a3b 7699ab",
    "全": "15436193b5 3595 3797 2aaa 656a",
    "助": "121a 12424a 1444 1747 1a59 7376694b 55a5aaaa9b",
    "攻": "1252 3339 1a59 817354 73b3 a38677695b 75889aab",
}


def _chinese(text):
    mask = np.zeros((36, len(text) * 36), np.uint8)
    for index, char in enumerate(text):
        for stroke in _STROKES[char].split():
            points = [(index * 36 + int(x, 16) * 3, int(y, 16) * 3)
                      for x, y in zip(stroke[::2], stroke[1::2])]
            cv2.polylines(mask, [np.array(points, np.int32)], False, 255, 4, cv2.LINE_AA)
    row = cv2.resize(mask, (12 * len(text), 9), interpolation=cv2.INTER_AREA)
    return np.pad(row, ((1, 1), (0, 0)))


def _latin(text, scale):
    font = cv2.FONT_HERSHEY_DUPLEX
    (width, height), _ = cv2.getTextSize(text, font, 1, 2)
    mask = np.zeros((height + 4, width + 2), np.uint8)
    cv2.putText(mask, text, (0, height), font, 1, 255, 2, cv2.LINE_AA)
    row = cv2.resize(mask, (round(width * scale), 9), interpolation=cv2.INTER_AREA)
    return np.pad(row, ((1, 1), (0, 0)))


def _compact(text, scale):
    # At this resolution the hinted strokes of a narrow typeface can
    # differ considerably from a large caption resized by the recorder.
    font = cv2.FONT_HERSHEY_SIMPLEX
    (width, height), _ = cv2.getTextSize(text, font, scale, 1)
    mask = np.zeros((11, width), np.uint8)
    cv2.putText(mask, text, (0, min(9, height + 1)), font, scale, 255, 1, cv2.LINE_AA)
    return mask


@lru_cache(maxsize=1)
def _templates():
    skull = np.zeros((11, 11), np.uint8)
    cv2.circle(skull, (5, 4), 4, 230, -1, cv2.LINE_AA)
    for x in (3, 7):
        cv2.circle(skull, (x, 5), 1, 130, -1, cv2.LINE_AA)
    cv2.rectangle(skull, (4, 7), (6, 8), 200, -1)
    captions = []
    for kind, cn, english in (("assist", "助攻", ("ASSIST",)),
                              ("wipe", "敌方小队全灭", ("ENEMY SQUAD ELIMINATED", "SQUAD WIPE")),
                              ("eliminated", "已消灭", ("ELIMINATED",))):
        captions.append((kind, _chinese(cn), True))
        for text in english:
            for scale in (.34, .40, .46):
                captions.append((kind, _latin(text, scale), False))
            for scale in (.34, .37, .40, .43, .46):
                captions.append((kind, _compact(text, scale), False))
    return skull, captions


def _playing(frame):
    # Check both white edges of the minimap. Drop ambiguous spectator,
    # scoreboard and menu views even when a notification is still visible.
    def edges(start, stop):
        # The compass/overlay can interrupt the middle of the border.
        corners = np.hstack((frame[start:stop, 28:60], frame[start:stop, 110:142]))
        return corners.min(axis=2).mean(axis=1)

    top, bottom = edges(17, 23), edges(104, 111)
    return (top[:3].max() > max(114, top[4:].mean() + 36) and
            bottom[4:].max() > max(112, bottom[:2].mean() + 32))


def _match(field, template):
    scores = cv2.matchTemplate(field, template, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x, y) = cv2.minMaxLoc(scores)
    return peak, x, y


def _red_name(patch):
    blue, green, red = cv2.split(patch.astype(np.float32))
    excess = red - np.maximum(blue, green)
    # Compare against the background on both sides of the text baseline.
    return ((excess[3:10] > 42).sum() >= 16 and
            excess[3:10].mean() - excess[[0, 1, -2, -1]].mean() > 18)


def _caption(frame):
    if not _playing(frame):
        return None
    row = frame[353:366, 312:580].min(axis=2)
    contrast = row[3:10].mean(axis=0) - row[[0, 1, 11, 12]].mean(axis=0)
    if row.max() < 135 or (contrast > 20).sum() < 10:
        return None
    skull, captions = _templates()
    for kind, template, chinese in captions:
        peak, x, y = _match(row, template)
        if peak < (.66 if chinese else .76):
            continue
        width = template.shape[1]
        label = row[y:y+11, x:x+width]
        if label[2:9].mean() < label[[0, 10]].mean() + 20:
            continue
        left = x + 312
        right = left + width
        if kind == "wipe":
            # A separate roster appears directly below the wipe reward.
            # It can mix teammate assists with personal skulls. Never count it.
            if abs((left + right) / 2 - 450) <= 14:
                roster = frame[364:376, 318:642].min(axis=2)
                if _match(roster, skull)[0] >= .77:
                    return kind, left
        elif kind == "assist" and left < 453:
            if chinese:
                comma = row[y:y+11, x+25:x+30]
                if comma[7:10].max() < comma[2:6].mean() + 50:
                    continue
            return kind, left
        elif kind == "eliminated" and right < 494:
            # A knockdown can have the same red target name and its own XP
            # reward. The personal elimination has a leading skull as well.
            icon = frame[353:366, left-18:left-1].min(axis=2)
            if _match(icon, skull)[0] >= .77 and _red_name(frame[353:366, right:right+27]):
                return kind, left
    return None


class Confirmations:
    """Emit one evidence event per stable caption in normalized 960×540 BGR."""

    def __init__(self):
        self._last = None
        self._seen = {}
        self._events = []

    def feed(self, t, frame):
        caption = _caption(frame)
        if caption is None or (self._last and t <= self._last[0]):
            return
        kind, left = caption
        previous = self._last
        self._last = (t, kind, left)
        if (previous and t - previous[0] <= .6 and previous[1] == kind
                and abs(previous[2] - left) <= 3):
            if t - self._seen.get(kind, -10) > 1.25:
                self._events.append({"kind": kind, "t": round(float(previous[0]), 3)})
            self._seen[kind] = t

    def events(self):
        return list(self._events)
