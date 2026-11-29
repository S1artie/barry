# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Raw consumer input validation independent of campaign preparation."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

class RawPreparationTests(unittest.TestCase):
    def test_raw_input_preserves_padding_and_requires_only_final_row_pixels(self):
        from raw_protocol import image_fields, manifest_entry
        with tempfile.TemporaryDirectory() as directory:
            pixels = bytes([0, 255, 77, 66, 1, 254])
            entry = manifest_entry("anonymous", pixels, 2, 2, 4, Path(directory))
            fields = image_fields(entry)
            self.assertEqual(fields[:3], (2, 2, 4))
            self.assertTrue(Path(fields[3]).samefile(Path(directory) / "anonymous.gray"))
            self.assertEqual(Path(entry["path"]).read_bytes(), pixels)
            with self.assertRaisesRegex(ValueError, "buffer too small"):
                manifest_entry("short", pixels[:-1], 2, 2, 4, Path(directory))

    def test_raw_dimensions_stride_and_name_reject_bool_float_overflow_and_escape(self):
        from raw_protocol import image_fields, manifest_entry
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = manifest_entry("valid", b"x", 1, 1, 1, root)
            image_fields(entry)
            for field, value in (("width", True), ("height", 1.0), ("width", 0), ("height", 65536),
                                 ("stride", False), ("stride", 1.0), ("stride", 0), ("stride", 2**63),
                                 ("path", "relative.gray"), ("path", str(root / "bad\n.gray"))):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    image_fields({**entry, field: value})
            for name in ("../escape", "a/b", "a\\b", "bad\tname", ""):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    manifest_entry(name, b"x", 1, 1, 1, root)
