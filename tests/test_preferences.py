from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from preferences import LATEST, Preferences, latest_version, version_key


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.prefs = Preferences(self.base, "0.5.0")

    def wait(self):
        for _ in range(100):
            if not self.prefs.status()["checking"] and not self.prefs.status()["probing"]:
                return
            time.sleep(.01)
        self.fail("preferences worker did not finish")

    def test_stable_tags_and_fixed_endpoint(self):
        self.assertGreater(version_key("v0.10.0"), version_key("0.9.9"))
        for tag in (None, "v0.5.0-beta", "v5.1", "example.org/v0.5.0", 42):
            self.assertFalse(version_key(tag))
        for data in ({"tag_name": "v0.10.0"}, {"tag_name": "v0.10.0", "draft": True},
                     {"tag_name": "v0.10.0", "prerelease": True}, {"tag_name": "v1.0.0/file"}):
            response = BytesIO(json.dumps(data).encode())
            response.geturl = lambda: LATEST
            with patch("preferences.urlopen", return_value=response) as send:
                if data == {"tag_name": "v0.10.0"}:
                    self.assertEqual(latest_version("0.5.0"), "0.10.0")
                else:
                    with self.assertRaises(ValueError):
                        latest_version("0.5.0")
                req = send.call_args.args[0]
                self.assertEqual((req.full_url, req.data, req.get_method()), (LATEST, None, "GET"))

    def test_opt_out_manual_check_and_daily_cache(self):
        self.prefs.configure(dict(autoUpdate=False, encoder="cpu"))
        self.prefs = Preferences(self.base, "0.5.0")
        self.assertEqual(self.prefs.status()["encoder"], "cpu")
        with patch("preferences.latest_version", return_value="0.10.0") as fetch:
            self.prefs.check()
            self.wait()
            fetch.assert_not_called()
            self.prefs.check(manual=True)
            self.wait()
            self.assertTrue(self.prefs.status()["newer"])
            self.prefs.configure(dict(autoUpdate=True))
            self.prefs = Preferences(self.base, "0.10.0")
            self.prefs.check()
            self.wait()
            self.assertFalse(self.prefs.status()["newer"])
            fetch.assert_called_once()

    def test_bad_settings_and_offline_throttle(self):
        self.prefs.path.write_text('{"autoUpdate":false,', encoding="utf-8")
        self.prefs = Preferences(self.base, "0.5.0")
        for body in (dict(encoder="anything"), dict(autoUpdate=1)):
            with self.assertRaises(ValueError):
                self.prefs.configure(body)
        with patch("preferences.latest_version", side_effect=OSError) as fetch:
            self.prefs.check()
            self.wait()
            self.prefs.check()
            self.wait()
            self.assertTrue(self.prefs.status()["updateError"])
            fetch.assert_called_once()

    def test_launch_refreshes_recent_metadata_then_waits_a_day(self):
        self.prefs.path.write_text(json.dumps({"latest": "0.9.0", "checked": int(time.time())-120}), "utf-8")
        self.prefs = Preferences(self.base, "0.9.0")
        with patch("preferences.latest_version", return_value="1.0.0") as fetch:
            self.prefs.check()
            self.wait()
            self.assertTrue(self.prefs.status()["newer"])
            self.assertEqual(self.prefs.status()["download"]["state"], "idle")
            self.prefs.attempt -= 7200
            self.prefs.check()
            self.wait()
            fetch.assert_called_once()
            self.prefs.attempt -= 86400
            self.prefs.check()
            self.wait()
            self.assertEqual(fetch.call_count, 2)

    def test_probe_cache(self):
        result = {"auto": "nvenc", "available": ["cpu", "nvenc"]}
        with patch("preferences.acceleration.capabilities", return_value=result) as probe:
            self.prefs.probe()
            self.wait()
            self.prefs.probe()
            self.wait()
            self.assertEqual(self.prefs.status()["capabilities"], result)
            probe.assert_called_once()
