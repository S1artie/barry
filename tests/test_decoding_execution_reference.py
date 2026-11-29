# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Behavioral boundaries of frozen public-policy and independent-truth checks."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from historical_decoding_comparison import compare_observation, independent_truth_differences


class FrozenObservationTests(unittest.TestCase):
    def setUp(self):
        self.expected = {"complete": True, "stop_reason": "complete", "barcodes": [{
            "text": "\x00\ná", "symbology": "CODE_128", "left": 1, "top": 2,
            "right": 41, "bottom": 22, "corners": [1., 2., 41., 2., 41., 22., 1., 22.],
            "votes": 2, "scanlines": 3, "fit_error": .1}]}

    def test_winner_text_type_votes_and_completion_are_exact(self):
        for field, replacement in (("text", "\x00\na"), ("symbology", "EAN_13"),
                                   ("votes", 3), ("scanlines", 4)):
            with self.subTest(field=field):
                changed = deepcopy(self.expected)
                changed["barcodes"][0][field] = replacement
                self.assertTrue(compare_observation(changed, self.expected))
        changed = deepcopy(self.expected)
        changed.update(complete=False, stop_reason="deadline")
        self.assertTrue(compare_observation(changed, self.expected))

    def test_only_declared_geometry_and_error_tolerances_are_permitted(self):
        changed = deepcopy(self.expected)
        changed["barcodes"][0]["corners"][0] += .049
        changed["barcodes"][0]["left"] += 1
        changed["barcodes"][0]["fit_error"] += .000009
        self.assertEqual(compare_observation(changed, self.expected), [])
        for field in ("corners", "left", "fit_error"):
            with self.subTest(field=field):
                invalid = deepcopy(self.expected)
                if field == "corners":
                    invalid["barcodes"][0][field][0] += .051
                elif field == "left":
                    invalid["barcodes"][0][field] += 2
                else:
                    invalid["barcodes"][0][field] += .000021
                self.assertTrue(compare_observation(invalid, self.expected))


class IndependentTruthTests(unittest.TestCase):
    def test_control_text_spaces_and_spatial_copy_multiplicity_are_not_normalized(self):
        expected = [{"symbology": "CODE_128", "text": " \x00\ná "}] * 2
        row = {"truth": {"expected_payloads": expected}}
        self.assertEqual(independent_truth_differences(row, {"barcodes": deepcopy(expected)}), [])
        for records in (expected[:1], expected + expected[:1],
                        [{"symbology": "CODE_128", "text": "\x00\ná"}] * 2):
            with self.subTest(records=records):
                self.assertTrue(independent_truth_differences(row, {"barcodes": records}))

    def test_only_explicit_upca_synthetic_equivalence_is_allowed(self):
        row = {"truth": {"scene_payload": "0036000291452", "body_count": 1,
                          "valid_complete_body": True}}
        good = {"barcodes": [{"symbology": "UPC_A", "text": "036000291452"}]}
        self.assertEqual(independent_truth_differences(row, good), [])
        for symbology, text in (("EAN_13", "036000291452"), ("UPC_A", "36000291452")):
            self.assertTrue(independent_truth_differences(
                row, {"barcodes": [{"symbology": symbology, "text": text}]}))

    def test_invalid_body_rejection_is_not_a_positive_only_unknown(self):
        value = {"barcodes": [{"symbology": "EAN_13", "text": "4006381333931"}]}
        self.assertTrue(independent_truth_differences(
            {"truth": {"valid_complete_body": False}}, value))
        self.assertEqual(independent_truth_differences(
            {"truth": {"valid_complete_body": None}}, value), [])


if __name__ == "__main__":
    unittest.main()
