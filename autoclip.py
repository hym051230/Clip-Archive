"""On-device video analysis and reconciliation of recorder markers with HUD signals."""

from __future__ import annotations

from contextlib import closing
import logging
import threading
import time

from apexvision import ApexDetector
from apexrank import rank_label
from apexstats import ApexStats
from cuts import plan
from fightvision import FightDetector
from frames import keyframes, samples
from r6vision import R6Detector
from recognition import Recognizer
from siegeintel import SiegeIntel
from weaponvision import WeaponDetector


def selected_kills(clip, analysis, start, end, ranges=None):
    """Count only kills retained by the export. None omits an uncertain label."""
    total = clip.get("kills")
    if total == 0 or (clip.get("killsEdited") and total is None):
        return total
    duration = clip["duration"]
    end = duration if end is None else end
    parts = ([(start, end)] if ranges is None else
             [(part["start"], part["end"]) for part in ranges])

    def kept(t):
        # Count each credit once, even when two credits share a timestamp.
        return any(a <= t < b for a, b in parts)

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
    events, _ = reconcile(clip, (analysis or {}).get("events", []))
    kills = [e["t"] for e in events if e["kind"] == "kill"]
    if not kills:
        # The editor rounds the full duration to hundredths of a second.
        return total if not recorded and covered > 0 and 0 < duration <= covered + .005 else None
    count = sum(kept(t) for t in kills)
    if total is not None and count > total:
        return None
    return count if count or total == len(kills) else None


def reconcile(clip, visual):
    """Do not double count an event just because both sources observed it."""
    recorded = [dict(e, origin="recorder") for e in clip.get("events", [])]
    seen = [dict(e, origin="vision") for e in visual if 0 <= e["t"] < clip["duration"]]
    warnings = []
    if clip["game"] == "apex":
        if recorded:
            # Outplayed supplies clip-level, simultaneous credits. Use the
            # picture for the approach and first damage that are not logged.
            kinds = {e["kind"] for e in recorded}
            seen = [e for e in seen if e["kind"] not in kinds
                    and (e["kind"] in ("damage", "push", "low_health", "menu") or e["score"] >= .92)]
        merged = recorded + seen
        if any(e["kind"] == "kill" and e["score"] < .92 for e in seen):
            warnings.append("计数栏变化可能是击杀，请预览确认。")
    else:
        merged = []
        hits = [e for e in seen if e["kind"] == "kill"]
        other = [e for e in seen if e["kind"] in ("assist", "victory") and e["score"] >= .92]
        for mark in recorded:
            if mark["kind"] != "kill":
                merged.append(mark)
                continue
            near = min(hits, key=lambda e: abs(e["t"]-mark["t"]), default=None)
            if near and abs(near["t"]-mark["t"]) <= 2:
                hits.remove(near)
                mark.update(origin="both", reason="录制标记与击杀画面相符")
                if near.get("headshot"):
                    mark["headshot"] = True
            elif any(abs(e["t"]-mark["t"]) <= 1.8 for e in other):
                warnings.append("录制标记附近出现助攻或回合胜利提示，已排除此处疑似击杀。")
                continue
            elif clip["source"] == "Medal":
                mark.update(score=.75, reason="仅有 Medal 击杀标记，请确认")
            merged.append(mark)
        merged.extend(e for e in hits if e["score"] >= .82)
        merged.extend(e for e in seen if e["kind"] in ("menu", "push", "low_health", "round_end", "death")
                      or (e["kind"] == "victory" and e["score"] >= .92))
        if any(e.get("score", 1) < .92 and e["kind"] == "kill" for e in merged):
            warnings.append("部分击杀仅有录制标记或短暂得分提示，请预览确认。")
    return sorted(merged, key=lambda e: e["t"]), list(dict.fromkeys(warnings))


def hud_labels(clip, recognizer, frames):
    labels = recognizer.predict(clip, frames)
    badge = rank_label(clip, frames)
    if badge:
        labels["rank"] = badge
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
    intel = WeaponDetector("apex") if apex else SiegeIntel()
    context = FightDetector(clip["game"])
    frames = []
    opts = {"background": True} if clip.get("_background") else {}
    source = samples(clip, observe=stats.observe, **opts) if apex else samples(clip, **opts)
    with closing(source) as stream:
        for stamp, frame in stream:
            progress(min(1., stamp / clip["duration"]))
            detector.feed(stamp, frame)
            context.feed(stamp, frame)
            if hasattr(frame, "shape"):
                intel.feed(stamp, frame)
                if stats:
                    stats.feed(frame)
            # Spread HUD votes across the video instead of using adjacent frames.
            if len(frames) < 7 and stamp >= clip["duration"] * (.07 + len(frames) * .14):
                frames.append(frame)
    events = sorted(detector.events() + context.events(), key=lambda e: e["t"])
    evidence = intel.events()
    if not apex:
        for cue in evidence:
            if cue["kind"] == "headshot":
                hit = next((e for e in reversed(events) if e["kind"] == "kill"
                            and 0 <= cue["t"] - e["t"] <= 1.8), None)
                if hit is not None:
                    hit["headshot"] = True
    labels = hud_labels(clip, recognizer, frames)
    observed = [e for e in events if e["kind"] == "kill" and not (
        clip["game"] == "apex" and clip.get("events") and e["score"] < .92)]
    if observed and (clip["kills"] is None or "kills" in clip.get("vision", {})):
        score = min(e["score"] for e in observed)
        labels["kills"] = {"value": len(observed), "score": score,
                           "reason": observed[0]["reason"], "auto": score >= .92}
    return {"complete": True, "editVersion": 3, "labels": labels, "events": events,
            "intel": evidence, **(stats.summary() if stats else {})}


def suggestions(clip, analysis, before=4, after=1.5, mode="full"):
    analysis = analysis or {}
    events, warnings = reconcile(clip, analysis.get("events", []))
    if not analysis.get("complete") and events:
        warnings.append("当前按录制软件的时间标记选段。分析画面可进一步核对。")
    if analysis.get("complete") and analysis.get("editVersion", 0) < 3:
        warnings.append("旧版结果已保留，重新分析可检测战斗标签和新版画面特征。")
    if clip["game"] == "apex" and mode == "full" and not any(e["kind"] == "damage" for e in events):
        warnings.append("未识别到起手伤害，按战斗事件向前保留 9 秒。")
    cuts = plan(clip["game"], clip["duration"], events, before, after, mode)
    for cut in cuts:
        for part in [cut, *cut["ranges"]]:
            for key in ("start", "end"):
                part[key] = min(clip["duration"], round(part[key], 2))
        cut["kept"] = round(sum(part["end"] - part["start"] for part in cut["ranges"]), 2)
    return {"clip": clip, "labels": analysis.get("labels", {}), "warnings": warnings,
            "events": events, "cuts": cuts}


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
        self.stop = threading.Event()
        self.priority = None
        self.state = {"state": "idle"}
        self.last_notify = 0

    def status(self):
        with self.lock:
            state = self.state.copy()
            if state["state"] == "running" and self.game.is_set():
                state.update(gamePaused=True, phase="游戏运行中，已暂停分析")
            return state

    def set_game(self, playing):
        if playing:
            self.game.set()
        else:
            self.game.clear()

    def start(self, clip_id=None, rematch=False, index_all=False):
        with self.lock:
            if self.state["state"] == "running":
                if clip_id and self.state.get("batch") and (
                        self.state.get("id") != clip_id or self.state.get("phase") == "匹配角色和地图"):
                    self.priority = clip_id
                    self.state["priority"] = clip_id
                elif self.state.get("id") != clip_id and not self.state.get("batch"):
                    raise ValueError("请等待当前片段分析完成。")
                return self.status()
            self.stop.clear()
            self.priority = None
            self.state = dict(state="running", id=clip_id, batch=clip_id is None,
                              phase="学习已标注录像", progress=0, done=0, total=0,
                              failed=0, filled=0, error="", last=None, priority=None)
            threading.Thread(target=self._run, args=(clip_id, rematch, index_all), daemon=True).start()
            return self.status()

    def pause(self):
        self.stop.set()
        return self.status()

    def _progress(self, value):
        while self.game.is_set():
            if self.stop.wait(.25):
                raise Paused()
        if self.stop.is_set():
            raise Paused()
        with self.lock:
            self.state["progress"] = round(value, 3)

    def _checkpoint(self, value):
        """Serve an interactive request between frames without restarting a long replay."""
        # Batch passes yield briefly. Single-clip requests bypass this throttle.
        self.stop.wait(.01)
        self._progress(value)
        with self.lock:
            if not self.priority:
                return
            saved = {k: self.state[k] for k in ("id", "title", "phase", "progress")}
        try:
            self._priority()
        finally:
            with self.lock:
                self.state.update(saved)

    def _one(self, key, quick, urgent=False, rematch=False):
        self._progress(0)
        clip = self.archive.get(key)
        if not clip or (quick and not _needs_hud(clip, rematch)):
            return
        with self.lock:
            self.state.update(id=key, title=clip["title"], phase="匹配角色和地图" if quick else "分析战斗画面")
        try:
            if quick:
                views = []
                for view in keyframes(clip):
                    self._progress(0)
                    views.append(view)
                if not views:
                    return
                result = self.archive.analysis(key) or {"complete": False, "labels": {}, "events": []}
                for field, label in hud_labels(clip, self.recognizer, views).items():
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
            if clip["game"] == "apex":
                result["hudVersion"] = 1
            self._progress(1)
            self.archive.save_analysis(clip, result)
            saved = self.archive.get(key)
            with self.lock:
                if saved:
                    self.state["filled"] += len(set(saved["vision"]) - set(clip["vision"]))
                self.state["last"] = key
            if urgent or time.monotonic() - self.last_notify > 12:
                self.changed()
                self.last_notify = time.monotonic()
        except Paused:
            raise
        except Exception as exc:
            logging.exception("Analysis of clip %s failed", key)
            with self.lock:
                self.state["failed"] += 1
                self.state["failedId"] = key
                self.state["error"] = str(exc) if isinstance(exc, ValueError) else "无法分析该原片，请检查文件。"

    def _full(self, clip, progress, background=False):
        source = dict(clip, _background=True) if background else clip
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
        matched, _ = reconcile(clip, result["events"])
        planned = plan(clip["game"], clip["duration"], matched)
        result["rating"] = max((c["rating"] for c in planned), default=None)
        if clip["game"] == "apex":
            result["hudVersion"] = 1
        return result

    def automatic(self, clip, progress, save):
        """Share the foreground model without changing its progress or pause state."""
        with self.work_slot:
            progress(0)
            if save and (self._trained is None or time.monotonic() - self._trained > 300):
                self.recognizer.train(self.archive.clips(), lambda v: progress(v * .1))
                self._trained = time.monotonic()
            result = self._full(clip, lambda v: progress(.1 + v * .9), background=True)
            progress(1)
            if save:
                self.archive.save_analysis(clip, result)
                self.changed()
            return result

    def _run(self, key, rematch=False, index_all=False):
        with self.work_slot:
            self._foreground(key, rematch, index_all)

    def _foreground(self, key, rematch, index_all):
        outcome = None
        try:
            self._progress(0)
            library = self.archive.clips()
            self.recognizer.train(library, self._progress)
            self._trained = time.monotonic()
            if key:
                tasks = [(key, False)]
            else:
                quick = [(c["id"], True) for c in library if c["duration"] and _needs_hud(c, rematch)]
                # Finish ordinary clips before very long full-match recordings.
                ordered = sorted(library, key=lambda c: (not c["favorite"], c["duration"] > 120,
                                                          c["duration"] > 600))
                full = [(c["id"], False) for c in ordered if c["duration"] and (
                    not c["indexedCombat"] if index_all else not c["analyzed"] and c["kills"] is None)]
                favorites = {c["id"] for c in library if c["favorite"]} if index_all else set()
                tasks = ([t for t in full if t[0] in favorites] + quick +
                         [t for t in full if t[0] not in favorites])
            with self.lock:
                self.state["total"] = len(tasks)
            for target, quick in tasks:
                self._priority()
                if not key and not quick:
                    current = self.archive.get(target)
                    if not current or (current["indexedCombat"] if index_all else
                                       current["analyzed"] or current["kills"] is not None):
                        with self.lock:
                            self.state["done"] += 1
                        continue
                self._one(target, quick, urgent=bool(key), rematch=rematch)
                with self.lock:
                    self.state["done"] += 1
            # Atomically drain late requests and retire the batch. A click
            # arriving after retirement starts a new worker instead.
            while True:
                with self.lock:
                    if not self.priority:
                        finished = "error" if key and self.state["failed"] else "done"
                        self.state.update(state=finished, priority=None)
                        break
                self._priority()
        except Paused:
            outcome = "paused"
        except Exception:
            logging.exception("Analysis queue failed")
            outcome = "error"
            with self.lock:
                self.state["error"] = "未能建立画面参考库，请检查录像目录和磁盘空间。"
        if outcome:
            with self.lock:
                self.state.update(state=outcome, priority=None)
        self.changed()

    def _priority(self):
        with self.lock:
            target, self.priority = self.priority, None
            self.state["priority"] = None
        if target:
            self._one(target, False, urgent=True)
