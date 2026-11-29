# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Immutable explicit-export tables and ML-free support import boundaries."""
import dataclasses
import os
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/developer"))
PROJECT_ROOT = Path(__file__).resolve().parents[1]

from barry_developer.decoding_tables import get_gray_tables


class GrayTableTests(unittest.TestCase):
    def test_export_tables_and_nested_arrays_are_immutable(self):
        tables = get_gray_tables()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            tables._positions = None

        def check(value):
            if isinstance(value, np.ndarray):
                self.assertFalse(value.flags.writeable)
                with self.assertRaises(ValueError):
                    value.flat[0] = 0
                with self.assertRaises(ValueError):
                    value.setflags(write=True)
            elif isinstance(value, tuple):
                for item in value:
                    check(item)

        for field in dataclasses.fields(tables):
            check(getattr(tables, field.name))
        self.assertIsInstance(tables._guards, tuple)


    def test_base_reference_native_and_table_imports_remain_ml_free(self):
        root = Path(__file__).resolve().parents[1]
        code = '''
import sys
import barry
import barry_developer.decoding_tables
import barry.native
import barry.reference
assert 'numpy' not in sys.modules
assert 'torch' not in sys.modules
assert not any(name == 'pytra' or name.startswith('pytra.') for name in sys.modules)
'''
        environment = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / 'tools/developer'))
        subprocess.run([sys.executable, '-c', code], cwd=root, env=environment, check=True)




if __name__ == '__main__':
    unittest.main()
