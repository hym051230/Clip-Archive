"""Conservative, reversible moves for explicitly reviewed library entries."""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from collections import Counter

HOLD = ".clip-archive-hold"
_BAD_SELECTION = "请勾选 1 至 100 条不同的录像，并为每条录像保留一个副本。"
_KEY = re.compile(r"[a-f0-9]{24}")


def _plain(path, directory=False):
    """Exclude links, junctions and unexpected file types."""
    try:
        info = path.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
        return stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    except OSError:
        return False


def _same_version(path, row):
    try:
        s = path.stat()
        return _plain(path) and (s.st_size, s.st_mtime_ns) == (row["size"], row["modified"])
    except OSError:
        return False


def _checked_path(row, roots):
    path = Path(row["path"])
    if (not path.is_absolute() or path.drive.startswith("\\\\") or
            path.suffix.lower() not in (".mp4", ".m4v", ".mov") or
            HOLD in (part.casefold() for part in path.parts) or
            not any(root in path.parents for root in roots) or
            path.parent.resolve(strict=True) != path.parent or not _plain(path.parent, True) or
            hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:24] != row["id"]):
        raise ValueError("录像目录已变化。")
    return path


def _held(path):
    return path.parent / HOLD / path.name


def _rename(source, target):
    if os.path.lexists(target):
        raise FileExistsError
    if os.name == "nt":
        # On Windows rename fails if another file appears at the destination.
        source.rename(target)
    else:
        # POSIX rename would overwrite a racing destination. Use exclusive link.
        os.link(source, target, follow_symlinks=False)
        source.unlink()


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _valid_ids(ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100 or
            any(not isinstance(x, str) or not _KEY.fullmatch(x) for x in ids) or
            len(set(ids)) != len(ids)):
        raise ValueError(_BAD_SELECTION)


def _metadata(row):
    edits = json.loads(row["edits"])
    imported = json.loads(row["imported"])
    favorite = bool(edits.get("favorite", imported.get("favorite")))
    return favorite, edits.get("title") or imported.get("title") or Path(row["path"]).stem


class Cleanup:
    def __init__(self, archive, media):
        self.archive = archive
        self.media = media
        # Commit the journal before a move. An interrupted process can recover
        # either side of the rename without relying on an in-memory undo stack.
        with closing(archive._connect()) as db, db:
            for row in db.execute("SELECT * FROM held_recordings").fetchall():
                path = Path(row["path"])
                if not os.path.lexists(_held(path)) and _same_version(path, row):
                    db.execute("DELETE FROM held_recordings WHERE id=?", (row["id"],))
                elif not os.path.lexists(path) and _same_version(_held(path), row):
                    db.execute("UPDATE clips SET active=0 WHERE id=?", (row["id"],))

    def groups(self):
        buckets = {}
        bindings = self.archive.profiles.data["clips"]
        with closing(self.archive._connect()) as db:
            rows = db.execute("""
                SELECT c.*, e.id AS corrected FROM clips c
                LEFT JOIN event_corrections e ON c.id=e.id AND c.size=e.size AND c.modified=e.modified
                WHERE active=1 AND digest IN (
                    SELECT digest FROM clips WHERE active=1 AND digest IS NOT NULL
                    GROUP BY digest HAVING count(*)>1)
            """)
            for row in rows:
                favorite, _ = _metadata(row)
                edited = bool(json.loads(row["edits"]).keys() - {"favorite"} or
                              row["corrected"] or row["id"] in bindings)
                buckets.setdefault(row["digest"], []).append((favorite, edited, row["modified"], row["id"]))
        result = []
        for items in buckets.values():
            items.sort(reverse=True)
            star, edited, _, keep = items[0]
            result.append(dict(ids=[i[-1] for i in items], keep=keep,
                               reason="favorite" if star else "edited" if edited else "recent",
                               recommended=[k for f, e, _, k in items[1:] if not f and not e]))
        return result

    def held(self):
        result = []
        roots = {Path(p) for p in self.archive.roots()}
        with closing(self.archive._connect()) as db:
            for row in db.execute("SELECT * FROM held_recordings ORDER BY stamp DESC, id"):
                available = False
                try:
                    path = _checked_path(row, roots)
                    target = _held(path)
                    available = (not os.path.lexists(path) and _plain(target.parent, True)
                                 and _same_version(target, row))
                except (ValueError, OSError, RuntimeError):
                    pass
                result.append(dict(id=row["id"], title=row["title"], game=row["game"],
                                   size=row["size"], when=row["stamp"], available=available))
        return result

    def locate(self, key):
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise FileNotFoundError
        with closing(self.archive._connect()) as db:
            row = db.execute("SELECT * FROM held_recordings WHERE id=?", (key,)).fetchone()
        if row:
            original = _checked_path(row, {Path(p) for p in self.archive.roots()})
            target = _held(original)
            if _plain(target.parent, True) and _same_version(target, row):
                return target
        raise FileNotFoundError

    def cache(self, clear=False):
        count = total = 0
        # Only app-generated thumbnails. Never traverse directories, delete
        # originals, Medal covers, exports, backup files or database entries.
        for folder in (self.media.cache, self.media.posters):
            if not _plain(folder, True):
                continue
            try:
                with os.scandir(folder) as files:
                    for entry in files:
                        if not re.fullmatch(r"[a-f0-9]{32}\.jpg", entry.name):
                            continue
                        path = Path(entry.path)
                        try:
                            if not _plain(path):
                                continue
                            size = entry.stat(follow_symlinks=False).st_size
                            if clear:
                                path.unlink()
                            count += 1
                            total += size
                        except OSError:
                            continue
            except OSError:
                continue
        return dict(count=count, bytes=total)

    def hold(self, items, similar):
        if not isinstance(items, list) or any(not isinstance(o, dict) for o in items):
            raise ValueError(_BAD_SELECTION)
        ids = [o.get("id") for o in items]
        _valid_ids(ids)
        for item in items:
            keep = item.get("keep")
            if (set(item) != {"id", "keep", "kind"} or not isinstance(keep, str) or
                    not _KEY.fullmatch(keep) or keep in ids or item["kind"] not in ("similar", "exact")):
                raise ValueError(_BAD_SELECTION)
        return self._batch(items, lambda db, roots, item: self._hold(db, roots, item, similar))

    def restore(self, ids):
        _valid_ids(ids)
        return self._batch(ids, self._restore)

    def _batch(self, items, action):
        changed = 0
        reasons = Counter()
        with self.archive._scan_lock, closing(self.archive._connect()) as db:
            roots = {Path(p) for p in self.archive.roots()}
            for item in items:
                try:
                    outcome = action(db, roots, item)
                    if outcome is True:
                        changed += 1
                    else:
                        reasons[outcome or "changed"] += 1
                except (OSError, ValueError, RuntimeError, sqlite3.Error):
                    reasons["unavailable"] += 1
                    logging.info("Skipped unavailable recording during library maintenance")
        result = dict(changed=changed, skipped=len(items)-changed)
        if reasons:
            result["reasons"] = dict(reasons)
        return result

    def _hold(self, db, roots, item, similar):
        key, other = item["id"], item["keep"]
        if db.execute("SELECT 1 FROM held_recordings WHERE id=?", (key,)).fetchone():
            return "occupied"
        rows = {r["id"]: r for r in db.execute(
            "SELECT * FROM clips WHERE active=1 AND id IN (?,?)", (key, other))}
        if len(rows) != 2:
            return False
        row, keep = rows[key], rows[other]
        favorite, title = _metadata(row)
        if favorite:
            return "favorite"
        path, retained = _checked_path(row, roots), _checked_path(keep, roots)
        dest = _held(path)
        if os.path.lexists(dest):
            return "occupied"
        if not _same_version(path, row) or not _same_version(retained, keep):
            return False
        if item["kind"] == "exact":
            if not row["digest"] or row["digest"] != keep["digest"]:
                return False
            if _digest(retained) != row["digest"]:
                return False
        elif not similar(row, keep):
            return False
        digest = _digest(path)
        if item["kind"] == "exact" and digest != row["digest"]:
            return False
        if not _same_version(path, row) or not _same_version(retained, keep):
            return False
        dest.parent.mkdir(exist_ok=True)
        if not _plain(dest.parent, True) or dest.parent.resolve(strict=True) != dest.parent:
            return False
        with db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM clips WHERE active=1 AND id=?", (key,)).fetchone()
            if not current or _metadata(current)[0] or not _same_version(path, current):
                return False
            db.execute("INSERT INTO held_recordings VALUES(?,?,?,?,?,?,?,?)",
                       (key, str(path), title, row["game"], row["size"], row["modified"],
                        int(time.time()), digest))
        try:
            _rename(path, dest)
        except OSError:
            if _same_version(path, row):
                with db:
                    db.execute("DELETE FROM held_recordings WHERE id=?", (key,))
            raise
        with db:
            db.execute("UPDATE clips SET active=0 WHERE id=?", (key,))
        return True

    @staticmethod
    def _restore(db, roots, key):
        row = db.execute("SELECT * FROM held_recordings WHERE id=?", (key,)).fetchone()
        if not row:
            return False
        path = _checked_path(row, roots)
        dest = _held(path)
        if os.path.lexists(path):
            return "occupied"
        if (not _plain(dest.parent, True) or
                not _same_version(dest, row) or _digest(dest) != row["digest"] or
                not _same_version(dest, row)):
            return False
        _rename(dest, path)
        with db:
            db.execute("UPDATE clips SET active=1, size=?, modified=?, digest=? WHERE id=?",
                       (row["size"], row["modified"], row["digest"], key))
            db.execute("DELETE FROM held_recordings WHERE id=?", (key,))
        return True
