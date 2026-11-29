# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent test-only DotCode recipes for the authenticated Zint writer.

Writer option, fold and sizing facts are from libzint 2.15.0, backend/dotcode.c
(Robin Stuart, BSD-3-Clause), at revision ``_zint.SOURCE_COMMIT``. No writer
codeword tables or runtime decoding are used here.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import random
import re

from . import _zint

SYMBOLOGY = "DOTCODE"
COVERAGE_VERSION = 1
_ECI_MAX = 811799
_QUIET = 3
_DOT_DIAMETER = .8  # X, the pinned writer's default print size.
_GS1_FIELD = re.compile(rb"\[([0-9]{2,4})\]([^\[\]]+)")
_PREDEFINED_AI = frozenset((0, 1, 2, 3, 4, *range(11, 21), *range(31, 37), 41))


@dataclass(frozen=True, slots=True)
class DotCodeTruth:
    """Stable expected scanner facts; neither forced corners nor correction count is truth."""

    rows: int
    columns: int
    mask: int
    gs1: bool
    reader_programming: bool
    macro_format: str | None
    eci_controls: tuple[tuple[int, int], ...]
    sequence_index: int | None = None
    sequence_count: int | None = None

    def json(self) -> dict:
        return {"rows": self.rows, "columns": self.columns, "mask": self.mask,
                "gs1": self.gs1, "reader_programming": self.reader_programming,
                "macro_format": self.macro_format, "eci_controls": [list(pair) for pair in self.eci_controls],
                "sequence_index": self.sequence_index, "sequence_count": self.sequence_count}


@dataclass(frozen=True, slots=True)
class DotCodeBarcode:
    symbology: str
    value: str | None
    matrix: tuple[tuple[int, ...], ...]
    payload_bytes: bytes
    encoding: str | None
    dotcode_info: DotCodeTruth
    writer_mask: int
    writer_input: tuple[tuple[bytes, int | None], ...]

    @property
    def rows(self) -> int:
        return self.dotcode_info.rows

    @property
    def columns(self) -> int:
        return self.dotcode_info.columns


def _dimensions(rows, columns):
    return (type(rows) is int and type(columns) is int and 5 <= rows <= 200
            and 5 <= columns <= 200 and (rows + columns) % 2 == 1)


def _eci(assignment):
    return type(assignment) is int and 3 <= assignment <= _ECI_MAX and assignment not in (14, 19)


def _append(index, count):
    return type(index) is int and type(count) is int and 2 <= count <= 35 and 1 <= index <= count


def truth_from_json(info: dict) -> DotCodeTruth:
    """Read detached, ordered fixture metadata (not the runtime protocol)."""
    required = {"rows", "columns", "mask", "gs1", "reader_programming", "macro_format", "eci_controls"}
    if type(info) is not dict or set(info) not in (required, required | {"sequence_index", "sequence_count"}):
        raise ValueError("invalid DotCode truth keys")
    rows, columns, mask = info["rows"], info["columns"], info["mask"]
    gs1, reader, macro = info["gs1"], info["reader_programming"], info["macro_format"]
    if not _dimensions(rows, columns) or type(mask) is not int or not 0 <= mask <= 3:
        raise ValueError("invalid DotCode truth dimensions or mask")
    if (type(gs1) is not bool or type(reader) is not bool
            or (macro is not None and (type(macro) is not str or re.fullmatch(r"[0-9]{2}", macro) is None))):
        raise ValueError("invalid DotCode truth control")
    raw_controls = info["eci_controls"]
    controls = []
    previous = 0
    if type(raw_controls) is not list:
        raise ValueError("invalid DotCode ECI list")
    for pair in raw_controls:
        if (type(pair) is not list or len(pair) != 2 or type(pair[0]) is not int
                or pair[0] < previous or not _eci(pair[1])):
            raise ValueError("invalid DotCode ECI control")
        controls.append(tuple(pair))
        previous = pair[0]
    index, count = info.get("sequence_index"), info.get("sequence_count")
    if (index is not None or count is not None) and not _append(index, count):
        raise ValueError("invalid DotCode truth structured append")
    if (gs1 and (reader or macro is not None or controls or count is not None)
            or reader and macro is not None):
        raise ValueError("incompatible DotCode truth controls")
    return DotCodeTruth(rows, columns, mask, gs1, reader, macro, tuple(controls), index, count)


def _gs1_bytes(data: bytes) -> bytes:
    """Use AI syntax to derive scan data independently; Zint validates AI data itself."""
    fields = tuple(_GS1_FIELD.finditer(data))
    if not fields or b"".join(field[0] for field in fields) != data:
        raise ValueError("DotCode GS1 input requires bracketed AI element strings")
    output = bytearray()
    for i, field in enumerate(fields):
        ai, value = field.groups()
        output.extend(ai)
        output.extend(value)
        if i + 1 < len(fields):
            prefix = int(ai[:2])
            if prefix == 23:
                # This pinned writer still uses the obsolete predefined-length rule for 23xx.
                raise ValueError("pinned writer cannot separate this DotCode GS1 element")
            if prefix not in _PREDEFINED_AI:
                output.append(29)
    return bytes(output)


def _macro(parts, reader):
    """Identify the exact writer envelope, not ordinary lookalikes."""
    first, last = parts[0][0], parts[-1][0]
    if reader or len(first) < 6 or not first.startswith(b"[)>\x1e") or not last.endswith(b"\x04"):
        return None, 0
    digits = first[4:6]
    if not digits.isdigit():
        return None, 0
    if digits in (b"05", b"06", b"12"):
        if first[6:7] != b"\x1d" or not last.endswith(b"\x1e\x04"):
            return None, 0
        return digits.decode("ascii"), 7
    return digits.decode("ascii"), 6


def _payload_view(parts):
    codecs, text = [], []
    for data, assignment in parts:
        codec = {None: "ascii", 3: "iso-8859-1", 26: "utf-8"}.get(assignment)
        if codec is None:
            return None, None
        try:
            text.append(data.decode(codec, errors="strict"))
        except UnicodeError:
            return None, None
        codecs.append(codec)
    return "".join(text), codecs[0] if all(codec == codecs[0] for codec in codecs) else None


def _matrix(symbol, width, mask):
    rows, columns = symbol.rows, symbol.width
    if columns != width or not _dimensions(rows, columns) or symbol.encoded_data.shape != (200, 144):
        raise ValueError("unexpected Zint DotCode dimensions or bank shape")
    matrix = _zint.modules(symbol)
    if (len(matrix) != rows or any(len(row) != columns for row in matrix)
            or not any(any(row) for row in matrix)
            or any(bit for y, row in enumerate(matrix) for bit in row[1 - (y & 1)::2])):
        raise ValueError("invalid Zint DotCode checkerboard")
    # Skip the first reserved corner in either fold. With six cells on the
    # even-length axis, the next reserved corner falls before the second bit.
    if rows % 2:
        first = matrix[-1][2]
        second = matrix[-1][4] if columns > 6 else matrix[-2][1]
    else:
        first = matrix[2][0]
        second = matrix[4][0] if rows > 6 else matrix[1][1]
    if (2 * first + second) != mask % 4:
        raise ValueError("Zint did not honor the forced DotCode mask")
    if mask >= 4:
        # The odd axis has one corner cell at each end; the even axis's far
        # corner uses the two adjacent eligible sites.
        if rows % 2:
            corners = ((0, 0), (rows - 1, 0), (0, columns - 2), (1, columns - 1),
                       (rows - 1, columns - 2), (rows - 2, columns - 1))
        else:
            corners = ((0, 0), (0, columns - 1), (rows - 2, 0), (rows - 1, 1),
                       (rows - 2, columns - 1), (rows - 1, columns - 2))
        if not all(matrix[y][x] for y, x in corners):
            raise ValueError("Zint did not honor DotCode corner priming")
    return matrix


def encode(payload: bytes | None, *, width: int, mask: int,
           gs1_payload: bytes | None = None, eci: int | None = None,
           segments: tuple[tuple[bytes, int], ...] | None = None,
           append: tuple[int, int] | None = None, reader_programming: bool = False,
           macro_format: str | None = None) -> DotCodeBarcode:
    """Encode nonempty counted input; GS1 uses AI brackets and macros use full envelopes.

    ``mask`` selects writer choice 0..7 (4..7 prime corners); append index is
    one-based. Supply exactly one of payload, gs1_payload, or ECI segments.
    ``macro_format``, if given, checks the envelope rather than changing bytes.
    """
    if type(width) is not int or not 5 <= width <= 200 or type(mask) is not int or not 0 <= mask <= 7:
        raise ValueError("invalid DotCode writer width or mask")
    if type(reader_programming) is not bool:
        raise ValueError("invalid DotCode reader programming flag")
    if append is not None and (type(append) is not tuple or len(append) != 2 or not _append(*append)):
        raise ValueError("invalid DotCode structured append")
    gs1 = gs1_payload is not None
    if gs1:
        if (type(gs1_payload) is not bytes or not gs1_payload or payload is not None or eci is not None
                or segments is not None or append is not None or reader_programming or macro_format is not None):
            raise ValueError("incompatible GS1 DotCode writer inputs")
        payload = gs1_payload
        inputs = ((gs1_payload, None),)
        parts = ((_gs1_bytes(gs1_payload), None),)
    elif segments is not None:
        if (payload is not None or eci is not None or type(segments) is not tuple or not segments
                or len(segments) > 256
                or any(type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not bytes
                       or not pair[0] or not _eci(pair[1]) for pair in segments)):
            raise ValueError("invalid DotCode ECI segments")
        inputs = parts = segments
    else:
        if type(payload) is not bytes or not payload or (eci is not None and not _eci(eci)):
            raise ValueError("DotCode input requires counted bytes and a valid optional ECI")
        inputs = parts = ((payload, eci),)
    macro, prefix_length = (None, 0) if gs1 else _macro(parts, reader_programming)
    if macro_format is not None and (type(macro_format) is not str or macro_format != macro):
        raise ValueError("DotCode payload does not contain the requested macro envelope")
    symbol = _zint._symbol(payload, symbology=115, option_2=width, option_3=(mask + 1) << 8,
                           input_mode=2 if gs1 else 0, eci=eci, segments=segments,
                           structapp=None if append is None else (*append, b""),
                           reader_initialization=reader_programming)
    matrix = _matrix(symbol, width, mask)
    controls = []
    offset = 0
    for data, assignment in parts:
        if assignment is not None:
            controls.append((offset or prefix_length, assignment))
        offset += len(data)
    index, count = (None, None) if append is None else append
    truth = DotCodeTruth(len(matrix), width, mask % 4, gs1, reader_programming,
                         macro, tuple(controls), index, count)
    value, encoding = _payload_view(parts)
    return DotCodeBarcode(SYMBOLOGY, value, matrix, b"".join(data for data, _ in parts),
                          encoding, truth, mask, inputs)


def coverage(index: int) -> dict:
    """Cross every forced mask, fold, length and shape once per 96 cycles in each scene slot."""
    if type(index) is not int or index < 0:
        raise ValueError("invalid DotCode coverage index")
    cycle, slot = divmod(index, 10)
    # The low-to-high radices enumerate the 8 x 2 x 3 x 2 physical design.
    # Slot offsets and lower-digit shears keep adjacent frames from grouping a stratum.
    rest, base_mask = divmod(cycle % 96, 8)
    rest, base_fold = divmod(rest, 2)
    base_shape, base_length = divmod(rest, 3)
    mask = (base_mask + slot * 3) % 8
    fold = (base_fold + base_mask // 2 + slot) % 2
    length = (base_length + base_mask + slot) % 3
    shape = (base_shape + base_fold + base_mask + slot) % 2
    # Rotate payload roles across each physical axis as well as between scene slots.
    role_index = (3 * ((mask + fold + shape) % 2)
                  + (length + mask // 2 + fold + shape + slot) % 3)
    role = ("text", "numeric", "digit-leading", "gs1", "binary", "eci")[role_index]
    byte_length = ((24, 32, 44) if role == "gs1" else (12, 24, 40))[length]
    # Choose width before encoding. Estimate symbol-area demand from the payload
    # family; reserve shape separation so small latch/padding changes cannot swap it.
    words = {"numeric": byte_length // 2 + 1, "gs1": byte_length - 6,
             "binary": byte_length + (byte_length + 4) // 5 + 1,
             "eci": byte_length + 5}.get(role, byte_length + 1)
    area = 2 * (2 + 9 * (words + 3 + words // 2))
    width = math.isqrt(area * (8 if shape else 3) // 5)
    width += ((width & 1) != fold)
    return {"policy_version": COVERAGE_VERSION, "writer_mask": mask, "primed": mask >= 4,
            "fold": ("horizontal", "vertical")[fold], "length": ("short", "medium", "long")[length],
            "shape": ("tall", "wide")[shape], "role": role, "byte_length": byte_length, "width": width}


def scheduled_input(index: int, content_seed: int) -> tuple[bytes, bool, int | None]:
    rule = coverage(index)
    role, size = rule["role"], rule["byte_length"]
    rng = random.Random(f"dotcode-payload-v{COVERAGE_VERSION}:{content_seed}")

    def letters(count):
        return bytes(rng.choice(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(count))

    if role == "gs1":
        lot, remainder = divmod(size - 21, 2)
        # A checked GTIN followed by a variable lot and serial, with a real GS at their join.
        return b"[01]09506000134352[10]" + letters(lot) + b"[21]" + letters(lot + remainder), True, None
    if role == "binary":
        return b"\xff\x00" + bytes(rng.randrange(128, 256) for _ in range(size - 2)), False, None
    if role == "numeric":
        return b"00" + bytes(rng.choice(b"0123456789") for _ in range(size - 2)), False, None
    if role == "digit-leading":
        return b"10" + letters(size - 2), False, None
    if role == "eci":
        return b"\xc3\xa9" + letters(size - 2), False, 26
    return letters(size), False, None


def scheduled(index: int, content_seed: int) -> DotCodeBarcode:
    rule = coverage(index)
    data, gs1, eci = scheduled_input(index, content_seed)
    barcode = encode(None if gs1 else data, width=rule["width"], mask=rule["writer_mask"],
                     gs1_payload=data if gs1 else None, eci=eci)
    if ((barcode.columns > barcode.rows) != (rule["shape"] == "wide")
            or len(barcode.payload_bytes) != rule["byte_length"]):
        raise ValueError("DotCode writer dimensions or payload disagree with scheduled strata")
    return barcode


def byte_truth(encoded: DotCodeBarcode) -> dict:
    payload = encoded.payload_bytes
    return {"payload_bytes_hex": payload.hex(), "byte_length": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(), "encoding": encoded.encoding,
            "presentation_text": encoded.value if encoded.value is not None else "hex:" + payload.hex(),
            "dotcode_info": encoded.dotcode_info.json()}


def metadata(encoded: DotCodeBarcode) -> dict:
    return {**byte_truth(encoded), "symbology": encoded.symbology, "value": encoded.value,
            "writer_mask": encoded.writer_mask,
            "writer_input": [[data.hex(), assignment] for data, assignment in encoded.writer_input],
            "module_sha256": hashlib.sha256(bytes(bit for row in encoded.matrix for bit in row)).hexdigest()}


def label_geometry(encoded: DotCodeBarcode, body_height: int, pixels_per_module: float = 3.0):
    """Four nominal cell-edge corners inside the round-dot print's quiet support."""
    pitch = math.ceil(pixels_per_module * 8) / 8
    size = [math.ceil((axis + 2 * _QUIET) * pitch) for axis in (encoded.columns, encoded.rows)]
    start, right, bottom = (n * pitch for n in (_QUIET, _QUIET + encoded.columns, _QUIET + encoded.rows))
    return (start, start, right, start, right, bottom, start, bottom), {
        "pixels_per_module": pitch, "body_height": body_height, "supersampling": 8,
        "label_size": size, "quiet_modules": [_QUIET] * 4, "dot_diameter_modules": _DOT_DIAMETER,
        "matrix_body_size": [encoded.columns * pitch, encoded.rows * pitch]}
