# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Forward QR Model 1 construction from ISO/IEC 18004:2000 Annex M."""
from __future__ import annotations

from functools import lru_cache
import random


# Tables M.1, M.4 and M.5. Level order L/M/Q/H; (block count, data per block,
# parity per block). A short first codeword is still one GF(256) symbol.
_LEVELS = ("L", "M", "Q", "H")
_TOTAL = (26, 46, 72, 100, 134, 170, 212, 256, 306, 358, 416, 476, 542, 610)
_BLOCKS = (
    ((1, 19, 7), (1, 16, 10), (1, 13, 13), (1, 9, 17)),
    ((1, 36, 10), (1, 30, 16), (1, 24, 22), (1, 16, 30)),
    ((1, 57, 15), (1, 44, 28), (1, 36, 36), (1, 24, 48)),
    ((1, 80, 20), (1, 60, 40), (1, 50, 50), (1, 34, 66)),
    ((1, 108, 26), (1, 82, 52), (1, 68, 66), (2, 23, 44)),
    ((1, 136, 34), (2, 53, 32), (2, 43, 42), (2, 29, 56)),
    ((1, 170, 42), (2, 66, 40), (2, 54, 52), (3, 24, 46)),
    ((2, 104, 24), (2, 80, 48), (2, 64, 64), (3, 29, 56)),
    ((2, 123, 30), (2, 93, 60), (3, 52, 50), (3, 34, 68)),
    ((2, 145, 34), (2, 111, 68), (3, 61, 58), (4, 31, 58)),
    ((2, 168, 40), (4, 64, 40), (4, 52, 52), (5, 29, 54)),
    ((2, 192, 46), (4, 73, 46), (4, 61, 58), (5, 33, 62)),
    ((3, 144, 36), (4, 83, 52), (4, 69, 66), (6, 32, 58)),
    ((3, 163, 40), (4, 92, 60), (5, 62, 60), (6, 35, 66)),
)
_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_MODES = {"numeric": (1, 10, 12), "alphanumeric": (2, 9, 11),
          "byte": (4, 8, 16), "kanji": (8, 8, 10)}
_PADS = (0xEC, 0x11)


def _mul(first: int, second: int) -> int:
    value = 0
    while second:
        if second & 1:
            value ^= first
        second >>= 1
        first <<= 1
        if first & 0x100:
            first ^= 0x11D
    return value


@lru_cache(maxsize=None)
def _generator(degree: int) -> tuple[int, ...]:
    coeffs = [1]
    root = 1
    for _ in range(degree):
        coeffs.append(0)
        for i in range(len(coeffs) - 1, 0, -1):
            coeffs[i] ^= _mul(coeffs[i - 1], root)
        root = _mul(root, 2)
    return tuple(coeffs[1:])


def _parity(message: list[int], checks: int) -> list[int]:
    work = message + [0] * checks
    for i in range(len(message)):
        lead = work[i]
        if lead:
            for j, coef in enumerate(_generator(checks), 1):
                work[i + j] ^= _mul(coef, lead)
    return work[-checks:]


def _field(bits: list[int], value: int, width: int) -> None:
    if not 0 <= value < 1 << width:
        raise ValueError("Model 1 field exceeds its width")
    bits.extend(value >> i & 1 for i in range(width - 1, -1, -1))


def _segment(bits: list[int], mode: str, text: str, version: int) -> None:
    if mode not in _MODES or not text:
        raise ValueError("invalid Model 1 segment")
    tag, small_width, large_width = _MODES[mode]
    _field(bits, tag, 4)
    _field(bits, len(text), small_width if version < 10 else large_width)
    if mode == "numeric":
        if not text.isascii() or not text.isdecimal():
            raise ValueError("invalid Model 1 numeric content")
        for pos in range(0, len(text), 3):
            tail = text[pos:pos + 3]
            _field(bits, int(tail), (0, 4, 7, 10)[len(tail)])
    elif mode == "alphanumeric":
        values = [_ALNUM.index(char) for char in text]
        for pos in range(0, len(values) - 1, 2):
            _field(bits, values[pos] * 45 + values[pos + 1], 11)
        if len(values) % 2:
            _field(bits, values[-1], 6)
    elif mode == "byte":
        # JIS X 0201 permits ASCII/roman bytes and single-byte halfwidth Katakana.
        for char in text:
            value = char.encode("shift_jis")
            if len(value) != 1 or value[0] >= 0xDF + 1 or 0x80 <= value[0] < 0xA1:
                raise ValueError("invalid Model 1 JIS-8 byte")
            _field(bits, value[0], 8)
    else:
        for char in text:
            value = char.encode("shift_jis")
            point = int.from_bytes(value, "big")
            if 0x8140 <= point <= 0x9FFC:
                offset = point - 0x8140
            elif 0xE040 <= point <= 0xEBBF:
                offset = point - 0xC140
            else:
                raise ValueError("invalid Model 1 Kanji code point")
            _field(bits, (offset >> 8) * 192 + (offset & 255), 13)


def _mask(mask: int, x: int, y: int) -> bool:
    product = x * y
    return (not ((y + x) % 2), not (y % 2), not (x % 3), not ((y + x) % 3),
            not ((y // 2 + x // 3) % 2), not (product % 2 + product % 3),
            not ((product % 2 + product % 3) % 2),
            not (((x + y) % 2 + product % 3) % 2))[mask]


@lru_cache(maxsize=14)
def _layout(version: int):
    """Return static function modules and word rectangles in M.7 placement order."""
    n = 17 + 4 * version
    modules = [[-1] * n for _ in range(n)]
    for left, top in ((0, 0), (n - 7, 0), (0, n - 7)):
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                x, y = left + dx, top + dy
                if 0 <= x < n and 0 <= y < n:
                    modules[y][x] = int(max(abs(dx - 3), abs(dy - 3)) in (0, 1, 3))
    for pos in range(8, n - 8):
        modules[6][pos] = modules[pos][6] = int(pos % 2 == 0)

    first = ([(8, y) for y in range(6)] + [(8, 7), (8, 8), (7, 8)]
             + [(14 - bit, 8) for bit in range(9, 15)])
    second = ([(n - 1 - bit, 8) for bit in range(8)]
              + [(8, n - 15 + bit) for bit in range(8, 15)])
    for x, y in first + second:
        modules[y][x] = 0  # reserve for M.9
    modules[n - 8][8] = 1

    for dy in (0, 1):
        for dx in (0, 1):
            modules[n - 2 + dy][n - 2 + dx] = dx & dy
    for base in range(13 + 4 * (version % 2), n - 4, 8):
        for i in range(4):
            for edge in (0, 1):
                modules[base + i][n - 2 + edge] = edge
                modules[n - 2 + edge][base + i] = edge

    words = [(n - 2, n - 4, 2, 2)]
    words += [(x, y, 2, 4) for (x, start) in ((n - 2, n - 8), (n - 4, n - 4))
              for y in range(start, 8, -4) if modules[y][x] == -1]
    words += [(x, y, 4, 2) for x in range(n - 8, 8, -4)
              for y in (*range(n - 2, 6, -2), 4, 2, 0) if modules[y][x] == -1]
    words += [(x, y, 2, 4) for x in (7, 4, 2, 0) for y in range(n - 12, 8, -4)]
    if len(words) != _TOTAL[version - 1] or sum(row.count(-1) for row in modules) != 8 * len(words) - 4:
        raise ValueError("inconsistent Model 1 symbol capacity")
    return tuple(map(tuple, modules)), tuple(words), first, second


def matrix(segments: tuple[tuple[str, str], ...], *, version: int, error: str, mask: int,
           append: tuple[int, int, int] | None = None) -> tuple[tuple[int, ...], ...]:
    """Encode explicit segments and optional zero-based structured-append index/count/parity."""
    if type(version) is not int or not 1 <= version <= 14 or error not in _LEVELS:
        raise ValueError("invalid Model 1 version or level")
    if type(mask) is not int or not 0 <= mask <= 7 or not segments:
        raise ValueError("invalid Model 1 mask or segments")
    blocks, width, checks = _BLOCKS[version - 1][_LEVELS.index(error)]
    bits = []
    if append is not None:
        index, count, parity = append
        if not 0 <= index < count <= 16 or count < 2:
            raise ValueError("invalid Model 1 structured append")
        for value, size in ((3, 4), (index, 4), (count - 1, 4), (parity, 8)):
            _field(bits, value, size)
    for mode, text in segments:
        _segment(bits, mode, text, version)
    maximum = 8 * blocks * width - 4
    if len(bits) > maximum:
        raise ValueError("Model 1 segments exceed selected capacity")
    bits.extend([0] * min(4, maximum - len(bits)))
    bits.extend([0] * ((4 - len(bits)) % 8))
    data = []
    for start, count in [(0, 4), *((i, 8) for i in range(4, len(bits), 8))]:
        word = 0
        for bit in bits[start:start + count]:
            word = word * 2 + bit
        data.append(word)
    data.extend(_PADS[i % 2] for i in range(blocks * width - len(data)))
    stream = data.copy()
    for start in range(0, len(data), width):
        stream.extend(_parity(data[start:start + width], checks))
    stream.extend(_PADS[i % 2] for i in range(_TOTAL[version - 1] - len(stream)))

    fixed, words, first, second = _layout(version)
    modules = list(map(list, fixed))
    for word, (left, top, w, h) in zip(stream, words, strict=True):
        for dy in range(h):
            for dx in range(w):
                x, y = left + dx, top + dy
                if modules[y][x] != -1:
                    raise ValueError("overlapping Model 1 symbol layout")
                modules[y][x] = (word >> (w * dy + dx) & 1) ^ _mask(mask, x, y)
    data = ({"L": 1, "M": 0, "Q": 3, "H": 2}[error] << 3) | mask
    remainder = data << 10
    for bit in range(14, 9, -1):
        if remainder & (1 << bit):
            remainder ^= 0x537 << (bit - 10)
    word = ((data << 10) | remainder) ^ 0x2825
    for copy in (first, second):
        for i, (x, y) in enumerate(copy):
            modules[y][x] = word >> i & 1
    return tuple(map(tuple, modules))


def coverage(index: int) -> dict:
    """Cross the full version/level table, with changing masks, modes and utilization."""
    cycle, offset = divmod(index, 14)
    version, error = offset + 1, _LEVELS[cycle % 4]
    mode = ("numeric", "alphanumeric", "byte")[(index + cycle) % 3]
    blocks, data, _ = _BLOCKS[offset][cycle % 4]
    _, small_width, large_width = _MODES[mode]
    bits = 8 * blocks * data - 8 - (small_width if version < 10 else large_width)
    # Integer bounds are conservative by at most one short group, including 1-H.
    numerator, denominator = {"numeric": (3, 10), "alphanumeric": (2, 11), "byte": (1, 8)}[mode]
    maximum = bits * numerator // denominator
    return {"policy_version": 1, "version": version, "error": error,
            "mask": (index + cycle + index // 56) % 8, "payload_role": mode,
            "length_bin": [max(1, maximum // 5), max(1, 4 * maximum // 5)]}


def scheduled(index: int, content_seed: int):
    """Construct seed-bound ASCII truth at the scheduled Model 1 physical layout."""
    from ._qr import MatrixBarcode

    role = coverage(index)
    mode = role["payload_role"]
    alphabet = {"numeric": _ALNUM[:10], "alphanumeric": _ALNUM,
                "byte": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /:?=&._-"}[mode]
    rng = random.Random(content_seed)
    text = "".join(rng.choice(alphabet) for _ in range(rng.randint(*role["length_bin"])))
    version, error, mask = role["version"], role["error"], role["mask"]
    modules = matrix(((mode, text),), version=version, error=error, mask=mask)
    return MatrixBarcode("QR_CODE", text, modules, version, error, mask, "ascii", text.encode("ascii"),
                         False, subtype="MODEL_1", segmentation=mode)
