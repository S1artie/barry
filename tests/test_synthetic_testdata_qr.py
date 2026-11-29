# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Standard matrix, damage, recipe ownership and unsupported-decoder boundaries."""
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import FrozenInstanceError
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry.geometry import canonical_corners
from barry_testdata import SUPPORTED_SYMBOLOGIES, _contract, _json_bytes, _recipes, generate, load
from barry_testdata import _damage, _encoding, _profiles, _qr, _scenes, _zint


def profile(*, probability=.5):
    result = _profiles.resolve_profile(None)["input"]
    result["physical_damage"]["probability"] = probability
    return result


def members(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class StandardQrTests(unittest.TestCase):
    def test_independent_numeric_golden_matrix(self):
        # python-qrcode 8.2, QRCode(version=1, error_correction=ERROR_CORRECT_L,
        # border=0, mask_pattern=0); QRData('01234567', mode=MODE_NUMBER),
        # optimize=0, make(fit=False). The fixture does not execute the writer.
        rows = (
            "111111100010101111111", "100000100000101000001",
            "101110101010001011101", "101110100000101011101",
            "101110100101101011101", "100000100111001000001",
            "111111101010101111111", "000000001010000000000",
            "111011111010111000100", "001101001001010100010",
            "100000111111011101110", "110101011101110110010",
            "101010111101011100001", "000000001000001000010",
            "111111101110100010001", "100000101000001001011",
            "101110101110101011101", "101110100111010101110",
            "101110101111011100101", "100000101001110111000",
            "111111101101011100101",
        )
        encoded = _qr.encode("01234567", error="L", encoding="ascii",
                             version=1, mask=0)
        self.assertEqual(tuple("".join(map(str, row)) for row in encoded.matrix), rows)

    def test_exact_levels_standard_matrix_and_immutable_owned_bytes(self):
        matrices = set()
        for error in ("L", "M", "Q", "H"):
            encoded = _qr.encode("1", error=error, mask=0, encoding="ascii")
            self.assertEqual((encoded.symbology, encoded.version, encoded.error,
                              encoded.mask, encoded.payload_bytes),
                             ("QR_CODE", 1, error, 0, b"1"))
            self.assertEqual(len(encoded.matrix), 21)
            self.assertTrue(all(len(row) == 21 for row in encoded.matrix))
            self.assertTrue(all(type(cell) is int and cell in (0, 1)
                                for row in encoded.matrix for cell in row))
            # Independently decode the BCH-protected format cells, not only
            # the adapter's error string. QR level bits: L=01 M=00 Q=11 H=10.
            data = {"L": 1, "M": 0, "Q": 3, "H": 2}[error] << 3
            remainder = data
            for _ in range(10):
                remainder = (remainder << 1) ^ (0x537 if remainder >> 9 else 0)
            expected_format = ((data << 10) | remainder) ^ 0x5412
            positions = ([(8, y) for y in range(6)] + [(8, 7), (8, 8), (7, 8)]
                         + [(14 - bit, 8) for bit in range(9, 15)])
            observed_format = sum(encoded.matrix[y][x] << bit
                                  for bit, (x, y) in enumerate(positions))
            self.assertEqual(observed_format, expected_format)
            # Independently specified finder/separator cells from ISO QR layout.
            finder = ("1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111")
            for row, expected in zip(encoded.matrix[:7], finder):
                self.assertEqual("".join(map(str, row[:7])), expected)
                self.assertEqual(row[7], 0)
            matrices.add(encoded.matrix)
            with self.assertRaises(FrozenInstanceError):
                encoded.error = "H"
            with self.assertRaises(TypeError):
                encoded.matrix[0][0] = 0
        self.assertEqual(len(matrices), 4)  # An L request must not be boosted.

    def test_requested_and_automatic_masks_authenticate_both_format_copies(self):
        for error in _qr.LEVELS:
            for mask in (*range(8), None):
                with self.subTest(error=error, mask=mask):
                    encoded = _qr.encode("literal 1234567890\x00 bytes", error=error, mask=mask)
                    size = len(encoded.matrix)
                    data = ({"L": 1, "M": 0, "Q": 3, "H": 2}[error] << 3) | encoded.mask
                    remainder = data
                    for _ in range(10):
                        remainder = (remainder << 1) ^ (0x537 if remainder >> 9 else 0)
                    expected = ((data << 10) | remainder) ^ 0x5412
                    positions = ([(size - 1 - bit, 8) for bit in range(8)]
                                 + [(8, size - 15 + bit) for bit in range(8, 15)])
                    self.assertEqual(sum(encoded.matrix[y][x] << bit
                                         for bit, (x, y) in enumerate(positions)), expected)
                    if mask is not None:
                        self.assertEqual(encoded.mask, mask)
        pristine = _qr.encode("01234567", error="L", version=1, mask=0)
        for mutation in ("copy", "bch", "dimensions", "requested-ecc", "requested-mask", "requested-version"):
            matrix = [list(row) for row in pristine.matrix]
            if mutation in ("copy", "bch"):
                matrix[0][8] ^= 1
                if mutation == "bch":
                    matrix[8][-1] ^= 1
            elif mutation == "dimensions":
                matrix.pop()
            options = {"error": "L", "version": 1, "mask": 0}
            if mutation == "requested-ecc":
                options["error"] = "H"
            elif mutation == "requested-mask":
                options["mask"] = 1
            elif mutation == "requested-version":
                options["version"] = 2
            frozen = tuple(tuple(row) for row in matrix)
            with self.subTest(mutation=mutation), patch.object(_zint, "encode", return_value=frozen):
                with self.assertRaises(ValueError):
                    _qr.encode("01234567", **options)

    def test_exact_eci_assignments_aliases_and_literal_byte_truth(self):
        for encoding, value, assignment in (
                ("us-ascii", " 0\x00 ", 27), ("latin1", " \x00\xff ", 3),
                ("UTF_8", "caf\u00e9\x00\u96ea", 26), ("shift-jis", "\u96ea\x00", 20)):
            with self.subTest(encoding=encoding), patch.object(_zint, "encode", wraps=_zint.encode) as native:
                encoded = _qr.encode(value, encoding=encoding, eci=True)
                self.assertEqual(encoded.value, value)
                self.assertEqual(encoded.payload_bytes, value.encode(encoding))
                self.assertEqual(native.call_args.args, (value.encode(encoding),))
                self.assertEqual(native.call_args.kwargs["eci"], assignment)
        with patch.object(_zint, "encode", wraps=_zint.encode) as native:
            encoded = _qr.encode(" \x00\xff ", encoding="latin1")
            self.assertEqual(encoded.payload_bytes, b" \x00\xff ")
            self.assertNotIn("eci", native.call_args.kwargs)
        with self.assertRaisesRegex(ValueError, "unsupported QR ECI encoding"):
            _qr.encode("text", encoding="utf-16", eci=True)

    def test_capacity_and_invalid_inputs_never_repair_or_switch_to_micro(self):
        for error, capacity in (("L", 2953), ("H", 1273)):
            encoded = _qr.encode("x" * capacity, error=error, encoding="ascii",
                                 version=40, mask=0)
            self.assertEqual((encoded.version, len(encoded.matrix), len(encoded.payload_bytes)),
                             (40, 177, capacity))
            with self.assertRaises(ValueError):
                _qr.encode("x" * (capacity + 1), error=error, encoding="ascii", mask=0)
        for kwargs in ({"error": "l"}, {"error": True}, {"version": "M1"},
                       {"version": True}, {"version": 41}, {"mask": 8}, {"mask": True},
                       {"encoding": "ascii"}, {"eci": 1}, {"encoding": None}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                _qr.encode("caf\u00e9", **kwargs)
        for value in ("", None, b"text", 123):
            with self.assertRaises(ValueError):
                _qr.encode(value)
        with self.assertRaises(TypeError):
            _qr.encode("1", mode="numeric")
        encoded = _qr.encode("caf\u00e9\n\u96ea\x00", encoding="utf-8", eci=True)
        self.assertEqual(encoded.payload_bytes, "caf\u00e9\n\u96ea\x00".encode("utf-8"))
        self.assertTrue(encoded.eci)

    def test_historical_model2_schedule_crosses_levels_lengths_modes_and_camera_categories(self):
        levels, categories, roles = Counter(), Counter(), defaultdict(set)
        for index, seeds in _recipes("QR_CODE", 1000, 0):
            role = _qr.coverage(index)
            self.assertEqual(role["policy_version"], 2)
            # Coverage revisions must not change the original payload draws.
            rng = random.Random(f"qr-payload-v1:{seeds[0]}")
            length = rng.randint(*role["length_bin"])
            alphabet = {"numeric": "0123456789", "alphanumeric": _qr.ALPHANUMERIC,
                        "mixed-ascii": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /:?=&._-\n"}[role["payload_role"]]
            expected = "".join(rng.choice(alphabet) for _ in range(length))
            if role["payload_role"] == "mixed-ascii":
                expected = (("https://example.invalid/" if index % 2 else "record:\n") + expected)[:length]
            self.assertEqual(_qr.make_payload(index, seeds[0]), expected)
            value = _qr.make_payload(index, seeds[0])
            self.assertEqual(value, _encoding.make_payload("QR_CODE", index, seeds[0]))
            self.assertEqual(role["error"], ("L", "M", "Q", "H")[(index // 10) % 4])
            self.assertEqual(role["length_bin"],
                             [[1, 16], [17, 64], [65, 256], [257, 1024]][(index // 40) % 4])
            self.assertEqual(role["payload_role"], ("numeric", "alphanumeric", "mixed-ascii")[(index // 160) % 3])
            self.assertTrue(role["length_bin"][0] <= len(value) <= role["length_bin"][1])
            self.assertEqual(len(value), len(value.encode("ascii")))
            if role["payload_role"] == "numeric":
                self.assertTrue(value.isascii() and value.isdigit())
            elif role["payload_role"] == "alphanumeric":
                self.assertTrue(set(value) <= set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"))
            category = _scenes.CATEGORIES[index % 10]
            roles[role["error"]].add((tuple(role["length_bin"]), role["payload_role"], category))
            levels[role["error"]] += 1
            categories[category] += 1
        self.assertEqual(levels, dict.fromkeys(("L", "M", "Q", "H"), 250))
        self.assertEqual(categories["clean"], 200)
        self.assertEqual({count for name, count in categories.items() if name != "clean"}, {100})
        for crossed in roles.values():
            self.assertEqual(len(crossed), 4 * 3 * 9)
        for index in (0, 10, 20, 30, 40, 80, 120, 160, 320, 479, 999):
            encoded = _qr.scheduled(index, 47)
            metadata = _qr.metadata(encoded)
            self.assertEqual(metadata["error"], _qr.coverage(index)["error"])
            self.assertEqual(metadata["segmentation"], "automatic")
            self.assertNotIn("mode", metadata)
            self.assertEqual(metadata["matrix_size"], [17 + 4 * encoded.version] * 2)
            self.assertEqual(metadata["byte_length"], len(encoded.value.encode("ascii")))

    def test_lazy_dependency_failure_is_actionable_and_linear_contract_is_independent(self):
        with TemporaryDirectory() as temporary, patch.dict(sys.modules, {"zint": None}):
            output = Path(temporary) / "unpublished"
            for symbology in SUPPORTED_SYMBOLOGIES:
                with self.subTest(symbology=symbology), self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2.*install.*dev"):
                    generate(symbology, 0, output_dir=output)
                self.assertFalse(output.exists())
        import zint
        for field in ("__version__", "__upstream_version__"):
            with TemporaryDirectory() as temporary, patch.object(zint, field, "0"):
                output = Path(temporary) / "unpublished"
                for symbology in ("EAN_UPC", "QR_CODE"):
                    with self.subTest(field=field, symbology=symbology), self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2"):
                        generate(symbology, 0, output_dir=output)
                    self.assertFalse(output.exists())
        with patch.object(_zint.metadata, "distribution") as distribution:
            distribution.return_value.version = "0"
            with self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2"):
                _contract("EAN_UPC", 0, 0)
        identity = _contract("QR_CODE", 0, 0)["qr_encoder"]
        self.assertEqual(identity, _contract("EAN_UPC", 0, 0)["linear_encoder"])
        self.assertEqual((identity["version"], identity["upstream_version"]), ("1.2.2", "2.15.0"))
        self.assertTrue(identity["native_files"])
        self.assertTrue(all(len(value) == 64 for value in identity["native_files"].values()))

    @unittest.skipUnless(importlib.util.find_spec("zxingcpp"), "independent optional reader unavailable")
    def test_independent_reader_recovers_clean_levels_and_utf8_eci(self):
        import zxingcpp
        for error in ("L", "M", "Q", "H"):
            encoded = _qr.encode("https://example.invalid/a?b=17\nexact", error=error,
                                 encoding="ascii")
            with _scenes._label(encoded, pixels_per_module=5)[0] as image:
                found = zxingcpp.read_barcode(np.asarray(image))
                self.assertIsNotNone(found)
                self.assertEqual(found.text, encoded.value)
        encoded = _qr.encode("caf\u00e9 \u96ea", error="H", eci=True)
        with _scenes._label(encoded)[0] as image:
            self.assertEqual(zxingcpp.read_barcode(np.asarray(image)).text, encoded.value)
        # A preselected tiny physical defect is not conditioned on reader
        # feedback, and does not assert all random damaged scenes are readable.
        label, body, meta = _scenes._label(encoded)
        with label:
            selected = {"probability": 1, "max_body_fraction": .02,
                        "size_modules": [.5, .5], "marks": [1, 1]}
            recipe = _damage.plan(body, meta["pixels_per_module"], _damage.seed(47),
                                  selected, clean=False)
            _damage.apply(label, recipe)
            self.assertTrue(recipe["marks"])
            found = zxingcpp.read_barcode(np.asarray(label))
            self.assertIsNotNone(found)
            self.assertEqual(found.text, encoded.value)

    def test_matrix_pixels_quiet_border_and_projected_two_axis_geometry(self):
        encoded = _qr.encode("01234567", error="L", version=1, mask=0)
        label, body, meta = _scenes._label(encoded, pixels_per_module=3)
        self.addCleanup(label.close)
        self.assertEqual(body, (12., 12., 75., 12., 75., 75., 12., 75.))
        self.assertEqual(meta["quiet_modules"], [4, 4, 4, 4])
        pixels = np.asarray(label)
        self.assertTrue(np.all(pixels[:96] == 255))
        self.assertTrue(np.all(pixels[-96:] == 255))
        self.assertTrue(np.all(pixels[:, :96] == 255))
        self.assertTrue(np.all(pixels[:, -96:] == 255))
        for y, row in enumerate(encoded.matrix):
            for x, dark in enumerate(row):
                self.assertTrue(np.all(pixels[(y + 4) * 24:(y + 5) * 24,
                                              (x + 4) * 24:(x + 5) * 24] == (0 if dark else 255)))
        forward = np.array(((1.7, -.4, 65.), (.3, 1.3, 20.), (.0003, .0002, 1.)))
        with Image.new("RGB", (260, 240), "white") as background:
            image = _scenes._project_label(background, label, forward)
        self.addCleanup(image.close)
        for y, row in enumerate(encoded.matrix):
            for x, dark in enumerate(row):
                px, py = _scenes._transform_points(forward, (12 + (x + .5) * 3, 12 + (y + .5) * 3))
                self.assertEqual(image.getpixel((int(px), int(py)))[0] < 128, bool(dark))
        projected = _scenes._projected_diagnostics(encoded, body, forward, image.size, 3,
                                                  label_origin=[0, 0], label_size=meta["label_size"])
        self.assertEqual(len(projected["module_axis_min_ppm"]), 2)
        self.assertEqual(projected["min_ppm"], min(projected["module_axis_min_ppm"]))
        self.assertGreater(projected["min_ppm"], 0)
        image, corners, parameters = _scenes.render(encoded, 3, 47, 71, profile(probability=0))
        self.addCleanup(image.close)
        expected = canonical_corners(_scenes._transform_points(np.array(parameters["homography"]),
                                                               parameters["source_body_corners"]))
        np.testing.assert_allclose(corners, expected, atol=1e-9, rtol=0)

    def test_dense_matrix_fits_retail_carton_and_retains_full_body_truth(self):
        encoded = _qr.encode("x" * 1024, error="H", encoding="ascii", version=40)
        image, corners, recipe = _scenes.render(encoded, 5, 47, 71, profile(probability=0))
        self.addCleanup(image.close)
        self.assertEqual(recipe["template"], "retail-carton")
        self.assertEqual(recipe["encoding"]["matrix_size"], [177, 177])
        self.assertEqual(recipe["encoding"]["value"], "x" * 1024)
        self.assertGreater(recipe["projected"]["min_ppm"], 0)
        expected = canonical_corners(_scenes._transform_points(
            np.array(recipe["homography"]), recipe["source_body_corners"]))
        np.testing.assert_allclose(corners, expected, atol=1e-9, rtol=0)


class PhysicalDamageTests(unittest.TestCase):
    def test_all_formats_have_actual_bounded_recorded_damage_and_controls(self):
        policy = profile(probability=1)["physical_damage"]
        kinds = set()
        for name in (*_encoding.LINEAR_SYMBOLOGIES, "QR_CODE"):
            encoded = (_qr.scheduled(320, 47) if name == "QR_CODE" else
                       _encoding.encode(name, _encoding.make_payload(name, 0, 47)))
            label, body, meta = _scenes._label(encoded)
            self.addCleanup(label.close)
            baseline = np.asarray(label).copy()
            for scene_seed in range(8):
                recipe = _damage.plan(body, meta["pixels_per_module"], _damage.seed(scene_seed), policy, clean=False)
                kinds.update(mark["kind"] for mark in recipe["marks"])
                with label.copy() as damaged:
                    _damage.apply(damaged, recipe)
                    changed = np.any(np.asarray(damaged) != baseline, axis=2)
                self.assertGreater(int(changed.sum()), 0)
                self.assertEqual(int(changed.sum()), recipe["covered_body_pixels"])
                self.assertTrue(0 < recipe["covered_body_fraction"] <= .02)
                for mark in recipe["marks"]:
                    self.assertTrue(all(0 < value <= 2 for value in mark["size_modules"]))
                    self.assertTrue(all(body[0] <= x < body[2] and body[1] <= y < body[5]
                                        for x, y in mark["points"]))
                self.assertFalse(_damage.plan(body, meta["pixels_per_module"], _damage.seed(scene_seed),
                                              policy, clean=True)["marks"])
        self.assertEqual(kinds, {"missing-print", "dirt", "debris"})

    def test_probability_and_damage_disabled_leave_all_other_streams_unchanged(self):
        encoded = _encoding.encode("EAN_8", "96385074")
        observed = Counter()
        body = (12., 12., 75., 12., 75., 75., 12., 75.)
        for seed in range(200):
            observed[bool(_damage.plan(body, 3, _damage.seed(seed),
                                      profile()["physical_damage"], clean=False)["marks"])] += 1
        self.assertGreater(observed[True], 50)
        self.assertGreater(observed[False], 50)
        first, corners, before = _scenes._render_components(encoded, 3, 47, 71, profile(probability=1))
        second, same_corners, after = _scenes._render_components(encoded, 3, 47, 71, profile(probability=0))
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        self.assertNotEqual(first.tobytes(), second.tobytes())
        self.assertEqual(corners, same_corners)
        self.assertTrue(before.pop("physical_damage")["marks"])
        self.assertFalse(after.pop("physical_damage")["marks"])
        del before["generation_profile"], after["generation_profile"]
        self.assertEqual(before, after)

    def test_invalid_damage_profiles_fail_before_any_output(self):
        bad = ({"probability": float("nan")}, {"probability": True}, {"probability": 1.1},
               {"max_body_fraction": .02001}, {"max_body_fraction": 0}, {"size_modules": [.5, 3]},
               {"marks": [1, 4]}, {"marks": [1, True]}, {"size_modules": [2, .5]})
        with TemporaryDirectory() as temporary:
            for index, change in enumerate(bad):
                selected = profile()
                selected["physical_damage"].update(change)
                output = Path(temporary) / str(index)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    generate("QR_CODE", 1, output_dir=output, profile=selected)
                self.assertFalse(output.exists())


class QrDatasetTests(unittest.TestCase):
    def test_damaged_linear_serial_parallel_bytes_match(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            selected = profile(probability=1)
            first = generate("CODE_128", 3, seed=29, output_dir=root / "first",
                             workers=1, profile=selected)
            second = generate("CODE_128", 3, seed=29, output_dir=root / "second",
                              workers=2, profile=selected)
            self.assertEqual(members(first), members(second))
            sample = load(first)[2]
            recipe = json.loads(sample.reference_path.read_bytes())["recipe"]["parameters"]
            self.assertTrue(recipe["physical_damage"]["marks"])

    def test_serial_parallel_roots_cache_hashes_and_owned_immutable_records(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            serial = generate("QR_CODE", 5, seed=47, output_dir=root / "serial", workers=1)
            parallel = generate("QR_CODE", 5, seed=47, output_dir=root / "parallel", workers=2)
            self.assertEqual(members(serial), members(parallel))
            samples = load(serial)
            contract = json.loads((serial / "manifest.json").read_bytes())["contract"]
            self.assertEqual(contract["generator_version"], 17)
            self.assertEqual(contract["subtype_weights"], [["MODEL_1", 15], ["MODEL_2", 70], ["MICRO_QR", 15]])
            self.assertEqual(Counter(sample.barcodes[0].qr_subtype for sample in samples),
                             {"MODEL_1": 1, "MODEL_2": 3, "MICRO_QR": 1})
            with self.assertRaises(FrozenInstanceError):
                samples[0].category = "changed"
            before = {p: p.stat().st_mtime_ns for p in serial.rglob("*")}
            with patch("barry_testdata._render_one", side_effect=AssertionError("cache rendered")):
                self.assertEqual(generate("QR_CODE", 5, seed=47, output_dir=root / "serial", workers=2), serial)
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in serial.rglob("*")})
            for sample in samples:
                ref = json.loads(sample.reference_path.read_bytes())
                with sample.image_path.open("rb") as stream:
                    self.assertEqual(hashlib.file_digest(stream, "sha512").hexdigest(), ref["image"]["source_sha512"])
                from barry.images import load_gray
                with load_gray(sample.image_path) as normalized:
                    self.assertEqual(hashlib.sha256(normalized.tobytes()).hexdigest(), ref["image"]["normalized_sha256"])
                self.assertEqual(ref["recipe"]["physical_damage_seed"], _damage.seed(ref["recipe"]["scene_seed"]))
                matrix = ref["recipe"]["parameters"]["encoding"]
                barcode, = sample.barcodes
                self.assertEqual(barcode.symbology, "QR_CODE")
                self.assertEqual((barcode.qr_subtype, barcode.qr_version, barcode.qr_error, barcode.qr_mask),
                                 (matrix["subtype"], matrix["version"], matrix["error"], matrix["mask"]))
                self.assertEqual(barcode.payload_bytes.hex(), ref["objects"][0]["payload_bytes_hex"])
                base_side, step = (9, 2) if barcode.qr_subtype == "MICRO_QR" else (17, 4)
                self.assertEqual(matrix["matrix_size"], [base_side + step * barcode.qr_version] * 2)
            changed = profile(probability=0)
            other = generate("QR_CODE", 0, output_dir=root, profile=changed)
            self.assertNotEqual(other, generate("QR_CODE", 0, output_dir=root))
            altered_identity = deepcopy(_zint.identity())
            name = next(iter(altered_identity["native_files"]))
            altered_identity["native_files"][name] = "a" * 64
            with patch.object(_zint, "identity", return_value=altered_identity):
                drift = generate("QR_CODE", 0, output_dir=root)
            self.assertNotEqual(drift, generate("QR_CODE", 0, output_dir=root))

    def test_rehashed_matrix_subtype_level_coverage_damage_and_seed_are_rejected(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("QR_CODE", 3, seed=7, output_dir=root / "baseline", workers=1,
                                profile=profile(probability=1))
            for mutation in ("matrix", "subtype", "error", "bytes", "coverage", "damage", "seed", "area", "mode"):
                directory = root / mutation
                shutil.copytree(baseline, directory)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                entry = manifest["entries"][2]
                path = directory / entry["reference"]
                reference = json.loads(path.read_bytes())
                parameters = reference["recipe"]["parameters"]
                if mutation == "matrix":
                    parameters["encoding"]["matrix"][0][0] ^= 1
                elif mutation == "subtype":
                    original = parameters["encoding"]["subtype"]
                    changed = "MODEL_1" if original != "MODEL_1" else "MODEL_2"
                    parameters["encoding"]["subtype"] = parameters["qr_coverage"]["subtype"] = changed
                    reference["objects"][0]["qr_subtype"] = changed
                elif mutation == "error":
                    current = parameters["encoding"]["error"]
                    parameters["encoding"]["error"] = "L" if current != "L" else "M"
                elif mutation == "bytes":
                    parameters["encoding"]["payload_bytes_hex"] = "00"
                elif mutation == "coverage":
                    parameters["qr_coverage"]["length_bin"] = [257, 1024]
                elif mutation == "damage":
                    parameters["physical_damage"]["marks"][0]["opacity"] = 0
                elif mutation == "seed":
                    reference["recipe"]["physical_damage_seed"] += 1
                elif mutation == "mode":
                    parameters["encoding"]["mode"] = "byte"
                else:
                    parameters["physical_damage"]["covered_body_fraction"] = .03
                path.write_bytes(_json_bytes(reference))
                entry["reference_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                (directory / "manifest.json").write_bytes(_json_bytes(manifest))
                before = members(directory)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load(directory)
                self.assertEqual(members(directory), before)

    def test_obsolete_input_profiles_cannot_generate_or_publish(self):
        for version in (1, 2, 3, 4):
            selected = profile()
            selected["profile_version"] = version
            if version < 3:
                del selected["physical_damage"]
            with TemporaryDirectory() as temporary:
                output = Path(temporary) / "never-created"
                with self.assertRaises(ValueError):
                    generate("CODE_128", 0, output_dir=output, profile=selected)
                self.assertFalse(output.exists())


def load_tests(loader, tests, pattern):
    """Keep optional third-party reader execution out of the required all lane."""
    import os
    if os.environ.get("BARRY_PUBLIC_TEST_SUITE") != "all":
        return tests

    def required_cases(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from required_cases(item)
            elif item.id() != (__name__ + ".StandardQrTests.test_independent_reader_recovers_clean_levels_and_utf8_eci"):
                yield item

    return unittest.TestSuite(required_cases(tests))


if __name__ == "__main__":
    unittest.main()
