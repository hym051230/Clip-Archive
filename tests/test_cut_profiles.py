"""Cut preferences, bounded learning and build-time signing (no real certificate)."""
from pathlib import Path
import json
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cut_profiles import CutProfiles, DEFAULTS
from tools.build_windows import sign_if_configured


class ProfilesTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.styles = CutProfiles(self.home)

    def configure(self, game="apex", **changes):
        profile = dict(DEFAULTS[game], learn=True)
        profile.update(changes)
        self.styles.configure(dict(game=game, profile=profile))

    def sample(self, start=9, end=21, **kwargs):
        old = dict(start=10, end=20, profile=self.styles.effective("apex"))
        self.styles.observe("apex", 40, dict(start=start, end=end, adjustedFrom=old, **kwargs))

    def test_defaults_overrides_and_restarts(self):
        self.assertEqual(self.styles.effective("r6"), dict(mode="highlights", before=4, after=1.5,
                                                          merge=True, safe=False))
        self.assertEqual(self.styles.effective("apex"), dict(mode="full", before=5, after=3,
                                                            merge=True, safe=True))
        self.configure("r6", mode="clutch", merge=False, before=5.25, after=2.3)
        reloaded = CutProfiles(self.home)
        self.assertEqual(reloaded.status(), self.styles.status())
        self.assertEqual(reloaded.effective("r6", dict(before=2, merge=True))["before"], 2)
        self.assertEqual(reloaded.effective("r6")["before"], 5.25)
        self.assertFalse(reloaded.effective("r6")["merge"])
        self.assertEqual(reloaded.effective("apex")["before"], 5)

    def test_invalid_input_and_failed_save_leave_settings_intact(self):
        old = self.styles.status()
        for bad in (dict(mode=[]), dict(before=True), dict(after=16), dict(before=float("nan")),
                    dict(safe=0), dict(learn="true"), dict(extra="data"), dict(merge=None)):
            with self.assertRaises(ValueError):
                self.configure(**bad)
        for body in ({"game":[]}, {"game":"r6","profile":None}, {"game":"apex","forget":1}):
            with self.assertRaises(ValueError):
                self.styles.configure(body)
        with patch("pathlib.Path.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.configure()
        self.assertEqual(old, self.styles.status())
        self.styles.path.write_text('{"r6":{"profile":"bad"}}', encoding="utf-8")
        self.assertEqual(old, CutProfiles(self.home).status())

    def test_only_accepted_small_trims_count(self):
        self.sample()
        self.assertFalse(self.styles.path.exists())
        self.configure()
        self.sample(10, 20)
        self.sample(1, 30)
        self.sample(ranges=[dict(start=1, end=10)])
        self.styles.observe("apex", 40, dict(start=10, end=20, adjustedFrom=dict(start=9, end=20)))
        self.assertEqual(self.styles.status()["apex"]["count"], dict(before=0, after=0))
        self.sample()
        self.sample(7, 23)
        self.assertEqual(self.styles.effective("apex")["before"], 5)
        self.sample()
        values = CutProfiles(self.home).effective("apex")
        self.assertEqual((values["before"], values["after"]), (6, 4))
        self.assertEqual(self.styles.status()["r6"]["count"], dict(before=0, after=0))
        raw = json.loads(self.styles.path.read_text("utf-8"))
        self.assertEqual(raw["apex"]["samples"], dict(before=[6, 8, 6], after=[4, 6, 4]))
        self.configure(before=5.25)
        self.assertEqual(self.styles.status()["apex"]["count"], dict(before=0, after=3))
        self.configure(learn=False)
        self.assertEqual(CutProfiles(self.home).status()["apex"]["count"], dict(before=0, after=0))

    def test_bounded_memory_separate_edges_and_forget(self):
        self.configure()
        for _ in range(20):
            self.sample(9.9,20)
        self.assertEqual(self.styles.status()["apex"]["count"], dict(before=12, after=0))
        self.styles.configure(dict(game="apex",profile=dict(DEFAULTS["apex"],learn=True),forget=True))
        self.assertEqual(CutProfiles(self.home).effective("apex")["before"],5)

    def test_sign_then_verify_and_fail_closed(self):
        with patch.dict(os.environ, {"CLIP_ARCHIVE_SIGN_CERT":"A"*40,
                                    "CLIP_ARCHIVE_TIMESTAMP_URL":"https://example.org/timestamp"}), \
                patch("shutil.which",return_value="signtool.exe"), patch("subprocess.run") as run:
            sign_if_configured("test.exe")
            self.assertEqual([c.args[0][1] for c in run.call_args_list], ["sign", "verify"])
            self.assertTrue(all(c.kwargs["check"] for c in run.call_args_list))
            run.side_effect = subprocess.CalledProcessError(1, "sign")
            with self.assertRaises(subprocess.CalledProcessError):
                sign_if_configured("test.exe")
            os.environ["CLIP_ARCHIVE_SIGN_CERT"] = "--bad"
            with self.assertRaises(ValueError):
                sign_if_configured("test.exe")
