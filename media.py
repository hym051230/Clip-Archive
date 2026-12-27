"""Local thumbnail and MP4 export operations. Source recordings are read-only."""

from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
import subprocess
import threading
from typing import Callable, Optional
from uuid import uuid4

import imageio_ffmpeg


_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LIMITS = (10, 25, 50, 100, 500)


def _command(loglevel="error"):
    return [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-nostats",
        "-loglevel", loglevel, "-protocol_whitelist", "file", "-filter_threads", "2",
    ]


@lru_cache(maxsize=256)
def _audio_tracks(path: str, mtime: float, size: int) -> tuple:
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


def _filters(kbps: int) -> str:
    # Spend available bits on detail at lower rates and motion at higher rates.
    for threshold, width, height, fps in (
        (5500, 1920, 1080, 60), (3000, 1280, 720, 60), (1450, 1280, 720, 30),
        (750, 960, 540, 30), (350, 640, 360, 30), (0, 426, 240, 24),
    ):
        if kbps >= threshold:
            return (
                f"fps='min(source_fps,{fps})',"
                f"scale='min(iw,{width})':'min(ih,{height})':"
                "force_original_aspect_ratio=decrease:force_divisible_by=2"
            )


def _encode(command: list, seconds: float, progress: Callable[[float], None]):
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=_HIDDEN,
    ) as process:
        frames = 0
        try:
            for line in process.stdout:
                key, _, value = line.strip().partition(b"=")
                if key == b"frame" and value.isdigit():
                    frames = int(value)
                if key == b"out_time_us" and value.isdigit():
                    progress(min(1.0, int(value) / 1_000_000 / seconds))
        except BaseException:
            process.kill()
            raise
        if process.wait() or not frames:
            raise RuntimeError("转码失败，请检查源视频、截取范围及剩余磁盘空间。")


class Media:
    def __init__(self, data_dir: Path):
        self.cache = data_dir / "thumbnails"
        self.posters = data_dir / "posters"
        self.exports = data_dir / "exports"
        for folder in (self.cache, self.posters, self.exports):
            folder.mkdir(parents=True, exist_ok=True)
        self._workers = threading.BoundedSemaphore(2)
        self._locks = [threading.Lock() for _ in range(32)]

    def tracks(self, clip: dict) -> list[str]:
        return list(_audio_tracks(clip["path"], clip["mtime"], clip["size"]))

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
    ) -> Path:
        """Trim to [start, end) seconds. Audio streams are zero-based, -1 mutes."""
        if limit_mb not in _LIMITS:
            raise ValueError("请选择支持的文件大小上限。")
        duration = float(clip.get("duration") or 0)
        end = duration if end is None else end
        if (not math.isfinite(start) or not math.isfinite(end) or start < 0
                or end - start < 0.1 or (duration > 0 and end > duration + 0.1)):
            raise ValueError("请选择视频内至少 0.1 秒的片段。")
        if not Path(clip["path"]).is_file():
            raise FileNotFoundError("找不到原录像，请重新扫描。")
        tracks = self.tracks(clip) if audio_stream != -1 else []
        if not isinstance(audio_stream, int) or not -1 <= audio_stream < max(1, len(tracks)):
            raise ValueError("所选音轨不存在。")
        seconds = end - start
        max_bytes = limit_mb * 1_000_000
        # Reserve space for MP4 tables, packet overhead and encoder variation.
        budget = int(max_bytes * 8 * 0.92 / seconds / 1000)
        audio = (128 if budget >= 1100 else 64) if tracks else 0
        video = min(12000, budget - audio)
        if video < 100:
            raise ValueError("当前时长下码率太低，请缩短片段或提高文件大小上限。")

        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", clip.get("title", ""))[:60].strip(" .")
        prefix = "R6" if clip.get("game") == "r6" else "Apex"
        token = uuid4().hex
        output = self.exports / f"{prefix}-{title or 'Clip'}-{token[:12]}.mp4"
        temporary = self.exports / f".{token}.part"
        progress(0.0)
        try:
            for attempt in range(2):
                command = _command() + [
                    "-progress", "pipe:1", "-ss", str(start), "-threads", "4", "-i", clip["path"],
                    "-t", str(seconds), "-map", "0:v:0", "-map_metadata", "-1", "-map_chapters", "-1",
                    "-vf", _filters(video), "-c:v", "libx264", "-preset", "veryfast",
                    "-threads", "6", "-pix_fmt", "yuv420p", "-crf", "19",
                    "-maxrate", f"{video}k", "-bufsize", f"{video}k",
                ]
                if audio:
                    command += ["-map", f"0:a:{audio_stream}", "-c:a", "aac", "-ac", "2",
                                "-ar", "48000", "-b:a", f"{audio}k"]
                else:
                    command += ["-an"]
                command += ["-movflags", "+faststart", "-f", "mp4", "-y", str(temporary)]
                _encode(command, seconds, lambda p: progress(0.92 + 0.07*p if attempt else 0.92*p))
                actual = temporary.stat().st_size
                if 0 < actual <= max_bytes:
                    temporary.replace(output)
                    progress(1.0)
                    return output
                video = max(80, int(video * max_bytes / max(actual, 1) * 0.85))
            raise RuntimeError("导出仍超过大小限制，请缩短片段或提高文件大小上限。")
        finally:
            temporary.unlink(missing_ok=True)
