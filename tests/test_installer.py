"""Exercise Windows installation without touching a user's registry, menu or library."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools import build_windows


ROOT = build_windows.ROOT
CSC = Path(os.environ.get("WINDIR", "")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def compile_harness(folder):
    exe = folder / "Sandbox.exe"
    subprocess.run([
        str(CSC), "/nologo", "/target:exe", "/define:PREVIOUS_LAUNCHER", "/platform:x64",
        "/codepage:65001", f"/out:{folder / 'Previous.exe'}", str(ROOT / "tests/InstallerHarness.cs"),
    ], cwd=folder, check=True, timeout=60)
    subprocess.run([
        str(CSC), "/nologo", "/target:exe", "/main:InstallerHarness", "/platform:x64", "/codepage:65001",
        *[f"/reference:{name}.dll" for name in build_windows.REFERENCES],
        f"/resource:{ROOT / 'tools/windows.lock'},windows.lock", f"/out:{exe}",
        str(ROOT / "tools/Launcher.cs"), str(ROOT / "tools/Installation.cs"), str(ROOT / "tests/InstallerHarness.cs"),
    ], cwd=folder, check=True, timeout=60)
    return exe


class InstallerTests(unittest.TestCase):
    def test_release_includes_new_installer_and_update_code(self):
        launcher = (ROOT / "tools/Launcher.cs").read_text(encoding="utf-8")
        self.assertIn(f'const string Release = "{build_windows.VERSION}"', launcher)
        self.assertIn("updater.py", build_windows.PAYLOAD)
        self.assertFalse(any(Path(name).suffix in {".db", ".sqlite", ".cliparchive", ".mp4", ".mkv"}
                             for name in build_windows.PAYLOAD))

    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_upgrade_rollback_uninstall(self):
        self.run_upgrade("1.0.0")

    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_upgrade_does_not_remove_an_unverified_runtime(self):
        self.run_upgrade("another version")

    def run_upgrade(self, old_marker):
        with tempfile.TemporaryDirectory(prefix="clip setup ") as tmp:
            path = Path(tmp)
            exe = compile_harness(path)
            (path / ".isolated-clip-archive-test").touch()
            data = path / "ClipArchive"
            runtime = data / "runtime"
            home = runtime / build_windows.VERSION
            previous = runtime / "1.0.0"
            # A small fake runtime avoids any network or media activity.
            owned = ["ready", "python.exe", "pythonw.exe", "desktop/WebView2Loader.dll", "app/app.py",
                     "desktop/Microsoft.Web.WebView2.Core.dll", "desktop/Microsoft.Web.WebView2.WinForms.dll"]
            for directory, version in [(home, build_windows.VERSION), (previous, old_marker)]:
                for name in owned:
                    file = directory / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text(version, encoding="utf-8")
            preserve = old_marker != "1.0.0"
            if preserve:
                (path / ".keep-previous").touch()
            personal = [data / name for name in ("library.db", "preferences.json", "WebView/profile",
                        "backups/test.cliparchive", "exports/test.mp4", "runtime/0.9.0/ready")]
            personal.extend([home / "user clip.mp4", home / "app/extra.txt", previous / "user clip.mp4",
                             previous / "app/extra.txt", previous / "app/unknown.txt"])
            for file in personal:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"must survive")
            # A malformed manifest must not let removal escape the runtime.
            manifest = home / "installed.txt"
            manifest.write_text("\n".join(str(Path(name)) for name in owned + ["../../library.db"]), encoding="utf-8")
            extra = ["../../library.db", "app/unknown.txt", str(data / "preferences.json")]
            (previous / "installed.txt").write_text("\n".join(str(Path(name)) for name in owned + extra),
                                                    encoding="utf-8")
            cache = runtime / ((ROOT / "tools/windows.lock").read_text().split()[2] + ".download")
            cache.touch()
            result = subprocess.run([exe], cwd=path, capture_output=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            for file in personal:
                self.assertEqual(file.read_bytes(), b"must survive")
            for file in [manifest, cache, *(home / name for name in owned)]:
                self.assertFalse(file.exists(), file)
            for name in owned + ["installed.txt"]:
                self.assertEqual((previous / name).exists(), preserve, name)
            for folder in ("Start", "Desktop"):
                self.assertEqual(list((path / folder).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
