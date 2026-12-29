"""Studio 3.0 integration checks with temporary media and a loopback-only server."""
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg

from app import Server
import montage_render
from studio_jobs import Blocks


class StudioJobs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "Medal" / "Rainbow Six Siege" / "practice.mp4"
        self.source.parent.mkdir(parents=True)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error",
                        "-f", "lavfi", "-i", "color=blue:s=160x120:r=60:d=2",
                        "-f", "lavfi", "-i", "sine=frequency=460:d=2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1",
                        "-c:a", "aac", str(self.source)],
                       check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        s = self.server = Server(self.root / "data", port=0)
        self.addCleanup(s.server_close)
        s.archive.set_roots([str(self.source.parent.parent)])
        s.archive.scan()
        self.clip, = s.archive.clips()
        key = self.clip["id"]
        self.body = dict(preset="selection", ids=[key], parts=[dict(id=key, start=0, end=.3)],
                         quality="720", aspect="4:3", duration=30)
        s.preferences.encoder = "cpu"
        service = threading.Thread(target=s.serve_forever, args=(.03,), daemon=True)
        service.start()
        self.addCleanup(service.join, 4)
        self.addCleanup(s.shutdown)
        self.addCleanup(self.finish)

    def finish(self):
        self.server.closing.set()
        worker = self.server.renders.worker
        if worker:
            worker.join(4)
        for _ in range(300):
            if self.server.job.get("state") != "running":
                return
            time.sleep(.05)

    def api(self, route, body=None, expected=200):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)) as c:
            c.request("GET" if body is None else "POST", "/api/" + route,
                      None if body is None else json.dumps(body),
                      {"Origin": self.server.url, "Content-Type": "application/json"})
            response = c.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, data[:220])
            return json.loads(data)

    def queue(self, action="add", **kwargs):
        return self.api("studio-queue", dict(action=action, **kwargs))

    def wait_for_jobs(self, count):
        end = time.monotonic() + 25
        while time.monotonic() < end:
            status = self.api("status")
            q = status["renderQueue"]
            if len(q["recent"]) >= count:
                return q
            time.sleep(.05)
        self.fail("Queue did not finish: " + str(q))

    def test_remove_waiting_and_export_two_distinct_files_serially(self):
        self.server.automation.game = "R6"
        ids = [self.queue(edit=self.body)["items"][-1]["id"] for _ in range(3)]
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(self.api("status")["upgradeBusy"])
        remaining = self.queue("remove", id=ids[1])
        self.assertEqual([r["id"] for r in remaining["items"]], ids[::2])
        self.server.automation.game = ""
        status = self.wait_for_jobs(2)
        self.assertFalse(status["items"])
        self.assertEqual([r["id"] for r in status["recent"]], [ids[2], ids[0]])
        self.assertFalse(any(r["failed"] for r in status["recent"]), status)
        self.assertNotIn(str(self.root), json.dumps(status))
        self.assertEqual(len({r["file"] for r in status["recent"]}), 2)
        for row in status["recent"]:
            with av.open(str(self.server.media.exports / row["file"])) as result:
                self.assertEqual(result.streams.video[0].frames, 18)
                self.assertAlmostEqual(float(result.streams.audio[0].duration *
                                             result.streams.audio[0].time_base), .3, delta=.005)

    def test_queued_mute_survives_recorder_preference_change(self):
        s = self.server
        s.automation.game = "R6"
        source = self.clip["source"]
        def select(mode):
            s.audio_profiles.configure(dict(profiles={source:dict(mode=mode, levels=[100, 0])}))
        select("mute")
        self.queue(edit=self.body)
        select("first")
        s.automation.game = ""
        job, = self.wait_for_jobs(1)["recent"]
        self.assertFalse(job["failed"], job)
        with av.open(str(s.media.exports / job["file"])) as result:
            samples = [float(abs(f.to_ndarray()).max()) for f in result.decode(audio=0)]
            self.assertLess(max(samples), .0001)

    @patch("app.logging.exception")
    def test_muted_source_replaced_without_rescan(self, expected_error):
        self.server.automation.game = "R6"
        self.queue(edit=dict(self.body, gameVolume=0))
        updated = self.source.stat().st_mtime + 5
        os.utime(self.source, (updated, updated))
        self.server.automation.game = ""
        job, = self.wait_for_jobs(1)["recent"]
        self.assertTrue(job["failed"])
        self.assertFalse(list(self.server.media.exports.glob("*.mp4")))

    def test_changed_source_invalidates_waiting_export(self):
        self.server.automation.game = "R6"
        self.queue(edit=self.body)
        updated = self.source.stat().st_mtime + 5
        os.utime(self.source, (updated, updated))
        self.server.archive.scan_paused = lambda: False
        self.server.archive.scan()
        self.server.automation.game = ""
        job, = self.wait_for_jobs(1)["recent"]
        self.assertTrue(job["failed"])
        self.assertFalse(list(self.server.media.exports.glob("*.mp4")))

    @patch("app.logging.exception")
    def test_workbench_mix_still_checks_file_version_without_rescan(self, expected_error):
        self.server.automation.game = "R6"
        mix = {self.clip["id"]: dict(levels=[85], mic=-1, denoise=False)}
        desk = dict(clips=mix, duck=False, level=False, limit=False)
        self.queue(edit=dict(self.body, audioDesk=desk))
        updated = self.source.stat().st_mtime + 5
        os.utime(self.source, (updated, updated))
        self.server.automation.game = ""
        job, = self.wait_for_jobs(1)["recent"]
        self.assertTrue(job["failed"])
        self.assertFalse(list(self.server.media.exports.glob("*.mp4")))

    def test_resume_reuses_only_complete_blocks(self):
        cache = self.root / "cache"
        exports = self.root / "exports"
        settings = dict(quality="720", encoder="cpu", _blocks=cache, preview=True)
        parts = [dict(path=str(self.source), start=i/10, end=i/10+.2) for i in range(7)]
        with self.assertRaises(InterruptedError):
            montage_render.render_montage(exports, parts, settings, lambda _: None,
                                          cancel=lambda: any(cache.glob("*.mov")))
        block, = cache.glob("*.mov")
        with av.open(str(block)) as movie:
            self.assertEqual(movie.streams.video[0].frames, 60)
        self.assertFalse(list(exports.iterdir()))
        # A fresh invocation should render only the two remaining excerpts
        # plus the final assembly. Count actual render work, not cache probes.
        original = montage_render._render
        with patch.object(montage_render, "_render", wraps=original) as render:
            result = montage_render.render_montage(exports, parts, settings, lambda _: None)
        batches = [len(call.args[1]) for call in render.call_args_list if not call.args[9]]
        self.assertEqual(batches, [2])
        self.assertFalse(list(cache.glob("*.mov")))
        with av.open(str(result)) as movie:
            self.assertEqual(movie.streams.video[0].frames, 84)
            audio = movie.streams.audio[0]
            self.assertAlmostEqual(float(audio.duration * audio.time_base), 1.4, delta=.004)

    def test_cache_keys_follow_source_version_mix_and_join(self):
        cache = Blocks(self.root / "blocks")
        part = montage_render._Part(str(self.source), 0, 60, 0, 4/3)
        def target(joins=(), **opts):
            return cache.target([part], joins, (960, 720), "blur", opts, "cpu", False)
        first = target()
        self.assertNotEqual(first, target(audioDesk={"level": True}))
        self.assertNotEqual(first, target((1,)))
        part.volume = .5
        self.assertNotEqual(first, target())
        part.volume = 1
        with self.source.open("ab") as file:
            file.write(b"fixture")
        self.assertNotEqual(first, target())
        first.write_bytes(b"incomplete")
        self.assertFalse(cache.recover(first, self.root / "copy.mov", 60, set(), montage_render._block_signature))

    def test_history_is_bounded_restorable_and_removed_with_project(self):
        store = self.server.workspace.store
        sources = [{k:self.clip[k] for k in ("id", "mtime", "size")}]
        project = store.create("Studio", "single", dict(edit=dict(body=self.body), duration=.3, kills=0,
                                                         matched=1, skipped=0, sources=sources))
        key = project["id"]
        def action(name, revision, expected=200, **kwargs):
            return self.api("auto-project", dict(action=name, id=key, revision=revision, **kwargs), expected)
        for i in range(1, 11):
            edit = deepcopy(project["edit"])
            edit["body"]["gameVolume"] = i
            project = action("save", i, edit=edit, sources=sources)
            self.assertEqual(project["revision"], i+1)
        records = action("versions", 11)
        self.assertEqual([r["revision"] for r in records], list(range(10, 2, -1)))
        action("revision", 11, 400, previous=2)
        action("versions", 10, 400)
        restored = action("revision", 11, previous=7)
        self.assertEqual(restored["edit"]["body"]["gameVolume"], 6)
        final = action("save", 11, **restored)
        self.assertEqual(final["revision"], 12)
        self.assertEqual(final["edit"]["body"]["gameVolume"], 6)
        self.assertTrue(action("remove", 12)["removed"])
        with closing(sqlite3.connect(store.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM versions WHERE id=?", (key,)).fetchone()[0], 0)
        self.assertTrue(self.source.is_file())
