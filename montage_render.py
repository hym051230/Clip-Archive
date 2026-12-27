"""Bounded local MP4 montage rendering. Timeline units are 60 Hz frames."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unicodedata
from uuid import uuid4

import av

import acceleration
from media import _command, _publish_export, layout_filter, output_size, probe_video


_FPS = 60
_SAMPLES = 48000 // _FPS
_INTRO = 2 * _FPS
_BATCH = 5


def _timeline(parts, settings):
    if not 1 <= len(parts) <= 24:
        raise ValueError("请选择 1 至 24 段录像。")
    frames = []
    for part in parts:
        start, end = part["start"], part["end"]
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not 0 <= start < end <= 86401 or end - start < .1 - 1e-8):
            raise ValueError("每个选段至少需要 0.1 秒。")
        frames.append(round((end - start) * _FPS))
    style = settings.get("transition", "cut")
    if style not in ("cut", "fade", "crossfade"):
        raise ValueError("不支持的转场。")
    overlaps = [min(21, a // 2, b // 2) if style == "crossfade" else 0
                for a, b in zip(frames, frames[1:])]
    intro = _INTRO if settings.get("intro", "").strip() else 0
    total = sum(frames) - sum(overlaps) + intro
    return frames, overlaps, total


def montage_duration(parts: list[dict], settings: dict) -> float:
    """Two-second title followed by cuts, fades through black or 350 ms overlaps."""
    return _timeline(parts, settings)[2] / _FPS


def _local(path):
    path = Path(path)
    if not path.is_absolute() or path.as_posix().startswith("//"):
        raise ValueError("只能读取本机文件。")
    path = path.resolve()
    if path.as_posix().startswith("//") or not path.is_file():
        raise FileNotFoundError("找不到本机文件，请检查录像和音频。")
    return str(path)


@dataclass
class _Part:
    path: str
    start: float
    frames: int
    audio: int
    ratio: float
    fade_in: bool = False
    fade_out: bool = False


def _inputs(parts, frames, settings, cancel=None):
    probes = {}
    result = []
    fade = settings.get("transition") == "fade"
    for i, (part, length) in enumerate(zip(parts, frames)):
        acceleration.check_cancel(cancel)
        path = _local(part["path"])
        if path not in probes:
            probes[path] = probe_video(path)
        ratio, tracks = probes[path]
        index = part.get("audio", 0)
        if type(index) is not int or not -1 <= index < max(1, tracks):
            raise ValueError("所选的游戏音轨不存在。")
        result.append(_Part(path, part["start"], length, index if tracks else -1, ratio,
                            fade and i > 0, fade and i + 1 < len(parts)))
    return result


def _prepare_text(work, settings, size):
    # The only strings passed to drawtext are fixed ASCII basenames. Both
    # shell interpolation and drawtext's own %{...} expansion are disabled.
    sizes = {}
    for field in ("intro", "watermark"):
        text = " ".join(settings.get(field, "").split())
        if not text:
            continue
        if "\0" in text or len(text) > 160:
            raise ValueError("片头或水印文字无效。")
        w, h = size
        units = sum(1 if unicodedata.east_asian_width(c) in ("W", "F") else .73 for c in text)
        title = field == "intro"
        font_size = min(min(w, h) * (.079 if title else .031), w * (.85 if title else .42) / units)
        sizes[field] = max(6, int(font_size))
        (work / f"{field}.txt").write_text(text, encoding="utf-8")
    if sizes:
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        choices = [fonts / name for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc")]
        if os.name != "nt":
            choices.extend([Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
                            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")])
        font = next((p for p in choices if p.is_file()), None)
        if not font:
            raise ValueError("未找到可用的系统字体，请安装微软雅黑或移除片头和水印。")
        shutil.copyfile(font, work / "font.ttc")
    return sizes


def _text(field, size):
    return (f"drawtext=fontfile=font.ttc:textfile={field}.txt:expansion=none:fontsize={size}:"
            "fontcolor=white@0.94:shadowcolor=black@0.65:shadowx=1:shadowy=2")


def _sources(graph, parts, size, fit):
    for i, part in enumerate(parts):
        length = part.frames
        picture = (f"[{i}:v:0]fps=60:start_time=0,format=yuv420p,"
                   f"tpad=stop_mode=clone:stop_duration=0.15,{layout_filter(i, part.ratio, size, fit)},"
                   f"fps=60,trim=end_frame={length}")
        samples = length * _SAMPLES
        if part.audio == -1:
            sound = "anullsrc=r=48000:cl=stereo"
        else:
            sound = (f"[{i}:a:{part.audio}]aresample=48000:async=1:first_pts=0,"
                     f"apad=whole_len={samples}")
        sound += (f",aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  f"atrim=end_sample={samples},asetpts=N/SR/TB")
        fade = min(15, length // 2)
        if part.fade_in:
            picture += f",fade=in:s=0:n={fade}"
            sound += f",afade=in:ns={fade*_SAMPLES}"
        if part.fade_out:
            picture += f",fade=out:s={length-fade}:n={fade}"
            sound += f",afade=out:ss={(length-fade)*_SAMPLES}:ns={fade*_SAMPLES}"
        graph.extend([picture + f"[v{i}]", sound + f"[a{i}]"])


def _join(graph, parts, overlaps):
    if not overlaps:
        return "v0", "a0"
    if not any(overlaps):
        inputs = "".join(f"[v{i}][a{i}]" for i in range(len(parts)))
        graph.append(f"{inputs}concat=n={len(parts)}:v=1:a=1[sequence][game]")
        return "sequence", "game"
    video, audio, frames = "v0", "a0", parts[0].frames
    for i, overlap in enumerate(overlaps, 1):
        offset = (frames - overlap) / _FPS
        graph.append(f"[{video}][v{i}]xfade=duration={overlap/_FPS:.7f}:offset={offset:.7f}[x{i}]")
        graph.append(f"[{audio}][a{i}]acrossfade=ns={overlap*_SAMPLES}[mix{i}]")
        video, audio = f"x{i}", f"mix{i}"
        frames += parts[i].frames - overlap
    return video, audio


def _finish(graph, video, audio, sizes, size):
    w, h = size
    if "intro" in sizes:
        # Turn the first frame into a softly defocused, dark title card.
        line = min(w, h) // 9
        graph.append(f"[{video}]split[first][reel]")
        graph.append("[reel]fade=in:s=0:n=6[gameplay]")
        graph.append(f"[first]trim=end_frame=1,scale={w//8*2}:{h//8*2},gblur=sigma=10,"
                     f"scale={w}:{h},setsar=1,format=yuv420p,drawbox=c=0x091526@0.7:t=fill,"
                     f"drawbox=x=(iw-{line})/2:y=ih*0.59:w={line}:h=4:c=0x69efbf:t=fill,"
                     f"{_text('intro', sizes['intro'])}:x=(w-text_w)/2:y=(h-text_h)/2,"
                     f"loop=loop={_INTRO-1}:size=1:start=0,settb=1/60,setpts=N,"
                     "fade=in:n=13,fade=out:s=102:n=18[title]")
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=end_sample={_INTRO*_SAMPLES}[silence]")
        video = "gameplay"
    if "watermark" in sizes:
        margin = min(w, h) // 28
        graph.append(f"[{video}]{_text('watermark', sizes['watermark'])}:"
                     f"x=w-text_w-{margin}:y=h-text_h-{margin}:borderw=1:bordercolor=black@0.45[marked]")
        video = "marked"
    if "intro" in sizes:
        graph.append(f"[title][silence][{video}][{audio}]concat=n=2:v=1:a=1[opening][sound]")
        video, audio = "opening", "sound"
    return video, audio


def _volume(settings, key, default):
    value = settings.get(key, default)
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("音量应为 0 至 100 的整数。")
    return value / 100


def _music(graph, audio, index, settings, length):
    game = _volume(settings, "gameVolume", 100)
    track = _volume(settings, "musicVolume", 20)
    graph.append(f"[{audio}]volume={game}[level]")
    if not settings.get("music") or not track:
        return "level"
    samples = length * _SAMPLES
    fade = min(48000, samples // 4)
    graph.append(f"[{index}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                 f"atrim=end_sample={samples},asetpts=N/SR/TB,volume={track},"
                 f"afade=out:ss={samples-fade}:ns={fade}[music]")
    graph.append("[level][music]amix=inputs=2:duration=first:normalize=0,"
                 "alimiter=level=0:limit=0.94:latency=1[master]")
    return "master"


def _render(work, parts, overlaps, size, fit, settings, sizes, dest, progress, final, backend, cancel):
    # All sources, including looped local music, have an independent whitelist.
    command = _command() + ["-progress", "pipe:1", "-filter_complex_threads", "3"]
    for i, part in enumerate(parts):
        if i:
            command += ["-protocol_whitelist", "file"]
        command += ["-threads", "2", "-ss", f"{part.start:.7f}",
                    "-t", f"{part.frames/_FPS:.7f}", "-i", part.path]
    graph = []
    _sources(graph, parts, size, fit)
    video, audio = _join(graph, parts, overlaps)
    length = sum(part.frames for part in parts) - sum(overlaps)
    if final:
        video, audio = _finish(graph, video, audio, sizes, size)
        if "intro" in sizes:
            length += _INTRO
        if settings.get("music") and settings.get("musicVolume", 20):
            command += ["-protocol_whitelist", "file", "-stream_loop", "-1",
                        "-t", f"{length/_FPS:.7f}", "-i", _local(settings["music"])]
        audio = _music(graph, audio, len(parts), settings, length)
    graph.append(f"[{video}]format=yuv420p,settb=1/60,setpts=N,trim=end_frame={length}[out]")
    command += ["-filter_complex", ";".join(graph), "-map", "[out]", "-map", f"[{audio}]",
                "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                "-r", "60", "-ac", "2", "-ar", "48000"]
    if final:
        command += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4"]
    else:
        command += ["-c:a", "pcm_s16le", "-f", "mov"]

    def attempt(device, report):
        args = command + acceleration.codec(device, quality=19 if final else 16)
        # dest is always a private draft path, never a published file.
        acceleration.encode(args + ["-y", str(dest)], length / _FPS, report, cwd=work, cancel=cancel)
        with av.open(str(dest), options={"protocol_whitelist": "file"}) as rendered:
            if not rendered.streams.video or rendered.streams.video[0].frames != length:
                raise acceleration.EncodingError("视频帧数与选段不符，请检查源文件和选段终点。")
            track = next(iter(rendered.streams.audio), None)
            if not track or track.duration is None or abs(float(track.duration * track.time_base) - length/_FPS) > .03:
                raise acceleration.EncodingError("音轨长度与选段不符，请检查录像和音频文件。")

    return acceleration.with_fallback(backend, attempt, progress, cancel)


def render_montage(exports: Path, parts: list[dict], settings: dict, progress, cancel=None) -> Path:
    """Render a local montage without changing originals or existing exports."""
    acceleration.check_cancel(cancel)
    frames, overlaps, total = _timeline(parts, settings)
    if total > 180 * _FPS:
        raise ValueError("请将合集缩短至三分钟以内。")
    fit = settings.get("fit", "blur")
    if fit not in ("contain", "blur", "cover"):
        raise ValueError("画面适配方式无效。")
    name = settings.get("name", "Clip Archive").strip(" .")
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or len(name) > 80:
        raise ValueError("文件名无效。")
    progress(0.)
    clips = _inputs(parts, frames, settings, cancel)
    backend = acceleration.resolve(settings.get("encoder", "auto"), cancel)
    short = 720 if str(settings.get("quality")) == "720" else 1080
    size = output_size(clips[0].ratio, settings.get("aspect", "16:9"), short)
    exports = Path(exports).resolve()
    exports.mkdir(parents=True, exist_ok=True)
    part = exports / f".{uuid4().hex}.part"
    try:
        with TemporaryDirectory(dir=exports, prefix=".montage-") as tmp:
            work = Path(tmp)
            sizes = _prepare_text(work, settings, size)
            start = 0
            if len(clips) > _BATCH:
                # Limit both decoder count and filter buffering. PCM between
                # batches avoids introducing AAC encoder delay at the joins.
                batches = []
                for i in range(0, len(clips), _BATCH):
                    group = clips[i:i+_BATCH]
                    joins = overlaps[i:i+len(group)-1]
                    path = work / f"block{i}.mov"
                    weight = .58 * sum(c.frames for c in group) / sum(frames)
                    backend = _render(work, group, joins, size, fit, settings, {}, path,
                                      lambda p: progress(start + weight*p), False, backend, cancel)
                    length = sum(c.frames for c in group) - sum(joins)
                    batches.append(_Part(str(path), 0, length, 0, size[0] / size[1]))
                    start += weight
                clips = batches
                overlaps = overlaps[_BATCH-1::_BATCH]
            _render(work, clips, overlaps, size, fit, settings, sizes, part,
                    lambda p: progress(start + (.99-start)*p), True, backend, cancel)
        acceleration.check_cancel(cancel)
        output = _publish_export(part, name)
        progress(1.)
        return output
    finally:
        part.unlink(missing_ok=True)
