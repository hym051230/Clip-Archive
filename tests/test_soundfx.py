"""Exercise the built-in audio without speakers, files or network access."""
import io
import unittest
import wave

import numpy as np

import soundfx


class SoundEffectTests(unittest.TestCase):
    def test_pcm_format_exact_duration_and_headroom(self):
        durations = {"hit": .28, "click": .10, "whoosh": .46, "chime": .62}
        self.assertEqual(soundfx.DURATIONS, durations)
        for name, seconds in durations.items():
            with self.subTest(name=name):
                payload = soundfx.wav_bytes(name)
                self.assertIsInstance(payload, bytes)
                with wave.open(io.BytesIO(payload), "rb") as audio:
                    self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getsampwidth(),
                                      audio.getcomptype()), (48000, 1, 2, "NONE"))
                    self.assertEqual(audio.getnframes(), round(seconds * 48000))
                    samples = np.frombuffer(audio.readframes(audio.getnframes()), "<i2").astype(float)
                    self.assertEqual(len(samples), audio.getnframes())
                self.assertEqual((samples[0], samples[-1]), (0, 0))
                self.assertLess(abs(samples.mean()), 1)
                self.assertLess(np.abs(samples).max(), 22000)
                self.assertGreater(samples.std(), 500)
                start, middle, end = np.split(samples, 3)
                if name == "whoosh":
                    self.assertGreater(middle.std(), max(start.std(), end.std()))
                else:
                    self.assertGreater(start.std(), middle.std())
                    self.assertGreater(middle.std(), end.std())

    def test_preview_and_render_are_reproducible(self):
        preview = {name: soundfx.wav_bytes(name) for name in soundfx.DURATIONS}
        soundfx._render.cache_clear()
        for name in reversed(soundfx.DURATIONS):
            self.assertEqual(soundfx.wav_bytes(name), preview[name])
            self.assertIs(soundfx.wav_bytes(name), soundfx.wav_bytes(name))

    def test_only_builtin_names_are_accepted(self):
        for name in ("", "Click", "hit.wav", "../hit", "whoosh\0", " chime", 1, False, None, {}, []):
            with self.subTest(name=name), self.assertRaises(ValueError):
                soundfx.wav_bytes(name)


if __name__ == "__main__":
    unittest.main()
