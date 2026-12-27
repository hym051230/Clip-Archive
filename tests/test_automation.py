"""Offline fixtures for the recording watcher, queue and game pause policy."""

from pathlib import Path
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from archive import Archive
from autoclip import AnalysisQueue
from automation import Automation, _game_name


def result():
    return {"complete": True, "editVersion": 3, "labels": {}, "events": [
        {"kind": "kill", "t": 7., "score": .98}]}


class AutomationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.root = self.folder / "Outplayed" / "Apex Legends"
        self.root.mkdir(parents=True)
        self.data = self.folder / "data"
        self.archive = Archive(self.data)
        self.archive.set_roots([str(self.root)])
        self.now = time.time() - 60
        self.metadata = {}
        for name, value in [("automation.running_game", ""), ("automation.time.time", self.now),
                            ("archive.metadata.load_metadata", self.metadata), ("archive._duration", 20.)]:
            mock = patch(name, return_value=value)
            handle = mock.start()
            if name == "automation.running_game":
                self.game = handle
            if name == "automation.time.time":
                self.clock = handle
            self.addCleanup(mock.stop)
        self.media = Mock()
        self.media.audio_options.return_value = [{"index": 1, "recommended": True}]
        self.media.export.return_value = self.folder / "highlight.mp4"
        self.queue = AnalysisQueue(self.archive, self.data, Mock())
        self.queue.recognizer.train = Mock()
        self.bot = self.create()
        self.bot.scanned()

    def create(self):
        bot = Automation(self.queue, self.archive, self.media, self.data, Mock(), lambda: "cpu")
        self.addCleanup(bot.close)
        return bot

    def add(self, name="clip", age=10, markers=False):
        path = self.root / (name + ".mp4")
        path.write_bytes(b"video")
        os.utime(path, (self.now + age, self.now + age))
        if markers:
            self.metadata[str(path).casefold()] = {"events": [{"kind": "kill", "t": 6}]}
        self.archive.scan()
        return next(c for c in self.archive.clips() if c["path"] == str(path))

    def run_next(self):
        self.bot.scanned()
        self.bot._run(next(iter(self.bot.pending.values())))

    def test_defaults_validation_and_persistence(self):
        self.assertFalse(self.bot.busy())
        for bad in (None, {}, [], {"autoAnalyze": 1}, {"autoClip": "false"}, {"other": True}):
            with self.assertRaises(ValueError):
                self.bot.configure(bad)
        self.bot.configure({"autoClip": True})
        status = self.create().status()
        self.assertTrue(status["autoClip"])
        self.assertFalse(status["autoAnalyze"])
        self.assertTrue(self.bot.busy())

    def test_safe_first_scan_changed_roots_and_historical_imports(self):
        self.add("before")
        bot = self.create()
        bot.configure({"autoClip": True})
        bot.scanned()
        self.add("old-import", -500)
        bot.scanned()
        self.assertFalse(bot.pending)
        other = self.folder / "other"
        other.mkdir()
        self.archive.set_roots([str(other), str(self.root)])
        self.add("bulk-import")
        bot.scanned()
        self.assertFalse(bot.pending)
        self.add("fresh")
        bot.scanned()
        self.assertEqual(len(bot.pending), 1)
        bot.configure({"autoClip": False})
        self.assertFalse(bot.pending)

    def test_new_during_game_before_first_scan_is_not_lost(self):
        old = self.add("existing")
        self.bot.configure({"autoClip": True})
        self.game.return_value = "Apex Legends"
        bot = self.create()
        bot.start()
        fresh = self.add("new", markers=True)
        self.add("old-import", age=-200)
        bot.scanned()
        self.assertNotIn(old["id"], bot.pending)
        self.assertEqual(list(bot.pending), [fresh["id"]])
        self.assertTrue(bot.status()["gamePaused"])
        self.media.export.assert_not_called()
        self.clock.return_value = self.now + 90
        self.game.return_value = ""
        bot._poll()
        deadline = time.monotonic() + 3
        while bot.status()["pending"] and time.monotonic() < deadline:
            time.sleep(.02)
        self.media.export.assert_called_once()
        self.assertFalse(bot.pending)
        bot.close()
        self.assertFalse(any(t.is_alive() for t in bot.threads))

    def test_analyze_only_cache_and_no_repeat_after_rescan(self):
        self.bot.configure({"autoAnalyze": True})
        clip = self.add()
        with patch("autoclip.analyze", return_value=result()) as analyze:
            self.run_next()
            self.bot.scanned()
            analyze.assert_called_once()
        self.assertTrue(self.archive.get(clip["id"])["indexedCombat"])
        self.media.export.assert_not_called()
        self.assertFalse(self.bot.pending)
        self.assertEqual(self.bot.status()["state"], "idle")

    def test_export_only_uses_markers_and_selected_encoder(self):
        self.bot.configure({"autoClip": True})
        clip = self.add(markers=True)
        with patch("autoclip.analyze") as analyze:
            self.run_next()
            analyze.assert_not_called()
        call = self.media.export.call_args
        self.assertEqual((call.args[0]["export_kills"], call.args[3], call.args[5]), (1, 25, 1))
        self.assertEqual(call.kwargs["encoder"], "cpu")
        self.assertIsNone(self.archive.analysis(clip["id"]))
        self.assertEqual(self.bot.status()["last"], "highlight.mp4")
        self.bot.scanned()
        self.assertEqual(self.bot.status()["pending"], 0)

    def test_without_markers_export_only_leaves_tags_alone(self):
        self.bot.configure({"autoClip": True})
        clip = self.add()
        with patch("autoclip.analyze", return_value=result()):
            self.run_next()
        self.assertIsNone(self.archive.analysis(clip["id"]))
        self.media.export.assert_called_once()

    def test_analysis_failure_does_not_kill_the_worker_or_retry_forever(self):
        self.bot.configure({"autoAnalyze": True})
        self.add()
        with patch("autoclip.analyze", side_effect=ValueError), self.assertLogs(level="ERROR"):
            self.run_next()
        self.assertEqual(self.bot.status()["state"], "error")
        self.bot.scanned()
        self.assertFalse(self.bot.pending)

    def test_growth_deferred_until_fresh_scan(self):
        self.bot.configure({"autoClip": True})
        clip = self.add(markers=True)
        self.bot.scanned()
        path = Path(clip["path"])
        path.write_bytes(b"completed video")
        self.bot._run(self.bot.pending[clip["id"]])
        self.assertFalse(self.bot.pending)
        self.assertNotIn(clip["id"], self.bot.seen)
        self.media.export.assert_not_called()
        self.archive.scan()
        self.run_next()
        self.media.export.assert_called_once()
        self.assertFalse(self.bot.pending)

    def test_new_game_interrupts_and_requeues_export(self):
        self.bot.configure({"autoAnalyze": True, "autoClip": True})
        self.add()

        def interrupt(*args, cancel, **kw):
            self.assertFalse(cancel())
            self.game.return_value = "Rainbow Six Siege"
            self.bot._poll()
            self.assertTrue(cancel())
            raise InterruptedError

        self.media.export.side_effect = interrupt
        with patch("autoclip.analyze", return_value=result()) as analyze:
            self.run_next()
            self.assertEqual(self.bot.status()["state"], "paused")
            self.assertEqual(len(self.bot.pending), 1)
            self.assertEqual(self.bot.status()["last"], "")
            self.game.return_value = ""
            self.bot._poll()
            self.media.export.side_effect = None
            self.run_next()
            analyze.assert_called_once()
        self.assertEqual(self.bot.status()["last"], "highlight.mp4")
        self.assertFalse(self.bot.pending)

    def test_new_game_suspends_analysis_in_place_then_resumes(self):
        self.bot.configure({"autoAnalyze": True})
        clip = self.add()
        self.bot.scanned()
        reached, resumed = threading.Event(), threading.Event()

        def work(source, recognizer, progress):
            self.assertTrue(source["_background"])
            self.game.return_value = "Apex Legends"
            self.bot._poll()
            reached.set()
            progress(.25)
            resumed.set()
            return result()

        with patch("autoclip.analyze", side_effect=work) as analyze:
            worker = threading.Thread(target=self.bot._run, args=(self.bot.pending[clip["id"]],))
            worker.start()
            try:
                self.assertTrue(reached.wait(2))
                self.assertFalse(resumed.wait(.12))
                self.assertEqual(self.bot.status()["state"], "paused")
                self.assertFalse(self.archive.get(clip["id"])["indexedCombat"])
            finally:
                self.game.return_value = ""
                self.bot._poll()
                worker.join(timeout=3)
            self.assertTrue(resumed.is_set())
            analyze.assert_called_once()
            self.assertTrue(self.archive.get(clip["id"])["indexedCombat"])

    def test_disabling_while_exporting_cancels_without_retrying(self):
        self.bot.configure({"autoClip": True})
        self.add(markers=True)

        def disable(*args, cancel, **kw):
            self.bot.configure({"autoClip": False})
            if cancel():
                raise InterruptedError
            self.fail("The disabled job should have been cancelled")

        self.media.export.side_effect = disable
        self.run_next()
        self.assertEqual(self.bot.status()["state"], "idle")
        self.assertFalse(self.bot.status()["last"])
        self.assertFalse(self.bot.pending)

    def test_manual_analysis_can_be_cancelled_or_resumed_while_gaming(self):
        clip = self.add()
        done = threading.Event()
        self.queue.changed = done.set
        self.queue.set_game(True)
        with patch("autoclip.analyze", return_value=result()) as analyze:
            self.queue.start(clip["id"])
            self.assertTrue(self.queue.status()["gamePaused"])
            self.queue.pause()
            self.assertTrue(done.wait(2))
            self.assertEqual(self.queue.status()["state"], "paused")
            done.clear()
            self.queue.start(clip["id"])
            analyze.assert_not_called()
            self.queue.set_game(False)
            self.assertTrue(done.wait(2))
            analyze.assert_called_once()

    def test_windows_game_process_names(self):
        for name in ("R5Apex.exe", "r5apex_dx12.EXE"):
            self.assertEqual(_game_name(name), "Apex Legends")
        for name in ("RainbowSix.exe", "RainbowSix_DX11.exe", "RainbowSix_Vulkan.exe"):
            self.assertEqual(_game_name(name), "Rainbow Six Siege")
        for name in ("RainbowSixNotes.exe", "Apex.mp4", "r5apex.exe.old"):
            self.assertFalse(_game_name(name))
