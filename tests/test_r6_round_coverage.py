"""A separated opener and double kill must survive the whole R6 edit pipeline."""
from datetime import datetime
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import av
import imageio_ffmpeg

from autoclip import suggestions
from autoedit import generate
from automation import Automation, _Job
from cut_profiles import DEFAULTS
from media import Media
from montage import plan_montage
from music import Soundtracks


NOW = datetime(2026, 4, 19, 12)
MARKS = (7, 43, 46)


def recording(key, times):
    return dict(id=f"{key:024x}", game="r6", source="Outplayed", title=f"Round {key}",
                duration=65, favorite=False, size=1234, recordedAt=NOW.timestamp(),
                mtime=NOW.timestamp(), events=[dict(t=t, kind="kill") for t in times],
                clipKills=len(times), kills=len(times), rating=70)


class RoundCoverage(unittest.TestCase):
    def setUp(self):
        self.clip = recording(1, MARKS)
        self.library = Mock()
        self.library.get.return_value = self.clip
        self.library.clips.return_value = [self.clip, recording(2, [12])]
        self.library.iter_clips.side_effect = lambda: iter(self.library.clips())
        self.library.analysis.return_value = None
        self.music = Soundtracks()

    def check_ranges(self, ranges):
        self.assertEqual(len(ranges), 2, ranges)
        first, second = ranges
        self.assertLess(first["end"], second["start"])
        self.assertLess(sum(r["end"] - r["start"] for r in ranges), 20)
        covered = [[t for t in MARKS if r["start"] <= t < r["end"]] for r in ranges]
        self.assertEqual(covered, [[7], [43, 46]])

    def test_best_suggestion_keeps_both_fights_and_skips_idle_time(self):
        cuts = suggestions(self.clip, None, profile=DEFAULTS["r6"])["cuts"]
        best = max(cuts, key=lambda c: (c["kills"], c["rating"]))
        self.assertEqual(best["kills"], 3)
        self.check_ranges(best["ranges"])

    def test_explicit_round_boundary_keeps_the_fights_separate(self):
        self.clip["events"].insert(1, dict(t=20, kind="round_end"))
        cuts = suggestions(self.clip, None, profile=DEFAULTS["r6"])["cuts"]
        self.assertEqual(max(c["kills"] for c in cuts), 2)
        self.assertTrue(any(c["kills"] == 1 and c["end"] <= 20 for c in cuts))

    def test_round_suggestion_keeps_individual_options_and_respects_merge_off(self):
        for merge in (True, False):
            cuts = suggestions(self.clip, None, profile=dict(DEFAULTS["r6"], merge=merge))["cuts"]
            self.assertEqual(sum(c["kills"] for c in cuts if not c.get("roundSummary")), 3)
            self.assertEqual(sum(bool(c.get("roundSummary")) for c in cuts), int(merge))
        long_match = dict(recording(3, (7, 245, 246)), duration=260)
        self.assertFalse(any(c.get("roundSummary") for c in suggestions(long_match, None)["cuts"]))

    def test_short_remaining_time_keeps_all_kills_or_skips_the_round(self):
        from montage import _sequence_pick
        cuts = suggestions(self.clip, None, profile=DEFAULTS["r6"])["cuts"]
        reduced = _sequence_pick(cuts, MARKS, 12 * 60, 2)
        self.check_ranges(reduced)
        self.assertLessEqual(sum(round((p["end"]-p["start"]) * 60) for p in reduced), 12 * 60)
        self.assertEqual(_sequence_pick(cuts, MARKS, 4 * 60, 5), [])
        self.assertEqual(_sequence_pick(cuts, MARKS, 60 * 60, 1), [])

    def test_zero_override_and_empty_manual_timeline_still_block_every_cut(self):
        for override in [dict(kills=0, killsEdited=True), dict(eventEdits=[])]:
            self.library.get.return_value = dict(self.clip, **override)
            with self.subTest(override=override), self.assertRaises(ValueError):
                generate(self.library, self.music, dict(mode="single", id=self.clip["id"]))

    def test_editable_single_and_recent_reel_keep_each_kill_once(self):
        for options, total in [(dict(mode="single", id=self.clip["id"]), 3), (dict(mode="recent"), 4)]:
            with self.subTest(mode=options["mode"]):
                result = generate(self.library, self.music, dict(options, duration=60),
                                  get_profile=DEFAULTS.__getitem__, now=NOW)
                self.assertEqual(result["kills"], total)
                review = plan_montage(self.library, self.music, result["edit"]["body"])
                parts = [p for p in review["parts"] if p["id"] == self.clip["id"]]
                self.check_ranges(parts)
                self.assertEqual([p["kills"] for p in parts], [1, 2])

    def test_automatic_studio_plan_recovers_the_opener(self):
        plan = plan_montage(self.library, self.music, dict(preset="selection", filtered=True,
                            ids=[self.clip["id"]], duration=60), get_profile=DEFAULTS.__getitem__)
        self.check_ranges(plan["parts"])

    def test_background_export_contains_three_colored_markers_in_order(self):
        # A solid, distinct color centered at each kill makes a dropped or
        # reordered highlight detectable in the actual encoded video.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "test.mp4"
            source = "color=black:s=160x120:r=10:d=65" + "".join(
                f",drawbox=color={color}:t=fill:enable='between(t,{t-.4},{t+.4})'"
                for color, t in zip(("red", "lime", "blue"), MARKS))
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                            "-f", "lavfi", "-i", source, "-c:v", "libx264", "-preset", "ultrafast",
                            str(path)], check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            info = path.stat()
            self.clip.update(path=str(path), size=info.st_size, mtime=info.st_mtime_ns / 1e9)
            media = Media(root)
            queue = Mock()
            queue.status.return_value = {"state": "idle"}
            bot = Automation(queue, self.library, media, root, Mock(), lambda: "cpu",
                             get_profile=DEFAULTS.__getitem__)
            bot.on_export = Mock()
            job = _Job(self.clip["id"], (self.clip["mtime"], self.clip["size"]), False, True)
            bot.pending[job.key] = job
            try:
                bot._export(job, None)
                bot.on_export.assert_called_once()
                _, cut, exported = bot.on_export.call_args.args
                colors = []
                with av.open(str(exported)) as movie:
                    self.assertLess(movie.duration / av.time_base, 20)
                    for frame in movie.decode(video=0):
                        pixel = frame.to_ndarray(format="rgb24")[10, 10]
                        if pixel.max() > 160 and (not colors or colors[-1] != pixel.argmax()):
                            colors.append(int(pixel.argmax()))
                self.assertEqual(colors, [0, 1, 2])
                self.check_ranges(cut["ranges"])
                self.assertIn("3K", exported.name)
            finally:
                bot.close()
                media.close()
