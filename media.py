"""Local thumbnail and MP4 export operations. Source recordings are read-only."""

from datetime import datetime
from functools import lru_cache
import hashlib
from itertools import count
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
from typing import Callable, Optional
import unicodedata
from uuid import uuid4

import av
import imageio_ffmpeg
import numpy as np

import acceleration
import archive
from audio_profiles import AudioProfiles
from audition import DENOISE, STEREO
from recorders import Recorders


_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LIMITS = (10, 25, 50, 100, 500)


def _name_label(value):
    """Keep readable metadata, never paths, control characters or emojis."""
    if not isinstance(value, str) or value.strip().casefold() in {
        "unknown", "none", "null", "n/a", "未知", "未识别", "未知角色", "未知段位",
    }:
        return ""
    text = unicodedata.normalize("NFC", value)
    text = re.sub(r"[^\w'’-]+|_+", " ", text)
    return " ".join(text.split())[:24].strip(" -'’")


def export_stem(clip: dict) -> str:
    """Build a deterministic display name from the recording and selected cut."""
    game = clip.get("game")
    parts = [{"apex": "Apex", "r6": "R6"}.get(game, "Clip")]
    # Explicit None means that the selected interval's kill count is unknown.
    kills = clip.get("export_kills", clip.get("kills"))
    if type(kills) is int and 0 <= kills <= 999:
        parts.append(f"{kills}K")
    parts.append(_name_label(clip.get("character")))
    if game == "apex":
        parts.append(_name_label(clip.get("rank")))
    stamp = archive.recording_time(clip["path"]) if clip.get("path") else None
    mtime = clip.get("mtime")
    if not stamp and type(mtime) in (int, float) and mtime > 0:
        try:
            stamp = datetime.fromtimestamp(mtime)
        except (ValueError, OverflowError, OSError):
            pass
    if stamp:
        parts.append(stamp.date().isoformat())
    return "-".join(part for part in parts if part)


def _publish_export(temporary: Path, stem: str) -> Path:
    """Publish a complete MP4 exclusively, including across concurrent exports."""
    for number in count(1):
        suffix = "" if number == 1 else f" ({number})"
        target = temporary.with_name(f"{stem}{suffix}.mp4")
        try:
            if os.name == "nt":
                temporary.rename(target)  # Windows rejects an existing destination.
            else:
                # POSIX rename would silently replace an existing file. The
                # caller unlinks the temporary name in its finally block.
                os.link(temporary, target)
            return target
        except FileExistsError:
            continue


def _command(loglevel="error"):
    return [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-nostats",
        "-loglevel", loglevel, "-protocol_whitelist", "file", "-filter_threads", "2",
    ]


@lru_cache(maxsize=256)
def _audio_tracks(path: str, mtime: float, size: int) -> tuple:
    # Avoid launching an FFmpeg process for each new recording. Keep only
    # small display labels in the cache, never open streams or device names.
    try:
        with av.open(path, options={"protocol_whitelist": "file"}) as container:
            tracks = []
            for number, stream in enumerate(container.streams.audio, 1):
                codec = stream.codec_context
                label = f"音轨 {number} · {codec.name.upper()}"
                rate = codec.bit_rate
                tracks.append(f"{label} · {rate // 1000} kb/s" if rate else label)
            return tuple(tracks)
    except (av.error.FFmpegError, OSError, ValueError, AttributeError, TypeError, OverflowError):
        pass
    # imageio-ffmpeg ships FFmpeg without ffprobe. Input inspection prints the
    # stream list on stderr and exits nonzero because no output was requested.
    report = subprocess.run(
        _command("info") + ["-i", path], stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, creationflags=_HIDDEN, timeout=20,
    ).stderr.decode("utf-8", "replace")
    tracks = []
    for stream in re.findall(r"^\s*Stream #0:\d+[^\n]*?: Audio: (.+)", report, re.M):
        label = f"音轨 {len(tracks) + 1} · {stream.split()[0].upper()}"
        rate = re.search(r"\b\d+ kb/s", stream)
        tracks.append(f"{label} · {rate.group()}" if rate else label)
    return tuple(tracks)


def _audio_role(stream):
    # Convert the handful of known stream tags to generic labels. Device names
    # and arbitrary metadata may contain a player's real name.
    tags = " ".join(stream.metadata.get(k, "") for k in ("handler_name", "title")).casefold()
    mic = bool(re.search(r"\b(?:mic|micphone|microphone|voice|chat|discord|communications)\b|麦克风|语音", tags))
    game = bool(re.search(r"\b(?:game|gameplay|gameaudio)\b|游戏", tags))
    system = bool(re.search(r"\b(?:system|desktop|speakers|headphones)\b|系统|桌面", tags))
    if re.search(r"\b(?:mix|mixed|master|all audio|combined)\b|混音", tags) or (mic and (game or system)):
        return "混音"
    return "麦克风 / 语音" if mic else "游戏" if game else "系统声音" if system else ""


def _sample_audio(container, streams, duration):
    """Compare up to three short windows, aligned by timestamps across tracks."""
    if not 0 < duration <= 86400 or not 1 <= len(streams) <= 12:
        return None
    rate = 12000
    length = min(duration, 1.25)
    offsets = [0.] if duration <= 4 else [(duration - length) * f for f in (.15, .5, .85)]
    width = int(rate * length)
    samples = np.zeros((len(streams), 2, width * len(offsets)), dtype=np.float32)
    start = (container.start_time or 0) / av.time_base
    index = {s.index: i for i, s in enumerate(streams)}
    deadline = time.monotonic() + 1.5
    for window, offset in enumerate(offsets):
        t = start + offset
        container.seek(int(t / streams[0].time_base), stream=streams[0])
        converters = [av.AudioResampler(format="fltp", layout="stereo", rate=rate) for _ in streams]
        for count, packet in enumerate(container.demux(streams)):
            if count >= 1800 or time.monotonic() > deadline:
                return None
            if packet.pts is not None and float(packet.pts * packet.time_base) > t + length + .15:
                break
            i = index[packet.stream.index]
            for raw in packet.decode():
                for frame in converters[i].resample(raw):
                    if frame.time is None:
                        continue
                    pos = round((frame.time - t) * rate)
                    lo, hi = max(0, pos), min(width, pos + frame.samples)
                    if hi > lo:
                        base = window * width
                        samples[i, :, base + lo:base + hi] = frame.to_ndarray()[:, lo-pos:hi-pos]
    return samples


@lru_cache(maxsize=256)
def _audio_hints(path, mtime, size, duration, source, count):
    # Cache classifications only. PCM and the raw metadata never leave this call.
    roles = [""] * count
    silent = set()
    try:
        with av.open(path, options={"protocol_whitelist": "file"}) as container:
            streams = list(container.streams.audio)
            if count == len(streams) and count:
                roles = [_audio_role(s) for s in streams]
                if source == "NVIDIA" and count == 2 and "麦克风 / 语音" in roles:
                    # A labelled mic track may be first after remuxing.
                    other = 1 - roles.index("麦克风 / 语音")
                    roles[other] = roles[other] or "疑似游戏"
                samples = _sample_audio(container, streams, duration)
                if samples is not None and samples.shape[-1]:
                    levels = np.sqrt(np.mean(samples**2, axis=(1, 2)))
                    silent = {i for i, rms in enumerate(levels) if rms < .0003}
                    if source == "NVIDIA" and count == 2 and not any(roles) and not silent:
                        # Two unlabelled stems: accept only a clear stereo vs.
                        # dual-mono pair. Do not use volume or index as proof.
                        side = np.std(samples[:, 0] - samples[:, 1], axis=1) / levels
                        stereo = int(np.argmax(side))
                        if side[stereo] > .12 and side[1-stereo] < .04:
                            roles[stereo], roles[1-stereo] = "疑似游戏", "疑似语音"
                    if source == "Medal" and count >= 3 and not roles[0] and 0 not in silent:
                        # A true stereo component correlated with the first
                        # track is a possible game stem. Reject ambiguous ties.
                        corr = np.mean(samples * samples[0], axis=(1, 2)) / np.maximum(levels * levels[0], 1e-12)
                        side = np.std(samples[:, 0] - samples[:, 1], axis=1) / np.maximum(levels, 1e-9)
                        candidates = [i for i in range(1, count) if i not in silent
                                      and corr[i] > .4 and side[i] > .12]
                        if len(candidates) == 1 and not roles[candidates[0]]:
                            roles[0] = "疑似混音"
                            roles[candidates[0]] = "疑似游戏"
                        for i in range(1, count):
                            if not roles[i] and i not in silent and side[i] < .04:
                                roles[i] = "疑似语音"
    except (av.error.FFmpegError, OSError, ValueError, IndexError, TypeError, OverflowError):
        # Optional probing must never prevent selecting a track by its index.
        pass
    candidates = [i for i, role in enumerate(roles) if role == "游戏" and i not in silent]
    if not candidates:
        candidates = [i for i, role in enumerate(roles) if role == "疑似游戏" and i not in silent]
    if source == "NVIDIA" and count == 2 and not candidates:
        # In particular, do not fall back to the first (mic) track merely
        # because a labelled game/system stem was quiet during sampling.
        candidates = [i for i, role in enumerate(roles) if role in ("游戏", "疑似游戏", "系统声音")
                      and (i not in silent or roles[1-i] == "麦克风 / 语音")]
    hints = []
    for i, role in enumerate(roles):
        if i in silent:
            role, reason = "采样近静音", "短时采样未听到明显声音，其他时段仍可能有声。"
        elif source == "NVIDIA" and role == "疑似游戏":
            reason = "NVIDIA 双音轨推测，可能仍含聊天声，请试听确认。"
        elif role == "疑似游戏":
            reason = "立体声与首轨混音高度相关，可能仍有语音，请试听确认。"
        elif role == "疑似混音":
            reason = "与其他音轨的信号重合，可能包含语音。"
        elif role == "疑似语音":
            reason = "左右声道几乎相同，可能是麦克风或聊天声。"
        elif role:
            reason = f"录制标签指向{role}，分享前请确认是否含语音。"
        else:
            role, reason = "未识别", "没有足够证据判断声源，请试听确认。"
        hints.append((role, reason, candidates == [i]))
    return tuple(hints)


def _medal_cover(video: Path) -> Optional[Path]:
    for folder in video.parents:
        if folder.name.casefold() == "clips" and folder.parent.name.casefold() == "medal":
            for suffix in (".jpg", ".thumbnail.jpg"):
                cover = folder.parent / "Thumbnails" / (video.stem + suffix)
                try:
                    with cover.open("rb") as file:
                        if file.read(3) == b"\xff\xd8\xff":
                            return cover
                except OSError:
                    continue
    return None


def probe_video(path):
    with av.open(path, options={"protocol_whitelist": "file"}) as source:
        if not source.streams.video:
            raise ValueError("选段缺少画面。")
        video = source.streams.video[0]
        video.codec_context.thread_count = 2
        frame = next(source.decode(video), None)
        if frame is None:
            raise ValueError("无法读取原片的首帧。")
        sar = float(video.sample_aspect_ratio or 1)
        ratio = frame.width * sar / frame.height
        rotation = getattr(frame, "rotation", None)
        if rotation is None:
            rotation = float(video.metadata.get("rotate", 0))
        if round(rotation) % 180 == 90:
            ratio = 1 / ratio
        if not .2 <= ratio <= 5:
            raise ValueError("此录像的显示比例不受支持。")
        return ratio, len(source.streams.audio)


def output_size(ratio, aspect, short):
    if aspect not in ("source", "4:3", "9:16", "16:9"):
        raise ValueError("请选择支持的画面比例。")
    ratio = {"4:3": 4/3, "9:16": 9/16, "16:9": 16/9}.get(aspect, ratio)
    long = 2 * round(short * 8 / 9)
    w, h = (long, short) if ratio >= 1 else (short, long)
    return _fit(w, h, ratio)


def _fit(w, h, ratio, cover=False):
    if (ratio > w/h) != cover:
        return w, max(2, 2 * round(w / ratio / 2))
    return max(2, 2 * round(h * ratio / 2)), h


def layout_filter(i, ratio, size, fit, focus="0.5"):
    """Square-pixel geometry after FFmpeg automatically rotates the source."""
    if fit == "stretch":
        return f"scale={size[0]}:{size[1]}:flags=bicubic,setsar=1"
    if fit in ("image", "hud"):
        from studio_plus import adapt
        return adapt(i, ratio, size, fit, focus)
    if fit not in ("blur", "contain", "cover"):
        raise ValueError("画面适配方式无效。")
    w, h = size
    fw, fh = _fit(w, h, ratio, cover=fit == "cover")
    front = f"scale={fw}:{fh}:flags=bicubic,setsar=1"
    if (fw, fh) == size:
        return front
    if fit == "cover":
        return f"{front},crop={w}:{h}"
    if fit == "contain":
        return f"{front},pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
    # Blur a small background instead of processing a full 1080p frame twice.
    sw, sh = max(2, w//8*2), max(2, h//8*2)
    bw, bh = _fit(sw, sh, ratio, cover=True)
    return (f"split[fg{i}][bg{i}];[bg{i}]scale={bw}:{bh},setsar=1,crop={sw}:{sh},"
            f"gblur=sigma=14:steps=2,eq=brightness=-0.12:saturation=0.8,scale={w}:{h}[back{i}];"
            f"[fg{i}]{front}[front{i}];[back{i}][front{i}]overlay=(W-w)/2:(H-h)/2:shortest=1")


def _filters(kbps: int, layout=None) -> tuple[str, str]:
    # Spend available bits on detail at lower rates and motion at higher rates.
    for threshold, width, height, fps in (
        (5500, 1920, 1080, 60), (3000, 1280, 720, 60), (1450, 1280, 720, 30),
        (750, 960, 540, 30), (350, 640, 360, 30), (0, 426, 240, 24),
    ):
        if kbps >= threshold:
            if layout:
                ratio, aspect, fit = layout
                size = output_size(ratio, aspect, height)
                return f"fps='min(source_fps,{fps})'", layout_filter(0, ratio, size, fit)
            return (
                f"fps='min(source_fps,{fps})'",
                f"scale='min(iw,{width})':'min(ih,{height})':"
                "force_original_aspect_ratio=decrease:force_divisible_by=2"
            )


def _sections(start, end, ranges):
    if ranges is None:
        return [(start, end)]
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 16:
        raise ValueError("每次可导出 1 至 16 段。")
    parts = []
    previous = start
    for item in ranges:
        if not isinstance(item, dict):
            raise ValueError("选段格式无效。")
        a, b = item.get("start"), item.get("end")
        if (type(a) not in (int, float) or type(b) not in (int, float)
                or not previous <= a < b <= end or b - a < .1 - 1e-8):
            raise ValueError("选段须在所选范围内依次排列、互不重叠，且每段至少 0.1 秒。")
        parts.append((a, b))
        previous = b
    return parts


def _mix_audio(filters, levels, source=0, prefix="", denoise_track=None):
    """Use only explicitly audible stems. Preserve per-track delays and levels."""
    stems = []
    for index, level in enumerate(levels):
        if not level:
            continue
        label = f"[{prefix}stem{index}]"
        chain = STEREO + ("," + DENOISE if index == denoise_track else "")
        filters.append(f"[{source}:a:{index}]{chain},volume={level / 100:.2f}{label}")
        stems.append(label)
    filters.append("".join(stems) + f"amix=inputs={len(stems)}:duration=longest:normalize=0,"
                   f"alimiter=limit=0.97:level=false:latency=true[{prefix}blend]")


def _joined_rate(path):
    # select/setpts discards the final frame duration from a constant-rate
    # stream. Tell the muxer its exact rational rate (e.g. 120000/1001),
    # but leave variable or ambiguous sources on the presentation clock.
    try:
        with av.open(path, options={"protocol_whitelist": "file"}) as source:
            stream = source.streams.video[0]
            rate = stream.average_rate
            if rate and 1 <= rate <= 1000 and rate == stream.base_rate:
                return ["-fps_mode", "cfr", "-r", f"{rate.numerator}/{rate.denominator}"]
    except (av.error.FFmpegError, OSError, ValueError, IndexError, OverflowError):
        pass
    return ["-fps_mode", "passthrough"]


def _inputs(path, parts, audio_stream, normalize, video, layout=None, *, mix=None,
            source_fps=False, denoise_track=None):
    """Decode the selected span once, regardless of the number of cuts."""
    origin = parts[0][0]
    args = ["-ss", f"{origin:.6f}", "-t", f"{parts[-1][1]-origin:.6f}", "-threads", "4", "-i", path]
    audio = audio_stream >= 0
    fps, scale = _filters(video, layout)
    # Leave source timestamps intact, including fractional and variable rates.
    # The ordinary mode still uses the size-aware 24/30/60 fps ceilings.
    if source_fps:
        fps = "null"
    filters = []
    if audio and mix is not None:
        _mix_audio(filters, mix, denoise_track=denoise_track)
    # Normalize the joined sound rather than pumping the level at every cut.
    loudness = "aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-2:LRA=9,aresample=48000"
    if len(parts) == 1:
        args += ["-map", "0:v:0", "-vf", f"{fps},{scale}"]
        if source_fps:
            args += ["-fps_mode", "passthrough"]
        if filters:
            if normalize:
                filters.append(f"[blend]{loudness}[sound]")
            args += ["-filter_complex_threads", "2", "-filter_complex", ";".join(filters),
                     "-map", "[sound]" if normalize else "[blend]"]
        elif audio:
            args += ["-map", f"0:a:{audio_stream}"]
            chain = [STEREO, DENOISE] if denoise_track is not None else []
            if normalize:
                chain.append(loudness)
            if chain:
                args += ["-af", ",".join(chain)]
        return args

    # Remove exact gap lengths on the presentation clock. Joining each cut's
    # rounded video duration with its audio would insert a little silence at
    # each seam and could trim the end of a long sequence.
    keep = "+".join(f"gte(t,{a-origin:.6f})*lt(t,{b-origin:.6f})" for a, b in parts)
    gaps = "+".join(f"gte(PTS,{round((a-origin)*1_000_000)})*{a-prev:.6f}"
                    for (_, prev), (a, _) in zip(parts, parts[1:]))
    filters.append(f"[0:v:0]{fps},select='{keep}',settb=AVTB,setpts='PTS-({gaps})/TB',{scale}[picture]")
    if audio:
        count = len(parts)
        source = "[blend]" if mix is not None else f"[0:a:{audio_stream}]aresample=48000:async=1:first_pts=0,"
        if mix is None and denoise_track is not None:
            source = f"[0:a:{audio_stream}]{STEREO},{DENOISE},"
        filters.append(f"{source}asplit={count}"
                       + "".join(f"[y{i}]" for i in range(count)))
        for i, (a, b) in enumerate(parts):
            boundary = f"start={a-origin:.6f}:end={b-origin:.6f}"
            filters.append(f"[y{i}]atrim={boundary},asetpts=PTS-STARTPTS[a{i}]")
        labels = "".join(f"[a{i}]" for i in range(count))
        filters.append(f"{labels}concat=n={count}:v=0:a=1" + (f",{loudness}" if normalize else "") + "[sound]")
    args += ["-filter_complex_threads", "2", "-filter_complex", ";".join(filters), "-map", "[picture]"]
    args += _joined_rate(path) if source_fps else ["-fps_mode", "passthrough"]
    if audio:
        args += ["-map", "[sound]"]
    return args


class Media:
    def __init__(self, data_dir: Path):
        self.audio_profiles = AudioProfiles(data_dir)
        self.recorders = Recorders(data_dir)
        self.images_paused = lambda: False
        self.cache = data_dir / "thumbnails"
        self.posters = data_dir / "posters"
        self.data_dir = data_dir
        self.exports = data_dir / "exports"
        for folder in (self.cache, self.posters, self.exports):
            folder.mkdir(parents=True, exist_ok=True)
        self._workers = threading.BoundedSemaphore(2)
        self._locks = [threading.Lock() for _ in range(32)]
        self._playback = _Playback()

    def playback(self, clip, *, paused=False):
        """Request or renew a local compatibility preview for the open player."""
        return self._playback.request(clip, paused)

    def playback_busy(self):
        return self._playback.busy()

    def compatible(self, clip):
        return self._playback.file(clip)

    def close(self):
        self._playback.close()

    @staticmethod
    def validate_export(mix, source_fps, audio_stream, denoise_track=None):
        if type(source_fps) is not bool:
            raise ValueError("原始帧率选项无效。")
        if mix is not None and (
                not isinstance(mix, list) or not 1 <= len(mix) <= 12 or
                type(audio_stream) is not int or not 0 <= audio_stream < len(mix) or
                any(type(level) is not int or not 0 <= level <= 150 for level in mix)):
            raise ValueError("多轨音量设置无效。")
        if denoise_track is not None and (
                type(denoise_track) is not int or not 0 <= denoise_track < 12
                or (mix is None and denoise_track != audio_stream)
                or (mix is not None and (denoise_track >= len(mix) or not mix[denoise_track]))):
            raise ValueError("请为降噪选择已启用的音轨。")

    def tracks(self, clip: dict) -> list[str]:
        return list(_audio_tracks(clip["path"], clip["mtime"], clip["size"]))

    def export_tracks(self, clip: dict, mode: str) -> list[dict]:
        """Probe roles only where they can change the chosen output streams."""
        info = Path(clip["path"]).stat()
        if info.st_size != clip["size"] or clip["mtime"] not in (info.st_mtime, info.st_mtime_ns / 1e9):
            raise ValueError("录像已更改，请重新扫描。")
        if mode == "mute":
            return []
        tracks = self.tracks(clip)
        # Auto always chooses stream zero on a one-track recording. Game-only
        # still needs positive role evidence even with a single stream.
        if mode == "game" or (mode == "auto" and len(tracks) > 1):
            return self.audio_options(clip)
        return [dict(index=i) for i in range(len(tracks))]

    def audio_options(self, clip: dict) -> list[dict]:
        tracks = self.tracks(clip)
        if not tracks:
            return []
        hints = _audio_hints(clip["path"], clip["mtime"], clip["size"],
                             clip.get("duration") or 0, clip.get("source"), len(tracks))
        return [{"index": i, "label": f"音轨 {i+1} · {role}", "role": role, "reason": reason,
                 "recommended": recommended} for i, (role, reason, recommended) in enumerate(hints)]

    def thumbnail(self, clip: dict) -> Path:
        source = Path(clip["path"])
        return _medal_cover(source) or self._frame(clip, poster=False)

    def poster(self, clip: dict) -> Path:
        """Full-detail featured frame near 40%, without using a small Medal preview."""
        return self._frame(clip, poster=True)

    def _frame(self, clip: dict, poster: bool) -> Path:
        source = Path(clip["path"])
        cache = self.posters if poster else self.cache
        width, quality = (1600, "2") if poster else (512, "4")
        version = (str(source), clip["mtime"], clip["size"])
        key = hashlib.blake2s(repr(version).encode(), digest_size=16).hexdigest()
        target = cache / f"{key}.jpg"
        # Coalesce simultaneous requests for one clip and publish only complete images.
        with self._locks[int(key[:2], 16) % len(self._locks)]:
            if target.is_file():
                return target
            temporary = cache / f"{uuid4().hex}.jpg"
            duration = clip.get("duration") or 0
            seek = duration * 0.4 if poster else min(10.0, duration * 0.3)
            with self._workers:
                if self.images_paused():
                    raise FileNotFoundError
                try:
                    for offset in ([seek, 0] if seek > 0 else [0]):
                        result = subprocess.run(
                            _command() + [
                                "-ss", str(offset), "-accurate_seek" if poster else "-noaccurate_seek",
                                "-threads", "4" if poster else "2",
                                "-i", str(source), "-map", "0:v:0", "-frames:v", "1",
                                "-vf", f"scale='min(iw,{width})':-2", "-q:v", quality, "-update", "1",
                                "-y", str(temporary),
                            ],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=_HIDDEN, timeout=20,
                        )
                        if not result.returncode and temporary.exists() and temporary.stat().st_size:
                            temporary.replace(target)
                            return target
                    raise RuntimeError("无法读取视频画面。")
                finally:
                    temporary.unlink(missing_ok=True)

    def export(
        self, clip: dict, start: float, end: Optional[float], limit_mb: int,
        progress: Callable[[float], None], audio_stream: int = 0,
        *, normalize: bool = False, ranges: Optional[list[dict]] = None,
        aspect: str = "source", fit: str = "blur",
        encoder: str = "auto", cancel=None, mix=None, source_fps: bool = False,
        denoise_track=None,
    ) -> Path:
        """Join selected intervals within [start, end). Stream -1 mutes the output."""
        acceleration.check_cancel(cancel)
        self.validate_export(mix, source_fps, audio_stream, denoise_track)
        if limit_mb not in _LIMITS:
            raise ValueError("请选择支持的文件大小上限。")
        duration = float(clip.get("duration") or 0)
        end = duration if end is None else end
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not 0 <= start < end <= 2**53 or end - start < .1 - 1e-8
                or (duration > 0 and end > duration + 0.1)):
            raise ValueError("请选择视频内至少 0.1 秒的片段。")
        parts = _sections(start, end, ranges)
        if type(normalize) is not bool:
            raise ValueError("响度参数无效。")
        if not Path(clip["path"]).is_file():
            raise FileNotFoundError("找不到原录像，请重新扫描。")
        if aspect not in ("source", "16:9", "9:16", "4:3") or fit not in ("blur", "cover", "contain", "stretch", "hud"):
            raise ValueError("请选择支持的画面比例和适配方式。")
        layout = None if aspect == "source" else (probe_video(clip["path"])[0], aspect, fit)
        tracks = self.tracks(clip) if audio_stream != -1 else []
        if type(audio_stream) is not int or not -1 <= audio_stream < max(1, len(tracks)):
            raise ValueError("所选音轨不存在。")
        if mix is not None:
            if len(mix) != len(tracks):
                raise ValueError("录像音轨已变化，请重新打开。")
            if not any(mix):
                tracks = []
        seconds = sum(b - a for a, b in parts)
        max_bytes = limit_mb * 1_000_000
        # Reserve space for MP4 tables, packet overhead and encoder variation.
        budget = int(max_bytes * 8 * 0.92 / seconds / 1000)
        audio = (128 if budget >= 1100 else 64) if tracks else 0
        video = min(12000, budget - audio)
        if video < 100:
            raise ValueError("当前时长下码率太低，请缩短片段或提高文件大小上限。")

        backend = acceleration.resolve(encoder, cancel)
        stem = export_stem(clip)
        recorder = self.recorders.get(clip.get("source"))
        destination = self.recorders.destination(clip.get("source")) if recorder["destination"] else self.exports
        temporary = destination / f".{uuid4().hex}.part"
        # Keep the requested bitrate. Only lower the dimensions chosen by _filters.
        scale_budget = min(video, 5499) if recorder["height"] == 720 else video
        progress(0.0)
        try:
            for attempt in range(2):
                command = _command() + ["-progress", "pipe:1"]
                command += _inputs(clip["path"], parts, audio_stream if audio else -1, normalize, min(scale_budget, video), layout,
                                   mix=mix, source_fps=source_fps, denoise_track=denoise_track)
                command += ["-t", f"{seconds:.6f}", "-map_metadata", "-1", "-map_metadata:s", "-1",
                            "-map_chapters", "-1"]
                if audio:
                    command += ["-c:a", "aac", "-ac", "2",
                                "-ar", "48000", "-b:a", f"{audio}k"]
                else:
                    command += ["-an"]

                def run(device, report):
                    args = command + acceleration.codec(device, kbps=video)
                    args += ["-movflags", "+faststart", "-f", "mp4", "-y", str(temporary)]
                    acceleration.encode(args, seconds, report, cancel=cancel)

                # If a hardware driver overshoots the requested budget, use
                # the measured size to tighten the software retry.
                acceleration.with_fallback(
                    "cpu" if attempt else backend, run,
                    lambda p: progress(0.92 + 0.07*p if attempt else 0.92*p), cancel,
                )
                actual = temporary.stat().st_size
                if 0 < actual <= max_bytes:
                    output = _publish_export(temporary, stem)
                    progress(1.0)
                    return output
                video = max(80, int(video * max_bytes / max(actual, 1) * 0.85))
            raise RuntimeError("导出仍超过大小限制，请缩短片段或提高文件大小上限。")
        finally:
            temporary.unlink(missing_ok=True)


class _Playback:
    """One leased, disposable H.264 proxy. Never store a copy in the library."""

    LIMIT = 384 * 1024 * 1024
    LEASE = 8

    def __init__(self):
        self.lock = threading.Lock()
        self.thread = self.directory = self.key = None
        self.stopped = False
        self.state = "idle"
        self.expires = 0.
        self.progress = 0.

    @staticmethod
    def _key(clip):
        return clip["path"], clip["mtime"], clip["size"]

    @staticmethod
    def _matches(key):
        path, mtime, size = key
        stat = Path(path).stat()
        return stat.st_size == size and abs(stat.st_mtime - mtime) < .001

    def busy(self):
        with self.lock:
            return self.state == "running"

    def _discard(self):
        if self.directory:
            self.directory.cleanup()
            self.directory = None

    def close(self):
        with self.lock:
            self.stopped = True
            worker = self.thread
        if worker:
            worker.join(timeout=5)
        with self.lock:
            self._discard()

    def file(self, clip):
        with self.lock:
            if (self.state == "ready" and self.directory and self.key == self._key(clip)
                    and self._matches(self.key)):
                return Path(self.directory.name) / "preview.mp4"
        raise FileNotFoundError

    def request(self, clip, paused):
        key = self._key(clip)
        seconds = clip.get("duration") or 0
        now = time.monotonic()
        with self.lock:
            if self.stopped or not 0 < seconds <= 7200:
                return dict(state="error", progress=0)
            if key == self.key and self.state == "ready":
                return dict(state="ready", progress=1)
            if paused:
                if self.state == "running":
                    self.expires = 0
                return dict(state="paused", progress=0)
            if self.state == "running" and (self.key != key or self.expires < now):
                return dict(state="busy", progress=0)
            if key == self.key and self.state == "error" and self.expires > now:
                return dict(state="error", progress=0)
            self.expires = now + self.LEASE
            if self.state != "running":
                self._discard()
                self.key = key
                self.progress = 0.
                self.state = "running"
                self.thread = threading.Thread(target=self._convert, args=(key, seconds),
                                               name="compatible-playback", daemon=True)
                self.thread.start()
            return dict(state="running", progress=self.progress)

    def _convert(self, key, seconds):
        directory = None
        state = "error"
        deadline = time.monotonic() + max(60, seconds * 3)

        def cancelled():
            with self.lock:
                now = time.monotonic()
                if now > deadline:
                    raise TimeoutError
                return self.stopped or self.expires < now

        def progress(value):
            with self.lock:
                self.progress = min(.99, value)

        try:
            if not self._matches(key):
                return
            directory = TemporaryDirectory(prefix="clip-playback-", ignore_cleanup_errors=True)
            target = Path(directory.name) / "preview.mp4"
            # Low-priority, two-thread decode and encode. Reserve disk headroom
            # for a complete file. No preview is exposed until it validates.
            usable = min(self.LIMIT, shutil.disk_usage(directory.name).free - 128 * 1024 * 1024)
            kbps = min(1550, int(usable * .88 * 8 / 1000 / seconds) - 96)
            if kbps < 250:
                return
            w, h = (960, 540) if kbps >= 850 else (640, 360)
            command = _command() + [
                "-progress", "pipe:1", "-threads", "2", "-i", key[0],
                "-t", f"{seconds:.6f}", "-map", "0:v:0", "-map", "0:a:0?",
                "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                "-vf", f"fps='min(source_fps,30)',scale='min(iw,{w})':'min(ih,{h})':"
                       "force_original_aspect_ratio=decrease:force_divisible_by=2:flags=bilinear",
                "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "24",
                "-maxrate", f"{kbps}k", "-bufsize", f"{kbps}k", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "96k",
                "-fs", str(usable), "-movflags", "+faststart", "-f", "mp4", str(target),
            ]
            acceleration.encode(command, seconds, progress, cancel=cancelled)
            if target.stat().st_size > usable or not self._matches(key):
                return
            with av.open(str(target), options={"protocol_whitelist": "file"}) as preview:
                stream = preview.streams.video[0]
                if (stream.codec_context.name != "h264" or not stream.duration
                        or float(stream.duration * stream.time_base) < seconds - .5):
                    return
            state = "ready"
        except InterruptedError:
            state = "idle"
        except (OSError, ValueError, IndexError, RuntimeError, av.error.FFmpegError):
            pass
        finally:
            with self.lock:
                if self.stopped:
                    state = "idle"
                if state == "ready":
                    self.directory = directory
                elif directory:
                    directory.cleanup()
                self.state = state
