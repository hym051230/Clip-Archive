"""Checks use synthetic kill credits and temporary local projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import autoedit
from cut_profiles import CutProfiles
from edit_projects import Projects
from edit_review import Review, Used, filters
from integrity import annotate, coverage, recover
from music import Soundtracks


class Library:
    def __init__(self, count):
        self.rows = {}
        for i in range(count):
            key = f"{i:024x}"
            self.rows[key] = dict(id=key, source="Outplayed", game="r6", title="Test clip", size=1,
                                  recordedAt=i, mtime=1, duration=60, events=[dict(kind="kill", t=10)])

    def analysis(self, key):
        return None

    def clips(self):
        return list(self.rows.values())


class Integrity(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.profiles = CutProfiles(self.home)
        self.tracks = Soundtracks()
        self.archive = Library(9)
        self.used = Used(self.archive, set())
        self.store = Projects(self.home, self.archive, self.tracks)

    def review(self):
        plan = Review(dict(mode="recent", duration=30, fit="hud"), filters({}))
        plan.prepare(self.archive, self.archive.clips(), self.profiles, self.used, lambda: None)
        return plan

    def test_simultaneous_credits_and_replays(self):
        spans = [dict(start=4, end=6), dict(start=5, end=6), dict(start=6, end=8)]
        self.assertEqual(coverage([3, 5, 5, 6, 8], spans),
                         dict(total=5, kept=3, missed=2, repeated=2))
        clip = self.archive.clips()[0]
        parts = [dict(id=clip["id"]),dict(id=clip["id"])]
        annotate(parts, self.archive.rows, {})
        self.assertEqual(parts[0]["killMarks"], [10])
        self.assertNotIn("killMarks", parts[1])

    def test_recover_multiple_rounds_without_joining_intermission(self):
        clip = self.archive.clips()[0]
        clip["events"].extend([dict(kind="round_end", t=22),dict(kind="kill", t=42),dict(kind="kill", t=43)])
        plan = self.review()
        row = plan.rows[0]
        self.assertEqual((row["marks"], row["kills"]), ([10,42,43], 2))
        self.assertEqual(plan.audit()["total"],11)
        self.assertGreater(plan.public()["integrity"]["missed"],0)
        for style in ("complete","packed"):
            project, _ = plan.confirm(self.archive, self.tracks,
                                      [dict(id=r["id"], style=style if i==0 else "auto")
                                       for i,r in enumerate(plan.rows[:2])], self.used)
            self.assertEqual(project["kills"],4)
            self.assertEqual(project["edit"]["body"]["fit"],"hud")
            self.assertFalse(any(p["start"] <= 25 < p["end"] for p in project["edit"]["body"]["parts"]))

    def test_original_protection_and_grouped_wipe_survive(self):
        spans = [dict(start=0,end=60)]
        self.assertEqual(recover([dict(preserved=True,ranges=spans)], [20,21], "apex", []), {})
        cut = dict(ranges=spans, wipePlan=True, protectedRanges=[dict(start=2,end=45)])
        result = recover([cut], [42,43], "apex", [])
        self.assertEqual(result["packed"], cut["protectedRanges"])
        self.assertEqual(recover([dict(cut, protectedRanges=[])],[42,43],"apex",[]), {})

    def test_recover_rounds_meeting_minimum_only_together(self):
        split, triple = self.archive.clips()[:2]
        split["events"].extend([dict(kind="round_end", t=22), dict(kind="kill", t=42), dict(kind="kill", t=43)])
        triple["events"].extend([dict(kind="kill", t=11), dict(kind="kill", t=12)])
        plan = Review(dict(mode="recent", duration=30), filters(dict(minKills=3)))
        plan.prepare(self.archive, self.archive.clips(), self.profiles, self.used, lambda: None)
        self.assertEqual(plan.initial(), [dict(id=triple["id"], style="auto")])
        self.assertEqual(plan.audit(), dict(total=6, kept=3, missed=3, repeated=0))
        for style in ("complete", "packed"):
            choices = plan.initial() + [dict(id=split["id"], style=style)]
            project, _ = plan.confirm(self.archive, self.tracks, choices, self.used)
            self.assertEqual(plan.audit([project]), dict(total=6, kept=6, missed=0, repeated=0))
            self.assertEqual(project["kills"], 6)
            self.assertFalse(any(p["start"] <= 22 < p["end"] for p in project["edit"]["body"]["parts"]))
        with self.assertRaises(ValueError):
            plan.confirm(self.archive, self.tracks, plan.initial() + [dict(id=split["id"], style="auto")], self.used)

    def test_server_validates_extended_duration_and_split_groups(self):
        review = self.review()
        choices = [dict(id=row["id"],style="auto") for row in review.rows]
        def batch(**changes):
            args = dict(choices=choices, duration=30, split=True)
            return review.batch(self.archive, self.tracks, {**args,**changes}, self.used)
        projects,votes = batch()
        self.assertEqual([p["kills"] for p in projects], [5,4])
        self.assertTrue(all(p["duration"]<=30 for p in projects))
        self.assertEqual([s["id"] for p in projects for s in p["sources"]],[c["id"] for c in choices])
        self.assertEqual(len(votes),9)
        self.assertEqual(review.audit(projects),dict(total=9,kept=9,missed=0,repeated=0))
        for invalid in [dict(split=False),dict(split="yes"),dict(duration=120,split=True),
                        dict(duration=35),dict(duration=960),dict(choices=choices+[choices[0]]),
                        dict(choices=[dict(choices[0],start=1),*choices[1:]])]:
            with self.assertRaises(ValueError):
                batch(**invalid)
        [project],_ = batch(split=False,duration=60)
        self.assertEqual(project["edit"]["body"]["duration"],60)
        self.assertEqual(project["kills"],9)
        self.archive.rows[choices[-1]["id"]]["events"][0]["t"]=10.1
        with self.assertRaises(ValueError):
            batch()

    def test_atomic_series_creation(self):
        review = self.review()
        request = dict(choices=[dict(id=row["id"],style="auto") for row in review.rows],duration=30,split=True)
        projects,_ = review.batch(self.archive,self.tracks,request,self.used)
        records = [("Episode "+str(i),"recent",p) for i,p in enumerate(projects)]
        with self.assertRaises(ValueError):
            self.store.create_many([records[0],("Episode 2","invalid",projects[1])])
        self.assertEqual(self.store.list(),[])
        rows = self.store.create_many(records)
        self.assertEqual(len(rows),2)
        self.assertEqual(len(self.store.list()),2)
        self.assertEqual(sum(p["kills"] for p in rows),9)

    def test_auto_edit_rejects_unknown_framing(self):
        with self.assertRaises(ValueError):
            autoedit.candidates(self.archive,dict(mode="recent",fit="unused"))
