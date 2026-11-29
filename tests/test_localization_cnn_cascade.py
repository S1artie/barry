# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""CNN crop sampling must retain original pixel-center coordinates."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/developer"))


@unittest.skipUnless(importlib.util.find_spec('torch') is not None, 'optional ml extra is not installed')
class CnnCropTests(unittest.TestCase):

    def test_fractional_crop_maps_back_to_source_with_unpadded_final_row(self):
        from barry_developer.validation_cascade import _crop_tensor
        pixels = bytes((0, 51, 102, 77, 88, 153, 204, 255))
        tensor, (sx, sy, ox, oy) = _crop_tensor(pixels, 3, 2, 5, (.5, 0., 2.5, 2.))
        self.assertAlmostEqual(float(tensor[0, 0, 160, 160]), .503125, places=6)
        # Canvas pixel (160,160) is sampled at its center, not its upper-left
        # corner; nonzero crop origin must be subtracted exactly once.
        self.assertAlmostEqual((160.5 - ox) / sx, 1.50390625)
        self.assertAlmostEqual((160.5 - oy) / sy, 1.00390625)
        self.assertEqual(float(tensor[0, 0, 0, 0]), 1.)
        self.assertEqual(pixels, bytes((0, 51, 102, 77, 88, 153, 204, 255)))

    def test_stretch_fractional_crop_keeps_independent_source_axes_and_final_row(self):
        from barry_developer.validation_cascade import _crop_tensor
        width, height, stride = 7, 4, 9
        data = b"".join(bytes(13*x + 17*y for x in range(width))
                        + (b"\xe9\xe9" if y < height-1 else b"")
                        for y in range(height))
        pixels, (sx, sy, ox, oy) = _crop_tensor(
            data, width, height, stride, (.5, .5, 6.5, 3.5), sampling="stretch")
        row, column = 128, 192
        source_x = .5 + (column-32+.5)*6/256
        source_y = .5 + (row-32+.5)*3/256
        expected = (13*(source_x-.5) + 17*(source_y-.5))/255
        self.assertAlmostEqual(float(pixels[0, 0, row, column]), expected, places=6)
        self.assertAlmostEqual((column+.5-ox)/sx, source_x)
        self.assertAlmostEqual((row+.5-oy)/sy, source_y)
        self.assertAlmostEqual(sx*6, 256)
        self.assertAlmostEqual(sy*3, 256)




def load_tests(loader, tests, pattern):
    """Exclude optional model execution from the ordinary all-lane discovery."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") == "all":
        return unittest.TestSuite()
    return tests


if __name__ == '__main__':
    unittest.main()
