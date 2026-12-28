"""Smart Editing 4.0. Synthetic, clip-relative events only."""
import json
import unittest

from cuts import plan


def event(t, kind="kill", **kw):
    return dict(t=t, kind=kind, **kw)


def flash(t, end, score=.85):
    return event(t, "crossfire", end=end, score=score)


APEX = dict(mode="full", before=5, after=3, safe=True, merge=True)
SIEGE = dict(mode="highlights", before=4, after=1.5, safe=False, merge=True)


class PlanningTests(unittest.TestCase):
    def test_tactical_reset_survives_condensing_but_cannot_join_unrelated_fights(self):
        events = [event(10, "damage"), event(13, "reload"), event(33, "push"),
                  event(39, "reposition"), event(44, "push"), event(47, "knockdown"), event(48)]
        intel = [event(20, "swap", score=.9), event(26, "heal", score=.83)]
        for mode in ("full", "highlights", "clutch"):
            p = dict(APEX, mode=mode)
            cut, = plan("apex", 70, events, profile=p, intel=intel)
            self.assertEqual(cut["ranges"], [dict(start=5, end=51)])
            self.assertEqual((cut["kills"], cut["scene"]), (1, "extended"))
            self.assertIn("bridge", cut["decisions"])
            self.assertTrue({"多阶段交战", "换枪", "换弹", "恢复生命", "前压"} <= set(cut["tags"]))
            # Missing setup, implausibly long travel, weak evidence and death
            # must not keep two separate fights together.
            for marks, cues in [(events, intel[1:]), (events[:5] + [event(54)], intel),
                                (events, [event(20, "swap", score=.57), intel[1]]),
                                (events + [event(27, "death")], intel)]:
                limited, = plan("apex", 70, marks, profile=dict(p, safe=False), intel=cues)
                self.assertNotIn("bridge", limited["decisions"])
                self.assertGreater(limited["start"], 30)

    def test_condensed_mode_keeps_tactical_pause_but_removes_unexplained_gap(self):
        p = dict(APEX, mode="highlights")
        events = [event(8, "damage"), event(26, "knockdown"), event(27)]
        short, = plan("apex", 50, events, profile=p)
        self.assertEqual(len(short["ranges"]), 2)
        self.assertIn("compact", short["decisions"])
        tactical = events + [event(10, "reload"), event(19, "push")]
        linked, = plan("apex", 50, tactical, profile=p, intel=[event(15, "swap")])
        self.assertEqual(linked["ranges"], [dict(start=3, end=30)])
        self.assertIn("bridge", linked["decisions"])
        self.assertNotIn("compact", linked["decisions"])

    def test_crossfire_uses_independent_anchor_and_does_not_inflate_confidence(self):
        actions = [event(10, "damage", score=.82), event(16, score=.94)]
        intel = [flash(7, 9.5), flash(15.8, 16.75)]
        cut, = plan("apex", 35, actions, profile=APEX, intel=intel)
        self.assertEqual(cut["ranges"], [dict(start=2, end=19.75)])
        self.assertIn("持续交火", cut["tags"])
        self.assertIn("setup", cut["decisions"])
        self.assertEqual((cut["score"], cut["kills"]), (.88, 1))
        self.assertEqual(cut["evidence"][0], intel[0])
        weak, = plan("apex", 35, [event(10, "damage", score=.58), actions[1]], profile=APEX, intel=intel)
        self.assertTrue(weak["preserved"])
        self.assertEqual(weak["decisions"], ["uncertain"])
        zero, = plan("apex", 35, actions, profile=dict(APEX, before=0, after=0), intel=intel)
        self.assertEqual(zero["ranges"], [dict(start=10, end=16.12)])

    def test_stale_invalid_or_manual_crossfire_is_discarded(self):
        for game, profile in (("apex", APEX), ("r6", SIEGE)):
            actions = [event(10, "damage"), event(13)]
            for cue in (flash(1, 3), flash(8, 9, .79), flash(8, 8.01), flash(8, 7),
                        flash(2, 9), flash(8, float("nan")), event(9, "crossfire"),
                        event(9, "crossfire", end=9.5)):
                with self.subTest(game=game, cue=cue):
                    cut, = plan(game, 30, actions, profile=profile, intel=[cue])
                    self.assertNotIn("持续交火", cut["tags"])
            manual, = plan(game, 30, [event(13, origin="manual")], profile=profile, intel=[flash(11, 12.5)])
            self.assertNotIn("持续交火", manual["tags"])
            self.assertEqual(manual["decisions"], ["manual"])
            self.assertFalse(plan(game, 30, [], profile=profile,
                                  intel=[flash(11, 12.5), event(13), event(13.2, "headshot")]))
            for mark in (event(13, origin="vision", score=.35), event(13, origin="audio")):
                self.assertFalse(plan(game, 30, [mark], profile=profile, intel=[flash(11, 12.5)]))

    def test_map_evidence_and_old_panel_names_protect_source_even_in_compact_mode(self):
        events = [event(10, "damage"), event(14), event(18)]
        for menu in (event(8, "menu", panel="map", end=10.3), event(11, "menu", reason="地图面板")):
            cut, = plan("apex", 40, events + [menu], profile=dict(APEX, mode="highlights"))
            self.assertTrue(cut["preserved"])
            self.assertEqual(cut["decisions"], ["map"])
            self.assertEqual(cut["ranges"], [dict(start=0, end=40)])
            self.assertEqual(cut["kills"], 2)
            self.assertIn("map", {e["kind"] for e in cut["evidence"]})
            explicit, = plan("apex", 40, events + [menu], profile=dict(APEX, safe=False))
            self.assertEqual(explicit["ranges"], [dict(start=5, end=21)])
        normal, = plan("apex", 40, events + [event(32, "menu", panel="map")], profile=APEX)
        self.assertFalse(normal.get("preserved"))
        overlay, = plan("apex", 40, events + [event(9, "menu", panel="inventory")],
                        profile=APEX, intel=[flash(8, 9.5)])
        self.assertNotIn("持续交火", overlay["tags"])
        self.assertEqual(overlay["start"], 5)
        for interrupted in ([event(29, "menu", panel="inventory")], [event(29, "heal")]):
            cut, = plan("apex", 60, events + [event(44, "damage"), event(48)] + interrupted, profile=APEX)
            self.assertEqual(cut["decisions"], ["gap"])

    def test_apex_names_and_pads_each_scene_in_a_single_recording(self):
        p = dict(APEX, scenes={"duel": dict(before=2, after=1), "streak": dict(before=7, after=2),
                               "extended": dict(before=9, after=5)})
        marks = [event(10, "damage"), event(11), event(15, "death"),
                 event(30, "damage"), event(40, "knockdown"), event(41, "knockdown"), event(43),
                 event(46, "death"), event(60, "damage"), event(77)]
        cuts = plan("apex", 90, marks, profile=p)
        self.assertEqual([(c["scene"], c["start"], c["end"]) for c in cuts],
                         [("duel", 8, 12), ("streak", 23, 45), ("extended", 51, 82)])

    def test_r6_timing_requires_both_movement_and_aim_area_feedback_for_longer_streak(self):
        shots = [event(10), event(20)]
        for kind in ("preaim", "approach"):
            intel = [event(13, kind, end=19.2, score=.82), flash(18.5, 19.9)]
            combined, = plan("r6", 40, shots, intel=intel, profile=SIEGE)
            self.assertEqual(combined["ranges"], [dict(start=6, end=21.5)])
            self.assertTrue({"bridge", "streak"} <= set(combined["decisions"]))
            self.assertEqual((combined["scene"], combined["kills"]), ("streak", 2))
            self.assertIn(kind, {e["kind"] for e in combined["evidence"]})
            for cues, p in ((intel[:1], SIEGE), (intel[1:], SIEGE), (intel, dict(SIEGE, merge=False))):
                self.assertEqual(len(plan("r6", 40, shots, intel=cues, profile=p)), 2)
            for boundary in ("death", "menu", "round_end", "loss"):
                a, b = plan("r6", 40, shots + [event(14, boundary)], intel=intel, profile=SIEGE)
                self.assertLessEqual(a["end"], 14)
                self.assertGreaterEqual(b["start"], 14)
                self.assertNotIn(kind, {e["kind"] for e in b["evidence"]})

    def test_siege_learns_different_handles_for_ordinary_streak_and_clutch(self):
        p = dict(SIEGE, scenes={"duel": dict(before=2, after=1), "clutch": dict(before=7, after=4),
                                "streak": dict(before=3)})
        actions = [event(5), event(19), event(25), event(46), event(48)]
        cues = [event(15, "clutch", value=2, score=.93), event(26, "win", score=.95)]
        cuts = plan("r6", 60, actions, profile=p, intel=cues)
        self.assertEqual([(c["scene"], c["start"], c["end"]) for c in cuts],
                         [("duel", 3, 6), ("clutch", 12, 30), ("streak", 43, 49.5)])
        self.assertIn("clutch", cuts[1]["decisions"])
        self.assertEqual(cuts[1]["evidence"][-1], cues[-1])
        self.assertTrue(cuts[1]["favoriteCandidate"])
        impossible = plan("r6", 60, actions, profile=p, intel=[dict(cues[0], value=1), cues[1]])
        self.assertFalse(any(c.get("favoriteCandidate") for c in impossible))

    def test_round_barriers_prevent_stale_bonuses_and_setup_leaking_between_duels(self):
        actions = [event(10), event(10.5, "death"), event(12)]
        cues = [event(11, "headshot"), flash(10.1, 11.9)]
        old, new = plan("r6", 24, actions, intel=cues, profile=SIEGE)
        self.assertFalse({"持续交火", "爆头"} & set(old["tags"] + new["tags"]))
        self.assertEqual((old["kills"], new["kills"]), (1, 1))

    def test_evidence_is_bounded_and_excludes_untrusted_detector_text(self):
        actions = [event(i, "damage", reason="private marker") for i in range(1, 40)] + [event(41)]
        cut, = plan("apex", 50, actions, profile=APEX)
        self.assertLessEqual(len(cut["evidence"]), 12)
        self.assertEqual([cut["evidence"][i]["kind"] for i in (0, -1)], ["damage", "kill"])
        self.assertNotIn("private marker", json.dumps(cut, allow_nan=False))

    def test_invalid_scene_settings_are_rejected(self):
        for value in (None, {"duel": []}, {"duel": dict(before=-1)}, {"duel": dict(after=16)},
                      {"streak": {"before": True}}, {"unknown": {}}):
            with self.assertRaises(ValueError):
                plan("apex", 50, [event(9)], profile=dict(APEX, scenes=value))
