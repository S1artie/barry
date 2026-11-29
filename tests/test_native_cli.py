# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Real native CLI boundaries; no automatic builds or Python reader fallback."""
from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

PROJECT_ROOT = Path(__file__).resolve().parents[1]
HAS_PILLOW = importlib.util.find_spec("PIL") is not None
BLOCK_OPTIONAL = """
import importlib.abc
import sys
class NoOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'numpy', 'PIL', 'pytra', 'barry_core',
                                      'zint', 'segno', 'barcode', 'reportlab'}:
            raise ModuleNotFoundError('optional dependency unavailable: ' + fullname)
sys.meta_path.insert(0, NoOptional())
"""


def command(*arguments, block_optional=False):
    if block_optional:
        script = BLOCK_OPTIONAL + "\nimport runpy\nrunpy.run_module('barry', run_name='__main__')\n"
        invocation = [sys.executable, "-c", script, *map(str, arguments)]
    else:
        invocation = [sys.executable, "-m", "barry", *map(str, arguments)]
    environment = dict(os.environ, PYTHONPATH="")
    return subprocess.run(invocation, cwd=ROOT, env=environment, capture_output=True,
                          text=True, timeout=60)


class NativeCliBoundaryTests(unittest.TestCase):
    def test_base_reference_and_native_bridge_import_without_optional_runtimes(self):
        script = BLOCK_OPTIONAL + """
import barry
import barry.reference
from barry.native import NativeScanner
assert not any(name.split('.')[0] in {'torch', 'numpy', 'PIL', 'pytra', 'barry_core',
                                      'zint', 'segno', 'barcode', 'reportlab'}
               for name in sys.modules)
"""
        result = subprocess.run([sys.executable, "-c", script], cwd=ROOT,
                                env=dict(os.environ, PYTHONPATH=""),
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_help_requires_no_image_or_optional_runtime(self):
        result = command("--help", block_optional=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("GS1_DATABAR", result.stdout)
        self.assertIn("DOTCODE", result.stdout)
        self.assertIn("--ean-upc-subtypes", result.stdout)
        self.assertIn("REQUIRE_2_OR_5", result.stdout)
        self.assertIn("--itf-subtypes", result.stdout)
        self.assertIn("IATA_2_OF_5", result.stdout)
        self.assertIn("--itf-min-length", result.stdout)
        self.assertIn("--itf-max-length", result.stdout)

    def test_invalid_options_fail_before_optional_dependencies(self):
        for arguments in ((), ("missing.png", "--budget-ms", "-1"),
                          ("missing.png", "--budget-ms", str(1 << 64)),
                          ("missing.png", "--budget-ms", "1.5"),
                          ("missing.png", "--max-regions", "0"),
                          ("missing.png", "--max-regions", "129"),
                          ("missing.png", "--participants", "-1"),
                          ("missing.png", "--participants", str(1 << 32)),
                          ("missing.png", "--symbologies", "EAN_13"),
                          ("missing.png", "--symbologies", "ean13"),
                          ("missing.png", "--symbologies", "CODE_39", "--ean-upc-subtypes", "EAN_UPC"),
                          ("missing.png", "--symbologies", "--ean-upc-supplement", "REQUIRE_3"),
                          ("missing.png", "--symbologies", "ITF_14"),
                          ("missing.png", "--itf-subtypes", "ITF"),
                          ("missing.png", "--itf-max-length", "-1"),
                          ("missing.png", "--itf-min-length", str(1 << 31)),
                          ("missing.png", "--symbologies", "QR_CODE",
                           "--itf-min-length", "5", "--itf-max-length", "4"),
                          ("missing.png", "--algorithm", "tensor"),
                          ("missing.png", "--model", "other.pt")):
            with self.subTest(arguments=arguments):
                result = command(*arguments, block_optional=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_missing_image_dependency_is_actionable_not_an_empty_success(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "valid.pgm"
            image.write_bytes(b"P5\n2 1\n255\n\xff\xff")
            result = command(image, block_optional=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("'images' extra", result.stderr)

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_missing_or_invalid_image_cannot_be_reported_as_barcode_absence(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory) / "corrupt.png"
            invalid.write_bytes(b"not an encoded image")
            for path in (Path(directory) / "absent.png", invalid):
                with self.subTest(path=path):
                    result = command(path)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr.strip())

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_missing_explicit_library_does_not_fall_back_to_another_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "valid.pgm"
            image.write_bytes(b"P5\n2 1\n255\n\xff\xff")
            result = command(image, "--library", Path(directory) / "absent-library")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.strip())

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_actual_cli_forwards_large_budget_empty_set_and_execution_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "blank.pgm"
            image.write_bytes(b"P5\n2 1\n255\n\xff\xff")
            for operation in ((), ("--find-regions",)):
                result = command(image, *operation, "--budget-ms", "5000",
                                 "--participants", "1", "--symbologies",
                                 "--itf-subtypes", "IATA_2_OF_5", "--itf-max-length", "0",
                                 "--qr-subtypes", "MICRO_QR", "--pdf417-subtypes", "MICROPDF417",
                                 "--databar-subtypes", "LIMITED")
                self.assertEqual(result.returncode, 0, result.stderr)
                document = json.loads(result.stdout)
                self.assertEqual((document["transport"], document["options_contract"]), ("ctypes-abi15", 6))
                self.assertTrue(document["complete"])
                self.assertEqual(document["execution"]["participant_limit"], 1)
                self.assertLessEqual(document["execution"]["peak_participants"], 1)
                self.assertEqual(document["regions" if operation else "barcodes"], [])

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_retail_cli_distinguishes_defaults_empty_selection_and_decode_only_policy(self):
        from PIL import ImageDraw
        from fixtures import G, L, render

        primary, suffix, pitch = "4006381333931", "05", 4
        image, body = render(primary, pitch, size=(640, 256), center=(284, 128))
        # EAN-2 uses LG parity for 05 (5 % 4 == 1); the attached bars start nine modules away.
        extension = "1011" + L[0] + "01" + G[5]
        start = round(body[2]) + 9 * pitch
        draw = ImageDraw.Draw(image)
        for index, bar in enumerate(extension):
            if bar == "1":
                x = start + index * pitch
                draw.rectangle((x, 60, x + pitch - 1, 191), fill=0)

        with tempfile.TemporaryDirectory() as directory, image:
            path = Path(directory) / "ean-13-with-supplement.png"
            image.save(path)

            def run(*options):
                completed = command(path, "--participants", "1", *options)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                return json.loads(completed.stdout)

            bare, = run()["barcodes"]
            self.assertEqual((bare["symbology"], bare["text"], bare["ean_upc_info"]),
                             ("EAN_UPC", primary, {"subtype": "EAN_13", "supplement": None}))
            decoded, = run("--symbologies", "EAN_UPC", "--ean-upc-subtypes", "EAN_13",
                           "--ean-upc-supplement", "REQUIRE_2")["barcodes"]
            self.assertEqual((decoded["symbology"], decoded["text"], decoded["ean_upc_info"]),
                             ("EAN_UPC", primary + suffix, {"subtype": "EAN_13", "supplement": suffix}))
            optional, = run("--ean-upc-supplement", "READ_IF_FOUND")["barcodes"]
            self.assertEqual((optional["text"], optional["ean_upc_info"]),
                             (decoded["text"], decoded["ean_upc_info"]))
            self.assertEqual(run("--symbologies")["barcodes"], [])
            self.assertEqual(run("--symbologies", "EAN_UPC", "--ean-upc-subtypes")["barcodes"], [])
            self.assertEqual(run("--symbologies", "EAN_UPC", "--ean-upc-supplement", "REQUIRE_5")["barcodes"], [])
            localized = run("--find-regions", "--symbologies", "EAN_UPC", "--ean-upc-subtypes", "EAN_13",
                            "--ean-upc-supplement", "REQUIRE_5")
            self.assertTrue(localized["regions"])
            self.assertNotIn("barcodes", localized)

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_databar_cli_complete_and_cropped_primary_display(self):
        from PIL import Image
        from barry_testdata import _databar, _scenes

        primary = "011311234567890610ABC"
        text = primary + "\x1d21123"
        encoded = _databar.encode("expanded", (("01", "13112345678906"), ("10", "ABC")),
                                  (("21", "123"),), linkage="CC_B")
        raster, _, geometry = _scenes._databar_label(encoded, 4, 34)
        warning = "Linked component unread — primary only"
        with tempfile.TemporaryDirectory() as directory, raster:
            complete_path = Path(directory) / "composite.png"
            cropped_path = Path(directory) / "linked-primary.png"
            with raster.resize(tuple(geometry["label_size"]), Image.Resampling.BOX).convert("L") as label:
                label.save(complete_path)
                y = round(geometry["primary_corners"][1])
                with label.crop((0, y, label.width, label.height)) as body, \
                        Image.new("L", (label.width, label.height), 255) as cropped:
                    cropped.paste(body, (0, label.height - body.height - 16))
                    cropped.save(cropped_path)
            selected = ("--symbologies", "GS1_DATABAR")
            complete = command(complete_path, *selected)
            cropped = command(cropped_path, *selected)
            regions = command(cropped_path, "--find-regions", *selected)
        for result in (complete, cropped, regions):
            self.assertEqual(result.returncode, 0, result.stderr)
        whole, = json.loads(complete.stdout)["barcodes"]
        partial, = json.loads(cropped.stdout)["barcodes"]
        self.assertEqual((whole["symbology"], whole["text"], whole["display_text"]),
                         ("GS1_DATABAR", text, primary + "<GS>21123"))
        self.assertEqual(whole["data_bar_status"], "CC-B")
        self.assertEqual(whole["data_bar_info"], {"layout": "EXPANDED", "data_rows": 1, "linkage": "CC_B",
                         "primary_length": len(primary), "secondary_offset": len(primary) + 1, "extra_packets": []})
        self.assertEqual((partial["text"], partial["display_text"], partial["data_bar_status"]),
                         (primary, primary, warning))
        self.assertEqual(partial["data_bar_info"]["linkage"], "LINKED_UNREAD")
        self.assertIsNone(partial["data_bar_info"]["secondary_offset"])
        self.assertIn(warning, cropped.stdout)
        self.assertNotIn(warning, complete.stdout)
        self.assertNotIn(warning, regions.stdout)
        geometry_only = json.loads(regions.stdout)
        self.assertTrue(geometry_only["regions"])
        self.assertNotIn("barcodes", geometry_only)
        self.assertNotIn("data_bar_info", regions.stdout)

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_dotcode_cli_preserves_binary_payload_without_claiming_text(self):
        from barry_testdata import _dotcode_named, special_cases

        definition, = [entry for entry in _dotcode_named.definitions()
                       if entry["case_id"] == "dotcode-binary-opaque"]
        image, _, _, _ = _dotcode_named.frame(definition, special_cases._renderer("DOTCODE"))
        with tempfile.TemporaryDirectory() as directory, image:
            path = Path(directory) / "dotcode.png"
            image.save(path)
            decoded = command(path, "--symbologies", "DOTCODE")
            localized = command(path, "--find-regions", "--symbologies", "DOTCODE")
        self.assertEqual(decoded.returncode, 0, decoded.stderr)
        self.assertEqual(localized.returncode, 0, localized.stderr)
        record, = json.loads(decoded.stdout)["barcodes"]
        self.assertEqual((record["symbology"], record["text"], record["display_text"]),
                         ("DOTCODE", "", "Binary (4 bytes): 00ff4100"))
        details = record["dotcode_info"]
        self.assertEqual((details["payload_bytes"], details["eci_controls"]), ([0, 255, 65, 0], [[0, 899]]))
        self.assertFalse(details["has_text"])
        self.assertTrue(json.loads(localized.stdout)["regions"])
        self.assertNotIn("dotcode_info", localized.stdout)

    @unittest.skipUnless(HAS_PILLOW, "optional images extra is not installed")
    def test_explicit_timeout_and_native_unlimited_cli_sentinel_remain_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "blank.pgm"
            image.write_bytes(b"P5\n2 1\n255\n\xff\xff")
            for operation in ((), ("--find-regions",)):
                with self.subTest(operation=operation):
                    finite = command(image, *operation, "--budget-ms", "1")
                    unlimited = command(image, *operation, "--budget-ms", "0")
                    self.assertEqual(finite.returncode, 0, finite.stderr)
                    self.assertEqual(unlimited.returncode, 0, unlimited.stderr)
                    expired, complete = json.loads(finite.stdout), json.loads(unlimited.stdout)
                    self.assertFalse(expired["complete"])
                    self.assertEqual(expired["stop_reason"], "deadline")
                    self.assertTrue(complete["complete"])
                    self.assertEqual(complete["stop_reason"], "complete")
                    key = "regions" if operation else "barcodes"
                    self.assertEqual(expired[key], [])
                    self.assertEqual(complete[key], [])
                    for result in (expired, complete):
                        self.assertTrue(math.isfinite(result["api_elapsed_ms"]))
                        self.assertGreaterEqual(result["api_elapsed_ms"], 0)
                        self.assertGreaterEqual(result["wall_ms"], result["api_elapsed_ms"])


if __name__ == "__main__":
    unittest.main()
