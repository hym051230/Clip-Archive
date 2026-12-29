"""Deterministic encoder selection tests, including machines without a GPU."""

import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import acceleration


class AccelerationTests(unittest.TestCase):
    def test_interactive_budget_throttles_under_pressure_and_recovers(self):
        samples = [(0,0), (50,100), (54,200), (75,300), (130,400), None]
        with patch("acceleration._system_times", side_effect=samples), patch(
                "acceleration.time.monotonic", side_effect=range(6)):
            budget = acceleration.InteractiveBudget()
            self.assertEqual([budget.delay(.025) for _ in range(5)], [0, .025, .025, 0, .025])

    def test_preference_and_manual_override(self):
        with patch("acceleration._probe", side_effect=lambda name: name != "nvenc"):
            result = acceleration.capabilities()
            self.assertEqual(result, {"available": ["cpu", "qsv", "amf"], "auto": "qsv"})
            self.assertEqual(acceleration.resolve("auto"), "qsv")
            self.assertEqual(acceleration.resolve("amf"), "amf")
            self.assertEqual(acceleration.resolve("nvenc"), "cpu")
        with patch("acceleration._probe", return_value=True):
            self.assertEqual(acceleration.resolve("auto"), "nvenc")
        with patch("acceleration._probe", return_value=False):
            self.assertEqual(acceleration.capabilities(), {"available": ["cpu"], "auto": "cpu"})
        with self.assertRaises(ValueError):
            acceleration.resolve("invalid")

    def test_probe_requires_encoded_video_and_caches_timeout(self):
        acceleration._probe.cache_clear()
        self.addCleanup(acceleration._probe.cache_clear)
        results = [
            subprocess.TimeoutExpired("ffmpeg", 4),
            subprocess.CompletedProcess("ffmpeg", 0, stdout=b""),
            subprocess.CompletedProcess("ffmpeg", 0, stdout=b"\0\0\0\x01" + bytes(120)),
        ]
        with patch("acceleration.imageio_ffmpeg.get_ffmpeg_exe", return_value="ffmpeg"), \
                patch("acceleration.subprocess.run", side_effect=results) as run:
            for _ in range(2):
                self.assertEqual(acceleration.capabilities(), {"available": ["cpu", "amf"], "auto": "amf"})
            self.assertEqual(run.call_count, 3)
            for name, call in zip(("nvenc", "qsv", "amf"), run.call_args_list):
                self.assertIn("h264_" + name, call.args[0])
                self.assertIn("-frames:v", call.args[0])
                self.assertLessEqual(call.kwargs["timeout"], 4)

    def test_interruption_prevents_probe_and_retry(self):
        with patch("acceleration._probe", side_effect=AssertionError), self.assertRaises(InterruptedError):
            acceleration.resolve("auto", cancel=lambda: True)
        attempts = []

        def fail(device, report):
            attempts.append(device)
            raise acceleration.EncodingError()

        with self.assertRaises(InterruptedError):
            acceleration.with_fallback("nvenc", fail, lambda _: None, cancel=lambda: bool(attempts))
        self.assertEqual(attempts, ["nvenc"])

    def test_cancellation_reaps_a_silent_process(self):
        start = time.monotonic()
        with self.assertRaises(InterruptedError):
            acceleration.encode([sys.executable, "-c", "import time;time.sleep(6)"], 6, lambda _: None,
                                cancel=lambda: time.monotonic() - start > .1)
        self.assertLess(time.monotonic() - start, 3)


if __name__ == "__main__":
    unittest.main()
