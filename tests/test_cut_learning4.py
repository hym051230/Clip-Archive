"""Personal timing must never weaken event boundaries or cross game settings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import Server
from autoclip import suggestions
from cut_profiles import CutProfiles, DEFAULTS, padding
from highlights import enrich
from backup import _check_analysis


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.server = Server(self.data, 0)
        self.addCleanup(self.server.server_close)
        self.prefs = self.server.cut_profiles
        for game in DEFAULTS:
            self.prefs.configure(dict(game=game, profile=dict(DEFAULTS[game], learn=True)))
        self.clip = dict(game="r6", source="Outplayed", id="private-recording", mtime=1, duration=60,
                         events=[dict(kind="kill", t=t, score=.99) for t in (10, 25, 31)])
        self.result = dict(complete=True, editVersion=6, events=[], intel=[], labels={})

    def cuts(self, **overrides):
        game = self.clip["game"]
        # Only individual fights are eligible for learning trim handles.
        cuts = suggestions(self.clip, self.result, profile=self.prefs.planner(game, overrides))["cuts"]
        return [c for c in cuts if not c.get("roundSummary")]

    def trim(self, which, identity, start=-1, end=.5, **change):
        self.clip["id"] = "private-recording-" + str(identity)
        c = self.cuts()[which]
        g, scene = self.clip["game"], c["scene"]
        basis = dict(start=c["start"], end=c["end"], scene=scene, profile=self.prefs.effective(g),
                     padding=padding(self.prefs.planner(g), scene))
        basis.update(change)
        opts = dict(adjustedFrom=basis, start=c["start"]+start, end=c["end"]+end)
        self.server._learn_trim(self.clip, self.result, opts)

    def test_independent_fights_in_one_clip_and_across_games(self):
        self.assertEqual([c["scene"] for c in self.cuts()], ["duel", "streak"])
        for n in range(3):
            self.trim(0, n)
            self.trim(1, n, start=1, end=0)
        self.assertEqual([(c["start"], c["end"]) for c in self.cuts()], [(5, 12), (22, 32.5)])
        self.assertEqual([c["start"] for c in self.cuts(personalize=False)], [6, 21])
        self.assertEqual([c["start"] for c in self.cuts(before=2)], [8, 23])
        self.assertEqual(padding(self.prefs.planner("apex"), "duel"), dict(before=5, after=3))
        self.assertEqual(padding(self.prefs.planner("r6"), "clutch"), dict(before=4, after=1.5))
        self.assertEqual(self.prefs.status(), CutProfiles(self.data).status())
        self.assertNotIn("private-recording", self.prefs.path.read_text("utf8"))
        self.assertNotIn(str(self.data), self.prefs.path.read_text("utf8"))
        self.assertEqual(self.server.automation.get_profile("r6"), self.prefs.planner("r6"))

    def test_outliers_and_mixed_timing_do_not_override_style(self):
        for n, delta in enumerate([-4, -1, 2]):
            self.trim(0, n, start=delta)
        duel = self.prefs.status()["r6"]["scenes"]["duel"]
        self.assertEqual(duel["learned"], ["after"])
        self.assertEqual(self.cuts()[0]["start"], 6)
        for n in (4, 5):
            self.trim(0, n, start=-1, end=0)
        self.assertEqual(self.cuts()[0]["start"], 5)

    def test_duplicate_export_stale_padding_or_wrong_scene_does_not_train(self):
        for _ in range(5):
            self.trim(0, 0)
        self.trim(0, 1, scene="streak")
        self.trim(0, 2, padding=dict(before=4, after=9))
        self.trim(0, 3, scene="unknown")
        self.trim(0, 4, start=5.25)
        self.trim(0, 5, profile={})
        self.trim(0, 6, end=-2)
        self.trim(0, 7, start=4.25)
        s = self.prefs.status()["r6"]["scenes"]
        self.assertEqual(s["duel"]["count"], dict(before=1, after=1))
        self.assertEqual(s["streak"]["count"], dict(before=0, after=0))

    def test_original_preservation_excluded(self):
        self.clip.update(game="apex", events=[dict(kind="damage", t=8), dict(kind="kill", t=14)])
        self.result["events"] = [dict(kind="menu", panel="map", t=12, score=.99)]
        self.assertTrue(self.cuts()[0]["preserved"])
        self.trim(0, 1, start=1, end=-1)
        self.assertFalse(any(sum(row["count"].values()) for row in self.prefs.status()["apex"]["scenes"].values()))

    def test_selective_reset_and_disabling_learning_delete_samples(self):
        for n in range(3):
            self.trim(0, n)
            self.trim(1, n)
        update = dict(game="r6", profile=dict(DEFAULTS["r6"], learn=True))
        with self.assertRaises(ValueError):
            self.prefs.configure(dict(update, resetScenes=["extended"]))
        with patch("pathlib.Path.replace", side_effect=OSError), self.assertRaises(OSError):
            self.prefs.configure(dict(update, resetScenes=["duel"]))
        self.assertEqual(self.cuts()[0]["start"], 5)
        self.prefs.configure(dict(update, resetScenes=["duel"]))
        self.assertEqual([c["start"] for c in self.cuts()], [6, 20])
        self.prefs.configure(dict(update, profile=dict(update["profile"], after=2)))
        self.assertEqual(self.prefs.status()["r6"]["scenes"]["streak"]["count"], dict(before=3, after=0))
        self.prefs.configure(dict(game="r6", profile=DEFAULTS["r6"]))
        self.assertNotIn("scenes", self.prefs.planner("r6"))
        self.assertFalse(any(sum(row["count"].values()) for row in CutProfiles(self.data).status()["r6"]["scenes"].values()))

    def test_old_settings_and_corrupt_scene_isolation(self):
        profile = dict(DEFAULTS["r6"], learn=True)
        old = {"r6": dict(profile=profile, samples=dict(before=[3, 3, 3], after=[]))}
        self.prefs.path.write_text(json.dumps(old), encoding="utf8")
        read = CutProfiles(self.data)
        self.assertEqual(padding(read.planner("r6"), "duel")["before"], 3)
        old["r6"]["scenes"] = {"duel": {"before":[True, 19, 20]}, "streak":{"before":[6]*99}}
        self.prefs.path.write_text(json.dumps(old), encoding="utf8")
        read = CutProfiles(self.data)
        self.assertEqual(padding(read.planner("r6"), "duel")["before"], 3)
        self.assertEqual(padding(read.planner("r6"), "streak")["before"], 6)
        self.assertEqual(read.status()["r6"]["scenes"]["streak"]["count"]["before"], 12)

    def test_crossfire_backup_search_and_manual_override(self):
        cue = dict(kind="crossfire", t=9, end=9.8, score=.86)
        self.result["intel"] = [cue]
        _check_analysis(self.result, "r6", 60)
        with self.assertRaises(ValueError):
            _check_analysis(dict(self.result, events=[cue]), "r6", 60)
        enrich(self.clip, self.result)
        self.assertIn("持续交火", self.clip["tags"])
        self.clip["eventEdits"] = [dict(kind="kill", t=10)]
        enrich(self.clip, self.result)
        self.assertNotIn("持续交火", self.clip["tags"])
