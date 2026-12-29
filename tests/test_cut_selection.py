"""Anonymous, opt-in candidate ranking. Never learn a whole reel as many votes."""
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cut_profiles import CutProfiles, DEFAULTS


def candidate(game="r6", scene="duel", selected=False, tags=("爆头",)):
    return dict(game=game, scene=scene, tags=tags, selected=selected)


class SelectionLearning(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.styles = CutProfiles(folder.name)

    def enable(self, game="r6", enabled=True, **changes):
        return self.styles.configure(dict(game=game, profile=self.styles.status()[game]["profile"],
                                          learnSelection=enabled, **changes))

    def preferences(self, game="r6"):
        return self.styles.status()[game]["selection"]

    def reload(self):
        self.styles = CutProfiles(self.styles.path.parent)

    def test_opt_in_one_vote_per_category_and_project(self):
        self.styles.feedback([candidate()] * 20)
        self.assertFalse(self.styles.path.exists())
        self.enable()
        self.styles.feedback([candidate(), candidate(selected=True)])
        self.assertEqual(self.preferences()["weights"], {})
        for _ in range(2):
            self.styles.feedback([candidate()] * 30 + [candidate(selected=True)])
        self.assertEqual(self.styles.preference("r6", "duel", ["爆头"]), 0)
        self.styles.feedback([candidate()] * 6)
        self.reload()
        self.assertEqual(self.preferences()["weights"], {"headshot": dict(kept=0, removed=3, score=-2)})
        self.assertEqual(self.styles.preference("r6", "streak", ["爆头"]), -2)
        self.assertEqual(self.styles.preference("r6", "streak", ["Headshot"]), -2)
        self.assertEqual(self.styles.preference("r6", "duel", ["穿墙候选"]), 0)
        self.assertEqual(self.styles.preference("r6", "duel"), 0)
        self.assertEqual(self.preferences("apex")["weights"], {})
        self.styles.feedback([candidate(selected=True)])
        self.assertEqual(self.styles.preference("r6", "duel", ["爆头"]), 0)

    def test_pause_resume_forget_preserve_other_game_and_independent_trim_history(self):
        self.enable()
        self.enable("apex")
        for _ in range(3):
            self.styles.feedback([candidate(tags=[]), candidate("apex", "extended", tags=["团灭"])])
        self.assertEqual(self.styles.preference("r6", "duel"), -2)
        self.assertEqual(self.styles.preference("apex", "extended", ["团灭候选"]), -2)
        self.assertEqual(self.styles.preference("apex", "extended", ["squad-wipe"]), -2)
        state = self.enable(enabled=False)
        self.styles.feedback([candidate(tags=[], selected=True)])
        self.reload()
        self.assertEqual(self.styles.status(), state)
        self.assertEqual(self.styles.preference("r6", "duel"), 0)
        self.enable()
        self.assertEqual(self.styles.preference("r6", "duel"), -2)
        profile = dict(DEFAULTS["r6"], learn=True)
        self.styles.configure(dict(game="r6", profile=profile))
        basis = dict(start=5, end=10, profile=self.styles.effective("r6"))
        for _ in range(3):
            self.styles.observe("r6", 20, dict(start=4, end=10, adjustedFrom=basis))
        self.assertEqual(self.styles.preference("r6", "duel"), -2)
        self.enable(forgetSelection=True)
        self.reload()
        self.assertEqual(self.preferences(), dict(enabled=True, weights={}))
        self.assertEqual(self.styles.effective("r6")["before"], 5)
        self.assertEqual(self.styles.preference("apex", "extended", ["团灭"]), -2)

    def test_bounded_history_and_penalty_no_stacking_or_identity_storage(self):
        self.enable()
        for _ in range(40):
            row = candidate(tags=["爆头", "穿墙候选", "custom-private-tag", "爆头"])
            self.styles.feedback([dict(row, path="private-file", id="private-id")])
        self.assertNotIn("private", self.styles.path.read_text("utf8"))
        self.assertEqual(self.styles.preference("r6", "duel", row["tags"]), -8)
        for value in self.preferences()["weights"].values():
            self.assertEqual(value, dict(removed=12, kept=0, score=-8))
        for _ in range(12):
            self.styles.feedback([dict(row, selected=True)])
        self.assertEqual(self.styles.preference("r6", "duel", row["tags"]), 0)
        self.assertEqual(self.preferences()["weights"]["headshot"], dict(removed=0, kept=12, score=0))

    def test_invalid_updates_cannot_enable_or_override_votes_and_failed_save_is_atomic(self):
        for field in ("learnSelection", "forgetSelection", "selection"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.styles.configure(dict(game="r6", profile=DEFAULTS["r6"], **{field: 1}))
        self.enable("apex")
        self.enable()
        self.styles.feedback([candidate("other"), candidate(scene="invalid", tags=["bad"]), candidate(selected=1)])
        self.assertEqual(self.preferences()["weights"], {})
        original = self.styles.status()
        with patch("pathlib.Path.replace", side_effect=OSError), self.assertRaises(OSError):
            self.styles.feedback([candidate(), candidate("apex", tags=["前压"])])
        self.assertEqual(self.styles.status(), original)
        self.reload()
        self.assertEqual(self.styles.status(), original)

    def test_corrupt_votes_and_untrusted_keys_are_discarded_on_read(self):
        self.enable()
        raw = json.loads(self.styles.path.read_text("utf8"))
        raw["r6"]["selection"]["votes"] = dict(headshot=[1], private=[True], duel=[False] * 90)
        self.styles.path.write_text(json.dumps(raw), encoding="utf8")
        self.reload()
        self.assertEqual(self.preferences()["weights"], {"duel": dict(removed=12, kept=0, score=-8)})
