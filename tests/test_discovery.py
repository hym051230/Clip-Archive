"""All drives, registry hints, JSON and media below are disposable fixtures."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from discovery import Discovery, _shadowplay, config_roots


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.drive = self.base / "disk"
        self.videos = self.drive / "redirected"
        self.videos.mkdir(parents=True)
        self.data = self.drive / "private"
        self.data.mkdir()
        self.env = {"APPDATA": str(self.base / "roaming"), "LOCALAPPDATA": str(self.base / "local")}
        self._patch(patch.dict(os.environ, self.env))
        self._patch(patch("archive._fixed_drives", return_value=[self.drive]))
        self._patch(patch("archive._video_dirs", return_value=[self.videos]))
        self._patch(patch("pathlib.Path.home", return_value=self.base))
        self.registry = self._patch(patch("discovery._shadowplay", return_value=[]))
        self.job = Discovery(self.data)
        self.addCleanup(self.job.close)

    def _patch(self, ctx):
        value = ctx.start()
        self.addCleanup(ctx.stop)
        return value

    def write(self, path, payload=b"clip"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        return path

    def finish(self, state="done"):
        self.job.worker.join(5)
        info = self.job.status()
        self.assertEqual(info["state"], state)
        self.assertEqual(info["current"], "")
        return info

    def test_config_reads_only_known_paths_and_finds_custom_libraries(self):
        medal = self.drive / "external" / "Clips"
        owl = self.drive / "custom" / "Outplayed"
        nvidia = self.drive / "instant"
        for folder in (medal, owl, nvidia):
            self.write(folder / "R6" / "match.mp4")
        other = self.drive / "other"
        other.mkdir()
        self.write(self.base / "roaming/Medal/store/settings.json", {
            "settings": {"captureFolder": str(medal.parent), "recent": str(other)},
            "unrelated": {"captureFolder": str(other)}, "path": str(other)})
        self.write(self.base / "local/Overwolf/Outplayed/settings.json",
                   {"media": {"folder": "%USERPROFILE%/disk/custom"}})
        self.registry.return_value = [str(nvidia), str(nvidia)]
        with patch("os.scandir", side_effect=AssertionError("recursive probe")):
            self.assertCountEqual(config_roots(), [str(medal), str(owl), str(nvidia)])
        self.job.start()
        result = self.finish()
        self.assertEqual(result["found"], 3)
        self.assertEqual({item["source"] for item in result["results"]}, {"Medal", "Outplayed", "NVIDIA"})
        self.assertTrue(all(r["reason"] == "config" for r in result["results"]))

    def test_bad_settings_and_unsafe_paths_are_ignored(self):
        self.write(self.base / "roaming/Medal/store/settings.json", b"{")
        self.write(self.base / "local/Overwolf/Outplayed/settings.json", b" " * 1048577)
        self.registry.return_value = [str(self.base), str(self.drive / "missing"), r"\\remote\clips",
                                      "../relative", "bad\0path", str(self.drive.anchor), str(self.drive / "../disk")]
        self.assertEqual(config_roots(), [])
        self.assertEqual(self.job.status()["state"], "idle")

    @unittest.skipUnless(os.name == "nt", "Windows registry format")
    def test_shadowplay_reads_video_locations_not_temporary_storage(self):
        locations = {"VideoPath": (str(self.drive), 1),
                     "DefaultPathW": ((str(self.videos) + "\0").encode("utf-16-le"), 3)}
        registry = SimpleNamespace(HKEY_CURRENT_USER=1, REG_SZ=1, REG_EXPAND_SZ=2, REG_BINARY=3,
                                   OpenKey=lambda root, key: nullcontext(key),
                                   QueryValueEx=lambda handle, field: locations[field])
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertEqual(list(_shadowplay()), [str(self.drive), str(self.videos)])
            locations["DefaultPathW"] = (b"\xff", 3)
            self.assertEqual(list(_shadowplay()), [str(self.drive)])

    def test_quick_checks_redirected_and_standard_roots_without_walking_the_drive(self):
        self.write(self.videos / "NVIDIA/R6/one.MOV")
        self.write(self.videos / "Overwolf/Outplayed/Apex Legends/one.mp4")
        self.write(self.drive / "Medal/Clips/R6/two.m4v")
        self.write(self.drive / "elsewhere/Medal/Clips/R6/three.mp4")
        self.write(self.drive / "Outplayed/Valorant/random.mp4")
        self.write(self.drive / "Medal/Clips/R6/empty.mp4", b"")
        self.write(self.drive / "Medal/Clips/R6/image.png")
        self.job.start()
        result = self.finish()
        self.assertEqual(result["found"], 3)
        self.assertFalse(result["truncated"])
        self.assertEqual({r["source"] for r in result["results"]}, {"Medal", "Outplayed", "NVIDIA"})
        self.assertTrue(all(r["reason"] == "standard" for r in result["results"]))
        self.assertFalse(list(self.data.iterdir()))

    def test_default_deep_search_skips_cache_exports_holding_and_already_scanned_roots(self):
        for name in ("exports", "AppData", "Windows", ".clip-archive-hold", "cache", "backups",
                     "trash", "thumbnails", "Recently Deleted", "private", "my custom renders"):
            self.write(self.drive / name / "Medal/R6/skip.mp4")
        self.write(self.data / "recorder-options.json",
                   {"Medal": {"destination": str(self.drive / "my custom renders")}})
        self.write(self.videos / "NVIDIA/R6/one.MOV")
        self.write(self.drive / "games/party/Medal/Apex/one.mp4")
        self.write(self.drive / "custom/Outplayed/R6/one.mp4")
        self.job.start(deep=True)
        result = self.finish()
        self.assertEqual(result["found"], 3)
        self.assertEqual(sum(row["count"] for row in result["results"]), 3)
        self.assertEqual({r["reason"] for r in result["results"]}, {"standard", "deep"})

    def test_selected_roots_are_scoped_deduplicated_and_mixed(self):
        folder = self.drive / "allowed"
        self.write(self.drive / "Outplayed/R6/not selected.mp4")
        self.write(folder / "MedalTVApexLegends20200101090000000.mp4", b"aaa")
        self.write(folder / "nested/R6_01-02-2020_09-00-3-0.mp4", b"bb")
        self.write(folder / "nested/R6 2020.01.02 - 09.01.02.03.DVR.mp4", b"c")
        self.job.start(deep=True, roots=[str(folder / "nested"), str(folder), str(folder)])
        result = self.finish()
        self.assertEqual(result["found"], 3)
        self.assertEqual(result["results"], [dict(path=str(folder), count=3, size=6, source="",
                                                   sources=["Medal", "Outplayed", "NVIDIA"],
                                                   games=["apex", "r6"], reason="deep")])

    def test_invalid_roots_no_network_io_or_reparse_traversal(self):
        with patch("discovery._exclusions", return_value=set()), \
             patch("pathlib.Path.lstat", side_effect=AssertionError("network access")):
            for raw in (r"\\server\share", "//remote/share", r"\\?\C:\secret", "relative", ""):
                with self.assertRaises(ValueError):
                    self.job.start(deep=True, roots=[raw])
        fake = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch("pathlib.Path.lstat", return_value=fake):
            with self.assertRaises(ValueError):
                self.job.start(deep=True, roots=[str(self.drive)])
        for roots in ([], [None], "disk", [str(self.data)], [str(self.drive / ".clip-archive-hold")]):
            with self.assertRaises(ValueError):
                self.job.start(deep=True, roots=roots)
        with self.assertRaises(ValueError):
            self.job.start(roots=[str(self.drive)])
        with self.assertRaises(ValueError):
            self.job.start(deep="yes")

    def test_small_budgets_mark_partial_search(self):
        for i in range(6):
            self.write(self.drive / f"custom/{i}/Medal/R6/one.mp4")
        for limit in ("_MAX_DIRS", "_MAX_ENTRIES", "_MAX_DEPTH", "_MAX_RESULTS"):
            with self.subTest(limit=limit), patch("discovery." + limit, 2):
                self.job.start(deep=True, roots=[str(self.drive)])
                self.assertTrue(self.finish()["truncated"])

    def test_access_denied_and_reparse_points_do_not_abort_siblings(self):
        blocked = self.drive / "denied"
        blocked.mkdir()
        self.write(self.drive / "Medal/Clips/彩虹六号/one.mp4")
        redirected = self.drive / "junctions"
        redirected.mkdir()
        real = os.scandir
        fake = SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT, st_mode=stat.S_IFREG, st_size=7)
        linked = SimpleNamespace(name="R6.mp4", path=str(redirected / "R6.mp4"), is_symlink=lambda: False,
                                 is_dir=lambda **kw: False, stat=lambda **kw: fake)

        def scan(path):
            if path == blocked:
                raise PermissionError
            if path == redirected:
                return nullcontext([linked])
            return real(path)

        with patch("discovery.os.scandir", side_effect=scan):
            self.job.start(deep=True, roots=[str(self.drive)])
            item, = self.finish()["results"]
        self.assertEqual(item["path"], str(self.drive / "Medal/Clips"))
        self.assertEqual((item["games"], item["count"]), (["r6"], 1))

    def test_cancel_interrupts_one_very_large_folder(self):
        stop = []

        def entries():
            for i in range(1000):
                if i == 5:
                    self.job.cancel()
                stop.append(i)
                yield SimpleNamespace(name=".ignored")

        with patch("discovery.os.scandir", return_value=nullcontext(entries())):
            self.job.start(deep=True, roots=[str(self.drive)])
            self.finish("cancelled")
            self.assertLessEqual(len(stop), 64)

    def test_live_progress_stop_and_resume_on_game_exit(self):
        self.write(self.drive / "Medal/R6/one.mp4")
        self.job.pause(True)
        self.assertTrue(self.job.start(deep=True, roots=[str(self.drive)])["paused"])
        self.assertTrue(self.job.start()["deep"])
        self.job.cancel()
        self.finish("cancelled")
        arrived, resume = threading.Event(), threading.Event()
        scan = os.scandir

        def hold(path):
            if path == self.drive / "Medal":
                arrived.set()
                resume.wait(3)
            return scan(path)

        with patch("discovery.os.scandir", side_effect=hold):
            self.job.start(deep=True, roots=[str(self.drive)])
            self.job.pause(False)
            try:
                self.assertTrue(arrived.wait(3))
                self.assertGreater(self.job.status()["visited"], 0)
                self.assertTrue(self.job.status()["current"])
            finally:
                resume.set()
            self.assertEqual(self.finish()["found"], 1)
