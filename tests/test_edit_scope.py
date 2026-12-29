"""Auto Edit snapshots with tiny synthetic files, no player library or codec."""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import archive
from autoedit import candidates
from cut_profiles import CutProfiles
from edit_projects import Projects
from edit_review import Review, Used, filters
from music import Soundtracks
from recognition import _key, _label, _references


NOW = datetime(2026, 4, 19, 12)


class EditScope(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.library = archive.Archive(self.home)
        self.music = Soundtracks()
        self.profiles = CutProfiles(self.home)

    def add(self, n, *, name=None, game="r6", favorite=True, digest=None, age=1):
        key = f"{n:024x}"
        path = self.home / (name or f"round-{n}.mp4")
        path.write_bytes(b"source")
        stamp = NOW.timestamp() - age*3600
        os.utime(path, (stamp, stamp))
        info = path.stat()
        with closing(self.library._connect()) as db, db:
            db.execute("""INSERT INTO clips(id,path,game,source,size,modified,duration,imported,digest)
                          VALUES(?,?,?,?,?,?,?,?,?)""",
                       (key, str(path), game, "Outplayed", info.st_size, info.st_mtime_ns, 90,
                        json.dumps(dict(title=path.stem, favorite=favorite)), digest))
        self.library.save_analysis(self.library.get(key), dict(
            complete=True, editVersion=7, labels={"kills": dict(value=1, auto=True)},
            events=[dict(t=10, kind="kill", score=.97)]))
        return key

    def test_prefilter_keeps_recorder_dates_over_mtime_and_favorite_overrides(self):
        old = self.add(1, name="R6 2026.04.17 - 09.00.00.DVR.mp4", digest="same")
        saved = self.add(2, name="R6 2026.04.19 - 09.00.00.DVR.mp4", digest="same", age=300)
        other = self.add(3, favorite=False)
        self.library.update(other, dict(favorite=True))
        self.library.update(self.add(4), dict(favorite=False))
        self.add(5, game="apex")
        self.add(6, age=-1)
        self.add(7, favorite=False)
        body = dict(mode="recent", game="r6", favorite=True)
        day = NOW.date().isoformat()
        for window in ({"period": "today"}, {"period": "24h"},
                       {"period": "custom", "from": day, "to": day}):
            with self.subTest(window=window), patch("archive._read_analysis", wraps=archive._read_analysis) as read:
                scope = candidates(self.library, {**body, **window}, now=NOW)
                self.assertEqual([c["id"] for c in scope], [other, saved])
                self.assertEqual(read.call_count, 2)
                self.assertEqual(scope[1]["duplicate"], "same")
        self.assertIn(old, [c["id"] for c in candidates(self.library, body, now=NOW)])

    def test_selection_keeps_manual_marks_and_masks_labels_like_individual_reads(self):
        key = self.add(1, game="apex")
        self.library.save_analysis(self.library.get(key), dict(
            labels=dict(kills=dict(value=1, auto=True), character=dict(value="Wraith", auto=True),
                        rank=dict(value="黄金 II", auto=True)),
            events=[dict(t=10, kind="kill", score=.99)]))
        clip = self.library.update(key, {"character": "Loba"})
        corrected = self.library.correct_events(clip, [dict(t=20, kind="kill")])
        analysis = self.library.analysis(key)
        self.assertEqual(list(self.library.selection([])), [])
        self.assertEqual(list(self.library.selection([key, key, "missing"])), [(corrected, analysis)])
        self.assertEqual(self.library.analyses([key]), {key: analysis})
        self.assertEqual(list(analysis["labels"]), ["rank"])
        self.assertEqual((corrected["events"][0]["t"], analysis["events"][0]["t"]), (20, 10))
        with closing(self.library._connect()) as db, db:
            db.execute("UPDATE clips SET modified=modified+1 WHERE id=?", (key,))
        self.assertEqual(self.library.analyses([key]), {})
        self.assertIsNone(next(self.library.selection([key]))[1])

    def test_scoped_analysis_reuse_and_batched_overflow_never_bypass_fresh_confirmation(self):
        first, second = self.add(1), self.add(2)
        used = Used(self.library, set())
        body = dict(mode="recent")
        scope = candidates(self.library, body, now=NOW)
        with patch.object(self.library, "analysis", side_effect=AssertionError("per-clip lookup")), \
                patch.object(self.library, "analyses", wraps=self.library.analyses) as batch:
            review = Review(body, filters({})).prepare(self.library, scope, self.profiles, used, lambda: None)
            batch.assert_not_called()
            scope.analyses.clear()
            again = Review(body, filters({})).prepare(self.library, scope, self.profiles, used, lambda: None)
            batch.assert_called_once_with([first, second])
            self.assertEqual(again.rows, review.rows)
            with patch.object(self.library, "_connect", wraps=self.library._connect) as connections:
                project, _ = review.confirm(self.library, self.music, review.initial(), used)
                self.assertEqual(connections.call_count, 1)
            self.assertEqual(project["kills"], 2)
            self.library.correct_events(self.library.get(first), [dict(t=5, kind="kill")])
            with self.assertRaises(ValueError):
                review.confirm(self.library, self.music, review.initial(), used)

    def test_single_recording_prepares_in_one_snapshot(self):
        body = dict(mode="single", id=self.add(1))
        used = Used(self.library, set())
        with patch.object(self.library, "_connect", wraps=self.library._connect) as connections:
            scope = candidates(self.library, body)
            plan = Review(body, filters({})).prepare(self.library, scope, self.profiles, used, lambda: None)
            self.assertEqual(plan.initial(), [dict(id=body["id"], style="auto")])
            self.assertEqual(connections.call_count, 1)

    def test_export_version_check_reads_only_source_stamps_and_checks_disk(self):
        key = self.add(1)
        clip = self.library.get(key)
        store = Projects(self.home, self.library, self.music)
        project = dict(sources=[{k: clip[k] for k in ("id", "size", "mtime")}])
        with patch("archive._clip", side_effect=AssertionError("unneeded enrichment")):
            store.validate(project)
            Path(clip["path"]).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                store.validate(project)

    def test_training_matches_full_library_without_reading_vision_labels(self):
        first = self.add(1, digest="pair")
        second = self.add(2, digest="pair")
        imported = self.add(3, game="apex")
        cleared = self.add(4)
        inferred = self.add(5)
        with closing(self.library._connect()) as db, db:
            db.executemany("UPDATE clips SET imported=? WHERE id=?",
                           [(json.dumps(dict(map="Kanal", character="Ash")), first),
                            (json.dumps(dict(character="Loba")), imported),
                            (json.dumps(dict(map="Oregon")), cleared)])
        self.library.update(second, dict(character="Azami", map="Kanal"))
        self.library.update(cleared, dict(map=""))
        for key in (imported, inferred):
            self.library.save_analysis(self.library.get(key),
                                       dict(labels=dict(map=dict(value="Guess", auto=True))))
        data = self.library.profiles.data
        data["profiles"]["sample"] = dict(game="r6", boxes={"test": [0, 0, .25, .25]})
        data["clips"][second] = "sample"
        data["profiles"]["other"] = dict(game="apex", boxes={"test": [.1, .1, .3, .3]})
        data["defaults"]["apex/Outplayed/4:3"] = "other"
        full = self.library.clips()
        with patch("archive._read_analysis", side_effect=AssertionError("vision is not a training label")):
            short = self.library.training_clips()
        self.assertEqual({c["id"] for c in short}, {first, second, imported})
        self.assertNotIn("Guess", json.dumps(short))
        for priority in (set(), {second}):
            def signature(clips):
                return [(_key(c), c["path"], c["duration"], c["duplicate"], _label(c, "character"),
                         _label(c, "map")) for c in _references(clips, priority)]
            self.assertEqual(signature(short), signature(full))
