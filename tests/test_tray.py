"""Windows tray behavior with an isolated app preferences file."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from preferences import Preferences
from tools import build_windows

CSC = Path(os.environ.get("WINDIR", "")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
class TrayWindowTests(unittest.TestCase):
    def test_native_close_restore_quit_and_upgrade(self):
        root = build_windows.ROOT
        with TemporaryDirectory(prefix="Clip tray ") as folder:
            temp = Path(folder)
            (temp / "preferences.fixture").touch()
            prefs = Preferences(temp, build_windows.VERSION)
            prefs.configure({"closeToTray": True, "encoder": "cpu", "autoUpdate": False})
            exe = temp / "TrayTest.exe"
            subprocess.run([str(CSC), "/nologo", "/target:exe", "/platform:x64", "/codepage:65001",
                            *[f"/reference:{lib}.dll" for lib in build_windows.REFERENCES],
                            f"/out:{exe}", root / "tools/TrayWindow.cs", root / "tests/TrayWindowHarness.cs"],
                           check=True, cwd=temp, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            result = subprocess.run([exe], cwd=temp, capture_output=True, timeout=30,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr[-1000:])
