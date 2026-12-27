"""Isolated maintenance tests: no access to real capture folders or profiles."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import Server
from cleanup import Cleanup, HOLD


class LibraryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.root = self.base / "Medal" / "Apex Legends"
        self.root.mkdir(parents=True)
        self.data = self.base / "data"
        self.server = Server(self.data, 0)
        self.addCleanup(self.server.server_close)
        self.m = self.server.management
        self.clean = self.m.clean
        self.lib = self.server.archive
        self.lib.set_roots([str(self.root)])
        self.original = b"same stream data"
        for i in range(3):
            p = self.root / f"clip-{i}.mp4"
            p.write_bytes(self.original)
            os.utime(p, (1700000000 + i, 1700000000 + i))
        with patch("archive._duration", return_value=9):
            self.lib.scan()
        self.lib.dedupe()
        self.a, self.b, self.c = [c["id"] for c in self.lib.clips()]
        self.path = Path(self.lib.get(self.c)["path"])
        self.target = self.path.parent / HOLD / self.path.name
        self.item = dict(id=self.c, keep=self.a, kind="exact")

    def hold(self, *items):
        return self.m.action("/api/hold", dict(items=list(items) or [self.item]))

    def restore(self):
        return self.m.action("/api/restore-held", dict(ids=[self.c]))

    def test_favorites_edits_and_conflicting_selection(self):
        self.assertEqual(self.clean.groups()[0]["keep"], self.a)
        self.lib.update(self.b, {"character": "Loba"})
        self.assertEqual(self.clean.groups()[0]["reason"], "edited")
        self.lib.update(self.c, {"favorite": True})
        group = self.m.summary()["groups"][0]
        self.assertEqual((group["keep"], group["reason"], group["recommended"]),
                         (self.c, "favorite", [self.a]))
        self.assertEqual(self.hold()["reasons"], {"favorite": 1})
        for items in ([self.item, self.item], [self.item, dict(self.item, id=self.a, keep=self.c)],
                      [dict(self.item, path=str(self.path))], [dict(self.item, keep=self.c)],
                      [dict(self.item, keep="../x")], [dict(self.item, kind="other")], [None]):
            with self.assertRaises(ValueError):
                self.hold(*items)
        self.assertTrue(self.path.is_file())

    def test_round_trip_survives_scan_and_restart(self):
        self.lib.update(self.c, {"character": "Ash", "map": "Broken Moon"})
        self.assertEqual(self.hold(), {"changed": 1, "skipped": 0})
        self.assertEqual(self.target.read_bytes(), self.original)
        self.assertEqual(self.clean.locate(self.c), self.target)
        with self.assertRaises(FileNotFoundError):
            self.clean.locate(str(self.path))
        self.assertFalse(self.path.exists())
        self.lib.set_roots([str(self.root), str(self.target.parent)])
        self.lib.scan()
        self.assertIsNone(self.lib.get(self.c))
        self.assertEqual(len(self.lib.clips()), 2)
        reopened = Cleanup(self.lib, self.server.media)
        self.assertTrue(reopened.held()[0]["available"])
        self.assertEqual(reopened.restore([self.c])["changed"], 1)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.lib.get(self.c)["character"], "Ash")
        self.assertEqual(len(self.clean.held()), 0)
        self.assertEqual(self.restore()["changed"], 0)

    def test_file_replaced_with_same_size_and_time(self):
        for key in (self.a, self.c):
            p = Path(self.lib.get(key)["path"])
            info = p.stat()
            p.write_bytes(b"x" * info.st_size)
            os.utime(p, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(self.hold()["changed"], 0)
            self.assertTrue(self.path.is_file())
            p.write_bytes(self.original)
            os.utime(p, ns=(info.st_atime_ns, info.st_mtime_ns))

    def test_no_overwrite_or_restore_to_disconnected_root(self):
        self.assertEqual(self.hold()["changed"], 1)
        self.path.write_bytes(b"new recording")
        self.lib.scan()
        self.assertIsNone(self.lib.get(self.c))
        self.assertFalse(self.clean.held()[0]["available"])
        self.assertEqual(self.restore()["reasons"], {"occupied": 1})
        self.assertEqual(self.path.read_bytes(), b"new recording")
        self.path.unlink()
        self.lib.set_roots([])
        self.assertEqual(self.restore()["skipped"], 1)
        self.assertEqual(self.target.read_bytes(), self.original)
        self.lib.set_roots([str(self.root)])
        self.assertEqual(self.restore()["changed"], 1)

    def test_staging_collision_and_move_failure(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"do not overwrite")
        self.assertEqual(self.hold()["changed"], 0)
        self.assertEqual(self.target.read_bytes(), b"do not overwrite")
        self.target.unlink()
        with patch("cleanup._rename", side_effect=PermissionError):
            self.assertEqual(self.hold()["reasons"], {"unavailable": 1})
        self.assertEqual(self.clean.held(), [])
        self.assertTrue(self.path.exists())

    def test_interrupted_after_rename(self):
        def crash(src, dst):
            src.rename(dst)
            raise SystemExit()
        with patch("cleanup._rename", side_effect=crash), self.assertRaises(SystemExit):
            self.hold()
        restarted = Cleanup(self.lib, self.server.media)
        self.assertIsNone(self.lib.get(self.c))
        self.assertEqual(restarted.restore([self.c])["changed"], 1)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_only_generated_cache_entries_removed(self):
        media = self.server.media
        name = "f"*32 + ".jpg"
        for p in (media.cache / name, media.posters / name, media.exports / name, media.cache / "art.jpg"):
            p.write_bytes(b"123")
        (media.cache / "old").mkdir()
        (media.cache / "old" / name).write_bytes(b"123")
        self.assertEqual(self.clean.cache(), dict(count=2, bytes=6))
        self.assertEqual(self.m.action("/api/clear-cache", {}), dict(count=2, bytes=6))
        self.assertTrue((media.cache / "art.jpg").exists())
        self.assertTrue((media.cache / "old" / name).exists())
        self.assertTrue((media.exports / name).exists())
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_no_moves_during_background_jobs(self):
        self.server.scanning = True
        with self.assertRaises(ValueError):
            self.hold()
        self.server.scanning = False
        self.server.job = dict(state="running")
        with self.assertRaises(ValueError):
            self.hold()
        self.server.job = {}
        self.server.automation.current = object()
        with self.assertRaises(ValueError):
            self.hold()
        self.server.automation.current = None
        self.assertFalse(self.server.automation.maintenance)
        self.assertTrue(self.path.is_file())

    def test_game_pause_user_pause_and_cancellation(self):
        job = self.m.search
        self.server.analysis.set_game(True)
        self.assertEqual(job.command({"action": "start"})["state"], "paused")
        with self.assertRaises(ValueError):
            self.hold()
        job.command({"action": "pause"})
        self.server.analysis.set_game(False)
        self.assertEqual(job.status()["state"], "paused")
        job.command({"action": "cancel"})
        job.worker.join(2)
        self.assertEqual(job.status()["state"], "cancelled")
        with self.assertRaises(ValueError):
            job.command(dict(action="start", ids=["x"]))

    def test_similar_pair_requires_live_scan_result(self):
        item = dict(self.item, kind="similar")
        job = self.m.search
        self.assertEqual(self.hold(item)["changed"], 0)
        pair = dict(a=self.a, b=self.c, score=93, matches=7, atA=1, atB=1)
        with patch("management.similarity.find", return_value=dict(pairs=[pair])):
            job.command(dict(action="start"))
            job.worker.join(3)
        self.assertEqual(job.status()["pairs"], [pair])
        self.assertEqual(self.hold(dict(item, id=self.b))["changed"], 0)
        self.assertEqual(self.hold(item)["changed"], 1)
        self.assertFalse(job.status()["pairs"])
        self.assertEqual(self.restore()["changed"], 1)
        self.assertEqual(self.hold(item)["changed"], 0)

    def test_reparse_guard_prevents_out_of_tree_moves(self):
        with patch("cleanup._plain", side_effect=lambda p, directory=False: p != self.target.parent):
            self.assertEqual(self.hold()["changed"], 0)
        self.assertTrue(self.path.exists())
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
