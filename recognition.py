"""Compare fixed HUD regions against labeled recordings on this machine.

No model downloads, OCR dictionary, or class-specific assets. Scores are visual
similarities, not probabilities. Unsupported HUD layouts can yield no result.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import logging
import sqlite3
from pathlib import Path
import subprocess
from typing import Callable
from uuid import uuid4
from zipfile import BadZipFile

import av
import cv2
import imageio_ffmpeg
import numpy as np
from hudlayout import FIT_FILTER, HudNormalizer


_FIELDS = ("character", "map")
# Desired clips per class, plus a hard bound in case of many one-off labels.
_BUDGET = {"apex": (4, 13, 88), "r6": (3, 9, 172)}
_CACHE_VERSION = "hud-v2"


def _label(clip, field):
    if field in (clip.get("vision") or {}):
        return ""
    value = clip.get(field)
    return value.strip() if isinstance(value, str) else ""


def _references(clips, priority=()):
    """Stratify each game. A selected clip can provide both labels."""
    for game, (operators, maps, maximum) in _BUDGET.items():
        pools = {field: defaultdict(list) for field in _FIELDS}
        seen = set()
        for clip in sorted(clips, key=lambda c: (c["id"] not in priority, c["id"])):
            if clip["game"] != game or clip.get("duration", 0) < 2:
                continue
            group = clip.get("duplicate") or clip["id"]
            labels = [_label(clip, field) for field in _FIELDS]
            if group in seen or not any(labels):
                continue
            seen.add(group)
            for field, label in zip(_FIELDS, labels):
                if label:
                    pools[field][label].append(clip)
        counts = Counter()
        selected = set()
        for field, target in zip(_FIELDS, (operators, maps)):
            groups = sorted(pools[field].items(), key=lambda item: (item[1][0]["id"] not in priority, -len(item[1])))
            for n in range(1, target + 1):
                for label, pool in groups:
                    if counts[field, label] >= n or len(selected) >= maximum:
                        continue
                    clip = next((c for c in pool if c["id"] not in selected), None)
                    if clip:
                        selected.add(clip["id"])
                        for key in _FIELDS:
                            counts[key, _label(clip, key)] += 1
                        yield clip


def _unit(values, center=True):
    v = values.ravel().astype(np.float32)
    if center:
        v -= v.mean()
    norm = np.linalg.norm(v)
    if norm < 1:
        return np.zeros_like(v)
    return v / norm


def _features(game, frame):
    if frame.shape[:2] != (540, 960):
        frame = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_LINEAR)
    if game == "r6":
        # Player's own operator, immediately left of the round/side indicator.
        icon = frame[59:73, 374:393]
        # The location caption above the compass. Remove the underlying scene
        # and compare letter shapes. Different maps can share a room name.
        region = cv2.cvtColor(frame[379:402, 411:550], cv2.COLOR_BGR2GRAY).astype(np.float32)
        caption = (region - cv2.GaussianBlur(region, (5, 5), 1.0))[7:16]
        return _unit(icon), _unit(caption)

    # Only the player's portrait, excluding the adjacent health/name panel.
    portrait = frame[495:516, 48:73]
    # A normalized palette histogram tolerates rotation and the player's
    # changing position. Include lightness to distinguish similar terrain.
    minimap = cv2.cvtColor(frame[20:106, 28:142], cv2.COLOR_BGR2Lab)
    bins = cv2.calcHist([minimap], [0, 1, 2], None, [8, 20, 20],
                        [0, 256, 88, 168, 88, 168])
    return _unit(portrait), _unit(np.sqrt(bins), center=False)


def _key(clip):
    signature = (_CACHE_VERSION, clip["game"], clip["id"], clip.get("mtime"), clip.get("size"))
    if clip.get("_hud"):
        signature += (clip["_hud"],)
    return sha256(repr(signature).encode()).hexdigest()


def _extract(clip):
    """Decode isolated keyframes. Keep only the two HUD feature vectors."""
    from frames import keyframes
    try:
        rows = [np.concatenate(_features(clip["game"], frame))
                for frame in keyframes(clip, (.18, .78))]
        if rows:
            return np.stack(rows)
    except (OSError, ValueError, IndexError, av.error.FFmpegError):
        pass
    # Standalone decoder fallback, with the same layout selection as queries.
    rows = []
    normalizer = HudNormalizer(clip["game"], clip.get("_hud"))
    for fraction in (0.18, 0.78):
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
            "-protocol_whitelist", "file", "-ss", str(clip["duration"] * fraction),
            "-noaccurate_seek", "-threads", "2", "-filter_threads", "1",
            "-i", clip["path"], "-map", "0:v:0", "-frames:v", "1",
            "-vf", FIT_FILTER, "-pix_fmt", "bgr24", "-f", "rawvideo", "-",
        ]
        try:
            output = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        if len(output) == 960 * 540 * 3:
            frame = normalizer.normalize(np.frombuffer(output, np.uint8).reshape(540, 960, 3))
            rows.append(np.concatenate(_features(clip["game"], frame)))
    return np.stack(rows) if rows else None


def _widths(game):
    return (14 * 19 * 3, 9 * 139) if game == "r6" else (21 * 25 * 3, 8 * 20 * 20)


def _read_cache(path, refs):
    found = {}
    try:
        with np.load(path, allow_pickle=False) as cache:
            for clip in refs:
                key = _key(clip)
                if key not in cache:
                    continue
                rows = cache[key]
                if (rows.dtype == np.float32 and rows.ndim == 2 and 1 <= len(rows) <= 2
                        and rows.shape[1] == sum(_widths(clip["game"])) and np.isfinite(rows).all()):
                    found[key] = rows
    except (OSError, TypeError, ValueError, EOFError, BadZipFile):
        pass
    return found


def _stable_icons(rows, prune_outliers=False):
    """Discard spectating, menus and round changes from character references."""
    by_label = defaultdict(list)
    for row in rows:
        by_label[row[0]].append(row)
    for examples in by_label.values():
        groups = np.array([r[1] for r in examples])
        images = np.stack([r[2] for r in examples])
        similarities = np.einsum("ij,kj->ik", images, images)
        if len(set(groups)) > 1:
            # Require agreement across separate recordings whenever possible.
            similarities[groups[:, None] == groups[None, :]] = 0
        else:
            # A single reference may offer a candidate, never an auto-fill.
            np.fill_diagonal(similarities, 0)
        # A repeated post-death screen can agree with another recording of
        # the same legend. Discard minor clusters if most sources agree on
        # a different, stable portrait. Count files rather than frames.
        support = [len(set(groups[scores >= .85])) for scores in similarities]
        peak = max(support)
        for row, count in zip(examples, support):
            if count and (not prune_outliers or count * 3 >= peak):
                yield row


class _Bank:
    def __init__(self, rows):
        self.labels = np.array([r[0] for r in rows])
        self.groups = np.array([r[1] for r in rows])
        self.features = np.stack([r[2] for r in rows])

    def match(self, clip, vectors, field):
        game = clip["game"]
        character = field == "character"
        # Suppress self-matches, including byte-identical copies.
        group = clip.get("duplicate") or clip["id"]
        similarities = np.einsum("ij,kj->ik", np.stack(vectors), self.features)
        similarities[:, self.groups == group] = -1
        minimum, separation = ((.83, .11) if character else
                               (.77, .08) if game == "r6" else (.76, .055))
        hits = []
        for i, row in enumerate(similarities):
            idx = row.argmax()
            label, score = self.labels[idx], float(row[idx])
            if score < minimum:
                continue
            same = self.labels == label
            runner_up = row[~same].max(initial=0)
            gap = score - float(runner_up)
            if gap >= separation:
                hits.append((str(label), score, gap, i, self.groups[idx]))
        if not hits:
            return None
        votes = Counter(h[0] for h in hits)
        label, n = votes.most_common(1)[0]
        if n * 2 <= len(hits):
            return None
        best = sorted((h for h in hits if h[0] == label), key=lambda h: -h[1])
        score = sum(h[1] for h in best) / n
        unanimous = n == len(hits)
        if character:
            cue = "干员图标" if game == "r6" else "角色头像"
            sources = set(self.groups[self.labels == label]) - {group}
            auto = unanimous and n >= 2 and score >= .92 and len(sources) >= 2
        elif game == "r6":
            cue = "罗盘上方的房间名"
            # Require distinct captions. A repeated generic room such as
            # Hallway on its own is ambiguous even if the text matches exactly.
            strong = [h for h in best if h[1] >= .82 and h[2] >= .10]
            auto = unanimous and any(
                np.dot(vectors[a[3]], vectors[b[3]]) < .55
                for j, a in enumerate(strong) for b in strong[j + 1:]
            )
        else:
            cue = "小地图地形配色"
            strong = [h for h in best if h[1] >= .82 and h[2] >= .08]
            auto = unanimous and len({h[4] for h in strong}) >= 2
        auto = auto and np.any((self.labels != label) & (self.groups != group))
        return {"value": label, "score": round(min(1., score), 3), "auto": bool(auto),
                "sampleIndex": best[0][3], "reason": f"{n} 帧{cue}与本地已标注录像相似"}


def _portrait_vectors(patches):
    """Normalize BGR channels independently to tolerate damage flashes/tint."""
    pixels = np.asarray(patches, np.float32).reshape(-1, 21 * 25, 3)
    centered = pixels - pixels.mean(axis=1, keepdims=True)
    vectors = centered.reshape(len(pixels), -1)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-6)


def _portrait_queries(frame):
    # Only the player's bottom row. Neither teammates above nor the player's
    # name and shield to the right are needed to match this portrait.
    if frame.shape[:2] != (540, 960):
        frame = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_LINEAR)
    window = frame[493:518, 46:75]
    if window.std(axis=(0, 1)).max() < 9:
        return None
    return _portrait_vectors([window[y:y+21, x:x+25] for y in range(5) for x in range(5)])


class _PortraitBank(_Bank):
    """Compare the local player's portrait across independent recordings."""

    def __init__(self, rows):
        super().__init__(rows)
        # Existing cached features hold the centered BGR patch, so there is
        # no need to decode old references again for channel normalization.
        self.features = _portrait_vectors(self.features)

    def match_frames(self, clip, frames):
        group = clip.get("duplicate") or clip["id"]
        eligible = self.groups != group
        votes = []
        for index, frame in enumerate(frames):
            queries = _portrait_queries(frame)
            if queries is None:
                continue
            scores = np.einsum("ij,kj->ik", queries, self.features).max(axis=0)
            scores[~eligible] = -1
            peak = float(scores.max())
            if peak < .85:
                continue
            # A recorder may retain the previous legend after a switch.
            # Count distinct clips, not frames or duplicate files. Only an
            # overwhelming consensus may resolve contradictory close matches.
            support = defaultdict(set)
            for i in np.flatnonzero(scores >= max(.85, peak - .085)):
                support[str(self.labels[i])].add(self.groups[i])
            label = max(support, key=lambda k: len(support[k]))
            sources = len(support[label])
            same = self.labels == label
            score = float(scores[same].max())
            margin = score - float(scores[~same].max(initial=0))
            others = sum(len(s) for k, s in support.items() if k != label)
            consensus = score >= .93 and others and sources >= 4 * others
            if margin >= .10 or consensus:
                votes.append((label, score, sources, index))
        if not votes:
            return None
        label, n = Counter(v[0] for v in votes).most_common(1)[0]
        if n * 2 <= len(votes):
            return None
        matches = [v for v in votes if v[0] == label]
        score = sum(v[1] for v in matches) / n
        confirmed = sum(v[1] >= .92 and v[2] >= 2 for v in matches)
        auto = (confirmed >= 2 and n == len(votes) and n * 2 >= len(frames)
                and np.any(eligible & (self.labels != label)))
        return {"value": label, "score": round(min(1., score), 3), "auto": bool(auto),
                "sampleIndex": max(matches, key=lambda v:v[1])[3],
                "reason": f"{n} 帧左下角本人头像与本地已标注录像相似"}


class Recognizer:
    def __init__(self, data_dir: Path):
        self.cache = Path(data_dir) / "recognition.npz"
        self.banks = {}

    def train(self, clips: list[dict], progress: Callable[[float], None]):
        """Refresh cached references. A raising callback cancels the update."""
        progress(0.0)
        priority = set()
        # A corrected character or map should enter the next reference sample
        # even when the class already has many imported labels.
        path = self.cache.parent / "archive.sqlite3"
        if path.is_file():
            try:
                with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
                    priority = {r[0] for r in db.execute(
                        """SELECT id FROM clips WHERE active=1
                           AND (edits LIKE '%"character"%' OR edits LIKE '%"map"%')""")}
            except sqlite3.Error:
                pass
        refs = list(_references(clips, priority))
        features = _read_cache(self.cache, refs)
        missing = [c for c in refs if _key(c) not in features]
        # Bounded batches let cancellation stop before the next pair of files.
        with ThreadPoolExecutor(max_workers=2) as pool:
            for start in range(0, len(missing), 2):
                batch = missing[start:start + 2]
                for i, (clip, vectors) in enumerate(zip(batch, pool.map(_extract, batch))):
                    if vectors is not None:
                        features[_key(clip)] = vectors
                    progress(.98 * (start + i + 1) / len(missing))

        rows = defaultdict(list)
        for clip in refs:
            samples = features.get(_key(clip))
            if samples is None:
                continue
            game = clip["game"]
            split = _widths(game)[0]
            for field, vectors in zip(_FIELDS, (samples[:, :split], samples[:, split:])):
                label = _label(clip, field)
                if label:
                    for v in vectors:
                        rows[game, field].append((label, clip.get("duplicate") or clip["id"], v))
        banks = {}
        for key, values in rows.items():
            portrait = key == ("apex", "character")
            if key[1] == "character":
                values = list(_stable_icons(values, prune_outliers=portrait))
            if values:
                banks[key] = _PortraitBank(values) if portrait else _Bank(values)
        progress(1.0)
        if missing:
            temporary = self.cache.with_name(f"{uuid4().hex}.npz")
            try:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                np.savez(temporary, **features)
                temporary.replace(self.cache)
            except OSError:
                logging.warning("HUD reference cache could not be saved.")
            finally:
                temporary.unlink(missing_ok=True)
        self.banks = banks

    def predict(self, clip: dict, frames: list[np.ndarray]) -> dict:
        game = clip["game"]
        if game not in _BUDGET or not frames:
            return {}
        unique, indexes = [], []
        for index, frame in enumerate(frames):
            if not any(np.array_equal(frame, seen) for seen in unique):
                unique.append(frame)
                indexes.append(index)
        samples = [_features(game, frame) for frame in unique]
        banks = self.banks
        result = {}
        for i, field in enumerate(_FIELDS):
            bank = banks.get((game, field))
            if bank is None or _label(clip, field):
                continue
            if isinstance(bank, _PortraitBank):
                suggestion = bank.match_frames(clip, unique)
            else:
                suggestion = bank.match(clip, [row[i] for row in samples], field)
            if suggestion:
                if "sampleIndex" in suggestion:
                    suggestion["sampleIndex"] = indexes[suggestion["sampleIndex"]]
                result[field] = suggestion
        return result
