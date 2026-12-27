"""Desktop-only update handoff, without opening the real installation."""
from contextlib import redirect_stdout
import hashlib
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from app import Server, VERSION
from updater import Installer, RELEASES

ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", "")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
TARGET = "9.1.3"
NAME = f"Clip-Archive-v{TARGET}-windows-x64.exe"


def downloaded(server, data):
    prefs = server.preferences
    prefs.updates.mkdir(exist_ok=True)
    (prefs.updates / NAME).write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    prefs.installer = Installer(NAME, f"{RELEASES}/download/v{TARGET}/{NAME}", len(data), digest)
    prefs.latest = TARGET
    prefs.transfer = dict(state="done", version=TARGET, bytes=len(data), total=len(data))
    return digest


class ApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = s = Server(Path(tmp.name), 0)
        self.addCleanup(s.server_close)
        s.archive.set_roots([])
        self.digest = downloaded(s, b"package")
        s.desktop = s.upgrade_channel = True
        self.start = "UPGRADE " + TARGET
        self.finish = self.start + " " + self.digest

    def test_browser_never_receives_a_native_action(self):
        s = self.server
        thread = threading.Thread(target=s.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(s.shutdown)
        for agent, ready in [("Browser", False), ("ClipArchiveDesktop/" + VERSION, True)]:
            with self.subTest(agent=agent):
                conn = HTTPConnection("127.0.0.1", s.server_port, timeout=5)
                try:
                    conn.request("GET", "/api/status", headers={"User-Agent":agent})
                    self.assertEqual(json.load(conn.getresponse())["upgradeReady"], ready)
                    conn.request("GET", "/upgrade/" + TARGET, headers={"User-Agent":agent})
                    self.assertEqual(conn.getresponse().status, 404)
                finally:
                    conn.close()
        self.assertFalse(s.closing.is_set())

    def test_handshake_rejects_stale_versions_and_changed_files(self):
        s = self.server
        for cmd in ("UPGRADE " + VERSION, self.start + ".exe", self.start + " " + "f" * 64,
                    "UPGRADE 8.9.0", "UPGRADE ../1.0.0", self.start + " file.exe"):
            self.assertEqual(s.upgrade_request(cmd), "INVALID")
        s.desktop = False
        self.assertEqual(s.upgrade_request(self.start), "INVALID")
        s.desktop = True
        self.assertEqual(s.upgrade_request(self.start), "PACKAGE " + self.digest + " 7")
        (s.preferences.updates / NAME).write_bytes(b"changed")
        self.assertEqual(s.upgrade_request(self.finish), "INVALID")
        self.assertEqual(s.preferences.status()["download"]["state"], "error")
        self.assertFalse(s.closing.is_set())

    def test_recheck_at_commit_and_block_concurrent_writes(self):
        s = self.server
        self.assertTrue(s.upgrade_request(self.start).startswith("PACKAGE "))
        for obj, key, value in [(s, "scanning", True), (s, "job", {"state":"running"}),
                                (s.management, "busy", True), (s.automation, "current", object()),
                                (s.automation, "game", "Apex"), (s.analysis, "state", {"state":"running"})]:
            with patch.object(obj, key, value):
                self.assertEqual(s.upgrade_request(self.finish), "BUSY")
                self.assertFalse(s.closing.is_set())
        reply = StringIO()
        with patch("sys.stdin", StringIO(self.start + "\n" + self.finish + "\n")), redirect_stdout(reply):
            s.watch_window()
        self.assertEqual(reply.getvalue(), "PACKAGE " + self.digest + " 7\nCLOSING\n")
        self.assertTrue(s.closing.is_set())
        with self.assertRaises(ValueError), s.management.serial():
            self.fail("No writes allowed after upgrade commit")

    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_real_desktop_to_python_pipes_and_test_installer(self):
        # The two C# executables do not use a real launcher or touch the registry.
        with tempfile.TemporaryDirectory(prefix="Clip 升级 ") as temp:
            folder = Path(temp)
            updates = folder / "updates"
            updates.mkdir()
            harness = str(ROOT / "tests" / "DesktopUpgradeHarness.cs")
            for output, flags in [(updates / NAME, ["/define:CHILD"]),
                                  (folder / "Host.exe", [str(ROOT / "tools" / "DesktopUpgrade.cs")])]:
                subprocess.run([str(CSC), "/nologo", "/codepage:65001", "/target:exe", "/platform:x64",
                                f"/out:{output}", harness, *flags], cwd=folder, timeout=30, check=True)
            # Embedded Python ignores PYTHONPATH, so pass the source path explicitly.
            helper = folder / "backend.py"
            helper.write_text(
                "import sys\nfrom pathlib import Path\n"
                "sys.path.extend(sys.argv[1:])\n"
                "from test_desktop_upgrade import Server, downloaded, NAME\n"
                "with Server(Path.cwd(),0) as s:\n"
                " s.desktop=s.upgrade_channel=True\n"
                " downloaded(s,(Path('updates')/NAME).read_bytes())\n"
                " s.watch_window()\n"
                " assert s.closing.is_set()\n", encoding="utf-8")
            result = subprocess.run([folder / "Host.exe", sys.executable, str(ROOT), str(ROOT / "tests")],
                                    cwd=folder, capture_output=True, timeout=60,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr[-500:])
            self.assertEqual((updates / "consent.txt").read_text(), "APPLY")
