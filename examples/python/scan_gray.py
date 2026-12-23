# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read the supplied raw fixture with no image codec or expected-data hints."""
from pathlib import Path
import sys

from barry import GrayFrame
from barry.native import NativeScanner


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} FRAME.gray", file=sys.stderr)
        return 2
    try:
        pixels = Path(sys.argv[1]).read_bytes()
        if len(pixels) != 405 * 100:
            raise ValueError("expected a 405 x 100 grayscale frame, stride 405")
        frame = GrayFrame(pixels, width=405, height=100, stride=405)
        with NativeScanner() as scanner:
            # In a stream, reuse this owner on this thread for successive frames.
            result = scanner.scan_gray(*frame.gray_args)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"scan failed: {error}", file=sys.stderr)
        return 1

    # Committed records remain valid even after the owner has closed.
    print(f"complete={result.complete} stop={result.stop_reason}")
    for record in result.barcodes:
        print(f"{record.symbology} text={record.text_or_none!r} bytes={record.payload_bytes_or_none!r}")
    if not result.barcodes:
        print("completed without a read" if result.complete else "inconclusive partial scan", file=sys.stderr)
        return 1
    if (len(result.barcodes) != 1 or result.barcodes[0].symbology != "CODE_39"
            or result.barcodes[0].text_or_none != "BARRY"):
        print("unexpected fixture result", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
