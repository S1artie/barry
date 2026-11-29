# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Test-only ordinary Aztec construction and recipe-derived byte truth."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import random

from . import _datamatrix, _zint

COVERAGE_VERSION = 1


@dataclass(frozen=True, slots=True)
class AztecBarcode:
    """An independently forced layout and its intended data/control stream."""
    symbology: str
    value: str | None
    matrix: tuple[tuple[int, ...], ...]
    rows: int
    columns: int
    payload_bytes: bytes
    encoding: str | None
    eci_controls: tuple[tuple[int, int], ...]
    gs1: bool
    compact: bool
    layers: int
    reader_initialization: bool
    sequence_index: int
    sequence_count: int
    sequence_id_bytes: bytes
    writer_input: tuple[tuple[bytes, int | None], ...]

    @property
    def variant(self) -> str:
        return "compact" if self.compact else "full"


def side(compact: bool, layers: int) -> int:
    if type(compact) is not bool or type(layers) is not int or not 1 <= layers <= (4 if compact else 32):
        raise ValueError("invalid Aztec layout")
    if compact:
        return 11 + 4 * layers
    base = 14 + 4 * layers
    return base + 1 + 2 * ((base // 2 - 1) // 15)


def word_bits(layers: int) -> int:
    return 6 if layers <= 2 else 8 if layers <= 8 else 10 if layers <= 22 else 12


def encode(payload: bytes | None, *, compact: bool, layers: int, eci: int | None = None,
           segments: tuple[tuple[bytes, int], ...] | None = None, gs1: bool = False,
           reader_initialization: bool = False,
           append: tuple[int, int, bytes] | None = None) -> AztecBarcode:
    """Force the exact layout; append index is zero-based and GS1 uses writer AI brackets."""
    size = side(compact, layers)
    if type(gs1) is not bool or type(reader_initialization) is not bool:
        raise ValueError("invalid Aztec control flags")
    if gs1 and (segments is not None or eci is not None or reader_initialization):
        raise ValueError("unsupported combination of Aztec writer controls")
    if segments is None:
        if type(payload) is not bytes or not payload:
            raise ValueError("Aztec writer input must be nonempty exact bytes")
        inputs = ((payload, eci),)
    else:
        if (payload is not None or eci is not None or type(segments) is not tuple or not segments
                or any(type(data) is not bytes or not data or assignment is None
                       for data, assignment in segments)):
            raise ValueError("invalid Aztec ECI segments")
        inputs = segments
    if any(assignment is not None and (type(assignment) is not int or not 1 <= assignment <= 999999)
           for _, assignment in inputs):
        raise ValueError("invalid Aztec ECI assignment")
    index, count, identifier = (-1, 0, b"") if append is None else append
    if append is not None and (type(count) is not int or type(index) is not int or not 2 <= count <= 26
                               or not 0 <= index < count or type(identifier) is not bytes):
        raise ValueError("invalid Aztec append record")
    matrix = _zint.encode(payload, symbology=92, option_2=layers if compact else layers + 4,
                          input_mode=2 if gs1 else 0, eci=eci, segments=segments,
                          structapp=None if append is None else (index + 1, count, identifier),
                          reader_initialization=reader_initialization)
    if len(matrix) != size or any(len(row) != size for row in matrix):
        raise ValueError("Zint did not honor the forced Aztec layout")
    parts = ((_datamatrix.gs1_payload(payload), None),) if gs1 else inputs
    controls, text, codecs = [], [], []
    offset = 0
    for data, assignment in parts:
        if assignment is not None:
            controls.append((offset, assignment))
        offset += len(data)
        codec = {None: "ascii", 3: "iso-8859-1", 26: "utf-8"}.get(assignment)
        codecs.append(codec)
        try:
            text.append(None if codec is None else data.decode(codec, errors="strict"))
        except UnicodeError:
            text.append(None)
    value = None if None in text else "".join(text)
    encoding = codecs[0] if value is not None and all(c == codecs[0] for c in codecs) else None
    return AztecBarcode("AZTEC", value, matrix, size, size, b"".join(data for data, _ in parts),
                        encoding, tuple(controls), gs1, compact, layers, reader_initialization,
                        index, count, identifier, inputs)


def coverage(index: int) -> dict:
    """Alternate entire scene cycles, rotating layers within each variant and category."""
    if type(index) is not int or index < 0:
        raise ValueError("invalid Aztec coverage index")
    cycle, slot = divmod(index, 10)
    compact = cycle % 2 == 0
    layers = 1 + (cycle // 2 + slot) % (4 if compact else 32)
    return {"policy_version": COVERAGE_VERSION, "compact": compact, "layers": layers,
            "role": ("text", "binary", "utf8")[((cycle // 2) * 10 + slot) % 3]}


def scheduled_input(index: int, content_seed: int) -> tuple[bytes, int | None]:
    placement = coverage(index)
    layers, compact = placement["layers"], placement["compact"]
    word = word_bits(layers)
    total_words = ((88 if compact else 112) + 16 * layers) * layers // word
    # Target one-third parity and reserve overhead for short binary banks/ECI.
    data_words = min(64 if compact else 1661, 2 * total_words // 3)
    max_bytes = min(48, (data_words * (word - 1) - 23) // 8)
    rng = random.Random(f"aztec-payload-v{COVERAGE_VERSION}:{content_seed}")
    if placement["role"] == "binary":
        return b"\x00\xff" + rng.randbytes(rng.randint(1, max_bytes - 2)), None
    if placement["role"] == "utf8":
        suffix = bytes(rng.choice(b"ABCXYZ0123456789") for _ in range(rng.randint(1, max_bytes - 2)))
        return b"\xc3\xa9" + suffix, 26
    return bytes(rng.choice(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
                 for _ in range(rng.randint(3, max_bytes))), None


def scheduled(index: int, content_seed: int) -> AztecBarcode:
    placement = coverage(index)
    payload, eci = scheduled_input(index, content_seed)
    return encode(payload, compact=placement["compact"], layers=placement["layers"], eci=eci)


def byte_truth(encoded: AztecBarcode) -> dict:
    payload = encoded.payload_bytes
    return {"payload_bytes_hex": payload.hex(), "byte_length": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(), "encoding": encoded.encoding,
            "presentation_text": encoded.value if encoded.value is not None else "hex:" + payload.hex(),
            "variant": encoded.variant, "compact": encoded.compact, "layers": encoded.layers,
            "rows": encoded.rows, "columns": encoded.columns, "gs1": encoded.gs1,
            "eci_controls": [list(pair) for pair in encoded.eci_controls],
            "reader_initialization": encoded.reader_initialization,
            "sequence_index": encoded.sequence_index, "sequence_count": encoded.sequence_count,
            "sequence_id_bytes_hex": encoded.sequence_id_bytes.hex()}


def metadata(encoded: AztecBarcode) -> dict:
    return {**byte_truth(encoded), "symbology": encoded.symbology, "value": encoded.value,
            "matrix": [list(row) for row in encoded.matrix],
            "writer_input": [[data.hex(), assignment] for data, assignment in encoded.writer_input]}


def label_geometry(encoded: AztecBarcode, body_height: int, pixels_per_module: float = 3.0):
    """Use the existing square matrix scene policy, with truth inside quiet support."""
    return _datamatrix.label_geometry(encoded, body_height, pixels_per_module)
