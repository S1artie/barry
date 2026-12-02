#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Scan one PNG/JPEG; JSON includes physical retail and ITF subtype metadata."""
from __future__ import annotations

import json
import sys
import warnings


def main() -> int:
    """Return usage2, input/native error1, or a truthful complete/partial result0."""
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} IMAGE", file=sys.stderr)
        return 2
    try:
        from PIL import Image
        from barry.frames import validate_dimensions
        from barry.images import frame_from_pillow, load_gray
        from barry.native import NativeScanner
        from barry.results import barcode_payload_display, result_to_dict
        from image_metadata import orientation as metadata_orientation

        expected_orientation = metadata_orientation(sys.argv[1])

        # Inspect before raster allocation; normalization and I/O precede owner creation.
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            # Pillow's soft warning starts below Barry's explicit 100M-pixel limit.
            # Keep its hard error and our header check before raster allocation.
            warnings.filterwarnings("ignore", category=Image.DecompressionBombWarning)
            with Image.open(sys.argv[1]) as encoded:
                if encoded.format not in ("PNG", "JPEG"):
                    raise ValueError("expected a PNG or JPEG image")
                validate_dimensions(*encoded.size, operation="scan_image")
                orientation = encoded.getexif().get(0x0112, 1)
                if type(orientation) is not int or not 1 <= orientation <= 8:
                    raise ValueError("invalid EXIF orientation")
                if orientation != expected_orientation:
                    raise ValueError("codec EXIF orientation differs from validated metadata")
            with load_gray(sys.argv[1]) as image:
                frame = frame_from_pillow(image)
        with NativeScanner() as scanner:
            result = scanner.scan_gray(*frame.gray_args)
        document = result_to_dict(result)
        for record, item in zip(result.barcodes, document["barcodes"], strict=True):
            details = item["maxicode_info"]
            if details is not None:
                if details["mode"] == 6:
                    details["mode_label"] = "Scanner-programming data (not executed)"
                if not details["has_text"]:
                    details["presentation"] = barcode_payload_display(record)
            if item["data_bar_info"] is not None:
                item["display_text"] = record.text.replace("\x1d", "<GS>")
                if item["data_bar_info"]["linkage"] == "LINKED_UNREAD":
                    item["display_linkage"] = "Linked component unread — primary only"
            if record.dotcode_info is not None or record.han_xin_info is not None:
                item["display_text"] = barcode_payload_display(record)
        print(json.dumps({"width": frame.width, "height": frame.height, "result": document},
                         allow_nan=False, indent=2))
        return 0
    except Exception as error:
        print(f"scan_image: {error}; install barry-scanner[images] and select a compatible ABI16 "
              "library with BARRY_NATIVE_LIBRARY if needed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
