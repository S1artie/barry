# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Normalize an image and call the Rust scanner through the explicit ABI16 bridge.

Use ``python -m barry IMAGE`` for decoding or add ``--find-regions`` for geometry
only. The native library must already be built; this command never builds,
downloads, loads ML models or falls back to a Python decoder.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter_ns

from barry.results import barcode_payload_display, result_to_dict
from barry import (DATABAR_SUBTYPES, EAN_UPC_SUBTYPES, ITF_SUBTYPES, PDF417_SUBTYPES,
                   QR_SUBTYPES, SUPPLEMENT_POLICIES, SUPPORTED_SYMBOLOGIES,
                   EanUpcOptions, ItfOptions, SymbologySelection, _U64_MAX,
                   _decoding_options, _execution_options)


def main(argv=None) -> int:
    """Run one image operation and print JSON; return 0 on success, 1 on failure.

    argv is an optional argument sequence (None uses process arguments).
    argparse syntax/options errors retain its normal SystemExit behavior.
    CLI duration 0 maps to Python None/unlimited; image decode and scanner
    construction occur before the operation clock. Partial native results are
    successful calls whose completion/stop fields must be inspected separately.
    """
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("image", type=Path)
    parser.add_argument("--find-regions", action="store_true", help="localize without decoding")
    parser.add_argument("--budget-ms", type=int, default=0, help="0 (Unlimited) or positive uint64 milliseconds")
    parser.add_argument("--max-regions", type=int, default=32, help="1..128; default 32")
    parser.add_argument("--symbologies", nargs="*", default=None, metavar="FORMAT",
                        help=("canonical names: " + ", ".join(SUPPORTED_SYMBOLOGIES)
                              + "; omitted means all supported, no names means none"))
    parser.add_argument("--ean-upc-subtypes", nargs="*", choices=EAN_UPC_SUBTYPES, metavar="SUBTYPE",
                        help=("canonical names: " + ", ".join(EAN_UPC_SUBTYPES)
                              + "; omitted means all subtypes, no names means none"))
    parser.add_argument("--ean-upc-supplement", choices=SUPPLEMENT_POLICIES,
                        help="decode-only supplement policy; default IGNORE")
    parser.add_argument("--itf-subtypes", nargs="*", choices=ITF_SUBTYPES, metavar="SUBTYPE",
                        help=("canonical names: " + ", ".join(ITF_SUBTYPES)
                              + "; omitted means all subtypes, no names means none"))
    parser.add_argument("--itf-min-length", type=int, help="decode-only inclusive ITF minimum digits; default 0")
    parser.add_argument("--itf-max-length", type=int, help="decode-only inclusive ITF maximum digits; default unbounded")
    for family, subtypes in (("qr", QR_SUBTYPES), ("pdf417", PDF417_SUBTYPES), ("databar", DATABAR_SUBTYPES)):
        parser.add_argument(f"--{family}-subtypes", nargs="*", choices=subtypes, metavar="SUBTYPE",
                            help=("canonical names: " + ", ".join(subtypes)
                                  + "; omitted means all subtypes, no names means none"))
    parser.add_argument("--databar-read-linked-component", action=argparse.BooleanOptionalAction,
                        help="read linked GS1 DataBar Composite payloads (default: on)")
    parser.add_argument("--participants", type=int, default=0,
                        help="caller-inclusive computation limit; 0 (default) uses min(2, available CPUs); explicit 1..available CPUs overrides it")
    parser.add_argument("--library", type=Path, help="explicit ABI16 shared library path")
    args = parser.parse_args(argv)
    try:
        if type(args.budget_ms) is not int or not 0 <= args.budget_ms <= _U64_MAX:
            raise ValueError("--budget-ms must be in 0..18446744073709551615")
        _decoding_options(args.budget_ms or None, args.max_regions)
        _execution_options(args.participants)
        selected = None
        if any(value is not None for value in (args.symbologies, args.ean_upc_subtypes, args.ean_upc_supplement,
                                               args.itf_subtypes, args.itf_min_length, args.itf_max_length,
                                               args.qr_subtypes, args.pdf417_subtypes, args.databar_subtypes,
                                               args.databar_read_linked_component)):
            selected = SymbologySelection(
                SUPPORTED_SYMBOLOGIES if args.symbologies is None else args.symbologies,
                EanUpcOptions(EAN_UPC_SUBTYPES if args.ean_upc_subtypes is None else args.ean_upc_subtypes,
                              args.ean_upc_supplement or "IGNORE"),
                ItfOptions(ITF_SUBTYPES if args.itf_subtypes is None else args.itf_subtypes,
                           args.itf_min_length, args.itf_max_length),
                qr_subtypes=QR_SUBTYPES if args.qr_subtypes is None else args.qr_subtypes,
                pdf417_subtypes=PDF417_SUBTYPES if args.pdf417_subtypes is None else args.pdf417_subtypes,
                databar_subtypes=DATABAR_SUBTYPES if args.databar_subtypes is None else args.databar_subtypes,
                databar_read_linked_component=args.databar_read_linked_component is not False)
    except ValueError as error:
        parser.error(str(error))
    try:
        from PIL import Image
        from barry.images import frame_from_pillow, load_gray
        from barry.native import NativeScanner

        try:
            with load_gray(args.image) as image:
                # Geometry belongs to this EXIF-oriented frame, not the encoded raster.
                frame = frame_from_pillow(image)
        except (OSError, EOFError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
            print(f"barry: cannot read {args.image}: {error}", file=sys.stderr)
            return 1
        with NativeScanner(args.library, max_participants=args.participants) as scanner:
            backend = scanner.backend_info
            operation = scanner.find_regions_gray if args.find_regions else scanner.scan_gray
            started = perf_counter_ns()
            result = operation(*frame.gray_args,
                               budget_ms=args.budget_ms or None, max_regions=args.max_regions,
                               symbologies=selected)
            wall_ms = (perf_counter_ns() - started) / 1_000_000
        key = "regions" if args.find_regions else "barcodes"
        owned = result_to_dict(result)
        # Snapshot survives context exit; close cannot invalidate JSON payloads.
        document = {
            "backend": "rust", "transport": f"ctypes-abi{backend.abi_version}",
            "options_contract": backend.options_contract,
            "width": frame.width, "height": frame.height,
            "complete": result.complete, "stop_reason": result.stop_reason,
            "api_elapsed_ms": result.elapsed_ms, "wall_ms": wall_ms,
            key: owned[key],
            "execution": owned["execution"],
        }
        if not args.find_regions:
            document["localization_ms"] = result.localization_ms
            for record, barcode in zip(result.barcodes, document["barcodes"]):
                info = barcode["data_bar_info"]
                if info is not None:
                    barcode["display_text"] = barcode_payload_display(record).replace("\x1d", "<GS>")
                    barcode["data_bar_status"] = {
                        "STANDALONE": "Standalone", "LINKED_UNREAD": "Linked component unread — primary only",
                        "CC_A": "CC-A", "CC_B": "CC-B",
                    }[info["linkage"]]
                if record.dotcode_info is not None or record.han_xin_info is not None:
                    barcode["display_text"] = barcode_payload_display(record)
        # ASCII escapes survive legacy redirected streams without losing text.
        # Flush here so an actual pipe or disk failure returns a CLI error.
        print(json.dumps(document, allow_nan=False, ensure_ascii=True), flush=True)
    except ImportError as error:
        print(f"barry: {error}. Image input requires the 'images' extra.", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, TypeError) as error:
        print(f"barry: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
