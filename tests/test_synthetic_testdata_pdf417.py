# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Stacked construction/byte/geometry/replay behavior, independent of readers.

Real-writer cases require explicit pinned Zint provisioning. No writer is
installed and no production/native scanner participates in this suite.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry.images import load_gray
from barry_testdata import (_contract, _json_bytes, _recipes,
                            _validate_contract, generate, load)
from barry_testdata import _pdf417 as pdf, _profiles, _scenes, _zint


def members(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def historical_micro_contract(current):
    """Retain the producer-14 Micro-only envelope, not a live writer selector."""
    contract = dict(current, symbology="MICROPDF417", generator_version=14, pdf417_coverage_version=1)
    contract["sources"] = {name: digest for name, digest in current["sources"].items()
                           if name != "_family_mix"}
    del contract["subtype_weights"]
    return contract


class StackedPolicyTests(unittest.TestCase):
    def test_historical_balanced_thousand_schedule_and_legal_capacity_catalog(self):
        roles = [pdf.coverage(i, policy_version=1) for i in range(1000)]
        self.assertEqual(Counter(role["variant"] for role in roles), {"full": 500, "compact": 500})
        for category in set(_scenes.CATEGORIES):
            self.assertEqual(Counter(role["variant"] for i, role in enumerate(roles)
                                     if _scenes.CATEGORIES[i % 10] == category),
                             {"full": 100 if category == "clean" else 50,
                              "compact": 100 if category == "clean" else 50})
        for variant in ("full", "compact"):
            selected = [role for role in roles if role["variant"] == variant]
            self.assertEqual({r["ecc"] for r in selected}, set(range(9)))
            self.assertEqual({r["row_height"] for r in selected}, {3, 4, 6})
            self.assertTrue(any(r["columns"] == 1 for r in selected))
            self.assertTrue(any(r["columns"] == 30 for r in selected))
            self.assertTrue(any(r["rows"] == 3 for r in selected))
            self.assertTrue(any(r["rows"] == 90 for r in selected))
            self.assertTrue(any(r["rows"] * r["columns"] == 928 for r in selected))
        kinds = set()
        for index, seeds in _recipes("PDF417", 1000, 0):
            role = roles[index]
            payload, eci, encoding = pdf.scheduled_input(index, seeds[0], policy_version=1)
            self.assertGreaterEqual(role["data_codewords"], 1)
            self.assertLessEqual(role["rows"] * role["columns"], 928)
            self.assertIs(type(payload), bytes)
            self.assertTrue(payload)
            kinds.add(role["role"])
            self.assertEqual(eci == 26, role["role"] == "utf8")
            if encoding is not None:
                self.assertEqual(payload.decode(encoding).encode(encoding), payload)
        self.assertEqual(kinds, set(pdf.ROLES))
        self.assertNotEqual(next(_recipes("PDF417", 3, 0)), next(_recipes("PDF417", 1000, 0)))

    def test_historical_micro_first_thirty_four_cycles_cover_every_category_size(self):
        expected = {(1, r) for r in (11, 14, 17, 20, 24, 28)}
        expected |= {(2, r) for r in (8, 11, 14, 17, 20, 23, 26)}
        expected |= {(3, r) for r in (6, 8, 10, 12, 15, 20, 26, 32, 38, 44)}
        expected |= {(4, r) for r in (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44)}
        self.assertEqual(len(expected), 34)
        for category in set(_scenes.CATEGORIES):
            roles = [pdf.coverage(i, "MICROPDF417") for i in range(340)
                     if _scenes.CATEGORIES[i % 10] == category]
            self.assertEqual({(r["columns"], r["rows"]) for r in roles}, expected)
            self.assertEqual({r["row_height"] for r in roles}, {2, 3, 4})
            self.assertEqual({r["role"] for r in roles}, {"size-witness"})
        # Small counts really are smaller coverage, not a claim of all sizes.
        self.assertEqual(len({pdf.coverage(i, "MICROPDF417")["witness_index"] for i in range(20)}), 2)
        roles = [pdf.coverage(i, "MICROPDF417") for i in range(340, 1000)]
        self.assertEqual({r["role"] for r in roles}, set(pdf.ROLES))
        self.assertEqual({r["columns"] for r in roles}, {1, 2, 3, 4})

    def test_illegal_options_and_undeclared_text_fail_before_writer(self):
        invalid = ((b"", {}), ("text", {}), (b"A", {"variant": "truncated"}),
                   (b"A", {"columns": True}), (b"A", {"columns": 31}),
                   (b"A", {"rows": 2}), (b"A", {"rows": 90, "columns": 30}),
                   (b"A", {"ecc": 9}), (b"A", {"ecc": True}),
                   (b"A", {"rows": 3, "columns": 1, "ecc": 8}),
                   (b"A", {"row_height": 2}), (b"A", {"eci": True}),
                   (b"\xff", {"encoding": "ascii"}), (b"\xff", {"encoding": "utf-8", "eci": 26}),
                   (b"A", {"encoding": "utf-8"}), (b"A", {"encoding": "guess"}),
                   (b"A", {"encoding": "ascii", "eci": 999}))
        with patch.object(_zint, "encode", side_effect=AssertionError("writer reached")):
            for payload, options in invalid:
                with self.subTest(options=options), self.assertRaises(ValueError):
                    pdf.encode(payload, **({"columns": 2, "rows": 8, "ecc": 0} | options))
            for options in ({"rows": 8}, {"ecc": 0}, {"columns": 5}, {"row_height": 6}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    pdf.encode(b"A", **({"variant": "micro", "columns": 2} | options))
        with patch.object(_zint.metadata, "distribution", side_effect=_zint.metadata.PackageNotFoundError), TemporaryDirectory() as temporary:
            root = Path(temporary) / "pdf417"
            with self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2"):
                generate("PDF417", 0, output_dir=root)
            self.assertFalse(root.exists())

    def test_malformed_modules_and_layout_changes_are_not_admitted(self):
        symbol = pdf.encode(b"ABC", columns=2, rows=8, ecc=0)
        matrix = symbol.matrix
        self.assertEqual(pdf._validate_matrix(matrix, "full", 2, 8), 2)
        missing_start = ((0,) + matrix[0][1:],) + matrix[1:]
        missing_stop = matrix[:-1] + (matrix[-1][:-1] + (0,),)
        invalid_bit = (matrix[0][:20] + (2,) + matrix[0][21:],) + matrix[1:]
        for bad in ((), matrix[:-1], matrix + matrix[:1], (matrix[0][:-1],) + matrix[1:],
                    missing_start, missing_stop, invalid_bit):
            with self.subTest(matrix=bad[:1]), patch.object(_zint, "encode", return_value=bad), self.assertRaises(ValueError):
                pdf.encode(b"ABC", columns=2, rows=8, ecc=0)
        with self.assertRaises(ValueError):
            pdf._validate_matrix(matrix, "compact", 2, 8)
        with self.assertRaises(ValueError):
            pdf._validate_matrix(((1,),), "micro", 1)

    def test_writer_warnings_and_failures_are_errors_not_fallbacks(self):
        for diagnostic in (464, 465, 467, 469, 470, 474, 745, 746):
            for severity in ("Warning", "Error"):
                error = RuntimeError(f"{severity} {diagnostic}: capacity rejected")
                with self.subTest(diagnostic=diagnostic, severity=severity), \
                        patch.object(_zint, "encode", side_effect=error) as writer:
                    with self.assertRaises(pdf.CapacityError):
                        pdf.encode(b"A", columns=2, rows=8, ecc=0)
                    self.assertEqual(writer.call_count, 1)
        for detail in ("Error 999: failure", "Warning 247: invalid ECI", "Error 1464: unrelated", "native failure"):
            with self.subTest(detail=detail), patch.object(_zint, "encode", side_effect=RuntimeError(detail)):
                with self.assertRaises(ValueError) as raised:
                    pdf.encode(b"A", columns=2, rows=8, ecc=0)
                self.assertNotIsInstance(raised.exception, pdf.CapacityError)

    def test_witness_discovery_aborts_noncapacity_writer_failures(self):
        with patch.object(pdf, "_CATALOG", None), patch.object(pdf, "identity", return_value={}), \
                patch.object(pdf, "encode", side_effect=ValueError("unrelated native failure")) as writer:
            with self.assertRaisesRegex(ValueError, "unrelated native failure"):
                pdf.witness_catalog()
            self.assertEqual(writer.call_count, 1)

    def test_profile_five_preserves_old_effects_geometry_and_reader_contracts(self):
        current = _profiles.resolve_profile(None)
        old_input = deepcopy(current["input"])
        old_input["profile_version"] = 4
        old = _profiles.resolve_profile(old_input)
        self.assertEqual(current["categories"], old["categories"])
        self.assertEqual(current["physical_damage"], old["physical_damage"])
        geometry = deepcopy(current["geometry"])
        for name in pdf.SYMBOLOGIES:
            self.assertEqual(geometry["label_frame_fraction"].pop(name), old["geometry"]["label_frame_fraction"]["DATA_MATRIX"])
        self.assertEqual(geometry, old["geometry"])
        contract = _contract("CODE_128", 0, 0)
        contract["generator_version"] = 7
        contract["sources"].pop("_pdf417")
        contract["generation_profile"] = old
        for name in ("EAN_8", *pdf.SYMBOLOGIES):
            forged = deepcopy(contract)
            forged["symbology"] = name
            with self.assertRaisesRegex(ValueError, "obsolete generator version"):
                _validate_contract(forged)
        with TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                generate("CODE_128", 0, output_dir=temporary, profile=old_input)
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_obsolete_producer_seven_is_rejected_writer_free_and_read_only(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "images").mkdir()
            contract = _contract("PDF417", 0, 0)
            contract["generator_version"] = 7
            fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
            (root / "manifest.json").write_bytes(_json_bytes({"schema_version": 1,
                "kind": "synthetic-barcode-dataset", "status": "complete", "contract": contract,
                "contract_sha256": fingerprint, "entries": []}))
            before = snapshot(root)
            with patch.object(_zint, "identity", side_effect=AssertionError("obsolete writer")), \
                    patch("barry_testdata._scenes.render", side_effect=AssertionError("obsolete render")):
                with self.assertRaisesRegex(ValueError, "obsolete generator version"):
                    load(root)
            self.assertEqual(snapshot(root), before)


class StackedWriterTests(unittest.TestCase):
    def test_full_compact_independent_fixed_structure_and_exact_binary_eci(self):
        for variant in ("full", "compact"):
            for payload, eci, encoding in ((b"ABC", None, "ascii"), (b"\x00\t\n\xff\x80", None, None),
                                           ("é".encode("utf-8"), 26, "utf-8"), (b"\xe9", 3, "iso-8859-1")):
                encoded = pdf.encode(payload, variant=variant, rows=12, columns=4, ecc=2,
                                     eci=eci, encoding=encoding, row_height=4)
                self.assertEqual(encoded.payload_bytes, payload)
                self.assertEqual(encoded.bit_width, 137 if variant == "full" else 103)
                self.assertEqual(encoded.ecc_codewords, 8)
                self.assertEqual(encoded.value, payload.decode(encoding) if encoding is not None else None)
                self.assertEqual(encoded.matrix[0][:17], tuple(map(int, "11111111010101000")))
                if variant == "full":
                    self.assertTrue(all(row[-18:] == tuple(map(int, "111111101000101001")) for row in encoded.matrix))
                else:
                    self.assertTrue(all(row[-1] == 1 for row in encoded.matrix))
                with self.assertRaises(FrozenInstanceError):
                    encoded.rows = 4
                saved = encoded.matrix
                pdf.encode(b"OTHER", variant=variant, columns=2)
                self.assertEqual(saved, encoded.matrix)
                self.assertTrue(all(type(row) is tuple for row in saved))
                with self.assertRaises(TypeError):
                    saved[0][0] = 0
        with self.assertRaises(pdf.CapacityError):
            pdf.encode(b"A" * 100, rows=3, columns=2, ecc=0)
        with self.assertRaises(pdf.CapacityError):
            pdf.encode(b"A" * 1000, variant="micro", columns=1)

    def test_all_micro_witnesses_reconstruct_and_workers_consume_catalog(self):
        catalog = pdf.witness_catalog()
        self.assertEqual(len(catalog["witnesses"]), 34)
        self.assertEqual(catalog["writer"], pdf.identity())
        for witness in catalog["witnesses"]:
            encoded = pdf.encode(bytes.fromhex(witness["payload_hex"]), variant="micro", columns=witness["columns"])
            self.assertEqual((encoded.rows, encoded.columns), (witness["rows"], witness["columns"]))
            self.assertEqual(pdf.matrix_sha256(encoded.matrix), witness["matrix_sha256"])
            self.assertEqual(encoded.ecc_codewords, witness["ecc_codewords"])
            self.assertIsNone(encoded.ecc)
        pdf.install_witness_catalog(catalog)
        # No discovery is needed to consume supplied witnesses.
        with patch.object(pdf, "witness_catalog", side_effect=AssertionError("rediscovered")):
            for cycle in range(34):
                encoded = pdf.scheduled(cycle * 10, 47, "MICROPDF417")
                self.assertEqual(encoded.rows, catalog["witnesses"][cycle]["rows"])
        changed = deepcopy(catalog)
        changed["witnesses"][0]["length"] += 1
        with self.assertRaises(ValueError):
            pdf.install_witness_catalog(changed)
        changed = deepcopy(catalog)
        changed["witnesses"][0]["rows"] += 1
        with self.assertRaises(ValueError):
            pdf.coverage(0, "MICROPDF417", catalog=changed)

    def test_every_default_schedule_payload_fits_without_adjustment(self):
        catalog = pdf.witness_catalog()
        for name in pdf.SYMBOLOGIES:
            for index, seeds in _recipes(name, 1000, 0):
                with self.subTest(name=name, index=index):
                    symbol = pdf.scheduled(index, seeds[0], name, catalog=catalog if name == "MICROPDF417" else None)
                    role = pdf.coverage(index, name)
                    if role["columns"] is not None:
                        self.assertEqual(symbol.columns, role["columns"])
                    if role["rows"] is not None:
                        self.assertEqual(symbol.rows, role["rows"])

    def test_non_square_pixels_body_quiet_and_projected_pitch(self):
        for variant, pitch in (("full", 6), ("compact", 4), ("micro", 3)):
            options = {"rows": 12, "ecc": 1} if variant != "micro" else {}
            encoded = pdf.encode(b"ABC", variant=variant, columns=2, row_height=pitch, **options)
            label, body, metadata = _scenes._label(encoded, pixels_per_module=3)
            self.addCleanup(label.close)
            quiet = 1 if variant == "micro" else 2
            self.assertEqual(body[:2], (quiet * 3, quiet * 3))
            self.assertEqual(body[2] - body[0], encoded.bit_width * 3)
            self.assertEqual(body[5] - body[1], encoded.rows * pitch * 3)
            self.assertEqual(metadata["pixels_per_row"], pitch * 3)
            pixels = np.asarray(label.convert("L"))
            self.assertTrue(np.all(pixels[:quiet * 24] == 255))
            self.assertTrue(np.all(pixels[-quiet * 24:] == 255))
            self.assertTrue(np.all(pixels[:, :quiet * 24] == 255))
            self.assertTrue(np.all(pixels[:, -quiet * 24:] == 255))
            for y, row in enumerate(encoded.matrix):
                for x, bit in enumerate(row):
                    self.assertEqual(pixels[quiet * 24 + y * pitch * 24 + pitch * 12,
                                            (quiet + x) * 24 + 12], 0 if bit else 255)
            projected = _scenes._projected_diagnostics(encoded, body, np.eye(3), (2000, 2000), 3)
            self.assertEqual(projected["x_axis_min_ppm"], 3)
            self.assertEqual(projected["row_axis_min_pitch"], pitch * 3)
            self.assertNotIn("module_axis_min_ppm", projected)
            forward = np.array(((1.7, -.4, 65.), (.3, 1.3, 20.), (.0003, .0002, 1.)))
            # Independent rational projection of the physical row grid.
            points = np.empty((encoded.rows + 1, encoded.bit_width + 1, 2))
            for y in range(encoded.rows + 1):
                for x in range(encoded.bit_width + 1):
                    u, v = body[0] + x * 3, body[1] + y * pitch * 3
                    denominator = 1 + .0003 * u + .0002 * v
                    points[y, x] = ((1.7 * u - .4 * v + 65) / denominator,
                                    (.3 * u + 1.3 * v + 20) / denominator)
            projected = _scenes._projected_diagnostics(encoded, body, forward, (2000, 2000), 3)
            self.assertAlmostEqual(projected["x_axis_min_ppm"],
                                   float(np.linalg.norm(np.diff(points, axis=1), axis=2).min()), places=10)
            self.assertAlmostEqual(projected["row_axis_min_pitch"],
                                   float(np.linalg.norm(np.diff(points, axis=0), axis=2).min()), places=10)

    def test_serial_spawn_saved_jpeg_identity_and_noop_strict_reuse(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = generate("PDF417", 6, seed=47, output_dir=root / "serial", workers=1)
            second = generate("PDF417", 6, seed=47, output_dir=root / "spawn", workers=2)
            loaded = load(first)
            contract = json.loads((first / "manifest.json").read_bytes())["contract"]
            self.assertEqual((contract["symbology"], contract["generator_version"]), ("PDF417", 17))
            self.assertEqual(contract["subtype_weights"], [["STANDARD", 70], ["MICROPDF417", 30]])
            self.assertEqual(Counter(s.barcodes[0].pdf417_subtype for s in loaded),
                             {"STANDARD": 4, "MICROPDF417": 2})
            self.assertEqual({s.barcodes[0].variant for s in loaded}, {"full", "compact", "micro"})
            self.assertEqual(members(first), members(second))
            before = snapshot(first)
            with patch("barry_testdata._render_one", side_effect=AssertionError("cache rendered")):
                self.assertEqual(generate("PDF417", 6, seed=47, output_dir=root / "serial", workers=2), first)
            self.assertEqual(snapshot(first), before)
            for sample in loaded:
                reference = json.loads(sample.reference_path.read_bytes())
                obj = reference["objects"][0]
                with load_gray(sample.image_path) as normalized:
                    self.assertEqual(hashlib.sha256(normalized.tobytes()).hexdigest(), reference["image"]["normalized_sha256"])
                barcode, = sample.barcodes
                self.assertEqual(barcode.payload_bytes.hex(), obj["payload_bytes_hex"])
                self.assertEqual((barcode.symbology, barcode.pdf417_subtype, barcode.variant),
                                 ("PDF417", obj["pdf417_subtype"], obj["variant"]))
            changed = deepcopy(pdf.identity())
            key = next(iter(changed["native_files"]))
            changed["native_files"][key] = "0" * 64
            with patch.object(_zint, "identity", return_value=changed), self.assertRaises(ValueError):
                load(first)

    def test_rehashed_corruption_symlinks_and_geometry_lies_fail_closed(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = generate("PDF417", 3, output_dir=root / "base", workers=1)
            for mutation in ("matrix", "subtype", "row-pitch", "variant", "bytes", "projected", "image", "symlink"):
                destination = root / mutation
                shutil.copytree(original, destination)
                manifest = json.loads((destination / "manifest.json").read_bytes())
                entry = manifest["entries"][2]
                path = destination / entry["reference"]
                reference = json.loads(path.read_bytes())
                parameters = reference["recipe"]["parameters"]
                if mutation == "matrix":
                    parameters["encoding"]["matrix"][0][20] ^= 1
                elif mutation == "subtype":
                    obj = reference["objects"][0]
                    changed = "STANDARD" if obj["pdf417_subtype"] != "STANDARD" else "MICROPDF417"
                    obj["pdf417_subtype"] = parameters["encoding"]["subtype"] = changed
                    parameters["pdf417_coverage"]["subtype"] = changed
                elif mutation == "row-pitch":
                    parameters["label"]["pixels_per_row"] /= 3
                elif mutation == "variant":
                    obj = reference["objects"][0]
                    obj["variant"] = "full" if obj["variant"] != "full" else "micro"
                elif mutation == "bytes":
                    reference["objects"][0]["payload_bytes_hex"] = "00"
                elif mutation == "projected":
                    parameters["projected"]["row_axis_min_pitch"] /= 3
                elif mutation == "image":
                    image_path = destination / entry["image"]
                    with Image.open(image_path) as image:
                        pixels = image.convert("RGB")
                    pixels.putpixel((0, 0), (255, 0, 0))
                    pixels.save(image_path)
                    pixels.close()
                    entry["image_sha256"] = hashlib.sha256(image_path.read_bytes()).hexdigest()
                    reference["image"]["source_sha512"] = hashlib.sha512(image_path.read_bytes()).hexdigest()
                else:
                    image_path = destination / entry["image"]
                    image_path.unlink()
                    image_path.symlink_to(original / entry["image"])
                path.write_bytes(_json_bytes(reference))
                entry["reference_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                (destination / "manifest.json").write_bytes(_json_bytes(manifest))
                before = snapshot(destination)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load(destination)
                self.assertEqual(snapshot(destination), before)

    def test_obsolete_producer_eight_pdf_is_rejected_read_only(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            contract = _contract("PDF417", 0, 0)
            contract["generator_version"] = 8
            contract["pdf417_coverage_version"] = 1
            fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
            (root / "manifest.json").write_bytes(_json_bytes({"schema_version": 1,
                "kind": "synthetic-barcode-dataset", "status": "complete", "contract": contract,
                "contract_sha256": fingerprint, "entries": []}))
            before = snapshot(root)
            with patch.object(_zint, "identity", side_effect=AssertionError("obsolete writer")), \
                    patch("barry_testdata._scenes.render", side_effect=AssertionError("obsolete render")):
                with self.assertRaisesRegex(ValueError, "obsolete generator version"):
                    load(root)
            self.assertEqual(snapshot(root), before)

    def test_producer_pdf_policy_epochs_reject_forged_and_noninteger_combinations(self):
        current = _contract("PDF417", 0, 0)
        legacy = historical_micro_contract(current)
        for contract, version, coverage in ((current, 17, 2), (legacy, 14, 1)):
            self.assertEqual((contract["generator_version"], contract["pdf417_coverage_version"]),
                             (version, coverage))
            for obsolete in range(1, 11):
                forged = deepcopy(contract)
                forged["generator_version"] = obsolete
                with self.subTest(name=contract["symbology"], version=obsolete), self.assertRaisesRegex(
                        ValueError, "obsolete generator version"):
                    _validate_contract(forged)
            for invalid in (True, float(coverage), str(coverage), None, 3 - coverage):
                forged = dict(contract, pdf417_coverage_version=invalid)
                with self.subTest(name=contract["symbology"], coverage=invalid), self.assertRaisesRegex(
                        ValueError, "incompatible PDF417 coverage"):
                    _validate_contract(forged)

    def test_saved_historical_micro_contract_is_read_only_not_a_live_selector(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "images").mkdir()
            contract = historical_micro_contract(_contract("PDF417", 0, 0))
            fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
            (root / "manifest.json").write_bytes(_json_bytes({"schema_version": 1,
                "kind": "synthetic-barcode-dataset", "status": "complete", "contract": contract,
                "contract_sha256": fingerprint, "entries": []}))
            before = snapshot(root)
            with patch("barry_testdata._render_one", side_effect=AssertionError("replayed pixels")):
                self.assertEqual(load(root), ())
                with self.assertRaisesRegex(ValueError, "invalid symbology"):
                    generate("MICROPDF417", 0, output_dir=root)
            self.assertEqual(snapshot(root), before)

    def test_obsolete_producer_seven_datamatrix_is_rejected_read_only(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            contract = _contract("DATA_MATRIX", 0, 0)
            contract["generator_version"] = 7
            fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
            (root / "manifest.json").write_bytes(_json_bytes({"schema_version": 1,
                "kind": "synthetic-barcode-dataset", "status": "complete", "contract": contract,
                "contract_sha256": fingerprint, "entries": []}))
            before = snapshot(root)
            with patch.object(_zint, "identity", side_effect=AssertionError("obsolete writer")), \
                    patch("barry_testdata._scenes.render", side_effect=AssertionError("obsolete render")):
                with self.assertRaisesRegex(ValueError, "obsolete generator version"):
                    load(root)
            self.assertEqual(snapshot(root), before)


if __name__ == "__main__":
    unittest.main()
