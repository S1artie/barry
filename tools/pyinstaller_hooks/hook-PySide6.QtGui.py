# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Keep the ordinary QtGui hook while excluding unused GPL plugin roots.

The widget sample reads images through Pillow and uses the platform's normal
input methods, not Qt PDF rendering or Qt Virtual Keyboard. Excluding their
Python bindings alone does not stop QtGui's native plugin discovery from pulling
in those libraries. Filter the two plugin roots before PyInstaller's subsequent
binary dependency analysis, retaining the upstream collector for everything else.
No installed PyInstaller/Qt files or generated binary dependencies are patched.
"""
from pathlib import Path

from PyInstaller.utils.hooks.qt import add_qt6_dependencies

hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
# Qt prefixes Unix plugins with lib; the unprefixed names cover the same plugin
# convention without treating another image format or input method as optional.
_excluded_plugins = frozenset(("libqpdf", "qpdf", "libqtvirtualkeyboardplugin", "qtvirtualkeyboardplugin"))
binaries = [(source, destination) for source, destination in binaries
            if Path(source).name.split(".", 1)[0] not in _excluded_plugins]
