import unittest

import cv2
import numpy as np

from apex_confirm import Confirmations, _chinese, _latin


def panel():
    image = np.full((540, 960, 3), 38, np.uint8)
    image[18, 26:145] = 190
    image[108:110, 26:145] = 154
    return image


def skull(image, x, y):
    cv2.ellipse(image, (x, y), (4, 4), 0, 0, 360, (233,) * 3, -1, cv2.LINE_AA)
    for eye in (x - 2, x + 2):
        cv2.circle(image, (eye, y + 1), 1, (85,) * 3, -1, cv2.LINE_AA)


def caption(image, text, x, scale=.40):
    mask = _latin(text, scale) if text.isascii() else _chinese(text)
    right = x + mask.shape[1]
    image[354:365, x:right] = (38 + .78 * mask)[:, :, None]
    return right


def elimination(text, *, icon=True, red=True, scale=.40):
    image = panel()
    x = 391 if text.isascii() else 423
    if icon:
        skull(image, x - 10, 358)
    right = caption(image, text, x, scale)
    color = (38, 50, 208) if red else (216,) * 3
    cv2.putText(image, "TARGET", (right + 1, 362), cv2.FONT_HERSHEY_DUPLEX, .32, color, 1, cv2.LINE_AA)
    return image


def wipe(text, roster=True):
    image = panel()
    width = _latin(text, .40).shape[1] if text.isascii() else len(text) * 12
    x = 450 - width // 2
    caption(image, text, x)
    if roster:
        for pos in (383, 442, 511):
            skull(image, pos, 369)
    return image


def events(image):
    detector = Confirmations()
    for t in (1.0, 1.25, 1.5, 1.75):
        detector.feed(t, image)
    return detector.events()


class CenterCueTests(unittest.TestCase):
    def test_elimination_requires_text_skull_and_red_name(self):
        for text in ("已消灭", "ELIMINATED"):
            with self.subTest(text=text):
                self.assertEqual(events(elimination(text)), [{"kind": "eliminated", "t": 1.0}])
                self.assertFalse(events(elimination(text, red=False)))
                self.assertFalse(events(elimination(text, icon=False)))
        self.assertFalse(events(elimination("KNOCKED DOWN")))
        self.assertFalse(events(elimination("ELIMINATED", scale=.34, icon=False)))

    def test_assist_is_separate_even_next_to_elimination(self):
        image = panel()
        caption(image, "助攻", 370)
        image[361:364, 396:398] = 195
        caption(image, "消灭", 406)
        self.assertEqual(events(image), [{"kind": "assist", "t": 1.0}])
        image = elimination("ELIMINATED")
        caption(image, "ASSIST", 320)
        self.assertEqual(events(image), [{"kind": "assist", "t": 1.0}])

    def test_single_line_english_with_score_and_target(self):
        for text, expected in (("KNOCKED DOWN", None), ("ELIMINATED", "eliminated"),
                               ("ASSIST: ELIMINATION", "assist")):
            with self.subTest(text=text):
                image = panel()
                skull(image, 354, 358)
                font = cv2.FONT_HERSHEY_SIMPLEX
                width = cv2.getTextSize(text, font, .37, 1)[0][0]
                cv2.putText(image, text, (364, 363), font, .37, (240,) * 3, 1, cv2.LINE_AA)
                cv2.putText(image, "TARGET", (365 + width, 362), font, .32, (38, 50, 208), 1, cv2.LINE_AA)
                self.assertEqual([item["kind"] for item in events(image)],
                                 [expected] if expected else [])

    def test_squad_reward_and_roster_are_one_wipe_not_personal_kills(self):
        for text in ("敌方小队全灭", "ENEMY SQUAD ELIMINATED", "SQUAD WIPE"):
            with self.subTest(text=text):
                self.assertEqual(events(wipe(text)), [{"kind": "wipe", "t": 1.0}])
                self.assertFalse(events(wipe(text, roster=False)))

    def test_hidden_hud_spectator_and_unrelated_text(self):
        for image in (wipe("敌方小队全灭"), elimination("ELIMINATED")):
            image[:142] = 25
            self.assertFalse(events(image))
        self.assertFalse(events(panel()))
        self.assertFalse(events(elimination("SQUAD ELIMINATED")))

    def test_timing_is_local_and_requires_distinct_frames(self):
        detector = Confirmations()
        first, second = elimination("已消灭"), wipe("敌方小队全灭")
        detector.feed(1.0, first)
        detector.feed(1.0, first)
        detector.feed(4.0, first)
        self.assertFalse(detector.events())
        detector.feed(4.25, first)
        detector.feed(4.5, second)
        detector.feed(4.75, second)
        detector.feed(9.0, first)
        detector.feed(9.25, first)
        self.assertEqual(detector.events(), [
            {"kind": "eliminated", "t": 4.0},
            {"kind": "wipe", "t": 4.5},
            {"kind": "eliminated", "t": 9.0},
        ])
