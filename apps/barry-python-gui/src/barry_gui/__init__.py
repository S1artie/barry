# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Barry's optional native-library desktop (base imports remain Qt/ML-free)."""


def main(argv=None):
    """Lazily launch the optional desktop with CLI arguments and return its exit status."""
    from .__main__ import main as launch
    return launch(argv)
