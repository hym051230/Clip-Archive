"""End-to-end requests against an isolated library on a temporary loopback port."""

import gzip
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
import wave

import imageio_ffmpeg

from app import Server, choose_folder, existing_library
from music import Soundtracks
import soundfx


class FolderPickerTests(unittest.TestCase):
    def setUp(self):
        self.picker = r"C:\Clip Archive\Clip Archive.exe"
        environment = patch("app.os")
        system = environment.start()
        self.addCleanup(environment.stop)
        system.name = "nt"
        system.environ = {"CLIP_ARCHIVE_PICKER": self.picker}
        self.system = system
        runner = patch("app.subprocess.run")
        self.run_picker = runner.start()
        self.addCleanup(runner.stop)

    def test_native_folder_and_cancel(self):
        for directory in (r"D:\录像\Apex Legends", ""):
            with self.subTest(directory=directory):
                self.run_picker.return_value = subprocess.CompletedProcess([], 0, directory.encode("utf-8"))
                self.assertEqual(choose_folder(), directory)
                self.assertEqual(self.run_picker.call_args.args[0], [self.picker, "--choose"])
                self.assertEqual(self.run_picker.call_args.kwargs["stdout"], subprocess.PIPE)

    def test_native_failure_is_not_cancellation(self):
        self.run_picker.return_value = subprocess.CompletedProcess([], 1, b"")
        with self.assertRaises(ValueError):
            choose_folder()
        self.run_picker.side_effect = FileNotFoundError()
        with self.assertRaises(ValueError):
            choose_folder()

    def test_source_uses_tk_without_picker(self):
        self.system.environ.clear()

        def select(command, **kwargs):
            self.assertEqual(command[-2], "--choose")
            self.assertEqual(Path(command[1]).name, "app.py")
            Path(command[-1]).write_text("测试", encoding="utf-8")

        self.run_picker.side_effect = select
        self.assertEqual(choose_folder(), "测试")


class HTTPTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.root = self.base / "Outplayed"
        self.video = self.root / "Apex Legends" / "测试.mp4"
        self.video.parent.mkdir(parents=True)
        subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(self.video),
        ], check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        server = Server(self.base / "data", port=0)
        self.server = server
        self.addCleanup(server.server_close)
        server.archive.set_roots([str(self.root)])
        server.archive.scan()
        self.clip_id = server.archive.clips()[0]["id"]
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)

    def request(self, path, payload=None, headers=None, expected=200, *, head=False):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=15)
        post = payload is not None
        defaults = {"Host": f"127.0.0.1:{self.port}"}
        if post:
            defaults.update({"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"})
        try:
            connection.request("POST" if post else "HEAD" if head else "GET", path,
                               payload if isinstance(payload, bytes) else json.dumps(payload) if post else None,
                               {**defaults, **(headers or {})})
            response = connection.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, (path, data[:200]))
            return response.headers, data
        finally:
            connection.close()

    def api(self, path, payload=None):
        return json.loads(self.request(path, payload)[1])

    def test_discovery_does_not_change_imported_folders(self):
        self.request("/api/discovery", dict(action="quick", roots=[]), expected=400)
        self.request("/api/discovery", dict(action="deep", roots=["relative"]), expected=400)
        self.api("/api/discovery", dict(action="deep", roots=[str(self.base)]))
        self.server.discovery.worker.join(3)
        result = self.api("/api/discovery")
        self.assertEqual(result["state"], "done")
        self.assertEqual([(r["source"], r["count"]) for r in result["results"]], [("Outplayed", 1)])
        self.assertEqual(self.server.archive.roots(), [str(self.root)])
        self.assertEqual(self.api("/api/recorders")["stats"]["Outplayed"]["count"], 1)
        recent = self.api("/api/recent")["clips"]
        self.assertEqual([c["id"] for c in recent], [self.clip_id])
        self.assertNotIn("_hud", recent[0])

    def test_game_blocks_search_and_audition_but_allows_deferring_welcome(self):
        self.server.automation.game = "Apex Legends"
        self.server.onboarding = True
        self.request("/api/discovery", dict(action="quick"), expected=400)
        self.request("/api/audition", dict(id=self.clip_id, track=0, start=0, seconds=1), expected=400)
        self.request("/api/roots", dict(roots=[str(self.root)]), expected=400)
        state = self.api("/api/roots", dict(roots=[]))
        self.assertFalse(state["welcome"] or state["scanning"])

    def test_audio_preview_and_per_recorder_export(self):
        request = dict(id=self.clip_id, track=0, start=0, seconds=.25, denoise=True)
        sample = self.api("/api/audition", request)
        self.assertEqual(sample["frames"], sample["rate"] // 4)
        self.request("/api/audition", dict(request, seconds=9), expected=400)
        folder = self.base / "rendered"
        folder.mkdir()
        options = dict(destination=str(folder), height=720, limit=10)
        self.api("/api/recorders", dict(source="Outplayed", options=options))
        self.request("/api/roots", dict(roots=[" " + str(folder) + " "]), expected=400)
        clip = self.server.archive.get(self.clip_id)
        self.server.preferences.encoder = "cpu"
        path = self.server._export(clip, dict(start=0, end=1.5, audio=0, limit=10), lambda x: None)
        self.assertEqual(Path(path).parent, folder)
        self.assertGreater(Path(path).stat().st_size, 0)
        self.assertNotEqual(self.server.recorders.destination("Medal"), folder)

    def test_audio_preferences_api_and_single_export_override(self):
        url = f"/audio-options/{self.clip_id}"
        profile = dict(mode="mute", levels=[100, 0])
        self.api("/api/audio-profiles", dict(profiles={"Outplayed": profile}))
        self.request("/api/audio-profiles", dict(profiles={
            "Outplayed": dict(profile, mode="first"), "NVIDIA": dict(profile, mode="invalid"),
        }), expected=400)
        prefs = self.api("/api/status")["settings"]["audioProfiles"]
        self.assertEqual(prefs["Outplayed"], profile)
        self.assertEqual(prefs["Medal"]["mode"], "auto")
        data = self.api(url + "?selection=1")
        self.assertEqual(data["tracks"], self.api(url))
        self.assertEqual(data["selection"]["audio"], -1)
        clip = self.server.archive.get(self.clip_id)
        options = dict(start=.3, end=1.8, limit=10)
        with patch.object(self.server.media, "export", return_value=self.video) as export:
            self.server._export(clip, options, lambda x: None)
            self.assertEqual(export.call_args.args[5], -1)
            self.server._export(clip, dict(options, audio=0), lambda x: None)
            self.assertEqual(export.call_args.args[5], 0)
        self.assertEqual(self.api(url + "?selection=1")["selection"]["audio"], -1)

    def test_v110_profile_in_suggestions_and_successful_exports(self):
        prefs = self.api("/api/status")["settings"]["cutProfiles"]
        profile = dict(prefs["apex"]["profile"], before=1, after=.25, learn=True)
        self.api("/api/cut-profile", dict(game="apex", profile=profile))
        self.request("/api/cut-profile", dict(game="r6", profile=dict(profile, before=False)), expected=400)
        self.request("/api/cuts", dict(id=self.clip_id, after=-1), expected=400)
        info = self.api("/api/cuts", dict(id=self.clip_id))
        self.assertEqual(info["profile"]["before"], 1)
        self.assertEqual(self.api("/api/cuts", dict(id=self.clip_id, before=.75))["profile"]["before"], .75)
        clip = self.server.archive.get(self.clip_id)
        opts = dict(start=.3, end=1.8, limit=10, audio=0,
                    adjustedFrom=dict(start=.5, end=1.7, profile=info["profile"]))
        with patch.object(self.server.media, "export", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.server._export(clip, opts, lambda x: None)
        self.assertEqual(self.server.cut_profiles.status()["apex"]["count"]["before"], 0)
        with patch.object(self.server.media, "export", return_value=self.video):
            self.server._export(clip, opts, lambda x: None)
        self.assertEqual(self.server.cut_profiles.status()["apex"]["count"]["before"], 1)

    def test_diagnostic_report_has_no_user_strings(self):
        private = "sensitive@example.invalid"
        self.server.job = dict(title=private, path=str(self.video), error=private, state="error")
        (self.base / "data" / "app.log").write_text("ERROR:root:Export failed\n" + private, encoding="utf-8")
        self.request("/api/diagnostics", {"path":private}, expected=400)
        report = self.api("/api/diagnostics", {})["report"]
        self.assertEqual(report["recentErrors"]["Export failed"], 1)
        file, = self.server.media.exports.glob("Clip-Archive-diagnostics-*.json")
        text = file.read_text("utf-8")
        self.assertNotIn(private, text)
        self.assertNotIn(self.base.name, text)
        self.assertEqual(json.loads(text), report)

    def test_grid_matches_library_and_invalidates_on_changes_only(self):
        def grid():
            headers, body = self.request("/api/library?view=grid", headers={"Accept-Encoding":"br, gzip"})
            self.assertEqual(headers["Content-Encoding"], "gzip")
            return json.loads(gzip.decompress(body))

        def wait():
            deadline = time.monotonic() + 8
            while self.server.scanning and time.monotonic() < deadline:
                time.sleep(.015)
            self.assertFalse(self.server.scanning)
            self.assertFalse(self.server.error)

        first = grid()
        self.assertEqual(first["clips"], self.api("/api/library")["clips"])
        with patch.object(self.server.archive, "iter_clips", side_effect=AssertionError("Cache miss")):
            self.api("/api/scan", {})
            wait()
            self.assertEqual(first, grid())
        self.api("/api/edit", {"id":self.clip_id, "fields":{"favorite":True}})
        self.assertTrue(grid()["clips"][0]["favorite"])
        path = str(self.root)
        self.request("/api/roots", {"roots":[path], "sources":{path:"invalid"}}, expected=400)
        self.api("/api/roots", {"roots":[path], "sources":{path:"NVIDIA"}})
        wait()
        view = grid()
        self.assertEqual(view["rootSources"], {path:"NVIDIA"})
        self.assertEqual(view["clips"][0]["source"], "NVIDIA")
        self.assertTrue(view["clips"][0]["favorite"])
        self.api("/api/roots", {"roots":[], "sources":{}})
        wait()
        self.assertEqual(grid()["clips"], [])
        self.assertNotIn("Content-Encoding",self.request("/api/library?view=grid",
                                                       headers={"Accept-Encoding":"gzip;q=0"})[0])

    def test_desktop_sync_roundtrip_restart_and_legacy_grid(self):
        route = "/api/library?view=sync"
        first = self.api(route)
        self.assertNotIn("base", first)
        self.assertEqual(first["clips"], self.api("/api/library")["clips"])
        self.assertEqual(first["epoch"], self.api("/api/status")["epoch"])
        self.assertEqual(first["epoch"], self.api("/api/recent")["epoch"])
        cursor = route + "&since={revision}&epoch={epoch}".format(**first)
        unchanged = self.api(cursor)
        self.assertEqual(unchanged["base"], first["revision"])
        self.assertEqual(unchanged["clips"], [])
        self.assertEqual(unchanged["removed"], [])
        self.assertNotIn("order", unchanged)

        self.api("/api/edit", {"id": self.clip_id, "fields": {"favorite": True}})
        self.api("/api/events", {"id": self.clip_id, "events": [dict(kind="kill", t=.5)]})
        headers, body = self.request(cursor, headers={"Accept-Encoding": "br, gzip"})
        self.assertEqual(headers["Content-Encoding"], "gzip")
        diff = json.loads(gzip.decompress(body))
        self.assertEqual(diff["base"], first["revision"])
        self.assertEqual(diff["revision"], first["revision"] + 2)
        self.assertNotIn("order", diff)
        clip, = diff["clips"]
        self.assertNotIn("_hud", clip)
        self.assertTrue(clip["favorite"])
        self.assertEqual(clip["clipKills"], 1)
        self.assertEqual(self.api(cursor), diff)

        # A reader with no valid baseline must never see a cached patch.
        for url in (cursor.replace(first["epoch"], "previous-process"),
                    cursor + "&since=0", route + "&since=0", route + "&epoch=" + first["epoch"] + "&since=-1"):
            full = self.api(url)
            self.assertNotIn("base", full)
            self.assertEqual(full["clips"], [clip])
        headers, body = self.request("/api/library?view=grid", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(json.loads(gzip.decompress(body)), full)
        self.request(cursor, headers={"Sec-Fetch-Site": "cross-site"}, expected=403)

    def test_update_actions_never_take_a_client_path_or_url(self):
        self.request("/api/download-update", {"url":"file:///external"}, expected=400)
        self.request("/api/reveal-update", {"path":"external.exe"}, expected=400)
        with patch.object(self.server.preferences, "download", return_value={"ok":True}) as download:
            self.assertTrue(self.api("/api/download-update", {})["ok"])
            download.assert_called_once_with()
        asset = self.base / "verified.exe"
        with patch.object(self.server.preferences, "downloaded_file", return_value=asset), patch("app.reveal") as reveal:
            self.assertEqual(self.api("/api/reveal-update", {}), {})
            reveal.assert_called_once_with(asset)

    def test_insights_assets_and_private_recap_export(self):
        import base64
        import cv2
        import numpy as np
        _, home = self.request("/")
        for name in ("insights.js", "poster.js", "dashboard.js", "themes.js", "themes.css", "dashboard.css"):
            self.assertIn(("/" + name).encode(), home)
            headers, body = self.request("/" + name)
            self.assertGreater(len(body), 100)
            self.assertIn("css" if name.endswith("css") else "javascript", headers["Content-Type"])
        frame = np.zeros((1440, 1080, 3), dtype=np.uint8)
        frame[100:450, 160:450] = [255, 180, 70]
        png = base64.b64encode(cv2.imencode(".png", frame)[1]).decode()
        message = dict(year=2025, png="data:image/png;base64," + png)
        self.request("/api/report", message, headers={"Origin":"https://example.org"}, expected=403)
        self.request("/api/report", dict(message, path="outside.png"), expected=400)
        self.request("/api/report", dict(message, year="2025"), expected=400)
        report = self.api("/api/report", message)
        self.assertEqual(set(report), {"name"})
        path = self.base / "data" / "exports" / report["name"]
        self.assertTrue(path.is_file())
        self.assertTrue(np.array_equal(frame, cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)))

    def test_music_and_montage(self):
        self.request("/montage.js")
        self.request("/api/music", {"path": str(self.video)}, expected=400)
        with patch("app.choose_folder", return_value=""):
            self.assertTrue(self.api("/api/music", {})["cancelled"])
        body = dict(preset="selection", ids=[self.clip_id], quality="720", aspect="4:3")
        draft = self.api("/api/montage-plan", body)
        self.assertEqual(draft["matched"], 1)
        self.request("/api/montage", body, expected=400)
        job = self.api("/api/montage", dict(body, parts=draft["parts"]))
        self.assertEqual(job["kind"], "montage")
        for _ in range(200):
            job = self.api("/api/status")["job"]
            if job["state"] != "running":
                break
            time.sleep(.1)
        self.assertEqual(job["state"], "done", job)
        self.assertTrue(Path(job["path"]).is_file())

    def test_studio_sounds_are_only_builtin_wavs(self):
        for name in ("hit", "click", "whoosh", "chime"):
            with self.subTest(name=name):
                url = "/studio-sound/" + name
                headers, data = self.request(url)
                self.assertEqual(headers.get_content_type(), "audio/wav")
                self.assertEqual(data, soundfx.wav_bytes(name))
                self.assertEqual(data[:4], b"RIFF")
                head, empty = self.request(url, head=True)
                self.assertEqual(empty, b"")
                self.assertEqual(head["Content-Type"], headers["Content-Type"])
                self.assertEqual(int(head["Content-Length"]), len(data))
        for name in ("", "unknown", "click.wav", "../hit", "CLICK", "%2Fclick"):
            self.request("/studio-sound/" + name, expected=404)
        self.request("/studio-sound/hit", headers={"Sec-Fetch-Site": "cross-site"}, expected=403)

    def test_studio_music_range_requires_a_current_local_selection(self):
        track = self.base / "测试音频.WAV"
        with wave.open(str(track), "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            out.writeframes(bytes(range(256)) * 250)
        original = track.read_bytes()
        with patch("app.choose_folder", return_value=str(track)) as picker:
            selected = self.api("/api/music", {})
            picker.assert_called_once_with(music=True)
        self.assertNotIn(str(self.base), str(selected))
        self.assertRegex(selected["token"], r"^[a-f0-9]{32}$")
        url = "/studio-music/" + selected["token"]
        headers, empty = self.request(url, head=True)
        self.assertEqual(empty, b"")
        self.assertEqual(headers.get_content_type(), "audio/wav")
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(int(headers["Content-Length"]), len(original))
        self.assertEqual(self.request(url)[1], original)
        headers, chunk = self.request(url, headers={"Range": "bytes=61-190"}, expected=206)
        self.assertEqual(headers["Content-Range"], f"bytes 61-190/{len(original)}")
        self.assertEqual(chunk, original[61:191])
        self.request(url, headers={"Range": f"bytes={len(original)}-"}, expected=416)
        self.request(url, headers={"Sec-Fetch-Site": "cross-site"}, expected=403)
        for token in ("0"*32, "abc", "track.wav", "../local.wav", selected["token"]+".wav"):
            self.request("/studio-music/" + token, expected=404)
        with patch.object(self.server, "tracks", Soundtracks()):
            self.request(url, expected=404)
        track.write_bytes(b"replaced")
        self.request(url, headers={"Range": "bytes=0-3"}, expected=404)
        self.request(url, head=True, expected=404)

    def test_studio_plan_validates_all_tracks_on_the_edited_clock(self):
        url = "/api/montage-plan"
        body = dict(preset="selection", ids=[self.clip_id], intro="Title",
                    parts=[dict(id=self.clip_id, start=0, end=.5, speed=.5)])
        legacy = self.api(url, body)
        self.assertAlmostEqual(legacy["duration"], 3)
        for field in ("keyframes", "captions", "effects"):
            self.assertEqual(legacy[field], [])
        body.update(keyframes=[dict(at=3, zoom=2, x=90), dict(at=0, zoom=1)],
                    captions=[dict(start=2, end=3, text="测试\r\nTest", style="accent")],
                    effects=[dict(at=2.5, sound="hit")])
        draft = self.api(url, body)
        self.assertEqual(draft["keyframes"], [dict(at=0, zoom=1, x=50, y=50), dict(at=3, zoom=2, x=90, y=50)])
        self.assertEqual(draft["captions"], [dict(start=2, end=3, text="测试\nTest", style="accent",
                                                  position="bottom")])
        self.assertEqual(draft["effects"], [dict(at=2.5, sound="hit", volume=100)])
        self.assertNotIn(str(self.base), str(draft))
        for invalid in (dict(keyframes=[dict(at=0, zoom=4)]),
                        dict(captions=[dict(start=2, end=3.1, text="Late")]),
                        dict(effects=[dict(at=3, sound="hit")]),
                        dict(effects=[dict(at=1, sound="hit", path=str(self.video))])):
            self.request(url, dict(body, **invalid), expected=400)

    def test_studio_preview_is_temporary_range_playable_and_separate_from_exports(self):
        for route in ("/tracks.js", "/tracks.css", "/studio.css", "/live.js", "/layers.js", "/layers.css"):
            self.request(route)
        source = self.video.read_bytes()
        body = dict(preset="selection", ids=[self.clip_id], quality="720", aspect="4:3",
                    parts=[dict(id=self.clip_id, start=0, end=.6, speed=.5, volume=35),
                           dict(id=self.clip_id, start=.8, end=1.8, transition="wipeleft")],
                    overlays=[dict(id=self.clip_id, start=0, end=.8, at=.3, corner="br", width=30)])
        draft = self.api("/api/montage-plan", body)
        self.assertAlmostEqual(draft["duration"], 1.85)
        self.assertEqual(draft["parts"][1]["overlap"], 21)
        self.assertEqual(self.api("/api/montage-preview", body)["kind"], "preview")
        for _ in range(200):
            job = self.api("/api/status")["job"]
            if job["state"] != "running":
                break
            time.sleep(.1)
        self.assertEqual(job["state"], "done", job)
        self.assertNotIn("path", job)
        self.assertRegex(job["url"], r"^/preview/[a-f0-9]{32}$")
        headers, video = self.request(job["url"], headers={"Range": "bytes=0-63"}, expected=206)
        self.assertEqual(headers["Content-Type"], "video/mp4")
        self.assertIn(b"ftyp", video)
        self.request(job["url"] + ".mp4", expected=404)
        self.request("/api/result", {}, expected=404)
        self.assertFalse(list((self.base / "data" / "exports").iterdir()))
        self.assertEqual(self.video.read_bytes(), source)

    def test_management_upload_scope_and_restore(self):
        for route in ("/manage.js", "/manage.css"):
            self.request(route)
        self.api("/api/edit", dict(id=self.clip_id, fields={"map": "Olympus", "favorite": True}))
        copy = self.api("/api/backup", {})
        self.assertEqual(copy["count"], 1)
        self.assertEqual(self.api("/api/manage")["backups"][0]["name"], copy["name"])
        file = (self.base / "data" / "backups" / copy["name"]).read_bytes()
        binary = {"Content-Type": "application/octet-stream"}
        self.request("/api/backup-preview", {"file": "external"}, expected=403)
        self.request("/api/backup-preview", file, {**binary, "Origin": "https://example.org"}, 403)
        self.request("/api/backup-preview", file[:-2], binary, 400)
        self.request("/api/backup-preview", file, {**binary, "Content-Length": "80000000"}, 400)
        self.api("/api/edit", dict(id=self.clip_id, fields={"map": "Storm Point", "favorite": False}))
        draft = json.loads(self.request("/api/backup-preview", file, binary)[1])
        self.assertEqual((draft["matched"], draft["conflicts"]), (1, 1))
        confirm = dict(token=draft["token"], overwrite=True)
        result = self.api("/api/backup-apply", confirm)
        self.assertEqual(result["updated"], 1)
        self.assertTrue((self.base / "data" / "backups" / result["safety"]).is_file())
        self.request("/api/backup-apply", confirm, expected=400)
        clip = self.api("/api/library")["clips"][0]
        self.assertTrue(clip["favorite"])
        self.assertEqual(clip["map"], "Olympus")

    def test_management_refuses_direct_paths_and_forgeries(self):
        original = self.video.read_bytes()
        self.assertEqual(self.api("/api/similarity")["state"], "idle")
        self.request("/api/hold", {"items": [{"id": self.clip_id, "path": str(self.video)}]}, expected=400)
        self.request("/api/restore-held", {"ids": [str(self.video)]}, expected=400)
        self.request("/api/clear-cache", {"path": str(self.root)}, expected=400)
        self.request("/api/similarity", {"action": "start", "ids": [str(self.video)]}, expected=400)
        self.request("/api/backup", {"path": str(self.root)}, expected=400)
        self.assertEqual(self.video.read_bytes(), original)

    def test_desktop_controls(self):
        for route in ("/i18n.js", "/settings.js", "/settings.css"):
            self.request(route)
        state = self.api("/api/status")
        self.assertFalse(state["automation"]["autoAnalyze"] or state["automation"]["autoClip"])
        self.assertTrue(state["settings"]["autoUpdate"])
        self.assertFalse(state["settings"]["closeToTray"])
        self.assertTrue(self.api("/api/settings", {"closeToTray": True})["settings"]["closeToTray"])
        self.request("/api/settings", {"closeToTray": "false"}, expected=400)
        self.assertTrue(self.api("/api/status")["settings"]["closeToTray"])
        self.assertFalse(self.api("/api/settings", {"closeToTray": False})["settings"]["closeToTray"])
        for body in ({"autoClip": "yes"}, {"encoder": "external"}, {"autoAnalyze": 1},
                     {"autoUpdate": None}, {"url": "somewhere"}, {"autoClip": True, "encoder": "cpu"}):
            self.request("/api/settings", body, expected=400)
        state = self.api("/api/settings", {"autoAnalyze": True})
        self.assertTrue(state["automation"]["autoAnalyze"])
        self.assertFalse(state["automation"]["autoClip"])
        state = self.api("/api/settings", {"autoClip": True, "autoAnalyze": False})
        self.assertTrue(state["automation"]["autoClip"])
        self.assertFalse(state["automation"]["autoAnalyze"])
        state = self.api("/api/settings", {"encoder": "cpu", "autoUpdate": False})
        self.assertFalse(state["settings"]["autoUpdate"])
        self.assertEqual(state["settings"]["encoder"], "cpu")
        self.request("/api/settings", {"autoClip": False}, headers={"Origin": "https://example.invalid"},
                     expected=403)

    def test_frame_waveform_and_timeline_corrections(self):
        key = self.clip_id
        stats = self.api(f"/timeline/{key}?audio=0")
        self.assertAlmostEqual(stats["fps"], 30, delta=.05)
        self.assertGreater(len(stats["peaks"]), 100)
        self.assertEqual(max(stats["peaks"]), 1)
        self.assertEqual(self.api(f"/timeline/{key}?audio=-1")["peaks"], [])
        headers, frame = self.request(f"/frame/{key}?t=1.5")
        self.assertEqual(headers.get_content_type(), "image/jpeg")
        self.assertEqual(frame[:2], bytes((255,216)))
        self.request(f"/frame/{key}?t=nan", expected=400)
        self.request(f"/frame/{key}?t=-1", expected=400)
        self.request("/api/events", {"id":key,"events":[dict(kind="kill",t=99)]},expected=400)
        marks = [dict(kind="kill", t=1.3, headshot=True),dict(kind="damage", t=.4)]
        clip = self.api("/api/events", {"id":key,"events":marks})
        self.assertEqual(clip["kills"],1)
        cuts = self.api("/api/cuts", {"id":key})
        self.assertTrue(cuts["cuts"])
        self.assertEqual([e["origin"] for e in cuts["events"]], ["manual","manual"])
        self.assertTrue(all(e["confirmed"] for e in cuts["events"] if e["kind"]=="kill"))
        self.assertEqual(cuts["evidence"][-1]["t"],1.3)
        self.assertTrue(cuts["events"][-1]["headshot"])
        self.assertIsNone(self.api("/api/events", {"id":key,"events":None})["eventEdits"])
        self.assertEqual(self.api("/api/cuts", {"id":key})["events"],[])

    def test_hud_profiles_and_task_controls(self):
        key = self.clip_id
        info = self.api("/api/hud",dict(id=key,t=.55))
        self.assertEqual((info["width"], info["height"]), (320,180))
        data = dict(id=key,action="save",boxes=info["presets"]["4:3"],scope="format",name="Stretch")
        record = self.api("/api/hud", data)
        self.assertEqual(record["active"],record["default"])
        self.assertNotIn("_hud",self.api("/api/library")["clips"][0])
        self.request("/api/hud",dict(data,name=""),expected=400)
        self.request("/api/hud",dict(data,boxes={}),expected=400)
        self.request("/api/queue")
        self.request("/api/queue",dict(action="mode",mode="low"))
        self.request("/api/queue",dict(action="mode",mode="other"),expected=400)

    def test_library_and_media(self):
        library = self.api("/api/library")
        self.assertEqual(library["roots"], [str(self.root)])
        clip, = library["clips"]
        self.assertEqual((clip["id"], clip["game"], clip["source"]), (self.clip_id, "apex", "Outplayed"))
        self.assertAlmostEqual(clip["duration"], 2, delta=0.08)
        self.assertEqual(len(self.api(f"/tracks/{self.clip_id}")), 1)
        for route in ("thumb", "poster"):
            headers, cover = self.request(f"/{route}/{self.clip_id}")
            self.assertEqual(headers.get_content_type(), "image/jpeg")
            self.assertTrue(cover.startswith(b"\xff\xd8\xff"))

    def test_analyze_then_list_cuts_without_hud(self):
        payload = {"id": self.clip_id}
        self.api("/api/analyze", payload)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            state = self.api("/api/status")["analysis"]
            if state["state"] != "running":
                break
            time.sleep(.05)
        self.assertEqual(state["state"], "done", state)
        response = self.api("/api/cuts", payload)
        self.assertTrue(response["clip"]["analyzed"])
        self.assertIsNone(response["clip"]["kills"])
        self.assertEqual(response["cuts"], [])

    def test_modes_and_validated_audio_and_ranges(self):
        self.assertEqual(self.api("/api/status")["version"], "2.2.0")
        choices = self.api(f"/audio-options/{self.clip_id}")
        self.assertEqual([o["index"] for o in choices], [0])
        for mode in ("full", "highlights", "clutch"):
            result = self.api("/api/cuts", {"id": self.clip_id, "mode": mode})
            self.assertEqual(result["cuts"], [])
        self.request("/api/cuts", {"id": self.clip_id, "mode": ["bad"]}, expected=400)
        base = {"id": self.clip_id, "start": 0, "end": 1.9, "limit": 10, "audio": 0}
        self.request("/api/export", dict(base, normalize=1), expected=400)
        for invalid in ([], [True], [{"start": 0, "end": 2.5}],
                        [{"start": 0, "end": .9}, {"start": .5, "end": 1.5}]):
            self.request("/api/export", dict(base, ranges=invalid), expected=400)
        base.update(normalize=True, ranges=[{"start": 0, "end": .5}, {"start": 1.4, "end": 1.9}])
        job = self.api("/api/export", base)
        deadline = time.monotonic() + 15
        while job["state"] == "running" and time.monotonic() < deadline:
            time.sleep(.05)
            job = self.api("/api/status")["job"]
        self.assertEqual(job["state"], "done", job)
        from archive import _duration
        self.assertAlmostEqual(_duration(Path(job["path"]), job["size"]), 1, delta=.08)

    def test_stream_and_seek(self):
        path = f"/video/{self.clip_id}"
        video = self.video.read_bytes()
        headers, body = self.request(path)
        self.assertEqual(headers.get_content_type(), "video/mp4")
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(body, video)
        for spec, start, end in (("7-21", 7, 22), ("32-", 32, len(video)), ("-12", len(video) - 12, len(video))):
            with self.subTest(spec=spec):
                headers, chunk = self.request(path, headers={"Range": "bytes=" + spec}, expected=206)
                self.assertEqual(headers["Content-Range"], f"bytes {start}-{end - 1}/{len(video)}")
                self.assertEqual(chunk, video[start:end])
        for spec in (f"{len(video)}-", "21-7", "-0", "invalid"):
            headers, _ = self.request(path, headers={"Range": "bytes=" + spec}, expected=416)
            self.assertEqual(headers["Content-Range"], f"bytes */{len(video)}")

    def test_forbidden_and_unknown_requests(self):
        self.request("/api/library", headers={"Host": "wrong.invalid"}, expected=403)
        self.request("/api/library", headers={"Sec-Fetch-Site": "cross-site"}, expected=403)
        payload = {"id": self.clip_id, "fields": {"favorite": True}}
        self.request("/api/edit", payload, headers={"Origin": "https://wrong.invalid"}, expected=403)
        self.request("/api/edit", payload, headers={"Content-Type": "text/plain"}, expected=403)
        self.assertFalse(self.api("/api/library")["clips"][0]["favorite"])
        for path in ("/video/" + "0" * 24, "/api/unknown", "/../app.py"):
            self.request(path, expected=404)

    def test_running_library_and_static_files(self):
        self.assertTrue(existing_library(self.port))
        for path, token in (("/", b"Clip Archive"), ("/app.js", b"openClip"),
                            ("/style.css", b"#spotlight"), ("/mark.svg", b"<svg")):
            headers, data = self.request(path)
            self.assertIn(token, data)
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])

    def test_edit_and_rescan(self):
        fields = {"title": "最后一队", "favorite": True, "kills": 3}
        result = self.api("/api/edit", {"id": self.clip_id, "fields": fields})
        for name, value in fields.items():
            self.assertEqual(result[name], value)
        self.request("/api/edit", {"id": self.clip_id, "fields": {"path": "other.mp4"}}, expected=400)
        (self.root / "R6.mp4").write_bytes(self.video.read_bytes())
        status = self.api("/api/scan", {})
        deadline = time.monotonic() + 10
        while status["scanning"] and time.monotonic() < deadline:
            time.sleep(0.05)
            status = self.api("/api/status")
        self.assertFalse(status["scanning"])
        self.assertFalse(status["error"])
        clips = self.api("/api/library")["clips"]
        self.assertEqual(len(clips), 2)
        self.assertTrue(clips[0]["duplicate"])
        self.assertEqual(clips[0]["duplicate"], clips[1]["duplicate"])
        self.assertTrue(next(c for c in clips if c["id"] == self.clip_id)["favorite"])

    def test_export_progress_and_completion(self):
        original = self.video.read_bytes()
        request = {"id": self.clip_id, "start": 0.25, "end": 1.5, "limit": 10, "audio": 0}
        self.request("/api/export", dict(request, audio=True), expected=400)
        job = self.api("/api/export", request)
        self.assertEqual(job["state"], "running")
        deadline = time.monotonic() + 20
        while job["state"] == "running" and time.monotonic() < deadline:
            time.sleep(0.05)
            job = self.api("/api/status")["job"]
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["progress"], 1)
        output = Path(job["path"])
        self.assertEqual(output.parent, self.base / "data" / "exports")
        self.assertTrue(0 < output.stat().st_size <= 10_000_000)
        self.assertEqual(output.stat().st_size, job["size"])
        self.assertEqual(self.video.read_bytes(), original)
