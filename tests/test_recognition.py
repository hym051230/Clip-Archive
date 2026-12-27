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
