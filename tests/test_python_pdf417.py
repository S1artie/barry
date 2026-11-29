# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""PDF metadata and real ctypes cutover using retained writer pixels."""
from dataclasses import FrozenInstanceError
import json
import os
import unittest

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


import barry
from barry.native import NativeScanner
from barry.results import barcode_payload_display, result_to_dict
from barry.geometry import polygon_iou


class Pdf417PublicResultsTests(unittest.TestCase):
    def test_nested_metadata_is_frozen_lossless_and_protocol_ready(self):
        macro = barry.Pdf417MacroInfo(0, "000899", True, (923, 0, 1))
        control = barry.Pdf417ECI(0, 927, 26)
        info = barry.Pdf417Info(b"\0\xff\x80\x1d", False, "compact", 6, 2, 2, 8, 1,
                                 26, (control,), True, macro)
        record = barry.DecodedBarcode("", "PDF417", 1, 1, 7, 7,
            (1., 1., 7., 1., 7., 7., 1., 7.), 1, 0, .01, pdf417_info=info)
        document = result_to_dict(barry.DecodingResult((record,), True, "complete", 1., 0.))
        actual = json.loads(json.dumps(document))["barcodes"][0]["pdf417_info"]
        self.assertEqual(actual["payload_bytes"], [0, 255, 128, 29])
        self.assertEqual(actual["eci_controls"], [[0, 927, 26]])
        self.assertEqual(actual["macro_info"], {"segment_index": 0, "file_id": "000899",
                                               "last_segment": True, "optional_fields": [923, 0, 1]})
        document["barcodes"][0]["pdf417_info"]["payload_bytes"][0] = 42
        self.assertEqual(info.payload_bytes, b"\0\xff\x80\x1d")
        self.assertEqual(info.subtype, "STANDARD")
        for value, field, replacement in ((info, "payload_bytes", b"x"),
                                           (control, "offset", 1), (macro, "file_id", "001")):
            with self.assertRaises(FrozenInstanceError):
                setattr(value, field, replacement)

    def test_available_text_is_verbatim(self):
        for text in ("", " 00\0\x1dé漢字 "):
            info = barry.Pdf417Info(text.encode(), True, "micro", 8, 3, None, 14, 0,
                                     26, (barry.Pdf417ECI(0, 927, 26),), False, None)
            record = barry.DecodedBarcode(text, "PDF417", 1, 1, 7, 7,
                (1., 1., 7., 1., 7., 7., 1., 7.), 1, 0, 0., pdf417_info=info)
            self.assertEqual(barcode_payload_display(record), text)
            self.assertEqual(record.pdf417_info.subtype, "MICROPDF417")


# Immutable Zint 2.15.0 writer facts already retained in
# src/rust/src/pdf417/test_images.rs. No encoder/reader tables are consulted.
FULL = (
    "1111111101010100011110101011110000111101010011110001111010101111000011110101011110000111111101000101001",
    "1111111101010100011110101000010000110101111110111101011111101011000011111101010111000111111101000101001",
    "1111111101010100011101010111111000101110010011000001111000101111001010101000011110000111111101000101001",
    "1111111101010100010101111001111000111011110011001001100100111011110010101111001111000111111101000101001",
    "1111111101010100011010111000001000100011011111000101111101100010001011101011100110000111111101000101001",
    "1111111101010100011110101111010000110111110010001001100011001001111011110101111101100111111101000101001",
)
COMPACT = (
    "111111110101010001111010101111000011110101001111000111101010111100001",
    "111111110101010001111010100001000011010111111011110101111110101100001",
    "111111110101010001110101011111100010111001001100000111100010111100101",
    "111111110101010001010111100111100011101111001100100110010011101111001",
    "111111110101010001101011100000100010001101111100010111110110001000101",
    "111111110101010001111010111101000011011111001000100110001100100111101",
)
MICRO = (
    "11101110101101111110101110011101110101",
    "11100110101010000001001111011100110101",
    "11110110101110100000100111011110110101",
    "11110010101110100011010000011110010101",
    "11100010101110010101111110011100010101",
    "11000010101000011000110010011000010101",
    "11000110101011111101011000011000110101",
    "11000100101000111101000001011000100101",
    "11100100101010000001000001011100100101",
    "11110100101100001011100100011110100101",
    "11110101101010010000111100011110101101",
    "11110101001010111101111000011110101001",
    "11100101001001001111100011011100101001",
    "11101101001001111100001101011101101001",
)


def raster(matrix, row_height):
    width, height, stride = 640, 480, 653
    pixels = bytearray(stride * (height - 1) + width)
    for y in range(height):
        pixels[y * stride:y * stride + width] = b"\xff" * width
    left, top, pitch = 96, 160, 3
    for y, row in enumerate(matrix):
        for x, bit in enumerate(row):
            if bit == "1":
                for dy in range(row_height * pitch):
                    offset = (top + y * row_height * pitch + dy) * stride + left + x * pitch
                    pixels[offset:offset + pitch] = bytes(pitch)
    right, bottom = left + len(matrix[0]) * pitch, top + len(matrix) * row_height * pitch
    region = barry.Region(left, top, right, bottom,
        (float(left), float(top), float(right), float(top), float(right), float(bottom), float(left), float(bottom)))
    return bytes(pixels), width, height, stride, region


@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust",
                     "Actual ctypes surface requires BARRY_TEST_BACKEND=rust")
class ActualPdf417Tests(unittest.TestCase):
    def test_selected_scan_localize_supplied_decode_and_retained_results(self):
        retained = []
        with NativeScanner(max_participants=1) as scanner:
            self.assertEqual(scanner.supported_symbologies, frozenset(barry.SUPPORTED_SYMBOLOGIES))
            for matrix, row_height, variant, payload in (
                (FULL, 3, "full", b"ABCD"),
                (COMPACT, 3, "compact", b"ABCD"),
                (MICRO, 2, "micro", b"\x80\x81\x82\x83"),
            ):
                *image, region = raster(matrix, row_height)
                subtype = "MICROPDF417" if variant == "micro" else "STANDARD"
                options = {"budget_ms": 5000, "symbologies": barry.SymbologySelection(
                    ("PDF417",), qr_subtypes=("MICRO_QR",), pdf417_subtypes=(subtype,), databar_subtypes=("LIMITED",))}
                scan = scanner.scan_gray(*image, **options)
                supplied = scanner.decode_regions_gray(*image, [region], **options)
                localized = scanner.find_regions_gray(*image, **options)
                self.assertTrue(scan.complete)
                self.assertTrue(supplied.complete)
                self.assertTrue(localized.complete)
                self.assertTrue(any(polygon_iou(candidate.corners, region.corners) >= .8
                                    for candidate in localized.regions))
                self.assertEqual(supplied.localization_ms, 0.)
                for result in (scan, supplied):
                    self.assertEqual(len(result.barcodes), 1)
                    record = result.barcodes[0]
                    self.assertEqual((record.symbology, record.pdf417_info.variant, record.pdf417_info.subtype),
                                     ("PDF417", variant, subtype))
                    self.assertEqual(record.pdf417_info.payload_bytes, payload)
                    self.assertEqual(record.text, payload.decode("ascii") if variant != "micro" else "")
                    self.assertEqual(record.pdf417_info.has_text, variant != "micro")
                    retained.append((result, result_to_dict(result)))
                other = "STANDARD" if subtype == "MICROPDF417" else "MICROPDF417"
                for selected in ((), (other,)):
                    excluded = barry.SymbologySelection(("PDF417",), pdf417_subtypes=selected)
                    self.assertEqual(scanner.scan_gray(*image, symbologies=excluded).barcodes, ())
                    if not selected:
                        self.assertEqual(scanner.find_regions_gray(*image, symbologies=excluded).regions, ())
                    self.assertEqual(scanner.decode_regions_gray(*image, [region], symbologies=excluded).barcodes, ())
                self.assertEqual(scanner.decode_regions_gray(
                    *image, [region], symbologies=barry.SymbologySelection(())).barcodes, ())
            self.assertEqual(scanner.scan_gray(b"\xff", 1, 1, 1).barcodes, ())
        for result, snapshot in retained:
            self.assertEqual(result_to_dict(result), snapshot)


if __name__ == "__main__":
    unittest.main()
