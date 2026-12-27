"""Exercise visual matching only on temporary, synthetic recordings."""

from contextlib import closing
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import imageio_ffmpeg

from archive import Archive
import similarity


class SimilarityTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base / "Medal"
        self.root.mkdir()
        self.data = self.base / "index"
        self.archive = Archive(self.data)
        self.archive.set_roots([str(self.root)])
        self.updates = []

    def video(self, name, filters="null", *, seconds=6, gop=240, game="Apex Legends"):
        dest = self.root / game / (name + ".mp4")
        dest.parent.mkdir(exist_ok=True)
        subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-f", "lavfi",
            "-i", f"testsrc2=size=320x240:rate=24:duration={seconds}", "-vf", filters, "-an",
            "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "25",
            "-g", str(gop), str(dest),
        ], timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return dest

    def scan(self):
        with patch("archive.metadata", None):
            self.archive.scan()
        return {Path(c["path"]).stem: c["id"] for c in self.archive.clips()}

    def find(self, ids=None, checkpoint=lambda: None):
        self.updates.clear()
        return similarity.find(self.archive, self.data, lambda *x: self.updates.append(x), checkpoint, ids)

    def test_reencode_matte_trim_and_order(self):
        self.video("original")
        self.video("letterbox", "scale=240:180,pad=320:180:40:0")
        self.video("trim", "trim=start=1.25:end=5,setpts=PTS-STARTPTS,scale=256:192")
        self.video("reversed", "reverse")
        self.video("another", "hflip")
        keys = self.scan()
        pairs = self.find()["pairs"]
        self.assertEqual(len(pairs), 3)
        starts = {keys["original"]: 0, keys["letterbox"]: 0, keys["trim"]: 1.25}
        for p in pairs:
            self.assertGreaterEqual(p["matches"], 3)
            self.assertGreaterEqual(p["score"], 85)
            self.assertLess(p["score"], 100)
            self.assertAlmostEqual(starts[p["a"]] + p["atA"], starts[p["b"]] + p["atB"], delta=.14)
        self.assertEqual(self.updates, [(i, 5) for i in range(6)])
        self.assertEqual(self.find(ids=[keys["original"], keys["another"]])["pairs"], [])
        self.assertEqual(self.find(ids=[])["processed"], 0)
        with self.assertRaises(ValueError):
            self.find(ids=["../outside.mp4"])

    def test_cache_and_long_keyframe_intervals(self):
        first = self.video("long", seconds=16, gop=24)
        self.video("other", "scale=288:216", seconds=16, gop=48)
        self.scan()
        initial = self.find()
        self.assertEqual(len(initial["pairs"]), 1)
        self.assertEqual(initial["cached"], 0)
        with patch("similarity.av.open", side_effect=AssertionError("unnecessary decode")):
            cached = self.find()
        self.assertEqual(cached["pairs"], initial["pairs"])
        self.assertEqual(cached["cached"], 2)
        info = first.stat()
        os.utime(first, ns=(info.st_atime_ns, info.st_mtime_ns + 10_000_000))
        self.assertEqual(self.find()["skipped"], 1)
        self.scan()
        self.assertEqual(self.find()["cached"], 1)
        first.unlink()
        self.scan()
        self.assertEqual(self.find()["pairs"], [])
        with closing(self.archive._connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM clips WHERE active=0").fetchone()[0], 1)

    def test_different_gop_and_fractional_cut(self):
        folder = self.root / "Apex Legends"
        folder.mkdir()
        source = str(folder / "source.mp4")

        def encode(name, inputs, gop):
            subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", *inputs,
                "-an", "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast",
                "-sc_threshold", "0", "-g", str(gop), str(folder / (name + ".mp4")),
            ], timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        encode("source", ["-f", "lavfi", "-i", "testsrc2=s=640x480:d=32:r=30"], 60)
        encode("wide", ["-i", source, "-vf", "scale=480:360,pad=640:360:80:0"], 90)
        encode("cut", ["-ss", "5.33", "-t", "17", "-i", source, "-vf", "scale=320:240"], 60)
        keys = self.scan()
        pairs = self.find()["pairs"]
        for name, offset in [("wide", 0), ("cut", 5.33)]:
            expected = {keys["source"], keys[name]}
            matches = [p for p in pairs if {p["a"], p["b"]} == expected]
            self.assertEqual(len(matches), 1, name)
            p = matches[0]
            stamps = {p["a"]: p["atA"], p["b"]: p["atB"]}
            self.assertAlmostEqual(stamps[keys["source"]]-stamps[keys[name]], offset, delta=.12)
            self.assertGreaterEqual(p["score"], 90)
        self.assertEqual(self.find()["cached"], 3)

    def test_exclude_exact_duplicates_and_other_games(self):
        first = self.video("main")
        first.with_name("same.mp4").write_bytes(first.read_bytes())
        self.video("other", "scale=256:192", game="Rainbow Six Siege")
        self.scan()
        self.archive.dedupe()
        result = self.find()
        self.assertEqual(result["processed"], 3)
        self.assertEqual(result["pairs"], [])

    def test_static_scene_and_bad_recording(self):
        still = "select='eq(n,0)',loop=loop=119:size=1:start=0,setpts=N/(24*TB)"
        self.video("still", still)
        self.video("still-scaled", still + ",scale=256:192")
        (self.root / "Apex Legends" / "bad.mp4").write_bytes(b"not a recording")
        self.scan()
        result = self.find()
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["processed"], 2)
        self.assertEqual(result["pairs"], [])

    def test_cancel_resumes_completed_features(self):
        self.video("one")
        self.video("two", "scale=256:192")
        self.scan()
        checks = 0

        def checkpoint():
            nonlocal checks
            if self.updates[-1][0] == 1:
                checks += 1
                if checks == 2:
                    raise RuntimeError("cancelled during decode")

        with self.assertRaisesRegex(RuntimeError, "cancelled during decode"):
            self.find(checkpoint=checkpoint)
        result = self.find()
        self.assertEqual(result["cached"], 1)
        self.assertEqual(len(result["pairs"]), 1)

    def test_result_cap_keeps_highest_scores(self):
        self.video("one")
        self.video("two", "scale=288:216")
        self.video("three", "scale=256:192")
        self.scan()
        full = self.find()
        self.assertEqual(len(full["pairs"]), 3)
        with patch("similarity._LIMIT", 2):
            capped = self.find()
        self.assertTrue(capped["truncated"])
        self.assertEqual(capped["pairs"], full["pairs"][:2])

    def test_recording_changed_during_decode_never_cached(self):
        path = self.video("first")
        self.scan()
        read = similarity._read

        def change_after_read(*args):
            frames = read(*args)
            info = path.stat()
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 10_000_000))
            return frames

        with patch("similarity._read", change_after_read):
            self.assertEqual(self.find()["skipped"], 1)
        self.scan()
        self.assertEqual(self.find()["cached"], 0)


if __name__ == "__main__":
    unittest.main()
