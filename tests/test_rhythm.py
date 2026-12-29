"""Deterministic, local-only Studio timing tests using synthetic clicks."""
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave

import av
import imageio_ffmpeg
import numpy as np

from montage import plan_montage
from montage_render import _timeline, render_montage
from music import RATE, Soundtracks, accents, pulse
from rhythm import STYLES


def clicks(peak=True):
    data = np.zeros(18*RATE, dtype="f")
    for i in range(36):
        start = int((i*.5+.2)*RATE)
        data[start:start+22] = .95 if peak and i in range(16, 24) else .15
    return data


class Library:
    def __init__(self):
        self.data = [dict(id=f"{i:024x}", title=str(i), game="r6", source="Outplayed",
                          duration=25, path="sample.mp4", recordedAt=1, rating=i, kills=len(row),
                          events=[dict(t=t, kind="kill") for t in row])
                     for i, row in enumerate([[4.2], [4.4, 5.5, 5.5], [4.0]])]

    def clips(self):
        return self.data

    def analysis(self, key):
        return None


class RhythmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        path = cls.root / "pulses.wav"
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", ""))
            f.writeframes((clicks()*30000).astype("<i2").tobytes())
        cls.tracks = Soundtracks()
        cls.song = cls.tracks.select(lambda: path)

    def setUp(self):
        self.lib = Library()
        self.body = dict(parts=[dict(id=c["id"], start=2, end=6.5) for c in self.lib.data],
                         music=self.song["token"], musicStart=0, musicAt=.4, sync=True,
                         rhythm=dict(style="montage", slow=True, peak=True))

    def plan(self, **kw):
        return plan_montage(self.lib, self.tracks, {**self.body, **kw})

    def test_detects_observed_accents_and_contrast(self):
        self.assertAlmostEqual(self.song["bpm"], 120, delta=1)
        self.assertTrue(8 <= self.song["climax"]["beat"] <= 12)
        self.assertIn(self.song["climax"]["beat"], self.song["accents"])
        self.assertTrue(set(self.song["accents"]) <= set(self.song["beats"]))
        even = clicks(False)
        self.assertIsNone(accents(even, *pulse(even))[1])
        self.assertEqual(accents(even, None, []), ([], None))

    def test_montage_preserves_same_tick_credits_and_uses_peak(self):
        result = self.plan(intro="Round")
        info = result["rhythm"]
        self.assertEqual((info["hits"], info["slowed"]), (5, 2))
        self.assertTrue(info["peak"])
        self.assertGreaterEqual(info["accents"], 2)
        first, pivot, last = result["parts"]
        self.assertEqual([p["kills"] for p in (first, pivot, last)], [1, 3, 1])
        self.assertEqual(pivot["speed"], .75)
        for p in result["parts"]:
            self.assertLessEqual(p["start"], 2)
            self.assertGreaterEqual(p["end"], 6.5)
        at = pivot["offset"] + (5.5-pivot["start"]) / pivot["speed"]
        beat = (at-.4+info["musicStart"]) % self.song["duration"]
        self.assertAlmostEqual(beat, self.song["climax"]["beat"], delta=.001)

    def test_styled_plan_is_reproducible_without_resending_rhythm(self):
        for style in STYLES:
            with self.subTest(style=style):
                result = self.plan(rhythm=dict(style=style, slow=True, peak=True))
                report = result["rhythm"]
                reviewed = dict(self.body, parts=result["parts"], transition=report["transition"],
                                musicStart=report["musicStart"])
                del reviewed["rhythm"]
                parts, opts = plan_montage(self.lib, self.tracks, reviewed, export=True)
                self.assertEqual(result["duration"], _timeline(parts, opts)[2]/60)
                for seen, rendered in zip(result["parts"], parts):
                    for k in ("start", "end", "speed"):
                        self.assertEqual(seen[k], rendered[k])
                self.assertEqual(opts["musicStart"], report["musicStart"])

    def test_no_retime_with_layers_user_speed_or_over_budget(self):
        styled = self.plan(keyframes=[dict(at=.5, x=50, y=50, zoom=1)])
        self.assertTrue(styled["rhythm"]["fixed"])
        self.assertEqual(styled["duration"], 13.5)
        self.assertEqual(styled["rhythm"]["slowed"], 0)
        self.body["parts"][1]["speed"] = .5
        self.assertEqual(self.plan()["parts"][1]["speed"], .5)
        self.body["parts"] = [dict(p, speed=1, end=12) for p in self.body["parts"]]
        full = self.plan(duration=30)
        self.assertEqual(full["duration"], 30.)
        self.assertEqual(full["rhythm"]["slowed"], 0)

    def test_locked_start_disabled_sync_and_mute_are_respected(self):
        result = self.plan(musicStart=2, gameVolume=0, musicVolume=0,
                           rhythm=dict(style="montage", slow=False, peak=False))
        self.assertEqual(result["rhythm"]["musicStart"], 2)
        self.assertEqual(result["rhythm"]["gameVolume"], 0)
        self.assertEqual(result["rhythm"]["musicVolume"], 0)
        self.assertEqual(self.plan(sync=False)["rhythm"]["aligned"], 0)
        self.assertEqual(self.plan(music="", musicAt=0)["rhythm"]["slowed"], 0)

    def test_repeat_ranges_keep_duplicate_count_and_never_take_neighboring_kills(self):
        source = self.lib.data[0]
        source["events"].extend([dict(t=1.99, kind="kill"), dict(t=6.5, kind="kill")])
        original = self.body["parts"][0]
        first = self.plan(parts=[original, original, self.body["parts"][1], original])
        result = [p for p in first["parts"] if p["id"] == source["id"]]
        self.assertEqual(len(result), 3)
        self.assertEqual([(p["start"], p["end"]) for p in result], [(2, 6.5)]*3)
        self.assertEqual(first["rhythm"]["hits"], 6)
        self.assertEqual(first["rhythm"]["slowed"], 3)

    def test_insertion_offset_and_switching_styles(self):
        song = self.song
        before = self.plan(musicAt=7.1, musicStart=12.99)
        self.assertLess(before["rhythm"]["aligned"], before["rhythm"]["hits"])
        self.assertEqual(before["parts"][0]["end"], self.body["parts"][0]["end"])
        self.assertTrue(before["rhythm"]["peak"])
        # Reviewed non-default speeds are user edits on a subsequent request.
        after = self.plan(parts=before["parts"], musicAt=7.1, musicStart=before["rhythm"]["musicStart"],
                          rhythm=dict(style="cinematic", slow=True, peak=True))
        self.assertEqual(after["parts"][1]["speed"], .75)
        self.assertEqual(after["rhythm"]["slowed"], 0)
        self.assertEqual(after["rhythm"]["transition"], "crossfade")
        self.assertTrue(after["rhythm"]["peak"])
        audio = after["rhythm"]["musicStart"] + after["rhythm"]["anchor"] - 7.1
        self.assertAlmostEqual(audio % song["duration"], song["climax"]["beat"], delta=.002)

    def test_transition_never_hides_a_kill_at_the_cut(self):
        for style in ("funny", "cinematic"):
            self.lib.data[0]["events"] = [dict(kind="kill", t=6.46)]
            result = self.plan(rhythm=dict(style=style, slow=False, peak=True))
            self.assertEqual(result["rhythm"]["transition"], "cut")

    def test_maximum_duration_and_parts_never_expand(self):
        full = self.plan(parts=[dict(self.body["parts"][0], end=7)]*180,
                         duration=900, musicAt=12, musicStart=16.8)
        self.assertEqual((full["duration"], full["rhythm"]["slowed"]), (900, 0))
        self.assertEqual(full["rhythm"]["hits"], 180)
        self.assertLessEqual(full["rhythm"]["aligned"], 178)
        self.assertTrue(full["rhythm"]["peak"])

    def test_rejects_invalid_or_unreviewed_commands(self):
        for command in (None, False, {}, dict(style=["montage"], slow=True, peak=True),
                        dict(style="other", slow=True, peak=True),
                        dict(style="montage", slow=1, peak=True)):
            with self.assertRaises(ValueError):
                self.plan(rhythm=command)
        with self.assertRaises(ValueError):
            plan_montage(self.lib, self.tracks, self.body, export=True)
        without_parts = self.body.copy()
        del without_parts["parts"]
        with self.assertRaises(ValueError):
            plan_montage(self.lib, self.tracks, without_parts)

    def test_render_matches_click_and_flash_at_half_speed(self):
        # Solid black 4:3 frames followed by a white flash at the kill marker.
        path = self.root / "flash.mp4"
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run([ff, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=black:s=320x240:r=60:d=2,drawbox=enable='gte(t,1)':color=white:t=fill",
                        "-c:v", "libx264", str(path)], check=True, timeout=20,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        clip = self.lib.data[0]
        clip.update(duration=2, path=str(path), events=[dict(t=1, kind="kill")])
        plan = self.plan(parts=[dict(id=clip["id"], start=0, end=2)],
                         rhythm=dict(style="cinematic", slow=True, peak=True))
        info = plan["rhythm"]
        self.assertTrue(info["peak"])
        self.assertEqual(info["anchor"], 2.)
        output = render_montage(self.root, [dict(plan["parts"][0], audio=-1, path=str(path))],
                                dict(name="result", aspect="4:3", quality="720", preview=True,
                                     music=self.tracks.get(self.song["token"])[0], musicAt=.4,
                                     musicStart=info["musicStart"], sync=True, encoder="cpu"),
                                lambda _: None)
        with av.open(str(output)) as media:
            flash = next(f.time for f in media.decode(video=0)
                         if f.to_ndarray(format="gray").mean() > 180)
        with av.open(str(output)) as media:
            audio = np.concatenate([f.to_ndarray()[0] for f in media.decode(audio=0)])
        peak = 1.85 + np.abs(audio[88800:103200]).argmax()/48000
        self.assertGreater(abs(audio[88800:103200]).max(), .01)
        self.assertAlmostEqual(flash, peak, delta=.04)

    def test_effect_before_late_music_and_previewed_offset_survive_export(self):
        path = self.root / "silent.mp4"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=black:s=320x240:r=60:d=3", "-c:v", "libx264", str(path)],
                       check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        clip = self.lib.data[0]
        clip.update(duration=3, path=str(path), events=[dict(t=2, kind="kill")])
        plan = self.plan(parts=[dict(id=clip["id"], start=0, end=3)], musicAt=.85,
                         effects=[dict(sound="click", volume=100, at=.14)])
        info = plan["rhythm"]
        self.assertTrue(info["fixed"])
        self.assertTrue(info["peak"])
        self.assertEqual(info["anchor"], 2.)
        output = render_montage(self.root, [dict(plan["parts"][0], audio=-1, path=str(path))],
                                dict(name="fx", aspect="4:3", quality="720", preview=True,
                                     effects=plan["effects"], musicAt=.85,
                                     music=self.tracks.get(self.song["token"])[0],
                                     musicStart=info["musicStart"], sync=True, encoder="cpu"),
                                lambda _: None)
        with av.open(str(output)) as media:
            audio = np.concatenate([f.to_ndarray()[0] for f in media.decode(audio=0)])
        self.assertGreater(audio[6720:8800].std(), .01)
        self.assertLess(audio[16000:39000].std(), .001)
        self.assertGreater(abs(audio[94000:98000]).max(), .01)
        self.assertAlmostEqual((94000+np.abs(audio[94000:98000]).argmax())/48000, 2, delta=.04)
