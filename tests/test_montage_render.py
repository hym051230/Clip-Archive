"""End-to-end FFmpeg checks using only flat colors and disposable test tones."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg
import numpy as np

from media import Media, probe_video
from montage_render import montage_duration, render_montage


def _ff(*args):
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", *map(str, args)],
        check=True, timeout=30, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def _frame(path, at):
    with av.open(str(path)) as video:
        video.seek(round(at * av.time_base))
        return next(f for f in video.decode(video=0) if f.time >= at - .001).to_ndarray(format="rgb24")


def _audio(path):
    return np.frombuffer(_ff("-i", path, "-vn", "-ac", 1, "-ar", 12000, "-f", "f32le", "-"),
                         dtype="<f4")


class MontageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        red = cls.root / "[first], 画面 20%'s.mp4"
        blue = cls.root / "portrait.mov"
        cls.tone = cls.root / "tone.wav"
        _ff("-f", "lavfi", "-i", "color=red:s=320x240:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=300:duration=2",
            "-c:v", "libx264", "-c:a", "aac", red)
        _ff("-f", "lavfi", "-i", "color=blue:s=180x320:r=25:d=2", "-c:v", "libx264", blue)
        _ff("-f", "lavfi", "-i", "sine=frequency=800:duration=0.23", cls.tone)
        cls.first = dict(path=str(red), start=.25, end=1.25, audio=0)
        cls.last = dict(path=str(blue), start=.04, end=1.04, audio=-1)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "我的合集"

    def render(self, parts, **options):
        settings = {"quality": "720", "aspect": "4:3", "name": "精彩合集", **options}
        samples = []
        output = render_montage(self.folder, parts, settings, samples.append)
        self.assertEqual(samples, sorted(samples))
        self.assertEqual((samples[0], samples[-1]), (0., 1.))
        self.assertEqual(output.parent, self.folder)
        expected = montage_duration(parts, settings)
        with av.open(str(output)) as movie:
            self.assertEqual(len(movie.streams), 2)
            video, audio = movie.streams.video[0], movie.streams.audio[0]
            self.assertEqual(video.average_rate, 60)
            self.assertEqual(video.frames, round(expected * 60))
            self.assertEqual(video.sample_aspect_ratio, 1)
            self.assertAlmostEqual(float(audio.duration * audio.time_base), expected, delta=.002)
            self.assertEqual((video.codec_context.name, audio.codec_context.name), ("h264", "aac"))
        return output

    def test_mixed_aspects_muting_and_nonreplacement(self):
        black = self.render([self.first, self.last], fit="contain")
        blurred = self.render([self.first, self.last], fit="blur", gameVolume=50)
        self.assertEqual(black.name, "精彩合集.mp4")
        self.assertEqual(blurred.name, "精彩合集 (2).mp4")
        image = _frame(black, 1.4)
        self.assertEqual(image.shape, (720, 960, 3))
        self.assertLess(image[360, 10].max(), 8)
        self.assertGreater(image[360, 480, 2], 235)
        self.assertGreater(_frame(blurred, 1.4)[360, 10, 2], 90)
        signal = _audio(black)
        self.assertGreater(signal[1200:10800].std(), .03)
        self.assertLess(signal[13200:22800].std(), .001)
        self.assertAlmostEqual(_audio(blurred).std() / signal.std(), .5, delta=.04)

    def test_fade_through_black_and_overlap(self):
        parts = [self.first, self.last]
        faded = self.render(parts, transition="fade", fit="cover")
        self.assertLess(_frame(faded, 1.)[360, 480].max(), 12)
        self.assertGreater(_frame(faded, 1.5)[360, 10, 2], 220)
        mixed = self.render(parts, transition="crossfade", fit="cover")
        self.assertEqual(montage_duration(parts, {"transition": "crossfade"}), 1.65)
        pixel = _frame(mixed, .825)[360, 480]
        self.assertGreater(min(pixel[0], pixel[2]), 80)
        self.assertLess(pixel[1], 20)

    def test_literal_title_watermark_and_looped_local_audio(self):
        settings = dict(intro="高光 %{n}: [a]'; 黑白", watermark="往事却寻",
                        music=str(self.tone), gameVolume=0, musicVolume=65)
        result = self.render([self.first], **settings)
        self.assertEqual(montage_duration([self.first], settings), 3.)
        self.assertGreater(_frame(result, 1.)[300:420].min(axis=2).max(), 185)
        self.assertGreater(_frame(result, 2.6)[650:, 720:].min(axis=2).max(), 175)
        signal = _audio(result)
        self.assertGreater(signal[22500:25500].std(), .02)
        self.assertLess(signal[-900:].std(), signal[3000:7000].std() * .2)
        crosses = np.count_nonzero((signal[25499:30299] <= 0) & (signal[25500:30300] > 0))
        self.assertAlmostEqual(crosses / .4, 800, delta=16)

    def test_short_segments_across_batch_boundary(self):
        parts = [dict([self.first, self.last][i % 2], start=0., end=.18 + i*.025) for i in range(7)]
        result = self.render(parts, transition="crossfade", aspect="9:16", gameVolume=0)
        self.assertEqual(_frame(result, 0).shape, (1280, 720, 3))
        self.assertLess(_audio(result).std(), .0001)
        self.assertEqual(list(self.folder.iterdir()), [result])

    def test_source_display_ratio_includes_rotation_and_pixel_aspect(self):
        source, turned = self.root / "sample.mov", self.root / "turned.mov"
        _ff("-i", self.first["path"], "-vf", "setsar=4/3", "-c:v", "libx264", source)
        _ff("-display_rotation", 90, "-i", source, "-c", "copy", turned)
        self.assertAlmostEqual(probe_video(str(source))[0], 16/9)
        self.assertAlmostEqual(probe_video(str(turned))[0], 9/16)
        result = self.render([dict(self.first, path=str(turned))], aspect="source")
        self.assertEqual(_frame(result, .5).shape, (1280, 720, 3))

    def test_single_clip_export_with_separate_intervals(self):
        settings = dict(game="r6", path=self.first["path"], mtime=1, size=1, duration=2)
        result = Media(self.folder).export(settings, .2, 1.7, 10, lambda _: None,
                                           aspect="9:16", fit="blur",
                                           ranges=[dict(start=.2, end=.6), dict(start=1.3, end=1.7)])
        self.assertEqual(_frame(result, .3).shape, (1920, 1080, 3))
        self.assertAlmostEqual(len(_audio(result))/12000, .8, delta=.03)

    def test_reject_external_sources_and_clean_failed_export(self):
        for option in (dict(music="https://invalid.example/file"), dict(name="../outside"),
                       dict(gameVolume=150), dict(fit="stretch"), dict(transition="invalid")):
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.render([self.first], **option)
        with patch("acceleration.subprocess.Popen", side_effect=OSError), self.assertRaises(OSError):
            self.render([self.first], intro="临时片头")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_cancel_during_intermediate_render_cleans_work_directory(self):
        samples = []
        settings = dict(quality="720", encoder="cpu", intro="取消测试")
        with patch("acceleration._probe", side_effect=AssertionError), self.assertRaises(InterruptedError):
            render_montage(self.folder, [self.last] * 7, settings, samples.append, cancel=lambda: any(samples))
        self.assertTrue(any(samples))
        self.assertNotIn(1., samples)
        self.assertEqual(list(self.folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
