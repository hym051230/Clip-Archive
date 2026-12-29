"""Candidate filtering and confirmation against a synthetic local library."""
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import autoedit
from cut_profiles import CutProfiles, DEFAULTS
from edit_review import Review, Used, excluded, filters, frames
from music import Soundtracks


NOW = datetime(2026, 4, 19, 12)


def clip(n, *marks, game="r6", hours=1, **extra):
    stamp = (NOW - timedelta(hours=hours)).timestamp()
    events = [dict(kind="kill", t=t) for t in marks]
    if game == "apex" and marks:
        # Supply a real fight opener so the normal Apex safety check can run.
        events.insert(0, dict(kind="damage", t=marks[0] - 2))
    result = dict(id=f"{n:024x}", title=f"Clip {n}", game=game, source="Outplayed", duration=90,
                  size=1000, mtime=stamp, recordedAt=stamp, favorite=False, rating=70, tags=[],
                  clipKills=len(marks), events=events)
    return {**result, **extra}


def version(row):
    return row["id"], row["size"], row["mtime"]


class Library:
    def __init__(self, rows):
        self.rows = {c["id"]: c for c in rows}
        self.reads = []

    def iter_clips(self):
        return iter(self.rows.values())

    def clips(self):
        return list(self.rows.values())

    def analysis(self, key):
        self.reads.append(key)
        return None

    def duplicate_versions(self):
        return {version(c): c.get("duplicate") for c in self.rows.values()}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.profiles = CutProfiles(directory.name)
        self.tracks = Soundtracks()

    def plan(self, *clips, duration=60, versions=(), **options):
        self.archive = Library(clips)
        self.used = Used(self.archive, set(versions))
        body = dict(mode="recent", duration=duration, period="7d")
        scope = autoedit.candidates(self.archive, body, now=NOW)
        return Review(body, filters(options)).prepare(
            self.archive, scope, self.profiles, self.used, lambda: None)

    def confirm(self, plan, items):
        return plan.confirm(self.archive, self.tracks, items, self.used)

    def test_excluded_map_explains_protection_without_adding_a_cut(self):
        c = clip(1, 13, game="apex", events=[dict(kind="damage", t=8),
                 dict(kind="menu", t=12, panel="map"), dict(kind="kill", t=13)])
        row, = self.plan(c).rows
        self.assertEqual(row["reason"], "unsafe")
        self.assertTrue(row["mapProtected"])
        self.assertNotIn("styles", row)

    def test_filter_schema_rejects_unexpected_values(self):
        for values in ([], {"minKills": False}, {"minKills": 0}, {"minKills": 6}, {"damage": 1.5},
                       {"damage": -1}, {"character": "a" * 81}, {"matchType": "casual"},
                       {"feature": ["ace"]}, {"sort": "all"}, {"excludeUsed": 1}, {"path": "other"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                filters(values)

    def test_apex_five_credits_survive_reel_review_all_styles_and_confirmation(self):
        times = [24., 24.25, 56., 91., 91.25]
        apex = clip(1, *times, game="apex", duration=110,
                    events=[dict(kind="kill", t=t) for t in times])
        second = clip(2, 10)
        for cap in [30, 60]:
            plan = self.plan(apex, second, duration=cap)
            row = plan.rows[0]
            self.assertEqual((row["kills"], row["killFallback"], row["selected"]), (5, True, True))
            self.assertEqual(len(plan.initial()), 2)
            for ranges in row["styles"].values():
                self.assertEqual(len(ranges), 3)
                self.assertTrue(all(sum(p["start"] <= t < p["end"] for p in ranges) == 1 for t in times))
            project, _ = self.confirm(plan, plan.initial())
            self.assertEqual(project["kills"], 6)
            self.assertLessEqual(project["duration"], cap)
        self.assertEqual(row["styles"]["auto"], [
            dict(start=16, end=27.25), dict(start=48, end=59), dict(start=83, end=94.25)])

    def test_apex_fallback_does_not_override_manual_zero_or_lower_filter_threshold(self):
        def apex(n, **fields):
            return clip(n, 12, game="apex", events=[dict(kind="kill", t=12)], **fields)
        plan = self.plan(apex(1), apex(2, kills=0, killsEdited=True, clipKills=0),
                         clip(3, game="apex", events=[dict(kind="knockdown", t=12)]),
                         clip(4, game="apex", events=[dict(kind="assist", t=15)]), minKills=2)
        self.assertEqual({r["id"]:r["reason"] for r in plan.rows},
                         {f"{i:024x}": "kills" if i == 1 else "zero" for i in range(1,5)})
        self.assertFalse(plan.initial())

    def test_wipe_protection_survives_ranking_recut_and_confirmation(self):
        apex, other = clip(1, 24, 24.2, 24.4, 60, game="apex"), clip(2, 12)
        zones = [dict(start=5, end=26), dict(start=59, end=60.6)]
        cut = dict(kills=4, rating=89, reason="wipe", wipePlan=True, verifiedWipes=1,
                   ranges=[dict(start=1, end=28), dict(start=51, end=63)], protectedRanges=zones)

        def propose(c, *args, **kwargs):
            return dict(cuts=[cut]) if c is apex else autoedit.suggestions(c, *args, **kwargs)

        with patch("edit_review.suggestions", side_effect=propose):
            plan = self.plan(apex, other)
            row = plan.public()["rows"][0]
            self.assertEqual((row["wipePlan"], row["verifiedWipes"], row["style"]), (True, 1, "auto"))
            self.assertEqual(set(row["styles"]), {"auto", "tight", "fast"})
            for style, spans in row["styles"].items():
                choices = plan.initial()
                choices[0]["style"] = style
                project, _ = self.confirm(plan, choices)
                self.assertEqual(project["kills"], 5)
                parts = project["edit"]["body"]["parts"][:2]
                for span, part, zone in zip(spans, parts, zones, strict=True):
                    self.assertEqual((part["start"], part["end"]), (span["start"], span["end"]))
                    self.assertLessEqual(part["start"], zone["start"])
                    self.assertGreaterEqual(part["end"], zone["end"])
            cut["verifiedWipes"] = 0
            compact = self.plan(apex, other, duration=30)
            self.assertEqual(compact.rows[0]["verifiedWipes"], 0)
            self.assertTrue(compact.rows[0]["wipePlan"])
            project, _ = self.confirm(compact, compact.initial())
            self.assertLessEqual(project["duration"], 30)
            self.assertLessEqual(project["edit"]["body"]["parts"][0]["start"], 5)

    def test_overlong_wipe_is_excluded_as_limit_without_a_per_kill_escape(self):
        apex = clip(1, 40, 40.2, 40.4, game="apex")
        self.archive = Library([apex])
        self.used = Used(self.archive, set())
        body = dict(mode="single", id=apex["id"], duration=30)
        cut = dict(kills=3, rating=89, reason="wipe", wipePlan=True, verifiedWipes=1,
                   ranges=[dict(start=1, end=45)], protectedRanges=[dict(start=8, end=42)])
        with patch("edit_review.suggestions", return_value=dict(cuts=[cut])):
            plan = Review(body, filters({})).prepare(self.archive, [apex], self.profiles, self.used, lambda: None)
        row = plan.rows[0]
        self.assertEqual((row["reason"], row["verifiedWipes"], row["selected"]), ("limit", 1, False))
        self.assertNotIn("styles", row)
        with self.assertRaisesRegex(ValueError, "超出时长"):
            self.confirm(plan, plan.initial())
        with self.assertRaisesRegex(ValueError, "已失效"):
            self.confirm(plan, [dict(id=apex["id"], style="fast")])

    def test_feed_flags_never_add_a_teammate_kill_or_leak_private_feed_fields(self):
        apex, other = clip(1, 40, game="apex"), clip(2, 12)
        cut = dict(kills=1, rating=89, reason="feed", wipePlan=True, feedMode="unranked",
                   ranges=[dict(start=1, end=45)], protectedRanges=[dict(start=8, end=42)],
                   verifiedWipes=0, opponentId="private")

        def propose(c, *args, **kwargs):
            return dict(cuts=[cut]) if c is apex else autoedit.suggestions(c, *args, **kwargs)

        with patch("edit_review.suggestions", side_effect=propose):
            plan = self.plan(apex, other)
            row = next(r for r in plan.public()["rows"] if r["id"] == apex["id"])
            self.assertEqual((row["feedMode"], row["verifiedWipes"], row["kills"]), ("unranked", 0, 1))
            self.assertNotIn("teamFinish", row)
            self.assertNotIn("opponentId", row)
            for mode in ("ranked", "unranked"):
                cut.update(feedMode=mode, verifiedWipes=1, teamFinish=True)
                for cap in (30, 60):
                    plan = self.plan(apex, other, duration=cap)
                    row = next(r for r in plan.public()["rows"] if r["id"] == apex["id"])
                    self.assertEqual((row["feedMode"], row["verifiedWipes"], row["teamFinish"]), (mode, 1, True))
                    if cap == 30:
                        self.assertEqual(row["reason"], "limit")
                        continue
                    self.assertEqual(row["kills"], 1)
                    self.assertEqual(self.confirm(plan, plan.initial())[0]["kills"], 2)

    def test_ranked_feed_replaces_five_bookmarks_with_one_continuous_three_credit_fight(self):
        apex = clip(1, 13, 18, 29, 29, 29, game="apex", matchType="ranked",
                    events=[dict(kind="kill", t=t) for t in (13, 18, 29, 29, 29)])
        analysis = dict(complete=True, editVersion=7, events=[
            dict(kind="damage", t=5.2, score=.92),
            dict(kind="knockdown", t=8, score=.88), dict(kind="knockdown", t=15, score=.88),
            dict(kind="squad_wipe", t=29, score=.97, rpKills=3, verifiedWipe=True, matchedDowns=[8, 15]),
            *[dict(kind="kill", t=29, personalRP=True, score=.99) for _ in range(3)]])
        self.archive = Library([apex])
        self.archive.analysis = lambda key: analysis
        self.used = Used(self.archive, set())
        body = dict(mode="single", id=apex["id"], duration=30)
        plan = Review(body, filters({})).prepare(self.archive, [apex], self.profiles, self.used, lambda: None)
        row = plan.rows[0]
        self.assertEqual((row["kills"], row["verifiedWipes"]), (3, 1))
        self.assertEqual(row["feedMode"], "ranked")
        self.assertEqual(set(row["styles"]), {"auto", "tight", "fast"})
        for style in row["styles"]:
            project, _ = self.confirm(plan, [dict(id=apex["id"], style=style)])
            self.assertEqual(project["kills"], 3)
            [part] = project["edit"]["body"]["parts"]
            self.assertLessEqual(part["start"], 4.2)
            self.assertGreaterEqual(part["end"], 30)
            self.assertLessEqual(project["duration"], 30)

    def test_unranked_direct_kill_with_optional_delayed_team_finish(self):
        apex = clip(1, 15, game="apex", matchType="unranked", events=[dict(kind="kill", t=15)])
        events = [dict(kind="kill", t=15, score=.98, personalFeed=True, feedMode="unranked", matchedDowns=[])]
        self.archive = Library([apex])
        self.archive.analysis = lambda key: dict(complete=True, events=events)
        self.used = Used(self.archive, set())
        body = dict(mode="single", id=apex["id"], duration=30)
        for team in (False, True):
            if team:
                events.append(dict(kind="squad_wipe", t=15, score=.96, verifiedWipe=True, personalKills=1,
                                   settledAt=18, feedMode="unranked", teamFinish=True))
            plan = Review(body, filters({})).prepare(self.archive, [apex], self.profiles, self.used, lambda: None)
            row = plan.rows[0]
            self.assertEqual((row["feedMode"], row["verifiedWipes"], row["kills"]), ("unranked", int(team), 1))
            self.assertEqual(row.get("teamFinish", False), team)
            for style in row["styles"]:
                result, _ = self.confirm(plan, [dict(id=apex["id"], style=style)])
                self.assertEqual(result["kills"], 1)
                if team:
                    self.assertGreaterEqual(result["edit"]["body"]["parts"][0]["end"], 19)

    def test_event_filters_accept_localized_labels_and_reject_unrelated_plays(self):
        cases = {
            "headshot": ("爆头", "HS", "Headshot"),
            "wallbang": ("穿墙候选", "穿透", "Possible wallbang"),
            "clutch": ("1v3", "1v4 翻盘", "1v2 clutch", "残血反杀", "Low-health clutch"),
            "wipe": ("团灭候选", "灭队", "Squad wipe"),
            "ace": ("五杀", "ACE 候选", "Possible ace"),
            "close": ("贴脸秒人", "Close range"),
            "streak": ("快速连杀", "Kill streak", "Rapid streak"),
        }
        for feature, labels in cases.items():
            opts = filters(dict(feature=feature))
            for label in labels:
                with self.subTest(feature=feature, label=label):
                    self.assertEqual(excluded(clip(1, 6, tags=[label]), opts, ()), "")
            self.assertEqual(excluded(clip(1, 6, tags=["unrelated"]), opts, ()), "feature")

    def test_apex_mode_character_and_incremental_damage_are_combined(self):
        valid = clip(1, 10, 11, game="apex", character="Wraith", matchType="ranked",
                     damageStart=0, damageDelta=500)
        rows = [valid, dict(valid, id=f"{2:024x}", damageStart=3000, damageDelta=499),
                dict(valid, id=f"{3:024x}", damageDelta=None),
                dict(valid, id=f"{4:024x}", character="Horizon"),
                dict(valid, id=f"{5:024x}", matchType="unranked"),
                dict(valid, id=f"{6:024x}", matchType="unknown"), clip(7, 12, 14)]
        plan = self.plan(*rows, matchType="ranked", damage=500, character="wRAITH", minKills=2)
        reasons = {row["id"]: row["reason"] for row in plan.rows}
        self.assertEqual([reasons[c["id"]] for c in rows],
                         ["", "damage", "damage", "character", "mode", "mode", "mode"])
        self.assertEqual(self.archive.reads, [valid["id"]])
        for mode, match in (("unranked", rows[4]), ("unknown", rows[5])):
            plan = self.plan(*rows, matchType=mode)
            self.assertEqual([r["id"] for r in plan.initial()], [match["id"]])
        opts = filters(dict(matchType="ranked", character="Wraith", damage=500))
        self.assertFalse(excluded(dict(rows[5], character=""), opts, (), before_analysis=True))
        self.assertEqual(excluded(rows[4], opts, (), before_analysis=True), "mode")

    def test_minimum_kills_applies_to_the_actual_selected_round(self):
        split = clip(1, 7, 43, 46)
        split["events"].insert(1, dict(kind="round_end", t=20))
        plan = self.plan(split, clip(2, 7, 43, 46), clip(3, 7, clipKills=3), clip(4),
                         clip(5, 7, 8, 9, eventEdits=[]), minKills=3)
        self.assertEqual(plan.initial(), [dict(id=f"{2:024x}", style="auto")])
        reasons = {int(r["id"], 16): r["reason"] for r in plan.rows}
        self.assertEqual(reasons, {1: "kills", 2: "", 3: "kills", 4: "zero", 5: "zero"})

    def test_excluding_used_finds_duplicates_outside_date_range_without_reading_analysis(self):
        older = clip(1, 8, hours=24 * 30, duplicate="same")
        copy = clip(2, 8, duplicate="same")
        fresh = clip(3, 8)
        plan = self.plan(older, copy, fresh, versions=[version(older)], excludeUsed=True)
        self.assertEqual({row["id"]: row["reason"] for row in plan.rows},
                         {copy["id"]: "used", fresh["id"]: ""})
        self.assertEqual(self.archive.reads, [fresh["id"]])
        self.assertEqual(len(self.plan(older, copy, fresh, versions=[version(older)]).initial()), 2)
        replaced = dict(older, mtime=older["mtime"] + 1)
        plan = self.plan(replaced, copy, fresh, versions=[version(older)], excludeUsed=True)
        self.assertEqual(len(plan.initial()), 2)
        plan = self.plan(dict(older, recordedAt=fresh["recordedAt"]), copy, fresh)
        self.assertEqual(len(plan.initial()), 2)
        self.assertEqual(plan.rows[-1]["reason"], "duplicate")

    def test_time_and_shuffle_override_score_order(self):
        rows = (clip(1, 7, hours=12), clip(2, 7, 9, hours=3), clip(3, 8, hours=1))

        def order(sort):
            return [int(r["id"], 16) for r in self.plan(*rows, sort=sort).initial()]

        self.assertEqual(order("oldest"), [1, 2, 3])
        self.assertEqual(order("newest"), [3, 2, 1])
        best = order("best")
        self.assertEqual(best[0], 2)
        with patch("edit_review.shuffle", side_effect=lambda items: items.reverse()) as shuffle:
            self.assertEqual(order("shuffle"), best[::-1])
            shuffle.assert_called_once()

    def test_learning_reorders_only_equal_kill_and_damage_tiers(self):
        self.profiles.configure(dict(game="apex", profile=DEFAULTS["apex"], learnSelection=True))
        rows = (clip(1, 10, 11, game="apex", rating=71, damageDelta=300, tags=["爆头"]),
                clip(2, 10, 11, game="apex", rating=70, damageDelta=300),
                clip(3, 10, 11, game="apex", rating=100, damageDelta=299),
                clip(4, 10, game="apex", rating=100, damageDelta=900))
        for _ in range(3):
            plan = self.plan(*rows, duration=180)
            self.assertEqual(plan.initial()[0]["id"], rows[0]["id"])
            _, votes = self.confirm(plan, plan.initial()[1:])
            self.profiles.feedback(votes)
        plan = self.plan(*rows, duration=180)
        self.assertEqual([int(r["id"], 16) for r in plan.initial()], [2, 1, 3, 4])
        self.assertLess(plan.rows[1]["adjustment"], 0)
        self.profiles.configure(dict(game="apex", profile=DEFAULTS["apex"], learnSelection=False))
        self.assertEqual(self.plan(*rows, duration=180).initial()[0]["id"], rows[0]["id"])

    def test_all_three_styles_keep_the_opening_kill_and_later_double_in_order(self):
        hits = (7, 43, 46)
        source, other = clip(1, *hits), clip(2, 10)
        plan = self.plan(source, other)
        row = plan.rows[0]
        self.assertEqual(row["kills"], 3)
        length = 60 * 60
        for style in ("auto", "tight", "fast"):
            choices = [dict(id=source["id"], style=style), dict(id=other["id"], style="auto")]
            result, _ = self.confirm(plan, choices)
            self.assertEqual(result["kills"], 4)
            parts = [p for p in result["edit"]["body"]["parts"] if p["id"] == source["id"]]
            self.assertEqual([[t for t in hits if p["start"] <= t < p["end"]] for p in parts],
                             [[7], [43, 46]])
            self.assertLess(parts[0]["end"], parts[1]["start"])
            self.assertEqual(frames(parts), frames(row["styles"][style]))
            self.assertLess(frames(parts), length)
            length = frames(parts)

    def test_first_play_can_exceed_half_the_reel_if_a_second_recording_still_fits(self):
        ace, single = clip(1, 5, 10, 15, 20, 25), clip(2, 4)
        plan = self.plan(ace, single, duration=30)
        self.assertEqual([r["id"] for r in plan.initial()], [ace["id"], single["id"]])
        project, _ = self.confirm(plan, plan.initial())
        self.assertLessEqual(project["duration"], 30)
        self.assertEqual(project["kills"], 6)
        parts = project["edit"]["body"]["parts"]
        for source in (ace, single):
            for event in source["events"]:
                self.assertTrue(any(p["id"] == source["id"] and p["start"] <= event["t"] < p["end"]
                                    for p in parts))

    def test_new_kill_outside_previewed_ranges_invalidates_a_stale_review(self):
        first, second = clip(1, 7), clip(2, 9)
        plan = self.plan(first, second)
        self.archive.rows[first["id"]] = clip(1, 7, 45)
        with self.assertRaises(ValueError):
            self.confirm(plan, plan.initial())

    def test_manual_swap_and_duration_overflow_do_not_teach_automatic_omissions(self):
        plan = self.plan(*(clip(n, 10) for n in range(8)), duration=30)
        initial = plan.initial()
        skipped = [r for r in plan.rows if not r["selected"]]
        self.assertGreaterEqual(len(skipped), 2)
        self.assertTrue(all(r["reason"] == "limit" for r in skipped))
        with self.assertRaisesRegex(ValueError, "超出"):
            self.confirm(plan, [dict(id=row["id"], style="auto") for row in plan.rows])
        choices = [dict(id=skipped[-1]["id"], style="fast"), initial[0]]
        project, votes = self.confirm(plan, choices)
        self.assertEqual(project["edit"]["body"]["ids"], [item["id"] for item in choices])
        self.assertEqual(len(votes), len(initial) + 1)
        self.assertEqual(sum(v["selected"] for v in votes), 2)

    def test_segment_limit_counts_disjoint_spans_even_when_there_are_fewer_sources(self):
        plan = self.plan(*(clip(n, 7, 43, 46) for n in range(91)), duration=900)
        choices = [dict(id=r["id"], style="fast") for r in plan.rows]
        with self.assertRaisesRegex(ValueError, "超出"):
            self.confirm(plan, choices)
        result, _ = self.confirm(plan, choices[:90])
        self.assertEqual(len(result["edit"]["body"]["parts"]), 180)

    def test_confirmation_rejects_invalid_choices_and_changed_metadata_or_credits(self):
        first, other = clip(1, 7), clip(2, 8)
        plan = self.plan(first, other, clip(3))
        a, b = plan.initial()
        for items in (None, [], [a], [a, a], [a, dict(b, id=f"{3:024x}")], [a, dict(b, start=0)],
                      [a, dict(b, style="unknown")], [a, dict(b, id=[])], [a, None]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                self.confirm(plan, items)
        for changed in (dict(first, tags=["new"]), dict(first, character="Azami"),
                        dict(first, eventEdits=[dict(kind="kill", t=7.1)])):
            self.archive.rows[first["id"]] = changed
            with self.assertRaises(ValueError):
                self.confirm(plan, [a, b])
