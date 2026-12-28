"""Generated damage HUDs and temporal evidence. No player footage required."""

import unittest
from unittest.mock import patch

import av
import cv2
import numpy as np

from apexstats import ApexStats, _damage, _GLYPHS
from hudlayout import Layout


def strip(number, dy=0):
    field = np.full((29, 96), 50, np.uint8)
    edge = 73
    for digit in reversed(str(number)):
        pattern = np.array([[50 + int(v)*180 for v in row]
                            for row in _GLYPHS[int(digit)].split()], np.uint8)
        width = 5 if digit == "1" else 8
        field[9+dy:19+dy, edge-width:edge] = cv2.resize(pattern, (width, 10))
        edge -= width + 2
    field[9+dy:19+dy, edge-13:edge-8] = 230
    return field


def stats_for(*samples):
    stats = ApexStats()
    with patch("apexstats.damage_strip", return_value=object()), patch("apexstats._damage", side_effect=samples):
        for _ in samples:
            stats.observe(None)
    return stats.summary()


class DamageTests(unittest.TestCase):
    def test_count_only_the_increase_from_an_already_high_total(self):
        result = stats_for(1880, 1880, 1880, 1896, 1908, 1920, 1920, 1920)
        self.assertEqual(result["damage"], 1920)
        self.assertEqual(result["damageStart"], 1880)
        self.assertEqual(result["damageEnd"], 1920)
        self.assertEqual(result["damageDelta"], 40)
        self.assertEqual(stats_for(2377, 2377, 2377)["damageDelta"], 0)
        self.assertEqual(stats_for(0, 0, 0, 87, 87, 87)["damageDelta"], 87)

    def test_missing_hud_does_not_create_damage_or_reset_the_baseline(self):
        result = stats_for(None, 420, None, 420, 420, *([None]*36), 738, 738, None, 738, None)
        self.assertEqual(result["damageDelta"], 318)
        for samples in [(), (None, None, None), (120, 130, 140),
                        (300, None, None, 300, None, None, 300)]:
            self.assertIsNone(stats_for(*samples)["damageDelta"])

    def test_isolated_spikes_dips_and_repeated_distant_misreads(self):
        self.assertEqual(stats_for(9999, 142, 142, 142, 9999, 9999, 200, 20, 200,
                                   200, 20, 20, 280, 280, 280, 9999)["damageDelta"], 138)

    def test_short_digit_confusion_returns_to_the_same_counter(self):
        samples = [66]*8 + [68]*4 + [66]*5 + [88]*3 + [66]*7 + [82]*3
        self.assertEqual(stats_for(*samples)["damageDelta"], 16)
        self.assertIsNone(stats_for(*([66]*8 + [88]*10 + [66]*4))["damageDelta"])

    def test_confirmed_reset_cannot_inflate_a_rebound(self):
        result = stats_for(710, 710, 710, 820, 820, 820, 0, 0, 0, 860, 860, 860)
        self.assertEqual(result["damage"], 860)
        for name in ("damageStart", "damageEnd", "damageDelta"):
            self.assertIsNone(result[name])

    def test_real_zero_glyph_and_vertical_rounding(self):
        for dy in range(-2, 3):
            for n in (0, 1, 87, 652, 1394):
                self.assertEqual(_damage(strip(n, dy)), n)
        self.assertIsNone(_damage(strip("01")))
        self.assertIsNone(_damage(np.full((29, 96), 50, np.uint8)))

    def test_native_stretched_padded_and_calibrated_huds(self):
        for layout in (Layout((0, 0, 1920, 1080)), Layout((240, 60, 1680, 1140), 720),
                       Layout((0, 0, 1440, 1080)), Layout((0, 0, 960, 720), 720),
                       Layout((0, 0, 1280, 720), damage=(756, 58, 840, 82))):
            with self.subTest(layout=layout):
                stats = ApexStats()
                left, top, right, bottom = layout.rect
                field = np.full((top+bottom, left+right), 50, np.uint8)
                x, y, x2, y2 = layout.damage or layout.right_region(1680, 67, 1776, 96)
                for value in (999, 1248):
                    field[y:y2, x:x2] = cv2.resize(strip(value), (x2-x, y2-y))
                    frame = av.VideoFrame.from_ndarray(field, format="gray").reformat(format="yuv420p")
                    for _ in range(3):
                        stats.observe(frame, layout)
                self.assertEqual(stats.summary()["damageDelta"], 249)
