"""Exercise Windows installation without touching a user's registry, menu or library."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from zipfile import ZipFile

from tools import build_windows


ROOT = build_windows.ROOT
PREVIOUS = "2.2.4"
CSC = Path(os.environ.get("WINDIR", "")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def make_inventory(home, owned=None):
    """Create a temporary installer's file manifest and runtime checksums."""
    home = Path(home)
    if owned is None:
        owned = [p.relative_to(home) for p in home.rglob("*")
                 if p.is_file() and p.name not in {"installed.txt", "integrity.tsv"}]
    files = sorted(str(Path(name)) for name in owned)
    (home / "installed.txt").write_text("\n".join([*files, "integrity.tsv"]), encoding="utf-8")
    rows = []
    for name in [*files, "installed.txt"]:
        path = home / name
        ticks = path.stat().st_mtime_ns // 100 + 621355968000000000
        rows.append(f"{name}\t{path.stat().st_size}\t{ticks}\t{hashlib.sha256(path.read_bytes()).hexdigest()}")
    (home / "integrity.tsv").write_text("\n".join(rows), encoding="utf-8")


def compile_harness(folder, *, mock_payload=False):
    exe = folder / "Sandbox.exe"
    subprocess.run([
        str(CSC), "/nologo", "/target:exe", "/define:PREVIOUS_LAUNCHER", "/platform:x64",
        "/codepage:65001", f"/out:{folder / 'Previous.exe'}", str(ROOT / "tests/InstallerHarness.cs"),
    ], cwd=folder, check=True, timeout=60)
    resources = [f"/resource:{ROOT / 'tools/windows.lock'},windows.lock"]
    if mock_payload:
        # A self-contained cache lets the real staging and repair code run
        # without requesting a runtime, registering an app or opening a UI.
        archive = folder / "python.zip"
        with ZipFile(archive, "w") as package:
            for name in ("python.exe", "pythonw.exe"):
                package.write(folder / "Previous.exe", name)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        runtime = folder / "ClipArchive" / "runtime"
        runtime.mkdir(parents=True)
        shutil.copyfile(archive, runtime / (digest + ".download"))
        (folder / "mock.lock").write_text(
            f"Python/test {archive.stat().st_size} {digest} https://www.python.org/unused.zip\n", encoding="ascii")
        with ZipFile(folder / "desktop.zip", "w") as package:
            for name in ("WebView2Loader.dll", "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"):
                package.writestr(name, "fixture")
        with ZipFile(folder / "app.zip", "w") as package:
            package.writestr("app.py", "fixture")
            package.writestr("web/index.html", "fixture")
        resources = ["/resource:mock.lock,windows.lock", "/resource:desktop.zip,desktop.zip", "/resource:app.zip,app.zip"]
    subprocess.run([
        str(CSC), "/nologo", "/target:exe", "/main:InstallerHarness", "/platform:x64", "/codepage:65001",
        *[f"/reference:{name}.dll" for name in build_windows.REFERENCES],
        *resources, f"/out:{exe}",
        str(ROOT / "tools/Launcher.cs"), str(ROOT / "tools/Installation.cs"), str(ROOT / "tests/InstallerHarness.cs"),
    ], cwd=folder, check=True, timeout=60)
    return exe


class InstallerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_offline_stage_and_repair_leave_private_files_alone(self):
        with tempfile.TemporaryDirectory(prefix="Clip 修复 ") as tmp:
            path = Path(tmp)
            exe = compile_harness(path, mock_payload=True)
            (path / ".isolated-clip-archive-test").touch()
            data = path / "ClipArchive"
            prefs = data / "preferences.json"
            prefs.write_bytes(b"must survive")
            result = subprocess.run([exe, "test-repair"], cwd=path, capture_output=True, timeout=35)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(prefs.read_bytes(), b"must survive")
            self.assertFalse((data / "Clip Archive.exe").exists())

    def test_release_includes_new_installer_and_update_code(self):
        launcher = (ROOT / "tools/Launcher.cs").read_text(encoding="utf-8")
        self.assertIn(f'const string Release = "{build_windows.VERSION}"', launcher)
        for name in ("updater.py", "apex_feed.py", "apex_identity.py", "apex_confirm.py"):
            self.assertIn(name, build_windows.PAYLOAD)
        self.assertFalse(any(Path(name).suffix in {".db", ".sqlite", ".cliparchive", ".mp4", ".mkv"}
                             for name in build_windows.PAYLOAD))

    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_upgrade_rollback_uninstall(self):
        self.run_upgrade(PREVIOUS)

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
            previous = runtime / PREVIOUS
            # A small fake runtime avoids any network or media activity.
            owned = ["ready", "python.exe", "pythonw.exe", "desktop/WebView2Loader.dll", "app/app.py",
                     "desktop/Microsoft.Web.WebView2.Core.dll", "desktop/Microsoft.Web.WebView2.WinForms.dll"]
            for directory, version in [(home, build_windows.VERSION), (previous, old_marker)]:
                for name in owned:
                    file = directory / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text(version, encoding="utf-8")
            preserve = old_marker != PREVIOUS
            if preserve:
                (path / ".keep-previous").touch()
            personal = [data / name for name in ("library.db", "preferences.json", "audio-profiles.json",
                        "WebView/profile", "WebViewSafe/profile",
                        "backups/test.cliparchive", "exports/test.mp4", "runtime/0.9.0/ready")]
            personal.extend([home / "user clip.mp4", home / "app/extra.txt", previous / "user clip.mp4",
                             previous / "app/extra.txt", previous / "app/unknown.txt"])
            for file in personal:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b"must survive")
            # A malformed manifest must not let removal escape the runtime.
            manifest = home / "installed.txt"
            make_inventory(home, owned)
            make_inventory(previous, owned)
            extra = ["../../library.db", "app/unknown.txt", str(data / "preferences.json")]
            with (previous / "installed.txt").open("a", encoding="utf-8") as stream:
                stream.writelines("\n" + str(Path(name)) for name in extra)
            cache = runtime / ((ROOT / "tools/windows.lock").read_text().split()[2] + ".download")
            cache.touch()
            result = subprocess.run([exe], cwd=path, capture_output=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            for file in personal:
                self.assertEqual(file.read_bytes(), b"must survive")
            for file in [manifest, home / "integrity.tsv", cache, *(home / name for name in owned)]:
                self.assertFalse(file.exists(), file)
            for name in owned + ["installed.txt", "integrity.tsv"]:
                self.assertEqual((previous / name).exists(), preserve, name)
            for folder in ("Start", "Desktop"):
                self.assertEqual(list((path / folder).iterdir()), [])

    @unittest.skipUnless(os.name == "nt" and CSC.is_file(), "Windows .NET Framework x64 required")
    def test_private_handoff_rollback_and_restart(self):
        with tempfile.TemporaryDirectory(prefix="clip handoff ") as tmp:
            path = Path(tmp)
            exe = compile_harness(path)
            (path / ".isolated-clip-archive-test").touch()
            data = path / "ClipArchive"
            updates = data / "updates"
            home = data / "runtime" / build_windows.VERSION
            updates.mkdir(parents=True)
            entry = data / "Clip Archive.exe"
            installer = updates / f"Clip-Archive-v{build_windows.VERSION}-windows-x64.exe"
            shutil.copyfile(exe, installer)
            shutil.copyfile(path / "Previous.exe", entry)
            registered = path / "registered"
            registered.write_text(PREVIOUS)
            for name in ("ready", "installed.txt", "pythonw.exe", "desktop/WebView2Loader.dll", "app/app.py",
                         "desktop/Microsoft.Web.WebView2.Core.dll", "desktop/Microsoft.Web.WebView2.WinForms.dll"):
                file = home / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(build_windows.VERSION)
            shutil.copyfile(path / "Previous.exe", home / "python.exe")
            make_inventory(home)
            previous = home.parent / PREVIOUS
            shutil.copytree(home, previous)
            (previous / "ready").write_text(PREVIOUS)
            make_inventory(previous)
            previous_inventory = (previous / "integrity.tsv").read_bytes()
            current_inventory = (home / "integrity.tsv").read_bytes()
            result = path / "result"
            reopened = data / "reopened"

            def parent(mode):
                r = subprocess.run([entry, mode], cwd=path, capture_output=True, timeout=20)
                self.assertEqual(r.returncode, 0, (mode, r.stderr))

            # Standard input alone cannot authorize an update.
            r = subprocess.run([installer, "--apply-update"], input=b"APPLY\n", cwd=path,
                               capture_output=True, timeout=10)
            self.assertEqual((r.returncode, r.stdout), (2, b""))
            for mode in ("invalid", "partial", "eof", "timeout"):
                parent(mode)
            installer.rename(updates / "Clip-Archive-other.exe")
            parent("deny")
            (updates / "Clip-Archive-other.exe").rename(installer)
            registered.write_text(build_windows.VERSION)
            parent("deny")
            registered.write_text(PREVIOUS)
            self.assertFalse(result.exists() or reopened.exists())
            self.assertEqual(entry.read_bytes(), (path / "Previous.exe").read_bytes())
            for fail in (True, False):
                if fail:
                    (path / "fail").touch()
                else:
                    (path / "fail").unlink()
                    result.unlink()
                    reopened.unlink()
                parent("apply")
                until = time.monotonic() + 10
                while time.monotonic() < until and not (result.is_file() and reopened.is_file()):
                    time.sleep(.05)
                outcome = result.read_text(encoding="utf-8") if result.is_file() else "No outcome"
                self.assertIn("Simulated HKCU failure" if fail else "ok", outcome)
                self.assertTrue(reopened.is_file(), outcome)
                self.assertEqual(reopened.read_text(), "previous" if fail else build_windows.VERSION)
                self.assertEqual(entry.read_bytes(), (path / "Previous.exe" if fail else exe).read_bytes())
                self.assertEqual((home / "integrity.tsv").read_bytes(), current_inventory)
                if fail:
                    self.assertEqual((previous / "integrity.tsv").read_bytes(), previous_inventory)
                    self.assertEqual((previous / "ready").read_text(), PREVIOUS)
                else:
                    self.assertFalse(previous.exists())


if __name__ == "__main__":
    unittest.main()
