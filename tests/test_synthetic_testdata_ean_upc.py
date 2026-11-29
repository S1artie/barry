# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

import hashlib
import json
from collections import Counter
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from barry_testdata import _ean_upc, default_count, generate, load
from barry_testdata.special_cases import generate_special_cases, load_special_cases


class RetailFixtureTests(unittest.TestCase):
    def test_canonical_schedule_balances_subtype_length_and_camera_slots(self):
        cases = Counter(_ean_upc.coverage(i) for i in range(default_count("EAN_UPC")))
        self.assertEqual(cases, {(subtype, length): count for subtype in ("EAN_8", "EAN_13", "UPC_A", "UPC_E")
                                 for length, count in ((0, 250), (2, 125), (5, 125))})
        for slot in range(10):
            self.assertEqual({_ean_upc.coverage(index) for index in range(slot, 2000, 10)}, cases.keys())
        self.assertEqual(default_count("DOTCODE"), 1000)
        with self.assertRaisesRegex(ValueError, "symbology"):
            default_count("UPC_E")

    def test_independent_policy_witness_raster_keeps_observed_gap_quiet_and_short_addon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = generate_special_cases("EAN_UPC", output_dir=tmp)
            records = {case.case_id: case.sample for case in load_special_cases(root)}
            two = records["ean-upc-ean-13-4-05"]
            code, = two.barcodes
            self.assertEqual((code.retail_subtype, code.retail_primary, code.retail_supplement, code.value),
                             ("EAN_13", "4006381333931", "05", "400638133393105"))
            self.assertEqual(code.primary_corners, (66, 12, 636, 12, 636, 122, 66, 122))
            self.assertEqual(code.region.corners, (66, 12, 798, 12, 798, 122, 66, 122))
            with Image.open(two.image_path) as image:
                self.assertEqual(image.getpixel((635, 45)), 0)
                self.assertEqual([image.getpixel((x, 45)) for x in range(636, 678)], [255] * 42)
                self.assertEqual([image.getpixel((x, 45)) for x in (678, 684, 690, 697)], [0, 255, 0, 0])
                self.assertEqual(image.getpixel((678, 21)), 255)
            for name in ("ean-upc-cropped-quiet", "ean-upc-bad-parity", "ean-upc-conflicting-rows"):
                primary, = records[name].barcodes
                self.assertEqual(primary.value, "4006381333931")
                self.assertIsNone(primary.retail_supplement)
            self.assertEqual({c.retail_supplement for c in records["ean-upc-two-copies"].barcodes}, {"05", "00003"})
            self.assertEqual({c.symbology for c in records["ean-upc-nearby-qr"].barcodes}, {"EAN_UPC", "QR_CODE"})

    def test_rehashed_counted_digits_and_projected_geometry_cannot_redefine_truth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = generate("EAN_UPC", 13, seed=0, workers=1, output_dir=Path(tmp))
            samples = load(root)
            self.assertEqual(len(samples), 13)
            manifest_path = root / "manifest.json"
            original_manifest = manifest_path.read_bytes()
            manifest = json.loads(original_manifest)
            entry = manifest["entries"][12]  # EAN-8 with five printed digits
            ref_path = root / entry["reference"]
            original_ref = ref_path.read_bytes()
            for field, value in (("retail_subtype", "UPC_E"), ("retail_supplement", "003"),
                                 ("primary_corners", [0.0] * 8), ("corners", [0.0] * 8)):
                with self.subTest(field=field):
                    changed = json.loads(original_ref)
                    changed["objects"][0][field] = value
                    altered = json.dumps(changed).encode()
                    ref_path.write_bytes(altered)
                    entry["reference_sha256"] = hashlib.sha256(altered).hexdigest()
                    manifest_path.write_text(json.dumps(manifest))
                    with self.assertRaises(ValueError):
                        load(root)
            ref_path.write_bytes(original_ref)
            manifest_path.write_bytes(original_manifest)
            self.assertEqual(load(root), samples)
