# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Developer-only Han Xin recipes and independent full-body truth."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import random

from . import _zint

SYMBOLOGY = "HAN_XIN"
PRODUCER = 18
COVERAGE_VERSION = 1

# Pinned Zint 4896136bdbebb1a0908a5cc419513efa5bf4bf70: backend/zint.h
# BARCODE_HANXIN and ZINT_FULL_MULTIBYTE; backend/output.c out_quiet_zones.
_ZINT_ID = 116
_FULL_MULTIBYTE = 200
QUIET_MODULES = 3


@dataclass(frozen=True, slots=True)
class HanXinTruth:
    version: int
    level: int
    mask: int
    eci_controls: tuple[tuple[int, int], ...]
    gs1: bool = False


@dataclass(frozen=True, slots=True)
class HanXinBarcode:
    payload_bytes: bytes
    value: str | None
    encoding: str | None
    matrix: tuple[tuple[int, ...], ...]
    han_xin_info: HanXinTruth
    inverted: bool
    full_multibyte: bool
    symbology: str = SYMBOLOGY


def _physical_prefix(matrix, size):
    # Zint 4896136: backend/hanxin.c hx_set_function_info, first twelve
    # version/level/mask bits and their redundant copy. Read printed modules,
    # not the native object's input options (which alone do not prove output).
    coordinates = [(8, i) for i in range(9)] + [(8 - i, 8) for i in (1, 2, 3)]
    prefix = 0
    for y, x in coordinates:
        bit = matrix[y][x]
        if bit != matrix[size - 1 - y][size - 1 - x]:
            raise ValueError("Zint Han Xin structural prefixes disagree")
        prefix = (prefix << 1) | bit
    return (prefix >> 4) - 20, ((prefix >> 2) & 3) + 1, prefix & 3


def encode(payload: bytes, *, version: int, level: int, mask: int, inverted: bool = False,
           eci: int | None = None, full_multibyte: bool = False) -> HanXinBarcode:
    """Encode exact DATA_MODE bytes and require the requested physical tuple."""
    if (type(version) is not int or not 1 <= version <= 84
            or type(level) is not int or not 1 <= level <= 4
            or type(mask) is not int or not 0 <= mask <= 3
            or type(inverted) is not bool or type(full_multibyte) is not bool
            or (eci is not None and (type(eci) is not int or not 1 <= eci <= 999999))):
        raise ValueError("invalid Han Xin writer options")
    # Zint 4896136: backend/hanxin.c hanxin, DATA_MODE keeps octets; user
    # mask is pattern + 1 in option_3's high byte. Explicit level suppresses
    # automatic ECC promotion; version determines the 2v+21 square grid.
    matrix = _zint.encode(payload, symbology=_ZINT_ID, option_1=level, option_2=version,
                          option_3=((mask + 1) << 8) | (_FULL_MULTIBYTE if full_multibyte else 0), eci=eci)
    size = 2 * version + 21
    if (len(matrix) != size or any(len(row) != size for row in matrix)
            or _physical_prefix(matrix, size) != (version, level, mask)):
        raise ValueError("Zint Han Xin writer did not honor requested geometry")
    # AIM ECI assignments 3 (ISO-8859-1), 26 (UTF-8), and 32 (GB18030).
    # Untagged binary is only projected if ASCII; full multibyte recipes
    # use known GB18030 characters, explicitly opting into Hanzi packing.
    codec = ({3: "iso-8859-1", 26: "utf-8", 32: "gb18030"}.get(eci) if eci is not None
             else "gb18030" if full_multibyte else "ascii")
    value = None
    if codec is not None:
        try:
            value = payload.decode(codec, errors="strict")
        except UnicodeDecodeError:
            codec = None
    return HanXinBarcode(payload, value, codec, matrix,
                         HanXinTruth(version, level, mask, () if eci is None else ((0, eci),)),
                         inverted, full_multibyte)


_PAYLOAD_CLASSES = ("numeric", "text", "binary", "utf8", "gb18030")


def coverage(index: int) -> dict:
    # Distribute every physical and payload stratum within each individual
    # camera slot, not just across the aggregate. Different cycle digits
    # avoid coupling mask, level, polarity, and version to one another.
    cycle, slot = divmod(index, 10)
    return {"version": (1, 3, 7, 12)[(cycle + slot) % 4],
            "level": 1 + (cycle // 4 + slot) % 4,
            "mask": (cycle // 16 + cycle % 4 + slot) % 4,
            "inverted": (cycle // 5 + slot) % 4 == 0,
            "payload_class": _PAYLOAD_CLASSES[(cycle + slot * 3) % 5]}


def scheduled(index: int, content_seed: int) -> HanXinBarcode:
    recipe = coverage(index)
    kind = recipe.pop("payload_class")
    rng = random.Random(content_seed)
    # Zint 4896136 `hx_data_codewords`: V1/L3 and L4 have 104 and 72 bits.
    # Size the token against `hx_calculate_binary` without assuming optimal
    # segmentation: text costs 6n+46 (two toggles), binary 8n+33, and ECI 26
    # with binary 8n+45. One Region 1 character plus eight digits fits 72 bits.
    n = 8
    if recipe["version"] == 1:
        if recipe["level"] == 4:
            n = {"text": 4, "binary": 4, "utf8": 3}.get(kind, 8)
        elif recipe["level"] == 3 and kind == "utf8":
            n = 7
    token = f"{rng.randrange(10**n):0{n}d}"
    eci, multibyte = None, False
    if kind == "numeric":
        payload = ("00" + token + str(index % 10)).encode("ascii")
    elif kind == "text":
        payload = ("Hx" + token + "-z").encode("ascii")
    elif kind == "binary":
        payload = b"\x00\xff" + token.encode("ascii")
    elif kind == "utf8":
        payload, eci = ("é" + token).encode("utf-8"), 26
    else:
        payload, multibyte = bytes.fromhex("baba") + token.encode("ascii"), True  # 汉 + digits
    return encode(payload, **recipe, eci=eci, full_multibyte=multibyte)


def byte_truth(encoded: HanXinBarcode) -> dict:
    info = encoded.han_xin_info
    return {"payload_bytes_hex": encoded.payload_bytes.hex(), "byte_length": len(encoded.payload_bytes),
            "encoding": encoded.encoding, "presentation_text": encoded.value,
            "han_xin_info": {"version": info.version, "level": info.level, "mask": info.mask,
                             "eci_controls": [list(pair) for pair in info.eci_controls], "gs1": info.gs1}}


def metadata(encoded: HanXinBarcode) -> dict:
    return {**byte_truth(encoded), "symbology": SYMBOLOGY,
            "inverted": encoded.inverted, "full_multibyte": encoded.full_multibyte,
            "modules_sha256": hashlib.sha256(bytes(bit for row in encoded.matrix for bit in row)).hexdigest()}


def label_geometry(encoded: HanXinBarcode, body_height: int, pitch: float = 3.0):
    """Return the projected source square, excluding all three quiet modules."""
    size = len(encoded.matrix)
    width = round((size + 2 * QUIET_MODULES) * pitch)
    pitch = width / (size + 2 * QUIET_MODULES)
    edge = QUIET_MODULES * pitch
    far = (QUIET_MODULES + size) * pitch
    return (edge, edge, far, edge, far, far, edge, far), {
        "pixels_per_module": pitch, "body_height": body_height, "supersampling": 8,
        "label_size": [width, width], "quiet_modules": [QUIET_MODULES, QUIET_MODULES],
        "inverted": encoded.inverted}
