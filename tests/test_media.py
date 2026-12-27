"""Exercise real FFmpeg with short, disposable clips; no user library required."""

from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import imageio_ffmpeg

from media import Media


def ffmpeg(*args):
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", *args],
        check=True, stdout=subprocess.PIPE, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def clip_for(path):
    stat = path.stat()
    return dict(id="abc", path=str(path), size=stat.st_size, mtime=stat.st_mtime,
                duration=3, game="apex", title='测试 / clip : "1"')


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.video = Path(cls.directory.name) / "录像 01.mp4"
        ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
            "-map", "0:v", "-map", "1:a", "-map", "2:a",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(cls.video),
        )

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.media = Media(self.root)
        self.clip = clip_for(self.video)

    def test_thumbnail_concurrent_cache_and_invalidation(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            covers = list(pool.map(self.media.thumbnail, [self.clip] * 4))
        self.assertEqual(len(set(covers)), 1)
        self.assertTrue(covers[0].read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertEqual(list(self.media.cache.iterdir()), [covers[0]])
        changed = dict(self.clip, mtime=self.clip["mtime"] + 100)
        self.assertNotEqual(covers[0], self.media.thumbnail(changed))

    def test_existing_medal_thumbnail(self):
        source = self.root / "Medal" / "Clips" / "Apex Legends" / self.video.name
        source.parent.mkdir(parents=True)
        shutil.copy(self.video, source)
        cover = self.root / "Medal" / "Thumbnails" / (source.stem + ".jpg")
        cover.parent.mkdir()
        shutil.copy(self.media.thumbnail(self.clip), cover)
        self.assertEqual(self.media.thumbnail(clip_for(source)), cover)
        poster = self.media.poster(clip_for(source))
        self.assertEqual(poster.parent, self.media.posters)
        self.assertTrue(poster.read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertNotEqual(poster.read_bytes(), cover.read_bytes())
        self.assertEqual(poster, self.media.poster(clip_for(source)))

    def test_trim_export_and_selected_sound(self):
        self.assertEqual(len(self.media.tracks(self.clip)), 2)
        progress = []
        before = self.video.read_bytes()
        result = self.media.export(self.clip, 0.5, 2, 10, progress.append, audio_stream=1)
        self.assertEqual(before, self.video.read_bytes())
        self.assertEqual(result.parent, self.media.exports)
        self.assertLessEqual(result.stat().st_size, 10_000_000)
        self.assertEqual(progress, sorted(progress))
        self.assertEqual((progress[0], progress[-1]), (0.0, 1.0))
        frames = imageio_ffmpeg.read_frames(str(result))
        try:
            metadata = next(frames)
            self.assertEqual(metadata["codec"], "h264")
            self.assertAlmostEqual(metadata["duration"], 1.5, delta=0.08)
        finally:
            frames.close()
        tracks = self.media.tracks(clip_for(result))
        self.assertEqual(len(tracks), 1)
        self.assertIn("AAC", tracks[0])
        sound = ffmpeg("-i", str(result), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-")
        samples = array("h", sound)
        crossings = sum(a < 0 <= b for a, b in zip(samples, samples[1:]))
        self.assertAlmostEqual(crossings * 8000 / len(samples), 880, delta=30)

    def test_mute_no_audio_source_and_unique_outputs(self):
        mute = self.media.export(self.clip, 0, None, 25, lambda p: None, audio_stream=-1)
        silent = clip_for(mute)
        self.assertEqual(self.media.tracks(silent), [])
        second = self.media.export(silent, 0, None, 25, lambda p: None)
        self.assertNotEqual(mute, second)
        self.assertEqual(self.media.tracks(clip_for(second)), [])

    def test_validation(self):
        for start, end, limit, stream in (
            (0, 1, 9, 0), (-1, 1, 10, 0), (3, 2, 10, 0), (1, 4, 10, 0),
            (0, float("nan"), 10, 0), (0, 1, 10, 2), (0, 1, 10, -2),
        ):
            with self.subTest(start=start, end=end, limit=limit, stream=stream):
                with self.assertRaises(ValueError):
                    self.media.export(self.clip, start, end, limit, lambda p: None, stream)
        with self.assertRaises(ValueError):
            self.media.export(dict(self.clip, duration=3600), 0, 3600, 10, lambda p: None)
        self.assertEqual(list(self.media.exports.iterdir()), [])

    def test_oversize_retry_and_clean_failure(self):
        def oversized(command, seconds, progress):
            with Path(command[-1]).open("wb") as file:
                file.truncate(10_000_001)
            progress(1.0)

        with patch("media._encode", side_effect=oversized) as encode:
            with self.assertRaises(RuntimeError):
                self.media.export(self.clip, 0, 2, 10, lambda p: None)
            self.assertEqual(encode.call_count, 2)
            commands = [call.args[0] for call in encode.call_args_list]
            rates = [int(cmd[cmd.index("-maxrate") + 1][:-1]) for cmd in commands]
            self.assertLess(rates[1], rates[0])
        self.assertEqual(list(self.media.exports.iterdir()), [])
