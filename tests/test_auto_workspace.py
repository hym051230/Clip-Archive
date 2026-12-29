"""Auto Edit over loopback HTTP, with temporary, generated recordings only."""
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg
import numpy as np

from app import Server


class AutoEditHTTP(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        source = self.root / "Outplayed"
        for game, color in (("Apex Legends", "red"), ("Rainbow Six Siege", "blue")):
            video = source / game / f"{color}.mp4"
            video.parent.mkdir(parents=True)
            subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                "-f", "lavfi", "-i", f"color=c={color}:s=320x240:r=30:d=2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(video),
            ], check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        s = self.server = Server(self.root / "data", port=0)
        self.addCleanup(s.server_close)
        s.archive.set_roots([str(source)])
        s.archive.scan()
        self.rows = {c["game"]: c for c in s.archive.clips()}
        self.assertEqual(set(self.rows), {"apex", "r6"})
        s.preferences.encoder = "cpu"
        worker = threading.Thread(target=s.serve_forever, args=(.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(s.shutdown)

    def request(self, path, body=None, expected=200, headers=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            client.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                           {"Content-Type": "application/json", "Origin": self.server.url, **(headers or {})})
            response = client.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, (path, data[:240]))
            if response.getheader("Content-Type", "").startswith("application/json"):
                return json.loads(data)
            return data
        finally:
            client.close()

    def project(self, action, key=None, expected=200, **values):
        return self.request("/api/auto-project", dict(action=action, id=key, **values), expected)

    def generate(self, expected="done", **options):
        task = self.request("/api/auto-edit", options)
        self.assertEqual(task["state"], "running")
        self.server.workspace.worker.join(10)
        status = self.request("/api/status")["autoEdit"]
        self.assertEqual(status["ticket"], task["ticket"])
        self.assertEqual(status["state"], expected, status)
        return status

    def mark(self, game):
        clip = self.rows[game]
        self.server.archive.correct_events(clip, [dict(t=.5, kind="damage"), dict(t=1.2, kind="kill")])
        return clip["id"]

    def finished_job(self):
        for _ in range(300):
            job = self.request("/api/status")["job"]
            if job.get("state") != "running":
                break
            time.sleep(.1)
        self.assertEqual(job.get("state"), "done", job)
        return job

    def rendered(self, key):
        job = self.finished_job()
        self.assertEqual(job["project"], key)
        return Path(job["path"])

    def review(self, **options):
        task = self.generate(preview=True, analyze=False, **options)
        self.assertTrue(task["review"])
        self.assertEqual(task["project"], "")
        preview = self.project("preview", ticket=task["ticket"])
        self.assertNotIn(self.root.name, json.dumps(preview))
        return task["ticket"], preview["rows"]

    def test_preview_confirm_reorder_and_exclude_used_after_export(self):
        ids = {self.mark(game) for game in self.rows}
        filters = dict(minKills=1, sort="best", excludeUsed=True)
        ticket, rows = self.review(mode="recent", duration=480, filters=filters)
        self.assertEqual(self.request("/api/auto-projects"), [])
        self.assertEqual(self.project("usage")["items"], [])
        self.assertFalse(self.server.job)
        self.assertEqual({row["id"] for row in rows}, ids)
        for row in rows:
            self.assertTrue(row["selected"])
            self.assertEqual(row["kills"], 1)
            self.assertTrue(any(p["start"] <= 1.2 < p["end"] for p in row["styles"]["auto"]))
        choices = [dict(id=row["id"], style="auto") for row in reversed(rows)]
        choices[0]["style"] = "fast"
        payload = dict(ticket=ticket, items=choices, export=False)
        draft = self.project("confirm", **payload)
        self.assertEqual(draft["edit"]["body"]["duration"], 480)
        parts = draft["edit"]["body"]["parts"]
        self.assertEqual([part["id"] for part in parts], [c["id"] for c in choices])
        for part, row, choice in zip(parts, reversed(rows), choices):
            self.assertEqual({k: part[k] for k in ("start", "end")}, row["styles"][choice["style"]][0])
        self.assertEqual(self.project("usage")["items"], [])
        self.project("confirm", expected=400, **payload)
        self.assertEqual(len(self.request("/api/auto-projects")), 1)

        self.project("export", draft["id"], revision=draft["revision"])
        path = self.rendered(draft["id"])
        # Read one frame from each half to check the actual export, not just the saved order.
        channels = {self.rows["apex"]["id"]: 0, self.rows["r6"]["id"]: 2}
        with av.open(str(path)) as movie:
            offset = 0
            for part in parts:
                midpoint = offset + (part["end"] - part["start"]) / 2
                movie.seek(int(midpoint * av.time_base))
                frame = next(f for f in movie.decode(video=0) if f.time >= midpoint)
                rgb = frame.to_ndarray(format="rgb24")[frame.height // 2, frame.width // 2]
                self.assertGreater(rgb[channels[part["id"]]], 190)
                offset += part["end"] - part["start"]
        used = self.project("usage")["items"]
        self.assertEqual({row["id"] for row in used}, ids)
        self.assertNotIn(self.root.name, json.dumps(used))
        _, excluded = self.review(mode="recent", filters=filters)
        self.assertEqual({row["id"] for row in excluded}, ids)
        self.assertTrue(all(not row["selected"] and row["reason"] == "used" for row in excluded))
        _, allowed = self.review(mode="recent", filters=dict(filters, excludeUsed=False))
        self.assertEqual({row["id"] for row in allowed if row["selected"]}, ids)
        self.project("forget-used", choices[0]["id"])
        self.assertEqual([row["id"] for row in self.project("usage")["items"]], [choices[1]["id"]])
        self.project("clear-used")
        self.assertEqual(self.project("usage")["items"], [])
        self.assertTrue(path.exists())
        self.assertEqual(self.project("read", draft["id"])["output"], path.name)

    def test_single_preview_rejects_expired_tickets_and_replaced_recordings(self):
        key = self.mark("r6")
        options = dict(mode="single", id=key, duration=30)
        first, rows = self.review(**options)
        self.assertEqual([row["id"] for row in rows if row["selected"]], [key])
        second, _ = self.review(**options)
        payload = dict(items=[dict(id=key, style="auto")], export=False)
        self.project("confirm", ticket=first, expected=400, **payload)
        project = self.project("confirm", ticket=second, **payload)
        self.assertEqual(project["mode"], "single")
        self.assertEqual(project["edit"]["body"]["ids"], [key])
        third, _ = self.review(**options)
        Path(self.rows["r6"]["path"]).write_bytes(b"replaced after preview")
        self.project("confirm", ticket=third, expected=400, **payload)
        self.assertEqual(len(self.request("/api/auto-projects")), 1)
        self.assertEqual(self.project("usage")["items"], [])

    def test_studio_preview_does_not_count_but_actual_export_invalidates_an_open_review(self):
        first, other = self.mark("apex"), self.mark("r6")
        ticket, rows = self.review(mode="recent", filters={"excludeUsed": True})
        body = dict(preset="selection", ids=[first], quality="720",
                    parts=[dict(id=first, start=0, end=1.5)],
                    overlays=[dict(id=other, start=0, end=1, at=0, width=25, corner="tr")])
        self.request("/api/montage-preview", body)
        self.assertEqual(self.finished_job()["kind"], "preview")
        self.assertEqual(self.project("usage")["items"], [])
        self.request("/api/montage", body)
        self.assertTrue(Path(self.finished_job()["path"]).exists())
        self.assertEqual({row["id"] for row in self.project("usage")["items"]}, {first, other})
        self.project("confirm", ticket=ticket, expected=400,
                     items=[dict(id=row["id"], style="auto") for row in rows])
        self.assertFalse(self.request("/api/auto-projects"))

    def test_single_edit_save_reopen_rename_and_remove(self):
        source = self.mark("apex")
        task = self.generate(mode="single", id=source, duration=30)
        key = task["project"]
        first = self.project("read", key)
        self.assertEqual(first["edit"]["body"]["ids"], [source])
        self.assertEqual(first["mode"], "single")
        self.assertEqual(first["kills"], 1)
        self.assertEqual(first["output"], "")
        self.assertNotIn("edit", self.request("/api/auto-projects")[0])
        edit = first["edit"]
        edit["body"].update(gameVolume=58, musicVolume=29, aspect="9:16")
        edit["music"] = dict(start=1, at=0, sync=False)
        saved = self.project("save", key, revision=1, edit=edit, sources=first["sources"])
        self.assertEqual(self.project("read", key), saved)
        self.project("rename", key, revision=1, name="stale", expected=400)
        self.project("export", key, revision=2, expected=400)  # reconnect music first
        named = self.project("rename", key, revision=2, name="已完成")
        self.assertEqual((named["name"], named["aspect"]), ("已完成", "9:16"))
        self.project("remove", key, revision=named["revision"])
        self.assertEqual(self.request("/api/auto-projects"), [])
        self.assertTrue(Path(self.rows["apex"]["path"]).exists())

    def test_recent_two_sources_real_render_range_read_and_reveal(self):
        expected_ids = {self.mark(game) for game in self.rows}
        task = self.generate(mode="recent", period="7d", duration=30, transition="fade", export=True)
        self.assertFalse(task["error"], task)
        key = task["project"]
        path = self.rendered(key)
        project = self.project("read", key)
        self.assertEqual(project["mode"], "recent")
        self.assertEqual(set(project["edit"]["body"]["ids"]), expected_ids)
        self.assertEqual((project["kills"], project["parts"]), (2, 2))
        self.assertEqual(project["outputRevision"], project["revision"])
        self.assertEqual(path.name, project["output"])
        self.assertEqual(path.parent, self.server.media.exports)
        with av.open(str(path)) as source:
            stream = source.streams.video[0]
            video = stream.cctx if hasattr(stream, "cctx") else stream.codec_context
            self.assertEqual((video.width, video.height), (1920, 1080))
            self.assertEqual(len(source.streams.audio), 1)
            self.assertAlmostEqual(source.duration / av.time_base, project["duration"], delta=.15)
        route = "/auto-output/" + key
        self.assertEqual(self.request(route, expected=206, headers={"Range": "bytes=4-7"}), b"ftyp")
        with patch("app.reveal") as reveal:
            self.project("reveal", key)
            reveal.assert_called_once_with(path)
        self.project("remove", key, revision=project["revision"])
        self.request(route, expected=404)
        self.assertTrue(path.exists())

    def test_reedit_project_reconnect_local_audio_and_render_actual_mix(self):
        # Two test tones make an accidentally unmuted source easy to detect.
        source = self.mark("r6")
        key = self.generate(mode="single", id=source)["project"]
        first = self.project("read", key)
        edit = first["edit"]
        edit["body"].update(quality="720", gameVolume=0, musicVolume=70)
        edit["music"] = dict(start=0, at=0, sync=False)
        self.project("save", key, revision=1, edit=edit, sources=first["sources"])
        restored = self.project("read", key)
        linked = dict(restored["edit"]["body"], autoProject=key, autoRevision=restored["revision"])
        self.request("/api/montage", linked, expected=400)
        tone = self.root / "test.wav"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
                        "-f", "lavfi", "-i", "sine=frequency=880:duration=3", str(tone)],
                       check=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with patch("app.choose_folder", return_value=str(tone)):
            audio = self.request("/api/music", {})
        payload = dict(linked, music=audio["token"], musicAt=0, musicStart=0, sync=False)
        self.request("/api/montage", dict(payload, autoRevision=1), expected=400)
        self.request("/api/montage", dict(payload, parts=[]), expected=400)
        self.request("/api/montage", payload)
        path = self.rendered(key)
        samples = subprocess.check_output([
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
            "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "8000", "-f", "f32le", "pipe:1"
        ], timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        signal = np.frombuffer(samples, dtype="<f4")
        magnitude = np.abs(np.fft.rfft(signal))
        frequency = np.fft.rfftfreq(signal.size, 1 / 8000)
        self.assertAlmostEqual(float(frequency[magnitude.argmax()]), 880, delta=3)
        self.assertGreater(magnitude.max(), 10 * magnitude[np.abs(frequency-440) < 3].max())
        final = self.project("read", key)
        self.assertNotIn(audio["token"], json.dumps(final))
        self.assertEqual(final["outputRevision"], restored["revision"])

    def test_unanalysed_source_is_analysed_once_and_manual_zero_stays_blocked(self):
        clip = self.rows["r6"]

        def analyze(current, progress, save):
            self.assertTrue(save)
            progress(.5)
            result = dict(labels={}, events=[dict(t=1.25, kind="kill", score=1)],
                          editVersion=6, complete=True)
            self.server.archive.save_analysis(current, result)
            self.server.refresh()
            return result

        with patch.object(self.server.analysis, "automatic", side_effect=analyze) as auto:
            task = self.generate(mode="single", id=clip["id"])
            self.assertEqual((task["done"], task["total"]), (1, 1))
            self.server.archive.update(clip["id"], {"kills": 0})
            self.generate(expected="error", mode="single", id=clip["id"], export=True)
            self.assertEqual(auto.call_count, 1)
        self.assertEqual(len(self.request("/api/auto-projects")), 1)
        self.assertFalse(self.server.job)

    def test_gpu_selection_and_software_retry_status(self):
        self.assertFalse(self.request("/api/status")["settings"]["gpuAnalysis"])
        self.request("/api/settings", {"gpuAnalysis": 1}, expected=400)
        state = self.request("/api/settings", {"gpuAnalysis": True})["settings"]
        self.assertTrue(state["gpuAnalysis"])
        self.assertEqual(state["encoder"], "cpu")
        with patch("frames._gpu_options", side_effect=RuntimeError("unsupported")) as attempt:
            task = self.generate(expected="error", mode="single", id=self.rows["apex"]["id"])
        attempt.assert_called_once()
        self.assertTrue(task["gpuRequested"])
        self.assertEqual((task["decoder"], task["failed"]), ("cpu", 0))
        self.assertEqual(task["done"], 1)
        self.assertFalse(self.server.job)  # synthetic color has no credited kills

    def test_use_ready_interrupts_only_current_analysis_and_still_opens_review(self):
        first = self.mark("r6")
        waiting, release = threading.Event(), threading.Event()

        def analyze(current, progress, save):
            self.assertEqual(current["id"], self.rows["apex"]["id"])
            current["_onDecoder"]("cpu")
            progress(.55)
            waiting.set()
            release.wait(5)
            progress(.7)
            self.fail("partial events must not be saved")

        with patch.object(self.server.analysis, "automatic", side_effect=analyze):
            task = self.request("/api/auto-edit", {"mode":"recent", "export":True})
            try:
                self.assertTrue(waiting.wait(3))
                status = self.request("/api/status")["autoEdit"]
                self.assertAlmostEqual(status["progress"], .45)
                self.assertAlmostEqual(status["position"], status["currentSeconds"] / 2)
                self.project("use-ready", ticket="old", expected=400)
                self.project("use-ready", ticket=task["ticket"])
            finally:
                release.set()
            self.server.workspace.worker.join(5)
        status = self.request("/api/status")["autoEdit"]
        self.assertEqual((status["state"],status["failed"],status["deferred"]), ("done",0,1))
        preview = self.project("preview", ticket=task["ticket"])
        self.assertIn(first, [row["id"] for row in preview["rows"]])
        self.assertFalse(self.server.archive.analysis(self.rows["apex"]["id"]))
        self.assertFalse(self.server.job)
        self.project("use-ready", ticket=task["ticket"], expected=400)

    def test_cancel_while_waiting_for_decode_slot(self):
        with self.server.analysis.work_slot:
            task = self.request("/api/auto-edit", {"mode":"single", "id":self.rows["apex"]["id"]})
            for _ in range(100):
                if self.server.workspace.status()["phase"] == "analysis":
                    break
                time.sleep(.01)
            self.project("use-ready", ticket=task["ticket"], expected=400)
            self.project("cancel", ticket=task["ticket"])
            self.server.workspace.worker.join(2)
            self.assertEqual(self.server.workspace.status()["state"], "cancelled")

    def test_game_pauses_analysis_and_only_current_ticket_can_cancel(self):
        self.server.automation.game = "Apex Legends"
        body = dict(mode="single", id=self.rows["apex"]["id"])
        with patch.object(self.server.analysis, "automatic") as auto:
            ticket = self.request("/api/auto-edit", body)["ticket"]
            self.assertTrue(self.request("/api/status")["upgradeBusy"])
            self.request("/api/auto-edit", body, expected=400)
            self.project("cancel", ticket="stale", expected=400)
            self.project("cancel", ticket=ticket)
            self.server.workspace.worker.join(4)
            self.assertEqual(self.request("/api/status")["autoEdit"]["state"], "cancelled")
            auto.assert_not_called()
        self.assertFalse(self.request("/api/auto-projects"))

    def test_busy_export_retains_draft_and_stale_recordings_cannot_render(self):
        source = self.mark("r6")
        self.server.job = {"state": "running"}
        task = self.generate(mode="single", id=source, export=True)
        self.assertTrue(task["error"])
        self.server.job = {}
        path = Path(self.rows["r6"]["path"])
        path.write_bytes(b"replaced")
        self.project("export", task["project"], revision=1, expected=400)
        self.assertEqual(len(self.request("/api/auto-projects")), 1)
        self.assertEqual(self.project("usage")["items"], [])
        self.assertFalse(self.server.job)

    def test_background_output_keeps_exact_disjoint_intervals(self):
        clip = self.rows["r6"]
        output = self.server.media.exports / "background.mp4"
        output.write_bytes(Path(clip["path"]).read_bytes())
        ranges = [dict(start=.1, end=.5), dict(start=1.1, end=1.9)]
        self.server.automation.on_export(clip, dict(ranges=ranges, kills=1), output)
        summary, = self.request("/api/auto-projects")
        self.assertEqual((summary["mode"], summary["output"]), ("background", output.name))
        result = self.project("read", summary["id"])
        parts = result["edit"]["body"]["parts"]
        self.assertEqual([(p["start"], p["end"]) for p in parts], [(.1, .5), (1.1, 1.9)])
        self.assertEqual([row["id"] for row in self.project("usage")["items"]], [clip["id"]])
