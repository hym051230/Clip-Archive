"""Local project catalog, using only synthetic sources in a temporary directory."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest

from edit_projects import Projects
from music import Soundtracks


class Library:
    def __init__(self, home):
        self.rows = {}
        for n in range(2):
            path = home / f"source{n}.mp4"
            path.write_bytes(b"source")
            st = path.stat()
            key = f"{n:024x}"
            self.rows[key] = dict(id=key, size=st.st_size, mtime=st.st_mtime_ns / 1e9,
                                  path=str(path), title=path.stem, game="apex", duration=10,
                                  recordedAt=st.st_mtime, events=[dict(kind="kill", t=2)], kills=1)

    def grid_rows(self, previous, keys):
        for key in keys:
            if key in self.rows:
                yield key, b"", self.rows[key]

    def analysis(self, key):
        return None


class EditProjects(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.archive = Library(self.root)
        self.store = Projects(self.root, self.archive, Soundtracks())
        main, pip = self.archive.rows
        self.stamps = [{k: c[k] for k in ("id", "size", "mtime")} for c in self.archive.rows.values()]
        body = dict(preset="selection", ids=[main], duration=60,
                    parts=[dict(id=main, start=1, end=6, speed=1, volume=100)],
                    overlays=[], aspect="16:9", quality="1080")
        self.generated = dict(edit=dict(body=body, head=0, music=None), sources=self.stamps[:1],
                              duration=5, kills=1, matched=3, skipped=2)
        self.pip = dict(id=pip, start=0, end=1, at=0, width=25, corner="tr")
        self.project = self.store.create("  第一次  ", "single", self.generated)
        self.key = self.project["id"]
        self.edit = self.project["edit"]
        self.output = self.root / "render.mp4"
        self.output.write_bytes(b"output")

    def save(self, revision=1):
        return self.store.save(self.key, revision, self.edit, self.project["sources"])

    def test_studio_audio_and_effects_survive_reopening_and_projects_stay_separate(self):
        self.store.create("Second", "background", self.generated)
        self.edit.update(music={"at": 1, "start": 3.25, "sync": True}, head=2)
        self.edit["body"].update(gameVolume=90, musicVolume=42, aspect="9:16",
                                  captions=[dict(start=0, end=1, text="nice", style="boxed", position="top")],
                                  effects=[dict(at=1, sound="click", volume=90)], overlays=[self.pip])
        self.edit["body"]["parts"][0]["volume"] = 0
        saved = self.store.save(self.key, 1, self.edit, self.stamps)
        again = Projects(self.root, self.archive, Soundtracks())
        self.assertEqual(again.get(self.key), saved)
        self.assertEqual(saved["edit"], self.edit)
        self.assertTrue(saved["needsMusic"])
        self.assertEqual(saved["aspect"], "9:16")
        self.assertEqual(saved["revision"], 2)
        summaries = again.list()
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[0]["name"], "第一次")
        self.assertNotIn("edit", summaries[0])
        self.assertEqual(summaries[1]["aspect"], "16:9")
        self.assertEqual(summaries[1]["revision"], 1)

    def test_replay_never_inflates_kills_and_unknown_intervals_do_not_block_saving(self):
        parts = self.edit["body"]["parts"]
        parts.append(dict(parts[0]))
        saved = self.save()
        self.assertEqual((saved["kills"], saved["duration"], saved["parts"]), (1, 10, 2))
        parts.pop()
        parts[0].update(start=3, end=6)
        self.edit["head"] = 4
        second = self.save(2)
        self.assertEqual(second["kills"], 0)
        self.assertEqual(second["edit"]["head"], 3)

    def test_invalid_edit_and_runtime_audio_data_rejected(self):
        for field, value in [("music", "secret"), ("path", "not trusted"), ("duration", 400),
                             ("intro", "file://secret"), ("parts", [{}]), ("ids", []), ("gameVolume", 110),
                             ("preset", "today"), ("captions", [{"text": "c:\\private"}])]:
            edit = deepcopy(self.edit)
            edit["body"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.save(self.key, 1, edit, self.project["sources"])
        self.edit["music"] = {"at": 0, "start": 0, "sync": False, "token": "temporary"}
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.store.get(self.key)["revision"], 1)

    def test_source_stamps_cover_added_clips_and_replacements_before_rescan(self):
        self.store.validate(self.project)
        self.edit["body"]["overlays"] = [self.pip]
        with self.assertRaises(ValueError):
            self.save()
        self.edit["body"]["overlays"] = []
        source = self.archive.rows[self.stamps[0]["id"]]
        source["size"] += 1
        with self.assertRaises(ValueError):
            self.save()
        source["size"] -= 1
        Path(source["path"]).write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            self.store.validate(self.project)
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.store.get(self.key)["revision"], 1)

    def test_atomic_revision_and_concurrent_edit_conflict(self):
        barrier = threading.Barrier(2)

        def attempt():
            barrier.wait(timeout=5)
            try:
                return self.save()["revision"]
            except ValueError:
                return 0

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: attempt(), [1, 2])), [0, 2])
        for action in (lambda: self.store.rename(self.key, 1, "Oops"), lambda: self.store.remove(self.key, 1),
                       lambda: self.store.remove(self.key, True), lambda: self.store.rename(self.key, 2, "\n")):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(self.store.get(self.key)["name"], "第一次")

    def test_renders_follow_project_revision_and_removal_preserves_media(self):
        self.store.attach(self.key, self.output, 1)
        item = self.store.rename(self.key, 1, "New title")
        self.assertEqual(item["outputRevision"], 2)
        self.assertEqual(self.store.file(self.key), self.output)
        self.assertEqual(item["output"], self.output.name)
        self.assertNotIn(str(self.root), json.dumps(item))
        self.edit["body"]["gameVolume"] = 25
        updated = self.save(2)
        self.assertLess(updated["outputRevision"], updated["revision"])
        self.store.attach(self.key, self.output, 3)
        self.assertIsNone(self.store.attach(self.key, self.output, 2))
        self.assertEqual(self.store.list()[0]["outputRevision"], 3)
        self.store.remove(self.key, 3)
        self.assertEqual(self.store.list(), [])
        self.assertIsNone(self.store.attach(self.key, self.output, 3))
        with self.assertRaises(FileNotFoundError):
            self.store.file(self.key)
        self.assertTrue(self.output.exists())
        self.assertTrue(all(Path(c["path"]).exists() for c in self.archive.rows.values()))

    def test_missing_replaced_or_non_mp4_outputs_unavailable(self):
        with self.assertRaises(FileNotFoundError):
            self.store.file(str(self.output))
        other = self.root / "wrong.txt"
        other.write_bytes(b"invalid")
        for path in [other, self.root / "missing.mp4", self.root]:
            with self.assertRaises(FileNotFoundError):
                self.store.attach(self.key, path)
        self.store.attach(self.key, self.output)
        self.output.write_bytes(b"different output")
        with self.assertRaises(FileNotFoundError):
            self.store.file(self.key)
        self.output.unlink()
        with self.assertRaises(FileNotFoundError):
            self.store.file(self.key)
