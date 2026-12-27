"""Generated HUD landmarks for alternate capture sizes. No game assets."""

import unittest

import av
import cv2
import numpy as np

from apexstats import damage_strip, health_percent
from hudlayout import HudNormalizer, Layout, active_rect, luma_plane
from recognition import _features


def apex(width):
    image = np.full((540, width, 3), 37, np.uint8)
    image[513:517, 90:206] = 230
    image[49, -49:-15] = 200
    image[495:516, 54:62] = 192
    image[504:509, 48:73] = (245, 147, 48)
    return image


def siege(width):
    image = np.full((540, width, 3), 35, np.uint8)
    x = width//2 - 97
    image[54:57, x-12:x+13] = 211
    image[79:82, x-12:x+13] = (190, 135, 30)
    image[59:73, x-5:x] = 180
    image[64:69, x-9:x+10] = (220, 80, 35)
    image[230:240, -165:-150] = 190
    return image


class LayoutTests(unittest.TestCase):
    def test_black_bars_watermark_and_nested_portrait(self):
        image = apex(960)
        for x, y in [(160, 0), (0, 96), (32, 640)]:
            padded = np.pad(image, ((y, y), (x, x), (0, 0)), constant_values=16)
            if y:
                padded[-20:-12, -60:-21] = 180
            norm = HudNormalizer("apex")
            np.testing.assert_array_equal(norm.normalize(padded), image)
            self.assertEqual(norm.layout.rect, (x, y, x+960, y+540))

    def test_dark_or_one_sided_scene_is_not_cropped(self):
        plane = np.zeros((540, 960), np.uint8)
        self.assertEqual(active_rect(plane), (0, 0, 960, 540))
        plane[:, 240:] = 100
        self.assertEqual(active_rect(plane), (0, 0, 960, 540))

    def test_native_hud_anchors_and_stretched_recordings(self):
        for game, make in [("apex", apex), ("r6", siege)]:
            expected = _features(game, make(960))[0]
            for width in (720, 864, 1260):
                native = make(width)
                cases = [(native, width), (cv2.resize(make(960), (width, 540)), 960)]
                if width <= 960:
                    cases.append((cv2.resize(native, (960, 540)), width))
                for source, target in cases:
                    with self.subTest(game=game, width=width, target=target):
                        norm = HudNormalizer(game)
                        result = norm.normalize(source)
                        self.assertEqual(norm.layout.width, target)
                        self.assertEqual(result.shape, (540, 960, 3))
                        self.assertGreater(float(expected @ _features(game, result)[0]), .94)
                        if game == "apex":
                            self.assertEqual(health_percent(result), 100)
                        else:
                            self.assertGreater(result[233, 801].mean(), 160)

    def test_centered_hud_safe_area_on_ultrawide(self):
        padded = np.pad(apex(960), ((0, 0), (150, 150), (0, 0)), constant_values=80)
        norm = HudNormalizer("apex")
        result = norm.normalize(padded)
        self.assertTrue(norm.layout.inset)
        self.assertEqual(health_percent(result), 100)

    def test_native_damage_pixels_with_bars_and_edge_anchors(self):
        canvas = np.full((1200, 1920), 16, np.uint8)
        canvas[60:1140, 240:1680] = 46
        canvas[60+67:60+96, 1680-240:1680-144] = 198
        frame = av.VideoFrame.from_ndarray(canvas, format="gray").reformat(format="yuv420p")
        layout = Layout((240, 60, 1680, 1140), 720)
        field = damage_strip(frame, layout)
        self.assertEqual(field.shape, (29, 96))
        self.assertGreater(field.min(), 170)
        self.assertEqual(layout.right_region(1680, 67, 1776, 96), (1440, 127, 1536, 156))

    def test_standard_conversion_is_unchanged_and_source_is_read_only(self):
        original = cv2.resize(apex(960), (1920, 1080))
        frame = av.VideoFrame.from_ndarray(original, format="bgr24").reformat(format="yuv420p")
        expected = frame.reformat(width=960, height=540, format="bgr24",
                                  interpolation="BILINEAR").to_ndarray()
        norm = HudNormalizer("apex")
        for _ in range(4):
            np.testing.assert_array_equal(norm.normalize(frame), expected)
        self.assertEqual(norm.layout, Layout((0, 0, 1920, 1080)))

    def test_high_bit_depth_padded_hud_and_stretched_geometry(self):
        original = np.pad(apex(720), ((0, 0), (120, 120), (0, 0)))
        raw = av.VideoFrame.from_ndarray(original, format="bgr24")
        for fmt in ("yuv420p10le", "p010le", "yuv420p12le"):
            with self.subTest(fmt=fmt):
                frame = raw.reformat(format=fmt)
                luma = luma_plane(frame)
                self.assertEqual(luma.dtype, np.uint8)
                self.assertEqual(active_rect(luma), (120, 0, 840, 540))
                self.assertEqual(luma.shape, (540, 960))
                np.testing.assert_array_equal(luma[20:110, 53:137], luma_plane(frame, (53, 20, 137, 110)))
                normalizer = HudNormalizer("apex")
                result = normalizer.normalize(frame)
                self.assertEqual(normalizer.layout.width, 720)
                self.assertEqual(health_percent(result), 100)
                full = raw.reformat(width=1920, height=1080, format=fmt)
                self.assertEqual(damage_strip(full, Layout((240, 0, 1680, 1080), 720)).shape, (29, 96))
        warped = cv2.resize(siege(720), (960, 540))
        frame = av.VideoFrame.from_ndarray(warped, format="bgr24").reformat(format="yuv420p10le")
        norm = HudNormalizer("r6")
        norm.normalize(frame)
        self.assertEqual(norm.layout.width, 720)
