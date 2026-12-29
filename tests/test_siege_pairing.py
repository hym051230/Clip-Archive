"""Regression cases for Medal timestamps near assists and fast double kills."""
import unittest

from autoclip import suggestions
from credits import credited, reconcile
from cut_profiles import DEFAULTS


def recording(*times):
    return dict(game="r6", source="Medal", duration=70, kills=len(times),
                events=[dict(kind="kill", t=t) for t in times])


def cue(t, kind="kill", **details):
    return dict(kind=kind, t=t, score=.98, **details)


class SiegePairingTests(unittest.TestCase):
    def test_assist_cannot_take_the_following_kills_only_match(self):
        clip = recording(10, 11.8)
        visual = [cue(10.05, "assist"), cue(11.85, verifiedFeed=True, headshot=True)]
        events, warnings = reconcile(clip, visual)
        hit, = credited(clip, events)
        self.assertEqual((hit["t"], hit["origin"]), (11.8, "both"))
        self.assertTrue(hit["verifiedFeed"] and hit["headshot"])
        self.assertTrue(warnings)
        cut, = suggestions(clip, dict(events=visual), profile=DEFAULTS["r6"])["cuts"]
        self.assertLessEqual(cut["start"], 11.85)
        self.assertGreater(cut["end"], 11.85)

    def test_assist_before_rapid_double_keeps_both_distinct_hits(self):
        clip = recording(11.8, 10, 11.4)
        visual = [cue(11.87, penetration=True), cue(10, "assist"), cue(11.42, headshot=True)]
        events, _ = reconcile(clip, visual)
        first, second = credited(clip, events)
        self.assertEqual([first["t"], second["t"]], [11.4, 11.8])
        self.assertTrue(first["headshot"] and second["penetration"])
        self.assertNotIn("penetration", first)
        self.assertNotIn("headshot", second)

    def test_later_assist_cannot_duplicate_a_real_kill(self):
        clip = recording(10, 11.5)
        events, _ = reconcile(clip, [cue(10.8, verifiedFeed=True), cue(11.9, "assist")])
        hit, = credited(clip, events)
        self.assertEqual((hit["t"], hit["origin"]), (10, "both"))

    def test_same_tick_credits_and_distant_single_survive_together(self):
        clip = recording(6, 43, 44, 44)
        visual = [cue(5.8), cue(43, "assist"), cue(44.25), cue(44.25)]
        events, _ = reconcile(clip, visual)
        self.assertEqual([e["t"] for e in credited(clip, events)], [6, 44, 44])
        self.assertTrue(all(e["origin"] == "both" for e in credited(clip, events)))
        choices = suggestions(clip, dict(events=visual), profile=DEFAULTS["r6"])["cuts"]
        best = max(choices, key=lambda c: c["kills"])
        self.assertEqual((best["kills"], len(best["ranges"])), (3, 2))

    def test_closer_match_never_costs_a_later_flash(self):
        clip = recording(8, 10)
        events, _ = reconcile(clip, [cue(6.5), cue(8.3), cue(8.1, "assist")])
        self.assertEqual([(e["t"], e["origin"]) for e in credited(clip, events)],
                         [(8, "both"), (10, "both")])

    def test_unpaired_picture_evidence_is_preserved(self):
        clip = recording(10)
        events, _ = reconcile(clip, [cue(3), cue(11), cue(40)])
        self.assertEqual([(e["t"], e["origin"]) for e in credited(clip, events)],
                         [(3, "vision"), (10, "both"), (40, "vision")])
