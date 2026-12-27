"""Local discovery of recordings and a persistent, user-editable index."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import stat
import struct
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path
from cuts import plan
from highlights import enrich

try:
    import metadata
except ModuleNotFoundError:
    metadata = None


_SKIP = {
    "recently deleted", "outplayed-backup", "temp", "tmp", "trash", "$recycle.bin",
    "thumbnails", "screenshots", "exports", "video-editor", "edits", "reels", "最近删除",
}
_GAME = {
    "apex": re.compile(r"apex[ _-]*legends|(?<![a-z])apex(?![a-z])|艾派克斯", re.I),
    "r6": re.compile(r"rainbow[ _-]*(?:six|6)|(?<![a-z])r6(?:s|siege)?(?![a-z])|彩虹六号|彩六", re.I),
}
_MEDAL = re.compile(r"MedalTV.*?(\d{14})\d{3}", re.I)
_OUTPLAYED = re.compile(
    r".*?[_ ](\d{1,2}-\d{1,2}-\d{4})[_ ](\d{1,2}-\d{1,2}-\d{1,2})-\d+(?:_(\d+))?"
)


def _fixed_drives():
    if os.name == "nt":
        from ctypes import windll

        kernel = windll.kernel32
        mask = kernel.GetLogicalDrives()
        for i in range(26):
            drive = chr(ord("A") + i) + ":\\"
            if mask & (1 << i) and kernel.GetDriveTypeW(drive) == 3:
                yield Path(drive)


def _recordings(root):
    if ".clip-archive-hold" in (part.casefold() for part in Path(root).parts):
        return
    folders = [root]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.name.startswith(".") or entry.name.casefold() in _SKIP:
                            continue
                        info = entry.stat(follow_symlinks=False)
                        # Skip junctions and symlinks to avoid cycles and leaving the library.
                        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            folders.append(entry.path)
                        elif stat.S_ISREG(info.st_mode) and info.st_size > 0:
                            path = Path(entry.path)
                            if path.suffix.lower() in {".mp4", ".m4v", ".mov"}:
                                yield path, info
                    except OSError:
                        continue  # Recorder may still be moving files.
        except OSError:
            continue


def recording_time(path):
    """Return the recorder's local timestamp, or None for an unrecognized filename."""
    stem = Path(path).stem
    try:
        if medal := _MEDAL.fullmatch(stem):
            return datetime.strptime(medal[1], "%Y%m%d%H%M%S")
        if outplayed := _OUTPLAYED.fullmatch(stem):
            return datetime.strptime(f"{outplayed[1]} {outplayed[2]}", "%m-%d-%Y %H-%M-%S")
    except ValueError:
        pass
    return None


def _classify(path):
    # Prefer the recorder's game directory over words in a user-supplied filename.
    game = next((key for part in (*reversed(path.parts[:-1]), path.stem)
                 for key, pattern in _GAME.items() if pattern.search(part)), None)
    if not game:
        return None
    folders = {part.casefold() for part in path.parts[:-1]}
    medal = _MEDAL.fullmatch(path.stem)
    outplayed = _OUTPLAYED.fullmatch(path.stem)
    if medal or "medal" in folders:
        source = "Medal"
    elif outplayed or "outplayed" in folders:
        source = "Outplayed"
    else:
        source = "本地"
    title = path.stem
    stamp = recording_time(path)
    if stamp:
        label = "Apex Legends" if game == "apex" else "Rainbow Six Siege"
        title = f"{label} · {stamp:%m.%d %H:%M:%S}"
        if outplayed and outplayed[3] is not None:
            title += f" #{int(outplayed[3]) + 1}"
    return game, source, title


def _boxes(stream, start, end):
    """Walk ISO BMFF boxes, seeking past video data even for very large files."""
    for _ in range(1024):
        if start + 8 > end:
            return
        stream.seek(start)
        size, kind = struct.unpack(">I4s", stream.read(8))
        if size == 1:
            size = struct.unpack(">Q", stream.read(8))[0]
        elif size == 0:
            size = end - start
        start += size
        if start < stream.tell() or start > end:
            return
        yield kind, stream.tell(), start


def _duration(path, size):
    try:
        with path.open("rb") as stream:
            for kind, start, end in _boxes(stream, 0, size):
                if kind != b"moov":
                    continue
                for name, body, limit in _boxes(stream, start, end):
                    if name != b"mvhd":
                        continue
                    data = stream.read(min(32, limit - body))
                    if data[:1] == b"\x01":
                        scale, ticks = struct.unpack_from(">IQ", data, 20)
                    elif data[:1] == b"\x00":
                        scale, ticks = struct.unpack_from(">II", data, 12)
                    else:
                        return 0.0
                    if scale and ticks not in (0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
                        return ticks / scale
    except (OSError, struct.error):
        pass
    return 0.0


def _validate(fields):
    if not isinstance(fields, dict):
        raise ValueError("请提交剪辑信息")
    result = {}
    limits = {"title": 240, "map": 80, "character": 80, "rank": 16}
    for key, value in fields.items():
        if key == "tagEdits":
            if value is not None and (not isinstance(value, str) or len(value) > 240):
                raise ValueError("自定义标签最多 240 个字符")
            if value is not None:
                value = value.strip()
        elif key in limits:
            if not isinstance(value, str) or len(value) > limits[key]:
                raise ValueError(f"文字长度上限为 {limits[key]} 个字符")
            value = value.strip()
            if key == "title" and not value:
                raise ValueError("标题不能为空")
        elif key == "kills":
            if value is not None and (type(value) is not int or not 0 <= value <= 999):
                raise ValueError("击杀数应为 0 至 999 的整数或留空")
        elif key == "favorite":
            if type(value) is not bool:
                raise ValueError("收藏状态无效")
        else:
            raise ValueError("无法修改该字段")
        result[key] = value
    return result


ANALYSIS_VERSION = 1

_SELECT = f"""
    SELECT c.*, a.result AS analysis, e.events AS corrected_events, CASE WHEN c.digest IS NOT NULL AND EXISTS (
        SELECT 1 FROM clips d WHERE d.digest=c.digest AND d.active=1 AND d.id<>c.id
    ) THEN c.digest ELSE '' END AS duplicate
    FROM clips c LEFT JOIN analyses a ON a.id = c.id AND a.modified = c.modified
      AND a.size = c.size AND a.version = {ANALYSIS_VERSION}
    LEFT JOIN event_corrections e ON e.id=c.id AND e.modified=c.modified AND e.size=c.size
    WHERE c.active=1
"""


def _read_analysis(row):
    data = json.loads(row["analysis"])
    # Older launchers only know map, character and kills in labels. Keep the
    # badge separate on disk so opening a previous version remains safe.
    if row["game"] == "apex" and "rankLabel" in data:
        data["labels"]["rank"] = data.pop("rankLabel")
    return data


def _clip(row, *, automatic=False):
    imported = json.loads(row["imported"])
    edits = json.loads(row["edits"])
    result = {
        "id": row["id"], "game": row["game"], "source": row["source"],
        "duration": row["duration"], "size": row["size"], "mtime": row["modified"] / 1e9,
        "path": row["path"], "duplicate": row["duplicate"], "favorite": False,
        "map": "", "character": "", "rank": "", "kills": None, "tagEdits": None,
        **imported, **edits,
    }
    result["events"] = [event for event in imported.get("events", [])
                        if 0 <= event["t"] < result["duration"]]
    result["killsEdited"] = "kills" in edits
    stamp = recording_time(row["path"])
    result["recordedAt"] = stamp.timestamp() if stamp and stamp.year >= 1971 else result["mtime"]
    result["analyzed"] = False
    result["sampled"] = bool(row["analysis"])
    result["hudChecked"] = False
    result["indexedCombat"] = False
    result["vision"] = {}
    result["rating"] = None
    result["pending"] = False
    analysis = {}
    if row["analysis"]:
        analysis = _read_analysis(row)
        result["hudChecked"] = bool(analysis.get("hudVersion"))
        result["indexedCombat"] = analysis.get("editVersion", 0) >= 4 and analysis.get("complete", False)
        result["analyzed"] = analysis.get("complete", False)
        result["rating"] = analysis.get("rating")
        if not automatic and row["corrected_events"] is not None:
            analysis["labels"].pop("kills", None)
        for key, label in analysis["labels"].items():
            if key in edits or result[key] not in ("", None):
                continue
            if not label["auto"]:
                result["pending"] = True
                continue
            result["vision"][key] = result[key] = label["value"]
    if not automatic and row["corrected_events"] is not None:
        events = json.loads(row["corrected_events"])
        result["eventEdits"] = events
        result["events"] = events
        if not result["killsEdited"]:
            result["kills"] = sum(e["kind"] == "kill" for e in events)
            result["vision"].pop("kills", None)
        analysis = dict(analysis, events=events)
    if "eventEdits" in result or (result["events"] and not result["analyzed"]):
        marks = result["events"]
        if "eventEdits" in result:
            marks = [dict(e, origin="manual") for e in marks]
        suggestions = plan(result["game"], result["duration"], marks, intel=analysis.get("intel", []))
        result["rating"] = max((cut["rating"] for cut in suggestions), default=None)
    enrich(result, analysis)
    return result


class Archive:
    def __init__(self, data_dir: Path):
        from calibration import Profiles
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.profiles = Profiles(data_dir)
        self._file = data_dir / "archive.sqlite3"
        self._scan_lock = threading.Lock()
        with closing(self._connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS event_corrections (
                    id TEXT PRIMARY KEY, modified INTEGER, size INTEGER, events TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY, modified INTEGER, size INTEGER, version INTEGER, result TEXT
                );
                CREATE TABLE IF NOT EXISTS clips (
                    id TEXT PRIMARY KEY, path TEXT, game TEXT, source TEXT,
                    size INTEGER, modified INTEGER, duration REAL,
                    imported TEXT, edits TEXT DEFAULT '{}', digest TEXT, active INTEGER DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS held_recordings (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL, title TEXT, game TEXT,
                    size INTEGER, modified INTEGER, stamp INTEGER, digest TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_size ON clips(size, active);
                CREATE INDEX IF NOT EXISTS by_digest ON clips(digest, active);
            """)

    def _connect(self):
        db = sqlite3.connect(self._file, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def discover() -> list[str]:
        videos = Path.home() / "Videos"
        candidates = [videos / "Medal/Clips", videos / "Overwolf/Outplayed", videos / "Outplayed"]
        for drive in _fixed_drives():
            outplayed = drive / "Outplayed"
            nested = outplayed / "Outplayed"
            candidates.extend([drive / "Medal/Clips", drive / "Overwolf/Outplayed",
                               nested if nested.is_dir() else outplayed])
        return [str(p) for p in candidates if p.is_dir()]

    def roots(self) -> list[str]:
        with closing(self._connect()) as db:
            stored = db.execute("SELECT value FROM settings WHERE key='roots'").fetchone()
        return json.loads(stored[0]) if stored else self.discover()

    def set_roots(self, roots: list[str]) -> None:
        if not isinstance(roots, list):
            raise ValueError("请选择录像目录")
        paths = []
        for raw in roots:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("目录路径不能为空")
            path = Path(raw.strip()).expanduser()
            if not path.is_absolute() or path.drive.startswith("\\\\") or not path.is_dir():
                raise ValueError("请指定已存在的本地目录绝对路径")
            path = path.resolve()
            if path not in paths:
                paths.append(path)
        with self._scan_lock, closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('roots', ?)",
                       (json.dumps([str(p) for p in paths]),))

    def scan(self) -> None:
        with self._scan_lock:
            roots = [Path(p) for p in self.roots()]
            imported = {}
            if metadata:
                try:
                    imported = metadata.load_metadata(roots)
                except Exception:
                    logging.exception("Could not read recorder metadata")
            with closing(self._connect()) as db:
                held = {r[0] for r in db.execute("SELECT id FROM held_recordings")}
                cached = {r["id"]: r for r in db.execute("""
                    SELECT id,path,game,source,size,modified,duration,imported,active FROM clips
                """)}
            rows = {}
            for root in roots:
                for path, info in _recordings(root):
                    labels = _classify(path)
                    if not labels:
                        continue
                    key = hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:24]
                    # A new recording at a held path must not inherit the held
                    # clip's edits, nor replace its metadata before restoration.
                    if key in rows or key in held:
                        continue
                    game, source, title = labels
                    size, modified = info.st_size, info.st_mtime_ns
                    old = cached.get(key)
                    unchanged = old and (old["size"], old["modified"]) == (size, modified)
                    duration = (unchanged and old["duration"]) or _duration(path, size)
                    fields = imported.get(str(path).casefold())
                    if unchanged and not fields:
                        # A running recorder can lock its metadata database.
                        labels_json = old["imported"]
                    else:
                        values = {"title": title}
                        if metadata:
                            values.update(metadata.parse_filename(path.stem))
                        values.update(fields or {})
                        labels_json = json.dumps(values)
                    rows[key] = (key, str(path), game, source, size, modified, duration, labels_json)

            # Commit atomically. Keep missing rows inactive, so reconnecting a drive
            # restores edits, and never overwrite edits made while scanning.
            removed = [(k,) for k, row in cached.items() if row["active"] and k not in rows]
            changed = [row for k, row in rows.items() if k not in cached or tuple(cached[k]) != row + (1,)]
            if not removed and not changed:
                return
            with closing(self._connect()) as db, db:
                db.executemany("UPDATE clips SET active=0 WHERE id=?", removed)
                db.executemany("""
                    INSERT INTO clips(id,path,game,source,size,modified,duration,imported)
                    VALUES (?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET active=1, path=excluded.path,
                        game=excluded.game, source=excluded.source, duration=excluded.duration,
                        imported=excluded.imported, size=excluded.size, modified=excluded.modified,
                        digest=CASE WHEN clips.size=excluded.size AND clips.modified=excluded.modified
                                    THEN clips.digest END
                """, changed)

    def clips(self) -> list[dict]:
        with closing(self._connect()) as db:
            return [self.profiles.attach(_clip(r)) for r in db.execute(_SELECT + " ORDER BY c.modified DESC, c.id")]

    def recording_versions(self):
        """Lightweight watch list, without loading labels or decoding analysis JSON."""
        with closing(self._connect()) as db:
            return {row["id"]: (row["modified"] / 1e9, row["size"]) for row in db.execute(
                "SELECT id,modified,size FROM clips WHERE active=1 AND duration>0")}

    def get(self, clip_id: str, *, automatic=False):
        with closing(self._connect()) as db:
            row = db.execute(_SELECT + " AND c.id=?", (clip_id,)).fetchone()
            return self.profiles.attach(_clip(row, automatic=automatic)) if row else None

    def correct_events(self, clip: dict, events):
        from timeline import clean_events
        values = clean_events(events, clip["duration"])
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT modified,size FROM clips WHERE active=1 AND id=?", (clip["id"],)).fetchone()
            if not row or (row[0]/1e9, row[1]) != (clip["mtime"], clip["size"]):
                raise ValueError("录像已更改，请重新扫描。")
            if values is None:
                db.execute("DELETE FROM event_corrections WHERE id=?", (clip["id"],))
            else:
                db.execute("INSERT OR REPLACE INTO event_corrections VALUES(?,?,?,?)",
                           (clip["id"], row[0], row[1], json.dumps(values, allow_nan=False)))
        return self.get(clip["id"])

    def analysis(self, clip_id: str):
        with closing(self._connect()) as db:
            row = db.execute(_SELECT + " AND c.id=?", (clip_id,)).fetchone()
            if not row or not row["analysis"]:
                return None
            analysis = _read_analysis(row)
            manual = json.loads(row["edits"])
            if row["corrected_events"] is not None:
                analysis["labels"].pop("kills", None)
            for key in manual:
                analysis["labels"].pop(key, None)
            return analysis

    def save_analysis(self, clip: dict, result: dict):
        """Store a separate layer, bound to the exact version of the source file."""
        info = Path(clip["path"]).stat()
        if (info.st_size, info.st_mtime_ns / 1e9) != (clip["size"], clip["mtime"]):
            raise ValueError("录像已更改，请重新扫描。")
        if "rank" in result["labels"]:
            result = dict(result, labels=dict(result["labels"]))
            badge = result["labels"].pop("rank")
            if clip["game"] == "apex":
                result["rankLabel"] = badge
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with closing(self._connect()) as db, db:
            cur = db.execute("""
                INSERT OR REPLACE INTO analyses(id,modified,size,version,result)
                SELECT id, modified, size, ?, ? FROM clips
                WHERE active=1 AND id=? AND modified=? AND size=?
            """, (ANALYSIS_VERSION, payload, clip["id"], info.st_mtime_ns, info.st_size))
            if not cur.rowcount:
                raise ValueError("录像已移出当前索引。")

    def update(self, clip_id: str, fields: dict):
        changes = _validate(fields)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT edits,game FROM clips WHERE active=1 AND id=?", (clip_id,)).fetchone()
            if not row:
                return None
            if "rank" in changes and row["game"] != "apex":
                raise ValueError("段位仅适用于 Apex 录像")
            edits = json.loads(row[0])
            edits.update(changes)
            db.execute("UPDATE clips SET edits=? WHERE id=?", (json.dumps(edits), clip_id))
            return self.profiles.attach(_clip(db.execute(_SELECT + " AND c.id=?", (clip_id,)).fetchone()))

    def dedupe(self) -> None:
        # Only read bytes for equal-size candidates. Hold no lock during hashing.
        with closing(self._connect()) as db:
            candidates = db.execute("""
                SELECT id,path,size,modified FROM clips WHERE active=1 AND digest IS NULL
                AND size IN (SELECT size FROM clips WHERE active=1 GROUP BY size HAVING count(*)>1)
            """).fetchall()
            for row in candidates:
                path = Path(row["path"])
                digest = hashlib.sha256()
                try:
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    info = path.stat()
                except OSError:
                    continue
                if (info.st_size, info.st_mtime_ns) != (row["size"], row["modified"]):
                    continue
                with db:
                    db.execute("UPDATE clips SET digest=? WHERE id=? AND size=? AND modified=?",
                               (digest.hexdigest(), row["id"], row["size"], row["modified"]))
