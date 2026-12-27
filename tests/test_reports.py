"""Synthetic annual reports. No real images or recording data are required."""

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from reports import save_report


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data))


def payload(image):
    return {"year": 2026, "png": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pixels = np.full((1440, 1080, 3), 28, np.uint8)
        cls.pixels[100:230, 20:420] = [56, 220, 78]
        cls.png = cv2.imencode(".png", cls.pixels)[1].tobytes()

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.exports = Path(directory.name) / "exports"

    def test_local_file_is_rgb_and_has_no_incoming_metadata(self):
        metadata = chunk(b"tEXt", b"Title\x00Private fixture")
        result = save_report(self.exports, payload(self.png[:33] + metadata + self.png[33:]))
        self.assertEqual(result, {"name": "Clip Archive-2026.png"})
        data = (self.exports / result["name"]).read_bytes()
        self.assertNotIn(b"Private fixture", data)
        actual = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        np.testing.assert_array_equal(actual, self.pixels)

    def test_opaque_rgba_and_transparent_pixels(self):
        rgba = cv2.cvtColor(self.pixels, cv2.COLOR_BGR2BGRA)
        body = payload(cv2.imencode(".png", rgba)[1].tobytes())
        self.assertTrue((self.exports / save_report(self.exports, body)["name"]).is_file())
        rgba[0, 0, 3] = 0
        with self.assertRaises(ValueError):
            save_report(self.exports, payload(cv2.imencode(".png", rgba)[1].tobytes()))
        self.assertEqual(len(list(self.exports.iterdir())), 1)

    def test_no_overwrites_even_with_concurrent_saves(self):
        self.exports.mkdir()
        first = self.exports / "Clip Archive-2026.png"
        first.write_bytes(b"existing")
        with ThreadPoolExecutor(max_workers=2) as pool:
            names = {item["name"] for item in pool.map(
                lambda _: save_report(self.exports, payload(self.png)), range(2))}
        self.assertEqual(names, {"Clip Archive-2026 (2).png", "Clip Archive-2026 (3).png"})
        self.assertEqual(first.read_bytes(), b"existing")
        self.assertEqual(len(list(self.exports.iterdir())), 3)

    def test_reject_untrusted_names_years_and_non_png_data(self):
        body = payload(self.png)
        for bad in [None, [], {}, dict(body, path="custom.png"), dict(body, name="../other.png")]:
            with self.assertRaises(ValueError):
                save_report(self.exports, bad)
        for year in [None, True, -1, 999, 10000, "2026", 2026.0, "../2026"]:
            with self.assertRaises(ValueError):
                save_report(self.exports, dict(body, year=year))
        for image in [None, [], "data:image/jpeg;base64," + body["png"].split(",")[1],
                      "data:image/png;base64,!!!!!", "data:image/png;base64,坏", body["png"] + "A" * (4 << 20)]:
            with self.assertRaises(ValueError):
                save_report(self.exports, dict(body, png=image))
        self.assertFalse(self.exports.exists())

    def test_invalid_streams_rejected_before_decode(self):
        signature, rest = self.png[:8], self.png[33:]
        wrong = chunk(b"IHDR", struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0))
        for image in [b"", b"invalid", signature + wrong + rest, self.png[:33] + self.png[8:],
                      self.png[:-1], self.png[:-12], self.png + b"extra",
                      self.png[:33] + chunk(b"acTL", b"") + rest,
                      self.png[:33] + chunk(b"IEND", b""), self.png[:30] + b"bad" + rest]:
            with patch("reports.cv2.imdecode") as decode, self.assertRaises(ValueError):
                save_report(self.exports, payload(image))
            decode.assert_not_called()
        self.assertFalse(self.exports.exists())

    def test_decode_or_write_failure_never_leaves_partial_file(self):
        with patch("reports.cv2.imdecode", return_value=None), self.assertRaises(ValueError):
            save_report(self.exports, payload(self.png))
        self.assertFalse(self.exports.exists())
        with patch("reports.os.link", side_effect=OSError), patch.object(Path, "rename", side_effect=OSError):
            with self.assertRaises(ValueError):
                save_report(self.exports, payload(self.png))
        self.assertEqual(list(self.exports.iterdir()), [])
