# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Scan one or more files serially. Emit one JSON object per analyzed frame."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from barry import SUPPORTED_SYMBOLOGIES, SymbologySelection
from barry.native import NativeScanner


def describe(record):
    payload = record.payload_bytes_or_none
    item = {
        "symbology": record.symbology,
        "text": record.text_or_none,
        "payload_bytes": None if payload is None else list(payload),
        "corners": record.corners,
        "bounds": (record.left, record.top, record.right, record.bottom),
    }
    if record.data_bar_info is not None:
        item["extra_packets"] = [{"identifier": packet.identifier, "bytes": list(packet.bytes)}
                                 for packet in record.data_bar_info.extra_packets]
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--family", action="append", choices=SUPPORTED_SYMBOLOGIES,
                        help="repeat to select several families; omit for all")
    parser.add_argument("--budget-ms", type=int, default=1000, help="per file, including loading; 0 for unlimited")
    args = parser.parse_args()
    if not 0 <= args.budget_ms < 2**64:
        parser.error("--budget-ms must be an unsigned 64-bit integer")
    selection = None if args.family is None else SymbologySelection(args.family)
    try:
        from PIL import Image
        from barry.images import frame_from_pillow, load_gray
    except ImportError as error:
        print(f"Image setup failed: {error}. Install Pillow from pillow.txt first.", file=sys.stderr)
        return 1

    try:
        with NativeScanner() as scanner:
            for index, path in enumerate(args.images):
                submitted = perf_counter()
                try:
                    with load_gray(path) as image:
                        frame = frame_from_pillow(image)
                except (OSError, EOFError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
                    print(f"Cannot read {path}: {error}", file=sys.stderr)
                    return 1
                result = scanner.scan_gray(*frame.gray_args, symbologies=selection,
                                           budget_ms=args.budget_ms or None, submitted_at=submitted)
                # A partial result can still contain committed, independently owned reads.
                print(json.dumps({
                    "index": index, "path": str(path), "width": frame.width, "height": frame.height,
                    "complete": result.complete, "stop_reason": result.stop_reason,
                    "barcodes": [describe(record) for record in result.barcodes],
                }, allow_nan=False), flush=True)
                del frame  # do not retain the previous raster while decoding the next file
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Scanner or output failure: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
