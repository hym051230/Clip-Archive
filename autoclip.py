"""On-device video analysis and reconciliation of recorder markers with HUD signals."""

from __future__ import annotations

from contextlib import closing
import logging
import threading
import time

from apexvision import ApexDetector
from cuts import plan
from fightvision import FightDetector
from frames import keyframes, samples
from r6vision import R6Detector
from recognition import Recognizer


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
                mark.update(origin="both", reason="录制标记和个人得分提示相符")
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


def analyze(clip, recognizer, progress):
    detector = R6Detector() if clip["game"] == "r6" else ApexDetector()
    context = FightDetector(clip["game"])
    frames = []
    with closing(samples(clip)) as stream:
        for stamp, frame in stream:
            progress(min(1., stamp / clip["duration"]))
            detector.feed(stamp, frame)
            context.feed(stamp, frame)
            # Spread HUD votes across the video instead of using adjacent frames.
            if len(frames) < 7 and stamp >= clip["duration"] * (.07 + len(frames) * .14):
                frames.append(frame)
    events = sorted(detector.events() + context.events(), key=lambda e: e["t"])
    labels = recognizer.predict(clip, frames)
    observed = [e for e in events if e["kind"] == "kill" and not (
        clip["game"] == "apex" and clip.get("events") and e["score"] < .92)]
    if observed and (clip["kills"] is None or "kills" in clip.get("vision", {})):
        score = min(e["score"] for e in observed)
        labels["kills"] = {"value": len(observed), "score": score,
                           "reason": observed[0]["reason"], "auto": score >= .92}
    return {"complete": True, "editVersion": 2, "labels": labels, "events": events}


def suggestions(clip, analysis, before=4, after=1.5, mode="full"):
    analysis = analysis or {}
    events, warnings = reconcile(clip, analysis.get("events", []))
    if not analysis.get("complete") and events:
        warnings.append("当前按录制软件的时间标记选段。分析画面可进一步核对。")
    if analysis.get("complete") and not analysis.get("editVersion"):
        warnings.append("旧版结果已保留，重新分析可检测新画面特征。")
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
        self.stop = threading.Event()
        self.priority = None
        self.state = {"state": "idle"}
        self.last_notify = 0

    def status(self):
        with self.lock:
            return self.state.copy()

    def start(self, clip_id=None, rematch=False):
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
            threading.Thread(target=self._run, args=(clip_id, rematch), daemon=True).start()
            return self.status()

    def pause(self):
        self.stop.set()
        return self.status()

    def _progress(self, value):
        if self.stop.is_set():
            raise Paused()
        with self.lock:
            self.state["progress"] = round(value, 3)

    def _checkpoint(self, value):
        """Serve an interactive request between frames without restarting a long replay."""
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
        if not clip or (quick and clip["sampled"] and not rematch):
            return
        with self.lock:
            self.state.update(id=key, title=clip["title"], phase="匹配角色和地图" if quick else "分析战斗画面")
        try:
            if quick:
                views = list(keyframes(clip))
                if not views:
                    return
                result = self.archive.analysis(key) or {"complete": False, "labels": {}, "events": []}
                for field, label in self.recognizer.predict(clip, views).items():
                    if not clip[field]:
                        result["labels"][field] = label
            else:
                result = analyze(clip, self.recognizer, self._progress if urgent else self._checkpoint)
                # Retain high-confidence quick labels when later gameplay hides the HUD.
                old = self.archive.analysis(key) or {}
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

    def _run(self, key, rematch=False):
        outcome = None
        try:
            library = self.archive.clips()
            self.recognizer.train(library, self._progress)
            if key:
                tasks = [(key, False)]
            else:
                quick = [(c["id"], True) for c in library if c["duration"] and (rematch or not c["sampled"])
                         and (not c["character"] or not c["map"])]
                # Finish ordinary clips before very long full-match recordings.
                ordered = sorted(library, key=lambda c: (c["duration"] > 120, c["duration"] > 600))
                full = [(c["id"], False) for c in ordered if c["duration"] and not c["analyzed"]
                        and c["kills"] is None]
                tasks = quick + full
            with self.lock:
                self.state["total"] = len(tasks)
            for target, quick in tasks:
                self._priority()
                if not key and not quick:
                    current = self.archive.get(target)
                    if not current or current["analyzed"] or current["kills"] is not None:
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
