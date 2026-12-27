"""Synthetic shapes exercise HUD geometry without storing footage or icons."""

import unittest

import cv2
import numpy as np

from weaponvision import WeaponDetector, _weapon


def hud(x=51, width=58, hue=14):
    frame = np.zeros((540, 960, 3), np.uint8)
    area = frame[480:537, 740:960]
    area[15:31, 164:181] = cv2.cvtColor(
        np.uint8([[[hue, 140, 170]]]), cv2.COLOR_HSV2BGR)[0, 0]
    area[16:29, 128:135] = 224
    # A horizontal bar and two vertical bars, with the requisite width and
    # occupancy. Neither text nor an actual weapon silhouette is needed.
    area[15:20, x:x+width] = 227
    area[20:31, x+23:x+29] = 227
    area[20:31, x+43:x+46] = 227
    return frame


class WeaponVisionTests(unittest.TestCase):
    def test_ammo_and_shape_both_required(self):
        self.assertEqual(_weapon(hud()), "R-99")
        self.assertEqual(_weapon(hud(x=46, width=62)), "R-301")
        self.assertEqual(_weapon(cv2.resize(hud(), (1920, 1080))), "R-99")
        self.assertIsNone(_weapon(hud(hue=33)))
        self.assertIsNone(_weapon(hud(width=78)))
        self.assertIsNone(_weapon(hud(x=34)))

    def test_reject_obscured_missing_or_unrelated_hud(self):
        for frame in (np.zeros_like(hud()), np.full_like(hud(), 255)):
            self.assertIsNone(_weapon(frame))
        for x1, x2 in ((767, 857), (860, 893), (902, 928)):
            frame = hud()
            frame[:, x1:x2] = 0
            self.assertIsNone(_weapon(frame))
        inactive = WeaponDetector("r6", quick=True)
        inactive.feed(0, hud())
        self.assertEqual(inactive.events(), [])

    def test_sniper_badge_and_compact_icon(self):
        frame = hud(hue=126)
        area = frame[480:537, 740:960]
        area[12:31, 28:117] = 0
        area[16:24, 59:96] = 230
        area[24:31, 86:94] = 230
        self.assertEqual(_weapon(frame), "Wingman")
        area[15:31, 164:181] = (15, 70, 128)
        self.assertIsNone(_weapon(frame))

    def test_full_scan_requires_two_distinct_timestamps_and_tracks_switches(self):
        detector = WeaponDetector("apex")
        detector.feed(0, hud())
        detector.feed(0, hud())
        self.assertEqual(detector.events(), [])
        detector.feed(.25, hud())
        detector.feed(.5, hud())
        detector.feed(.75, hud(x=46, width=62))
        detector.feed(1, hud(x=46, width=62))
        detector.feed(3, hud(x=46, width=62))
        self.assertEqual([(e["kind"], e["value"], e["t"], e["end"]) for e in detector.events()],
                         [("weapon", "R-99", 0, .5), ("weapon", "R-301", .75, 1)])
        self.assertTrue(all(.9 < e["score"] <= 1 and e["reason"] for e in detector.events()))

    def test_quick_scan_uses_sparse_frames(self):
        detector = WeaponDetector("apex", quick=True)
        detector.feed(2, hud())
        single = detector.events()
        self.assertEqual(len(single), 1)
        self.assertLess(single[0]["score"], .9)
        detector.feed(12, hud())
        self.assertEqual(len(detector.events()), 1)
        self.assertEqual(detector.events()[0]["end"], 12)
        self.assertGreater(detector.events()[0]["score"], single[0]["score"])
