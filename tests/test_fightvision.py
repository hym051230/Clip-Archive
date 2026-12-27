"""Procedural fixtures for the Apex scene cues; no game captures required."""

import unittest

import cv2
import numpy as np

from fightvision import FightDetector


def scene():
    return np.full((540, 960, 3), 34, np.uint8)


def keycap(image, x, y, w, h):
    image[y:y + h, x:x + w] = 226
    image[y + 3:y + h - 3, x + 3:x + w - 3:2] = 80


def loot():
    image = scene()
    keycap(image, 273, 429, 22, 10)
    image[124:293, 42:45] = 250
    return image


def moving(scale, pan=0):
    rng = np.random.default_rng(4)
    texture = rng.integers(10, 225, (90, 160), dtype=np.uint8)
    image = cv2.resize(texture, (960, 540))
    for i in range(8):
        matrix = cv2.getRotationMatrix2D((480, 270), 0, 1 + scale * i)
        matrix[0, 2] += pan * i
        yield cv2.cvtColor(cv2.warpAffine(image, matrix, (960, 540)), cv2.COLOR_GRAY2BGR)


def detect(frames, game="apex"):
    detector = FightDetector(game)
    for i, frame in enumerate(frames):
        detector.feed(i / 4, frame)
    return detector.events()


class FightTests(unittest.TestCase):
    def test_first_panel_frame_and_reopening(self):
        frames = [scene()] * 4 + [loot()] * 6 + [scene()] * 4 + [loot()] * 2
        events = detect(frames)
        self.assertEqual([(e["kind"], e["t"]) for e in events], [("menu", 1), ("menu", 3.5)])
        self.assertTrue(all(e["score"] >= 0.92 for e in events))
        self.assertFalse(detect(frames, "r6"))

    def test_panel_requires_persistence_and_more_than_scroll_bar(self):
        bar = scene()
        bar[124:293, 42:45] = 255
        self.assertFalse(detect([bar, bar, loot(), bar, bar]))

    def test_inventory_and_map(self):
        inventory, map_panel = scene(), scene()
        keycap(inventory, 28, 523, 22, 10)
        keycap(map_panel, 32, 518, 15, 12)
        keycap(map_panel, 248, 518, 14, 12)
        for frame in (inventory, map_panel):
            event, = detect([frame] * 3)
            self.assertEqual(event["kind"], "menu")

    def test_partial_health_requires_live_white_bar(self):
        healthy, down, low = scene(), scene(), scene()
        healthy[513:517, 90:206] = 238
        down[513:517, 90:119] = (10, 160, 210)
        low[513:517, 90:119] = 238
        event, = detect([healthy] * 3 + [down] * 3 + [low] * 6)
        self.assertEqual((event["kind"], event["t"]), ("low_health", 1.5))

    def test_recovery_requires_two_stable_levels_and_ignores_panel_transitions(self):
        low, high = scene(), scene()
        low[513:517, 90:125] = 238
        high[513:517, 90:180] = 238
        for frames, count in (([low, low, high, high], 1), ([low, high, high], 0),
                              ([low, low, high], 0), ([low, low, loot(), high, high], 0)):
            detector = FightDetector("apex")
            for i, frame in enumerate(frames):
                detector.feed(i / 4, frame)
            self.assertEqual(len(detector.recoveries()), count)

    def test_expansion_not_panning_or_retreat(self):
        event, = detect(moving(0.08))
        self.assertEqual(event["kind"], "push")
        self.assertLessEqual(event["t"], 0.5)
        self.assertFalse(detect(moving(0, pan=8)))
        self.assertFalse(detect(moving(-0.06)))

    def test_reposition_follows_a_real_advance(self):
        frames = list(moving(.08))
        events = detect(frames + frames[-2::-1])
        self.assertEqual([e["kind"] for e in events], ["push", "reposition"])

    def test_empty_to_filled_requires_same_weapon(self):
        empty = scene()
        empty[495:501, 785:844] = 218
        digit = empty[497:508, 878:889]
        digit[[0, 9], :] = 225
        digit[:, [1, 9]] = 225
        digit[4:7, 4:7] = 225
        full = empty.copy()
        full[497:508, 866:870] = 220
        event, = detect([empty] * 5 + [full] * 8)
        self.assertEqual((event["kind"], event["t"]), ("reload", 0))
        full[492:511, 768:856] = 30
        full[495:508, 771:782] = 230
        self.assertFalse(detect([empty] * 5 + [full] * 5))
