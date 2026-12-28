"""Final-timeline editing checks. All media is synthetic and disposable."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import av
import imageio_ffmpeg
import numpy as np

from montage import plan_montage
from montage_render import _prepare_text, render_montage
from music import Soundtracks
import studio


class EditTests(unittest.TestCase):
    def test_windows_latin_fallback_does_not_hide_missing_cjk_fonts(self):
        with TemporaryDirectory() as tmp, patch("montage_render.os") as system:
            system.name = "nt"
            system.environ = {"WINDIR": tmp}
            work = Path(tmp)
            fonts = work / "Fonts"
            fonts.mkdir()
            (fonts / "segoeuib.ttf").write_bytes(b"latin")
            settings = dict(intro="Round 2", watermark="Archive", captions=[dict(text="Clutch — déjà vu")])
            _prepare_text(work, settings, (480, 360))
            self.assertEqual((work / "font.ttc").read_bytes(), b"latin")
            settings["captions"][0]["text"] = "回合"
            with self.assertRaisesRegex(ValueError, "微软雅黑"):
                _prepare_text(work, settings, (480, 360))
            (fonts / "msyh.ttc").write_bytes(b"cjk")
            _prepare_text(work, settings, (480, 360))
            self.assertEqual((work / "font.ttc").read_bytes(), b"cjk")

    def test_edited_clock_roundtrip_and_legacy_drafts(self):
        archive = Mock()
        clip = dict(id="c" * 24, duration=3, game="r6", recordedAt=1700000000,
                    path="private.mp4", title="test", favorite=False, events=[], kills=0)
        archive.clips.return_value = [clip]
        archive.analysis.return_value = None
        part = dict(id=clip["id"], start=1, end=2)
        body = dict(parts=[dict(part, speed=.5), part], transition="crossfade",
                    transitionMs=500, intro="title")
        track = Soundtracks()
        for game in ("r6", "apex"):
            draft = plan_montage(archive, track, dict(body, game=game) if game == "r6" else dict(game=game))
            for name in ("keyframes", "captions", "effects"):
                self.assertEqual(draft[name], [])
        body.update(keyframes=[dict(at=4.5, zoom=3, x=0), dict(at=.025, zoom=1)],
                    captions=[dict(start=4.2, end=4.5, text=" 开始\r\nGo! ")],
                    effects=[dict(at=4.49, sound="hit"), dict(at=.1, sound="whoosh", volume=0)])
        draft = plan_montage(archive, track, body)
        self.assertEqual(draft["duration"], 4.5)
        self.assertEqual(draft["keyframes"][0], dict(at=2/60, zoom=1, x=50, y=50))
        self.assertEqual(draft["captions"][0], dict(start=4.2, end=4.5, text="开始\nGo!",
                                                   position="bottom", style="classic"))
        self.assertEqual(draft["effects"][1], dict(at=4.49, sound="hit", volume=100))
        self.assertNotIn(clip["path"], str(draft))
        _, opts = plan_montage(archive, track, body, export=True)
        for name in ("keyframes", "captions", "effects"):
            self.assertEqual(draft[name], opts[name])
        with self.assertRaises(ValueError):
            plan_montage(archive, track, dict(body, intro=""), export=True)

    def test_untrusted_rows_limits_and_nonfinite_values(self):
        k = dict(at=0, zoom=2)
        c = dict(start=.1, end=.3, text="A")
        e = dict(at=.5, sound="click")
        cases = {
            "keyframes": [[k, dict(k, at=.001)], [dict(k, at=2)], [dict(k, at=-.01)],
                          [dict(k, x=101)], [dict(k, y=-1)], [dict(k, path="private")],
                          [dict(k, at=i/60) for i in range(33)]],
            "captions": [[c, dict(c, start=.15)], [dict(c, start=.21)], [dict(c, end=1.01)],
                         [dict(c, position="right")], [dict(c, style=[])], [dict(c, file="../")]],
            "effects": [[dict(e, at=1)], [dict(e, sound="file://test")],
                        [dict(e, at=float("inf"))], [dict(e, path="foo")], [e]*49],
        }
        cases["keyframes"] += [[dict(k, zoom=v)] for v in (True, float("nan"), .99, 3.1, "1")]
        cases["captions"] += [[dict(c, text=v)] for v in
                              (None, "", " \n  ", "x\nx\nx\nx", "a" * 121, "\0", "\udfff")]
        cases["captions"].append([dict(c, start=i/10, end=(i+1)/10) for i in range(49)])
        cases["effects"] += [[dict(e, volume=v)] for v in (True, .15, -1, 151)]
        for key, inputs in cases.items():
            for rows in [None, {}, [None], [{}], *inputs]:
                with self.subTest(track=key, rows=rows), self.assertRaises(ValueError):
                    studio.validate({key: rows}, 60)

    def test_caption_ranges_are_half_open_and_independent_by_position(self):
        caption = dict(start=0, end=.1, text="abc")
        rows = [caption, dict(caption, position="middle"), dict(caption, start=.1, end=.2)]
        edits = studio.validate(dict(captions=rows), 12)
        self.assertEqual(len(edits["captions"]), 3)
        self.assertEqual(studio.validate(edits, 12), edits)


def _ff(*args):
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", *map(str, args)],
        check=True, timeout=30, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def _frame(path, at):
    with av.open(str(path)) as reader:
        reader.seek(round(at * av.time_base))
        return next(f for f in reader.decode(video=0) if f.time >= at-.001).to_ndarray(format="rgb24")


def _audio(path):
    return np.frombuffer(_ff("-i", path, "-vn", "-ac", 1, "-ar", 48000, "-f", "f32le", "-"),
                         dtype="<f4")


class StudioRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.ramp, cls.blue, cls.bed = (cls.root / f for f in ("ramp.mp4", "blue.mp4", "tone.wav"))
        _ff("-f", "lavfi", "-i", "nullsrc=s=480x360:r=60:d=2,geq=lum='16+219*X/W':cb=128:cr=128",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "9", cls.ramp)
        _ff("-f", "lavfi", "-i", "color=blue:s=320x240:r=30:d=2", "-c:v", "libx264", cls.blue)
        _ff("-f", "lavfi", "-i", "sine=frequency=340:duration=0.23", cls.bed)

    def render(self, source=None, parts=None, **options):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        destination = Path(folder.name)
        settings = dict(aspect="4:3", fit="cover", quality="720", encoder="cpu", preview=True)
        settings.update(options)
        if parts is None:
            parts = [dict(path=source or self.ramp, start=0, end=2)]
        output = render_montage(destination, parts, settings, lambda _: None)
        self.assertEqual(list(destination.iterdir()), [output])
        return output

    def test_camera_holds_edges_and_interpolates_at_frame_time(self):
        output = self.render(keyframes=[dict(at=.25, zoom=2, x=0), dict(at=1.25, zoom=2, x=100)])
        for at, level in [(0, 64), (.25, 64), (.5, 64), (40/60, 106), (.75, 127),
                          (50/60, 149), (1, 191), (1.25, 191), (1.8, 191)]:
            with self.subTest(at=at):
                self.assertAlmostEqual(int(_frame(output, at)[180, 240, 0]), level, delta=5)

    def test_title_zooms_but_overlay_and_watermark_stay_fixed(self):
        output = self.render(intro="I", watermark="Test", keyframes=[
            dict(at=0, zoom=1, x=0), dict(at=2, zoom=2, x=0)],
            overlays=[dict(path=self.blue, start=0, end=1, at=2.25, width=30, corner="br")])
        title = _frame(output, 1)
        self.assertGreater(title[143:217, 335:385].min(axis=2).max(), 165)
        self.assertLess(title[315:, 380:].max(), 100)
        main = _frame(output, 2.5)
        self.assertAlmostEqual(int(main[180, 240, 0]), 64, delta=5)
        self.assertGreater(main[290, 360, 2], 210)
        self.assertLess(main[290, 310, 2], 130)
        self.assertGreater(main[315:, 380:].min(axis=2).max(), 160)

    def test_literal_multiline_caption_positions_styles_and_frame_boundaries(self):
        captions = [dict(start=.25, end=.75, position="top", text="A\n中英 Test %{n}';[out]"),
                    dict(start=.25, end=.75, position="middle", style="accent", text="Mid"),
                    dict(start=.25, end=.75, position="bottom", style="boxed", text="OK")]
        output = self.render(source=self.blue, captions=captions, preview=False)
        for t in (14/60, .75):
            self.assertLess(_frame(output, t)[:, :, 1].max(), 50)
        for t in (.25, 44/60):
            pic = _frame(output, t)
            self.assertEqual(pic.shape, (720, 960, 3))
            upper = pic[40:105, :, 1]
            cols = np.where(upper > 190)[1]
            self.assertTrue(len(cols))
            self.assertAlmostEqual((cols.min()+cols.max())/2, 480, delta=12)
            self.assertGreater(np.count_nonzero(pic[115:180, :, 1] > 195), 500)
            accent = pic[300:420]
            self.assertGreater(np.count_nonzero((accent[:, :, 1] > 200) & (accent[:, :, 0] < 160)), 100)
            self.assertGreater(pic[540:, :, 1].max(), 200)
            self.assertGreater(np.count_nonzero(pic[540:, :, 2] < 110), 500)

    def test_sound_stem_sample_timing_gain_and_trimming_on_muted_game(self):
        output = self.render(gameVolume=0, effects=[
            dict(at=0, sound="whoosh", volume=0), dict(at=.25, sound="click"),
            dict(at=.9, sound="click", volume=50), dict(at=1.95, sound="chime", volume=150)])
        data = _audio(output)
        self.assertLess(data[:11500].std(), .001)
        first, second = data[12000:14000], data[43200:45200]
        self.assertGreater(first.std(), .02)
        self.assertAlmostEqual(second.std()/first.std(), .5, delta=.06)
        self.assertLess(data[50000:92000].std(), .001)
        self.assertGreater(data[94000:95900].std(), .04)
        self.assertLess(abs(len(data)-96000), 1025)

    def test_music_and_effects_keep_separate_input_indexes_across_batches(self):
        parts = [dict(path=self.blue, start=0, end=.4) for _ in range(6)]
        output = self.render(parts=parts, transition="crossfade", transitionMs=150,
                             overlays=[dict(path=self.ramp, start=0, end=.6, at=0, width=25, corner="tl")],
                             music=str(self.bed), musicStart=.03, musicAt=.55, musicVolume=50,
                             effects=[dict(at=.25, sound="hit")], captions=[
                                 dict(start=1.45, end=1.65, position="top", text="Tail")])
        data = _audio(output)
        self.assertLess(data[:9900].std(), .001)
        self.assertGreater(data[12000:14000].std(), .03)
        self.assertLess(data[24400:25500].std(), .003)
        self.assertAlmostEqual(abs(np.fft.rfft(data[28800:48000])).argmax()/.4, 340, delta=4)
        self.assertGreater(_frame(output, 1.5)[:100, :, 1].max(), 170)

    def test_maximum_tracks_fit_windows_process_limits(self):
        keys = [dict(at=i/20, zoom=1+i/18, x=5+3*i, y=99-2*i) for i in range(32)]
        captions = [dict(start=i/10, end=(i+1)/10, text=f"Text {i}", position=pos)
                    for pos in ("top", "middle", "bottom") for i in range(16)]
        effects = [dict(at=i/30, sound="whoosh", volume=150) for i in range(48)]
        output = self.render(keyframes=keys, captions=captions, effects=effects)
        self.assertGreater(_audio(output).std(), .03)
        self.assertGreater(_frame(output, .25)[145:210, :, 1].max(), 170)
