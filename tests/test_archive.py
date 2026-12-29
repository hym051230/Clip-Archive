import json
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from archive import Archive


def box(kind, content):
    return struct.pack(">I4s", len(content) + 8, kind) + content


def movie(ticks=14500, version=0):
    # Extended-size mdat followed by moov, as used in long recordings.
    mdat = struct.pack(">I4sQ", 1, b"mdat", 20) + b"data"
    if version == 1:
        header = b"\1" + bytes(19) + struct.pack(">IQ", 1000, ticks)
    else:
        header = bytes(12) + struct.pack(">II", 1000, ticks)
    return mdat + box(b"moov", box(b"free", b"") + box(b"mvhd", header))


class TestArchive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / "videos"
        self.folder.mkdir()
        self.archive = Archive(self.base / "db")
        self.archive.set_roots([str(self.folder)])

    def write(self, name, content=None):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if content is not None else movie())
        return path

    def test_discovery(self):
        relative = ["Videos/Overwolf/Outplayed", "Medal/Clips", "Outplayed/Outplayed"]
        expected = [self.base / name for name in relative]
        for path in expected:
            path.mkdir(parents=True)
        with patch("archive._fixed_drives", return_value=[self.base]), \
             patch("archive._video_dirs", return_value=[self.base / "Videos"]):
            self.assertEqual(self.archive.discover(), list(map(str, expected)))

    def test_apex_mode_metadata_updates_existing_clips_and_respects_manual_edits(self):
        base = self.folder / "Outplayed"
        path = self.write("Outplayed/Apex Legends/replay.mp4")
        self.archive.set_roots([str(base)])
        self.archive.scan()
        clip, = self.archive.clips()
        cid = clip["id"]
        self.assertEqual(clip["matchType"], "unknown")
        shard = base / "outplayed-backup/library-2025/matches_0.json"
        shard.parent.mkdir(parents=True)

        def rescan(mode):
            shard.write_text(json.dumps([dict(info=dict(gameMode=mode), medias=[dict(path=str(path))])]))
            self.assertTrue(self.archive.scan())
            updated = self.archive.get(cid)
            self.assertEqual(updated["mtime"], clip["mtime"])
            return updated

        auto = rescan("Ranked")
        self.assertEqual((auto["matchType"], auto["matchTypeSource"]), ("ranked", "recorder"))
        self.assertFalse(self.archive.scan())
        self.archive.update(cid, dict(matchType="ranked"))
        correction = rescan("Trio")
        self.assertEqual((correction["matchType"], correction["matchTypeSource"]), ("ranked", "manual"))
        self.assertEqual(Archive(self.base / "db").get(cid)["matchType"], "ranked")
        reset = self.archive.update(cid, dict(matchType=None))
        self.assertEqual((reset["matchType"], reset["matchTypeSource"]), ("unranked", "recorder"))
        self.assertEqual(self.archive.update(cid, dict(rank="黄金 II"))["matchType"], "unranked")
        self.assertEqual(self.archive.update(cid, dict(matchType="unknown"))["matchType"], "unknown")
        for invalid in ("Ranked", "auto", 1, True, ["unranked"], {}):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                self.archive.update(cid, dict(matchType=invalid))

    def test_apex_modes_do_not_guess_from_missing_ranks_or_touch_r6(self):
        for name in ("NVIDIA/Apex Legends/Ranked-3k.mp4", "Medal/Apex Legends/Unranked.mp4",
                     "Apex/非排位三杀.mp4", "Apex/Session.mp4", "R6/ranked.mp4"):
            self.write(name)
        self.archive.scan()
        recordings = {Path(c["path"]).stem: c for c in self.archive.clips()}
        self.assertEqual(recordings["Ranked-3k"]["matchType"], "ranked")
        self.assertEqual(recordings["Unranked"]["matchType"], "unranked")
        self.assertEqual(recordings["非排位三杀"]["matchType"], "unranked")
        self.assertNotIn("matchType", recordings["ranked"])
        with self.assertRaises(ValueError):
            self.archive.update(recordings["ranked"]["id"], dict(matchType="ranked"))
        row = recordings["Session"]
        for trusted in (False, True):
            self.archive.save_analysis(row, dict(labels={"rank":dict(value="铂金 II", auto=trusted)},
                                                 events=[], complete=False))
            refreshed = self.archive.get(row["id"])
            self.assertEqual(refreshed["matchType"], "ranked" if trusted else "unknown")
        self.assertEqual(self.archive.update(row["id"], dict(rank=""))["matchType"], "unknown")

    def test_digest_index_only_tracks_active_hashed_versions(self):
        first = self.write("Apex/first.mp4")
        second = self.write("Apex/second.mp4")
        self.archive.scan()
        self.assertEqual(self.archive.duplicate_versions(), {})
        self.archive.dedupe()
        self.assertEqual(self.archive.duplicate_versions(), {
            (c["id"], c["size"], c["mtime"]):c["duplicate"] for c in self.archive.clips()})
        second.unlink()
        self.archive.scan()
        self.assertEqual(len(self.archive.duplicate_versions()), 1)
        first.write_bytes(movie() + b"updated")
        self.archive.scan()
        self.assertEqual(self.archive.duplicate_versions(), {})

    def test_recorder_does_not_inherit_game_tokens_from_unrelated_ancestors(self):
        from archive import _classify
        other = Path("Medal/Clips/Valorant/MedalTVValorant20200102101010000.mp4")
        for token in ("tmp0r61x4", "backup_r6_2023", "Apex archives"):
            with self.subTest(token=token):
                self.assertIsNone(_classify(Path(token) / "Videos" / other))
                siege = Path(token) / "Medal/Clips/R6/round.mp4"
                self.assertEqual(_classify(siege)[:2], ("r6", "Medal"))
        self.assertEqual(_classify(Path("R6/Medal/round.mp4"))[:2], ("r6", "Medal"))

    def test_scan_realistic_names_and_overlapping_roots(self):
        self.write("Medal/Clips/Tom Clancys Rainbow Six Siege/MedalTVTomClancysRainbowSixSiege20200101090000000.mp4")
        self.write("Outplayed/Apex Legends/session/Apex Legends_01-02-2020_09-00-3-0.MP4", movie(1234, 1))
        self.write("Outplayed/Rainbow 6 Siege/round.mp4")
        self.write("Apex/精选.mov")
        self.write("Medal/Clips/Valorant/MedalTVValorant20200102101010000.mp4")
        self.write("Outplayed/Recently Deleted/Apex Legends.mp4")
        self.write("Outplayed/Temp/R6.mp4")
        self.write("R6/empty.mp4", b"")
        self.write("R6/cover.png")
        self.archive.set_roots([str(self.folder), str(self.folder / "Outplayed")])
        self.archive.scan()
        clips = self.archive.clips()
        self.assertEqual(len(clips), 4)
        self.assertCountEqual(
            [(c["game"], c["source"], c["duration"]) for c in clips],
            [("apex", "Outplayed", 1.234), ("apex", "本地", 14.5),
             ("r6", "Medal", 14.5), ("r6", "Outplayed", 14.5)],
        )
        self.assertIn("Apex Legends · 01.02 09:00:03", [c["title"] for c in clips])

    def test_invalid_video_never_blocks_scan(self):
        self.write("Apex/truncated.mp4", movie()[:-3])
        self.write("Apex/invalid.mp4", struct.pack(">I4s", 2, b"ftyp"))
        self.archive.scan()
        self.assertEqual([c["duration"] for c in self.archive.clips()], [0, 0])

    def test_split_outplayed_segments_have_distinct_titles(self):
        for segment in range(2):
            self.write(f"Outplayed/Apex Legends 01-03-2020 10-00-00-100_{segment}.mp4")
        self.archive.scan()
        self.assertCountEqual([c["title"] for c in self.archive.clips()],
                              ["Apex Legends · 01.03 10:00:00 #1", "Apex Legends · 01.03 10:00:00 #2"])

    def test_edits_persist_across_rescan_and_disconnect(self):
        path = self.write("R6/clip.mp4")
        recorder = Mock()
        recorder.parse_filename.return_value = {"kills": 1}
        recorder.load_metadata.return_value = {
            str(path).casefold(): {"map": "Clubhouse", "kills": 4, "favorite": True}
        }
        with patch("archive.metadata", recorder):
            self.archive.scan()
            clip = self.archive.clips()[0]
            self.assertEqual(clip["kills"], 4)
            self.assertEqual(clip["map"], "Clubhouse")
            self.assertTrue(clip["favorite"])
            recorder.load_metadata.return_value = {}
            with patch("archive._duration", side_effect=AssertionError("unexpected video read")):
                self.archive.scan()
            self.assertEqual(self.archive.get(clip["id"]), clip)
            changes = {"title": "一打四", "favorite": False, "map": "", "kills": None, "character": "Ash"}
            self.archive.update(clip["id"], changes)
            reopened = Archive(self.base / "db")
            self.assertEqual(reopened.roots(), [str(self.folder)])
            reopened.set_roots([])
            reopened.scan()
            self.assertIsNone(reopened.get(clip["id"]))
            reopened.set_roots([str(self.folder)])
            reopened.scan()
        self.assertEqual(reopened.get(clip["id"]), {**clip, **changes, "killsEdited": True, "keywords": ""})

    def test_exact_duplicates_and_changes(self):
        self.write("Apex/a.mp4")
        second = self.write("R6/b.mp4")
        self.write("R6/c.mp4", movie(15000))
        self.archive.scan()
        self.archive.dedupe()
        clips = {c["title"]: c for c in self.archive.clips()}
        self.assertTrue(clips["a"]["duplicate"])
        self.assertEqual(clips["a"]["duplicate"], clips["b"]["duplicate"])
        self.assertEqual(clips["c"]["duplicate"], "")
        second.write_bytes(movie(32123, 1))
        self.archive.scan()
        self.archive.dedupe()
        self.assertEqual(self.archive.get(clips["b"]["id"])["duration"], 32.123)
        self.assertFalse(any(c["duplicate"] for c in self.archive.clips()))
        second.unlink()
        self.archive.scan()
        self.assertIsNone(self.archive.get(clips["b"]["id"]))

    def test_concurrent_writes_and_scan(self):
        self.write("Apex/a.mp4")
        self.archive.scan()
        clip = self.archive.clips()[0]
        with ThreadPoolExecutor(max_workers=3) as workers:
            tasks = [
                workers.submit(self.archive.update, clip["id"], {"favorite": True}),
                workers.submit(self.archive.update, clip["id"], {"kills": 0}),
                workers.submit(self.archive.scan),
            ]
            for task in tasks:
                task.result()
        self.assertEqual(self.archive.get(clip["id"]), {**clip, "favorite": True, "kills": 0,
                                                       "killsEdited": True, "keywords": "0杀 0K 0击杀 零杀"})

    def test_validation(self):
        self.write("R6/one.mp4")
        self.archive.scan()
        clip = self.archive.clips()[0]
        self.assertIsNone(self.archive.update("missing", {"kills": 0}))
        for changes in [{"kills": -1}, {"kills": True}, {"favorite": 1}, {"title": " "}, {"path": "x"}]:
            with self.assertRaises(ValueError):
                self.archive.update(clip["id"], changes)
        self.assertEqual(self.archive.get(clip["id"]), clip)
        for roots in [["relative"], [str(self.base / "missing")], [None]]:
            with self.assertRaises(ValueError):
                self.archive.set_roots(roots)
