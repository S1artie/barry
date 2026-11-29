# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Functional correctness is exact truth, not exhaustive-search completion."""
from __future__ import annotations
from contextlib import ExitStack, contextmanager, redirect_stderr
from io import StringIO
import copy
import hashlib
import json

from pathlib import Path
import sys
import unittest
import tempfile
import threading
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from generated_special_cases import check_control_result


def _prepared_products(**participants):
    products = {}
    for target, weight in participants.items():
        products[target] = {"commands": {"evaluation_commands": {target: [target + "-owner"]}},
                            "allocation": {"requested_participants": 0, "resolved_participants": weight}}
    if "rust" in products:
        products["rust"].update(selected_rust={"platform": "windows-x86_64"},
                                 product_artifacts={"c_static_consumer": "static-owner",
                                                    "c_shared_consumer": "shared-owner",
                                                    "c_shared": "canonical/barry.dll"})
    return products


def _ordinary_control(root, *, filename="ordinary.gray"):
    root.mkdir()
    data = b"\xff" * 16
    (root / filename).write_bytes(data)
    return {"file": filename, "symbology": 11, "text": "9751220", "payloadHex": "39373531323230",
            "width": 4, "height": 4, "stride": 4, "corners": [0, 0, 4, 0, 4, 4, 0, 4],
            "sha256": hashlib.sha256(data).hexdigest()}


def _ordinary_manifest(root, *, workers):
    manifest = {"controls": [_ordinary_control(root)]}
    (root / "controls.json").write_text(json.dumps(manifest))
    return manifest


@contextmanager
def _mock_smoke(products, owner, *, controls=_ordinary_manifest, authenticate=None, empty=False, fixture=None):
    """Replace product and corpus producers, not the owner planner or evidence replay."""
    import generated_smoke
    import generated_special_cases as gate
    from test_generated_special_cases import special_fixture

    source_bundle = {}

    def prepare(root, selected, *, workers):
        source_bundle.update((fixture or special_fixture)(root, empty=empty))
        for name in selected:
            if name not in source_bundle["selected_types"]:
                source_bundle["datasets"].append({"symbology": name, "path": "special-cases/" + name,
                                                  "manifest_sha256": "b" * 64, "case_ids": []})
        source_bundle["selected_types"] = selected
        return source_bundle

    def dataset(root, name, path, *, write_raw, historical=False):
        assert not write_raw and not historical
        declared = next(item for item in source_bundle["datasets"] if item["symbology"] == name)
        return declared, [case for case in source_bundle["cases"] if case["symbology"] == name]

    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(generated_smoke, "prepare_products", return_value=products))
        stack.enter_context(mock.patch.object(generated_smoke, "authenticate_products", return_value=products,
                                             side_effect=authenticate))
        stack.enter_context(mock.patch("generated_controls.generated_preflight"))
        baseline = stack.enter_context(mock.patch("generated_controls.prepare_controls", side_effect=controls))
        stack.enter_context(mock.patch.object(gate, "prepare_special_cases", side_effect=prepare))
        stack.enter_context(mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value))
        stack.enter_context(mock.patch.object(gate, "_dataset", side_effect=dataset))
        stack.enter_context(mock.patch("consumers.Session", owner))
        yield baseline


def _named_result(target, operation, args, options):
    from raw_protocol import request_options, supported_mask
    from test_generated_special_cases import special_result

    cap = len(args[0]) if operation == "decode_regions" else options["max_regions"]
    return {**special_result(), "request_options": request_options(0, supported_mask(target), 15, 0, cap)}


def _ordinary_rows(output):
    data = (output / "outcomes.jsonl").read_bytes()
    binding = {"path": "outcomes.jsonl", "sha256": hashlib.sha256(data).hexdigest()}
    return binding, [json.loads(line) for line in data.splitlines()]


class FunctionalGradingTests(unittest.TestCase):
    """Finished partial records retain the same strict truth requirements."""

    def test_partial_acceptance_does_not_drop_payload_type_or_multiplicity(self):
        """Work limits are not a quality floor; wrong/extra records still fail."""
        from test_generated_special_cases import retail_fixture, retail_record

        control = retail_fixture(None)
        correct = retail_record(control, attached=False)
        cases = (
            ("finished-partial", [correct], True),
            ("wrong-valid-payload", [{**correct, "text": "5901234123457"}], False),
            ("wrong-type-same-payload", [{**correct, "symbology": "CODE_128"}], False),
            ("duplicate", [correct, dict(correct)], False),
        )
        for name, records, expected in cases:
            with self.subTest(case=name):
                result = {"barcodes": records, "complete": False,
                          "stop_reason": "work_limit", "localization_ms": 0.0}
                result.update(elapsed_ms=2.0, outer_elapsed_ms=3.0)
                try:
                    check_control_result(result, control, "scan")
                except AssertionError:
                    accepted = False
                else:
                    accepted = True
                self.assertEqual(accepted, expected)

    def test_typed_geometry_accepts_ctypes_snapshot_without_accepting_barcodes(self):
        from barry import LocalizationResult, Region
        from barry.results import result_to_dict
        from generated_smoke import _require_body

        corners = (0., 0., 4., 0., 4., 4., 0., 4.)
        region = Region(0, 0, 4, 4, corners)
        snapshot = result_to_dict(LocalizationResult((region,), True, "complete", 0.))
        control = {"corners": list(corners)}
        for family in ('aztec', 'maxicode'):
            with self.subTest(family=family):
                _require_body(snapshot, control, True, family)
                _require_body(json.loads(json.dumps(snapshot)), control, True, family)
                with self.assertRaisesRegex(AssertionError, 'geometry only'):
                    _require_body({**snapshot, 'barcodes': []}, control, True, family)
                with self.assertRaisesRegex(AssertionError, 'not localized'):
                    _require_body({**snapshot, 'regions': ()}, control, True, family)

    def test_dotcode_control_masks_preserve_old_subset_and_deadline_reuse(self):
        from generated_smoke import _dotcode_cases

        control = {"file": "dotcode-barry42.gray"}
        for operation in ("scan", "decode_regions", "find_regions"):
            checks = list(_dotcode_cases(control, operation))
            self.assertTrue(all(witness is control for _, witness, _ in checks))
            options = [(label, opts) for label, _, opts in checks]
            self.assertEqual([opts["symbology_mask"] for label, opts in options if label == "dotcode-unknown-bit"],
                             [0x100000, 0x110000])
            self.assertEqual(options[-5:], [
                ("dotcode-deadline", {"symbology_mask": 0x10000, "budget_ms": 1}),
                ("dotcode-only", {"symbology_mask": 0x10000}),
                ("dotcode-databar-and-dotcode", {"symbology_mask": 0x18000}),
                ("dotcode-padded", {"symbology_mask": 0x10000}),
                ("dotcode-all-enabled", {"budget_ms": 1000}),
            ])
            old = [opts for label, opts in options if label == "dotcode-old-subset"]
            self.assertEqual(old, [] if operation == "find_regions" else [{"symbology_mask": 0x4ee70}])

    def test_named_retail_selection_exercises_each_subtype_and_owner_reuse(self):
        from generated_smoke import _retail_cases

        roles = {"ean-upc-ean-13-4-05": "EAN_13", "ean-upc-ean-8-9-05": "EAN_8",
                 "ean-upc-upc-a-0-05": "UPC_A", "ean-upc-upc-e-1-05": "UPC_E",
                 "ean-upc-nearby-qr": None}
        quad = [1, 2, 61, 2, 61, 42, 1, 42]
        controls = [{"role": role, "retailSubtype": subtype, "decode_corners": [quad]}
                    for role, subtype in roles.items()]
        for operation in ("scan", "decode_regions", "find_regions"):
            checks = list(_retail_cases(controls, operation))
            self.assertEqual([options["ean_upc_subtypes"] for label, _, options in checks
                              if label == "retail-subtype-enabled"], [1, 2, 4, 8])
            self.assertEqual([options["ean_upc_subtypes"] for label, _, options in checks
                              if label == "retail-subtype-excluded"],
                             [] if operation == "find_regions" else [14, 13, 11, 7])
            duplicate = [control["decode_corners"] for label, control, _ in checks
                         if label == "retail-duplicate-proposals"]
            self.assertEqual(duplicate, [[quad, quad]] if operation == "decode_regions" else [])
            self.assertEqual(checks[-1], ("retail-padded", controls[0],
                                         {"symbology_mask": 0x20000, "supplement_policy": 1}))

    def test_named_family_controls_preserve_physical_subtype_and_reuse(self):
        from generated_smoke import _databar_cases, _family_cases
        from barry_testdata._databar import LINKAGES, SHAPES
        from raw_protocol import single_symbology_mask, supported_mask

        for family, field, all_subtypes, controls in (
                ("QR_CODE", "qr_subtypes", 7, {"qr-micro-m1-12345": 4}),
                ("PDF417", "pdf417_subtypes", 3, {"pdf417-compact-barry-417": 1, "pdf417-micro-barry-417": 2}),
        ):
            mask = single_symbology_mask(family)
            rows = list(_family_cases(family, {name: name for name in controls}))
            for name, own in controls.items():
                scheduled = [(label, options) for label, witness, options in rows if witness == name]
                self.assertEqual([options for label, options in scheduled if label.endswith("-subtypes")], [
                    {"symbology_mask": mask, field: own}, {"symbology_mask": mask, field: all_subtypes ^ own},
                    {"symbology_mask": mask, field: 0}, {"symbology_mask": 0, field: own},
                    {"symbology_mask": mask, field: own},
                ])
                self.assertEqual(scheduled[-2][1], {"symbology_mask": mask, field: own, "budget_ms": 1})
                self.assertIn({"symbology_mask": 0, field: all_subtypes + 1},
                              [options for label, options in scheduled if label.endswith("-invalid-option")])
        with self.assertRaises(ValueError):
            single_symbology_mask("MICROPDF417")

        roles = [f"databar-{shape}-{linkage.lower().replace('_', '-')}" for shape in SHAPES for linkage in LINKAGES]
        roles += ["databar-limited-iso-cc-a", "databar-orphan-cc-b", "databar-limited-nearby-micro"]
        rows = list(_databar_cases([{"role": role} for role in roles], "scan"))
        self.assertEqual([(control["role"], options) for label, control, options in rows
                          if label == "databar-detached-micro-only"],
                         [("databar-orphan-cc-b", {"symbology_mask": 0x800, "pdf417_subtypes": 2})])
        self.assertEqual([options["databar_subtypes"] for label, control, options in rows
                          if label == "databar-subtypes" and control["role"] == "databar-omnidirectional-standalone"],
                         [1, 2, 4, 0])
        for operation in ("scan", "decode_regions", "find_regions"):
            with self.subTest(operation=operation):
                requests = list(_databar_cases([{"role": role} for role in roles], operation))
                checks = [(label, opts) for label, control, opts in requests
                          if control["role"] == "databar-limited-iso-cc-a"]
                self.assertEqual([opts for label, opts in checks if label == "databar-all-enabled"],
                                 [{"symbology_mask": supported_mask("rust")}])
                self.assertEqual([opts for label, opts in checks if label == "databar-deadline"],
                                 [{"symbology_mask": 0x8000, "budget_ms": 1}])

    def test_named_composites_reuse_owners_and_replay_the_submitted_preference(self):
        import generated_special_cases as gate
        from barry_testdata.special_cases import _DATABAR_DEFINITIONS
        from raw_protocol import request_options, retained_subtype_request_options, supported_mask
        from test_generated_special_cases import retail_region, special_fixture

        # Represent the distinct full/primary polygons without requiring a scanner
        # here. The product smoke executes the real authenticated rasters.
        full = [2, 2, 98, 2, 98, 98, 2, 98]
        primary = [2, 55, 98, 55, 98, 98, 2, 98]
        named = {"databar-limited-iso-cc-a": "0113112345678906",
                 "databar-expanded-cc-b-variable-join": "10ABC",
                 "databar-limited-cc-b-escape": "0113112345678906"}
        definitions = {item["case_id"]: item["expected"] for item in _DATABAR_DEFINITIONS}
        word = "databar_read_linked_component"
        operations = ("scan", "decode_regions", "find_regions")
        calls = [("rust", operation) for operation in operations]
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            seed, = bundle["cases"]
            dataset, = bundle["datasets"]
            bundle["selected_types"] = ["GS1_DATABAR"]
            dataset.update(symbology="GS1_DATABAR", case_ids=list(named))
            bundle["cases"] = []
            for case_id in named:
                obj = {**definitions[case_id], "corners": full, "primary_corners": primary}
                reference = {"image": {"width": 100, "height": 100, "normalized_sha256": "pixels"},
                             "objects": [obj], "decode_corners": [full], "localization_corners": [full]}
                entry = {**seed["entry"], "width": 100, "height": 100, "stride": 100,
                         "path": str(Path(seed["entry"]["path"]).with_name(case_id + ".gray"))}
                Path(entry["path"]).write_bytes(b"\xff" * 10_000)
                bundle["cases"].append({**seed, "symbology": "GS1_DATABAR", "case_id": case_id,
                                        "entry": entry, "control": gate.databar_control(reference),
                                        "required_metadata": {}})

            submitted = {}
            owners = {}

            def open_owner(backend, command, *, operation, **_):
                self.assertNotIn(operation, owners)
                owner = owners[operation] = mock.Mock()

                def response(data, width, height, stride, *args, budget_ms, symbology_mask, max_regions=32, **nested):
                    regions, entry = args if operation == "decode_regions" else ((), args[0])
                    case_id = Path(entry["path"]).stem
                    preference = nested.get(word)
                    submitted.setdefault((operation, case_id), []).append(
                        (preference, [list(region.corners) for region in regions]))
                    if operation == "decode_regions":
                        max_regions = len(regions)
                    result = {"complete": True, "stop_reason": "complete", "localization_ms": 0,
                              "elapsed_ms": len(submitted), "request_options": request_options(
                                  budget_ms or 0, symbology_mask, 15, 0, max_regions, **nested)}
                    enabled = symbology_mask & 0x8000 and nested.get("databar_subtypes", 127)
                    if operation == "find_regions":
                        del result["localization_ms"]
                        return {**result, "regions": [retail_region(full)] if enabled else []}
                    if not enabled:
                        return {**result, "barcodes": []}
                    expected = definitions[case_id]
                    info = expected["data_bar_info"]
                    if preference == 0:
                        wire = {**info, "linkage": "LINKED_UNREAD", "secondary_offset": None, "extra_packets": []}
                    else:
                        wire = {**info, "extra_packets": [
                            {"identifier": packet["identifier"], "bytes": list(bytes.fromhex(packet["bytes_hex"]))}
                            for packet in info["extra_packets"]]}
                    return {**result, "barcodes": [{
                        **retail_region(primary if preference == 0 else full), "symbology": "GS1_DATABAR",
                        "text": named[case_id] if preference == 0 else expected["value"],
                        "data_bar_info": wire, "votes": 2, "scanlines": 2}]}

                getattr(owner, operation).side_effect = response
                return owner

            replay_args = dict(output_root=directory, expected_types=["GS1_DATABAR"], expected_calls=calls)
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch.object(gate, "_dataset", return_value=(dataset, bundle["cases"])), \
                    mock.patch("consumers.Session", side_effect=open_owner):
                summary = gate.execute_special_cases(
                    bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}], operations=operations)
                self.assertTrue(summary["passed"], summary)
                self.assertEqual(gate.authenticate_special_cases(summary, **replay_args), summary)
                for operation in operations:
                    owners[operation].close.assert_called_once()
                    for case_id in named:
                        quads = [full] if operation == "decode_regions" else []
                        expected = [(None, quads), (0, quads), (1, quads)]
                        if operation == "decode_regions":
                            expected.append((0, [primary]))
                        self.assertEqual(submitted[operation, case_id][:len(expected)], expected)

                path = Path(directory) / summary["outcomes_path"]
                rows = [json.loads(line) for line in path.read_text().splitlines()]
                def replay_mutation(row, mutate):
                    forged = copy.deepcopy(rows)
                    mutate(forged[rows.index(row)]["result"])
                    data = "".join(gate._canonical(item) + "\n" for item in forged).encode()
                    path.write_bytes(data)
                    with self.assertRaisesRegex(ValueError, "forged special result grade"):
                        gate.authenticate_special_cases({**summary, "outcomes_sha256": hashlib.sha256(data).hexdigest()},
                                                        **replay_args)

                for case_id in named:
                    off = next(row for row in rows if row["operation"] == "scan" and row["case_id"] == case_id
                               and row.get("selection") == "databar-primary-only")
                    on = next(row for row in rows if row["operation"] == "scan" and row["case_id"] == case_id
                              and "selection" not in row)
                    replay_mutation(off, lambda result: result.update(barcodes=on["result"]["barcodes"]))
                    replay_mutation(off, lambda result: result["barcodes"][0].update(corners=full))
                geometry = next(row for row in rows if row["operation"] == "find_regions"
                                and row.get("selection") == "databar-primary-only")
                shifted = [value + 1 for value in full]  # Still ≥ .80 IoU; not the same snapshot.
                replay_mutation(geometry, lambda result: result.update(regions=[retail_region(shifted)]))

                # Replay the predecessor schedule with exactly the nine old words.
                original = [row for row in rows if row.get("selection") in (None, "pdf-empty")]
                supported_raw9 = supported_mask("rust", protocol_version=9)
                for row in original:
                    request = row["request_options"]
                    options = retained_subtype_request_options(
                        0, request["enabled_mask"] & supported_raw9, 15, 0, request["max_regions"],
                        pdf417_subtypes=request["pdf417_subtypes"])
                    row["request_options"] = row["result"]["request_options"] = options
                    self.assertNotIn(word, options)
                old = gate._summarize(bundle, calls, original, summary["outcomes_path"], "raw9", retained_subtypes=True)
                self.assertTrue(old["passed"])
                self.assertEqual(old["scheduled"], 12)

    def test_raw11_probe_recovers_han_xin_eci_after_malformed_rows_and_rejects_stale_ready(self):
        from generated_smoke import _raw11_witness
        from raw_protocol import request_options

        corners = [18, 18, 192, 18, 192, 192, 18, 192]
        info = {"version": 4, "level": 4, "mask": 3, "gs1": False, "corrected_codewords": 0}
        control = {"role": "hanxin-utf8-eci", "file": "hanxin-utf8-eci.gray",
                   "width": 210, "height": 210, "stride": 215, "corners": corners,
                   "symbology": 20, "text": "汉é", "payloadHex": "e6b189c3a9",
                   "han_xin_info": {**info, "eci_controls": [{"offset": 0, "assignment": 26}]}}
        options = {"symbology_mask": 0x80000, "ean_upc_subtypes": 0, "itf_subtypes": 2,
                   "itf_min_length": 1, "itf_max_length": 5,
                   "qr_subtypes": 4, "pdf417_subtypes": 1, "databar_subtypes": 2,
                   "databar_read_linked_component": 0}
        expected = request_options(0, 0x80000, 0, 0, 32, itf_subtypes=2, itf_min_length=1, itf_max_length=5,
                                   qr_subtypes=4, pdf417_subtypes=1, databar_subtypes=2,
                                   databar_read_linked_component=0)
        allocation = {"available_cpus": 1, "participant_limit": 1, "pool_helpers": 0,
                      "participants_used": 0, "peak_participants": 0}
        ready = {"ready": True, "operation": "scan", "protocol_version": 11, "options_contract": 6,
                 "supported_symbologies": 0xfee70, "execution": allocation}
        errors = [{"error": value} for value in (
            "field count", "field count", "field count", "invalid selection", "invalid selection",
            "invalid selection", "invalid selection", "invalid unsigned field", "invalid selection",
            "invalid selection", "invalid selection", "invalid selection", "invalid selection", "invalid unsigned field",
        )]
        barcode = dict.fromkeys(("qr_info", "data_matrix_info", "pdf417_info", "aztec_info",
                                 "maxicode_info", "data_bar_info", "dotcode_info", "ean_upc_info", "itf_info"))
        barcode.update(symbology="HAN_XIN", text="汉é", votes=1, scanlines=0, corners=corners,
                       han_xin_info={**info, "has_text": True, "payload_bytes": [230, 177, 137, 195, 169],
                                     "eci_controls": [[0, 26]]})
        result = {"barcodes": [barcode], "complete": True, "stop_reason": "complete", "elapsed_ms": 1,
                  "outer_elapsed_ms": 2, "localization_ms": 1, "execution": allocation, "request_options": expected}

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch("generated_smoke.subprocess.run") as run:
            directory = Path(directory)
            cases = [(control, options)]

            def reply(hello, response):
                run.return_value = mock.Mock(returncode=0, stderr=b"", stdout="\n".join(
                    json.dumps(row) for row in (hello, *errors, response, {"closed": True})).encode("utf-8"))

            reply(ready, result)
            outcome = {}
            _raw11_witness("rust", ["owner", "--ready"], cases, directory, outcome)
            frame = [line.split("\t") for line in run.call_args.kwargs["input"].decode("utf-8").splitlines()]
            self.assertEqual([len(row) for row in frame], [9, 12, 15, *([16] * 12)])
            self.assertTrue(all(row[-1] == str(directory / "invalid-request-must-not-open.gray") for row in frame[:-1]))
            self.assertEqual(frame[4][4], str(0x1000))
            bad_words = ((10, "8"), (11, "4"), (12, "128"), (13, "2"), (13, "-1"))
            for row, (index, invalid) in zip(frame[9:14], bad_words, strict=True):
                self.assertEqual((row[4], row[index]), ("0", invalid))
            self.assertEqual(frame[-1], ["210", "210", "215", "0", "524288", "0", "0", "2", "1", "5",
                                         "4", "1", "2", "0", "32", str(directory / control["file"])])
            self.assertEqual(outcome["request_options"], [expected])
            wrong_mask = {**barcode, "han_xin_info": {**barcode["han_xin_info"], "mask": 2}}
            reply(ready, {**result, "barcodes": [wrong_mask]})
            with self.assertRaisesRegex(AssertionError, "Han Xin bodies did not jointly match"):
                _raw11_witness("rust", ["owner", "--ready"], cases, directory, {})

            reply({**ready, "protocol_version": 10, "supported_symbologies": 0x7ee70}, result)
            with self.assertRaisesRegex(ValueError, "readiness"):
                _raw11_witness("rust", ["owner", "--ready"], cases, directory, {})

            reply(ready, {**result, "request_options": {**expected, "databar_read_linked_component": 1}})
            with self.assertRaisesRegex(RuntimeError, "options identity"):
                _raw11_witness("rust", ["owner", "--ready"], cases, directory, {})

    def test_prepared_browser_selftest_requires_matching_serial_or_threaded_ack(self):
        from generated_smoke import _browser_selftest

        with mock.patch("generated_smoke._browser_proof") as proof:
            for target, execution in (("wasm", "serial"), ("wasm-threads", "threads")):
                command = ["node", "bridge", "--execution", execution, "--engine", "chromium"]
                ack = {"self_test": True, "operation": "scan", "engine": "chromium", "execution": execution}
                proof.return_value = mock.Mock(returncode=0, stdout=json.dumps(ack), stderr="")
                _browser_selftest(target, command, {})
                proof.assert_called_once_with([*command, "--self-test"], timeout=480)
                proof.reset_mock()
                proof.return_value.stdout = json.dumps({**ack, "profile": "small"})
                _browser_selftest(target, command, {}, small=True)
                proof.assert_called_once_with([*command, "--self-test-small"], timeout=480)
                proof.reset_mock()
                proof.return_value.stdout = json.dumps(ack)
                with self.assertRaisesRegex(AssertionError, "selected runtime"):
                    _browser_selftest(target, command, {}, small=True)
                proof.reset_mock()
            with self.assertRaisesRegex(AssertionError, "selected runtime"):
                _browser_selftest("wasm", command, {})

    def test_browser_selftest_timeout_preserves_unfinished_request_diagnostic(self):
        from subprocess import TimeoutExpired
        from generated_smoke import _browser_selftest

        command = ["node", "bridge", "--execution", "serial", "--engine", "chromium"]
        started = {"browser_selftest_timing": {"execution": "serial", "case_id": "gs1-bwipp-04",
                                               "operation": "scan", "selection": "previous-all",
                                               "event": "start", "selftest_elapsed_ms": 54_000}}
        timeout = TimeoutExpired([*command, "--self-test"], 480,
                                 stderr=(json.dumps(started) + "\n").encode())
        outcome = {}
        with mock.patch("generated_smoke._browser_proof", side_effect=timeout), self.assertRaises(TimeoutExpired):
            _browser_selftest("wasm", command, outcome)
        self.assertEqual(json.loads(outcome["stderr"]), started)

    def test_checked_java_retail_resources_match_extension_receipt(self):
        import gzip

        root = Path(__file__).resolve().parents[1] / "src/java/src/test/resources/fixtures"
        lines = (root / "samples.properties").read_text().splitlines()
        fields = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
        receipt = json.loads((root / "retail-provenance.json").read_text())
        self.assertEqual(fields["fixture.0.retailPrimary"], "4004282542797")
        self.assertEqual(fields["fixture.0.symbology"], "EAN_UPC")
        self.assertEqual(fields["fixture.30.symbology"], "DATA_MATRIX")
        itf = json.loads((root / "itf-provenance.json").read_text())
        self.assertEqual(int(fields["count"]), itf["first_fixture_index"] + len(itf["fixtures"]))
        self.assertEqual(itf["first_fixture_index"], receipt["first_fixture_index"] + len(receipt["fixtures"]))
        for item in receipt["fixtures"]:
            prefix = f'fixture.{item["fixture"]}.'
            resource = (root / item["resource"]).read_bytes()
            block = "\n".join(line for line in lines if line.startswith(prefix)) + "\n"
            self.assertEqual(hashlib.sha256(block.encode("ascii")).hexdigest(), item["properties_sha256"])
            self.assertEqual(hashlib.sha256(resource).hexdigest(), item["resource_sha256"])
            self.assertEqual(hashlib.sha256(gzip.decompress(resource)).hexdigest(), item["normalized_sha256"])
            self.assertEqual(fields[prefix + "role"], item["case_id"])
            self.assertEqual(fields[prefix + "symbology"], "EAN_UPC")
            self.assertEqual(bytes.fromhex(fields[prefix + "payloadHex"]).decode("ascii"),
                             fields[prefix + "retailPrimary"] + fields[prefix + "retailSupplement"])
        self.assertEqual({fields[f'fixture.{item["fixture"]}.itfSubtype'] for item in itf["fixtures"]},
                         {"STANDARD", "IATA_2_OF_5", "ITF_14"})
        for item in itf["fixtures"]:
            prefix = f'fixture.{item["fixture"]}.'
            raw = (root / item["resource"]).read_bytes()
            block = "\n".join(line for line in lines if line.startswith(prefix)) + "\n"
            self.assertEqual(hashlib.sha256(block.encode("ascii")).hexdigest(), item["properties_sha256"])
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item["resource_sha256"])
            self.assertEqual(hashlib.sha256(gzip.decompress(raw)).hexdigest(), item["normalized_sha256"])
            self.assertEqual(fields[prefix + "role"], item["case_id"])
            self.assertEqual(fields[prefix + "symbology"], "ITF")

    def test_small_smoke_covers_every_family_and_deployment_without_the_full_corpus(self):
        import generated_smoke as smoke
        from container_test_reports import _smoke
        from raw_protocol import ALL_FAMILIES, SYMBOLOGY_IDS, SYMBOLOGY_NAMES, single_symbology_mask
        from test_support import canonical
        from test_generated_special_cases import retail_region, special_fixture

        corners = [0, 0, 4, 0, 4, 4, 0, 4]
        itf_mask = single_symbology_mask("ITF")
        subtype = "IATA_2_OF_5"

        def fixture(root, *, empty):
            bundle = special_fixture(root, empty=empty)
            original, = bundle["cases"]
            original_path = Path(original["entry"]["path"])
            control = {**original["control"], "symbology": 19, "text": "00123", "payloadHex": b"00123".hex(),
                       "itfSubtype": subtype, "decode_corners": [corners], "localization_corners": [corners],
                       "sha256": original["input"]["raw_sha256"]}
            case_ids = ("itf-iata-00123", "itf-iata-reversed")
            cases = []
            for ident in case_ids:
                path = original_path.with_name(f"itf-{ident}.gray")
                path.write_bytes(original_path.read_bytes())
                cases.append({**original, "symbology": "ITF", "case_id": ident, "control": control,
                              "required_metadata": {}, "entry": {**original["entry"], "path": str(path)}})
            bundle["selected_types"] = ["ITF"]
            bundle["datasets"][0].update(symbology="ITF", case_ids=list(case_ids))
            bundle["cases"] = cases
            return bundle

        def compact_controls(root, *, workers):
            root.mkdir()
            controls = []
            for ident, family in SYMBOLOGY_IDS.items():
                filename = f"{family}-000000.gray"
                pixels = bytes((ident,)) * 16
                (root / filename).write_bytes(pixels)
                controls.append({"file": filename, "symbology": ident, "baseline_index": 0,
                                 "text": family + " fixture", "width": 4, "height": 4, "stride": 4,
                                 "sha256": hashlib.sha256(pixels).hexdigest(),
                                 **({"han_xin_info": {"eci_controls": []}} if family == "HAN_XIN" else {})})
            manifest = {"controls": controls}
            (root / "controls.json").write_text(json.dumps(manifest))
            return manifest

        def grade_fixture(result, control, operation):
            if "baseline_index" not in control:
                return check_control_result(result, control, operation)
            self.assertEqual([(row["symbology"], row["text"]) for row in result["barcodes"]],
                             [(SYMBOLOGY_IDS[control["symbology"]], control["text"])])

        faults = set()

        class Owner:
            def __init__(self, _target, _command, *, operation, **_):
                self.operation = operation

            def request(self, _pixels, _width, _height, _stride, *args, **options):
                mask = options.pop("symbology_mask", ALL_FAMILIES)
                cap = len(args[0]) if self.operation == "decode_regions" else options.pop("max_regions", 32)
                expiry = bool(options.get("budget_ms"))
                field = "regions" if self.operation == "find_regions" else "barcodes"
                row = retail_region(corners)
                if family := SYMBOLOGY_IDS.get(_pixels[0]):
                    matching = mask == single_symbology_mask(family) or mask in faults
                    row.update(symbology=family, text=family + " fixture")
                    records = [row] if matching else []
                else:
                    if mask not in (itf_mask, ALL_FAMILIES):
                        raise ValueError("invalid format mask")
                    if field == "barcodes":
                        row.update(symbology="ITF", text="00123", itf_info={"subtype": subtype}, votes=3, scanlines=4)
                    records = [] if expiry else [row]
                return {"complete": not expiry, "stop_reason": "deadline" if expiry else "complete",
                        "elapsed_ms": 1.0, "outer_elapsed_ms": 2.0, "localization_ms": 0.0,
                        "execution": {"participants_used": 0 if expiry else 1},
                        field: records,
                        "request_options": smoke._request_echo({**options, "symbology_mask": mask,
                                                                 "budget_ms": options.get("budget_ms") or 0},
                                                                ALL_FAMILIES, cap)}

            scan = decode_regions = find_regions = request

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "generated-smoke"
            products = _prepared_products(rust=1, java=1, wasm=1, **{"wasm-threads": 1})
            products["rust"]["product_artifacts"]["cpp_smoke"] = "cpp-owner"
            for target in ("wasm", "wasm-threads"):
                products[target]["commands"]["selftest_commands"] = {target: [target + "-selftest"]}
            with (_mock_smoke(products, Owner, fixture=fixture) as full_corpus,
                  mock.patch("generated_controls.prepare_small_controls", compact_controls),
                  mock.patch("generated_special_cases.check_control_result", grade_fixture),
                  mock.patch.object(smoke, "_cpp_witness"), mock.patch.object(smoke, "_raw11_witness"),
                  mock.patch.object(smoke, "_browser_selftest")):
                self.assertTrue(smoke.run_smoke({key: Path(key) for key in products}, output, workers=4, small=True))
            full_corpus.assert_not_called()
            _smoke(root, 0, scheduled=True, small=True)
            with self.assertRaisesRegex(ValueError, "profile differs"):
                _smoke(root, 0, scheduled=True)
            report = json.loads((output / "results.json").read_text())
            expected = {(target, operation) for target in
                        ("rust", "c-static", "c-shared", "ctypes", "java", "wasm", "wasm-threads")
                        for operation in ("scan", "decode_regions", "find_regions")}
            self.assertEqual({(row["target"], row["operation"]) for row in report["outcomes"]}, expected)
            self.assertEqual(len(report["outcomes"]), 3 * len(expected) + 2 * len(SYMBOLOGY_NAMES) * 7)
            for target, operation in expected:
                if operation != "scan":
                    continue
                outcomes = {r["check"]: r for r in report["outcomes"]
                            if r["target"] == target and r["operation"] == operation}
                for family in SYMBOLOGY_NAMES:
                    label = f"small-{family.lower()}-"
                    positive, negative = (outcomes[label + key] for key in ("positive", "negative"))
                    self.assertEqual(positive["result"]["barcodes"][0]["symbology"], family)
                    self.assertEqual(negative["result"]["barcodes"], [])
                    self.assertNotEqual(positive["control"], negative["control"])
                    self.assertEqual(negative["options"], {"symbology_mask": single_symbology_mask(family)})
            self.assertEqual(report["presentation"]["ordinary_groups"]["small-han_xin-negative"]["title"],
                             "Han Xin · other-family rejection")
            self.assertEqual(report["special_cases"]["completed"], len(expected))
            self.assertEqual([row["case_id"] for row in report["presentation"]["named_cases"]], ["itf-iata-reversed"])
            owner, shard = next((i, shard) for i, shard in enumerate(report["ordinary_plan"], 1)
                                if (shard["target"], shard["operation"]) == ("java", "scan"))
            removed = next(i for i, case in enumerate(shard["cases"]) if case["check"] == "small-han_xin-negative")
            del shard["cases"][removed]
            offset = sum(len(plan["cases"]) for plan in report["ordinary_plan"][:owner - 1])
            del report["outcomes"][offset + removed]
            binding, rows = _ordinary_rows(output)
            kept = []
            for row in rows:
                if row["collection"] == "outcomes" and row["owner"] == owner:
                    if row["ordinal"] == removed:
                        continue
                    if row["ordinal"] > removed:
                        row["ordinal"] -= 1
                kept.append(row)
            data = b"".join(canonical(row) for row in kept)
            (output / binding["path"]).write_bytes(data)
            report["ordinary_journal"]["sha256"] = hashlib.sha256(data).hexdigest()
            (output / "results.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "every deployment and operation"):
                _smoke(root, 0, scheduled=True, small=True)

            faults.add(single_symbology_mask("HAN_XIN"))
            failed = root / "false-positive"
            with (_mock_smoke(products, Owner, fixture=fixture),
                  mock.patch("generated_controls.prepare_small_controls", compact_controls),
                  mock.patch("generated_special_cases.check_control_result", grade_fixture),
                  mock.patch.object(smoke, "_cpp_witness"), mock.patch.object(smoke, "_raw11_witness"),
                  mock.patch.object(smoke, "_browser_selftest")):
                self.assertFalse(smoke.run_smoke({key: Path(key) for key in products}, failed, workers=4, small=True))
            report = json.loads((failed / "results.json").read_text())
            misses = [row for row in report["outcomes"] if not row["passed"]]
            self.assertCountEqual([row["target"] for row in misses], {target for target, _ in expected})
            self.assertTrue(all(row["check"] == "small-han_xin-negative" for row in misses))
            self.assertEqual(report["errors"], [])

    def test_smoke_keeps_passing_ordinary_rows_but_rejects_one_special_miss(self):
        """Exercise the enclosing runner, real special executor and retained evidence."""
        import generated_smoke
        from test_generated_special_cases import special_result

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            owners = []
            ordinary_closed = []

            class Owner:
                def __init__(self, target, command, *, operation, **kwargs):
                    self.target = target
                    self.closed = False
                    self.operation = operation
                    self.named = len(owners) >= 8
                    if self.named and len(ordinary_closed) != 8:
                        raise AssertionError("special phase overlapped ordinary owners")
                    owners.append(self)

                def invoke(self, data, width, height, stride, *args, **kwargs):
                    if self.named:
                        result = _named_result(self.target, self.operation, args, kwargs)
                        if self.target == "rust" and self.operation == "scan":
                            result["barcodes"][0]["data_matrix_info"]["corrected_codewords"] = 1
                        return result
                    return special_result()

                scan = invoke
                decode_regions = invoke

                def close(self):
                    self.closed = True
                    if not self.named:
                        ordinary_closed.append(self)

            products = _prepared_products(rust=2)
            with _mock_smoke(products, Owner):
                with mock.patch.object(sys, "argv", ["generated_smoke.py", "--build-proof", "rust=proof",
                                                    "--symbology", "DATA_MATRIX", "--output", str(output)]):
                    with self.assertRaises(SystemExit) as stopped:
                        generated_smoke.main()
                self.assertEqual(stopped.exception.code, 1)
            report = json.loads((output / "results.json").read_text())
            self.assertEqual(report["errors"], [])
            self.assertEqual(len(report["outcomes"]), 8)
            self.assertTrue(all(row["passed"] for row in report["outcomes"]))
            self.assertEqual(report["special_cases"]["scheduled"], 8)
            self.assertEqual(report["special_cases"]["completed"], 8)
            self.assertTrue(report["special_cases"]["complete"])
            self.assertFalse(report["special_cases"]["passed"])
            steps = {step["name"]: step["elapsed_ms"] for step in report["timing"]["steps"]}
            owner_steps = {f"{kind} owner: {target}/{operation}"
                           for kind in ("ordinary", "named")
                           for target in ("rust", "c-static", "c-shared", "ctypes")
                           for operation in ("scan", "decode_regions")}
            self.assertEqual({name for name in steps if " owner: " in name}, owner_steps)
            self.assertIn("final authentication", steps)
            binding, ordinary = _ordinary_rows(output)
            self.assertEqual(report["ordinary_journal"], binding)
            self.assertEqual(ordinary, [{"collection": "outcomes", "owner": ordinal, "ordinal": 0, "row": row}
                                        for ordinal, row in enumerate(report["outcomes"], 1)])
            rows = [json.loads(line) for line in (output / "special-cases/outcomes.jsonl").read_text().splitlines()]
            self.assertEqual(sum(row["status"] == "failed" for row in rows), 1)
            failed, = (row for row in rows if row["status"] == "failed")
            self.assertEqual(failed["error"], "AssertionError: wrong required special metadata: data_matrix_info.corrected_codewords")
            self.assertEqual(failed["result"]["barcodes"][0]["data_matrix_info"]["payload_bytes"], list(b"9751220"))
            self.assertEqual(set(failed), {"target", "operation", "symbology", "case_id", "input",
                                           "request_options", "result", "status", "passed", "error"})
            presentation = report["presentation"]
            notes, = presentation["named_cases"]
            self.assertIn("non-codeword corner", notes["design"])
            self.assertIn("(9, 9), (10, 10)", notes["design"])
            self.assertIn("0 corrected codewords", notes["expectations"]["scan"])
            self.assertIn("Do not localize again", notes["expectations"]["decode_regions"])
            self.assertNotIn("find_regions", notes["expectations"])
            self.assertEqual(presentation["ordinary_details"], [])
            self.assertEqual(presentation["named_details"], [{
                "target": "rust", "operation": "scan", "symbology": "DATA_MATRIX",
                "case_id": "dm-12x12-missing-fixed-diagonal", "selection": None,
                "mismatch": {"assertion": "data_matrix_info.corrected_codewords", "expected": 0, "observed": 1},
            }])
            self.assertEqual(len(owners), 16)
            self.assertTrue(all(owner.closed for owner in owners))

    def test_presentation_distinguishes_ordinary_contract_misses_from_transport_errors(self):
        from generated_smoke import run_smoke
        from test_generated_special_cases import special_result

        def prepare(root, *, workers):
            manifest = {"controls": [_ordinary_control(root, filename="ean-independent.gray")]}
            (root / "controls.json").write_text(json.dumps(manifest))
            return manifest

        class Owner:
            def __init__(self, _target, _command, *, operation, **_):
                self.operation = operation

            def request(self, *args, **options):
                if options.get("symbology_mask") == 0:
                    if self.operation == "decode_regions":
                        raise RuntimeError("controlled transport failure")
                    return {"barcodes": [], "complete": False}
                if options.get("budget_ms"):
                    if self.operation == "scan":
                        return {"barcodes": [], "complete": False, "stop_reason": "work_limit",
                                "execution": {"participants_used": 2}}
                    return {"barcodes": [], "complete": False, "stop_reason": "deadline",
                            "execution": {"participants_used": 0}}
                result = special_result()
                if self.operation == "decode_regions" and Path(args[-1]["path"]).name.endswith("-padded.gray"):
                    del result["barcodes"][0]["data_matrix_info"]
                return result

            scan = decode_regions = request

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            with _mock_smoke(_prepared_products(java=1), Owner, controls=prepare):
                self.assertFalse(run_smoke({"java": Path("proof")}, output, symbologies=["DATA_MATRIX"]))
            report = json.loads((output / "results.json").read_text())
            mirroring = [item["row"] for item in _ordinary_rows(output)[1] if item["collection"] == "outcomes"]
            self.assertEqual(report["outcomes"], mirroring)
            self.assertEqual([row["error"] for row in report["errors"]], ["controlled transport failure"])
            presentation = report["presentation"]
            self.assertEqual(set(presentation["ordinary_groups"]), {
                "exact", "padded-stride-no-final-padding", "empty-formats", "one-ms-deadline"})
            meanings = presentation["ordinary_groups"]["exact"]["descriptions"]
            self.assertIn("Scan the control", meanings["scan"])
            self.assertIn("without localizing", meanings["decode_regions"])
            failures = {(row["operation"], row["check"]): detail
                        for detail in presentation["ordinary_details"]
                        for row in [report["outcomes"][detail["ordinal"] - 1]]}
            self.assertEqual(len(failures), 4)
            empty = failures["scan", "empty-formats"]
            self.assertEqual(empty["status"], "failed")
            self.assertEqual(empty["mismatch"], {
                "assertion": "Empty format selection", "expected": {"barcode_count": 0, "complete": True},
                "observed": {"barcode_count": 0, "complete": False},
            })
            deadline = failures["scan", "one-ms-deadline"]
            self.assertEqual(deadline["status"], "failed")
            self.assertEqual(deadline["mismatch"]["observed"]["stop_reason"], "work_limit")
            self.assertEqual(deadline["mismatch"]["expected"]["participants_used"], 0)
            self.assertEqual(deadline["mismatch"]["observed"]["participants_used"], 2)
            transport = failures["decode_regions", "empty-formats"]
            self.assertEqual(transport["status"], "error")
            self.assertNotIn("mismatch", transport)
            fallback = failures["decode_regions", "padded-stride-no-final-padding"]
            self.assertEqual(fallback["status"], "failed")
            self.assertNotIn("mismatch", fallback)
            self.assertEqual(report["outcomes"][fallback["ordinal"] - 1]["error"],
                             "AssertionError: counted payload/text-presence differs from independent truth")
            self.assertNotIn("mismatch", report["outcomes"][empty["ordinal"] - 1])

    def test_presentation_attributes_named_miss_to_only_the_failing_selection(self):
        from generated_smoke import run_smoke
        from generated_special_cases import dotcode_control
        from raw_protocol import request_options, single_symbology_mask, supported_mask
        from test_generated_decoding_quality_contract import dotcode_record, dotcode_truth
        from test_generated_special_cases import special_fixture

        truth = dotcode_truth()
        identifier = "dotcode-one-word"
        quad = truth["corners"]
        metadata = {"dotcode_info": {"corrected_codewords": 1}}
        reference = {"image": {"width": 120, "height": 120, "normalized_sha256": "pixels"},
                     "objects": [truth], "decode_corners": [quad], "localization_corners": [quad],
                     "required_metadata": metadata}
        mask = single_symbology_mask("DOTCODE")

        def fixture(root, *, empty):
            bundle = special_fixture(root, empty=empty)
            bundle["selected_types"] = ["DOTCODE"]
            bundle["datasets"][0].update(symbology="DOTCODE", case_ids=[identifier])
            bundle["cases"][0].update(symbology="DOTCODE", case_id=identifier, control=dotcode_control(reference),
                                      required_metadata=metadata)
            return bundle

        class Owner:
            def __init__(self, target, _command, *, operation, **_):
                self.target, self.operation = target, operation

            def request(self, _pixels, _width, _height, _stride, *args, **options):
                selection = options.get("symbology_mask", supported_mask(self.target))
                cap = len(args[0]) if self.operation == "decode_regions" else options["max_regions"]
                complete = {"complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                            "elapsed_ms": 3.0, "outer_elapsed_ms": 4.0,
                            "request_options": request_options(0, selection, 15, 0, cap)}
                if self.operation == "find_regions":
                    return {**complete, "regions": [{"corners": quad}]}
                emitted = [] if self.operation == "scan" and selection == mask else [dotcode_record(truth, corrections=1)]
                return {**complete, "barcodes": emitted}

            scan = decode_regions = find_regions = request

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            with _mock_smoke(_prepared_products(java=1), Owner, fixture=fixture):
                self.assertFalse(run_smoke({"java": Path("proof")}, output, symbologies=["DOTCODE"], special_only=True))
            report = json.loads((output / "results.json").read_text())
            self.assertEqual(report["errors"], [])
            presentation = report["presentation"]
            self.assertEqual(presentation["named_details"], [{
                "target": "java", "operation": "scan", "symbology": "DOTCODE",
                "case_id": identifier, "selection": "dotcode-only",
                "mismatch": {"assertion": "Body count", "expected": 1, "observed": 0},
            }])
            notes, = presentation["named_cases"]
            self.assertIn("without regenerating parity", notes["design"])
            self.assertIn("Return geometry only", notes["expectations"]["find_regions"])
            rows = [json.loads(line) for line in (output / "special-cases/outcomes.jsonl").read_text().splitlines()]
            self.assertEqual({row["selection"]: row["status"] for row in rows if row["operation"] == "scan"},
                             {"dotcode-only": "failed", "default-all": "success"})

    def test_special_only_empty_selection_does_not_construct_baseline(self):
        import generated_smoke

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            owner = mock.Mock()
            with _mock_smoke(_prepared_products(java=1), owner, empty=True) as baseline:
                self.assertTrue(generated_smoke.run_smoke({"java": Path("proof")}, output,
                                                         symbologies=["CODE_128"], special_only=True))
            baseline.assert_not_called()
            owner.assert_not_called()
            report = json.loads((output / "results.json").read_text())
            self.assertEqual(report["outcomes"], [])
            self.assertEqual(report["special_cases"]["scheduled"], 0)

    def test_unavailable_intent_does_not_change_the_native_smoke_verdict(self):
        import generated_smoke

        def unavailable(*_):
            raise ValueError("fixture has no design projection")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            stderr = StringIO()
            with (_mock_smoke(_prepared_products(java=1), mock.Mock(), empty=True),
                  mock.patch.object(generated_smoke, "named_cases", unavailable),
                  redirect_stderr(stderr)):
                self.assertTrue(generated_smoke.run_smoke({"java": Path("proof")}, output,
                                                         symbologies=["CODE_128"], special_only=True))
            report = json.loads((output / "results.json").read_text())
            self.assertIn("Smoke report intent unavailable", stderr.getvalue())
            self.assertTrue(report["passed"])
            self.assertTrue(report["special_cases"]["passed"])
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["presentation"]["named_cases"], [])

    def test_ordinary_preparation_failure_retains_blocked_special_coverage(self):
        import generated_smoke

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            owner = mock.Mock()
            with _mock_smoke(_prepared_products(rust=2), owner, controls=ValueError("ordinary pixels changed")), \
                    mock.patch.object(sys, "argv", ["generated_smoke.py", "--build-proof", "rust=proof",
                                                   "--symbology", "DATA_MATRIX", "--output", str(output)]):
                with self.assertRaises(SystemExit) as stopped:
                    generated_smoke.main()
            self.assertEqual(stopped.exception.code, 2)
            owner.assert_not_called()
            report = json.loads((output / "results.json").read_text())
            self.assertFalse(report["passed"])
            self.assertIn("ordinary pixels changed", report["errors"][0]["error"])
            self.assertEqual(report["special_cases"]["scheduled"], 8)
            self.assertEqual(report["special_cases"]["completed"], 0)
            rows = [json.loads(line) for line in (output / "special-cases/outcomes.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 8)
            self.assertEqual({row["status"] for row in rows}, {"not_run"})
            self.assertEqual({(row["target"], row["operation"]) for row in rows},
                             {(target, operation) for target in ("rust", "c-static", "c-shared", "ctypes")
                              for operation in ("scan", "decode_regions")})

    def test_parallel_ordinary_owners_keep_finite_and_browser_lifecycle_exclusive(self):
        import generated_smoke
        from raw_protocol import supported_mask
        from test_generated_special_cases import special_result

        rendezvous = threading.Barrier(2, timeout=5)
        lock = threading.Lock()
        capacities = threading.local()
        active, live, traces = set(), set(), {}
        first_calls, browser_lifecycle = set(), []
        products = _prepared_products(rust=2, wasm=1, **{"wasm-threads": 1})
        phase = "ordinary"

        class ObservedGate(generated_smoke.SharedGate):
            @contextmanager
            def hold(self, exclusive=False, **kwargs):
                with super().hold(exclusive=exclusive, **kwargs):
                    thread = threading.get_ident()
                    with lock:
                        if exclusive and active:
                            raise AssertionError("exclusive smoke work admitted with active neighbors")
                        active.add(thread)
                        capacities.exclusive = exclusive
                    try:
                        yield
                    finally:
                        with lock:
                            active.remove(thread)
                        del capacities.exclusive

        def prepare_controls(root, *, workers):
            self.assertEqual(workers, 4)
            # The sentinel also drives the generic padded/empty/1-ms probes.
            control = _ordinary_control(root, filename="ean-independent.gray")
            manifest = {"controls": [control],
                        "aztec_negative_checks": [{**control, "role": role} for role in ("beyond-radius", "rune", "art")]}
            (root / "controls.json").write_text(json.dumps(manifest))
            return manifest

        def witnesses(controls, negatives, operation):
            yield "aztec-unknown-bit", controls[0], {"symbology_mask": 0x100000}
            yield "aztec-all-enabled", controls[0], {"budget_ms": 1000}

        def authenticate(*args):
            nonlocal phase
            self.assertFalse(live)
            self.assertFalse(active)
            phase = "named"
            return products

        class Owner:
            def __init__(owner, target, command, *, operation, **kwargs):
                owner.key = target, operation
                owner.thread = threading.get_ident()
                owner.browser = target.startswith("wasm")
                owner.ordinary = phase == "ordinary"
                if not owner.ordinary:
                    return
                self.assertEqual(capacities.exclusive, owner.browser)
                with lock:
                    self.assertNotIn(owner.key, live)
                    if owner.browser:
                        browser_lifecycle.append((owner.key, "open"))
                    live.add(owner.key)
                    traces[owner.key] = []

            def invoke(owner, data, width, height, stride, *args, **options):
                self.assertEqual(owner.thread, threading.get_ident())
                target, operation = owner.key
                if not owner.ordinary:
                    self.assertEqual(phase, "named")
                    return _named_result(target, operation, args, options)
                budget = options.get("budget_ms", 0)
                mask = options.get("symbology_mask")
                self.assertEqual(capacities.exclusive, bool(budget))
                if mask == 0x100000:
                    traces[owner.key].append("invalid")
                    raise ValueError("unknown selection word")
                if budget:
                    traces[owner.key].append(budget)
                    cap = len(args[0]) if operation == "decode_regions" else 32
                    result = {"complete": False, "stop_reason": "deadline", "execution": {"participants_used": 0},
                              "request_options": generated_smoke._request_echo(options, supported_mask(target), cap)}
                    result["regions" if operation == "find_regions" else "barcodes"] = []
                    return result
                if mask == 0:
                    return {"barcodes": [], "complete": True}
                if Path(args[-1]["path"]).name == "ean-independent.gray":
                    traces[owner.key].append("exact")
                    if target in ("rust", "c-static") and operation == "scan":
                        with lock:
                            first_calls.add(target)
                        rendezvous.wait()
                    if owner.key == ("rust", "scan"):
                        return {"barcodes": []}  # Ordinary grading miss must not block named checks.
                else:
                    self.assertEqual(Path(args[-1]["path"]).name, f"{target}-{operation}-padded.gray")
                    self.assertEqual(len(data), (height - 1) * stride + width)
                return special_result()

            scan = decode_regions = find_regions = invoke

            def close(owner):
                self.assertEqual(owner.thread, threading.get_ident())
                if owner.ordinary:
                    self.assertEqual(capacities.exclusive, owner.browser)
                    with lock:
                        live.remove(owner.key)
                        if owner.browser:
                            browser_lifecycle.append((owner.key, "close"))

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            with _mock_smoke(products, Owner, controls=prepare_controls, authenticate=authenticate), \
                    mock.patch.object(generated_smoke, "_aztec_cases", side_effect=witnesses), \
                    mock.patch.object(generated_smoke, "SharedGate", ObservedGate):
                self.assertFalse(generated_smoke.run_smoke({}, output, symbologies=["DATA_MATRIX", "AZTEC"], workers=4))
            report = json.loads((output / "results.json").read_text())
            self.assertEqual(first_calls, {"rust", "c-static"})
            self.assertFalse(live)
            self.assertEqual(report["errors"], [])
            failures = [row for row in report["outcomes"] if not row["passed"]]
            self.assertEqual([(row["target"], row["operation"], row["check"]) for row in failures],
                             [("rust", "scan", "exact")])
            self.assertTrue(report["special_cases"]["passed"])
            for key in {key for key, _ in browser_lifecycle}:
                self.assertEqual([action for scope, action in browser_lifecycle if key == scope], ["open", "close"])
            expected_scopes = [(target, operation)
                               for target in ("rust", "c-static", "c-shared", "ctypes", "wasm", "wasm-threads")
                               for operation in ("scan", "decode_regions", "find_regions")]
            self.assertEqual(set(traces), set(expected_scopes))
            for (_, operation), trace in traces.items():
                self.assertEqual(trace, ["invalid", 1000] if operation == "find_regions"
                                 else ["exact", "invalid", 1000, 1])
            binding, rows = _ordinary_rows(output)
            self.assertEqual(report["ordinary_journal"], binding)
            self.assertEqual(len(rows), len(report["outcomes"]))
            ordered = sorted(rows, key=lambda item: (item["owner"], item["ordinal"]))
            self.assertEqual([item["row"] for item in ordered], report["outcomes"])
            self.assertEqual([(item["row"]["target"], item["row"]["operation"])
                              for item in ordered if item["ordinal"] == 0], expected_scopes)
            for owner in {item["owner"] for item in rows}:
                batch = [item for item in rows if item["owner"] == owner]
                self.assertEqual([item["ordinal"] for item in batch], list(range(len(batch))))

    def test_multibody_witnesses_keep_coverage_and_maxicode_reuse_when_sharded(self):
        from generated_smoke import _maxicode_cases, _ordinary_shards

        carrier = {"file": "maxicode-carrier.gray", "role": "carrier", "symbology": 15}
        mixed = {"file": "maxicode-mixed.gray", "bodies": [{"symbology": 15}, {"symbology": 14}]}
        negative = {"file": "maxicode-rings.gray", "symbology": 15, "corners": []}
        retail = {"file": "multi-retail.gray", "bodies": [{"symbology": 18}, {"symbology": 18}]}
        databar = {"file": "multi-databar.gray", "bodies": [{"symbology": 16}, {"symbology": 12}]}
        selected = [carrier, {"file": "maxicode-short.gray", "symbology": 15},
                    {"file": "dm-short.gray", "symbology": 11}]
        witnesses = [*_maxicode_cases(selected, [negative], [mixed], "scan"),
                     ("retail-only", retail, {}), ("retail-padded", retail, {}),
                     ("databar-only", databar, {})]
        unsharded, = _ordinary_shards("scan", selected, witnesses, 1, 2, independent=True)
        shards = _ordinary_shards("scan", selected, witnesses, 8, 2, independent=True)
        self.assertEqual(len(shards), 4)
        self.assertCountEqual([row for shard in shards for row in shard], unsharded)
        maxi, = [shard for shard in shards if any(control is mixed for _, control, _ in shard)]
        expected = [row for row in unsharded if row[1]["file"].startswith("maxicode-")]
        self.assertEqual([row for row in maxi if row[1]["file"].startswith("maxicode-")], expected)
        retail_owner, = [shard for shard in shards if any(control is retail for _, control, _ in shard)]
        self.assertEqual([label for label, control, _ in retail_owner if control is retail],
                         ["retail-only", "retail-padded"])

    def test_ordinary_shards_cover_exactly_once_and_keep_reuse_and_deadlines(self):
        import container_test_reports
        import generated_smoke
        from test_generated_special_cases import special_result

        names = ("dm-binary.gray", "dm-short.gray", "ean-independent.gray",
                 "other-1.gray", "other-2.gray", "other-3.gray", "other-4.gray")
        for workers, expected in ((1, 1), (2, 1), (8, 4)):
            with self.subTest(workers=workers), tempfile.TemporaryDirectory() as directory:
                run = Path(directory)
                output = run / "generated-smoke"
                products = _prepared_products(**{"wasm-threads": 2})
                phase = "ordinary"
                gate_ready, lock = threading.Event(), threading.Lock()
                rendezvous = threading.Barrier(expected, timeout=5)
                active, sessions, closed = set(), [], []
                context = threading.local()

                def prepare(root, *, workers):
                    cases = [_ordinary_control(root, filename=names[0])]
                    for name in names[1:]:
                        (root / name).write_bytes(b"\xff" * 16)
                        cases.append({**cases[0], "file": name})
                    manifest = {"controls": cases}
                    (root / "controls.json").write_text(json.dumps(manifest))
                    return manifest

                class ObservedGate(generated_smoke.SharedGate):
                    @contextmanager
                    def hold(holder, exclusive=False, **kwargs):
                        if not exclusive:
                            self.assertTrue(gate_ready.wait(5), "scan shard owners did not start")
                        with super().hold(exclusive=exclusive, **kwargs):
                            thread = threading.get_ident()
                            with lock:
                                if exclusive:
                                    self.assertFalse(active)
                                active.add(thread)
                            context.exclusive = exclusive
                            try:
                                yield
                            finally:
                                del context.exclusive
                                with lock:
                                    active.remove(thread)

                def authenticate(*_):
                    nonlocal phase
                    self.assertCountEqual(sessions, closed)
                    phase = "named"
                    return products

                class Session:
                    def __init__(owner, target, command, *, operation, **timeouts):
                        owner.operation = operation
                        owner.thread = threading.get_ident()
                        owner.trace = []
                        owner.ordinary = phase == "ordinary"
                        if owner.ordinary:
                            self.assertTrue(context.exclusive)
                            self.assertEqual(timeouts, {"initialization_timeout": 60, "request_timeout": 120,
                                                        "unlimited_request_timeout": 240})
                            sessions.append(owner)
                            if sum(session.operation == "scan" for session in sessions) == expected:
                                gate_ready.set()
                        else:
                            self.assertEqual(timeouts, {"initialization_timeout": 60, "request_timeout": 240})

                    def request(owner, _data, _width, _height, _stride, *args, **options):
                        self.assertEqual(owner.thread, threading.get_ident())
                        if not owner.ordinary:
                            return _named_result("wasm-threads", owner.operation, args, options)
                        budget = options.get("budget_ms", 0)
                        self.assertEqual(context.exclusive, bool(budget))
                        if owner.operation == "scan" and not owner.trace:
                            rendezvous.wait()
                        owner.trace.append((Path(args[-1]["path"]).name, options.get("symbology_mask"), budget))
                        if budget:
                            return {"barcodes": [], "complete": False, "stop_reason": "deadline",
                                    "execution": {"participants_used": 0}}
                        if options.get("symbology_mask") == 0:
                            return {"barcodes": [], "complete": True}
                        return special_result()

                    scan = decode_regions = request

                    def close(owner):
                        self.assertEqual(owner.thread, threading.get_ident())
                        if owner.ordinary:
                            self.assertTrue(context.exclusive)
                            closed.append(owner)

                with _mock_smoke(products, Session, controls=prepare, authenticate=authenticate), \
                        mock.patch.object(generated_smoke, "SharedGate", ObservedGate):
                    self.assertTrue(generated_smoke.run_smoke({"wasm-threads": Path("proof")}, output,
                                                            symbologies=["DATA_MATRIX"], workers=workers))
                report = json.loads((output / "results.json").read_text())
                self.assertEqual(report["executable_transport_watchdogs_seconds"],
                                 {"initialization": 60, "finite_request": 120, "unlimited_request": 240})
                for operation in ("scan", "decode_regions"):
                    scopes = [session.trace for session in sessions if session.operation == operation]
                    self.assertEqual(len(scopes), expected)
                    exact = [path for scope in scopes for path, _, _ in scope if path in names]
                    self.assertCountEqual(exact, names)
                    pairs = [scope for scope in scopes if ("dm-binary.gray", None, 0) in scope]
                    self.assertEqual(len(pairs), 1)
                    self.assertIn(("dm-short.gray", None, 0), pairs[0])
                    sentinel, = [scope for scope in scopes if ("ean-independent.gray", None, 0) in scope]
                    self.assertEqual(sentinel[-3:], [(f"wasm-threads-{operation}-padded.gray", mask, budget)
                                                    for mask, budget in ((None, 0), (0, 0), (None, 1))])
                container_test_reports._smoke(run, expected_code=0, scheduled=True)

                # Rehash a truncated journal and summary: only the plan still exposes the omitted case.
                binding, rows = _ordinary_rows(output)
                last = max(range(len(rows)), key=lambda index: (rows[index]["owner"], rows[index]["ordinal"]))
                removed = rows.pop(last)
                (output / binding["path"]).write_bytes(b"".join(container_test_reports.canonical(row) for row in rows))
                report["ordinary_journal"], _ = _ordinary_rows(output)
                self.assertEqual(removed["row"], report["outcomes"].pop())
                (output / "results.json").write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, "incomplete or unplanned shard coverage"):
                    container_test_reports._smoke(run, expected_code=0, scheduled=True)

    def test_interrupted_browser_shard_drains_peers_and_keeps_completed_rows(self):
        import container_test_reports
        import generated_smoke
        from test_generated_special_cases import special_result

        ready, lock = threading.Event(), threading.Lock()
        rendezvous = threading.Barrier(2, timeout=5)
        completed = threading.Event()
        opened, closed = [], []

        class ObservedGate(generated_smoke.SharedGate):
            @contextmanager
            def hold(self, exclusive=False, **options):
                if not exclusive:
                    assert ready.wait(5), "second shard did not open"
                with super().hold(exclusive, **options):
                    yield
                if not exclusive:
                    completed.set()

        def prepare(root, *, workers):
            first = _ordinary_control(root, filename="first.gray")
            (root / "second.gray").write_bytes((root / "first.gray").read_bytes())
            manifest = {"controls": [first, {**first, "file": "second.gray"}]}
            (root / "controls.json").write_text(json.dumps(manifest))
            return manifest

        class Session:
            def __init__(self, _target, _command, *, operation, **_):
                self.operation = operation
                self.thread = threading.get_ident()
                with lock:
                    opened.append((self.operation, self.thread))
                    if sum(operation == "scan" for operation, _ in opened) == 2:
                        ready.set()

            def scan(self, *_args, **_):
                self_test.assertEqual(threading.get_ident(), self.thread)
                rendezvous.wait()
                if Path(_args[-1]["path"]).name == "first.gray":
                    self_test.assertTrue(completed.wait(5))
                    raise KeyboardInterrupt("controlled shard interruption")
                return special_result()

            def decode_regions(self, *_args, **_):
                return special_result()

            def close(self):
                self_test.assertEqual(threading.get_ident(), self.thread)
                with lock:
                    closed.append((self.operation, self.thread))

        self_test = self
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            output = run / "generated-smoke"
            with _mock_smoke(_prepared_products(**{"wasm-threads": 2}), Session, controls=prepare), \
                    mock.patch.object(generated_smoke, "SharedGate", ObservedGate):
                self.assertFalse(generated_smoke.run_smoke({"wasm-threads": Path("proof")}, output,
                                                          symbologies=["DATA_MATRIX"], workers=4))
            self.assertEqual(sum(operation == "scan" for operation, _ in opened), 2)
            self.assertCountEqual(closed, opened)
            report = json.loads((output / "results.json").read_text())
            self.assertEqual([row["control"] for row in report["outcomes"] if row["operation"] == "scan"], ["second.gray"])
            self.assertIn("controlled shard interruption", report["errors"][-1]["error"])
            self.assertEqual(report["special_cases"]["completed"], 0)
            steps = [step["name"] for step in report["timing"]["steps"]]
            self.assertCountEqual([name for name in steps if "/scan" in name],
                                  ["ordinary owner: wasm-threads/scan/shard-1",
                                   "ordinary owner: wasm-threads/scan/shard-2"])
            self.assertFalse(any(name.startswith("named owner: ") for name in steps))
            self.assertNotIn("final authentication", steps)
            container_test_reports._smoke(run, expected_code=2, scheduled=True)

    def test_interruption_retains_finished_rows_and_post_close_checks(self):
        import container_test_reports
        import generated_smoke
        from test_generated_special_cases import special_result

        def prepare_controls(root, *, workers):
            manifest = {"controls": [_ordinary_control(root, filename="ean-independent.gray")]}
            (root / "controls.json").write_text(json.dumps(manifest))
            return manifest

        owners = []

        class InterruptedOwner:
            def __init__(owner, target, command, *, operation, **kwargs):
                owner.closed = False
                owner.first = None
                owners.append(owner)
                self.assertEqual(operation, "scan")

            def scan(owner, data, width, height, stride, *args, **options):
                if options.get("symbology_mask") == 0:
                    raise KeyboardInterrupt("ordinary dispatch interrupted")
                result = special_result()
                if owner.first is None:
                    owner.first = result
                return result

            def close(owner):
                owner.closed = True
                owner.first["complete"] = True

        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            output = run / "generated-smoke"
            with _mock_smoke(_prepared_products(java=2), InterruptedOwner, controls=prepare_controls), \
                    mock.patch.object(sys, "argv", ["generated_smoke.py", "--build-proof", "java=proof", "--symbology",
                                                   "DATA_MATRIX", "--functional-workers", "2", "--output", str(output)]):
                with self.assertRaises(SystemExit) as stopped:
                    generated_smoke.main()
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(len(owners), 1)
            self.assertTrue(owners[0].closed)
            report = json.loads((output / "results.json").read_text())
            self.assertFalse(report["passed"])
            self.assertEqual([row["check"] for row in report["outcomes"]], ["exact", "padded-stride-no-final-padding"])
            self.assertTrue(all(not row["result"]["complete"] for row in report["outcomes"]))
            self.assertEqual([error["stage"] for error in report["errors"]], ["close/ownership", "preparation/authentication"])
            self.assertIn("KeyboardInterrupt", report["errors"][1]["error"])
            self.assertEqual(report["special_cases"]["completed"], 0)
            self.assertEqual([row["status"] for row in report["special_cases"]["errors"]], ["not_run", "not_run"])
            binding, rows = _ordinary_rows(output)
            self.assertEqual(report["ordinary_journal"], binding)
            self.assertEqual([item["row"] for item in rows if item["collection"] == "outcomes"], report["outcomes"])
            container_test_reports._smoke(run)
            with (output / "outcomes.jsonl").open("ab") as stream:
                stream.write(b"\n")
            with self.assertRaises(ValueError):
                container_test_reports._smoke(run)

    def test_special_only_data_matrix_rejects_a_changed_named_journal(self):
        import generated_smoke
        import generated_special_cases as gate

        class Owner:
            def __init__(self, target, command, *, operation, **kwargs):
                self.target = target
                self.operation = operation

            def invoke(self, data, width, height, stride, *args, **kwargs):
                return _named_result(self.target, self.operation, args, kwargs)

            scan = decode_regions = invoke

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            execute = gate.execute_special_cases

            def changed(*args, **kwargs):
                summary = execute(*args, **kwargs)
                with (output / summary["outcomes_path"]).open("ab") as stream:
                    stream.write(b"\n")
                return summary

            with _mock_smoke(_prepared_products(java=1), Owner) as baseline, \
                    mock.patch.object(gate, "execute_special_cases", side_effect=changed):
                self.assertFalse(generated_smoke.run_smoke({}, output, symbologies=["DATA_MATRIX"], special_only=True, workers=2))
            baseline.assert_not_called()
            report = json.loads((output / "results.json").read_text())
            self.assertEqual(report["outcomes"], [])
            self.assertIn("changed special outcome journal", report["errors"][0]["error"])

    def test_process_abi_selects_foreign_windows_roles_and_reauthenticates(self):
        from consumer_receipts import deployment_receipts
        from consumers import Session
        import prepare_consumers as preparation
        from qualification_fixtures import preparation_fixture

        with tempfile.TemporaryDirectory() as directory, preparation_fixture(directory) as (fixture, commands):
            auth = preparation.authenticate_inputs(commands, fixture.path)
            selection = auth["selected_rust"]
            library = fixture.project_root / "dist/native/windows-x86_64/barry.dll"
            self.assertNotIn("windows", fixture.host)
            self.assertEqual(selection["platform"], "windows-x86_64")
            self.assertEqual(selection["roles"]["rust_consumer"], preparation.identity(fixture.consumer))
            self.assertEqual(fixture.consumer.name, "barry-consumer.exe")
            self.assertEqual(selection["roles"]["c_shared"], preparation.identity(library))
            self.assertIn("src/rust/src/execution/arm64.rs", auth["sources"])
            receipts = deployment_receipts(["c"], [f"rust={fixture.path}"], [f"rust={commands}"])
            self.assertEqual(Path(receipts["c-static"]["command"][0]).name, "barry-c-static.exe")
            self.assertNotIn("--library", receipts["c-static"]["command"])
            self.assertEqual(Path(receipts["c-shared"]["command"][0]).name, "barry-c-shared.exe")
            self.assertEqual(receipts["c-shared"]["command"][1:],
                             ["--library", str(library), "--participants", "0", "--ready"])
            with mock.patch("barry.native.NativeScanner") as scanner:
                session = Session("ctypes", rust_native=selection)
                scanner.assert_called_once_with(str(library))
                session.close()
            with mock.patch("barry.native.platform_key", return_value="macos-arm64"):
                with self.assertRaisesRegex(ValueError, "platform/artifact changed"):
                    preparation.authenticate_inputs(commands, fixture.path)
            library.write_bytes(b"substituted native sibling")
            with self.assertRaisesRegex(ValueError, "native sibling copy changed"):
                preparation.authenticate_inputs(commands, fixture.path)
            with mock.patch("barry.native.NativeScanner") as scanner:
                with self.assertRaisesRegex(ValueError, "native library changed"):
                    Session("ctypes", rust_native=selection)
                scanner.assert_not_called()

    def test_authentication_precedes_process_abi_lookup(self):
        import prepare_consumers as preparation

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proof = root / "build.json"
            publication = root / "publication.json"
            proof.write_text("{}")
            publication.write_text("{}")
            with (mock.patch("test.publication_products", side_effect=ValueError("unselected native sibling")),
                  mock.patch("barry.native.platform_key") as resolve):
                with self.assertRaisesRegex(ValueError, "unselected native sibling"):
                    preparation.prepare_command_document(proof, publication=publication)
                resolve.assert_not_called()

    def test_host_only_selection_has_no_foreign_fallback(self):
        from contextlib import ExitStack
        import prepare_consumers as preparation
        from qualification_fixtures import rust_publication_fixture
        from test_rust_build_proof import owned_build_receipt

        with tempfile.TemporaryDirectory() as directory, owned_build_receipt(directory, host_only=True) as fixture:
            with ExitStack() as stack:
                publication = rust_publication_fixture(fixture, stack)
                with self.assertRaisesRegex(ValueError, "lacks the windows-x86_64 consumer slice"):
                    preparation.prepare_command_document(fixture.path, publication=publication)


if __name__ == "__main__":
    unittest.main()
