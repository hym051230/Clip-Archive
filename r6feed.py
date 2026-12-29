"""Confirm Siege's personal awards against the anonymous scrolling log.

Only small high-pass signals live in memory while the recording is read.
Neither player names, their visual signatures nor row IDs enter the result.
"""

from dataclasses import dataclass

import cv2
import numpy as np


def _similar(a, b):
    # Subpixel kerning and opacity change when a row slides up the stack.
    return float(cv2.matchTemplate(a, b[1:-1, 2:-2], cv2.TM_CCOEFF_NORMED).max())


def _shape(gray):
    return gray - cv2.blur(gray, (5, 5))


def _candidates(frame, icon):
    # The caller normalizes both native and stretched 4:3 HUDs. The newest
    # entry is at the bottom. Scan older rows too for same-tick multikills.
    for y in (129, 142, 155, 168):
        strip = frame[y-2:y+12, 538:790]
        _, peak, _, (left, dy) = cv2.minMaxLoc(
            cv2.matchTemplate(strip, icon, cv2.TM_CCOEFF_NORMED))
        if peak < .60:
            continue
        left += 538
        top = y + dy - 2
        line = frame[top:top+10].astype(np.float32)
        tint = (line[:, :, 0] - line[:, :, 2]).mean(axis=0)
        # Our icon must precede a blue name. Never match on the victim side.
        if tint[left+17:left+34].mean() < 11:
            continue
        gray = line.min(axis=2)
        ink = (gray > 120) & (gray > gray.min(axis=0) + 28)
        for right in (812, 876, 935):
            if left + 74 > right or tint[right-20:right].mean() > -23:
                continue
            if (ink[:, left+19:left+39].sum() < 21 or ink[:, right-19:right].sum() < 21
                    or ink[:, right-6:right].sum() < 4):
                continue
            # Match a stable prefix of the attacker and a separate suffix
            # of the target. The variable-width weapon sits between them.
            actor = _shape(gray[:, left+18:left+64])
            # Include the distinguishing part before common clan suffixes.
            target = _shape(gray[:, right-46:right+1])
            if min(actor.std(), target.std()) < 12:
                continue
            # The weapon/utility glyph is context, never a weapon model.
            middle = ink[:, left+44:right-22]
            compact = (middle[2:8].sum(axis=0) >= 2) & (middle[[0, 9]].sum(axis=0) == 0)
            weapon = bool(len(compact) >= 14 and
                          np.convolve(compact, np.ones(14, np.uint8), "valid").max() >= 12)
            yield peak, actor, target, weapon
            break


@dataclass
class _Entry:
    actor: int
    target: int
    first: float
    last: float
    peak: float = 0
    hits: int = 0
    weapon: int = 0


class SiegeFeed:
    def __init__(self):
        self._actors = []
        self._targets = []
        self._entries = []

    @staticmethod
    def _match(signals, glyph):
        for i, previous in enumerate(signals):
            if _similar(previous, glyph) >= .64:
                return i
        # Keep the registry bounded independently of video length.
        if len(signals) < 32:
            signals.append(glyph)
            return len(signals) - 1
        return None

    def feed(self, t, frame, icon):
        for peak, name, victim, weapon in _candidates(frame, icon):
            person = self._match(self._actors, name)
            target = self._match(self._targets, victim)
            if person is None or target is None:
                continue
            entry = next((e for e in reversed(self._entries)
                          if e.actor == person and e.target == target and t - e.last <= 5), None)
            if entry is None:
                entry = _Entry(person, target, t, t)
                self._entries.append(entry)
            elif entry.last == t:
                continue
            entry.hits += 1
            entry.last = t
            entry.peak = max(entry.peak, peak)
            entry.weapon += int(weapon)

    def confirm(self, events, first, markers):
        """One log row can corroborate at most one personal award."""
        stable = [e for e in self._entries if e.first > first and e.hits >= 3
                  and e.peak >= .71 and e.last - e.first >= .4]
        matched = []
        for event in events:
            if event["kind"] != "kill" or event["score"] < .92:
                continue
            row = next((e for e in stable if abs(e.first - event["t"]) <= 1.4), None)
            if row is None:
                continue
            stable.remove(row)
            matched.append(row)
            event.update(verifiedFeed=True, feedTarget=True, score=.99,
                         reason="个人 +100 与己方干员、击杀播报双方 ID 相符")
            if row.weapon >= 2:
                event["feedWeapon"] = True
        for row in stable:
            # An isolated red marker or an assist is not a kill. Only
            # consider a finish if we already anchored this exact ID to an
            # independent personal kill, with a different target.
            if not any(m.actor == row.actor and m.target != row.target and
                       2 < row.first - m.first <= 210 for m in matched):
                continue
            if any(abs(m.first - row.first) < 1.5 for m in matched):
                continue
            nearby = [e for e in events if abs(e["t"] - row.first) < 1.35]
            kinds = {e["kind"] for e in nearby if e["score"] >= .92}
            if "kill" in kinds or row.weapon < 2:
                continue
            marker = next((t for t in markers if -.75 <= t - row.first <= .25), None)
            partial = next((e for e in nearby if e["kind"] == "kill"), None)
            if partial is not None and "assist" not in kinds and row.peak >= .78:
                reason = "个人 +100 短暂显示，当前干员、已核实的本人 ID 和新目标相符"
            elif {"assist", "victory"} <= kinds:
                reason = "回合结束时当前干员和已核实的本人 ID 完成补枪，目标不同"
            elif marker is not None and "assist" not in kinds and row.peak >= .80:
                reason = "红色命中标记与己方干员、已核实的本人 ID 和新目标相符"
            else:
                continue
            if partial is None:
                partial = {}
                events.append(partial)
            partial.update(kind="kill", score=.94, t=round(marker if marker is not None else row.first, 3),
                           verifiedFeed=True, feedTarget=True, feedWeapon=True, reason=reason)
