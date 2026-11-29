# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

from collections import Counter
from copy import deepcopy
import hashlib
import tempfile
import os
import unittest
from pathlib import Path

import barry_testdata as producer
from barry_testdata import _hanxin, _hanxin_vectors, _scenes, special_cases


class HanXinProducerTests(unittest.TestCase):
    def test_fixed_strata_are_present_in_each_camera_slot(self):
        self.assertEqual(Counter(_scenes.CATEGORIES[i % 10] for i in range(1000))["clean"], 200)
        for slot in range(10):
            strata = [_hanxin.coverage(i) for i in range(slot, 1000, 10)]
            for key, expected in (
                ("version", {1, 3, 7, 12}), ("level", {1, 2, 3, 4}), ("mask", {0, 1, 2, 3}),
                ("inverted", {False, True}), ("payload_class", {"numeric", "text", "binary", "utf8", "gb18030"}),
            ):
                self.assertEqual({row[key] for row in strata}, expected, (slot, key))

    def test_forward_mapper_agrees_with_pinned_ordinary_writer(self):
        digits = "00012345"
        bits = _hanxin_vectors.numeric_bits(digits)
        self.assertEqual(bits, "00010000000000000111101100001011011111111110")
        for level in range(1, 5):
            for mask in range(4):
                with self.subTest(level=level, mask=mask):
                    native = _hanxin.encode(digits.encode("ascii"), version=1, level=level, mask=mask)
                    self.assertEqual(_hanxin_vectors.map_v1(bits, level=level, mask=mask), native.matrix)

    def test_tightest_version_one_payloads_fit_without_writer_fallback(self):
        samples = {}
        for index in range(1000):
            recipe = _hanxin.coverage(index)
            if recipe["version"] == 1 and recipe["level"] in (3, 4):
                samples.setdefault((recipe["level"], recipe["payload_class"]), index)
        self.assertEqual(len(samples), 10)
        for (level, kind), index in samples.items():
            with self.subTest(level=level, kind=kind):
                encoded = _hanxin.scheduled(index, 71)
                self.assertEqual((len(encoded.matrix), encoded.han_xin_info.level), (23, level))
                if kind == "utf8":
                    self.assertEqual(encoded.han_xin_info.eci_controls, ((0, 26),))

    def test_named_binary_is_not_gs1_and_geometry_excludes_quiet_zone(self):
        definition = next(case for case in special_cases._CASES["HAN_XIN"]
                          if case["case_id"] == "hanxin-opaque-binary")
        _, reference, _, _, pixels = special_cases._artifact(definition, 0, "witness")
        obj, = reference["objects"]
        self.assertEqual(obj["payload_bytes_hex"], "00ff1d")
        self.assertIsNone(obj["value"])
        self.assertEqual(obj["han_xin_info"], {"version": 3, "level": 3, "mask": 2,
                                              "eci_controls": [], "gs1": False})
        self.assertEqual(obj["corners"], [18, 18, 180, 18, 180, 180, 18, 180])
        stride = reference["image"]["width"]
        self.assertEqual((pixels[17 * stride + 18], pixels[18 * stride + 18]), (0, 255))

    def test_named_report_keeps_han_xin_designs_alongside_other_families(self):
        from generated_smoke_presentation import named_cases
        from generated_special_cases import prepare_special_cases

        with tempfile.TemporaryDirectory() as directory:
            bundle = prepare_special_cases(Path(directory), ("DATA_MATRIX", "HAN_XIN"))
        rows = {row["case_id"]: row for row in named_cases(
            bundle["cases"], ("scan", "decode_regions", "find_regions"))}
        self.assertIn("non-codeword corner", rows["dm-12x12-missing-fixed-diagonal"]["design"])
        self.assertEqual(rows["hanxin-numeric-leading-zero"]["title"], "Han Xin · numeric leading zero")
        self.assertIn("ECI controls: 26 at byte 0", rows["hanxin-utf8-eci"]["design"])
        binary = rows["hanxin-opaque-binary"]
        self.assertIn("no text interpretation", binary["design"])
        self.assertIn("text only when available", binary["expectations"]["decode_regions"])
        self.assertIn("Return geometry only", binary["expectations"]["find_regions"])
        self.assertIn("counted group separators", rows["hanxin-gs1-bwipp-02"]["design"])
        self.assertIn("unsupported ECI", rows["hanxin-gs1-eci-rejected"]["design"])
        self.assertIn("no barcodes", rows["hanxin-gs1-eci-rejected"]["expectations"]["scan"])
        self.assertIn("separate valid numeric print",
                      rows["hanxin-invalid-tag-after-prefix-near-valid"]["design"])

    def test_disk_workers_and_memory_agree_reuse_and_reject_tampering(self):
        family, count, seed = "HAN_XIN", 3, 0
        contract = producer._contract(family, count, seed)
        fingerprint = hashlib.sha256(producer._json_bytes(contract)).hexdigest()
        profile = contract["generation_profile"]["input"]
        self.assertEqual((contract["generator_version"], profile["profile_version"]), (18, 5))
        for field in ("han_xin_encoder", "environment"):
            foreign = deepcopy(contract)
            if field == "environment":
                foreign[field]["imaging_sha256"] = "0" * 64
            else:
                libraries = foreign[field]["native_files"]
                libraries[next(iter(libraries))] = "0" * 64
            with self.assertRaisesRegex(ValueError, "identity"):
                producer._validate_contract(foreign)
        with tempfile.TemporaryDirectory() as output:
            base = Path(output)
            serial = producer.generate(family, count, seed=seed, workers=1, output_dir=base / "serial")
            many = producer.generate(family, count, seed=seed, workers=2, output_dir=base / "parallel")
            self.assertEqual((serial / "manifest.json").read_bytes(), (many / "manifest.json").read_bytes())
            for index, seeds in producer._recipes(family, count, seed):
                artifact = producer._render_artifact(family, count, fingerprint, index, seeds, profile)
                reference = producer._validate_artifact(artifact, contract, fingerprint, index, seeds)
                entry, sidecar, image, _ = artifact
                for root in (serial, many):
                    self.assertEqual((root / entry["reference"]).read_bytes(), sidecar)
                    self.assertEqual((root / entry["image"]).read_bytes(), image)
                self.assertEqual(reference["category"], ("clean", "clean", "packaging")[index])
            sample = producer.load(serial)[0]
            self.assertEqual(sample.barcodes[0].han_xin_info.version, 1)
            watched = sample.image_path
            fixed_timestamp = 1700000000000000000
            os.utime(watched, ns=(fixed_timestamp, fixed_timestamp))
            self.assertEqual(producer.generate(family, count, workers=2, output_dir=base / "serial"), serial)
            self.assertEqual(watched.stat().st_mtime_ns, fixed_timestamp)
            damaged = watched.read_bytes() + b"damaged"
            watched.write_bytes(damaged)
            with self.assertRaisesRegex(ValueError, "modified image"):
                producer.generate(family, count, workers=1, output_dir=base / "serial")
            self.assertEqual(watched.read_bytes(), damaged)
