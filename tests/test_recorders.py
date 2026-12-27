"""Recorder preferences, local Windows notifications and startup using synthetic data."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, call, patch

from app import Server
from archive import RECORDERS
from recorders import Changes, Recorders


class RecorderTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="Clip 来源 ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.data = self.base / "data"
        self.clips = self.base / "recordings"
        self.dest = self.base / "rendered"
        for folder in (self.data, self.clips, self.dest):
            folder.mkdir()
        self.profiles = Recorders(self.data)
        # No recorder config, real drives, game processes or personal media.
        for name, result in [("archive._video_dirs", [self.clips]), ("archive._fixed_drives", []),
                             ("discovery._settings", []), ("archive.metadata.load_metadata", {}),
                             ("archive._duration", 20.), ("automation.running_game", "")]:
            fixture = patch(name, return_value=result)
            fixture.start()
            self.addCleanup(fixture.stop)

    def set_profile(self, name, **options):
        self.profiles.configure(dict(source=name, options=options), [str(self.clips)])

    def video(self, source, name="one"):
        video = self.clips / source / "Apex Legends" / (name + ".mp4")
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"sample")
        return video

    def server(self):
        app = Server(self.data, 0)
        self.addCleanup(app.server_close)
        self.profiles = app.recorders
        app.preferences.check = Mock()
        app.automation.start = Mock()
        app.watcher.start = Mock()
        return app

    def test_independent_options_and_destination_survive_restart(self):
        original = self.profiles.status()
        self.assertEqual(set(original), set(RECORDERS))
        self.assertEqual(self.profiles.destination("Medal"), self.data / "exports")
        self.set_profile("Medal", watch=False, autoClip=False, limit=50, destination=str(self.dest))
        self.set_profile("Medal", height=720)
        self.set_profile("NVIDIA", autoAnalyze=False, limit=500)
        persisted = Recorders(self.data)
        self.assertEqual(persisted.get("Medal"), dict(watch=False, autoClip=False, autoAnalyze=True,
                                                    limit=50, height=720, destination=str(self.dest)))
        self.assertEqual(persisted.get("Outplayed"), original["Outplayed"])
        self.assertEqual(persisted.get("NVIDIA"), dict(original["NVIDIA"], autoAnalyze=False, limit=500))
        self.assertEqual(persisted.destination("Medal"), self.dest)
        # Snapshots must not expose mutable internal settings.
        persisted.status()["Medal"]["limit"] = 10
        persisted.get("Medal")["watch"] = True
        self.assertEqual(persisted.status(), self.profiles.status())
        self.set_profile("Medal", destination="")
        self.assertEqual(Recorders(self.data).destination("Medal"), self.data / "exports")

    def test_bad_options_and_failed_save_preserve_existing_values(self):
        self.set_profile("Medal", limit=25)
        baseline = self.profiles.status()
        for body in [None, [{}], {}, {"source": "Other", "options": {"limit": 25}},
                     {"source": "Medal", "options": {}, "extra": 1},
                     *[dict(source="Medal", options=options) for options in
                       ({}, [], dict(unknown=True), dict(height=0), dict(height=1080.),
                        dict(limit=1), dict(limit=False), dict(watch=1), dict(autoAnalyze=None),
                        dict(autoClip="true"), dict(destination=1))]]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.profiles.configure(body, [str(self.clips)])
        with patch("pathlib.Path.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.set_profile("Medal", limit=10)
        self.assertEqual(self.profiles.status(), baseline)
        self.assertEqual(Recorders(self.data).status(), baseline)
        self.assertEqual(list(self.data.iterdir()), [self.profiles.path])

    def test_reject_unc_roots_and_destinations_before_filesystem_access(self):
        with patch("pathlib.Path.lstat", side_effect=AssertionError("network access")), \
             patch("pathlib.Path.resolve", side_effect=AssertionError("network access")):
            for remote in (r"\\server\share\library", r"\\?\UNC\server\share\clips", "relative"):
                with self.assertRaises(ValueError):
                    self.set_profile("NVIDIA", destination=remote)
                with self.assertRaises(ValueError):
                    self.profiles.validate_roots([remote])

    def test_root_whitespace_and_home_expansion_cannot_hide_destination_overlaps(self):
        (self.dest / "sub").mkdir()
        self.set_profile("Medal", destination=str(self.dest))
        with patch.dict(os.environ, {"USERPROFILE": str(self.base), "HOME": str(self.base)}):
            self.profiles.validate_roots(["  " + str(self.clips) + "\t", "  ~/recordings  "])
            for raw in (f"  {self.dest}  ", f"\t{self.base}\t", f" {self.dest / 'sub'} ",
                        " ~/rendered ", "~/rendered/sub", " ~ "):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    self.profiles.validate_roots([str(self.clips), raw])

    def test_invalid_roots_are_rejected_after_normalization(self):
        regular = self.base / "file.mp4"
        regular.write_bytes(b"test")
        for raw in (None, 123, False, "", " \t ", "  relative  ", "  ../recordings ",
                    f" {self.base / 'missing'} ", f" {regular} ", f" {self.clips}\0invalid ",
                    r"  \\server\share\clips  "):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.profiles.validate_roots([str(self.clips), raw])
        with patch("pathlib.Path.expanduser", side_effect=RuntimeError("no home directory")):
            with self.assertRaises(ValueError):
                self.profiles.validate_roots(["~unknown/recordings"])

    def test_destinations_are_local_separate_and_rechecked_at_export(self):
        for folder in (self.clips / "sub", self.data / "sub", self.dest / "sub"):
            folder.mkdir()
        for destination in ("relative", str(self.base / "missing"), str(self.base), str(self.clips),
                            str(self.clips / "sub"), str(self.data), str(self.data / "sub")):
            with self.subTest(destination=destination), self.assertRaises(ValueError):
                self.set_profile("Outplayed", destination=destination)
        self.set_profile("Outplayed", destination=str(self.dest))
        self.profiles.validate_roots([str(self.clips)])
        for root in (self.base, self.dest, self.dest / "sub"):
            with self.subTest(root=root), self.assertRaises(ValueError):
                self.profiles.validate_roots([str(root)])
        self.dest.rename(self.base / "moved")
        with self.assertRaises(ValueError):
            self.profiles.destination("Outplayed")

    @unittest.skipUnless(os.name == "nt", "Windows directory notifications")
    def test_nested_creation_and_rename_trigger_windows_change_notifications(self):
        listener = Changes()
        self.addCleanup(listener.close)
        folder = self.clips / "child"
        folder.mkdir()
        path = folder / "sample.tmp"

        def wait_for_change():
            end = time.monotonic() + 3
            while time.monotonic() < end:
                if listener.poll():
                    return
                time.sleep(.02)
            self.fail("no directory change notification")

        listener.reset([self.clips, self.base / "missing"])
        self.assertEqual(set(listener.handles), {self.clips})
        self.assertFalse(listener.poll())
        path.write_bytes(b"sample")
        wait_for_change()
        # Rearm from scratch so buffered writes cannot masquerade as a rename.
        listener.reset([self.clips])
        self.assertFalse(listener.poll())
        path.rename(path.with_suffix(".mp4"))
        wait_for_change()
        listener.close()
        self.assertFalse(listener.handles)
        self.assertFalse(listener.poll())

    def test_duplicate_watch_paths_do_not_leak_handles_and_broken_watches_close(self):
        listener = Changes()
        listener.kernel = Mock()
        listener.invalid = -1
        listener.kernel.FindFirstChangeNotificationW.return_value = 7
        listener.kernel.WaitForSingleObject.return_value = 0xffffffff
        listener.reset([self.clips, self.clips])
        listener.kernel.FindFirstChangeNotificationW.assert_called_once()
        self.assertTrue(listener.poll())
        self.assertFalse(listener.handles)
        listener.close()
        listener.kernel.FindCloseChangeNotification.assert_called_once_with(7)

    def test_watcher_respects_explicit_recorder_before_name_and_mixed_fallback(self):
        app = self.server()
        roots = [self.clips / name for name in ("Medal", "Outplayed", "NVIDIA", "mixed")]
        for folder in roots:
            folder.mkdir()
        medal, outplayed, nvidia, mixed = paths = list(map(str, roots))
        app.archive.set_roots(paths, {medal: "NVIDIA"})
        self.assertEqual(app.watcher.paths(), paths)
        self.set_profile("NVIDIA", watch=False)
        self.assertEqual(app.watcher.paths(), [outplayed, mixed])
        self.set_profile("Outplayed", watch=False)
        self.assertEqual(app.watcher.paths(), [mixed])
        self.set_profile("Medal", watch=False)
        self.assertEqual(app.watcher.paths(), [])

    def test_watcher_skips_gameplay_coalesces_writes_and_filters_suggestions(self):
        app = self.server()
        app.archive.set_roots([str(self.clips)])
        hidden = str(self.base / "ignored")
        other = str(self.base / "new")
        app.watcher.ignored.add(hidden)
        app.automation.status = Mock(side_effect=[dict(gamePaused=x) for x in [True, False, False, False, False]])
        app.discovery.pause = Mock()
        app.archive.discover = Mock(return_value=[hidden, str(self.clips / "nested"), str(self.base), other])
        app.rescan = Mock()
        with patch.object(app.watcher.stop, "wait", side_effect=[False] * 5 + [True]), \
             patch("recorders.time") as clock, patch("recorders.Changes") as changes, \
             patch("recorders.config_roots", return_value=[other]):
            clock.monotonic.side_effect = [1, 2, 3, 4, 5]
            listener = changes.return_value
            listener.handles = {self.clips: 1}
            listener.poll.side_effect = [True, True, False, False]
            app.watcher._run()
            self.assertEqual(listener.poll.call_count, 4)
            listener.close.assert_called_once()
        self.assertEqual(app.discovery.pause.call_args_list[:2], [call(True), call(False)])
        app.rescan.assert_called_once()
        self.assertEqual(app.watcher.candidates, [other])

    def test_first_start_only_suggests_folders_until_confirmed(self):
        self.video("NVIDIA")
        app = self.server()
        with patch.object(app, "rescan") as rescan:
            app.start_services()
            app.discovery.worker.join(4)
            self.assertEqual(app.discovery.status()["found"], 1)
            self.assertTrue(app.status()["welcome"])
            self.assertEqual(app.archive.roots(), [])
            self.assertTrue(app.archive.needs_setup())
            self.assertFalse(app.archive.clips())
            rescan.assert_not_called()
            app.preferences.check.assert_not_called()
        app.rescan([str(self.clips / "NVIDIA")])
        end = time.monotonic() + 5
        while app.scanning and time.monotonic() < end:
            time.sleep(.02)
        self.assertFalse(app.scanning)
        self.assertFalse(app.status()["welcome"])
        self.assertFalse(app.archive.needs_setup())
        self.assertEqual(len(app.archive.clips()), 1)

    def test_legacy_index_without_explicit_roots_keeps_existing_library(self):
        self.video("Outplayed")
        app = self.server()
        app.archive.scan()
        self.assertEqual(len(app.archive.clips()), 1)
        with patch.object(app, "rescan") as rescan:
            app.start_services()
            self.assertFalse(app.status()["welcome"])
            self.assertEqual(app.discovery.status()["state"], "idle")
            self.assertEqual(app.archive.roots(), [str(self.clips / "Outplayed")])
            rescan.assert_called_once()
            app.preferences.check.assert_called_once()

    def test_intentionally_empty_roots_stay_empty(self):
        self.video("Medal")
        app = self.server()
        app.archive.set_roots([])
        with patch.object(app, "rescan") as rescan:
            app.start_services()
            self.assertFalse(app.onboarding)
            self.assertEqual(app.archive.roots(), [])
            self.assertEqual(app.discovery.status()["state"], "idle")
            rescan.assert_called_once()

    def test_safe_mode_suppresses_services_and_preserves_saved_roots(self):
        app = self.server()
        app.archive.set_roots([str(self.clips)])
        with patch.object(app, "rescan") as rescan:
            app.start_services(safe_mode=True)
            status = app.status()
            self.assertTrue(status["safeMode"])
            self.assertFalse(status["welcome"])
            self.assertEqual(app.archive.roots(), [str(self.clips)])
            self.assertEqual(app.discovery.status()["state"], "idle")
            self.assertTrue(app.media.images_paused())
            for call in (app.watcher.start, app.automation.start, app.preferences.check, rescan):
                call.assert_not_called()

    def test_start_during_game_defers_first_search(self):
        app = self.server()
        app.automation.game = "Apex Legends"
        app.start_services()
        self.assertTrue(app.onboarding)
        self.assertEqual(app.discovery.status()["state"], "idle")
        with self.assertRaises(ValueError):
            app.rescan([str(self.clips)])
        self.assertTrue(app.archive.needs_setup())

    def test_auto_queue_intersects_global_and_per_recorder_options(self):
        app = self.server()
        app.archive.set_roots([str(self.clips)])
        bot = app.automation
        bot.scanned()
        self.set_profile("Medal", autoClip=False)
        self.set_profile("Outplayed", autoAnalyze=False)
        self.set_profile("NVIDIA", autoClip=False, autoAnalyze=False)
        bot.configure(dict(autoAnalyze=True, autoClip=True))

        def add_batch(name):
            for source in RECORDERS:
                clip = self.video(source, name)
                stamp = time.time() + 1
                os.utime(clip, (stamp, stamp))
            app.archive.scan()
            bot.scanned()

        def jobs():
            return {app.archive.get(k)["source"]: (j.analyze, j.export) for k, j in bot.pending.items()}

        add_batch("first")
        self.assertEqual(jobs(), {"Medal": (True, False), "Outplayed": (False, True)})
        self.set_profile("Medal", autoAnalyze=False)
        self.set_profile("Outplayed", autoClip=False)
        self.set_profile("NVIDIA", autoAnalyze=True, autoClip=True)
        bot.reconcile()
        self.assertFalse(bot.pending)
        bot.scanned()
        self.assertFalse(bot.pending, "enabling a recorder should not enqueue its old clips")
        add_batch("second")
        self.assertEqual(jobs(), {"NVIDIA": (True, True)})
        bot.configure({"autoClip": False})
        self.assertEqual(jobs(), {"NVIDIA": (True, False)})
        bot.configure({"autoAnalyze": False})
        self.assertFalse(bot.pending)

    def test_pending_jobs_rechecked_against_saved_recorder_settings_at_startup(self):
        app = self.server()
        app.archive.set_roots([str(self.clips)])
        app.automation.scanned()
        app.automation.configure({"autoClip": True})
        for source in RECORDERS:
            path = self.video(source)
            stamp = time.time() + 1
            os.utime(path, (stamp, stamp))
        app.archive.scan()
        app.automation.scanned()
        self.assertEqual(len(app.automation.pending), 3)
        self.set_profile("Medal", autoClip=False)
        self.set_profile("NVIDIA", autoClip=False)
        reopened = self.server()
        with patch.object(reopened, "rescan"):
            reopened.start_services()
        key, = reopened.automation.pending
        self.assertEqual(reopened.archive.get(key)["source"], "Outplayed")
