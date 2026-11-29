# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Fixed MaxiCode interoperability and localization controls outside the regular denominator."""
from __future__ import annotations

from dataclasses import replace
import random

from PIL import Image

from barry.geometry import canonical_corners

from . import _aztec, _maxicode, _scenes

CARRIER = "001234567840007"
ORIENTATION = ((0, 28), (0, 29), (9, 10), (9, 11), (10, 11), (15, 7), (16, 8),
               (16, 20), (17, 20), (22, 10), (23, 10), (22, 17), (23, 17))


def symbols():
    """Yield writer controls whose expected bytes and fields come from literal recipes."""
    encode = _maxicode.encode
    return {
        "carrier-numeric": encode(b"A\x1dB", mode=2, primary=CARRIER),
        "carrier-short-postal": encode(b"SHORT", mode=2, primary="004840007"),
        "carrier-alphanumeric": encode(b"PARCEL", mode=3, primary="AB12  124001"),
        "carrier-header": encode(b"TRACK\x1dADDRESS\x1e\x04", mode=2, primary=CARRIER, carrier_version=96),
        "carrier-header-eci": encode(b"\xc3\xa9", eci=26, mode=3, primary="C5A17B826009", carrier_version=96),
        "binary-controls": encode(b"A\x1d\x1e\x04\x00\xff\x80\xb6\xf1Z", mode=4),
        "multiple-eci": encode(None, mode=4, segments=((b"\xff", 3), (b"\xc3\xa9", 26), (b"\x00\xe9", 3))),
        "opaque-eci": encode(b"\xff\x00", mode=4, eci=900001),
        "invalid-utf8": encode(b"\xff\x00", mode=4, eci=26),
        "enhanced-ecc": encode(b"BARCODE123456789012345678ENHANCED", mode=5),
        "programming-data": encode(b"\x00\xffPROGRAM", mode=6),
        "append-first": encode(b"FIRST", mode=4, append=(0, 2)),
        "append-second": encode(b"SECOND", mode=4, append=(1, 2)),
    }


def damaged(encoded):
    """Return controls with intact finder, damaged orientation or over-capacity data."""
    def matrix(change):
        return tuple(tuple(change(r, c, bit) for c, bit in enumerate(row)) for r, row in enumerate(encoded.matrix))

    # ISO 16023 Figure 5 places secondary words throughout rows 24–32.
    # Leave fixed orientation marks and the finder intact in all RS negatives.
    rng = random.Random(16023)
    secondary = matrix(lambda r, c, b: b ^ rng.randrange(2) if r >= 24 and c < 28 else b)
    # The primary words occupy the inner annulus, not the circular finder or
    # orientation marks. Clear densely populated inner areas plus the secondary damage.
    both = tuple(tuple(0 if (9 <= r <= 23 and 6 <= c <= 21 and (r, c) not in ORIENTATION)
                       else secondary[r][c] for c in range(encoded.columns)) for r in range(encoded.rows))
    return {
        "bare-rings": replace(encoded, matrix=matrix(lambda r, c, b: 0)),
        "invalid-orientation": replace(encoded, matrix=matrix(lambda r, c, b: 0 if (r, c) in ORIENTATION else b)),
        "uncorrectable-secondary": replace(encoded, matrix=secondary),
        "uncorrectable-both": replace(encoded, matrix=both),
    }


def paint(encoded, corners, frame, *, pitch=10):
    """Project retained vector-derived raster into a requested nominal-body quad."""
    label, body, _ = _scenes._label(encoded, pixels_per_module=pitch, show_text=False)
    with label:
        # _project_label returns a detached canvas, even when the warped crop is small.
        with _scenes._project_label(frame, label, _scenes._homography(body, corners)) as projected:
            frame.paste(projected)
    return tuple(canonical_corners(corners))


def scenes():
    """Yield scene name, grayscale image, intended decoded bodies and MaxiCode regions."""
    _maxicode._zint.identity()
    controls = symbols()
    flat = (55, 57, 355, 57, 355, 346, 55, 346)
    for name, encoded in controls.items():
        with Image.new("L", (415, 403), 255) as image:
            body = paint(encoded, flat, image)
            yield name, image, ((encoded, body),), (body,)
    rotated = (325, 56, 467, 301, 211, 467, 56, 203)
    for name, encoded in damaged(controls["binary-controls"]).items():
        with Image.new("L", (523, 523), 255) as image:
            body = paint(encoded, rotated, image)
            yield name, image, (), (body,) if name.startswith("uncorrectable") else ()
    encoded = controls["carrier-numeric"]
    with Image.new("L", (523, 523), 255) as image:
        body = paint(encoded, rotated, image)
        yield "rotated-skewed", image, ((encoded, body),), (body,)
    right = (421, 53, 719, 105, 653, 370, 370, 317)
    with Image.new("L", (770, 424), 255) as image:
        bodies = (paint(encoded, flat, image), paint(encoded, right, image))
        yield "spatial-duplicates", image, tuple((encoded, body) for body in bodies), bodies
    aztec = _aztec.encode(b"AZTEC-CONTROL", compact=True, layers=2)
    with Image.new("L", (770, 424), 255) as image:
        body = paint(encoded, flat, image)
        aztec_body = paint(aztec, right, image)
        yield "mixed-aztec-maxicode", image, ((encoded, body), (aztec, aztec_body)), (body,)
    with Image.new("L", (415, 403), 255) as image:
        body = paint(aztec, flat, image)
        yield "aztec-lookalike", image, ((aztec, body),), ()
