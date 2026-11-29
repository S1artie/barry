# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
#
# Literal matrices from libzint backend/tests/test_dotcode.c:
# Copyright (C) 2019-2025 Robin Stuart <rstuart114@gmail.com>
# Character patterns and placement facts from libzint backend/dotcode.c:
# Copyright (C) 2017-2025 Robin Stuart <rstuart114@gmail.com>
# Both sources are from libzint 2.15.0, pin 4896136bdbebb1a0908a5cc419513efa5bf4bf70:
# https://github.com/zint/zint/tree/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright
#    notice, this list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright
#    notice, this list of conditions and the following disclaimer in the
#    documentation and/or other materials provided with the distribution.
# 3. Neither the name of the project nor the names of its contributors
#    may be used to endorse or promote products derived from this software
#    without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
# ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
# OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
# HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
# LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
# OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
# SUCH DAMAGE.

"""Source-only DotCode matrices and correction witnesses; no writer or reader calls."""
from __future__ import annotations

from itertools import combinations
from typing import Iterator

Matrix = tuple[tuple[int, ...], ...]
PublishedCase = tuple[str, Matrix, bytes, bool, int]
CorrectionCase = tuple[str, Matrix, bytes, bool, int, int | None]


def _matrix(rows: str) -> Matrix:
    return tuple(tuple(map(int, row)) for row in rows.split())


# test_encode items 7–14: arithmetic masks 0–3, unprimed (Fig. 7A) and primed
# (Fig. 7B). In Fig. 7A mask 0 the entire bottom row is intentionally blank.
_FIG7A = (
    _matrix("""
        1010101010100
        0000010001010
        0000101000101
        0101000000000
        0000101010100
        0100010101000
        1000001000001
        0101000101010
        1000100010001
        0000000000000
    """),
    _matrix("""
        1010001000101
        0000000100010
        0000100000001
        0101010001000
        1000101000000
        0101010101010
        1000101000101
        0100010101010
        0000000010001
        0001000001000
    """),
    _matrix("""
        1010001010100
        0001000000000
        1000100010101
        0100000101000
        0000101000100
        0100010000010
        1000101010001
        0101010001000
        1000100010101
        0001000100000
    """),
    _matrix("""
        1010001000100
        0001000001010
        1000001000000
        0101000100010
        1000101010100
        0101010000010
        1000100000000
        0100000101000
        1000001010001
        0101010101010
    """),
)

_FIG7B = (
    _matrix("""
        1010101010101
        0000010001010
        0000101000101
        0101000000000
        0000101010100
        0100010101000
        1000001000001
        0101000101010
        1000100010001
        0100000000010
    """),
    _matrix("""
        1010001000101
        0000000100010
        0000100000001
        0101010001000
        1000101000000
        0101010101010
        1000101000101
        0100010101010
        1000000010001
        0101000001010
    """),
    _matrix("""
        1010001010101
        0001000000000
        1000100010101
        0100000101000
        0000101000100
        0100010000010
        1000101010001
        0101010001000
        1000100010101
        0101000100010
    """),
    _matrix("""
        1010001000101
        0001000001010
        1000001000000
        0101000100010
        1000101010100
        0101010000010
        1000100000000
        0100000101000
        1000001010001
        0101010101010
    """),
)

# test_encode items 2–5: Fig. 5 and Fig. 6, forced masks 0–3.
_FIG6 = (
    _matrix("""
        10101000100010000000001
        01000101010001010000000
        00100010001000101000100
        01010001010000000101010
        00001000100010100010101
        00000101010101010000010
        00100010101000000010001
        00010100000101000100010
        00001000001000001010101
        01010101010001000001010
        10100000100010001000101
        01000100000100010101000
        10000010000010100010001
        00010000010100010101010
        10101000001000101010001
        01000001010101010000010
    """),
    _matrix("""
        10000000001010001000101
        01010101000100000101000
        00100010000000100000001
        01010001000001000001000
        10101010100000001010101
        00000100010100000100010
        00000000001010101010001
        00010001010001000001000
        00101010101000001010001
        01000100000001010000000
        10101000101000101000001
        00010101000100010101010
        10001000001010100000101
        01010001010001000001010
        10000010101010100010101
        01000101000101010101010
    """),
    _matrix("""
        10100000101010100010001
        01000101000100000000010
        10101010001010000010000
        01010100010000010101010
        00001000101000001000101
        00000000000001010000010
        00100010101010101000001
        00010101010100010000000
        00001000100010101010001
        01000000010101010101000
        10100010100000101000101
        00000000000101000001010
        10000010000010100010101
        01010100010100010001010
        10101010000000001010001
        01010101000001000101010
    """),
    _matrix("""
        10000000100000001010101
        01010001010100010001000
        10001000001010101010100
        01010101000101010000010
        10101010001000000010101
        00000100000100010101000
        00001000101010101000101
        00000001010000000101010
        00100010000000000000001
        01010100010101010101010
        10000000101010100010001
        01010101000001010000010
        10101010100000001000001
        01000001010001000001010
        10001000001010001000001
        01010100000101000100010
    """),
)

# Item 16 (Fig. 8 top-left) and item 32 (GS1 Fig. 5.1-8): odd row count
# exercises the horizontal fold, absent from the even-row Figs. 5–7.
_FIG8 = _matrix("""
    1010101010001000100010100010101000001000
    0000010101000100010100010000010001000001
    1010001000001000001000101010001000101000
    0001010101000000010100010001000001010001
    1010100010001010000010001010000000101010
    0001010001010001000100000001010100010001
    1000100010001000100010100010001010001000
""")
_GS1_FIG5 = _matrix("""
    10000010101000100010101010001000000010100000100000
    01000101000101010100000100010000010001000001010101
    00001010001000101000101000100010001010100000000010
    01000001000100000101010101010001000001000101000001
    10001000001010100010001010100000100010100010000010
    00010001010000000100010101000100010001010001000101
    10001000001010101000001000100010100010100000101010
""")

# Exact scanner bytes from the recipes, not display/HRI. AI 17 is fixed length
# and AI 10 is terminal, so there is no separator between them or at the end.
_FIG6_PAYLOAD = b"1707062010ABC123456"
_FIG7_PAYLOAD = b"2741"  # Ordinary numeric data, not GS1.

# Items 6 and 15 in the upstream tests use automatic selection. Their matrices
# are byte-for-byte identical to the named variants referenced here. `mask`
# always means the 0–3 arithmetic mask, not the writer's 0–7 choice.
PUBLISHED: tuple[PublishedCase, ...] = (
    *((f"dotcode-fig7a-mask{mask}", matrix, _FIG7_PAYLOAD, False, mask)
      for mask, matrix in enumerate(_FIG7A)),
    *((f"dotcode-fig7b-mask{mask}", matrix, _FIG7_PAYLOAD, False, mask)
      for mask, matrix in enumerate(_FIG7B)),
    ("dotcode-fig5-fig6-mask0", _FIG6[0], _FIG6_PAYLOAD, True, 0),
    *((f"dotcode-fig6-mask{mask}", _FIG6[mask], _FIG6_PAYLOAD, True, mask)
      for mask in range(1, 4)),
    ("dotcode-fig6-auto", _FIG6[1], _FIG6_PAYLOAD, True, 1),
    ("dotcode-fig7b-auto", _FIG7B[2], _FIG7_PAYLOAD, False, 2),
    ("dotcode-fig8-horizontal", _FIG8, b"0100012345678905", True, 1),
    ("dotcode-gs1-fig5-1-8", _GS1_FIG5, _FIG6_PAYLOAD, True, 1),
)

# test_encode item 31: a 37×94 matrix with 194 words including the mask,
# divided into two 97-word blocks (64 systematic and 33 parity words each).
_MULTI = _matrix("""
    1000001010000000100010000010101010101000001000100000001010101000001000001000101010001000101010
    0101010000000101000001010001010001010100010001000001000000010101010000000101010100010001010100
    0010101000100010000010101010000000101010000010101000001000100010100000100010100010001000101000
    0000000100010101000001010000010000010101010100010100000100000101000100010001000001010001010001
    0010100000100010101000001000101010000010001000001010100000101000101010000010001000101010100010
    0100000101010001010001000101000001000100000101010001000101000100010100000100010100010001010100
    1010000000100010100000101010000010101000001000001010001010000010001010100000101010100000100000
    0001010100000101000001000000010001010100000101000100010101000001000101000100010000010101010001
    1010001010001010000000100000101010100000100010101000000010100010001010100010000010100010001010
    0001000100010100010001010000000101010100010000010100000100000101010100010000010100010001000001
    1000001010001010100010000010001000100010100010100010000010001000101010100000101000001000101010
    0101000001000101000100000001010001010101010001000001000000010001010100010101010000010100000001
    0000100000001010100010101000000010001010001010000000101010001000101010001000101000100000100010
    0000000100000100000101010101000000010101010001000100010001000101010001000100010000010100010101
    0010101000001010001000101000000000101010001010000010101010000010001000100000001010101010001010
    0100010001010100010000010100010001010100010000010001000100000100010101000101000100000101010001
    1000001000100010101010101000000010001000001010000010101010000010101010000000100010001000101000
    0000010000010101010000010101000000010101000001000101000100010001000101010001000100010000010100
    1000001000101010000010001000001000101010100000100000001010001010101000000010001010101010001000
    0100010001010001000100010000010100000100010100010100010001000001010100010101000100000101000101
    1010000000101000100000001000101010100010000000101010101010000010101000000010100010001000100010
    0100000101010000010100010001010100010000010101000100000100000101000001010100010000000101010001
    1000001000001010001010001000101000001000101010000010101000100010100000101000100000001000101010
    0101010100010001010101000000010101010000010100000100010100010001000100000100010001010100010100
    1000100000101000000010100010101000001010100010100000100000101010000010101000100000001010000000
    0001000001000101000101010000010001000100000101010001000100010100000101000101000100000101010001
    0000000010001000101000100000100000101010101000000010101010001000100010001000101010001000100010
    0101010100010000000100010101010001010100000001010101000001000001000001010100000101010001010101
    1000100010101000100000101010001000101010000010001010001010001010000010100010100010000000100000
    0000010101010000010101000000010101000001000101000100010001000101010001000100010000010100010000
    1000101010000010001000001000101010100000100000001010001010101000000010001010101010001000000010
    0100000101000001010001010000000100010100010100010001000001010100010101000100000101000101010000
    0000001010001000100010100010000010101000100010001000101000001000100000101000100010100010001010
    0101010000010100010000010100000101010100000101000001000000010101000101000101010000000101010101
    1000001010001010001000101000001000101010000010101000100010100000101000100000001000101010100000
    0001000101010100000001010101000001010000010001010001000100010000010001000101010001010001000001
    0010001000001010101000000010101000101000001000001010100000101010001000000010100000001010101000
""")

# dc_dot_patterns in the pinned writer: legal nine-bit patterns, indexed by word.
_PATTERNS = (
    0x155, 0x0ab, 0x0ad, 0x0b5, 0x0d5, 0x156, 0x15a, 0x16a, 0x1aa, 0x0ae,
    0x0b6, 0x0ba, 0x0d6, 0x0da, 0x0ea, 0x12b, 0x12d, 0x135, 0x14b, 0x14d,
    0x153, 0x159, 0x165, 0x169, 0x195, 0x1a5, 0x1a9, 0x057, 0x05b, 0x05d,
    0x06b, 0x06d, 0x075, 0x097, 0x09b, 0x09d, 0x0a7, 0x0b3, 0x0b9, 0x0cb,
    0x0cd, 0x0d3, 0x0d9, 0x0e5, 0x0e9, 0x12e, 0x136, 0x13a, 0x14e, 0x15c,
    0x166, 0x16c, 0x172, 0x174, 0x196, 0x19a, 0x1a6, 0x1ac, 0x1b2, 0x1b4,
    0x1ca, 0x1d2, 0x1d4, 0x05e, 0x06e, 0x076, 0x07a, 0x09e, 0x0bc, 0x0ce,
    0x0dc, 0x0e6, 0x0ec, 0x0f2, 0x0f4, 0x117, 0x11b, 0x11d, 0x127, 0x133,
    0x139, 0x147, 0x163, 0x171, 0x18b, 0x18d, 0x193, 0x199, 0x1a3, 0x1b1,
    0x1c5, 0x1c9, 0x1d1, 0x02f, 0x037, 0x03b, 0x03d, 0x04f, 0x067, 0x073,
    0x079, 0x08f, 0x0c7, 0x0e3, 0x0f1, 0x11e, 0x13c, 0x178, 0x18e, 0x19c,
    0x1b8, 0x1c6, 0x1cc,
)
_PATTERN_TO_WORD = {pattern: word for word, pattern in enumerate(_PATTERNS)}
_FIELD = 113
_ROOT = 3


def _fold_sites(rows: int, columns: int) -> tuple[tuple[int, int], ...]:
    """Map transmitted bit indices to the writer's row/column sites."""
    if rows & 1:
        corners = (
            (0, columns - 2), (rows - 1, columns - 2),
            (1, columns - 1), (rows - 2, columns - 1), (0, 0), (rows - 1, 0),
        )
        walk = ((r, c) for r in reversed(range(rows)) for c in range(columns))
    else:
        corners = (
            (rows - 2, columns - 1), (rows - 2, 0),
            (rows - 1, columns - 2), (rows - 1, 1), (0, columns - 1), (0, 0),
        )
        walk = ((r, c) for c in range(columns) for r in range(rows))
    return tuple(site for site in walk if not (sum(site) & 1) and site not in corners) + corners


def _bits_value(bits: tuple[int, ...]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | bit
    return value


def _word_stream(bits: tuple[int, ...]) -> tuple[int | None, ...]:
    # The two correction sources happen to have no fill. Other examples are
    # literal only; do not treat this helper as a general DotCode sampler.
    if (len(bits) - 2) % 9:
        raise ValueError("DotCode correction witness no longer has an exact word stream")
    return (_bits_value(bits[:2]),) + tuple(
        _PATTERN_TO_WORD.get(_bits_value(bits[i:i + 9])) for i in range(2, len(bits), 9)
    )


def _syndromes(words: tuple[int | None, ...], count: int) -> tuple[int, ...]:
    # Evaluate the descending-coefficient polynomial at 3^1 … 3^count
    # in GF(113). For a damaged stream, replace erasures by zero placeholders.
    return tuple(
        sum((word or 0) * pow(_ROOT, root * (len(words) - 1 - pos), _FIELD)
            for pos, word in enumerate(words)) % _FIELD
        for root in range(1, count + 1)
    )


def _check_pristine(matrix: Matrix, systematic: int, blocks: int) -> None:
    bits = tuple(matrix[r][c] for r, c in _fold_sites(len(matrix), len(matrix[0])))
    words = _word_stream(bits)
    length = len(words)
    # The mask is systematic but does not increase the check count.
    max_block = _FIELD - 1
    if (None in words or length != systematic + 3 + (systematic - 1) // 2
            or (length + max_block - 1) // max_block != blocks):
        raise ValueError("DotCode correction witness has an unexpected layout")
    for start in range(blocks):
        block = words[start::blocks]
        checks = len(block) - len(words[start:systematic:blocks])
        if any(_syndromes(block, checks)):
            raise ValueError("DotCode correction witness source has invalid parity")


def _substitute(matrix: Matrix, replacements: tuple[tuple[int, int, int], ...]) -> Matrix:
    """Replace (index, original, replacement) words without regenerating parity."""
    sites = _fold_sites(len(matrix), len(matrix[0]))
    changed = [list(row) for row in matrix]
    for index, original, replacement in replacements:
        start = 2 + 9 * (index - 1)  # Index 0 is the two-bit mask, not a nine-bit word.
        word_sites = sites[start:start + 9]
        before = _bits_value(tuple(matrix[r][c] for r, c in word_sites))
        if (index < 1 or len(word_sites) != 9 or before != _PATTERNS[original]
                or original == replacement):
            raise ValueError("DotCode correction witness substitution does not match the source")
        for shift, (row, column) in zip(range(8, -1, -1), word_sites, strict=True):
            changed[row][column] = (_PATTERNS[replacement] >> shift) & 1
    return tuple(tuple(row) for row in changed)


def _lattice_views(matrix: Matrix) -> Iterator[Matrix]:
    # Include reflections as well as rotations, as long as all printed dots
    # are still on eligible sites. This is stronger than checking only the
    # intended orientation (or its equivalent folded transposition).
    for view in (matrix, tuple(row[::-1] for row in matrix)):
        for _ in range(4):
            if all(not bit or not ((r + c) & 1)
                   for r, row in enumerate(view) for c, bit in enumerate(row)):
                yield view
            view = tuple(zip(*reversed(view), strict=True))


def _possibly_in_radius(words: tuple[int | None, ...], checks: int) -> bool:
    """Necessary syndrome constraints for guessed error/erasure supports."""
    erasures = tuple(pos for pos, word in enumerate(words) if word is None)
    observed = tuple(pos for pos, word in enumerate(words) if word is not None)
    syndromes = _syndromes(words, checks)
    for errors in range((checks - len(erasures)) // 2 + 1):
        for guessed in combinations(observed, errors):
            # If corrections e_j are supported only at these positions, their
            # syndromes have form S_k = sum_j(e_j * X_j^k). Consequently every
            # full window of S must satisfy the recurrence from the roots X_j.
            locator = (1,)  # Ascending coefficients of product(z - X_j).
            for pos in erasures + guessed:
                x = pow(_ROOT, len(words) - 1 - pos, _FIELD)
                locator = tuple((a - x * b) % _FIELD
                                for a, b in zip((0, *locator), (*locator, 0), strict=True))
            if all(sum(a * b for a, b in zip(locator, syndromes[k:])) % _FIELD == 0
                   for k in range(checks + 1 - len(locator))):
                return True
    return False


def _certify_negative(matrix: Matrix) -> None:
    # The 65 sites carry two mask bits and seven complete characters: three
    # data words and four parity words. Try every error support with 2e+s <= 4,
    # where s is the number of off-pattern words in that orientation. No
    # candidate may pass even before constraining the corrected mask or payload.
    for view in _lattice_views(matrix):
        bits = tuple(view[r][c] for r, c in _fold_sites(len(view), len(view[0])))
        if len(bits) != 65 or all(bits[-6:]):
            raise ValueError("DotCode negative certificate requires 65 sites and unprimed corners")
        if _possibly_in_radius(_word_stream(bits), 4):
            raise ValueError("DotCode negative witness is not certified outside the radius")


def single_word_witnesses() -> tuple[CorrectionCase, ...]:
    """Return a one-error positive and a certified no-payload negative.

    Each tuple extends PUBLISHED's fields with the exact corrected word count;
    None marks no decoded payload (bytes are then empty).
    """
    matrix = _FIG7A[2]
    _check_pristine(matrix, systematic=4, blocks=1)
    positive = _substitute(matrix, ((2, 34, 35),))
    # All three replacements are independently legal symbol characters.
    # In the intended fold the damaged syndrome is (12, 8, 77, 65).
    negative = _substitute(matrix, ((2, 34, 35), (3, 55, 56), (4, 86, 87)))
    _certify_negative(negative)
    return (
        ("dotcode-one-word", positive, _FIG7_PAYLOAD, False, 2, 1),
        ("dotcode-beyond-radius", negative, b"", False, 2, None),
    )


def multi_block_witness() -> CorrectionCase:
    """Return a published two-block matrix with one error in each interleave."""
    _check_pristine(_MULTI, systematic=128, blocks=2)
    # The check words begin at index 128, so these first two changes hit one
    # parity symbol in each block without changing data or corner priming.
    matrix = _substitute(_MULTI, ((128, 102, 103), (129, 11, 12)))
    payload = b"abcdefghijklmnopqrstuvwxyz" * 4 + b"ABCDEFGHIJKLMNOPQRS"
    return "dotcode-two-interleaves", matrix, payload, False, 2, 2
