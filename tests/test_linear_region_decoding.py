# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent new-format pixels exercise consensus, source extent and reuse.

The run encoders own standard literal patterns, not production lookup helpers.
All geometry comes from the renderer; no photographic sidecars are inference hints.
"""
from __future__ import annotations

import math
import unittest

from PIL import Image, ImageChops

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry.native import NativeScanner
from barry.geometry import polygon_iou
from test_code128_regions import SIZE, proposal, render_runs
from linear_fixtures import code39_runs, code93_ascii_words, code93_runs
from linear_fixtures import itf_runs, itf_enclosing_suffix_runs


def linear_cases():
    return (
        ("code39", code39_runs("0A$% ", narrow=3.), "0A$% ", "CODE_39"),
        ("code93", code93_runs(code93_ascii_words("\x00a_Z\x7f"), scale=3.), "\x00a_Z\x7f", "CODE_93"),
        ("itf", itf_runs("001234", scale=3.), "001234", "ITF"),
        ("itf14", itf_runs("00012345678905", scale=3.), "00012345678905", "ITF"),
        ("short-itf", itf_runs("00", scale=4.), "00", "ITF"),
    )


def mixed_linear_case():
    runs = code39_runs("A", narrow=3.)
    first, a = render_runs(runs, center=(250, 220))
    second, b = render_runs(runs, center=(750, 220))
    third, c = render_runs(code93_runs(code93_ascii_words("b"), scale=3.), center=(500, 600))
    image = ImageChops.darker(ImageChops.darker(first, second), third)
    regions = (proposal(a), proposal(a, height_scale=.75), proposal(b), proposal(c))
    return image, (a, b, c), regions, (("A", "CODE_39"), ("A", "CODE_39"), ("b", "CODE_93"))


class LinearRegionTests(unittest.TestCase):
    def setUp(self):
        self.decoder = NativeScanner()
        self.addCleanup(self.decoder.close)

    def decode(self, image, regions, **options):
        return self.decoder.decode_regions_gray(
            image.tobytes(), image.width, image.height, image.width,
            tuple(regions), **options)

    def test_all_families_recover_source_height_and_exact_owned_text(self):
        for name, runs, text, kind in linear_cases():
            # Undersized learned geometry cannot supply the accepted bar height.
            for angle in (0, 37, 180):
                with self.subTest(name=name, angle=angle):
                    image, truth = render_runs(runs, angle=angle)
                    result = self.decode(image, [proposal(truth, height_scale=.35)])
                    self.assertEqual([(value.text, value.symbology) for value in result.barcodes],
                                     [(text, kind)])
                    record = result.barcodes[0]
                    if kind == "ITF":
                        self.assertEqual(record.itf_info.subtype, "ITF_14" if name == "itf14" else "STANDARD")
                    self.assertGreaterEqual(record.votes, 2)
                    self.assertGreaterEqual(record.scanlines, record.votes)
                    self.assertGreaterEqual(polygon_iou(record.corners, truth), .80)
                    self.assertTrue(math.isfinite(record.fit_error))
                    self.assertEqual(result.localization_ms, 0.)

    def test_checksums_and_one_physical_line_do_not_gain_votes_from_thresholds(self):
        invalid = code93_runs(code93_ascii_words("A"), scale=3., c=0)
        image, truth = render_runs(invalid)
        self.assertEqual(self.decode(image, [proposal(truth)]).barcodes, ())
        for name, runs, _, _ in linear_cases():
            with self.subTest(name=name):
                full, truth = render_runs(runs)
                single = Image.new("L", SIZE, 255)
                single.paste(full.crop((0, 400, SIZE[0], 401)), (0, 400))
                self.assertEqual(self.decode(single, [proposal(truth)]).barcodes, ())

    def test_out_of_frame_white_cannot_replace_observed_quiet(self):
        for name, runs, _, _ in linear_cases():
            with self.subTest(name=name):
                image, truth = render_runs(runs)
                left = math.floor(min(truth[::2]))
                cropped = image.crop((left, 0, image.width, image.height))
                translated = tuple(value - left if index % 2 == 0 else value
                                   for index, value in enumerate(truth))
                self.assertEqual(self.decode(cropped, [proposal(translated)]).barcodes, ())

    def test_partial_and_blank_reuse_do_not_alias_code93_control_text(self):
        _, runs, text, kind = linear_cases()[1]
        image, truth = render_runs(runs, angle=123)
        regions = [proposal(truth)]
        first = self.decode(image, regions)
        self.assertEqual([(value.text, value.symbology) for value in first.barcodes], [(text, kind)])
        retained = first.barcodes[0]
        corners = retained.corners
        partial = self.decode(image, regions, budget_ms=1)
        self.assertEqual((partial.barcodes, partial.stop_reason), ((), "deadline"))
        blank = Image.new("L", SIZE, 255)
        self.assertEqual(self.decode(blank, regions).barcodes, ())
        self.assertEqual((retained.text, retained.symbology, retained.corners), (text, kind, corners))

    def test_mixed_formats_keep_separate_copies_and_deduplicate_one_body(self):
        image, truths, regions, expected = mixed_linear_case()
        result = self.decode(image, regions)
        self.assertEqual(tuple((value.text, value.symbology) for value in result.barcodes), expected)
        self.assertLess(result.barcodes[0].right, result.barcodes[1].left)
        for value, truth in zip(result.barcodes, truths):
            self.assertGreaterEqual(polygon_iou(value.corners, truth), .80)

    def test_itf_source_guard_chain_rejects_its_cleaner_suffix_in_both_directions(self):
        # Literal36/12 has a displaced real start and an exact incidental
        # NNNN start inside pair36, preceded only by wide white data.
        for angle in (0, 180):
            with self.subTest(angle=angle):
                image, truth = render_runs(itf_enclosing_suffix_runs(scale=10.), angle=angle)
                result = self.decode(image, [proposal(truth, height_scale=.4)])
                self.assertEqual([(value.text, value.symbology) for value in result.barcodes],
                                 [("3612", "ITF")])
                record = result.barcodes[0]
                self.assertGreaterEqual(record.votes, 2)
                self.assertGreaterEqual(polygon_iou(record.corners, truth), .80)

    def test_itf_source_guard_chain_preserves_true_separated_equal_text_copies(self):
        runs = itf_runs("3612", scale=6.)
        first, a = render_runs(runs, center=(250, 400))
        second, b = render_runs(runs, center=(750, 400))
        image = ImageChops.darker(first, second)
        result = self.decode(image, [proposal(a), proposal(a, height_scale=.75), proposal(b)])
        self.assertEqual([(value.text, value.symbology) for value in result.barcodes],
                         [("3612", "ITF"), ("3612", "ITF")])
        self.assertLess(result.barcodes[0].right, result.barcodes[1].left)
        for value, truth in zip(result.barcodes, (a, b)):
            self.assertGreaterEqual(polygon_iou(value.corners, truth), .80)



if __name__ == "__main__":
    unittest.main()
