# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Source-defined deviation inventory, independent construction and publication checks."""
from copy import deepcopy
from contextlib import redirect_stdout
from dataclasses import FrozenInstanceError
import hashlib
import errno
import json
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from barry.images import load_gray
from barry_testdata import SUPPORTED_SYMBOLOGIES, _contract, _json_bytes, generate, load
from barry_testdata import special_cases as special
from barry_testdata.aztec_fixtures import compact_words, TEXT_WORDS
from barry_testdata.special_cases import case_ids, generate_special_cases, load_special_cases
from test_synthetic_testdata_datamatrix import SYMBOLS, expected_matrix

ROOT = Path(__file__).resolve().parents[1]
CASE_ID = "dm-12x12-missing-fixed-diagonal"
AZTEC_CASE_ID = "aztec-compact1-single-data-bit"
MAXICODE_CASE_ID = "maxicode-mode4-single-secondary-error"
RETIRED_SELECTORS = ("EAN_13", "EAN_8", "UPC_A", "UPC_E", "ITF_14", "MICROPDF417")
EAN_UPC_CASE_IDS = tuple("ean-upc-" + case for case in (
    *(f"{primary}-{suffix}" for primary in ("ean-13-4", "ean-8-9", "upc-a-0", "upc-e-0", "upc-e-1")
      for suffix in ("bare", "05", "00003")),
    "bad-parity", "bad-separator", "bad-primary", "cropped-quiet", "detached", "single-row",
    "conflicting-rows", "inverted", "rotated-upc-e", "projected", "two-copies", "nearby-qr",
))
ITF_CASE_IDS = tuple("itf-" + case for case in (
    "iata-00123", "iata-reversed", "iata-oblique", "iata-single-digit", "iata-even-length",
    "iata-gtin-lookalike", "standard-bad-check14", "valid-itf14", "iata-printed-check",
    "iata-bad-guard", "iata-wide-space", "iata-bad-bar-count", "iata-cropped-quiet",
    "iata-single-row", "nearby-qr", "independent-bodies",
))
QR_CASE_IDS = tuple("qr-" + case for case in (
    "model1-v1", "model2-v1", "model1-v5-multiblock", "model1-v9-68-parity", "model1-v14",
    "model1-v14-remainder", "model1-uncommon-modes", "model1-structured-append",
    "micro-m1-12345", "micro-m2-alphanumeric", "micro-m3-short-nibble", "micro-m4-byte",
    "micro-m4-kanji", "micro-m1-data-error", "micro-m1-parity-error", "micro-m1-overcapacity",
    "micro-m2-format-correctable", "micro-m2-format-uncorrectable", "micro-m4-data-correctable",
    "micro-lone-finder", "model1-rotated", "micro-projective", "micro-inverted",
    "micro-clipped-quiet", "same-payload-three-models", "mixed-disjoint",
))
PDF417_CASE_IDS = tuple("pdf417-" + case for case in (
    "full-barry-417", "compact-barry-417", "micro-barry-417", "same-payload-neighbors",
    "equal-width-full-compact", "micro-controls", "micro-binary", "micro-latin1", "micro-utf8",
    "micro-macro-first", "micro-macro-last", "micro-reader-initialization",
))
DATABAR_CASE_IDS = (
    "databar-limited-iso-cc-a", "databar-expanded-cc-b-variable-join", "databar-omni-cc-b-long",
    "databar-limited-cropped-primary", "databar-limited-upper-erasures",
    "databar-limited-upper-shifted", "databar-limited-upper-wrong-width", "databar-limited-cc-a-separate-packet",
    "databar-limited-cc-b-escape",
    *(f"databar-{shape}-{linkage}" for shape in ("omnidirectional", "truncated", "stacked",
       "stacked-omnidirectional", "limited", "expanded", "expanded-stacked") for linkage in ("standalone", "cc-a", "cc-b")),
    "databar-limited-invalid-primary-check", "databar-orphan-cc-b", "databar-stacked-top-half",
    "databar-stacked-bottom-half", "databar-stacked-disjoint-halves", "databar-stacked-unspecified",
    "databar-stacked-contradictory", "databar-blank",
    "databar-limited-spatial-copies", "databar-limited-nearby-micro",
    "databar-cc-a-ai-less-text", "databar-cc-a-literal-parentheses",
)
DOTCODE_CASE_IDS = (
    *(f"dotcode-fig7{family}-mask{mask}" for family in "ab" for mask in range(4)),
    "dotcode-fig5-fig6-mask0", *(f"dotcode-fig6-mask{mask}" for mask in range(1, 4)),
    "dotcode-fig6-auto", "dotcode-fig7b-auto", "dotcode-fig8-horizontal", "dotcode-gs1-fig5-1-8",
    "dotcode-one-word", "dotcode-beyond-radius", "dotcode-two-interleaves", "dotcode-barry42",
    "dotcode-digit-leading", "dotcode-gs1-separator", "dotcode-binary-opaque", "dotcode-latin1",
    "dotcode-utf8", "dotcode-ordered-eci", "dotcode-append", "dotcode-reader-programming",
    "dotcode-macro-05", "dotcode-macro-06", "dotcode-macro-12", "dotcode-macro-01",
    "dotcode-macro-lookalike", "dotcode-projected-uneven", "dotcode-inverted",
    "dotcode-spatial-copies", "dotcode-nearby-qr-dm", "dotcode-blank", "dotcode-off-lattice",
)
EXPECTED_CASES = {
    "EAN_UPC": EAN_UPC_CASE_IDS, "CODE_128": (), "CODE_39": (), "CODE_93": (),
    "ITF": ITF_CASE_IDS, "QR_CODE": QR_CASE_IDS, "DATA_MATRIX": (CASE_ID,),
    "PDF417": PDF417_CASE_IDS, "AZTEC": (AZTEC_CASE_ID,), "MAXICODE": (MAXICODE_CASE_ID,),
    "GS1_DATABAR": DATABAR_CASE_IDS, "DOTCODE": DOTCODE_CASE_IDS,
    "HAN_XIN": ("hanxin-numeric-leading-zero", "hanxin-mixed-text", "hanxin-opaque-binary",
                "hanxin-utf8-eci", "hanxin-native-gb18030", "hanxin-max-version",
                *(f"hanxin-gs1-bwipp-{i:02d}" for i in range(1, 16)),
                "hanxin-invalid-initial-tag", "hanxin-invalid-tag-after-prefix-near-valid",
                "hanxin-gs1-eci-rejected"),
}


def snapshot(root):
    return {path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob("*") if path.is_file()}


def contents(root):
    return {name: value[0] for name, value in snapshot(root).items()}


def cli(*args):
    return subprocess.run([sys.executable, "-B", "-m", "barry_testdata", *map(str, args)],
                          env=dict(os.environ, PYTHONPATH=str(ROOT / "tests")),
                          capture_output=True, text=True, timeout=180)


def rehash(directory, manifest):
    """Attacker-controlled hashes must never replace independent source truth."""
    fingerprint = hashlib.sha256(_json_bytes(manifest["contract"])).hexdigest()
    manifest["contract_sha256"] = fingerprint
    for entry in manifest["entries"]:
        reference_path = directory / entry["reference"]
        if not reference_path.is_file():
            continue
        reference = json.loads(reference_path.read_bytes())
        reference["contract_sha256"] = fingerprint
        image_path = directory / entry["image"]
        if image_path.is_file():
            png = image_path.read_bytes()
            entry["image_sha256"] = hashlib.sha256(png).hexdigest()
            reference["image"]["source_sha512"] = hashlib.sha512(png).hexdigest()
            with load_gray(image_path) as image:
                reference["image"]["normalized_sha256"] = hashlib.sha256(image.tobytes()).hexdigest()
        reference_path.write_bytes(_json_bytes(reference))
        entry["reference_sha256"] = hashlib.sha256(reference_path.read_bytes()).hexdigest()
    (directory / "manifest.json").write_bytes(_json_bytes(manifest))


class SpecialCaseCorpusTests(unittest.TestCase):
    def test_live_family_inventories_replay_without_historical_aliases(self):
        self.assertEqual(SUPPORTED_SYMBOLOGIES, tuple(EXPECTED_CASES))
        with TemporaryDirectory() as temporary:
            for name, expected in EXPECTED_CASES.items():
                self.assertEqual(case_ids(name), expected)
                directory = generate_special_cases(name, output_dir=temporary)
                loaded = load_special_cases(directory)
                self.assertEqual(tuple(case.case_id for case in loaded), expected)
                samples = {case.case_id: case.sample for case in loaded}
                for sample in samples.values():
                    self.assertTrue(all(barcode.symbology in EXPECTED_CASES for barcode in sample.barcodes))
                if name == "EAN_UPC":
                    retail, = samples["ean-upc-upc-e-1-00003"].barcodes
                    self.assertEqual((retail.symbology, retail.retail_subtype, retail.retail_primary,
                                      retail.retail_supplement, retail.payload_bytes),
                                     ("EAN_UPC", "UPC_E", "14252611", "00003", b"1425261100003"))
                    self.assertEqual(samples["ean-upc-bad-primary"].barcodes, ())
                if name == "ITF":
                    bodies = samples["itf-independent-bodies"].barcodes
                    self.assertEqual([(b.symbology, b.itf_subtype, b.payload_bytes) for b in bodies],
                                     [("ITF", "ITF_14", b"10012345000017"), ("ITF", "IATA_2_OF_5", b"00123")])
                    self.assertEqual(samples["itf-iata-bad-guard"].barcodes, ())
                if name == "GS1_DATABAR":
                    for case_id, secondary, box, mask in (
                        ("databar-cc-a-ai-less-text", b"2D-data", (101, 75, 401, 195),
                         "3bfc94acdf5f0162df24e819807bd9721cb98efd29773bacbb6fb84ab3450a93"),
                        ("databar-cc-a-literal-parentheses", b"(21)2D-data", (46, 48, 346, 174),
                         "dfe49865527b5fd334df2f0acaaedd90c0fe087e3ca555430d960e7cc8146686"),
                    ):
                        with self.subTest(case_id=case_id):
                            sample = samples[case_id]
                            barcode, = sample.barcodes
                            self.assertEqual(barcode.payload_bytes, b"0112345678901231" + secondary)
                            with Image.open(sample.image_path) as image, image.crop(box) as body:
                                observed = hashlib.sha256(bytes(p < 128 for p in body.tobytes()))
                                self.assertEqual(observed.hexdigest(), mask)
                if name == "QR_CODE":
                    bodies = samples["qr-same-payload-three-models"].barcodes
                    self.assertEqual([(b.symbology, b.qr_subtype, b.payload_bytes) for b in bodies],
                                     [("QR_CODE", model, b"12345") for model in ("MODEL_1", "MODEL_2", "MICRO_QR")])
                    self.assertEqual(len({b.region.corners for b in bodies}), 3)
                    self.assertEqual(samples["qr-micro-m1-parity-error"].barcodes, ())
                if name == "PDF417":
                    bodies = samples["pdf417-same-payload-neighbors"].barcodes
                    self.assertEqual([(b.symbology, b.pdf417_subtype, b.variant, b.payload_bytes) for b in bodies],
                                     [("PDF417", subtype, variant, b"BARRY-417") for subtype, variant in
                                      (("STANDARD", "full"), ("MICROPDF417", "micro"), ("STANDARD", "compact"))])
                    self.assertEqual(len({b.region.corners for b in bodies}), 3)
                    binary, = samples["pdf417-micro-binary"].barcodes
                    self.assertEqual(binary.payload_bytes, b"\x00\xff\x80\x1d\xfe\x00")
                    self.assertIsNone(binary.value)
                if name == "GS1_DATABAR":
                    for case in ("databar-limited-invalid-primary-check", "databar-stacked-top-half",
                                 "databar-stacked-bottom-half", "databar-stacked-disjoint-halves",
                                 "databar-stacked-contradictory", "databar-orphan-cc-b", "databar-blank"):
                        self.assertEqual(samples[case].barcodes, ())
                    stacked, = samples["databar-stacked-unspecified"].barcodes
                    self.assertEqual((stacked.data_bar_info.layout, stacked.data_bar_info.data_rows,
                                      stacked.data_bar_info.linkage, stacked.payload_bytes),
                                     ("STACKED_UNSPECIFIED", 2, "STANDALONE", b"0113112345678906"))
                    nearby = samples["databar-limited-nearby-micro"].barcodes
                    self.assertEqual([(b.symbology, b.pdf417_subtype) for b in nearby],
                                     [("GS1_DATABAR", None), ("PDF417", "MICROPDF417")])
                    copies = samples["databar-limited-spatial-copies"].barcodes
                    self.assertEqual(len(copies), 2)
                    self.assertEqual(copies[0].payload_bytes, copies[1].payload_bytes)
                    self.assertNotEqual(copies[0].region, copies[1].region)
                    packet, = samples["databar-limited-cc-a-separate-packet"].barcodes
                    self.assertEqual(packet.payload_bytes, b"0113112345678906")
                    self.assertEqual(packet.data_bar_info.secondary_offset, 16)
                    self.assertEqual(packet.data_bar_info.extra_packets, (("]e1", b"2112"),))
                    escape, = samples["databar-limited-cc-b-escape"].barcodes
                    self.assertEqual(escape.payload_bytes, packet.payload_bytes)
                    self.assertEqual(escape.data_bar_info.secondary_offset, 16)
                    self.assertEqual(escape.data_bar_info.extra_packets, (("]e1", b"2112"), ("]e2", b"\0\xff\\")))
                    cropped, = samples["databar-limited-cropped-primary"].barcodes
                    self.assertEqual(cropped.payload_bytes, packet.payload_bytes)
                    self.assertEqual(cropped.data_bar_info.linkage, "LINKED_UNREAD")
                    self.assertIsNone(cropped.secondary_corners)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                self.assertEqual(manifest["contract"]["symbology"], name)
                self.assertEqual([entry["case_id"] for entry in manifest["entries"]], list(expected))
                self.assertEqual(directory.parent, Path(temporary) / "special-cases" / name.lower())
                self.assertNotIn("count", manifest["contract"])
                self.assertNotIn("seed", manifest["contract"])
            for invalid in (*RETIRED_SELECTORS, "data_matrix", "CODE_11", "all", None, 1):
                with self.subTest(invalid=invalid):
                    with self.assertRaisesRegex(ValueError, "invalid symbology"):
                        case_ids(invalid)
                    with self.assertRaisesRegex(ValueError, "invalid symbology"):
                        generate_special_cases(invalid, output_dir=Path(temporary) / "invalid")
            self.assertFalse((Path(temporary) / "invalid").exists())

    def test_dotcode_nominal_extent_and_payload_failure_are_independent(self):
        with TemporaryDirectory() as temporary:
            directory = generate_special_cases("DOTCODE", output_dir=temporary)
            cases = {case.case_id: case.sample for case in load_special_cases(directory)}
            exact = cases["dotcode-barry42"]
            barcode, = exact.barcodes
            info = barcode.dotcode_info
            self.assertEqual((barcode.payload_bytes, info.columns, info.mask), (b"BARRY42", 13, 1))
            self.assertEqual(barcode.region.corners,
                             (24, 24, 102, 24, 102, 24 + 6*info.rows, 24, 24 + 6*info.rows))
            with load_gray(exact.image_path) as raster:
                recipe = special._dotcode.encode(b"BARRY42", width=13, mask=1)
                for row, bits in enumerate(recipe.matrix):
                    for column, bit in enumerate(bits):
                        ox, oy = 24 + 6*column, 24 + 6*row
                        self.assertEqual(raster.getpixel((ox + 3, oy + 3)) < 32, bool(bit))
                        self.assertGreater(raster.getpixel((ox, oy)), 224)
            no_payload = cases["dotcode-beyond-radius"]
            self.assertEqual(no_payload.barcodes, ())
            self.assertEqual(len(json.loads(no_payload.reference_path.read_bytes())["localization_corners"]), 1)
            no_geometry = cases["dotcode-off-lattice"]
            self.assertEqual(no_geometry.barcodes, ())
            self.assertEqual(json.loads(no_geometry.reference_path.read_bytes())["localization_corners"], [])

    def test_independent_matrix_exact_delta_pixels_quiet_border_and_literal_truth(self):
        canonical = special._datamatrix.encode(b"9751220", rows=12, columns=12)
        independent = expected_matrix(SYMBOLS[1], [227, 181, 152, 49])
        self.assertEqual(canonical.matrix, independent)
        modified = special._construct(special._DEFINITION)
        self.assertEqual([(y, x, before, after)
                          for y, (old, new) in enumerate(zip(independent, modified.matrix))
                          for x, (before, after) in enumerate(zip(old, new)) if before != after],
                         [(9, 9, 1, 0), (10, 10, 1, 0)])
        with TemporaryDirectory() as temporary:
            case, = load_special_cases(generate_special_cases("DATA_MATRIX", output_dir=temporary))
            sample = case.sample
            self.assertEqual((case.case_id, sample.width, sample.height, sample.category),
                             (CASE_ID, 224, 224, "special-case"))
            barcode, = sample.barcodes
            self.assertEqual((barcode.value, barcode.payload_bytes, barcode.encoding, barcode.eci,
                              barcode.gs1, barcode.rows, barcode.columns),
                             ("9751220", b"9751220", "ascii", None, False, 12, 12))
            self.assertEqual(barcode.region.corners, (16., 16., 208., 16., 208., 208., 16., 208.))
            with Image.open(sample.image_path) as image:
                self.assertEqual((image.mode, image.size), ("L", (224, 224)))
                for tile_y in range(14):
                    for tile_x in range(14):
                        bit = (modified.matrix[tile_y - 1][tile_x - 1]
                               if 1 <= tile_y <= 12 and 1 <= tile_x <= 12 else 0)
                        with image.crop((tile_x * 16, tile_y * 16, (tile_x + 1) * 16,
                                         (tile_y + 1) * 16)) as tile:
                            self.assertEqual(tile.getextrema(), (0, 0) if bit else (255, 255))
            reference = json.loads(sample.reference_path.read_bytes())
            self.assertEqual(reference["required_metadata"], {
                "data_matrix_info": {"rows": 12, "columns": 12, "corrected_codewords": 0}})
            self.assertEqual(set(reference["objects"][0]), {
                "symbology", "value", "payload_bytes_hex", "encoding", "eci", "gs1", "rows", "columns",
                "byte_length", "payload_sha256", "presentation_text", "corners", "rect",
            })
            self.assertEqual(reference["recipe"]["mutations"], special._DEFINITION["mutations"])
            self.assertNotIn("seed", json.dumps(reference["recipe"]))
            with self.assertRaises(FrozenInstanceError):
                case.case_id = "changed"
            with self.assertRaises(FrozenInstanceError):
                barcode.value = "changed"

    def test_aztec_first_data_word_high_bit_exact_pixels_and_truth(self):
        canonical = special._aztec.encode(b"BARRY42", compact=True, layers=1)
        modified = special._construct(special._AZTEC_DEFINITION)
        self.assertEqual(compact_words(canonical.matrix), TEXT_WORDS)
        self.assertEqual(compact_words(modified.matrix), (38, *TEXT_WORDS[1:]))
        self.assertEqual([(y, x, before, after)
                          for y, (old, new) in enumerate(zip(canonical.matrix, modified.matrix))
                          for x, (before, after) in enumerate(zip(old, new)) if before != after],
                         [(1, 0, 0, 1)])
        with TemporaryDirectory() as temporary:
            directory = generate_special_cases("AZTEC", output_dir=temporary)
            case, = load_special_cases(directory)
            sample = case.sample
            self.assertEqual((case.case_id, sample.width, sample.height, sample.category),
                             (AZTEC_CASE_ID, 272, 272, "special-case"))
            barcode, = sample.barcodes
            self.assertEqual((barcode.symbology, barcode.value, barcode.payload_bytes, barcode.encoding,
                              barcode.variant, barcode.layers, barcode.rows, barcode.columns),
                             ("AZTEC", "BARRY42", b"BARRY42", "ascii", "compact", 1, 15, 15))
            self.assertEqual((barcode.eci_controls, barcode.gs1, barcode.reader_initialization,
                              barcode.sequence_index, barcode.sequence_count, barcode.sequence_id_bytes),
                             ((), False, False, -1, 0, b""))
            self.assertEqual(barcode.region.corners, (16., 16., 256., 16., 256., 256., 16., 256.))
            with Image.open(sample.image_path) as image:
                self.assertEqual((image.mode, image.size), ("L", (272, 272)))
                for y in range(17):
                    for x in range(17):
                        bit = canonical.matrix[y - 1][x - 1] if 1 <= y <= 15 and 1 <= x <= 15 else 0
                        if (y, x) == (2, 1):  # Physical cell plus one quiet module on each axis.
                            bit ^= 1
                        with image.crop((x * 16, y * 16, (x + 1) * 16, (y + 1) * 16)) as tile:
                            self.assertEqual(tile.getextrema(), (0, 0) if bit else (255, 255))
            reference = json.loads(sample.reference_path.read_bytes())
            self.assertTrue(reference["objects"][0]["compact"])
            self.assertEqual(reference["objects"][0]["payload_bytes_hex"], "42415252593432")
            self.assertEqual(reference["required_metadata"], {"aztec_info": {"corrected_codewords": 1}})
            self.assertEqual(reference["recipe"]["mutations"], [{"row": 1, "column": 0, "from": 0, "to": 1}])
            manifest = json.loads((directory / "manifest.json").read_bytes())
            self.assertEqual(manifest["contract"]["sources"]["_aztec"], special._sha256(special._aztec.__file__))
            reference["required_metadata"]["aztec_info"]["corrected_codewords"] = 0
            sample.reference_path.write_bytes(_json_bytes(reference))
            rehash(directory, manifest)
            with self.assertRaises(ValueError):
                load_special_cases(directory)

    def test_separate_roots_equal_bytes_and_strict_reuse_preserves_mtimes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("DATA_MATRIX", "AZTEC", "CODE_39"):
                first = generate_special_cases(name, output_dir=root / "one")
                before = snapshot(first)
                second = generate_special_cases(name, output_dir=root / "two")
                self.assertEqual(contents(first), contents(second))
                self.assertEqual(generate_special_cases(name, output_dir=root / "one"), first)
                self.assertEqual(snapshot(first), before)

    def test_random_contract_sources_and_existing_dataset_remain_byte_identical(self):
        with TemporaryDirectory() as temporary:
            before_contract = _contract("DATA_MATRIX", 1, 61304)
            protected = dict(before_contract["sources"])
            random = generate("DATA_MATRIX", 1, seed=61304, workers=1, output_dir=temporary)
            before = snapshot(random)
            generate_special_cases("DATA_MATRIX", output_dir=temporary)
            generate_special_cases("CODE_39", output_dir=temporary)
            self.assertEqual(_contract("DATA_MATRIX", 1, 61304), before_contract)
            self.assertEqual(_contract("DATA_MATRIX", 1, 61304)["sources"], protected)
            self.assertEqual(snapshot(random), before)
            self.assertEqual(len(load(random)), 1)

    def test_source_registry_rejects_missing_duplicate_and_unsafe_ids(self):
        for cases in ((), (special._DEFINITION, special._DEFINITION),
                      (dict(special._DEFINITION, case_id="../escape"),),
                      (dict(special._DEFINITION, case_id="UPPER"),)):
            with patch.dict(special._CASES, DATA_MATRIX=cases), self.assertRaises(ValueError):
                case_ids("DATA_MATRIX")
        with patch.dict(special._CASES, AZTEC=()), self.assertRaises(ValueError):
            case_ids("AZTEC")
        missing = dict(special._CASES)
        missing.pop("CODE_39")
        with patch.object(special, "_CASES", missing), self.assertRaises(ValueError):
            case_ids("DATA_MATRIX")
        with patch.dict(special._CASES, EAN_8=()), self.assertRaisesRegex(ValueError, "incomplete"):
            case_ids("EAN_UPC")

    def test_writer_truth_and_both_mutation_preconditions_are_required(self):
        canonical = special._datamatrix.encode(b"9751220", rows=12, columns=12)
        for y, x in ((9, 9), (10, 10)):
            rows = [list(row) for row in canonical.matrix]
            rows[y][x] = 0
            bad = special.replace(canonical, matrix=tuple(tuple(row) for row in rows))
            with patch.object(special._datamatrix, "encode", return_value=bad), self.assertRaisesRegex(
                    ValueError, "precondition"):
                special._construct(special._DEFINITION)
        with patch.object(special._datamatrix, "encode", return_value=special.replace(canonical, value="wrong")):
            with self.assertRaisesRegex(ValueError, "truth"):
                special._construct(special._DEFINITION)

    def test_missing_writer_fails_before_any_output_even_for_empty_formats(self):
        with TemporaryDirectory() as temporary:
            for name in ("DATA_MATRIX", "CODE_39"):
                output = Path(temporary) / name
                with patch.object(special._zint, "identity", side_effect=ValueError("writer unavailable")):
                    with self.assertRaisesRegex(ValueError, "writer unavailable"):
                        generate_special_cases(name, output_dir=output)
                self.assertFalse(output.exists())

    def test_missing_duplicate_dropped_and_foreign_members_are_corruption(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = generate_special_cases("DATA_MATRIX", output_dir=root / "source")
            for index, mutation in enumerate(("missing-manifest", "dropped", "duplicate", "extra-entry",
                                              "missing-image", "missing-reference", "extra-file", "extra-dir")):
                directory = root / str(index)
                shutil.copytree(original, directory)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                if mutation == "missing-manifest":
                    (directory / "manifest.json").unlink()
                elif mutation == "dropped":
                    manifest["entries"] = []
                elif mutation in ("duplicate", "extra-entry"):
                    manifest["entries"].append(deepcopy(manifest["entries"][0]))
                    if mutation == "extra-entry":
                        manifest["entries"][-1]["case_id"] = "foreign"
                elif mutation == "missing-image":
                    (directory / manifest["entries"][0]["image"]).unlink()
                elif mutation == "missing-reference":
                    (directory / manifest["entries"][0]["reference"]).unlink()
                elif mutation == "extra-file":
                    (directory / "foreign").write_text("foreign")
                else:
                    (directory / "foreign").mkdir()
                if mutation != "missing-manifest":
                    (directory / "manifest.json").write_bytes(_json_bytes(manifest))
                before = snapshot(directory)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load_special_cases(directory)
                self.assertEqual(snapshot(directory), before)

    def test_recomputed_hashes_cannot_forge_truth_metadata_recipe_or_pixels(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = generate_special_cases("DATA_MATRIX", output_dir=root / "source")
            for index, mutation in enumerate(("truth", "metadata", "recipe", "pixels", "registry", "empty-registry")):
                directory = root / str(index)
                shutil.copytree(original, directory)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                entry = manifest["entries"][0]
                reference_path = directory / entry["reference"]
                reference = json.loads(reference_path.read_bytes())
                if mutation == "truth":
                    reference["objects"][0]["value"] = "9751221"
                elif mutation == "metadata":
                    reference["required_metadata"]["data_matrix_info"]["corrected_codewords"] = 1
                elif mutation == "recipe":
                    reference["recipe"]["mutations"][0]["row"] = 8
                elif mutation == "pixels":
                    image_path = directory / entry["image"]
                    with Image.open(image_path) as source:
                        image = source.copy()
                    with image:
                        image.putpixel((0, 0), 0)
                        image.save(image_path)
                elif mutation == "registry":
                    manifest["contract"]["case_definitions"][0]["expected"]["value"] = "9751221"
                else:
                    manifest["contract"]["case_definitions"] = []
                    manifest["entries"] = []
                reference_path.write_bytes(_json_bytes(reference))
                rehash(directory, manifest)
                before = snapshot(directory)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load_special_cases(directory)
                self.assertEqual(snapshot(directory), before)

    def test_json_types_nonfinite_duplicate_fields_and_extra_fields_are_rejected(self):
        with TemporaryDirectory() as temporary:
            directory = generate_special_cases("CODE_39", output_dir=temporary)
            path = directory / "manifest.json"
            original = path.read_bytes()
            manifest = json.loads(original)
            variants = [b"[]", b"{broken", b'{"schema_version":1,"schema_version":1}',
                        original.replace(b'"schema_version":1', b'"schema_version":true'),
                        original.replace(b'"schema_version":1', b'"schema_version":1.0'),
                        _json_bytes(dict(manifest, foreign=1)),
                        original.replace(b'"schema_version":1', b'"schema_version":NaN'),
                        original.replace(b'"schema_version":1', b'"schema_version":1e999')]
            for value in variants:
                path.write_bytes(value)
                with self.subTest(value=value[:60]), self.assertRaises(ValueError):
                    load_special_cases(directory)
                self.assertEqual(path.read_bytes(), value)

    def test_traversal_and_symlink_aliases_are_rejected_without_changes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = generate_special_cases("DATA_MATRIX", output_dir=root / "source")
            for field in ("image", "reference"):
                directory = root / field
                shutil.copytree(original, directory)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                manifest["entries"][0][field] = "images/../../escape"
                (directory / "manifest.json").write_bytes(_json_bytes(manifest))
                with self.assertRaises(ValueError):
                    load_special_cases(directory)
            for relative in ("manifest.json", "images", f"images/{CASE_ID}.png", f"images/{CASE_ID}.json"):
                directory = root / ("alias-" + relative.replace("/", "-"))
                shutil.copytree(original, directory)
                member = directory / relative
                if member.is_dir():
                    shutil.rmtree(member)
                else:
                    member.unlink()
                member.symlink_to(original / relative)
                with self.assertRaises(ValueError):
                    load_special_cases(directory)
            alias = root / "root-alias"
            alias.symlink_to(original, target_is_directory=True)
            with self.assertRaises(ValueError):
                load_special_cases(alias)
            output_alias = root / "output-alias"
            output_alias.symlink_to(root / "source", target_is_directory=True)
            with self.assertRaises(ValueError):
                generate_special_cases("CODE_39", output_dir=output_alias)

    def test_corrupt_existing_destination_is_never_repaired(self):
        with TemporaryDirectory() as temporary:
            directory = generate_special_cases("DATA_MATRIX", output_dir=temporary)
            (directory / "manifest.json").write_text("corrupt")
            before = snapshot(directory)
            with self.assertRaises(ValueError):
                generate_special_cases("DATA_MATRIX", output_dir=temporary)
            self.assertEqual(snapshot(directory), before)
            self.assertFalse(list(directory.parent.glob(".*")))

    def test_concurrent_publication_validates_winner_and_removes_staging(self):
        with TemporaryDirectory() as temporary:
            code = ("from barry_testdata.special_cases import generate_special_cases; import sys; "
                    "print(generate_special_cases('DATA_MATRIX', output_dir=sys.argv[1]))")
            command = [sys.executable, "-B", "-c", code, temporary]
            environment = dict(os.environ, PYTHONPATH=str(ROOT / "tests"))
            owners = [subprocess.Popen(command, env=environment, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True) for _ in range(2)]
            results = [owner.communicate(timeout=180) for owner in owners]
            for owner, (_, stderr) in zip(owners, results):
                self.assertEqual(owner.returncode, 0, stderr)
            self.assertEqual(results[0][0], results[1][0])
            directory = Path(results[0][0].strip())
            self.assertEqual(len(load_special_cases(directory)), 1)
            self.assertEqual(list(directory.parent.iterdir()), [directory])

    def test_conflicting_publication_and_failed_staging_preserve_foreign_data(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            def collide(staging, destination):
                destination.mkdir()
                (destination / "manifest.json").write_text("foreign winner")
                raise OSError(errno.EEXIST, "concurrent publication")
            with patch.object(Path, "rename", autospec=True, side_effect=collide):
                with self.assertRaises(ValueError):
                    generate_special_cases("DATA_MATRIX", output_dir=root / "collision")
            winner, = (root / "collision").rglob("manifest.json")
            self.assertEqual(winner.read_text(), "foreign winner")
            self.assertEqual(list(winner.parent.parent.iterdir()), [winner.parent])
            with patch.object(special._scenes, "_label", side_effect=ValueError("render failed")):
                with self.assertRaisesRegex(ValueError, "render failed"):
                    generate_special_cases("DATA_MATRIX", output_dir=root / "failed")
            self.assertFalse(list((root / "failed").rglob("manifest.json")))
            self.assertEqual(list((root / "failed/special-cases/data_matrix").iterdir()), [])

    def test_valid_foreign_contract_cannot_be_reused_under_requested_fingerprint(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            wanted = generate_special_cases("DATA_MATRIX", output_dir=root)
            foreign = generate_special_cases("CODE_39", output_dir=root)
            shutil.rmtree(wanted)
            shutil.copytree(foreign, wanted)
            before = snapshot(wanted)
            with self.assertRaisesRegex(ValueError, "incompatible"):
                generate_special_cases("DATA_MATRIX", output_dir=root)
            self.assertEqual(snapshot(wanted), before)

    def test_cli_default_random_parameters_and_special_independence(self):
        from barry_testdata import __main__ as command
        with patch.object(command, "generate", return_value=Path("/random")) as random, \
                patch.object(command, "generate_special_cases", return_value=Path("/special")) as named, \
                redirect_stdout(StringIO()) as stream:
            self.assertEqual(command.main(["--symbology", "DATA_MATRIX"]), 0)
        self.assertEqual(random.call_args.args, ("DATA_MATRIX", 1000))
        self.assertEqual(random.call_args.kwargs["seed"], 0)
        self.assertEqual(named.call_args.args, ("DATA_MATRIX",))
        self.assertEqual(named.call_args.kwargs, {"output_dir": None})
        row = json.loads(stream.getvalue())
        self.assertEqual((row["count"], row["special_cases_count"]), (1000, 1))

    def test_cli_special_all_default_both_and_explicit_random_summaries(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = cli("--corpus", "special", "--symbology", "all", "--output-dir", root / "special")
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([row["symbology"] for row in rows], list(EXPECTED_CASES))
            self.assertEqual({row["symbology"]: row["special_cases_count"] for row in rows},
                             {name: len(ids) for name, ids in EXPECTED_CASES.items()})
            for row in rows:
                self.assertEqual(set(row), {"symbology", "special_cases_count", "special_cases_manifest"})
                loaded = load_special_cases(Path(row["special_cases_manifest"]).parent)
                self.assertEqual(tuple(case.case_id for case in loaded), EXPECTED_CASES[row["symbology"]])
            for mode in (None, "random"):
                arguments = () if mode is None else ("--corpus", mode)
                result = cli(*arguments, "--symbology", "DATA_MATRIX", "DATA_MATRIX", "--count", 1,
                             "--seed", 61304, "--workers", 1, "--output-dir", root / str(mode))
                self.assertEqual(result.returncode, 0, result.stderr)
                row, = [json.loads(line) for line in result.stdout.splitlines()]
                self.assertEqual(row["count"], 1)
                self.assertEqual(len(load(Path(row["manifest"]).parent)), 1)
                if mode is None:
                    self.assertEqual(row["special_cases_count"], 1)
                    self.assertEqual(len(load_special_cases(Path(row["special_cases_manifest"]).parent)), 1)
                else:
                    self.assertEqual(set(row), {"symbology", "count", "manifest"})
                    self.assertFalse((root / str(mode) / "special-cases").exists())

    def test_cli_special_rejects_random_options_and_invalid_selection_before_output(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for option in (("--count", "0"), ("--seed", "0"), ("--workers", "1"),
                           ("--profile", root / "missing.json"), ("--symbology", "CODE_11"),
                           ("--symbology", "EAN_8"), ("--symbology", "MICROPDF417"),
                           ("--symbology", "all", "DATA_MATRIX"), ("--symbology",)):
                result = cli("--corpus", "special", *option, "--output-dir", root / "output")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertFalse((root / "output").exists())


if __name__ == "__main__":
    unittest.main()
