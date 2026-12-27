"""Test the matching rules with unit vectors. No gameplay samples are needed."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import recognition as hud


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.clip = {"id": "query", "game": "r6", "duration": 20}
        self.a, self.b, self.c = np.eye(3, dtype=np.float32)

    def test_reference_exclusions(self):
        labeled = dict(self.clip, character="Ash", duplicate="same")
        copy = dict(labeled, id="second")
        inferred = dict(self.clip, id="vision", character="Mute", vision={"character": "Mute"})
        partial = dict(inferred, map="Chalet")
        self.assertEqual(list(hud._references([inferred])), [])
        self.assertEqual(hud._label(partial, "character"), "")
        self.assertEqual(hud._label(partial, "map"), "Chalet")
        refs = list(hud._references([copy, labeled, partial]))
        self.assertEqual(refs, list(hud._references([partial, labeled, copy])))
        self.assertEqual(len(refs), 2)

    def test_character_requires_independent_references_and_agreement(self):
        rows = [("Ash", "a", self.a), ("Ash", "b", self.a), ("Mute", "c", self.c)]
        bank = hud._Bank(rows)
        self.assertTrue(bank.match(self.clip, [self.a, self.a], "character")["auto"])
        self.assertFalse(bank.match(self.clip, [self.a], "character")["auto"])
        self.assertIsNone(bank.match(self.clip, [self.a, self.c], "character"))
        self.assertIsNone(bank.match(self.clip, [self.b], "character"))
        other = dict(self.clip, duplicate="a")
        self.assertFalse(bank.match(other, [self.a, self.a], "character")["auto"])
        self.assertEqual(len(list(hud._stable_icons(rows))), 2)

    def test_maps_need_distinct_evidence(self):
        for game, first, second in (("r6", "Chalet", "Villa"), ("apex", "Storm Point", "Broken Moon")):
            clip = dict(self.clip, game=game)
            bank = hud._Bank([(first, "a", self.a), (first, "b", self.b), (second, "c", self.c)])
            self.assertTrue(bank.match(clip, [self.a, self.b], "map")["auto"])
            self.assertFalse(bank.match(clip, [self.a, self.a], "map")["auto"])

    def test_cache_and_cancellation(self):
        clip = dict(self.clip, character="Ash")
        blank = np.zeros((540, 960, 3), np.uint8)
        features = np.stack([np.concatenate(hud._features("r6", blank))])
        with tempfile.TemporaryDirectory() as folder, patch("recognition._extract", return_value=features) as read:
            model = hud.Recognizer(Path(folder))
            progress = []
            model.train([clip], progress.append)
            self.assertEqual((progress[0], progress[-1]), (0, 1))
            before = model.cache.read_bytes()
            model.train([clip], progress.append)
            read.assert_called_once()
            self.assertEqual(model.predict(self.clip, [blank]), {})

            def cancel(value):
                if value:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                model.train([dict(clip, mtime=42)], cancel)
            self.assertEqual(model.cache.read_bytes(), before)


class ApexPortraitTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(14)
        self.face, self.other = rng.integers(40, 210, (2, 21, 25, 3), dtype=np.uint8)
        self.clip = dict(game="apex", id="query", character="", map="")
        self.rows = [("First", "a", hud._unit(self.face)),
                     ("First", "b", hud._unit(self.face)),
                     ("Second", "c", hud._unit(self.other))]

    def frame(self, portrait, dx=0, dy=0, tint=(0, 0, 0)):
        frame = np.zeros((540, 960, 3), np.uint8)
        frame[495+dy:516+dy, 48+dx:73+dx] = portrait + np.array(tint)
        frame[445:466, 48:73] = self.other
        return frame

    def match(self, frames, rows=None, **extra):
        model = hud.Recognizer(Path("."))
        model.banks["apex", "character"] = hud._PortraitBank(rows or self.rows)
        return model.predict(dict(self.clip, **extra), frames).get("character")

    def test_local_portrait_handles_tints_and_minor_hud_offsets(self):
        first = self.frame(self.face, 2, -1, (35, -10, 22))
        second = self.frame(self.face, -2, 2, (-8, 31, 0))
        result = self.match([first, second])
        self.assertEqual(result["value"], "First")
        self.assertIn("左下角本人头像", result["reason"])
        self.assertTrue(result["auto"])
        self.assertIsNone(self.match([first, second], character="Manual"))
        self.assertFalse(self.match([first, first])["auto"])
        self.assertFalse(self.match([first, second], duplicate="a")["auto"])

    def test_teammate_only_or_menu_is_not_a_portrait(self):
        obscured = self.frame(np.zeros_like(self.face))
        self.assertIsNone(self.match([obscured, 255 - obscured]))
        frames = [self.frame(self.face), self.frame(self.other)]
        self.assertIsNone(self.match(frames))

    def test_repeated_end_screen_does_not_become_a_reference(self):
        rows = [("First", str(i), hud._unit(self.face)) for i in range(6)]
        rows.extend(("First", str(i), hud._unit(self.other)) for i in range(2))
        self.assertEqual(len(list(hud._stable_icons(rows))), 8)
        kept = list(hud._stable_icons(rows, prune_outliers=True))
        self.assertEqual(len(kept), 6)
        self.assertTrue(all(np.allclose(row[2], hud._unit(self.face)) for row in kept))

    def test_ambiguous_labels_require_independent_consensus(self):
        frames = [self.frame(self.face), self.frame(self.face, 0, 1)]
        rows = self.rows + [("Second", "conflict", hud._unit(self.face))]
        # Two originals plus repeated frames from one of them cannot outvote
        # a contradictory label. Four independent references can.
        self.assertIsNone(self.match(frames, rows + [rows[0]] * 8))
        rows.extend(("First", key, hud._unit(self.face)) for key in ("d", "e"))
        self.assertTrue(self.match(frames, rows)["auto"])
        self.assertIsNone(self.match(frames, rows, duplicate="d"))
