# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Named QR prints, with independent text, module damage and pixel-edge truth."""
from __future__ import annotations

from math import ceil, cos, radians, sin

import numpy as np
from PIL import Image, ImageOps

from . import _qr, _qr_micro, _qr_model1, _scenes


_MODEL1 = "MODEL_1"
_MODEL2 = "MODEL_2"
_MICRO = _qr_micro.SUBTYPE
_SYMBOLOGY = "QR_CODE"


def _symbol(subtype, text, version, error, mask, mode, *, encoding="ascii", append=None):
    segments = ((mode, text),) if isinstance(mode, str) else mode
    return {"subtype": subtype, "value": text, "version": version, "error": error, "mask": mask,
            "encoding": encoding, "segments": segments, "append": append,
            "scene": "plain", "mutation": None, "flip_modules": (),
            "decode": True, "localize": True, "corrected_codewords": 0}


def _change(symbol, *, scene="plain", mutation=None, flips=(), decode=True, localize=True,
            corrected_codewords=0):
    return {**symbol, "scene": scene, "mutation": mutation, "flip_modules": flips,
            "decode": decode, "localize": localize, "corrected_codewords": corrected_codewords}


def _truth(symbol):
    value, encoding = symbol["value"], symbol["encoding"]
    subtype, version, error, mask = (symbol[key] for key in ("subtype", "version", "error", "mask"))
    index, count, parity = symbol["append"] or (-1, 0, -1)
    info = {"subtype": subtype, "version": version, "error_correction": error, "mask": mask,
            "fnc1": 0, "application_indicator": -1, "sequence_index": index,
            "sequence_count": count, "sequence_parity": parity}
    if symbol["corrected_codewords"] is not None:
        info["corrected_codewords"] = symbol["corrected_codewords"]
    return {"symbology": _SYMBOLOGY, "value": value, "encoding": encoding,
            "payload_bytes_hex": value.encode(encoding).hex(), "eci": False,
            "qr_subtype": subtype, "qr_version": version, "qr_error": error, "qr_mask": mask,
            "qr_info": info}


def _case(name, *symbols):
    return {"case_id": "qr-" + name,
            "expected": {"symbology": _SYMBOLOGY,
                         "bodies": [_truth(symbol) if symbol["decode"] else None for symbol in symbols]},
            "construction": {"symbols": symbols},
            "mutations": [{"body": i, "kind": symbol["mutation"], "cells_xy": symbol["flip_modules"]}
                          for i, symbol in enumerate(symbols) if symbol["mutation"]],
            "geometry": {"gap_modules": 8, "rotation_degrees": 23,
                         "projective_label_corners": (0.18, 0.06, 1.10, 0.20, 0.96, 1.10, 0.05, 0.89)}}


def definitions():
    model1 = _symbol(_MODEL1, "12345", 1, "M", 2, "numeric")
    model2 = _symbol(_MODEL2, "12345", 1, "M", 2, "numeric")
    m1 = _symbol(_MICRO, "12345", 1, "DETECTION_ONLY", 0, "numeric")
    m2 = _symbol(_MICRO, "QR+42", 2, "M", 1, "alphanumeric")
    m3 = _symbol(_MICRO, "M3 SHORT+42", 3, "M", 2, "alphanumeric")
    m4_byte = _symbol(_MICRO, "m4-byte!", 4, "Q", 3, "byte")
    m4_kanji = _symbol(_MICRO, "日本語", 4, "Q", 2, "kanji", encoding="shift_jis")
    # V5-H has two sequential 23-data/44-parity blocks. The byte segment
    # crosses into the second data block; V9-H also exercises the 68-word ECC.
    multiblock = _symbol(_MODEL1, "model1/high: first block -> second", 5, "H", 4, "byte")
    high_parity = _symbol(_MODEL1, "Three data blocks share no correction state. " * 2,
                          9, "H", 6, "byte")
    large = _symbol(_MODEL1, "v14 remainder and extension patterns / " * 3 + "tail",
                    14, "H", 7, "byte")
    uncommon = _symbol(_MODEL1, "0123M1+$jis:ｶﾅ漢字", 4, "Q", 5,
                       (("numeric", "0123"), ("alphanumeric", "M1+$"),
                        ("byte", "jis:ｶﾅ"), ("kanji", "漢字")), encoding="shift_jis")
    # The unseen first fragment is APPEND-; XOR of the complete APPEND-TAIL is 0x33.
    append = _symbol(_MODEL1, "TAIL", 2, "M", 0, "alphanumeric", append=(1, 2, 0x33))

    # Flip stream bit 3 (MSB of the first triple: 123 becomes 635) while
    # retaining the original parity. In the second control flip only stream
    # bit 20, the first parity word's MSB, so all five data digits are intact.
    bad_data = _change(m1, mutation="detection-only-data-bit", flips=((9, 9),), decode=False)
    bad_parity = _change(m1, mutation="detection-only-parity-bit", flips=((8, 9),), decode=False)
    # 5 -> 6 in the three-bit count. Six digits need 23 bits, but M1 has 20.
    # This is a malformed payload, not an RS failure: for A3 DA D0 -> C3 DA D0
    # the two parity words change 6E C7 -> 74 BD (GF(256), roots 1 and 2).
    overcapacity = _change(m1, mutation="six-digits-with-valid-parity", decode=False,
                           flips=((9, 10), (10, 9), (7, 10), (6, 10), (6, 9),
                                  (3, 9), (4, 10), (3, 10), (2, 10), (2, 9)))
    # M2-M mask 1's format is 0x62A4. Flipping its four low bits produces
    # 0x62AB, at minimum distance 4 from every Micro format BCH word.
    format_cells = ((8, 1), (8, 2), (8, 3), (8, 4))
    rotated = _change(multiblock, scene="rotated", corrected_codewords=None)
    return (
        _case("model1-v1", model1),
        _case("model2-v1", model2),
        _case("model1-v5-multiblock", multiblock),
        # One flipped module in each of data words 1, 34 and 68 (zero-based):
        # the blocks need independent corrections, with no data interleave.
        _case("model1-v9-68-parity", _change(high_parity, mutation="one-bit-per-data-block",
                                            flips=((51, 45), (45, 19), (37, 45)), corrected_codewords=3)),
        _case("model1-v14", large),
        # V14-H has four remainder words; (0,9) is in the final one, word 609.
        _case("model1-v14-remainder", _change(large, mutation="last-remainder-word", flips=((0, 9),))),
        _case("model1-uncommon-modes", uncommon),
        _case("model1-structured-append", append),
        _case("micro-m1-12345", m1),
        _case("micro-m2-alphanumeric", m2),
        _case("micro-m3-short-nibble", m3),
        _case("micro-m4-byte", m4_byte),
        _case("micro-m4-kanji", m4_kanji),
        _case("micro-m1-data-error", bad_data),
        _case("micro-m1-parity-error", bad_parity),
        _case("micro-m1-overcapacity", overcapacity),
        _case("micro-m2-format-correctable", _change(m2, mutation="three-format-bits", flips=format_cells[:3])),
        _case("micro-m2-format-uncorrectable", _change(m2, mutation="four-format-bits",
                                                      flips=format_cells, decode=False)),
        # The lower-right module begins the M4 data stream: one data word,
        # not timing or format, is bad, well inside the reserved ECC margin.
        _case("micro-m4-data-correctable", _change(m4_byte, mutation="first-data-bit",
                                                   flips=((16, 16),), corrected_codewords=1)),
        _case("micro-lone-finder", _change(m1, mutation="finder-only", decode=False, localize=False)),
        _case("model1-rotated", rotated),
        _case("micro-projective", _change(m3, scene="projective", corrected_codewords=None)),
        _case("micro-inverted", _change(m4_byte, scene="inverted")),
        _case("micro-clipped-quiet", _change(m2, scene="clipped-quiet")),
        _case("same-payload-three-models", model1, model2, m1),
        _case("mixed-disjoint", bad_parity, model2, rotated, m4_kanji),
    )


def _micro_bits(matrix, mask, length):
    """Unmask just the prefix needed to verify the independently specified print."""
    side = len(matrix)
    count = word = 0
    for pair, right in enumerate(range(side - 1, 0, -2)):
        rows = range(side - 1, 0, -1) if pair % 2 == 0 else range(1, side)
        for y in rows:
            for x in (right, right - 1):
                if x <= 8 and y <= 8:
                    continue
                product = x * y
                odd = (y, y // 2 + x // 3, product % 2 + product % 3,
                       (x + y) % 2 + product % 3)[mask] % 2
                word = (word << 1) | (matrix[y][x] ^ (1 - odd))
                count += 1
                if count == length:
                    return word
    raise ValueError("Micro QR stream is shorter than the expected witness")


def _matrix(symbol):
    subtype, version, error, mask = (symbol[key] for key in ("subtype", "version", "error", "mask"))
    value, segments, encoding = (symbol[key] for key in ("value", "segments", "encoding"))
    if "".join(text for _, text in segments) != value:
        raise ValueError("QR named segments disagree with the expected text")
    if subtype == _MODEL1:
        matrix = _qr_model1.matrix(segments, version=version, error=error, mask=mask, append=symbol["append"])
    elif subtype in (_MODEL2, _MICRO):
        writer = _qr.encode if subtype == _MODEL2 else _qr_micro.encode
        encoded = writer(value, version=version, error=error, mask=mask, encoding=encoding)
        if encoded.subtype != subtype or encoded.payload_bytes != value.encode(encoding):
            raise ValueError("QR writer disagrees with the named subtype or input bytes")
        matrix = encoded.matrix
    else:
        raise ValueError("unknown named QR subtype")
    side = 9 + 2 * version if subtype == _MICRO else 17 + 4 * version
    if len(matrix) != side or any(len(row) != side for row in matrix):
        raise ValueError("QR writer disagrees with the named module dimensions")
    if subtype == _MICRO:
        mode = ("numeric", "alphanumeric", "byte", "kanji").index(segments[0][0])
        count_width = version + (2, 1, 1, 0)[mode]
        if _micro_bits(matrix, mask, version - 1 + count_width) != (mode << count_width) | len(value):
            raise ValueError("Micro QR writer changed the named leading segment")
        if version == 1 and _micro_bits(matrix, mask, 36) != 0xA3DAD6EC7:
            raise ValueError("Micro M1 witness disagrees with the 20 data bits and two parity words")
        # M3-M has 68 data bits. This segment uses 67, with the last three
        # bits of the final '2' (010) and one terminator bit in the short word.
        if version == 3 and _micro_bits(matrix, mask, 68) & 0xF != 0b0100:
            raise ValueError("Micro M3 witness does not put data in its short word")
    cells = np.array(matrix, dtype=np.uint8)
    for x, y in symbol["flip_modules"]:
        cells[y, x] ^= 1
    if symbol["mutation"] == "six-digits-with-valid-parity" and _micro_bits(cells.tolist(), mask, 36) != 0xC3DAD74BD:
        raise ValueError("Micro M1 over-capacity control altered the wrong modules")
    if symbol["mutation"] == "finder-only":
        cells[7:, :] = cells[:, 7:] = 0
    return cells


def _quad(left, top, right, bottom):
    return [left, top, right, top, right, bottom, left, bottom]


def _warp(label, body, scene, pitch, geometry):
    width, height = label.size
    source = _quad(0, 0, width, height)
    if scene == "rotated":
        angle = radians(geometry["rotation_degrees"])
        c, s = cos(angle), sin(angle)
        target = [v for x, y in zip(source[::2], source[1::2])
                  for v in (c*x - s*y + s*height + pitch, s*x + c*y + pitch)]
    else:
        target = [v * (width, height)[i % 2] for i, v in enumerate(geometry["projective_label_corners"])]
    forward = _scenes._homography(source, target)
    inverse = np.linalg.inv(forward)
    coeff = (inverse / inverse[2, 2]).ravel()[:8].tolist()
    size = (ceil(max(target[::2])) + pitch, ceil(max(target[1::2])) + pitch)
    with label:
        image = label.transform(size, Image.Transform.PERSPECTIVE, coeff, Image.Resampling.BICUBIC, fillcolor=255)
    # Both maps preserve winding and the first vertex remains the topmost.
    return image, list(_scenes._transform_points(forward, body))


def _label(symbol, pitch, geometry):
    cells = _matrix(symbol)
    pad = (2 if symbol["subtype"] == _MICRO else 4) * pitch
    side = len(cells) * pitch
    size = side + 2 * pad
    label = Image.new("L", (size, size), 255)
    with Image.fromarray((1 - cells) * 255) as modules:
        with modules.resize((side, side), Image.Resampling.NEAREST) as raster:
            label.paste(raster, (pad, pad))
    body = _quad(pad, pad, pad + side, pad + side)
    scene = symbol["scene"]
    if scene in ("rotated", "projective"):
        return _warp(label, body, scene, pitch, geometry)
    if scene == "inverted":
        with label:
            return ImageOps.invert(label), body
    if scene == "clipped-quiet":
        # Remove only quiet modules at the right and bottom, not the body.
        edge = pad + side + max(1, pitch // 2)
        with label:
            return label.crop((0, 0, edge, edge)), body
    if scene != "plain":
        raise ValueError("unknown named QR scene")
    return label, body


def _join(labels, gap):
    if len(labels) == 1:
        image, body = labels[0]
        return image, [body]
    height = max(label.height for label, _ in labels)
    width = sum(label.width for label, _ in labels) + gap * (len(labels) - 1)
    image = Image.new("L", (width, height), 255)
    bodies = []
    left = 0
    for label, body in labels:
        top = (height - label.height) // 2
        with label:
            image.paste(label, (left, top))
            bodies.append([v + (left, top)[i % 2] for i, v in enumerate(body)])
            left += label.width + gap
    return image, bodies


def frame(definition, renderer):
    """Return the raster and separate expected decoded, supplied and located bodies."""
    pitch = int(renderer["pixels_per_module"])
    geometry = definition["geometry"]
    symbols = definition["construction"]["symbols"]
    labels = [_label(symbol, pitch, geometry) for symbol in symbols]
    image, supplied = _join(labels, geometry["gap_modules"] * pitch)
    parts = [(expected, body) for expected, body in zip(definition["expected"]["bodies"], supplied, strict=True)
             if expected is not None]
    located = [(symbol["subtype"], body) for symbol, body in zip(symbols, supplied, strict=True) if symbol["localize"]]
    return image, parts, supplied, [body for _, body in located], {
        "qr_localization_subtypes": [subtype for subtype, _ in located]}
