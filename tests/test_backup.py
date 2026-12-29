"""Portable backup and restore on isolated synthetic archives."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import backup
from archive import Archive
from backup import Backups
from calibration import REGIONS


def fixture(byte=0):
    def box(kind, content):
        return struct.pack(">I4s", len(content) + 8, kind) + content
    return (box(b"moov", box(b"mvhd", bytes(12) + struct.pack(">II", 1000, 7000))) +
            box(b"mdat", b"private-footage" + bytes([byte]) * 18000))


def forged(doc):
    # The file digest is for detecting accidental corruption. Correct checksums
    # do not make a forged JSON document trustworthy.
    data = zlib.compress(json.dumps(doc).encode())
    return backup._MAGIC + hashlib.sha256(data).digest() + data


class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.a, self.source, self.left = self.library("old", "Private original")
        self.b, self.target, self.right = self.library("new", "Renamed")

    def library(self, name, title):
        root = self.base / name
        folder = root / "Medal" / "Apex Legends"
        folder.mkdir(parents=True)
        path = folder / (title + ".mp4")
        path.write_bytes(fixture())
        db = Archive(root / "index")
        db.set_roots([str(folder)])
        db.scan()
        return db, Backups(db, root / "index"), db.clips()[0]

    def snapshot(self, manager=None):
        manager = manager or self.source
        info = manager.create()
        path = manager.directory / info["name"]
        self.assertEqual(path.suffix, ".cliparchive")
        self.assertEqual(info["size"], path.stat().st_size)
        return path.read_bytes()

    def edit(self):
        cid = self.left["id"]
        self.a.update(cid, dict(favorite=True, map="Olympus", tagEdits="快速连杀, 1v3", title="三杀"))
        self.a.correct_events(self.left, [dict(t=2, kind="kill", headshot=True)])
        self.a.save_analysis(self.left, dict(
            labels={"character": {"value": "Loba", "auto": True}, "rank": {"value": "白金", "auto": True}},
            events=[dict(kind="kill", t=2, score=.91)], intel=[dict(kind="weapon", t=1, end=3,
                                                                     value="R-99", score=.96)],
            editVersion=4, hudVersion=1, health=51, damage=400, rating=80, complete=True))
        key = "a" * 16
        self.a.profiles.data = {
            "profiles": {key: dict(name="4:3", game="apex", aspect="4:3",
                                    boxes={k: [0, 0, 1, 1] for k in REGIONS["apex"]})},
            "defaults": {"apex/Medal/4:3": key}, "clips": {cid: key}}

    def test_renamed_migration_hud_rebinding_and_safety_snapshot(self):
        self.edit()
        self.a.update(self.left["id"], dict(matchType="unranked"))
        blob = self.snapshot()
        text = json.dumps(backup._unpack(blob))
        for hidden in (str(self.base.name), "private-footage", "Private original", "mp4", "roots"):
            self.assertNotIn(hidden, text)
        preview = self.target.inspect(blob)
        for key in ("matched", "moved", "total", "analyses", "profiles", "corrections"):
            self.assertEqual(preview[key], 1)
        self.assertFalse(self.b.clips()[0]["favorite"])
        result = self.target.apply(preview["token"], False)
        self.assertEqual(result["updated"], 1)
        cid = self.right["id"]
        reloaded = Archive(self.target.root)
        clip = reloaded.get(cid)
        self.assertTrue(clip["favorite"])
        self.assertEqual(clip["tagEdits"], "快速连杀, 1v3")
        self.assertEqual(clip["character"], "Loba")
        self.assertEqual(clip["rank"], "白金")
        self.assertEqual((clip["matchType"], clip["matchTypeSource"]), ("unranked", "manual"))
        self.assertEqual(reloaded.update(cid, dict(matchType=None))["matchType"], "ranked")
        self.assertEqual(clip["kills"], 1)
        self.assertTrue(clip["eventEdits"][0]["headshot"])
        self.assertEqual(reloaded.profiles.data["clips"], {cid: "a"*16})
        self.assertEqual(reloaded.profiles.data["defaults"], self.a.profiles.data["defaults"])
        self.assertIn("*", clip["_hud"])
        self.assertEqual(clip["weapons"], ["R-99"])
        with self.assertRaises(ValueError):
            self.target.apply(preview["token"], True)
        safety = (self.target.directory / result["safety"]).read_bytes()
        self.target.apply(self.target.inspect(safety)["token"], True)
        self.assertFalse(self.b.get(cid)["favorite"])
        self.assertIsNone(self.b.analysis(cid))
        self.assertNotIn("eventEdits", self.b.get(cid))
        self.assertNotIn(cid, self.b.profiles.data["clips"])
        self.assertEqual(Path(clip["path"]).read_bytes(), fixture())

    def test_merge_then_overwrite_and_concurrent_change(self):
        self.edit()
        self.b.update(self.right["id"], {"favorite": False, "title": "Keep"})
        self.b.correct_events(self.right, [])
        blob = self.snapshot()
        preview = self.target.inspect(blob)
        self.assertEqual(preview["conflicts"], 1)
        self.target.apply(preview["token"], False)
        row = self.b.clips()[0]
        self.assertEqual(row["title"], "Keep")
        self.assertEqual(row["eventEdits"], [])
        self.assertEqual(row["map"], "Olympus")
        self.assertFalse(row["favorite"])
        preview = self.target.inspect(blob)
        self.b.update(row["id"], {"title": "Newer"})
        with self.assertRaisesRegex(ValueError, "预览"):
            self.target.apply(preview["token"], True)
        self.assertEqual(self.b.get(row["id"])["title"], "Newer")
        preview = self.target.inspect(blob)
        self.target.apply(preview["token"], True)
        self.assertEqual(self.b.get(row["id"])["title"], "三杀")

    def test_changed_source_same_name_size_timestamp_and_unavailable_are_not_matched(self):
        original = Path(self.left["path"])
        blob = self.snapshot()
        stamp = original.stat().st_mtime_ns
        original.write_bytes(fixture(1))
        os.utime(original, ns=(stamp, stamp))
        self.assertEqual(self.source.inspect(blob)["unmatched"], 1)
        original.unlink()
        self.assertEqual(self.source.inspect(blob)["unmatched"], 1)
        self.assertEqual(self.source.create()["unavailable"], 1)

    def test_duplicate_candidates_never_share_the_same_target(self):
        self.a.update(self.left["id"], {"favorite": True})
        blob = self.snapshot()
        path = Path(self.right["path"])
        path.with_name("Another.mp4").write_bytes(fixture())
        self.b.scan()
        self.b.dedupe()
        preview = self.target.inspect(blob)
        self.assertEqual((preview["matched"], preview["ambiguous"]), (0, 1))
        with self.assertRaises(ValueError):
            self.target.apply(preview["token"])
        self.assertFalse(any(c["favorite"] for c in self.b.clips()))
        reverse = self.source.inspect(self.snapshot(self.target))
        self.assertEqual((reverse["matched"], reverse["ambiguous"]), (0, 2))
        self.assertEqual(self.target.inspect(self.snapshot(self.target))["matched"], 2)

    def test_adversarial_documents_and_bounded_decompression(self):
        self.edit()
        blob = self.snapshot()
        bad = [b"", blob[:-1], blob+b"trailer", b"PK\x03\x04", blob[:21]+bytes(40)+blob[61:]]
        for change in (
                lambda d: d.update(version=2),
                lambda d: d["clips"].append(d["clips"][0]),
                lambda d: d["clips"][0].update(path="elsewhere"),
                lambda d: d["clips"][0].update(edits={"favorite": 1}),
                lambda d: d["clips"][0]["analysis"]["labels"].update(path={}),
                lambda d: d["clips"][0]["analysis"]["events"][0].pop("score"),
                lambda d: d["clips"][0]["analysis"].update(rating=float("inf")),
                lambda d: d["clips"][0]["analysis"]["intel"][0].update(t=-40),
                lambda d: d["clips"][0]["corrections"][0].update(kind="other"),
                lambda d: d["profiles"]["a"*16].update(boxes={}),
                lambda d: d["defaults"].update({"apex/Medal/4:3": "b"*16})):
            doc = backup._unpack(blob)
            change(doc)
            bad.append(forged(doc))
        for sample in bad:
            with self.assertRaises(ValueError):
                self.target.inspect(sample)
        with patch.object(backup, "_MAX_RAW", 128):
            with self.assertRaisesRegex(ValueError, "128 MB"):
                self.target.inspect(blob)
        self.assertFalse(self.b.clips()[0]["favorite"])

    def test_failed_safety_write_and_failed_profile_write_keep_index_unchanged(self):
        self.edit()
        blob = self.snapshot()
        for fault in ("snapshot", "hud"):
            preview = self.target.inspect(blob)
            before = backup._write

            def write(path, payload):
                if fault == "snapshot" or path == self.b.profiles.path:
                    raise OSError("simulated")
                before(path, payload)

            with patch.object(backup, "_write", side_effect=write), self.assertRaises(ValueError):
                self.target.apply(preview["token"])
            self.assertFalse(self.b.clips()[0]["favorite"])
            self.assertEqual(self.b.profiles.data["profiles"], {})

    def test_stale_token_and_non_boolean_overwrite(self):
        token = self.target.inspect(self.snapshot())["token"]
        with self.assertRaises(ValueError):
            self.target.apply(token, "true")
        with patch("backup.time.monotonic", return_value=10**16), self.assertRaises(ValueError):
            self.target.apply(token, True)

    def test_recorder_favorites_are_portable(self):
        with closing(self.a._connect()) as db, db:
            db.execute("UPDATE clips SET imported=?", (json.dumps({"title": "Test", "favorite": True}),))
        self.target.apply(self.target.inspect(self.snapshot())["token"])
        self.assertTrue(self.b.get(self.right["id"])["favorite"])

    def test_preview_counts_values_that_overwrite_would_clear(self):
        blank = self.snapshot()
        self.b.update(self.right["id"], {"character": "Wraith", "favorite": True})
        self.b.correct_events(self.right, [dict(kind="kill", t=2)])
        self.b.save_analysis(self.right, dict(labels={}, events=[], complete=True))
        preview = self.target.inspect(blank)
        self.assertEqual(preview["conflicts"], 1)
        self.assertEqual(self.target.apply(preview["token"], False)["updated"], 0)
        result = self.target.apply(self.target.inspect(blank)["token"], True)
        restored = self.b.get(self.right["id"])
        self.assertNotIn("eventEdits", restored)
        self.assertFalse(restored["favorite"] or restored["character"] or restored["analyzed"])
        snapshot = (self.target.directory / result["safety"]).read_bytes()
        self.target.apply(self.target.inspect(snapshot)["token"], True)
        original = self.b.get(self.right["id"])
        self.assertTrue(original["favorite"] and original["analyzed"])
        self.assertEqual(original["character"], "Wraith")
        self.assertEqual(original["eventEdits"][0]["kind"], "kill")

    def test_linked_destination_is_rejected_before_writing(self):
        self.source.directory.mkdir()
        lstat = Path.lstat

        class Junction:
            st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
            st_mode = stat.S_IFDIR

        def fake(path):
            return Junction() if path == self.source.directory else lstat(path)

        with patch.object(Path, "lstat", fake), self.assertRaisesRegex(ValueError, "目录链接"):
            self.source.create()
        self.assertFalse(list(self.source.directory.iterdir()))


if __name__ == "__main__":
    unittest.main()
