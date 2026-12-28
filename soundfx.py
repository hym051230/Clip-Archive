"""Four short, synthesized one-shots for local montage previews and exports."""
from functools import lru_cache
import io
import wave

import numpy as np


RATE = 48000
DURATIONS = {"hit": .28, "click": .10, "whoosh": .46, "chime": .62}


def wav_bytes(sound: str) -> bytes:
    """Return a mono, 16-bit PCM WAV. Accept only built-in effect names."""
    if not isinstance(sound, str) or sound not in DURATIONS:
        raise ValueError("未知的音效。")
    return _render(sound)


@lru_cache(maxsize=4)
def _render(sound):
    count = round(RATE * DURATIONS[sound])
    t = np.arange(count) / RATE
    phase = 2 * np.pi * t
    # A local seed makes preview and export identical, including the air noise.
    noise = np.random.default_rng(8021).standard_normal(count)

    def smooth(width):
        kernel = np.hanning(width)
        return np.convolve(noise, kernel / np.linalg.norm(kernel), mode="same")

    if sound == "hit":
        # A short crack over a rapidly dropping, damped impact.
        body = np.sin(phase * 66 + 18 * (1 - np.exp(-55 * t)))
        samples = body * np.exp(-21 * t) + .32 * smooth(9) * np.exp(-105 * t)
    elif sound == "click":
        samples = (.46 * (smooth(7) - smooth(21)) * np.exp(-290 * t)
                   + np.sin(phase * 1340) * np.exp(-156 * t)
                   + .25 * np.sin(phase * 3527) * np.exp(-215 * t))
    elif sound == "whoosh":
        # Crossfade wind bands as the air rushes past the listener.
        pos = np.linspace(0, 1, count)
        air, mid, low = smooth(15), smooth(53), smooth(187)
        samples = ((air - mid) * (1 - pos) + (mid - low) * pos) * np.sin(np.pi * pos) ** 2
    else:
        # One metallic strike with simultaneous, inharmonic resonances.
        samples = (.10 * smooth(5) * np.exp(-250 * t)
                   + np.sin(phase * 1135) * np.exp(-8 * t)
                   + .37 * np.sin(phase * 2668) * np.exp(-19 * t)
                   + .18 * np.sin(phase * 4683) * np.exp(-32 * t))

    # Keep both cut points at zero and leave headroom for the game mix.
    fade = np.minimum(t / .0006, 1) * np.minimum((t[-1] - t) / .008, 1)
    samples = (samples - np.average(samples, weights=fade)) * fade
    pcm = np.rint(samples * (18000 / np.max(np.abs(samples)))).astype("<i2")
    data = io.BytesIO()
    with wave.open(data, "wb") as output:
        output.setparams((1, 2, RATE, count, "NONE", "not compressed"))
        output.writeframes(pcm.tobytes())
    return data.getvalue()
