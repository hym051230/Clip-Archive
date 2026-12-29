"""Studio 3.0 audio tests. All signals and media are synthetic and temporary."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import av
import imageio_ffmpeg
import numpy as np

from montage_render import render_montage
from workbench import validate, route


KEY = "a" * 24


def desk(levels, **options):
    entry = dict(levels=levels, mic=1, denoise=True)
    return dict({"level": False, "duck": False, "limit": True, "clips": {KEY: entry}}, **options)


def ff(*args):
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", *map(str, args)],
        check=True, timeout=25, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def strength(samples, freq, at, duration=.25):
    section = samples[round(at * 12000):round((at + duration) * 12000)]
    return abs(np.fft.rfft(section)[round(freq * duration)]) / len(section)


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.base = Path(scratch.name)
        cls.recording = cls.base / "two.mp4"
        cls.track = cls.base / "test-signal.wav"
        ff("-f", "lavfi", "-i", "color=black:s=320x240:r=30:d=3",
           "-f", "lavfi", "-i", "sine=frequency=400:sample_rate=48000:duration=3",
           "-f", "lavfi", "-i", "sine=frequency=800:sample_rate=48000:duration=3",
           "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-c:a", "aac",
           cls.recording)
        ff("-f", "lavfi", "-i", "sine=frequency=1200:sample_rate=48000:duration=3", cls.track)

    def render(self, mix, parts=None, **options):
        settings = dict(preview=True, encoder="cpu", name="studio", audioDesk=mix, **options)
        parts = parts or [dict(id=KEY, path=self.recording, start=0, end=2.5)]
        file = render_montage(self.base, parts, settings, lambda _: None)
        with av.open(str(file)) as out:
            audio = out.streams.audio[0]
            self.assertAlmostEqual(float(audio.duration * audio.time_base),
                                   out.streams.video[0].frames / 60, delta=.003)
        return np.frombuffer(ff("-i", file, "-vn", "-ac", 1, "-ar", 12000, "-f", "f32le", "-"),
                             dtype="<f4")

    def test_strict_validation_and_muted_mic(self):
        valid = desk([100, 0])
        self.assertEqual(route(validate(valid, {KEY})["clips"][KEY]), (0, [100, 0], None))
        self.assertIsNone(validate(None))
        for payload in [desk([0, 151]), desk([True, 1]), dict(valid, duck="yes"), dict(valid, path="x"),
                        desk([0] * 13), desk([]), desk([1]),
                        desk([10, 10], clips={"path": {}}), dict(valid, clips=None)]:
            with self.assertRaises(ValueError):
                validate(payload)
        with self.assertRaises(ValueError):
            validate(valid, set())
        with self.assertRaises(ValueError):
            self.render(desk([0, 55, 0]))

    def test_explicit_mic_and_master_passthrough(self):
        solo = self.render(desk([0, 100]))
        self.assertGreater(strength(solo, 800, .8), 20 * strength(solo, 400, .8))
        self.assertGreater(strength(solo, 800, .8), .005)
        silent = self.render(desk([0, 0]))
        self.assertLess(np.std(silent), .0001)
        adjusted = self.render(desk([100, 0], level=True))
        self.assertGreater(strength(adjusted, 400, .8), 20 * strength(adjusted, 800, .8))

    def test_ducking_and_synchronized_intro(self):
        opts = dict(music=str(self.track), musicVolume=100, sync=True)
        regular = self.render(desk([100, 0]), **opts)
        reduced = self.render(desk([100, 0], duck=True), **opts)
        self.assertLess(strength(regular, 1200, 0, .1), strength(regular, 1200, 1) * .5)
        self.assertLess(strength(reduced, 1200, 1), strength(regular, 1200, 1) * .8)
        self.assertAlmostEqual(strength(reduced, 400, 1), strength(regular, 400, 1), delta=.002)

    def test_silent_game_ducking_and_multiblock_render(self):
        parts = [dict(id=KEY, path=self.recording, start=.15, end=.45) for _ in range(6)]
        samples = self.render(desk([0, 0], duck=True), parts, music=str(self.track),
                              musicAt=.25, musicStart=.5, musicVolume=100)
        self.assertLess(strength(samples, 1200, 0, .15), .0005)
        self.assertGreater(strength(samples, 1200, .5), .02)
        self.assertLess(strength(samples, 800, .5), .001)

    def test_denoise_at_slow_speed_with_crossfade(self):
        parts = [dict(id=KEY, path=self.recording, start=.1, end=.55, speed=.5),
                 dict(id=KEY, path=self.recording, start=1., end=1.75)]
        samples = self.render(desk([30, 70], level=True), parts, transition="crossfade")
        self.assertGreater(np.std(samples), .01)
