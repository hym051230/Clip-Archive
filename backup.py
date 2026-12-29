"""Portable, metadata-only Clip Archive snapshots. Never open paths from a backup."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import tempfile
import threading
import time
import zlib

from archive import ANALYSIS_VERSION, RECORDERS, _validate
from calibration import validate_boxes
from timeline import clean_events, _KINDS


MAX_BYTES = 64 * 1024**2
_MAX_RAW = 128 * 1024**2
_MAGIC = b"ClipArchive\x00\x01"
_INVALID = "备份文件无效、损坏或版本不兼容。"
_LIMIT = "备份过大，压缩后不得超过 64 MB，解压后不得超过 128 MB。"
_WRITE = "备份写入失败，请检查目录权限、目录链接和磁盘空间。"
_STALE = "预览已过期或本地数据已更改，请重新选择备份。"
_RESTORE = "恢复失败，请检查数据目录权限和磁盘空间。"
_PROFILES = "导入后将超过 100 个 HUD 配置，请先整理配置。"
_EMPTY = "没有可迁移的数据。"
_HEX = re.compile("[a-f0-9]+")
_ASPECT = re.compile(r"[1-9]\d{0,6}(?::[1-9]\d{0,6})?")
_SQL = """
    SELECT c.id,c.path,c.game,c.modified,c.size,c.duration,c.edits,c.digest,c.imported,
           a.result,e.events
    FROM clips c LEFT JOIN analyses a ON a.id=c.id AND a.size=c.size
         AND a.modified=c.modified AND a.version=?
    LEFT JOIN event_corrections e ON e.id=c.id AND e.size=c.size AND e.modified=c.modified
    WHERE c.active=1 ORDER BY c.id
"""


def _require(condition):
    if not condition:
        raise ValueError(_INVALID)


def _hex(value, length):
    return isinstance(value, str) and len(value) == length and _HEX.fullmatch(value)


def _number(value, hi):
    return type(value) in (float, int) and 0 <= value <= hi


def _text(value, limit):
    return isinstance(value, str) and len(value) <= limit and value.isprintable()


def _check_analysis(data, game, duration):
    if data is None:
        return
    _require(isinstance(data, dict) and set(data) <= {
        "complete", "editVersion", "hudVersion", "rating", "labels", "events",
        "intel", "health", "damage", "damageStart", "damageEnd", "damageDelta", "damageOnly", "rankLabel"
    })
    if "damageOnly" in data:
        _require(game == "apex" and type(data["damageOnly"]) is bool and not data.get("complete"))
    counters = ("damageStart", "damageEnd", "damageDelta")
    if any(k in data for k in counters):
        _require(game == "apex" and all(k in data for k in counters))
        start, end, delta = (data[k] for k in counters)
        _require(all(data[k] is None for k in counters) or
                 (all(type(data[k]) is int and 0 <= data[k] <= 1_000_000 for k in counters)
                  and end - start == delta))
    _require(type(data.get("complete", False)) is bool)
    for key in ("editVersion", "hudVersion"):
        _require(type(data.get(key, 0)) is int and 0 <= data.get(key, 0) <= 1000)
    for key, limit in (("rating", 100), ("health", 100), ("damage", 1_000_000)):
        if data.get(key) is not None:
            _require(_number(data[key], limit))
    labels = data["labels"]
    _require(isinstance(labels, dict) and set(labels) <= {"kills", "character", "map"})
    if "rankLabel" in data:
        _require(game == "apex")
        labels = dict(labels, rank=data["rankLabel"])
    for field, label in labels.items():
        _require(isinstance(label, dict) and set(label) <= {"auto", "value", "reason", "t", "score"})
        _require(type(label["auto"]) is bool and _text(label.get("reason", ""), 512))
        _require(_number(label.get("score", 1), 1) and _number(label.get("t", 0), duration + 1))
        value = label["value"]
        _require(type(value) is int and 0 <= value <= 999 if field == "kills" else _text(value, 240))
    for key in ("events", "intel"):
        events = data.get(key, [])
        _require(isinstance(events, list) and len(events) <= 20_000)
        for event in events:
            _require(isinstance(event, dict) and set(event) <= {
                "kind", "t", "end", "reason", "score", "value", "weapon", "panel",
                "headshot", "penetration", "longshot", "origin", "menu", "type"
            })
            auxiliary = {"burst", "heal", "swap", "preaim", "approach", "crossfire"} if key == "intel" else set()
            _require(event["kind"] in _KINDS | {"health", "clutch", "weapon", "penetration", "longshot"} | auxiliary)
            _require(_number(event["t"], duration + 1) and _number(event.get("end", 0), duration + 1))
            # The cut planner reads visual scores directly. Never allow an
            # imported event to leave that required field missing.
            _require(_number(event.get("score", 0 if key == "intel" else None), 1))
            for flag in ("headshot", "penetration", "longshot"):
                _require(type(event.get(flag, False)) is bool)
            for name in ("reason", "weapon", "panel", "origin", "menu", "type"):
                _require(_text(event.get(name, ""), 512))
            value = event.get("value", "")
            _require(_text(value, 240) or _number(value, 1_000_000))


def _check(doc):
    _require(isinstance(doc, dict) and set(doc) == {"version", "analysisVersion", "clips", "profiles", "defaults"})
    _require(type(doc["version"]) is int and doc["version"] == 1)
    _require(type(doc["analysisVersion"]) is int and doc["analysisVersion"] == ANALYSIS_VERSION)
    profiles, defaults = doc["profiles"], doc["defaults"]
    _require(isinstance(profiles, dict) and len(profiles) <= 100)
    _require(isinstance(defaults, dict) and len(defaults) <= 1000)
    for key, p in profiles.items():
        _require(_hex(key, 16) and isinstance(p, dict) and set(p) == {"name", "game", "boxes", "aspect"})
        _require(_text(p["name"], 48) and p["name"].strip() and _ASPECT.fullmatch(p["aspect"]))
        validate_boxes(p["game"], p["boxes"])
    for group, key in defaults.items():
        game, source, aspect = group.split("/")
        _require(game == profiles[key]["game"] and source in (*RECORDERS, "本地")
                 and _ASPECT.fullmatch(aspect))
    seen = set()
    _require(isinstance(doc["clips"], list) and len(doc["clips"]) <= 200_000)
    for item in doc["clips"]:
        _require(isinstance(item, dict) and set(item) == {
            "id", "name", "size", "duration", "game", "sample", "digest", "favorite",
            "edits", "analysis", "corrections", "profile"
        })
        key, game, duration = item["id"], item["game"], item["duration"]
        _require(_hex(key, 24) and key not in seen and game in ("apex", "r6"))
        seen.add(key)
        _require(_hex(item["name"], 64) and _number(duration, 86400 * 7))
        _require(type(item["size"]) is int and 0 < item["size"] < 2**63)
        for field in ("digest", "sample"):
            _require(item[field] is None or _hex(item[field], 64))
        _require(type(item["favorite"]) is bool)
        edits = _validate(item["edits"])
        _require(edits == item["edits"] and ("rank" not in edits or game == "apex"))
        _require("matchType" not in edits or (game == "apex" and edits["matchType"] is not None))
        binding = item["profile"]
        _require(binding in (None, "auto") or profiles[binding]["game"] == game)
        corrections = item["corrections"]
        _require(clean_events(corrections, duration) == corrections)
        _check_analysis(item["analysis"], game, duration)


def _serialize(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _bounded(raw):
    # Bound both streams and the number of JSON containers before parsing.
    if (len(raw) > _MAX_RAW or raw.count(b"{") + raw.count(b"[") >= 1_000_000 or
            raw.count(b",") >= 8_000_000):
        raise ValueError(_LIMIT)


def _pack(doc):
    _check(doc)
    raw = _serialize(doc)
    _bounded(raw)
    data = zlib.compress(raw)
    blob = _MAGIC + hashlib.sha256(data).digest() + data
    if len(blob) > MAX_BYTES:
        raise ValueError(_LIMIT)
    return blob


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _unpack(blob):
    _require(isinstance(blob, bytes) and blob.startswith(_MAGIC))
    if len(blob) > MAX_BYTES:
        raise ValueError(_LIMIT)
    offset = len(_MAGIC)
    data = memoryview(blob)[offset+32:]
    _require(hashlib.sha256(data).digest() == blob[offset:offset+32])
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(data, _MAX_RAW + 1)
        _bounded(raw)
        _require(stream.eof and not stream.unused_data and not stream.unconsumed_tail)
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        _check(doc)
        _serialize(doc)  # Also reject unpaired surrogates and non-finite numbers.
        return doc
    except (KeyError, TypeError, ValueError, zlib.error, RecursionError, OverflowError) as exc:
        if str(exc) == _LIMIT:
            raise
        raise ValueError(_INVALID) from None


def _link(info):
    return (stat.S_ISLNK(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _directory(path):
    # Walk toward the directory without resolving symlinks or Windows junctions.
    for folder in (*reversed(path.parents), path):
        info = folder.lstat()
        if _link(info) or not stat.S_ISDIR(info.st_mode):
            raise OSError("unsafe directory")


def _write(path, data):
    _directory(path.parent)
    if os.path.lexists(path) and (_link(path.lstat()) or not path.is_file()):
        raise OSError("unsafe target")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            _directory(path.parent)
            tmp.replace(path)
        finally:
            f.close()
            _directory(path.parent)
            tmp.unlink(missing_ok=True)


def _sample(path, size, modified):
    # Never decode footage or hash an entire long recording for a backup.
    # Reject unavailable, replaced or actively changing sources at either end.
    def valid(info):
        return (not _link(info) and stat.S_ISREG(info.st_mode) and
                (info.st_size, info.st_mtime_ns) == (size, modified))
    try:
        if not valid(path.lstat()):
            return None
        digest = hashlib.sha256()
        with path.open("rb", buffering=0) as f:
            if not valid(os.fstat(f.fileno())):
                return None
            windows = (0,) if size <= 12288 else (0, (size-4096)//2, size-4096)
            for pos in windows:
                f.seek(pos)
                n = size if len(windows) == 1 else 4096
                chunk = f.read(n)
                if len(chunk) != n:
                    return None
                digest.update(chunk)
            if valid(os.fstat(f.fileno())) and valid(path.lstat()):
                return digest.hexdigest()
    except OSError:
        pass
    return None


def _snapshot(db, hud):
    doc = dict(version=1, analysisVersion=ANALYSIS_VERSION, clips=[],
               profiles=hud["profiles"], defaults=hud["defaults"])
    for row in db.execute(_SQL, (ANALYSIS_VERSION,)):
        path = Path(row["path"])
        doc["clips"].append(dict(
            id=row["id"], game=row["game"], size=row["size"], duration=row["duration"],
            name=hashlib.sha256(path.name.casefold().encode("utf-8")).hexdigest(),
            digest=row["digest"], sample=_sample(path, row["size"], row["modified"]),
            favorite=json.loads(row["imported"]).get("favorite") is True,
            edits=json.loads(row["edits"]), analysis=json.loads(row["result"] or "null"),
            corrections=json.loads(row["events"] or "null"), profile=hud["clips"].get(row["id"])
        ))
    return doc


def _identity(item):
    return item["game"], item["size"], item["duration"], item["sample"]


def _matches(source, local):
    # Same content can legitimately have different edits. Only use one-to-one
    # matches, preferring original paths and then distinct filenames within a group.
    indexes = [defaultdict(list) for _ in range(3)]

    def keys(item):
        identity = _identity(item)
        return (identity, item["id"]), (identity, item["name"]), identity

    for item in local:
        if item["sample"]:
            for index, key in zip(indexes, keys(item)):
                index[key].append(item)
    candidates = []
    ambiguous = 0
    for item in source:
        for index, key in zip(indexes, keys(item)):
            options = index.get(key)
            if options:
                if len(options) != 1:
                    ambiguous += 1
                    break
                target = options[0]
                if not (item["digest"] and target["digest"] and item["digest"] != target["digest"]):
                    candidates.append((item, target))
                break
    claims = Counter(t["id"] for _, t in candidates)
    matches = [(s, t) for s, t in candidates if claims[t["id"]] == 1]
    ambiguous += len(candidates) - len(matches)
    return matches, ambiguous


def _conflict(source, target):
    # Include local fields that would be cleared by a blank in overwrite mode.
    if any(k not in source["edits"] or source["edits"][k] != v for k, v in target["edits"].items()):
        return True
    return any(target[k] is not None and target[k] != source[k]
               for k in ("analysis", "corrections", "profile"))


def _restore_record(db, hud, source, target, overwrite):
    key = target["id"]
    incoming = source["edits"].copy()
    if source["favorite"] and not target["favorite"]:
        incoming.setdefault("favorite", True)
    edits = incoming if overwrite else {**incoming, **target["edits"]}
    changed = False
    if edits != target["edits"]:
        db.execute("UPDATE clips SET edits=? WHERE id=? AND active=1", (json.dumps(edits), key))
        changed = True
    for name, table in (("analysis", "analyses"), ("corrections", "event_corrections")):
        value = source[name]
        if value == target[name] or (not overwrite and target[name] is not None):
            continue
        if value is None:
            db.execute(f"DELETE FROM {table} WHERE id=?", (key,))
        else:
            args = ([ANALYSIS_VERSION] if name == "analysis" else []) + [json.dumps(value)]
            placeholders = ",".join("?" for _ in args)
            db.execute(f"INSERT OR REPLACE INTO {table} SELECT id,modified,size,{placeholders} "
                       "FROM clips WHERE active=1 AND id=?", (*args, key))
        changed = True
    binding = source["profile"]
    if binding != target["profile"] and (overwrite or target["profile"] is None):
        if binding is None:
            hud["clips"].pop(key, None)
        else:
            hud["clips"][key] = binding
        changed = True
    return changed


class Backups:
    """At most one pending import per server. The client cannot supply match IDs or paths."""
    def __init__(self, archive, data_dir):
        self.archive = archive
        self.root = Path(data_dir).absolute()
        self.directory = self.root / "backups"
        self.lock = threading.Lock()
        self.preview = None

    def _save(self, doc, prefix):
        try:
            blob = _pack(doc)
            _directory(self.root)
            self.directory.mkdir(exist_ok=True)
            name = f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(4)}.cliparchive"
            _write(self.directory / name, blob)
            return dict(name=name, count=len(doc["clips"]), size=len(blob),
                        unavailable=sum(c["sample"] is None for c in doc["clips"]))
        except OSError:
            raise ValueError(_WRITE) from None
        except (ValueError, KeyError, TypeError) as exc:
            if str(exc) == _LIMIT:
                raise
            raise ValueError(_INVALID) from None

    def create(self):
        with self.lock, self.archive._scan_lock, self.archive.profiles.lock, closing(self.archive._connect()) as db:
            return self._save(_snapshot(db, self.archive.profiles.data), "Clip-Archive")

    def inspect(self, raw):
        with self.lock:
            self.preview = None
            incoming = _unpack(raw)
            with self.archive._scan_lock, self.archive.profiles.lock, closing(self.archive._connect()) as db:
                local = _snapshot(db, self.archive.profiles.data)
            matches, ambiguous = _matches(incoming["clips"], local["clips"])
            total = len(incoming["clips"])
            token = secrets.token_hex(16)
            self.preview = (token, time.monotonic() + 900, incoming, hashlib.sha256(_serialize(local)).digest())
            return dict(token=token, total=total, matched=len(matches), ambiguous=ambiguous,
                        moved=sum(s["id"] != t["id"] for s, t in matches),
                        conflicts=sum(_conflict(s, t) for s, t in matches),
                        unmatched=total-len(matches)-ambiguous, profiles=len(incoming["profiles"]),
                        analyses=sum(s["analysis"] is not None for s, _ in matches),
                        corrections=sum(s["corrections"] is not None for s, _ in matches))

    def apply(self, token, overwrite=False):
        with self.lock:
            if (type(overwrite) is not bool or not self.preview or self.preview[0] != token or
                    self.preview[1] <= time.monotonic()):
                raise ValueError(_STALE)
            _, _, incoming, expected = self.preview
            self.preview = None
            try:
                with self.archive._scan_lock, self.archive.profiles.lock, closing(self.archive._connect()) as db:
                    return self._apply(db, incoming, expected, overwrite)
            except (OSError, sqlite3.Error):
                raise ValueError(_RESTORE) from None

    def _apply(self, db, incoming, expected, overwrite):
        profiles = self.archive.profiles
        old = profiles.data
        hud = deepcopy(old)
        db.execute("BEGIN IMMEDIATE")
        local = _snapshot(db, old)
        if hashlib.sha256(_serialize(local)).digest() != expected:
            raise ValueError(_STALE)
        matches, _ = _matches(incoming["clips"], local["clips"])
        if not matches and not incoming["profiles"]:
            raise ValueError(_EMPTY)
        for name in ("profiles", "defaults"):
            for k, v in incoming[name].items():
                # Imported IDs must not retarget local clips to another game.
                if name == "profiles" and k in hud[name]:
                    _require(v["game"] == hud[name][k]["game"])
                if overwrite or k not in hud[name]:
                    hud[name][k] = v
        if len(hud["profiles"]) > 100:
            raise ValueError(_PROFILES)
        safety = self._save(local, "Before-restore")
        updated = sum(_restore_record(db, hud, s, t, overwrite) for s, t in matches)
        count = sum(p != old["profiles"].get(k) for k, p in hud["profiles"].items())
        if hud != old:
            _write(profiles.path.absolute(), _serialize(hud))
        try:
            db.commit()
        except sqlite3.Error:
            if hud != old:
                _write(profiles.path.absolute(), _serialize(old))
            raise
        profiles.data = hud
        return dict(updated=updated, profiles=count, safety=safety["name"])
