# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Generated comparison and independent measurement clock contracts."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from raw_protocol import request_options, supported_mask, validate_budget


EXPECTED = "036000291452"


def result(texts=(), *, complete=True):
    return {"barcodes": [{"text": text, "symbology": "EAN_UPC", "left": 0, "top": 0,
                          "right": 1, "bottom": 1, "corners": [0, 0, 1, 0, 1, 1, 0, 1],
                          "votes": 3, "scanlines": 3, "fit_error": .01,
                          "qr_info": None, "data_matrix_info": None, "pdf417_info": None,
                          "aztec_info": None, "maxicode_info": None, "data_bar_info": None,
                          "dotcode_info": None, "itf_info": None,
                          "ean_upc_info": {"subtype": "UPC_A", "supplement": None}}
                         for text in texts], "complete": complete, "elapsed_ms": 2.5,
            "stop_reason": "complete" if complete else "deadline", "localization_ms": 1.25}


def scan_observation(target, response, *, budget_ms, max_regions, symbology_mask=None):
    mask = supported_mask(target) if symbology_mask is None else symbology_mask
    return {**response, "request_options": request_options(
        validate_budget(budget_ms, target), mask, 15, 0, max_regions)}


class MaintainedToolBoundaryTests(unittest.TestCase):
    def test_conformance_compares_evidence_but_not_independent_clocks(self):
        from generated_conformance import compare
        expected = result([EXPECTED])
        actual = deepcopy(expected)
        actual.update(elapsed_ms=20., localization_ms=10.)
        compare(expected, actual, "fixture", "native")
        for field, value in (("votes", 2), ("scanlines", 4), ("fit_error", .02)):
            invalid = deepcopy(actual)
            invalid["barcodes"][0][field] = value
            with self.subTest(field=field):
                with self.assertRaises(AssertionError):
                    compare(expected, invalid, "fixture", "native")
        invalid = deepcopy(actual)
        invalid["stop_reason"] = "deadline"
        with self.assertRaises(AssertionError):
            compare(expected, invalid, "fixture", "native")

    def test_benchmark_keeps_api_outer_and_localization_statistics_distinct(self):
        from generated_benchmark import stats
        rows = [{"elapsed_ms": 2., "outer_elapsed_ms": 5., "localization_ms": 1.},
                {"elapsed_ms": 4., "outer_elapsed_ms": 7., "localization_ms": 3.}]
        self.assertEqual(stats(rows)["p95_ms"], 4.)
        self.assertEqual(stats(rows, "outer_elapsed_ms")["p95_ms"], 7.)
        self.assertEqual(stats(rows, "localization_ms")["p95_ms"], 3.)

    def test_conformance_rejects_shared_empty_decode_after_ordinary_owners_close(self):
        import generated_conformance as conformance
        import generated_special_cases as gate
        from test_generated_special_cases import special_fixture
        from PIL import Image
        events = []
        sessions = []

        class Owner:
            def __init__(self, target, command, **options):
                self.target = target
                sessions.append(self)
                events.append(("open", target))

            def scan(self, *args, **options):
                events.append(("scan", self.target))
                return scan_observation(self.target, result(), **options)

            def close(self):
                events.append(("close", self.target))

        bundle = {"marker": "predetermined-special-cases-v1", "selected_types": ["DATA_MATRIX"]}

        def prepare(root, types):
            self.assertTrue(Path(str(root).removesuffix(".inputs")).is_file())
            self.assertEqual(tuple(types), ("DATA_MATRIX",))
            bundle.update(special_fixture(root))
            return bundle

        def execute(actual_bundle, deployments, **options):
            self.assertIs(actual_bundle, bundle)
            self.assertEqual(sum(event[0] == "close" for event in events), len(sessions))
            self.assertEqual([(row["target"], row["backend"]) for row in deployments],
                             [("rust-reference", "rust"), ("rust", "rust")])
            self.assertEqual(options, {"operations": ("scan",), "blocked_reason": None})
            return gate.execute_special_cases(actual_bundle, deployments, **options)

        with TemporaryDirectory() as directory:
            output = Path(directory) / "conformance.json"
            with patch.object(conformance, "Session", Owner), \
                    patch.object(conformance, "prepare_special_cases", side_effect=prepare), \
                    patch.object(conformance, "execute_special_cases", side_effect=execute), \
                    patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    patch("consumers.Session", Owner):
                with self.assertRaisesRegex(AssertionError, "special-case conformance"):
                    conformance.run_cases(
                        [("ordinary", Image.new("L", (2, 2), 255))],
                        {"rust": {"command": ["rust"], "authentication": {}}},
                        settings={"budget_ms": 0, "max_regions": 32, "targets": ["rust"]},
                        output=output, provenance={}, special_symbologies=("DATA_MATRIX",))
            report = json.loads(output.read_text())
        self.assertEqual(report["samples"][1]["comparison"], "matched")
        self.assertEqual(len(report["samples"]), 2)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["special_cases"]["complete"])
        self.assertEqual(report["special_cases"]["completed"], 2)
        self.assertFalse(report["special_cases"]["passed"])

    def test_benchmark_special_miss_is_untimed_and_fails_passing_ordinary_measurements(self):
        import generated_benchmark as benchmark
        import generated_special_cases as gate
        from test_generated_special_cases import special_fixture
        events = []
        receipts = {target: {"command": [target]} for target in ("rust", "java")}

        class Owner:
            def __init__(self, target, command, **options):
                self.target = target
                self.special = "operation" in options
                events.append(("open", target))

            def scan(self, *args, **options):
                events.append(("scan", self.target))
                clocks = {"elapsed_ms": 4000., "outer_elapsed_ms": 5000.} if self.special else {
                    "outer_elapsed_ms": 4.}
                return scan_observation(self.target, {**result(), **clocks}, **options)

            def close(self):
                events.append(("close", self.target))

        bundle = None

        def execute(actual_bundle, deployments, **options):
            self.assertIs(actual_bundle, bundle)
            self.assertEqual([row["target"] for row in deployments], list(receipts))
            self.assertEqual(events.count(("close", "rust")), 1)
            self.assertEqual(events.count(("close", "java")), 1)
            self.assertEqual(sum(event[0] == "scan" for event in events), 10)
            self.assertEqual(options, {"operations": ("scan",), "blocked_reason": None})
            return gate.execute_special_cases(actual_bundle, deployments, **options)

        with TemporaryDirectory() as directory, \
                patch.object(benchmark, "Session", Owner), \
                patch.object(benchmark, "execute_special_cases", side_effect=execute), \
                patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                patch("consumers.Session", Owner):
            bundle = special_fixture(directory)
            report, failed = benchmark.measure_prepared(
                [("ordinary", "negative", b"\xff", {})], receipts,
                settings={"budget_ms": 100, "max_regions": 32},
                provenance={"files": {}}, special_cases=bundle)
        self.assertTrue(failed)
        self.assertEqual(report["image_count"], 1)
        self.assertEqual(report["passes"], 5)
        self.assertTrue(report["special_cases"]["complete"])
        self.assertEqual(report["special_cases"]["completed"], 2)
        self.assertFalse(report["special_cases"]["passed"])
        for target in report["targets"].values():
            self.assertEqual(len(target["samples"]), 5)
            self.assertTrue(target["summary"]["meets_target"])
            self.assertEqual(target["summary"]["median_ms"], 2.5)
            self.assertEqual(target["summary"]["outer_call"]["median_ms"], 4.)
            self.assertEqual(target["strata"]["negative"]["elapsed_ms"]["samples"], 5)

    def test_optional_specials_preserve_private_runner_behavior(self):
        import generated_benchmark as benchmark
        import generated_conformance as conformance
        with patch.object(conformance, "Session") as owner, \
                patch.object(conformance, "prepare_special_cases") as prepare, \
                patch.object(conformance, "execute_special_cases") as execute, \
                TemporaryDirectory() as directory:
            report = conformance.run_cases(
                [], {"rust": {"command": [], "authentication": {}}},
                settings={"budget_ms": 0, "max_regions": 32, "targets": ["rust"]},
                output=Path(directory) / "private.json", provenance={})
            self.assertEqual(owner.return_value.close.call_count, 2)
            prepare.assert_not_called()
            execute.assert_not_called()
            self.assertNotIn("special_cases", report)
        with patch.object(benchmark, "Session") as owner, \
                patch.object(benchmark, "execute_special_cases") as execute:
            owner.return_value.scan.return_value = {**result(), "outer_elapsed_ms": 4.}
            report, failed = benchmark.measure_prepared(
                [("ordinary", "negative", b"\xff", {})], {"rust": {"command": []}},
                settings={"budget_ms": 100, "max_regions": 32}, provenance={"files": {}})
            execute.assert_not_called()
            self.assertFalse(failed)
            self.assertNotIn("special_cases", report)

    def test_benchmark_ordinary_owner_failure_blocks_special_calls(self):
        import generated_benchmark as benchmark
        with patch.object(benchmark, "Session") as owner, \
                patch.object(benchmark, "execute_special_cases") as execute:
            owner.return_value.scan.side_effect = RuntimeError("ordinary transport failed")
            execute.return_value = {"complete": False, "passed": False, "errors": ["blocked"]}
            report, failed = benchmark.measure_prepared(
                [("ordinary", "negative", b"\xff", {})], {"rust": {"command": []}},
                settings={"budget_ms": 100, "max_regions": 32}, provenance={"files": {}},
                special_cases={"marker": "predetermined-special-cases-v1"})
            owner.return_value.close.assert_called_once()
            self.assertIn("ordinary transport failed", execute.call_args.kwargs["blocked_reason"])
        self.assertTrue(failed)
        self.assertEqual(len(report["targets"]["rust"]["samples"]), 5)
        self.assertFalse(report["special_cases"]["complete"])

    def test_public_conformance_cli_selects_all_special_formats(self):
        import generated_conformance as conformance
        from barry_testdata import SUPPORTED_SYMBOLOGIES
        from raw_protocol import SYMBOLOGY_NAMES
        with TemporaryDirectory() as directory, \
                patch.object(sys, "argv", ["generated_conformance.py", "--targets", "rust",
                                          "--output", str(Path(directory) / "report.json")]), \
                patch.object(conformance, "deployment_receipts", return_value={}), \
                patch.object(conformance, "generated_cases", return_value=[]), \
                patch.object(conformance, "run_cases", return_value={}) as run:
            conformance.main()
        selected = run.call_args.kwargs["special_symbologies"]
        self.assertEqual(tuple(selected), SYMBOLOGY_NAMES)
        self.assertCountEqual(selected, SUPPORTED_SYMBOLOGIES)
        self.assertIn("tools/generated_special_cases.py", run.call_args.kwargs["provenance"])
        self.assertIn("tests/barry_testdata/special_cases.py", run.call_args.kwargs["provenance"])

    def test_public_benchmark_cli_reserves_then_prepares_all_specials_before_pixels(self):
        import generated_benchmark as benchmark
        from barry_testdata import SUPPORTED_SYMBOLOGIES
        from raw_protocol import SYMBOLOGY_NAMES
        events = []
        bundle = {"marker": "predetermined-special-cases-v1"}
        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"

            def prepare(root, types):
                self.assertTrue(output.is_file())
                self.assertEqual(root, Path(str(output) + ".inputs"))
                self.assertEqual(tuple(types), SYMBOLOGY_NAMES)
                self.assertCountEqual(types, SUPPORTED_SYMBOLOGIES)
                events.append("prepare")
                return bundle

            def images():
                self.assertEqual(events, ["prepare"])
                events.append("pixels")
                return []

            with patch.object(sys, "argv", ["generated_benchmark.py", "--output", str(output)]), \
                    patch.object(benchmark, "deployment_receipts", return_value={}), \
                    patch.object(benchmark, "prepare_special_cases", side_effect=prepare), \
                    patch.object(benchmark, "generated_images", side_effect=images), \
                    patch.object(benchmark, "measure_prepared",
                                 return_value=({"targets": {}}, False)) as measure:
                benchmark.main()
            self.assertIs(measure.call_args.kwargs["special_cases"], bundle)
            self.assertIn("tools/generated_special_cases.py",
                          measure.call_args.kwargs["provenance"]["files"])
            self.assertIn("tests/barry_testdata/special_cases.py",
                          measure.call_args.kwargs["provenance"]["files"])
            self.assertEqual(json.loads(output.read_text()), {"targets": {}})

    def test_conformance_failed_special_preparation_is_retained_without_opening_owners(self):
        import generated_conformance as conformance
        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            with patch.object(conformance, "Session") as owner, \
                    patch.object(conformance, "prepare_special_cases",
                                 side_effect=ValueError("invalid special identity")), \
                    patch.object(conformance, "execute_special_cases") as execute:
                with self.assertRaisesRegex(ValueError, "invalid special identity"):
                    conformance.run_cases(
                        [], {"rust": {"command": [], "authentication": {}}},
                        settings={"budget_ms": 0, "max_regions": 32, "targets": ["rust"]},
                        output=output, provenance={}, special_symbologies=("DATA_MATRIX",))
                owner.assert_not_called()
                execute.assert_not_called()
            report = json.loads(output.read_text())
        self.assertEqual(report["status"], "error")
        self.assertIn("invalid special identity", report["error"])

    def test_benchmark_special_authentication_error_preserves_ordinary_samples(self):
        import generated_benchmark as benchmark
        with patch.object(benchmark, "Session") as owner, \
                patch.object(benchmark, "execute_special_cases",
                             side_effect=ValueError("changed special pixels")):
            owner.return_value.scan.return_value = {**result(), "outer_elapsed_ms": 4.}
            report, failed = benchmark.measure_prepared(
                [("ordinary", "negative", b"\xff", {})], {"rust": {"command": []}},
                settings={"budget_ms": 100, "max_regions": 32}, provenance={"files": {}},
                special_cases={"marker": "predetermined-special-cases-v1"})
        self.assertTrue(failed)
        self.assertEqual(report["special_cases_error"], "ValueError: changed special pixels")
        self.assertTrue(report["targets"]["rust"]["summary"]["meets_target"])
        self.assertEqual(len(report["targets"]["rust"]["samples"]), 5)

    def test_conformance_ordinary_mismatch_does_not_suppress_independent_special_calls(self):
        import generated_conformance as conformance
        from PIL import Image
        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            with patch.object(conformance, "Session") as owner, \
                    patch.object(conformance, "prepare_special_cases", return_value={}), \
                    patch.object(conformance, "execute_special_cases",
                                 return_value={"complete": True, "passed": True}) as execute:
                owner.return_value.scan.side_effect = [result([EXPECTED]), result()]
                with self.assertRaises(AssertionError):
                    conformance.run_cases(
                        [("ordinary", Image.new("L", (1, 1), 255))],
                        {"rust": {"command": [], "authentication": {}}},
                        settings={"budget_ms": 0, "max_regions": 32, "targets": ["rust"]},
                        output=output, provenance={}, special_symbologies=("DATA_MATRIX",))
                self.assertIsNone(execute.call_args.kwargs["blocked_reason"])
                self.assertEqual(owner.return_value.close.call_count, 2)
            report = json.loads(output.read_text())
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["samples"][1]["comparison"], "mismatch")
        self.assertTrue(report["special_cases"]["passed"])
