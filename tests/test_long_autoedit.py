"""Long automatic edits, Studio review and on-disk recovery without video rendering."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from autoedit import candidates, generate
from cut_profiles import DEFAULTS
from edit_projects import Projects
from montage import plan_montage
from music import Soundtracks


NOW = datetime(2026, 4, 19, 12)


class LongAutoEdit(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # Two kills 4.5 seconds apart plus the R6 lead and tail make a 10s cut.
        self.rows = []
        for n in range(50):
            path = self.root / f"round-{n}.mp4"
            path.write_bytes(bytes([n]))
            info = path.stat()
            self.rows.append(dict(id=f"{n:024x}", game="r6", title=path.stem, path=str(path),
                                  size=info.st_size, mtime=info.st_mtime_ns / 1e9,
                                  source="Outplayed", recordedAt=NOW.timestamp() - n, duration=65,
                                  favorite=False, clipKills=2, rating=70,
                                  events=[dict(kind="kill", t=t) for t in (10, 14.5)]))
        self.library = Mock(spec=["clips", "iter_clips", "analysis"])
        self.library.clips.return_value = self.rows
        self.library.iter_clips.side_effect = lambda: iter(self.rows)
        self.library.analysis.return_value = None
        self.music = Soundtracks()

    def test_eight_minutes_generate_edit_reopen_and_prepare_export(self):
        generated = generate(self.library, self.music, dict(mode="recent", duration=480),
                             get_profile=DEFAULTS.__getitem__, now=NOW)
        self.assertEqual((generated["duration"], generated["kills"]), (480, 96))
        store = Projects(self.root, self.library, self.music)
        item = store.create("Eight minutes", "recent", generated)
        self.assertEqual((item["parts"], len(item["sources"])), (48, 48))
        edit = item["edit"]
        edit.update(head=415, music=dict(at=240, start=0, sync=False))
        edit["body"]["parts"][-1]["volume"] = 25
        edit["body"]["effects"] = [dict(at=475, sound="click", volume=90)]
        store.save(item["id"], item["revision"], edit, item["sources"])

        reopened = Projects(self.root, self.library, Soundtracks()).get(item["id"])
        self.assertEqual(reopened["edit"], edit)
        self.assertEqual((reopened["duration"], reopened["kills"], reopened["revision"]), (480, 96, 2))
        parts, settings = plan_montage(self.library, self.music, reopened["edit"]["body"], export=True)
        self.assertEqual([p["id"] for p in parts], [s["id"] for s in item["sources"]])
        self.assertEqual(parts[-1]["volume"], 25)
        self.assertEqual(settings["effects"][0]["at"], 475)

    def test_target_options_accept_half_minute_and_whole_minutes_through_fifteen(self):
        for seconds in (30, *range(60, 901, 60)):
            with self.subTest(seconds=seconds):
                rows = candidates(self.library, dict(mode="recent", duration=seconds), now=NOW)
                self.assertEqual(len(rows), len(self.rows))
        for seconds in (0, 31, 90, 479, 480.0, 901, 960, True):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                candidates(self.library, dict(mode="recent", duration=seconds), now=NOW)
        self.library.analysis.assert_not_called()

    def test_limits_for_review_and_save_are_independent_and_atomic(self):
        store = Projects(self.root, self.library, self.music)
        generated = generate(self.library, self.music, dict(mode="recent", duration=30),
                             get_profile=DEFAULTS.__getitem__, now=NOW)
        item = store.create("Limits", "recent", generated)
        edit = item["edit"]
        parts = [dict(id=item["sources"][0]["id"], start=8, end=13) for _ in range(180)]
        edit["body"].update(duration=900, ids=[parts[0]["id"]], parts=parts)
        sources = item["sources"][:1]
        saved = store.save(item["id"], 1, edit, sources)
        self.assertEqual((saved["duration"], saved["parts"], saved["kills"]), (900, 180, 1))

        for problem in ("181 short parts", "one extra frame", "unsupported target"):
            invalid = deepcopy(edit)
            body = invalid["body"]
            if problem == "181 short parts":
                body["parts"] = [dict(parts[0], end=10.5) for _ in range(181)]
            elif problem == "one extra frame":
                body["parts"][-1]["end"] += 1 / 60
            else:
                body["duration"] = 960
            with self.subTest(problem=problem):
                with self.assertRaises(ValueError):
                    plan_montage(self.library, self.music, body)
                with self.assertRaises(ValueError):
                    store.save(item["id"], 2, invalid, sources)
                self.assertEqual(store.get(item["id"]), saved)
