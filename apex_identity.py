"""Match anonymous targets across scrolling ranked and unranked Apex feeds."""

from collections import Counter, deque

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

    def __init__(self, mode="ranked"):
        self.reader = ApexFeed(mode=mode)
        self.downs = deque(maxlen=480)
        self.pending = None
        self.settlements = []
        self._tracks = []
        self._personal = []

    def feed(self, t, frame, rows=None):
        while self.downs and t - self.downs[0][0] > 40:
            self.downs.popleft()
        if rows is None:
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
                                     verifiedWipe=True, feedMode="ranked",
                                     matchedDowns=sorted(min(a, b) for a, b in zip(old[2], links)),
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


class UnrankedFeed:
    """Keep only anonymous, short-lived tracks until knocks and finishes match."""

    def __init__(self):
        self.tracks = []
        self.rows = []
        self.colors = Counter()

    def feed(self, t, frame, rows):
        # The feed scrolls, and a knock can linger underneath its own finish.
        # Match the target rather than the row position or text width.
        self.tracks = [x for x in self.tracks if t - x["first"] <= (40 if x["kind"] == "knockdown" else 10)]
        local = next((r["localColor"] for r in rows if r.get("localColor")), None)
        if local:
            self.colors[local] += 1
        for row in rows:
            kind = row["kind"]
            teammate = bool(row.get("teammate"))
            actor = row.get("actorColor")
            bonus = kind == "wipe_bonus"
            glyph = None if bonus else _glyph(frame, row)
            if glyph is None and not bonus:
                continue
            entry = next((x for x in reversed(self.tracks)
                          if x["kind"] == kind and x["actor"] == actor and x["teammate"] == teammate
                          and (bonus or _similar(x["glyph"], glyph) >= .66)), None)
            if entry is None:
                self.tracks.append(dict(kind=kind, glyph=glyph, first=t, last=t,
                                        actor=actor, teammate=teammate, confirmed=False))
                continue
            if entry["confirmed"] or t <= entry["last"]:
                continue
            if t - entry["last"] > .8:
                entry.update(first=t, glyph=glyph)
            entry["last"] = t
            if entry["first"] == t:
                continue
            entry["confirmed"] = True
            start = entry["first"]
            item = dict(kind=kind, t=start, actor=actor, teammate=teammate)
            if not bonus and kind != "knockdown":
                prior = [(max(_similar(x["glyph"], ref) for ref in (entry["glyph"], glyph)), x)
                         for x in self.tracks if x["kind"] == "knockdown" and x["confirmed"]
                         and x["actor"] == actor and x["teammate"] == teammate
                         and .25 <= start - x["first"] <= 40 and not x.get("used")]
                prior.sort(key=lambda pair: pair[0], reverse=True)
                if prior and prior[0][0] >= .66 and (len(prior) == 1 or prior[0][0] - prior[1][0] >= .09):
                    item["down"] = prior[0][1]["first"]
                    prior[0][1]["used"] = True
                # A damaged glyph may change from a bleed-out to a direct
                # elimination for one row. It is still just one opponent.
                if any(x is not entry and x["confirmed"] and x["kind"] in ("bleedout", "elimination")
                       and x["actor"] == actor and x["teammate"] == teammate and _similar(x["glyph"], glyph) >= .66
                       for x in self.tracks):
                    continue
            self.rows.append(item)

    def _player_color(self, bookmarks, center):
        # The local HUD may change while spectating. Favor matching the
        # recorder's own downs and confirmed eliminations over a lone frame.
        votes = Counter()
        knocks = [e["t"] for e in bookmarks if e["kind"] == "knockdown"]
        finishes = [e["t"] for e in center if e["kind"] == "eliminated"]
        for r in self.rows:
            if not r["actor"]:
                continue
            if r["kind"] == "knockdown" and any(-.4 <= t-r["t"] <= 1.4 for t in knocks):
                votes[r["actor"]] += 2
            if r["kind"] == "elimination" and any(-.5 <= t-r["t"] <= 1.2 for t in finishes):
                votes[r["actor"]] += 2
        total = sum(self.colors.values())
        for color, n in self.colors.items():
            if n >= 3 and n >= total*.6:
                votes[color] += 3
        choices = votes.most_common(2)
        if choices and (len(choices) == 1 or choices[0][1] > choices[1][1]):
            return choices[0][0]
        return None

    def events(self, legacy, bookmarks, center):
        """Corroborate players independently of any squad-level reward."""
        color = self._player_color(bookmarks, center)
        rows = [dict(r, teammate=r["actor"] != color) if color and r["actor"] else r
                for r in sorted(self.rows, key=lambda row: row["t"])]
        knocks = [dict(kind="knockdown", t=row["t"], score=.88, reason="右上角本人击倒提示连续出现")
                  for row in rows if row["kind"] == "knockdown" and not row["teammate"]]
        notices = [r["t"] for r in rows if r["kind"] == "wipe_bonus"]
        allies = [r["t"] for r in rows if r["teammate"] and r["kind"] == "elimination"]
        wipes = [e["t"] for e in center if e["kind"] == "wipe"]
        assists = [e["t"] for e in center if e["kind"] == "assist"]
        personal = [e["t"] for e in center if e["kind"] == "eliminated"]
        recorded = [e["t"] for e in bookmarks if e["kind"] == "kill"]
        accepted = []
        for row in rows:
            t = row["t"]
            if t <= 0 or row["teammate"] or row["kind"] not in ("bleedout", "elimination"):
                continue
            matched = "down" in row
            if row["kind"] == "bleedout" and not matched:
                continue
            # Direct final blows have no preceding down. Require independent
            # personal evidence, never just three names next to one another.
            stamp = next((at for at in personal if -.75 <= at-t <= 3.5), None)
            mark = min((at for at in recorded if abs(at-t) <= 1.8),
                       key=lambda at: abs(at-t), default=None)
            # A flash or incoming damage can obscure the first few seconds
            # of the feed. Only bridge the delay inside this target's knock
            # interval and only for an isolated bookmark.
            delayed = []
            if matched and mark is None:
                delayed = [at for at in recorded if row["down"] < at and 2 < t-at <= 3.5
                           and not any(abs(other["t"]-at) <= 2 for other in accepted)]
            bonus = any(abs(at-t) <= 1.25 for at in notices)
            if not matched and stamp is None and not bonus and (
                    mark is None or any(-.75 <= at-t <= 3.5 for at in assists)):
                continue
            if stamp is not None and not matched:
                personal.remove(stamp)
            if mark is not None and not matched:
                recorded.remove(mark)
            accepted.append(dict(kind="kill", t=t, score=.96, personalFeed=True,
                                 feedMode="unranked", matchedDowns=[row["down"]] if matched else [],
                                 reason=("击倒与失血过多的对手相符" if row["kind"] == "bleedout"
                                         else "本人淘汰播报已核实")))
            if len(delayed) == 1:
                accepted[-1]["replacesAt"] = delayed[0]
                recorded.remove(delayed[0])
        # A team bonus never grants an extra kill. Attach it to a nearby
        # personal result (including the player's bleed-out on a teammate finish).
        groups = []
        for event in accepted:
            if not groups or event["t"] - groups[-1][0]["t"] > 1.5:
                groups.append([])
            groups[-1].append(event)
        settlements = []
        for group in groups:
            last = group[-1]["t"]
            green = next((at for at in notices if abs(at-last) <= 1.5), None)
            alert = next((at for at in wipes if -.75 <= at-last <= 4.), None)
            if green is None and alert is None:
                continue
            if alert is not None:
                wipes.remove(alert)
            if green is not None:
                notices.remove(green)
            ally = (any(abs(t-last) <= 1.5 for t in allies) and
                    not any(not r["teammate"] and r["kind"] == "elimination"
                            and abs(r["t"]-last) <= 1.5 for r in rows))
            settlements.append(dict(kind="squad_wipe", t=last, score=.96, verifiedWipe=True,
                                    feedMode="unranked", personalKills=len(group),
                                    matchedDowns=[d for e in group for d in e["matchedDowns"]],
                                    teamFinish=ally,
                                    settledAt=max(last, alert or 0., green or 0.),
                                    reason="非排位灭队提示与本人淘汰播报相符"))
        # Keep unrelated encounters on the recorder fallback, matching the
        # same half-open credit timeline as the library and manual exporter.
        conflicts = [dict(kind="assist", t=t, score=.94, feedAssist=True, reason="助攻提示不计个人击杀")
                     for t in assists if any(-.75 <= t - at <= 3.5 for at in recorded)]
        def replaces(e):
            if e["kind"] == "kill":
                return (any(abs(e["t"]-r["t"]) <= 2 or
                            ("replacesAt" in r and abs(e["t"]-r["replacesAt"]) < .8) for r in accepted)
                        or any(-.75 <= r["t"] - e["t"] <= 3.5 for r in conflicts))
            if e["kind"] == "knockdown":
                return any(abs(e["t"]-r["t"]) <= 1.5 for r in knocks)
            return e["kind"] == "squad_wipe" and bool(accepted)
        return [e for e in legacy if not replaces(e)] + knocks + accepted + settlements + conflicts


class CombatFeed:
    """One HUD pass. Language is inferred from the pixels, never UI settings."""

    def __init__(self, mode):
        from apex_confirm import Confirmations
        self.mode = mode
        self.ranked = RankedFeed(mode)
        self.public = UnrankedFeed()
        self.center = Confirmations()

    def feed(self, t, frame):
        rows = self.ranked.reader.feed(t, frame)
        if self.mode != "unranked":
            self.ranked.feed(t, frame, [r for r in rows if not r.get("unranked")])
        if self.mode != "ranked":
            self.public.feed(t, frame, [r for r in rows if r.get("unranked")])
            self.center.feed(t, frame)

    def events(self, legacy, bookmarks):
        if self.mode == "ranked" or self.ranked.settlements:
            return self.ranked.events(legacy, bookmarks)
        return self.public.events(legacy, bookmarks, self.center.events())
