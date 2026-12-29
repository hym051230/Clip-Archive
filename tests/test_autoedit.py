"""Synthetic recordings exercise Auto Edit without reading user media."""
from datetime import datetime, timedelta
import json
import unittest
from unittest.mock import patch

from autoedit import candidates, generate, pick
from cut_profiles import DEFAULTS
from montage import plan_montage
from music import Soundtracks


NOW = datetime(2026, 4, 19, 12)


def recording(number=1, *kills, age=0, game="r6", **values):
    stamp = (NOW - timedelta(hours=age)).timestamp()
    clip = dict(id=f"{number:024x}", game=game, title="private title", path="private file.mp4",
                source="Outplayed", duration=90, favorite=False, size=1234, recordedAt=stamp, mtime=stamp,
                events=[dict(kind="kill", t=t) for t in kills], clipKills=len(kills), rating=1)
    return {**clip, **values}


class Library:
    def __init__(self, *rows):
        self.rows = rows
        self.analyses = {}
        self.reads = []

    def get(self, key):
        return next((c for c in self.rows if c["id"] == key), None)

    def iter_clips(self):
        return iter(self.rows)

    def clips(self):
        return list(self.rows)

    def analysis(self, key):
        self.reads.append(key)
        return self.analyses.get(key)


class AutoEdit(unittest.TestCase):
    def setUp(self):
        self.tracks = Soundtracks()
        self.lib = Library(recording(1, 10, 45), recording(2, 15), recording(3))

    def scope(self, **body):
        return candidates(self.lib, {"mode": "recent", **body}, now=NOW)

    def create(self, **body):
        return generate(self.lib, self.tracks, {"mode": "recent", **body},
                        get_profile=DEFAULTS.__getitem__, now=NOW)

    def test_single_keeps_disjoint_play_in_order_and_is_an_editable_project(self):
        row = self.lib.rows[0]
        row["events"] += [dict(kind="kill", t=47)]
        result = self.create(mode="single", id=row["id"], aspect="4:3", transition="fade")
        self.assertEqual(result["kills"], 3)
        self.assertEqual(result["sources"], [{k: row[k] for k in ("id", "size", "mtime")}])
        self.assertNotIn("private", json.dumps(result))
        body = result["edit"]["body"]
        self.assertEqual(body["aspect"], "4:3")
        self.assertEqual(body["transition"], "fade")
        first, second = body["parts"]
        self.assertLess(first["end"], second["start"])
        self.assertEqual(first["start"], 6.)
        self.assertEqual(second["end"], 48.5)
        self.assertEqual(plan_montage(self.lib, self.tracks, body)["duration"], result["duration"])
        first["volume"] = 50
        first["start"] += .5
        rendered, settings = plan_montage(self.lib, self.tracks, body, export=True)
        self.assertEqual(rendered[0]["volume"], 50)
        self.assertEqual(settings["quality"], "1080")

    def test_manual_zero_and_unreliable_kills_are_never_used(self):
        row = self.lib.rows[0]
        for change in (dict(kills=0, killsEdited=True), dict(eventEdits=[]),
                       dict(killsEdited=True, kills=None), dict(kills=1, killsEdited=True),
                       dict(events=[dict(t=5, kind="kill", score=.75)]),
                       dict(events=[dict(t=4, kind="knockdown")], kills=10)):
            self.lib = Library({**row, **change})
            with self.assertRaisesRegex(ValueError, "击杀"):
                self.create(mode="single", id=row["id"])

    def test_vision_hit_without_recorder_metadata(self):
        row = recording(4, clipKills=1)
        self.lib = Library(row)
        self.lib.analyses[row["id"]] = {"events": [dict(kind="kill", t=13, score=.99)]}
        self.assertEqual(self.create(mode="single", id=row["id"])["kills"], 1)

    def test_reel_dedupes_and_skips_unconfirmed_clips(self):
        first, second, other = self.lib.rows
        first["duplicate"] = second["duplicate"] = "copy"
        with self.assertRaisesRegex(ValueError, "至少需要两条"):
            self.create()
        self.lib = Library(first, second, other, recording(4, 6.5))
        result = self.create(duration=30, aspect="9:16")
        self.assertEqual([s["id"] for s in result["sources"]], [first["id"], recording(4)["id"]])
        self.assertEqual(result["kills"], 3)
        self.assertEqual([p["id"] for p in result["edit"]["body"]["parts"]],
                         [first["id"], first["id"], recording(4)["id"]])
        self.assertEqual((result["matched"], result["skipped"]), (4, 2))
        self.assertEqual(result["edit"]["body"]["aspect"], "9:16")

    def test_no_truncation_of_safety_fallback(self):
        row = recording(4, 8, 50, game="apex")
        row["events"].insert(1, dict(kind="menu", t=20, panel="map"))
        self.lib = Library(row, recording(1, 7))
        with self.assertRaisesRegex(ValueError, "安全"):
            self.create(mode="single", id=row["id"], duration=30)
        with self.assertRaisesRegex(ValueError, "至少需要两条"):
            self.create()

    def test_five_credit_apex_sequence_uses_budget_before_dropping_fights(self):
        hits = [14, 14.2, 44, 72, 72.1]
        row = recording(4, *hits, game="apex")
        self.lib = Library(row)
        for cap in (30, 60):
            result = self.create(mode="single", id=row["id"], duration=cap)
            parts = result["edit"]["body"]["parts"]
            self.assertEqual((result["kills"], len(parts)), (5, 3))
            self.assertTrue(all(sum(p["start"] <= t < p["end"] for p in parts) == 1 for t in hits))
            self.assertLessEqual(result["duration"], cap)
            self.assertAlmostEqual(result["duration"], min(cap, 33.3), delta=.05)
            request = dict(preset="today", duration=cap, game="apex")
            studio = plan_montage(self.lib, self.tracks, request, today=NOW.date(),
                                  get_profile=DEFAULTS.__getitem__)
            self.assertEqual([p["kills"] for p in studio["parts"]], [2, 1, 2])

    def test_apex_unchanged_fight_and_missing_opener_in_the_same_recording(self):
        row = recording(4, 15, 65, game="apex")
        row["events"].insert(0, dict(kind="damage", t=7))
        self.lib = Library(row)
        parts = self.create(mode="single", id=row["id"])["edit"]["body"]["parts"]
        self.assertEqual([(p["start"],p["end"]) for p in parts], [(2, 18), (57, 68)])
        row["events"].pop()
        normal = self.create(mode="single", id=row["id"])["edit"]["body"]["parts"]
        self.assertEqual(normal, parts[:1])

    def test_wipe_sequence_only_spends_padding_in_auto_edit_and_studio(self):
        times = [24, 24.2, 24.4, 60, 60.1]
        row = recording(4, *times, game="apex")
        self.lib = Library(row)
        zones = [dict(start=6, end=25.6), dict(start=52, end=61.5)]
        ranges = [dict(start=1, end=28), dict(start=46, end=64)]
        cut = dict(kills=5, rating=70, reason="wipe", wipePlan=True, verifiedWipes=1,
                   ranges=ranges, protectedRanges=zones)
        with patch("autoedit.suggestions", return_value=dict(cuts=[cut])), \
                patch("montage.suggestions", return_value=dict(cuts=[cut])):
            for cap in (30, 60):
                project = self.create(mode="single", id=row["id"], duration=cap)
                studio = plan_montage(self.lib, self.tracks, dict(preset="today", duration=cap),
                                      today=NOW.date())
                self.assertEqual(project["kills"], 5)
                for parts in (project["edit"]["body"]["parts"], studio["parts"]):
                    self.assertEqual(len(parts), 2)
                    for part, zone in zip(parts, zones):
                        self.assertLessEqual(part["start"], zone["start"])
                        self.assertGreaterEqual(part["end"], zone["end"])
                        self.assertNotIn("_protected", part)
                    self.assertLessEqual(sum(round((p["end"]-p["start"])*60) for p in parts), cap*60)
            self.assertEqual(pick(row, times, [cut], 3600, 1, single=True, first=True), ([], 0))
            zones[1]["start"] = 48  # The two protected spans now exceed 30 seconds.
            with self.assertRaisesRegex(ValueError, "时长"):
                self.create(mode="single", id=row["id"], duration=30)
            self.assertFalse(plan_montage(self.lib, self.tracks, dict(preset="today", duration=30),
                                          today=NOW.date())["parts"])
            # Bad metadata must never trigger the generic 18-second highlight window.
            zones.pop()
            self.assertEqual(pick(row, times, [cut], 3600, 2, single=True, first=True), ([], 0))

    def test_fallback_unions_touching_windows_and_clamps_near_endpoints(self):
        row = recording(4, 0, 0, 11, 31.9, game="apex", duration=32)
        self.lib = Library(row)
        project = self.create(mode="single", id=row["id"])
        self.assertEqual(project["kills"], 4)
        self.assertEqual([(p["start"],p["end"]) for p in project["edit"]["body"]["parts"]],
                         [(0,14),(23.9,32)])

    def test_apex_fallback_needs_confirmed_credit_and_respects_protected_gaps(self):
        row = recording(4, game="apex", clipKills=1)
        self.lib = Library(row)
        for marks in ([dict(kind="kill", t=4, score=.89)], [dict(kind="kill", t=0, score=.99)],
                      [dict(kind="damage", t=2), dict(kind="assist", t=5)]):
            self.lib.analyses[row["id"]] = dict(events=marks)
            with self.assertRaisesRegex(ValueError, "击杀"):
                self.create(mode="single", id=row["id"])
        self.lib.analyses[row["id"]] = dict(events=[dict(kind="kill", t=15, score=.99)])
        self.assertEqual(self.create(mode="single", id=row["id"])["duration"], 11)
        row.update(events=[dict(kind="kill", t=10),dict(kind="menu", t=30, panel="inventory"),
                           dict(kind="kill",t=54)])
        with self.assertRaisesRegex(ValueError, "安全"):
            self.create(mode="single", id=row["id"])

    def test_dense_kills_use_retained_count_and_leave_space_for_other_sources(self):
        row = recording(1, *range(6, 70, 4))
        self.lib = Library(row, recording(2, 16))
        result = self.create(duration=30)
        self.assertLessEqual(result["duration"], 30)
        a, b = result["edit"]["body"]["parts"]
        self.assertLessEqual(a["end"]-a["start"], 15)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(result["kills"], 1 + sum(a["start"] <= e["t"] < a["end"] for e in row["events"]))

    def test_rolling_and_calendar_filters_prefer_recorded_time(self):
        first = recording(1, 2, age=24, mtime=0)
        second = recording(2, 2, 3, game="apex", age=10, favorite=True)
        third = recording(3, age=25, mtime=NOW.timestamp())
        fourth = recording(4, age=24*7)
        self.lib = Library(first, second, third, fourth, recording(5, 6, age=-1))
        self.assertEqual(self.scope(period="today"), [second])
        self.assertEqual(self.scope(period="24h"), [second, first])
        self.assertEqual(self.scope(period="7d", game="r6"), [first, third, fourth])
        self.assertEqual(self.scope(period="30d", favorite=True), [second])
        self.assertEqual(self.scope(period="custom", **{"from": "2026-04-18", "to": "2026-04-18"}),
                         [first, third])

    def test_priority_is_timed_kills_then_apex_increment(self):
        a = recording(1, 7, 9, game="apex", damageStart=2200, damageDelta=90)
        b = recording(2, 7, 9, game="apex", damageStart=30, damageDelta=300)
        c = recording(3, 7, 9, 11)
        self.lib = Library(a, b, c)
        self.assertEqual(self.scope(), [c, b, a])

    def test_scope_validation_precedes_analysis(self):
        for values in (dict(mode=[]), dict(aspect=[]), dict(mode="single", id="../x"),
                       dict(mode="single", id=recording()["id"], period="7d"),
                       dict(favorite=1), dict(period={}), dict(duration=30.), dict(game="other"),
                       dict(duration=61), dict(transition="slide"), dict(parts=[]),
                       dict(period="custom", **{"from": "2026-02-31", "to": "2026-03-01"}),
                       dict(period="custom", **{"from": "2026-03-02", "to": "2026-03-01"}),
                       dict(period="custom", to="2026-02-01")):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.create(**values)
        self.assertFalse(self.lib.reads)

    def test_many_empty_sources_and_reel_size_cap(self):
        self.lib = Library(*(recording(i) for i in range(3000)),
                           *(recording(i + 3000, 8) for i in range(100)))
        result = self.create(duration=180)
        self.assertEqual(len(result["sources"]), 33)
        self.assertEqual(len(self.lib.reads), 33)
        self.assertEqual(result["duration"], 180)
        self.assertEqual(result["matched"], 3100)

    def test_worker_can_reuse_validated_scope_and_cancel_between_sources(self):
        rows = self.scope()

        def stop():
            if self.lib.reads:
                raise InterruptedError

        self.lib.iter_clips = lambda: self.fail("the scope was already selected")
        with self.assertRaises(InterruptedError):
            generate(self.lib, self.tracks, {"mode": "recent"}, rows=rows, checkpoint=stop)
        self.assertEqual(self.lib.reads, [rows[0]["id"]])
