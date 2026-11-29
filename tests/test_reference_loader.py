# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Public sidecar loader contracts using only constructed temporary records."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import tempfile
import unittest

from barry.reference import ReferenceBarcode, load_reference_sidecar, symbology_for_sdk
from reference_fixtures import (LIBRARY_HASH, CALIBRATION_ID, EAN_UPC_CASES,
                                LINEAR_SDK_CASES, sidecar_record)

class ReferenceLoaderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.path = self.directory / "image.json"
        self.identity = {"source_sha512": "c" * 128, "normalized_sha256": "d" * 64,
                         "width": 40, "height": 30}
        self.record = sidecar_record(self.identity)

    def write(self, document):
        self.path.write_text(json.dumps(document), encoding="utf-8")

    def load(self, **changes):
        return load_reference_sidecar(self.path, **dict(self.identity, **changes))

    def test_source_strings_are_descriptive_and_do_not_replace_sdk_identity_checks(self):
        for source in ("another reader", "manual-visual-annotation", "", "校正 / édition"):
            self.record["provenance"]["source"] = source
            self.write([self.record])
            loaded, = self.load()
            self.assertEqual((loaded.source, loaded.symbology, loaded.value),
                             (source, "EAN-13", self.record["value"]))
            with self.assertRaises(FrozenInstanceError):
                loaded.source = "changed"
            with self.assertRaises(ValueError):
                self.load(source_sha512="e" * 128)

    def test_owned_geometry_masked_text_and_duplicate_instances(self):
        second = deepcopy(self.record)
        second["corners"] = [x + (2 if i % 2 == 0 else 1) for i, x in enumerate(second["corners"])]
        second["rect"] = {"left": 7, "top": 5, "right": 34, "bottom": 22}
        self.write([self.record, second])
        loaded = self.load()
        self.assertIsInstance(loaded, tuple)
        self.assertIsInstance(loaded[0], ReferenceBarcode)
        self.assertEqual([r.value for r in loaded], ["*0428*0450*49", "*0428*0450*49"])
        self.assertEqual(loaded[0].symbology, "EAN-13")
        self.assertEqual(loaded[0].region.corners, tuple(self.record["corners"]))
        self.assertEqual((loaded[0].region.left, loaded[0].region.top,
                          loaded[0].region.right, loaded[0].region.bottom), (5, 4, 32, 21))
        self.assertNotEqual(loaded[0].region, loaded[1].region)
        self.record["corners"][0] = 999
        self.write([])
        self.assertEqual(loaded[0].region.corners[0], 5.25)
        with self.assertRaises(FrozenInstanceError):
            loaded[0].value = "other"
        with self.assertRaises(FrozenInstanceError):
            loaded[0].region.left = 99
        with self.assertRaises(TypeError):
            loaded[0].region.corners[0] = 99

    def test_all_ean_upc_types_preserve_verbatim_payload_and_immutable_geometry(self):
        records = [dict(deepcopy(self.record), sdk_type=code, sdk_subtype=None,
                        symbology=name, value=value, geometry_status="valid")
                   for code, name, value in EAN_UPC_CASES]
        self.write(records)
        original_bytes = self.path.read_bytes()
        loaded = self.load()
        self.assertEqual(tuple((r.symbology, r.value) for r in loaded),
                         tuple((name, value) for _, name, value in EAN_UPC_CASES))
        self.assertEqual(self.path.read_bytes(), original_bytes)
        for record, reference in zip(records, loaded):
            self.assertEqual(reference.region.corners, tuple(record["corners"]))
            self.assertEqual((reference.region.left, reference.region.top,
                              reference.region.right, reference.region.bottom), (5, 4, 32, 21))
            record["corners"][0] = 999
            self.assertEqual(reference.region.corners[0], 5.25)
            with self.assertRaises(FrozenInstanceError):
                reference.value = "other"
            with self.assertRaises(FrozenInstanceError):
                reference.region.left = 99
            with self.assertRaises(TypeError):
                reference.region.corners[0] = 99

    def test_symbology_is_not_inferred_from_text_or_subtype(self):
        for code, name, _ in EAN_UPC_CASES:
            for value in ("00000000", "*0428*0450*49", "", None):
                for subtype in (None, 7, 10):
                    with self.subTest(code=code, value=value, subtype=subtype):
                        self.write([dict(self.record, sdk_type=code, sdk_subtype=subtype,
                                         symbology=name, value=value)])
                        reference, = self.load()
                        self.assertEqual((reference.symbology, reference.value), (name, value))

    def test_inconsistent_symbologies_are_rejected_for_every_ean_upc_type(self):
        for code, name, value in EAN_UPC_CASES:
            for _, wrong_name, _ in EAN_UPC_CASES:
                if name == wrong_name:
                    continue
                with self.subTest(code=code, symbology=wrong_name):
                    self.write([dict(self.record, sdk_type=code, symbology=wrong_name, value=value)])
                    with self.assertRaises(ValueError):
                        self.load()

    def test_explicit_invalid_geometry_status_cannot_be_laundered_by_valid_corners(self):
        for code, name, value in EAN_UPC_CASES:
            for status in ("invalid", "missing", "nonfinite", "present", "", None, True):
                with self.subTest(code=code, status=status):
                    self.write([dict(self.record, sdk_type=code, symbology=name,
                                     value=value, geometry_status=status)])
                    with self.assertRaises(ValueError):
                        self.load()

    def test_itf_unverified_extent_preserves_sdk_payload_and_region_without_relaxing_identity(self):
        for code, name in ((15, "Interleaved 2 of 5"), (21, "ITF-14")):
            record = dict(deepcopy(self.record), sdk_type=code, sdk_subtype=code,
                          symbology=name, value="98765432")
            record["provenance"].update(
                geometry_policy="sdk-reported-unverified-extent",
                manual_completeness_status="pending-user-review")
            with self.subTest(code=code):
                self.write([record])
                loaded, = self.load()
                self.assertEqual((loaded.symbology, loaded.value), (name, "98765432"))
                self.assertEqual(loaded.region.corners, tuple(record["corners"]))
                self.assertEqual((loaded.region.left, loaded.region.top,
                                  loaded.region.right, loaded.region.bottom), (5, 4, 32, 21))
                with self.assertRaises(ValueError):
                    self.load(normalized_sha256="e" * 64)
                malformed = deepcopy(record)
                malformed["corners"] = [0, 0] * 4
                self.write([malformed])
                with self.assertRaises(ValueError):
                    self.load()

    def test_unverified_extent_does_not_waive_other_reference_format_policies(self):
        for code, name in ((2, "Code 39"), (7, "EAN-13"), (11, "Code 128"),
                           (17, "Code 93"), (22, "Code 11")):
            record = dict(deepcopy(self.record), sdk_type=code, sdk_subtype=code,
                          symbology=name)
            record["provenance"]["geometry_policy"] = "sdk-reported-unverified-extent"
            self.write([record])
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.load()

    def test_null_and_empty_sdk_text_are_not_inferred_from_filename(self):
        self.write([sidecar_record(self.identity, text=None), sidecar_record(self.identity, text="")])
        self.assertEqual(tuple(r.value for r in self.load()), (None, ""))

    def test_code128_and_gs1_preserve_literal_controls_and_all_trust_checks(self):
        value = "\x00\x1d001234 Latin-1:\xe9  \n"
        for code, name in ((11, "Code 128"), (20, "GS1-128")):
            original = dict(deepcopy(self.record), sdk_type=code, sdk_subtype=code,
                            symbology=name, value=value)
            self.write([original])
            loaded, = self.load()
            self.assertEqual((loaded.symbology, loaded.value), (name, value))
            for changes in ({"source_sha512": "e" * 128}, {"normalized_sha256": "e" * 64},
                            {"width": 41}, {"height": 31}):
                with self.subTest(code=code, changes=changes), self.assertRaises(ValueError):
                    self.load(**changes)
            for changed in (
                    dict(deepcopy(original), symbology="EAN-13"),
                    dict(deepcopy(original), corners=[0, 0] * 4),
                    dict(deepcopy(original), geometry_status="invalid"),
                    dict(deepcopy(original), sdk_subtype=True)):
                self.write([changed])
                with self.subTest(code=code, changed=changed), self.assertRaises(ValueError):
                    self.load()
            for change in ({"source": None}, {"coverage": "complete"},
                           {"coordinate_system": "raw-pixels"},
                           {"geometry_policy": "guessed"}, {"calibration_id": "bad"},
                           {"sdk_library_sha256": "not a digest"}):
                changed = deepcopy(original)
                changed["provenance"].update(change)
                self.write([changed])
                with self.subTest(code=code, provenance=change), self.assertRaises(ValueError):
                    self.load()

    def test_additional_linear_types_preserve_actual_symbology_and_owned_text(self):
        for code, name, value in LINEAR_SDK_CASES:
            for subtype in (None, code, 7, -(2**31), 2**31 - 1):
                with self.subTest(code=code, subtype=subtype):
                    record = dict(deepcopy(self.record), sdk_type=code,
                                  sdk_subtype=subtype, symbology=name, value=value)
                    self.write([record])
                    original_bytes = self.path.read_bytes()
                    reference, = self.load()
                    self.assertEqual((reference.symbology, reference.value), (name, value))
                    self.assertEqual(reference.region.corners, tuple(record["corners"]))
                    self.assertEqual((reference.region.left, reference.region.top,
                                      reference.region.right, reference.region.bottom),
                                     (5, 4, 32, 21))
                    self.assertEqual(self.path.read_bytes(), original_bytes)
                    record["corners"][0] = 999
                    self.write([])
                    self.assertEqual(reference.region.corners[0], 5.25)
                    with self.assertRaises(FrozenInstanceError):
                        reference.value = "changed"

    def test_additional_linear_types_retain_strict_parser_boundaries(self):
        for code, name, value in LINEAR_SDK_CASES:
            original = dict(deepcopy(self.record), sdk_type=code, sdk_subtype=code,
                            symbology=name, value=value)
            self.write([original])
            for change in ({"source_sha512": "e" * 128},
                           {"normalized_sha256": "e" * 64},
                           {"width": 41}, {"height": 31}):
                with self.subTest(code=code, identity=change), self.assertRaises(ValueError):
                    self.load(**change)
            for change in (
                    {"symbology": "Interleaved 2 of 5" if code == 21 else "ITF-14"},
                    {"sdk_type": 15 if code == 21 else 21},
                    {"sdk_type": True}, {"sdk_type": str(code)}, {"sdk_type": float(code)},
                    {"sdk_subtype": True}, {"sdk_subtype": str(code)},
                    {"sdk_subtype": 1.0}, {"sdk_subtype": -(2**31) - 1},
                    {"sdk_subtype": 2**31}, {"value": 123},
                    {"geometry_status": "invalid"}, {"corners": [0, 0] * 4},
                    {"corners": [0, 0, 10, 0, 10, float("nan"), 0, 10]},
                    {"corners": [5, 5, 30, 20, 5, 20, 30, 5]},
                    {"rect": {"left": True, "top": 4, "right": 32, "bottom": 21}},
                    {"rect": {"left": 5, "top": 4, "right": 31, "bottom": 21}}):
                self.write([dict(deepcopy(original), **change)])
                with self.subTest(code=code, record=change), self.assertRaises(ValueError):
                    self.load()
            missing_subtype = deepcopy(original)
            del missing_subtype["sdk_subtype"]
            self.write([missing_subtype])
            with self.subTest(code=code, missing_subtype=True), self.assertRaises(ValueError):
                self.load()
            for change in ({"source": None}, {"coverage": "complete"},
                           {"coordinate_system": "raw-pixels"}, {"geometry_policy": "guessed"},
                           {"source_sha512": "e" * 128}, {"normalized_sha256": "e" * 64},
                           {"width": True}, {"height": 31}, {"calibration_id": "bad"},
                           {"sdk_library_sha256": "bad"}):
                changed = deepcopy(original)
                changed["provenance"].update(change)
                self.write([changed])
                with self.subTest(code=code, provenance=change), self.assertRaises(ValueError):
                    self.load()

    def test_qr_long_control_payloads_and_multiple_owned_locations(self):
        value = "https://example.org/" + "a" * 1024 + "\0\n\t/../é"
        first = dict(deepcopy(self.record), sdk_type=13, sdk_subtype=1,
                     symbology="QR Code", value=value)
        second = deepcopy(first)
        second["corners"] = [x + (2 if i % 2 == 0 else 1) for i, x in enumerate(second["corners"])]
        second["rect"] = {"left": 7, "top": 5, "right": 34, "bottom": 22}
        self.write([first, second])
        original = self.path.read_bytes()
        loaded = self.load()
        self.assertEqual([item.value for item in loaded], [value, value])
        self.assertEqual([item.symbology for item in loaded], ["QR Code", "QR Code"])
        self.assertNotEqual(loaded[0].region, loaded[1].region)
        self.assertEqual(self.path.read_bytes(), original)
        for change in ({"normalized_sha256": "e" * 64}, {"source_sha512": "e" * 128}, {"width": 41}):
            with self.subTest(identity=change), self.assertRaises(ValueError):
                self.load(**change)
        for change in ({"value": ""}, {"value": None}, {"value": 13},
                       {"sdk_type": 28, "symbology": "Micro QR Code"},
                       {"symbology": "Code 39"}, {"corners": [0, 0] * 4}):
            self.write([dict(deepcopy(first), **change)])
            with self.subTest(record=change), self.assertRaises(ValueError):
                self.load()
        for policy in ("support-only", "sdk-reported-unverified-extent"):
            changed = deepcopy(first)
            changed["provenance"]["geometry_policy"] = policy
            self.write([changed])
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                self.load()

    def test_other_sdk_types_remain_ineligible_even_with_valid_identity(self):
        for code in (1, 12, 16, 19, 28, 37):
            self.write([dict(self.record, sdk_type=code, symbology=symbology_for_sdk(code, None))])
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.load()

    def test_empty_means_unknown_and_missing_is_an_io_error(self):
        self.write([])
        self.assertEqual(self.load(), ())
        self.path.unlink()
        with self.assertRaises(OSError):
            self.load()

    def test_clipped_exclusive_rect_does_not_replace_original_polygon(self):
        corners = [-4.25, -2.5, 30.1, -2.5, 30.1, 35.75, -4.25, 35.75]
        self.record.update(corners=corners, rect={"left": 0, "top": 0, "right": 31, "bottom": 30})
        self.write([self.record])
        region = self.load()[0].region
        self.assertEqual(region.corners, tuple(corners))
        self.assertEqual((region.left, region.top, region.right, region.bottom), (0, 0, 31, 30))

    def test_image_identity_mismatches_are_rejected(self):
        for code, name, value in EAN_UPC_CASES:
            self.write([dict(self.record, sdk_type=code, symbology=name, value=value)])
            for changes in ({"source_sha512": "e" * 128}, {"normalized_sha256": "e" * 64},
                            {"width": 41}, {"height": 31}, {"width": True},
                            {"height": 0}, {"source_sha512": "not-a-hash"}):
                with self.subTest(code=code, changes=changes), self.assertRaises(ValueError):
                    self.load(**changes)

    def test_rect_boolean_mismatch_and_malformed_geometry_are_rejected(self):
        changes = [
            {"rect": {"left": 5, "top": 4, "right": 31, "bottom": 21}},
            {"rect": {"left": True, "top": 4, "right": 32, "bottom": 21}},
            {"rect": {"left": 5.0, "top": 4, "right": 32, "bottom": 21}},
            {"corners": [0, 0] * 4},
            {"corners": [5, 5, 30, 20, 5, 20, 30, 5]},
            {"corners": [0, 0, 10, 0, 10, float("nan"), 0, 10]},
            {"corners": [0, 0, 10, 0, 10, float("inf"), 0, 10]},
            {"corners": [True, 0, 10, 0, 10, 10, 0, 10]},
            {"corners": [5, 5, 30, 5, 30, 20]},
            {"corners": [50, 50, 60, 50, 60, 60, 50, 60]},
            # AABB overlaps the image, but the diagonal polygon does not.
            {"corners": [39, -10, 50, 1, 49, 2, 38, -9]},
            {"corners": self.record["corners"][2:] + self.record["corners"][:2]},
        ]
        for code, name, value in EAN_UPC_CASES:
            record = dict(self.record, sdk_type=code, symbology=name, value=value)
            for change in changes:
                with self.subTest(code=code, change=change):
                    self.write([dict(record, **change)])
                    with self.assertRaises(ValueError):
                        self.load()

    def test_provenance_and_sdk_types_are_not_silently_coerced(self):
        changes = [{"source": None}, {"coverage": "complete"},
                   {"coordinate_system": "raw-pixels"}, {"geometry_policy": "guessed"},
                   {"sdk_library_sha256": None}, {"sdk_version": 397},
                   {"calibration_id": "unverified"}, {"width": 40.0},
                   {"height": True}, {"normalized_sha256": "bad"}]
        for code, name, value in EAN_UPC_CASES:
            for change in changes:
                record = dict(deepcopy(self.record), sdk_type=code, symbology=name, value=value)
                record["provenance"].update(change)
                with self.subTest(code=code, change=change):
                    self.write([record])
                    with self.assertRaises(ValueError):
                        self.load()
        for change in ({"sdk_type": True}, {"sdk_type": 8}, {"sdk_type": 11},
                       {"sdk_type": "7"}, {"sdk_type": 7.0}, {"sdk_subtype": True},
                       {"sdk_subtype": "7"}, {"symbology": "UPC-A"}, {"value": 123}):
            self.write([dict(self.record, **change)])
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.load()

    def test_malformed_json_records_are_rejected(self):
        for document in ({"barcodes": []}, None, [None], [{}], [dict(self.record, provenance=None)]):
            self.write(document)
            with self.subTest(document=document), self.assertRaises(ValueError):
                self.load()
        for content in ('[', '[{"value":null,"value":"duplicate"}]', '\ud800'):
            if content == '\ud800':
                self.path.write_bytes(b"\xff")
            else:
                self.path.write_text(content)
            with self.subTest(content=repr(content)), self.assertRaises(ValueError):
                self.load()

    def test_sdk_result_type_mapping_not_activation_masks(self):
        self.assertEqual(symbology_for_sdk(7, 7), "EAN-13")
        self.assertEqual(symbology_for_sdk(7, None), "EAN-13")
        self.assertEqual(symbology_for_sdk(8, 7), "EAN-8")
        self.assertEqual(symbology_for_sdk(9, None), "UPC-A")
        self.assertEqual(symbology_for_sdk(10, None), "UPC-E")
        for code, subtype in ((0, None), (999, None), (True, None), (7, False), (7, 2**31)):
            with self.subTest(code=code, subtype=subtype), self.assertRaises(ValueError):
                symbology_for_sdk(code, subtype)
