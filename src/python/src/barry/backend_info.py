# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Inspect the selected Barry native product without constructing a scanner."""
import argparse
import json
from pathlib import Path
import sys

from barry.errors import BackendError
from barry.native import inspect_backend


def main(argv: list[str] | None = None) -> int:
    """Print the checked library identity as JSON, or a diagnostic to stderr."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, help="explicit shared library (overrides BARRY_NATIVE_LIBRARY)")
    args = parser.parse_args(argv)
    try:
        info = inspect_backend(args.library)
    except BackendError as error:
        print(f"{error.code}: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"path": str(info.path), "platform_key": info.platform_key,
                      "abi_version": info.abi_version, "options_contract": info.options_contract,
                      "capability_mask": info.capability_mask}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
