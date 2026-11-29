# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Physical crossing jitter reaches the real supplied-region consumer."""
from __future__ import annotations

import math
import unittest

from PIL import Image

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry.native import NativeScanner
from barry.geometry import polygon_iou
from test_code128_regions import SIZE, proposal, render_runs
from linear_fixtures import code39_crossing_jitter_runs as crossing_jitter_runs


class Code39CrossingRegionTests(unittest.TestCase):
    def setUp(self):
        self.decoder = NativeScanner()
        self.addCleanup(self.decoder.close)

    def decode(self, image, truth):
        return self.decoder.decode_regions_gray(
            image.tobytes(), image.width, image.height, image.width,
            (proposal(truth, height_scale=.35),))

    def test_crossing_jitter_preserves_text_and_observed_body(self):
        # Ten-pixel modules make every shifted edge an integer pixel in the
        # independent renderer. No production codebook or expected sidecar
        # participates in rendering or in the supplied-region call.
        for text in ("S", "ASB"):
            for angle in (0, 37, 180):
                with self.subTest(text=text, angle=angle):
                    image, truth = render_runs(crossing_jitter_runs(text, narrow=10.), angle=angle)
                    result = self.decode(image, truth)
                    self.assertEqual([(record.text, record.symbology) for record in result.barcodes],
                                     [(text, "CODE_39")])
                    record = result.barcodes[0]
                    self.assertGreaterEqual(record.votes, 2)
                    self.assertGreaterEqual(record.scanlines, record.votes)
                    self.assertGreaterEqual(polygon_iou(record.corners, truth), .80)
                    self.assertTrue(math.isfinite(record.fit_error))
                    self.assertEqual(result.localization_ms, 0.)

    def test_crossing_fit_does_not_turn_thresholds_into_physical_votes(self):
        full, truth = render_runs(crossing_jitter_runs("ASB", narrow=10.))
        single = Image.new("L", SIZE, 255)
        single.paste(full.crop((0, 400, SIZE[0], 401)), (0, 400))
        self.assertEqual(self.decode(single, truth).barcodes, ())
        result = self.decode(full, truth)
        self.assertEqual([(record.text, record.symbology) for record in result.barcodes],
                         [("ASB", "CODE_39")])
        retained = result.barcodes[0]
        retained_corners = retained.corners
        self.assertEqual(self.decode(Image.new("L", SIZE, 255), truth).barcodes, ())
        self.assertEqual((retained.text, retained.corners), ("ASB", retained_corners))


if __name__ == "__main__":
    unittest.main()
