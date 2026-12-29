"""Match anonymous target glyphs across a scrolling Apex ranked feed."""

from collections import deque

import cv2
import numpy as np

from apex_feed import ApexFeed


def _glyph(frame, row):
    x, y, right, bottom = row["box"]
    # Suppress a changing scene behind the white glyphs. Leave enough room
    # for a subpixel font shift between a knock and a right-aligned RP row.
    low = frame[y-2:bottom+2, x-3:right+2].min(axis=2).astype(np.float32)
    signal = low - cv2.blur(low, (5, 5))
    if signal.shape[1] < 17 or signal.std() < 9:
        return None
    return signal


def _similar(a, b):
    if a is None or b is None or abs(a.shape[1] - b.shape[1]) > 4:
        return 0.
    width = min(a.shape[1], b.shape[1])
    return float(cv2.matchTemplate(a[:, -width:], b[3:-3, -width+4:-4],
                                   cv2.TM_CCOEFF_NORMED).max())


def _links(downs, targets, t):
    """Both bleed-outs must have independent, repeated earlier witnesses."""
    if any(x is None for x in targets) or any(
            _similar(x, other) >= .66 for i, x in enumerate(targets) for other in targets[:i]):
        return ()
    matches = [[], []]
    for stamp, sample in downs:
        if not .25 <= t - stamp <= 40:
            continue
        first, second = (_similar(sample, name) for name in targets[:2])
        if max(first, second) < .66 or abs(first - second) < .09:
            continue
        matches[int(second > first)].append(stamp)
    # Accept repeated knocks (e.g. after a revive) but credit the victim once.
    starts = []
    for times in matches:
        witnesses = [a for a, b in zip(times, times[1:]) if 0 < b - a <= 1.25]
        if not witnesses:
            return ()
        start = witnesses[-1]
        for at in reversed(witnesses[:-1]):
            if start - at > 13:
                break
            start = at
        starts.append(start)
    return tuple(sorted(starts))


class RankedFeed:
    """Frame-local matching only. Never store names, images or fingerprints."""

    def __init__(self):
        self.reader = ApexFeed()
        self.downs = deque(maxlen=480)
        self.pending = None
        self.settlements = []
        self._tracks = []
        self._personal = []

    def feed(self, t, frame):
        while self.downs and t - self.downs[0][0] > 40:
            self.downs.popleft()
        rows = self.reader.feed(t, frame)
        stacked = []
        self._tracks = [track for track in self._tracks if t - track["last"] <= 1.25]
        for row in rows:
            glyph = _glyph(frame, row)
            if row["kind"] == "knockdown":
                if glyph is not None:
                    self.downs.append((t, glyph))
                continue
            if row.get("stack"):
                stacked.append((row, glyph))
            # Don't discard a separate, recorder-marked finish just because it
            # isn't a wipe. Require a recurring personal RP row near the marker.
            if glyph is None:
                continue
            entry = next((track for track in self._tracks if row["kind"] == track["kind"]
                          and _similar(track["glyph"], glyph) >= .66), None)
            if entry is None:
                self._tracks.append(dict(first=t, last=t, kind=row["kind"], glyph=glyph, confirmed=False))
                continue
            if not entry["confirmed"] and t > entry["last"]:
                self._personal.append(entry["first"])
                entry["confirmed"] = True
            entry["last"] = t
        if len(stacked) != 3 or (self.settlements and t - self.settlements[-1]["t"] < 9):
            return
        stacked.sort(key=lambda pair: pair[0]["box"][1])
        if [r["kind"] for r, _ in stacked] != ["bleedout", "bleedout", "elimination"]:
            return
        targets = [g for _, g in stacked]
        links = _links(self.downs, targets, t)
        if not links:
            return
        old, self.pending = self.pending, (t, targets, links)
        if not old or not 0 < t - old[0] <= .8:
            return
        if any(_similar(a, b) < .66 for a, b in zip(old[1], targets)):
            return
        self.settlements.append(dict(kind="squad_wipe", t=old[0], score=.97,
                                     verifiedWipe=True, matchedDowns=sorted(min(a, b) for a, b in zip(old[2], links)),
                                     rpKills=3, bleedouts=2, reason="击倒与失血过多的对手相符，三条个人 RP 及灭队奖励"))
        self.downs.clear()
        self.pending = None

    def events(self, legacy, bookmarks):
        downs = [e for e in self.reader.events() if e["kind"] == "knockdown"]
        if not self.settlements:
            return legacy + [e for e in downs if not any(
                m["kind"] == "knockdown" and abs(m["t"] - e["t"]) < 1.5 for m in legacy)]
        # One confirmed stack establishes the ranked HUD layout. Never count
        # the recorder overlay again as a second source of personal credit.
        result = [e for e in legacy if e["kind"] not in ("kill", "knockdown", "squad_wipe")] + downs
        for wipe in self.settlements:
            result.append(wipe)
            for _ in range(3):
                result.append(dict(kind="kill", t=wipe["t"], score=.97, personalRP=True,
                                   reason="灭队时个人 RP 结算"))
        # One sustained personal row can confirm at most one additional marker.
        available = [t for t in self._personal if all(abs(t - w["t"]) > 3 for w in self.settlements)]
        for e in sorted(bookmarks, key=lambda mark: mark["t"]):
            if e["kind"] != "kill" or any(abs(e["t"] - w["t"]) <= 3 for w in self.settlements):
                continue
            match = next((at for at in available if -2 <= at - e["t"] <= 2.5), None)
            if match is not None:
                available.remove(match)
                result.append(dict(kind="kill", t=e["t"], score=.94, personalRP=True,
                                   reason="录制标记与个人 RP 播报相符"))
        return result
