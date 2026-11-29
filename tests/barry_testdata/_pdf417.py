# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Developer-only PDF417/Compact/Micro construction with the pinned Zint writer.

No reader participates. Cells have independent X and row pitches; logical
modules come directly from the shared in-memory binding.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import math
import random
import re

from . import _zint

COVERAGE_VERSION = 1
PDF417_COVERAGE_VERSION = 2
SYMBOLOGIES = ("PDF417", "MICROPDF417")
VARIANTS = ("full", "compact", "micro")
WRITER_IDS = {"full": 55, "compact": 56, "micro": 84}
# Pinned backend/pdf417_tabs.h pdf_MicroVariants (columns, rows, ECC words).
MICRO_SIZES = tuple((rows, columns, ecc) for columns, rows_list, ecc_list in (
    (1, (11, 14, 17, 20, 24, 28), (7, 7, 7, 8, 8, 8)),
    (2, (8, 11, 14, 17, 20, 23, 26), (8, 9, 9, 10, 11, 13, 15)),
    (3, (6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
    (4, (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (8, 12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
) for rows, ecc in zip(rows_list, ecc_list))
ROLES = ("digits", "text", "latin1", "utf8", "controls", "binary")
_CATALOG = None
_WORKER_CATALOG = None


@dataclass(frozen=True, slots=True)
class StackedBarcode:
    """Immutable full/Compact/Micro construction with exact byte truth.

    Attributes:
        symbology: PDF417 or MICROPDF417 canonical name.
        value: Lossless text view, or None for binary content.
        matrix: Independent row-major module bits without quiet borders.
        rows: Number of stacked rows.
        columns: Number of data-codeword columns, not raster pixels.
        bit_width: Complete row width in modules, including guards/indicators.
        variant: full, compact or micro.
        row_height: Raster row height in modules.
        ecc: Full/Compact correction level, or None for Micro's fixed table.
        ecc_codewords: Number of correction codewords in this layout.
        payload_bytes: Exact expected decoded bytes.
        eci: Optional explicit ECI assignment.
        encoding: Optional lossless text-view encoding.
        subtype: Physical subtype for mixed-cohort symbols, otherwise None."""
    symbology: str
    value: str | None
    matrix: tuple[tuple[int, ...], ...]
    rows: int
    columns: int
    bit_width: int
    variant: str
    row_height: int
    ecc: int | None
    ecc_codewords: int
    payload_bytes: bytes
    eci: int | None
    encoding: str | None
    subtype: str | None = None

    @property
    def quiet_modules(self):
        """Required quiet border on each side, measured in modules."""
        return 1 if self.variant == "micro" else 2


def identity():
    """Return the authenticated native binding identity shared by all families."""
    return _zint.identity()


def _json(value):
    """Canonicalize witness-catalog records as finite ASCII JSON bytes."""
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def matrix_sha256(matrix):
    """Hash row-major module bytes, excluding presentation and raster scale."""
    return hashlib.sha256(bytes(bit for row in matrix for bit in row)).hexdigest()


def bit_width(variant, columns):
    """Compute symbol width in modules from variant-specific guards and data-column count."""
    return (17 * columns + (69 if variant == "full" else 35) if variant != "micro"
            else 17 * columns + 21 + (10 if columns >= 3 else 0))


def _validate_matrix(matrix, variant, columns, rows=None):
    """Enforce dimensions and guards before accepting a native logical layout."""
    if not matrix or not matrix[0]:
        raise ValueError("unexpected PDF417 module dimensions")
    width = len(matrix[0])
    if columns is None:
        overhead = 69 if variant == "full" else 35
        if variant == "micro" or (width - overhead) % 17:
            raise ValueError("unexpected PDF417 automatic module width")
        columns = (width - overhead) // 17
    if (not 1 <= columns <= (4 if variant == "micro" else 30)
            or width != bit_width(variant, columns)):
        raise ValueError("unexpected PDF417 module width")
    if (len(matrix) > 90 or (rows is not None and len(matrix) != rows)
            or (variant != "micro" and (len(matrix) < 3 or len(matrix) * columns > 928))
            or (variant == "micro" and (len(matrix), columns) not in {(r, c) for r, c, _ in MICRO_SIZES})):
        raise ValueError("unexpected PDF417 row count/capacity")
    for row in matrix:
        if len(row) != width or any(type(bit) is not int or bit not in (0, 1) for bit in row):
            raise ValueError("unexpected PDF417 module row")
        if variant != "micro" and row[:17] != (1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 0, 1, 0, 1, 0, 0, 0):
            raise ValueError("missing PDF417 start pattern")
        if (variant == "full" and row[-18:] != (1, 1, 1, 1, 1, 1, 1, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 1)) or row[-1] != 1:
            raise ValueError("missing PDF417 stop pattern")
    return columns


class CapacityError(ValueError):
    """Pinned writer positively rejected a payload's capacity, never a fallback."""


def encode(payload: bytes, *, variant: str = "full", columns: int | None = None, rows: int | None = None,
           ecc: int | None = None, row_height: int | None = None,
           eci: int | None = None, encoding: str | None = None) -> StackedBarcode:
    """Encode nonempty exact bytes using the requested full, compact or micro layout.

Optional rows, columns, ECC, row height and ECI are validated against family constraints. CapacityError denotes a positive capacity rejection; other malformed options/writer failures raise ValueError."""
    if type(payload) is not bytes or not payload:
        raise ValueError("PDF417 payload must be nonempty exact bytes")
    if (variant not in VARIANTS
            or (columns is None and variant == "micro")
            or (columns is not None and (type(columns) is not int
                or not 1 <= columns <= (4 if variant == "micro" else 30)))):
        raise ValueError("invalid PDF417 variant/columns")
    if eci is not None and (type(eci) is not int or not 0 <= eci <= 999999):
        raise ValueError("invalid PDF417 ECI")
    value = None
    if encoding is not None:
        if encoding not in ("ascii", "iso-8859-1", "utf-8") or (encoding != "ascii" and eci != {"iso-8859-1": 3, "utf-8": 26}[encoding]):
            raise ValueError("PDF417 text requires an explicit matching encoding/ECI")
        if encoding == "ascii" and eci not in (None, 3, 26):
            raise ValueError("ASCII text cannot declare an unknown ECI")
        try:
            value = payload.decode(encoding, errors="strict")
        except UnicodeError as error:
            raise ValueError("PDF417 payload is not strict declared text") from error
    if row_height is None:
        row_height = 2 if variant == "micro" else 3
    if type(row_height) is not int or row_height not in ((2, 3, 4) if variant == "micro" else (3, 4, 6)):
        raise ValueError("invalid PDF417 physical row height")
    if variant == "micro":
        if rows is not None or ecc is not None:
            raise ValueError("MicroPDF417 selects legal rows and size-dependent ECC; neither may be requested")
    else:
        if ecc is None:
            ecc = 2
        if (type(ecc) is not int or not 0 <= ecc <= 8
                or (rows is not None and (type(rows) is not int or not 3 <= rows <= 90))
                or (rows is not None and columns is not None
                    and (rows * columns > 928 or rows * columns < 2 ** (ecc + 1) + 2))):
            raise ValueError("invalid PDF417 rows/ECC/capacity")
    try:
        matrix = _zint.encode(payload, symbology=WRITER_IDS[variant],
                              option_1=ecc if variant != "micro" else None, option_2=columns,
                              option_3=rows if variant != "micro" else None,
                              height=row_height, input_mode=64, eci=eci)
    except RuntimeError as error:
        detail = str(error)
        error_type = CapacityError if re.search(r"(?:Error|Warning) (?:464|465|467|469|470|474|745|746):", detail) else ValueError
        raise error_type("PDF417 writer rejected payload/options/capacity: " + detail) from error
    columns = _validate_matrix(matrix, variant, columns, rows)
    actual_rows = len(matrix)
    if variant != "micro" and actual_rows * columns < 2 ** (ecc + 1) + 2:
        raise ValueError("insufficient PDF417 data/ECC capacity")
    checks = next(k for r, c, k in MICRO_SIZES if (r, c) == (actual_rows, columns)) if variant == "micro" else 2 ** (ecc + 1)
    return StackedBarcode("MICROPDF417" if variant == "micro" else "PDF417", value, matrix,
                          actual_rows, columns, len(matrix[0]), variant, row_height, ecc, checks,
                          payload, eci, encoding)


def witness_payload(length):
    """Return deterministic high-byte input of the requested length for capacity discovery."""
    return bytes(128 + index % 128 for index in range(length))


def witness_catalog():
    """Discover first binary size witnesses once, bound to the actual writer.

    The parent freezes this tree in the contract and supplies it to spawned
    workers. Capacity failures during the fixed 1..150 search are not samples.
    Every other writer failure aborts preparation.
    """
    global _CATALOG
    writer = identity()
    if _CATALOG is not None and _CATALOG["writer"] == writer:
        return json.loads(_json(_CATALOG))
    witnesses = {}
    for columns in range(1, 5):
        for length in range(1, 151):
            try:
                symbol = encode(witness_payload(length), variant="micro", columns=columns)
            except CapacityError:
                continue
            size = (symbol.rows, columns)
            if size not in witnesses:
                witnesses[size] = {"rows": symbol.rows, "columns": columns, "length": length,
                                   "payload_hex": symbol.payload_bytes.hex(), "ecc_codewords": symbol.ecc_codewords,
                                   "matrix_sha256": matrix_sha256(symbol.matrix)}
    if set(witnesses) != {(r, c) for r, c, _ in MICRO_SIZES}:
        raise ValueError("authenticated MicroPDF417 preparation is missing legal size witnesses")
    if identity() != writer:
        raise ValueError("MicroPDF417 writer identity changed during witness preparation")
    _CATALOG = {"version": COVERAGE_VERSION, "writer": writer,
                "witnesses": [witnesses[r, c] for r, c, _ in MICRO_SIZES]}
    return json.loads(_json(_CATALOG))


def install_witness_catalog(catalog):
    """Worker initializer: consume the parent's authenticated preparation."""
    global _WORKER_CATALOG
    if (type(catalog) is not dict or set(catalog) != {"version", "writer", "witnesses"}
            or type(catalog["version"]) is not int or catalog["version"] != COVERAGE_VERSION
            or catalog["writer"] != identity()
            or type(catalog["witnesses"]) is not list or len(catalog["witnesses"]) != 34):
        raise ValueError("invalid MicroPDF417 witness catalog")
    for record, (rows, columns, checks) in zip(catalog["witnesses"], MICRO_SIZES):
        if (type(record) is not dict or set(record) != {"rows", "columns", "length", "payload_hex", "ecc_codewords", "matrix_sha256"}
                or any(type(record[key]) is not int for key in ("rows", "columns", "ecc_codewords"))
                or record["rows"] != rows or record["columns"] != columns or record["ecc_codewords"] != checks
                or type(record["length"]) is not int or not 1 <= record["length"] <= 150
                or record["payload_hex"] != witness_payload(record["length"]).hex()
                or type(record["matrix_sha256"]) is not str or not re.fullmatch(r"[0-9a-f]{64}", record["matrix_sha256"])):
            raise ValueError("invalid MicroPDF417 size witness")
    _WORKER_CATALOG = json.loads(_json(catalog))


def _layouts():
    """Build the ordered full/Compact layout schedule from supported row/column capacities."""
    result = []
    for ecc in range(9):
        checks = 2 ** (ecc + 1)
        for columns, rows in ((30, max(3, math.ceil((checks + 16) / 30))),
                              (10, max(3, math.ceil((checks + 16) / 10))),
                              (max(1, math.ceil((checks + 16) / 90)), 90), (29, 32)):
            result.append((rows, columns, ecc))
    # Zint pads the data portion to at least three codewords, so one column
    # needs five rows even for a one-character payload at ECC0.
    return ((3, 2, 0), (5, 1, 0), *result)


FULL_LAYOUTS = _layouts()


def coverage(index, symbology="PDF417", *, catalog=None, policy_version=None):
    """Map an index to a capacity-feasible payload role and family layout.

Micro uses the authenticated witness catalog; policy_version supports retained producer validation."""
    if type(index) is not int or index < 0 or symbology not in SYMBOLOGIES:
        raise ValueError("invalid PDF417 coverage index/symbology")
    if policy_version is None:
        policy_version = PDF417_COVERAGE_VERSION if symbology == "PDF417" else COVERAGE_VERSION
    if (type(policy_version) is not int
            or policy_version not in ((1, 2) if symbology == "PDF417" else (1,))):
        raise ValueError("invalid PDF417 coverage policy version")
    cycle, slot = divmod(index, 10)
    if symbology == "MICROPDF417":
        if cycle < 34:
            rows, columns, checks = MICRO_SIZES[cycle]
            if catalog is not None:
                witness = catalog["witnesses"][cycle]
                if (witness["rows"], witness["columns"], witness["ecc_codewords"]) != (rows, columns, checks):
                    raise ValueError("MicroPDF417 coverage witness is not the scheduled legal size")
            return {"policy_version": COVERAGE_VERSION, "variant": "micro", "rows": rows, "columns": columns,
                    "ecc": None, "ecc_codewords": checks, "row_height": (2, 3, 4)[(cycle + slot) % 3],
                    "role": "size-witness", "witness_index": cycle}
        columns = 1 + (cycle + slot) % 4
        return {"policy_version": COVERAGE_VERSION, "variant": "micro", "rows": None, "columns": columns,
                "ecc": None, "row_height": (2, 3, 4)[(cycle + slot) % 3],
                "role": ROLES[(cycle + slot) % len(ROLES)], "witness_index": None}
    variant = ("full", "compact")[(cycle + slot) % 2]
    if policy_version == PDF417_COVERAGE_VERSION:
        return {"policy_version": PDF417_COVERAGE_VERSION, "variant": variant,
                "rows": None, "columns": None, "ecc": (2, 3, 4)[(cycle + slot) % 3],
                "ecc_codewords": 2 ** ((2, 3, 4)[(cycle + slot) % 3] + 1),
                "row_height": (3, 4)[(cycle + slot // 2) % 2],
                "role": ("digits", "text")[(cycle + slot // 2) % 2]}
    rows, columns, ecc = FULL_LAYOUTS[(cycle * 5 + slot // 2) % len(FULL_LAYOUTS)]
    capacity = rows * columns - 2 ** (ecc + 1) - 1
    feasible = ROLES if capacity >= 12 else ("digits", "text")
    return {"policy_version": COVERAGE_VERSION, "variant": variant, "rows": rows, "columns": columns,
            "ecc": ecc, "ecc_codewords": 2 ** (ecc + 1), "row_height": (3, 4, 6)[(cycle + slot) % 3],
            "data_codewords": capacity, "role": feasible[(cycle + slot) % len(feasible)]}


def scheduled_input(index, content_seed, symbology="PDF417", *, catalog=None, policy_version=None):
    """Draw exact bytes and optional text encoding/ECI within the scheduled capacity budget."""
    role = coverage(index, symbology, catalog=catalog, policy_version=policy_version)
    if type(content_seed) is not int:
        raise ValueError("content_seed must be an integer")
    if role["policy_version"] == PDF417_COVERAGE_VERSION:
        rng = random.Random(f"pdf417-payload-v{PDF417_COVERAGE_VERSION}:{content_seed}")
        alphabet = b"0123456789" if role["role"] == "digits" else b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 /:-"
        length = rng.randint(24, 96)
        return bytes(rng.choice(alphabet.replace(b" ", b"") if i in (0, length - 1) else alphabet)
                     for i in range(length)), None, "ascii"
    if role["role"] == "size-witness":
        prepared = catalog if catalog is not None else (
            _WORKER_CATALOG if _WORKER_CATALOG is not None else witness_catalog())
        return bytes.fromhex(prepared["witnesses"][role["witness_index"]]["payload_hex"]), None, None
    rng = random.Random(f"pdf417-payload-v{COVERAGE_VERSION}:{content_seed}")
    # Deliberately conservative against worst-case mode switches/ECI/termination;
    # Micro may choose any legal row count within its fixed column budget.
    capacity = (role["data_codewords"] if symbology == "PDF417"
                else {1: 20, 2: 37, 3: 82, 4: 126}[role["columns"]])
    budget = max(1, min(300, (capacity - 8) // 2))
    kind = role["role"]
    if kind == "digits":
        return bytes(rng.choice(b"0123456789") for _ in range(rng.randint(1, max(1, budget * 2)))), None, "ascii"
    if kind == "text":
        alphabet = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ" if capacity < 12 else b"aBCdef0123 /:-_"
        return bytes(rng.choice(alphabet) for _ in range(rng.randint(1, budget))), None, "ascii"
    if kind == "latin1":
        return b"\xe9" * max(1, min(16, budget)), 3, "iso-8859-1"
    if kind == "utf8":
        return "é".encode("utf-8") * max(1, min(16, budget // 2)), 26, "utf-8"
    if kind == "controls":
        return (b"\x00\t\n\x1d" * ((budget + 3) // 4))[:min(16, budget)], None, "ascii"
    return bytes((0, 255, 128, 29, 1, 254))[:max(1, min(6, budget))], None, None


def scheduled(index, content_seed, symbology="PDF417", *, catalog=None, policy_version=None):
    """Encode the scheduled payload and verify the requested family/layout was actually produced."""
    role = coverage(index, symbology, catalog=catalog, policy_version=policy_version)
    payload, eci, encoding = scheduled_input(index, content_seed, symbology, catalog=catalog,
                                           policy_version=policy_version)
    symbol = encode(payload, variant=role["variant"], columns=role["columns"],
                    rows=role["rows"] if role["variant"] != "micro" else None,
                    ecc=role["ecc"], row_height=role["row_height"], eci=eci, encoding=encoding)
    if role["role"] == "size-witness":
        prepared = catalog if catalog is not None else (
            _WORKER_CATALOG if _WORKER_CATALOG is not None else witness_catalog())
        witness = prepared["witnesses"][role["witness_index"]]
        if ((symbol.rows, symbol.columns) != (witness["rows"], witness["columns"])
                or matrix_sha256(symbol.matrix) != witness["matrix_sha256"]):
            raise ValueError("MicroPDF417 size witness changed")
    return symbol


def _mixed_schedule_index(index, subtype):
    """Translate a physical-subtype rank to the corresponding legacy schedule."""
    if type(index) is not int or index < 0:
        raise ValueError("invalid mixed PDF417 coverage index")
    if subtype == "STANDARD":
        return index, "PDF417"
    if subtype == "MICROPDF417":
        # Visit each authenticated size once, then retain the ordinary Micro strata.
        witnesses = len(MICRO_SIZES)
        legacy_index = 10 * index + index % 10 if index < witnesses else 10 * witnesses + index - witnesses
        return legacy_index, "MICROPDF417"
    raise ValueError("invalid mixed PDF417 physical subtype")


def mixed_coverage(index, subtype, *, catalog=None):
    """Return legacy construction coverage plus physical subtype at a subtype-local rank."""
    legacy_index, symbology = _mixed_schedule_index(index, subtype)
    return {**coverage(legacy_index, symbology, catalog=catalog), "subtype": subtype}


def mixed_scheduled(index, content_seed, subtype, *, catalog=None):
    """Construct a canonical PDF417 symbol while preserving its physical subtype."""
    legacy_index, symbology = _mixed_schedule_index(index, subtype)
    symbol = scheduled(legacy_index, content_seed, symbology, catalog=catalog)
    return replace(symbol, symbology="PDF417", subtype=subtype)


def metadata(encoded):
    """Serialize byte truth, module layout and family-specific ECC semantics for sidecars."""
    return {"symbology": encoded.symbology, "value": encoded.value,
            "presentation_text": encoded.value if encoded.value is not None else "hex:" + encoded.payload_bytes.hex(),
            "matrix": [list(row) for row in encoded.matrix], "matrix_size": [encoded.rows, encoded.bit_width],
            "rows": encoded.rows, "columns": encoded.columns, "bit_width": encoded.bit_width,
            "variant": encoded.variant, "row_height": encoded.row_height, "ecc": encoded.ecc,
            "ecc_semantics": "size-dependent-codewords" if encoded.variant == "micro" else "level-0-through-8",
            "ecc_codewords": encoded.ecc_codewords, "compaction": "automatic-not-observed",
            "eci": encoded.eci, "encoding": encoded.encoding, "writer_input_hex": encoded.payload_bytes.hex(),
            "payload_bytes_hex": encoded.payload_bytes.hex(), "byte_length": len(encoded.payload_bytes),
            "payload_sha256": hashlib.sha256(encoded.payload_bytes).hexdigest()}


def mixed_metadata(encoded):
    """Serialize a mixed PDF417 symbol's construction, including its physical subtype."""
    if encoded.subtype is None:
        raise ValueError("mixed PDF417 metadata requires a physical subtype")
    return {**metadata(encoded), "subtype": encoded.subtype}


def label_geometry(encoded, body_height, pixels_per_module=3.0):
    """Return logical-pixel body corners and quiet support for the stacked module raster."""
    if type(pixels_per_module) not in (int, float) or not math.isfinite(pixels_per_module) or pixels_per_module <= 0:
        raise ValueError("invalid PDF417 X pitch")
    pitch = math.ceil(pixels_per_module * 8) / 8
    quiet = 1 if encoded.variant == "micro" else 2
    row_pitch = encoded.row_height * pitch
    left = top = quiet * pitch
    right, bottom = left + encoded.bit_width * pitch, top + encoded.rows * row_pitch
    return (left, top, right, top, right, bottom, left, bottom), {
        "pixels_per_module": pitch, "pixels_per_row": row_pitch, "row_height_modules": encoded.row_height,
        "body_height": body_height, "matrix_body_size": [encoded.bit_width * pitch, encoded.rows * row_pitch],
        "supersampling": 8, "label_size": [math.ceil(right + quiet * pitch), math.ceil(bottom + quiet * pitch)],
        "quiet_modules": [quiet] * 4}
