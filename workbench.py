"""Portable, path-free source mixes for Montage Studio projects."""
from __future__ import annotations

import re

from audio_profiles import MAX_TRACKS


_ERROR = "请检查音频工作台的音轨和音量设置。"
_SWITCHES = ("duck", "level", "limit")


def validate(value, ids=None):
    """Only numeric stem levels and processing flags can enter an edit."""
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {"clips", *_SWITCHES}
            or any(type(value[k]) is not bool for k in _SWITCHES)
            or not isinstance(value["clips"], dict) or len(value["clips"]) > 180):
        raise ValueError(_ERROR)
    result = {k: value[k] for k in _SWITCHES}
    result["clips"] = {}
    for key, row in value["clips"].items():
        if (not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{24}", key)
                or (ids is not None and key not in ids)
                or not isinstance(row, dict) or set(row) != {"levels", "mic", "denoise"}):
            raise ValueError(_ERROR)
        levels, mic, denoise = row["levels"], row["mic"], row["denoise"]
        if (not isinstance(levels, list) or not 1 <= len(levels) <= MAX_TRACKS
                or any(type(n) is not int or not 0 <= n <= 150 for n in levels)
                or type(mic) is not int or not -1 <= mic < len(levels)
                or type(denoise) is not bool or (denoise and mic < 0)):
            raise ValueError(_ERROR)
        result["clips"][key] = dict(levels=levels.copy(), mic=mic, denoise=denoise)
    return result


def route(row):
    """A muted microphone stays muted even when its denoiser is enabled."""
    levels, mic = row["levels"], row["mic"]
    index = next((i for i, n in enumerate(levels) if n), 0)
    denoise = mic if row["denoise"] and levels[mic] else None
    return index, levels, denoise


def bed(graph, desk):
    """Trigger music ducking from audible voice and action, never a muted stem."""
    if not desk or not desk["duck"]:
        return "[level][music]"
    graph.extend((
        "[level]asplit=2[direct][keyinput]",
        "[keyinput]highpass=f=130,lowpass=f=4200[keyvoice]",
        "[music][keyvoice]sidechaincompress=threshold=0.025:ratio=6:attack=12:"
        "release=340:makeup=1:detection=rms:link=maximum[ducked]",
    ))
    return "[direct][ducked]"


def master(graph, audio, desk, length):
    """Level the finished soundtrack before true final peak protection."""
    if not desk or not (desk["limit"] or desk["level"]):
        return audio
    chain = []
    if desk["level"]:
        # Short look-ahead and a bounded boost suit quiet voice and gunshots.
        chain.append("dynaudnorm=f=150:g=7:p=0.89:m=4:r=0.16:b=1")
    if desk["limit"]:
        chain.append("alimiter=limit=0.89:level=0:attack=5:release=65:latency=1")
    graph.append(f"[{audio}]" + ",".join(chain) +
                 f",apad=whole_len={length},atrim=end_sample={length}[workbench]")
    return "workbench"
