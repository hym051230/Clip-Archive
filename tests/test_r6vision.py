"""HUD fixtures are synthetic pixel diagrams, independent of user recordings."""
import unittest

import cv2
import numpy as np

from r6vision import R6Detector


def frame():
    return np.full((540, 960, 3), 55, np.uint8)


def notice(image, points=100, width=11, y=283, x=788, color=(220, 185, 110)):
    digits = {
        "+": ["     ", "  X  ", "  X  ", "XXXXX", "  X  ", "  X  ", "     "],
        "1": [" XXX ", "  XX ", "  XX ", "  XX ", "  XX ", "  XX ", "  XX "],
        "0": [" XXX ", "XX XX", "XX XX", "XX XX", "XX XX", "XX XX", " XXX "],
        "7": ["XXXXX", "   XX", "   XX", "  XX ", " XX  ", " XX  ", "XX   "],
        "5": ["XXXXX", "XX   ", "XXXXX", "   XX", "   XX", "XX XX", "XXXXX"],
    }
    offsets = [1, 5, 10, 16] if points == 100 else [6, 11, 16]
    for digit, dx in zip(f"+{points}", offsets):
        for row, line in enumerate(digits[digit], 1):
            for col, pixel in enumerate(line):
                if pixel == "X":
                    image[y + row, x + dx + col] = 255
    image[y + 11:y + 16, x + 21 - width:x + 21:2] = 230
    image[y - 1:y + 18, x + 25:x + 27] = color


def hit_marker(image):
    for sign in (-1, 1):
        cv2.line(image, (475, 270 - 5 * sign), (485, 270 + 5 * sign),
                 (0, 0, 255), 1, cv2.LINE_AA)


class SiegeTests(unittest.TestCase):
    def setUp(self):
        self.detector = R6Detector()
        self.time = 0.0

    def feed(self, image, count=1):
        for _ in range(count):
            self.detector.feed(self.time, image)
            self.time += 0.25

    def test_marker_aligns_persistent_personal_award(self):
        self.feed(frame(), 4)
        hit = frame()
        hit_marker(hit)
        self.feed(hit)
        self.feed(frame(), 3)
        kill = frame()
        notice(kill)
        self.feed(kill, 8)
        event, = self.detector.events()
        self.assertEqual(event["kind"], "kill")
        self.assertEqual(event["t"], 1)
        self.assertGreaterEqual(event["score"], 0.92)
        self.assertTrue(event["reason"])

    def test_short_text_and_stacked_rows_with_occlusion(self):
        self.feed(frame(), 4)
        kill = frame()
        notice(kill, width=14, x=852)
        self.feed(kill, 3)
        self.feed(frame(), 2)
        notice(kill, width=14, x=852, y=247)
        self.feed(kill, 5)
        first, second = self.detector.events()
        self.assertEqual([first["kind"], second["kind"]], ["kill", "kill"])
        self.assertLess(first["t"], second["t"])
        self.assertGreaterEqual(min(first["score"], second["score"]), 0.92)

    def test_assist_and_win_are_not_kills(self):
        self.feed(frame(), 3)
        result = frame()
        notice(result, points=75, width=39, y=247)
        notice(result, width=39)
        result[230:251, 400:560:2] = 255
        self.feed(result, 5)
        self.assertCountEqual([e["kind"] for e in self.detector.events()], ["assist", "victory"])

    def test_unrelated_log_and_hit_marker_do_not_award_kill(self):
        image = frame()
        hit_marker(image)
        notice(image, y=105)
        notice(image, color=(35, 35, 240))
        notice(image, width=35, y=225)
        self.feed(image, 7)
        self.assertEqual(self.detector.events(), [])

    def test_assist_and_win_need_fresh_personal_feed_credit(self):
        # A teammate can down an enemy before the player finishes them.
        playing = frame()
        playing[75:81, 377:390] = (180, 150, 75)
        icon = playing[59:73, 374:393]
        icon[:, :9] = (75, 190, 35)
        icon[:6, 9:] = (20, 60, 85)
        icon[6:, 9:] = (60, 80, 220)
        result = frame()
        result[230:251, 400:560:2] = 255
        notice(result, points=75, width=39, y=247)
        notice(result, width=39)
        result[168:178, 620:634] = cv2.resize(icon, (14, 10), interpolation=cv2.INTER_AREA)
        result[168:178, 636:665] = (145, 130, 90)
        result[168:178, 786:806] = (70, 70, 160)
        self.feed(playing, 6)
        self.feed(result, 8)
        events = self.detector.events()
        self.assertCountEqual([e["kind"] for e in events], ["assist", "victory", "kill"])
        self.assertLess(next(e["score"] for e in events if e["kind"] == "kill"), .92)

        for stale in (True, False):
            self.setUp()
            if stale:
                playing[166:180] = result[166:180]
            else:
                playing[166:180] = 55
                result[168:178, 636:665] = (70, 70, 160)
            self.feed(playing, 6)
            self.feed(result, 8)
            self.assertNotIn("kill", {e["kind"] for e in self.detector.events()})

    def test_stale_and_single_frame_awards_need_review(self):
        image = frame()
        notice(image)
        self.feed(image, 6)
        self.feed(frame(), 8)
        self.feed(image)
        stale, fleeting = self.detector.events()
        self.assertLess(max(stale["score"], fleeting["score"]), 0.92)
