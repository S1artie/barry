# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent functional Aztec witnesses; not ordinary quality denominator inputs."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from PIL import Image

from barry.geometry import canonical_corners
from . import _aztec, _qr, _scenes, _zint

TEXT = b"BARRY42"
BINARY = b"\x00\xffA\x00"
FULL32 = BINARY * 192


def symbols():
    """Return byte/control and mode witnesses using the pinned writer."""
    return {
        "compact-text": _aztec.encode(TEXT, compact=True, layers=1),
        "compact-binary": _aztec.encode(BINARY, compact=True, layers=1),
        "utf8": _aztec.encode(b"\xc3\xa9", compact=True, layers=1, eci=26),
        "segmented-eci": _aztec.encode(None, compact=True, layers=4,
                                       segments=((b"\xe9", 3), (b"\xc3\xb1", 26), (b"X", 3))),
        "gs1": _aztec.encode(b"[10]LOT[21]SER", compact=True, layers=4, gs1=True),
        "literal-gs": _aztec.encode(b"\x1dLOT", compact=True, layers=2),
        "append": _aztec.encode(TEXT, compact=True, layers=4, append=(1, 4, b"ID42")),
        "reader-compact": _aztec.encode(TEXT, compact=True, layers=1, reader_initialization=True),
        "reader-full": _aztec.encode(TEXT, compact=False, layers=1, reader_initialization=True),
        "full-32": _aztec.encode(FULL32, compact=False, layers=32),
        **{f"full-{layers}": _aztec.encode(TEXT, compact=False, layers=layers)
           for layers in (1, 2, 3, 8, 9, 22, 23)},
        **{f"compact-{layers}": _aztec.encode(TEXT, compact=True, layers=layers)
           for layers in (2, 3, 4)},
    }


# Compact-1 scan order in physical module coordinates, excluding the two leading
# alignment bits. Literal reference codewords come from the authenticated writer.
_COMPACT_DATA = tuple((x, y) for side in range(4) for i in range(13) for k in range(2)
                      for x, y in (((k, i), (i, 14-k), (14-k, 14-i), (14-i, k))[side],))[2:]
TEXT_WORDS = (6, 10, 28, 61, 30, 25, 15, 53, 33, 41, 45, 12, 4, 10, 12, 53, 22)


def compact_words(matrix):
    bits = tuple(matrix[y][x] for x, y in _COMPACT_DATA)
    return tuple(sum(b << (5 - j) for j, b in enumerate(bits[i:i+6]))
                 for i in range(0, len(bits), 6))


def _mul(a, b):
    out = 0
    while b:
        if b & 1:
            out ^= a
        a <<= 1
        if a & 64:
            a ^= 0x43
        b >>= 1
    return out


def _with_parity(data):
    """Small independent systematic polynomial-divider encoder, not a decoder."""
    polynomial, root = [1], 1
    for _ in range(17 - len(data)):
        root = _mul(root, 2)
        grown = polynomial + [0]
        for i, value in enumerate(polynomial):
            grown[i + 1] ^= _mul(value, root)
        polynomial = grown
    remainder = list(data) + [0] * (17 - len(data))
    for i in range(len(data)):
        factor = remainder[i]
        for j, value in enumerate(polynomial):
            remainder[i + j] ^= _mul(factor, value)
    return (*data, *remainder[len(data):])


def damaged_symbols(text):
    """Change payload words only; finder, orientation and mode remain identical."""
    def changed(words):
        grid = [list(row) for row in text.matrix]
        for i, (x, y) in enumerate(_COMPACT_DATA):
            grid[y][x] = (words[i // 6] >> (5 - i % 6)) & 1
        return replace(text, matrix=tuple(map(tuple, grid)))

    def flipped(count):
        return changed(tuple(word ^ (32 if i < count else 0) for i, word in enumerate(TEXT_WORDS)))

    assert compact_words(text.matrix) == TEXT_WORDS == _with_parity(TEXT_WORDS[:7])
    return {
        "one-error": flipped(1),
        "at-radius": flipped(5),
        "beyond-radius": flipped(6),
        "invalid-stuffing-zero": changed(_with_parity((0, *TEXT_WORDS[1:7]))),
        "invalid-stuffing-one": changed(_with_parity((63, *TEXT_WORDS[1:7]))),
        "truncated-binary": changed(_with_parity((62, 62, 21, 21, 21, 21, 21))),
        "reserved-flag": changed(_with_parity((1, 1, 56, 21, 21, 21, 21))),
    }


def rune():
    return _zint.encode(b"42", symbology=128)


def concentric_art():
    return tuple(tuple(int(max(abs(x - 7), abs(y - 7)) <= 4 and
                               max(abs(x - 7), abs(y - 7)) % 2 == 0)
                       for x in range(15)) for y in range(15))


def raster(matrix, pitch=None):
    """Integer high-contrast module raster; the one-module margin is not body truth."""
    pitch = pitch if pitch is not None else (4 if len(matrix) > 100 else 8)
    side = len(matrix) * pitch
    image = Image.new("L", (side + 2 * pitch, side + 2 * pitch), 255)
    with Image.fromarray(255 - np.asarray(matrix, dtype=np.uint8) * np.uint8(255)) as modules:
        with modules.resize((side, side), Image.Resampling.NEAREST) as pixels:
            image.paste(pixels, (pitch, pitch))
    hi = side + pitch
    return image, (pitch, pitch, hi, pitch, hi, hi, pitch, hi)


def product_symbols():
    """Explicit product witnesses, separate from the ordinary random cohort."""
    encoded = symbols()
    for filename, role, key in (
        ("aztec-full-binary.gray", "long-binary", "full-32"),
        ("aztec-binary.gray", "binary", "compact-binary"),
        ("aztec-compact.gray", "compact", "compact-2"),
        ("aztec-full.gray", "full", "full-1"),
        ("aztec-utf8.gray", "utf8", "utf8"),
        ("aztec-segmented-eci.gray", "segmented-eci", "segmented-eci"),
        ("aztec-gs1.gray", "gs1", "gs1"),
        ("aztec-append.gray", "append", "append"),
        ("aztec-reader-full.gray", "reader-init", "reader-full"),
    ):
        yield filename, role, encoded[key]


def _paint(matrix, corners, frame, *, pitch=8, invert=False):
    """Project logical module cells without a white border into the requested body quad."""
    side = len(matrix) * pitch
    forward = _scenes._homography((0, 0, side, 0, side, side, 0, side), corners)
    inverse = np.linalg.inv(forward)
    coefficients = (inverse / inverse[2, 2]).ravel()[:8]
    modules = np.asarray(matrix, dtype=np.uint8) * np.uint8(255)
    if not invert:
        modules = 255 - modules
    with Image.fromarray(modules).resize((side, side), Image.Resampling.NEAREST) as pixels:
        with pixels.transform(frame.size, Image.Transform.PERSPECTIVE, coefficients,
                              Image.Resampling.BICUBIC) as projected:
            with Image.new("L", (side, side), 255) as mask:
                with mask.transform(frame.size, Image.Transform.PERSPECTIVE, coefficients) as coverage:
                    frame.paste(projected, mask=coverage)
    return tuple(canonical_corners(corners))


def scenes(encoded):
    """Yield bounded grayscale canvases and ordered full-body truth for real consumers."""
    first = encoded["compact-text"].matrix
    second = encoded["compact-binary"].matrix
    straight = (16, 16, 136, 16, 136, 136, 16, 136)
    corners = tuple(zip(straight[::2], straight[1::2]))
    for turn in range(4):
        quad = tuple(v for pair in corners[turn:] + corners[:turn] for v in pair)
        image = Image.new("L", (152, 152), 255)
        yield f"turn-{turn}", image, (_paint(first, quad, image),)
    for name, quad, matrix, invert in (
        ("inverted", straight, second, True),
        ("mirrored", (136, 16, 16, 16, 16, 136, 136, 136), second, False),
        ("perspective", (21, 31, 130, 12, 143, 133, 16, 120), first, False),
    ):
        image = Image.new("L", (152, 152), 0 if invert else 255)
        yield name, image, (_paint(matrix, quad, image, invert=invert),)
    right = (168, 22, 288, 22, 288, 142, 168, 142)
    for name, other in (("two-identical", first), ("mixed-qr", _qr.encode("BARRY QR").matrix)):
        image = Image.new("L", (304, 158), 255)
        yield name, image, (_paint(first, straight, image), _paint(other, right, image))
