"""Small CPU-only checks for scoped planning and delivery-quality block joins."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import av
import imageio_ffmpeg
import numpy as np

import acceleration
from media import Media
from montage import plan_montage, produce
from montage_render import render_montage
from music import Soundtracks


class SelectedTimeline(unittest.TestCase):
    def test_fixed_track_preferences_and_single_track_auto_skip_pcm_sampling(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        media = Media(Path(tmp.name))
        self.addCleanup(media.close)
        path = Path(tmp.name) / "source.mp4"
        path.write_bytes(b"sample")
        clip = dict(path=str(path), source="Medal", size=6, mtime=path.stat().st_mtime_ns / 1e9)

        def choose(mode):
            profile = dict(mode=mode, levels=[0, 80])
            media.audio_profiles.configure(dict(profiles={"Medal": profile}))
            result = media.audio_profiles.for_export(media, clip)
            return result["audio"], result["mix"]

        with patch("media._audio_tracks", return_value=("A", "B")) as tracks, \
                patch("media._audio_hints") as hints:
            self.assertEqual(choose("mute"), (-1, None))
            tracks.assert_not_called()
            self.assertEqual(choose("first"), (0, None))
            self.assertEqual(choose("custom"), (1, [0, 80]))
            tracks.return_value = ("A",)
            self.assertEqual(choose("auto"), (0, None))
            hints.assert_not_called()
            hints.return_value = [("未识别", "", False)]
            self.assertEqual(choose("game"), (-1, None))
            tracks.return_value = ("A", "B")
            hints.return_value = [("未识别", "", False), ("游戏", "", True)]
            self.assertEqual(choose("auto"), (1, None))
            self.assertEqual(choose("game"), (1, None))
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "录像已更改"):
                choose("first")

    def test_one_snapshot_includes_off_list_overlay_and_repeated_source(self):
        main, pip = "a"*24, "b"*24
        rows = {key: dict(id=key, title=key, game="r6", source="Medal", path=key + ".mp4",
                          duration=3, recordedAt=1, events=[]) for key in (main, pip)}

        class Archive:
            def selection(self, keys):
                self.keys = keys
                for key in reversed(sorted(keys)):
                    yield rows[key], None

            def media_sources(self, keys):
                return {key: rows[key] for key in keys}

        archive = Archive()
        body = dict(preset="selection", ids=[main], parts=[
            dict(id=main, start=0, end=1, volume=v) for v in (0, 50, 80)],
            overlays=[dict(id=pip, start=0, end=1, at=1, width=32, corner="br")])
        plan = plan_montage(archive, Soundtracks(), body)
        self.assertEqual(archive.keys, {main, pip})
        self.assertEqual((plan["duration"], plan["matched"]), (3, 1))
        parts, settings = plan_montage(archive, Soundtracks(), body, export=True)
        media = Mock()
        media.audio_profiles.for_export.return_value = dict(audio=1, mix=[0, 100])
        with patch("montage.render_montage") as render:
            produce(media, archive, parts, settings, None)
            render.assert_called_once()
            self.assertEqual([p["audio"] for p in parts], [-1, 1, 1])
            media.audio_profiles.for_export.assert_called_once_with(media, rows[main])
            rows[main]["path"] = "replaced.mp4"
            with self.assertRaisesRegex(ValueError, "来源已变化"):
                produce(media, archive, parts, settings, None)
            render.assert_called_once()


class BlockDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.source = root / "clip.mp4"
        subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error",
            "-f", "lavfi", "-i", "color=red:s=96x54:r=60:d=1,drawbox=c=blue:t=fill:enable='gte(t,0.5)'",
            "-f", "lavfi", "-i", "sine=frequency=400:d=1",
            "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(cls.source),
        ], check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def render(self, *, fail_copy=False, fallback=False, **options):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        steps, devices, codecs = [], [], []
        parts = [dict(path=str(self.source), start=i%2*.5, end=i%2*.5+(i+9)/60) for i in range(7)]
        original = acceleration.encode

        def encode(command, seconds, progress, **kwargs):
            codec = command[command.index("-c:v") + 1]
            codecs.append(codec)
            if fail_copy and codec == "copy":
                progress(.9)
                raise acceleration.EncodingError("test mux failure")
            if codec == "h264_nvenc":
                raise acceleration.EncodingError("test encoder failure")
            return original(command, seconds, progress, **kwargs)

        settings = dict(preview=True, encoder="cpu", _onEncoder=devices.append, **options)
        with patch("acceleration.resolve", return_value="nvenc" if fallback else "cpu"), \
                patch("acceleration.encode", side_effect=encode):
            output = render_montage(folder, parts, settings, steps.append)
        self.assertEqual(devices, ["nvenc", "cpu"] if fallback else ["cpu"])
        self.assertEqual(steps, sorted(steps))
        self.assertEqual((steps[0], steps[-1]), (0., 1.))
        self.assertEqual(list(folder.iterdir()), [output])
        with av.open(str(output)) as movie:
            v, a = movie.streams.video[0], movie.streams.audio[0]
            self.assertEqual((v.frames, v.average_rate), (84, 60))
            self.assertAlmostEqual(float(a.duration*a.time_base), 1.4, delta=.002)
            for i, frame in enumerate(movie.decode(video=0)):
                self.assertAlmostEqual(frame.time, i/60, places=5)
                # The fifth-to-sixth join at frame 55 spans an encoder boundary.
                if i in (54, 55):
                    rgb = frame.to_ndarray(format="rgb24")
                    self.assertGreater(rgb[180, 320, 0 if i == 54 else 2], 220)
        return codecs, output

    def test_block_copy_retains_audio_layers_and_precise_join(self):
        codecs, output = self.render(gameVolume=0, effects=[dict(at=.15, sound="click")],
                                     music=str(self.source), musicAt=.75, musicStart=.1)
        self.assertEqual(codecs, ["libx264", "libx264", "copy"])
        with av.open(str(output)) as movie:
            sound = np.concatenate([frame.to_ndarray()[0] for frame in movie.decode(audio=0)])
        self.assertGreater(np.std(sound[7200:13000]), .001)
        self.assertLess(np.std(sound[28000:33000]), .001)
        self.assertGreater(np.std(sound[41000:51000]), .001)

    def test_encoder_and_mux_retry_are_independent(self):
        codecs, _ = self.render(fail_copy=True, fallback=True)
        self.assertEqual(codecs, ["h264_nvenc", "libx264", "libx264", "copy", "libx264"])

    def test_visual_layers_and_mismatched_headers_force_full_render(self):
        codecs, _ = self.render(keyframes=[dict(at=0, zoom=1.1)])
        self.assertEqual(codecs, ["libx264"] * 3)
        with patch("montage_render._block_signature", side_effect=["one", "two"]):
            codecs, _ = self.render()
        self.assertEqual(codecs, ["libx264"] * 3)
