# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Lazy, developer-only QR construction; never imports recognition."""
from __future__ import annotations
import codecs
from dataclasses import dataclass, replace
import random

from . import _qr_model1, _zint

COVERAGE_VERSION = 2
PAYLOAD_POLICY_VERSION = 1
LEVELS = ("L", "M", "Q", "H")
LENGTH_BINS = ((1, 16), (17, 64), (65, 256), (257, 1024))
PAYLOAD_ROLES = ("numeric", "alphanumeric", "mixed-ascii")
ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


@dataclass(frozen=True, slots=True)
class MatrixBarcode:
    """Immutable native construction; modules and truth do not depend on recognition.

    Attributes:
        symbology: QR_CODE canonical name.
        value: Exact input text.
        matrix: Independent row-major 0/1 modules without quiet borders.
        version: Selected standard QR size version.
        error: Selected L/M/Q/H correction level.
        mask: Selected QR mask index 0..7.
        encoding: Encoding used to obtain payload bytes.
        payload_bytes: Exact encoded byte truth.
        eci: Whether an ECI designator was requested."""
    symbology: str
    value: str
    matrix: tuple[tuple[int, ...], ...]
    version: int
    error: str
    mask: int
    encoding: str
    payload_bytes: bytes
    eci: bool
    subtype: str = "MODEL_2"
    segmentation: str = "automatic"


def identity():
    """Authenticate the shared installed native writer."""
    return _zint.identity()


def _format_metadata(matrix):
    """Read both exact BCH-protected format copies, without recognition."""
    size = len(matrix)
    first = ([(8, y) for y in range(6)] + [(8, 7), (8, 8), (7, 8)]
             + [(14 - bit, 8) for bit in range(9, 15)])
    second = ([(size - 1 - bit, 8) for bit in range(8)]
              + [(8, size - 15 + bit) for bit in range(8, 15)])
    words = [sum(matrix[y][x] << bit for bit, (x, y) in enumerate(positions))
             for positions in (first, second)]
    if words[0] != words[1]:
        raise ValueError("inconsistent QR format copies")
    data = (words[0] ^ 0x5412) >> 10
    remainder = data
    for _ in range(10):
        remainder = (remainder << 1) ^ (0x537 if remainder >> 9 else 0)
    if words[0] != ((data << 10) | remainder) ^ 0x5412:
        raise ValueError("invalid QR format BCH word")
    return {1: "L", 0: "M", 3: "Q", 2: "H"}[data >> 3], data & 7


def encode(value: str, *, error="M", encoding="utf-8", version=None,
           mask=None, eci=False) -> MatrixBarcode:
    """Construct exact encoded bytes with native automatic segmentation.

    Read actual size, ECC and mask from the modules, independently of recognition.
    """
    if type(value) is not str or not value:
        raise ValueError("QR payload must be nonempty text")
    if type(error) is not str or error not in LEVELS:
        raise ValueError("QR error must be exactly L, M, Q or H")
    if version is not None and (type(version) is not int or not 1 <= version <= 40):
        raise ValueError("QR version must be an integer in 1..40")
    if mask is not None and (type(mask) is not int or not 0 <= mask <= 7):
        raise ValueError("QR mask must be an integer in 0..7")
    if type(eci) is not bool or type(encoding) is not str:
        raise ValueError("invalid QR encoding/ECI")
    try:
        payload = value.encode(encoding, errors="strict")
        codec = codecs.lookup(encoding).name
    except (LookupError, UnicodeError) as exc:
        raise ValueError("invalid QR text encoding") from exc
    options = {}
    if eci:
        assignments = {"ascii": 27, "iso8859-1": 3, "utf-8": 26, "shift_jis": 20}
        if codec not in assignments:
            raise ValueError("unsupported QR ECI encoding")
        options["eci"] = assignments[codec]
    try:
        matrix = _zint.encode(payload, symbology=58, option_1=LEVELS.index(error) + 1,
                              option_2=version,
                              option_3=None if mask is None else (mask + 1) << 8,
                              **options)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    size = len(matrix)
    if (not 21 <= size <= 177 or (size - 17) % 4
            or any(len(row) != size for row in matrix)):
        raise ValueError("invalid standard QR dimensions")
    actual_version = (size - 17) // 4
    actual_error, actual_mask = _format_metadata(matrix)
    if (actual_error != error or (version is not None and actual_version != version)
            or (mask is not None and actual_mask != mask)):
        raise ValueError("QR writer changed requested construction parameters")
    return MatrixBarcode("QR_CODE", value, matrix, actual_version, actual_error,
                         actual_mask, encoding, payload, eci)


def coverage(index):
    """Map a nonnegative index to correction, length-bin and input-alphabet coverage."""
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    return {"policy_version": COVERAGE_VERSION, "error": LEVELS[(index // 10) % 4],
            "length_bin": list(LENGTH_BINS[(index // 40) % 4]),
            "payload_role": PAYLOAD_ROLES[(index // 160) % 3]}


def make_payload(index, content_seed):
    """Generate scheduled input text with an independent, stable content PRNG."""
    role = coverage(index)
    if type(content_seed) is not int:
        raise ValueError("content_seed must be an integer")
    # A separate namespace keeps linear payload draws and all scene draws intact.
    rng = random.Random(f"qr-payload-v{PAYLOAD_POLICY_VERSION}:{content_seed}")
    length = rng.randint(*role["length_bin"])
    alphabet = {"numeric": "0123456789", "alphanumeric": ALPHANUMERIC,
                "mixed-ascii": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /:?=&._-\n"}[role["payload_role"]]
    value = "".join(rng.choice(alphabet) for _ in range(length))
    if role["payload_role"] == "mixed-ascii":
        prefix = "https://example.invalid/" if index % 2 else "record:\n"
        value = (prefix + value)[:length]
    return value


def scheduled(index, content_seed):
    """Encode scheduled ASCII text with automatic native segmentation."""
    role = coverage(index)
    return encode(make_payload(index, content_seed), error=role["error"], encoding="ascii")


def mixed_coverage(index, subtype):
    """Describe the independently scheduled construction at a subtype-local rank."""
    if subtype == "MODEL_2":
        role = coverage(index)
    elif subtype == "MODEL_1":
        role = _qr_model1.coverage(index)
    elif subtype == "MICRO_QR":
        from . import _qr_micro

        role = _qr_micro.coverage(index)
    else:
        raise ValueError("invalid QR construction subtype")
    return {**role, "subtype": subtype}


def mixed_scheduled(index, content_seed, subtype):
    """Encode the scheduled physical subtype, with no fallback to another model."""
    if subtype == "MODEL_2":
        return scheduled(index, content_seed)
    if subtype == "MODEL_1":
        return _qr_model1.scheduled(index, content_seed)
    if subtype == "MICRO_QR":
        from . import _qr_micro

        encoded = _qr_micro.scheduled(index, content_seed)
        return replace(encoded, segmentation=_qr_micro.coverage(index)["payload_role"])
    raise ValueError("invalid QR construction subtype")


def metadata(encoded):
    """Serialize module matrix, construction choices and exact byte truth for validation."""
    return {"symbology": encoded.symbology, "value": encoded.value,
            "matrix": [list(row) for row in encoded.matrix],
            "matrix_size": [len(encoded.matrix), len(encoded.matrix)],
            "version": encoded.version, "error": encoded.error, "segmentation": "automatic",
            "mask": encoded.mask, "encoding": encoded.encoding,
            "payload_bytes_hex": encoded.payload_bytes.hex(),
            "byte_length": len(encoded.payload_bytes), "eci": encoded.eci}


def mixed_metadata(encoded):
    """Bind subtype and the writer's mode selection without changing old sidecars."""
    return {**metadata(encoded), "subtype": encoded.subtype, "segmentation": encoded.segmentation}


def label_geometry(encoded, body_height, pixels_per_module=3.0):
    """Return logical full-body corners excluding the appropriate quiet border."""
    import math
    size = len(encoded.matrix)
    pitch = math.ceil(pixels_per_module * 8) / 8
    quiet = 2 if encoded.subtype == "MICRO_QR" else 4
    width = math.ceil((size + 2 * quiet) * pitch)
    start, end = quiet * pitch, (size + quiet) * pitch
    return (start, start, end, start, end, end, start, end), {
        "pixels_per_module": pitch, "body_height": body_height,
        "matrix_body_size": size * pitch, "supersampling": 8,
        "label_size": [width, width], "quiet_modules": [quiet] * 4}
