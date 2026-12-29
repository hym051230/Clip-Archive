"""Exercise correction learning through real requests against a temporary archive."""

from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from app import Server
from cut_profiles import DEFAULTS


def hit(at):
    return {"kind": "kill", "t": at}


class LearningAPI(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.server = Server(self.base / "data", 0)
        self.addCleanup(self.server.server_close)
        with closing(self.server.archive._connect()) as db, db:
            for index, source in enumerate(["Outplayed"] * 4 + ["NVIDIA", "Medal"]):
                path = self.base / f"private-{index}.mp4"
                path.write_bytes(b"fixture")
                stat = path.stat()
                db.execute("""INSERT INTO clips(id,path,game,source,size,modified,duration,imported)
                              VALUES(?,?,?,?,?,?,?,?)""",
                           (f"{index:024x}", str(path), "r6", source, stat.st_size,
                            stat.st_mtime_ns, 40, json.dumps(dict(title=path.stem, events=[hit(10)]))))
        worker = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.enable = dict(game="r6", profile=dict(DEFAULTS["r6"], learn=True))
        self.api("cut-profile", self.enable)

    def api(self, route, body=None, *, expected=200):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            headers = {"Origin": self.server.url, "Content-Type": "application/json"}
            conn.request("POST" if body is not None else "GET", "/api/" + route,
                         json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, (route, data[:250]))
            return json.loads(data)

    def cuts(self, index, **options):
        return self.api("cuts", dict(id=f"{index:024x}", **options))

    def corrections(self):
        return self.api("status")["settings"]["cutProfiles"]["r6"]["corrections"]

    def test_scoring_refreshes_the_library_without_moving_cuts(self):
        result = self.cuts(1)
        settings = self.api("status")["settings"]["battleWeights"]
        weights = dict.fromkeys(settings["games"]["r6"], 0)
        self.api("battle-score", dict(game="r6", weights=weights), expected=400)
        self.api("battle-score", dict(game="r6", weights=dict(weights, kills=1)))
        current = self.cuts(1)
        self.assertEqual(current["cuts"], result["cuts"])
        self.assertEqual(current["battleScore"]["rating"], 20)
        self.assertEqual(current["clip"]["rating"], 20)
        self.assertEqual(current["clip"]["clipKills"], 1)
        self.assertNotEqual(result["battleScore"]["rating"], 20)

    def test_moves_apply_once_to_new_suggestions_and_history_is_clip_specific(self):
        for index in range(3):
            self.assertEqual(self.cuts(3)["cuts"][0]["start"], 6)
            change = dict(id=f"{index:024x}", editingTarget=hit(10), events=[hit(9)])
            updated = self.api("events", change)
            self.assertEqual(updated["eventEdits"][0]["t"], 9)
        self.assertEqual(self.corrections()["rules"], {"Outplayed": {"before": 1}})
        result = self.cuts(3)
        self.assertNotIn("corrections", result["profile"])
        self.assertEqual(result["events"][0]["t"], 10)
        cut = result["cuts"][0]
        self.assertEqual((cut["start"], cut["padding"]["before"], cut["kills"]), (5, 5, 1))
        self.assertIn("before", cut["learned"])
        self.assertEqual(self.cuts(3, personalize=False)["cuts"][0]["start"], 6)
        self.assertEqual(self.cuts(4)["cuts"][0]["start"], 6)
        self.assertEqual(self.cuts(5)["cuts"][0]["start"], 6)
        # An unrelated undo must leave all three learned moves alone.
        self.api("events", dict(id=f"{4:024x}", events=None, historyAction="undo"))
        self.assertEqual(len(self.corrections()["records"]), 3)
        key = f"{1:024x}"
        self.api("events", dict(id=key, events=None, historyAction="undo"))
        self.assertEqual(self.cuts(1)["events"][0]["t"], 10)
        self.assertEqual(len(self.corrections()["records"]), 2)
        self.assertEqual(self.cuts(3)["cuts"][0]["start"], 6)
        self.api("events", dict(id=key, events=[hit(9)], historyAction="redo"))
        self.assertEqual(self.cuts(1)["events"][0]["origin"], "manual")
        self.assertEqual(self.cuts(3)["cuts"][0]["start"], 5)
        self.api("cut-profile", dict(self.enable, forgetCorrections=True))
        self.assertEqual(self.cuts(3)["cuts"][0]["start"], 6)
        self.assertEqual(self.cuts(1)["events"][0]["t"], 9)
        self.assertNotIn("private-", self.server.cut_profiles.path.read_text("utf8"))

    def test_invalid_save_does_not_train_and_history_can_restore_a_manual_timeline(self):
        key = f"{0:024x}"
        self.api("events", dict(id=key, events=[hit(-1)]), expected=400)
        self.assertFalse(self.corrections()["records"])
        self.api("events", dict(id=key, events=[hit(10), hit(15)]))
        self.api("events", dict(id=key, events=[hit(10), hit(16)], editingTarget=hit(15)))
        self.assertEqual([r["action"] for r in self.corrections()["records"]], ["added", "move"])
        self.api("events", dict(id=key, events=[hit(10), hit(15)], historyAction="undo"))
        self.assertEqual([r["action"] for r in self.corrections()["records"]], ["added"])
        self.api("events", dict(id=key, events=[hit(10), hit(16)], historyAction="redo"))
        self.assertEqual([e["t"] for e in self.cuts(0)["events"]], [10, 16])
        self.assertEqual([r["action"] for r in self.corrections()["records"]], ["added", "move"])

    def test_repeated_rejections_only_discount_weak_evidence_on_the_same_recorder(self):
        archive = self.server.archive
        for i in range(5):
            archive.save_analysis(archive.get(f"{i:024x}"), dict(
                complete=True, editVersion=6, labels={}, events=[dict(hit(20), score=.88)]))
        for i in range(3):
            self.api("events", dict(id=f"{i:024x}", events=[hit(10)], editingTarget=hit(20)))
        result = self.cuts(3)
        self.assertEqual([(e["t"], e["confirmed"]) for e in result["events"]], [(10, True), (20, False)])
        self.assertEqual(result["events"][1]["score"], .83)
        self.assertEqual(self.cuts(4)["events"][1]["score"], .88)
        self.assertEqual(self.cuts(3, personalize=False)["events"][1]["score"], .88)
        self.assertEqual(result["cuts"][0]["kills"], 1)
        self.api("events", dict(id=f"{3:024x}", events=[hit(10), hit(20)], editingTarget=hit(20)))
        self.assertFalse(self.corrections()["rules"])
        self.assertTrue(all(e["confirmed"] for e in self.cuts(3)["events"]))
