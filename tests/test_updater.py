"""Exercise the release channel without making network calls or executing an installer."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request

from preferences import Preferences
import updater


PAYLOAD = b"installer test" * 12000
NAME = "Clip-Archive-v1.0.0-windows-x64.exe"
URL = updater.RELEASES + "/download/v1.0.0/" + NAME
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/test?signed=query"
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()


def release(**fields):
    asset = dict(name=NAME, browser_download_url=URL, state="uploaded",
                 size=len(PAYLOAD), digest="sha256:" + DIGEST)
    asset.update(fields)
    return dict(tag_name="v1.0.0", draft=False, prerelease=False, assets=[asset])


def response(data=None, url=CDN, length=None):
    data = PAYLOAD if data is None else data
    stream = BytesIO(data)
    stream.status = 200
    stream.geturl = lambda: url
    stream.headers = {} if length is None else {"Content-Length": str(length)}
    return stream


def metadata(**fields):
    return response(json.dumps(release(**fields)).encode(), updater.LATEST)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.prefs = Preferences(self.base, "0.9.0")
        self.prefs.latest = "1.0.0"
        self.folder = self.base / "updates"

    def finish(self, expected="done"):
        for _ in range(200):
            status = self.prefs.status()["download"]
            if status["state"] != "running":
                self.assertEqual(status["state"], expected)
                return status
            time.sleep(.01)
        self.fail("Worker did not finish")

    def test_patch_update_download_then_reopen_after_upgrade(self):
        self.prefs = Preferences(self.base, "1.0.0")
        name = "Clip-Archive-v1.0.1-windows-x64.exe"
        url = updater.RELEASES + "/download/v1.0.1/" + name
        info = dict(release(name=name, browser_download_url=url), tag_name="v1.0.1")
        data = json.dumps(info).encode()
        self.prefs.configure({"autoUpdate": False, "encoder": "cpu"})
        with patch("preferences.urlopen", return_value=response(data, updater.LATEST)):
            self.prefs.check(manual=True)
            for _ in range(200):
                if not self.prefs.status()["checking"]:
                    break
                time.sleep(.01)
        self.assertTrue(self.prefs.status()["newer"])
        with patch("updater.open_url", side_effect=[response(data, updater.LATEST), response()]):
            self.prefs.download()
            self.assertEqual(self.finish()["version"], "1.0.1")
            self.assertEqual(self.prefs.downloaded_file(), self.folder / name)
        after = Preferences(self.base, "1.0.1").status()
        self.assertFalse(after["newer"])
        self.assertFalse(after["autoUpdate"])
        self.assertEqual(after["encoder"], "cpu")

    def test_metadata_rejects_oversize_redirect_and_unstable_releases(self):
        for data in ([], None, {"tag_name": "v1.0.0-beta"}, {"tag_name": "v１.0.0"},
                     dict(release(), draft=True), dict(release(), prerelease=True)):
            with self.subTest(data=data), self.assertRaises(ValueError):
                updater.stable_release("0.9.0", lambda *a, **kw: response(json.dumps(data).encode(), updater.LATEST))
        for stream in (response(b" " * updater.MAX_JSON + b"{}", updater.LATEST),
                       response(json.dumps(release()).encode(), "https://example.com")):
            with self.assertRaises(ValueError):
                updater.stable_release("0.9.0", lambda *a, **kw: stream)

    def test_only_newer_exact_latest_asset_with_digest_and_bounded_length(self):
        for options in (dict(name="../" + NAME), dict(state="new"), dict(size=True),
                        dict(browser_download_url="https://example.com/" + NAME),
                        dict(browser_download_url=URL + "?mirror=1"), dict(size=updater.MAX_INSTALLER + 1),
                        dict(size=0), dict(digest=None), dict(digest="md5:" + DIGEST), dict(digest="sha256:aa")):
            with self.subTest(options=options), patch("updater.open_url", return_value=metadata(**options)) as send:
                with self.assertRaises(ValueError):
                    updater.latest_installer("0.9.0", "1.0.0")
                send.assert_called_once()
        for data in (dict(release(), assets=[]), dict(release(), assets=release()["assets"] * 2),
                     dict(release(), tag_name="v1.0.1"), dict(release(), assets=None)):
            with patch("updater.stable_release", return_value=data), self.assertRaises(ValueError):
                updater.latest_installer("0.9.0", "1.0.0")
        with patch("updater.open_url") as send:
            for old in ("", "0.9.0", "0.8.0", "1.0.0/../../bin"):
                self.prefs.latest = old
                with self.assertRaises(ValueError):
                    self.prefs.download()
            send.assert_not_called()

    def test_redirects_filtered_before_following(self):
        handler = updater._ReleaseRedirect()
        for start, end in ((updater.LATEST, CDN), (URL, "https://example.com"),
                           (URL, CDN.replace("https:", "http:")), (URL, CDN.replace(".com", ".com.invalid")),
                           (URL, CDN.replace(".com", ".com@localhost")), (URL, CDN.replace(".com", ".com:80"))):
            with self.subTest(end=end), self.assertRaises(ValueError):
                handler.redirect_request(Request(start), None, 302, "", {}, end)
        req = handler.redirect_request(Request(URL), None, 302, "", {}, CDN)
        self.assertEqual(req.full_url, CDN)

    def test_nonblocking_transfer_coalesces_requests_and_rechecks_for_reveal(self):
        started, resume = threading.Event(), threading.Event()
        binary = response(length=len(PAYLOAD))
        read = binary.read

        def delayed_read(n):
            if binary.tell() == updater.BLOCK:
                started.set()
                resume.wait(3)
            return read(n)

        binary.read = delayed_read
        with patch("updater.open_url", side_effect=[metadata(), binary]) as send:
            try:
                self.assertEqual(self.prefs.download()["download"]["state"], "running")
                self.assertTrue(started.wait(2))
                self.prefs.check(manual=True)
                partial = self.prefs.download()["download"]
                self.assertEqual(partial, dict(state="running", bytes=updater.BLOCK,
                                               total=len(PAYLOAD), version="1.0.0"))
                self.assertFalse((self.folder / NAME).exists())
                with self.assertRaises(ValueError):
                    self.prefs.downloaded_file()
            finally:
                resume.set()
            self.assertEqual(self.finish()["bytes"], len(PAYLOAD))
            self.assertEqual([c.args[0].full_url for c in send.call_args_list], [updater.LATEST, URL])
            self.assertEqual(self.prefs.downloaded_file(), self.folder / NAME)
            self.assertEqual(list(self.folder.iterdir()), [self.folder / NAME])
            self.prefs.download()
            self.assertEqual(send.call_count, 2)
        (self.folder / NAME).write_bytes(b"x" * len(PAYLOAD))
        with self.assertRaises(ValueError):
            self.prefs.downloaded_file()
        self.finish("error")
        with patch("updater.open_url", side_effect=[metadata(), response()]):
            self.prefs.download()
            self.finish()
            self.assertEqual(self.prefs.downloaded_file().read_bytes(), PAYLOAD)

    def test_offline_mismatch_cleanup_and_cache_reuse(self):
        for binary in (TimeoutError(), response(b"short"), response(PAYLOAD + b"!"),
                       response(b"x" * len(PAYLOAD)), response(length=1), response(url="https://example.com")):
            with self.subTest(binary=binary), patch("updater.open_url", side_effect=[metadata(), binary]):
                self.prefs.download()
                self.finish("error")
                self.assertEqual(list(self.folder.iterdir()), [])
                with self.assertRaises(ValueError):
                    self.prefs.downloaded_file()
        (self.folder / NAME).write_bytes(PAYLOAD)
        with patch("updater.open_url", side_effect=[metadata()]) as send:
            self.prefs.download()
            self.finish()
            send.assert_called_once()
            self.assertEqual(self.prefs.downloaded_file(), self.folder / NAME)

    def test_reparse_folder_refused(self):
        self.folder.mkdir()
        original = Path.lstat

        def fake_lstat(path):
            data = original(path)
            if path == self.folder:
                return type("Reparse", (), dict(st_mode=data.st_mode, st_file_attributes=0x400))
            return data

        with patch.object(Path, "lstat", fake_lstat), patch("updater.open_url", side_effect=[metadata()]) as send:
            self.prefs.download()
            self.finish("error")
            send.assert_called_once()
        self.assertEqual(list(self.folder.iterdir()), [])
