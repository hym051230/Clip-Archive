"""On-device video analysis and reconciliation of recorder markers with HUD signals."""

from __future__ import annotations

from bisect import bisect_left
from contextlib import closing
import logging
import threading
import time

from apex_identity import CombatFeed
from apexvision import ApexDetector
from apexrank import rank_label
from apexstats import ApexStats
from combatintel import Approach, AudioBursts, Crossfire, swaps
from credits import credited, kill_times, needs_battle, reconcile, verified_feed
from cut_profiles import DEFAULTS, personalize
from cuts import plan
from fightvision import FightDetector
from frames import keyframes, samples
from queue_store import Estimate, LowSpace, PROFILES, Store, check_space
from r6vision import R6Detector
from recognition import Recognizer
from siegeintel import SiegeIntel
from weaponvision import WeaponDetector


def selected_kills(clip, analysis, start, end, ranges=None):
    """Count only kills retained by the export. None omits an uncertain label."""
    duration = clip["duration"]
    end = duration if end is None else end
    parts = ([(start, end)] if ranges is None else
             [(part["start"], part["end"]) for part in ranges])

    def kept(t):
        # Count each credit once, even when two credits share a timestamp.
        return any(a <= t < b for a, b in parts)

    if isinstance(clip.get("eventEdits"), list):
        return sum(kept(e["t"]) for e in clip["eventEdits"] if e["kind"] == "kill")
    total = clip.get("kills")
    if total == 0 or (clip.get("killsEdited") and total is None):
        return total
    if verified_feed(clip, (analysis or {}).get("events", [])):
        return sum(kept(t) for t in kill_times(clip, analysis))

    # Export intervals are ordered and validated by the caller. A gap in a
    # montage means a whole-clip count may include discarded action.
    covered = 0
    for a, b in parts:
        if a > covered:
            break
        covered = max(covered, b)
    if total is not None and 0 < duration <= covered:
        return total

    recorded = [m["t"] for m in clip.get("events", []) if m["kind"] == "kill"]
    if len(recorded) == total and all(kept(t) for t in recorded):
        # A final Medal credit may be obscured by the round victory banner.
        return total
    kills = kill_times(clip, analysis)
    if not kills:
        # The editor rounds the full duration to hundredths of a second.
        return total if not recorded and covered > 0 and 0 < duration <= covered + .005 else None
    count = sum(kept(t) for t in kills)
    if total is not None and count > total:
        return None
    return count if count or total == len(kills) else None


def hud_labels(clip, recognizer, frames, frame_times=()):
    labels = recognizer.predict(clip, frames)
    badge = rank_label(clip, frames)
    if badge:
        labels["rank"] = badge
    for label in labels.values():
        index = label.pop("sampleIndex", None)
        if type(index) is int and 0 <= index < len(frame_times):
            label["t"] = frame_times[index]
    return labels


def _needs_hud(clip, rematch):
    # Old analyses predate the badge reader. Refresh the HUD once without
    # throwing away costly combat detections, even if map and legend are known.
    if clip["game"] == "apex" and not clip.get("rank") and (rematch or not clip.get("hudChecked")):
        return True
    return (rematch or not clip["sampled"]) and (not clip["character"] or not clip["map"])


def analyze(clip, recognizer, progress):
    detector = R6Detector() if clip["game"] == "r6" else ApexDetector()
    apex = clip["game"] == "apex"
    stats = ApexStats() if apex else None
    feed = CombatFeed(clip.get("matchType", "unknown")) if apex else None
    intel = WeaponDetector("apex") if apex else SiegeIntel()
    context = FightDetector(clip["game"])
    crossfire = Crossfire(clip["game"])
    movement = None if apex else Approach()
    audio = AudioBursts(clip) if apex else None
    frames, frame_times = [], []
    opts = {"background": True} if clip.get("_background") else {}
    if clip.get("_gpuDecode"):
        clip = dict(clip, _onReplay=progress)
    source = samples(clip, observe=stats.observe, audio=audio, **opts) if apex else samples(clip, **opts)
    with closing(source) as stream:
        for stamp, frame in stream:
            progress(min(1., stamp / clip["duration"]))
            detector.feed(stamp, frame)
            context.feed(stamp, frame)
            if hasattr(frame, "shape"):
                crossfire.feed(stamp, frame)
                intel.feed(stamp, frame)
                if stats:
                    stats.feed(frame)
                    if feed:
                        feed.feed(stamp, frame)
                elif movement:
                    movement.feed(stamp, frame)
            # Spread HUD votes across the video instead of using adjacent frames.
            if len(frames) < 7 and stamp >= clip["duration"] * (.07 + len(frames) * .14):
                frames.append(frame)
                frame_times.append(stamp)
    events = detector.events() + context.events()
    if feed:
        events = feed.events(events, clip.get("events", []))
    events = sorted(events, key=lambda e: e["t"])
    evidence = intel.events()
    matched, _ = reconcile(clip, events)
    if apex:
        contacts = [e["t"] for e in matched if e["kind"] in ("damage", "armor_break", "knockdown", "kill")]
        switches = swaps(evidence, [e["t"] for e in matched if e["kind"] in ("damage", "knockdown", "kill")])
        evidence.extend(switches)
        evidence.extend(context.recoveries())
        evidence.extend(audio.evidence(contacts, clip["duration"]))
    else:
        for cue in evidence:
            if cue["kind"] in ("headshot", "penetration"):
                hit = next((e for e in reversed(events) if e["kind"] == "kill"
                            and 0 <= cue["t"] - e["t"] <= 1.8), None)
                if hit is not None:
                    hit[cue["kind"]] = True
        evidence.extend(movement.evidence([e["t"] for e in matched if e["kind"] == "kill"]))
    evidence.extend(crossfire.evidence(matched, clip["duration"]))
    evidence.sort(key=lambda e: e["t"])
    labels = hud_labels(clip, recognizer, frames, frame_times)
    observed = [e for e in events if e["kind"] == "kill" and 0 <= e["t"] < clip["duration"] and not (
        apex and (e["t"] == 0 or (clip.get("events") and e["score"] < .92)))]
    if observed and (clip["kills"] is None or "kills" in clip.get("vision", {})):
        score = min(e["score"] for e in observed)
        labels["kills"] = {"value": len(observed), "score": score,
                           "reason": observed[0]["reason"], "auto": score >= .92}
    return {"complete": True, "editVersion": 7, "battleVersion": 1, "labels": labels, "events": events,
            "intel": evidence, **({"feedVersion": 2, "feedMode": feed.mode} if feed else {}),
            **(stats.summary() if stats else {})}


def _round_summaries(cuts):
    """Offer the whole R6 round as well as the original individual fights."""
    rounds = {}
    for cut in cuts:
        if "roundStart" in cut:
            rounds.setdefault(cut["roundStart"], []).append(cut)
    for fights in rounds.values():
        if len(fights) < 2:
            continue
        fights.sort(key=lambda cut: cut["start"])
        ranges = [p.copy() for cut in fights for p in cut["ranges"]]
        best = max(fights, key=lambda c: (c["kills"], c["rating"]))
        yield dict(best, roundSummary=True, start=ranges[0]["start"], end=ranges[-1]["end"],
                   ranges=ranges, reason="同回合全击杀", kills=sum(c["kills"] for c in fights),
                   kept=round(sum(p["end"] - p["start"] for p in ranges), 2),
                   score=min(c["score"] for c in fights), rating=max(c["rating"] for c in fights),
                   tags=list(dict.fromkeys(tag for c in fights for tag in c["tags"])),
                   favoriteCandidate=any(c["favoriteCandidate"] for c in fights),
                   decisions=list(dict.fromkeys([d for c in fights for d in c["decisions"]] + ["compact"])),
                   evidence=[e for c in fights for e in c["evidence"]])


def suggestions(clip, analysis, before=4, after=1.5, mode="full", *, profile=None, automatic=False):
    analysis = analysis or {}
    if automatic and profile is None and clip["game"] == "apex":
        profile = DEFAULTS["apex"]
    events, warnings = reconcile(clip, analysis.get("events", []))
    profile, events, notes = personalize(profile, clip, events, automatic=automatic)
    warnings.extend(notes)
    hits = credited(clip, events)
    credits = [e["t"] for e in hits]
    if not analysis.get("complete") and events and not isinstance(clip.get("eventEdits"), list):
        warnings.append("当前按录制软件的时间标记选段。分析画面可进一步核对。")
    version = 7 if clip["game"] == "apex" else 6
    if analysis.get("complete") and (analysis.get("editVersion", 0) < version or needs_battle(clip)):
        warnings.append("旧版分析已保留。重新分析可更新片段击杀和 Apex 伤害增量。")
    if not credits:
        warnings.append("未找到可确认的片段内击杀，已跳过自动剪辑。你仍可手动标记击杀或选区导出。")
    elif not profile and clip["game"] == "apex" and mode == "full" and not any(
            e["kind"] in ("damage", "armor_break") for e in events):
        warnings.append("未识别到起手伤害，按战斗事件向前保留 9 秒。")
    # Keep weak hints visible for review but never use one to start, extend or
    # merge fights. A hit-free clip must not trigger the full-source fallback.
    anchors = [e for e in events if e["kind"] != "kill"] + hits if hits else []
    cuts = plan(clip["game"], clip["duration"], anchors, before, after, mode,
                intel=analysis.get("intel", []), profile=profile, automatic=automatic)
    if cuts and cuts[0].get("preserved"):
        warnings.append("战斗边界不确定，已保留原片。可手动调整或关闭「不确定时保留原片」。")
    # A millisecond recorder marker must not cross a half-open boundary
    # when the editor displays hundredths (particularly with zero pre-roll).
    times = sorted(e["t"] for e in events if e["kind"] in ("damage", "knockdown", "kill", "assist", "armor_break"))

    def snap(stamp):
        value = round(stamp, 2)
        if stamp == clip["duration"]:
            return stamp
        if bisect_left(times, stamp) != bisect_left(times, value):
            value = round(value + (.01 if value < stamp else -.01), 2)
        return min(clip["duration"], value)

    confirmed = []
    for cut in cuts:
        if not cut["kills"]:
            continue
        for part in [cut, *cut["ranges"]]:
            for key in ("start", "end"):
                part[key] = snap(part[key])
        for part, zone in zip(cut["ranges"], cut.get("protectedRanges", [])):
            zone["start"] = max(part["start"], zone["start"])
            zone["end"] = min(part["end"], zone["end"])
        # Count the final, disjoint, half-open intervals, not the bounding
        # box. A kill trimmed out by compact mode must not qualify the cut.
        cut["kills"] = sum(bisect_left(credits, p["end"]) - bisect_left(credits, p["start"])
                           for p in cut["ranges"])
        if not cut["kills"]:
            continue
        cut["kept"] = round(sum(part["end"] - part["start"] for part in cut["ranges"]), 2)
        confirmed.append(cut)
    if clip["game"] == "r6":
        confirmed += list(_round_summaries(confirmed))
    # Reconciliation creates per-request copies. Keep review-only markers
    # identifiable when the player edits an unrelated timeline event.
    accepted = {id(e) for e in hits}
    for event in events:
        if event["kind"] == "kill":
            event["confirmed"] = id(event) in accepted
    return {"clip": clip, "labels": analysis.get("labels", {}), "warnings": warnings,
            "events": events, "cuts": confirmed}


class Paused(Exception):
    pass


class AnalysisQueue:
    """One local queue. Interactive requests can preempt a library pass."""

    def __init__(self, archive, data_dir, on_change):
        self.archive = archive
        self.recognizer = Recognizer(data_dir)
        self.changed = on_change
        self.lock = threading.RLock()
        # A foreground request takes precedence over the watcher's one clip.
        # The independent status lock is never held while decoding or waiting.
        self.work_slot = threading.Lock()
        self.game = threading.Event()
        self._trained = None
        self.gpu_analysis = lambda: False
        self.on_analysis_saved = None
        self.stop = threading.Event()
        self.priority = None
        self.state = {"state": "idle"}
        self.last_notify = 0
        self.store = Store(data_dir, "batch")
        self.batch, items = self.store.load()
        self.jobs = {k: v for k, v in items.items() if not v.get("error")}
        self.failures = {k: v for k, v in items.items() if v.get("error")}
        self.mode = "low"
        self.active = None
        self.estimate = Estimate()
        self.low_space = False
        self.closing = False
        self.worker = None
        if self.batch:
            self.state = self._batch_status("paused")

    def _batch_status(self, state):
        return dict(state=state, id=None, batch=True, phase="学习已标注录像", progress=0,
                    done=self.batch["done"], total=self.batch["total"], filled=self.batch["filled"],
                    failed=self.batch["failed"], error="", last=None, priority=None)

    def restore(self):
        with self.lock:
            if self.batch and not self.batch["held"]:
                self.start()

    def close(self):
        # An application shutdown is not a request to hold the queue on restart.
        with self.lock:
            self.closing = True
            self.stop.set()
            worker = self.worker
        if worker and worker is not threading.current_thread():
            worker.join(timeout=2)

    def status(self):
        with self.lock:
            state = self.state.copy()
            if state["state"] == "running" and self.game.is_set():
                state.update(gamePaused=True, phase="游戏运行中，已暂停分析")
            return state

    def queue_status(self):
        with self.lock:
            busy = self.state["state"] == "running" and self.state.get("batch")
            progress = self.state.get("progress", 0) if busy and self.active else 0.
            active = self.jobs.get(self.active, {}).get("weight", 0)
            remaining = sum(v["weight"] for v in self.jobs.values())
            rows = [dict(ticket=k, title=v["title"], kind=v["kind"], error=v.get("error", ""),
                         current=k == self.active) for k, v in (*self.failures.items(), *self.jobs.items())]
            return dict(rows=rows, paused=self.batch.get("held", False), lowSpace=self.low_space,
                        pending=len(self.jobs),
                        failed=len(self.failures), active=bool(self.batch), progress=progress,
                        done=self.batch.get("done", 0), total=self.batch.get("total", 0),
                        eta=self.estimate.seconds(remaining, active, progress) if busy else None)

    def discard_sources(self, ids):
        """Drop every queued analysis pass for recycled sources during maintenance."""
        ids = frozenset(ids)
        with self.lock:
            pending = [key for key, item in self.jobs.items() if item["id"] in ids]
            failed = [key for key, item in self.failures.items() if item["id"] in ids]
            if pending or failed:
                batch = self.batch.copy()
                if batch:
                    # Pending work is removed, not counted as successfully analysed.
                    batch["total"] = max(batch["done"], batch["total"] - len(pending))
                    batch["failed"] = max(0, batch["failed"] - len(failed))
                    if pending and len(pending) == len(self.jobs):
                        batch = {}
                self.store.save(batch, remove=pending + failed)
                self.batch = batch
                for key in pending:
                    del self.jobs[key]
                for key in failed:
                    del self.failures[key]
                if self.state.get("batch"):
                    if batch:
                        self.state.update(total=batch["total"], failed=batch["failed"])
                    else:
                        self.state = {"state": "idle"}
            if self.priority in ids:
                self.priority = None
                self.state["priority"] = None
            if self.state.get("failedId") in ids:
                self.state.pop("failedId")
                self.state["error"] = ""
            if self.state.get("last") in ids:
                self.state["last"] = None
            if self.state.get("id") in ids:
                if self.state.get("batch"):
                    self.state.update(id=None, title="", progress=0)
                else:
                    self.state = {"state": "idle"}

    def control(self, action, ticket=None):
        with self.lock:
            if action == "pause" and self.batch:
                if self.state.get("batch"):
                    self.pause()
                else:
                    self.batch["held"] = True
                    self.store.save(self.batch)
                return
            if action == "resume" and self.batch:
                if self.state["state"] == "running":
                    raise ValueError("请等待当前分析暂停或完成。")
                self.start()
                return
            if action == "cancel" and ticket in self.jobs:
                self._finish(ticket, cancelled=True)
                if not self.jobs and self.state["state"] != "running":
                    self.batch = {}
                    self.state = {"state": "idle"}
                    self.store.save({})
                return
            if action == "cancel" and ticket in self.failures:
                del self.failures[ticket]
                self.store.save(self.batch, remove=[ticket])
                return
            if action == "retry" and ticket in self.failures:
                if self.state["state"] == "running" and not self.state["batch"]:
                    raise ValueError("请等待当前片段分析完成。")
                if self.batch and not self.batch["planned"]:
                    raise ValueError("正在建立分析队列。")
                old = self.failures[ticket]
                # An explicit retry may adopt the new version after a rescan.
                # Automatic resume always checks the original version.
                clip = self.archive.get(old["id"])
                if not clip:
                    raise ValueError("找不到原文件，请重新扫描。")
                item = self._item(clip, old["kind"] == "quick")
                item["kind"] = old["kind"]
                del self.failures[ticket]
                item["force"] = True
                self.jobs[ticket] = item
                if not self.batch:
                    self.batch = self._new_batch(False, False)
                    self.batch["planned"] = True
                self.batch["total"] += 1
                self.state["total"] = self.batch["total"]
                self.store.save(self.batch, {ticket: item})
                if not self.batch["held"]:
                    self.start()
                return
            raise ValueError("任务已更改，请刷新后重试。")

    def set_game(self, playing):
        with self.lock:
            self.estimate.pause(playing)
            if playing:
                self.game.set()
            else:
                self.game.clear()

    @staticmethod
    def _new_batch(rematch, index_all):
        return dict(rematch=rematch, indexAll=index_all, held=False, planned=False,
                    done=0, total=0, failed=0, filled=0)

    def start(self, clip_id=None, rematch=False, index_all=False, damage_only=False):
        with self.lock:
            if self.closing:
                raise ValueError("任务管理器已关闭。")
            if self.state["state"] == "running":
                if clip_id and self.state.get("batch") and (
                        self.state.get("id") != clip_id or self.state.get("phase") == "匹配角色和地图"):
                    self.priority = clip_id
                    self.state["priority"] = clip_id
                elif self.state.get("id") != clip_id and not self.state.get("batch"):
                    raise ValueError("请等待当前片段分析完成。")
                return self.status()
            self.stop.clear()
            self.low_space = False
            self.priority = None
            if clip_id:
                self.state = dict(state="running", id=clip_id, batch=False, phase="学习已标注录像",
                                  progress=0, done=0, total=1, failed=0, filled=0,
                                  error="", last=None, priority=None)
            else:
                if not self.batch:
                    self.batch = self._new_batch(rematch, index_all)
                    self.batch["damageOnly"] = damage_only
                self.batch["held"] = False
                rematch, index_all = self.batch["rematch"], self.batch["indexAll"]
                self.store.save(self.batch)
                self.state = self._batch_status("running")
            self.worker = threading.Thread(target=self._run, args=(clip_id, rematch, index_all), daemon=True)
            self.worker.start()
            return self.status()

    def pause(self):
        with self.lock:
            self.stop.set()
            if self.batch:
                self.batch["held"] = True
                self.store.save(self.batch)
            return self.status()

    def _progress(self, value):
        while self.game.is_set():
            if self.stop.wait(.25) or (self.active and self.active not in self.jobs):
                raise Paused()
        with self.lock:
            if self.stop.is_set() or (self.active and self.active not in self.jobs):
                raise Paused()
            self.state["progress"] = round(value, 3)

    def _checkpoint(self, value):
        """Serve an interactive request between frames without restarting a long replay."""
        # Batch passes yield briefly. Single-clip requests bypass this throttle.
        self.stop.wait(PROFILES[self.mode])
        self._progress(value)
        with self.lock:
            if not self.priority:
                return
            saved = {k: self.state[k] for k in ("id", "title", "phase", "progress")}
            active, self.active = self.active, None
        try:
            self._priority()
        finally:
            with self.lock:
                self.active = active
                self.state.update(saved)
            self._progress(value)

    def _one(self, key, quick, urgent=False, rematch=False, damage_only=False):
        self._progress(0)
        clip = self.archive.get(key)
        if not clip or (quick and not _needs_hud(clip, rematch)):
            return
        with self.lock:
            self.state.update(id=key, title=clip["title"], phase="匹配角色和地图" if quick else "分析战斗画面")
            if damage_only:
                self.state["phase"] = "补算片段伤害"
        try:
            if damage_only:
                if clip["game"] != "apex" or not clip["clipKills"] or clip["damageChecked"]:
                    return
                counter = ApexStats()
                with closing(samples(clip, observe=counter.observe, background=True)) as stream:
                    for stamp, _ in stream:
                        self._checkpoint(min(1., stamp / clip["duration"]))
                # Preserve all labels behind the user's overrides, including
                # the raw events needed by "Restore original events".
                result = self.archive.analysis(key, raw=True) or {
                    "complete": False, "labels": {}, "events": [], "damageOnly": True}
                result.update({k: v for k, v in counter.summary().items() if k.startswith("damage")})
            elif quick:
                views, stamps = [], []
                try:
                    frames = keyframes(clip, timestamps=stamps)
                except TypeError:
                    frames = keyframes(clip)
                for view in frames:
                    self._progress(0)
                    views.append(view)
                if not views:
                    raise ValueError("无法读取录像关键帧。")
                result = self.archive.analysis(key) or {"complete": False, "labels": {}, "events": []}
                for field, label in hud_labels(clip, self.recognizer, views, stamps).items():
                    if not clip[field]:
                        result["labels"][field] = label
                if clip["game"] == "apex" and result.get("editVersion", 0) < 3:
                    guns = WeaponDetector("apex", quick=True)
                    for index, view in enumerate(views):
                        if hasattr(view, "shape"):
                            guns.feed(index * clip["duration"] / len(views), view)
                    result["intel"] = guns.events()
            else:
                result = self._full(clip, self._progress if urgent else self._checkpoint,
                                    background=not urgent)
            if not damage_only and clip["game"] == "apex":
                result["hudVersion"] = 1
            if not damage_only:
                result.pop("damageOnly", None)
            self._progress(1)
            self.archive.save_analysis(clip, result)
            saved = self.archive.get(key)
            with self.lock:
                if saved:
                    self.state["filled"] += len(set(saved["vision"]) - set(clip["vision"]))
                    if damage_only and saved.get("damageDelta") is not None:
                        self.state["filled"] += 1
                if urgent and "full-" + key in self.failures:
                    del self.failures["full-" + key]
                    self.store.save(self.batch, remove=["full-" + key])
                self.state["last"] = key
            if urgent or time.monotonic() - self.last_notify > 12:
                self.changed()
                self.last_notify = time.monotonic()
        except Paused:
            raise
        except Exception as exc:
            logging.exception("Analysis of clip %s failed", key)
            with self.lock:
                if urgent:
                    ticket = "full-" + key
                    if ticket not in self.jobs:
                        item = self._item(clip, False)
                        item["error"] = "source"
                        self.failures[ticket] = item
                        self.store.save(self.batch, {ticket: item})
                self.state["failed"] += 1
                self.state["failedId"] = key
                self.state["error"] = str(exc) if isinstance(exc, ValueError) else "无法分析该原片，请检查文件。"
            return "source"

    def _full(self, clip, progress, background=False):
        # Keep the automatic layer usable after a later "Restore events".
        # Manual overrides are applied when reading, reviewing and exporting.
        if isinstance(clip.get("eventEdits"), list):
            raw = self.archive.get(clip["id"], automatic=True)
            if not raw or (raw["mtime"], raw["size"]) != (clip["mtime"], clip["size"]):
                raise ValueError("录像已更改，请重新扫描。")
            clip = dict(raw, **{k: clip[k] for k in ("_gpuDecode", "_onDecoder") if k in clip})
        source = dict(clip, _background=True) if background and self.mode != "performance" else clip
        result = analyze(source, self.recognizer, progress)
        # Retain high-confidence quick labels when later gameplay hides the HUD.
        old = self.archive.analysis(clip["id"]) or {}
        for field, label in old.get("labels", {}).items():
            if field == "kills":
                continue
            new = result["labels"].get(field)
            if label["auto"] and (not new or
                    (label["value"] == new["value"] and not new["auto"])):
                result["labels"][field] = label
            elif new and new["value"] != label["value"]:
                new["auto"] = False
        planned = suggestions(clip, result)["cuts"]
        result["rating"] = max((c["rating"] for c in planned), default=None)
        if clip["game"] == "apex":
            result["hudVersion"] = 1
        return result

    def automatic(self, clip, progress, save):
        """Share the foreground model without changing its progress or pause state."""
        # Cancellations and requests to use ready clips must also work while
        # waiting behind an existing foreground or new-recording analysis.
        while not self.work_slot.acquire(timeout=.2):
            progress(0)
        try:
            progress(0)
            if save and (self._trained is None or
                         (not clip.get("_reuseTraining") and time.monotonic() - self._trained > 300)):
                self.recognizer.train(self.archive.training_clips(), lambda v: progress(v * .1))
                self._trained = time.monotonic()
            source = dict(clip, _gpuDecode=clip.get("_gpuDecode", self.gpu_analysis()))
            result = self._full(source, lambda v: progress(.1 + v * .9), background=True)
            progress(1)
            if save:
                self.archive.save_analysis(clip, result)
                if self.on_analysis_saved:
                    self.on_analysis_saved(clip["id"])
                else:
                    self.changed()
            return result
        finally:
            self.work_slot.release()

    def _run(self, key, rematch=False, index_all=False):
        with self.work_slot:
            self._foreground(key, rematch, index_all)

    @staticmethod
    def _item(clip, quick):
        return dict(id=clip["id"], title=clip["title"], kind="quick" if quick else "full",
                    weight=2 if quick else max(1, clip["duration"]),
                    mtime=clip["mtime"], size=clip["size"])

    def _plan(self, library, rematch, index_all):
        quick = [(c, True) for c in library if c["duration"] and _needs_hud(c, rematch)]
        ordered = sorted(library, key=lambda c: (not c["favorite"], c["duration"] > 120,
                                                 c["duration"] > 600))
        full = [(c, False) for c in ordered if c["duration"] and (
            not c["indexedCombat"] or needs_battle(c) if index_all else not c["analyzed"] and c["kills"] is None)]
        first = [t for t in full if index_all and t[0]["favorite"]]
        rest = [t for t in full if not index_all or not t[0]["favorite"]]
        jobs = {("quick-" if q else "full-") + c["id"]: self._item(c, q)
                for c, q in first + quick + rest}
        if self.batch.get("damageOnly"):
            # Prioritize the actual carousel contenders so a partial pass helps.
            eligible = (c for c in library if c["game"] == "apex" and c["duration"] > 0
                        and c["clipKills"] and not c["damageChecked"])
            ordered = sorted(eligible, key=lambda c: (c["clipKills"], c["favorite"],
                             c.get("rating") or 0, c["recordedAt"]), reverse=True)
            jobs = {"damage-" + c["id"]: dict(self._item(c, False), kind="damage") for c in ordered}
        with self.lock:
            self.jobs = jobs
            for ticket in jobs:
                self.failures.pop(ticket, None)
            self.batch.update(planned=True, total=len(jobs))
            self.state["total"] = len(jobs)
            self.store.save(self.batch, {**self.failures, **jobs}, reset=True)

    def _finish(self, ticket, error=None, cancelled=False):
        item = self.jobs.pop(ticket, None)
        if not item:
            return
        if not cancelled:
            self.estimate.finish(item["weight"])
        if error:
            item["error"] = error
            self.failures[ticket] = item
        self.batch["done"] += 1
        if self.state.get("batch"):
            self.state["done"] = self.batch["done"]
            self.batch.update(failed=self.state["failed"], filled=self.state["filled"])
        self.store.save(self.batch, {ticket: item} if error else None, remove=[ticket])

    def _task(self, item):
        check_space(self.store.path.parent)
        target, quick = item["id"], item["kind"] == "quick"
        current = self.archive.get(target)
        if not current or (current["mtime"], current["size"]) != (item["mtime"], item["size"]):
            with self.lock:
                self.state["failed"] += 1
                self.state["failedId"] = target
                self.state["error"] = "录像已更改或不可用，请重新扫描。"
            return "version"
        if item["kind"] == "damage":
            return self._one(target, False, damage_only=True)
        if not quick and not item.get("force") and (
                current["indexedCombat"] and not needs_battle(current) if self.batch["indexAll"] else
                current["analyzed"] or current["kills"] is not None):
            return
        return self._one(target, quick, rematch=self.batch["rematch"] or item.get("force"))

    def _foreground(self, key, rematch, index_all):
        try:
            self._progress(0)
            check_space(self.store.path.parent)
            library = None
            if not key and not self.batch["planned"]:
                library = self.archive.clips()
                self._plan(library, rematch, index_all)
            # A damage-only pass needs no map or character reference videos.
            if key or not self.batch.get("damageOnly") or any(j["kind"]!="damage" for j in self.jobs.values()):
                self.recognizer.train(self.archive.training_clips() if library is None else library, self._progress)
                self._trained = time.monotonic()
            if key:
                error = self._one(key, False, urgent=True)
                with self.lock:
                    self.state.update(state="error" if error else "done", done=1)
            else:
                while True:
                    self._priority()
                    with self.lock:
                        if self.stop.is_set():
                            raise Paused()
                        if not self.jobs:
                            if self.priority:
                                continue
                            self.batch = {}
                            self.store.save({})
                            self.state.update(state="done", priority=None)
                            break
                        ticket, item = next(iter(self.jobs.items()))
                        self.active = ticket
                        self.estimate.start()
                        self.state.update(progress=0, id=item["id"], title=item["title"])
                    try:
                        error = self._task(item)
                    except Paused:
                        if self.stop.is_set() or ticket in self.jobs:
                            raise
                        continue  # user cancelled only this task
                    finally:
                        with self.lock:
                            self.active = None
                    with self.lock:
                        self._finish(ticket, error)
        except Paused:
            with self.lock:
                self.state.update(state="paused", priority=None)
        except Exception as exc:
            if not isinstance(exc, LowSpace):
                logging.exception("Analysis queue failed")
            with self.lock:
                self.low_space = isinstance(exc, LowSpace)
                if not key and self.batch:
                    self.batch["held"] = True
                    self.store.save(self.batch)
                message = str(exc) if isinstance(exc, LowSpace) else "未能建立画面参考库，请检查录像目录和磁盘空间。"
                self.state.update(state="error", priority=None, error=message)
        self.changed()

    def _priority(self):
        with self.lock:
            target, self.priority = self.priority, None
            self.state["priority"] = None
        if target:
            if self._trained is None and self.batch.get("damageOnly"):
                self.recognizer.train(self.archive.training_clips(), self._progress)
                self._trained = time.monotonic()
            self._one(target, False, urgent=True)
