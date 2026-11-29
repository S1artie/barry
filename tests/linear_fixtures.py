# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT AND Apache-2.0
# Copyright (c) 2026 Barry contributors
"""Independent run encoders for native pixel-level consumer regressions.

Scalar parser assertions now live in src/rust/src/linear/regression_tests.rs.
These encoders retain their original independently specified standard words;
no production reader, matching table, SDK or decoded result participates.

Code93 nine-bit masks/extended ASCII: transcribed from the standard table as
published in ZXing Code93Reader.java, zxing-3.5.3, Copyright 2010 ZXing authors.
Licensed under Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0 .
Distributed AS IS without warranties or conditions; see that license.
"""

# Independent CODE128 fixture facts and construction.
_code128_WORDS = {
    0: "212222", 1: "222122", 2: "222221", 11: "231212",
    12: "112232", 17: "123221", 25: "321122", 33: "111323",
    34: "131123", 35: "131321", 36: "112313", 41: "231311", 45: "113123",
    63: "111224", 64: "111422", 65: "121124", 66: "121421",
    67: "141122", 68: "141221", 74: "142211", 76: "221114",
    87: "421112", 91: "412121", 96: "114311", 97: "411113", 98: "411311",
    99: "113141", 100: "114131", 101: "311141", 102: "411131",
    103: "211412", 104: "211214", 105: "211232", 106: "2331112",
}

def code128_runs(start, data, *, scale=1.0, checksum=None):
    """Encode explicit codewords, preserving caller-selected control functions."""
    if checksum is None:
        checksum = (start + sum(i * word for i, word in enumerate(data, 1))) % 103
    words = [start, *data, checksum, 106]
    return [10.0 * scale, *[int(width) * scale for word in words for width in _code128_WORDS[word]],
            10.0 * scale]


# Independent CODE39 fixture facts and construction.
_code39_WORDS = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw",
    "3": "wnwwnnnnn", "4": "nnnwwnnnw", "5": "wnnwwnnnn",
    "6": "nnwwwnnnn", "7": "nnnwnnwnw", "8": "wnnwnnwnn",
    "9": "nnwwnnwnn", "A": "wnnnnwnnw", "B": "nnwnnwnnw",
    "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn",
    "F": "nnwnwwnnn", "G": "nnnnnwwnw", "H": "wnnnnwwnn",
    "I": "nnwnnwwnn", "J": "nnnnwwwnn", "K": "wnnnnnnww",
    "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww",
    "O": "wnnnwnnwn", "P": "nnwnwnnwn", "Q": "nnnnnnwww",
    "R": "wnnnnnwwn", "S": "nnwnnnwwn", "T": "nnnnwnwwn",
    "U": "wwnnnnnnw", "V": "nwwnnnnnw", "W": "wwwnnnnnn",
    "X": "nwnnwnnnw", "Y": "wwnnwnnnn", "Z": "nwwnwnnnn",
    "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn",
    "$": "nwnwnwnnn", "/": "nwnwnnnwn", "+": "nwnnnwnwn",
    "%": "nnnwnwnwn", "*": "nwnnwnwnn",
}

_code39_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"

def code39_runs(text, *, narrow=1.0, ratio=3.0, quiet=10.0, gap=1.0):
    runs = [quiet * narrow]
    for index, character in enumerate("*" + text + "*"):
        if index:
            runs.append(gap * narrow)
        runs.extend((ratio if element == "w" else 1.0) * narrow
                    for element in _code39_WORDS[character])
    runs.append(quiet * narrow)
    return runs

def code39_crossing_jitter_runs(text, *, narrow=1.0):
    """Shift physical crossings, conserving the neighboring shared run."""
    runs = code39_runs(text, narrow=narrow)
    # The retained #133 motion-blur failure exposes the same mechanism:
    # opposite errors around displaced crossings bias the independent-width
    # fit above ratio 3.2. These independent round offsets are <=.2 module;
    # they are neither copied pixels nor decoder-derived word patterns.
    offsets = (0.0, -0.2, -0.2, 0.0, 0.0, 0.0, 0.0, 0.1, 0.2, 0.2, 0.0)
    for character_index, character in enumerate(text):
        if character != "S":
            continue
        start = 11 + 10 * character_index
        for element in range(10):
            runs[start + element] += narrow * (offsets[element + 1] - offsets[element])
    return runs

def code39_join_bodies(first, second):
    """Share a single observed white quiet run between disjoint bodies."""
    return first[:-1] + [first[-1] + second[0]] + second[1:]


# Independent CODE93 fixture facts and construction.
_code93_BASIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"

_code93_BITS = (
    0x114, 0x148, 0x144, 0x142, 0x128, 0x124, 0x122, 0x150, 0x112, 0x10A,
    0x1A8, 0x1A4, 0x1A2, 0x194, 0x192, 0x18A, 0x168, 0x164, 0x162, 0x134,
    0x11A, 0x158, 0x14C, 0x146, 0x12C, 0x116, 0x1B4, 0x1B2, 0x1AC, 0x1A6,
    0x196, 0x19A, 0x16C, 0x166, 0x136, 0x13A, 0x12E, 0x1D4, 0x1D2, 0x1CA,
    0x16E, 0x176, 0x1AE, 0x126, 0x1DA, 0x1D6, 0x132, 0x15E,
)

def _code93_widths(word):
    bits = format(_code93_BITS[word], "09b")
    result = []
    previous = None
    for bit in bits:
        if bit != previous:
            result.append(1.0)
        else:
            result[-1] += 1.0
        previous = bit
    return result

def _code93_checksum(words, maximum):
    # Deliberately uses enumerate/modulo rather than the parser's running weight.
    return sum((offset % maximum + 1) * word
               for offset, word in enumerate(reversed(words))) % 47

def code93_runs(words, *, scale=1.0, c=None, k=None):
    """Encode raw words, including caller-selected dedicated shifts 43..46."""
    words = list(words)
    if c is None:
        c = _code93_checksum(words, 20)
    if k is None:
        k = _code93_checksum([*words, c], 15)
    return [10.0 * scale,
            *[width * scale for word in [47, *words, c, k, 47]
              for width in _code93_widths(word)],
            scale, 10.0 * scale]

def code93_ascii_words(text):
    """Independent standard full-ASCII encoder, not a reference decoder."""
    words = []
    for char in text:
        value = ord(char)
        if char in _code93_BASIC:
            words.append(_code93_BASIC.index(char))
            continue
        if value == 0:
            shift, letter = 44, "U"
        elif value <= 26:
            shift, letter = 43, chr(value + 64)
        elif value <= 31:
            shift, letter = 44, chr(value + 38)
        elif value <= 44:
            shift, letter = 45, chr(value + 32)
        elif value == 58:
            shift, letter = 45, "Z"
        elif value <= 63:
            shift, letter = 44, chr(value + 11)
        elif value == 64:
            shift, letter = 44, "V"
        elif value <= 95:
            shift, letter = 44, chr(value - 16)
        elif value == 96:
            shift, letter = 44, "W"
        elif value <= 122:
            shift, letter = 46, chr(value - 32)
        elif value <= 127:
            shift, letter = 44, chr(value - 43)
        else:
            raise ValueError("Code93 encodes ASCII only")
        words.extend((shift, _code93_BASIC.index(letter)))
    return words


# Independent ITF fixture facts and construction.
_itf_DIGITS = {
    "0": "NNWWN", "1": "WNNNW", "2": "NWNNW", "3": "WWNNN",
    "4": "NNWNW", "5": "WNWNN", "6": "NWWNN", "7": "NNNWW",
    "8": "WNNWN", "9": "NWNWN",
}

def itf_runs(text, *, scale=1.0, ratio=3.0, pair_scales=None, stop_ratio=None):
    """Independent numeric consumer: interleave bars and spaces, never pad."""
    if len(text) < 2 or len(text) % 2 or any(c not in _itf_DIGITS for c in text):
        raise ValueError("ITF requires an even number of ASCII digits")
    runs = [10.0 * scale, scale, scale, scale, scale]
    last_scale = scale
    for pair, offset in enumerate(range(0, len(text), 2)):
        local = scale if pair_scales is None else scale * pair_scales[pair]
        last_scale = local
        bars, spaces = _itf_DIGITS[text[offset]], _itf_DIGITS[text[offset + 1]]
        for bar, space in zip(bars, spaces):
            runs.append(local * (ratio if bar == "W" else 1.0))
            runs.append(local * (ratio if space == "W" else 1.0))
    if stop_ratio is None:
        stop_ratio = ratio
    runs.extend([last_scale * stop_ratio, last_scale, last_scale, 10.0 * last_scale])
    return runs

def itf_enclosing_suffix_runs(*, scale=1.0, quiet=10.0):
    """Literal 36/12 interleaving with a cleaner incidental 12 suffix."""
    # Pair 36 ends in four narrow runs preceded by a wide white data run.
    # That data can impersonate cropped quiet + NNNN before the real pair12.
    runs = [quiet, 1., 1., 1., 1.,
            3., 1., 3., 3., 1., 3., 1., 1., 1., 1.,
            3., 1., 1., 3., 1., 1., 1., 1., 3., 3.,
            3., 1., 1., quiet]
    # Opposite crossing displacements preserve the real guard's fitted
    # narrow scale and ink, but make its residual strictly worse than zero.
    runs[1] += .1
    runs[3] -= .1
    return [value * scale for value in runs]

def itf_gtin14(first_thirteen):
    if len(first_thirteen) != 13 or not first_thirteen.isascii() or not first_thirteen.isdigit():
        raise ValueError("thirteen ASCII digits required")
    check = (-sum(int(c) * (3 if i % 2 == 0 else 1)
                  for i, c in enumerate(first_thirteen))) % 10
    return first_thirteen + str(check)

