"""Review/recycle tests run exclusively on synthetic temp files with a mock shell."""
from contextlib import closing
import ctypes as ct
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from app import Server
from archive import Archive
import removal


class RemovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.root = self.home / "Medal" / "Apex Legends"
        self.root.mkdir(parents=True)
        self.bin = self.home / "mock-bin"
        self.bin.mkdir()
        self.archive = Archive(self.home / "data")
        self.archive.set_roots([str(self.root)])
        self.catalog = Mock()
        self.catalog.list.return_value = []
        self.controller = removal.Removal(self.archive, self.catalog)
        self.a, self.b = [self.record(f"clip-{i}.mp4") for i in range(2)]
        fake = patch("removal._recycle", side_effect=self.mock_recycle)
        self.recycle = fake.start()
        self.addCleanup(fake.stop)
        drive = patch("removal._fixed", return_value=True)
        self.fixed = drive.start()
        self.addCleanup(drive.stop)

    def record(self, name):
        path = self.root / name
        path.write_bytes(b"synthetic recording")
        key = hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:24]
        info = path.stat()
        with closing(self.archive._connect()) as db, db:
            db.execute("""INSERT INTO clips(id,path,game,source,size,modified,duration,imported)
                     VALUES (?,?,'apex','Medal',?,?,10,?)""",
                       (key, str(path), info.st_size, info.st_mtime_ns, json.dumps(dict(title=name))))
        return dict(id=key, size=info.st_size, mtime=info.st_mtime_ns / 1e9)

    def path(self, item):
        return Path(self.archive.get(item["id"])["path"])

    def mock_recycle(self, source, stamp):
        self.assertEqual(source.parent.resolve(), self.root)
        self.assertEqual(removal._identity(source), stamp)
        source.rename(self.bin / source.name)
        return True

    def confirm(self, review, *items, **options):
        return self.controller.apply(review["token"], [item["id"] for item in items], **options)

    def test_subset_only_preserves_annotations_after_restore(self):
        source = self.path(self.a)
        self.archive.update(self.a["id"], {"title": "Edited"})
        self.archive.correct_events(self.archive.get(self.a["id"]), [{"t": 5, "kind": "kill"}])
        review = self.controller.review([self.a, self.b])
        row = review["rows"][0]
        self.assertEqual((row["reason"], row["title"], row["path"]), ("", "Edited", str(source)))
        result = self.confirm(review, self.a)
        self.assertEqual(result, dict(changed=1, deleted=[self.a["id"]], skipped=0, reasons={}))
        self.assertIsNone(self.archive.get(self.a["id"]))
        self.assertFalse(source.exists())
        self.assertTrue(self.path(self.b).exists())
        with self.assertRaises(ValueError):
            self.confirm(review, self.b)
        (self.bin / source.name).rename(source)
        with patch("archive.metadata", None):
            self.archive.scan()
        restored = self.archive.get(self.a["id"])
        self.assertEqual(restored["title"], "Edited")
        self.assertEqual(restored["eventEdits"][0]["kind"], "kill")

    def test_protections_are_independent_and_require_explicit_overrides(self):
        self.archive.update(self.a["id"], {"favorite": True})
        self.catalog.list.return_value = [dict(sources=[self.a, self.b])]
        review = self.controller.review([self.a, self.b])
        self.assertTrue(review["rows"][0]["favorite"] and review["rows"][0]["used"])
        self.assertEqual(self.confirm(review, self.a, self.b)["reasons"], {"favorite": 1, "used": 1})
        again = self.controller.review([self.a])
        self.assertEqual(self.confirm(again, self.a, includeFavorites=True)["reasons"], {"used": 1})
        self.recycle.assert_not_called()
        final = self.controller.review([self.a])
        result = self.confirm(final, self.a, includeFavorites=True, includeUsed=True)
        self.assertEqual(result["deleted"], [self.a["id"]])

    def test_new_protections_after_review_cannot_be_bypassed_by_blanket_override(self):
        review = self.controller.review([self.a, self.b])
        self.archive.update(self.a["id"], {"favorite": True})
        self.catalog.list.return_value = [{"sources": [self.b]}]
        result = self.confirm(review, self.a, self.b, includeFavorites=True, includeUsed=True)
        self.assertEqual(result["reasons"], {"favorite": 1, "used": 1})
        self.recycle.assert_not_called()

    def test_replaced_even_with_identical_size_and_mtime(self):
        source = self.path(self.a)
        before = source.stat()
        review = self.controller.review([self.a])
        source.rename(self.root / "previous.mp4")
        source.write_bytes(b"x" * before.st_size)
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.confirm(review, self.a)["reasons"], {"changed": 1})
        self.recycle.assert_not_called()

    def test_selection_validation_rejects_paths_unreviewed_expired_and_duplicate_ids(self):
        for invalid in (None, [], [None], [self.a] * 501, [self.b] * 2, [dict(self.a, path="a.mp4")],
                        [dict(self.a, size=True)], [dict(self.a, mtime=float("nan"))]):
            with self.assertRaises(ValueError):
                self.controller.review(invalid)
        for other in (self.b, dict(id="../unreviewed.mp4")):
            with self.assertRaises(ValueError):
                self.confirm(self.controller.review([self.a]), self.a, other)
        review = self.controller.review([self.a])
        with self.assertRaises(ValueError):
            self.confirm(review, self.a, includeUsed=1)
        with patch("removal.time.monotonic", return_value=float("inf")), self.assertRaises(ValueError):
            self.confirm(review, self.a)
        self.recycle.assert_not_called()

    def test_changed_unavailable_location_exclusion_and_hardlink(self):
        stale = self.controller.review([dict(self.a, mtime=self.a["mtime"] - 1)])
        self.assertEqual(self.confirm(stale, self.a)["reasons"], {"changed": 1})
        valid = self.controller.review([self.a])
        self.fixed.return_value = False
        self.assertEqual(self.confirm(valid, self.a)["reasons"], {"unsafe": 1})
        self.fixed.return_value = True
        valid = self.controller.review([self.a])
        self.archive.exclusions = lambda: {self.root}
        self.assertEqual(self.confirm(valid, self.a)["reasons"], {"unsafe": 1})
        self.archive.exclusions = lambda: set()
        valid = self.controller.review([self.a])
        self.archive.set_roots([str(self.bin)])
        self.assertEqual(self.confirm(valid, self.a)["reasons"], {"unsafe": 1})
        self.archive.set_roots([str(self.root)])
        os.link(self.path(self.a), self.home / "alias.mp4")
        self.assertEqual(self.controller.review([self.a])["rows"][0]["reason"], "unsafe")
        self.recycle.assert_not_called()

    def test_recycle_failure_and_false_positive_never_inactivate_existing_sources(self):
        for answer in (False, True, OSError("access denied")):
            self.recycle.side_effect = [answer]
            review = self.controller.review([self.a])
            self.assertEqual(self.confirm(review, self.a)["reasons"], {"recycle": 1})
            self.assertTrue(self.path(self.a).exists())

    def test_http_review_guard_and_refresh_after_removal(self):
        s = Server(self.home / "data", port=0)
        self.addCleanup(s.server_close)
        worker = threading.Thread(target=s.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(s.shutdown)

        def request(action, payload, expected=200):
            with closing(HTTPConnection("127.0.0.1", s.server_port, timeout=5)) as client:
                client.request("POST", "/api/removal-" + action, json.dumps(payload),
                               {"Content-Type": "application/json", "Origin": s.url})
                response = client.getresponse()
                data = response.read()
                self.assertEqual(response.status, expected, data[:200])
                return json.loads(data)

        review = request("review", {"items": [self.a, self.b]})
        apply = dict(ids=[self.b["id"]], token=review["token"], includeFavorites=False, includeUsed=False)
        request("apply", dict(apply, path="not accepted"), expected=400)
        revision = s.revision
        with patch.object(s.automation, "discard_sources") as discard:
            result = request("apply", apply)
            discard.assert_called_once_with([self.b["id"]])
        self.assertEqual(result["changed"], 1)
        self.assertGreater(s.revision, revision)
        self.assertEqual([c["id"] for c in s.archive.clips()], [self.a["id"]])
        request("apply", apply, expected=400)

    @unittest.skipUnless(os.name == "nt", "Windows COM")
    def test_shell_guard_aborts_nondeletions_or_missing_recycle_flag(self):
        path = self.path(self.a)
        guard = removal._RecycleGuard(path, removal._identity(path))
        # The guard rejects before dereferencing any shell item.
        self.assertEqual(guard.before(None, 0, 1), removal._ABORT)
        self.assertEqual(guard.before(None, removal._RECYCLE, None), removal._ABORT)
        guard.accepted = True
        guard.after(None, removal._RECYCLE, None, 0, None)
        self.assertFalse(guard.recycled)
        guard.after(None, removal._RECYCLE, None, -1, 1)
        self.assertFalse(guard.recycled)
        guard.after(None, removal._RECYCLE, None, 0, ct.c_void_p(1))
        self.assertTrue(guard.recycled)
