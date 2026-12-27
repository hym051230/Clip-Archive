"""Search facets derived from timed game events, independently of the filename."""

import re


_NUMBERS = "零一二三四五六七八九十"
_TAG_SEPARATOR = re.compile(r"[，,、;；\s]+")
_ALIASES = {
    "爆头": "headshot hs", "胜利": "获胜 win", "失败": "战败 lost loss", "低血量": "残血 低血",
    "残血反杀": "残血 反杀 低血量", "贴脸秒人": "贴脸 秒人 近战 近距离",
    "快速连杀": "连杀", "R-99": "R99 九九", "R-301": "R301 301", "C.A.R.": "CAR",
}


def enrich(clip, analysis):
    """Attach labels without converting predictions into permanent manual edits."""
    recorded = clip["events"]
    visual = analysis.get("events", [])
    evidence = analysis.get("intel", [])
    # Recognizer events are separate from the cut planner. Suppress duplicate
    # game credits if the recorder also has timestamps for the same event.
    def times(kind):
        return [e["t"] for e in recorded if e["kind"] == kind] or [
            e["t"] for e in visual if e["kind"] == kind and e.get("score", 0) >= .8]

    tags = []
    weapons = []
    minimum = analysis.get("health")
    for cue in evidence:
        if cue.get("score", 0) < .80:
            continue
        value = cue.get("value")
        kind = cue.get("kind")
        if kind == "weapon" and isinstance(value, str):
            weapons.append(value)
        elif kind == "clutch" and type(value) is int and 1 <= value <= 5:
            tags.append(f"1v{value}")
        elif kind == "win":
            tags.append("胜利")
        elif kind == "loss":
            tags.append("失败")
        elif kind == "health" and type(value) is int and 0 < value <= 100:
            minimum = min(minimum or 100, value)
        elif kind == "headshot":
            tags.append("爆头")
    for e in recorded + visual:
        if e.get("headshot") and e["kind"] == "kill":
            tags.append("爆头")
        if e.get("weapon") and isinstance(e["weapon"], str):
            weapons.append(e["weapon"])
    if any(e["kind"] == "victory" for e in recorded):
        tags.append("胜利")
    clip["weapons"] = list(dict.fromkeys(weapons))
    clip["damage"] = analysis.get("damage")
    clip["health"] = minimum
    tags.extend(clip["weapons"])
    kills = sorted(times("kill"))
    finishes = sorted(kills + times("knockdown"))
    if any(0 <= b - a <= 8 for a, b in zip(kills, kills[1:])):
        tags.append("连杀")
    low = times("low_health")
    if low or (clip["health"] is not None and clip["health"] <= 33):
        tags.append("低血量")
    if any(0 <= finish - t <= 4 for t in low for finish in finishes):
        tags.append("残血反杀")
    if clip["game"] == "apex":
        damage = [e["t"] for e in recorded + visual if e["kind"] == "damage"]
        pushes = [e["t"] for e in visual if e["kind"] == "push"]
        if pushes:
            tags.append("前压")
        # Approximation based on the order of events, not measured distance.
        if any(any(0 <= d - p <= 3 for p in pushes) and any(0 <= f - d <= 1.5 for f in finishes)
               for d in damage):
            tags.append("贴脸秒人")
    clip["automaticTags"] = list(dict.fromkeys(tags))
    if clip.get("tagEdits") is not None:
        # While editing comma-separated tags, preserve known multi-word names.
        text = clip["tagEdits"]
        multi = {w.replace(" ", "_"): w for w in weapons if " " in w}
        for token, name in multi.items():
            text = text.replace(name, token)
        tags = [multi.get(s, s) for s in _TAG_SEPARATOR.split(text) if s]
    clip["tags"] = list(dict.fromkeys(tags))
    extra = []
    for tag in clip["tags"]:
        extra.extend([tag, _ALIASES.get(tag, ""), re.sub(r"[.\-]", "", tag)])
    count = clip.get("kills")
    if type(count) is int:
        extra.extend([f"{count}杀", f"{count}K", f"{count}击杀"])
        if 0 <= count < len(_NUMBERS):
            extra.append(_NUMBERS[count] + "杀")
        if count == 2:
            extra.append("双杀")
    if clip["damage"] is not None:
        extra.append(f"{clip['damage']}伤害")
    if clip["health"] is not None:
        extra.append(f"{clip['health']}%血量")
    clip["keywords"] = " ".join(dict.fromkeys(s for s in extra if s))
