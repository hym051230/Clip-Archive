"""Synthetic samples for the Siege player bar, round result and bonuses."""
import unittest

import cv2
import numpy as np

from siegeintel import SiegeIntel
if __package__:
    from .test_r6vision import frame, notice
else:
    from test_r6vision import frame, notice


def observe(image, n=5):
    tracker = SiegeIntel()
    for i in range(n):
        tracker.feed(i / 4, image)
    return tracker.events()


def hud(teammates, opponents):
    image = frame()
    for xs, survivors, team in [((281, 307, 332, 358, 383), teammates, 0),
                               ((578, 603, 629, 654, 680), opponents, 2)]:
        for i, x in enumerate(xs):
            patch = image[73:83, x-6:x+6, team]
            patch[:] = 180
            if i >= 5 - survivors:
                continue
            # An eliminated slot contains a team-colored cross.
            patch[:] = 86
            for j in range(1, 9):
                k = int(round((j-4.5) * 1.35 + 5.5))
                patch[j, k] = patch[j, 11-k] = 250
            patch[:] = cv2.GaussianBlur(patch, (3, 3), .65)
    return image


class TestSiegeIntel(unittest.TestCase):
    def test_planted_requires_red_timer_diamond_and_visible_team_side(self):
        image = frame()
        image[54:83, 452:510] = (37, 17, 219)
        self.assertFalse(observe(image))
        cv2.fillConvexPoly(image, np.array([[480, 63], [485, 68], [480, 73], [476, 68]],
                                            np.int32), (37, 218, 244))
        self.assertFalse(observe(image))
        image[61:75, 407:417] = 235
        self.assertFalse(observe(image, 2))
        planted, = observe(image, 28)
        self.assertEqual((planted["kind"], planted["defending"]), ("plant", True))
        image[61:75, 402:423] = 55
        for a, b in ((403, 420), (420, 403)):
            cv2.line(image, (a, 61), (b, 74), (255, 255, 255), 2)
        attack, = observe(image)
        self.assertEqual((attack["kind"], attack["defending"]), ("plant", False))
        image[54:83, 452:510] = (37, 17, 219)
        self.assertFalse(observe(image))

    def test_penetration_requires_kill_bonus_and_matching_width(self):
        image = frame()
        notice(image)
        text = image[307:312, 737:798]
        text[1:4, 15:57:2] = 220
        self.assertFalse(observe(image))
        digits = image[307:312, 798:810]
        digits[:, 6] = 225
        digits[1:4, 3] = digits[2, 1:5] = 215
        digits[:, 8] = digits[:, 10] = digits[[0, 4], 9] = 215
        self.assertEqual([e["kind"] for e in observe(image)], ["penetration"])
        text[1:4, 5:15:2] = 220  # Longer "Carrier Denied" caption.
        self.assertFalse(observe(image))
        image[282:302] = 55
        self.assertFalse(observe(image))

    def test_clutch_needs_all_four_crosses_and_only_reports_initial_odds(self):
        tracker = SiegeIntel()
        for i, remaining in enumerate((3, 3, 3, 2, 2, 2, 1, 1, 1)):
            tracker.feed(i / 4, hud(1, remaining))
        event, = tracker.events()
        self.assertEqual((event["kind"], event["value"]), ("clutch", 3))
        self.assertFalse(observe(hud(2, 3)))
        self.assertFalse(observe(hud(0, 2)))
        self.assertFalse(observe(hud(1, 4), 2))

    def test_win_needs_word_shape_not_just_a_result_bar(self):
        image = frame()
        image[230:251, 437:560:2] = 255
        image[230:251, 386:391] = 255
        image[246:251, 386:407] = 255  # L
        image[230:251, 413:418] = 255
        image[230:251, 427:432] = 255
        self.assertFalse(observe(image))
        image[229:252, 385:412] = 55
        for a, b in ((389, 393), (398, 393), (398, 404), (409, 404)):
            cv2.line(image, (a, 231), (b, 249), (255, 255, 255), 4)
        self.assertEqual([e["kind"] for e in observe(image)], ["win"])

    def test_loss_needs_positive_lost_letter_evidence(self):
        image = frame()
        image[230:251, 446:560:2] = 255
        letters = image[229:252, 385:451]
        letters[1:22, 1:6] = 255
        letters[20:22, 1:14] = 255
        cv2.rectangle(letters, (18, 3), (30, 19), (255, 255, 255), 4)
        self.assertFalse(observe(image))
        letters[1:5, 54:66] = 255
        letters[4:22, 59:63] = 255
        self.assertFalse(observe(image, 2))
        self.assertEqual([e["kind"] for e in observe(image)], ["loss"])

    def test_health_needs_stable_personal_slot_and_keeps_only_lowest(self):
        image = frame()
        image[80:82, 376:391] = (140, 124, 74)
        image[77, 374:392] = 220
        self.assertFalse(observe(image))
        image[55:57, 376:391] = 140
        tracker = SiegeIntel()
        for i, length in enumerate([18, 18, 18, 9, 9, 9, 2, 2]):
            image[77, 374:392] = 70
            image[77, 374:374+length] = (60, 30, 190) if length == 2 else 220
            tracker.feed(i / 4, image)
        lowest, = tracker.events()
        self.assertEqual((lowest["kind"], lowest["value"]), ("health", 50))
        tracker.feed(2, image)
        low, = tracker.events()
        self.assertEqual(low["value"], 10)
        image[77, 381:383] = 220
        self.assertFalse(observe(image))

    def test_headshot_requires_kill_and_caption_and_bonus(self):
        image = frame()
        notice(image)
        self.assertFalse(observe(image))
        bonus = np.array([[int(c) for c in line] for line in (
            "000011100110", "011000111011", "111101101001", "011011001011", "000011110110",
        )], np.uint8)
        image[307:312, 798:810] = (55 + 180*bonus)[:, :, None]
        self.assertFalse(observe(image))
        image[307:312, 755:770:2] = 225
        image[307:312, 775:791:2] = 225
        self.assertEqual([e["kind"] for e in observe(image, 27)], ["headshot"])
        image[282:302] = 55
        self.assertFalse(observe(image))


if __name__ == "__main__":
    unittest.main()
