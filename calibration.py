"""Local HUD profiles in normalized *source* coordinates, independent of export layout."""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import re
import threading
from uuid import uuid4

import cv2
import numpy as np

from hudlayout import HudNormalizer, Layout
from timeline import read_frame


# Each box describes the corresponding reader's footprint on the canonical
# 960×540 analysis canvas and the horizontal anchor used by that game's UI.
REGIONS = {
    "apex": {
        "portrait": ((46, 493, 75, 518), "left"),
        "health": ((80, 487, 223, 524), "left"),
        "minimap": ((28, 20, 142, 106), "left"),
        "rank": ((907, 2, 951, 53), "right"),
        "counter": ((686, 33, 905, 48), "right"),
        "damage": ((840, 33.5, 888, 48), "right"),
        "weapon": ((740, 469, 960, 538), "right"),
        "feed": ((720, 51, 958, 190), "right"),
    },
    "r6": {
        "team": ((245, 50, 715, 89), "center"),
        "portrait": ((372, 54, 395, 84), "center"),
        "compass": ((411, 379, 550, 402), "center"),
        "reward": ((680, 160, 960, 330), "right"),
        "score": ((586, 166, 702, 180), "right"),
        "round": ((385, 220, 560, 260), "center"),
    },
}
MODES = {"4:3": 720, "16:9": 960, "16:10": 864, "21:9": 1260}


def aspect(w, h):
    return str(Fraction(w, h).limit_denominator(100)).replace("/", ":")


def boxes(game, layout, w, h):
    left, top, right, bottom = layout.rect
    sx = (right-left)/layout.width
    sy = (bottom-top)/540
    result = {}
    for key, ((x0,y0,x1,y1), anchor) in REGIONS[game].items():
        alignment = .5 if layout.inset else {"left": 0, "right": 1, "center": .5}[anchor]
        shift = left + alignment * (layout.width-960)*sx
        coords = ((shift+x0*sx)/w, (top+y0*sy)/h, (shift+x1*sx)/w, (top+y1*sy)/h)
        result[key] = [round(max(0., min(1., x)), 7) for x in coords]
    return result


def validate_boxes(game, values):
    if not isinstance(values, dict) or set(values) != set(REGIONS[game]):
        raise ValueError("请检查校准区域。")
    output = {}
    for key, coords in values.items():
        if (not isinstance(coords, list) or len(coords) != 4 or
                any(type(x) not in (float, int) or not 0 <= x <= 1 for x in coords)
                or coords[2]-coords[0] < .002 or coords[3]-coords[1] < .002):
            raise ValueError("识别框过小或超出画面。")
        output[key] = [round(x, 7) for x in coords]
    return output


class Profiles:
    """Atomic local saves. A clip override wins over source/aspect matching."""
    def __init__(self, root):
        self.path = Path(root) / "hud-profiles.json"
        self.lock = threading.RLock()
        self.data = dict(profiles={}, clips={}, defaults={})
        try:
            data = json.loads(self.path.read_text("utf-8"))
            for key in self.data:
                if not isinstance(data[key], dict):
                    raise ValueError
            for key, record in data["profiles"].items():
                validate_boxes(record["game"], record["boxes"])
                if not isinstance(record["name"], str) or not re.fullmatch("[a-f0-9]{16}", key):
                    raise ValueError
            self.data = data
        except (ValueError, OSError, KeyError, TypeError):
            pass

    def attach(self, clip):
        data = self.data
        bound = data["clips"].get(clip["id"])
        if bound == "auto":
            return clip
        profile = data["profiles"].get(bound)
        if profile and profile["game"] == clip["game"]:
            clip["_hud"] = {"*": profile["boxes"]}
        else:
            prefix = clip["game"] + "/" + clip["source"] + "/"
            rules = {k[len(prefix):]: data["profiles"][v]["boxes"] for k,v in data["defaults"].items()
                     if k.startswith(prefix) and v in data["profiles"]}
            if rules:
                clip["_hud"] = rules
        return clip

    def handle(self, clip, body):
        action = body.get("action", "load")
        game, cid = clip["game"], clip["id"]
        frame = read_frame(clip, body.get("t", 0))
        h, w = frame.shape[:2]
        ratio = aspect(w,h)
        key = "/".join([game, clip["source"], ratio])
        detector = HudNormalizer(game)
        detector.normalize(frame)
        layout = detector.layout
        presets = {"auto": boxes(game, layout, w, h)}
        for mode, width in MODES.items():
            presets[mode] = boxes(game, Layout(layout.rect, width), w, h)
        with self.lock:
            data = deepcopy(self.data)
            profiles, bindings, defaults = data["profiles"], data["clips"], data["defaults"]
            chosen = body.get("profile", "")
            if not isinstance(chosen, str) or (chosen and profiles.get(chosen, {}).get("game") != game):
                raise ValueError("请选择有效的配置。")
            if action == "save":
                title = body.get("name")
                if not isinstance(title, str) or not 1 <= len(title.strip()) <= 48 or not title.isprintable():
                    raise ValueError("请输入 1 至 48 个字符的配置名称。")
                coords = validate_boxes(game, body.get("boxes"))
                # Editing just this recording must never move the boxes of
                # other clips that reference the same named preset.
                if chosen and body.get("scope") == "clip" and (
                        chosen in defaults.values() or
                        any(v == chosen and k != cid for k,v in bindings.items())):
                    old = profiles[chosen]
                    if old["boxes"] != coords or old["name"] != title.strip():
                        if old["name"] == title.strip():
                            names = {p["name"] for p in profiles.values()}
                            base = title.strip()[:42].rstrip()
                            suffix = 2
                            while f"{base} ({suffix})" in names:
                                suffix += 1
                            title = f"{base} ({suffix})"
                        chosen = ""
                if not chosen and len(profiles) >= 100:
                    raise ValueError("请先移除不再使用的配置。")
                chosen = chosen or uuid4().hex[:16]
                profiles[chosen] = dict(name=title.strip(), game=game, aspect=ratio,
                                        boxes=coords)
            if action in ("apply","save"):
                if not chosen:
                    raise ValueError("请选择有效的配置。")
                if body.get("scope") == "format":
                    defaults[key] = chosen
                    bindings.pop(cid, None)
                elif body.get("scope") == "clip":
                    bindings[cid] = chosen
                else:
                    raise ValueError("请选择应用范围。")
            elif action == "reset":
                if body.get("scope") == "format":
                    defaults.pop(key, None)
                    bindings.pop(cid, None)
                else:
                    bindings[cid] = "auto"
            elif action == "inherit":
                bindings.pop(cid, None)
            elif action == "delete" and chosen:
                del profiles[chosen]
                for mapping in (bindings, defaults):
                    for name in [k for k,v in mapping.items() if v == chosen]:
                        del mapping[name]
            elif action != "load":
                raise ValueError("无效的配置操作。")
            if action != "load":
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
                tmp.replace(self.path)
                self.data = data
            return dict(width=w, height=h, ratio=ratio, presets=presets,
                        detected=aspect(layout.width,540), source=clip["source"],
                        scope="clip" if cid in bindings else "format" if key in defaults else "clip",
                        active=bindings.get(cid, defaults.get(key, "")), default=defaults.get(key, ""),
                        profiles={k:v for k,v in profiles.items() if v["game"] == game})


def calibrated(game, layout, image, canvas, regions):
    """Reproject only reader patches; ignore output framing, never write to source."""
    if isinstance(image, np.ndarray):
        h, w = image.shape[:2]
        source = image
    else:
        w, h = image.width, image.height
        source = None
    selected = regions.get("*") or regions.get(aspect(w,h))
    if not selected:
        return canvas, layout
    if source is None:
        source = image.to_ndarray(format="bgr24")
    output = canvas.copy()
    damage = None
    for key, (rect, anchor) in REGIONS[game].items():
        x0, y0, x1, y1 = (round(n*d) for n,d in zip(selected[key], (w,h,w,h)))
        if x1 <= x0 or y1 <= y0:
            continue
        if key == "damage":
            damage = x0,y0,x1,y1
            continue
        a,b,c,d = rect
        output[b:d,a:c] = cv2.resize(source[y0:y1,x0:x1], (c-a,d-b), interpolation=cv2.INTER_LINEAR)
    if damage is not None:
        layout = Layout(layout.rect, layout.width, layout.inset, damage)
    return output, layout
