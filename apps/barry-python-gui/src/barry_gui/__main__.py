# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Launch the installed native desktop; no checkout paths or Python decoder."""
from __future__ import annotations

import argparse
import sys


def main(argv=None):
    """Parse optional image/folder and caller-inclusive participant limit, then run Qt.

    Zero selects automatic allocation; explicit limits are validated before creating
    the window. Missing optional GUI dependencies exit through argparse with status
    2. Return Qt's exit status; opening the initial path does not request inference.
    """
    parser = argparse.ArgumentParser(description="Barry native barcode desktop")
    parser.add_argument("path", nargs="?", help="Initial image or folder (opening does not scan)")
    parser.add_argument("--participants", type=int, default=0,
                        help="caller-inclusive computation limit; Auto/0 (default) uses min(2, available CPUs); explicit 1..available CPUs overrides it")
    args = parser.parse_args(argv)
    from barry import _execution_options
    try:
        _execution_options(args.participants)
    except ValueError as error:
        parser.error(str(error))
    try:
        from PySide6.QtWidgets import QApplication
        from .app import BarryWindow
    except ImportError as error:
        parser.exit(2, f"Barry GUI dependencies unavailable: {error}. Install barry-python-gui.\n")
    application = QApplication.instance() or QApplication(sys.argv[:1])
    application.setApplicationName("Barry")
    application.setOrganizationName("Barry")
    window = BarryWindow(args.path, max_participants=args.participants)
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
