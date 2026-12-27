import unittest

from cuts import plan


def hit(t, kind="kill", **fields):
    return {"kind": kind, "t": t, **fields}


def ranges(cuts):
    return [(cut["start"], cut["end"], cut["kills"]) for cut in cuts]


class TestCuts(unittest.TestCase):
    def test_headshot_requires_a_confirmed_kill(self):
        from metadata import _outplayed_events
        marks = _outplayed_events({"type": "replay", "startTime": 0, "endTime": 16,
                                   "events": [{"type": "headshot", "time": 2300},
                                              {"type": "kill", "time": 4000, "isHeadshot": True}]})
        self.assertEqual(marks, [hit(4, headshot=True)])
        for game in ("r6", "apex"):
            normal, = plan(game, 16, [hit(4)])
            special, = plan(game, 16, marks)
            self.assertEqual(special["kills"], 1)
            self.assertIn("爆头", special["tags"])
            self.assertGreater(special["rating"], normal["rating"])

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

    def test_r6_final_victory_keeps_user_tail(self):
        events = [hit(5), hit(7), hit(7.2, "victory")]
        self.assertEqual(ranges(plan("r6", 15, events, after=1.5)), [(1, 8.5, 2)])
        self.assertEqual(ranges(plan("r6", 8, events, after=2)), [(1, 8, 2)])

    def test_r6_streak_resets_at_a_round_boundary(self):
        for kind in ("death", "victory", "round_end", "menu"):
            with self.subTest(kind=kind):
                cuts = plan("r6", 20, [hit(6), hit(7, kind), hit(9)])
                self.assertEqual([c["kills"] for c in cuts], [1, 1])
                self.assertLessEqual(cuts[0]["end"], 7)
                self.assertGreaterEqual(cuts[1]["start"], 7)
                for c in cuts:
                    self.assertEqual(c["ranges"], [{"start": c["start"], "end": c["end"]}])

    def test_r6_fast_streak_is_rated_separately_from_confidence(self):
        one, slow, fast = plan("r6", 55, [hit(6), hit(17), hit(25), hit(40, score=.6), hit(41)])
        self.assertIn("连杀", slow["tags"])
        self.assertIn("快速连杀", fast["tags"])
        self.assertLess(one["rating"], slow["rating"])
        self.assertLess(slow["rating"], fast["rating"])
        self.assertEqual(fast["score"], .8)
        self.assertEqual(fast["ranges"], [{"start": 36, "end": 42.5}])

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

    def test_signals_without_fights_never_create_cuts(self):
        signals = [hit(2, "push"), hit(5, "low_health"), hit(8, "menu")]
        for game in ("r6", "apex"):
            for mode in ("full", "highlights", "clutch"):
                self.assertEqual(plan(game, 20, signals + [hit(3, "damage")], mode=mode), [])
        with self.assertRaises(ValueError):
            plan("apex", 10, [hit(5)], mode="unknown")

    def test_apex_push_can_bridge_a_gap_only_between_contacts(self):
        events = [hit(8, "damage"), hit(17, "push", score=.7), hit(36), hit(40, "push")]
        cut, = plan("apex", 50, events)
        self.assertEqual(cut["ranges"], [{"start": 6, "end": 39}])
        self.assertIn("前压", cut["tags"])
        self.assertEqual(cut["score"], 1)
        self.assertEqual(ranges(plan("apex", 50, [events[0], events[2]])), [(27, 39, 1)])
        self.assertEqual(ranges(plan("apex", 60, events[:2] + [hit(48)])), [(39, 51, 1)])
        self.assertEqual(ranges(plan("apex", 50, events + [hit(23, "menu")])), [(27, 39, 1)])

    def test_map_overlay_stays_in_the_same_apex_fight(self):
        for overlay in ({"reason": "地图面板"}, {"panel": "map"}):
            events = [hit(6, "damage"), hit(9, "knockdown"), hit(12), hit(12.4),
                      {**hit(13, "menu"), **overlay}, hit(13.5, "damage"), hit(16),
                      {**hit(18, "menu"), "reason": "战利品列表"}]
            cut, = plan("apex", 35, events)
            self.assertEqual(cut["ranges"], [{"start": 4, "end": 17.8}])
            self.assertEqual(cut["kills"], 3)
            self.assertEqual(len(plan("r6", 35, events)), 2)

    def test_apex_menu_cuts_early_without_losing_delayed_kills(self):
        events = [hit(2, "damage"), hit(10), hit(11, "menu"), hit(17)]
        for mode in ("full", "highlights", "clutch"):
            a, b = plan("apex", 30, events, mode=mode)
            self.assertAlmostEqual(a["end"], 10.8)
            self.assertEqual(a["ranges"][-1]["end"], a["end"])
            self.assertGreaterEqual(b["start"], 11)
            self.assertEqual([a["kills"], b["kills"]], [1, 1])
            c, = plan("apex", 30, [hit(5, "victory"), hit(5.1), hit(5.15, "menu")], mode=mode)
            self.assertGreater(c["end"], 5.1)
            self.assertLessEqual(c["end"], 5.15)
            self.assertEqual(c["kills"], 1)

    def test_condensed_modes_keep_setup_and_final_streak_in_order(self):
        events = [hit(8, "damage"), hit(9, "damage"), hit(24, "knockdown"), hit(25), hit(33)]
        full, = plan("apex", 40, events)
        self.assertEqual(full["ranges"], [{"start": 6, "end": 36}])
        for mode in ("highlights", "clutch"):
            cut, = plan("apex", 40, events, mode=mode)
            first, last = cut["ranges"]
            self.assertLess(first["start"], 8)
            self.assertGreater(first["end"], 9)
            self.assertLess(first["end"], last["start"])
            self.assertLess(last["start"], 24)
            self.assertGreater(last["end"], 33)
            self.assertEqual((cut["start"], cut["end"]), (first["start"], last["end"]))
            self.assertEqual(cut["kills"], 2)

    def test_clutch_prefers_verified_fight_signals_and_retains_other_cuts(self):
        events = [hit(7), hit(8, "low_health"), hit(20, "death"), hit(23, "damage"),
                  hit(24, "push"), hit(26, "low_health"), hit(30), hit(32)]
        first, last = plan("apex", 50, events)
        self.assertNotIn("低血量", first["tags"])
        self.assertGreater(last["rating"], first["rating"])
        self.assertLessEqual(last["rating"], 100)
        self.assertIsInstance(last["rating"], int)
        standout, fallback = plan("apex", 50, events, mode="clutch")
        self.assertEqual(standout["kills"], 2)
        self.assertTrue({"前压", "低血量", "快速连杀"}.issubset(standout["tags"]))
        self.assertEqual(fallback["tags"], first["tags"])

    def test_sixteen_section_cap_merges_smallest_gaps_first(self):
        points = [5, 13] + list(range(29, 270, 16))
        markers = [hit(t, "damage") for t in points] + [hit(points[-1] + 2)]
        cut, = plan("apex", 300, markers, mode="highlights")
        kept = cut["ranges"]
        self.assertEqual(len(kept), 16)
        self.assertGreater(kept[0]["end"], 13)
        self.assertTrue(all(a["end"] < b["start"] for a, b in zip(kept, kept[1:])))
        for marker in markers:
            self.assertTrue(any(s["start"] <= marker["t"] <= s["end"] for s in kept))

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
