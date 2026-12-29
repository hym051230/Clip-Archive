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
from montage import produce
from montage_render import _timeline, montage_duration, render_montage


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

    def test_montage_applies_each_recorders_audio_preferences(self):
        movie = self.folder.parent / "multi.mp4"
        _ff("-i", self.first["path"], "-f", "lavfi", "-i", "sine=frequency=800:duration=2",
            "-map", "0:v:0", "-map", "0:a:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", movie)
        media = Media(self.folder)
        self.addCleanup(media.close)
        profiles = {"Medal": dict(mode="first", levels=[100, 0]),
                    "Outplayed": dict(mode="custom", levels=[0, 100]),
                    "NVIDIA": dict(mode="mute", levels=[100, 0])}
        media.audio_profiles.configure(dict(profiles=profiles))
        clips = {name: dict(path=str(movie), source=name, mtime=movie.stat().st_mtime,
                            size=movie.stat().st_size, duration=2) for name in profiles}
        parts = [dict(path=str(movie), id=name, start=0, end=1) for name in clips]
        settings = dict(gameVolume=100, quality="720", aspect="4:3", name="mix")
        sound = _audio(produce(media, clips, parts, settings, lambda _: None))
        for i, freq in enumerate([300, 800]):
            chunk = sound[i * 12000 + 1200:i * 12000 + 10800]
            self.assertAlmostEqual(abs(np.fft.rfft(chunk)).argmax() / .8, freq, delta=4)
        self.assertLess(np.std(sound[25200:34600]), .001)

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

    def test_long_reel_streams_multiple_batches_in_order(self):
        parts = [dict((self.first, self.last)[i % 2], start=0., end=.15) for i in range(26)]
        result = self.render(parts, transition="cut", preview=True)
        for i in (0, 5, 19, 24, 25):
            self.assertGreater(_frame(result, i * .15 + .05)[180, 240, 2 * (i % 2)], 210)

    def test_short_segments_across_batch_boundary(self):
        parts = [dict([self.first, self.last][i % 2], start=0., end=.18 + i*.025) for i in range(7)]
        result = self.render(parts, transition="crossfade", aspect="9:16", gameVolume=0)
        self.assertEqual(_frame(result, 0).shape, (1280, 720, 3))
        self.assertLess(_audio(result).std(), .0001)
        self.assertEqual(list(self.folder.iterdir()), [result])

    def test_speed_preserves_pitch_and_local_gain_multiplies_master(self):
        source = self.root / "timed.mp4"
        _ff("-f", "lavfi", "-i", "color=red:s=320x240:r=120:d=1,"
            "drawbox=c=blue:t=fill:enable='gte(t,0.5)'",
            "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
            "-c:v", "libx264", "-c:a", "aac", source)
        base = dict(path=str(source), start=.25, end=.75)
        parts = [dict(base, speed=.25), dict(base, speed=.5, volume=50),
                 dict(base, speed=2, volume=0)]
        output = self.render(parts, preview=True, encoder="cpu", gameVolume=50)
        self.assertEqual(montage_duration(parts, {}), 3.25)
        # The red-to-blue change stays halfway through each retimed selection.
        for before, after in [(.9, 1.1), (2.4, 2.6), (3.05, 3.2)]:
            self.assertGreater(_frame(output, before)[180, 240, 0], 225)
            self.assertGreater(_frame(output, after)[180, 240, 2], 225)
        signal = _audio(output)
        slow, half = signal[4800:9600], signal[27000:31800]
        for window in (slow, half):
            crosses = np.count_nonzero((window[:-1] <= 0) & (window[1:] > 0))
            self.assertAlmostEqual(crosses / .4, 300, delta=8)
        self.assertAlmostEqual(slow.std(), .044, delta=.006)
        self.assertAlmostEqual(half.std() / slow.std(), .5, delta=.05)
        self.assertLess(signal[36500:38500].std(), .001)

    def test_mixed_incoming_transitions_across_three_batches(self):
        styles = ("cut", "fade", "crossfade", "cut", "circleopen", "wipeleft",
                  "slideright", "fadeblack", "fadewhite", "cut", "fade")
        parts = []
        for i, style in enumerate(styles):
            speed = (.25, .5, .75, 1, 1.5, 2)[i % 6]
            parts.append(dict([self.first, self.last][i % 2], start=.1, end=.1 + speed * .6,
                              speed=speed, transition=style))
        options = dict(preview=True, encoder="cpu", transitionMs=200, fit="cover")
        self.assertEqual(_timeline(parts, options),
                         ([36] * 11, [0, 12, 0, 12, 12, 12, 12, 12, 0, 0], 324))
        output = self.render(parts, **options)
        # Test visible template differences, including joins at frames 144 and 288.
        circle = _frame(output, 126/60)
        self.assertGreater(circle[180, 240, 0], 200)
        self.assertGreater(circle[10, 10, 2], 200)
        wipe = _frame(output, 150/60)
        self.assertGreater(wipe[180, 30, 0], 220)
        self.assertGreater(wipe[180, 440, 2], 220)
        self.assertLess(_frame(output, 198/60)[180, 240].max(), 105)
        self.assertGreater(_frame(output, 222/60)[180, 240].min(), 155)
        self.assertLess(_frame(output, 288/60)[180, 240].max(), 15)
        self.assertAlmostEqual(float(_frame(output, 294/60)[180, 240, 0]), 127, delta=12)
        signal = _audio(output)
        self.assertLess(signal[260*200:275*200].std(), .001)
        self.assertGreater(signal[302*200:318*200].std(), .05)
        self.assertEqual(list(self.folder.iterdir()), [output])

    def test_two_adjacent_overlays_respect_intro_bounds_aspect_and_mute(self):
        portrait = dict(self.last, width=50, corner="tl", at=1.5)
        landscape = dict(self.first, width=40, corner="br", at=2.5)
        output = self.render([self.first, self.last], preview=True, fit="cover", encoder="cpu",
                             intro="Intro", overlays=[landscape, portrait])
        self.assertEqual(_frame(output, 0).shape, (360, 480, 3))
        self.assertLess(_frame(output, 89/60)[20, 20, 2], 100)
        self.assertGreater(_frame(output, 90/60)[20, 20, 2], 220)
        # Tall insert constrained by height. Padding is visible on all four sides.
        frame = _frame(output, 149/60)
        y, x = np.nonzero(frame[:, :, 2] > 200)
        self.assertAlmostEqual((x.max()-x.min()+1)/(y.max()-y.min()+1), 9/16, delta=.02)
        self.assertGreater(min(x.min(), y.min(), 359-y.max()), 4)
        self.assertGreater(_frame(output, 150/60)[20, 20, 0], 225)
        self.assertGreater(_frame(output, 209/60)[-30, -30, 0], 225)
        self.assertGreater(_frame(output, 210/60)[-30, -30, 2], 225)
        # The second insert has a tone. Its silent main track must remain silent.
        self.assertLess(_audio(output)[37000:41000].std(), .001)

    def test_cut_after_short_overlap_preserves_last_frame_and_audio_clock(self):
        # When a transition ends on a three-frame clip, the following concat
        # can report its last PTS as EOF and lose a frame during CFR conversion.
        parts = [
            dict(self.first, start=.005, end=.405, speed=.75),
            dict(self.last, start=.005, end=.105, speed=2, transition="fadeblack"),
            dict(self.first, start=.005, end=.415, speed=.5, transition="cut"),
        ]
        options = dict(preview=True, encoder="cpu", intro="Opening", transitionMs=1000,
                       music=str(self.tone), musicAt=.7, musicStart=.1)
        self.assertEqual(_timeline(parts, options), ([32, 3, 49], [1, 0], 203))
        output = self.render(parts, **options)
        self.assertGreater(_frame(output, 202/60)[180, 240, 0], 220)

    def test_offset_audio_first_plays_tail_then_loops_whole_track(self):
        bed = self.root / "pulses.wav"
        _ff("-f", "lavfi", "-i", "sine=frequency=500:duration=0.3",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.3",
            "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", "-ar", 48000, bed)
        output = self.render([dict(self.last, speed=.25)], preview=True, aspect="9:16",
                             encoder="cpu", overlays=[dict(self.first, at=0, width=40, corner="tr")],
                             music=str(bed), musicAt=.3, musicStart=.3, musicVolume=100)
        image = _frame(output, .15)
        self.assertEqual(image.shape, (640, 360, 3))
        self.assertGreater(image[35, -30, 0], 225)
        signal = _audio(output)
        # First 300 ms are delayed, followed by 300 ms of silence from the tail.
        for i in range(10):
            level = signal[3600*i+500:3600*i+3000].std()
            if i and i % 2 == 0:
                self.assertGreater(level, .05)
            else:
                self.assertLess(level, .001)
        self.assertLess(signal[-850:].std(), .012)

    def test_studio_validates_before_running_ffmpeg(self):
        pip = dict(self.last, width=35, corner="tl", at=0)
        invalid = [
            (dict(speed=True), {}), (dict(speed=1.2), {}), (dict(transition="unsafe"), {}),
            (dict(volume=-1), {}), (dict(speed=.25, start=0, end=226), {}),
            ({}, dict(transitionMs=149)), ({}, dict(transitionMs=1001)),
            ({}, dict(overlays=[pip, pip])), ({}, dict(overlays=[pip]*7)),
            ({}, dict(overlays=[dict(pip, at=.2)])), ({}, dict(overlays=[dict(pip, width=60)])),
            ({}, dict(overlays=[dict(pip, path="https://invalid.example/video")])),
            ({}, dict(music=str(self.tone), musicAt=1)),
            ({}, dict(music=str(self.tone), musicStart=-1)),
        ]
        with patch("acceleration.encode", side_effect=AssertionError):
            for part, opts in invalid:
                with self.subTest(part=part, opts=opts), self.assertRaises(ValueError):
                    self.render([dict(self.first, **part)], encoder="cpu", **opts)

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
