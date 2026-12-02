# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent Version 1 fixture mapper; accepts an already authored bitstream.

This test-side mapper uses polynomial division and has no Barry decoder or
writer dependency. It does not interpret unsupported or GS1 message modes.
"""
from __future__ import annotations


def _mul(x: int, y: int, field: int) -> int:
    product = 0
    while y:
        if y & 1:
            product ^= x
        y >>= 1
        x <<= 1
        if x >= 1 << (field.bit_length() - 1):
            x ^= field
    return product


def _parity(words: list[int], count: int, field: int) -> list[int]:
    """Divide the left-shifted message by ∏(x − αⁱ), i = 1..count."""
    generator, root = [1], 1
    for _ in range(count):
        root = _mul(root, 2, field)
        generator = [1] + [coefficient ^ _mul(previous, root, field)
                           for coefficient, previous in zip(generator[1:] + [0], generator)]
    remainder = words + [0] * count
    for index in range(len(words)):
        leading = remainder[index]
        for offset, coefficient in enumerate(generator[1:], 1):
            remainder[index + offset] ^= _mul(leading, coefficient, field)
    return remainder[-count:]


def numeric_bits(digits: str) -> str:
    # Zint 4896136bdbebb1a0908a5cc419513efa5bf4bf70: backend/hanxin.c
    # hx_calculate_binary ('n'): indicator 1, groups of three in ten bits,
    # terminal 1021/1022/1023 tells the final group's original decimal width.
    if not digits or not digits.isascii() or not digits.isdecimal():
        raise ValueError("expected ASCII decimal digits")
    return ("0001" + "".join(f"{int(digits[i:i + 3]):010b}" for i in range(0, len(digits), 3))
            + f"{1021 + (len(digits) - 1) % 3:010b}")


def map_v1(bits: str, *, level: int, mask: int,
           alternating_tail: bool = False) -> tuple[tuple[int, ...], ...]:
    """Construct the Version 1 matrix from raw message bits and physical options."""
    # BWIPP 3f2f6f316c6647411614caf34ce2893725f553eb: src/hanxin.ps.src
    # hanxin.metrics, version 1. One 25-word block at each level, size 23.
    if type(level) is not int or not 1 <= level <= 4 or type(mask) is not int or not 0 <= mask <= 3:
        raise ValueError("invalid Version 1 level or mask")
    check_count = 4 * level
    size, capacity = 23, (25 - check_count) * 8
    if len(bits) > capacity or set(bits) - {"0", "1"}:
        raise ValueError("invalid Version 1 input bits or capacity")
    padded = bits.ljust(capacity, "0")
    words = [int(padded[i:i + 8], 2) for i in range(0, capacity, 8)]
    # Zint 4896136: backend/hanxin.c hx_add_ecc (GF(256) polynomial,
    # first root 1), hx_make_picket_fence (gather every 13th word).
    block = words + _parity(words, check_count, 0x163)
    data = iter("".join(f"{block[i]:08b}" for lane in range(13) for i in range(lane, 25, 13)))

    matrix = [[0] * size for _ in range(size)]
    # Zint 4896136: backend/hanxin.c hx_place_finder* and hx_setup_grid.
    # The four 9×9 reserved corner squares contain 7×7 marks, white
    # separators and format information. Version 1 has no alignment marks.
    finder = ("1111111", "0000001", "1111101", "0000101", "1110101", "1110101", "1110101")
    for top, left, pattern in ((0, 0, tuple(row[::-1] for row in finder)),
                               (0, 16, finder), (16, 0, finder), (16, 16, finder[::-1])):
        for y, row in enumerate(pattern, top):
            matrix[y][left:left + 7] = map(int, row)
    for y, row in enumerate(matrix, 1):
        for x in range(1, size + 1):
            if min(y, size + 1 - y) <= 9 and min(x, size + 1 - x) <= 9:
                continue
            # Zint 4896136: backend/hanxin.c hx_apply_bitmask, with one-based
            # coordinates. The unused remainder bits are initially zero.
            parity = (1, x + y, (x + y) % 3 + x % 3,
                      y % x + x % y + x % 3 + y % 3)[mask]
            row[x - 1] = int(next(data, "0")) ^ int(parity % 2 == 0)

    # Zint 4896136: backend/hanxin.c hx_set_function_info (GF(16), first
    # root 1, positions and zero tail). BWIPP 3f2f6f3: hanxin.ps.src funbits
    # demonstrates the alternating unprotected tail.
    header = [1, 5, (level - 1) * 4 + mask]  # 21 is the version-1 structural value.
    fmt = "".join(f"{nibble:04b}" for nibble in header + _parity(header, 4, 0x13))
    fmt += "010101" if alternating_tail else "000000"
    path = ([(8, x) for x in range(9)] + [(y, 8) for y in range(7, -1, -1)]
            + [(y, 14) for y in range(9)] + [(8, x) for x in range(15, 23)])
    for (y, x), bit in zip(path, fmt, strict=True):
        matrix[y][x] = matrix[size - 1 - y][size - 1 - x] = int(bit)
    return tuple(map(tuple, matrix))
