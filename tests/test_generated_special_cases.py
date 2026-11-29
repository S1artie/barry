# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Named truth, coverage, replay, and scheduling contracts."""
from __future__ import annotations
from contextlib import contextmanager
import copy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import generated_special_cases as gate
from raw_protocol import ALL_FAMILIES, SUPPLEMENT_POLICIES, request_options


def special_fixture(root, *, empty=False):
    """Stand in only for the source-validated corpus boundary in owner tests."""
    root = Path(root)
    raw = root / "special-cases/raw/case.gray"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"\xff" * 16)
    name = "CODE_128" if empty else "DATA_MATRIX"
    dataset = {"symbology": name, "path": "special-cases/source", "manifest_sha256": "a" * 64,
               "case_ids": [] if empty else ["dm-12x12-missing-fixed-diagonal"]}
    control = {"symbology": 11, "text": "9751220", "payloadHex": "39373531323230",
               "width": 4, "height": 4, "stride": 4, "corners": [0, 0, 4, 0, 4, 4, 0, 4]}
    case = {"symbology": "DATA_MATRIX", "case_id": "dm-12x12-missing-fixed-diagonal",
            "input": {"raw_sha256": hashlib.sha256(raw.read_bytes()).hexdigest()}, "control": control,
            "required_metadata": {"data_matrix_info": {"rows": 12, "columns": 12, "corrected_codewords": 0}},
            "entry": {"path": str(raw), "width": 4, "height": 4, "stride": 4}}
    return {"marker": gate.MARKER, "output_root": str(root), "selected_types": [name],
            "datasets": [dataset], "cases": [] if empty else [case]}


def special_result():
    return {"barcodes": [{"symbology": "DATA_MATRIX", "text": "9751220", "data_matrix_info": {
        "payload_bytes": list(b"9751220"), "has_text": True, "rows": 12, "columns": 12,
        "corrected_codewords": 0}}], "complete": False, "stop_reason": "work_limit",
        "localization_ms": 0.0, "elapsed_ms": 3.0, "outer_elapsed_ms": 4.0,
        "request_options": request_options(0, ALL_FAMILIES, 15, 0, 32)}


def aztec_fixture(payload, text, *, compact=True, layers=1, controls=(), gs1=False, reader_init=False,
                  sequence=(-1, 0, b"")):
    index, count, identifier = sequence
    corners = [16, 16, 256, 16, 256, 256, 16, 256]
    common = {"compact": compact, "layers": layers, "gs1": gs1, "reader_initialization": reader_init,
              "sequence_index": index, "sequence_count": count, "eci_controls": [list(p) for p in controls]}
    control = {**copy.deepcopy(common), "symbology": 14, "text": text, "payloadHex": payload.hex(),
               "variant": "compact" if compact else "full", "corners": corners[:],
               "sequence_id_bytes_hex": identifier.hex()}
    result = {"barcodes": [{"symbology": "AZTEC", "text": "" if text is None else text, "corners": corners,
                            "votes": 1, "scanlines": 0,
                            "aztec_info": {**common, "payload_bytes": list(payload), "has_text": text is not None,
                                           "data_codewords": 7, "corrected_codewords": 0,
                                           "mode_corrected_codewords": 0, "sequence_id_bytes": list(identifier)}}],
              "localization_ms": 0.0}
    return control, result


def maxicode_fixture(payload, text, *, mode=4, carrier=(None, None, None), controls=(), sequence=(-1, 0),
                     corrections=(0, 0)):
    postal, country, service = carrier
    index, count = sequence
    primary, secondary = corrections
    corners = [16, 16, 496, 16, 496, 478, 16, 478]
    common = {"mode": mode, "postal_code": postal, "country_code": country, "service_class": service,
              "eci_controls": [list(pair) for pair in controls], "sequence_index": index, "sequence_count": count}
    control = {**copy.deepcopy(common), "symbology": 15, "text": text, "payloadHex": payload.hex(),
               "corners": corners[:], "width": 512, "height": 494, "stride": 512}
    result = {"barcodes": [{"symbology": "MAXICODE", "text": "" if text is None else text, "corners": corners,
                            "votes": 1, "scanlines": 0, "maxicode_info": {
                                **common, "payload_bytes": list(payload), "has_text": text is not None,
                                "primary_corrected_codewords": primary, "secondary_corrected_codewords": secondary}}],
              "localization_ms": 0.0}
    return control, result


def retail_fixture(suffix="05", *, nearby_qr=False):
    primary = "4006381333931"
    primary_corners = [1, 2, 61, 2, 61, 42, 1, 42]
    combined = [1, 2, 101, 2, 101, 42, 1, 42] if suffix else primary_corners
    text = primary + (suffix or "")
    truth = {"symbology": "EAN_UPC", "retail_subtype": "EAN_13", "retail_primary": primary,
             "retail_supplement": suffix, "primary_corners": primary_corners, "corners": combined,
             "value": text, "payload_bytes_hex": text.encode("ascii").hex()}
    objects, locations = [truth], [primary_corners]
    if nearby_qr:
        quad = [120, 2, 160, 2, 160, 42, 120, 42]
        objects.append({"symbology": "QR_CODE", "value": "QR", "payload_bytes_hex": "5152", "corners": quad})
        locations.append(quad)
    return gate.ean_upc_control({"image": {"width": 164, "height": 44, "normalized_sha256": "pixels"},
                                "objects": objects, "decode_corners": locations,
                                "localization_corners": locations})


def retail_region(corners):
    return {"corners": corners, "left": min(corners[::2]), "right": max(corners[::2]),
            "top": min(corners[1::2]), "bottom": max(corners[1::2])}


def retail_record(control, *, attached):
    suffix = control["retailSupplement"] if attached else None
    return {**retail_region(control["corners"] if attached else control["primaryCorners"]),
            "symbology": "EAN_UPC", "text": control["retailPrimary"] + (suffix or ""),
            "ean_upc_info": {"subtype": control["retailSubtype"], "supplement": suffix},
            "votes": 3, "scanlines": 4}


class SpecialCaseGateTests(unittest.TestCase):
    def execute(self, bundle, *, result=None, deployments=None, blocked_reason=None, session=None, **policy):
        owner = session or mock.Mock()
        if result is None:
            result = special_result()
        def scan(*args, budget_ms, symbology_mask=ALL_FAMILIES, max_regions=32, **nested):
            snapshot = copy.deepcopy(result)
            if "request_options" not in snapshot:
                retail = nested.pop("ean_upc_subtypes", 15)
                supplement = nested.pop("supplement_policy", 0)
                snapshot["request_options"] = request_options(budget_ms or 0, symbology_mask, retail,
                                                              supplement, max_regions, **nested)
            return snapshot

        owner.scan.side_effect = scan
        with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                mock.patch("consumers.Session", return_value=owner) as factory:
            summary = gate.execute_special_cases(bundle, deployments or [{"target": "rust", "backend": "rust", "command": ["owner"]}],
                                                 blocked_reason=blocked_reason, **policy)
        return summary, owner, factory

    def replay(self, bundle, summary, *, calls=(("rust", "scan"),), **policy):
        with mock.patch.object(gate, "_dataset", return_value=(bundle["datasets"][0], bundle["cases"])):
            return gate.authenticate_special_cases(summary, output_root=bundle["output_root"],
                                                   expected_types=bundle["selected_types"], expected_calls=calls,
                                                   **policy)

    def rewrite_rows(self, bundle, summary, change):
        path = Path(bundle["output_root"]) / summary["outcomes_path"]
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        change(rows)
        path.write_text("".join(gate._canonical(row) + "\n" for row in rows))
        summary["outcomes_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    @contextmanager
    def memory_sources(self):
        from barry_testdata import special_cases
        from PIL import Image

        ids = ("qr-same-payload-three-models", "qr-second")
        definitions = {"CODE_128": [], "QR_CODE": [{"case_id": case_id} for case_id in ids]}

        def contract(name):
            return {"symbology": name, "case_definitions": definitions[name], "source": "fixture-v1"}

        def artifact(definition, index, fingerprint):
            # A lossless binary plane and an empty independent control exercise the real
            # PNG authentication and a materialized zero-quad request without a native writer.
            pixels = bytes((0, 9, 10, index))
            with BytesIO() as stream, Image.frombytes("L", (2, 2), pixels) as image:
                image.save(stream, format="PNG")
                png = stream.getvalue()
            case_id = definition["case_id"]
            name = f"images/{case_id}.png"
            reference = {"case_id": case_id, "index": index, "contract_sha256": fingerprint,
                         "image": {"file": name, "width": 2, "height": 2,
                                   "source_sha512": hashlib.sha512(png).hexdigest(),
                                   "normalized_sha256": hashlib.sha256(pixels).hexdigest()},
                         "objects": [], "decode_corners": [], "localization_corners": [],
                         "required_metadata": {}}
            reference_bytes = special_cases._json_bytes(reference)
            entry = {"case_id": case_id, "index": index, "image": name,
                     "image_sha256": hashlib.sha256(png).hexdigest(),
                     "reference_sha256": hashlib.sha256(reference_bytes).hexdigest()}
            return entry, reference, reference_bytes, png, pixels

        with mock.patch.object(special_cases, "case_ids", side_effect=lambda name: tuple(
                definition["case_id"] for definition in definitions[name])), \
                mock.patch.object(special_cases, "_contract", side_effect=contract), \
                mock.patch.object(special_cases, "_artifact", side_effect=artifact) as render, \
                mock.patch.object(special_cases, "generate_special_cases", side_effect=AssertionError(
                    "memory gate called the path-based publisher")):
            yield ids, render

    def test_memory_leases_one_plane_per_case_and_operation_and_replays_without_an_owner(self):
        operations = ("scan", "decode_regions", "find_regions")
        command = ["owner", "--ready", "--raw-stdin"]
        deploy = [{"target": "rust", "backend": "rust", "command": command}]
        events = []
        owners = {}

        def start(backend, argv, *, operation, raw_stdin, initialization_timeout, request_timeout):
            self.assertEqual((backend, argv, raw_stdin, initialization_timeout, request_timeout),
                             ("rust", command, True, 60, 120))
            events.append(("open", operation))
            owner = owners[operation] = mock.Mock()
            owner.close.side_effect = lambda: events.append(("close", operation))

            def receive(data, width, height, stride, *tail, budget_ms, symbology_mask, max_regions=None, **nested):
                self.assertEqual((width, height, stride, budget_ms), (2, 2, 2, None))
                self.assertEqual(data[:3], b"\x00\t\n")
                events.append((operation, data[-1]))
                if operation == "decode_regions":
                    self.assertEqual(tail, ([], None))
                    max_regions = len(tail[0])
                else:
                    self.assertEqual(tail, (None,))
                    self.assertEqual(max_regions, 32)
                result_list = "regions" if operation == "find_regions" else "barcodes"
                return {result_list: [], "complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                        "elapsed_ms": 0.0, "outer_elapsed_ms": 0.0,
                        "request_options": request_options(0, symbology_mask, 15, 0, max_regions, **nested)}

            getattr(owner, operation).side_effect = receive
            return owner

        with tempfile.TemporaryDirectory() as directory, self.memory_sources() as (ids, render):
            types = ["CODE_128", "QR_CODE"]
            bundle = gate.prepare_special_cases_memory(directory, types)
            render.assert_not_called()
            self.assertFalse((Path(directory) / "special-cases").exists())
            self.assertEqual(bundle["datasets"][0]["case_ids"], [])
            self.assertEqual(bundle["datasets"][1]["case_ids"], list(ids))
            self.assertEqual(gate.special_call_count(bundle["cases"], operations), 21)
            build = render.side_effect

            def materialize(definition, index, fingerprint):
                events.append(("render", definition["case_id"]))
                return build(definition, index, fingerprint)

            render.side_effect = materialize
            original_open = Path.open

            def guard_writes(path, mode="r", *args, **kwargs):
                if any(flag in mode for flag in "wax+"):
                    self.assertEqual(path.relative_to(directory).as_posix(), "special-cases/outcomes.jsonl")
                return original_open(path, mode, *args, **kwargs)

            projections = {}
            with mock.patch("consumers.Session", side_effect=start), mock.patch.object(Path, "open", guard_writes):
                summary = gate.execute_special_cases(bundle, deploy, operations=operations,
                                                     live_projections=projections, workers=2, allocations={"rust": 1})
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["completed"], 21)
            self.assertEqual(summary["input_storage"], "memory")
            self.assertEqual(events, [
                event for operation in operations for event in [
                    ("open", operation), ("render", ids[0]), *((operation, 0),) * 6,
                    ("render", ids[1]), (operation, 1), ("close", operation)]])
            self.assertEqual(set(projections), {("QR_CODE", case_id) for case_id in ids})
            for operation, owner in owners.items():
                calls = getattr(owner, operation).call_args_list
                self.assertTrue(all(call.args[0] is calls[0].args[0] for call in calls[:6]))
                owner.close.assert_called_once_with()

            options = dict(output_root=directory, expected_types=types, input_storage="memory",
                           expected_calls=[("rust", operation) for operation in operations])
            render.reset_mock()
            with mock.patch("consumers.Session", side_effect=AssertionError("replay launched an owner")):
                self.assertEqual(gate.authenticate_special_cases(summary, live_projections=projections, **options), summary)
                render.assert_not_called()
                self.assertEqual(gate.authenticate_special_cases(summary, **options), summary)
                self.assertEqual([call.args[0]["case_id"] for call in render.call_args_list], list(ids))

    def test_memory_blocked_slots_keep_scope_without_rendering_or_inventing_zero_quads(self):
        deploy = [{"target": "rust", "backend": "rust", "command": ["owner", "--ready", "--raw-stdin"]}]
        for failure in ("blocked", "startup", "generation", "request"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory, \
                    self.memory_sources() as (ids, render):
                bundle = gate.prepare_special_cases_memory(directory, ["QR_CODE"])
                owner = mock.Mock()
                owner.decode_regions.side_effect = RuntimeError("request failure")
                build = render.side_effect
                if failure == "generation":
                    render.side_effect = ValueError("writer failure")
                with mock.patch("consumers.Session", return_value=owner,
                                side_effect=RuntimeError("startup failure") if failure == "startup" else None) as start:
                    summary = gate.execute_special_cases(
                        bundle, deploy, operations=("decode_regions",),
                        blocked_reason="ordinary phase failed" if failure == "blocked" else None)
                self.assertEqual(start.call_count, int(failure != "blocked"))
                self.assertEqual(owner.close.call_count, int(failure in ("generation", "request")))
                self.assertEqual(owner.decode_regions.call_count, int(failure == "request"))
                self.assertEqual(render.call_count, int(failure in ("generation", "request")))
                self.assertFalse(summary["complete"])
                self.assertFalse(summary["passed"])
                path = Path(directory) / summary["outcomes_path"]
                rows = [json.loads(line) for line in path.read_text().splitlines()]
                self.assertEqual([row["status"] for row in rows], [
                    "not_run" if failure == "blocked" else "error", *["not_run"] * 6])
                self.assertEqual(rows[-1]["case_id"], ids[1])
                for row in rows:
                    observed = failure == "request" and row["case_id"] == ids[0]
                    self.assertEqual(row["request_options"]["max_regions"], 0 if observed else None)
                    self.assertEqual(row["request_options"]["budget_ms"], 0)
                    self.assertEqual("normalized_sha256" in row["input"], observed)
                    self.assertNotIn("result", row)
                render.reset_mock()
                render.side_effect = build
                options = dict(output_root=directory, expected_types=["QR_CODE"], input_storage="memory",
                               expected_calls=[("rust", "decode_regions")])
                self.assertEqual(gate.authenticate_special_cases(summary, **options), summary)
                self.assertEqual(render.call_count, int(failure == "request"))
                if failure == "generation":
                    self.rewrite_rows(bundle, summary, lambda rows: rows[0].update(result={}))
                    with self.assertRaisesRegex(ValueError, "outcome fields"):
                        gate.authenticate_special_cases(summary, **options)
                    render.assert_not_called()

    def test_memory_replay_rejects_changed_evidence_even_after_rehash(self):
        with tempfile.TemporaryDirectory() as directory, self.memory_sources():
            bundle = gate.prepare_special_cases_memory(directory, ["QR_CODE"])

            def scan(*args, budget_ms, symbology_mask, max_regions, **nested):
                return {"barcodes": [], "complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                        "elapsed_ms": 0.0, "outer_elapsed_ms": 0.0,
                        "request_options": request_options(0, symbology_mask, 15, 0, max_regions, **nested)}

            owner = mock.Mock()
            owner.scan.side_effect = scan
            with mock.patch("consumers.Session", return_value=owner):
                summary = gate.execute_special_cases(
                    bundle, [{"target": "rust", "backend": "rust", "command": ["owner", "--ready", "--raw-stdin"]}])
            self.assertTrue(summary["passed"])
            options = dict(output_root=directory, expected_types=["QR_CODE"], expected_calls=[("rust", "scan")])
            with self.assertRaisesRegex(ValueError, "input storage"):
                gate.authenticate_special_cases(summary, **options)
            options["input_storage"] = "memory"
            for change in (
                lambda value: value.pop("input_storage"),
                lambda value: value.pop("datasets"),
                lambda value: value["datasets"][0]["case_ids"].reverse(),
                lambda value: value["datasets"][0].update(contract_sha256="b" * 64),
            ):
                bad = copy.deepcopy(summary)
                change(bad)
                with self.subTest(summary=bad), self.assertRaises(ValueError):
                    gate.authenticate_special_cases(bad, **options)
            with self.assertRaisesRegex(ValueError, "missing special result"):
                gate.authenticate_special_cases(None, **options)
            path = Path(directory) / summary["outcomes_path"]
            original = path.read_bytes()
            for index, change in enumerate((
                lambda rows: rows[0]["input"].update(image_sha256="0" * 64),
                lambda rows: rows[0]["input"].update(normalized_sha256="0" * 64),
                lambda rows: rows[0]["input"].pop("reference_sha256"),
                lambda rows: rows[0].update(input=bundle["cases"][0]["input"]),
                lambda rows: rows[1]["request_options"].update(qr_subtypes=7),
                lambda rows: rows[0]["result"]["request_options"].update(max_regions=0),
                lambda rows: rows[0]["result"].update(barcodes=[{}]),
                lambda rows: rows.reverse(),
                lambda rows: rows.pop(),
            )):
                with self.subTest(row_change=index), self.assertRaises(ValueError):
                    path.write_bytes(original)
                    bad = copy.deepcopy(summary)
                    self.rewrite_rows(bundle, bad, change)
                    gate.authenticate_special_cases(bad, **options)

    def test_memory_snapshot_mutation_blocks_remaining_calls_without_another_plane(self):
        deploy = [{"target": "rust", "backend": "rust", "command": ["owner", "--ready", "--raw-stdin"]}]
        with tempfile.TemporaryDirectory() as directory, self.memory_sources() as (_, render):
            bundle = gate.prepare_special_cases_memory(directory, ["QR_CODE"])
            snapshots = []

            def scan(*args, budget_ms, symbology_mask, max_regions, **nested):
                if snapshots:
                    snapshots[0]["elapsed_ms"] = 1.0
                result = {"barcodes": [], "complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                          "elapsed_ms": 0.0, "outer_elapsed_ms": 0.0,
                          "request_options": request_options(0, symbology_mask, 15, 0, max_regions, **nested)}
                snapshots.append(result)
                return result

            owner = mock.Mock()
            owner.scan.side_effect = scan
            projections = {}
            with mock.patch("consumers.Session", return_value=owner):
                summary = gate.execute_special_cases(bundle, deploy, live_projections=projections)
            render.assert_called_once()
            self.assertEqual(owner.scan.call_count, 2)
            self.assertEqual(summary["completed"], 2)
            self.assertFalse(summary["complete"])
            self.assertEqual(summary["errors"][0]["kind"], "lifecycle-error")
            self.assertIn("changed during reuse", summary["errors"][0]["error"])
            self.assertEqual(gate.authenticate_special_cases(
                summary, output_root=directory, expected_types=["QR_CODE"], expected_calls=[("rust", "scan")],
                input_storage="memory", live_projections=projections), summary)
            render.assert_called_once()

    def test_memory_artifact_checks_encoded_reference_and_normalized_plane_before_send(self):
        for damaged in (2, 3, 4):
            with self.subTest(damaged=damaged), tempfile.TemporaryDirectory() as directory, \
                    self.memory_sources() as (_, render):
                bundle = gate.prepare_special_cases_memory(directory, ["QR_CODE"])
                build = render.side_effect

                def corrupt(*args):
                    artifact = list(build(*args))
                    artifact[damaged] = b"\xff" + artifact[damaged][1:]
                    return artifact

                render.side_effect = corrupt
                owner = mock.Mock()
                with mock.patch("consumers.Session", return_value=owner):
                    summary = gate.execute_special_cases(
                        bundle, [{"target": "rust", "backend": "rust", "command": ["owner", "--ready", "--raw-stdin"]}])
                self.assertFalse(summary["complete"])
                self.assertEqual(summary["completed"], 0)
                self.assertEqual(summary["errors"][0]["status"], "error")
                self.assertIn("normalized PNG" if damaged == 4 else "artifact identity", summary["errors"][0]["error"])
                render.assert_called_once()
                owner.scan.assert_not_called()
                owner.close.assert_called_once()

    def test_exact_truth_and_required_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            case = special_fixture(directory)["cases"][0]
            good = special_result()
            gate.check_special_result(good, case, "scan")
            gate.check_special_result(good, case, "decode_regions")
            mutations = (
                lambda value: value.update(barcodes=[]),
                lambda value: value["barcodes"].append(copy.deepcopy(value["barcodes"][0])),
                lambda value: value["barcodes"][0].update(text="other"),
                lambda value: value["barcodes"][0].update(symbology="QR_CODE"),
                lambda value: value["barcodes"][0]["data_matrix_info"].update(payload_bytes=[0]),
                lambda value: value["barcodes"][0].pop("data_matrix_info"),
                lambda value: value["barcodes"][0]["data_matrix_info"].update(rows=16),
                lambda value: value["barcodes"][0]["data_matrix_info"].update(columns=True),
                lambda value: value["barcodes"][0]["data_matrix_info"].update(corrected_codewords=False),
                lambda value: value["barcodes"][0]["data_matrix_info"].update(corrected_codewords=1),
            )
            for mutate in mutations:
                bad = copy.deepcopy(good)
                mutate(bad)
                with self.assertRaises((AssertionError, ValueError, TypeError)):
                    gate.check_special_result(bad, case, "scan")

    def test_databar_named_read_requires_empty_secondary_and_ordered_packet(self):
        corners = [0, 0, 100, 0, 100, 100, 0, 100]
        text = "0113112345678906"
        info = {"layout": "LIMITED", "data_rows": 1, "linkage": "CC_A",
                "primary_length": 16, "secondary_offset": 16}
        control = {"symbology": 16, "text": text, "payloadHex": text.encode("ascii").hex(),
                   "corners": corners, "localization_corners": [corners],
                   "data_bar_info": {**info, "extra_packets": [{"identifier": "]e1", "bytes_hex": "32313132"}]}}
        record = {"symbology": "GS1_DATABAR", "text": text, "corners": corners,
                  "votes": 2, "scanlines": 2,
                  "data_bar_info": {**info, "extra_packets": [{"identifier": "]e1", "bytes": list(b"2112")}]}}
        complete = {"complete": True, "stop_reason": "complete", "localization_ms": 0.0}
        result = {**complete, "barcodes": [record]}
        gate.check_control_result(result, control, "decode_regions")
        unread = {**record, "data_bar_info": {**info, "linkage": "LINKED_UNREAD",
                                              "secondary_offset": None, "extra_packets": []}}
        with self.assertRaises(AssertionError):
            gate.check_control_result({**result, "barcodes": [unread]}, control, "scan")
        with self.assertRaises(AssertionError):
            gate.check_control_result({**result, "barcodes": [record, record]}, control, "scan")
        invalid_primary = {"symbology": 16, "bodies": [], "localization_corners": [corners]}
        gate.check_control_result({**complete, "barcodes": []}, invalid_primary, "scan")
        gate.check_control_result({**complete, "regions": [{"corners": corners}]},
                                  invalid_primary, "find_regions")
        with self.assertRaises(AssertionError):
            gate.check_control_result(result, invalid_primary, "scan")
        with self.assertRaises(AssertionError):
            gate.check_control_result({**result, "regions": [{"corners": corners}]},
                                      invalid_primary, "find_regions")

    def test_dotcode_named_grades_distinct_corrections_and_two_selection_modes(self):
        from test_generated_decoding_quality_contract import dotcode_record, dotcode_truth

        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            bundle["selected_types"] = ["DOTCODE"]
            dataset, = bundle["datasets"]
            dataset.update(symbology="DOTCODE", case_ids=["dotcode-one-word", "dotcode-two-interleaves"])
            original, = bundle["cases"]
            truth = dotcode_truth(rows=20, columns=21)
            quad = truth["corners"]
            cases = {}
            for case_id, corrected in zip(dataset["case_ids"], (1, 2), strict=True):
                reference = {"image": {"width": 120, "height": 120, "normalized_sha256": "pixels"},
                             "objects": [truth], "decode_corners": [quad], "localization_corners": [quad],
                             "required_metadata": {"dotcode_info": {"corrected_codewords": corrected}}}
                cases[case_id] = {**original, "case_id": case_id, "symbology": "DOTCODE",
                                  "required_metadata": reference["required_metadata"],
                                  "control": gate.dotcode_control(reference)}
                expected = cases[case_id]["control"]["dotcode_info"]
                self.assertEqual((expected["rows"], expected["columns"]), (21, 20))
            bundle["cases"] = list(cases.values())
            complete = {"complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                        "elapsed_ms": 3.0, "outer_elapsed_ms": 4.0}
            owner = mock.Mock()
            selections = iter((1, 1, 2, 2))

            def scan(*args, budget_ms, max_regions, symbology_mask=None):
                options = request_options(budget_ms or 0, ALL_FAMILIES if symbology_mask is None else symbology_mask,
                                          15, 0, max_regions)
                return {**complete, "request_options": options,
                        "barcodes": [dotcode_record(truth, corrections=next(selections))]}

            owner.scan.side_effect = scan
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("consumers.Session", return_value=owner):
                summary = gate.execute_special_cases(
                    bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}], dotcode_both_masks=True)
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["per_type"]["DOTCODE"], {"scheduled": 4, "completed": 4, "passed": 4})
            self.assertEqual(summary["dotcode_by_operation"], {"scan": summary["per_type"]["DOTCODE"]})
            self.assertEqual([call.kwargs.get("symbology_mask") for call in owner.scan.call_args_list],
                             [0x10000, None, 0x10000, None])
            self.assertEqual(self.replay(bundle, summary, dotcode_both_masks=True), summary)
            self.rewrite_rows(bundle, summary, lambda rows: rows[0]["result"]["barcodes"][0]["dotcode_info"].update(
                corrected_codewords=2))
            with self.assertRaisesRegex(ValueError, "forged special result grade"):
                self.replay(bundle, summary, dotcode_both_masks=True)

    def test_dotcode_named_geometry_only_and_mixed_neighbors_follow_enabled_formats(self):
        from test_generated_decoding_quality_contract import dotcode_record, dotcode_truth

        truth = dotcode_truth()
        corners = truth["corners"]
        qr_corners = [v + (110 if i % 2 == 0 else 0) for i, v in enumerate(corners)]
        dm_corners = [v + (220 if i % 2 == 0 else 0) for i, v in enumerate(corners)]
        common = {"image": {"width": 340, "height": 120, "normalized_sha256": "pixels"}}
        complete = {"complete": True, "stop_reason": "complete", "localization_ms": 0.0,
                    "elapsed_ms": 3.0, "outer_elapsed_ms": 4.0}
        dot = dotcode_record(truth)
        qr = {"symbology": "QR_CODE", "text": "QR", "corners": qr_corners, "dotcode_info": None}
        dm = {"symbology": "DATA_MATRIX", "text": "DM", "corners": dm_corners, "dotcode_info": None,
              "data_matrix_info": {"payload_bytes": list(b"DM"), "has_text": True}}
        locations = [corners, qr_corners, dm_corners]
        mixed = gate.dotcode_control({**common, "objects": [truth,
            {"symbology": "QR_CODE", "value": "QR", "payload_bytes_hex": "5152", "corners": qr_corners},
            {"symbology": "DATA_MATRIX", "value": "DM", "payload_bytes_hex": "444d", "corners": dm_corners}],
            "decode_corners": locations, "localization_corners": locations,
            "required_metadata": {"dotcode_info": {"corrected_codewords": 0}}})
        for mask, records in ((0x10000, [dot]), (ALL_FAMILIES, [dm, dot, qr])):
            case = {"control": mixed, "required_metadata": {"dotcode_info": {"corrected_codewords": 0}}}
            for op in ("scan", "decode_regions"):
                gate.check_special_result({**complete, "barcodes": records}, case, op, symbology_mask=mask)
            gate.check_special_result({**complete, "regions": [{"corners": item["corners"]} for item in records]},
                                      case, "find_regions", symbology_mask=mask)
            with self.assertRaises(AssertionError):
                gate.check_special_result({**complete, "barcodes": [*records, dot]}, case, "scan", symbology_mask=mask)
        for locations in ([corners], []):  # Recognizable lattice vs no supported body.
            case = {"control": gate.dotcode_control({**common, "objects": [], "decode_corners": locations,
                "localization_corners": locations, "required_metadata": {}})}
            gate.check_special_result({**complete, "barcodes": []}, case, "decode_regions")
            gate.check_special_result({**complete, "regions": [{"corners": quad} for quad in locations]},
                                      case, "find_regions")
            with self.assertRaises(AssertionError):
                gate.check_special_result({**complete, "regions": [{"corners": quad, "text": ""} for quad in locations],
                                           "barcodes": []}, case, "find_regions")

    def test_han_xin_named_geometry_does_not_imply_a_reading(self):
        body = [20, 20, 100, 20, 100, 100, 20, 100]
        excluded = [120, 20, 200, 20, 200, 100, 120, 100]
        physical = {"version": 7, "level": 2, "mask": 3, "gs1": False, "eci_controls": []}
        truth = {"image": {"width": 220, "height": 120, "normalized_sha256": "pixels"},
                 "objects": [{"value": "汉字", "payload_bytes_hex": "babad7d6",
                              "corners": body, "han_xin_info": physical}],
                 "decode_corners": [body, excluded], "localization_corners": [body, excluded],
                 "required_metadata": {}}
        case = gate._case_truth("HAN_XIN", truth, "pixels")
        barcode = {"symbology": "HAN_XIN", "text": "汉字", "corners": body, "votes": 1, "scanlines": 0,
                   "han_xin_info": {**physical, "payload_bytes": [0xba, 0xba, 0xd7, 0xd6],
                                   "has_text": True, "corrected_codewords": 0}}
        complete = {"complete": True, "stop_reason": "complete", "localization_ms": 0.,
                    "elapsed_ms": 3., "outer_elapsed_ms": 4.}
        for operation in ("scan", "decode_regions"):
            gate.check_special_result({**complete, "barcodes": [barcode]}, case, operation, symbology_mask=0x80000)
            for barcodes in ([barcode, {**barcode, "corners": excluded}],
                             [{**barcode, "han_xin_info": {**barcode["han_xin_info"],
                                                           "payload_bytes": list("汉字".encode())}}]):
                with self.subTest(operation=operation, barcodes=barcodes), self.assertRaises(AssertionError):
                    gate.check_special_result({**complete, "barcodes": barcodes}, case, operation)
        regions = [{"corners": quad} for quad in (excluded, body)]
        gate.check_special_result({**complete, "regions": regions}, case, "find_regions")
        for wrong in (regions[:1], [{**regions[0], "han_xin_info": None}, regions[1]]):
            with self.assertRaises(AssertionError):
                gate.check_special_result({**complete, "regions": wrong}, case, "find_regions")
        negative = gate._case_truth("HAN_XIN", {**truth, "objects": [], "decode_corners": [excluded],
                                               "localization_corners": []}, "pixels")
        gate.check_special_result({**complete, "barcodes": []}, negative, "decode_regions")
        gate.check_special_result({**complete, "regions": []}, negative, "find_regions")

    def test_han_xin_named_registry_authenticates_the_bwipp_gs1_control(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = gate.prepare_special_cases_memory(Path(directory), ("HAN_XIN",))
            scheduled = next(case for case in bundle["cases"] if case["case_id"] == "hanxin-gs1-bwipp-02")
            named, _ = gate._memory_artifact(scheduled)
        regions = gate.control_regions(named["control"])
        self.assertEqual(len(regions), 1)
        corners = list(regions[0].corners)
        barcode = {"symbology": "HAN_XIN", "text": "ABC\x1d123", "votes": 1, "scanlines": 0,
                   "corners": corners, "han_xin_info": {"version": 1, "level": 2, "mask": 1,
                       "gs1": True, "eci_controls": [], "payload_bytes": list(b"ABC\x1d123"),
                       "has_text": True, "corrected_codewords": 0}}
        result = {"complete": True, "stop_reason": "complete", "localization_ms": 0.,
                  "elapsed_ms": 3., "outer_elapsed_ms": 4., "barcodes": [barcode]}
        gate.check_special_result(result, named, "decode_regions")
        barcode["han_xin_info"]["gs1"] = False
        with self.assertRaises(AssertionError):
            gate.check_special_result(result, named, "decode_regions")

    def test_retail_policy_grades_exact_digits_type_multiplicity_and_footprint(self):
        primary_bit = 0x20000
        complete = {"complete": True, "stop_reason": "complete", "elapsed_ms": 3.0,
                    "outer_elapsed_ms": 4.0, "localization_ms": 0.0}
        # Results are specified explicitly here rather than derived by the grader.
        for suffix, outputs in (("05", ("bare", "full", "full", "absent", "full")),
                                ("00003", ("bare", "full", "absent", "full", "full")),
                                (None, ("bare", "bare", "absent", "absent", "absent"))):
            control = retail_fixture(suffix, nearby_qr=True)
            retail, qr = control["bodies"]
            qr_result = {**retail_region(qr["corners"]), "symbology": "QR_CODE", "text": "QR",
                         "ean_upc_info": None}
            self.assertEqual(gate.control_regions(control)[0].corners, tuple(retail["primaryCorners"]))
            for policy, expected in enumerate(outputs):
                with self.subTest(suffix=suffix, policy=policy):
                    records = [qr_result]
                    if expected != "absent":
                        records.append(retail_record(retail, attached=expected == "full"))
                    for operation in ("scan", "decode_regions"):
                        gate.check_body_result({**complete, "barcodes": records}, control, operation,
                                               symbology_mask=ALL_FAMILIES, supplement_policy=policy)
                    gate.check_body_result({**complete, "regions": [retail_region(q) for q in control["decode_corners"]]},
                                           control, "find_regions", symbology_mask=ALL_FAMILIES, supplement_policy=policy)
                    if expected != "absent":
                        wrong_geometry = {**records[1], "corners": retail["primaryCorners" if expected == "full" else "corners"]}
                        bad_records = ([*records, records[1]], [qr_result, {**records[1], "left": -1}],
                                       [qr_result, {**records[1], "ean_upc_info": None}])
                        if suffix:
                            bad_records = (*bad_records, [qr_result, wrong_geometry])
                        for bad in bad_records:
                            with self.assertRaises(AssertionError):
                                gate.check_body_result({**complete, "barcodes": bad}, control, "scan",
                                                       symbology_mask=ALL_FAMILIES, supplement_policy=policy)
            gate.check_body_result({**complete, "barcodes": []}, control, "scan",
                                   symbology_mask=primary_bit, ean_upc_subtypes=2, supplement_policy=1)

            proposed = [retail_region(q) for q in control["decode_corners"]]
            # Unlabelled stripe proposals do not promise exact decoded counts
            # or fitted footprints. Still require a candidate over each body.
            extra = retail_region([85, 3, 95, 3, 95, 8, 85, 8])
            gate.check_body_result({**complete, "regions": [*proposed, extra]}, control,
                                   "find_regions", symbology_mask=ALL_FAMILIES, supplement_policy=3)
            with self.assertRaises(AssertionError):
                gate.check_body_result({**complete, "regions": [proposed[1], extra]}, control,
                                       "find_regions", symbology_mask=ALL_FAMILIES, supplement_policy=3)
            with self.assertRaises(AssertionError):
                gate.check_body_result({**complete, "regions": [proposed[0]]}, control,
                                       "find_regions", symbology_mask=primary_bit, ean_upc_subtypes=0)

    def test_retail_replay_requires_each_policy_echo_and_policy_independent_localization(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            case, = bundle["cases"]
            case.update(symbology="EAN_UPC", case_id="attached", control=retail_fixture(), required_metadata={})
            bundle["selected_types"] = ["EAN_UPC"]
            bundle["datasets"][0].update(symbology="EAN_UPC", case_ids=["attached"])
            control = case["control"]
            owner = mock.Mock()

            def find_regions(*args, budget_ms, max_regions, symbology_mask, ean_upc_subtypes, supplement_policy):
                self.assertIsNone(budget_ms)
                return {"regions": [retail_region(control["primaryCorners"])], "complete": True,
                        "stop_reason": "complete", "elapsed_ms": 2.0, "outer_elapsed_ms": 3.0,
                        "request_options": request_options(0, symbology_mask, ean_upc_subtypes,
                                                           supplement_policy, max_regions)}

            owner.find_regions.side_effect = find_regions
            calls = (("rust", "find_regions"),)
            masks = {"EAN_UPC": 0x20000}
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("consumers.Session", return_value=owner):
                summary = gate.execute_special_cases(
                    bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}],
                    operations=("find_regions",), masks_by_type=masks)
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["ean_upc_by_operation"]["find_regions"], {"scheduled": 5, "completed": 5, "passed": 5})
            self.assertEqual([call.kwargs["supplement_policy"] for call in owner.find_regions.call_args_list],
                             list(range(len(SUPPLEMENT_POLICIES))))
            self.assertEqual(self.replay(bundle, summary, calls=calls, masks_by_type=masks), summary)
            self.rewrite_rows(bundle, summary, lambda rows: rows[2]["result"]["regions"][0].update(
                corners=[1, 2, 62, 2, 62, 42, 1, 42]))
            with self.assertRaisesRegex(ValueError, "forged special result grade"):
                self.replay(bundle, summary, calls=calls, masks_by_type=masks)
            self.rewrite_rows(bundle, summary, lambda rows: rows[2]["result"]["request_options"].update(
                supplement_policy=1))
            with self.assertRaisesRegex(ValueError, "submitted raw request"):
                self.replay(bundle, summary, calls=calls, masks_by_type=masks)

    def test_retained_ean_named_marks_use_frozen_inputs_and_raw7_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case_id, contract = "retail-attached", "1" * 64
            dataset_path = root / "special-cases/ean_upc" / contract
            images = dataset_path / "images"
            images.mkdir(parents=True)
            image, reference = images / f"{case_id}.png", images / f"{case_id}.json"
            raw = root / "special-cases/raw" / f"ean_upc-{case_id}.gray"
            raw.parent.mkdir()
            image.write_bytes(b"retained image")
            raw.write_bytes(b"retained normalized pixels")
            image_info = {"file": image.relative_to(dataset_path).as_posix(),
                          "source_sha512": gate._hash(image, "sha512"), "normalized_sha256": gate._hash(raw)}
            reference.write_text(gate._canonical({
                "contract_sha256": contract, "index": 0, "case_id": case_id, "image": image_info,
            }) + "\n")
            entry = {"index": 0, "case_id": case_id, "image": image_info["file"],
                     "reference": reference.relative_to(dataset_path).as_posix(),
                     "image_sha256": gate._hash(image), "reference_sha256": gate._hash(reference)}
            manifest = dataset_path / "manifest.json"
            manifest.write_text(gate._canonical({
                "schema_version": 1, "kind": "synthetic-barcode-special-case-dataset", "status": "complete",
                "contract_sha256": contract, "contract": {"symbology": "EAN_UPC"}, "entries": [entry],
            }) + "\n")
            dataset = {"symbology": "EAN_UPC", "path": dataset_path.relative_to(root).as_posix(),
                       "manifest_sha256": gate._hash(manifest), "case_ids": [case_id]}
            identity = {"image": image.relative_to(root).as_posix(), "reference": reference.relative_to(root).as_posix(),
                        "image_sha256": entry["image_sha256"], "reference_sha256": entry["reference_sha256"],
                        "source_sha512": image_info["source_sha512"], "normalized_sha256": gate._hash(raw),
                        "raw_sha256": gate._hash(raw)}
            rows = [{"target": "rust", "operation": "scan", "symbology": "EAN_UPC", "case_id": case_id,
                     "input": identity, "selection": selection, "status": "success", "passed": True,
                     "result": {"request_options": gate.retained_ean_options(0, 0x20000, policy, 32)}}
                    for policy, selection in enumerate(SUPPLEMENT_POLICIES)]
            journal = root / "special-cases/outcomes.jsonl"
            journal.write_text("".join(gate._canonical(row) + "\n" for row in rows))
            counts = {"scheduled": 5, "completed": 5, "passed": 5}
            summary = {"marker": gate.MARKER, "selected_types": ["EAN_UPC"], "datasets": [dataset],
                       "expected_calls": [["rust", "scan"]], "outcomes_path": "special-cases/outcomes.jsonl",
                       "outcomes_sha256": gate._hash(journal), "scheduled": 5, "completed": 5,
                       "per_type": {"EAN_UPC": counts}, "errors": [], "complete": True, "passed": True,
                       "ean_upc_by_operation": {"scan": counts}}
            scope = {"output_root": root, "expected_types": ["EAN_UPC"], "expected_calls": [("rust", "scan")],
                     "masks_by_type": {"EAN_UPC": 0x20000}}
            with mock.patch.object(gate, "_dataset", side_effect=ValueError("live inventory")), \
                    mock.patch.object(gate, "check_special_result", side_effect=AssertionError("historical regrade")):
                with self.assertRaisesRegex(ValueError, "live inventory"):
                    gate.authenticate_special_cases(summary, **scope)
                self.assertEqual(gate.authenticate_special_cases(summary, retained_ean=True, **scope), summary)
                self.rewrite_rows({"output_root": root}, summary, lambda rows: rows[2]["result"].update(
                    request_options=request_options(0, 0x20000, 15, 2, 32)))
                with self.assertRaisesRegex(ValueError, "submitted raw request"):
                    gate.authenticate_special_cases(summary, retained_ean=True, **scope)
                raw.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "changed retained special input"):
                    gate.authenticate_special_cases(summary, retained_ean=True, **scope)

    def test_aztec_counted_binary_text_availability_and_exact_control_metadata(self):
        control, binary = aztec_fixture(b"\0\xffA\0", None)
        gate.check_control_result(binary, control, "scan")
        for key, value in (("payload_bytes", [0, 255, 66, 0]), ("payload_bytes", [False, 255, 65, 0]),
                           ("has_text", True), ("has_text", 0)):
            bad = copy.deepcopy(binary)
            bad["barcodes"][0]["aztec_info"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(AssertionError):
                gate.check_control_result(bad, control, "scan")

        segments = ((0, 3), (1, 26), (1, 3), (1, 26), (3, 3))
        control, result = aztec_fixture(b"\xe9\xc3\xb1X", "éñX", layers=4, controls=segments,
                                        sequence=(1, 4, b"ID42"))
        gate.check_control_result(result, control, "decode_regions")
        # The equal-offset ECI reorder changes no bytes or text, only the ordered control stream.
        for key, value in (("compact", False), ("layers", 3), ("gs1", True), ("sequence_index", 0),
                           ("sequence_count", 3), ("sequence_id_bytes", list(b"ID43")),
                           ("eci_controls", [[0, 3], [1, 3], [1, 26], [1, 26], [3, 3]])):
            bad = copy.deepcopy(result)
            bad["barcodes"][0]["aztec_info"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(AssertionError):
                gate.check_control_result(bad, control, "decode_regions")
        with self.assertRaisesRegex(AssertionError, "variant"):
            gate.check_control_result(result, dict(control, variant="full"), "scan")
        with self.assertRaisesRegex(AssertionError, "localized"):
            gate.check_control_result(dict(result, localization_ms=1.0), control, "decode_regions")

        for flag, witness in (
                ("gs1", aztec_fixture(b"10LOT\x1d21SER", "10LOT\x1d21SER", layers=4, gs1=True)),
                ("reader_initialization", aztec_fixture(b"BARRY42", "BARRY42", compact=False, reader_init=True))):
            control, result = witness
            gate.check_control_result(result, control, "scan")
            result["barcodes"][0]["aztec_info"][flag] = False
            with self.subTest(flag=flag), self.assertRaisesRegex(AssertionError, flag):
                gate.check_control_result(result, control, "scan")

    def test_aztec_named_grade_and_replay_require_body_and_one_payload_correction(self):
        control, result = aztec_fixture(b"BARRY42", "BARRY42")
        result["barcodes"][0]["aztec_info"]["corrected_codewords"] = 1
        result["request_options"] = request_options(0, 0x2000, 15, 0, 32)
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            case = bundle["cases"][0]
            case_id = "aztec-compact1-single-data-bit"
            bundle["selected_types"] = ["AZTEC"]
            bundle["datasets"][0].update(symbology="AZTEC", case_ids=[case_id])
            case.update(symbology="AZTEC", case_id=case_id, control=dict(control, width=4, height=4, stride=4),
                        required_metadata={"aztec_info": {"corrected_codewords": 1}})
            gate.check_special_result(result, case, "decode_regions")
            cropped = copy.deepcopy(result)
            cropped["barcodes"][0]["corners"] = [64, 64, 208, 64, 208, 208, 64, 208]
            with self.assertRaisesRegex(AssertionError, "body polygon"):
                gate.check_special_result(cropped, case, "scan")
            masks = {"AZTEC": 0x2000}
            summary, owner, _ = self.execute(bundle, result=result, masks_by_type=masks)
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["per_type"], {"AZTEC": {"scheduled": 1, "completed": 1, "passed": 1}})
            self.assertEqual(owner.scan.call_args.kwargs["symbology_mask"], 0x2000)
            self.assertEqual(self.replay(bundle, summary, masks_by_type=masks), summary)
            self.rewrite_rows(bundle, summary, lambda rows: rows[0]["result"]["barcodes"][0]["aztec_info"].update(
                corrected_codewords=0, mode_corrected_codewords=1))
            with self.assertRaisesRegex(ValueError, "forged special result grade"):
                self.replay(bundle, summary, masks_by_type=masks)

    def test_maxicode_control_matches_counted_bytes_carrier_eci_and_append(self):
        for (control, result), mutations in (
            (maxicode_fixture(b"A\x1dB", "A\x1dB", mode=2, carrier=("001234567", "840", "007")),
             (("postal_code", "1234567"), ("country_code", "084"), ("service_class", "070"))),
            (maxicode_fixture(b"P", "P", mode=3, carrier=("AB12  ", "124", "001")),
             (("postal_code", " AB12 "),)),
            (maxicode_fixture(b"\xff\0", None, controls=((0, 900001),)),
             (("payload_bytes", [255, 1]), ("has_text", True), ("eci_controls", [[0, 900002]]))),
            (maxicode_fixture(b"\xe9\xc3\xb1", "éñ", controls=((0, 3), (1, 26), (3, 3)), sequence=(0, 2)),
             (("eci_controls", [[0, 3], [1, 26], [3, 26]]),
              ("mode", 6), ("sequence_index", 1), ("sequence_count", 3))),
        ):
            gate.check_control_result(result, control, "decode_regions")
            for key, value in mutations:
                bad = copy.deepcopy(result)
                bad["barcodes"][0]["maxicode_info"][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(AssertionError):
                    gate.check_control_result(bad, control, "decode_regions")

    def test_maxicode_named_grade_and_replay_require_body_and_secondary_only_correction(self):
        control, result = maxicode_fixture(b"BARRY42", "BARRY42", corrections=(0, 1))
        corrections = {"primary_corrected_codewords": 0, "secondary_corrected_codewords": 1}
        gate.check_control_result(result, {**control, **corrections}, "scan")
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            case = bundle["cases"][0]
            case_id = "maxicode-mode4-single-secondary-error"
            bundle["selected_types"] = ["MAXICODE"]
            bundle["datasets"][0].update(symbology="MAXICODE", case_ids=[case_id])
            case.update(symbology="MAXICODE", case_id=case_id, control=control,
                        required_metadata={"maxicode_info": corrections})
            gate.check_special_result(result, case, "decode_regions")
            cropped = copy.deepcopy(result)
            cropped["barcodes"][0]["corners"] = [200, 200, 300, 200, 300, 300, 200, 300]
            with self.assertRaisesRegex(AssertionError, "MaxiCode body polygon"):
                gate.check_special_result(cropped, case, "scan")
            masks = {"MAXICODE": 0x46e70}
            result["request_options"] = request_options(0, masks["MAXICODE"], 15, 0, 32)
            summary, owner, _ = self.execute(bundle, result=result, masks_by_type=masks)
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["per_type"], {"MAXICODE": {"scheduled": 1, "completed": 1, "passed": 1}})
            self.assertEqual(owner.scan.call_args.kwargs["symbology_mask"], 0x46e70)
            self.assertEqual(self.replay(bundle, summary, masks_by_type=masks), summary)
            self.rewrite_rows(bundle, summary, lambda rows: rows[0]["result"]["barcodes"][0]["maxicode_info"].update(
                primary_corrected_codewords=1, secondary_corrected_codewords=0))
            with self.assertRaisesRegex(ValueError, "forged special result grade"):
                self.replay(bundle, summary, masks_by_type=masks)

    def test_spawned_baseline_and_named_render_preserve_source_truth(self):
        from barry_testdata import _contract, _recipes
        from generated_controls import _render_baselines, baseline_schedule, generated_preflight
        from test_support import prepare_input

        try:
            generated_preflight()
        except RuntimeError as error:
            self.skipTest(str(error))

        names = ["DATA_MATRIX", "AZTEC"]
        selections = []
        for name in names:
            count, _ = baseline_schedule(name)
            selections.append((name, count, _contract(name, count, 0), [next(iter(_recipes(name, count, 0)))]))
        snapshots = []
        with tempfile.TemporaryDirectory() as directory:
            for workers in (1, 2):
                root = Path(directory).resolve() / str(workers)
                named = gate.prepare_special_cases(root, names, workers=workers)
                self.assertEqual([dataset["symbology"] for dataset in named["datasets"]], names)
                self.assertEqual([case["symbology"] for case in named["cases"]], names)
                del named["output_root"]
                for case in named["cases"]:
                    case["entry"]["path"] = Path(case["entry"]["path"]).relative_to(root).as_posix()
                with self.assertRaisesRegex(ValueError, "existing special output"):
                    gate.prepare_special_cases(root, names, workers=workers)
                rendered = _render_baselines(root, selections, workers=workers)
                truths = []
                for name, rows in zip(names, rendered, strict=True):
                    [(index, entry)] = rows
                    image, reference = prepare_input({"dataset": root / "baseline" / name,
                                                      "entry": entry, "symbology": name, "index": index})
                    with image:
                        self.assertEqual(reference["category"], "clean")
                        truths.append((reference, image.tobytes()))
                files = {path.relative_to(root): gate._hash(path) for path in root.rglob("*") if path.is_file()}
                snapshots.append((named, rendered, truths, files))
        self.assertEqual(snapshots[0], snapshots[1])

    def test_parallel_owners_keep_thread_and_case_order_and_fail_independently(self):
        operations = ("scan", "decode_regions")
        targets = ("first", "second")
        deployments = [{"target": target, "backend": "rust", "command": [target]} for target in targets]
        calls = [(target, operation) for target in targets for operation in operations]
        rendezvous = threading.Barrier(2)
        lock = threading.Lock()
        active, closed = set(), set()
        received = {}

        def start(backend, command, *, operation, **_timeouts):
            target = command[0]
            scope = target, operation
            thread = threading.get_ident()
            with lock:
                self.assertNotIn(target, active)
                active.add(target)
                received[scope] = []

            def receive(data, width, height, stride, *tail, budget_ms, symbology_mask, max_regions=None):
                self.assertEqual(threading.get_ident(), thread)
                self.assertEqual((width, height, stride, budget_ms), (4, 4, 4, None))
                seen = received[scope]
                seen.append(data[0])
                if operation == "scan" and len(seen) == 1:
                    rendezvous.wait(5)
                    if target == "first":
                        raise RuntimeError("transport broke")
                result = special_result()
                if operation == "scan" and len(seen) == 1:
                    result["barcodes"].clear()
                if operation == "decode_regions":
                    max_regions = len(tail[0])
                result["request_options"] = request_options(0, symbology_mask, 15, 0, max_regions)
                return result

            def close():
                self.assertEqual(threading.get_ident(), thread)
                with lock:
                    active.remove(target)
                    closed.add(scope)

            owner = mock.Mock()
            getattr(owner, operation).side_effect = receive
            owner.close.side_effect = close
            return owner

        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            extra = copy.deepcopy(bundle["cases"][0])
            extra["case_id"] = "second-case"
            second_input = Path(extra["entry"]["path"]).with_name("second.gray")
            second_input.write_bytes(b"\x07" * 16)
            extra["entry"]["path"] = str(second_input)
            extra["input"]["raw_sha256"] = gate._hash(second_input)
            bundle["cases"].append(extra)
            case_ids = [case["case_id"] for case in bundle["cases"]]
            bundle["datasets"][0]["case_ids"] = case_ids
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("consumers.Session", side_effect=start):
                summary = gate.execute_special_cases(bundle, deployments, operations=operations,
                                                     workers=2, allocations=dict.fromkeys(targets, 1))
            self.assertEqual(closed, set(calls))
            self.assertFalse(active)
            self.assertEqual(received, {scope: [255] if scope == ("first", "scan") else [255, 7] for scope in calls})
            self.assertEqual((summary["scheduled"], summary["completed"], summary["complete"], summary["passed"]),
                             (8, 6, False, False))
            journal = Path(directory) / summary["outcomes_path"]
            rows = [json.loads(line) for line in journal.read_text().splitlines()]
            self.assertEqual(len(rows), 8)
            for scope in calls:
                outcomes = [row for row in rows if (row["target"], row["operation"]) == scope]
                self.assertEqual([row["case_id"] for row in outcomes], case_ids)
                expected = {("first", "scan"): ["error", "not_run"],
                            ("second", "scan"): ["failed", "success"]}.get(scope, ["success", "success"])
                self.assertEqual([row["status"] for row in outcomes], expected)
            self.assertEqual(self.replay(bundle, summary, calls=calls), summary)

            def reverse_one_owner(rows):
                first, second = [index for index, row in enumerate(rows)
                                 if (row["target"], row["operation"]) == ("second", "scan")]
                rows[first], rows[second] = rows[second], rows[first]

            self.rewrite_rows(bundle, summary, reverse_one_owner)
            with self.assertRaisesRegex(ValueError, "named owner outcome order"):
                self.replay(bundle, summary, calls=calls)

    def test_process_shards_fill_available_credits_and_preserve_lifecycle_and_case_groups(self):
        from functional_workers import SharedGate

        class ObservedGate(SharedGate):
            @contextmanager
            def hold(self, exclusive=False, *, cleanup=False):
                if not exclusive and (browser or getattr(state, "started", False)):
                    self_test.assertTrue(ready.wait(5), "the planned browser sessions did not open")
                with super().hold(exclusive, cleanup=cleanup):
                    with lock:
                        if exclusive:
                            self_test.assertFalse(active)
                        active.add(threading.get_ident())
                    state.exclusive = exclusive
                    try:
                        yield
                    finally:
                        with lock:
                            active.remove(threading.get_ident())
                        del state.exclusive

        self_test = self
        cases = range(1, 10)
        for target, allocation, workers, expected in (
            ("wasm-threads", 2, 2, 1),
            ("wasm-threads", 2, 7, 3),
            ("wasm-threads", 2, 8, 4),
            ("wasm", 1, 3, 3),
            ("wasm-threads", 2, 30, len(cases)),
            ("rust", 2, 8, 4),
        ):
            with self.subTest(target=target, workers=workers), tempfile.TemporaryDirectory() as directory:
                browser = target.startswith("wasm")
                bundle = special_fixture(directory)
                bundle["selected_types"] = ["EAN_UPC"]
                control = retail_fixture(suffix=None)
                template, = bundle["cases"]
                bundle["cases"] = []
                for number in cases:
                    path = Path(template["entry"]["path"]).with_name(f"{number}.gray")
                    path.write_bytes(bytes((number,)) * 16)
                    bundle["cases"].append({
                        **template, "symbology": "EAN_UPC", "case_id": str(number), "control": control,
                        "required_metadata": {}, "input": {"raw_sha256": gate._hash(path)},
                        "entry": {**template["entry"], "path": str(path)},
                    })
                bundle["datasets"][0].update(symbology="EAN_UPC", case_ids=list(map(str, cases)))

                lock, state, ready = threading.Lock(), threading.local(), threading.Event()
                rendezvous = threading.Barrier(expected, timeout=5)
                active, live, closed, seen = set(), set(), set(), {}

                def start(backend, _command, *, operation, initialization_timeout, request_timeout):
                    self.assertIs(state.exclusive, browser)
                    self.assertEqual((backend, operation, initialization_timeout, request_timeout),
                                     (target, "find_regions", 60, 120))
                    identity, thread = object(), threading.get_ident()
                    with lock:
                        live.add(identity)
                        seen[identity] = []
                        if len(live) == expected:
                            ready.set()
                    state.started = True

                    def request(data, *_args, budget_ms, max_regions, symbology_mask, ean_upc_subtypes, supplement_policy):
                        self.assertEqual(threading.get_ident(), thread)
                        self.assertIs(state.exclusive, False)
                        self.assertIsNone(budget_ms)
                        observed = seen[identity]
                        if not observed:
                            rendezvous.wait()
                        observed.append((data[0], supplement_policy))
                        return {"regions": [retail_region(control["primaryCorners"])], "complete": True,
                                "stop_reason": "complete", "elapsed_ms": 2.0, "outer_elapsed_ms": 3.0,
                                "request_options": request_options(0, symbology_mask, ean_upc_subtypes,
                                                                   supplement_policy, max_regions)}

                    def close():
                        self.assertEqual(threading.get_ident(), thread)
                        self.assertIs(state.exclusive, browser)
                        with lock:
                            live.remove(identity)
                            closed.add(identity)

                    session = mock.Mock()
                    session.find_regions.side_effect = request
                    session.close.side_effect = close
                    return session

                calls = ((target, "find_regions"),)
                policy = {"workers": workers, "allocations": {target: allocation}, "shard_processes": not browser}
                with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                        mock.patch("functional_workers.SharedGate", ObservedGate), \
                        mock.patch("consumers.Session", side_effect=start):
                    summary = gate.execute_special_cases(
                        bundle, [{"target": target, "backend": target, "command": [target]}],
                        operations=("find_regions",), **policy)
                self.assertTrue(summary["passed"], summary)
                self.assertEqual(summary["scheduled"], len(cases) * len(SUPPLEMENT_POLICIES))
                self.assertEqual(set(seen), closed)
                self.assertFalse(live)
                self.assertCountEqual(list(seen.values()), [
                    [(number, policy_index) for number in cases[index::expected]
                     for policy_index in range(len(SUPPLEMENT_POLICIES))]
                    for index in range(expected)
                ])
                self.assertEqual(summary.get("browser_shards" if browser else "native_shards", []),
                                 [{"target": target, "operation": "find_regions", "shards": expected}]
                                 if expected > 1 else [])
                self.assertEqual(self.replay(bundle, summary, calls=calls, **policy), summary)
                if expected > 1:
                    def reverse_options(rows):
                        first, second = [i for i, row in enumerate(rows) if row["case_id"] == "1"][:2]
                        rows[first], rows[second] = rows[second], rows[first]

                    self.rewrite_rows(bundle, summary, reverse_options)
                    with self.assertRaisesRegex(ValueError, "named owner outcome order"):
                        self.replay(bundle, summary, calls=calls, **policy)

    def test_projected_require_two_browser_scan_keeps_watchdog_and_exclusive_request(self):
        from functional_workers import SharedGate

        state = threading.local()
        observed = {}

        class ObservedGate(SharedGate):
            @contextmanager
            def hold(self, exclusive=False, *, cleanup=False):
                with super().hold(exclusive, cleanup=cleanup):
                    state.exclusive = exclusive
                    yield

        def start(backend, _command, *, operation, initialization_timeout, request_timeout):
            self.assertTrue(state.exclusive)
            self.assertEqual((operation, initialization_timeout, request_timeout), ("scan", 60, 240))
            seen = observed[backend] = []

            def request(*_args, budget_ms, max_regions, symbology_mask, ean_upc_subtypes, supplement_policy):
                self.assertIsNone(budget_ms)
                seen.append((SUPPLEMENT_POLICIES[supplement_policy], state.exclusive))
                attached = supplement_policy != 0
                return {**special_result(), "barcodes": [retail_record(control, attached=attached)]
                        if SUPPLEMENT_POLICIES[supplement_policy] != "REQUIRE_5" else [],
                        "request_options": request_options(0, symbology_mask, ean_upc_subtypes,
                                                           supplement_policy, max_regions)}

            owner = mock.Mock()
            owner.scan.side_effect = request
            return owner

        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            bundle["selected_types"] = ["EAN_UPC"]
            case_id = "ean-upc-projected"
            control = retail_fixture("05")
            bundle["cases"][0].update(symbology="EAN_UPC", case_id=case_id, control=control, required_metadata={})
            bundle["datasets"][0].update(symbology="EAN_UPC", case_ids=[case_id])
            targets = {"wasm": 1, "wasm-threads": 2}
            deployments = [{"target": target, "backend": target, "command": [target]} for target in targets]
            policy = {"workers": 8, "allocations": targets, "shard_processes": True}
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("functional_workers.SharedGate", ObservedGate), \
                    mock.patch("consumers.Session", side_effect=start):
                summary = gate.execute_special_cases(bundle, deployments, request_timeout=240, **policy)
            self.assertTrue(summary["passed"], summary)
            self.assertEqual(observed, dict.fromkeys(targets, [(name, name == "REQUIRE_2")
                                                               for name in SUPPLEMENT_POLICIES]))
            self.assertEqual(self.replay(bundle, summary, calls=tuple((target, "scan") for target in targets),
                                         **policy), summary)

    def test_interrupted_named_work_retains_completed_rows_and_joins_live_owners(self):
        from functional_workers import SharedGate

        class Interrupted(BaseException):
            pass

        cancelled = threading.Event()
        overlap = threading.Barrier(2)
        lock = threading.Lock()
        opened, closed = set(), set()

        class ObservedGate(SharedGate):
            def cancel(self):
                super().cancel()
                cancelled.set()

        def start(backend, command, **_options):
            target = command[0]
            with lock:
                opened.add(target)

            def request(*_args, **_options):
                overlap.wait(5)
                if target == "first":
                    raise Interrupted
                if not cancelled.wait(5):
                    raise TimeoutError("named scheduler did not cancel peers")
                return special_result()

            def close():
                with lock:
                    closed.add(target)

            owner = mock.Mock()
            owner.scan.side_effect = request
            owner.close.side_effect = close
            return owner

        targets = ("first", "second", "pending")
        deployments = [{"target": target, "backend": "rust", "command": [target]} for target in targets]
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("functional_workers.SharedGate", ObservedGate), \
                    mock.patch("consumers.Session", side_effect=start):
                with self.assertRaises(Interrupted):
                    gate.execute_special_cases(bundle, deployments, workers=2, allocations=dict.fromkeys(targets, 1))
            self.assertEqual(opened, {"first", "second"})
            self.assertEqual(closed, opened)
            row = json.loads((Path(directory) / "special-cases/outcomes.jsonl").read_text())
            self.assertEqual((row["target"], row["status"]), ("second", "success"))

    def test_serial_owner_options_and_exact_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            summary, owner, factory = self.execute(bundle)
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["scheduled"], 1)
            self.assertEqual(self.replay(bundle, summary), summary)
            factory.assert_called_once_with("rust", ["owner"], operation="scan", initialization_timeout=60, request_timeout=120)
            self.assertIsNone(owner.scan.call_args.kwargs["budget_ms"])
            self.assertEqual(owner.scan.call_args.kwargs["symbology_mask"], ALL_FAMILIES)
            self.assertEqual(owner.scan.call_args.kwargs["max_regions"], 32)
            owner.close.assert_called_once()
            row = json.loads((Path(directory) / summary["outcomes_path"]).read_text())
            self.assertEqual(row["result"], special_result())

    def test_explicit_replay_requires_exact_mask_even_for_failed_grade(self):
        for mask, changed_mask in ((1024, 0x42e70), (0x42e70, 1024)):
            for passed in (True, False):
                with self.subTest(mask=mask, passed=passed), tempfile.TemporaryDirectory() as directory:
                    bundle = special_fixture(directory)
                    masks = {"DATA_MATRIX": mask}
                    result = special_result() if passed else {"barcodes": []}
                    result["request_options"] = request_options(0, mask, 15, 0, 32)
                    summary, owner, _ = self.execute(bundle, result=result, masks_by_type=masks)
                    self.assertEqual(owner.scan.call_args.kwargs,
                                     {"budget_ms": None, "symbology_mask": mask, "max_regions": 32})
                    self.assertEqual((summary["complete"], summary["passed"]), (True, passed))
                    self.assertEqual(self.replay(bundle, summary, masks_by_type=masks), summary)
                    for options in ({**result["request_options"], "enabled_mask": value}
                                    for value in (changed_mask, float(mask), True)):
                        with self.subTest(options=options):
                            self.rewrite_rows(bundle, summary, lambda rows: rows[0]["result"].update(
                                request_options=options))
                            with self.assertRaisesRegex(ValueError, "submitted raw request"):
                                self.replay(bundle, summary, masks_by_type=masks)

    def test_explicit_mask_keys_must_match_selected_types(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory, empty=True)
            summary, _, _ = self.execute(bundle)
            for masks in ({}, {"CODE_128": 16, "DATA_MATRIX": 1024}):
                with self.subTest(masks=masks):
                    with self.assertRaisesRegex(ValueError, "mask keys"):
                        self.execute(bundle, masks_by_type=masks)
                    with self.assertRaisesRegex(ValueError, "mask keys"):
                        self.replay(bundle, summary, masks_by_type=masks)

    def test_decode_miss_is_complete_red_and_does_not_stop_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            summary, owner, _ = self.execute(bundle, result={"barcodes": []}, deployments=[
                {"target": "first", "backend": "rust", "command": ["a"]},
                {"target": "second", "backend": "rust", "command": ["b"]}])
            self.assertTrue(summary["complete"])
            self.assertFalse(summary["passed"])
            self.assertEqual(summary["errors"], [])
            self.assertEqual(owner.scan.call_count, 2)
            self.assertEqual(summary["completed"], 2)

    def test_error_and_remaining_not_run_are_retained_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            extra = copy.deepcopy(bundle["cases"][0])
            extra["case_id"] = "second-case"
            bundle["cases"].append(extra)
            owner = mock.Mock()
            owner.scan.side_effect = RuntimeError("transport broke")
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                    mock.patch("consumers.Session", return_value=owner) as factory:
                summary = gate.execute_special_cases(bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}])
            rows = [json.loads(line) for line in (Path(directory) / summary["outcomes_path"]).read_text().splitlines()]
            self.assertEqual([row["status"] for row in rows], ["error", "not_run"])
            self.assertFalse(summary["complete"])
            factory.assert_called_once()
            owner.scan.assert_called_once()
            owner.close.assert_called_once()

    def test_blocked_owner_and_valid_empty_inventory(self):
        for empty in (False, True):
            with self.subTest(empty=empty), tempfile.TemporaryDirectory() as directory:
                bundle = special_fixture(directory, empty=empty)
                summary, _, factory = self.execute(bundle, blocked_reason=None if empty else "unsafe input")
                factory.assert_not_called()
                self.assertEqual(summary["scheduled"], 0 if empty else 1)
                self.assertEqual(summary["passed"], empty)
                self.assertEqual(self.replay(bundle, summary), summary)

    def test_close_and_snapshot_mutation_are_durable_errors(self):
        for mutation in (False, True):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                bundle = special_fixture(directory)
                result = special_result()
                owner = mock.Mock()
                owner.scan.return_value = result
                if mutation:
                    owner.close.side_effect = lambda: result.update(barcodes=[])
                else:
                    owner.close.side_effect = RuntimeError("close failed")
                with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value), \
                        mock.patch("consumers.Session", return_value=owner):
                    summary = gate.execute_special_cases(bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}])
                self.assertFalse(summary["complete"])
                self.assertTrue(summary["errors"])
                self.assertEqual(self.replay(bundle, summary), summary)

    def test_input_drift_after_execution_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=[bundle, ValueError("pixels changed")]), \
                    mock.patch("consumers.Session") as factory:
                factory.return_value.scan.return_value = special_result()
                summary = gate.execute_special_cases(bundle, [{"target": "rust", "backend": "rust", "command": ["owner"]}])
            self.assertFalse(summary["complete"])
            self.assertIn("pixels changed", summary["errors"][0]["error"])

    def test_replay_rejects_forged_pass_missing_duplicate_and_changed_identity(self):
        changes = (
            lambda rows: rows[0]["result"].update(barcodes=[]),
            lambda rows: rows.clear(),
            lambda rows: rows.append(copy.deepcopy(rows[0])),
            lambda rows: rows[0].update(input={"raw_sha256": "0" * 64}),
        )
        for index, change in enumerate(changes):
            with self.subTest(change=index), tempfile.TemporaryDirectory() as directory:
                bundle = special_fixture(directory)
                summary, _, _ = self.execute(bundle)
                self.rewrite_rows(bundle, summary, change)
                with self.assertRaises(ValueError):
                    self.replay(bundle, summary)

    def test_replay_rejects_removed_marker_inventory_and_summary_flags(self):
        for field in ("marker", "datasets", "passed", "completed"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                bundle = special_fixture(directory)
                summary, _, _ = self.execute(bundle)
                summary.pop(field)
                with self.assertRaises((ValueError, KeyError)):
                    self.replay(bundle, summary)

    def test_scope_and_output_conflicts_fail(self):
        for names in ([], ["all", "DATA_MATRIX"], ["unknown"]):
            with self.assertRaises(ValueError):
                gate.select_types(names)
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            with mock.patch.object(gate, "_authenticate_bundle", side_effect=lambda value: value):
                with self.assertRaises(ValueError):
                    gate.execute_special_cases(bundle, [{"target": "same", "backend": "rust", "command": []}] * 2)
                with mock.patch("raw_protocol.supported_mask", return_value=1):
                    with self.assertRaises(ValueError):
                        gate.execute_special_cases(bundle, [{"target": "rust", "backend": "rust", "command": []}])
            with self.assertRaises(ValueError):
                gate._member(Path(directory), "../escape")
            link = Path(directory) / "special-cases/link"
            link.symlink_to(Path(directory))
            with self.assertRaises(ValueError):
                gate._member(Path(directory), "special-cases/link/file")

    def test_ctypes_has_no_invented_transport_watchdog(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            summary, _, factory = self.execute(bundle, deployments=[
                {"target": "ctypes", "backend": "ctypes", "command": None}])
            self.assertTrue(summary["passed"])
            factory.assert_called_once_with("ctypes", None, operation="scan")

    def test_unit_checker_does_not_import_generator_or_writer(self):
        import builtins
        original = builtins.__import__

        def guarded(name, *args, **kwargs):
            if name.startswith(("barry_testdata", "PIL", "zint")):
                raise AssertionError("functional checker started an image writer")
            return original(name, *args, **kwargs)

        case = {"control": {"symbology": 11, "text": "9751220", "payloadHex": "39373531323230"},
                "required_metadata": {"data_matrix_info": {"rows": 12, "columns": 12, "corrected_codewords": 0}}}
        with mock.patch("builtins.__import__", side_effect=guarded):
            gate.check_special_result(special_result(), case, "scan")
            active = gate.select_types()
            self.assertEqual(len(active), 13)
            self.assertEqual(active[-7:], ["AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE", "EAN_UPC", "ITF", "HAN_XIN"])
            # An explicit historical selection never acquires the new case on replay.
            self.assertEqual(gate.select_types(active[:-1]), active[:-1])

    def test_strict_json_rejects_nonfinite_duplicate_and_malformed_values(self):
        for text in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}', '{"a":1e999}', '{'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                gate._loads(text)

    def test_replay_rejects_changed_source_inventory_even_with_rehashed_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = special_fixture(directory)
            summary, _, _ = self.execute(bundle)
            changed = copy.deepcopy(bundle["datasets"][0])
            changed["manifest_sha256"] = "b" * 64
            with mock.patch.object(gate, "_dataset", return_value=(changed, bundle["cases"])):
                with self.assertRaises(ValueError):
                    gate.authenticate_special_cases(summary, output_root=directory,
                                                    expected_types=["DATA_MATRIX"], expected_calls=[("rust", "scan")])


if __name__ == "__main__":
    unittest.main()
