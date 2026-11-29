# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent pixel-level rejection, geometry, and deadline contracts.

These tests call the explicit ABI9 bridge's supplied-region operation: no learned
localization, payload hints, patched clocks or production pattern tables.
"""
from __future__ import annotations

import math
import random
import unittest

from PIL import Image, ImageDraw, ImageChops, ImageFilter

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry import Region, SymbologySelection
from barry.native import NativeScanner
import fixtures


PAYLOAD = "4006381333931"
SIZE = (640, 480)
CENTER = (320, 240)
PPM = 3


def _proposal(corners, *, along=1.0):
    """Use only the independent renderer's physical ink quadrilateral."""
    points = list(zip(corners[::2], corners[1::2]))
    left = ((points[0][0] + points[3][0]) / 2,
            (points[0][1] + points[3][1]) / 2)
    right = ((points[1][0] + points[2][0]) / 2,
             (points[1][1] + points[2][1]) / 2)
    inset = ((right[0] - left[0]) * (1 - along) / 2,
             (right[1] - left[1]) * (1 - along) / 2)
    adjusted = tuple(value for i, (x, y) in enumerate(points)
                     for value in (x + (1 if i in (0, 3) else -1) * inset[0],
                                   y + (1 if i in (0, 3) else -1) * inset[1]))
    return Region(math.floor(min(adjusted[::2])), math.floor(min(adjusted[1::2])),
                  math.ceil(max(adjusted[::2])), math.ceil(max(adjusted[1::2])),
                  adjusted)


def _render(text=PAYLOAD, angle=0):
    return fixtures.render(text, PPM, angle, size=SIZE, center=CENTER)


def _center(corners):
    return sum(corners[::2]) / 4, sum(corners[1::2]) / 4


def _corner_error(actual, expected):
    """Ignore the canonical starting corner, not the physical corner positions."""
    actual_points = list(zip(actual[::2], actual[1::2]))
    expected_points = list(zip(expected[::2], expected[1::2]))
    return min(max(math.dist(actual_points[i], expected_points[(i + shift) % 4])
                   for i in range(4)) for shift in range(4))


class RegionDecodingBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.decoder = NativeScanner()
        self.addCleanup(self.decoder.close)

    def decode(self, image, regions, *, budget_ms=None):
        return self.decoder.decode_regions_gray(
            image.tobytes(), image.width, image.height, image.width,
            tuple(regions), budget_ms=budget_ms)

    def assert_instances(self, result, truth):
        self.assertEqual(sorted(barcode.text for barcode in result.barcodes),
                         sorted(text for text, _ in truth))
        remaining = list(result.barcodes)
        for text, corners in truth:
            candidates = [barcode for barcode in remaining if barcode.text == text]
            self.assertTrue(candidates)
            nearest = min(candidates, key=lambda barcode:
                          math.dist(_center(barcode.corners), _center(corners)))
            self.assertLessEqual(math.dist(_center(nearest.corners), _center(corners)), 4.0,
                                 "same payload at a different location is not this instance")
            self.assertGreaterEqual(nearest.votes, 2)
            self.assertGreaterEqual(nearest.scanlines, nearest.votes)
            remaining.remove(nearest)
        self.assertEqual(remaining, [])

    def test_impossible_ean_left_parity_is_rejected(self):
        # Keep a checksum-valid numeric payload and all three intact guards.
        # Six G digits are not any legal EAN-13 first-digit parity (nor UPC-A).
        text = "0036000291452"
        image, corners = _render(text)
        left, top = round(corners[0]), round(corners[1])
        bottom = round(corners[5])
        start = left + 3 * PPM
        draw = ImageDraw.Draw(image)
        draw.rectangle((start, top, start + 42 * PPM - 1, bottom - 1), fill=255)
        for digit_index, digit in enumerate(text[1:7]):
            for module, bit in enumerate(fixtures.G[int(digit)]):
                if bit == "1":
                    x = start + (7 * digit_index + module) * PPM
                    draw.rectangle((x, top, x + PPM - 1, bottom - 1), fill=0)
        result = self.decode(image, [_proposal(corners)])
        self.assertEqual(result.barcodes, (), "checksum alone cannot legalize impossible parity")

    def test_invalid_ean13_prefix_cannot_masquerade_as_upce(self):
        # The left digits/parity plus center guard also spell UPC-E 14084306.
        # Remaining EAN bars are not a terminal UPC-E quiet zone.
        for angle in (0, 27, 113):
            with self.subTest(angle=angle):
                image, corners = fixtures.render("6408430336662", PPM, angle,
                                                 size=SIZE, center=CENTER, validate=False)
                result = self.decode(image, [_proposal(corners)])
                self.assertEqual(result.barcodes, ())

    def test_destroying_each_guard_rejects_otherwise_intact_payload(self):
        for name, start, stop in (("start", 0, 3), ("center", 45, 50), ("end", 92, 95)):
            with self.subTest(guard=name):
                image, corners = _render()
                left, top = round(corners[0]), round(corners[1])
                bottom = round(corners[5])
                ImageDraw.Draw(image).rectangle(
                    (left + start * PPM, top, left + stop * PPM - 1, bottom - 1),
                    fill=255)
                result = self.decode(image, [_proposal(corners)])
                self.assertEqual(result.barcodes, (),
                                 "an absent guard must not be synthesized from readable digits")

    def test_separate_physical_copies_of_same_payload_survive(self):
        image, truth = fixtures.multiple(repeated=True)
        result = self.decode(image, [_proposal(corners) for _, corners in truth])
        self.assertEqual(len(result.barcodes), 2)
        self.assertEqual(tuple(sorted(barcode.text for barcode in result.barcodes)),
                         (PAYLOAD, PAYLOAD))
        self.assert_instances(result, truth)

    def test_nearby_different_payload_instances_survive(self):
        image, truth = fixtures.multiple(close=True)
        result = self.decode(image, [_proposal(corners) for _, corners in truth])
        self.assertEqual(len(result.barcodes), 2)
        self.assertEqual(sorted(barcode.text for barcode in result.barcodes),
                         ["4006381333931", "5901234123457"])
        self.assert_instances(result, truth)
        ordered = sorted(result.barcodes, key=lambda barcode: barcode.left)
        self.assertLess(ordered[0].right, ordered[1].left,
                        "two nearby bodies must not become one spanning geometry")

    def test_source_clipped_ean_prefix_is_not_upce(self):
        image, corners = _render("9315991022001")
        x, y = corners[:2]
        # Six left digits plus a clipped center/R0 guard imitate valid UPC-E.
        # The image ends in black: no terminal quiet run was observed.
        image = image.crop((round(x - 9 * PPM), round(y),
                            round(x + 51 * PPM), round(corners[5])))
        width, height = image.size
        start = 9. * PPM
        proposal = Region(int(start), 0, width, height,
                          (start, 0., float(width), 0., float(width), float(height),
                           start, float(height)))
        self.assertEqual(self.decode(image, [proposal]).barcodes, ())

    def test_blurred_rotations_decode_from_measured_edges(self):
        for angle in (31, 149, 211):
            with self.subTest(angle=angle):
                image, corners = fixtures.render(PAYLOAD, 2, angle, size=SIZE, center=CENTER)
                image = image.filter(ImageFilter.GaussianBlur(1.2))
                result = self.decode(image, [_proposal(corners)])
                self.assertEqual(tuple(b.text for b in result.barcodes), (PAYLOAD,))
                self.assertGreaterEqual(result.barcodes[0].votes, 2)

    def test_blur_cannot_repair_checksum_by_reversing_profile(self):
        for angle in (31, 149, 211):
            with self.subTest(angle=angle):
                image, corners = fixtures.render("4006381333932", 2, angle,
                                                  size=SIZE, center=CENTER, validate=False)
                image = image.filter(ImageFilter.GaussianBlur(1.2))
                self.assertEqual(self.decode(image, [_proposal(corners)]).barcodes, ())

    def test_uneven_light_does_not_make_checksum_a_digit_selector(self):
        # A low-contrast, unevenly lit specimen that previously returned
        # 5000301333932 instead of rejecting an invalid check digit.
        pitch, left, height = 3, 36.4, 100
        width = 358
        selection = SymbologySelection(["EAN_UPC"])
        for value, expected in ((PAYLOAD, (PAYLOAD,)), ("4006381333932", ())):
            bits = fixtures.encode(value, validate=False)
            row = bytearray(width)
            for x in range(width):
                samples = (math.floor((x + (i + 0.5) / 16 - left) / pitch) for i in range(16))
                ink = sum(0 <= module < len(bits) and bits[module] == "1" for module in samples)
                row[x] = round(255 * (1 - ink / 16))
            patch = Image.frombytes("L", (width, 1), bytes(row)).resize((width, 60))
            image = Image.new("L", (width, height), 255)
            image.paste(patch.filter(ImageFilter.GaussianBlur(0.30)), (0, 20))
            shade = [244 - 76 * x / width + 12 * math.sin(x / width * math.tau * 2)
                     for x in range(width)]
            rng = random.Random("checksum")
            pixels = bytes(round(shade[i % width] - 55 * (1 - pixel / 255) + rng.randint(-1, 1))
                           for i, pixel in enumerate(image.tobytes()))
            right = left + len(bits) * pitch
            quad = (left, 20, right, 20, right, 80, left, 80)
            result = self.decoder.decode_regions_gray(pixels, width, height, width,
                (Region.from_quad(quad, width=width, height=height),), symbologies=selection)
            self.assertEqual(tuple(hit.text for hit in result.barcodes), expected)

    def test_support_lines_need_their_own_quiet_zones(self):
        image, corners = _render()
        image = image.filter(ImageFilter.GaussianBlur(1.8))
        draw = ImageDraw.Draw(image)
        right = round(corners[2])
        # Only the center bilinear line retains a terminal quiet zone. Other
        # rows extend the last guard into black while retaining every digit.
        draw.rectangle((right, 0, right + 6 * PPM, CENTER[1] - 2), fill=0)
        draw.rectangle((right, CENTER[1] + 1, right + 6 * PPM, SIZE[1] - 1), fill=0)
        self.assertEqual(self.decode(image, [_proposal(corners)]).barcodes, ())

    def test_overlapping_oversized_proposals_keep_distinct_barcodes(self):
        images, proposals = [], []
        for text, y in ((PAYLOAD, 150), ("5901234123457", 330)):
            image, corners = fixtures.render(text, PPM, 0, size=SIZE, center=(320, y))
            images.append(image)
            left, right = min(corners[::2]), max(corners[::2])
            top, bottom = y - 175., y + 175.
            proposals.append(Region(math.floor(left), max(0, math.floor(top)),
                                    math.ceil(right), min(SIZE[1], math.ceil(bottom)),
                                    (left, top, right, top, right, bottom, left, bottom)))
        # Actual ink bodies do not overlap; inaccurate learned heights do.
        image = ImageChops.darker(*images)
        result = self.decode(image, proposals)
        self.assertEqual(sorted(b.text for b in result.barcodes),
                         [PAYLOAD, "5901234123457"])

    def test_image_edge_quiet_zones_are_missing_not_synthetic_white(self):
        image, corners = _render()
        bounds = tuple(round(value) for value in (corners[0], corners[1], corners[4], corners[5]))
        cropped = image.crop(bounds)
        width, height = cropped.size
        proposal = Region(0, 0, width, height,
                          (0., 0., float(width), 0., float(width), float(height), 0., float(height)))
        result = self.decode(cropped, [proposal])
        self.assertEqual(tuple(b.text for b in result.barcodes), (PAYLOAD,))
        self.assertLessEqual(result.barcodes[0].left, 1)
        self.assertGreaterEqual(result.barcodes[0].right, width - 1)

    def test_image_validation_rejects_bool_dimensions_and_invalid_buffers(self):
        # True equals integer 1, so these would be valid one-pixel images if
        # the public API accidentally accepted bool as an integer dimension.
        cases = (
            ("bool-width", {"width": True}, ValueError),
            ("bool-height", {"height": True}, ValueError),
            ("bool-stride", {"stride": True}, ValueError),
            ("zero-width", {"width": 0}, ValueError),
            ("negative-height", {"height": -1}, ValueError),
            ("float-width", {"width": 1.0}, ValueError),
            ("float-stride", {"stride": 1.0}, ValueError),
            ("short-stride", {"stride": 0}, ValueError),
            ("dimension-limit", {"height": 65536}, ValueError),
            ("pixel-limit", {"width": 10001, "height": 10000, "stride": 10001}, ValueError),
            ("short-buffer", {"data": b""}, ValueError),
            ("missing-strided-final-pixel", {"data": b"\xff" * 5,
                                              "width": 2, "height": 2, "stride": 4}, ValueError),
            ("mutable-buffer", {"data": bytearray(b"\xff")}, TypeError),
            ("buffer-view", {"data": memoryview(b"\xff")}, TypeError),
        )
        for name, changed, error in cases:
            with self.subTest(case=name):
                arguments = dict(data=b"\xff", width=1, height=1, stride=1)
                arguments.update(changed)
                with self.assertRaises(error):
                    self.decoder.decode_regions_gray(**arguments, regions=(), budget_ms=1)

    def test_budget_options_reject_bools_and_non_integer_or_out_of_range_values(self):
        for budget in (True, False, 0, -1, 1 << 64, 1.0, float("nan"), float("inf"), "1"):
            with self.subTest(budget=repr(budget)):
                with self.assertRaises(ValueError):
                    self.decoder.decode_regions_gray(b"\xff", 1, 1, 1, (), budget_ms=budget)

    def test_valid_one_ms_deadline_returns_no_barcode_and_allows_reuse(self):
        image, corners = _render()
        regions = [_proposal(corners)]
        expired = self.decode(image, regions, budget_ms=1)
        self.assertEqual(expired.barcodes, ())
        self.assertIs(expired.complete, False)
        self.assertEqual(expired.stop_reason, "deadline")
        self.assertEqual(expired.localization_ms, 0)
        self.assertTrue(math.isfinite(expired.elapsed_ms))
        self.assertGreaterEqual(expired.elapsed_ms, 0)
        # Do not assert wall-clock precision: scheduling is not decoder work.
        recovered = self.decode(image, regions)
        self.assertEqual(tuple(barcode.text for barcode in recovered.barcodes), (PAYLOAD,))
        self.assertIs(recovered.complete, True)
        self.assertEqual(recovered.stop_reason, "complete")
        self.assertEqual(expired.barcodes, (), "a later call must not populate the expired result")
        self.assertIs(expired.complete, False)
        self.assertEqual(expired.stop_reason, "deadline")

    def test_guard_refined_width_tracks_body_not_undersized_proposal(self):
        for angle in (0, 31, 119):
            with self.subTest(angle=angle):
                image, corners = _render(angle=angle)
                proposal = _proposal(corners, along=.84)
                result = self.decode(image, [proposal])
                self.assertEqual(tuple(barcode.text for barcode in result.barcodes), (PAYLOAD,))
                barcode = result.barcodes[0]
                # 16% undersizing cuts approximately 23 pixels from each end.
                # Four-pixel corner tolerance admits raster interpolation, not
                # returning the supplied geometry after merely decoding its payload.
                self.assertLessEqual(_corner_error(barcode.corners, corners), 4.0)
                self.assertGreater(_corner_error(proposal.corners, corners), 20.0)
                expected_width = math.dist(corners[:2], corners[2:4])
                points = list(zip(barcode.corners[::2], barcode.corners[1::2]))
                actual_width = max(math.dist(a, b) for a, b in
                                   zip(points, points[1:] + points[:1]))
                self.assertLessEqual(abs(actual_width - expected_width), 5.0)
                expected_bounds = (math.floor(min(corners[::2])), math.floor(min(corners[1::2])),
                                   math.ceil(max(corners[::2])), math.ceil(max(corners[1::2])))
                for actual, expected in zip((barcode.left, barcode.top, barcode.right, barcode.bottom),
                                            expected_bounds):
                    self.assertLessEqual(abs(actual - expected), 5)

    def test_tiny_height_cannot_turn_one_raster_row_into_independent_votes(self):
        original, corners = _render()
        row = CENTER[1]
        image = Image.new("L", SIZE, 255)
        image.paste(original.crop((0, row, image.width, row + 1)), (0, row))
        for height in (.125, .5):
            with self.subTest(proposal_height=height):
                # Every nominal scanline has strong contrast by interpolating
                # the same one ink row. Fractions/thresholds are not additional
                # physical observations even if their float y values differ.
                top, bottom = row + .5 - height / 2, row + .5 + height / 2
                left, right = min(corners[::2]), max(corners[::2])
                tiny = _proposal((left, top, right, top, right, bottom, left, bottom))
                self.assertEqual((tiny.top, tiny.bottom), (row, row + 1))
                result = self.decode(image, [tiny])
                self.assertEqual(result.barcodes, (),
                                 "bilinear aliases of one raster row are not multiline consensus")


if __name__ == "__main__":
    unittest.main()
