"""Build the x64 Clip Archive launcher with Python 3.9+ and .NET Framework."""

import hashlib
import io
import os
import re
import shutil
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
VERSION = "2.4.0"
# Keep the payload independent of the developer's environment and library.
PAYLOAD = (
    "discovery.py", "recorders.py", "audition.py", "web/sources.js", "web/sources.css",
    "web/audition.js", "web/audition.css", "web/virtual.js",
    "studio_plus.py", "studio_jobs.py", "workbench.py", "integrity.py", "rhythm.py",
    "web/studio-plus.js", "web/studio-plus.css", "web/integrity.js", "web/integrity.css",
    "web/rhythm.js", "web/rhythm.css", "web/workbench.js", "web/workbench.css",
    "r6feed.py", "battle_score.py", "correction_learning.py", "web/scoring.js", "web/scoring.css",
    "audio_profiles.py", "web/audio-profiles.js", "web/audio-profiles.css",
    "cut_profiles.py", "combatintel.py", "diagnostics.py", "web/cut-style.js",
    "web/playback.js", "web/playback.css", "web/drafts.js", "web/drafts.css",
    "management.py", "cleanup.py", "similarity.py", "backup.py", "web/manage.js", "web/manage.css",
    "reports.py", "web/insights.js", "web/dashboard.js", "web/dashboard.css",
    "web/poster.js", "web/themes.js", "web/themes.css",
    "web/studio.css", "web/tracks.js", "web/tracks.css",
    "studio.py", "soundfx.py", "web/live.js", "web/layers.js", "web/layers.css",
    "calibration.py", "timeline.py", "queue_store.py", "web/calibration.js", "web/calibration.css",
    "web/timeline.js", "web/timeline.css", "web/queue.js", "web/queue.css",
    "automation.py", "acceleration.py", "preferences.py", "updater.py",
    "web/settings.js", "web/settings.css", "web/i18n.js",
    "hudlayout.py", "music.py", "montage.py", "montage_render.py", "web/montage.js", "README.en.md",
    "highlights.py", "credits.py", "apexrank.py", "weaponvision.py", "apexstats.py", "siegeintel.py",
    "apex_feed.py", "apex_identity.py", "apex_confirm.py", "apexvision.py",
    "app.py", "archive.py", "autoclip.py",
    "cuts.py", "fightvision.py", "frames.py", "media.py", "metadata.py", "r6vision.py", "recognition.py",
    "web/app.js", "web/index.html", "web/mark.svg", "web/style.css",
    "web/library.js", "web/command.js", "web/command.css", "web/desktop.js", "web/desktop.css",
    "library_snapshot.py",
    "web/auto-edit.css", "web/auto-edit.js", "auto_workspace.py", "autoedit.py", "edit_projects.py",
    "web/edit-review.js", "web/edit-review.css", "edit_review.py",
    "web/removal.js", "web/removal.css", "removal.py",
    "LICENSE", "README.md", "requirements.txt",
)
REFERENCES = (
    "System", "System.Core", "System.Windows.Forms", "System.Drawing",
    "System.Runtime.Serialization", "System.Xml",
    "System.IO.Compression", "System.IO.Compression.FileSystem", "Microsoft.CSharp",
)

WEBVIEW = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3405.78/microsoft.web.webview2.1.0.3405.78.nupkg"
SDK_HASH = "d035807b2aaba871e8c014759626f566e96934e6ce6f0587056ee81d5228c373"


def desktop_sdk(folder):
    """Embed just the x64 loader, two .NET bindings and their license."""
    offline = os.environ.get("CLIP_ARCHIVE_WEBVIEW_SDK")
    if offline:
        package = Path(offline).read_bytes()
    else:
        with urlopen(WEBVIEW, timeout=90) as response:
            package = response.read(64 << 20)
    if hashlib.sha256(package).hexdigest() != SDK_HASH:
        raise ValueError("WebView2 SDK hash mismatch")
    refs = []
    with ZipFile(io.BytesIO(package)) as source, ZipFile(folder / "desktop.zip", "w") as dest:
        for name in ("lib/net462/Microsoft.Web.WebView2.Core.dll",
                     "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
                     "build/native/x64/WebView2Loader.dll", "LICENSE.txt"):
            data = source.read(name)
            file = folder / Path(name).name
            dest.writestr(ZipInfo(file.name), data, ZIP_DEFLATED)
            if name.startswith("lib/"):
                file.write_bytes(data)
                refs.append(f"/reference:{file}")
    return refs


def write_payload(path):
    with ZipFile(path, "w") as archive:
        for name in sorted(PAYLOAD):
            source = ROOT / name
            if source.resolve() != source or not source.is_file():
                raise ValueError(f"Missing or redirected payload file: {name}")
            # ZipInfo uses a fixed date instead of local modification times.
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), ZIP_DEFLATED, compresslevel=9)


def icon_bitmap(size):
    """Rasterize the mint play mark on a rounded tile into a 32-bit Windows DIB."""
    pixels = bytearray()
    mask = bytearray()
    stride = ((size + 31) // 32) * 4
    # Four samples per axis keep the diagonals legible at taskbar sizes.
    scale = 40 / (4 * size)
    for row in reversed(range(size)):
        bits = bytearray(stride)
        for col in range(size):
            tile = mint = 0
            for j in range(4):
                y = abs((row * 4 + j + .5) * scale - 20)
                for i in range(4):
                    x = (col * 4 + i + .5) * scale
                    if max(0, abs(x - 20) - 11)**2 + max(0, y - 11)**2 > 81:
                        continue
                    tile += 1
                    if 8 <= x < 35 and y <= min(13.5, (35 - x) * .55):
                        if y > (23 - x) * .55 or (x < 14 and (row * 4 + j + .5) * scale < 26 - .55 * x):
                            mint += 1
            if not tile:
                bits[col // 8] |= 128 >> (col % 8)
            # Channels are blue, green, red, alpha in a bottom-up bitmap.
            pixels.extend(round(a + (b - a) * mint / max(tile, 1))
                          for a, b in zip((22, 18, 16), (192, 240, 100)))
            pixels.append(round(tile * 255 / 16))
        mask.extend(bits)
    header = struct.pack("<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    return header + pixels + mask


def write_icon(path):
    sizes = (16, 32, 48, 64)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        bitmap = icon_bitmap(size)
        offset = 6 + 16 * len(sizes) + len(images)
        directory.extend(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(bitmap), offset))
        images.extend(bitmap)
    path.write_bytes(directory + images)


def checksum(exe):
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    path = exe.with_suffix(".exe.sha256")
    path.write_bytes(f"{digest}  {exe.name}\n".encode("ascii"))
    return path


def sign_if_configured(exe):
    # Select an existing certificate in the builder's Windows personal store.
    # Never embed a key, a password, or a certificate in the source tree.
    thumbprint = os.environ.get("CLIP_ARCHIVE_SIGN_CERT")
    if thumbprint is None:
        print("Unsigned build. Set CLIP_ARCHIVE_SIGN_CERT to enable Authenticode.")
        return
    if not re.fullmatch("[0-9a-fA-F]{40}", thumbprint):
        raise ValueError("Expected a 40-digit Windows certificate thumbprint")
    tool = shutil.which("signtool.exe")
    if not tool:
        raise FileNotFoundError("Install the Windows SDK and put signtool.exe on PATH")
    command = [tool, "sign", "/sha1", thumbprint, "/fd", "SHA256"]
    timestamp = os.environ.get("CLIP_ARCHIVE_TIMESTAMP_URL")
    if timestamp:
        if not timestamp.startswith("https://"):
            raise ValueError("Use an HTTPS timestamp server")
        command += ["/tr", timestamp, "/td", "SHA256"]
    subprocess.run([*command, str(exe)], check=True)
    subprocess.run([tool, "verify", "/pa", "/all", str(exe)], check=True)


def main():
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    output = ROOT / "dist" / f"Clip-Archive-v{VERSION}-windows-x64.exe"
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="clip-build-") as tmp:
        icon = Path(tmp) / "clip.ico"
        payload = Path(tmp) / "app.zip"
        write_icon(icon)
        write_payload(payload)
        refs = desktop_sdk(Path(tmp))
        subprocess.run([
            str(compiler), "/nologo", "/target:winexe", "/platform:x64",
            "/optimize+", "/debug-", "/codepage:65001",
            *[f"/reference:{name}.dll" for name in REFERENCES],
            *refs, f"/resource:{Path(tmp) / 'desktop.zip'},desktop.zip",
            f"/win32icon:{icon}", f"/resource:{payload},app.zip",
            f"/resource:{ROOT / 'tools' / 'windows.lock'},windows.lock", f"/out:{output}",
            str(ROOT / "tools" / "Launcher.cs"), str(ROOT / "tools" / "Desktop.cs"),
            str(ROOT / "tools" / "Installation.cs"), str(ROOT / "tools" / "DesktopUpgrade.cs"),
            str(ROOT / "tools" / "TrayWindow.cs"),
        ], cwd=ROOT, check=True)
    sign_if_configured(output)
    print(output)
    print(checksum(output))


if __name__ == "__main__":
    main()
