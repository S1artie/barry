# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Test-only MaxiCode encoding, physical vector geometry, and literal message truth."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import random
import re

from . import _zint

COVERAGE_VERSION = 1
ROWS, COLUMNS = 33, 30


@dataclass(frozen=True, slots=True)
class MaxiCodeBarcode:
    symbology: str
    value: str | None
    payload_bytes: bytes
    encoding: str | None
    mode: int
    postal_code: str | None
    country_code: str | None
    service_class: str | None
    eci_controls: tuple[tuple[int, int], ...]
    sequence_index: int
    sequence_count: int
    writer_input: tuple[tuple[bytes, int | None], ...]
    carrier_version: int | None
    matrix: tuple[tuple[int, ...], ...]
    # Zint vector units: two per horizontal module pitch. The nominal envelope
    # includes all 33 rows and is independent of which hexagons are printed.
    vector_size: tuple[float, float]
    hexagons: tuple[tuple[int, int, float, float, float], ...]
    rings: tuple[tuple[float, float, float, float], ...]
    rows: int = ROWS
    columns: int = COLUMNS

    @property
    def row_pitch(self) -> float:
        # Two vertical tips of a lattice cell plus the 32 row intervals. The
        # writer's printed hexagon is smaller than its nominal lattice cell.
        return (self.vector_size[1] - 4 / math.sqrt(3)) / (ROWS - 1)

    def cell_center(self, row, column):
        return 1 + 2 * column + (row & 1), self.vector_size[1] / 2 + (row - 16) * self.row_pitch


def encode(payload: bytes | None, *, mode: int, primary: str | None = None,
           eci: int | None = None, segments: tuple[tuple[bytes, int], ...] | None = None,
           append: tuple[int, int] | None = None, carrier_version: int | None = None) -> MaxiCodeBarcode:
    """Encode once; derive the expected message and controls from the request, not writer text."""
    if type(mode) is not int or not 2 <= mode <= 6:
        raise ValueError("invalid MaxiCode mode")
    if mode in (2, 3):
        pattern = (r"[0-9]{1,9}" if mode == 2 else r"[A-Z0-9 ]{1,6}") + r"[0-9]{6}"
        if type(primary) is not str or re.fullmatch(pattern, primary) is None:
            raise ValueError("invalid MaxiCode primary message")
        postal, country, service = primary[:-6], primary[-6:-3], primary[-3:]
        if mode == 3:
            postal = postal.ljust(6)
    elif primary is None:
        postal = country = service = None
    else:
        raise ValueError("unexpected MaxiCode primary message")
    if carrier_version is not None and (mode not in (2, 3) or type(carrier_version) is not int
                                        or not 0 <= carrier_version <= 99):
        raise ValueError("invalid MaxiCode carrier version")
    index, count = (-1, 0) if append is None else append
    if append is not None and (type(index) is not int or type(count) is not int
                               or not 2 <= count <= 8 or not 0 <= index < count):
        raise ValueError("invalid MaxiCode append record")
    inputs = ((payload, eci),) if segments is None else segments
    symbol = _zint._symbol(payload, symbology=_zint._binding()[0].Symbology.MAXICODE.value,
                           option_1=mode, option_2=None if carrier_version is None else carrier_version + 1,
                           primary=primary, eci=eci, segments=segments,
                           structapp=None if append is None else (index + 1, count, b""))
    if (symbol.rows, symbol.width, symbol.option_1) != (ROWS, COLUMNS, mode):
        raise ValueError("Zint did not honor the MaxiCode mode or lattice dimensions")
    matrix = _zint.modules(symbol)
    symbol.buffer_vector()
    vector = symbol.vector
    size = (vector.width, vector.height)
    if size[0] != 60 or not 57.7 < size[1] < 57.8:
        raise ValueError("unexpected MaxiCode vector envelope")
    step = (size[1] - 4 / math.sqrt(3)) / (ROWS - 1)
    shapes = []
    for hexagon in vector.hexagons:
        x, y = hexagon.x, hexagon.y
        row = round((y - size[1] / 2) / step) + 16
        column = round((x - 1 - (row & 1)) / 2)
        if (hexagon.rotation != 0 or hexagon.diameter != 2 or not 0 <= row < ROWS
                or not 0 <= column < COLUMNS - (row & 1)
                or abs(x - (1 + 2 * column + (row & 1))) > .001
                or abs(y - (size[1] / 2 + (row - 16) * step)) > .001):
            raise ValueError("unexpected MaxiCode vector hexagon")
        shapes.append((row, column, x, y, hexagon.diameter))
    active = {(row, column) for row, line in enumerate(matrix) for column, bit in enumerate(line) if bit}
    if len(shapes) != len(active) or {(r, c) for r, c, *_ in shapes} != active:
        raise ValueError("MaxiCode vector and logical banks disagree")
    rings = tuple((circle.x, circle.y, circle.diameter, circle.width) for circle in vector.circles)
    if (len(rings) != 3 or any(x != 29 or abs(y - size[1] / 2) > .001 or not 0 < width < diameter
                               for x, y, diameter, width in rings)):
        raise ValueError("invalid MaxiCode finder geometry")
    controls, bytes_out, texts, codecs = [], bytearray(), [], []
    if carrier_version is not None:
        prefix = b"[)>\x1e01\x1d" + f"{carrier_version:02d}".encode("ascii")
        bytes_out.extend(prefix)
        texts.append(prefix.decode("ascii"))
        codecs.append("iso-8859-1")
    codec = "iso-8859-1"
    for data, assignment in inputs:
        if assignment is not None:
            controls.append((len(bytes_out), assignment))
            codec = {3: "iso-8859-1", 26: "utf-8"}.get(assignment)
        bytes_out.extend(data)
        codecs.append(codec)
        try:
            texts.append(None if codec is None else data.decode(codec, errors="strict"))
        except UnicodeError:
            texts.append(None)
    value = None if None in texts else "".join(texts)
    encoding = codecs[0] if value is not None and all(c == codecs[0] for c in codecs) else None
    return MaxiCodeBarcode("MAXICODE", value, bytes(bytes_out), encoding, mode, postal, country, service,
                           tuple(controls), index, count, inputs, carrier_version, matrix, size,
                           tuple(shapes), rings)


def coverage(index: int) -> dict:
    if type(index) is not int or index < 0:
        raise ValueError("invalid MaxiCode coverage index")
    cycle, slot = divmod(index, 10)
    return {"policy_version": COVERAGE_VERSION, "mode": 2 + cycle % 5,
            "role": ("text", "numeric", "binary", "utf8")[(cycle + slot) % 4]}


def scheduled_input(index: int, content_seed: int) -> bytes:
    role = coverage(index)["role"]
    rng = random.Random(f"maxicode-payload-v{COVERAGE_VERSION}:{content_seed}")
    length = rng.randint(12, 35)
    if role == "binary":
        return b"\x00\x1d\xff" + rng.randbytes(length // 2)
    if role == "numeric":
        return bytes(rng.choice(b"0123456789") for _ in range(length))
    value = bytes(rng.choice(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") for _ in range(length))
    return b"\xc3\xa9" + value if role == "utf8" else value


def scheduled(index: int, content_seed: int) -> MaxiCodeBarcode:
    rule = coverage(index)
    mode = rule["mode"]
    primary = {2: "001234567840007", 3: "AB12  124001"}.get(mode)
    return encode(scheduled_input(index, content_seed), mode=mode, primary=primary,
                  eci=26 if rule["role"] == "utf8" else None)


def byte_truth(encoded: MaxiCodeBarcode) -> dict:
    payload = encoded.payload_bytes
    return {"payload_bytes_hex": payload.hex(), "byte_length": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(), "encoding": encoded.encoding,
            "presentation_text": encoded.value if encoded.value is not None else "hex:" + payload.hex(),
            "mode": encoded.mode, "postal_code": encoded.postal_code, "country_code": encoded.country_code,
            "service_class": encoded.service_class, "eci_controls": [list(pair) for pair in encoded.eci_controls],
            "sequence_index": encoded.sequence_index, "sequence_count": encoded.sequence_count,
            "rows": encoded.rows, "columns": encoded.columns}


def metadata(encoded: MaxiCodeBarcode) -> dict:
    return {**byte_truth(encoded), "symbology": encoded.symbology, "value": encoded.value,
            "matrix": [list(row) for row in encoded.matrix], "carrier_version": encoded.carrier_version,
            "writer_input": [[data.hex(), assignment] for data, assignment in encoded.writer_input]}


def label_geometry(encoded: MaxiCodeBarcode, body_height: int, pixels_per_module: float = 3.0):
    quiet = pixels_per_module
    right = quiet + encoded.vector_size[0] * pixels_per_module / 2
    bottom = quiet + encoded.vector_size[1] * pixels_per_module / 2
    return (quiet, quiet, right, quiet, right, bottom, quiet, bottom), {
        "pixels_per_module": pixels_per_module, "pixels_per_row": encoded.row_pitch * pixels_per_module / 2,
        "body_height": body_height, "supersampling": 8,
        "label_size": [math.ceil(right + quiet), math.ceil(bottom + quiet)], "quiet_modules": [1, 1, 1, 1]}
