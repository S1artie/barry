# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Recipe truth and physical bars for the pinned, test-only DataBar writer."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import random

from . import _zint

SYMBOLOGY = "GS1_DATABAR"
COVERAGE_VERSION = 1
SHAPES = ("omnidirectional", "truncated", "stacked", "stacked-omnidirectional",
          "limited", "expanded", "expanded-stacked")
LINKAGES = ("STANDALONE", "CC_A", "CC_B")
_WRITER_IDS = ((29, 132), (29, 132), (79, 137), (80, 138), (30, 133), (31, 134), (81, 139))
_LAYOUTS = ("OMNIDIRECTIONAL_OR_TRUNCATED", "OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED",
            "STACKED_OMNIDIRECTIONAL", "LIMITED", "EXPANDED", "EXPANDED_STACKED")
_COLUMNS = (4, 4, 2, 2, 3, 4, 4)

# Right RAP progression is sufficient to disambiguate the row-count/width tables
# for the writer: overlapping A/B row counts have distinct starting addresses.
# ISO 24723 Tables 9–11 and ISO 24728 layout/RAP facts, cross-checked against
# pinned libzint backend/composite.h and backend/pdf417_tabs.h (NOTICE-PDF417).
_UPPER = {
    1: {2: ((5, 19), (6, 33), (7, 12), (8, 40), (9, 46), (10, 23), (12, 52)),
        3: ((4, 23), (5, 13), (6, 17), (7, 27), (8, 33)),
        4: ((3, 52), (4, 3), (5, 6), (6, 46), (7, 41))},
    2: {2: ((8, 1), (11, 9), (14, 8), (17, 36), (20, 19), (23, 17), (26, 35)),
        3: ((6, 1), (8, 7), (10, 15), (12, 25), (15, 37), (20, 33), (26, 17),
            (32, 37), (38, 47), (44, 49)),
        4: ((4, 43), (6, 1), (8, 7), (10, 15), (12, 25), (15, 37), (20, 33),
            (26, 17), (32, 37), (38, 47), (44, 49))},
}
_SIDE_RAP = (
    0x322, 0x3A2, 0x3B2, 0x332, 0x372, 0x37A, 0x33A, 0x3BA, 0x39A, 0x3DA, 0x3CA, 0x38A, 0x30A,
    0x31A, 0x312, 0x392, 0x3D2, 0x3D6, 0x3D4, 0x394, 0x3B4, 0x3A4, 0x3A6, 0x3AE, 0x3AC, 0x3A8,
    0x328, 0x32C, 0x32E, 0x326, 0x336, 0x3B6, 0x396, 0x316, 0x314, 0x334, 0x374, 0x364, 0x366,
    0x36E, 0x36C, 0x368, 0x348, 0x358, 0x35C, 0x35E, 0x34E, 0x34C, 0x344, 0x346, 0x342, 0x362,
)
# GS1 pre-defined length table, not a product registry. Only this classification
# determines whether a separator is needed, including across the component join.
_PREDEFINED = frozenset(("00", "01", "02", "03", "04", *(str(i) for i in range(11, 21)),
                         *(str(i) for i in range(31, 37)), "41"))


@dataclass(frozen=True, slots=True)
class DataBarTruth:
    """Expected decoded facts, independent of the writer's modules and geometry."""

    layout: str
    data_rows: int
    linkage: str
    primary_length: int
    secondary_offset: int | None
    extra_packets: tuple[tuple[str, bytes], ...] = ()

    def json(self):
        return {"layout": self.layout, "data_rows": self.data_rows, "linkage": self.linkage,
                "primary_length": self.primary_length, "secondary_offset": self.secondary_offset,
                "extra_packets": [{"identifier": ident, "bytes_hex": data.hex()}
                                  for ident, data in self.extra_packets]}


@dataclass(frozen=True, slots=True)
class DataBarBarcode:
    """Counted recipe data and independent module/vector evidence."""

    shape: str
    matrix: tuple[tuple[int, ...], ...]
    row_heights: tuple[float, ...]
    primary_data_indices: tuple[int, ...]
    secondary_rows: int
    secondary_columns: int
    primary: bytes
    secondary: bytes | None
    join: bytes
    linkage: str

    @property
    def symbology(self):
        return SYMBOLOGY

    @property
    def payload_bytes(self):
        return self.primary + self.join + (self.secondary or b"")

    @property
    def value(self):
        return self.payload_bytes.decode("ascii")

    @property
    def encoding(self):
        return "ascii"

    @property
    def info(self):
        offset = None if self.secondary is None else len(self.primary) + len(self.join)
        return DataBarTruth(_LAYOUTS[SHAPES.index(self.shape)], len(self.primary_data_indices),
                            self.linkage, len(self.primary), offset)


def _gtin(digits):
    if len(digits) != 13 or not digits.isascii() or not digits.isdecimal():
        raise ValueError("DataBar GTIN requires thirteen digits before check")
    return digits + str(-sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(digits)) % 10)


def _elements(elements):
    """Return bracketed writer input and exact scanner bytes from element tuples."""
    if not elements or any(len(ai) not in (2, 3, 4) or not ai.isascii() or not ai.isdecimal()
                           or not value or any(not 32 <= ord(c) <= 126 or c in "[]" for c in value)
                           for ai, value in elements):
        raise ValueError("invalid DataBar recipe elements")
    writer = "".join(f"[{ai}]{value}" for ai, value in elements)
    message = "".join(ai + value + ("\x1d" if ai[:2] not in _PREDEFINED and i + 1 < len(elements) else "")
                      for i, (ai, value) in enumerate(elements))
    return writer, message.encode("ascii")


def _extent(row):
    return row.index(1), len(row) - row[::-1].index(1)


def _upper_matches(matrix, columns):
    matches = []
    for mode, widths in _UPPER.items():
        width = 17 * columns + (21 if columns == 2 or (columns == 3 and mode == 1) else 31)
        for rows, first in widths[columns]:
            if rows != len(matrix):
                continue
            start, end = _extent(matrix[0])
            if end - start != width:
                continue
            for i, row in enumerate(matrix[:rows]):
                if _extent(row) != (start, end):
                    break
                rap = _SIDE_RAP[(first - 1 + i) % len(_SIDE_RAP)]
                if row[end - 11:end] != tuple((rap << 1 | 1) >> bit & 1 for bit in range(10, -1, -1)):
                    break
            else:
                matches.append((mode, rows))
    return matches


def _vector_heights(symbol, matrix):
    """Read vector strip boundaries and authenticate each strip against the module bank."""
    symbol.buffer_vector()
    vector = symbol.vector
    rectangles = []
    for rect in vector.rectangles:
        left, right = rect.x / 2, (rect.x + rect.width) / 2
        top, bottom = rect.y / 2, (rect.y + rect.height) / 2
        if (rect.colour != -1 or left != int(left) or right != int(right)
                or not 0 <= left < right <= symbol.width or not 0 <= top < bottom):
            raise ValueError("unaligned DataBar writer rectangle")
        rectangles.append((int(left), int(right), top, bottom))
    edges = sorted({y for _, _, top, bottom in rectangles for y in (top, bottom)})
    if len(edges) != len(matrix) + 1 or edges[0] != 0 or edges[-1] != symbol.height:
        raise ValueError("DataBar vector rows do not cover the module bank")
    for idx, (top, bottom) in enumerate(zip(edges, edges[1:])):
        actual = 0
        for left, right, y0, y1 in rectangles:
            if y0 <= top and bottom <= y1:
                actual |= ((1 << (right - left)) - 1) << left
        expected = sum(bit << x for x, bit in enumerate(matrix[idx]))
        if actual != expected:
            raise ValueError("DataBar writer modules disagree with physical rectangles")
    return tuple(bottom - top for top, bottom in zip(edges, edges[1:]))


def encode(shape, primary, secondary=None, *, linkage="STANDALONE", blocks_per_row=2):
    """Encode an explicit physical shape. GTIN recipes pass the full checked digits."""
    shape_id = SHAPES.index(shape)
    mode = LINKAGES.index(linkage)
    expanded = shape_id >= 5
    if bool(mode) != (secondary is not None):
        raise ValueError("DataBar recipe secondary/linkage mismatch")
    if expanded:
        primary_input, primary_bytes = _elements(primary)
        last_needs_gs = primary[-1][0][:2] not in _PREDEFINED
    else:
        if not isinstance(primary, str) or len(primary) != 14 or _gtin(primary[:-1]) != primary:
            raise ValueError("invalid DataBar GTIN")
        if shape == "limited" and primary[0] not in "01":
            raise ValueError("Limited GTIN must start with zero or one")
        primary_input, primary_bytes = primary, ("01" + primary).encode("ascii")
        last_needs_gs = False
    upper_input, secondary_bytes = _elements(secondary) if mode else (None, None)
    payload = (upper_input if mode else primary_input).encode("ascii")
    options = dict(symbology=_WRITER_IDS[shape_id][bool(mode)], option_1=mode or None,
                   input_mode=2 if expanded or mode else 0, primary=primary_input if mode else None,
                   option_2=blocks_per_row if shape_id == 6 else None)
    bars = (33, 13)[shape_id] if shape_id < 2 else None
    symbol = _zint._symbol(payload, **options, height=bars if not mode else None)
    matrix = _zint.modules(symbol)
    heights = _vector_heights(symbol, matrix)
    cols = _COLUMNS[shape_id] if mode else 0
    upper_rows = 0
    if mode:
        upper_rows = next((i for i, height in enumerate(heights) if height != 2), 0)
        matches = _upper_matches(matrix[:upper_rows], cols)
        if len(matches) != 1 or matches[0][0] != mode or symbol.option_1 != mode:
            raise ValueError("Zint did not honor DataBar Composite mode or width")
        if bars is not None:
            changed = _zint._symbol(payload, **options, height=2 * upper_rows + 1 + bars)
            if changed.option_1 != mode or _zint.modules(changed) != matrix:
                raise ValueError("DataBar primary height changed the encoding")
            heights = _vector_heights(changed, matrix)
    start = upper_rows + bool(mode)
    if mode and heights[:start] != (2,) * upper_rows + (1,):
        raise ValueError("invalid DataBar upper/link separator heights")
    physical = heights[start:]
    if shape_id in (2, 3):
        expected = (5, 1, 7) if shape_id == 2 else (33, 1, 1, 1, 33)
        if physical != expected:
            raise ValueError("invalid stacked DataBar primary heights")
        data_rows = (start, len(heights) - 1)
    elif shape_id == 6:
        data_rows = tuple(range(start, len(heights), 4))
        if (not 2 <= len(data_rows) <= 11 or len(physical) % 4 != 1
                or any(h != (1 if j % 4 else 34) for j, h in enumerate(physical))):
            raise ValueError("invalid Expanded Stacked primary structure")
    else:
        if len(physical) != 1 or (bars is not None and physical[0] != bars):
            raise ValueError("invalid single-row DataBar primary height")
        data_rows = (start,)
    return DataBarBarcode(shape, matrix, heights, data_rows, upper_rows, cols, primary_bytes,
                          secondary_bytes, b"\x1d" if mode and last_needs_gs else b"", linkage)


def coverage(index):
    shape, linkage = divmod(index % 21, 3)
    return {"shape": SHAPES[shape], "linkage": LINKAGES[linkage]}


def scheduled_input(index, content_seed):
    recipe = coverage(index)
    shape, linkage = recipe["shape"], recipe["linkage"]
    rng = random.Random(content_seed)
    digits = rng.choice("01" if shape == "limited" else "0123456789")
    gtin = _gtin(digits + f"{rng.randrange(10**12):012d}")
    primary = gtin
    if shape.startswith("expanded"):
        length = 12 if shape == "expanded-stacked" else 4
        primary = (("01", gtin), ("10", "A" + ''.join(rng.choices("0123456789ABCDEF", k=length))))
    upper = (("17", f"{rng.randrange(26, 35):02d}{rng.randrange(1, 13):02d}{rng.randrange(1, 29):02d}"),
             ("21", f"{rng.randrange(10000):04d}")) if linkage != "STANDALONE" else None
    return shape, primary, upper, linkage


def scheduled(index, content_seed):
    shape, primary, upper, linkage = scheduled_input(index, content_seed)
    return encode(shape, primary, upper, linkage=linkage)


def byte_truth(encoded):
    payload = encoded.payload_bytes
    return {"shape": encoded.shape, "data_bar_info": encoded.info.json(), "encoding": encoded.encoding,
            "payload_bytes_hex": payload.hex(), "byte_length": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest()}


def metadata(encoded):
    return {**byte_truth(encoded), "symbology": SYMBOLOGY, "value": encoded.value,
            "component_columns": encoded.secondary_columns, "component_rows": encoded.secondary_rows,
            "row_heights": list(encoded.row_heights), "primary_data_indices": list(encoded.primary_data_indices),
            "module_sha256": hashlib.sha256(bytes(v for row in encoded.matrix for v in row)).hexdigest()}


def label_geometry(encoded, body_height, pixels_per_module=3.0):
    """Logical label and nominal bar envelopes, excluding white margin and print."""
    pitch, quiet = pixels_per_module, 4
    edges = [0.0, *map(float, _cumulative(encoded.row_heights))]

    def quad(indices):
        extents = [_extent(encoded.matrix[i]) for i in indices]
        left = (quiet + min(a for a, _ in extents)) * pitch
        right = (quiet + max(b for _, b in extents)) * pitch
        top = (quiet + edges[indices[0]]) * pitch
        bottom = (quiet + edges[indices[-1] + 1]) * pitch
        return [left, top, right, top, right, bottom, left, bottom]

    body = quad(range(len(encoded.matrix)))
    return body, {"label_size": [math.ceil((len(encoded.matrix[0]) + 2 * quiet) * pitch),
                                math.ceil((edges[-1] + 2 * quiet) * pitch)],
                  "pixels_per_module": pitch, "body_height": body_height, "quiet_modules": [quiet] * 4,
                  "row_edges_modules": edges, "primary_corners": quad(encoded.primary_data_indices),
                  "secondary_corners": quad(range(encoded.secondary_rows)) if encoded.secondary_rows else None}


def _cumulative(values):
    total = 0.0
    for value in values:
        total += value
        yield total
