# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Deterministic byte/geometry gate and real-owner protocol regressions."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import generated_decoding_quality as quality
from raw_protocol import (OPTIONS_CONTRACT_VERSION, PROTOCOL_VERSION, request_options, supported_mask,
                          validate_data_matrix_info)


def quad(x=0, width=100):
    return [x, 0, x + width, 0, x + width, 100, x, 100]


def dm_record(payload=b"\x00\xff\x1d  ", *, text="", has_text=False, corners=None):
    return {"text": text, "symbology": "DATA_MATRIX", "left": 0, "top": 0,
            "right": 100, "bottom": 100, "corners": quad() if corners is None else corners,
            "votes": 1, "scanlines": 0, "fit_error": .125, "qr_info": None,
            "data_matrix_info": {"payload_bytes": list(payload), "has_text": has_text,
                                 "rows": 12, "columns": 26, "eci": -1, "gs1": False,
                                 "corrected_codewords": 2, "macro": 0,
                                 "sequence_index": -1, "sequence_count": 0,
                                 "sequence_file_id": -1, "reader_programming": False,
                                 "fnc1_position": 0, "application_indicator": -1}}


def truth(payload=b"\x00\xff\x1d  ", *, corners=None):
    return {"symbology": "DATA_MATRIX", "value": None,
            "payload_bytes_hex": payload.hex(), "corners": quad() if corners is None else corners}


class DataMatrixGradingTests(unittest.TestCase):
    def grade(self, *, references=None, barcodes=None, elapsed=500., outer=500.,
              complete=True, reason="complete", error=None):
        return quality.grade_datamatrix_result(
            [truth()] if references is None else references,
            [dm_record()] if barcodes is None else barcodes,
            elapsed, outer, complete, reason, error=error)

    def test_binary_and_empty_payloads_are_not_dropped_or_repaired(self):
        for payload in (b"", b"\x00", b"\xff\x80\x00\x1d  ", b" exact \x00 "):
            with self.subTest(payload=payload):
                row = self.grade(references=[truth(payload)], barcodes=[dm_record(payload)])
                self.assertTrue(row["success"], row)
                self.assertEqual(row["barcodes"][0]["data_matrix_info"]["payload_bytes"], list(payload))
                replay = json.loads(json.dumps(row, allow_nan=False))
                self.assertEqual(self.grade(references=[truth(payload)], barcodes=replay["barcodes"]), row)
        self.assertEqual(self.grade(barcodes=[dm_record(b"\x00\xff\x1d ")])["status"], "payload_mismatch")
        self.assertTrue(self.grade(barcodes=[dm_record(text="\x00\u00ff\x1d  ", has_text=True)])["success"])

    def test_exact_symbology_and_multiplicity_not_text_equivalence(self):
        self.assertEqual(self.grade(barcodes=[dm_record(), dm_record()])["status"], "payload_mismatch")
        wrong = dm_record()
        wrong.update(symbology="CODE_128", data_matrix_info=None)
        self.assertEqual(self.grade(barcodes=[wrong])["status"], "payload_mismatch")
        other = dm_record(b"wrong", text="", has_text=False)
        self.assertEqual(self.grade(barcodes=[other])["status"], "payload_mismatch")
        refs = [truth(), truth()]
        self.assertTrue(self.grade(references=refs, barcodes=[dm_record(), dm_record()])["success"])
        self.assertFalse(self.grade(references=refs)["success"])

    def test_maximum_cardinality_matching_avoids_greedy_loss(self):
        refs = [truth(corners=quad(10)), truth(corners=quad(20))]
        predictions = [dm_record(corners=quad(10)), dm_record(corners=quad(0))]
        row = self.grade(references=refs, barcodes=predictions)
        self.assertTrue(row["success"], row)
        self.assertEqual({(pair["prediction"], pair["truth"]) for pair in row["matches"]}, {(0, 1), (1, 0)})
        self.assertEqual(row["reference_geometry_coverage"], 1.)

    def test_polygon_iou_inclusive_boundary_and_full_body_not_bounds(self):
        self.assertTrue(self.grade(barcodes=[dm_record(corners=quad(width=80))])["success"])
        self.assertEqual(self.grade(barcodes=[dm_record(corners=quad(width=79.9))])["status"], "geometry_mismatch")
        # Unchanged AABB fields cannot rescue a shifted supplied body polygon.
        row = self.grade(barcodes=[dm_record(corners=quad(50))])
        self.assertTrue(row["payload_success"])
        self.assertFalse(row["geometry_success"])
        self.assertEqual(row["unverified_decoded_indices"], [0])

    def test_both_inclusive_clocks_and_deadline_are_strict(self):
        self.assertTrue(self.grade()["success"])
        for kwargs in ({"elapsed": 500.001}, {"outer": 500.001}):
            self.assertEqual(self.grade(**kwargs)["status"], "over_budget")
        row = self.grade(complete=False, reason="deadline")
        self.assertEqual(row["status"], "deadline")
        self.assertTrue(row["deadline_partial_joint"])
        self.assertFalse(row["success"])
        self.assertTrue(self.grade(complete=False, reason="region_limit")["success"])
        for kwargs in ({"elapsed": float("nan")}, {"outer": True},
                       {"complete": False}, {"reason": "invented"}):
            self.assertTrue(self.grade(**kwargs)["protocol_error"])
        failure = self.grade(barcodes=[], elapsed=None, outer=None, complete=None,
                             reason=None, error="owned image failure")
        self.assertEqual(failure["status"], "error")
        self.assertFalse(failure["protocol_error"])

    def test_lossy_or_missing_bytes_and_metadata_fail_closed(self):
        mutations = ({"payload_bytes": [256]}, {"payload_bytes": [True]},
                     {"payload_bytes": "00ff"}, {"payload_bytes": [0] * 4097},
                     {"has_text": 0}, {"rows": 9}, {"macro": 1}, {"gs1": True},
                     {"sequence_count": 3}, {"fnc1_position": 2})
        for mutation in mutations:
            record = dm_record()
            record["data_matrix_info"].update(mutation)
            with self.subTest(mutation=mutation):
                self.assertTrue(self.grade(barcodes=[record])["protocol_error"])
        for info in (None, {}, {"payload_bytes": [0, 255]}):
            record = dm_record()
            record["data_matrix_info"] = info
            self.assertTrue(self.grade(barcodes=[record])["protocol_error"])
        record = dm_record(text="guessed Latin-1", has_text=False)
        self.assertTrue(self.grade(barcodes=[record])["protocol_error"])

    def test_complete_control_metadata_remains_lossless(self):
        record = dm_record()
        record["data_matrix_info"].update(eci=26, macro=6, sequence_index=1,
                                          sequence_count=3, sequence_file_id=123,
                                          reader_programming=True, fnc1_position=2,
                                          application_indicator=66)
        validate_data_matrix_info(record)
        self.assertEqual(self.grade(barcodes=[record])["barcodes"][0], record)
        record["data_matrix_info"].update(gs1=True, fnc1_position=1, application_indicator=-1)
        validate_data_matrix_info(record)

    def test_industry_indicator_preserves_original_codeword_not_ascii_guess(self):
        record = dm_record()
        record["data_matrix_info"]["fnc1_position"] = 2
        for indicator in (66, 91, 98, 123, 130, 229):
            record["data_matrix_info"]["application_indicator"] = indicator
            validate_data_matrix_info(record)
            self.assertEqual(self.grade(barcodes=[record])["barcodes"][0]
                             ["data_matrix_info"]["application_indicator"], indicator)
        for indicator in (-1, 0, 65, 92, 97, 124, 129, 230, 255):
            record["data_matrix_info"]["application_indicator"] = indicator
            with self.subTest(indicator=indicator):
                with self.assertRaises(ValueError):
                    validate_data_matrix_info(record)

    def test_outcome_and_summary_keep_fixed_denominator_and_failed_identities(self):
        case = {"symbology": "DATA_MATRIX", "expected": [0, 255, 29, 32, 32],
                "truth": truth(), "image_id": "DATA_MATRIX/000000.png", "index": 0}
        record = {"barcodes": [dm_record()], "elapsed_ms": 500., "outer_elapsed_ms": 500.,
                  "complete": True, "stop_reason": "complete", "transport_wall_ms": 900.}
        outcome = quality._outcome(case, record)
        self.assertTrue(outcome["success"])
        self.assertEqual(outcome["transport_wall_ms"], 900.)
        rows = [{"symbology": "DATA_MATRIX", "index": i,
                 "status": "success" if i < 899 else "no_decode"} for i in range(1000)]
        self.assertFalse(quality._summarize(rows, ("DATA_MATRIX",), 1000, Path("/owned"))["DATA_MATRIX"]["passed"])
        rows[899]["status"] = "success"
        self.assertTrue(quality._summarize(rows, ("DATA_MATRIX",), 1000, Path("/owned"))["DATA_MATRIX"]["passed"])
        rows[-1]["index"] = 0
        self.assertFalse(quality._summarize(rows, ("DATA_MATRIX",), 1000, Path("/owned"))["DATA_MATRIX"]["passed"])


class FrozenDataMatrixSelectionTests(unittest.TestCase):
    def test_missing_frozen_cohort_cannot_generate_or_recover_an_easier_one(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises((OSError, ValueError)):
                quality.ensure_dataset("DATA_MATRIX", 1000, cache_root=root)
            self.assertEqual(list(root.iterdir()), [])
            with self.assertRaises(ValueError):
                quality.ensure_dataset("DATA_MATRIX", 200, cache_root=root)
            self.assertEqual(list(root.iterdir()), [])

    def test_missing_matrix_input_fails_before_authentication_or_output(self):
        import decoding_qualification as qualification
        from isolated_worker import IsolatedWorker
        self.assertEqual(quality.measurement_count(("DATA_MATRIX",)), 1000)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(qualification, "authentication", side_effect=AssertionError("no authentication")), \
                    patch.object(IsolatedWorker, "__init__", side_effect=AssertionError("no owner")), \
                    self.assertRaises((OSError, ValueError)):
                quality.run_quality(("DATA_MATRIX",), output_root=root / "reports", cache_root=root / "cache",
                    build_proof=root / "missing-build.json", consumer_commands=root / "missing-commands.json")
            self.assertEqual(list(root.iterdir()), [])

    def test_wrong_count_or_mixed_selector_fails_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for selectors, count in ((("DATA_MATRIX",), 200), (("QR_CODE", "DATA_MATRIX"), None),
                                     (("EAN_8", "DATA_MATRIX"), None), (("all", "DATA_MATRIX"), None)):
                with self.assertRaises(ValueError):
                    quality.run_quality(selectors, count=count, output_root=root / "output")
            self.assertEqual(list(root.iterdir()), [])

# Distinct nondefault words expose dropped values and field-order mistakes.
_SUBTYPE_WORDS = {"ean_upc_subtypes": 5, "supplement_policy": 2,
                  "itf_subtypes": 3, "itf_min_length": 6, "itf_max_length": 18,
                  "qr_subtypes": 4, "pdf417_subtypes": 1, "databar_subtypes": 65,
                  "databar_read_linked_component": 0}


def _expected_request(mask):
    return {"protocol_version": PROTOCOL_VERSION, "options_contract": OPTIONS_CONTRACT_VERSION,
            "budget_ms": 500, "enabled_mask": mask, **_SUBTYPE_WORDS, "max_regions": 32}


class BinaryChildSession:
    """Independent protocol fixture: no expected identities enter its scan call."""
    def __init__(self, target):
        self.ready_info = {
            "ready": True, "operation": "scan", "protocol_version": PROTOCOL_VERSION,
            "options_contract": OPTIONS_CONTRACT_VERSION,
            "supported_symbologies": supported_mask(target),
            "execution": {"available_cpus": 4, "participant_limit": 2, "pool_helpers": 3,
                          "participants_used": 0, "peak_participants": 0}}
        self.calls = 0

    def scan(self, data, width, height, stride, *, budget_ms, max_regions, symbology_mask,
             ean_upc_subtypes, supplement_policy, itf_subtypes, itf_min_length, itf_max_length,
             qr_subtypes, pdf417_subtypes, databar_subtypes, databar_read_linked_component):
        from barry import DataMatrixInfo, DecodedBarcode, DecodingResult, ExecutionInfo
        from consumers import Session
        options = request_options(
            budget_ms, symbology_mask, ean_upc_subtypes, supplement_policy, max_regions,
            itf_subtypes=itf_subtypes, itf_min_length=itf_min_length, itf_max_length=itf_max_length,
            qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
            databar_read_linked_component=databar_read_linked_component)
        if (width, height, stride) != (4, 4, 4) or options != _expected_request(
                self.ready_info["supported_symbologies"]):
            raise ValueError("unexpected public call options")
        if data != b"\xff" * 16:
            raise ValueError("unexpected anonymous input pixels")
        self.calls += 1
        raw = dm_record()["data_matrix_info"]
        raw.update(payload_bytes=bytes(raw["payload_bytes"]), eci=26, macro=6,
                   sequence_index=1, sequence_count=3, sequence_file_id=123,
                   reader_programming=True, fnc1_position=2, application_indicator=66)
        info = DataMatrixInfo(**raw)
        barcode = DecodedBarcode("", "DATA_MATRIX", 0, 0, 4, 4,
                                 tuple([0., 0., 4., 0., 4., 4., 0., 4.]), 1, 0, .125,
                                 data_matrix_info=info)
        execution = ExecutionInfo(**{**self.ready_info["execution"],
                                     "participants_used": 2, "peak_participants": 2})
        result = DecodingResult((barcode,), True, "complete", float(self.calls), .25, execution)
        return Session._result(result, float(self.calls) + 1., options)

    def close(self):
        pass


class DataMatrixOwnerProtocolTests(unittest.TestCase):
    def test_json_line_consumer_keeps_counted_bytes_and_complete_metadata(self):
        from raw_protocol import ProcessConsumer, manifest_entry
        barcode = {**dm_record(), "pdf417_info": None, "aztec_info": None, "maxicode_info": None,
                   "data_bar_info": None, "dotcode_info": None, "han_xin_info": None,
                   "ean_upc_info": None, "itf_info": None}
        ready = BinaryChildSession("rust").ready_info
        mask = ready["supported_symbologies"]
        execution = {**ready["execution"], "participants_used": 2, "peak_participants": 2}
        response = {"barcodes": [barcode], "complete": True, "stop_reason": "complete",
                    "elapsed_ms": 500., "outer_elapsed_ms": 500., "localization_ms": 0.,
                    "execution": execution}
        fields = ("budget_ms", "enabled_mask", *_SUBTYPE_WORDS, "max_regions")
        expected = _expected_request(mask)
        code = ("import json,sys\n"
                "from pathlib import Path\n"
                f"print({json.dumps(ready)!r},flush=True)\n"
                "for line in sys.stdin:\n"
                "    fields = line.rstrip('\\n').split('\\t')\n"
                "    assert len(fields) == 16\n"
                "    assert list(map(int, fields[:3])) == [4, 4, 4]\n"
                f"    options = dict(zip({fields!r}, map(int, fields[3:15]), strict=True))\n"
                f"    options.update(protocol_version={PROTOCOL_VERSION}, options_contract={OPTIONS_CONTRACT_VERSION})\n"
                f"    assert options == {expected!r}\n"
                "    assert Path(fields[15]).read_bytes() == b'\\xff' * 16\n"
                f"    response = json.loads({json.dumps(response)!r})\n"
                "    response['request_options'] = options\n"
                "    print(json.dumps(response),flush=True)\n")
        with tempfile.TemporaryDirectory() as temporary:
            entry = manifest_entry("anonymous", b"\xff" * 16, 4, 4, 4, Path(temporary))
            consumer = ProcessConsumer([sys.executable, "-u", "-c", code, "--ready"],
                                       initialization_timeout=3, request_timeout=1, target="rust")
            try:
                self.assertEqual(consumer.ready_info, ready)
                received = consumer.scan(entry, budget_ms=500, max_regions=32, symbology_mask=mask,
                                         **_SUBTYPE_WORDS)
                self.assertEqual(received["execution"], execution)
                self.assertEqual(received["request_options"], expected)
                self.assertEqual(received["barcodes"], [barcode])
                validate_data_matrix_info(received["barcodes"][0])
                self.assertEqual(bytes(received["barcodes"][0]["data_matrix_info"]["payload_bytes"]),
                                 b"\x00\xff\x1d  ")
            finally:
                consumer.close()
            self.assertEqual(consumer.process.returncode, 0)

    def test_two_persistent_spawned_owners_keep_bytes_controls_and_acknowledged_reaping(self):
        from PIL import Image
        from isolated_worker import IsolatedWorker
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "anonymous.png"
            with Image.new("L", (4, 4), 255) as image:
                image.save(path)
            mask = supported_mask("rust")
            packet = {"filename": path.name, "sha512": hashlib.sha512(path.read_bytes()).hexdigest(),
                      "budget_ms": 500, "max_regions": 32, "symbology_mask": mask, **_SUBTYPE_WORDS}
            workers = []
            try:
                workers = [IsolatedWorker("rust", root, factory=BinaryChildSession,
                                          require_shutdown_ack=True) for _ in range(2)]
                with ThreadPoolExecutor(max_workers=2) as executor:
                    for ready in [executor.submit(worker.wait_ready, 60) for worker in workers]:
                        ready.result()
                    identities = [worker.process.pid for worker in workers]
                    self.assertEqual(len(set(identities)), 2)
                    for call in (1, 2):
                        futures = [executor.submit(worker.scan, deepcopy(packet), 5) for worker in workers]
                        for worker, future in zip(workers, futures):
                            record = future.result()
                            self.assertNotIn("error", record, record)
                            self.assertEqual(record["owner_pid"], worker.process.pid)
                            self.assertEqual(record["elapsed_ms"], float(call))
                            self.assertEqual(record["outer_elapsed_ms"], float(call + 1))
                            self.assertEqual(record["request_options"], _expected_request(mask))
                            self.assertEqual(record["execution"],
                                             {**worker.ready_info["execution"],
                                              "participants_used": 2, "peak_participants": 2})
                            barcode = json.loads(json.dumps(record, allow_nan=False))["barcodes"][0]
                            self.assertIsNone(barcode["aztec_info"])
                            self.assertIsNone(barcode["maxicode_info"])
                            self.assertIsNone(barcode["data_bar_info"])
                            self.assertIsNone(barcode["dotcode_info"])
                            validate_data_matrix_info(barcode)
                            info = barcode["data_matrix_info"]
                            self.assertEqual(bytes(info["payload_bytes"]), b"\x00\xff\x1d  ")
                            self.assertFalse(info["has_text"])
                            self.assertEqual(barcode["text"], "")
                            self.assertEqual((info["eci"], info["macro"], info["sequence_index"],
                                              info["sequence_count"], info["sequence_file_id"],
                                              info["reader_programming"], info["fnc1_position"],
                                              info["application_indicator"]), (26, 6, 1, 3, 123, True, 2, 66))
                        self.assertEqual([worker.process.pid for worker in workers], identities)
            finally:
                for worker in workers:
                    worker.close()
            cleanup = [{"shutdown_acknowledged": worker.shutdown_acknowledged,
                        "shutdown_error": worker.shutdown_error,
                        "reaped": not worker.process.is_alive(), "exitcode": worker.process.exitcode}
                       for worker in workers]
            self.assertTrue(quality._cleanup_ok(cleanup), cleanup)


if __name__ == "__main__":
    unittest.main()
