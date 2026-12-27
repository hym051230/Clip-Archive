"""Private, synthetic recording libraries only. No GPU or NVIDIA account needed."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg

from archive import Archive, _classify, recording_time
import backup
from calibration import REGIONS
import frames
from media import Media, export_stem, probe_video


class NvidiaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "Videos"
        self.root.mkdir()
        self.archive = Archive(self.base / "db")
        self.archive.set_roots([str(self.root)])

    def write(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(struct.pack(">I4sI4s12xII", 36, b"moov", 28, b"mvhd", 1000, 4000))
        return path

    def test_discover_only_target_folders_and_preserve_saved_selection(self):
        redirected = self.base / "视频"
        expected = [self.root / name for name in (
            "Apex Legends", "Apex Legends (DX12)", "r5apex_dx12", "RainbowSix_DX11",
            "Tom Clancy's Rainbow Six Siege X", "Tom Clancys Rainbow Six Siege Vulkan",
            "NVIDIA App", "NVIDIA Highlights", "GeForce Experience", "ShadowPlay", "即时重放",
        )] + [redirected / "NVIDIA", redirected / "彩虹六号：围攻"]
        for path in expected + [self.root / "Apex unrelated", self.root / "Screenshots" / "NVIDIA",
                                self.root / "ShadowPlay pictures", redirected / "Desktop",
                                self.base / "NVIDIA", self.base / "Apex Legends"]:
            path.mkdir(parents=True)
        with patch("archive._video_dirs", return_value=[self.root, redirected]), \
             patch("archive._fixed_drives", return_value=[self.base]):
            self.assertCountEqual(self.archive.discover(), list(map(str, expected)))
            self.assertCountEqual(Archive(self.base / "new").roots(), list(map(str, expected)))
            self.assertEqual(self.archive.roots(), [str(self.root)])
            self.archive.set_roots([])
            self.assertEqual(self.archive.roots(), [])

    def test_auto_detection_and_dates(self):
        for name, game in (
            ("Apex Legends 2024.02.29 - 01.02.03.04.DVR.mp4", "apex"),
            ("Tom Clancy's Rainbow Six Siege 2024.02.29 - 01.02.03.04.MP4", "r6"),
            ("R6/录像 2024.02.29 - 01.02.03.040.dvr (1).mp4", "r6"),
            ("R5Apex_DX12/2024.02.29 - 01.02.03.04.MOV", "apex"),
        ):
            with self.subTest(name=name):
                path = self.root / name
                self.assertEqual(_classify(path)[:2], (game, "NVIDIA"))
                self.assertEqual(recording_time(path), datetime(2024, 2, 29, 1, 2, 3, 40000))
                self.assertTrue(export_stem(dict(path=str(path), game=game)).endswith("2024-02-29"))
        self.assertIsNone(recording_time("Apex 2025.02.29 - 22.39.02.01.DVR.mp4"))
        self.assertIsNone(_classify(Path("NVIDIA/Valorant/2024.02.29 - 01.02.03.04.DVR.mp4")))
        for folder in ("NVIDIA", "NVIDIA App", "NVIDIA Share", "GeForce Experience",
                       "NVIDIA ShadowPlay", "Instant Replay", "即时重映", "英伟达/即时重放"):
            self.assertEqual(_classify(Path(folder) / "彩六/改名录像.mp4")[:2], ("r6", "NVIDIA"))
        self.assertEqual(_classify(Path("NVIDIA/Apex/MedalTVApex20241224180000000.mp4"))[1], "Medal")
        self.assertEqual(_classify(Path("NVIDIA/R6_01-02-2020_09-00-3-0.mp4"))[1], "Outplayed")
        self.assertEqual(_classify(Path("Apex/2024-10-19 my clip.mp4"))[1], "本地")

    def test_overlapping_sources_are_atomic_and_removable(self):
        self.write("R6/renamed.mp4")
        apex = self.write("Apex/plain.mp4").parent
        outer, inner = str(self.root), str(apex)
        self.archive.set_roots([outer, inner], {outer: "Medal", inner: "NVIDIA"})
        self.assertTrue(self.archive.scan())
        self.assertTrue(self.archive.dedupe())
        self.assertFalse(self.archive.dedupe())
        reopened = Archive(self.base / "db")
        self.assertEqual(reopened.root_sources(), {outer: "Medal", inner: "NVIDIA"})
        reopened.set_roots([inner, outer])
        self.assertFalse(reopened.scan())
        self.assertEqual(list(reopened.iter_clips()), reopened.clips())
        self.assertCountEqual([c["source"] for c in reopened.clips()], ["Medal", "NVIDIA"])
        for bad in ([inner], {inner: "bogus"}, {outer: []}, {str(self.base): "Outplayed"}):
            with self.assertRaises(ValueError):
                reopened.set_roots([outer, inner], bad)
        self.assertEqual(reopened.root_sources(), {outer: "Medal", inner: "NVIDIA"})
        reopened.set_roots([inner, outer], {outer: "Outplayed"})
        self.assertTrue(reopened.scan())
        self.assertCountEqual([c["source"] for c in reopened.clips()], ["Outplayed", "本地"])
        reopened.set_roots([inner])
        self.assertEqual(reopened.root_sources(), {})
        self.assertTrue(reopened.scan())
        reopened.set_roots([inner], {inner: "NVIDIA"})
        reopened.set_roots([inner], {})
        self.assertEqual(reopened.root_sources(), {})
        self.assertFalse(reopened.scan())

    def test_v09_library_reclassified_without_losing_edits_or_rereading_video(self):
        file = self.write("Apex Legends 2024.02.29 - 01.02.03.04.DVR.mp4")
        self.archive.scan()
        clip = self.archive.clips()[0]
        self.archive.update(clip["id"], dict(favorite=True, title="保留我", kills=5))
        self.archive.save_analysis(clip, dict(labels={}, events=[], complete=True))
        with closing(self.archive._connect()) as db, db:
            db.execute("DELETE FROM settings WHERE key='root_sources'")
            db.execute("UPDATE clips SET source='本地', imported=?", (json.dumps({"title": file.stem}),))
        reopened = Archive(self.base / "db")
        self.assertEqual(reopened.root_sources(), {})
        with patch("archive._duration", side_effect=AssertionError("read video")):
            self.assertTrue(reopened.scan())
            self.assertFalse(reopened.scan())
        actual = reopened.get(clip["id"])
        self.assertTrue(actual["favorite"] and actual["analyzed"])
        self.assertEqual((actual["title"], actual["source"], actual["kills"]), ("保留我", "NVIDIA", 5))
        self.assertEqual(actual["recordedAt"], datetime(2024, 2, 29, 1, 2, 3, 40000).timestamp())
        with closing(reopened._connect()) as db:
            title = json.loads(db.execute("SELECT imported FROM clips").fetchone()[0])["title"]
        self.assertEqual(title, "Apex Legends · 02.29 01:02:03")

    def test_nvidia_hud_profiles_are_portable_but_local_paths_are_not(self):
        self.write("NVIDIA/R6/renamed.mp4")
        self.archive.scan()
        key = "b"*16
        self.archive.profiles.data["profiles"][key] = dict(
            game="r6", aspect="4:3", name="R6", boxes={k: [0, 0, 1, 1] for k in REGIONS["r6"]})
        self.archive.profiles.data["defaults"]["r6/NVIDIA/4:3"] = key
        manager = backup.Backups(self.archive, self.base / "db")
        data = backup._unpack((manager.directory / manager.create()["name"]).read_bytes())
        self.assertEqual(data["defaults"], {"r6/NVIDIA/4:3": key})
        self.assertNotIn(self.base.name, str(data))

    def codec_roundtrip(self, codec, options, tagged):
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        encoders = subprocess.check_output([ffmpeg, "-hide_banner", "-encoders"], creationflags=flags)
        if codec.encode() not in encoders:
            self.skipTest(f"{codec} not built into this FFmpeg")
        path = self.root / "RainbowSix_DX11 2026.04.30 - 22.31.40.77.DVR.mp4"
        audio = ["-metadata:s:a:0", "handler_name=Mic (Private)", "-metadata:s:a:1",
                 "handler_name=System"] if tagged else []
        subprocess.run([
            ffmpeg, "-loglevel", "error", "-nostdin",
            "-f", "lavfi", "-i", "testsrc2=s=320x240:r=15:d=1.5",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*330*t)|0.1*sin(2*PI*550*t):d=1.5",
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:a", "aac", *audio,
            "-c:v", codec, "-threads", "1", *options, str(path),
        ], check=True, timeout=30, creationflags=flags)
        self.archive.scan()
        clip = self.archive.clips()[0]
        self.assertEqual((clip["game"], clip["source"]), ("r6", "NVIDIA"))
        self.assertEqual(probe_video(str(path)), (4/3, 2))
        media = Media(self.base / "db")
        with patch("media.subprocess.run", side_effect=AssertionError("extra FFmpeg process")):
            choices = media.audio_options(clip)
        self.assertNotIn("Private", str(choices))
        self.assertEqual([x["index"] for x in choices if x["recommended"]], [1])
        self.assertTrue(media.thumbnail(clip).is_file())
        self.assertGreater(sum(1 for _ in frames.samples(clip, fps=2, background=True)), 0)
        self.assertGreater(sum(1 for _ in frames.keyframes(clip)), 0)
        result = media.export(clip, 0, 1, 10, lambda _: None, audio_stream=1, encoder="cpu")
        self.assertEqual(result.name, "R6-2026-04-30.mp4")
        self.assertEqual(probe_video(str(result)), (4/3, 1))
        with av.open(str(result)) as output:
            self.assertEqual(output.streams.video[0].codec_context.name, "h264")

    def test_4_3_hevc_dual_audio(self):
        self.codec_roundtrip("libx265", ["-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
                                        "-x265-params", "pools=none:log-level=error"], tagged=False)

    def test_4_3_av1_tagged_mic_first(self):
        self.codec_roundtrip("libaom-av1", ["-cpu-used", "8", "-usage", "realtime"], tagged=True)
