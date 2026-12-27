"""Locate gameplay and normalize only analysis frames to a 960x540 HUD.

Black matting and pixel aspect ratio are different problems. A 4:3 file
can contain either stretched widescreen gameplay or a native HUD with the
same size icons anchored to narrower edges. Compare visible HUD landmarks
instead of assuming a particular game configuration from the container.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np


FIT_FILTER = ("scale=960:540:force_original_aspect_ratio=decrease:flags=bilinear,"
              "pad=960:540:(ow-iw)/2:(oh-ih)/2:color=black")


_LUMA_8 = {"yuv420p", "yuvj420p", "nv12", "yuv422p", "yuv444p"}
_LUMA_SHIFT = {
    "yuv420p10le": 2, "yuv422p10le": 2, "yuv444p10le": 2,
    "yuv420p12le": 4, "yuv422p12le": 4, "yuv444p12le": 4,
    "p010le": 8, "p016le": 8, "yuv420p16le": 8,
}


def luma_plane(frame, region=None):
    """Expose 8-bit HUD intensities, reducing high-depth HEVC/AV1 only as needed."""
    fmt = frame.format.name
    shift = _LUMA_SHIFT.get(fmt)
    if not shift and fmt not in _LUMA_8:
        return None
    plane = frame.planes[0]
    stride = plane.line_size // 2 if shift else plane.line_size
    y = np.frombuffer(plane, "<u2" if shift else np.uint8, count=frame.height * stride)
    y = y.reshape(frame.height, stride)[:, :frame.width]
    if region:
        x0, y0, x1, y1 = region
        y = y[y0:y1, x0:x1]
    if shift:
        # Avoid a full-size uint16 temporary, particularly on 4K recordings.
        return np.right_shift(y, shift, out=np.empty(y.shape, np.uint8), casting="unsafe")
    return y


def _extent(lines):
    # Check sparse columns across each line, retaining single-pixel precision
    # at a border. A black frame or a shadow on one side isn't a letterbox.
    # Ignore corner watermarks superimposed by the recorder over black bars.
    border = lines.shape[1]//6
    samples = lines[:, border:lines.shape[1]-border:max(1, lines.shape[1] // 80)]
    high, low = samples.max(axis=1), samples.min(axis=1)
    content = np.flatnonzero((high > 23) | (high - low > 9))
    n = len(lines)
    if not len(content):
        return 0, n
    first, last = int(content[0]), int(content[-1]) + 1
    if min(first, n-last) < max(3, n//100) or last-first < .14*n:
        return 0, n
    if abs(first - (n-last)) > max(5, n//40):
        return 0, n
    return first, last


def active_rect(luma):
    """Return a half-open content rectangle, including nested pillar/letterboxing."""
    h, w = luma.shape
    top, bottom = _extent(luma)
    left, right = _extent(luma[top:bottom].T)
    ratio = (right-left) / (bottom-top)
    if not .35 <= ratio <= 3.8:
        return 0, 0, w, h
    return left, top, right, bottom


@dataclass(frozen=True)
class Layout:
    rect: tuple
    width: int = 960
    inset: bool = False
    damage: tuple | None = field(default=None, compare=False)

    def right_region(self, x0, y0, x1, y1):
        """Map an upper-right 1920x1080 reference box to original luma pixels."""
        left, top, right, bottom = self.rect
        sx, sy = (right-left)/(2*self.width), (bottom-top)/1080
        edge = right - (self.width - 960)*sx if self.inset else right
        return (round(edge-(1920-x0)*sx), round(top+y0*sy),
                round(edge-(1920-x1)*sx), round(top+y1*sy))


def _project(base, width, inset, game, source=None):
    if width == 960:
        return base
    if source is None:
        source = base
    natural = cv2.resize(source, (width, 540), interpolation=cv2.INTER_LINEAR)
    if inset:
        offset = (width-960)//2
        return natural[:, offset:offset+960]
    result = base.copy()
    # Preserve action in the middle. Reposition just the anchored HUDs:
    # Apex panels hug the corners, Siege's scoreboard and compass straddle
    # the center while notifications sit on the right.
    if game == "r6":
        m = width//2
        result[:115, 245:715] = natural[:115, m-235:m+235]
        result[202:455, 370:590] = natural[202:455, m-110:m+110]
        result[156:335, 590:] = natural[156:335, -370:]
    else:
        for rows in (slice(0, 192), slice(410, 540)):
            result[rows, :265] = natural[rows, :265]
            result[rows, -265:] = natural[rows, -265:]
    return result


def _apex(frame):
    # Prefer an actual recognized badge or weapon over incidental bright rows.
    from apexrank import read_badge
    from weaponvision import _weapon
    badge = read_badge(frame)
    value = 5 * int(badge is not None) + 4 * int(_weapon(frame) is not None)
    if not badge:
        # The recorder may obscure the RP rule while leaving the emblem and
        # division visible. This is only a position cue, never a rank guess.
        icon = cv2.cvtColor(frame[:50, 900:], cv2.COLOR_BGR2GRAY).astype(np.float32)
        if (icon[8:25, 15:41].std() > 43 and icon[29:36, 23:34].std() > 36
                and icon[36:48, 11:45].mean() < 93):
            difference = min(np.abs(icon[6:26, x-12:x] - icon[6:26, x:x+12][:, ::-1]).mean()
                             for x in (27, 28, 29))
            value += 4 * int(difference < 31)
    bar = frame[512:519, 84:214].min(axis=2)
    lit = (bar[1:5].mean(axis=0) > 175) & (bar[[0, 6]].mean(axis=0) < 139)
    if lit[6:15].all() and not lit[:3].any():
        value += 2 + 2 * int(lit[119] and not lit[125])
    # The horizontal RP rule remains visible when the badge is too small
    # to read. Avoid treating a generic bright sky as a HUD.
    rule = frame[49, 911:945].mean() - frame[47, 911:945].mean()
    return value + int(rule > 30)


def _siege(frame):
    # Blue-vs-red scoreboard. Look for the highlighted operator's slot
    # and the two vertical steps at the ends of the match timer.
    blue = frame[79:82, 375:391].mean((0, 1))
    value = 2 * int(blue[0] > 110 and blue[0] - blue[2] > 36)
    top = frame[55:57, 376:391].mean((0, 1))
    value += 2 * int(top.min() > 108 and top.max() - top.min() < 35)
    # A white cap on the player's own slot, darker on *both* sides,
    # distinguishes the player from their immediate neighbor on a 4:3 HUD.
    cap = frame[54:57, 357:411].min(axis=2).mean(axis=0)
    value += 5 * int(cap[16:37].mean() - max(cap[:11].mean(), cap[42:].mean()) > 55)
    for x in (371, 396, 453, 508):
        a = frame[55:79, x-2:x].mean((0, 1))
        b = frame[55:79, x+1:x+3].mean((0, 1))
        value += int(abs(a-b).mean() > 31)
    return value


class HudNormalizer:
    """One instance per recording. Freeze a reliable layout to avoid jitter."""

    def __init__(self, game, profile=None):
        self.game = game
        self.profile = profile
        self.layout = None
        self._hits = 0
        self._shape = None
        self._rect = None

    def _choose(self, base, rect, source):
        if self._hits >= 3 and self.layout.rect == rect:
            return _project(base, self.layout.width, self.layout.inset, self.game, source)
        left, top, right, bottom = rect
        width = round(270*(right-left)/(bottom-top))*2
        measure = _siege if self.game == "r6" else _apex
        score = measure(base)
        layout = Layout(rect)
        result = base
        threshold = 7 if self.game == "r6" else 4
        if 600 <= width <= 2048 and abs(width-960) > 8:
            options = [(width, False)]
            if width > 960:
                options.append((width, True))
        elif abs(width-960) <= 8 and score < threshold:
            # True 4:3 gameplay can already be stretched to a 16:9 output
            # by a recorder. Require positive evidence for this override.
            options = [(720, False), (864, False)]
        else:
            options = []
        for w, inset in options:
            candidate = _project(base, w, inset, self.game, source)
            strength = measure(candidate)
            if strength >= threshold and strength >= score + 2:
                score, layout, result = strength, Layout(rect, w, inset), candidate
        if score >= threshold:
            self._hits = self._hits + 1 if self.layout == layout else 1
        elif self._hits and self.layout.rect == rect:
            # A brief menu/flash does not change the underlying geometry.
            return _project(base, self.layout.width, self.layout.inset, self.game, source)
        else:
            self._hits = 0
            # Without reliable landmarks (e.g. a map or loading screen),
            # start from the visible picture, not a guessed 16:9 stretch.
            # Keep looking on later frames so a strong HUD can override it.
            if score == 0 and 600 <= width <= 2048 and abs(width-960) > 8:
                layout = Layout(rect, width)
                result = _project(base, width, False, self.game, source)
        self.layout = layout
        return result

    def normalize(self, image):
        """Accept a PyAV frame or BGR array; never modify the input."""
        if isinstance(image, np.ndarray):
            h, w = image.shape[:2]
        else:
            h, w = image.height, image.width
        if self._shape != (w, h):
            self._shape = (w, h)
            self._hits = 0
        if self._hits < 3:
            luma = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if isinstance(image, np.ndarray) else luma_plane(image)
            self._rect = active_rect(luma) if luma is not None else (0, 0, w, h)
        left, top, right, bottom = self._rect
        source = None
        if not isinstance(image, np.ndarray) and self._rect == (0, 0, w, h):
            # Retain the existing, single-pass 16:9 conversion bit-for-bit.
            base = image.reformat(width=960, height=540, format="bgr24",
                                  interpolation="BILINEAR").to_ndarray()
        else:
            if not isinstance(image, np.ndarray):
                image = image.to_ndarray(format="bgr24")
            source = base = image[top:bottom, left:right]
            if base.shape[:2] != (540, 960):
                base = cv2.resize(base, (960, 540), interpolation=cv2.INTER_LINEAR)
        canvas = self._choose(base, self._rect, source)
        if self.profile:
            from calibration import calibrated
            canvas, self.layout = calibrated(self.game, self.layout, image, canvas, self.profile)
        return canvas
