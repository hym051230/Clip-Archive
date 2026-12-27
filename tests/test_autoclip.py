"""Synthetic analysis fixtures: never decode video, train on, or touch a real library."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import autoclip
from archive import Archive


def event(kind, t, score=1):
    return {"kind": kind, "t": t, "score": score, "reason": "fixture"}


def label(value, auto=True):
    return {"value": value, "auto": auto, "score": .98 if auto else .65, "reason": "fixture"}


def result(complete=True, **labels):
    return {"complete": complete, "labels": labels, "events": []}


class TestSelectedKills(unittest.TestCase):
    def test_half_open_montage_omits_gaps_but_keeps_simultaneous_credits(self):
        clip = dict(game="apex", source="Outplayed", duration=30, kills=5,
                    events=[event("kill", t) for t in (3, 3, 8, 14, 21)])
        analysis = {"events": [event("kill", 3.1), event("knockdown", 19)]}
        parts = [{"start": 3, "end": 8}, {"start": 14, "end": 21}]
        self.assertEqual(autoclip.selected_kills(clip, analysis, 3, 21, parts), 3)
        self.assertEqual(autoclip.selected_kills(clip, analysis, 8, 14), 1)
        self.assertEqual(autoclip.selected_kills(clip, analysis, 0, 3), 0)

    def test_recorder_total_keeps_last_kill_beside_victory(self):
        clip = dict(game="r6", source="Medal", duration=30, kills=3,
                    events=[event("kill", t) for t in (9, 12, 19)])
        analysis = {"events": [event("kill", 9.2), event("kill", 12.1), event("victory", 19.3)]}
        self.assertEqual(autoclip.selected_kills(clip, analysis, 5, 21), 3)
        self.assertEqual(autoclip.selected_kills(clip, analysis, 5, 19), 2)
        self.assertIsNone(autoclip.selected_kills(clip, analysis, 3, 21, [
            {"start": 3, "end": 5}, {"start": 18, "end": 21}]))

    def test_no_timeline_uses_total_only_for_entire_video(self):
        clip = dict(game="r6", source="Medal", duration=30.004, kills=4, killsEdited=True)
        self.assertEqual(autoclip.selected_kills(clip, None, 0, 30), 4)
        self.assertIsNone(autoclip.selected_kills(clip, None, 3, 30))
        self.assertIsNone(autoclip.selected_kills(clip, None, 0, 30.004, [
            {"start": 0, "end": 1}, {"start": 25, "end": 30.004}]))
        self.assertEqual(autoclip.selected_kills(dict(clip, kills=0), None, 3, 30), 0)

    def test_vision_only_and_explicit_edits(self):
        clip = dict(game="r6", source="Medal", duration=20, kills=None)
        analysis = {"events": [event("kill", 3), event("kill", 6), event("assist", 7)]}
        self.assertEqual(autoclip.selected_kills(clip, analysis, 2, 8), 2)
        clip["killsEdited"] = True
        self.assertIsNone(autoclip.selected_kills(clip, analysis, 2, 8))
        clip["kills"] = 1
        self.assertEqual(autoclip.selected_kills(clip, analysis, 0, 20), 1)
        self.assertIsNone(autoclip.selected_kills(clip, analysis, 2, 8))


class TestSuggestions(unittest.TestCase):
    def test_preserve_unverified_credit_until_picture_or_user_supplies_context(self):
        profile = dict(mode="full", before=5, after=3, merge=True, safe=True)
        clip = dict(game="apex", duration=50.014, source="Outplayed", events=[event("kill", 23)])
        for analysis in (None, dict(complete=True, events=[event("kill", 23, .95)])):
            cut, = autoclip.suggestions(clip, analysis, profile=profile)["cuts"]
            self.assertTrue(cut["preserved"])
            self.assertEqual(cut["ranges"], [dict(start=0, end=50.014)])
        seen = dict(complete=True, events=[event("damage", 13, .82)])
        cut, = autoclip.suggestions(clip, seen, profile=profile)["cuts"]
        self.assertEqual(cut["ranges"], [dict(start=8., end=26.)])
        manual = dict(clip, eventEdits=[event("kill", 12)])
        cut, = autoclip.suggestions(manual, seen, profile=profile)["cuts"]
        self.assertEqual(cut["ranges"], [dict(start=7., end=15.)])
        self.assertFalse(autoclip.suggestions(dict(clip, events=[]), None, profile=profile)["cuts"])

    def test_siege_safe_mode_needs_confirmation_but_not_doubled_credits(self):
        profile = dict(mode="highlights", before=4, after=1.5, merge=True, safe=True)
        clip = dict(game="r6", duration=24., source="Medal", events=[event("kill", 10)])
        cut, = autoclip.suggestions(clip, None, profile=profile)["cuts"]
        self.assertTrue(cut["preserved"])
        timeline = dict(events=[event("kill", 10.3, .95)])
        confirmed, = autoclip.suggestions(clip, timeline, profile=profile)["cuts"]
        self.assertEqual((confirmed["start"], confirmed["end"], confirmed["kills"]), (6, 11.5, 1))
        self.assertNotIn("preserved", confirmed)

    def test_zero_padding_does_not_round_past_a_credit(self):
        profile = dict(mode="full", before=0, after=0, merge=False, safe=False)
        for game in ("apex", "r6"):
            clip = dict(game=game, duration=12., source="Outplayed", events=[event("kill", 4.208)])
            cut, = autoclip.suggestions(clip, None, profile=profile)["cuts"]
            self.assertLessEqual(cut["start"], 4.208)
            self.assertLess(4.208, cut["end"])
            self.assertGreaterEqual(cut["end"] - cut["start"], .099999)
            self.assertEqual(autoclip.selected_kills(clip, None, cut["start"], cut["end"]), 1)

    def test_apex_credits_are_not_doubled_and_damage_changes_the_lead(self):
        marks = [event("kill", 30), event("kill", 30)]
        clip = {"game": "apex", "duration": 40, "source": "Outplayed", "events": marks}
        original = autoclip.suggestions(clip, None)
        self.assertEqual(original["cuts"][0]["start"], 21)
        self.assertTrue(original["warnings"])
        analysis = {"complete": True, "events": [
            event("kill", 30.4), event("damage", 18), event("damage", -5), event("kill", 40)
        ]}
        proposed = autoclip.suggestions(clip, analysis)
        self.assertEqual([(e["origin"], e["t"]) for e in proposed["events"]],
                         [("vision", 18), ("recorder", 30), ("recorder", 30)])
        self.assertEqual(proposed["cuts"][0]["start"], 16)
        self.assertEqual(proposed["cuts"][0]["kills"], 2)
        self.assertNotIn("origin", marks[0])
        self.assertNotIn("origin", analysis["events"][0])

    def test_r6_matches_once_and_rejects_assist_or_victory(self):
        clip = {"game": "r6", "duration": 60, "source": "Medal",
                "events": [event("kill", t) for t in (10, 21, 35, 47)]}
        detected = [event("kill", 10.3), event("assist", 21.2), event("victory", 35.3),
                    event("kill", 51, .2), event("kill", 55, .97)]
        merged, warnings = autoclip.reconcile(clip, detected)
        self.assertEqual([(e["t"], e["origin"]) for e in merged if e["kind"] == "kill"],
                         [(10, "both"), (47, "recorder"), (55, "vision")])
        self.assertEqual([(e["kind"], e["t"]) for e in merged if e["kind"] != "kill"],
                         [("victory", 35.3)])
        self.assertLess(merged[2]["score"], .92)
        self.assertTrue(warnings)
        self.assertEqual(len(warnings), len(set(warnings)))

    def test_apex_victory_marker_does_not_hide_a_visible_kill(self):
        clip = {"game": "apex", "source": "Outplayed", "duration": 25,
                "events": [event("victory", 20)]}
        found = {"complete": True, "events": [event("kill", 19, .96)]}
        proposal = autoclip.suggestions(clip, found)
        self.assertEqual(proposal["cuts"][0]["kills"], 1)
        self.assertLessEqual(proposal["cuts"][0]["end"], 20)

    def test_r6_control_ranges_and_fractional_end(self):
        clip = {"game": "r6", "source": "Outplayed", "duration": 20.009,
                "events": [event("kill", 6), event("kill", 19.8)]}
        short = autoclip.suggestions(clip, None, before=3, after=1)["cuts"]
        long = autoclip.suggestions(clip, None, before=5, after=2)["cuts"]
        self.assertEqual((short[0]["start"], short[0]["end"]), (3, 7))
        self.assertEqual((long[0]["start"], long[0]["end"]), (1, 8))
        self.assertLessEqual(long[-1]["end"], clip["duration"])

    def test_detector_counts_only_kills_and_respects_recorded_zero(self):
        detector = Mock()
        detector.events.return_value = [event("assist", 3), event("kill", 4, .98)]
        clip = {"game": "r6", "duration": 10, "kills": None}
        recognizer = Mock()
        recognizer.predict.side_effect = lambda *_: {}
        with patch("autoclip.FightDetector") as context, patch("autoclip.R6Detector", return_value=detector), patch(
            "autoclip.samples", side_effect=lambda _: ((t, object()) for t in range(10))
        ):
            context.return_value.events.return_value = []
            out = autoclip.analyze(clip, recognizer, Mock())
            self.assertEqual(out["labels"]["kills"]["value"], 1)
            self.assertTrue(out["labels"]["kills"]["auto"])
            clip["kills"] = 0
            self.assertNotIn("kills", autoclip.analyze(clip, recognizer, Mock())["labels"])


class TestAnalysisStore(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.videos = self.root / "Outplayed" / "Apex Legends"
        self.videos.mkdir(parents=True)
        self.archive = Archive(self.root / "index")
        self.archive.set_roots([str(self.videos)])
        self.tags = {}
        for mock in (patch("archive._duration", return_value=45),
                     patch("archive.metadata.load_metadata", return_value=self.tags)):
            mock.start()
            self.addCleanup(mock.stop)

    def add(self, name="round", **tags):
        path = self.videos / (name + ".mp4")
        path.write_bytes(b"synthetic")
        self.tags[str(path).casefold()] = tags
        self.archive.scan()
        return next(c for c in self.archive.clips() if c["path"] == str(path))

    def test_source_and_explicit_empty_edits_win_even_during_analysis(self):
        clip = self.add(kills=0, map="Storm Point", events=[event("kill", 46)])
        key = clip["id"]
        vision = result(kills=label(3), map=label("Olympus"), character=label("Loba"))
        self.archive.save_analysis(clip, vision)
        saved = self.archive.get(key)
        self.assertEqual((saved["kills"], saved["map"]), (0, "Storm Point"))
        self.assertEqual(saved["vision"], {"character": "Loba"})
        self.assertEqual(saved["events"], [])
        self.archive.update(key, {"map": "", "character": "", "kills": None})
        self.archive.save_analysis(clip, vision)
        self.archive.scan()
        reopened = Archive(self.root / "index")
        saved = reopened.get(key)
        self.assertEqual((saved["map"], saved["character"], saved["kills"]), ("", "", None))
        self.assertEqual(saved["vision"], {})
        self.assertEqual(reopened.analysis(key)["labels"], {})

    def test_review_only_labels_stay_separate_and_source_can_arrive_later(self):
        clip = self.add()
        key = clip["id"]
        self.archive.save_analysis(clip, result(False, map=label("A", False), character=label("Wraith")))
        saved = self.archive.get(key)
        self.assertTrue(saved["sampled"])
        self.assertFalse(saved["analyzed"])
        self.assertEqual(saved["map"], "")
        self.assertEqual(self.archive.analysis(key)["labels"]["map"]["value"], "A")
        self.tags[clip["path"].casefold()] = {"character": "Loba"}
        self.archive.scan()
        self.assertEqual(self.archive.get(key)["character"], "Loba")
        self.assertEqual(self.archive.get(key)["vision"], {})

    def test_stale_analysis_rejected_on_file_change_or_removal(self):
        clip = self.add()
        path, key = Path(clip["path"]), clip["id"]
        self.archive.save_analysis(clip, result(kills=label(1)))
        self.archive.update(key, {"map": "Manual"})
        stamp = path.stat().st_mtime_ns + 5_000_000_000
        os.utime(path, ns=(stamp, stamp))
        with self.assertRaises(ValueError):
            self.archive.save_analysis(clip, result())
        self.archive.scan()
        self.assertIsNone(self.archive.analysis(key))
        saved = self.archive.get(key)
        self.assertFalse(saved["sampled"])
        self.assertIsNone(saved["kills"])
        self.assertEqual(saved["map"], "Manual")
        self.archive.set_roots([])
        self.archive.scan()
        with self.assertRaises(ValueError):
            self.archive.save_analysis(saved, result())

    def test_old_model_version_does_not_supply_labels(self):
        clip = self.add()
        self.archive.save_analysis(clip, result(character=label("Wraith")))
        with closing(sqlite3.connect(self.root / "index" / "archive.sqlite3")) as db, db:
            db.execute("UPDATE analyses SET version=-1")
        self.assertIsNone(self.archive.analysis(clip["id"]))
        self.assertFalse(self.archive.get(clip["id"])["sampled"])

    def queue(self):
        # Defer the worker so start/pause/preemption can be tested without sleeps.
        with patch("autoclip.Recognizer") as factory:
            queue = autoclip.AnalysisQueue(self.archive, self.root, Mock())
            factory.return_value.predict.side_effect = lambda *_: {}
        thread = patch("autoclip.threading.Thread")
        self.thread = thread.start()
        self.addCleanup(thread.stop)
        return queue

    def run_worker(self):
        work = self.thread.call_args.kwargs
        work["target"](*work["args"])

    def test_batch_priority_runs_once_then_skips_cached_work(self):
        pending = self.add("pending")
        requested = self.add("requested")
        self.add("ready", character="Loba", map="A", rank="黄金", kills=0)
        queue = self.queue()
        with patch("autoclip.keyframes", return_value=[object()]) as quick, patch(
            "autoclip.analyze", side_effect=lambda *_: result(kills=label(2))
        ) as analyze:
            queue.start()
            queue.start(requested["id"])
            self.thread.assert_called_once()
            self.run_worker()
            self.assertEqual([c.args[0]["id"] for c in analyze.call_args_list],
                             [requested["id"], pending["id"]])
            self.assertEqual(quick.call_count, 1)
            state = queue.status()
            self.assertEqual(state["state"], "done")
            self.assertEqual(state["done"], state["total"])
            queue.start()
            self.run_worker()
            self.assertEqual(queue.status()["total"], 0)
            self.assertEqual(analyze.call_count, 2)

    def test_rematch_learns_new_labels_without_erasing_existing_events(self):
        clip = self.add()
        previous = result(character=label("Loba"), kills=label(1))
        previous["events"] = [event("kill", 5)]
        self.archive.save_analysis(clip, previous)
        queue = self.queue()
        queue.recognizer.predict.side_effect = lambda *_: {"map": label("Olympus"), "character": label("Ash")}
        with patch("autoclip.keyframes", return_value=[object()]):
            queue.start(rematch=True)
            self.run_worker()
        updated = self.archive.get(clip["id"])
        self.assertTrue(updated["analyzed"])
        self.assertEqual(updated["vision"], {"map": "Olympus", "character": "Loba", "kills": 1})
        self.assertEqual(self.archive.analysis(clip["id"])["events"], previous["events"])

    def test_request_during_quick_pass_upgrades_current_item(self):
        clip = self.add(kills=0)
        queue = self.queue()

        def request(current):
            queue.start(current["id"])
            return [object()]

        with patch("autoclip.keyframes", side_effect=request), patch(
            "autoclip.analyze", return_value=result()
        ) as analyze:
            queue.start()
            self.run_worker()
            analyze.assert_called_once()
            self.assertTrue(self.archive.get(clip["id"])["analyzed"])

    def test_weak_confirmation_preserves_high_confidence_quick_label(self):
        clip = self.add()
        self.archive.save_analysis(clip, result(False, character=label("Loba")))
        queue = self.queue()
        with patch("autoclip.analyze", return_value=result(character=label("Loba", False))):
            queue.start(clip["id"])
            self.run_worker()
        self.assertEqual(self.archive.get(clip["id"])["character"], "Loba")

    def test_conflicting_full_analysis_is_kept_for_review_only(self):
        clip = self.add()
        self.archive.save_analysis(clip, result(False, character=label("Loba")))
        queue = self.queue()
        with patch("autoclip.analyze", return_value=result(character=label("Wraith"))):
            queue.start(clip["id"])
            self.run_worker()
        self.assertEqual(self.archive.get(clip["id"])["character"], "")
        candidate = self.archive.analysis(clip["id"])["labels"]["character"]
        self.assertEqual(candidate["value"], "Wraith")
        self.assertFalse(candidate["auto"])

    def test_priority_during_long_analysis_resumes_at_next_frame(self):
        slow = self.add("slow", character="Loba", map="A", rank="黄金")
        fast = self.add("fast", character="Loba", map="A", rank="黄金", kills=0)
        queue = self.queue()
        order = []

        def stream(clip, recognizer, progress):
            order.append(clip["id"])
            if clip["id"] == slow["id"]:
                queue.start(fast["id"])
                progress(.5)
                self.assertEqual(queue.status()["id"], slow["id"])
                self.assertEqual(queue.status()["progress"], .5)
                order.append("resumed")
            return result()

        with patch("autoclip.analyze", side_effect=stream):
            queue.start()
            self.run_worker()
        self.assertEqual(order, [slow["id"], fast["id"], "resumed"])
        self.assertEqual(queue.status()["failed"], 0)

    def test_priority_added_while_draining_the_last_request(self):
        a, b = [self.add(name, character="Loba", map="A", rank="黄金", kills=0) for name in ("a", "b")]
        queue = self.queue()

        def concurrent_request(clip, *_):
            if clip["id"] == a["id"]:
                queue.start(b["id"])
            return result()

        with patch("autoclip.analyze", side_effect=concurrent_request) as analyze:
            queue.start()
            queue.start(a["id"])
            self.run_worker()
        self.assertEqual([c.args[0]["id"] for c in analyze.call_args_list], [a["id"], b["id"]])
        self.assertIsNone(queue.status()["priority"])

    def test_failures_report_the_clip_and_leave_existing_tags_untouched(self):
        clip = self.add(kills=2)
        queue = self.queue()
        with patch("autoclip.analyze", side_effect=ValueError("invalid fixture")), self.assertLogs(level="ERROR"):
            queue.start(clip["id"])
            self.run_worker()
        state = queue.status()
        self.assertEqual((state["state"], state["failed"], state["failedId"]), ("error", 1, clip["id"]))
        self.assertIsNone(self.archive.analysis(clip["id"]))
        self.assertEqual(self.archive.get(clip["id"])["kills"], 2)

    def test_pause_during_analysis_prevents_writeback(self):
        clip = self.add()
        queue = self.queue()

        def pause_in_flight(*_):
            queue.pause()
            return result(kills=label(2))

        with patch("autoclip.analyze", side_effect=pause_in_flight):
            queue.start(clip["id"])
            self.run_worker()
        self.assertEqual(queue.status()["state"], "paused")
        self.assertIsNone(self.archive.analysis(clip["id"]))

    def test_pause_does_not_commit_partial_results_and_can_restart(self):
        clip = self.add()
        queue = self.queue()
        with patch("autoclip.analyze", return_value=result()) as analyze:
            queue.start(clip["id"])
            with self.assertRaises(ValueError):
                queue.start("different")
            queue.pause()
            self.run_worker()
            self.assertEqual(queue.status()["state"], "paused")
            self.assertIsNone(self.archive.analysis(clip["id"]))
            analyze.assert_not_called()
            queue.start(clip["id"])
            self.run_worker()
            self.assertEqual(queue.status()["state"], "done")
            self.assertTrue(self.archive.get(clip["id"])["analyzed"])


if __name__ == "__main__":
    unittest.main()
