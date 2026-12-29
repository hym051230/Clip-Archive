"""Synthetic patterns only. No recorded frames, names or bitmaps from players."""
import json
import unittest

import numpy as np

from apex_identity import RankedFeed
from autoclip import selected_kills, suggestions
from credits import kill_times, needs_feed
from highlights import enrich


def mark(kind, t, **kwargs):
    return dict(kind=kind, t=t, score=.96, **kwargs)


def feed(detector, t, *items):
    frame = np.full((540, 960, 3), 45, np.uint8)
    rows = []
    for index, (kind, seed) in enumerate(items):
        top = 78 + index * 12
        left = 850 if kind == "knockdown" else 818
        pattern = np.random.default_rng(seed).integers(0, 2, (8, 34, 1), np.uint8)
        x = left + 1 + int(t * 4) % 2
        frame[top+1:top+9, x:x+34] += 180 * pattern
        rows.append(dict(kind=kind, t=t, box=(left, top, left+38, top+10), stack=len(items) == 3))
    detector.reader.feed = lambda *_: rows
    detector.feed(t, frame)


def sequence(targets=(1, 2, 3), repeats=2):
    d = RankedFeed()
    for t, seed in [(9., 1), (17., 1), (19., 2)]:
        for dt in (0, .25):
            feed(d, t+dt, ("knockdown", seed))
    for i in range(repeats):
        feed(d, 23+i/4, *zip(("bleedout", "bleedout", "elimination"), targets))
    return d


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.source = dict(game="apex", duration=75, source="Outplayed", events=[
            mark("kill", 23.4), mark("kill", 23.6), mark("kill", 54)], kills=3, matchType="ranked")

    def test_same_width_different_ids_reknock_order_and_repeated_stack(self):
        for targets in ((1, 2, 3), (2, 1, 3)):
            d = sequence(targets, repeats=8)
            wipe, = d.settlements
            self.assertEqual(wipe["matchedDowns"], [9, 19])
            self.assertEqual(wipe["rpKills"], 3)
            events = d.events([mark("kill", 54), mark("damage", 54)], self.source["events"])
            self.assertNotIn("box", json.dumps(events))
            self.assertEqual(kill_times(self.source, dict(events=events)), [23]*3)

    def test_ambiguous_wrong_and_transient_do_not_verify(self):
        for ids in ((1, 2, 2), (1, 1, 3), (1, 4, 3), (4, 5, 6)):
            self.assertFalse(sequence(ids).settlements)
        self.assertFalse(sequence(repeats=1).settlements)
        self.assertEqual(sequence((1, 4, 3)).events([], []), [])

    def test_mixed_solo_kept_only_with_personal_rp(self):
        d = sequence()
        self.source["events"].append(mark("kill", 54.5))
        for t in (54.25, 54.5, 55., 55.25):
            feed(d, t, ("elimination", 7))
        data = dict(events=d.events([], self.source["events"]), feedVersion=1)
        self.assertEqual(kill_times(self.source, data), [23]*3+[54])
        self.assertEqual(selected_kills(self.source, data, 0, 75), 4)
        self.assertEqual(selected_kills(self.source, data, 24, 75), 1)
        self.assertTrue(needs_feed(self.source))
        enrich(self.source, data)
        self.assertFalse(needs_feed(self.source))
        self.assertEqual((self.source["clipKills"], self.source["kills"]), (4, 4))

    def test_verified_windows_use_damage_then_protect_play_to_last_settlement(self):
        events = sequence().events([mark("damage", 4.5), mark("damage", 7)], [])
        data = dict(complete=True, editVersion=7, events=events)
        cut, = suggestions(self.source, data, automatic=True)["cuts"]
        self.assertEqual((cut["verifiedWipes"], cut["kills"]), (1, 3))
        self.assertEqual(cut["ranges"], [dict(start=0, end=26)])
        self.assertEqual(cut["protectedRanges"], [dict(start=3.5, end=24)])
        events.append(mark("menu", 52, panel="inventory"))
        self.assertTrue(suggestions(self.source, data, automatic=True)["cuts"][0]["wipePlan"])
        events.append(mark("menu", 13, panel="map"))
        self.assertTrue(suggestions(self.source, data, automatic=True)["cuts"][0]["preserved"])

    def test_manual_timeline_and_zero_win(self):
        data = dict(events=sequence().events([], []))
        clip = dict(self.source, kills=0, killsEdited=True)
        self.assertEqual(kill_times(clip, data), [])
        self.assertFalse(needs_feed(clip))
        self.assertEqual(kill_times(dict(self.source, eventEdits=[mark("kill", 50)]), data), [50])
        self.assertFalse(needs_feed(dict(self.source, game="r6")))
        self.assertFalse(needs_feed(dict(self.source, matchType="unranked")))

    def test_unconfirmed_bookmarks_rewind_but_never_add_a_credit(self):
        clip = dict(self.source, events=[mark("knockdown", 11), mark("knockdown", 21), mark("kill", 30)])
        choice, = suggestions(clip, {}, automatic=True)["cuts"]
        self.assertEqual((choice["kills"], choice["verifiedWipes"]), (1, 0))
        self.assertEqual(choice["ranges"], [dict(start=3, end=33)])
        clip["events"].pop()
        self.assertFalse(suggestions(clip, {}, automatic=True)["cuts"])
