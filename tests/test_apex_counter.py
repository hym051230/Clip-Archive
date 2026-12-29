import unittest

import numpy as np

from apexvision import ApexDetector


_LOCATOR = np.array([[int(v) for v in row] for row in (
    "000000000000", "002666665200", "059999999950", "089999999980",
    "089999999980", "074469964470", "051146641150", "047764467740",
    "002677776200", "000144441000", "000000000000",
)], dtype=np.float32)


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
    def test_stable_counter_change_never_generates_a_credit_or_hint(self):
        detector = ApexDetector()
        for i in range(16):
            detector.feed(i / 4, panel(1 if i < 8 else 2, x=730 + i % 3))
        self.assertEqual(detector.events(), [])

    def test_transient_and_missing_hud(self):
        detector = ApexDetector()
        blank = np.zeros((540, 960, 3), np.uint8)
        for i, f in enumerate([panel(1)] * 5 + [panel(2)] * 2 + [panel(1)] * 6
                              + [blank] * 20 + [panel(2)] * 6):
            detector.feed(i / 4, f)
        self.assertEqual(detector.events(), [])
