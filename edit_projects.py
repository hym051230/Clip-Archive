"""Private, editable Auto Edit projects. Removing a record never removes media."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import stat
import time
from uuid import uuid4

from credits import kill_times
from montage import plan_montage
from montage_render import MAX_DURATION, MAX_PARTS


_CONFLICT = "作品已在其他窗口更新或移除，请刷新后再试。"
_CHANGED = "原始录像已更改或缺失，请重新扫描。"
_INVALID = "作品时间轴无效，请重新检查选段。"
_LANES = {
    "parts": (MAX_PARTS, {"id", "start", "end", "speed", "volume", "transition"}),
    "overlays": (6, {"id", "start", "end", "at", "width", "corner"}),
    "keyframes": (32, {"at", "zoom", "x", "y"}),
    "captions": (48, {"start", "end", "text", "style", "position"}),
    "effects": (48, {"at", "sound", "volume"}),
}
_DEFAULTS = dict(duration=60, aspect="16:9", fit="blur", quality="1080", transition="cut",
                 transitionMs=350, audioDesk=None, backdrop=None, intro="", watermark="", gameVolume=75, musicVolume=40)


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def _source_stamp(source):
    """Keep just the same version identity used to reopen a local draft."""
    if (not isinstance(source, dict) or not isinstance(source.get("id"), str)
            or not re.fullmatch("[a-f0-9]{24}", source["id"])
            or not _number(source.get("mtime"), -1e12, 1e12)
            or type(source.get("size")) is not int or not 0 < source["size"] < 2**53):
        raise ValueError(_INVALID)
    return source["id"], source["size"], source["mtime"]


def _remember(db, sources, used_at):
    # Validate the whole set before writing, including during legacy import.
    stamps = {_source_stamp(item) for item in sources}
    db.executemany("""INSERT INTO used_sources (id, size, mtime, usedAt) VALUES (?, ?, ?, ?)
        ON CONFLICT(id, size, mtime) DO UPDATE SET usedAt=max(usedAt, excluded.usedAt)""",
                   ((*stamp, used_at) for stamp in stamps))


def _name(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 80
            or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)):
        raise ValueError("作品名称须为 1 至 80 个字符。")
    return value.strip()


def _check(key, revision):
    if (not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key)
            or type(revision) is not int or not 1 <= revision <= 2**53-1):
        raise ValueError(_CONFLICT)


def _timeline(edit, sources):
    """Keep only the studio's portable draft format, never audio handles or paths."""
    if not isinstance(edit, dict) or not isinstance(edit.get("body"), dict):
        raise ValueError(_INVALID)
    raw = edit["body"]
    if raw.get("preset") != "selection" or set(raw) - _DEFAULTS.keys() - _LANES.keys() - {"ids", "preset"}:
        raise ValueError(_INVALID)
    body = {key: raw.get(key, default) for key, default in _DEFAULTS.items()}
    for key, (limit, fields) in _LANES.items():
        items = raw.get(key, [])
        if (not isinstance(items, list) or len(items) > limit
                or any(not isinstance(item, dict) or set(item) - fields for item in items)):
            raise ValueError(_INVALID)
        body[key] = items
    for text in [body["intro"], body["watermark"], *(row.get("text") for row in body["captions"])]:
        if not isinstance(text, str) or re.search(r"[a-z]:[\\/]|\\\\|file://", text, re.I):
            raise ValueError(_INVALID)
    if not body["parts"] or not isinstance(sources, list):
        raise ValueError(_INVALID)
    for item in body["parts"] + body["overlays"]:
        if not isinstance(item.get("id"), str) or not re.fullmatch("[a-f0-9]{24}", item["id"]):
            raise ValueError(_INVALID)
    body.update(preset="selection", ids=list(dict.fromkeys(item["id"] for item in body["parts"])))
    keys = list(dict.fromkeys(item["id"] for item in body["parts"] + body["overlays"]))
    if raw.get("ids") != body["ids"] or len(keys) != len(sources):
        raise ValueError(_INVALID)
    for key, source in zip(keys, sources):
        if (not isinstance(source, dict) or set(source) != {"id", "mtime", "size"}
                or key != source["id"]):
            raise ValueError(_INVALID)
        _source_stamp(source)
    head, music = edit.get("head", 0), edit.get("music")
    if not _number(head, 0, MAX_DURATION):
        raise ValueError(_INVALID)
    if music is not None and (not isinstance(music, dict) or set(music) != {"at", "start", "sync"}
                              or not _number(music["at"], 0, MAX_DURATION) or not _number(music["start"], 0, 86400)
                              or type(music["sync"]) is not bool):
        raise ValueError(_INVALID)
    return dict(body=body, head=head, music=music)


class _Selection:
    """Validate a project against its sources without rebuilding the entire library."""

    def __init__(self, archive, sources, *, verify_only=False):
        keys = [s["id"] for s in sources]
        self.analyses = {}
        if verify_only and hasattr(type(archive), "media_sources"):
            rows = archive.media_sources(keys)
        elif hasattr(type(archive), "selection"):
            rows = {}
            for item, analysis in archive.selection(keys):
                rows[item["id"]] = item
                self.analyses[item["id"]] = analysis
        elif hasattr(archive, "grid_rows"):
            rows = {key: item for key, _, item in archive.grid_rows({}, keys)}
        else:
            rows = {c["id"]: c for c in archive.clips() if c["id"] in keys}
        for source in sources:
            item = rows.get(source["id"])
            if not item or item["mtime"] != source["mtime"] or item["size"] != source["size"]:
                raise ValueError(_CHANGED)
            if item.get("path"):
                try:
                    info = Path(item["path"]).stat()
                except OSError:
                    raise ValueError(_CHANGED) from None
                if (info.st_size, info.st_mtime_ns / 1e9) != (source["size"], source["mtime"]):
                    raise ValueError(_CHANGED)
        self.rows = rows
        self.archive = archive

    def clips(self):
        return list(self.rows.values())

    def analysis(self, key):
        if key not in self.analyses:
            self.analyses[key] = self.archive.analysis(key)
        return self.analyses[key]

    def kills(self, parts):
        # A replay of a kill on the same timeline must not add another kill.
        count = 0
        for key, clip in self.rows.items():
            kept = [p for p in parts if p["id"] == key]
            if kept:
                count += sum(any(p["start"] <= t < p["end"] for p in kept)
                             for t in kill_times(clip, self.analysis(key)))
        return count


def _stamp(path):
    try:
        info = path.lstat()
    except OSError:
        raise FileNotFoundError from None
    if (not path.is_absolute() or path.suffix.lower() != ".mp4" or not stat.S_ISREG(info.st_mode)
            or info.st_size < 1 or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise FileNotFoundError
    return _json([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])


def _public(row):
    if row is None:
        raise ValueError(_CONFLICT)
    out = dict(row)
    if "edit" in out:
        out["edit"] = json.loads(out["edit"])
    out["sources"] = json.loads(out["sources"])
    out["needsMusic"] = bool(out["needsMusic"])
    out["output"] = Path(out["output"]).name if out["output"] else ""
    out.pop("stamp", None)
    return out


def _fields(edit, sources, duration, kills):
    body = edit["body"]
    return dict(edit=_json(edit), sources=_json(sources), duration=duration, kills=kills,
                aspect=body["aspect"], parts=len(body["parts"]), needsMusic=edit["music"] is not None)


class Projects:
    def __init__(self, data_dir, archive, tracks):
        self.path = Path(data_dir) / "auto-edits.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.archive, self.tracks = archive, tracks
        with closing(self._connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT, mode TEXT, revision INTEGER,
                    created REAL, updated REAL, matched INTEGER, skipped INTEGER,
                    duration REAL, kills INTEGER, aspect TEXT, parts INTEGER, needsMusic INTEGER,
                    sources TEXT, edit TEXT, output TEXT, stamp TEXT, outputRevision INTEGER);
                CREATE INDEX IF NOT EXISTS recent_projects ON projects(updated DESC);
                CREATE TABLE IF NOT EXISTS versions (
                    id TEXT, revision INTEGER, updated REAL, duration REAL, parts INTEGER,
                    edit TEXT, sources TEXT, PRIMARY KEY(id,revision));
                CREATE TRIGGER IF NOT EXISTS versions_save BEFORE UPDATE OF edit ON projects
                WHEN OLD.edit <> NEW.edit BEGIN
                    INSERT OR REPLACE INTO versions VALUES (
                        OLD.id,OLD.revision,OLD.updated,OLD.duration,OLD.parts,OLD.edit,OLD.sources);
                    DELETE FROM versions WHERE id=OLD.id AND revision NOT IN (
                        SELECT revision FROM versions WHERE id=OLD.id ORDER BY revision DESC LIMIT 8);
                END;
                CREATE TRIGGER IF NOT EXISTS versions_remove AFTER DELETE ON projects BEGIN
                    DELETE FROM versions WHERE id=OLD.id;
                END;
                CREATE TABLE IF NOT EXISTS used_sources (
                    id TEXT NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, usedAt REAL NOT NULL,
                    PRIMARY KEY(id, size, mtime)) WITHOUT ROWID;
            """)
            # Import successful v2.1 exports only when their sources are known.
            # A modified draft does not prove which sources the older MP4 used.
            # A one-time migration lets forgotten entries stay forgotten.
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                for row in db.execute("""SELECT sources, updated FROM projects
                        WHERE output <> '' AND stamp <> '' AND outputRevision=revision"""):
                    if not _number(row["updated"], 0, 1e12):
                        continue
                    try:
                        _remember(db, json.loads(row["sources"]), row["updated"])
                    except (TypeError, ValueError):
                        continue
                db.execute("PRAGMA user_version=1")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def used(self):
        """Snapshot for one selection pass, keyed by (clip ID, size, modification time)."""
        with closing(self._connect()) as db:
            return {tuple(row) for row in db.execute("SELECT id, size, mtime FROM used_sources")}

    def usage(self):
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute("""
                SELECT id, size, mtime, usedAt FROM used_sources ORDER BY usedAt DESC, id, size, mtime""")]

    def mark_used(self, sources):
        """Record the trusted source snapshot after a successful standalone export."""
        with closing(self._connect()) as db, db:
            _remember(db, sources, time.time())

    def forget(self, id):
        if not isinstance(id, str) or not re.fullmatch("[a-f0-9]{24}", id):
            raise ValueError(_CHANGED)
        with closing(self._connect()) as db, db:
            return db.execute("DELETE FROM used_sources WHERE id=?", (id,)).rowcount

    def clear_usage(self):
        with closing(self._connect()) as db, db:
            return db.execute("DELETE FROM used_sources").rowcount

    def create(self, name, mode, generated):
        return self.create_many([(name, mode, generated)])[0]

    def create_many(self, episodes):
        """Validate all drafts before saving a split reel in one transaction."""
        rows = [self._prepare(name, mode, generated) for name, mode, generated in episodes]
        with closing(self._connect()) as db, db:
            for values in rows:
                db.execute("""INSERT INTO projects
                    (id,name,mode,revision,created,updated,matched,skipped,duration,kills,aspect,parts,needsMusic,sources,edit)
                    VALUES (:id,:name,:mode,1,:now,:now,:matched,:skipped,:duration,:kills,:aspect,:parts,
                            :needsMusic,:sources,:edit)""", values)
            return [self._read(db, row["id"]) for row in rows]

    @staticmethod
    def _prepare(name, mode, generated):
        # Only server-generated, already planned timelines reach this method.
        if mode not in ("single", "recent", "background"):
            raise ValueError(_INVALID)
        sources = generated["sources"]
        edit = _timeline(generated["edit"], sources)
        now = time.time()
        values = _fields(edit, sources, generated["duration"], generated["kills"])
        values.update(id=uuid4().hex, name=_name(name), mode=mode, now=now,
                      matched=generated["matched"], skipped=generated["skipped"])
        return values

    @staticmethod
    def _read(db, key):
        return _public(db.execute("SELECT * FROM projects WHERE id=?", (key,)).fetchone())

    def get(self, id):
        _check(id, 1)
        with closing(self._connect()) as db:
            return self._read(db, id)

    def list(self):
        with closing(self._connect()) as db:
            return [_public(row) for row in db.execute("""
                SELECT id,name,mode,revision,created,updated,matched,skipped,duration,kills,
                    aspect,parts,needsMusic,sources,output,outputRevision
                FROM projects ORDER BY updated DESC,rowid DESC""")]

    def validate(self, project):
        _Selection(self.archive, project["sources"], verify_only=True)

    def versions(self, id, revision, previous=None):
        _check(id, revision)
        with closing(self._connect()) as db:
            if self._read(db, id)["revision"] != revision:
                raise ValueError(_CONFLICT)
            if previous is None:
                return [dict(row) for row in db.execute(
                    "SELECT revision,updated,duration,parts FROM versions WHERE id=? ORDER BY revision DESC", (id,))]
            _check(id, previous)
            row = db.execute("SELECT sources,edit FROM versions WHERE id=? AND revision=?", (id, previous)).fetchone()
            if not row:
                raise ValueError(_CONFLICT)
            sources = json.loads(row["sources"])
            _Selection(self.archive, sources, verify_only=True)
            return dict(edit=_timeline(json.loads(row["edit"]), sources), sources=sources)

    def save(self, id, revision, edit, sources):
        _check(id, revision)
        edit = _timeline(edit, sources)
        # No catalog write lock while verifying media, time ranges and FX layers.
        selected = _Selection(self.archive, sources)
        plan = plan_montage(selected, self.tracks, edit["body"])
        edit["head"] = min(edit["head"], plan["duration"])
        values = _fields(edit, sources, plan["duration"], selected.kills(plan["parts"]))
        values.update(id=id, revision=revision, now=time.time())
        with closing(self._connect()) as db, db:
            changed = db.execute("""UPDATE projects SET edit=:edit,sources=:sources,duration=:duration,
                kills=:kills,aspect=:aspect,parts=:parts,needsMusic=:needsMusic,updated=:now,revision=revision+1
                WHERE id=:id AND revision=:revision""", values)
            if not changed.rowcount:
                raise ValueError(_CONFLICT)
            return self._read(db, id)

    def rename(self, id, revision, name):
        _check(id, revision)
        with closing(self._connect()) as db, db:
            changed = db.execute("""UPDATE projects SET name=?,updated=?,revision=revision+1,
                outputRevision=CASE WHEN outputRevision=revision THEN revision+1 ELSE outputRevision END
                WHERE id=? AND revision=?""", (_name(name), time.time(), id, revision))
            if not changed.rowcount:
                raise ValueError(_CONFLICT)
            return self._read(db, id)

    def remove(self, id, revision):
        _check(id, revision)
        with closing(self._connect()) as db, db:
            if not db.execute("DELETE FROM projects WHERE id=? AND revision=?", (id, revision)).rowcount:
                raise ValueError(_CONFLICT)
        return {"removed": True}

    def attach(self, id, path, revision=None, sources=None):
        """Only the renderer may supply an output path. Never take one from a request."""
        _check(id, 1 if revision is None else revision)
        path = Path(path).absolute()
        stamp = _stamp(path)
        with closing(self._connect()) as db, db:
            # Removal while rendering is final. A late render cannot supersede a newer one.
            now = time.time()
            changed = db.execute("""UPDATE projects SET output=?,stamp=?,outputRevision=coalesce(?,revision),
                updated=? WHERE id=? AND coalesce(?,revision) BETWEEN coalesce(outputRevision,1) AND revision""",
                                 (str(path), stamp, revision, now, id, revision))
            project = self._read(db, id) if changed.rowcount else None
            # A render may finish after an edit or project removal. Use the
            # original render snapshot if the current draft has changed.
            if sources is None and project and project["outputRevision"] == project["revision"]:
                sources = project["sources"]
            if sources is not None:
                _remember(db, sources, now)
            return project

    def file(self, id):
        try:
            _check(id, 1)
        except ValueError:
            raise FileNotFoundError from None
        with closing(self._connect()) as db:
            row = db.execute("SELECT output,stamp FROM projects WHERE id=?", (id,)).fetchone()
        if not row or not row["output"]:
            raise FileNotFoundError
        path = Path(row["output"])
        if _stamp(path) != row["stamp"]:
            raise FileNotFoundError
        return path
