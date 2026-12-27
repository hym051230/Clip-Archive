"""Audio preview and export use synthetic signals and temporary local files only."""

import base64
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import audition
from media import Media
from tests.test_media import clip_for, ffmpeg, pcm


def strength(samples, rate, frequency):
    samples = samples[rate//10:-rate//10]
    return abs(np.mean(samples * np.exp(2j*np.pi*frequency*np.arange(len(samples))/rate)))


class AuditionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        path = cls.root / "local marks.mkv"
        # The last two streams begin 375 ms late. The final stream has a
        # timestamped click on both channels to test the denoiser's latency.
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=24:d=3",
               "-f", "lavfi", "-i", "sine=1000:r=48000:d=3",
               "-f", "lavfi", "-i", "aevalsrc=0.2*sin(2*PI*40*t)+0.2*sin(2*PI*750*t):s=48000:d=3",
               "-itsoffset", "0.375", "-f", "lavfi", "-i", "sine=500:r=48000:d=2.625",
               "-itsoffset", "0.375", "-f", "lavfi", "-i", r"aevalsrc=eq(n\,24000):s=48000:d=2.625",
               "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:a", "-map", "4:a",
               "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s16le", str(path))
        cls.clip = clip_for(path)
        cls.request = dict(id=cls.clip["id"], track=0, start=0, seconds=1)

    def samples(self, **options):
        data = audition.preview(self.clip, {**self.request, **options})
        self.assertEqual(set(data), {"track", "rate", "frames", "pcm"})
        self.assertEqual(data["track"], options.get("track", 0))
        raw = base64.b64decode(data["pcm"], validate=True)
        samples = np.frombuffer(raw, dtype="<i2").reshape(data["frames"], 2)/32768.
        return samples[:, 0]

    def test_strict_bounds_before_decoding(self):
        with patch("audition.subprocess.run") as run:
            for change in (dict(id="other"), dict(track=-1), dict(track=12), dict(track=True),
                           dict(start=float("nan")), dict(start=-1), dict(start=3),
                           dict(seconds=0), dict(seconds=8.1), dict(seconds=True),
                           dict(denoise="1"), dict(path="elsewhere.mp4")):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    audition.preview(self.clip, {**self.request, **change})
            with self.assertRaises(ValueError):
                audition.preview(self.clip, self.request, paused=True)
            run.assert_not_called()

    def test_solo_and_end_clamp_without_files(self):
        before = list(self.root.iterdir())
        a = self.samples(start=.23)
        b = self.samples(track=1, start=2.5, seconds=8)
        self.assertEqual((len(a), len(b)), (24000, 12000))
        self.assertGreater(strength(a, 24000, 1000), .03)
        self.assertLess(strength(a, 24000, 750), .001)
        self.assertGreater(strength(b, 24000, 750), .03)
        self.assertLess(strength(b, 24000, 1000), .001)
        self.assertEqual(list(self.root.iterdir()), before)

    def test_alignment_and_noise_reduction(self):
        a = self.samples(track=2, start=.125)
        self.assertAlmostEqual(np.argmax(abs(a)>.02)/24000, .25, delta=.002)
        for denoise in (False, True):
            click = self.samples(track=3, start=.125, denoise=denoise)
            self.assertAlmostEqual(np.argmax(abs(click))/24000, .75, delta=.002)
        b = self.samples(track=1)
        c = self.samples(track=1, denoise=True)
        self.assertLess(strength(c, 24000, 40), strength(b, 24000, 40)*.3)
        self.assertGreater(strength(c, 24000, 750), .02)

    def test_missing_track_timeout_and_truncation_never_return_other_tracks(self):
        with self.assertRaises(ValueError):
            self.samples(track=11)
        with patch("audition.subprocess.run", side_effect=subprocess.TimeoutExpired("ffmpeg", 12)):
            with self.assertRaises(ValueError):
                self.samples()
        with patch("audition.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"x")):
            with self.assertRaises(ValueError):
                self.samples()

    def test_inactive_or_invalid_denoise_target_rejected(self):
        for mix, track, target in ((None, -1, 0), (None, 1, 0), (None, 0, False), (None, 12, 12),
                                   ([100, 0], 0, 1), ([0, 0], 0, 0), ([50, 100], 1, 2)):
            with self.subTest(target=target), self.assertRaises(ValueError):
                Media.validate_export(mix, False, track, target)

    def test_export_applies_denoising_only_to_mic_with_or_without_join(self):
        media = Media(self.root)
        self.addCleanup(media.close)
        cuts = [dict(start=0, end=1), dict(start=2, end=3)]
        for mix in (None, [100, 100, 0, 0]):
            for ranges in (None, cuts):
                with self.subTest(mix=mix, cuts=bool(ranges)):
                    path = media.export(self.clip, 0, 3, 25, lambda _: None, audio_stream=1,
                                        ranges=ranges, mix=mix, denoise_track=1,
                                        normalize=bool(ranges), encoder="cpu")
                    samples = pcm(path)
                    self.assertAlmostEqual(len(samples)/12000, 2 if ranges else 3, delta=.05)
                    mic = strength(samples, 12000, 750)
                    game = strength(samples, 12000, 1000)
                    self.assertGreater(mic, .01)
                    self.assertLess(strength(samples, 12000, 40), mic*.32)
                    if mix:
                        self.assertGreater(game, .01)
                    else:
                        self.assertLess(game, .001)
