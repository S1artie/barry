# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Construct sidecar identities and synthetic SDK-shaped records for tests."""
import hashlib
from barry.images import load_gray

LIBRARY_HASH = "a" * 64
CALIBRATION_ID = "b" * 64

EAN_UPC_CASES = ((7, "EAN-13", "0042100005264"),
                 (8, "EAN-8", "01234565"),
                 (9, "UPC-A", "042100005264"),
                 (10, "UPC-E", "04252614"))

LINEAR_SDK_CASES = ((2, "Code 39", " 00039 A-Z.$/+% \t"),
                    (17, "Code 93", "\x00\x1d00093 \t\r\n"),
                    (15, "Interleaved 2 of 5", "0000123456"),
                    (21, "ITF-14", "00012345678901"),
                    (22, "Code 11", "00123-456"))


def identity(path):
    image = load_gray(path)
    try:
        return {"source_sha512": hashlib.sha512(path.read_bytes()).hexdigest(),
                "normalized_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
                "width": image.width, "height": image.height}
    finally:
        image.close()


def metadata():
    return {"library_sha256": LIBRARY_HASH,
            "calibration_id": CALIBRATION_ID,
            "coordinate_policy": {"units": "pixels", "geometry_policy": "full-body"},
            "sdk": {"library_sha256": LIBRARY_HASH,
                    "sdk_version": {"number": 1, "text": "synthetic-test-reader"}}}


def sdk_object(corners=None, text="*0428*0450*49", **changes):
    corners = [5.25, 4.5, 31.2, 4.5, 31.2, 20.75, 5.25, 20.75] if corners is None else corners
    obj = {"type": 7, "subtype": 7, "success": True, "success_flag": None,
           "text": text, "geometry_status": "valid", "provenance": "sdk",
           "raw_corners": corners[4:] + corners[:4], "corners": list(corners),
           "expected_match": "masked"}
    obj.update(changes)
    return obj


def sidecar_record(image_identity, *, text="*0428*0450*49"):
    return {"symbology": "EAN-13", "value": text, "sdk_type": 7, "sdk_subtype": 7,
            "corners": [5.25, 4.5, 31.2, 4.5, 31.2, 20.75, 5.25, 20.75],
            "rect": {"left": 5, "top": 4, "right": 32, "bottom": 21},
            "provenance": dict(image_identity, source="synthetic-reader", coverage="positive-only",
                               coordinate_system="exif-normalized-grayscale-pixels",
                               geometry_policy="full-body", sdk_library_sha256=LIBRARY_HASH,
                               sdk_version="synthetic-test-reader", calibration_id=CALIBRATION_ID)}
