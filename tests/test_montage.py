"""Deterministic planning and session-only audio import on synthetic media."""
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np
from montage import plan_montage, produce
from music import RATE, Soundtracks, pulse


DAY = date(2026, 4, 19)


class Library:
    def __init__(self):
        self.entries = [
            dict(id=f"{i:024x}", game="r6", source="Outplayed", title=str(i), favorite=i == 1, duplicate="",
                 duration=26., path=f"{i}.mp4", character="Azami" if i%2 else "Ash",
                 recordedAt=datetime(2026, 4, 19 if i < 3 else 10, 22).timestamp(),
                 events=[dict(t=6.2, kind="kill", score=1)], rating=i, kills=1)
            for i in range(9)]

    def clips(self):
        return self.entries.copy()

    def analysis(self, key):
        return None


class Plans(unittest.TestCase):
    def setUp(self):
        self.lib = Library()
        self.music = Soundtracks()

    def plan(self, **body):
        return plan_montage(self.lib, self.music, body, today=DAY)

    def test_safety_excludes_uncertain_auto_picks_but_allows_manual_ranges(self):
        style = dict(mode="highlights", before=4, after=1.5, merge=True, safe=True)
        def select(**body):
            return plan_montage(self.lib, self.music, body, today=DAY, get_profile=lambda game:style)
        self.assertFalse(select(preset="today")["parts"])
        manual = dict(id=self.lib.entries[0]["id"], start=1., end=8.)
        self.assertEqual(select(preset="today",parts=[manual])["parts"][0]["start"], 1.)

    def test_range_and_selection(self):
        self.assertEqual(self.plan(preset="today")["matched"], 3)
        self.assertEqual(self.plan(preset="week")["matched"], 3)
        self.assertEqual(self.plan(preset="character", character="azami")["matched"], 4)
        self.assertEqual(self.plan(**{"from": "2026-04-10", "to": "2026-04-10"})["matched"], 6)
        self.assertEqual(self.plan(favorite=True)["matched"], 1)
        ids = [self.lib.entries[i]["id"] for i in (3, 2, 1)]
        self.assertEqual([p["id"] for p in self.plan(preset="selection", ids=ids)["parts"]], ids)
        self.assertEqual(self.plan(game="apex")["parts"], [])
        self.lib.entries[1]["duplicate"] = self.lib.entries[2]["duplicate"] = "same"
        self.assertEqual(self.plan(preset="today")["matched"], 2)

    def test_limits_and_fallback(self):
        for transition in ("fade", "cut", "crossfade", "wipeleft", "slideright", "circleopen",
                           "fadeblack", "fadewhite"):
            p = self.plan(transition=transition, transitionMs=750, duration=30, intro="30 秒")
            self.assertLessEqual(p["duration"], 30)
            self.assertGreater(p["duration"], 28)
        for c in self.lib.entries:
            c["events"] = []
        self.assertFalse(self.plan(preset="week")["parts"])
        self.assertIn("居中", self.plan(preset="today")["warning"])

    def test_checked_paths_and_reviewed_times(self):
        entry = self.lib.entries[0]
        part = dict(id=entry["id"], start=0, end=7, path="arbitrary.mp4")
        self.assertNotIn("path", self.plan(parts=[part])["parts"][0])
        parts, opts = plan_montage(self.lib, self.music, {"parts": [part]}, export=True)
        self.assertEqual(parts[0]["path"], entry["path"])
        self.assertEqual(parts[0]["end"], 7)
        for invalid in ({"parts": [dict(part, end=float("nan"))]}, {"parts": [dict(part, start=True)]},
                        {"parts": [part] * 25}, {"parts": [part], "game": "apex"}, {"music": "song.wav"},
                        {"duration": 200}, {"musicVolume": -1}, {"transition": "other"},
                        {"intro": "a"*49}, {"parts": [dict(part, end=300)]}):
            with self.assertRaises(ValueError):
                self.plan(**invalid)
        with self.assertRaises(ValueError):
            plan_montage(self.lib, self.music, {}, export=True)

    def test_studio_frame_offsets_and_transition_overrides(self):
        part = dict(id=self.lib.entries[0]["id"], start=1, end=3)
        result = self.plan(intro="intro", transition="wipeleft", transitionMs=500, parts=[
            dict(part, speed=.5, volume=0), part, dict(part, speed=2, transition="cut"),
            dict(part, end=1.4, transition="circleopen"), dict(part, transition="fade")])
        parts = result["parts"]
        self.assertEqual([p["frames"] for p in parts], [240, 120, 60, 24, 120])
        self.assertEqual([p["overlap"] for p in parts], [0, 30, 0, 12, 0])
        self.assertEqual([p["offset"] for p in parts], [2., 5.5, 7.5, 8.3, 8.7])
        self.assertEqual(result["duration"], 10.7)
        self.assertEqual([p["volume"] for p in parts], [0, 100, 100, 100, 100])
        self.assertNotIn("transition", parts[1])
        self.assertEqual(parts[2]["transition"], "cut")
        edited = self.plan(duration=30, parts=[dict(part, speed=.25, end=11)])
        self.assertEqual(edited["duration"], 40)
        self.assertIn("超出目标", edited["warning"])
        with self.assertRaises(ValueError):
            self.plan(parts=[dict(part, speed=.25, end=26)]*2)

    def test_studio_reject_invalid_values(self):
        part = dict(id=self.lib.entries[0]["id"], start=0, end=5)
        for key, bad in (("speed", True), ("speed", 0), ("speed", 1.1), ("speed", float("inf")),
                         ("volume", 50.), ("volume", False), ("volume", 101), ("transition", None)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                self.plan(parts=[dict(part, **{key: bad})])
        for opts in (dict(transitionMs=149), dict(transitionMs=1001), dict(transitionMs=300.),
                     dict(musicAt=True), dict(musicStart=-1), dict(musicAt=.5),
                     dict(musicStart=float("nan"))):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.plan(parts=[part], **opts)

    def test_overlay_uses_local_library_and_output_clock(self):
        part = dict(id=self.lib.entries[0]["id"], start=0, end=2, speed=.5)
        body = dict(parts=[part], preset="selection", ids=[part["id"]], intro="title")
        pip = dict(id=self.lib.entries[1]["id"], start=2, end=3, at=5, corner="br", width=32,
                   path="ignore.mp4", audio=42)
        body["overlays"] = [pip, dict(pip, at=4, id=part["id"])]
        draft = self.plan(**body)
        self.assertEqual(draft["duration"], 6)
        self.assertNotIn("path", draft["overlays"][0])
        self.assertEqual(draft["overlays"][0]["frames"], 60)
        parts, settings = plan_montage(self.lib, self.music, body, export=True)
        self.assertEqual(settings["overlays"][0]["path"], self.lib.entries[1]["path"])
        self.assertNotIn("audio", settings["overlays"][0])
        self.lib.get = lambda key: None
        with self.assertRaisesRegex(ValueError, "来源已变化"):
            produce(None, self.lib, parts, settings, None)
        for invalid in ([dict(pip, at=5.1)], [dict(pip, at=-1)], [dict(pip, at=float("nan"))],
                        [dict(pip, width=19)], [dict(pip, width=51)], [dict(pip, corner="top")],
                        [dict(pip, end=99)], [dict(pip, id="missing")], [pip, dict(pip, at=4.9)],
                        [dict(pip, at=i/2, end=2.5) for i in range(7)]):
            with self.subTest(overlays=invalid), self.assertRaises(ValueError):
                self.plan(**dict(body, overlays=invalid))

    def test_silence_and_onsets(self):
        self.assertEqual(pulse(np.zeros(3*RATE)), (None, []))
        self.assertEqual(self.music.select(lambda: ""), {"cancelled": True})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"测试.wav"
            clicks = np.zeros(RATE*5, dtype="<i2")
            clicks[RATE//5::RATE//2] = 30000
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(clicks.tobytes())
            track = self.music.select(lambda: path)
            self.assertNotIn(tmp, str(track))
            self.assertAlmostEqual(track["bpm"], 120, delta=2)
            self.assertEqual(len(track["beats"]), 10)
            self.assertEqual(track["peakDuration"], 5)
            self.assertEqual(len(track["peaks"]), 100)
            self.assertEqual(max(track["peaks"]), 1.)
            self.assertEqual(min(track["peaks"]), 0.)
            before = self.plan(preset="today", intro="test", transition="crossfade")
            result = self.plan(preset="today", music=track["token"], sync=True, intro="test",
                               transition="crossfade")
            self.assertEqual(result["duration"], before["duration"])
            self.assertEqual(result["synced"], 2)
            self.assertNotEqual(result["parts"], before["parts"])
            self.assertEqual([p["kills"] for p in result["parts"]], [1]*3)
            options = dict(preset="today", music=track["token"], sync=True, intro="test",
                           transition="wipeleft", transitionMs=600, musicStart=.8)
            first, second = before["parts"][1:]
            options["musicAt"] = (first["offset"] + second["offset"])/2
            shifted = self.plan(**options)
            self.assertEqual(shifted["synced"], 1)
            last = shifted["parts"][-1]
            beat = (last["offset"] + .3 - options["musicAt"] + .8) % 5
            self.assertLessEqual(min(abs(t-beat) for t in track["beats"]), 1/120)
            manual = self.plan(parts=before["parts"], **options)
            self.assertEqual(manual["synced"], 0)
            for old, new in zip(before["parts"], manual["parts"]):
                self.assertEqual((old["start"], old["end"]), (new["start"], new["end"]))
            for invalid in (dict(musicStart=5), dict(musicAt=100)):
                with self.assertRaises(ValueError):
                    self.plan(**dict(options, **invalid))
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                self.music.get(track["token"])
            with self.assertRaises(ValueError):
                self.music.select(lambda: path)

    def test_waveform_capped_and_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"silence.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(bytes(181*RATE*2))
            track = self.music.select(lambda: path)
            self.assertEqual(track["duration"], 181)
            self.assertEqual(track["peakDuration"], 180)
            self.assertEqual(track["peaks"], [0.]*3600)
