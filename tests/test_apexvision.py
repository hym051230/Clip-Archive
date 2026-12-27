"""Synthetic 4 fps tests for Apex HUD event timing."""

from collections import Counter
import unittest
from unittest.mock import patch

import numpy as np

from apexvision import ApexDetector


def panel(column):
    frame = np.zeros((540, 960, 3), np.uint8)
    frame[[34, 46], 846:882] = 200
    frame[37:44, 856 + column:859 + column] = 245
    return frame


class ApexTests(unittest.TestCase):
    def setUp(self):
        self.detector = ApexDetector()
        self.time = 0.0

    def feed(self, frame, count=1, **notices):
        with patch("apexvision._notices", return_value=Counter(notices)):
            for _ in range(count):
                self.detector.feed(self.time, frame)
                self.time += 0.25

    def test_only_stable_damage_changes(self):
        self.feed(panel(1), 8)  # Existing total at clip start.
        self.feed(panel(8))
        self.feed(panel(1), 3)
        self.assertEqual(self.detector.events(), [])
        self.feed(panel(8), 5)
        event, = self.detector.events()
        self.assertEqual((event["kind"], event["t"]), ("damage", 3.0))
        self.assertLess(event["score"], 0.92)

    def test_enemy_shield_notice_requires_amber_suffix_dash_and_persistence(self):
        image = np.full((540, 960, 3), 40, np.uint8)
        label = image[79:87, 793:874]
        label[:, :72:2] = 190
        label[:4, 11:20] = 40
        label[1:4, 14:17] = 220
        label[5:7, 15] = 40
        label[4:6, 74:81] = 185
        self.feed(image, 3)
        self.assertFalse(self.detector.events())
        image[79:87, 875:895] = (42, 106, 218)
        self.feed(image)
        self.assertFalse(self.detector.events())
        self.feed(image, 14)
        event, = self.detector.events()
        self.assertEqual((event["kind"], event["t"]), ("armor_break", .75))
        label[:, 74:81] = 40
        self.feed(image, 12)
        self.assertEqual(len(self.detector.events()), 1)

    def test_late_panel_and_knockdown_occlusion(self):
        self.feed(panel(1), 8, knockdown=1)
        self.feed(panel(2), 4)
        events = self.detector.events()
        self.assertEqual([(e["kind"], e["t"]) for e in events],
                         [("knockdown", 0.0), ("damage", 2.0)])

    def test_stacked_popups_suppress_counter_and_do_not_repeat(self):
        hint = {"kind": "kill", "t": 0.5, "score": 0.79, "reason": "counter"}
        with patch.object(self.detector._counter, "events", return_value=[hint]):
            self.feed(panel(1), kill=1)
            self.assertEqual(self.detector.events(), [hint])
            self.feed(panel(1), 3, kill=1)
            self.feed(panel(1), 6, kill=2)
            self.feed(panel(1), 4, kill=1)
            confirmed = self.detector.events()
            self.assertEqual([e["t"] for e in confirmed], [0.0, 1.0])
            self.assertTrue(all(e["kind"] == "kill" and e["score"] >= 0.92 for e in confirmed))
