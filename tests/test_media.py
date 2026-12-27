"""Exercise real FFmpeg with short, disposable clips; no user library required."""

from array import array
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg
import numpy as np

import acceleration
from media import Media, export_stem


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


def pcm(path):
    raw = ffmpeg("-i", str(path), "-vn", "-ac", "1", "-ar", "12000", "-f", "f32le", "-")
    return np.frombuffer(raw, dtype="<f4")


class ExportNames(unittest.TestCase):
    def test_recorder_dates_and_selection_override(self):
        clip = dict(game="apex", title="Apex Legends · edited title", kills=5, export_kills=3,
                    character="Axle", rank="钻石", mtime=datetime(2025, 8, 1, 9).timestamp(),
                    path="Apex Legends_12-01-2024_08-58-38-0_1.mp4")
        self.assertEqual(export_stem(clip), "Apex-3K-Axle-钻石-2024-12-01")
        self.assertEqual(export_stem(dict(clip, export_kills=None)), "Apex-Axle-钻石-2024-12-01")
        self.assertEqual(export_stem(dict(clip, export_kills=0)), "Apex-0K-Axle-钻石-2024-12-01")
        r6 = dict(game="r6", kills=2, title="🔥 2K - Nøkk - Villa", character="Nøkk",
                  rank="钻石", path="MedalTVRainbowSixSiege20240526182307000.mp4")
        self.assertEqual(export_stem(r6), "R6-2K-Nøkk-2024-05-26")

    def test_optional_fields_and_local_mtime(self):
        clip = dict(game="r6", mtime=datetime(2024, 2, 29, 0, 1).timestamp(),
                    path="R6.mp4", title="私人标题", character="unknown", kills=None)
        self.assertEqual(export_stem(clip), "R6-2024-02-29")
        bad_date = dict(clip, path="MedalTVRainbowSixSiege20240230182307000.mp4")
        self.assertEqual(export_stem(bad_date), "R6-2024-02-29")
        self.assertEqual(export_stem(dict(clip, kills=True, mtime=float("inf"))), "R6")
        self.assertEqual(export_stem(dict(game="apex", rank="未识别", character="Mad Maggie")),
                         "Apex-Mad Maggie")

    def test_unsafe_or_long_fields(self):
        clip = dict(game="apex", character='..\\/🔥Ash\x00:*?"<>|..', rank="💎  钻石   II ")
        self.assertEqual(export_stem(clip), "Apex-Ash-钻石 II")
        stem = export_stem(dict(clip, character="字" * 300, rank="名" * 300))
        self.assertLess(len((stem + " (123).mp4").encode()), 255)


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
        self.addCleanup(self.media.close)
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

    def test_mix_stem_levels_and_mute_on_single_and_joined_exports(self):
        # Stems are a pair of distinct tones. A disabled mic must contribute
        # no samples, including after a join or loudness normalization.
        cuts = [dict(start=.25, end=.75), dict(start=2, end=2.5)]
        for ranges in (None, cuts):
            for levels in ([80, 40], [0, 100], [100, 0], [0, 0]):
                with self.subTest(joined=bool(ranges), levels=levels):
                    out = self.media.export(self.clip, 0, 3, 10, lambda _: None, 0, mix=levels,
                                            normalize=bool(ranges), ranges=ranges, encoder="cpu")
                    if not any(levels):
                        self.assertEqual(self.media.tracks(clip_for(out)), [])
                        continue
                    audio = pcm(out)
                    self.assertAlmostEqual(len(audio)/12000, 1 if ranges else 3, delta=.04)
                    spectrum = abs(np.fft.rfft(audio[1200:10800]))
                    bins = spectrum[[352, 704]]  # 0.8 s of 440 Hz and 880 Hz
                    np.testing.assert_allclose(bins / bins.max(), np.array(levels) / max(levels), atol=.07)
        for levels in ([100], [10, 100, 20], [True, 50], [0, 151], [-1, 100], "100", [1.0, 1]):
            with self.assertRaises(ValueError):
                self.media.export(self.clip, 0, 1, 10, lambda _: None, 0, mix=levels)
        with self.assertRaises(ValueError):
            self.media.export(self.clip, 0, 1, 10, lambda _: None, -1, mix=[100, 0])

    def test_optional_source_fps_and_joined_audio_timing(self):
        source = self.root / "120fps.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x120:r=120:d=3",
               "-i", str(self.video), "-map", "0:v:0", "-map", "1:a", "-c:v", "libx264",
               "-preset", "ultrafast", "-c:a", "copy", str(source))
        clip = dict(clip_for(source), source="NVIDIA")
        with self.assertRaises(ValueError):
            self.media.export(clip, 0, 1, 10, lambda _: None, source_fps="true")
        cuts = [dict(start=.5, end=1), dict(start=2, end=2.5)]
        for preserve in (False, True):
            for ranges in (None, cuts):
                out = self.media.export(clip, 0, 3, 10, lambda _: None, ranges=ranges,
                                        encoder="cpu", mix=[100, 55], source_fps=preserve)
                seconds = 1 if ranges else 3
                with av.open(str(out)) as file:
                    stream = file.streams.video[0]
                    self.assertEqual(stream.frames, seconds * (120 if preserve else 60))
                    if preserve:
                        self.assertEqual(stream.average_rate, 120)
                    self.assertAlmostEqual(float(stream.duration * stream.time_base), seconds, delta=.02)
                self.assertAlmostEqual(len(pcm(out)) / 12000, seconds, delta=.03)

    def test_private_compatibility_playback_and_cleanup(self):
        self.assertEqual(self.media.playback(self.clip, paused=True)["state"], "paused")
        self.assertEqual(self.media.playback(dict(self.clip, duration=99999))["state"], "error")
        with self.assertRaises(FileNotFoundError):
            self.media.compatible(self.clip)
        self.assertFalse(self.media.playback_busy())
        original = self.video.read_bytes()
        self.assertEqual(self.media.playback(self.clip)["state"], "running")
        deadline = time.monotonic() + 10
        while self.media.playback_busy() and time.monotonic() < deadline:
            time.sleep(.03)
        self.assertEqual(self.media.playback(self.clip)["state"], "ready")
        preview = self.media.compatible(self.clip)
        self.assertNotEqual(preview.parent, self.media.exports)
        self.assertEqual(self.video.read_bytes(), original)
        with av.open(str(preview)) as file:
            self.assertEqual(file.streams.video[0].codec_context.name, "h264")
            self.assertEqual(len(file.streams.audio), 1)
            self.assertAlmostEqual(file.duration / av.time_base, 3, delta=.05)
        with self.assertRaises(FileNotFoundError):
            self.media.compatible(dict(self.clip, mtime=self.clip["mtime"] + 1))
        self.media.close()
        self.assertFalse(preview.exists())
        self.assertEqual(self.media.playback(self.clip)["state"], "error")

    def test_concurrent_playback_requests_share_work_and_cancel(self):
        started = threading.Event()

        def block(command, seconds, progress, *, cancel):
            started.set()
            for _ in range(500):
                acceleration.check_cancel(cancel)
                time.sleep(.01)
            raise AssertionError("worker did not stop")

        with patch("acceleration.encode", side_effect=block) as encode:
            self.assertEqual(self.media.playback(self.clip)["state"], "running")
            self.assertTrue(started.wait(2))
            self.assertEqual(self.media.playback(self.clip)["state"], "running")
            self.assertEqual(self.media.playback(dict(self.clip, mtime=0))["state"], "busy")
            self.media.close()
            self.assertFalse(self.media.playback_busy())
            self.assertEqual(encode.call_count, 1)
            self.assertFalse(Path(encode.call_args.args[0][-1]).parent.exists())

    def test_10bit_hevc_and_av1_compatibility_proxies(self):
        # Tiny, generated footage exercises the bundled decoders even on a
        # PC with no GPU or Windows codec extension installed.
        prior = None
        for codec, args in [
            ("libx265", ["-preset", "ultrafast", "-x265-params", "pools=1:log-level=error"]),
            ("libaom-av1", ["-cpu-used", "8", "-row-mt", "1"]),
        ]:
            source = self.root / (codec + ".mp4")
            ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x120:r=12:d=1",
                   "-pix_fmt", "yuv420p10le", "-an", "-c:v", codec, "-threads", "2", *args, str(source))
            clip = dict(clip_for(source), duration=1, source="NVIDIA")
            self.assertEqual(self.media.playback(clip)["state"], "running")
            deadline = time.monotonic() + 10
            while self.media.playback_busy() and time.monotonic() < deadline:
                time.sleep(.03)
            self.assertEqual(self.media.playback(clip)["state"], "ready")
            preview = self.media.compatible(clip)
            if prior:
                self.assertFalse(prior.exists())
            prior = preview
            with av.open(str(preview)) as file:
                stream = file.streams.video[0]
                self.assertEqual(stream.codec_context.name, "h264")
                self.assertEqual(stream.codec_context.format.name, "yuv420p")
                self.assertEqual(stream.frames, 12)
                self.assertEqual(len(file.streams.audio), 0)
                self.assertEqual((stream.codec_context.width, stream.codec_context.height), (160, 120))

    def test_concurrent_exports_never_replace_existing_cuts(self):
        clip = dict(self.clip, character="Ash", kills=3, game="r6",
                    mtime=datetime(2024, 3, 8, 10).timestamp())
        original = self.media.exports / "R6-3K-Ash-2024-03-08.mp4"
        original.write_bytes(b"keep")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda t: self.media.export(clip, t, t+.5, 10, lambda p: None, -1), [0, 1],
            ))
        self.assertEqual(original.read_bytes(), b"keep")
        self.assertEqual({p.name for p in results},
                         {"R6-3K-Ash-2024-03-08 (2).mp4", "R6-3K-Ash-2024-03-08 (3).mp4"})
        self.assertNotEqual(results[0].read_bytes(), results[1].read_bytes())
        self.assertCountEqual(self.media.exports.iterdir(), [original, *results])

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
        def oversized(command, seconds, progress, **kwargs):
            with Path(command[-1]).open("wb") as file:
                file.truncate(10_000_001)
            progress(1.0)

        with patch("acceleration.encode", side_effect=oversized) as encode:
            with self.assertRaises(RuntimeError):
                self.media.export(self.clip, 0, 2, 10, lambda p: None)
            self.assertEqual(encode.call_count, 2)
            commands = [call.args[0] for call in encode.call_args_list]
            rates = [int(cmd[cmd.index("-maxrate") + 1][:-1]) for cmd in commands]
            self.assertLess(rates[1], rates[0])
            self.assertIn("libx264", commands[1])
        self.assertEqual(list(self.media.exports.iterdir()), [])

    def test_hardware_failure_retries_cpu_without_overwrite_or_progress_reset(self):
        actual = acceleration.encode
        progress = []

        def encode(command, seconds, report, **kwargs):
            if "h264_qsv" in command:
                Path(command[-1]).write_bytes(b"partial data")
                report(.8)
                raise acceleration.EncodingError("busy driver")
            self.assertIn("libx264", command)
            actual(command, seconds, report, **kwargs)

        with patch("acceleration._probe", return_value=True), patch("acceleration.encode", side_effect=encode) as run:
            result = self.media.export(self.clip, 0, 1, 10, progress.append, encoder="qsv")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(list(self.media.exports.iterdir()), [result])
        self.assertEqual(progress, sorted(progress))
        self.assertGreater(pcm(result).size, 11000)

    def test_cancel_during_export_never_publishes_a_partial_clip(self):
        progress = []
        with self.assertRaises(InterruptedError):
            self.media.export(self.clip, 0, 1, 10, progress.append, encoder="cpu",
                              cancel=lambda: any(progress))
        self.assertTrue(any(progress))
        self.assertNotIn(1., progress)
        self.assertEqual(list(self.media.exports.iterdir()), [])

    def test_join_cuts_and_sync_selected_audio(self):
        # Black / gray / white with pitch changes at the same two transitions.
        # Drop all of the middle second, including its unrelated sound.
        source = self.root / "three.mp4"
        ffmpeg(
            "-f", "lavfi", "-i", "color=black:s=160x90:r=30:d=3,"
            "drawbox=color=gray:t=fill:enable='gte(t,1)',drawbox=color=white:t=fill:enable='gte(t,2)'",
            "-f", "lavfi", "-i", "sine=frequency=120:duration=3",
            "-f", "lavfi", "-i", "aevalsrc='0.15*sin(2*PI*t*if(lt(t,1),440,if(lt(t,2),640,880)))':d=3",
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-c:a", "aac",
            "-metadata:s:a:0", "handler_name=Mic (personal device)",
            "-metadata:s:a:1", "handler_name=Game Audio", str(source),
        )
        before = source.read_bytes()
        clip = clip_for(source)
        options = self.media.audio_options(clip)
        self.assertNotIn("personal device", str(options))
        self.assertEqual([o["index"] for o in options if o["recommended"]], [1])
        self.assertIn("麦克风", options[0]["label"])
        sections = [{"start": .2, "end": .9}, {"start": 2.1, "end": 2.9}]
        for normalize in [True, False]:
            progress = []
            result = self.media.export(clip, .1, 3, 10, progress.append, 1,
                                       normalize=normalize, ranges=sections)
            self.assertEqual(progress, sorted(progress))
            self.assertEqual((progress[0], progress[-1]), (0, 1))
            self.assertLessEqual(result.stat().st_size, 10_000_000)
            self.assertEqual(len(self.media.tracks(clip_for(result))), 1)
            frames = ffmpeg("-i", str(result), "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-")
            self.assertAlmostEqual(len(frames) / 30, 1.5, delta=.04)
            self.assertTrue(all(v < 30 for v in frames[:21]))
            self.assertTrue(all(v > 225 for v in frames[21:]))
            signal = pcm(result)
            self.assertAlmostEqual(len(signal) / 12000, 1.5, delta=.04)
            for start, end, hz in ((.04, .68, 440), (.72, 1.46, 880)):
                part = signal[round(start * 12000):round(end * 12000)]
                crossings = np.count_nonzero((part[:-1] < 0) & (part[1:] >= 0))
                self.assertAlmostEqual(crossings / (end - start), hz, delta=8)
            self.assertGreater(np.std(signal[8100:8700]), .02)
        self.assertEqual(before, source.read_bytes())

    def test_joined_mute_and_source_without_audio(self):
        sections = [{"start": 0, "end": .5}, {"start": 2.5, "end": 3}]
        muted = self.media.export(self.clip, 0, 3, 10, lambda _: None, -1,
                                  normalize=True, ranges=sections)
        self.assertEqual(self.media.audio_options(clip_for(muted)), [])
        silent = dict(clip_for(muted), duration=1)
        joined = self.media.export(silent, 0, 1, 10, lambda _: None, normalize=True,
                                   ranges=[{"start": .1, "end": .4}, {"start": .6, "end": .9}])
        self.assertEqual(self.media.tracks(clip_for(joined)), [])
        frames = ffmpeg("-i", str(joined), "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-")
        self.assertAlmostEqual(len(frames) / 30, .6, delta=.04)

    def test_many_off_grid_intervals_do_not_insert_silence(self):
        parts = [dict(start=i*.18 + .014, end=i*.18 + .119) for i in range(16)]
        output = self.media.export(self.clip, 0, 3, 10, lambda _: None, 1, ranges=parts)
        samples = pcm(output)
        self.assertAlmostEqual(len(samples) / 12000, .105 * len(parts), delta=.025)
        # A stereo sine should not contain any silent 4 ms windows at the joins.
        for i in range(48, len(samples) - 240, 48):
            self.assertGreater(np.std(samples[i:i+48]), .015)
        with self.assertRaises(ValueError):
            self.media.export(self.clip, 0, 3, 10, lambda _: None,
                              ranges=parts + [{"start": 2.85, "end": 3}])

    def test_normalization_quiet_and_loud(self):
        source = self.root / "levels.mp4"
        ffmpeg("-i", str(self.video), "-filter_complex", "[0:a:0]volume=0.08[quiet];[0:a:0]volume=2[loud]",
               "-map", "0:v", "-map", "[quiet]", "-map", "[loud]", "-c:v", "copy", "-c:a", "aac",
               str(source))
        clip = clip_for(source)
        for normalize in (False, True):
            levels = []
            for index in (0, 1):
                out = self.media.export(clip, 0, 3, 10, lambda _: None, index, normalize=normalize)
                samples = pcm(out)
                self.assertAlmostEqual(len(samples) / 12000, 3, delta=.04)
                self.assertLess(float(np.max(np.abs(samples))), 1.)
                levels.append(20 * np.log10(float(np.std(samples))))
            if normalize:
                self.assertLess(abs(levels[1] - levels[0]), 2)
                self.assertGreater(min(levels), -24)
            else:
                self.assertGreater(levels[1] - levels[0], 22)

    def test_anonymous_medal_stems_and_silent_placeholders(self):
        source = self.root / "multi.mp4"
        ffmpeg(
            "-i", str(self.video), "-f", "lavfi", "-i",
            "aevalsrc=0.2*sin(2*PI*330*t)|0.2*sin(2*PI*550*t):s=48000:d=3",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=3",
            "-filter_complex", "[1:a][0:a:0]amix=inputs=2[mix]",
            "-map", "0:v", "-map", "[mix]", "-map", "1:a", "-map", "2:a",
            "-map", "0:a:0", "-c:v", "copy", "-c:a", "aac", str(source),
        )
        clip = dict(clip_for(source), source="Medal")
        options = self.media.audio_options(clip)
        self.assertEqual([o["index"] for o in options if o["recommended"]], [1])
        for option, role in zip(options, ("混音", "疑似游戏", "静音", "疑似语音")):
            self.assertIn(role, option["label"])
            self.assertTrue(option["reason"])
        self.assertFalse(any(o["recommended"] for o in self.media.audio_options(self.clip)))

    def test_reject_invalid_intervals(self):
        for sections in [
            [], {}, [None], [{"start": True, "end": 2}], [{"start": 1, "end": float("nan")}],
            [{"start": 0, "end": 1}], [{"start": 1, "end": 2.5}], [{"start": 1, "end": 1.01}],
            [{"start": 1, "end": 1.5}, {"start": .5, "end": 1}],
            [{"start": .5, "end": 1.5}, {"start": 1, "end": 2}],
        ]:
            with self.subTest(sections=sections), self.assertRaises(ValueError):
                self.media.export(self.clip, .5, 2, 10, lambda _: None, ranges=sections)
        with self.assertRaises(ValueError):
            self.media.export(self.clip, 0, 3, 10, lambda _: None, normalize=1)
        self.assertEqual(list(self.media.exports.iterdir()), [])
