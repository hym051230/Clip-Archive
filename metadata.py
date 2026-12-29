"""Best-effort, read-only metadata import for Medal and Outplayed recordings."""

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path


def _label(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) > 120 or not text.isprintable() or text.casefold() in {
        "unknown", "none", "null", "untitled", "n/a",
    }:
        return ""
    return text


def parse_filename(stem: str) -> dict:
    """Read explicit filename labels. Bare 4K and 8K usually denote resolution."""
    result = {}
    count = re.search(r"(?i)(?<![a-z0-9])(\d{1,2})\s*(?:kills?|击杀|杀)(?![a-z0-9])", stem)
    if count:
        result["kills"] = int(count[1])
    elif re.search(r"(?i)(?:^|\W)kill\s+-\s+", stem):
        result["kills"] = 1
    else:
        short = re.search(r"(?i)(?<![a-z0-9])([1-9]\d?)k(?![a-z0-9])", stem)
        if short and (short[1] not in {"4", "8"} or re.search(r"\d[Kk] - .+ - ", stem)):
            result["kills"] = int(short[1])

    for item in re.split(r"\s+-\s+|[,\[\]_]", stem):
        key, sep, value = item.partition("=")
        if sep and _label(value):
            key = key.strip().casefold()
            if key in {"character", "operator", "legend", "角色", "干员"}:
                result["character"] = _label(value)
            elif key in {"map", "地图"}:
                result["map"] = _label(value)
    return result


def _legend(key: object) -> str:
    value = _label(key)
    match = re.fullmatch(r"character_([a-zA-Z0-9_]+)_NAME", value)
    if not match:
        return value
    name = match[1].lower()
    # Outplayed uses some development names, e.g. https://apexlegends.wiki.gg/wiki/Axle
    names = {"maggie": "Mad Maggie", "overdrive": "Axle"}
    return names.get(name, name.replace("_", " ").title())


def _queue(info):
    """Read explicit playlist signals only. Capture mode and missing RP are not evidence."""
    flag = info.get("isRanked")
    if isinstance(flag, bool):
        return "ranked" if flag else "unranked"
    mode = re.sub(r"[-_\s]+", " ", _label(info.get("gameMode")).casefold())
    if mode in {"ranked", "ranked leagues", "ranked battle royale", "排位", "排位赛", "排位联赛"}:
        return "ranked"
    if mode in {"unranked", "non ranked", "casual", "public", "pubs", "trio", "trios", "duo", "duos",
                "wildcard", "team deathmatch", "control", "gun run", "mixtape", "非排位", "匹配", "匹配赛"}:
        return "unranked"
    return ""


_QUEUE_LABEL = re.compile(
    r"(?<![a-z0-9])(?:(?P<casual>unranked|(?:non|not)[ _-]+ranked|pubs|非排位?|匹配赛|"
    r"(?<![^\W_])匹配(?![^\W_]))|ranked|(?<![非未无])排位)(?![a-z0-9])", re.I)
_TIER = re.compile(
    r"(?:新秀|青铜|白银|黄金|白金|铂金|钻石|大师|猎杀者|rookie|bronze|silver|gold|platinum|diamond|master|"
    r"(?:apex )?predator)(?:\s*(?:I{1,3}|IV|[ⅠⅡⅢⅣ1-4]))?", re.I)


def apex_match_type(clip):
    """Used after rank corrections so existing libraries also benefit without a rescan."""
    if clip.get("matchType") in ("ranked", "unranked"):
        return clip["matchType"], "recorder"
    labels = {"unranked" if m["casual"] else "ranked"
              for text in (clip.get("title") or "", Path(clip["path"]).stem)
              for m in _QUEUE_LABEL.finditer(text)}
    if len(labels) == 1:
        return labels.pop(), "label"
    if not labels and _TIER.fullmatch(clip.get("rank") or ""):
        return "ranked", "rank"
    return "unknown", "unknown"


_EVENT_TYPES = {"kill", "knockdown", "damage", "assist", "death", "victory",
                "armor_break", "squad_wipe", "reload", "round_end", "plant", "defuse"}
_KINDS = {
    "defuserplanted": "plant", "bombplanted": "plant", "defuser_planted": "plant",
    "defuserdisabled": "defuse", "defuserdeactivated": "defuse", "bombdefused": "defuse",
    "armorbreak": "armor_break", "shieldbreak": "armor_break", "squadwipe": "squad_wipe",
    "roundend": "round_end", "wallbang": "penetration", "longrange": "longshot",
}
_KILL_FLAGS = {
    "headshot": ("headshot", "isHeadshot"),
    "penetration": ("penetration", "isPenetration", "wallbang", "isWallbang", "throughWall"),
    "longshot": ("longshot", "isLongshot", "isLongRange"),
}


def _kill_traits(event):
    # Never infer a distance from a score, a unitless number or a weapon name.
    for kind, fields in _KILL_FLAGS.items():
        if any(event.get(key) is True for key in fields):
            yield kind
    for key in ("distanceMeters", "killDistanceMeters"):
        distance = event.get(key)
        if _number(distance) and 30 <= distance <= 1000:
            yield "longshot"
            break


def _number(value):
    # Reject booleans, NaN, infinities and integers too large to convert exactly.
    return type(value) in (int, float) and abs(value) <= 2 ** 53


def _timed_events(duration, markers):
    """Reject invalid markers instead of shifting them to a boundary."""
    if not _number(duration) or duration <= 0:
        return []
    events = []
    extras = {}
    for kind, t, *source in markers:
        if not _number(t) or not 0 <= t < duration:
            continue
        kind = _KINDS.get(kind, kind)
        if kind in _KILL_FLAGS:
            extras.setdefault(t, set()).add(kind)
        elif kind in _EVENT_TYPES:
            event = {"kind": kind, "t": float(t)}
            # Same-tick multikills can have different per-kill flags.
            if kind == "kill" and source:
                event.update(dict.fromkeys(_kill_traits(source[0]), True))
            events.append(event)
    for event in events:
        # A headshot alone is not necessarily a kill. Only credit an explicit
        # companion marker at the same time and never count the kill twice.
        if event["kind"] == "kill":
            event.update(dict.fromkeys(extras.pop(event["t"], ()), True))
    return sorted(events, key=lambda event: event["t"])


def _outplayed_events(clip: dict) -> list:
    # start/end are session timestamps in seconds. Event times are already
    # relative to the individual replay, including trimmed favorites, in ms.
    start, end = clip.get("startTime"), clip.get("endTime")
    if clip.get("type") != "replay" or not (_number(start) and _number(end)):
        return []
    markers = []
    for event in clip["events"]:
        if not _number(event.get("time")):
            continue
        kind, t = event["type"].casefold(), event["time"] / 1000
        markers.append((kind, t, event))
    return _timed_events(end - start, markers)


def _outplayed(backup: Path):
    """Load the newest readable copy of each backup shard."""
    loaded = set()
    for snapshot in sorted(backup.glob("library-*"), reverse=True):
        for part in snapshot.glob("matches_*.json"):
            if part.name in loaded or not re.fullmatch(r"matches_\d+\.json", part.name):
                continue
            try:
                if part.stat().st_size > 64 * 1024 * 1024:
                    continue
                matches = json.loads(part.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, RecursionError):
                continue
            if not isinstance(matches, list):
                continue
            loaded.add(part.name)
            for match in matches:
                if not isinstance(match, dict) or not isinstance(match.get("medias"), list):
                    continue
                info = match.get("info")
                if not isinstance(info, dict):
                    info = {}
                queue = _queue(info)
                for clip in match["medias"]:
                    if not isinstance(clip, dict) or clip.get("markedForDeletionAt"):
                        continue
                    level = _label(info.get("map"))
                    if level.isupper():
                        level = level.replace("_", " ").title()
                    fields = {
                        "title": _label(clip.get("name")),
                        "map": level,
                        "character": _legend(info.get("legendKey")),
                    }
                    fields = {key: value for key, value in fields.items() if value}
                    if queue:
                        fields["matchType"] = queue
                    if isinstance(clip.get("isFavorite"), bool):
                        fields["favorite"] = clip["isFavorite"]
                    # A match often spans many recordings. Use this clip's events
                    # only, never copy the match-wide killCount to each clip.
                    events = clip.get("events")
                    if isinstance(events, list) and events and all(
                        isinstance(e, dict) and isinstance(e.get("type"), str) for e in events
                    ):
                        types = [e["type"].casefold() for e in events]
                        if any(t in {"kill", "death", "knockdown", "assist", "victory"} for t in types):
                            fields["kills"] = types.count("kill")
                        timeline = _outplayed_events(clip)
                        if timeline:
                            fields["events"] = timeline
                    yield clip.get("path"), fields


def _jsonb_items(data: bytes):
    """Walk a single SQLite JSONB level, including on Python builds before SQLite 3.45."""
    pos = 0
    while pos < len(data):
        size, kind = divmod(data[pos], 16)
        pos += 1
        if size >= 12:
            width = 1 << (size - 12)
            size = int.from_bytes(data[pos:pos + width], "big")
            pos += width
        if pos + size > len(data):
            return
        yield kind, data[pos:pos + size]
        pos += size


def _jsonb_fields(data: bytes, keys: set) -> dict:
    items = _jsonb_items(data)
    return {key: value for (kind, key), value in zip(items, items) if kind in (7, 10) and key in keys}


def _jsonb_number(field):
    if field and field[0] in (3, 5):
        try:
            return float(field[1])
        except ValueError:
            pass
    return None


def _medal_events(payload: bytes) -> list:
    # Use only top-level bookmarks. Each streak marker is a single new kill,
    # not a count. Manual markers, wall-clock timestamps and labels without
    # a known direction (such as "Downed") do not supply reliable events.
    fields = _jsonb_fields(payload, {b"clipDuration", b"bookmarks"})
    duration = _jsonb_number(fields.get(b"clipDuration"))
    array = fields.get(b"bookmarks")
    if not array or array[0] != 11:
        return []
    markers = []
    for kind, obj in _jsonb_items(array[1]):
        if kind != 12:
            continue
        bookmark = _jsonb_fields(obj, {b"time", b"name"})
        name = bookmark.get(b"name")
        if not name or name[0] not in (7, 10):
            continue
        label = name[1].decode("utf-8", errors="replace").casefold()
        if re.fullmatch(r"[2-5]k", label):
            label = "kill"
        markers.append((label, _jsonb_number(bookmark.get(b"time"))))
    return _timed_events(duration, markers)


def _medal_text(data: bytes, index: int) -> str:
    """Extract a short UTF-8 value from an observed Medal string tag."""
    if index >= len(data):
        return ""
    length, kind = divmod(data[index], 16)
    index += 1
    if kind != 7 or length > 13:
        return ""
    if length >= 12:
        width = length - 11
        length = int.from_bytes(data[index:index + width], "big")
        index += width
    if length > 480 or index + length > len(data):
        return ""
    try:
        return _label(data[index:index + length].decode("utf-8"))
    except UnicodeDecodeError:
        return ""


def _medal_fields(data: bytes) -> dict:
    # Recognize the container before interpreting any tags. Nested "title"
    # strings may refer to other windows, so read only the leading clip title
    # or the explicit contentTitle field used by older recordings.
    if not isinstance(data, bytes) or data[:1] != b"\xdc":
        return {}
    if int.from_bytes(data[1:3], "big") != len(data) - 3:
        return {}
    fields = {}
    timeline = _medal_events(data[3:])
    if timeline:
        fields["events"] = timeline
    # The recorder stores true and false as tags 1 and 2 respectively.
    flag = re.search(rb"[\xb7\xba]isFavorited([\x01\x02])", data)
    if flag:
        fields["favorite"] = flag[1] == b"\x01"
    title = ""
    if data.startswith(b"Wtitle", 3):
        title = _medal_text(data, 9)
    else:
        key = b"\xc7\x0ccontentTitle"
        pos = data.find(key)
        if pos != -1:
            title = _medal_text(data, pos + len(key))
    if title:
        fields["title"] = title
        fields.update(parse_filename(title))
    for name, pattern in (("map", rb"7Map|wmapName"), ("character", rb"\x87Operator")):
        values = {_medal_text(data, tag.end()) for tag in re.finditer(pattern, data)}
        values.discard("")
        if len(values) == 1:
            fields[name] = values.pop()
    return fields


def _medal(folder: Path):
    for db in folder.glob("medal-*.db"):
        # immutable prevents even journal or shared-memory writes. Read only
        # completed snapshots and retry busy or invalid databases on rescan.
        if db.with_name(db.name + "-wal").exists() or db.with_name(db.name + "-journal").exists():
            continue
        try:
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as con:
                for path, data in con.execute(
                    "SELECT video_path, metadata FROM contents WHERE length(metadata) <= 65538 "
                    "AND (lower(video_path) LIKE '%apex%' OR lower(video_path) LIKE '%rainbow%' "
                    "OR lower(video_path) LIKE '%r6%')"
                ):
                    yield path, _medal_fields(data)
        except (sqlite3.Error, OSError):
            continue


def load_metadata(roots: list[Path]) -> dict[str, dict]:
    """Index metadata by absolute clip path, limited to configured folders."""
    roots = [Path(root).absolute() for root in roots]
    folders = set(roots)
    for root in roots:
        folders.update(parent for parent in root.parents if parent.name.casefold() in {"medal", "outplayed"})
        if root.name.casefold() == "clips":
            folders.add(root.parent)
        if root.name.casefold() == "outplayed":
            folders.add(root / "Outplayed")
    result = {}
    for folder in sorted(folders):
        for recorder, reader in (("outplayed-backup", _outplayed), ("Databases", _medal)):
            try:
                location = folder / recorder
                if not location.is_dir():
                    continue
                for path, fields in reader(location):
                    if not isinstance(path, str) or not fields:
                        continue
                    clip = Path(path)
                    if ".." not in clip.parts and any(clip.is_relative_to(r) for r in roots):
                        result[str(clip).casefold()] = fields
            except OSError:
                continue
    return result
