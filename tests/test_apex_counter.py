import unittest

import numpy as np

from apex_counter import CounterDetector, _LOCATOR


def panel(number, x=730):
    image = np.full((540, 960, 3), 42, np.uint8)
    image[35:46, x:x + 12] = (42 + 21 * _LOCATOR)[:, :, None]
    glyph = image[37:44, x + 14:x + 20]
    if number == 1:
        glyph[:, 2:4] = 224
    else:
        glyph[[0, 3, 6]] = 224
        glyph[:3, -2:] = 224
        glyph[3:, :2] = 224
    return image


class CounterTests(unittest.TestCase):
    def test_change_requires_review(self):
        detector = CounterDetector()
        for i in range(16):
            detector.feed(i / 4, panel(1 if i < 8 else 2, x=730 + i % 3))
        event, = detector.events()
        self.assertEqual((event["kind"], event["t"]), ("kill", 2.0))
        self.assertLess(event["score"], 0.92)

    def test_transient_and_missing_hud(self):
        detector = CounterDetector()
        blank = np.zeros((540, 960, 3), np.uint8)
        for i, f in enumerate([panel(1)] * 5 + [panel(2)] * 2 + [panel(1)] * 6
                              + [blank] * 20 + [panel(2)] * 6):
            detector.feed(i / 4, f)
        self.assertEqual(detector.events(), [])
