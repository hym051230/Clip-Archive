"""Search facets derived from timed game events, independently of the filename."""

import re
from credits import credited, reconcile, verified_feed
from cuts import plan


_NUMBERS = "零一二三四五六七八九十"
_TAG_SEPARATOR = re.compile(r"[，,、;；\s]+")
_PHRASE = re.compile(
    r"(?<![^，,、;；\s])(?:1v[1-5] (?:翻盘|clutch)|ACE 候选|Close range|Low-health clutch|"
    r"Possible (?:wallbang|long shot|squad wipe|ace)|Squad wipe|Armor break|Low health|"
    r"Suggested favorite|Kill streak|Rapid streak|Repeated hits|First hit|Single kill|Sustained fire|Multi-stage fight)"
    r"(?=$|[，,、;；\s])", re.IGNORECASE)
_ALIASES = {
    "爆头": "headshot hs", "胜利": "获胜 win", "失败": "战败 lost loss", "低血量": "残血 低血",
    "残血反杀": "残血 反杀 低血量", "贴脸秒人": "贴脸 秒人 近战 近距离",
    "快速连杀": "连杀", "R-99": "R99 九九", "R-301": "R301 301", "C.A.R.": "CAR",
    "穿墙候选": "穿透 穿墙 wallbang penetration", "远距候选": "远距离 远程 longshot",
    "破甲": "破盾 shieldbreak armor break", "换弹": "reload", "拉扯": "reposition",
    "团灭候选": "灭队 squad wipe", "团灭": "灭队 squad wipe", "ACE 候选": "五杀 ace",
    "拆弹反杀": "拆弹 defuse clutch", "ACE": "五杀 ace",
    "建议收藏": "推荐收藏 favorite candidate",
    "换枪": "切枪 weapon swap", "恢复生命": "打药 治疗 heal",
    "预瞄候选": "预瞄 预架 preaim pre-aim", "移动接敌": "接敌 approach",
    "音画吻合": "交火 声音 burst",
    "持续交火": "准星 持续开火 crossfire sustained fire",
    "多阶段交战": "战术衔接 多段交战 multi-stage fight",
}


def enrich(clip, analysis):
    """Attach labels without converting predictions into permanent manual edits."""
    # Never substitute a filename, a match total or an old peak HUD reading.
    # An edited timeline is evaluated each time so a deleted kill cannot linger.
    merged, _ = reconcile(clip, analysis.get("events", []))
    accepted = credited(clip, merged)
    clip["clipKills"] = len(accepted)
    clip["battleChecked"] = analysis.get("battleVersion") == 1
    apex = clip["game"] == "apex"
    clip["damageChecked"] = apex and "damageDelta" in analysis
    for key in ("damageStart", "damageEnd", "damageDelta"):
        clip[key] = analysis.get(key) if apex else None
    recorded = clip["events"]
    visual = analysis.get("events", [])
    clip["feedChecked"] = (analysis.get("feedVersion") == 2 and
                           analysis.get("feedMode", "unknown") in ("unknown", clip.get("matchType")))
    if not apex:
        # Unverified score flashes and recorder marks rejected as assists
        # must not leak back into ACE, clutch, streak or search facets.
        if not clip.get("killsEdited") and any(e.get("kind") == "kill" for e in recorded + visual):
            if accepted or any(e.get("kind") == "kill" for e in recorded):
                clip["kills"] = len(accepted)
        recorded = [e for e in merged if e["kind"] != "kill"] + accepted
        visual = []
    elif verified_feed(clip, visual):
        recorded = merged
        visual = []
        clip["kills"] = clip["clipKills"]
    evidence = analysis.get("intel", [])
    if isinstance(clip.get("eventEdits"), list):
        # An explicitly corrected kill must not regain deleted bonuses when
        # the library is reopened or a new analysis finishes.
        recorded, visual = clip["eventEdits"], []
        evidence = [e for e in evidence if e.get("kind") not in (
            "headshot", "penetration", "longshot", "preaim", "approach", "burst", "swap", "heal", "crossfire")]
    # Recognizer events are separate from the cut planner. Suppress duplicate
    # game credits if the recorder also has timestamps for the same event.
    def times(kind):
        return [e["t"] for e in recorded if e["kind"] == kind] or [
            e["t"] for e in visual if e["kind"] == kind and e.get("score", 0) >= .8]

    tags = []
    weapons = []
    clip["favoriteCandidate"] = False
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
        if e["kind"] == "kill" and clip["game"] == "r6":
            if e.get("penetration") is True:
                tags.append("穿墙候选")
            if e.get("longshot") is True:
                tags.append("远距候选")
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
        for kind, tag in (("armor_break", "破甲"), ("reload", "换弹"), ("reposition", "拉扯")):
            if any(e["kind"] == kind and e.get("score", 1) >= .75 for e in recorded + visual):
                tags.append(tag)
        damage = [e["t"] for e in recorded + visual if e["kind"] == "damage"]
        pushes = [e["t"] for e in recorded + visual if e["kind"] == "push"]
        if pushes:
            tags.append("前压")
        # Approximation based on the order of events, not measured distance.
        if any(any(0 <= d - p <= 3 for p in pushes) and any(0 <= f - d <= 1.5 for f in finishes)
               for d in damage):
            tags.append("贴脸秒人")
    # The small subset of clips with unusual kill patterns or bonus evidence
    # uses the same round and timing constraints as the cut planner.
    if kills and (len(kills) >= 2 or any(e["kind"] in ("squad_wipe", "plant") for e in recorded + visual)
                  or any(c.get("kind") in ("clutch", "plant", "penetration", "longshot", "preaim",
                                           "approach", "swap", "heal", "burst", "crossfire") for c in evidence)):
        known = {e["kind"] for e in recorded}
        timeline = recorded + [dict(e, origin="vision") for e in visual
                               if e["kind"] not in known and e.get("score", 0) >= .82]
        for cut in plan(clip["game"], clip.get("duration", 24 * 3600), timeline, intel=evidence):
            for tag in cut["tags"]:
                if tag in ("团灭", "团灭候选", "穿墙候选", "远距候选", "ACE 候选", "ACE", "拆弹反杀", "换枪", "恢复生命",
                           "音画吻合", "预瞄候选", "移动接敌", "持续交火", "多阶段交战") or tag.endswith("翻盘"):
                    tags.append(tag)
            if cut.get("favoriteCandidate"):
                clip["favoriteCandidate"] = True
                tags.append("建议收藏")
    clip["automaticTags"] = list(dict.fromkeys(tags))
    if clip.get("tagEdits") is not None:
        # While editing comma-separated tags, preserve known multi-word names.
        text = _PHRASE.sub(lambda m: m[0].replace(" ", "-"), clip["tagEdits"])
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
    if clip["damageDelta"] is not None:
        extra.append(f"{clip['damageDelta']}伤害")
    if clip["health"] is not None:
        extra.append(f"{clip['health']}%血量")
    clip["keywords"] = " ".join(dict.fromkeys(s for s in extra if s))
    return merged
