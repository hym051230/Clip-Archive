"""Local discovery of recordings and a persistent, user-editable index."""

from __future__ import annotations

import hashlib
import json
import logging
import marshal
import os
import re
import sqlite3
import stat
import struct
import threading
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from cuts import plan
from highlights import enrich
import battle_score

try:
    import metadata
except ModuleNotFoundError:
    metadata = None


_SKIP = {
    "recently deleted", "outplayed-backup", "temp", "tmp", "trash", "$recycle.bin",
    "thumbnails", "screenshots", "exports", "video-editor", "edits", "reels", "最近删除",
}
_GAME = {
    "apex": re.compile(r"apex[ _-]*legends|(?<![a-z])(?:r5)?apex(?![a-z])|艾派克斯", re.I),
    "r6": re.compile(r"rainbow[ _-]*(?:six|6)|(?<![a-z])r6(?:s|siege)?(?![a-z])|彩虹六号|彩六", re.I),
}
_MEDAL = re.compile(r"MedalTV.*?(\d{14})\d{3}", re.I)
_OUTPLAYED = re.compile(
    r".*?[_ ](\d{1,2}-\d{1,2}-\d{4})[_ ](\d{1,2}-\d{1,2}-\d{1,2})-\d+(?:_(\d+))?"
)
RECORDERS = ("Medal", "Outplayed", "NVIDIA")
# ShadowPlay may omit .DVR on a manual recording. A plain ISO date on a
# renamed clip is deliberately not a source hint.
_NVIDIA = re.compile(
    r"(?<!\d)(20\d\d)\.(\d\d)\.(\d\d)\s*-\s*(\d\d)\.(\d\d)\.(\d\d)"
    r"(?:\.(\d{2,3}))?(?:\.DVR)?(?: \(\d+\))?$", re.I
)
_NVIDIA_FOLDER = re.compile(
    r"(?:(?:nvidia|英伟达)(?:[ _-]*(?:app|share|highlights?|overlay))?[ _-]*)?"
    r"(?:geforce[ _-]*experience|shadow[ _-]*play|instant[ _-]*replay|即时重[放映播])"
    r"(?:[ _-]*(?:clips|recordings|videos))?"
    r"|(?:nvidia|英伟达)(?:[ _-]*(?:app|share|highlights?|overlay|录制|录像|录屏))?"
    r"(?:[ _-]*(?:clips|recordings|videos))?", re.I
)
# Only these game folders may be discovered directly below Windows Videos.
# Searching inside folders a player explicitly added is more permissive.
_GAME_FOLDER = re.compile(
    r"(?:apex[™®]?(?:[ _-]*(?:legends|英雄))?|r5apex|艾派克斯(?:英雄)?|"
    r"(?:tom[ _-]*clancy['’]?s[ _-]*)?(?:rainbow[ _-]*(?:six|6)(?:[ _-]*siege)?|r6s?)"
    r"(?:[ _-]*x)?|彩虹六号(?:[：: _-]*围攻)?|彩六)"
    r"[™®]?(?:[ _-]*\(?\s*(?:(?:dx|directx)\s*1[12]|vulkan)\s*\)?)?", re.I
)


def _video_dirs():
    """Default and redirected Videos locations. Never enumerate a whole drive."""
    default = Path.home() / "Videos"
    yield default
    if os.name == "nt":
        from ctypes import create_unicode_buffer, windll

        # CSIDL_MYVIDEO + CSIDL_FLAG_DONT_VERIFY (do not create or check network folders).
        buf = create_unicode_buffer(32768)
        if windll.shell32.SHGetFolderPathW(None, 0x400E, None, 0, buf) == 0:
            path = Path(buf.value)
            if path.is_absolute() and not path.drive.startswith("\\") and path != default:
                yield path


def _nvidia_dirs(videos):
    matches = []
    try:
        with os.scandir(videos) as entries:
            for entry in entries:
                if not (_GAME_FOLDER.fullmatch(entry.name) or _NVIDIA_FOLDER.fullmatch(entry.name)):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                    if (stat.S_ISDIR(info.st_mode)
                            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        matches.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        pass
    return sorted(matches)


def _fixed_drives():
    if os.name == "nt":
        from ctypes import windll

        kernel = windll.kernel32
        mask = kernel.GetLogicalDrives()
        for i in range(26):
            drive = chr(ord("A") + i) + ":\\"
            if mask & (1 << i) and kernel.GetDriveTypeW(drive) == 3:
                yield Path(drive)


def _recordings(root, roots=()):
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
                            # Each nested recording root owns its subtree, even
                            # if the parent was explicitly assigned a recorder.
                            if not roots or Path(entry.path) not in roots:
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
    return _stamp(Path(path).stem)


def _recorded_at(path, modified):
    stamp = recording_time(path)
    return stamp.timestamp() if stamp and stamp.year >= 1971 else modified / 1e9


@lru_cache(maxsize=4096)
def _stamp(stem):
    try:
        if medal := _MEDAL.fullmatch(stem):
            return datetime.strptime(medal[1], "%Y%m%d%H%M%S")
        if outplayed := _OUTPLAYED.fullmatch(stem):
            return datetime.strptime(f"{outplayed[1]} {outplayed[2]}", "%m-%d-%Y %H-%M-%S")
        if nvidia := _NVIDIA.search(stem):
            parts = [int(v) for v in nvidia.groups()[:6]]
            return datetime(*parts, microsecond=int((nvidia[7] or "").ljust(6, "0")))
    except ValueError:
        pass
    return None


@lru_cache(maxsize=512)
def _folder_hints(folder):
    game, source = None, None
    for name in reversed(folder.parts):
        # Ancestors above a recorder can contain arbitrary account, drive or
        # temporary identifiers. Only a dedicated game folder there is a hint.
        # Keep supporting both Medal/Clips/R6 and R6/Medal layouts.
        if not game and (not source or _GAME_FOLDER.fullmatch(name)):
            game = next((k for k, pattern in _GAME.items() if pattern.search(name)), None)
        if not source:
            if name.casefold() in ("medal", "outplayed"):
                source = name.capitalize()
            elif _NVIDIA_FOLDER.fullmatch(name):
                source = "NVIDIA"
        if game and source:
            break
    return game, source


def _classify(path, override=None):
    # Prefer the recorder's game directory over words in a user-supplied filename.
    game, folder_source = _folder_hints(path.parent)
    stem = path.stem
    if not game:
        game = next((key for key, pattern in _GAME.items() if pattern.search(stem)), None)
    if not game:
        return None
    outplayed = _OUTPLAYED.fullmatch(stem)
    if override:
        source = override
    elif _MEDAL.fullmatch(stem):
        source = "Medal"
    elif outplayed:
        source = "Outplayed"
    elif _NVIDIA.search(stem) or stem.casefold().endswith(".dvr"):
        source = "NVIDIA"
    else:
        source = folder_source or "本地"
    title = stem
    stamp = _stamp(stem)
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
        elif key == "matchType":
            if value not in ("ranked", "unranked", "unknown", None):
                raise ValueError("Apex 对局类型无效")
        elif key == "favorite":
            if type(value) is not bool:
                raise ValueError("收藏状态无效")
        else:
            raise ValueError("无法修改该字段")
        result[key] = value
    return result


ANALYSIS_VERSION = 1

_ACTIVE = f"""
    FROM clips c LEFT JOIN analyses a ON a.id = c.id AND a.modified = c.modified
      AND a.size = c.size AND a.version = {ANALYSIS_VERSION}
    LEFT JOIN event_corrections e ON e.id=c.id AND e.modified=c.modified AND e.size=c.size
    WHERE c.active=1
"""
_DUPLICATE = """
    CASE WHEN c.digest IS NOT NULL AND EXISTS (
        SELECT 1 FROM clips d WHERE d.digest=c.digest AND d.active=1 AND d.id<>c.id
    ) THEN c.digest ELSE '' END AS duplicate
"""
_SELECT = "SELECT c.*, a.result AS analysis, e.events AS corrected_events, " + _DUPLICATE + _ACTIVE
_ANALYSIS = """
    SELECT c.id, c.game, c.edits, a.result AS analysis, e.events AS corrected_events
""" + _ACTIVE


def _read_analysis(row):
    data = json.loads(row["analysis"])
    # Older launchers only know map, character and kills in labels. Keep the
    # badge separate on disk so opening a previous version remains safe.
    if row["game"] == "apex" and "rankLabel" in data:
        data["labels"]["rank"] = data.pop("rankLabel")
    return data


def _visible_analysis(data, edits, corrected):
    if data is not None:
        if corrected:
            data["labels"].pop("kills", None)
        for key in edits:
            data["labels"].pop(key, None)
    return data


def _clip(row, *, automatic=False, with_analysis=False, scoring=None):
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
    result["recordedAt"] = _recorded_at(row["path"], row["modified"])
    result["analyzed"] = False
    result["sampled"] = bool(row["analysis"])
    result["hudChecked"] = False
    result["indexedCombat"] = False
    result["vision"] = {}
    result["rating"] = None
    result["pending"] = False
    original = None
    analysis = {}
    if row["analysis"]:
        original = analysis = _read_analysis(row)
        result["sampled"] = not analysis.get("damageOnly", False)
        result["hudChecked"] = bool(analysis.get("hudVersion"))
        minimum = 7 if result["game"] == "apex" else 6
        result["indexedCombat"] = analysis.get("editVersion", 0) >= minimum and analysis.get("complete", False)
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
    if result["game"] == "apex":
        if "matchType" in edits:
            result["matchTypeSource"] = "manual"
        else:
            result["matchType"], result["matchTypeSource"] = (
                metadata.apex_match_type(result) if metadata else ("unknown", "unknown"))
    else:
        result.pop("matchType", None)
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
    events = enrich(result, analysis)
    if scoring:
        detail = battle_score.score(result, analysis, scoring.games[result["game"]], events)
        result.update(rating=detail["rating"], scoreConfidence=detail["confidence"])
    if with_analysis:
        # Keep the same view as analysis(id). Manual marks live on the clip
        # and must not overwrite the original vision timeline returned here.
        return result, _visible_analysis(original, edits, row["corrected_events"] is not None)
    return result


class Archive:
    def __init__(self, data_dir: Path):
        from calibration import Profiles
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.profiles = Profiles(data_dir)
        self.scoring = battle_score.ScoreWeights(data_dir)
        self._file = data_dir / "archive.sqlite3"
        self.defer_discovery = False
        self.scan_paused = lambda: False
        self.exclusions = lambda: set()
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
                CREATE INDEX IF NOT EXISTS by_modified ON clips(modified DESC, id) WHERE active=1;
            """)

    def _connect(self):
        db = sqlite3.connect(self._file, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def discover() -> list[str]:
        candidates = []
        for videos in _video_dirs():
            candidates.extend([videos / "Medal/Clips", videos / "Overwolf/Outplayed", videos / "Outplayed"])
            candidates.extend(_nvidia_dirs(videos))
        for drive in _fixed_drives():
            outplayed = drive / "Outplayed"
            nested = outplayed / "Outplayed"
            candidates.extend([drive / "Medal/Clips", drive / "Overwolf/Outplayed",
                               nested if nested.is_dir() else outplayed])
        return [str(p) for p in dict.fromkeys(candidates) if p.is_dir()]

    def needs_setup(self):
        with closing(self._connect()) as db:
            return not db.execute("SELECT 1 FROM settings WHERE key='roots'").fetchone() and not (
                db.execute("SELECT 1 FROM clips LIMIT 1").fetchone())

    def roots(self) -> list[str]:
        with closing(self._connect()) as db:
            stored = db.execute("SELECT value FROM settings WHERE key='roots'").fetchone()
        return json.loads(stored[0]) if stored else ([] if self.defer_discovery else self.discover())

    def root_sources(self) -> dict[str, str]:
        """Explicit overrides only. A v0.9 library has no source settings."""
        with closing(self._connect()) as db:
            settings = dict(db.execute("SELECT key,value FROM settings WHERE key IN ('roots','root_sources')"))
        overrides = json.loads(settings.get("root_sources", "{}"))
        return {p: overrides[p] for p in json.loads(settings.get("roots", "[]"))
                if overrides.get(p) in RECORDERS}

    def set_roots(self, roots: list[str], sources: dict[str, str] | None = None) -> None:
        if not isinstance(roots, list):
            raise ValueError("请选择录像目录")
        if sources is not None and not isinstance(sources, dict):
            raise ValueError("请选择有效的录像来源")
        inputs = {}
        for raw in roots:
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("目录路径不能为空")
            path = Path(raw.strip()).expanduser()
            if not path.is_absolute() or path.drive.startswith("\\\\") or not path.is_dir():
                raise ValueError("请指定已存在的本地目录绝对路径")
            resolved = path.resolve()
            if resolved.drive.startswith("\\"):
                raise ValueError("请指定已存在的本地目录绝对路径")
            inputs[path] = resolved
        paths = dict.fromkeys(inputs.values())
        with self._scan_lock, closing(self._connect()) as db, db:
            if sources is None:
                previous = {Path(p): s for p, s in self.root_sources().items()}
                overrides = {p: previous[p] for p in paths if p in previous}
            else:
                overrides = {}
                for raw, recorder in sources.items():
                    if not isinstance(raw, str) or recorder not in RECORDERS:
                        raise ValueError("请选择有效的录像来源")
                    path = Path(raw.strip()).expanduser()
                    resolved = inputs.get(path, path)
                    if resolved not in paths or overrides.get(resolved, recorder) != recorder:
                        raise ValueError("请选择有效的录像来源")
                    overrides[resolved] = recorder
            db.execute("INSERT OR REPLACE INTO settings VALUES('roots', ?)",
                       (json.dumps([str(p) for p in paths]),))
            db.execute("INSERT OR REPLACE INTO settings VALUES('root_sources', ?)",
                       (json.dumps({str(p): overrides[p] for p in paths if p in overrides}),))

    def scan(self) -> bool:
        """Return whether the active index or any recording changed."""
        with self._scan_lock:
            roots = [Path(p) for p in self.roots()]
            sources = self.root_sources()
            subroots = set(roots) if len(roots) > 1 else ()
            excluded = self.exclusions()
            subroots = set(subroots) | excluded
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
            changed = []
            for root in roots:
                if root in excluded or any(p in excluded for p in root.parents):
                    continue
                override = sources.get(str(root))
                for path, info in _recordings(root, subroots):
                    if self.scan_paused():
                        return False
                    labels = _classify(path, override)
                    if not labels:
                        continue
                    key = hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()[:24]
                    # A new recording at a held path must not inherit the held
                    # clip's edits, nor replace its metadata before restoration.
                    if key in held:
                        continue
                    game, source, title = labels
                    size, modified = info.st_size, info.st_mtime_ns
                    old = cached.pop(key, None)
                    unchanged = old and (old["size"], old["modified"]) == (size, modified)
                    duration = (unchanged and old["duration"]) or _duration(path, size)
                    fields = imported.get(str(path).casefold())
                    if unchanged and not fields:
                        # A running recorder can lock its metadata database.
                        labels_json = old["imported"]
                        if old["source"] != source and source == "NVIDIA" and title != path.stem:
                            # Upgrade the raw v0.9 fallback title only. User
                            # changes live in edits and always take precedence.
                            values = json.loads(labels_json)
                            if values.get("title") == path.stem:
                                values["title"] = title
                                labels_json = json.dumps(values)
                    else:
                        values = {"title": title}
                        if metadata:
                            values.update(metadata.parse_filename(path.stem))
                        values.update(fields or {})
                        labels_json = json.dumps(values)
                    row = (key, str(path), game, source, size, modified, duration, labels_json)
                    if old is None or tuple(old) != row + (1,):
                        changed.append(row)

            # Commit atomically. Keep missing rows inactive, so reconnecting a drive
            # restores edits, and never overwrite edits made while scanning.
            removed = [(k,) for k, row in cached.items() if row["active"]]
            if not removed and not changed:
                return False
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
            return True

    def clips(self) -> list[dict]:
        return list(self.iter_clips())

    def training_clips(self):
        """Only recorder and human labels may enter the HUD reference bank."""
        query = f"""SELECT c.id, c.path, c.game, c.source, c.duration, c.size, c.modified / 1e9 AS mtime,
                    coalesce(json_extract(c.edits,'$.character'), json_extract(c.imported,'$.character'), '') AS character,
                    coalesce(json_extract(c.edits,'$.map'), json_extract(c.imported,'$.map'), '') AS map,
                    {_DUPLICATE}
                    FROM clips c WHERE c.active=1 AND c.duration>=2"""
        with closing(self._connect()) as db:
            return [self.profiles.attach(dict(row)) for row in db.execute(query)
                    if row["character"] or row["map"]]

    def iter_clips(self, limit=None):
        """Build each public record on demand, in display order."""
        with closing(self._connect()) as db:
            for row in db.execute(_SELECT + " ORDER BY c.modified DESC, c.id LIMIT ?", (-1 if limit is None else limit,)):
                yield self.profiles.attach(_clip(row, scoring=self.scoring))

    def selection(self, keys):
        """Read selected clips and their analyses once from the same SQLite snapshot."""
        ids = tuple(dict.fromkeys(keys))
        if not ids:
            return
        with closing(self._connect()) as db:
            query = _SELECT + " AND c.id IN (" + ",".join("?" for _ in ids) + ")"
            for row in db.execute(query + " ORDER BY c.modified DESC, c.id", ids):
                yield _clip(row, with_analysis=True, scoring=self.scoring)

    def media_sources(self, keys):
        """Version checks and audio probes need no events, labels, or duplicate lookup."""
        ids = tuple(dict.fromkeys(keys))
        if not ids:
            return {}
        query = """SELECT id, path, source, game, size, modified / 1e9 AS mtime, duration
                   FROM clips WHERE active=1 AND id IN (""" + ",".join("?" for _ in ids) + ")"
        with closing(self._connect()) as db:
            return {row["id"]: dict(row) for row in db.execute(query, ids)}

    def edit_candidates(self, game, favorite, time_match, cache):
        """Filter by recording time, not file mtime, before fetching analysis blobs."""
        query, args = _SELECT, ()
        if game != "all":
            query += " AND c.game=?"
            args = (game,)
        if favorite:
            # A manual 'false' takes precedence over a recorder favorite.
            query += """ AND coalesce(json_extract(c.edits,'$.favorite'),
                                      json_extract(c.imported,'$.favorite'), 0)=1"""
        query += " AND ca_in_window(c.path, c.modified) ORDER BY c.modified DESC, c.id"
        # Bound reused results to this request and a small on-disk JSON budget.
        # Larger scopes are consumed in batches by the review worker.
        budget = 512 * 1024
        with closing(self._connect()) as db:
            db.create_function("ca_in_window", 2, lambda path, ts: time_match(_recorded_at(path, ts)))
            for row in db.execute(query, args):
                clip, data = _clip(row, with_analysis=True, scoring=self.scoring)
                cost = len(row["analysis"] or "") + 128
                if clip["clipKills"] and cost <= budget:
                    cache[clip["id"]] = data
                    budget -= cost
                yield clip

    def grid_rows(self, previous, keys=None, edited=()):
        """Read one SQLite snapshot. Materialize tags and cut scores only for changed rows."""
        query, args = _SELECT, ()
        if keys:
            args = tuple(keys)
            query += " AND c.id IN (" + ",".join("?" for _ in args) + ")"
        with closing(self._connect()) as db:
            for row in db.execute(query + " ORDER BY c.modified DESC, c.id", args):
                key = row["id"]
                # SQLite scalar values only. The in-process fingerprint accounts for
                # event corrections, duplicates and background analyses as well as
                # recording timestamps. Never persist or load marshalled objects.
                stamp = hashlib.sha256(marshal.dumps(tuple(row), 2) + self.scoring.stamp).digest()
                item = None
                # Explicitly edited rows must replace the UI's optimistic
                # copies, including edits that returned to the original value.
                if key in edited or previous.get(key) != stamp:
                    # The grid never uses the private HUD calibration attached by get().
                    item = _clip(row, scoring=self.scoring)
                    item.pop("_hud", None)
                yield key, stamp, item

    def source_counts(self):
        with closing(self._connect()) as db:
            return {row[0]: dict(count=row[1], size=row[2]) for row in db.execute(
                "SELECT source,count(*),sum(size) FROM clips WHERE active=1 GROUP BY source")}

    def recording_versions(self):
        """Lightweight watch list, without loading labels or decoding analysis JSON."""
        with closing(self._connect()) as db:
            return {row["id"]: (row["modified"] / 1e9, row["size"]) for row in db.execute(
                "SELECT id,modified,size FROM clips WHERE active=1 AND duration>0")}

    def duplicate_versions(self):
        """Known content digests for active versions without loading their analyses."""
        with closing(self._connect()) as db:
            return {(row["id"], row["size"], row["modified"] / 1e9): row["digest"]
                    for row in db.execute(
                        "SELECT id,size,modified,digest FROM clips WHERE active=1 AND digest IS NOT NULL AND digest<>''")}

    def get(self, clip_id: str, *, automatic=False):
        with closing(self._connect()) as db:
            row = db.execute(_SELECT + " AND c.id=?", (clip_id,)).fetchone()
            return self.profiles.attach(_clip(row, automatic=automatic, scoring=self.scoring)) if row else None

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

    def analysis(self, clip_id: str, *, raw=False):
        with closing(self._connect()) as db:
            row = db.execute(_ANALYSIS + " AND c.id=?", (clip_id,)).fetchone()
            if not row or not row["analysis"]:
                return None
            analysis = _read_analysis(row)
            if raw:
                return analysis
            return _visible_analysis(analysis, json.loads(row["edits"]), row["corrected_events"] is not None)

    def analyses(self, keys):
        """Read a batch of analysis results without building clip metadata again."""
        if not keys:
            return {}
        query = _ANALYSIS + " AND c.id IN (" + ",".join("?" for _ in keys) + ")"
        with closing(self._connect()) as db:
            return {row["id"]: _visible_analysis(_read_analysis(row), json.loads(row["edits"]),
                                                 row["corrected_events"] is not None)
                    for row in db.execute(query, keys) if row["analysis"]}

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
            if "matchType" in changes and row["game"] != "apex":
                raise ValueError("对局类型仅适用于 Apex 录像")
            edits = json.loads(row[0])
            edits.update(changes)
            if edits.get("matchType") is None:
                edits.pop("matchType", None)
            db.execute("UPDATE clips SET edits=? WHERE id=?", (json.dumps(edits), clip_id))
            return self.profiles.attach(_clip(db.execute(_SELECT + " AND c.id=?", (clip_id,)).fetchone(), scoring=self.scoring))

    def dedupe(self) -> bool:
        # Only read bytes for equal-size candidates. Hold no lock during hashing.
        with closing(self._connect()) as db:
            candidates = db.execute("""
                SELECT id,path,size,modified FROM clips WHERE active=1 AND digest IS NULL
                AND size IN (SELECT size FROM clips WHERE active=1 GROUP BY size HAVING count(*)>1)
            """).fetchall()
            for row in candidates:
                if self.scan_paused():
                    break
                path = Path(row["path"])
                digest = hashlib.sha256()
                try:
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            if self.scan_paused():
                                return db.total_changes > 0
                            digest.update(chunk)
                    info = path.stat()
                except OSError:
                    continue
                if (info.st_size, info.st_mtime_ns) != (row["size"], row["modified"]):
                    continue
                with db:
                    db.execute("UPDATE clips SET digest=? WHERE id=? AND size=? AND modified=? AND digest IS NULL",
                               (digest.hexdigest(), row["id"], row["size"], row["modified"]))
            return db.total_changes > 0
