"""HUD fixtures are synthetic pixel diagrams, independent of user recordings."""
import unittest

import cv2
import numpy as np

from r6vision import R6Detector
from hudlayout import HudNormalizer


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


def personal_log(image, target=1, actor=0, y=168, own=True):
    """Anonymous generated glyphs, a weapon and the highlighted local icon."""
    image[54:57, 373:394] = 225
    image[75:81, 377:390] = (180, 150, 75)
    icon = image[59:73, 374:393]
    icon[:, :9] = (75, 190, 35)
    icon[:6, 9:] = (20, 60, 85)
    icon[6:, 9:] = (60, 80, 220)
    strip = image[y:y+10]
    strip[:, 620:634] = cv2.resize(icon, (14, 10), interpolation=cv2.INTER_AREA) if own else 25
    strip[:, 636:693] = (160, 105, 36)
    strip[:, 762:814] = (25, 48, 153)
    for start, seed in ((640, actor), (766, target + 50)):
        letters = np.random.default_rng(seed).random((6, 46)) < .49
        strip[2:8, start:start+46][letters] = 245
    strip[4:7, 711:735] = 255
    strip[7:9, 716:721] = 255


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

    def test_same_personal_id_two_targets_and_an_assisted_finish(self):
        self.feed(frame(), 4)
        kill = frame()
        personal_log(kill)
        notice(kill)
        self.feed(kill, 6)
        self.feed(frame(), 8)
        finish = frame()
        personal_log(finish, target=2)
        notice(finish, points=75, width=39, y=247)
        notice(finish, width=39)
        finish[230:251, 400:560:2] = 255
        # Store the icon before the round banner hides the local operator.
        playing = frame()
        personal_log(playing, own=False)
        self.feed(playing, 2)
        self.feed(finish, 6)
        hits = [e for e in self.detector.events() if e["kind"] == "kill"]
        self.assertEqual(len(hits), 2)
        for hit in hits:
            self.assertTrue(hit["verifiedFeed"] and hit["feedTarget"] and hit["feedWeapon"])
            self.assertGreaterEqual(hit["score"], .92)
            self.assertFalse({"actor", "target", "name", "glyph"} & hit.keys())
        self.assertEqual(self.detector.events(), self.detector.events())

    def test_assist_or_wrong_actor_or_same_target_cannot_add_kill(self):
        for victory, own, actor, target in ((False, True, 0, 2), (True, False, 0, 2),
                                             (True, True, 3, 2), (True, True, 0, 1)):
            with self.subTest(victory=victory, own=own, actor=actor, target=target):
                self.setUp()
                self.feed(frame(), 4)
                kill = frame()
                personal_log(kill)
                notice(kill)
                self.feed(kill, 6)
                self.feed(frame(), 8)
                playing = frame()
                personal_log(playing, own=False)
                self.feed(playing, 2)
                finish = frame()
                personal_log(finish, own=own, target=target, actor=actor)
                notice(finish, points=75, width=39, y=247)
                if victory:
                    notice(finish, width=39)
                    finish[230:251, 400:560:2] = 255
                self.feed(finish, 6)
                hits = [e for e in self.detector.events() if e["kind"] == "kill" and e["score"] >= .92]
                self.assertEqual(len(hits), 1)

    def test_four_three_stacked_logs_are_not_double_counted(self):
        normalizer = HudNormalizer("r6")
        source = frame()
        personal_log(source, target=1, y=155)
        personal_log(source, target=2)
        notice(source, width=14)
        notice(source, width=11, y=247)
        native = np.full((540, 720, 3), 55, np.uint8)
        native[:115] = source[:115, 120:840]
        native[125:335, -370:] = source[125:335, -370:]
        self.feed(frame(), 4)
        for _ in range(8):
            self.feed(normalizer.normalize(native))
        self.assertEqual(normalizer.layout.width, 720)
        events = self.detector.events()
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e.get("verifiedFeed") for e in events))

    def test_shared_log_alone_never_awards_a_kill(self):
        self.feed(frame(), 4)
        image = frame()
        personal_log(image)
        self.feed(image, 6)
        self.assertEqual(self.detector.events(), [])
