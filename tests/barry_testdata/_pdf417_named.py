# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Named PDF417 prints from the pinned developer writer, with independent byte and body truth."""
from __future__ import annotations

import numpy as np
from PIL import Image

from . import _pdf417, _zint

_SYMBOLOGY = "PDF417"
_TEXT = b"BARRY-417"
_START = tuple(map(int, "11111111010101000"))
_STOP = tuple(map(int, "111111101000101001"))

# Row-major 0/1-byte module fingerprints for ISO/IEC 24728:2006 Annex H.4
# (first and last segments) and Zint's Micro Test Alpha reader-init example.
# Derived from the codewords in pinned Zint backend/tests/test_pdf417.c and
# the cluster/RAP tables in backend/pdf417_tabs.h, not from a rendered print.
# The Annex debug dumps omit the 24th word; the zero GF(929) syndrome at root
# 3 fixes it to 97 and 669 respectively.
_MACRO_FIRST = "79f9b3432f1f8bb75e8f90bce4bfebc1ff197315de679da21fd7b7627f6ed436"
_MACRO_LAST = "fdfbf02d0b1103a4d6cf848bd77faee7d55a929588b532f1d157dcf5297ca20f"
_READER_ALPHA = "eb7148b2cada456974a7c718995f7b36fc85e262fce98399ca7393c7cbd8eb03"


def _subtype(variant):
    return "MICROPDF417" if variant == "micro" else "STANDARD"


def _print(variant, *, payload=_TEXT, encoding="ascii", eci=None, columns, rows=None,
           row_height, ecc=None, structapp=None, reader_initialization=False, matrix_sha256=None):
    writer = "_zint.encode" if matrix_sha256 is not None else "_pdf417.encode"
    recipe = {"writer": writer, "input_hex": payload.hex(), "variant": variant,
              "columns": columns, "row_height": row_height, "eci": eci}
    if variant != "micro":
        recipe.update(rows=rows, ecc=ecc)
    if matrix_sha256 is not None:
        recipe["matrix_sha256"] = matrix_sha256
    if reader_initialization:
        recipe["reader_initialization"] = True
    macro = None
    if structapp is not None:
        index, count, identifier = structapp
        recipe["structapp"] = [index, count, identifier]
        macro = {"segment_index": index - 1, "file_id": identifier, "last_segment": index == count,
                 "optional_fields": [923, 1, *divmod(100000 + count, 900)]}
    expected = {"symbology": _SYMBOLOGY, "pdf417_subtype": _subtype(variant), "variant": variant,
                "value": None if encoding is None else payload.decode(encoding),
                "payload_bytes_hex": payload.hex(), "encoding": encoding, "eci": eci,
                "columns": columns, "row_height": row_height, "ecc": ecc,
                "reader_initialization": reader_initialization, "macro_info": macro}
    if rows is not None:
        expected["rows"] = rows
    return recipe, expected


def _case(name, *prints, equal_width=False):
    recipes, objects = zip(*prints)
    expected = objects[0] if len(objects) == 1 else {"symbology": _SYMBOLOGY, "objects": list(objects)}
    return {"case_id": "pdf417-" + name, "expected": expected,
            "construction": {"prints": list(recipes)}, "mutations": [],
            "geometry": {"quiet_modules": 4, "gap_modules": 12, "stagger_modules": 8,
                         "equal_module_width": equal_width}}


def definitions():
    """Keep isolated prints and physically separate equal-payload selector controls."""
    # Both standard variants are 120X wide, but guards, data columns and row
    # heights differ. Matching their widths cannot identify both as one variant.
    full = _print("full", columns=3, rows=6, row_height=3, ecc=2)
    compact = _print("compact", columns=5, rows=6, row_height=4, ecc=2)
    micro = _print("micro", columns=2, row_height=2)
    return (
        _case("full-barry-417", full),
        _case("compact-barry-417", compact),
        _case("micro-barry-417", micro),
        _case("same-payload-neighbors", full, micro, compact),
        _case("equal-width-full-compact", full, compact, equal_width=True),
        _case("micro-controls", _print("micro", payload=b"\x00\t\n\x1d\x1e\x04\x00",
                                      columns=2, row_height=2)),
        _case("micro-binary", _print("micro", payload=b"\x00\xff\x80\x1d\xfe\x00", encoding=None,
                                    eci=899, columns=2, row_height=2)),
        _case("micro-latin1", _print("micro", payload=b"Caf\xe9", encoding="iso-8859-1",
                                    eci=3, columns=2, row_height=2)),
        _case("micro-utf8", _print("micro", payload="Caf\u00e9\u96ea".encode(), encoding="utf-8",
                                  eci=26, columns=3, row_height=2)),
        _case("micro-macro-first", _print("micro", payload=b"A", columns=4, rows=6, row_height=2,
                                         structapp=(1, 4, "017053"), matrix_sha256=_MACRO_FIRST)),
        _case("micro-macro-last", _print("micro", payload=b"A", columns=4, rows=6, row_height=2,
                                        structapp=(4, 4, "017053"), matrix_sha256=_MACRO_LAST)),
        _case("micro-reader-initialization", _print("micro", payload=b"A", columns=1, rows=11,
                                                   row_height=2, reader_initialization=True,
                                                   matrix_sha256=_READER_ALPHA)),
    )


def _variant(matrix):
    """Classify the verified module bank, not a shared nominal width or payload."""
    if all(row[:17] == _START for row in matrix):
        if all(row[-18:] == _STOP for row in matrix):
            return "full"
        if all(row[-2:] == (0, 1) for row in matrix):
            return "compact"
    elif len(matrix[0]) % 17 in (4, 14):  # Micro has the side and optional centre RAPs, not the PDF start/stop.
        return "micro"
    raise ValueError("unexpected terminal modules in named PDF417 print")


def _construct(recipe, expected):
    variant, columns = recipe["variant"], recipe["columns"]
    payload = bytes.fromhex(recipe["input_hex"])
    if recipe["writer"] == "_pdf417.encode":
        symbol = _pdf417.encode(payload, variant=variant, columns=columns, rows=recipe.get("rows"),
                                ecc=recipe.get("ecc"), row_height=recipe["row_height"],
                                eci=recipe["eci"], encoding=expected["encoding"])
        matrix = symbol.matrix
        if symbol.payload_bytes.hex() != expected["payload_bytes_hex"] or symbol.value != expected["value"]:
            raise ValueError("named PDF417 writer disagrees with independent byte truth")
    else:
        # The existing stacked writer API doesn't expose Macro/reader flags.
        # The same authenticated backing writer does, and must reproduce the
        # known module vector rather than silently dropping either flag.
        append = recipe.get("structapp")
        matrix = _zint.encode(payload, symbology=_pdf417.WRITER_IDS[variant], option_2=columns,
                              height=recipe["row_height"], input_mode=64,
                              structapp=None if append is None else (append[0], append[1], append[2].encode("ascii")),
                              reader_initialization=recipe.get("reader_initialization", False))
        if _pdf417.matrix_sha256(matrix) != recipe["matrix_sha256"]:
            raise ValueError("named PDF417 control does not match the reference module vector")
    _pdf417._validate_matrix(matrix, variant, columns, expected.get("rows"))
    observed = _variant(matrix)
    if observed != expected["variant"] or _subtype(observed) != expected["pdf417_subtype"]:
        raise ValueError("named PDF417 guards disagree with independent variant truth")
    return matrix


def _fields(expected, matrix):
    rows, columns = len(matrix), expected["columns"]
    level, eci = expected["ecc"], expected["eci"]
    parity = (next(n for r, c, n in _pdf417.MICRO_SIZES if (r, c) == (rows, columns))
              if expected["variant"] == "micro" else 2 ** (level + 1))
    info = {"payload_bytes": list(bytes.fromhex(expected["payload_bytes_hex"])),
            "has_text": expected["value"] is not None, "variant": expected["variant"],
            "rows": rows, "columns": columns, "error_correction_level": level,
            "error_correction_codewords": parity, "corrected_codewords": 0, "eci": eci,
            "eci_controls": [] if eci is None else [[0, 927, eci]],
            "reader_initialization": expected["reader_initialization"], "macro_info": expected["macro_info"]}
    return {**{key: value for key, value in expected.items() if key != "macro_info"},
            "rows": rows, "pdf417_info": info}


def frame(definition, renderer):
    """Return one grayscale frame with independent read, supplied and location truth."""
    pitch = int(renderer["pixels_per_module"])
    if pitch <= 0 or pitch != renderer["pixels_per_module"]:
        raise ValueError("named PDF417 prints require an integer module pitch")
    geometry, expected = definition["geometry"], definition["expected"]
    pad, gap, stagger = (geometry[k] * pitch for k in ("quiet_modules", "gap_modules", "stagger_modules"))
    recipes = definition["construction"]["prints"]
    prints = []
    parts = []
    width, bottom = 0, pad
    for index, (recipe, truth) in enumerate(zip(recipes, expected.get("objects", [expected]), strict=True)):
        matrix = _construct(recipe, truth)
        row_pitch = truth["row_height"] * pitch
        left, top = pad + (index % 2) * stagger, bottom
        right, bottom = left + len(matrix[0]) * pitch, top + len(matrix) * row_pitch
        parts.append((_fields(truth, matrix), [left, top, right, top, right, bottom, left, bottom]))
        prints.append((matrix, row_pitch, (left, top)))
        width = max(width, right + pad)
        bottom += pad
        if index + 1 < len(recipes):
            bottom += gap + pad
    if geometry["equal_module_width"] and len({len(matrix[0]) for matrix, _, _ in prints}) != 1:
        raise ValueError("named Full and Compact prints must have identical actual module widths")
    image = Image.new("L", (width, bottom), 255)
    for matrix, row_pitch, origin in prints:
        pixels = (1 - np.asarray(matrix, dtype=np.uint8)) * 255
        with Image.fromarray(np.repeat(np.repeat(pixels, row_pitch, axis=0), pitch, axis=1)) as ink:
            image.paste(ink, origin)
    quads = [quad for _, quad in parts]
    required = {"pdf417_info": parts[0][0]["pdf417_info"]} if len(parts) == 1 else {}
    return image, parts, quads, quads.copy(), required
