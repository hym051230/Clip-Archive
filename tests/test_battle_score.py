"""Whole-recording scoring, strict objective boundaries and safe library migration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import battle_score
from credits import needs_battle
from cuts import plan
from highlights import enrich
from metadata import _timed_events


def hit(t, **values):
    return dict(kind="kill", t=t, **values)


def sample(game, *marks):
    return dict(game=game, duration=95, events=list(marks), source="Medal")


def rank(clip, analysis):
    events = enrich(clip, analysis)
    return battle_score.score(clip, analysis, battle_score.DEFAULTS[clip["game"]], events)


class BattleScores(unittest.TestCase):
    def test_recorder_objectives_are_context_not_credits(self):
        events = _timed_events(55, [("defuserplanted", 15), ("bombdefused", 39)])
        self.assertEqual([e["kind"] for e in events], ["plant", "defuse"])
        self.assertEqual(plan("r6", 55, events), [])

    def test_relative_weights_persist_separately(self):
        with TemporaryDirectory() as folder:
            preferences = battle_score.ScoreWeights(folder)
            old = preferences.stamp
            weights = dict.fromkeys(battle_score.DEFAULTS["r6"], 0)
            for bad in [weights, dict(weights, ace=True), dict(weights, kills=-1),
                        dict(weights, kills=101), dict(weights, extra=1)]:
                with self.assertRaises(ValueError):
                    preferences.configure(dict(game="r6", weights=bad))
            self.assertEqual(preferences.stamp, old)
            preferences.configure(dict(game="r6", weights=dict(weights, kills=51)))
            again = battle_score.ScoreWeights(folder)
            self.assertNotEqual(again.stamp, old)
            self.assertEqual(again.games["apex"], battle_score.DEFAULTS["apex"])
            c = sample("r6", hit(5), hit(10))
            self.assertEqual(battle_score.score(c, {}, again.games["r6"])["rating"], 40)
            Path(again.path).write_text("bad", "utf8")
            self.assertEqual(battle_score.ScoreWeights(folder).games, battle_score.DEFAULTS)

    def test_apex_uses_delta_not_start_total_or_user_tags(self):
        c = sample("apex", hit(5))
        c["tagEdits"] = "残血反杀,团灭"
        score = rank(c, dict(damageStart=2150, damage=2450, damageDelta=300))
        self.assertEqual(score["components"]["damage"], 10)
        self.assertEqual(score["rating"], 20)
        self.assertEqual(score["confidence"], "review")
        self.assertEqual(rank(c, dict(damage=4000))["components"]["damage"], 0)
        self.assertIsNone(rank(sample("apex"), dict(damageDelta=600))["rating"])

    def test_same_tick_credits_and_confidence(self):
        c = sample("apex")
        events = [hit(5, score=.98, personalRP=True) for _ in range(3)]
        events.append(dict(t=5, kind="squad_wipe", verifiedWipe=True, score=.99))
        v = rank(c, dict(events=events))
        self.assertEqual(v["confidence"], "confirmed")
        self.assertEqual((v["components"]["wipe"], v["components"]["streak"]), (20, 10))
        self.assertEqual(sum(v["components"].values()), v["rating"])
        c["eventEdits"] = [hit(5), dict(kind="round_end", t=6), hit(7)]
        v = rank(c, dict(events=events))
        self.assertEqual(v["confidence"], "manual")
        self.assertEqual(v["components"]["streak"], 0)
        self.assertEqual(v["components"]["wipe"], 0)

    def test_r6_ace_requires_verified_round_and_win(self):
        events = [hit(t, score=.96, verifiedFeed=True) for t in (8, 14, 21, 33, 49)]
        c = sample("r6")
        v = rank(c, dict(events=events, intel=[dict(kind="win", t=50, score=.95)]))
        self.assertEqual(v["components"]["ace"], 20)
        self.assertIn("ACE", c["automaticTags"])
        self.assertEqual(rank(c, dict(events=events))["components"]["ace"], 15)
        split = events + [dict(t=15, kind="round_end", score=.98)]
        self.assertEqual(rank(c, dict(events=split))["components"]["ace"], 0)

    def test_assists_and_uncertain_hits_cannot_create_ace_tags(self):
        marks = [hit(t) for t in (3, 9, 16, 24, 31)]
        confirmed = [dict(e, score=.96) for e in marks[:4]]
        c = sample("r6", *marks)
        v = rank(c, dict(events=confirmed+[dict(kind="assist", t=31, score=.97)]))
        self.assertEqual((c["kills"], c["clipKills"]), (4,4))
        self.assertEqual(v["components"]["ace"], 0)
        self.assertNotIn("5K", c["keywords"])
        c = sample("r6")
        v = rank(c, dict(events=confirmed+[hit(31, score=.89)]))
        self.assertEqual((c["clipKills"], v["components"]["ace"]), (4, 0))

    def test_post_plant_requires_defense_and_explicit_completion(self):
        fight = [hit(30), dict(kind="defuse", t=40), dict(kind="victory", t=41)]
        plant = dict(kind="plant", t=20, defending=True, score=.95)
        good, = plan("r6", 60, fight, intel=[plant])
        self.assertIn("拆弹反杀", good["tags"])
        self.assertGreater(good["end"], 41)
        for events, cue in [(fight, dict(plant, defending=False)), (fight[:2], plant),
                            (fight[::2], plant), (fight+[dict(kind="round_end", t=25)], plant)]:
            cut, = plan("r6", 60, events, intel=[cue])
            self.assertNotIn("拆弹反杀", cut["tags"])

    def test_legacy_siege_results_checked_once_without_rewriting_manual_edits(self):
        c = dict(sample("r6", hit(20)), analyzed=True)
        self.assertTrue(needs_battle(c))
        self.assertFalse(needs_battle(dict(c, eventEdits=[hit(20)])))
        self.assertFalse(needs_battle(dict(c, killsEdited=True, kills=0)))
        enrich(c, dict(battleVersion=1))
        self.assertFalse(needs_battle(c))
