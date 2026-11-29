# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Consumer-visible ABI5 supplied-region regressions without running localization.

Fixtures encode standard EAN bars independently of production matching tables.
The supplied proposals come only from the renderer's physical ink geometry.
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError
import math
import unittest

from PIL import Image, ImageDraw, ImageFilter

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry import DecodedBarcode, DecodingResult, Region
from barry.native import NativeScanner
import fixtures


PAYLOAD = "4006381333931"
SIZE = (640, 480)
CENTER = (320, 240)


def _region(corners, *, along=1.0, across=1.0):
    """Shrink physical geometry around its center, without decoder feedback."""
    points = list(zip(corners[::2], corners[1::2]))
    cx = sum(x for x, _ in points) / 4
    cy = sum(y for _, y in points) / 4
    # Physical corner order is left/top, right/top, right/bottom, left/bottom;
    # rotation does not change the renderer's along/across axes.
    ux, uy = (points[1][0] - points[0][0]) / 2, (points[1][1] - points[0][1]) / 2
    vx, vy = (points[3][0] - points[0][0]) / 2, (points[3][1] - points[0][1]) / 2
    shrunk = tuple(value for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                   for value in (cx + a * along * ux + b * across * vx,
                                 cy + a * along * uy + b * across * vy))
    return Region(math.floor(min(shrunk[::2])), math.floor(min(shrunk[1::2])),
                  math.ceil(max(shrunk[::2])), math.ceil(max(shrunk[1::2])), shrunk)


def _render(text=PAYLOAD, angle=0, *, validate=True):
    return fixtures.render(text, 3, angle, size=SIZE, center=CENTER, validate=validate)


def _render_short_bits(bits):
    """Render independently specified EAN-8/UPC-E modules at integer scale."""
    image = Image.new("L", SIZE, 255)
    ppm = 3
    left = CENTER[0] - len(bits) * ppm // 2
    top, bottom = CENTER[1] - 60, CENTER[1] + 60
    draw = ImageDraw.Draw(image)
    for module, black in enumerate(bits):
        if black == "1":
            draw.rectangle((left + module * ppm, top,
                            left + (module + 1) * ppm - 1, bottom - 1), fill=0)
    right = left + len(bits) * ppm
    return image, (float(left), float(top), float(right), float(top),
                   float(right), float(bottom), float(left), float(bottom))


def _scan(decoder, image, regions):
    return decoder.decode_regions_gray(image.tobytes(), image.width, image.height,
                                       image.width, tuple(regions))


def _texts(result):
    return tuple("0" + b.text if b.ean_upc_info is not None and b.ean_upc_info.subtype == "UPC_A" else b.text
                 for b in result.barcodes)


def _signature(result):
    return (result.complete, result.stop_reason,
            tuple((b.text, b.symbology, b.left, b.top, b.right, b.bottom,
                   tuple(b.corners), b.votes, b.scanlines, b.ean_upc_info) for b in result.barcodes))


class RegionDecodingTests(unittest.TestCase):
    def setUp(self):
        # Native construction needs neither Python ML nor checkpoint resources.
        self.decoder = NativeScanner()
        self.addCleanup(self.decoder.close)

    def assert_result(self, result):
        self.assertIsInstance(result, DecodingResult)
        self.assertIsInstance(result.barcodes, tuple)
        self.assertIsInstance(result.complete, bool)
        self.assertTrue(math.isfinite(result.elapsed_ms))
        self.assertGreaterEqual(result.elapsed_ms, 0)
        self.assertEqual(result.localization_ms, 0)
        for barcode in result.barcodes:
            self.assertIsInstance(barcode.corners, tuple)
            self.assertEqual(len(barcode.corners), 8)
            self.assertTrue(all(math.isfinite(value) for value in barcode.corners))
            self.assertTrue(0 <= barcode.left < barcode.right <= SIZE[0])
            self.assertTrue(0 <= barcode.top < barcode.bottom <= SIZE[1])
            self.assertGreaterEqual(barcode.votes, 2, "one physical line is not consensus")
            self.assertGreaterEqual(barcode.scanlines, 2)

    def test_independent_rotated_barcodes(self):
        for angle in (0, 17, 83, 137, 180, 270):
            with self.subTest(angle=angle):
                image, corners = _render(angle=angle)
                result = _scan(self.decoder, image, [_region(corners)])
                self.assert_result(result)
                self.assertEqual(_texts(result), (PAYLOAD,))
                self.assertTrue(result.complete)

    def test_undersized_proposal_does_not_clip_guards(self):
        # A supplied region need not include all quiet zones or the exact outer guards.
        # Shrinking by 10% loses almost five modules at both ends of the body.
        for angle in (0, 31, 119):
            with self.subTest(angle=angle):
                image, corners = _render(angle=angle)
                proposal = _region(corners, along=.90, across=.70)
                result = _scan(self.decoder, image, [proposal])
                self.assert_result(result)
                self.assertEqual(_texts(result), (PAYLOAD,))

    def test_multiline_consensus_survives_damaged_center(self):
        image, corners = _render()
        body = _region(corners)
        # Destroy the middle part of the bar body, so a center-only reader has
        # no valid payload; numerous independent rows above and below remain.
        ImageDraw.Draw(image).rectangle((body.left - 40, CENTER[1] - 8,
                                        body.right + 40, CENTER[1] + 8), fill=255)
        result = _scan(self.decoder, image, [body])
        self.assert_result(result)
        self.assertEqual(_texts(result), (PAYLOAD,))
        self.assertGreaterEqual(result.barcodes[0].votes, 2)

    def test_single_physical_row_is_not_multiline_consensus(self):
        original, corners = _render()
        image = Image.new("L", SIZE, 255)
        y = CENTER[1]
        image.paste(original.crop((0, y, SIZE[0], y + 1)), (0, y))
        result = _scan(self.decoder, image, [_region(corners)])
        self.assert_result(result)
        self.assertEqual(result.barcodes, ())

    def test_checksum_rejected_without_repair(self):
        for angle in (0, 23, 90):
            with self.subTest(angle=angle):
                image, corners = _render("4006381333932", angle, validate=False)
                result = _scan(self.decoder, image, [_region(corners)])
                self.assert_result(result)
                self.assertEqual(result.barcodes, (), "invalid check digit must not be repaired")

    def test_blank_and_stripe_distractors(self):
        proposal = Region(150, 160, 490, 320, (150., 160., 490., 160., 490., 320., 150., 320.))
        for kind in ("white", "gray", "black", "equal-width-stripes", "text-only"):
            with self.subTest(kind=kind):
                image = Image.new("L", SIZE, {"gray": 128, "black": 0}.get(kind, 255))
                draw = ImageDraw.Draw(image)
                if kind == "equal-width-stripes":
                    for x in range(150, 490, 6):
                        draw.rectangle((x, 160, x + 2, 319), fill=0)
                elif kind == "text-only":
                    draw.text((200, 220), PAYLOAD, fill=0)
                result = _scan(self.decoder, image, [proposal])
                self.assert_result(result)
                self.assertEqual(result.barcodes, ())

    def test_padded_stride_ignores_nonimage_bytes(self):
        image, corners = _render(angle=19)
        regions = (_region(corners),)
        packed = _scan(self.decoder, image, regions)
        source = image.tobytes()
        stride = image.width + 37
        # High-contrast padding cannot be interpreted as adjacent image pixels.
        # The final image row deliberately has no trailing padding.
        padding = bytes((0 if i % 2 else 255) for i in range(stride - image.width))
        padded = b"".join(source[y * image.width:(y + 1) * image.width]
                          + (padding if y + 1 < image.height else b"")
                          for y in range(image.height))
        result = self.decoder.decode_regions_gray(padded, image.width, image.height, stride,
                                                  regions)
        self.assert_result(result)
        self.assertEqual(_texts(packed), (PAYLOAD,))
        self.assertEqual(_signature(result), _signature(packed))

    def test_reused_scanner_has_no_stale_payload_or_aliased_results(self):
        first_image, first_corners = _render()
        first = _scan(self.decoder, first_image, [_region(first_corners)])
        self.assertEqual(_texts(first), (PAYLOAD,))
        saved = _signature(first)
        blank = Image.new("L", SIZE, 255)
        empty = _scan(self.decoder, blank, [_region(first_corners)])
        self.assertEqual(empty.barcodes, ())
        second_image, second_corners = _render("5901234123457", angle=37)
        second = _scan(self.decoder, second_image, [_region(second_corners)])
        self.assertEqual(_texts(second), ("5901234123457",))
        self.assertEqual(_signature(first), saved, "later calls mutated a retained result")
        self.assertEqual(_scan(self.decoder, first_image, []).barcodes, ())

    def test_results_and_barcode_records_are_immutable(self):
        image, corners = _render()
        result = _scan(self.decoder, image, [_region(corners)])
        self.assertEqual(_texts(result), (PAYLOAD,))
        with self.assertRaises((AttributeError, FrozenInstanceError, TypeError)):
            result.complete = False
        with self.assertRaises((AttributeError, FrozenInstanceError, TypeError)):
            result.barcodes[0].text = "5901234123457"

    def test_upca_exact_leading_zero_equivalence(self):
        image, corners = _render("0036000291452", angle=11)
        result = _scan(self.decoder, image, [_region(corners)])
        self.assert_result(result)
        self.assertEqual(_texts(result), ("0036000291452",))
        barcode = result.barcodes[0]
        self.assertEqual((barcode.symbology, barcode.ean_upc_info.subtype, barcode.text),
                         ("EAN_UPC", "UPC_A", "036000291452"))

    def test_independent_ean8(self):
        text = "96385074"
        bits = ("101" + "".join(fixtures.L[int(c)] for c in text[:4]) + "01010"
                + "".join(fixtures.R[int(c)] for c in text[4:]) + "101")
        image, corners = _render_short_bits(bits)
        result = _scan(self.decoder, image, [_region(corners)])
        self.assert_result(result)
        self.assertEqual(tuple((b.text, b.symbology, b.ean_upc_info.subtype) for b in result.barcodes),
                         ((text, "EAN_UPC", "EAN_8"),))

    def test_unlimited_blurred_ean8_both_reading_directions_and_timeout_reuse(self):
        text = "96385074"
        bits = ("101" + "".join(fixtures.L[int(c)] for c in text[:4]) + "01010"
                + "".join(fixtures.R[int(c)] for c in text[4:]) + "101")
        original, physical = _render_short_bits(bits)
        original = original.filter(ImageFilter.GaussianBlur(1.8))
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                image, corners = original, physical
                if reverse:
                    image = image.transpose(Image.Transpose.ROTATE_180)
                    corners = tuple(value for x, y in zip(physical[::2], physical[1::2])
                                    for value in (SIZE[0] - x, SIZE[1] - y))
                proposal = _region(corners)
                expired = self.decoder.decode_regions_gray(
                    image.tobytes(), image.width, image.height, image.width,
                    (proposal,), budget_ms=1)
                self.assertEqual(expired.barcodes, ())
                self.assertFalse(expired.complete)
                self.assertEqual(expired.stop_reason, "deadline")
                # Real blurred pixels exercise grayscale consensus without a
                # local 5/35-ms cutoff; this is not a wall-time qualification.
                result = _scan(self.decoder, image, [proposal])
                self.assert_result(result)
                self.assertTrue(result.complete)
                self.assertEqual(result.stop_reason, "complete")
                self.assertEqual(tuple((b.text, b.symbology, b.ean_upc_info.subtype) for b in result.barcodes),
                                 ((text, "EAN_UPC", "EAN_8"),))
                self.assertEqual(expired.barcodes, (), "reuse must not mutate timeout partials")

    def test_independent_upce(self):
        # UPC-E 0 425261 4 expands to UPC-A 042100005264. Number system zero,
        # check digit four selects the standard GLGGLL parity, independently
        # specified here rather than imported from production decoder tables.
        digits, parity = "425261", "GLGGLL"
        bits = ("101" + "".join((fixtures.L if code == "L" else fixtures.G)[int(digit)]
                                for digit, code in zip(digits, parity)) + "010101")
        image, corners = _render_short_bits(bits)
        result = _scan(self.decoder, image, [_region(corners)])
        self.assert_result(result)
        self.assertEqual(tuple((b.text, b.symbology, b.ean_upc_info.subtype) for b in result.barcodes),
                         (("04252614", "EAN_UPC", "UPC_E"),))


class DecodedOverlapTests(unittest.TestCase):

    def test_real_unlimited_nested_fits_decode_one_physical_barcode(self):
        image, corners = _render()
        regions = [_region(corners, across=scale) for scale in (.4, 1.)]
        decoder = NativeScanner()
        self.addCleanup(decoder.close)
        for region in regions:
            self.assertEqual(_texts(_scan(decoder, image, [region])), (PAYLOAD,))
        result = _scan(decoder, image, regions)
        self.assertEqual(_texts(result), (PAYLOAD,))
        self.assertTrue(result.complete)



if __name__ == "__main__":
    unittest.main()
