"""Exercise unranked HUD reconciliation with artificial anonymous glyphs."""
import json
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from apex_identity import CombatFeed, UnrankedFeed
from autoclip import selected_kills, suggestions
from credits import kill_times, needs_feed
from highlights import enrich
if __package__:
    from .test_apex_feed import feed_frame
else:
    from test_apex_feed import feed_frame


def source(*times):
    return dict(game="apex", duration=95, source="Outplayed", matchType="unranked",
                events=[dict(kind="kill", t=t) for t in times], kills=len(times) or None)


class PublicMatches(unittest.TestCase):
    def setUp(self):
        self.reader = UnrankedFeed()

    def add(self, at, *items, repeats=3):
        frame = np.full((540, 960, 3), 35, np.uint8)
        rows = []
        for i, (kind, seed) in enumerate(items):
            y = 79 + 12*i
            frame[y+1:y+9, 869:906] += 170*np.random.default_rng(seed).integers(0, 2, (8, 37, 1), np.uint8)
            rows.append(dict(kind=kind if kind != "ally" else "elimination", teammate=kind == "ally",
                             box=(868, y, 907, y+10)))
        for i in range(repeats):
            self.reader.feed(at+i/4, frame, rows)

    def result(self, clip, *notices):
        cues = [dict(kind=kind, t=t) for kind, t in notices]
        events = self.reader.events([], clip["events"], cues)
        data = dict(events=events, complete=True, feedVersion=2, feedMode="unranked", editVersion=7)
        self.assertNotIn("glyph", json.dumps(data))
        return data

    def test_duo_wipe_survives_reknock_duplicate_marker_and_late_banner(self):
        clip = source(21.1, 21.3, 21.5)
        self.add(5, ("knockdown", 1))
        self.add(13, ("knockdown", 1))
        self.add(21, ("bleedout", 1), ("wipe_bonus", 0), ("elimination", 2), repeats=8)
        data = self.result(clip, ("wipe", 24.5))
        self.assertEqual(kill_times(clip, data), [21, 21])
        cut, = suggestions(clip, data, automatic=True)["cuts"]
        self.assertEqual((cut["feedMode"], cut["verifiedWipes"], cut["kills"]), ("unranked", 1, 2))
        self.assertLess(cut["protectedRanges"][0]["start"], 5)
        self.assertGreater(cut["protectedRanges"][0]["end"], 24.5)
        self.assertEqual(selected_kills(clip, data, 1, 26), 2)
        enrich(clip, data)
        self.assertEqual(clip["clipKills"], 2)
        self.assertFalse(needs_feed(clip))

    def test_no_wipe_from_simultaneous_eliminations_or_old_bonus(self):
        clip = source(22)
        self.add(2, ("wipe_bonus", 0))
        self.add(7, ("knockdown", 2))
        self.add(12, ("knockdown", 1))
        self.add(22, ("bleedout", 1), ("bleedout", 2), ("elimination", 3))
        data = self.result(clip)
        self.assertEqual(kill_times(clip, data), [22]*3)
        cut, = suggestions(clip, data, automatic=True)["cuts"]
        self.assertEqual((cut["verifiedWipes"], cut["feedMode"]), (0, "unranked"))

    def test_teammate_end_only_credits_my_link(self):
        self.add(5, ("knockdown", 1))
        self.add(20, ("bleedout", 1), ("ally", 2))
        clip = source()
        data = self.result(clip, ("wipe", 23.25))
        self.assertEqual(kill_times(clip, data), [20])
        cut, = suggestions(clip, data, automatic=True)["cuts"]
        self.assertTrue(cut["teamFinish"])
        self.assertEqual(cut["verifiedWipes"], 1)
        self.assertEqual(kill_times(dict(clip, eventEdits=[]), data), [])
        self.assertEqual(kill_times(dict(clip, killsEdited=True, kills=0), data), [])

    def test_only_teammate_or_unmatched_target_never_credits(self):
        self.add(6, ("knockdown", 1))
        self.add(20, ("bleedout", 2), ("ally", 3))
        self.add(42, ("elimination", 5), repeats=1)
        clip = source()
        data = self.result(clip, ("wipe", 23), ("eliminated", 43))
        self.assertFalse(kill_times(clip, data))
        self.assertFalse(suggestions(clip, data, automatic=True)["cuts"])

    def test_direct_finish_requires_an_independent_cue_and_preserves_other_fights(self):
        clip = source(72)
        self.add(13, ("elimination", 4))
        self.add(31, ("elimination", 5))
        data = self.result(clip, ("eliminated", 33))
        self.assertEqual(kill_times(clip, data), [31, 72])
        self.assertEqual(selected_kills(clip, data, 10, 34), 1)
        self.assertEqual(selected_kills(clip, data, 35, 80), 1)

    def test_assist_is_not_a_kill_and_does_not_override_manual_timing(self):
        clip = source(20)
        self.add(20, ("ally", 2))
        data = self.result(clip, ("assist", 21))
        self.assertEqual(kill_times(clip, data), [])
        self.assertEqual(kill_times(dict(clip, eventEdits=[dict(kind="kill", t=20)]), data), [20])

    def test_obscured_finish_matches_one_marker_inside_the_down_interval(self):
        self.add(12, ("knockdown", 3))
        self.add(17.5, ("elimination", 3))
        clip = source(9, 15, 36)
        self.assertEqual(kill_times(clip, self.result(clip)), [9, 17.5, 36])
        self.assertEqual(kill_times(clip, self.result(clip, ("eliminated", 18))), [9, 17.5, 36])

    def test_delayed_bleedout_unions_all_intervening_fights(self):
        self.add(10, ("knockdown", 3))
        self.add(45, ("bleedout", 3))
        clip = source(15, 31, 45)
        data = self.result(clip)
        cut, = suggestions(clip, data, automatic=True)["cuts"]
        self.assertEqual(cut["kills"], 3)
        self.assertEqual(cut["ranges"], [dict(start=2., end=48.)])
        self.assertEqual(len(cut["protectedRanges"]), 1)

    def test_different_mode_and_old_language_cache_need_refresh(self):
        for mode in ("ranked", "unranked"):
            clip = dict(source(10), matchType=mode)
            enrich(clip, dict(feedVersion=1, events=[]))
            self.assertTrue(needs_feed(clip))
            enrich(clip, dict(feedVersion=2, feedMode=mode, events=[]))
            self.assertFalse(needs_feed(clip))
            enrich(clip, dict(feedVersion=2, feedMode="unranked" if mode == "ranked" else "ranked", events=[]))
            self.assertTrue(needs_feed(clip))

    def test_local_color_overrides_default_team_color(self):
        self.add(5, ("knockdown", 1))
        self.add(20, ("bleedout", 1), ("elimination", 2), ("wipe_bonus", 0))
        self.reader.colors["cyan"] = 12
        for row in self.reader.rows:
            row["actor"] = "lime" if row["kind"] == "elimination" else "cyan"
        clip = source(20)
        data = self.result(clip)
        cut, = suggestions(clip, data, automatic=True)["cuts"]
        self.assertEqual((cut["kills"], cut["verifiedWipes"], cut["teamFinish"]), (1, 1, True))


class EnglishFeedTests(unittest.TestCase):
    def test_pixels_through_review_in_both_modes_with_two_fonts_and_spacing(self):
        # Render targets and labels rather than mocking the feed or ID matcher.
        for ranked in (True, False):
            for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX):
                mode = "ranked" if ranked else "unranked"
                with self.subTest(mode=mode, font=font), patch.object(cv2, "FONT_HERSHEY_SIMPLEX", font):
                    reader = CombatFeed(mode)
                    for start, rows in [(4, [("knockdown", "EnemyOne")]),
                                        (8, [("knockdown", "Opponent22")]),
                                        (15, [("wipe_bonus", ""), ("bleedout", "Opponent22", "[Bleed Out]"),
                                              ("bleedout", "EnemyOne", "[Bleedout]"),
                                              ("elimination", "LastOpponent")])]:
                        frame = feed_frame(*rows, ranked=ranked)
                        for dt in (0, .25, .50):
                            reader.feed(start + dt, frame)
                    clip = dict(source(), matchType=mode)
                    result = dict(events=reader.events([], []), complete=True, editVersion=7)
                    self.assertNotIn("EnemyOne", json.dumps(result))
                    self.assertEqual(kill_times(clip, result), [15]*3)
                    cut, = suggestions(clip, result, automatic=True)["cuts"]
                    self.assertEqual((cut["verifiedWipes"], cut["feedMode"], cut["kills"]), (1, mode, 3))
                    self.assertLess(cut["protectedRanges"][0]["start"], 4)
                    self.assertGreater(cut["protectedRanges"][0]["end"], 15)
