"""Portable synthetic HUD and search fixtures. Never read the user's library."""

import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from apexrank import rank_label, read_badge
from apexstats import ApexStats, _damage, health_percent
from archive import Archive
from highlights import enrich


def badge(color=(158, 133, 100)):
    frame = np.full((540, 960, 3), 28, np.uint8)
    for x in range(916, 940):
        delta = 66 if abs(x - 927.5) < 6 else -66
        frame[6:26, x] = np.array(color) + delta
    frame[49, 911:945] = 173
    frame[30:35, 927:929] = 218
    return frame


class HudTests(unittest.TestCase):
    def test_blank_or_unranked_does_not_get_a_rank(self):
        self.assertIsNone(read_badge(np.full((540, 960, 3), 200, np.uint8)))
        frame = badge()
        frame[49] = 0
        self.assertIsNone(read_badge(frame))
        self.assertIsNone(rank_label({"game": "r6"}, [badge()]))

    def test_require_different_frames_and_consistent_tiers(self):
        clip = {"game": "apex"}
        f, g = badge(), badge()
        self.assertFalse(rank_label(clip, [f, g])["auto"])
        g[260, 276] = 0
        verdict = rank_label(clip, [f, g])
        self.assertTrue(verdict["auto"])
        self.assertEqual(verdict["value"], "钻石 I")
        self.assertIsNone(rank_label(clip, [f, badge((149, 140, 67))]))
        self.assertIsNone(rank_label(dict(clip, rank="黄金"), [f, g]))

    def test_health_reads_only_the_live_white_bar(self):
        frame = np.full((540, 960, 3), 32, np.uint8)
        self.assertIsNone(health_percent(frame))
        frame[513:517, 90:119] = 244
        self.assertEqual(health_percent(frame), 25)
        reader = ApexStats()
        reader.feed(frame)
        self.assertIsNone(reader.summary()["health"])
        reader.feed(frame)
        self.assertEqual(reader.summary()["health"], 25)
        frame[513:517, 90:119] = (60, 200, 190)
        self.assertIsNone(health_percent(frame))

    def test_damage_field_needs_contrast_and_repeat_observations(self):
        strip = np.full((29, 96), 53, np.uint8)
        self.assertIsNone(_damage(strip))
        strip[9:20, 54:59] = 216
        strip[9:11, 68:73] = 229
        strip[9:19, 70:73] = 229
        self.assertEqual(_damage(strip), 1)
        stats = ApexStats()
        with patch("apexstats.damage_strip", return_value=strip):
            stats.observe(None)
            self.assertIsNone(stats.summary()["damage"])
            stats.observe(None)
            stats.observe(None)
            self.assertEqual(stats.summary()["damage"], 1)


class SearchTests(unittest.TestCase):
    def test_multiword_labels_survive_manual_typing(self):
        c = dict(game="r6", events=[], tagEdits="1v2 翻盘, ACE 候选，Possible wallbang; my-ace aim")
        enrich(c, {})
        self.assertEqual(c["tags"], ["1v2-翻盘", "ACE-候选", "Possible-wallbang", "my-ace", "aim"])

    def test_corrected_push_and_kill_support_close_range(self):
        events = [dict(kind=k, t=t) for t,k in enumerate(("push","damage","kill"),3)]
        clip = dict(game="apex", duration=12, events=events, eventEdits=events, kills=1)
        enrich(clip, {})
        self.assertIn("前压", clip["tags"])
        self.assertIn("贴脸秒人", clip["tags"])

    def test_manual_kill_suppresses_inferred_bonus_and_pending_count(self):
        from archive import _clip
        from autoclip import suggestions
        marks = [dict(kind="kill", t=5)]
        analysis = dict(complete=True, labels={"kills":dict(auto=False, value=2)},
                        intel=[dict(kind="headshot", t=5.8, score=.95)], events=[])
        row = dict(id="1", game="r6", source="Medal", duration=10, size=1, modified=100,
                   path="a.mp4", duplicate="", imported="{}", edits="{}",
                   analysis=json.dumps(analysis), corrected_events=json.dumps(marks))
        clip = _clip(row)
        self.assertFalse(clip["pending"])
        self.assertTrue(_clip(row, automatic=True)["pending"])
        self.assertEqual(clip["rating"], suggestions(clip, analysis)["cuts"][0]["rating"])

    def test_clutch_and_ace_are_searchable_without_setting_favorite(self):
        events = [dict(kind="kill", t=t) for t in (4, 8, 14, 32, 49)]
        clip = dict(game="r6", duration=55, events=events, favorite=False, kills=5)
        intel = [dict(kind="clutch", value=2, t=21, score=.94), dict(kind="win", t=50, score=.94),
                 dict(kind="penetration", t=32.8, score=.94)]
        enrich(clip, dict(intel=intel))
        self.assertTrue(clip["favoriteCandidate"])
        self.assertFalse(clip["favorite"])
        for term in ("1v2 翻盘", "ACE 候选", "建议收藏", "wallbang"):
            self.assertIn(term, clip["keywords"])
        clip["eventEdits"] = [dict(kind="kill", t=32)]
        enrich(clip, dict(intel=intel))
        self.assertNotIn("wallbang", clip["keywords"])
        self.assertNotIn("ACE 候选", clip["keywords"])

    def test_r6_outcome_and_replacement(self):
        c = {"game": "r6", "kills": 4, "events": []}
        analysis = {"intel": [{"kind": k, "value": 3, "score": .95} for k in ("clutch", "win", "headshot")]}
        enrich(c, analysis)
        for term in ("四杀", "4K", "1v3", "胜利", "爆头"):
            self.assertIn(term, c["keywords"])
        c["tagEdits"] = "卡点，卡点,1v2"
        enrich(c, analysis)
        self.assertEqual(c["tags"], ["卡点", "1v2"])
        self.assertNotIn("爆头", c["keywords"])
        c["tagEdits"] = ""
        enrich(c, analysis)
        self.assertFalse(c["tags"])
        c["tagEdits"] = None
        enrich(c, analysis)
        self.assertIn("爆头", c["tags"])

    def test_apex_aliases_and_timed_actions(self):
        c = {"game": "apex", "kills": 1, "events": [{"kind": "kill", "t": 8}]}
        data = {"intel": [{"kind": "weapon", "value": "R-99", "score": .92}],
                "events": [{"kind": k, "t": t, "score": .91} for k, t in
                           (("push", 5), ("damage", 7), ("low_health", 7.5))]}
        enrich(c, data)
        for term in ("R99", "贴脸秒人", "残血反杀"):
            self.assertIn(term, c["keywords"])
        c["events"][0]["t"] = 30
        enrich(c, data)
        self.assertNotIn("贴脸秒人", c["tags"])
        self.assertNotIn("残血反杀", c["tags"])

    def test_loss_and_low_health_do_not_imply_an_enemy_kill(self):
        c = {"game": "r6", "kills": None, "events": []}
        enrich(c, {"intel": [{"kind": "loss", "score": .94},
                              {"kind": "health", "value": 20, "score": .94}]})
        self.assertEqual(c["tags"], ["失败", "低血量"])
        self.assertEqual(c["health"], 20)
        self.assertNotIn("胜利", c["keywords"])

    def test_existing_library_rank_compatibility_and_manual_override(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Apex"
            folder.mkdir()
            (folder / "recording.mp4").write_bytes(b"fixture")
            db = Archive(Path(tmp))
            db.set_roots([str(folder)])
            db.scan()
            clip, = db.clips()
            key = clip["id"]
            result = {"complete": True, "editVersion": 3, "hudVersion": 1,
                      "labels": {"rank": {"value": "钻石 I", "auto": True}}, "events": []}
            db.save_analysis(clip, result)
            self.assertEqual(db.get(key)["rank"], "钻石 I")
            self.assertTrue(db.get(key)["analyzed"])
            self.assertFalse(db.get(key)["indexedCombat"])  # v3 remains readable, eligible for refresh
            db.save_analysis(clip, dict(result, editVersion=4))
            self.assertFalse(db.get(key)["indexedCombat"])
            db.save_analysis(clip, dict(result, editVersion=5))
            self.assertFalse(db.get(key)["indexedCombat"])
            db.save_analysis(clip, dict(result, editVersion=6))
            self.assertFalse(db.get(key)["indexedCombat"])
            db.save_analysis(clip, dict(result, editVersion=7))
            self.assertTrue(db.get(key)["indexedCombat"])
            with sqlite3.connect(db._file) as conn:
                raw = json.loads(conn.execute("SELECT result FROM analyses").fetchone()[0])
            conn.close()
            self.assertNotIn("rank", raw["labels"])
            db.update(key, {"rank": "", "tagEdits": "获胜"})
            db.save_analysis(clip, result)
            self.assertEqual(db.get(key)["rank"], "")
            self.assertNotIn("rank", db.analysis(key)["labels"])
            with self.assertRaises(ValueError):
                db.update(key, {"tagEdits": "x" * 241})
