"""Download an explicitly requested Windows installer from this project's stable release."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import stat
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


LATEST = "https://api.github.com/repos/hym051230/Clip-Archive/releases/latest"
RELEASES = "https://github.com/hym051230/Clip-Archive/releases"
ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
MAX_JSON = 128 * 1024
MAX_INSTALLER = 256 * 1024 * 1024
BLOCK = 128 * 1024


def version_key(tag):
    if isinstance(tag, str) and re.fullmatch(r"v?[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", tag):
        return tuple(map(int, tag.lstrip("v").split(".")))
    return ()


def _cdn(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in ASSET_HOSTS and not parts.fragment


class _ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The API endpoint must never redirect. Only the installer may use GitHub's CDN.
        if req.full_url == LATEST or not _cdn(newurl):
            raise ValueError("Unexpected GitHub redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(request, timeout):
    return build_opener(_ReleaseRedirect()).open(request, timeout=timeout)


def stable_release(current, opener=None):
    request = Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                       "User-Agent": "Clip-Archive/" + current})
    with (opener or open_url)(request, timeout=8) as response:
        if response.geturl() != LATEST:
            raise ValueError("Unexpected endpoint")
        raw = response.read(MAX_JSON + 1)
    if len(raw) > MAX_JSON:
        raise ValueError("Oversized release metadata")
    info = json.loads(raw)
    if (not isinstance(info, dict) or not version_key(info.get("tag_name"))
            or info.get("draft") or info.get("prerelease")):
        raise ValueError("Not a stable version")
    return info


@dataclass(frozen=True)
class Installer:
    name: str
    url: str
    size: int
    digest: str


def latest_installer(current, expected):
    # Refresh metadata on demand. Never use URLs or digests from local settings or the UI.
    if not version_key(current) or version_key(expected) <= version_key(current):
        raise ValueError("Not an upgrade")
    info = stable_release(current)
    if info["tag_name"] != "v" + expected or not isinstance(info.get("assets"), list):
        raise ValueError("Check for updates again")
    name = f"Clip-Archive-v{expected}-windows-x64.exe"
    url = f"{RELEASES}/download/v{expected}/{name}"
    matches = [a for a in info["assets"] if isinstance(a, dict) and a.get("name") == name]
    if len(matches) != 1:
        raise ValueError("Installer unavailable")
    asset = matches[0]
    size, digest = asset.get("size"), asset.get("digest")
    if (asset.get("state") != "uploaded" or asset.get("browser_download_url") != url
            or type(size) is not int or not 0 < size <= MAX_INSTALLER
            or not isinstance(digest, str) or not re.fullmatch("sha256:[0-9a-f]{64}", digest)):
        raise ValueError("Unverifiable installer metadata")
    return Installer(name, url, size, digest[7:])


def _plain(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unsafe update location")
    return info


def verified_file(folder, asset):
    _plain(folder.parent, directory=True)
    _plain(folder, directory=True)
    path = folder / asset.name
    if _plain(path).st_size == asset.size:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while chunk := source.read(BLOCK):
                digest.update(chunk)
        if digest.hexdigest() == asset.digest:
            return path
    raise ValueError("Installer verification failed")


def download_installer(folder: Path, asset: Installer, progress):
    _plain(folder.parent, directory=True)
    folder.mkdir(mode=0o700, exist_ok=True)
    _plain(folder, directory=True)
    target = folder / asset.name
    try:
        _plain(target)
    except FileNotFoundError:
        pass
    else:
        try:
            return verified_file(folder, asset)
        except ValueError:
            # A damaged cached installer is replaced only after verifying a fresh copy.
            pass
    req = Request(asset.url, headers={"User-Agent": "Clip-Archive", "Accept": "application/octet-stream"})
    deadline = time.monotonic() + 1200
    digest, received = hashlib.sha256(), 0
    temp = None
    try:
        with open_url(req, timeout=20) as response:
            if response.status != 200 or (response.geturl() != asset.url and not _cdn(response.geturl())):
                raise ValueError("Unexpected installer response")
            length = response.headers.get("Content-Length")
            if length is not None and length != str(asset.size):
                raise ValueError("Unexpected installer length")
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as output:
                temp = Path(output.name)
                while chunk := response.read(BLOCK):
                    received += len(chunk)
                    if received > asset.size or time.monotonic() > deadline:
                        raise ValueError("Download limit exceeded")
                    digest.update(chunk)
                    output.write(chunk)
                    progress(received)
        if received != asset.size or digest.hexdigest() != asset.digest:
            raise ValueError("Installer verification failed")
        # Windows may briefly hold a newly written executable open for scanning.
        for delay in (0.05, 0.15, 0.3, None):
            _plain(folder, directory=True)
            try:
                temp.replace(target)
                break
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)
        return target
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
