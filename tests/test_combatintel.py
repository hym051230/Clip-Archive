"""Generated audio and picture fixtures. No personal game captures needed."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from backup import _check_analysis
from combatintel import Approach, AudioBursts, _track, swaps
from frames import samples
from media import _command, _HIDDEN


def impulses(times):
    wave = np.zeros(16000, np.float32)
    rng = np.random.default_rng(12)
    for start in times:
        offset = round(start * 8000)
        wave[offset:offset + 160] = rng.normal(0, .15, 160)
    return wave


class AudioTests(unittest.TestCase):
    def test_only_repeated_attacks_near_a_hit_are_kept(self):
        audio = AudioBursts()
        audio._video_start = 2.
        audio._process(2., impulses([.3, .4, .52, 1.9]))
        self.assertFalse(audio.evidence([], 2))
        self.assertFalse(audio.evidence([1.8], 2))
        cue, = audio.evidence([.8], 2)
        self.assertEqual((cue["t"], cue["end"]), (.3, .52))
        self.assertEqual(cue["origin"], "audio")
        _check_analysis(dict(labels={}, intel=[cue]), "apex", 2)

    def test_quiet_single_and_repeated_narrow_tones_abstain(self):
        tone = np.sin(np.arange(16000, dtype="f") * 2 * np.pi * 210 / 8000)
        for wave in (impulses([]), impulses([.3]), impulses([.3, .5]) * .001,
                     tone, tone * (impulses([.3, .5]) != 0)):
            audio = AudioBursts()
            audio._video_start = 0.
            audio._process(0., wave)
            self.assertFalse(audio.evidence([.7], 2))

    def test_track_choice_rejects_microphone_and_ambiguous_stems(self):
        mic, game, unknown = (Mock(metadata={"handler_name": name}) for name in ("Mic", "Game", ""))
        self.assertIs(_track([mic, game]), game)
        self.assertIs(_track([unknown]), unknown)
        self.assertIsNone(_track([mic]))
        self.assertIsNone(_track([unknown, unknown]))

    def test_multiple_unlabelled_streams_need_matching_stereo_or_game_evidence(self):
        clip = dict(path="unused", duration=12, source="Outplayed")
        streams = [Mock(metadata={}) for _ in range(3)]
        mix = np.stack([impulses([.3, .4]), impulses([.7, .9])])
        with patch("combatintel.av.open"), patch("combatintel._sample_audio") as probe:
            probe.return_value = np.stack([mix] * 3)
            self.assertIs(_track(streams, clip), streams[0])
            probe.return_value[-1] *= .5
            self.assertIsNone(_track(streams, clip))
        with patch("combatintel._audio_hints", return_value=[("", "", False), ("", "", True)]):
            self.assertIs(_track(streams[:2], dict(clip, source="NVIDIA")), streams[1])

    def test_interleaved_mp4_reads_game_track_and_keeps_video_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.mp4"
            subprocess.run(_command() + [
                "-f", "lavfi", "-i", "color=c=black:s=320x240:r=12:d=2",
                "-f", "lavfi", "-i", "anullsrc=cl=mono:r=8000:d=2",
                "-f", "f32le", "-ar", "8000", "-ac", "1", "-i", "pipe:0",
                "-map", "0:v", "-map", "1:a", "-map", "2:a",
                "-c:v", "libx264", "-threads", "1", "-c:a", "aac",
                "-metadata:s:a:0", "handler_name=Mic", "-metadata:s:a:1", "handler_name=Game",
                str(path)], input=impulses([.7, .8, .9]).tobytes(), check=True, timeout=20,
                creationflags=_HIDDEN)
            clip = dict(game="apex", path=str(path), duration=2.)
            audio = AudioBursts()
            actual = [t for t, _ in samples(clip, audio=audio, background=True)]
            self.assertTrue(actual)
            self.assertEqual(actual, [t for t, _ in samples(clip)])
            cue, = audio.evidence([1], 2)
            self.assertAlmostEqual(cue["t"], .7, delta=.04)
            self.assertAlmostEqual(cue["end"], .9, delta=.04)


class SetupTests(unittest.TestCase):
    def test_swaps_use_adjacent_confirmed_weapon_runs_only(self):
        first = dict(t=0, end=2, value="R-99", score=.94)
        second = dict(t=3, end=5, value="R-301", score=.94)
        cue, = swaps([first, second], [4])
        self.assertEqual((cue["kind"], cue["value"], cue["t"]), ("swap", "R-301", 3))
        for bad in (dict(second, t=4), dict(second, end=3.25), dict(second, score=.7),
                    dict(second, value=first["value"])):
            self.assertFalse(swaps([first, bad], [4]))
        self.assertFalse(swaps([first, second], [14]))

    def scene(self):
        noise = np.random.default_rng(9).integers(40, 200, (48, 96), dtype=np.uint8)
        image = np.full((540, 960, 3), 64, dtype=np.uint8)
        image[105:435, 150:810] = cv2.resize(noise, (660, 330))[:, :, None]
        return image

    def test_preaim_requires_live_background_reticle_and_nearby_kill(self):
        for dot, live in ((None, True), ((20, 8, 255), False), ((20, 8, 255), True), ((178, 55, 195), True)):
            image = self.scene()
            if dot:
                image[269:272, 479:482] = dot
            aim = Approach()
            for i in range(9):
                aim.feed(i / 4, image - (4 if live and i % 2 else 0))
            self.assertFalse(aim.evidence([]))
            self.assertFalse(aim.evidence([5]))
            found = aim.evidence([2.5])
            self.assertEqual(bool(found), bool(live and dot))
            if found:
                self.assertEqual(found[0]["kind"], "preaim")

    def test_movement_is_not_a_preaim(self):
        aim, image = Approach(), self.scene()
        for i in range(6):
            aim.feed(i / 4, np.roll(image, 17 * i, axis=1))
        cue, = aim.evidence([2.2])
        self.assertEqual(cue["kind"], "approach")
