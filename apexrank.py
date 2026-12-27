"""Read the ranked-play badge in the upper right of 16:9 Apex gameplay.

Use the emblem and the RP panel together. No recorded frames, usernames or
game assets are stored. Report only the tier when the division is unclear.
"""

from collections import Counter

import cv2
import numpy as np


def _tier(icon):
    # Blue diamond, cyan chevrons, and the other emblem palettes have
    # different channel orderings even in the older compact HUD.
    b, g, r = icon.mean(axis=(0, 1))
    if b > 120 and r > 116 and min(r, b) - g > 13:
        return "大师"
    if r > 118 and r - max(g, b) > 44:
        return "猎杀者"
    if b - r > 53 and g - r > 43 and abs(b - g) < 23:
        return "铂金"
    if b - r > 25 and b - g > 8 and g - r > 9 and b > 116:
        return "钻石"
    if r - b > 39 and g - b > 19 and r - g > 10:
        return "黄金"
    if 13 < r - b <= 39 and r - g > 10 and g < 84:
        return "青铜"
    if max(b, g, r) - min(b, g, r) < 10 and 48 < g < 104:
        return "白银"
    return None


def _division(gray):
    # New HUD: five rows of serif text. Earlier HUD: four smaller rows.
    # The right stroke of a V slopes inward; three I's stay symmetrical.
    modern = gray[30, 126:131].max() > 105
    lines = gray[30:35, 123:134] if modern else gray[32:36, 123:134]
    if lines.max() < 123 or lines[:, [0, -1]].mean() > 65:
        return None
    ink = np.maximum(0, lines - 45)
    cols = ink.mean(axis=0)
    strength = cols.sum()
    if strength < 150:
        return None
    x = np.arange(11)
    center = np.average(x, weights=cols)
    if abs(center - 5) > 1:
        return None
    width = np.sqrt(np.average((x - center) ** 2, weights=cols))
    if width < 1.18:
        return "I"
    # V converges towards the baseline, producing a large change in the
    # right-hand ink distribution even when its center of mass is unchanged.
    change = np.abs(ink[0, 5:] - ink[-1, 5:]).mean()
    if change > (47 if modern else 34) and width > (2.26 if modern else 1.67):
        return "IV"
    if change > 30:
        return None
    if width < (2.3 if modern else 1.69):
        return "II"
    if width > (2.38 if modern else 1.77):
        return "III"
    return None


def read_badge(frame):
    """Require a symmetric emblem, dark inset, and a ruled RP box underneath."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
        return None
    if frame.shape[:2] != (540, 960):
        frame = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    corner = frame[:54, 800:960]
    gray = cv2.cvtColor(corner, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if gray[49, 111:145].mean() - gray[47, 111:145].mean() < 24:
        return None
    # Badge position can differ by a pixel between recorders and resolutions.
    sym = min(np.abs(gray[6:26, x-12:x] - gray[6:26, x:x+12][:, ::-1]).mean()
              for x in (127, 128, 129))
    if sym > 34 or gray[8:25, 115:141].std() < 26:
        return None
    tier = _tier(corner[8:25, 115:141])
    if not tier:
        return None
    if tier in ("大师", "猎杀者"):
        # These emblems show a numeric rating or leaderboard position.
        if gray[32:38, 112:144].std() < 20:
            return None
        return tier, None
    if gray[30:35, [123, 133]].mean() > 65 or gray[30:36, 124:133].max() < 120:
        return None
    return tier, _division(gray)


def rank_label(clip, frames):
    if clip["game"] != "apex" or (clip.get("rank") and "rank" not in clip.get("vision", {})):
        return None
    visible, votes, indices = [], [], []
    for i, frame in enumerate(frames):
        badge = read_badge(frame)
        if badge and not any(np.array_equal(frame, other) for other in visible):
            visible.append(frame)
            votes.append(badge)
            indices.append(i)
    if not votes:
        return None
    tier, count = Counter(t for t, _ in votes).most_common(1)[0]
    if count <= len(votes) / 2:
        return None
    divisions = Counter(div for t, div in votes if t == tier and div)
    value = tier
    if len(divisions) == 1 and max(divisions.values()) >= max(2, count * .6):
        value += " " + next(iter(divisions))
    certain = count >= 2 and count == len(votes) and len(divisions) <= 1
    if tier not in ("大师", "猎杀者") and not divisions:
        certain = False
    index = next(i for i, (t, d) in zip(indices, votes) if t == tier and (value == tier or value.endswith(" " + (d or ""))))
    return {"value": value, "score": .96 if certain else .75, "auto": certain, "sampleIndex": index,
            "reason": f"{count} 帧右上角段位徽章与排位积分栏相符"}
