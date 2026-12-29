"""Generated HUD geometry only, with no recordings or player names."""

import unittest

import cv2
import numpy as np

from apex_feed import ApexFeed


GOLD = (37, 155, 220)
GREEN = (22, 208, 59)


def blank():
    return np.full((540, 960, 3), 25, np.uint8)


def _lettering(value, width=None):
    """Rasterize actual letters, tightly cropped and aligned to the HUD."""
    bitmap = np.zeros((40, 700), np.uint8)
    cv2.putText(bitmap, value, (3, 27), cv2.FONT_HERSHEY_SIMPLEX, 1, 255, 3, cv2.LINE_AA)
    x, y, w, h = cv2.boundingRect(bitmap)
    return cv2.resize(bitmap[y:y+h, x:x+w], (width or round(w * .30), 8),
                      interpolation=cv2.INTER_AREA)


def feed_frame(*rows, ranked=False):
    """Rows are (kind, target, optional label) tuples, ordered top to bottom."""
    frame = blank()
    for index, (kind, target, *caption) in enumerate(rows):
        y = 84 + 12 * index
        line = frame[y-4:y+4, 585:925]

        def write(right, value, color=(245, 245, 245), width=None):
            ink = _lettering(value, width)
            left = right - ink.shape[1]
            line[:, left:right] = 25 + (np.asarray(color) - 25) * (ink[:, :, None] / 255)
            return left

        right = 310 if ranked else 322
        if ranked and kind != "knockdown":
            write(right, "+18 RP", GREEN, 29)
            right = 278
        if kind == "wipe_bonus":
            title = caption[0] if caption else "Squad Eliminated"
            write(right, title, (245, 245, 245) if ranked else GREEN)
            continue
        start = write(right, target)
        if ranked and kind != "knockdown":
            line[1:7, start-13:start-4] = (168, 142, 35)
            start -= 16
        if kind == "bleedout":
            label = caption[0] if caption else "[Bleed Out]"
            left = write(start - 2, label)
            write(left - 3, "PLAYER", GOLD)
        else:
            if kind == "knockdown":
                line[:, start-12:start-6] = (25, 30, 207)
                start -= 16
            write(start - 39, "PLAYER", GOLD)
            line[2:5, start-30:start-8] = 235
            line[5:7, start-25:start-21] = 235
    return frame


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
    def test_english_variants_keep_target_width_with_and_without_rp(self):
        for ranked in (False, True):
            for label in ("[Bleed Out]", "[Bleedout]", "[Bleed out]"):
                with self.subTest(ranked=ranked, label=label):
                    detector = ApexFeed("ranked" if ranked else "unranked")
                    first = feed_frame(("knockdown", "Opponent22"), ranked=ranked)
                    second = feed_frame(("bleedout", "Opponent22", label), ranked=ranked)
                    down_row, = detector.feed(1, first)
                    bleed, = detector.feed(3, second)
                    self.assertEqual((down_row["kind"], bleed["kind"]), ("knockdown", "bleedout"))
                    self.assertEqual(bool(bleed.get("unranked")), not ranked)
                    down_width = down_row["box"][2] - down_row["box"][0]
                    bleed_width = bleed["box"][2] - bleed["box"][0]
                    self.assertLessEqual(abs(down_width - bleed_width), 2)

    def test_english_ranked_direct_finish_without_skull(self):
        rows = (("wipe_bonus", ""), ("bleedout", "First"), ("bleedout", "Second"),
                ("elimination", "Third"))
        frame = feed_frame(*rows, ranked=True)
        detector = ApexFeed()
        observed = detector.feed(3, frame)
        self.assertEqual([r["kind"] for r in observed if r.get("stack")],
                         ["bleedout", "bleedout", "elimination"])
        detector.feed(3.25, frame)
        event, = detector.events()
        self.assertEqual(event["rpKills"], 3)
        self.assertEqual(ApexFeed("unranked").feed(3, frame), [])

    def test_unranked_notification_is_context_without_personal_rp(self):
        frame = feed_frame(("bleedout", "First"), ("wipe_bonus", ""),
                           ("elimination", "Second"), ("knockdown", "First"))
        # Cyan teammate finishes. The local portrait has a lime trim.
        area = frame[104:112, 585:907]
        b, g, r = cv2.split(area.astype(np.int16))
        area[r - b > 28] = (199, 199, 27)
        cv2.line(frame, (30, 498), (44, 518), (53, 169, 130), 5)
        detector = ApexFeed("unranked")
        bleed, wipe, finish, knock = detector.feed(0, frame)
        self.assertEqual([r["kind"] for r in (bleed, wipe, finish, knock)],
                         ["bleedout", "wipe_bonus", "elimination", "knockdown"])
        self.assertTrue(all(r["unranked"] and r["localColor"] == "lime" and "stack" not in r
                            for r in (bleed, wipe, finish, knock)))
        self.assertEqual((finish["actorColor"], finish["teammate"]), ("cyan", True))
        self.assertEqual(knock["actorColor"], "gold")
        self.assertNotIn("actorColor", wipe)
        detector.feed(.25, frame)
        self.assertFalse(any("rpKills" in e for e in detector.events()))

    def test_missing_down_icon_does_not_become_a_direct_finish(self):
        frame = feed_frame(("knockdown", "First"))
        band = frame[80:88]
        band[np.all(band == (25, 30, 207), axis=2)] = 25
        self.assertEqual(ApexFeed().feed(2, frame), [])

    def test_unrelated_labels_are_neither_bleedouts_nor_wipes(self):
        for ranked in (False, True):
            for label in ("[Death Box]", "[Finisher]", "[Nox Gas]", "[Unknown]"):
                with self.subTest(ranked=ranked, label=label):
                    image = feed_frame(("bleedout", "EnemyOne", label), ranked=ranked)
                    self.assertEqual(ApexFeed().feed(1, image), [])
            for title in ("Another squad", "Squad attacked", "Enemy eliminated", "Eliminated"):
                with self.subTest(ranked=ranked, title=title):
                    image = feed_frame(("wipe_bonus", "", title), ("bleedout", "One"),
                                       ("bleedout", "Two"), ("elimination", "Three"), ranked=ranked)
                    self.assertFalse(any(row.get("stack") or row["kind"] == "wipe_bonus"
                                         for row in ApexFeed().feed(1, image)))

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
