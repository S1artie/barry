# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent square Micro QR construction with the pinned Zint writer."""
from __future__ import annotations

import random
from typing import TYPE_CHECKING

from . import _zint

if TYPE_CHECKING:
    from ._qr import MatrixBarcode

SUBTYPE = "MICRO_QR"
COVERAGE_VERSION = 1

# ISO/IEC 18004:2015 Micro symbol numbers in BCH format order. Capacities
# are characters in one segment (numeric, alphanumeric, byte, Kanji).
_FORMAT_CLASSES = (
    (1, "DETECTION_ONLY", (5,)),
    (2, "L", (10, 6)),
    (2, "M", (8, 5)),
    (3, "L", (23, 14, 9, 6)),
    (3, "M", (18, 11, 7, 4)),
    (4, "L", (35, 21, 15, 9)),
    (4, "M", (30, 18, 13, 8)),
    (4, "Q", (21, 13, 9, 5)),
)
_LEVELS = {"DETECTION_ONLY": 1, "L": 1, "M": 2, "Q": 3}
_LEGAL_CLASSES = frozenset((version, error) for version, error, _ in _FORMAT_CLASSES)

# Use disjoint alphabets so native auto-segmentation exercises the intended
# modes. Kanji are selected from the double-byte Shift JIS repertoire.
_ALPHABETS = {
    "numeric": "0123456789",
    "alphanumeric": "ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:",
    "byte": "abcdefghijklmnopqrstuvwxyz!?_#=@",
    "kanji": "日本東京大阪都山川海春夏秋冬雨雪",
}
_MODES = tuple(_ALPHABETS)


def format_metadata(matrix) -> tuple[int, str, int]:
    """Return the exact (version, level, mask) of an unmodified body matrix."""
    size = len(matrix)
    if size not in (11, 13, 15, 17) or any(len(row) != size for row in matrix):
        raise ValueError("invalid Micro QR dimensions")
    if any(type(cell) is not int or cell not in (0, 1) for row in matrix for cell in row):
        raise ValueError("invalid Micro QR module")

    # Low bits read down column 8, then the high bits read left across row 8.
    word = sum(matrix[y][8] << (y - 1) for y in range(1, 9))
    word |= sum(matrix[8][x] << (15 - x) for x in range(1, 8))
    unmasked = word ^ 0x4445
    remainder = unmasked
    for shift in range(4, -1, -1):
        if remainder & (1 << (shift + 10)):
            remainder ^= 0x537 << shift
    if remainder:
        raise ValueError("invalid Micro QR format BCH word")

    version, error, _ = _FORMAT_CLASSES[unmasked >> 12]
    if size != 9 + 2 * version:
        raise ValueError("Micro QR format version disagrees with dimensions")
    return version, error, (unmasked >> 10) & 3


def encode(value: str, *, version: int, error: str, mask: int,
           encoding: str = "ascii") -> MatrixBarcode:
    """Encode exact text bytes once; do not accept a native change of form."""
    from ._qr import MatrixBarcode

    if type(value) is not str or not value:
        raise ValueError("Micro QR payload must be nonempty text")
    if type(version) is not int or type(error) is not str or (version, error) not in _LEGAL_CLASSES:
        raise ValueError("invalid Micro QR version/error combination")
    if type(mask) is not int or not 0 <= mask <= 3:
        raise ValueError("Micro QR mask must be an integer in 0..3")
    if type(encoding) is not str or encoding not in ("ascii", "shift_jis"):
        raise ValueError("invalid Micro QR encoding")
    try:
        payload = value.encode(encoding, errors="strict")
    except UnicodeError as exc:
        raise ValueError("invalid Micro QR text encoding") from exc

    # Zint calls its M1 option L, but the observed format class is detection-only.
    # ZINT_FULL_MULTIBYTE (200) enables Kanji compression for raw Shift JIS.
    multibyte = 200 if encoding == "shift_jis" else 0
    try:
        matrix = _zint.encode(payload, symbology=97, option_1=_LEVELS[error],
                              option_2=version, option_3=((mask + 1) << 8) | multibyte)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    if format_metadata(matrix) != (version, error, mask):
        raise ValueError("Micro QR writer changed requested construction parameters")
    return MatrixBarcode("QR_CODE", value, matrix, version, error, mask,
                         encoding, payload, False, subtype=SUBTYPE)


def coverage(index: int) -> dict:
    """Rotate through all eight format classes, crossing each with every mask."""
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    group, class_id = divmod(index, len(_FORMAT_CLASSES))
    mode_cycle, mask = divmod(group, 4)
    version, error, capacities = _FORMAT_CLASSES[class_id]
    # Stagger modes within the first pass, then give every class/mask its
    # entire legal mode set over the first four passes (128 fixtures).
    mode = (class_id + mask + mode_cycle) % len(capacities)
    return {"policy_version": COVERAGE_VERSION, "version": version, "error": error,
            "mask": mask, "payload_role": _MODES[mode], "length_bin": [1, capacities[mode]]}


def scheduled(index: int, content_seed: int) -> MatrixBarcode:
    """Generate deterministic, capacity-feasible Micro input and its module bank."""
    plan = coverage(index)
    if type(content_seed) is not int:
        raise ValueError("content_seed must be an integer")
    rng = random.Random(f"qr-micro-payload-v{COVERAGE_VERSION}:{content_seed}")
    length = rng.randint(*plan["length_bin"])
    role = plan["payload_role"]
    value = "".join(rng.choice(_ALPHABETS[role]) for _ in range(length))
    return encode(value, version=plan["version"], error=plan["error"], mask=plan["mask"],
                  encoding="shift_jis" if role == "kanji" else "ascii")
