"""Local, cancellable Auto Edit requests and links to editable projects."""
from __future__ import annotations

import logging
from math import ceil
from datetime import datetime
import threading
from uuid import uuid4

import autoedit
from acceleration import InteractiveBudget
import edit_review
from credits import blocked, needs_battle
from edit_projects import Projects
from montage_render import MAX_DURATION, MAX_PARTS
from queue_store import check_space, PROFILES, LowSpace


class _UseReady(Exception):
    """Leave unfinished analysis unsaved and proceed with verified evidence."""


class Workspace:
    """One active request. Editing a saved result never reruns its time-relative filter."""

    def __init__(self, server, data_dir):
        self.server = server
        self.root = data_dir
        self.store = Projects(data_dir, server.archive, server.tracks)
        self.lock = threading.Lock()
        self.serial = 0
        self.task = {"state": "idle"}
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.worker = None
        self.review = None

    def changed(self):
        with self.lock:
            self.serial += 1

    def status(self):
        with self.lock:
            return dict(self.task, serial=self.serial)

    def active(self):
        with self.lock:
            return self.task["state"] == "running"

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(1)

    def start(self, payload):
        if self.server.closing.is_set():
            raise ValueError("正在退出，请稍后重试。")
        parameters = dict(payload)
        preview = parameters.pop("preview", False)
        opts = edit_review.filters(parameters.pop("filters", {}))
        analyze = parameters.pop("analyze", True)
        export = parameters.pop("export", False)
        if any(type(flag) is not bool for flag in (analyze, export, preview)):
            raise ValueError("请检查自动剪辑选项。")
        if self.server.safe_mode:
            raise ValueError("请在正常模式下开始自动剪辑。")
        with self.lock:
            if self.task["state"] == "running":
                raise ValueError("已有自动剪辑任务正在运行。")
            self.stop.clear()
            self.ready.clear()
            self.review = None
            self.task = dict(state="running", ticket=uuid4().hex, progress=0, phase="planning",
                             done=0, total=0, failed=0, error="", project="")
            self.worker = threading.Thread(target=self._run, args=(parameters, analyze, export, preview, opts),
                                           name="auto-edit", daemon=True)
            self.worker.start()
            return dict(self.task, serial=self.serial)

    def cancel(self, ticket):
        with self.lock:
            if self.task["state"] != "running" or self.task["ticket"] != ticket:
                raise ValueError("任务已更改，请刷新后重试。")
            if self.task["phase"] != "saving":
                self.stop.set()
        return self.status()

    def use_ready(self, ticket):
        with self.lock:
            if (self.task.get("ticket") != ticket or self.task["state"] != "running" or
                    self.task.get("phase") != "analysis" or not self.task.get("canFinish")):
                raise ValueError("任务已更改，请刷新后重试。")
            self.ready.set()
            self.task.update(canFinish=False)
        return self.status()

    def _update(self, **values):
        with self.lock:
            self.task.update(**values)

    def _checkpoint(self):
        s = self.server
        while s.automation.game and not s.closing.is_set() and not self.stop.wait(.25):
            pass
        if self.stop.is_set() or s.closing.is_set():
            raise InterruptedError

    def _complete_missing(self, clips, single):
        # Keep this interactive request bounded. Full-library work belongs to
        # the existing checkpointed analysis queue.
        s = self.server
        missing = sorted((c for c in clips if (needs_battle(c) or (not c.get("clipKills") and not c.get("indexedCombat")))
                          and "eventEdits" not in c and not blocked(c)),
                         key=lambda c: c["recordedAt"], reverse=True)[:12]
        if not missing:
            return False
        # Keep the same most recent twelve. Finishing short clips first makes
        # their results usable without waiting for a multi-hour recording.
        missing.sort(key=lambda c: c["duration"])
        seconds = sum(max(.1, c["duration"]) for c in missing)
        elapsed = 0.
        failed = 0
        trained = False
        budget = InteractiveBudget()
        gpu = s.preferences.gpu_analysis
        self._update(total=len(missing), phase="analysis", canFinish=not single,
                     gpuRequested=gpu, analysisSeconds=seconds)
        for i, clip in enumerate(missing):
            self._checkpoint()
            if self.ready.is_set():
                break
            check_space(self.root)
            length = max(.1, clip["duration"])
            self._update(currentSeconds=length, position=0., decoder="", limited=False)

            def progress(value):
                delay = budget.delay(PROFILES.get(s.automation.mode, .025))
                if delay:
                    self.stop.wait(delay)
                self._checkpoint()
                if self.ready.is_set():
                    raise _UseReady
                # AnalysisQueue reserves its first tenth for HUD training.
                position = min(1., max(0., (value - .1) / .9)) * length
                self._update(progress=.9 * (elapsed + position) / seconds,
                             position=position, limited=bool(delay))

            try:
                current = s.archive.get(clip["id"])
                if not current or any(clip[k] != current[k] for k in ("mtime", "size")):
                    raise ValueError("录像已更改，请重新扫描。")
                if ((needs_battle(current) or (not current.get("indexedCombat") and not current.get("clipKills")))
                        and "eventEdits" not in current and not blocked(current)):
                    current = dict(current, _gpuDecode=gpu, _reuseTraining=trained,
                                   _onDecoder=lambda name: self._update(decoder=name))
                    s.analysis.automatic(current, progress, save=True)
                    trained = True
            except _UseReady:
                break
            except InterruptedError:
                raise
            except Exception:
                failed += 1
                if single:
                    raise ValueError("无法分析这条录像，请检查原片或手动标记击杀。")
                logging.exception("Auto Edit skipped an unreadable source")
            elapsed += length
            self._update(done=i+1, failed=failed, progress=.9 * elapsed / seconds)
        with self.lock:
            self.task.update(canFinish=False, deferred=len(missing)-self.task["done"])
        return True

    def _used(self, opts):
        return edit_review.Used(self.server.archive, self.store.used() if opts["excludeUsed"] else set())

    def _current(self, ticket):
        with self.lock:
            if not self.review or ticket != self.task["ticket"] or self.task["state"] != "done":
                raise ValueError(edit_review.STALE)
            return self.review

    def preview(self, ticket):
        return self._current(ticket).public()

    def confirm(self, ticket, items, export):
        # Called under management.serial(). Do not hold the worker lock during I/O.
        if type(export) is not bool or self.server.safe_mode:
            raise ValueError(autoedit._INVALID)
        review = self._current(ticket)
        s = self.server
        results, feedback = review.batch(s.archive, s.tracks, items, self._used(review.opts))
        result = results[0]
        if len(results) > 1:
            if export:
                raise ValueError(autoedit._INVALID)
            title = "Highlights · " + datetime.now().strftime("%Y-%m-%d %H.%M")
            sets = self.store.create_many([(f"{title} · {i:02d} of {len(results):02d}", "recent", group)
                                           for i, group in enumerate(results, 1)])
            self.changed()
            project = dict(sets[0], episodes=[p["id"] for p in sets])
        else:
            key = result["sources"][0]["id"]
            name = s.archive.get(key)["title"] if review.single else ""
            project = self._create(review.body["mode"], name, result)
        summary = review.audit(results)
        with self.lock:
            self.review = None
            self.task.update(review=False, project=project["id"], episodes=len(results), integrity=summary,
                             skipped=len(review.rows)-sum(len(g["sources"]) for g in results))
        try:
            if not review.single:
                s.cut_profiles.feedback(feedback)
        except (OSError, ValueError):
            logging.warning("Could not store selection preferences")
        if export:
            self._try_export(project)
        return project

    def _create(self, mode, name, result):
        if mode == "recent":
            name = "Highlights · " + datetime.now().strftime("%Y-%m-%d %H.%M")
        project = self.store.create((name or "Clip Archive")[:80], mode, result)
        self.changed()
        return project

    def _try_export(self, project):
        try:
            if self.server.automation.game:
                raise ValueError("游戏运行中，已保留工程，请稍后导出。")
            self.export(project)
        except Exception as exc:
            self._update(error=str(exc) if isinstance(exc, ValueError) else "工程已保存，请稍后重试导出。")

    def _run(self, body, analyze, export, preview, opts):
        s = self.server
        now = datetime.now()
        try:
            self._checkpoint()
            rows = autoedit.candidates(s.archive, body, now=now)
            used = self._used(opts)
            if analyze and self._complete_missing(
                    [c for c in rows if not edit_review.excluded(c, opts, used, before_analysis=True)],
                    body["mode"] == "single"):
                rows = autoedit.candidates(s.archive, body, now=now)
            self._checkpoint()
            self._update(phase="planning", progress=.92)
            plan = edit_review.Review(body, opts).prepare(s.archive, rows, s.cut_profiles, used, self._checkpoint)
            # Stopping early can change the reel. Always review partial results
            # before creating a project, even if Quick create requested MP4.
            if preview or self.ready.is_set():
                with self.lock:
                    if self.stop.is_set():
                        raise InterruptedError
                    self.review = plan
                    self.task.update(state="done", progress=1, review=True, export=export)
                return
            result, _ = plan.confirm(s.archive, s.tracks, plan.initial(), self._used(opts))
            self._checkpoint()
            with self.lock:
                if self.stop.is_set():
                    raise InterruptedError
                self.task.update(phase="saving", progress=.98)
            names = {c["id"]: c["title"] for c in rows}
            project = self._create(body["mode"], names.get(result["sources"][0]["id"]), result)
            self._update(project=project["id"], skipped=result.get("skipped", 0), integrity=plan.audit([result]))
            if export:
                with s.management.serial():
                    self._try_export(project)
            self._update(state="done", progress=1)
        except InterruptedError:
            self._update(state="cancelled")
        except (ValueError, LowSpace) as exc:
            self._update(state="error", error=str(exc))
        except Exception:
            logging.exception("Auto Edit request failed")
            self._update(state="error", error="自动剪辑未完成，请检查素材。")

    def export(self, project):
        if project["edit"].get("music"):
            raise ValueError("请先在声音面板重新选择配乐。")
        check_space(self.server.media.exports, True)
        return self.server.montage(dict(project["edit"]["body"], autoProject=project["id"],
                                        autoRevision=project["revision"]))

    def attach(self, key, path, revision, sources=None):
        self.store.attach(key, path, revision, sources)
        self.changed()

    def record_background(self, clip, best, path):
        """New-recording exports also remain editable at their original cut points."""
        ranges = best["ranges"]
        total = sum(round((p["end"]-p["start"])*60) for p in ranges)/60
        if not 0 < total <= MAX_DURATION or len(ranges) > MAX_PARTS:
            self.store.mark_used([clip])
            self.changed()
            return  # Leave long exports untouched outside the Studio timeline limits.
        parts = [dict(id=clip["id"], start=p["start"], end=p["end"], speed=1, volume=100)
                 for p in ranges]
        body = dict(preset="selection", ids=[clip["id"]], parts=parts, overlays=[], keyframes=[],
                    captions=[], effects=[], duration=max(180, ceil(total / 60) * 60),
                    aspect="source", fit="contain", quality="1080",
                    transition="cut", transitionMs=350, intro="", watermark="", gameVolume=100, musicVolume=40)
        project = self.store.create((clip["title"] or "Clip Archive")[:80], "background", dict(
            edit=dict(body=body, head=0, music=None),
            sources=[{k: clip[k] for k in ("id", "size", "mtime")}],
            duration=total, kills=best["kills"], matched=1, skipped=0))
        self.changed()
        self.attach(project["id"], path, project["revision"], project["sources"])
