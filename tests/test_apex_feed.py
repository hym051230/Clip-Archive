"""Generated HUD geometry only, with no recordings or player names."""

import unittest

import numpy as np

from apex_feed import ApexFeed


GOLD = (37, 155, 220)
GREEN = (22, 208, 59)


def blank():
    return np.full((540, 960, 3), 25, np.uint8)


def down(frame, row=0, x=825, personal=True):
    y = 84 + row * 12
    band = frame[y - 4:y + 4]
    band[:, x - 74:x - 41:2] = GOLD if personal else 220
    band[:, x - 34:x - 14:2] = 220
    band[:, x - 3:x + 3] = (30, 40, 180)
    band[:, x + 10:895:2] = 220


def settlement():
    frame = blank()
    for i, y in enumerate(range(84, 133, 12)):
        line = frame[y - 4:y + 4]
        line[:, 866:894:2] = GREEN
        if i < 2:
            # One generic bonus and one wipe bonus, neither has a player.
            line[:, 760 + i * 50:862:2] = 220
        elif i < 4:
            x = 715 + i * 10
            line[:, x - 36:x - 2:2] = GOLD
            line[:, x:x + 48:2] = 220
            line[:, x + 65:863:2] = 220
        else:
            line[:, 650:685:2] = GOLD
            line[:, 692:718:2] = 220
            line[:, 725:735] = GOLD
            line[:, 728:735:4] = 25
            line[:, 754:863:2] = 220
    return frame


class ApexFeedTests(unittest.TestCase):
    def test_personal_down_follows_scrolling_feed_but_not_a_teammates(self):
        detector, frame = ApexFeed(), blank()
        down(frame, personal=False)
        for t in (0, .25):
            self.assertEqual(detector.feed(t, frame), [])
        down(frame)
        hit, = detector.feed(1, frame)
        self.assertEqual(hit["box"], (834, 79, 895, 89))
        self.assertEqual(detector.events(), [])
        later = blank()
        down(later, row=2, x=826)
        down(later, row=0, x=846)
        for t in (1.25, 1.5, 2, 3):
            detector.feed(t, later)
        self.assertEqual([(e["kind"], e["t"]) for e in detector.events()],
                         [("knockdown", 1), ("knockdown", 1.25)])

    def test_three_personal_rows_below_two_bonuses_count_once(self):
        detector, frame = ApexFeed(), settlement()
        observations = detector.feed(10, frame)
        self.assertEqual([row["kind"] for row in observations],
                         ["bleedout", "bleedout", "elimination"])
        self.assertTrue(all(row["box"][2] == 863 for row in observations))
        self.assertTrue(all(row["stack"] for row in observations))
        self.assertEqual(detector.events(), [])
        for t in (10.25, 10.5, 11, 12):
            detector.feed(t, frame)
        event, = detector.events()
        self.assertEqual((event["kind"], event["t"], event["rpKills"], event["bleedouts"]),
                         ("squad_wipe", 10, 3, 2))
        self.assertNotIn("box", event)

    def test_magenta_recorder_icon_is_not_a_down(self):
        detector, frame = ApexFeed(), blank()
        down(frame)
        frame[80:88, 822:828] = (115, 32, 232)
        for t in (2, 2.25, 2.5):
            self.assertEqual(detector.feed(t, frame), [])
        self.assertEqual(detector.events(), [])

    def test_long_held_down_then_new_down_after_a_gap(self):
        detector, frame = ApexFeed(), blank()
        down(frame)
        for i in range(43):
            detector.feed(i / 4, frame)
        detector.feed(11, blank())
        detector.feed(12.5, frame)
        moved = blank()
        down(moved, row=2)
        detector.feed(12.75, moved)
        self.assertEqual([e["t"] for e in detector.events()], [0, 12.5])

    def test_unrelated_reward_below_stack_is_not_a_member(self):
        frame = settlement()
        frame[140:148] = frame[104:112]
        observations = ApexFeed().feed(1, frame)
        self.assertEqual([row.get("stack", False) for row in observations],
                         [True, True, True, False])

    def test_partial_rows_or_extra_bonus_do_not_make_a_third_kill(self):
        for region in ((92, 100, 810, 863),     # no wipe bonus
                       (104, 112, 698, 733),   # another player's name
                       (116, 124, 866, 894),   # no RP on one of the kills
                       (128, 136, 725, 735),   # no final elimination icon
                       (78, 140, 600, 863)):   # green suffixes alone
            with self.subTest(region=region):
                detector, frame = ApexFeed(), settlement()
                y0, y1, x0, x1 = region
                frame[y0:y1, x0:x1] = 25
                for t in (1, 1.25, 1.5):
                    self.assertFalse(any("stack" in row for row in detector.feed(t, frame)))
                self.assertEqual(detector.events(), [])

    def test_repeated_single_frame_flashes_far_apart_do_not_confirm(self):
        detector, frame = ApexFeed(), settlement()
        down(frame, row=5)
        for t in (2, 4, 6):
            detector.feed(t, frame)
        self.assertEqual(detector.events(), [])
