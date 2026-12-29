"""Exercise bounded desktop sync against an isolated SQLite index."""

from contextlib import closing
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import archive
from app import Server


def key(n):
    return f"{n:024x}"


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.server = Server(Path(scratch.name), 0)
        self.addCleanup(self.server.server_close)
        self.library = self.server.archive
        self.library.set_roots([])
        self.insert(1, 2, 3)

    def insert(self, *numbers):
        with closing(self.library._connect()) as db, db:
            db.executemany("""INSERT INTO clips
                (id, path, game, source, size, modified, duration, imported)
                VALUES (?, ?, 'apex', 'NVIDIA', 30, ?, 16, ?)""",
                ((key(n), f"Apex/{n}.mp4", n, json.dumps({"title": "镜头 " + str(n)})) for n in numbers))

    def read(self, since=None):
        return json.loads(gzip.decompress(self.server.library_snapshot(since)))

    def assert_rebuilds(self, old, patch):
        self.assertEqual(patch["base"], old["revision"])
        rows = {c["id"]: c for c in old["clips"]}
        for removed in patch["removed"]:
            del rows[removed]
        rows.update({c["id"]: c for c in patch["clips"]})
        order = patch.get("order", list(rows))
        self.assertEqual(set(order), set(rows))
        self.assertEqual([rows[k] for k in order], self.library.clips())

    def test_edit_only_reads_one_key_even_for_repeated_edits(self):
        initial = self.read()
        for name in ["Label 1", "Label 2"]:
            self.library.update(key(2), {"title": name})
            self.server.refresh(key(2))
        with patch.object(self.library, "grid_rows", wraps=self.library.grid_rows) as grid, patch(
                "archive._clip", wraps=archive._clip) as make:
            diff = self.read(0)
            self.assertEqual(grid.call_args.args[1], {key(2)})
            self.assertEqual(make.call_count, 1)
            self.assertEqual(self.read(0), diff)
            grid.assert_called_once()
        self.assertNotIn("order", diff)
        self.assertEqual(diff["clips"][0]["title"], "Label 2")
        self.assert_rebuilds(initial, diff)

    def test_mixed_scan_edit_reorder_and_duplicate_membership(self):
        initial = self.read()
        self.insert(4)
        with closing(self.library._connect()) as db, db:
            db.execute("UPDATE clips SET active=0 WHERE id=?", (key(2),))
            db.execute("UPDATE clips SET modified=5 WHERE id=?", (key(1),))
            db.execute("UPDATE clips SET digest='pair' WHERE id IN (?,?)", (key(3),key(4)))
        self.server.refresh()
        self.library.update(key(1), {"favorite": True})
        self.server.refresh(key(1))
        diff = self.read(0)
        self.assertEqual(diff["removed"], [key(2)])
        self.assertEqual(diff["order"], [key(1), key(4), key(3)])
        self.assert_rebuilds(initial, diff)
        current = self.read()
        with closing(self.library._connect()) as db, db:
            db.execute("UPDATE clips SET active=0 WHERE id=?", (key(4),))
        self.server.refresh()
        diff = self.read(current["revision"])
        self.assertEqual([c["id"] for c in diff["clips"]], [key(3)])
        self.assert_rebuilds(current, diff)
        self.assertNotIn("base", self.read(0))

    def test_newly_analyzed_row_only_and_order_only_change(self):
        initial = self.read()
        data = dict(complete=True, labels={}, events=[dict(kind="kill", t=1, score=.98)])
        with closing(self.library._connect()) as db, db:
            db.execute("INSERT INTO analyses VALUES(?, 2, 30, 1, ?)", (key(2), json.dumps(data)))
        self.server.refresh()
        with patch("archive._clip", wraps=archive._clip) as make:
            diff = self.read(0)
            self.assertEqual(make.call_count, 1)
        self.assertEqual(diff["clips"][0]["clipKills"], 1)
        self.assert_rebuilds(initial, diff)
        old = self.read()
        with closing(self.library._connect()) as db, db:
            db.execute("UPDATE clips SET modified=5 WHERE id=?", (key(1),))
        self.server.refresh()
        diff = self.read(old["revision"])
        self.assertEqual(diff["order"], [key(1), key(3), key(2)])
        self.assert_rebuilds(old, diff)

    def test_overflow_returns_full_instead_of_partial_index_or_evicted_history(self):
        initial = self.read()
        for _ in range(self.server._edited.maxlen + 1):
            self.server.refresh(key(3))
        full = self.read(initial["revision"])
        self.assertNotIn("base", full)
        self.assertEqual(full["clips"], initial["clips"])
        current = self.read()
        with patch.object(self.server._snapshot, "MAX_ROWS", 3), patch.object(
                self.server._snapshot, "MAX_PAYLOAD", 1):
            self.insert(4)
            self.server.refresh()
            full = self.read(current["revision"])
            self.assertNotIn("base", full)
            self.assertEqual(full["clips"], self.library.clips())
            self.assertIsNone(self.server._snapshot._index)
            self.assertIsNone(self.server._snapshot._payload)
            self.assertNotIn("base", self.read(full["revision"]))

    def test_edit_and_undo_still_replace_optimistic_rows_across_windows(self):
        self.library.update(key(1), {"favorite": False})
        initial = self.read()
        self.library.update(key(1), {"favorite": True})
        self.server.refresh(key(1))
        self.server.refresh()  # background analysis notification in between
        self.library.update(key(1), {"favorite": False})
        self.server.refresh(key(1))
        diff = self.read(initial["revision"])
        self.assertEqual(diff["clips"], [initial["clips"][-1]])

    def test_ambiguous_revision_is_not_reused_as_a_patch_base(self):
        self.read()
        self.server.refresh()
        self.read(0)
        # A freshly committed write between two readers of revision 1.
        self.library.update(key(1), {"favorite": True})
        self.assertTrue(self.read()["clips"][-1]["favorite"])
        self.library.update(key(1), {"favorite": False})
        self.server.refresh(key(1))
        self.assertNotIn("base", self.read(1))

    def test_removed_edit_target_cannot_leave_an_orphaned_card(self):
        self.read()
        self.library.update(key(2), {"favorite": True})
        self.server.refresh(key(2))
        # A concurrent scanner committed before publishing its notification.
        with closing(self.library._connect()) as db, db:
            db.execute("UPDATE clips SET active=0 WHERE id=?", (key(2),))
        view = self.read(0)
        self.assertNotIn("base", view)
        self.assertEqual(view["clips"], self.library.clips())

    def test_second_window_with_an_expired_cursor_reuses_full_response(self):
        current = self.read()
        with patch.object(self.library, "grid_rows", side_effect=AssertionError("Cache miss")):
            self.assertEqual(self.read(999), current)

    def test_inflight_snapshot_then_edit_never_loses_a_change(self):
        marker, resume = threading.Event(), threading.Event()
        original, received = self.library.grid_rows, []

        def delay(*args):
            for row in original(*args):
                if not marker.is_set():
                    marker.set()
                    if not resume.wait(10):
                        raise TimeoutError
                yield row

        with patch.object(self.library, "grid_rows", side_effect=delay):
            reader = threading.Thread(target=lambda: received.append(self.read()))
            reader.start()
            try:
                self.assertTrue(marker.wait(5))
                self.library.update(key(2), {"favorite": True})
                self.server.refresh(key(2))
            finally:
                resume.set()
                reader.join(10)
        original_view, = received
        self.assertFalse(original_view["clips"][1]["favorite"])
        self.assert_rebuilds(original_view, self.read(original_view["revision"]))


if __name__ == "__main__":
    unittest.main()
