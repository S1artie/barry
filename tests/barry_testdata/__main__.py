# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Run with ``python -m barry_testdata`` from any working directory."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import SUPPORTED_SYMBOLOGIES, default_count, generate
from ._profiles import _profile_json, resolve_profile
from .special_cases import case_ids, generate_special_cases


def main(argv=None):
    """Parse generator arguments, generate each selected type and print one manifest record per type.

argv=None reads process arguments. Returns 0 on success or 1 on generation failure; argparse handles invalid CLI syntax."""
    parser = argparse.ArgumentParser(description="Generate deterministic barcode images and complete synthetic truth (requires .[dev]).")
    parser.add_argument("--symbology", nargs="+", default=["all"],
                        help="canonical names or all alone (default: all; every family uses bundled Zint from .[dev])")
    parser.add_argument("--corpus", choices=("random", "special", "both"), default="both",
                        help="separate corpora to generate (default: both)")
    parser.add_argument("--count", type=int, default=None,
                        help="random images per selected family (default: 2000 EAN_UPC, 1000 others)")
    parser.add_argument("--seed", type=int, default=None, help="random seed (default: 0)")
    parser.add_argument("--output-dir", default=None,
                        help="output root (default: source checkout build/testdata; required for installed packages)")
    parser.add_argument("--workers", type=int, default=None, help="worker processes (default: available CPU count)")
    parser.add_argument("--profile", type=Path, help="finite, duplicate-key-free generation profile JSON")
    args = parser.parse_args(argv)
    if args.corpus == "special" and any(value is not None for value in
                                       (args.count, args.seed, args.workers, args.profile)):
        parser.error("special-only generation does not accept count, seed, workers or profile")
    if args.count is not None and args.count < 0:
        parser.error("count must be >= 0")
    if args.workers is not None and args.workers < 1:
        parser.error("workers must be >= 1")
    if args.symbology == ["all"]:
        selected = SUPPORTED_SYMBOLOGIES
    else:
        if any(name not in SUPPORTED_SYMBOLOGIES for name in args.symbology):
            parser.error("symbology must contain canonical names, or all alone: " + ", ".join(SUPPORTED_SYMBOLOGIES))
        selected = tuple(dict.fromkeys(args.symbology))
    try:
        profile = (resolve_profile(_profile_json(args.profile) if args.profile is not None else None)["input"]
                   if args.corpus != "special" else None)
        seed = args.seed if args.seed is not None else 0
        for name in selected:
            summary = {"symbology": name}
            if args.corpus != "special":
                count = default_count(name) if args.count is None else args.count
                directory = generate(name, count, seed=seed,
                                     output_dir=args.output_dir, workers=args.workers, profile=profile)
                summary.update(count=count, manifest=str(directory / "manifest.json"))
            if args.corpus != "random":
                special = generate_special_cases(name, output_dir=args.output_dir)
                summary.update(special_cases_count=len(case_ids(name)),
                               special_cases_manifest=str(special / "manifest.json"))
            print(json.dumps(summary, sort_keys=True), flush=True)
    except Exception as error:
        print(f"barry_testdata: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
