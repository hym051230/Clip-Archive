"""On-demand visual matches for local recordings. Results are review hints only."""

from __future__ import annotations

import heapq
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import av
import cv2
import numpy as np

from hudlayout import active_rect, luma_plane


_VERSION = 2
_LIMIT = 300
_SAMPLES = 32
_FRAME = np.dtype([("at", "<f4"), ("features", "i1", (64,))])


def _features(frame):
    """Keep low-frequency scene changes, avoiding letterboxes and most HUD elements."""
    image = luma_plane(frame)
    if image is None:
        image = frame.to_ndarray(format="gray")
    x, y, right, bottom = active_rect(image)
    dx, dy = (right-x)//8, (bottom-y)//6
    area = image[y+dy:bottom-dy, x+dx:right-dx]
    if not area.size:
        return None
    thumb = cv2.resize(area, (16, 16), interpolation=cv2.INTER_AREA)
    if thumb.std() < 7:
        return None
    coeff = cv2.dct(thumb.astype(np.float32))[:8, :8].ravel() / 4
    coeff[0] = thumb.mean() - 128
    return np.rint(coeff).clip(-127, 127).astype(np.int8)


def _read(clip, checkpoint):
    # Query sparse keyframes for longer recordings, then fall back to a
    # bounded sequential pass for short clips and videos with a very long GOP.
    duration = clip["duration"]
    points = []
    with av.open(clip["path"], options={"protocol_whitelist": "file"}) as src:
        video = next(iter(src.streams.video), None)
        if not video or not video.time_base:
            raise ValueError
        codec = video.codec_context
        codec.thread_count = 1
        start = video.start_time or 0
        if duration > 12:
            codec.skip_frame = "NONKEY"
            last = -1
            for i in range(_SAMPLES):
                checkpoint()
                pos = start + int(i * duration / _SAMPLES / video.time_base)
                src.seek(pos, stream=video)
                frame = next(src.decode(video), None)
                if frame is None or frame.pts is None:
                    continue
                at = float((frame.pts-start) * video.time_base)
                if at < last+.2 or at < 0 or at >= duration:
                    continue
                last = at
                features = _features(frame)
                if features is not None:
                    points.append((at, features))
            if len(points) >= 5 or duration > 90:
                if 5 <= len(points) <= 20 and duration <= 90:
                    _supplement(src, video, start, duration, points, checkpoint)
                return np.array(points, dtype=_FRAME)
            src.seek(start, stream=video)
            points.clear()
        codec.skip_frame = "NONREF"
        step = min(.25 if duration <= 8 else .5, duration / 6)
        target = 0.
        for n, frame in enumerate(src.decode(video)):
            if n % 12 == 0:
                checkpoint()
            if frame.pts is None:
                continue
            at = float((frame.pts-start) * video.time_base)
            if at >= min(duration, step * _SAMPLES):
                break
            if at < 0 or at + .001 < target:
                continue
            target = (int((at + .001)/step)+1)*step
            features = _features(frame)
            if features is not None:
                points.append((at, features))
            if len(points) == _SAMPLES:
                break
    return np.array(points, dtype=_FRAME)


def _supplement(src, video, start, duration, points, checkpoint):
    """Use spare sample slots to cover cuts that start between keyframes."""
    # Bound extra decoding to four short bursts, even on recordings with
    # unusually large GOPs. A subset of the slots is enough for a sparse grid.
    anchors = [points[round((len(points)-1)*fraction)][0] for fraction in (.1, .35, .65, .9)]
    count = (_SAMPLES-len(points)) // len(anchors)
    times = (.17, .33, .5, .667) if count >= 4 else (.17, .33, .667)
    video.codec_context.skip_frame = "NONREF"
    for anchor in anchors:
        checkpoint()
        src.seek(start + round(anchor / video.time_base), stream=video)
        j = 0
        for i, frame in enumerate(src.decode(video)):
            if i >= 96:
                break
            if i % 12 == 0:
                checkpoint()
            if frame.pts is None:
                continue
            at = float((frame.pts-start)*video.time_base)
            if at >= min(duration, anchor+.8):
                break
            if at + .001 < anchor+times[j]:
                continue
            if all(abs(at-t) > .10 for t, _ in points):
                features = _features(frame)
                if features is not None:
                    points.append((at, features))
            j += 1
            if j == len(times):
                break
    points.sort(key=lambda item: item[0])


def _bands(frames):
    # Five disjoint bands interleave low and high spatial frequencies. Vote
    # once per frame for each candidate even if several bands match.
    signs = frames["features"][:, 1:61] > 0
    bits = np.packbits(signs.reshape(-1, 12, 5), axis=1)
    keys = (bits[:, 0].astype(np.uint32) << 4) | (bits[:, 1] >> 4)
    return (keys + np.arange(5) * 4096).tolist()


def _changing(features):
    # One transition between two still screens is weak evidence, even if the
    # static portions line up. Measure change in the spatial components only.
    movement = np.diff(features.astype(np.float32), axis=0)
    return np.count_nonzero(np.linalg.norm(movement, axis=1) > 12) >= 2


def _align(a, b):
    """Require ordered matches with one consistent time offset and shared motion."""
    x, y = (f["features"].astype(np.float32) for f in (a, b))
    xt, yt = a["at"], b["at"]
    # First identify plausible anchors. Compare structure independently of
    # average light level to tolerate changes in video range on re-encoding.
    u, v = x[:, 1:], y[:, 1:]
    denom = np.linalg.norm(u, axis=1)[:, None] * np.linalg.norm(v, axis=1)
    similarity = (u @ v.T) / np.maximum(denom, 1)
    compatible = (similarity >= .90) & (abs(x[:, :1] - y[:, 0]) < 30)
    ix, iy = np.where(compatible)
    if len(ix) < 3:
        return None
    lags = xt[ix] - yt[iy]
    # Restrict offset voting to nearest neighbors. Repeated backgrounds
    # otherwise swamp the votes from the matching action.
    anchors = (similarity.argmax(axis=1)[ix] == iy) | (similarity.argmax(axis=0)[iy] == ix)
    votes = Counter(np.rint(lags[anchors] * 5).astype(int))
    span = min(xt[-1]-xt[0], yt[-1]-yt[0])
    if span < .55:
        return None
    # Keyframe grids can be incommensurate. For instance a two-second
    # cadence meets a three-second cadence only once every six seconds.
    offsets = xt[:, None] - yt
    best = None
    for lag, count in votes.most_common(8):
        if count < 2:
            break
        offset = np.median(lags[anchors & (abs(lags-lag/5) <= .11)])
        # Each sample can vote once. Mutual nearest timestamps are ordered
        # and avoid counting adjacent burst samples as independent matches.
        delta = abs(offsets - offset)
        left = np.arange(len(a))
        right = delta.argmin(axis=1)
        available = (delta[left, right] < .16) & (delta.argmin(axis=0)[right] == left)
        aligned = available & compatible[left, right]
        n = int(aligned.sum())
        if n < max(3, available.sum() * .65):
            continue
        left, right = left[aligned], right[aligned]
        if xt[left[-1]] - xt[left[0]] < max(.55, span * .5):
            continue
        # Reject static menus, a shared HUD or a fixed background with
        # unrelated action by correlating only the changes within the sequence.
        p, q = u[left], v[right]
        if not _changing(p) or not _changing(q):
            continue
        p -= p.mean(axis=0)
        q -= q.mean(axis=0)
        energy = np.linalg.norm(p) * np.linalg.norm(q)
        if energy < n * 9**2:
            continue
        motion = float((p * q).sum() / energy)
        if motion < (.85 if n < 7 else .65):
            continue
        shape = float(similarity[left, right].mean())
        score = min(99, round(100 * (.68 * shape + .32 * motion)))
        i, j = left[n // 2], right[n // 2]
        result = (score, n, round(float(xt[i]), 3), round(float(yt[j]), 3))
        if best is None or result > best:
            best = result
    return best


def _fingerprint(cache, clip, checkpoint):
    path = Path(clip["path"])
    version = (clip["modified"], clip["size"])
    info = path.stat()
    if version != (info.st_mtime_ns, info.st_size) or not 1 <= clip["duration"] <= 86400:
        raise ValueError
    key = (clip["id"], *version, _VERSION)
    saved = cache.execute("SELECT samples FROM features WHERE id=? AND modified=? AND size=? AND version=?",
                          key).fetchone()
    if saved and len(saved[0]) <= _FRAME.itemsize*_SAMPLES and len(saved[0]) % _FRAME.itemsize == 0:
        return np.frombuffer(saved[0], dtype=_FRAME), True
    frames = _read(clip, checkpoint)
    info = path.stat()
    if version != (info.st_mtime_ns, info.st_size):
        raise ValueError
    with cache:
        cache.execute("INSERT OR REPLACE INTO features VALUES(?,?,?,?,?)", (*key, frames.tobytes()))
    return frames, False


def find(archive, data_dir: Path, progress, checkpoint, ids=None):
    """Match within each game. Cache each completed recording before moving on."""
    if ids is not None:
        if not isinstance(ids, list) or any(not isinstance(k, str) or not re.fullmatch("[0-9a-f]{24}", k)
                                            for k in ids):
            raise ValueError("请先选择录像。")
        ids = set(ids)
    with closing(archive._connect()) as db:
        clips = [row for row in db.execute("""SELECT id,path,game,modified,size,duration,digest FROM clips
                  WHERE active=1 ORDER BY modified DESC, id""") if ids is None or row["id"] in ids]
    total = len(clips)
    progress(0, total)
    cached = skipped = found = 0
    postings, fingerprints, top = {}, {}, []
    with closing(sqlite3.connect(Path(data_dir)/"similarity.sqlite3", timeout=10)) as cache:
        cache.execute("PRAGMA journal_mode=WAL")
        cache.execute("PRAGMA synchronous=NORMAL")
        cache.execute("""CREATE TABLE IF NOT EXISTS features (
            id TEXT PRIMARY KEY, modified INTEGER, size INTEGER, version INTEGER, samples BLOB)""")
        if ids is None:
            live = {c["id"] for c in clips}
            obsolete = [row for row in cache.execute("SELECT id FROM features") if row[0] not in live]
            with cache:
                cache.executemany("DELETE FROM features WHERE id=?", obsolete)
        for pos, clip in enumerate(clips):
            checkpoint()
            try:
                frames, hit = _fingerprint(cache, clip, checkpoint)
            except (OSError, ValueError, av.error.FFmpegError, cv2.error):
                skipped += 1
                progress(pos+1, total)
                continue
            cached += hit
            if len(frames) >= 3 and _changing(frames["features"][:, 1:]):
                index = postings.setdefault(clip["game"], {})
                counts, keys = Counter(), set()
                for row in _bands(frames):
                    keys.update(row)
                    votes = set()
                    for key in row:
                        bucket = index.get(key, ())
                        if len(bucket) < 48:
                            votes.update(bucket)
                    counts.update(votes)
                for i, count in counts.most_common(32):
                    if count < 2:
                        break
                    other = clips[i]
                    if clip["digest"] and clip["digest"] == other["digest"]:
                        continue
                    checkpoint()
                    match = _align(fingerprints[i], frames)
                    if match:
                        found += 1
                        score, n, at_a, at_b = match
                        item = (score, n, other["id"], clip["id"], at_a, at_b)
                        if len(top) < _LIMIT:
                            heapq.heappush(top, item)
                        else:
                            heapq.heappushpop(top, item)
                fingerprints[pos] = frames
                for key in keys:
                    bucket = index.setdefault(key, [])
                    # Stop indexing common backdrops to keep candidate search bounded.
                    if len(bucket) < 48:
                        bucket.append(pos)
            progress(pos+1, total)
    pairs = [dict(a=a, b=b, score=score, matches=n, atA=at_a, atB=at_b)
             for score, n, a, b, at_a, at_b in sorted(top, reverse=True)]
    return dict(pairs=pairs, processed=total-skipped, skipped=skipped,
                cached=cached, truncated=found > _LIMIT)
