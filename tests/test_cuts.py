import unittest

from cuts import plan


def hit(t, kind="kill", **fields):
    return {"kind": kind, "t": t, **fields}


def ranges(cuts):
    return [(cut["start"], cut["end"], cut["kills"]) for cut in cuts]


class TestCuts(unittest.TestCase):
    def test_r6_streak_chains_and_keeps_simultaneous_kills(self):
        events = [hit(22), hit(14), hit(14), hit(6), hit(31), hit(25, "death")]
        cuts = plan("r6", 40, events)
        self.assertEqual(ranges(cuts), [(2, 23.5, 4), (27, 32.5, 1)])
        self.assertIn("4 连杀", cuts[0]["reason"])
        self.assertEqual(cuts[1]["score"], 1.0)

    def test_r6_bounds_and_confidence(self):
        marks = [hit(1), hit(18, origin="vision", score=0.96), hit(39.9)]
        cuts = plan("r6", 40, marks, before=5, after=2)
        self.assertEqual(ranges(cuts), [(0, 3, 1), (13, 20, 1), (34.9, 40, 1)])
        self.assertAlmostEqual(cuts[1]["score"], 0.96)
        self.assertEqual(ranges(plan("r6", 40, [hit(5)], 3, 1)), [(2, 6, 1)])
        self.assertFalse(plan("r6", 12, [hit(2, "assist"), hit(5, "damage")]))

    def test_apex_tracks_first_hit_across_repositioning(self):
        events = [hit(9, "damage"), hit(29, "damage"), hit(44, "knockdown"),
                  hit(61), hit(61), hit(63, "assist"), hit(63.8, "victory")]
        cuts = plan("apex", 100, events)
        self.assertEqual(ranges(cuts), [(7.0, 63.8, 2)])
        self.assertIn("首次命中", cuts[0]["reason"])
        self.assertIn("1 击倒", cuts[0]["reason"])
        self.assertIn("1 助攻", cuts[0]["reason"])

    def test_apex_reset_after_death_and_long_silence(self):
        events = [hit(4, "knockdown"), hit(5, "death"), hit(8, "damage"), hit(12),
                  hit(33), hit(39, "victory"), hit(60, "knockdown")]
        cuts = plan("apex", 61, events, before=5, after=1)
        self.assertEqual(ranges(cuts), [(0, 5, 0), (6, 15, 1), (24, 36, 1), (51, 61, 0)])
        self.assertIn("缺少起手命中信号", cuts[2]["reason"])

    def test_apex_damage_requires_sustained_contact(self):
        self.assertFalse(plan("apex", 60, [
            hit(5, "death"), hit(14, "damage"), hit(14, "damage"), hit(16, "victory")
        ]))
        self.assertEqual(ranges(plan("apex", 30, [
            hit(5, "damage"), hit(5.1, "damage"), hit(5.3, "damage")
        ])), [(3, 8.3, 0)])

    def test_last_kill_may_be_credited_just_after_victory(self):
        events = [hit(9, "damage"), hit(11, "knockdown"), hit(15, "victory"),
                  hit(15.12), hit(15.25), hit(24)]
        self.assertEqual(ranges(plan("apex", 30, events)), [(7, 18.25, 2), (18.25, 27, 1)])

    def test_invalid_markers_never_generate_a_range(self):
        for game in ("r6", "apex"):
            self.assertFalse(plan(game, 20, [
                hit(20), hit(-1), hit(True), hit(float("nan")), hit(float("inf")),
                hit(10, "manual"), hit(5, score=float("nan")), hit(3, score=-1), {}, None,
            ]))
            self.assertFalse(plan(game, 0, [hit(0)]))
            self.assertFalse(plan(game, 10, []))
        self.assertFalse(plan("unknown", 20, [hit(10)]))


if __name__ == "__main__":
    unittest.main()
