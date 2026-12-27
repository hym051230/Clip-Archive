import unittest

from cuts import plan


def hit(t, kind="kill", **fields):
    return {"kind": kind, "t": t, **fields}


def ranges(cuts):
    return [(cut["start"], cut["end"], cut["kills"]) for cut in cuts]


class TestCuts(unittest.TestCase):
    def test_apex_profile_padding_includes_burst_swap_and_resolution(self):
        profile = dict(mode="full", before=5, after=3, merge=True, safe=True)
        actions = [hit(10, "damage", score=.58), hit(12, "armor_break"), hit(13, "push"),
                   hit(14, "damage"), hit(15, "knockdown"), hit(17), hit(18, "squad_wipe")]
        evidence = [hit(9, "burst", end=9.7, score=.82), hit(13, "swap", score=.9)]
        cut, = plan("apex", 40, actions, profile=profile, intel=evidence)
        self.assertEqual((cut["start"], cut["end"], cut["kills"]), (4, 20, 1))
        self.assertTrue({"音画吻合", "换枪", "贴脸秒人", "破甲", "团灭", "击倒"} <= set(cut["tags"]))
        self.assertFalse(plan("apex", 40, [], profile=profile, intel=evidence))
        weak = [actions[0], hit(17)]
        self.assertTrue(plan("apex", 40, weak, profile=profile)[0]["preserved"])
        self.assertFalse(plan("apex", 40, weak, profile=profile, intel=evidence)[0].get("preserved"))

    def test_overlay_recovery_and_looting_do_not_split_live_play(self):
        profile = dict(mode="full", before=5, after=3, merge=True, safe=True)
        events = [hit(9, "damage"), hit(12, "menu", panel="inventory"), hit(13), hit(15)]
        cut, = plan("apex", 50, events, profile=profile, intel=[hit(12.5, "heal")])
        self.assertEqual(cut["ranges"], [dict(start=4, end=18)])
        self.assertIn("恢复生命", cut["tags"])
        for extra in ([hit(11, "menu", panel="map")],
                      [hit(23, "menu", panel="inventory"), hit(42, "damage"), hit(43)]):
            whole, = plan("apex", 50, events + extra, profile=profile)
            self.assertTrue(whole["preserved"])
        later = [hit(22, "armor_break", origin="vision"), hit(23, "menu", panel="loot"),
                 hit(26, "menu", panel="inventory"), hit(27, "armor_break", origin="vision")]
        cut, = plan("apex", 50, events + later, profile=profile)
        self.assertEqual(cut["ranges"], [dict(start=4, end=18)])

    def test_no_merge_keeps_distinct_kills_without_overlapping_or_losing_same_tick(self):
        profile = dict(mode="highlights", before=8, after=4, merge=False, safe=True)
        for game in ("r6", "apex"):
            actions = [hit(7, "damage"), hit(9), hit(11), hit(11)]
            a, b = plan(game, 35, actions, profile=profile)
            self.assertEqual([a["kills"], b["kills"]], [1, 2])
            self.assertLessEqual(a["end"], b["start"])
            self.assertLess(a["start"], 9)
            self.assertGreater(a["end"], 9)
            self.assertLessEqual(b["start"], 11)
            self.assertEqual(b["end"], 15)

    def test_preaim_and_movement_change_setup_not_credit_or_manual_markers(self):
        profile = dict(mode="highlights", before=4, after=1.5, merge=True, safe=False)
        early = [hit(5, "preaim", end=10.8, score=.83)]
        late = [hit(9, "approach", end=10.5, score=.83)]
        for intel, start, tag in ((early, 6, "预瞄候选"), (late, 8, "移动接敌")):
            cut, = plan("r6", 32, [hit(11)], profile=profile, intel=intel)
            self.assertIn(tag, cut["tags"])
            self.assertEqual((cut["start"], cut["end"], cut["kills"]), (start, 12.5, 1))
            self.assertFalse(plan("r6", 32, [], profile=profile, intel=intel))
            manual, = plan("r6", 32, [hit(11, origin="manual")], profile=profile, intel=intel)
            self.assertEqual((manual["start"], manual["tags"]), (7, ["击杀"]))
        long, = plan("r6", 32, [hit(11), hit(22)], profile=dict(profile, mode="full"), intel=early)
        self.assertEqual((long["start"], long["end"]), (4.5, 23.5))

    def test_padding_bounds_and_invalid_preferences(self):
        profile = dict(mode="highlights", before=20, after=15, merge=True, safe=False)
        for game in ("apex", "r6"):
            cut, = plan(game, 50, [hit(21)], profile=profile)
            self.assertEqual(cut["ranges"], [dict(start=1, end=36)])
            for invalid in ({}, dict(profile, before=True), dict(profile, merge=0),
                            dict(profile, after=float("nan")), dict(profile, before=20.01)):
                with self.assertRaises(ValueError):
                    plan(game, 50, [hit(21)], profile=invalid)

    def test_integer_clutch_and_explicit_win_keep_the_entire_finish(self):
        signals = [hit(12, "clutch", value=3, score=.94), hit(64, "win", score=.94)]
        kills = [hit(18), hit(38), hit(63), hit(63.5, "victory", origin="vision", score=.95)]
        win, = plan("r6", 70, kills, intel=signals)
        self.assertEqual(win["ranges"], [dict(start=11, end=65.5)])
        self.assertIn("1v3 翻盘", win["tags"])
        self.assertTrue(win["favoriteCandidate"])
        for other in (signals[:1], [signals[0], hit(64, "loss")],
                      [signals[0], hit(64, "win", score=.6)], [hit(12, "clutch", value=True), signals[1]]):
            ordinary = plan("r6", 70, kills, intel=other)
            self.assertEqual(len(ordinary), 3)
            self.assertFalse(any(c["favoriteCandidate"] for c in ordinary))
        self.assertFalse(plan("r6", 70, [], intel=signals))

    def test_ace_is_one_candidate_without_crossing_a_round(self):
        shots = [hit(t) for t in (8, 18, 33, 55, 65)]
        cut, = plan("r6", 100, shots)
        self.assertTrue(cut["favoriteCandidate"])
        self.assertIn("ACE 候选", cut["tags"])
        self.assertEqual(cut["kills"], 5)
        split = plan("r6", 100, shots + [hit(40, "round_end")])
        self.assertFalse(any(c["favoriteCandidate"] for c in split))

    def test_win_banner_can_precede_final_kill_in_a_multiround_replay(self):
        intel = [hit(6, "clutch", value=2), hit(24.75, "win")]
        finish, later = plan("r6", 70, [hit(10), hit(25), hit(58)], intel=intel)
        self.assertEqual(finish["ranges"], [dict(start=5, end=26.5)])
        self.assertEqual(finish["kills"], 2)
        self.assertIn("1v2 翻盘", finish["tags"])
        self.assertEqual(later["ranges"], [dict(start=54, end=59.5)])

    def test_r6_bonus_attaches_to_personal_kill_only(self):
        evidence = [hit(5.7, "penetration", score=.93), hit(6, "headshot", score=.94)]
        self.assertFalse(plan("r6", 25, [], intel=evidence))
        one, two = plan("r6", 25, [hit(5), hit(16, longshot=True)], intel=evidence)
        self.assertEqual((one["start"], one["end"]), (1, 6.5))
        self.assertIn("穿墙候选", one["tags"])
        self.assertIn("爆头", one["tags"])
        self.assertIn("远距候选", two["tags"])
        self.assertNotIn("穿墙候选", two["tags"])
        manual, = plan("r6", 25, [hit(5, origin="manual")], intel=evidence)
        self.assertEqual(manual["tags"], ["击杀"])

    def test_apex_armor_and_reload_bridge_only_bounded_tactical_pauses(self):
        marks = [hit(10, "armor_break"), hit(14, "reload"), hit(32, "reposition"),
                 hit(34, "knockdown"), hit(35), hit(35.3), hit(37, "squad_wipe")]
        cut, = plan("apex", 50, marks)
        self.assertEqual((cut["start"], cut["end"]), (6, 38.5))
        self.assertTrue({"破甲", "换弹", "拉扯", "团灭"} <= set(cut["tags"]))
        hint, = plan("apex", 50, marks[:-1])
        self.assertIn("团灭候选", hint["tags"])
        self.assertNotIn("团灭", hint["tags"])
        self.assertFalse(plan("apex", 50, [*marks[:3], marks[-1]]))
        self.assertEqual(ranges(plan("apex", 50, [*marks[:2], hit(35)])), [(26, 38, 1)])

    def test_uncertain_apex_menus_do_not_cut_a_live_fight(self):
        for attributes in (dict(panel="inventory"), dict(panel="unknown"), dict(score=.88),
                           dict(reason="物品栏或队伍面板"), dict(origin="vision", score=.99)):
            actions = [hit(6, "damage"), hit(10), hit(11, "menu", **attributes), hit(14)]
            self.assertEqual(ranges(plan("apex", 20, actions)), [(4, 17, 2)])

    def test_condensed_cuts_leave_unrelated_travel_in_the_gap(self):
        events = [hit(6, "damage"), hit(18, "push"), hit(35)]
        full, = plan("apex", 40, events)
        short, = plan("apex", 40, events, mode="highlights")
        self.assertEqual(full["ranges"], [dict(start=4, end=38)])
        self.assertEqual(len(short["ranges"]), 2)
        self.assertFalse(any(r["start"] <= 18 < r["end"] for r in short["ranges"]))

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
