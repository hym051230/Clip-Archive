import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from metadata import _legend, _outplayed_events, load_metadata, parse_filename


def medal_string(value):
    raw = value.encode("utf-8")
    if len(raw) < 12:
        return bytes([len(raw) * 16 + 7]) + raw
    return b"\xc7" + bytes([len(raw)]) + raw


def record(payload):
    return b"\xdc" + len(payload).to_bytes(2, "big") + payload


class TestMetadata(unittest.TestCase):
    def test_kill_traits_require_explicit_flags_or_metric_distance(self):
        marks = _outplayed_events(dict(type="replay", startTime=5, endTime=15, events=[
            dict(type="headshot", time=250),
            dict(type="kill", time=1000, distance=88, isLongRange="true"),
            dict(type="kill", time=1000, isWallbang=True, distanceMeters=30),
            dict(type="kill", time=2000, isHeadshot=True, distanceMeters=29.9),
            dict(type="armorBreak", time=2400), dict(type="squadWipe", time=2600),
            dict(type="kill", time=5000, distanceMeters=float("inf"), throughWall=1),
        ]))
        self.assertEqual(marks, [
            dict(kind="kill", t=1), dict(kind="kill", t=1, penetration=True, longshot=True),
            dict(kind="kill", t=2, headshot=True), dict(kind="armor_break", t=2.4),
            dict(kind="squad_wipe", t=2.6), dict(kind="kill", t=5),
        ])

    def test_legend_alias(self):
        self.assertEqual(_legend("character_overdrive_NAME"), "Axle")
        self.assertEqual(_legend("Overdrive"), "Overdrive")

    def test_queue_evidence_requires_an_explicit_game_mode_or_flag(self):
        rows = [
            (dict(gameMode="Ranked"), "ranked"),
            (dict(gameMode="Trio"), "unranked"),
            (dict(gameMode="Wildcard"), "unranked"),
            (dict(gameMode="Team Deathmatch"), "unranked"),
            (dict(gameMode="Control"), "unranked"),
            (dict(gameMode="Gun Run"), "unranked"),
            (dict(isRanked=False), "unranked"),
            (dict(isRanked="false"), None),
            (dict(gameMode="unknown"), None),
            (dict(captureMode="highlights"), None),
        ]
        clips = [str(self.outplayed / "Apex Legends" / f"Clip-{i}.mp4") for i in range(len(rows))]
        self.backup("library-test", [dict(info=info, medias=[dict(path=path, name="Replay")])
                                    for (info, _), path in zip(rows, clips)])
        loaded = load_metadata([self.outplayed])
        self.assertEqual([loaded[p.casefold()].get("matchType") for p in clips], [m for _, m in rows])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.outplayed = self.root / "Outplayed"
        self.clips = self.root / "Medal" / "Clips"
        self.clips.mkdir(parents=True)

    def backup(self, name, matches):
        path = self.outplayed / "outplayed-backup" / name
        path.mkdir(parents=True)
        (path / "matches_0.json").write_text(json.dumps(matches), encoding="utf-8-sig")
        return path

    def medal_db(self, rows):
        folder = self.clips.parent / "Databases"
        folder.mkdir()
        path = folder / "medal-test.db"
        db = sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE contents(video_path TEXT, metadata BLOB)")
            db.executemany("INSERT INTO contents VALUES(?,?)", rows)
        db.close()
        return path

    def test_outplayed_counts_events_per_clip(self):
        first = str(self.outplayed / "Apex Legends" / "First.mp4")
        second = str(self.outplayed / "Apex Legends" / "Second.mp4")
        outside = str(self.root / "Elsewhere.mp4")
        self.backup("library-2023", [{
            "info": {"map": "Storm Point", "legendKey": "character_loba_NAME", "killCount": 9},
            "medias": [
                {"path": first, "events": [{"type": "kill"}, {"type": "knockdown"}, {"type": "kill"}]},
                {"path": second, "isFavorite": True, "events": [{"type": "assist"}]},
                {"path": outside, "events": [{"type": "kill"}]},
                {"path": first + ".expired", "markedForDeletionAt": 1},
            ],
        }])
        self.assertEqual(load_metadata([self.outplayed]), {
            first.casefold(): {"character": "Loba", "map": "Storm Point", "kills": 2},
            second.casefold(): {"character": "Loba", "map": "Storm Point", "kills": 0, "favorite": True},
        })

    def test_replay_time_is_relative_milliseconds(self):
        path = str(self.outplayed / "Apex Legends" / "Replay.mp4")
        replay = {
            "path": path, "startTime": 447.25, "endTime": 455.25, "type": "replay",
            "events": [
                {"type": "kill", "time": 5100, "data": "7"},
                {"type": "knockdown", "time": 1250.5},
                {"type": "assist", "time": 0},
                {"type": "victory", "time": 8000},
                {"type": "death", "time": -20},
                {"type": "damage", "time": float("nan")},
                {"type": "damage", "time": True},
                {"type": "damage", "time": 10 ** 400},
                {"type": "manualVideo", "time": 1500},
            ],
        }
        another = dict(replay, path=path + ".other", type="unknown")
        self.backup("library-2023", [{"medias": [replay, another]}])
        imported = load_metadata([self.outplayed])
        self.assertEqual(imported[path.casefold()]["events"], [
            {"kind": "assist", "t": 0.0}, {"kind": "knockdown", "t": 1.2505},
            {"kind": "kill", "t": 5.1},
        ])
        self.assertNotIn("events", imported[another["path"].casefold()])

    def test_bad_backups_and_placeholder_data(self):
        path = str(self.outplayed / "Rainbow 6 Siege" / "Clip.mp4")
        self.backup("library-2022", [{"info": {"map": "OLD"}, "medias": [{"path": path}]}])
        self.backup("library-2023", [
            None, {}, {"medias": 1},
            {"info": {"map": "COASTLINE", "legendKey": "UNKNOWN", "killCount": 5},
             "medias": [{"path": path, "events": [{"type": "manualVideo"}]}, False]},
        ])
        bad = self.backup("library-2024", [])
        (bad / "matches_0.json").write_text("[{", encoding="utf-8")
        self.assertEqual(load_metadata([self.outplayed]), {path.casefold(): {"map": "Coastline"}})

    def test_read_only_medal_tags(self):
        path = str(self.clips / "Rainbow Six Siege" / "clip.mp4")
        title = "3K - Nøkk - Club House"
        payload = (medal_string("title") + medal_string(title)
                   + medal_string("Operator") + medal_string("Nøkk")
                   + medal_string("mapName") + medal_string("Club House")
                   + medal_string("isFavorited") + b"\x01")
        db = self.medal_db([(path, record(payload)), (path + ".bad", record(payload)[:-1])])
        before = db.stat().st_mtime_ns
        self.assertEqual(load_metadata([self.clips]), {
            path.casefold(): {"title": title, "character": "Nøkk", "map": "Club House",
                              "kills": 3, "favorite": True}
        })
        self.assertEqual(before, db.stat().st_mtime_ns)
        self.assertEqual(list(db.parent.iterdir()), [db])

    def test_medal_seconds_and_single_kill_per_streak_bookmark(self):
        path = str(self.clips / "Rainbow Six Siege" / "timing.mp4")

        def bookmark(name, seconds):
            value = str(seconds).encode("ascii")
            return record(medal_string("time") + bytes([len(value) * 16 + 5]) + value
                          + medal_string("name") + medal_string(name))

        marks = (bookmark("Death", 16.0) + bookmark("Kill", 3.75) + bookmark("2K", 9.0)
                 + bookmark("3K", 12.0) + bookmark("Downed", 10.0) + bookmark("Kill", 20.0)
                 + bookmark("Kill", -0.2) + record(medal_string("time") + b"\x13" + b"1"))
        payload = (medal_string("clipDuration") + b"\x23" + b"20" + medal_string("bookmarks")
                   + b"\xdb" + len(marks).to_bytes(2, "big") + marks)
        other = medal_string("unrelated") + record(payload)
        self.medal_db([(path, record(payload)), (path + ".nested", record(other))])
        self.assertEqual(load_metadata([self.clips]), {path.casefold(): {"events": [
            {"kind": "kill", "t": 3.75}, {"kind": "kill", "t": 9.0},
            {"kind": "kill", "t": 12.0}, {"kind": "death", "t": 16.0},
        ]}})

    def test_skip_conflicting_labels_and_nested_window_titles(self):
        path = str(self.clips / "Apex Legends" / "clip.mp4")
        unrelated = (medal_string("window") + medal_string("title") + medal_string("Other app")
                     + medal_string("contentTitle") + medal_string("Untitled")
                     + medal_string("Map") + medal_string("Map A")
                     + medal_string("Map") + medal_string("Map B"))
        self.medal_db([(path, record(unrelated)), (path + ".bad", b"bad data")])
        self.assertEqual(load_metadata([self.clips]), {})

    def test_filename_labels(self):
        self.assertEqual(parse_filename("Apex_3 kills [map=Storm Point] [legend=Wraith]"), {
            "map": "Storm Point", "character": "Wraith", "kills": 3
        })
        self.assertEqual(parse_filename("✌️2K - Ash - Kanal"), {"kills": 2})
        self.assertEqual(parse_filename("4K 60fps"), {})
        self.assertEqual(parse_filename("Apex Legends_04-23-2025_8-09-22-2"), {})
        self.assertEqual(parse_filename("精彩时刻 5杀"), {"kills": 5})


if __name__ == "__main__":
    unittest.main()
