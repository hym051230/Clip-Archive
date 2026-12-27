"""Save a local annual recap without accepting file names or image metadata."""

import base64
import binascii
from itertools import count
import os
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile

import cv2
import numpy as np


_PREFIX = "data:image/png;base64,"
_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_INVALID = "年度回顾图片无效。"
_SAVE_ERROR = "无法保存年度回顾，请检查磁盘空间和目录权限。"
_MAX_LENGTH = 4 * 1024 * 1024
_WIDTH, _HEIGHT = 1080, 1440


def _pixels(value):
    if not isinstance(value, str) or len(value) > _MAX_LENGTH or not value.startswith(_PREFIX):
        raise ValueError(_INVALID)
    try:
        data = base64.b64decode(value[len(_PREFIX):], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(_INVALID) from None
    if not data.startswith(_SIGNATURE):
        raise ValueError(_INVALID)

    # Browser canvases produce 8-bit, non-interlaced RGB or RGBA. Check
    # dimensions before decoding, and keep ancillary chunks out of the codec.
    image = bytearray(_SIGNATURE)
    pos = len(_SIGNATURE)
    seen_data = False
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + length + 12
        if end > len(data) or binascii.crc32(data[pos+4:end-4]) != struct.unpack_from(">I", data, end-4)[0]:
            raise ValueError(_INVALID)
        if pos == len(_SIGNATURE):
            if kind != b"IHDR" or length != 13:
                raise ValueError(_INVALID)
            w, h, depth, mode, comp, filt, interlace = struct.unpack_from(">IIBBBBB", data, pos+8)
            if (w, h, depth) != (_WIDTH, _HEIGHT, 8) or mode not in (2, 6) or comp or filt or interlace:
                raise ValueError(_INVALID)
        elif kind == b"IDAT":
            seen_data = seen_data or length > 0
        elif kind == b"IEND":
            if length or end != len(data) or not seen_data:
                raise ValueError(_INVALID)
            image.extend(data[pos:end])
            break
        elif kind[0] & 32 and kind not in (b"acTL", b"fcTL", b"fdAT"):
            pos = end
            continue
        else:
            raise ValueError(_INVALID)
        image.extend(data[pos:end])
        pos = end
    else:
        raise ValueError(_INVALID)
    try:
        pixels = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error:
        raise ValueError(_INVALID) from None
    if pixels is None or pixels.shape[:2] != (_HEIGHT, _WIDTH):
        raise ValueError(_INVALID)
    if pixels.shape[2] == 4 and not np.all(pixels[:, :, 3] == 255):
        raise ValueError(_INVALID)
    return pixels[:, :, :3]


def _publish(directory, year, encoded):
    directory.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=directory, prefix=".recap-", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(encoded)
        for number in count(1):
            suffix = "" if number == 1 else f" ({number})"
            target = directory / f"Clip Archive-{year}{suffix}.png"
            try:
                if os.name == "nt":
                    temporary.rename(target)
                else:
                    os.link(temporary, target)
                return target.name
            except FileExistsError:
                continue
    finally:
        temporary.unlink(missing_ok=True)


def save_report(exports: Path, body: dict) -> dict:
    if not isinstance(body, dict) or set(body) != {"year", "png"}:
        raise ValueError(_INVALID)
    year = body["year"]
    if type(year) is not int or not 1000 <= year <= 9999:
        raise ValueError(_INVALID)
    pixels = _pixels(body["png"])
    try:
        ok, encoded = cv2.imencode(".png", pixels, [cv2.IMWRITE_PNG_COMPRESSION, 3])
        if not ok:
            raise ValueError(_SAVE_ERROR)
        return {"name": _publish(exports, year, encoded.tobytes())}
    except (OSError, cv2.error):
        raise ValueError(_SAVE_ERROR) from None
