"""Offline fixtures for the recording watcher, queue and game pause policy."""

from pathlib import Path
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from archive import Archive
from autoclip import AnalysisQueue, hud_labels, reconcile, selected_kills, suggestions
from automation import Automation, _game_name


def result():
    return {"complete": True, "editVersion": 7, "labels": {}, "events": [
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
        self.queue.recognizer.predict = Mock(return_value={})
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

    def test_background_respects_safety_and_profile(self):
        clip = self.add(markers=True)
        style = dict(mode="full", before=2.5, after=2, merge=True, safe=True)
        self.bot.get_profile = lambda game: style.copy()
        fallback, = self.bot._cuts(clip, None)
        self.assertTrue(fallback["killFallback"])
        self.assertEqual(fallback["ranges"], [{"start": 0., "end": 9.}])
        protected = dict(clip, events=[dict(kind="kill", t=4), dict(kind="menu", panel="map", t=6),
                                       dict(kind="kill", t=12)])
        self.assertFalse(self.bot._cuts(protected, None))
        many = dict(clip, duration=600, events=[dict(kind="kill", t=12 + 21*i) for i in range(17)])
        self.assertFalse(self.bot._cuts(many, None))
        style["safe"] = False
        cut, = self.bot._cuts(clip, None)
        self.assertEqual((cut["start"], cut["end"]), (3.5, 8.))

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

    def test_auto_clip_uses_recorder_audio_instead_of_recommendation(self):
        self.bot.configure({"autoClip": True})
        self.media.audio_options.return_value = [dict(index=0), dict(index=1, recommended=True)]
        for mode, mix in [("first", None), ("custom", [75, 40])]:
            self.bot.audio_profiles.configure(dict(profiles={"Outplayed": dict(mode=mode, levels=[75, 40])}))
            self.add(name=mode, markers=True)
            self.run_next()
            call = self.media.export.call_args
            self.assertEqual((call.args[5], call.kwargs["mix"]), (0, mix))
        self.assertEqual(self.media.export.call_count, 2)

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

    def test_auto_export_skips_explicit_zero_without_decoding(self):
        self.bot.configure({"autoClip": True})
        clip = self.add(markers=True)
        self.archive.update(clip["id"], {"kills": 0})
        with patch("autoclip.analyze") as analyze:
            self.run_next()
            analyze.assert_not_called()
        self.media.export.assert_not_called()
        self.media.audio_options.assert_not_called()
        self.assertFalse(self.bot.pending)
        self.assertFalse(self.bot.failed)
        self.assertEqual(self.bot.done, 1)

    def test_auto_export_skips_pending_or_uncredited_fights(self):
        self.bot.configure({"autoClip": True, "autoAnalyze": True})
        clip = self.add()
        evidence = result()
        evidence["events"] = [dict(kind="damage", t=5, score=.82),
                              dict(kind="knockdown", t=7, score=.94),
                              dict(kind="kill", t=8, score=.79)]
        with patch("autoclip.analyze", return_value=evidence):
            self.run_next()
        self.assertTrue(self.archive.get(clip["id"])["indexedCombat"])
        self.assertFalse(self.bot.pending)
        self.assertFalse(self.bot.failed)
        self.media.export.assert_not_called()

    def test_auto_export_rereads_manual_override_after_analysis(self):
        self.bot.configure({"autoClip": True, "autoAnalyze": True})
        clip = self.add(markers=True)

        def clear_during_analysis(*args, **kwargs):
            self.archive.correct_events(clip, [])
            return result()

        with patch("autoclip.analyze", side_effect=clear_during_analysis):
            self.run_next()
        self.assertEqual(self.archive.get(clip["id"])["eventEdits"], [])
        self.media.export.assert_not_called()
        self.assertFalse(self.bot.failed)

    def test_auto_export_prefers_more_retained_kills_over_score(self):
        self.bot.configure({"autoClip": True})
        self.add(markers=True)
        candidates = [dict(kills=kills, rating=score, start=a, end=b,
                           ranges=[dict(start=a, end=b)])
                      for kills, score, a, b in [(1, 100, 1, 9), (2, 42, 10, 19)]]
        with patch("automation.suggestions", return_value=dict(cuts=candidates)):
            self.run_next()
        call = self.media.export.call_args
        self.assertEqual((call.args[0]["export_kills"], call.args[1], call.args[2]), (2, 10, 19))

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

    def test_automatic_pause_restart_and_completed_version(self):
        self.bot.configure({"autoClip": True})
        clip = self.add(markers=True)
        self.bot.scanned()
        self.bot.control({"lane": "automatic", "action": "pause"})
        self.bot.control({"action": "mode", "mode": "balanced"})
        self.bot.close()
        self.bot = self.create()
        summary = self.bot.queue_status()
        self.assertTrue(summary["automatic"]["paused"])
        self.assertEqual(summary["automatic"]["pending"], 1)
        self.assertEqual(summary["mode"], "balanced")
        self.run_next()
        self.media.export.assert_not_called()
        self.bot.control({"lane": "automatic", "action": "resume"})
        self.run_next()
        self.media.export.assert_called_once()
        self.bot.close()
        self.bot = self.create()
        # Model a disconnected drive: an already exported version must not
        # be admitted even if it appears newer than the start boundary.
        self.bot.scanned()
        self.bot.seen.discard(clip["id"])
        self.bot.scanned()
        self.assertFalse(self.bot.pending)
        self.assertEqual(self.bot.status()["last"], "highlight.mp4")

    def test_recording_markers_must_also_be_stable(self):
        self.bot.configure({"autoClip": True})
        clip = self.add()
        self.bot.scanned()
        key = clip["id"]
        self.assertFalse(self.bot.pending[key].stable)
        self.metadata[clip["path"].casefold()] = {"events": [{"kind": "kill", "t": 6}]}
        self.clock.return_value = self.now + 30
        self.archive.scan()
        self.bot.scanned()
        self.assertFalse(self.bot.pending[key].stable)
        self.clock.return_value += 11
        self.bot.scanned()
        self.assertTrue(self.bot.pending[key].stable)

    def test_low_disk_then_retry_one_after_restart(self):
        self.bot.configure({"autoClip": True})
        clip = self.add(markers=True)
        with patch("queue_store.shutil.disk_usage", return_value=Mock(free=128*1024**2)):
            self.run_next()
        self.media.export.assert_not_called()
        self.bot.close()
        self.bot = self.create()
        row = self.bot.queue_status()["automatic"]["rows"][0]
        self.assertEqual(row["error"], "space")
        self.bot.control({"lane": "automatic", "action": "retry", "ticket": clip["id"]})
        self.run_next()
        self.media.export.assert_called_once()
        self.assertFalse(self.bot.failed)

    def test_cancel_while_exporting_leaves_other_job(self):
        self.bot.configure({"autoClip": True})
        self.add("one", markers=True)
        self.add("two", markers=True)
        self.bot.scanned()
        key = next(iter(self.bot.pending))

        def cancel_export(*args, cancel, **kwargs):
            self.bot.control({"lane": "automatic", "action": "cancel", "ticket": key})
            self.assertTrue(cancel())
            raise InterruptedError

        self.media.export.side_effect = cancel_export
        self.bot._run(self.bot.pending[key])
        self.bot.close()
        self.bot = self.create()
        self.assertEqual(len(self.bot.pending), 1)
        self.assertNotIn(key, self.bot.pending)
        self.media.export.side_effect = None
        self.run_next()
        self.assertEqual(self.bot.queue_status()["automatic"]["done"], 1)

    def _reopen_batch(self):
        queue = AnalysisQueue(self.archive, self.data, Mock())
        queue.recognizer.train = Mock()
        queue.recognizer.predict = Mock(return_value={})
        return queue

    def test_shutdown_resumes_only_unfinished_tasks(self):
        self.add("one")
        self.add("two")
        calls = []

        def analyze(clip, model, progress):
            calls.append(clip["id"])
            if len(calls) == 2:
                self.queue.close()
                progress(.25)
            return result()

        with patch("autoclip.keyframes", return_value=[object()]), patch(
                "autoclip.analyze", side_effect=analyze):
            self.queue.start(index_all=True)
            self.queue.worker.join(timeout=4)
            self.assertEqual(self.queue.status()["state"], "paused")
            queue = self._reopen_batch()
            self.assertFalse(queue.queue_status()["paused"])
            queue.restore()
            queue.worker.join(timeout=4)
            self.assertEqual(queue.status()["state"], "done")
            self.assertEqual(queue.status()["done"], queue.status()["total"])
            self.assertEqual(calls, [calls[0], calls[1], calls[1]])
            self.assertNotEqual(calls[0], calls[1])
            self.assertFalse(self._reopen_batch().queue_status()["active"])

    def test_manual_pause_survives_restart_and_single_cancellation(self):
        self.add("one")
        self.add("two")

        def pause(*args):
            self.queue.pause()
            return result()

        with patch("autoclip.keyframes", return_value=[object()]), patch("autoclip.analyze", side_effect=pause):
            self.queue.start(index_all=True)
            self.queue.worker.join(timeout=4)
        queue = self._reopen_batch()
        queue.restore()
        self.assertIsNone(queue.worker)
        status = queue.queue_status()
        self.assertTrue(status["paused"])
        self.assertEqual(status["pending"], 2)
        queue.control("cancel", status["rows"][0]["ticket"])
        queue = self._reopen_batch()
        self.assertTrue(queue.queue_status()["paused"])
        with patch("autoclip.analyze", return_value=result()) as analyze:
            queue.control("resume")
            queue.worker.join(timeout=4)
            analyze.assert_called_once()
            self.assertEqual(queue.status()["state"], "done")

    def test_failed_batch_item_retries_independently(self):
        clip = self.add()
        with patch("autoclip.keyframes", return_value=[object()]), patch(
                "autoclip.analyze", side_effect=ValueError), self.assertLogs(level="ERROR"):
            self.queue.start(index_all=True)
            self.queue.worker.join(timeout=4)
        queue = self._reopen_batch()
        row = queue.queue_status()["rows"][0]
        self.assertEqual(row["error"], "source")
        with patch("autoclip.analyze", return_value=result()) as analyze:
            queue.control("retry", row["ticket"])
            queue.worker.join(timeout=4)
            analyze.assert_called_once()
        self.assertTrue(self.archive.get(clip["id"])["indexedCombat"])
        self.assertFalse(self._reopen_batch().queue_status()["rows"])

    def test_bad_task_requests_rejected(self):
        for body in (None, {}, [], {"action": "mode", "mode": []},
                     {"lane": "batch", "action": "retry", "ticket": "unknown"},
                     {"lane": "automatic", "action": "cancel", "ticket": []}):
            with self.assertRaises(ValueError):
                self.bot.control(body)

    def test_manual_timeline_overrides_recording_and_visual_events(self):
        clip = self.add(markers=True)
        clip["eventEdits"] = [{"kind": "kill", "t": 12.}]
        self.assertEqual(selected_kills(clip, result(), 0., 10.), 0)
        self.assertEqual(selected_kills(clip, result(), 11., 14.), 1)
        hits, warnings = reconcile(clip, result()["events"])
        self.assertEqual([e["origin"] for e in hits], ["manual"])
        self.assertEqual(warnings, [])
        clip["eventEdits"] = []
        self.assertFalse(suggestions(clip, result())["cuts"])

    def test_reanalyze_then_restore_automatic_timing(self):
        clip = self.add()
        cleared = self.archive.correct_events(clip, [])
        event = dict(kind="kill", score=.98, t=7., reason="HUD")
        with patch("autoclip.samples", return_value=(x for x in ())), \
                patch("autoclip.ApexDetector") as detector:
            detector.return_value.events.return_value = [event]
            payload = self.queue._full(cleared, lambda v: None)
        self.archive.save_analysis(cleared, payload)
        self.assertIsNone(self.archive.get(clip["id"])["rating"])
        restored = self.archive.correct_events(cleared, None)
        self.assertEqual(restored["kills"], 1)
        self.assertGreater(restored["rating"], 0)

    def test_evidence_uses_original_sample_timestamps_only(self):
        model = Mock()
        model.predict.return_value = {"character": {"sampleIndex": 1}, "map": {"value": "Olympus"}}
        labels = hud_labels({"game": "r6"}, model, [object(), object()], [4.25, 14.5])
        self.assertEqual(labels["character"], {"t": 14.5})
        self.assertNotIn("t", labels["map"])

    def test_armor_break_preserves_opening_with_recorder_hits(self):
        clip = self.add(markers=True)
        evidence = result()
        evidence["events"] = [{"kind": "armor_break", "t": 2., "score": .7}]
        plan = suggestions(clip, evidence)
        self.assertEqual(plan["events"][0]["kind"], "armor_break")
        self.assertFalse(any("起手伤害" in message for message in plan["warnings"]))

    def test_siege_matched_kill_preserves_both_rewards(self):
        clip = dict(game="r6", source="Medal", duration=15., events=[{"kind": "kill", "t": 5.}])
        hits, _ = reconcile(clip, [dict(kind="kill", t=5.1, score=.98, headshot=True, penetration=True)])
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["headshot"])
        self.assertTrue(hits[0]["penetration"])

    def test_windows_game_process_names(self):
        for name in ("R5Apex.exe", "r5apex_dx12.EXE"):
            self.assertEqual(_game_name(name), "Apex Legends")
        for name in ("RainbowSix.exe", "RainbowSix_DX11.exe", "RainbowSix_Vulkan.exe"):
            self.assertEqual(_game_name(name), "Rainbow Six Siege")
        for name in ("RainbowSixNotes.exe", "Apex.mp4", "r5apex.exe.old"):
            self.assertFalse(_game_name(name))
