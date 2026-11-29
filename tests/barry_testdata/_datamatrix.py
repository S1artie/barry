# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Developer-only ECC200 construction using the authenticated bundled Zint binding."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import random
import re

from . import _zint

COVERAGE_VERSION = 1
# Source: pinned backend/dmatrix.h dm_intsymbol, not the manual's duplicate index.
SQUARES = (10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40, 44, 48, 52,
           64, 72, 80, 88, 96, 104, 120, 132, 144)
SIZES = tuple((n, n) for n in SQUARES) + ((8, 18), (8, 32), (12, 26), (12, 36), (16, 36), (16, 48))
CAPACITIES = (3, 5, 8, 12, 18, 22, 30, 36, 44, 62, 86, 114, 144, 174, 204,
              280, 368, 456, 576, 696, 816, 1050, 1304, 1558, 5, 10, 16, 22, 32, 49)
ROLES = ("digits", "identifier", "mixed", "utf8", "controls", "binary", "gs1")


@dataclass(frozen=True, slots=True)
class MatrixBarcode:
    """Immutable ECC200 construction with byte truth separate from writer syntax.

    Attributes:
        symbology: DATA_MATRIX canonical name.
        value: Lossless presentation text, or None for binary payloads.
        matrix: Independent row-major 0/1 modules without quiet borders.
        rows: Matrix height in modules.
        columns: Matrix width in modules.
        payload_bytes: Expected decoded bytes, including GS1 separators.
        writer_input: Original input bytes, including GS1 AI syntax when used.
        eci: Explicit assignment 0..999999, or None.
        gs1: Whether the writer was given GS1 intent.
        encoding: Supported text-view encoding, or None."""
    symbology: str
    value: str | None
    matrix: tuple[tuple[int, ...], ...]
    rows: int
    columns: int
    payload_bytes: bytes
    writer_input: bytes
    eci: int | None
    gs1: bool
    encoding: str | None


def identity():
    """Return shared authenticated native binding provenance."""
    return _zint.identity()


def gs1_payload(payload):
    """Bounded supported AI syntax; initial FNC1 is intent, not a payload byte.

    Fixed 00/01/02/11/12/13/15/16/17/20 and variable 10/21/30/37/240/241/250/251
    are explicit. Unsupported AIs fail rather than guessing separator semantics.
    """
    fixed = {"00": 18, "01": 14, "02": 14, "11": 6, "12": 6, "13": 6,
             "15": 6, "16": 6, "17": 6, "20": 2}
    variable = {"10": 20, "21": 20, "30": 8, "37": 8, "240": 30,
                "241": 30, "250": 30, "251": 30}
    try:
        text = payload.decode("ascii", errors="strict")
    except UnicodeError as error:
        raise ValueError("GS1 writer syntax requires ASCII AI brackets") from error
    fields = list(re.finditer(r"\[([0-9]{2,4})\]([^\[\]]+)", text))
    if not fields or "".join(match.group() for match in fields) != text:
        raise ValueError("invalid GS1 AI bracket syntax")
    result = bytearray()
    for index, match in enumerate(fields):
        ai, value = match.groups()
        if ai in fixed:
            if len(value) != fixed[ai] or not value.isdigit():
                raise ValueError("invalid fixed GS1 AI value")
        elif ai in variable:
            if not 1 <= len(value) <= variable[ai] or any(not 32 <= ord(c) <= 126 for c in value):
                raise ValueError("invalid variable GS1 AI value")
            if ai in ("30", "37") and not value.isdigit():
                raise ValueError("invalid numeric GS1 AI value")
        else:
            raise ValueError("unsupported GS1 AI; separator semantics must be explicit")
        result.extend((ai + value).encode("ascii"))
        if ai in variable and index + 1 < len(fields):
            result.append(29)
    return bytes(result)


def payload_view(payload, eci, gs1):
    """Return lossless text plus encoding when supported, otherwise the (None, None) binary sentinel."""
    encoding = "ascii" if gs1 or eci is None else {3: "iso-8859-1", 26: "utf-8"}.get(eci)
    if encoding is None:
        return None, None
    try:
        return payload.decode(encoding, errors="strict"), encoding
    except UnicodeError:
        return None, None


def encode(payload: bytes, *, rows: int, columns: int, eci: int | None = None,
           gs1: bool = False) -> MatrixBarcode:
    """Construct ECC200 from nonempty exact bytes in one supported rows/columns size.

ECI is absent or 0..999999; GS1 is a separate boolean intent and excludes ECI. Writer rejection raises ValueError."""
    if type(payload) is not bytes or not payload:
        raise ValueError("Data Matrix payload must be nonempty exact bytes")
    if type(rows) is not int or type(columns) is not int or (rows, columns) not in SIZES:
        raise ValueError("unsupported standard ECC200 rows/columns")
    if eci is not None and (type(eci) is not int or not 0 <= eci <= 999999):
        raise ValueError("invalid Data Matrix ECI")
    if type(gs1) is not bool or (gs1 and eci is not None):
        raise ValueError("GS1 and explicit ECI are separate supported intents")
    expected = gs1_payload(payload) if gs1 else payload
    try:
        matrix = _zint.encode(payload, symbology=71, option_2=SIZES.index((rows, columns)) + 1,
                              option_3=128, input_mode=2 if gs1 else 0, eci=eci)
    except RuntimeError as error:
        raise ValueError("Data Matrix writer rejected payload/options/capacity: " + str(error)) from error
    if len(matrix) != rows or any(len(row) != columns for row in matrix):
        raise ValueError("unexpected Data Matrix rows/columns")
    value, encoding = payload_view(expected, eci, gs1)
    return MatrixBarcode("DATA_MATRIX", value, matrix, rows, columns, expected, payload, eci, gs1, encoding)


def coverage(index):
    """Map a nonnegative index to a square/rectangle size and capacity-feasible payload role."""
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    # Each ten-case category cycle has five of each shape. Cycle parity swaps
    # clean/camera shape assignment; all sizes occur in both strata by case 480.
    cycle, slot = divmod(index, 10)
    square = (slot + cycle) % 2 == 0
    ordinal = cycle * 5 + slot // 2
    size_index = ordinal % 24 if square else 24 + ordinal % 6
    rows, columns = SIZES[size_index]
    capacity = CAPACITIES[size_index]
    feasible = ["digits", "identifier", "mixed", "controls"]
    if capacity >= 5:
        feasible.append("binary")
    if capacity >= 8:
        feasible.append("utf8")
    if capacity >= 12:
        feasible.append("gs1")
    role = feasible[(ordinal // (24 if square else 6) + cycle) % len(feasible)]
    return {"policy_version": COVERAGE_VERSION, "shape": "square" if square else "rectangular",
            "rows": rows, "columns": columns, "data_codewords": capacity,
            "role": role, "feasible_roles": feasible,
            "infeasible_roles": [role for role in ROLES if role not in feasible]}


def scheduled_input(index, content_seed):
    """Derive payload bytes, optional ECI and GS1 intent from the scheduled role and content seed."""
    role = coverage(index)
    if type(content_seed) is not int:
        raise ValueError("content_seed must be an integer")
    rng = random.Random(f"datamatrix-payload-v{COVERAGE_VERSION}:{content_seed}")
    capacity, kind = role["data_codewords"], role["role"]
    # Worst-case budgets leave room for latches, ECI and termination. They do not
    # infer an actual compaction mode from the input alphabet.
    budget = max(1, min(1024, capacity - 5))
    eci = None
    if kind == "digits":
        payload = bytes(rng.choice(b"0123456789") for _ in range(
            rng.randint(1, max(1, capacity * 2 - 2))))
    elif kind in ("identifier", "mixed"):
        alphabet = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" if kind == "identifier" else b"aBcDef/:-_0123"
        payload = bytes(rng.choice(alphabet) for _ in range(rng.randint(1, budget)))
    elif kind == "controls":
        payload = (b"\x00\t\n" * ((budget + 2) // 3))[:min(budget, 12)]
    elif kind == "binary":
        payload = bytes((0, 255, 128, 29, 1, 254))[:max(1, min(6, capacity - 3))]
    elif kind == "utf8":
        payload = ("é" * max(1, min(20, (capacity - 5) // 3))).encode("utf-8")
        eci = 26
    else:
        payload = b"[10]A[21]B"
    return payload, eci, kind == "gs1"


def scheduled(index, content_seed):
    """Encode the scheduled size and byte payload; writer capacity failures are not substituted."""
    role = coverage(index)
    payload, eci, gs1 = scheduled_input(index, content_seed)
    return encode(payload, rows=role["rows"], columns=role["columns"], eci=eci, gs1=gs1)


def metadata(encoded):
    """Serialize exact bytes, optional display text and construction facts without claiming observed compaction."""
    return {"symbology": encoded.symbology, "value": encoded.value,
            "presentation_text": encoded.value if encoded.value is not None else "hex:" + encoded.payload_bytes.hex(),
            "matrix": [list(row) for row in encoded.matrix], "matrix_size": [encoded.rows, encoded.columns],
            "ecc": "ECC200", "placement": "ISO", "compaction": "automatic-not-observed",
            "rows": encoded.rows, "columns": encoded.columns, "gs1": encoded.gs1, "eci": encoded.eci,
            "encoding": encoded.encoding, "writer_input_hex": encoded.writer_input.hex(),
            "payload_bytes_hex": encoded.payload_bytes.hex(), "byte_length": len(encoded.payload_bytes),
            "payload_sha256": hashlib.sha256(encoded.payload_bytes).hexdigest()}


def label_geometry(encoded, body_height, pixels_per_module=3.0):
    """Return full-body UV corners and logical-pixel label geometry with one-module quiet support.

Pitch rounds upward to an eighth pixel to match the retained 8x raster."""
    pitch = math.ceil(pixels_per_module * 8) / 8
    width, height = math.ceil((encoded.columns + 2) * pitch), math.ceil((encoded.rows + 2) * pitch)
    start, right, bottom = pitch, (encoded.columns + 1) * pitch, (encoded.rows + 1) * pitch
    return (start, start, right, start, right, bottom, start, bottom), {
        "pixels_per_module": pitch, "body_height": body_height,
        "matrix_body_size": [encoded.columns * pitch, encoded.rows * pitch],
        "supersampling": 8, "label_size": [width, height], "quiet_modules": [1, 1, 1, 1]}
