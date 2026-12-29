"""4:3 picture layout tests using generated corner markers and no player media."""
import base64
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import av
import cv2
import imageio_ffmpeg
import numpy as np

from montage_render import render_montage
from studio_plus import Backgrounds, _point


class CanvasTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.backgrounds = Backgrounds(self.folder)

    def picture(self):
        a = np.full((90, 160, 3), (0, 255, 255), dtype=np.uint8)
        jpeg = cv2.imencode(".jpg", a)[1].tobytes()
        return self.backgrounds.store(dict(jpeg=base64.b64encode(jpeg).decode()))["key"]

    def test_drafts_never_resolve_file_paths(self):
        for v in ("../x", "", True, "0"*64, "file://localhost"):
            with self.assertRaises(ValueError):
                self.backgrounds.path(v)
        for v in ("", "a", False, "cG5n"):
            with self.assertRaises(ValueError):
                self.backgrounds.store({"jpeg": v})
        self.assertEqual(self.picture(), self.picture())

    def test_tracking_ignores_static_hud_and_global_brightness(self):
        ref = np.zeros((90,160), np.uint8)
        self.assertAlmostEqual(_point(ref, ref + 90), .5)
        hud = ref.copy()
        hud[3:17,120:] = 255
        self.assertAlmostEqual(_point(ref, hud), .5)
        hud[38:51,96:109] = 200
        self.assertLess(.52, _point(ref, hud))
        self.assertLess(_point(ref, hud), .57)

    def test_siege_43_layouts_keep_corners_and_duration(self):
        source = self.folder / "宽高比.mp4"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v","error","-f","lavfi","-i",
            "color=blue:s=320x240:r=30:d=1,drawbox=280:0:40:36:red:t=fill,drawbox=0:204:40:36:lime:t=fill",
            "-c:v","libx264",str(source)], check=True, timeout=15)
        for aspect, fit, w, h in [("9:16","hud",360,640), ("16:9","stretch",640,360),
                                   ("16:9","image",640,360),("source","hud",480,360)]:
            with self.subTest(fit=fit):
                settings = dict(aspect=aspect,fit=fit,preview=True,encoder="cpu",
                                _background=self.backgrounds.path(self.picture()))
                out = render_montage(self.folder, [dict(path=str(source),start=0,end=.75)],
                                     settings, lambda _:None)
                with av.open(str(out)) as video:
                    self.assertEqual(video.streams.video[0].frames, 45)
                    img = next(video.decode(video=0)).to_ndarray(format="rgb24")
                    self.assertEqual(img.shape[:2], (h,w))
                    dx = (w-480)//2 if fit=="image" else 0
                    self.assertGreater(img[9,w-dx-11,0], 180)
                    self.assertGreater(img[h-10,dx+11,1], 180)
                    self.assertGreater(img[h//2,w//2,2], 180)
                    if fit=="image":
                        self.assertTrue((img[h//2,5,:2] > 180).all())
