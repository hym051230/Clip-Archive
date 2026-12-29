import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from credits import credited
from cut_profiles import CutProfiles, DEFAULTS, corrected_padding_profile, padding, personalize
from cuts import plan


def hit(t, origin="recorder", score=1):
    return dict(kind="kill", t=t, origin=origin, score=score)


def clip(i, source="Outplayed", game="r6"):
    return dict(id=f"private-{i}", source=source, game=game, duration=40, mtime=2)


class CorrectionLearningTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.profiles = CutProfiles(self.home)
        self.config = dict(game="r6", profile=dict(DEFAULTS["r6"], learn=True))
        self.profiles.configure(self.config)

    def status(self):
        return self.profiles.status()["r6"]["corrections"]

    def move(self, key, delta):
        self.profiles.correct(clip(key), [hit(10)], [hit(10 + delta)])

    def test_source_specific_lead_in_changes_a_real_cut_and_survives_reload(self):
        for i, d in enumerate([-1, -1.2, -1.1]):
            self.move(i, d)
        profile = self.profiles.planner("r6")
        events = [hit(10)]
        local, new_events, notes = personalize(profile, clip(4), events, automatic=True)
        self.assertEqual(new_events, events)
        self.assertTrue(notes)
        self.assertAlmostEqual(plan("r6", 40, events, profile=local)[0]["start"], 4.9)
        self.assertEqual(padding(profile, "duel")["before"], 4)
        other = corrected_padding_profile(profile, clip(4, "Medal"))
        self.assertEqual(padding(other, "duel")["before"], 4)
        self.assertNotIn("corrections", self.profiles.planner("apex"))
        self.assertNotIn("corrections", self.profiles.planner("r6", {"personalize": False}))
        self.assertNotIn("corrections", self.profiles.planner("r6", {"after": 2}))
        self.assertNotIn("private-", self.profiles.path.read_text("utf8"))
        self.assertEqual(self.profiles.status(), CutProfiles(self.home).status())

    def test_large_moves_ambiguous_edits_and_same_clip_repeats_are_not_independent(self):
        for delta in [-1, -1.25, -.9]:
            self.move(0, delta)
        self.move(1, 6)
        self.move(2, .01)
        self.profiles.correct(clip(1), [hit(10), hit(12)], [hit(8), hit(9)])
        self.profiles.correct(clip(2), [hit(10)], None)
        self.assertEqual(len(self.status()["records"]), 1)
        for i, delta in enumerate([1, 3, -.6], 2):
            self.move(i, delta)
        self.assertFalse(self.status()["rules"])

    def test_adjustment_is_capped_and_can_be_undone_with_matching_markers(self):
        for i in range(3):
            self.move(i, 4)
        self.assertEqual(self.status()["rules"]["Outplayed"], dict(after=2))
        updated = dict(clip(1), eventEdits=[hit(14)])
        self.profiles.correct(updated, [hit(14)], [hit(3)], history="undo")
        self.assertTrue(self.status()["rules"])
        self.profiles.correct(updated, [hit(14)], None, history="undo")
        self.assertFalse(self.status()["rules"])
        self.profiles.correct(clip(1), [hit(10)], [hit(14)], history="redo")
        self.profiles.correct(clip(1), [hit(10)], [hit(14)], history="redo")
        self.assertEqual(len(self.status()["records"]), 3)
        self.assertTrue(self.status()["rules"])

    def test_pending_kills_must_be_explicitly_rejected_and_credits_never_change(self):
        weak = hit(11, "vision", .86)
        protected = [hit(12, "vision", .92), hit(13, "manual"), hit(14, "both"),
                     hit(15, "recorder", .75), dict(hit(16, "vision", .9), personalFeed=True)]
        for i in range(3):
            self.profiles.correct(clip(i), [weak], [dict(kind="damage", t=6)])
        self.assertFalse(self.status()["records"])
        for i in range(3):
            self.profiles.correct(clip(i), [weak], [], target=weak)
        profile = self.profiles.planner("r6")
        events = protected + [weak]
        _, adapted, warnings = personalize(profile, clip(4), events)
        self.assertTrue(warnings)
        self.assertEqual(adapted[:-1], protected)
        self.assertEqual(adapted[-1]["score"], .81)
        self.assertEqual(weak["score"], .86)
        self.assertEqual(credited(clip(4), events), credited(clip(4), adapted))
        self.assertEqual(personalize(profile, dict(clip(4), eventEdits=[]), events)[1], events)
        self.profiles.correct(clip(4), [weak], [hit(11)], target=weak)
        self.assertFalse(self.status()["rules"])

    def test_missing_kills_and_extra_same_tick_kills_are_logged_only(self):
        for i in range(3):
            self.profiles.correct(clip(i), [], [hit(7)])
            self.profiles.correct(clip(i), [hit(8), hit(8)], [hit(8)])
        self.assertEqual([r["action"] for r in self.status()["records"]], ["added", "removed"] * 3)
        self.assertFalse(self.status()["rules"])
        self.assertEqual(personalize(self.profiles.planner("r6"), clip(42), [])[1], [])

    def test_undo_latest_trim_restores_the_specific_edge_without_resetting_other_votes(self):
        for i in range(3):
            self.move(i, -1)
        for i in range(3):
            planner = corrected_padding_profile(self.profiles.planner("r6"), clip(i))
            basis = dict(start=5, end=12, scene="duel", profile=self.profiles.effective("r6"),
                         padding=padding(planner, "duel"))
            self.profiles.observe("r6", 40, dict(start=4, end=12, adjustedFrom=basis),
                                  source="Outplayed", play=i)
        self.assertEqual(padding(self.profiles.planner("r6"), "duel")["before"], 5)
        current = self.status()["records"]
        self.assertEqual(current[-1]["action"], "trim")
        self.profiles.configure(dict(self.config, undoCorrection=True, expectedCorrections=current))
        self.assertEqual(padding(self.profiles.planner("r6"), "duel")["before"], 4)
        self.assertTrue(self.status()["rules"])
        with self.assertRaises(ValueError):
            self.profiles.configure(dict(self.config, undoCorrection=True, expectedCorrections=current))
        self.profiles.configure(dict(self.config, forgetCorrections=True))
        self.assertFalse(self.status()["rules"])
        self.assertEqual(len(self.status()["records"]), 2)
        self.profiles.configure(dict(self.config, forget=True))
        self.assertFalse(self.status()["records"])

    def test_per_game_reset_failure_disable_and_bounded_storage(self):
        self.profiles.correct(clip(0, game="apex"), [], [hit(10)])
        self.assertFalse(self.profiles.status()["apex"]["corrections"]["records"])
        self.profiles.configure(dict(game="apex", profile=dict(DEFAULTS["apex"], learn=True)))
        self.profiles.correct(clip(0, game="apex"), [], [hit(10)])
        for i in range(30):
            self.move(i, .5)
        self.assertEqual(len(self.status()["records"]), 24)
        before = self.profiles.status()
        with patch("pathlib.Path.replace", side_effect=OSError), self.assertRaises(OSError):
            self.profiles.configure(dict(self.config, forgetCorrections=True))
        self.assertEqual(before, self.profiles.status())
        self.profiles.configure(dict(game="r6", profile=DEFAULTS["r6"]))
        self.assertFalse(self.status()["records"])
        self.assertEqual(before["apex"], self.profiles.status()["apex"])
        data = json.loads(self.profiles.path.read_text("utf8"))
        data["apex"]["corrections"].extend([dict(action="move", source="private", delta=2),
                                           dict(action="move", source="NVIDIA", delta=True)])
        self.profiles.path.write_text(json.dumps(data), encoding="utf8")
        self.assertEqual(self.profiles.status(), CutProfiles(self.home).status())
