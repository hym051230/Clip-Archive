"""Short, aligned local audio previews for the single-clip editor."""

import base64
import subprocess
import threading

RATE = 24_000
MAX_SECONDS = 8
_workers = threading.BoundedSemaphore(2)

# The FFT filter delays audio by two 12.5 ms hops at 48 kHz. Feed it the
# tail, then discard that latency before joining a mic with the game track.
STEREO = "aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo"
DENOISE = ("highpass=f=85,apad=pad_len=1200,afftdn=nf=-45:nr=12:tn=1:gs=4,"
           "atrim=start_sample=1200,asetpts=PTS-STARTPTS")


def preview(clip, body, *, paused=False):
    """Return one bounded PCM16 stereo excerpt, never a path or a cached file."""
    from media import _command, _HIDDEN

    if paused:
        raise ValueError("游戏运行中，音轨试听已暂停。")
    if (not isinstance(body, dict) or body.keys() - {"id", "track", "start", "seconds", "denoise"}
            or body.get("id") != clip["id"]):
        raise ValueError("音轨试听参数无效。")
    track = body.get("track")
    start = body.get("start")
    seconds = body.get("seconds")
    denoise = body.get("denoise", False)
    duration = clip.get("duration") or 0
    if (type(track) is not int or not 0 <= track < 12 or type(denoise) is not bool
            or type(start) not in (int, float) or not 0 <= start < duration
            or type(seconds) not in (int, float) or not 0 < seconds <= MAX_SECONDS):
        raise ValueError("音轨试听参数无效。")
    frames = round(min(seconds, duration - start) * RATE)
    if not frames:
        raise ValueError("音轨试听参数无效。")

    filters = STEREO + ("," + DENOISE if denoise else "")
    filters += f",aresample={RATE},apad=whole_len={frames},atrim=end_sample={frames}"
    length = f"{frames / RATE:.8f}"
    command = _command() + [
        "-ss", f"{start:.6f}", "-t", length, "-threads", "2", "-i", clip["path"],
        "-vn", "-sn", "-dn", "-map", f"0:a:{track}", "-af", filters,
        "-t", length, "-ac", "2", "-ar", str(RATE), "-f", "s16le", "pipe:1",
    ]
    if not _workers.acquire(timeout=2):
        raise ValueError("音轨试听繁忙，请稍后重试。")
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=12, creationflags=_HIDDEN)
    except (subprocess.TimeoutExpired, OSError):
        raise ValueError("无法试听该音轨。") from None
    finally:
        _workers.release()
    if result.returncode or len(result.stdout) != frames * 4:
        raise ValueError("无法试听该音轨。")
    return dict(track=track, rate=RATE, frames=frames,
                pcm=base64.b64encode(result.stdout).decode("ascii"))
