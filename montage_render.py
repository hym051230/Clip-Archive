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
import studio
import workbench
from media import Media, _command, _fit, _mix_audio, _publish_export, layout_filter, output_size, probe_video


_FPS = 60
_SAMPLES = 48000 // _FPS
_INTRO = 2 * _FPS
_BATCH = 5
MAX_DURATION = 900
MAX_PARTS = 180
SPEEDS = (.25, .5, .75, 1, 1.5, 2)
TRANSITIONS = ("cut", "fade", "crossfade", "wipeleft", "slideright", "circleopen",
               "fadeblack", "fadewhite")


def _interval(part):
    start, end = part["start"], part["end"]
    if (type(start) not in (int, float) or type(end) not in (int, float)
            or not 0 <= start < end <= 86401 or end - start < .1 - 1e-8):
        raise ValueError("每个选段至少需要 0.1 秒。")
    return end - start


def _timeline(parts, settings):
    if not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError(f"请选择 1 至 {MAX_PARTS} 段录像。")
    default = settings.get("transition", "cut")
    ms = settings.get("transitionMs", 350)
    if default not in TRANSITIONS:
        raise ValueError("不支持的转场。")
    if type(ms) is not int or not 150 <= ms <= 1000:
        raise ValueError("转场时长应为 150 至 1000 毫秒。")
    frames, overlaps = [], []
    for part in parts:
        speed = part.get("speed", 1)
        if type(speed) not in (int, float) or speed not in SPEEDS:
            raise ValueError("不支持的播放速度。")
        _volume(part, "volume", 100)
        style = part.get("transition", default)
        if style not in TRANSITIONS:
            raise ValueError("不支持的转场。")
        length = round(_interval(part) / speed * _FPS)
        if frames:
            overlap = 0 if style in ("cut", "fade") else round(ms * .06)
            overlaps.append(min(overlap, frames[-1] // 2, length // 2))
        frames.append(length)
    intro = _INTRO if settings.get("intro", "").strip() else 0
    total = sum(frames) - sum(overlaps) + intro
    return frames, overlaps, total


def montage_duration(parts: list[dict], settings: dict) -> float:
    """Duration after speed changes, transition overlaps and optional title."""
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
    transition: str = "cut"
    speed: float = 1
    volume: float = 1
    source_seconds: float | None = None
    fade_in: int = 0
    fade_out: int = 0
    mix: list[int] | None = None
    sequence: bool = False
    focus: str = "0.5"
    denoise: int | None = None


def _inputs(parts, frames, settings, cancel=None):
    probes = {}
    result = []
    styles = [part.get("transition", settings.get("transition", "cut")) for part in parts]
    fade_frames = round(settings.get("transitionMs", 350) * .06)
    for i, (part, length) in enumerate(zip(parts, frames)):
        acceleration.check_cancel(cancel)
        path = _local(part["path"])
        if path not in probes:
            probes[path] = probe_video(path)
        ratio, tracks = probes[path]
        index = part.get("audio", 0)
        mix, denoise = part.get("mix"), None
        desk = settings.get("audioDesk")
        if desk and part.get("id") in desk["clips"] and settings.get("gameVolume", 100) and part.get("volume", 100):
            index, mix, denoise = workbench.route(desk["clips"][part["id"]])
        if type(index) is not int or not -1 <= index < max(1, tracks):
            raise ValueError("所选的游戏音轨不存在。")
        Media.validate_export(mix, False, index, denoise)
        if mix is not None:
            if len(mix) != tracks:
                raise ValueError("录像音轨已变化，请重新打开。")
            if not any(mix):
                index = -1
        fade = min(fade_frames, length // 2)
        result.append(_Part(path, part["start"], length, index if tracks else -1, ratio,
                            transition=styles[i], speed=part.get("speed", 1), mix=mix, denoise=denoise,
                            volume=_volume(part, "volume", 100), source_seconds=_interval(part),
                            fade_in=fade if i > 0 and styles[i] == "fade" else 0,
                            fade_out=fade if i + 1 < len(parts) and styles[i+1] == "fade" else 0))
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
    if sizes or settings.get("captions"):
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        choices = [fonts / name for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "simsun.ttc")]
        # English Windows installations may lack all CJK fonts. Avoid silently
        # replacing CJK glyphs with empty boxes when falling back to Latin fonts.
        labels = [settings[field] for field in sizes] + [c["text"] for c in settings.get("captions", [])]
        latin = all(ord(c) < 0x250 or 0x1e00 <= ord(c) <= 0x1eff or 0x2000 <= ord(c) <= 0x20cf
                    for label in labels for c in label)
        if latin:
            choices.extend(fonts / name for name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"))
        if os.name != "nt":
            choices.extend([Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
                            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")])
        font = next((p for p in choices if p.is_file()), None)
        if not font:
            raise ValueError("未找到可用的系统字体，请安装微软雅黑或移除文字。")
        shutil.copyfile(font, work / "font.ttc")
    return sizes


def _text(field, size):
    return (f"drawtext=fontfile=font.ttc:textfile={field}.txt:expansion=none:fontsize={size}:"
            "fontcolor=white@0.94:shadowcolor=black@0.65:shadowx=1:shadowy=2")


def _sources(graph, parts, size, fit):
    for i, part in enumerate(parts):
        length = part.frames
        # Retime before reducing high frame rate recordings to the output rate.
        picture = (f"[{i}:v:0]settb=AVTB,setpts=PTS/{part.speed},fps=60:start_time=0,"
                   f"format=yuv420p,tpad=stop_mode=clone:stop_duration=0.5,"
                   f"{layout_filter(i, part.ratio, size, fit, part.focus)},fps=60,trim=end_frame={length}")
        samples = length * _SAMPLES
        if part.audio == -1 or not part.volume:
            sound = "anullsrc=r=48000:cl=stereo"
        else:
            if part.mix is not None:
                _mix_audio(graph, part.mix, source=i, prefix=f"p{i}_", denoise_track=part.denoise)
                sound = f"[p{i}_blend]anull"
            else:
                sound = f"[{i}:a:{part.audio}]aresample=48000:async=1:first_pts=0"
            # atempo preserves pitch and has a minimum speed of 0.5 per stage.
            if part.speed != 1:
                sound += ",atempo=0.5,atempo=0.5" if part.speed == .25 else f",atempo={part.speed}"
            sound += f",volume={part.volume},apad=whole_len={samples}"
        sound += (f",aformat=sample_fmts=fltp:channel_layouts=stereo,"
                  f"atrim=end_sample={samples},asetpts=N/SR/TB")
        if part.fade_in:
            fade = part.fade_in
            picture += f",fade=in:s=0:n={fade}"
            sound += f",afade=in:ns={fade*_SAMPLES}"
        if part.fade_out:
            fade = part.fade_out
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
        if overlap:
            offset = (frames - overlap) / _FPS
            style = parts[i].transition
            transition = "fade" if style == "crossfade" else style
            graph.append(f"[{video}][v{i}]xfade=transition={transition}:"
                         f"duration={overlap/_FPS:.7f}:offset={offset:.7f}[x{i}]")
            graph.append(f"[{audio}][a{i}]acrossfade=ns={overlap*_SAMPLES}[mix{i}]")
        else:
            # concat changes the time base to microseconds. Restore integral
            # frame PTS before the next xfade and concatenate audio separately.
            graph.append(f"[{video}][v{i}]concat=n=2:v=1:a=0,settb=1/60,setpts=N,"
                         f"fps=60:eof_action=pass,trim=end_frame={frames+parts[i].frames}[x{i}]")
            graph.append(f"[{audio}][a{i}]concat=n=2:v=0:a=1,asettb=1/48000,asetpts=N[mix{i}]")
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
        graph.append(f"[title][silence][gameplay][{audio}]concat=n=2:v=1:a=1[opening][sound]")
        video, audio = "opening", "sound"
    return video, audio


def _watermark(graph, video, sizes, size):
    if "watermark" not in sizes:
        return video
    margin = min(size) // 28
    start = _INTRO if "intro" in sizes else 0
    graph.append(f"[{video}]{_text('watermark', sizes['watermark'])}:"
                 f"x=w-text_w-{margin}:y=h-text_h-{margin}:borderw=1:bordercolor=black@0.45:"
                 f"enable='gte(n,{start})'[marked]")
    return "marked"


def _volume(settings, key, default):
    value = settings.get(key, default)
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("音量应为 0 至 100 的整数。")
    return value / 100


def overlay_span(raw, total, spans):
    """Validate placement in finished frames, with exclusive end points."""
    at, width, corner = raw.get("at"), raw.get("width"), raw.get("corner")
    if (type(at) not in (int, float) or not 0 <= at <= MAX_DURATION
            or type(width) is not int or not 20 <= width <= 50
            or corner not in ("tl", "tr", "bl", "br")):
        raise ValueError("请检查画中画的位置和大小。")
    start = round(at * _FPS)
    stop = start + round(_interval(raw) * _FPS)
    if stop > total or any(start < hi and stop > lo for lo, hi in spans):
        raise ValueError("画中画超出成片范围或与其他画中画重叠。")
    return start, stop


def _overlays(command, graph, video, index, layers, size, length, cancel):
    if not isinstance(layers, list) or len(layers) > 6:
        raise ValueError("画中画最多可添加 6 段。")
    spans = []
    w, h = size
    mx, my = 2 * round(w / 80), 2 * round(h / 80)
    for i, layer in enumerate(layers):
        acceleration.check_cancel(cancel)
        start, stop = overlay_span(layer, length, spans)
        spans.append((start, stop))
        path = _local(layer["path"])
        ratio, _ = probe_video(path)
        # Fit both dimensions so a vertical camera stays fully on a wide canvas.
        fw, fh = _fit(2 * round(w * layer["width"] / 200), h - 2 * my, ratio)
        corner = layer["corner"]
        x = mx if corner[1] == "l" else w - mx - fw
        y = my if corner[0] == "t" else h - my - fh
        command += ["-protocol_whitelist", "file", "-threads", "2", "-ss", f"{layer['start']:.7f}",
                    "-t", f"{_interval(layer):.7f}", "-an", "-i", path]
        graph.append(f"[{index+i}:v:0]fps=60:start_time=0,scale={fw}:{fh},setsar=1,"
                     f"tpad=stop_mode=clone:stop_duration=0.5,trim=end_frame={stop-start},"
                     f"settb=1/60,setpts=N+{start}[pip{i}]")
        graph.append(f"[{video}][pip{i}]overlay=x={x}:y={y}:eof_action=pass:repeatlast=0:"
                     f"enable='between(n,{start},{stop-1})'[layer{i}]")
        video = f"layer{i}"
    return video


def _music(command, graph, audio, index, settings, length):
    game = _volume(settings, "gameVolume", 100)
    track = _volume(settings, "musicVolume", 20)
    graph.append(f"[{audio}]volume={game}[level]")
    if not settings.get("music") or not track:
        return "level"
    at, start = settings.get("musicAt", 0), settings.get("musicStart", 0)
    if (type(at) not in (int, float) or not 0 <= at < length / _FPS
            or type(start) not in (int, float) or not 0 <= start <= 86400):
        raise ValueError("请检查配乐起点和插入位置。")
    delay = round(at * 48000)
    samples = length * _SAMPLES - delay
    if samples <= 0:
        raise ValueError("请将配乐插入点移至成片结束前。")
    path = _local(settings["music"])
    duration = f"{samples/48000:.7f}"
    source = f"[{index}:a:0]"
    if start:
        # A seek combined with -stream_loop can re-seek on every pass. Seek
        # only for the first play, then loop the whole track from sample zero.
        command += ["-protocol_whitelist", "file", "-ss", f"{start:.7f}",
                    "-t", duration, "-vn", "-i", path]
        graph.append(f"{source}asetpts=N/SR/TB[tail]")
        graph.append(f"[{index+1}:a:0]asetpts=N/SR/TB[repeat]")
        graph.append("[tail][repeat]concat=n=2:v=0:a=1[bed]")
        source = "[bed]"
    command += ["-protocol_whitelist", "file", "-stream_loop", "-1",
                "-t", duration, "-vn", "-i", path]
    fade = min(48000, samples // 4)
    fade_in = min(16800, samples // 8) if settings.get("sync") else 0
    intro = f"afade=in:ss=0:ns={fade_in}," if fade_in else ""
    bed = "tailmusic" if delay else "music"
    graph.append(f"{source}aresample=48000,aformat=channel_layouts=stereo,"
                 f"atrim=end_sample={samples},asetpts=N/SR/TB,volume={track},"
                 f"{intro}afade=out:ss={samples-fade}:ns={fade}[{bed}]")
    if delay:
        # Stream leading silence instead of allocating a stereo delay line
        # proportional to the insertion point (up to 330 MiB at 15 minutes).
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=end_sample={delay},"
                     "aformat=sample_fmts=fltp[prefix]")
        graph.append("[prefix][tailmusic]concat=n=2:v=0:a=1,asettb=1/48000,asetpts=N[music]")
    pair = workbench.bed(graph, settings.get("audioDesk"))
    graph.append(pair + "amix=inputs=2:duration=first:normalize=0,"
                 "alimiter=level=0:limit=0.94:latency=1[master]")
    return "master"


def _aligned(video):
    return (video.start_time == 0 and video.duration is not None
            and video.duration * video.time_base * _FPS == video.frames)


def _block_signature(video, audio):
    """Only join our own equal H.264/PCM blocks with exact frame/sample clocks."""
    codec = video.codec_context
    if (codec.name != "h264" or not codec.extradata or not _aligned(video)
            or audio.codec_context.name != "pcm_s16le" or audio.start_time != 0
            or audio.codec_context.sample_rate != 48000 or len(audio.codec_context.layout.channels) != 2
            or audio.duration * audio.time_base * _FPS != video.frames):
        return None
    return (codec.extradata, codec.width, codec.height, video.time_base, audio.time_base)


def _render(work, parts, overlaps, size, fit, settings, sizes, dest, progress, final, backend, cancel,
            *, signatures=None, copy_video=False):
    # All sources, including looped local music, have an independent whitelist.
    mode = settings.get("performance", "balanced")
    threads = {"quiet":"1", "balanced":"3", "fast":"5"}.get(mode, "3")
    command = _command() + ["-progress", "pipe:1", "-filter_complex_threads", threads]
    for i, part in enumerate(parts):
        if i:
            command += ["-protocol_whitelist", "file"]
        seconds = part.source_seconds or part.frames / _FPS
        command += ["-threads", "1" if mode == "quiet" else "2"]
        if mode == "quiet" and not part.sequence:
            command += ["-readrate", "1.25"]
        if part.sequence:
            command += ["-f", "concat", "-safe", "1"]
            if copy_video:
                command += ["-auto_convert", "0"]
        else:
            command += ["-ss", f"{part.start:.7f}"]
        if not copy_video:
            command += ["-t", f"{seconds:.7f}"]
        command += ["-i", part.path]
    graph = []
    length = sum(part.frames for part in parts) - sum(overlaps)
    layers = settings.get("overlays", [])
    if copy_video:
        # PCM samples are contiguous, independently of demuxer PTS rounding.
        graph.append("[0:a:0]asettb=1/48000,asetpts=N[game]")
        audio = "game"
    else:
        _sources(graph, parts, size, fit)
        video, audio = _join(graph, parts, overlaps)
        if final:
            video, audio = _finish(graph, video, audio, sizes, size)
            if "intro" in sizes:
                length += _INTRO
            video = studio.camera(graph, video, settings["keyframes"])
            video = _overlays(command, graph, video, len(parts), layers, size, length, cancel)
            video = _watermark(graph, video, sizes, size)
            video = studio.subtitles(work, graph, video, settings["captions"], size)
        graph.append(f"[{video}]format=yuv420p,settb=1/60,setpts=N,trim=end_frame={length}[out]")
    if final:
        index = len(parts) + len(layers)
        has_effects = studio.effects_input(work, command, settings["effects"], length, cancel)
        audio = _music(command, graph, audio, index + int(has_effects), settings, length)
        if has_effects:
            audio = studio.mix_effects(graph, audio, index)
        audio = workbench.master(graph, audio, settings.get("audioDesk"), length * _SAMPLES)
    # Crossfades and limiter latency compensation can leave packet PTS gaps
    # despite the exact sample count. Rebuild a continuous output sample clock.
    graph.append(f"[{audio}]asettb=1/48000,asetpts=N[soundout]")
    # Large keyframe expressions can exceed the Windows command-line limit.
    if len(";".join(graph)) > 20000 or (final and (settings["keyframes"] or settings["captions"])):
        (work / "filters.txt").write_text(";".join(graph), encoding="ascii")
        command += ["-filter_complex_script", "filters.txt"]
    else:
        command += ["-filter_complex", ";".join(graph)]
    command += ["-map", "0:v:0" if copy_video else "[out]", "-map", "[soundout]",
                "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                "-ac", "2", "-ar", "48000"]
    if final:
        command += ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4"]
    else:
        command += ["-c:a", "pcm_s16le", "-f", "mov"]

    def attempt(device, report):
        if device != backend and settings.get("_onEncoder"):
            settings["_onEncoder"](device)
        quality = 26 if settings.get("preview") else (19 if final or signatures is not None else 16)
        args = command + (["-c:v", "copy"] if copy_video else
                          ["-r", "60", *acceleration.codec(device, quality=quality)])
        if not copy_video and device == "cpu" and mode in ("quiet", "fast"):
            args += ["-threads", "2" if mode == "quiet" else "8"]
        # dest is always a private draft path, never a published file.
        acceleration.encode(args + ["-y", str(dest)], length / _FPS, report, cwd=work, cancel=cancel)
        with av.open(str(dest), options={"protocol_whitelist": "file"}) as rendered:
            if not rendered.streams.video or rendered.streams.video[0].frames != length:
                raise acceleration.EncodingError("视频帧数与选段不符，请检查源文件和选段终点。")
            track = next(iter(rendered.streams.audio), None)
            if not track or track.duration is None or abs(float(track.duration * track.time_base) - length/_FPS) > .03:
                raise acceleration.EncodingError("音轨长度与选段不符，请检查录像和音频文件。")
            video = rendered.streams.video[0]
            if signatures is not None:
                signatures.add(_block_signature(video, track))
            if copy_video and (not _aligned(video) or track.start_time != 0
                               or abs(float(track.duration * track.time_base) - length/_FPS) > .002):
                raise acceleration.EncodingError("合并片段时音画时间轴不一致。")

    if copy_video:
        # A failed stream copy needs a normal render, not a software copy retry.
        attempt(backend, progress)
        return backend
    return acceleration.with_fallback(backend, attempt, progress, cancel)


def render_montage(exports: Path, parts: list[dict], settings: dict, progress, cancel=None) -> Path:
    """Render a local montage without changing originals or existing exports."""
    acceleration.check_cancel(cancel)
    frames, overlaps, total = _timeline(parts, settings)
    if total > MAX_DURATION * _FPS:
        raise ValueError(f"成片最长为 {MAX_DURATION // 60} 分钟。")
    settings = dict(settings, **studio.validate(settings, total))
    settings["audioDesk"] = workbench.validate(settings.get("audioDesk"), {p.get("id") for p in parts})
    fit = settings.get("fit", "blur")
    if fit not in ("contain", "blur", "cover", "hud", "image", "stretch"):
        raise ValueError("画面适配方式无效。")
    name = settings.get("name", "Clip Archive").strip(" .")
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or len(name) > 80:
        raise ValueError("文件名无效。")
    progress(0.)
    clips = _inputs(parts, frames, settings, cancel)
    backend = acceleration.resolve(settings.get("encoder", "auto"), cancel)
    if settings.get("_onEncoder"):
        settings["_onEncoder"](backend)
    short = 720 if str(settings.get("quality")) == "720" else 1080
    if settings.get("preview"):
        short = 360
    size = output_size(clips[0].ratio, settings.get("aspect", "16:9"), short)
    exports = Path(exports).resolve()
    exports.mkdir(parents=True, exist_ok=True)
    part = exports / f".{uuid4().hex}.part"
    try:
        with TemporaryDirectory(dir=exports, prefix=".montage-") as tmp:
            work = Path(tmp)
            import studio_plus
            from studio_jobs import Blocks
            cache = Blocks(settings.get("_blocks"))
            clips = studio_plus.prepare(clips, settings, work, size, cancel)
            sizes = _prepare_text(work, settings, size)
            # Keep every pass (including the last one) within the same decoder
            # and command-line budget. Only overlapping joins need extra passes.
            levels, boundaries = 1, overlaps
            while len(boundaries) >= _BATCH:
                levels += 1
                boundaries = boundaries[_BATCH-1::_BATCH]
                if not any(boundaries):
                    break
            # When the last pass only mixes audio, encode each block once at
            # delivery quality. Any overlays or overlapping joins still render.
            direct = (levels > 1 and not any(boundaries) and not sizes
                      and not settings["keyframes"] and not settings["captions"]
                      and settings.get("overlays", []) == [])
            signatures = set()
            share = .93 / (levels - 1) if direct else .99 / levels
            start = 0.
            for level in range(levels - 1):
                # PCM between batches avoids AAC encoder delay at the joins.
                batches = []
                stage_frames = sum(c.frames for c in clips)
                for i in range(0, len(clips), _BATCH):
                    group = clips[i:i+_BATCH]
                    joins = overlaps[i:i+len(group)-1]
                    path = work / f"block{level}_{i}.mov"
                    weight = share * sum(c.frames for c in group) / stage_frames
                    measures = signatures if direct and level == levels - 2 else None
                    saved = cache.target(group, joins, size, fit, settings, backend, measures is not None) if not level else None
                    acceleration.check_cancel(cancel)
                    length = sum(c.frames for c in group) - sum(joins)
                    if cache.recover(saved, path, length, measures, _block_signature):
                        progress(start + weight)
                    else:
                        backend = _render(work, group, joins, size, fit, settings, {}, path,
                                          lambda p: progress(start + weight*p), False, backend, cancel,
                                          signatures=measures)
                        cache.remember(saved, path)
                    if level:
                        for block in group:
                            Path(block.path).unlink()
                    batches.append(_Part(str(path), 0, length, 0, size[0] / size[1],
                                         transition=group[0].transition))
                    start += weight
                clips = batches
                overlaps = overlaps[_BATCH-1::_BATCH]
            direct = direct and len(signatures) == 1 and None not in signatures
            if direct or len(clips) > _BATCH:
                # A cut-only boundary can be streamed by one decoder. Only
                # our own safe block basenames ever enter this local list.
                sequence = work / "blocks.ffconcat"
                sequence.write_text("".join(
                    f"file {Path(c.path).name}\nduration {c.frames / _FPS:.9f}\n" for c in clips
                ), encoding="ascii")
                clips = [_Part(str(sequence), 0, sum(c.frames for c in clips), 0,
                               size[0] / size[1], sequence=True)]
                overlaps = []
            # Re-encoding after a mux failure must not rewind progress.
            highest = start

            def report(value):
                nonlocal highest
                point = start + (.99-start)*value
                if point > highest:
                    highest = point
                    progress(point)

            if direct:
                try:
                    _render(work, clips, overlaps, size, fit, settings, sizes, part,
                            report, True, backend, cancel, copy_video=True)
                except (acceleration.EncodingError, av.error.FFmpegError):
                    acceleration.check_cancel(cancel)
                    direct = False
            if not direct:
                _render(work, clips, overlaps, size, fit, settings, sizes, part,
                        report, True, backend, cancel)
        acceleration.check_cancel(cancel)
        output = _publish_export(part, name)
        cache.done()
        progress(1.)
        return output
    finally:
        part.unlink(missing_ok=True)
