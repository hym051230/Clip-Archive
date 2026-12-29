"""Sampled hardware decode, safe retry and a portable video round trip."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from combatintel import AudioBursts
from frames import samples
from hudlayout import luma_plane
from media import _command, _HIDDEN


def _container(frames, gpu=True):
    stream = SimpleNamespace(codec_context=SimpleNamespace(is_hwaccel=gpu))
    return SimpleNamespace(streams=SimpleNamespace(video=[stream]), decode=lambda _: iter(frames))


def _video(length=8):
    result = []
    for i in range(length):
        raw = SimpleNamespace(time=10 + i / 8)
        result.append(SimpleNamespace(time=raw.time, is_corrupt=False, sw_format="nv12",
                                      reformat=Mock(return_value=raw)))
    return result


class DecodeTests(unittest.TestCase):
    def setUp(self):
        self.decoders = []
        self.clip = dict(path=__file__, duration=1, _gpuDecode=True, _onDecoder=self.decoders.append)
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.device = mocks.enter_context(patch("frames._gpu_options", return_value={"hwaccel": 1}))
        self.open = mocks.enter_context(patch("frames.av.open"))
        self.hud = mocks.enter_context(patch("frames.HudNormalizer")).return_value
        self.hud.normalize.side_effect = lambda f: f.time

    def test_no_probe_without_opt_in(self):
        self.open.return_value = nullcontext(_container(_video(), False))
        self.clip["_gpuDecode"] = False
        self.assertEqual(len(list(samples(self.clip))), 4)
        self.device.assert_not_called()
        self.assertNotIn("hwaccel", self.open.call_args.kwargs)
        self.assertEqual(self.decoders, ["cpu"])

    def test_download_only_selected_frames(self):
        video = _video()
        container = _container(video)
        self.open.return_value = nullcontext(container)
        self.assertEqual(list(samples(self.clip)), [(i / 4, 10 + i / 4) for i in range(4)])
        self.assertEqual(self.decoders, ["d3d11va"])
        self.assertEqual([f.reformat.call_count for f in video], [1, 0] * 4)
        video[0].reformat.assert_called_once_with(format="nv12", threads=1)
        self.assertEqual(container.streams.video[0].codec_context.thread_count, 1)
        self.assertEqual(self.open.call_args.kwargs["options"]["protocol_whitelist"], "file")

    def test_unsupported_stream_or_driver(self):
        for failure in (OSError(), RuntimeError(), nullcontext(_container([], False))):
            with self.subTest(failure=failure):
                self.decoders.clear()
                cpu = _container(_video(), False)
                self.open.side_effect = [failure, nullcontext(cpu)]
                self.assertEqual(len(list(samples(self.clip, background=True))), 4)
                self.assertEqual(cpu.streams.video[0].codec_context.thread_count, 2)
                self.assertEqual(self.decoders, ["cpu"])

    def test_older_pyav(self):
        self.device.side_effect = ImportError()
        self.open.return_value = nullcontext(_container(_video(), False))
        self.assertEqual(len(list(samples(self.clip))), 4)
        self.assertEqual(self.decoders, ["cpu"])

    def test_device_loss_resumes_without_duplicate_hud_and_replays_audio_once(self):
        class Trace(AudioBursts):
            def frames(self, container, stream):
                for frame in container.decode(stream):
                    self._runs.append(frame.time)
                    yield frame

        audio = Trace()
        video = _video()
        video[4].reformat.side_effect = OSError()
        self.open.side_effect = [nullcontext(_container(video)), nullcontext(_container(_video(), False))]
        seen = []
        stream = samples(self.clip, audio=audio, observe=lambda frame, _: seen.append(frame.time))
        self.assertEqual([t for t, _ in stream], [0, .25, .5, .75])
        self.assertEqual(seen, [10, 10.25, 10.5, 10.75])
        self.assertEqual(audio._runs, [10 + i / 8 for i in range(8)])
        self.assertEqual(self.decoders, ["d3d11va", "cpu"])

    def test_early_end_retries_and_truncated_source_still_fails(self):
        self.clip["duration"] = 5
        self.open.side_effect = [nullcontext(_container(_video())), nullcontext(_container(_video(20), False))]
        with self.assertRaisesRegex(ValueError, "录像不完整"):
            list(samples(self.clip))
        self.assertEqual(self.decoders, ["d3d11va", "cpu"])

    def test_silent_device_eof_recovers_short_tail_without_rewinding_progress(self):
        self.open.side_effect = [nullcontext(_container(_video(4))), nullcontext(_container(_video(), False))]
        progress = []
        self.clip["_onReplay"] = progress.append
        observed = [t for t, _ in samples(self.clip)]
        self.assertEqual(observed, [0, .25, .5, .75])
        self.assertEqual(progress, [.25])
        self.assertEqual(self.decoders, ["d3d11va", "cpu"])

    def test_cancel_while_rebuilding_audio_after_device_loss(self):
        self.open.side_effect = [nullcontext(_container(_video(4))), nullcontext(_container(_video(), False))]
        self.clip["_onReplay"] = Mock(side_effect=RuntimeError("stop"))
        with self.assertRaisesRegex(RuntimeError, "stop"):
            list(samples(self.clip))
        self.clip["_onReplay"].assert_called_once_with(.25)

    def test_cancel_is_not_a_decode_error(self):
        self.open.return_value = nullcontext(_container(_video()))
        with self.assertRaises(InterruptedError):
            list(samples(self.clip, observe=Mock(side_effect=InterruptedError)))
        self.open.assert_called_once()


class DecodeRoundTripTests(unittest.TestCase):
    def test_opt_in_matches_cpu_timing_and_hud_with_or_without_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.mp4"
            subprocess.run(_command() + [
                "-f", "lavfi", "-i", "testsrc2=s=640x480:r=30:d=1.5",
                "-f", "lavfi", "-i", "sine=d=1.5:sample_rate=8000",
                "-c:v", "libx264", "-threads", "1", "-bf", "0", "-c:a", "aac", str(path)],
                check=True, timeout=20, creationflags=_HIDDEN)

            def decode(gpu):
                audio, status, hud = AudioBursts(), [], []
                clip = dict(path=str(path), duration=1.5, game="apex", _gpuDecode=gpu,
                            _onDecoder=status.append)
                frames = samples(clip, background=True, audio=audio,
                                 observe=lambda f, _: hud.append(luma_plane(f).copy()))
                times = [t for t, _ in frames]
                self.assertIn(status[-1], ("cpu", "d3d11va") if gpu else ("cpu",))
                self.assertEqual(len(times), 6)
                return (times, audio._video_start), hud

            baseline, expected = decode(False)
            candidate, actual = decode(True)
            self.assertEqual(candidate, baseline)
            np.testing.assert_array_equal(actual, expected)
