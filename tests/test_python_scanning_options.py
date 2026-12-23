# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Caller-controlled Python options, original clocks and independent ABI16 metadata."""
import ctypes as c
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError
import io
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


import barry
from barry.errors import BackendError, BackendResponseError, OwnerError, RequestError, RequestTypeError
from barry.native import BackendInfo, NativeScanner, _ExecutionInfo, _execution_info, inspect_backend
from barry.results import result_to_dict


def store(pointer, kind, value):
    c.cast(pointer, c.POINTER(kind)).contents.value = value


class PythonOptionsTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.status = 0
        self.execution = _ExecutionInfo(8, 2, 7, 2, 2)
        self.library = SimpleNamespace(
            barry_scanner_new=Mock(return_value=123), barry_scanner_free=Mock(),
            barry_clock_now=Mock(return_value=100.0),
            barry_scanner_execution_info=Mock(side_effect=self.query_execution))
        for name in ("scan", "find_regions", "decode_regions"):
            setattr(self.library, f"barry_{name}_gray", Mock(side_effect=self.process(name)))
        self.info = BackendInfo(Path("not-loaded").resolve(), "test", 16, 6, 0xfee70)
        self.scanner = self.open_scanner()

    def open_scanner(self):
        with (patch("barry.native._load_library", return_value=(self.library, self.info)),
              patch("barry.native.time.perf_counter", return_value=9.)):
            return NativeScanner("not-loaded", max_participants=2)

    def tearDown(self):
        self.scanner.close()

    def query_execution(self, handle, output):
        c.memmove(output, c.byref(self.execution), c.sizeof(self.execution))
        return 0

    def test_constructor_rejects_nonrepresentable_participants_before_loading(self):
        for invalid in (True, False, -1, 1.0, 1 << 32):
            with patch("barry.native._load_library") as load:
                with self.assertRaises(RequestError) as caught:
                    NativeScanner("not-loaded", max_participants=invalid)
                self.assertEqual((caught.exception.code, caught.exception.field),
                                 ("invalid_field", "max_participants"))
                load.assert_not_called()

    def test_constructor_failure_reports_selected_deployment(self):
        self.library.barry_scanner_new.return_value = None
        with self.assertRaises(BackendError) as caught:
            self.open_scanner()
        self.assertEqual((caught.exception.code, caught.exception.path, caught.exception.platform_key),
                         ("initialization_failed", self.info.path, self.info.platform_key))
        self.library.barry_scanner_free.assert_not_called()

    def process(self, operation):
        def invoke(*arguments):
            self.calls.append((operation, arguments))
            if operation == "find_regions":
                count, complete, stop, elapsed, execution = arguments[-5:]
            else:
                count, complete, stop, elapsed, localization, execution = arguments[-6:]
                store(localization, c.c_double, 0.)
            store(count, c.c_size_t, 0)
            store(complete, c.c_uint8, 1)
            store(stop, c.c_uint32, 0)
            store(elapsed, c.c_double, 0.)
            c.memmove(execution, c.byref(self.execution), c.sizeof(self.execution))
            return self.status
        return invoke

    def operation(self, name, **options):
        args = (b"\xff", 1, 1, 1)
        if name == "decode_regions":
            args += ([],)
        return getattr(self.scanner, f"{name}_gray")(*args, **options)

    def options(self):
        operation, args = self.calls[-1]
        offset = 8 if operation == "decode_regions" else 6
        return args[offset:offset + 3]

    def test_budget_boundaries_and_invalid_call_reuse(self):
        class IntSubclass(int):
            pass
        for name in ("scan", "find_regions", "decode_regions"):
            for invalid in (True, False, 0, -1, 1.0, IntSubclass(1), 1 << 64):
                with self.subTest(operation=name, budget=invalid):
                    before = len(self.calls)
                    with self.assertRaises(RequestError) as caught:
                        self.operation(name, budget_ms=invalid)
                    self.assertEqual((caught.exception.operation, caught.exception.code, caught.exception.field),
                                     (f"{name}_gray", "invalid_field", "budget_ms"))
                    self.assertEqual(len(self.calls), before)
            for value in (1, 5000, (1 << 64) - 1, None):
                self.operation(name, budget_ms=value)
                self.assertEqual(self.options()[0], 0 if value is None else value)
            self.assertEqual(self.scanner._handle, 123)

    def test_structured_selection_passes_ten_words_even_for_inactive_families(self):
        selection, retail, itf = barry.SymbologySelection, barry.EanUpcOptions, barry.ItfOptions
        self.assertEqual(self.scanner.supported_symbologies, frozenset(barry.SUPPORTED_SYMBOLOGIES))
        with self.assertRaises(AttributeError):
            self.scanner.supported_symbologies = frozenset()
        for operation in ("scan", "find_regions", "decode_regions"):
            cases = (
                (None, (0xfee70, 0xf, 0, 7, 0, -1, 7, 3, 127, 1)),
                (selection((), databar_read_linked_component=False), (0, 0xf, 0, 7, 0, -1, 7, 3, 127, 0)),
                (selection(("QR_CODE", "EAN_UPC", "QR_CODE")), (0x20200, 0xf, 0, 7, 0, -1, 7, 3, 127, 1)),
                (selection(("QR_CODE", "PDF417", "GS1_DATABAR"), qr_subtypes=("MICRO_QR",),
                           pdf417_subtypes=("MICROPDF417",), databar_subtypes=("LIMITED", "TRUNCATED")),
                 (0x8a00, 0xf, 0, 7, 0, -1, 4, 2, 18, 1)),
                (selection(("AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE"), databar_read_linked_component=False),
                 (0x1e000, 0xf, 0, 7, 0, -1, 7, 3, 127, 0)),
                (selection((name for name in ["DATA_MATRIX"]), retail((), "REQUIRE_5"), itf((), None, 0),
                           qr_subtypes=(), pdf417_subtypes=("STANDARD",), databar_subtypes=()),
                 (0x400, 0, 3, 0, 0, 0, 0, 1, 0, 1)),
                (selection(("EAN_UPC",), retail(("UPC_A", "EAN_8"), "REQUIRE_2_OR_5")),
                 (0x20000, 6, 4, 7, 0, -1, 7, 3, 127, 1)),
                (selection(("ITF",), itf=itf(("ITF_14", "IATA_2_OF_5"), 5, 17)),
                 (0x40000, 0xf, 0, 6, 5, 17, 7, 3, 127, 1)),
                (selection(("ITF",), itf=itf(("IATA_2_OF_5",), 81)),
                 (0x40000, 0xf, 0, 2, 81, -1, 7, 3, 127, 1)),
            )
            for value, expected in cases:
                self.operation(operation, symbologies=value)
                native = self.options()[1]
                self.assertEqual((native.enabled, native.ean_upc_subtypes, native.supplement_policy,
                                  native.itf_subtypes, native.itf_min_length, native.itf_max_length,
                                  native.qr_subtypes, native.pdf417_subtypes, native.databar_subtypes,
                                  native.databar_read_linked_component), expected)
            for invalid in (["QR_CODE"], "QR_CODE", {"enabled": []}, 7):
                before = len(self.calls)
                with self.assertRaisesRegex(ValueError, "symbolog"):
                    self.operation(operation, symbologies=invalid)
                self.assertEqual(len(self.calls), before)

    def test_nested_options_are_validated_even_without_retail(self):
        for name in ("EAN_13", "EAN_8", "UPC_A", "UPC_E", "bogus", 10):
            with self.assertRaisesRegex(ValueError, "unsupported symbology"):
                barry.SymbologySelection((name,))
        for values in (("EAN_UPC",), ("upc_a",), (3,), "EAN_8", None):
            with self.assertRaisesRegex(ValueError, "subtype"):
                barry.SymbologySelection((), barry.EanUpcOptions(subtypes=values))
        for policy in ("read_if_found", "REQUIRE_3", 1, None):
            with self.assertRaisesRegex(ValueError, "policy"):
                barry.SymbologySelection(("QR_CODE",), barry.EanUpcOptions(supplement=policy))
        with self.assertRaisesRegex(ValueError, "EanUpcOptions"):
            barry.SymbologySelection((), None)

    def test_itf_subtypes_and_bounds_are_validated_and_immutable_even_when_inactive(self):
        class IntSubclass(int):
            pass
        for name in ("ITF_14", 8, 9):
            with self.assertRaisesRegex(ValueError, "unsupported symbology"):
                barry.SymbologySelection((name,))
        for names in (("ITF",), "STANDARD", ("standard",), (True,), None):
            with self.assertRaisesRegex(ValueError, "ITF subtype"):
                barry.ItfOptions(subtypes=names)
        for name in ("min_length", "max_length"):
            for value in (True, False, -1, 1.0, "5", IntSubclass(2), 1 << 31):
                with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, "ITF"):
                    barry.SymbologySelection((), itf=barry.ItfOptions(**{name: value}))
        with self.assertRaisesRegex(ValueError, "at least the minimum"):
            barry.ItfOptions(min_length=5, max_length=4)
        with self.assertRaisesRegex(ValueError, "ItfOptions"):
            barry.SymbologySelection((), itf={"min_length": 5})
        names = ["ITF_14", "STANDARD", "ITF_14"]
        nested = barry.ItfOptions(names, max_length=(1 << 31) - 1)
        selected = barry.SymbologySelection(("QR_CODE",), itf=nested)
        names.clear()
        self.assertEqual(nested.subtypes, ("STANDARD", "ITF_14"))
        self.assertIsNone(nested.min_length)
        self.assertEqual(nested.max_length, 2147483647)
        self.assertNotEqual(selected, barry.SymbologySelection(selected.enabled))
        with self.assertRaises(FrozenInstanceError):
            nested.max_length = 0
        self.assertEqual(self.calls, [])

    def test_named_family_subtypes_are_immutable_and_canonical_without_the_family(self):
        with self.assertRaisesRegex(ValueError, "unsupported symbology"):
            barry.SymbologySelection(("MICROPDF417",))
        for field, names in (("qr_subtypes", barry.QR_SUBTYPES), ("pdf417_subtypes", barry.PDF417_SUBTYPES),
                             ("databar_subtypes", barry.DATABAR_SUBTYPES)):
            given = [names[-1], names[0], names[-1]]
            selection = barry.SymbologySelection((), **{field: given})
            given.clear()
            self.assertEqual(getattr(selection, field), (names[0], names[-1]))
            with self.assertRaises(FrozenInstanceError):
                setattr(selection, field, ())
            for value in (names[0], (names[0].lower(),), ("UNKNOWN",), (1,), None):
                with self.assertRaisesRegex(ValueError, "subtype"):
                    barry.SymbologySelection((), **{field: value})
        for value in (0, 1, 2, -1, None, "false"):
            with self.assertRaises(RequestError) as caught:
                barry.SymbologySelection((), databar_read_linked_component=value)
            self.assertEqual(caught.exception.field, "databar_read_linked_component")

    def test_cli_itf_flags_snapshot_explicit_zero_no_subtypes_and_independent_bounds(self):
        from barry.__main__ import main
        from PIL import Image
        image = Image.new("L", (1, 1), 255)
        self.addCleanup(image.close)
        barcode = barry.DecodedBarcode("00123", "ITF", 0, 0, 1, 1, (0., 0., 1., 0., 1., 1., 0., 1.),
                                        2, 2, .01, itf_info=barry.ItfInfo("IATA_2_OF_5"))
        cases = (
            (["--itf-min-length", "5", "--symbologies", "ITF", "--itf-subtypes", "IATA_2_OF_5"],
             barry.SymbologySelection(("ITF",), itf=barry.ItfOptions(("IATA_2_OF_5",), 5)), "scan_gray"),
            (["--find-regions", "--itf-subtypes", "--itf-max-length", "0"],
             barry.SymbologySelection(barry.SUPPORTED_SYMBOLOGIES, itf=barry.ItfOptions((), max_length=0)),
             "find_regions_gray"),
            (["--find-regions", "--qr-subtypes", "MICRO_QR", "--pdf417-subtypes", "MICROPDF417",
              "--databar-subtypes"],
             barry.SymbologySelection(barry.SUPPORTED_SYMBOLOGIES, qr_subtypes=("MICRO_QR",),
                                     pdf417_subtypes=("MICROPDF417",), databar_subtypes=()),
             "find_regions_gray"),
            (["--no-databar-read-linked-component"],
             barry.SymbologySelection(barry.SUPPORTED_SYMBOLOGIES, databar_read_linked_component=False),
             "scan_gray"),
            (["--databar-read-linked-component", "--symbologies"],
             barry.SymbologySelection((), databar_read_linked_component=True), "scan_gray"),
            ([], None, "scan_gray"),
        )
        for flags, expected, name in cases:
            with (patch("barry.images.load_gray") as load, patch("barry.native.NativeScanner") as native,
                  redirect_stdout(io.StringIO()) as stdout):
                load.return_value.__enter__.return_value = image
                native.return_value.__enter__.return_value.backend_info = self.info
                operation = getattr(native.return_value.__enter__.return_value, name)
                operation.return_value = (barry.DecodingResult((barcode,), True, "complete", .1, .02)
                                          if name == "scan_gray" else barry.LocalizationResult((), True, "complete", .1))
                self.assertEqual(main(["unused.png", *flags]), 0)
                self.assertEqual(operation.call_args.kwargs["symbologies"], expected)
                document = json.loads(stdout.getvalue())
                self.assertEqual((document["transport"], document["options_contract"]), ("ctypes-abi16", 6))
                if name == "scan_gray":
                    row, = document["barcodes"]
                    self.assertEqual((row["symbology"], row["text"], row["itf_info"]),
                                     ("ITF", "00123", {"subtype": "IATA_2_OF_5"}))
                else:
                    self.assertNotIn("barcodes", document)
        with (patch("barry.images.load_gray") as load, redirect_stderr(io.StringIO()) as stderr,
              self.assertRaises(SystemExit) as error):
            main(["unused.png", "--symbologies", "QR_CODE", "--itf-min-length", "5", "--itf-max-length", "4"])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("ITF maximum digits must be at least the minimum digits", stderr.getvalue())
        load.assert_not_called()

    def test_redirected_cli_round_trips_unicode_binary_and_stops(self):
        from barry.__main__ import main
        from PIL import Image

        text = "東京 Δ\0line\n\x1d"
        payload = text.encode("utf-8")
        info = barry.DataMatrixInfo(payload, True, 20, 20, 26, False, 0, 0, -1, 0, -1, False, 0, -1)
        record = barry.DecodedBarcode(text, "DATA_MATRIX", 0, 0, 20, 20,
                                      (0., 0., 20., 0., 20., 20., 0., 20.), 1, 0, 0., data_matrix_info=info)
        binary = barry.DataMatrixInfo(b"\0\xff", False, 10, 10, -1, False, 0, 0, -1, 0, -1, False, 0, -1)
        opaque = barry.DecodedBarcode("", "DATA_MATRIX", 20, 0, 30, 10,
                                      (20., 0., 30., 0., 30., 10., 20., 10.), 1, 0, 0., data_matrix_info=binary)
        with (patch("barry.images.load_gray") as load, patch("barry.native.NativeScanner") as native):
            scanner = native.return_value.__enter__.return_value
            scanner.backend_info = self.info
            for encoding in ("cp1252", "utf-8"):
                for records, stop in (((record, opaque), "deadline"), ((), "complete"), ((), "deadline")):
                    with (self.subTest(encoding=encoding, stop=stop, records=len(records)),
                          io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict") as output,
                          redirect_stdout(output)):
                        load.return_value.__enter__.return_value = Image.new("L", (30, 20))
                        scanner.scan_gray.return_value = barry.DecodingResult(records, stop == "complete", stop, .1, .02)
                        self.assertEqual(main(["input.png"]), 0)
                        doc = json.loads(output.buffer.getvalue().decode("ascii"))
                        self.assertEqual((doc["complete"], doc["stop_reason"]), (stop == "complete", stop))
                        if records:
                            item, raw = doc["barcodes"]
                            self.assertEqual(item["text"], text)
                            self.assertEqual(bytes(item["data_matrix_info"]["payload_bytes"]), payload)
                            self.assertFalse(raw["data_matrix_info"]["has_text"])
                            self.assertEqual(raw["data_matrix_info"]["payload_bytes"], [0, 255])
                        else:
                            self.assertEqual(doc["barcodes"], [])

    def test_cli_reports_a_broken_output_pipe(self):
        from barry.__main__ import main
        from PIL import Image

        reader, writer = os.pipe()
        os.close(reader)
        with (os.fdopen(writer, "wb", buffering=0) as pipe, io.TextIOWrapper(pipe, encoding="cp1252") as stream,
              redirect_stdout(stream), redirect_stderr(io.StringIO()) as errors,
              patch("barry.images.load_gray") as load, patch("barry.native.NativeScanner") as native):
            load.return_value.__enter__.return_value = Image.new("L", (1, 1))
            scanner = native.return_value.__enter__.return_value
            scanner.backend_info = self.info
            scanner.scan_gray.return_value = barry.DecodingResult((), True, "complete", .1, .02)
            self.assertEqual(main(["input.png"]), 1)
            self.assertIn("barry:", errors.getvalue())

    def test_empty_selection_still_validates_image_and_supplied_geometry(self):
        with self.assertRaisesRegex(ValueError, "image buffer too small"):
            self.scanner.scan_gray(b"", 1, 1, 1, symbologies=barry.SymbologySelection(()))
        with self.assertRaisesRegex(ValueError, "decoding region"):
            self.scanner.decode_regions_gray(b"\xff", 1, 1, 1, [object()], symbologies=barry.SymbologySelection(()))
        self.assertEqual(self.calls, [])

    def test_expired_python_entry_preserves_original_full_finite_budget(self):
        for operation in ("scan", "find_regions", "decode_regions"):
            with patch("barry.native.time.perf_counter", side_effect=[10., 10.2, 10.25]):
                result = self.operation(operation, budget_ms=50)
            budget, _, entry = self.options()
            self.assertEqual(budget, 50)
            self.assertAlmostEqual(entry, 99.8)
            self.assertFalse(result.complete)
            self.assertEqual(result.stop_reason, "deadline")
            self.assertAlmostEqual(result.elapsed_ms, 250.)
            self.assertEqual(result.execution.participant_limit, 2)

    def test_submitted_clock_includes_queue_age_for_all_operations(self):
        for operation in ("scan", "find_regions", "decode_regions"):
            for budget in (None, 50):
                with (self.subTest(operation=operation, budget=budget),
                      patch("barry.native.time.perf_counter", side_effect=[10., 10.125, 10.25])):
                    result = self.operation(operation, submitted_at=9.5, budget_ms=budget)
                passed_budget, _, entry = self.options()
                self.assertEqual(passed_budget, 0 if budget is None else budget)
                self.assertEqual(entry, 99.375)
                self.assertEqual(result.elapsed_ms, 750.)
                self.assertEqual(result.stop_reason, "complete" if budget is None else "deadline")

    def test_invalid_submission_never_restarts_a_budget_or_reaches_native(self):
        for operation in ("scan", "find_regions", "decode_regions"):
            with patch("barry.native.time.perf_counter", return_value=10.):
                for invalid in (8.99, 10.01, float("nan"), float("inf"), -float("inf"), True, "9.5"):
                    before = len(self.calls)
                    with self.subTest(operation=operation, value=invalid), self.assertRaises(RequestError) as caught:
                        self.operation(operation, submitted_at=invalid)
                    self.assertEqual((caught.exception.code, caught.exception.field, caught.exception.operation),
                                     ("invalid_field", "submitted_at", f"{operation}_gray"))
                    self.assertEqual(len(self.calls), before)
                for allowed in (9., 10.):
                    self.assertTrue(self.operation(operation, submitted_at=allowed).complete)

    def test_wrong_data_type_rejected_before_touching_length_even_if_budget_expired(self):
        class NotPixels:
            def __len__(self):
                raise AssertionError("wrong-type frame inspected")

        for name in ("scan", "find_regions", "decode_regions"):
            operation = f"{name}_gray"
            args = (NotPixels(), 1, 1, 1) + (([],) if name == "decode_regions" else ())
            with (patch("barry.native.time.perf_counter", return_value=10.),
                  self.assertRaises(RequestTypeError) as caught):
                getattr(self.scanner, operation)(*args, submitted_at=9., budget_ms=1)
            self.assertEqual((caught.exception.operation, caught.exception.code, caught.exception.field,
                              caught.exception.expected), (operation, "invalid_field", "data", "bytes"))
        self.assertEqual(self.calls, [])

    def test_borrowed_bytes_subclass_length_cannot_extend_native_storage(self):
        class Pixels(bytes):
            def __len__(self):
                raise AssertionError("virtual length is not the buffer extent")

        for name in ("scan", "find_regions", "decode_regions"):
            operation = getattr(self.scanner, f"{name}_gray")
            tail = ([],) if name == "decode_regions" else ()
            data = Pixels(b"\x80")
            with self.assertRaises(RequestError) as caught:
                operation(data, 2, 1, 2, *tail)
            self.assertEqual(caught.exception.field, "data")
            operation(data, 1, 1, 1, *tail)
            self.assertEqual(self.calls[-1][1][2], 1)

    def test_owned_final_copy_time_is_included_without_inventing_unlimited_deadline(self):
        for budget in (100, None):
            clock = [10.]
            def copy(record):
                value = _execution_info(record)
                clock[0] += .2
                return value
            with patch("barry.native.time.perf_counter", side_effect=lambda: clock[0]), \
                 patch("barry.native._execution_info", side_effect=copy):
                result = self.operation("scan", budget_ms=budget)
            self.assertAlmostEqual(result.elapsed_ms, 200.)
            self.assertEqual(result.stop_reason, "complete" if budget is None else "deadline")

    def test_execution_metadata_is_owned_immutable_and_json_ready_after_reuse(self):
        first = self.operation("scan")
        self.execution.participants_used = self.execution.peak_participants = 1
        second = self.operation("find_regions")
        self.assertEqual(first.execution.participants_used, 2)
        self.assertEqual(second.execution.participants_used, 1)
        with self.assertRaises(FrozenInstanceError):
            first.execution.peak_participants = 0
        document = result_to_dict(first)
        self.assertEqual(document["execution"]["pool_helpers"], 7)
        document["execution"]["participants_used"] = 99
        self.assertEqual(first.execution.participants_used, 2)

    def test_request_status_does_not_close_or_poison(self):
        for status, code in ((1, "invalid_argument"), (4, "unsupported_selection")):
            self.status = status
            with self.assertRaises(RequestError) as caught:
                self.operation("scan")
            self.assertEqual((caught.exception.code, caught.exception.operation), (code, "scan_gray"))
            self.library.barry_scanner_free.assert_not_called()
            self.status = 0
            self.assertTrue(self.operation("scan").complete)

    def test_invalidated_owner_frees_once_and_remembers_reason(self):
        for name in ("scan", "find_regions", "decode_regions", "query"):
            with self.subTest(name=name):
                self.scanner.close()
                self.scanner = self.open_scanner()
                self.library.barry_scanner_free.reset_mock()
                self.status = 3
                self.library.barry_scanner_execution_info.side_effect = None
                self.library.barry_scanner_execution_info.return_value = 3
                with self.assertRaises(OwnerError) as caught:
                    if name == "query":
                        _ = self.scanner.execution_info
                    else:
                        self.operation(name)
                self.assertEqual(caught.exception.operation, "execution_info" if name == "query" else f"{name}_gray")
                self.assertEqual(caught.exception.code, "invalidated")
                self.scanner.close()
                before = len(self.calls)
                for action in (lambda: self.scanner.execution_info, lambda: self.operation("scan")):
                    with self.assertRaises(OwnerError) as caught:
                        action()
                    self.assertEqual(caught.exception.code, "invalidated")
                self.assertEqual(before, len(self.calls))
                self.library.barry_scanner_free.assert_called_once_with(123)

    def test_intentional_close_retains_distinct_closed_reason(self):
        self.scanner.close()
        with self.assertRaises(OwnerError) as caught:
            self.operation("decode_regions")
        self.assertEqual((caught.exception.code, caught.exception.operation), ("closed", "decode_regions_gray"))

    def test_bad_native_status_capacity_clock_and_counts_never_rescan(self):
        for status in (2, 12):
            self.status = status
            self.library.barry_scan_gray.reset_mock()
            with self.assertRaises(BackendResponseError) as caught:
                self.operation("scan")
            self.assertEqual((caught.exception.code, caught.exception.operation), ("invalid_response", "scan_gray"))
            self.library.barry_scan_gray.assert_called_once()
        self.status = 0
        for count, elapsed, localization in ((2, 0., 0.), (0, float("nan"), 0.), (0, 2., 3.)):
            def bad_scan(*arguments):
                self.process("scan")(*arguments)
                store(arguments[-6], c.c_size_t, count)
                store(arguments[-3], c.c_double, elapsed)
                store(arguments[-2], c.c_double, localization)
                return 0
            self.library.barry_scan_gray.reset_mock()
            self.library.barry_scan_gray.side_effect = bad_scan
            with self.assertRaises(BackendResponseError) as caught:
                self.operation("scan", max_regions=1)
            self.assertEqual((caught.exception.code, caught.exception.operation), ("invalid_response", "scan_gray"))
            self.library.barry_scan_gray.assert_called_once()
        self.library.barry_clock_now.return_value = float("nan")
        with self.assertRaises(BackendResponseError) as caught:
            self.operation("find_regions")
        self.assertEqual(caught.exception.code, "invalid_response")
        self.library.barry_find_regions_gray.assert_not_called()

    def test_invalid_localization_geometry_and_execution_are_backend_faults(self):
        def malformed(*arguments):
            self.process("find_regions")(*arguments)
            # Publish one untouched (all coincident corners) region slot.
            store(arguments[-5], c.c_size_t, 1)
            return 0

        self.library.barry_find_regions_gray.side_effect = malformed
        with self.assertRaises(BackendResponseError) as caught:
            self.operation("find_regions")
        self.assertEqual((caught.exception.code, caught.exception.operation), ("invalid_response", "find_regions_gray"))
        self.library.barry_find_regions_gray.assert_called_once()
        self.execution.participant_limit = 0
        with self.assertRaises(BackendResponseError) as caught:
            _ = self.scanner.execution_info
        self.assertEqual((caught.exception.code, caught.exception.operation), ("invalid_response", "execution_info"))

    def test_selection_copies_inputs_and_identity_includes_subtypes(self):
        source = ["EAN_UPC", "QR_CODE"]
        subtypes = ["UPC_E", "EAN_13"]
        selection = barry.SymbologySelection(source, barry.EanUpcOptions(subtypes, "READ_IF_FOUND"))
        source.clear()
        subtypes.clear()
        self.assertEqual(selection.enabled, ("QR_CODE", "EAN_UPC"))
        self.assertEqual(selection.ean_upc.subtypes, ("EAN_13", "UPC_E"))
        self.assertNotEqual(selection, barry.SymbologySelection(selection.enabled))
        self.assertEqual(selection, barry.SymbologySelection(reversed(selection.enabled), selection.ean_upc))
        with self.assertRaises(FrozenInstanceError):
            selection.ean_upc.supplement = "IGNORE"


@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust",
                     "Actual ctypes surface requires BARRY_TEST_BACKEND=rust")
class ActualCallerControlledTests(unittest.TestCase):
    def test_inspection_cli_matches_real_owner_without_an_image(self):
        from barry.backend_info import main
        path = inspect_backend().path
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--library", str(path)]), 0)
        with NativeScanner(path, max_participants=1) as scanner:
            info = scanner.backend_info
            self.assertEqual(info, inspect_backend(path))
            self.assertEqual(json.loads(output.getvalue()), {
                "path": str(path.resolve()), "platform_key": info.platform_key, "abi_version": 16,
                "options_contract": 6, "capability_mask": 0xfee70})

    def test_capability_large_empty_unsupported_and_reuse(self):
        empty = barry.SymbologySelection(())
        with NativeScanner(max_participants=1) as scanner:
            for operation in (scanner.scan_gray, scanner.find_regions_gray):
                with self.assertRaises(ValueError):
                    operation(b"\xff", 1, 1, 1, symbologies=["EAN_13"])
                for budget in (5000, (1 << 64) - 1, None):
                    result = operation(b"\xff", 1, 1, 1, budget_ms=budget, symbologies=empty)
                    self.assertTrue(result.complete)
                    self.assertEqual(result.execution.participant_limit, 1)
                    self.assertLessEqual(result.execution.peak_participants, 1)
                    self.assertFalse(getattr(result, "barcodes", getattr(result, "regions", ())))
            supplied = scanner.decode_regions_gray(b"\xff", 1, 1, 1, [], symbologies=empty)
            self.assertTrue(supplied.complete)
            self.assertEqual(supplied.localization_ms, 0.)

    def test_actual_format_admission_canonical_identity_and_cache_reuse(self):
        from fixtures import render
        image, _ = render("9780201379624", 1.5, 17,
                          size=(281, 211), center=(140, 105))
        pixels = image.tobytes()
        with NativeScanner(max_participants=1) as scanner:
            selection = barry.SymbologySelection(("EAN_UPC", "ITF"), barry.EanUpcOptions(("EAN_13",)),
                                                barry.ItfOptions(max_length=0))
            first = scanner.scan_gray(pixels, 281, 211, 281, symbologies=selection)
            self.assertEqual([(b.symbology, b.text, b.ean_upc_info) for b in first.barcodes],
                             [("EAN_UPC", "9780201379624", barry.EanUpcInfo("EAN_13"))])
            for families in ((), ("ITF",), ("QR_CODE", "DATA_MATRIX")):
                result = scanner.scan_gray(pixels, 281, 211, 281, symbologies=barry.SymbologySelection(families))
                self.assertLessEqual({barcode.symbology for barcode in result.barcodes}, set(families))
            for retail in (barry.EanUpcOptions(("UPC_A",)), barry.EanUpcOptions((), "READ_IF_FOUND"),
                           barry.EanUpcOptions(("EAN_13",), "REQUIRE_2")):
                result = scanner.scan_gray(pixels, 281, 211, 281,
                                           symbologies=barry.SymbologySelection(("EAN_UPC",), retail))
                self.assertEqual(result.barcodes, ())
            again = scanner.scan_gray(pixels, 281, 211, 281, symbologies=selection)
            self.assertEqual(again.barcodes, first.barcodes)
            self.assertEqual(first.barcodes[0].text, "9780201379624")

    def test_actual_itf_by_value_bounds_on_scan_localize_and_supplied_decode(self):
        from barry_testdata._zint import encode

        modules, = encode(b"00123", symbology=4, expected_text="00123")
        scale, quiet, top, rows, bottom = 4, 64, 40, 96, 44
        body = bytes(0 if bit else 255 for bit in modules for _ in range(scale))
        width, height = len(body) + 2 * quiet, top + rows + bottom
        pixels = b"\xff" * (top * width) + (b"\xff" * quiet + body + b"\xff" * quiet) * rows
        pixels += b"\xff" * (bottom * width)
        image = pixels, width, height, width
        right = quiet + len(body)
        corners = (quiet, top, right, top, right, top + rows, quiet, top + rows)
        supplied = [barry.Region(quiet, top, right, top + rows, corners)]

        def select(minimum=None, maximum=None, subtypes=("IATA_2_OF_5",)):
            return barry.SymbologySelection(("ITF",), itf=barry.ItfOptions(subtypes, minimum, maximum))

        def assert_iata(result):
            barcode, = result.barcodes
            self.assertTrue(result.complete)
            self.assertEqual((barcode.symbology, barcode.text, barcode.itf_info),
                             ("ITF", "00123", barry.ItfInfo("IATA_2_OF_5")))
            self.assertTrue(2 <= barcode.votes <= barcode.scanlines <= 21)

        with NativeScanner(max_participants=1) as scanner:
            exact = select(5, 5)
            initial = scanner.scan_gray(*image, max_regions=7, symbologies=exact)
            assert_iata(initial)
            assert_iata(scanner.decode_regions_gray(*image, supplied, symbologies=exact))
            geometry = scanner.find_regions_gray(*image, max_regions=7, symbologies=exact)
            self.assertTrue(geometry.complete)
            self.assertTrue(geometry.regions)
            for rejected in (select(6), select(maximum=4), select(maximum=0), select(subtypes=("STANDARD",))):
                with self.subTest(rejected=rejected):
                    self.assertFalse(scanner.scan_gray(*image, max_regions=7, symbologies=rejected).barcodes)
                    self.assertFalse(scanner.decode_regions_gray(*image, supplied, symbologies=rejected).barcodes)
            self.assertEqual(scanner.find_regions_gray(*image, max_regions=7,
                                                       symbologies=select(maximum=0)).regions, geometry.regions)
            assert_iata(scanner.scan_gray(*image, max_regions=7, symbologies=select()))
        assert_iata(initial)


if __name__ == "__main__":
    unittest.main()
