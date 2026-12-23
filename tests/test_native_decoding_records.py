# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""ctypes validation plus selected real ABI16 interoperability witnesses."""
import ctypes
from dataclasses import FrozenInstanceError, replace
import json
import os
import shlex
import shutil
import subprocess
import time
import unittest
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry.native import (NativeScanner, _DataBarInfo, _DataBarPacketSpan, _DotCodeECI, _DotCodeInfo,
                          _EanUpcInfo, _ExecutionInfo, _HanXinECI, _HanXinInfo, _ItfInfo, _QRInfo, _Record, _SymbologySelection,
                          _load_library, _native_selection, inspect_backend, platform_key)
from barry.errors import BackendError, BackendResponseError
from barry import (DataBarInfo, DataBarPacket, DotCodeInfo, EanUpcInfo, EanUpcOptions, ItfInfo, ItfOptions,
                   QRInfo, SUPPORTED_SYMBOLOGIES, SymbologySelection)


class NativeDecodingRecordTests(unittest.TestCase):
    def setUp(self):
        self.scanner = NativeScanner.__new__(NativeScanner)
        self.scanner._records = (_Record * 1)()
        self.record = self.scanner._records[0]
        self.record.text = b"96385074"
        self.record.text_length = 8
        self.record.symbology = 5
        self.record.left, self.record.top = 10, 12
        self.record.right, self.record.bottom = 42, 35
        self.record.corners[:] = (10., 12., 42., 12., 42., 35., 10., 35.)
        self.record.votes = 19
        self.record.scanlines = 19
        self.record.fit_error = .01
        self.record.qr_info.level = self.record.qr_info.mask = -1
        self.record.qr_info.application_indicator = -1
        self.record.qr_info.sequence_index = self.record.qr_info.sequence_parity = -1
        d = self.record.dm_info
        d.eci = d.sequence_index = d.sequence_file_id = d.application_indicator = -1
        p = self.record.pdf417_info
        p.error_correction_level = p.eci = p.macro_segment_index = -1

    def result(self, selection=SymbologySelection(SUPPORTED_SYMBOLOGIES, EanUpcOptions(supplement="READ_IF_FOUND")),
               *, budget_ms=None):
        return self.scanner._decoding_result(
            0, ctypes.c_size_t(1), ctypes.c_uint8(1), ctypes.c_uint32(0),
            ctypes.c_double(4.), ctypes.c_double(0.), 1, 64, 64,
            time.perf_counter(), budget_ms, _ExecutionInfo(8, 2, 7, 1, 1), True, _native_selection(selection))

    def test_owned_record_survives_deadline_during_final_copy(self):
        with patch("barry.native.time.perf_counter", side_effect=[10., 10.25]):
            partial = self.result(budget_ms=100)
        self.payload("new contents")
        self.assertFalse(partial.complete)
        self.assertEqual((partial.stop_reason, partial.elapsed_ms), ("deadline", 250.))
        self.assertEqual(tuple(record.text for record in partial.barcodes), ("96385074",))

    def payload(self, text, symbology=5):
        raw = text.encode("utf-8")
        ctypes.memset(ctypes.addressof(self.record) + _Record.text.offset, 0, _Record.text.size)
        ctypes.memmove(ctypes.addressof(self.record) + _Record.text.offset, raw, len(raw))
        self.record.text_length = len(raw)
        self.record.symbology = symbology

    def test_han_xin_byte_only_snapshot_keeps_equal_and_trailing_eci_offsets(self):
        from barry.results import result_to_dict

        self.payload("", 20)
        self.record.votes, self.record.scanlines = 1, 0
        han = _HanXinInfo(payload_length=3, version=4, level=4, mask=3, eci_count=3)
        han.payload[:3] = [0, 255, 29]
        han.eci_controls[:3] = (_HanXinECI(0, 26), _HanXinECI(0, 999999), _HanXinECI(3, 3))
        self.record.han_xin_info = han
        accessor = Mock(side_effect=lambda _: ctypes.pointer(self.record.han_xin_info))
        self.scanner._library = SimpleNamespace(barry_barcode_han_xin=accessor)
        result = self.result()
        self.record.han_xin_info.payload[0] = 8
        self.record.han_xin_info.eci_controls[1].assignment = 3
        barcode, = result.barcodes
        self.assertIsNone(barcode.text_or_none)
        self.assertEqual(barcode.payload_bytes_or_none, b"\0\xff\x1d")
        self.assertEqual(result_to_dict(result)["barcodes"][0]["han_xin_info"]["eci_controls"],
                         [[0, 26], [0, 999999], [3, 3]])
        accessor.side_effect = None
        accessor.return_value = None
        with self.assertRaisesRegex(BackendResponseError, "invalid native Han Xin metadata"):
            self.result()

    def retail_payload(self, text, subtype, suffix_length):
        self.payload(text, 18)
        self.record.ean_upc_info = _EanUpcInfo(subtype, suffix_length)
        self.scanner._library = SimpleNamespace(barry_barcode_ean_upc=Mock(
            side_effect=lambda _: ctypes.pointer(self.record.ean_upc_info)))

    def itf_payload(self, text, subtype):
        self.payload(text, 19)
        self.record.itf_info = _ItfInfo(subtype)
        self.scanner._library = SimpleNamespace(barry_barcode_itf=Mock(
            side_effect=lambda _: ctypes.pointer(self.record.itf_info)))

    def test_itf_checked_metadata_is_counted_owned_and_canonical(self):
        from barry.results import result_to_dict

        cases = ((1, "STANDARD", "00"), (1, "STANDARD", "0" * 128),
                 (1, "STANDARD", "10012345000018"), (2, "IATA_2_OF_5", "00123"),
                 (2, "IATA_2_OF_5", "0"), (2, "IATA_2_OF_5", "0" * 81),
                 (2, "IATA_2_OF_5", "10012345000017"), (3, "ITF_14", "10012345000017"),
                 (3, "ITF_14", "00000000000000"))
        for subtype, name, text in cases:
            with self.subTest(subtype=name, text=text):
                self.itf_payload(text, subtype)
                result = self.result()
                self.scanner._library.barry_barcode_itf.assert_called_once()
                self.record.itf_info = _ItfInfo(0)
                self.payload("replacement")
                barcode, = result.barcodes
                self.assertEqual((barcode.symbology, barcode.text, barcode.votes, barcode.scanlines),
                                 ("ITF", text, 19, 19))
                self.assertEqual(barcode.itf_info, ItfInfo(name))
                self.assertEqual(result_to_dict(result)["barcodes"][0]["itf_info"], {"subtype": name})
                with self.assertRaises(FrozenInstanceError):
                    barcode.itf_info.subtype = "STANDARD"
        self.assertIsNone(result_to_dict(self.result())["barcodes"][0]["itf_info"])
        for change in ({"itf_info": None}, {"symbology": "CODE_128"}, {"votes": True},
                       {"scanlines": 22}, {"text": "00123"}, {"ean_upc_info": EanUpcInfo("EAN_8")}):
            with self.assertRaisesRegex(ValueError, "ITF"):
                replace(barcode, **change)

    def test_itf_rejects_malformed_metadata_and_out_of_request_results(self):
        for subtype, text in ((0, "00"), (4, "00"), (1, "0"), (1, "000"),
                              (1, "10012345000017"), (1, "0" * 130), (2, "0" * 82),
                              (2, "０１２"), (2, " 123"), (2, "00\0"), (3, "10012345000018"),
                              (3, "00123"), (3, "010012345000017")):
            with self.subTest(subtype=subtype, text=text):
                self.itf_payload(text, subtype)
                with self.assertRaisesRegex(RuntimeError, "ITF"):
                    self.result()
        self.itf_payload("00123", 2)
        for options in (ItfOptions(()), ItfOptions(("STANDARD",)), ItfOptions(min_length=6),
                        ItfOptions(max_length=4), ItfOptions(max_length=0)):
            with self.subTest(options=options), self.assertRaisesRegex(RuntimeError, "outside the requested"):
                self.result(SymbologySelection(("ITF",), itf=options))
        with self.assertRaisesRegex(RuntimeError, "symbology outside"):
            self.result(SymbologySelection(()))
        selection = SymbologySelection(("ITF", "CODE_128"), itf=ItfOptions(("IATA_2_OF_5",), 5, 5))
        self.assertEqual(self.result(selection).barcodes[0].text, "00123")
        accessor = self.scanner._library.barry_barcode_itf
        accessor.side_effect = None
        accessor.return_value = None
        with self.assertRaisesRegex(RuntimeError, "ITF metadata"):
            self.result(selection)
        self.record.itf_info = _ItfInfo(0)
        self.payload("other", 5)
        self.assertEqual(self.result(SymbologySelection(
            ("CODE_128", "ITF"), itf=ItfOptions(max_length=0))).barcodes[0].text, "other")

    def test_retail_checked_metadata_is_counted_and_owned(self):
        from barry.results import result_to_dict

        cases = ((1, "EAN_13", "4006381333931", "05"), (2, "EAN_8", "96385074", "00004"),
                 (3, "UPC_A", "036000291452", None), (4, "UPC_E", "04252614", None))
        for subtype, name, primary, supplement in cases:
            with self.subTest(subtype=name):
                self.retail_payload(primary + (supplement or ""), subtype, len(supplement or ""))
                result = self.result()
                barcode, = result.barcodes
                self.assertEqual(barcode.ean_upc_info, EanUpcInfo(name, supplement))
                self.scanner._library.barry_barcode_ean_upc.assert_called_once()
                self.payload("other")
                self.assertEqual(result_to_dict(result)["barcodes"][0]["ean_upc_info"],
                                 {"subtype": name, "supplement": supplement})
                self.assertEqual(barcode.text, primary + (supplement or ""))
                with self.assertRaises(FrozenInstanceError):
                    barcode.ean_upc_info.supplement = "99"
        self.record.ean_upc_info = _EanUpcInfo(0, 0)  # The inactive union resumes its absent PDF representation.
        self.assertIsNone(result_to_dict(self.result())["barcodes"][0]["ean_upc_info"])
        for change in ({"ean_upc_info": None}, {"symbology": "CODE_128"}, {"text": "0425261405"}):
            with self.assertRaisesRegex(ValueError, "EAN/UPC"):
                replace(barcode, **change)
        with self.assertRaisesRegex(ValueError, "EAN/UPC"):
            replace(barcode, text="0425261405", ean_upc_info=EanUpcInfo("UPC_E", "50"))

    def test_retail_rejects_null_accessor_invalid_width_and_non_ascii(self):
        for text, subtype, length in (("96385074", 0, 0), ("96385074", 5, 0),
                                      ("96385074123", 2, 3), ("963850740", 2, 2),
                                      ("9638507405", 3, 2), ("96385074０５", 2, 2)):
            with self.subTest(text=text, subtype=subtype, length=length):
                self.retail_payload(text, subtype, length)
                with self.assertRaisesRegex(RuntimeError, "EAN/UPC"):
                    self.result()
        self.retail_payload("9638507405", 2, 2)
        self.scanner._library.barry_barcode_ean_upc.side_effect = None
        self.scanner._library.barry_barcode_ean_upc.return_value = None
        with self.assertRaisesRegex(RuntimeError, "EAN/UPC metadata"):
            self.result()

    def test_retail_response_must_still_match_its_own_request_options(self):
        self.retail_payload("9638507405", 2, 2)
        for policy in ("IGNORE", "REQUIRE_5"):
            with self.assertRaisesRegex(RuntimeError, "requested subtype or supplement"):
                self.result(SymbologySelection(("EAN_UPC",), EanUpcOptions(("EAN_8",), policy)))
        with self.assertRaisesRegex(RuntimeError, "requested subtype or supplement"):
            self.result(SymbologySelection(("EAN_UPC",), EanUpcOptions(("EAN_13",), "REQUIRE_2")))
        self.assertEqual(self.result(SymbologySelection(
            ("EAN_UPC",), EanUpcOptions(("EAN_8",), "REQUIRE_2"),
            ItfOptions(max_length=0))).barcodes[0].text, "9638507405")

    def test_counted_utf8_preserves_nul_controls_whitespace_and_owned_snapshot(self):
        text = ' 00\\\x00\n"\x1déÿ '
        self.payload(text)
        result = self.result()
        self.payload("replacement")
        self.assertEqual((result.barcodes[0].symbology, result.barcodes[0].text),
                         ("CODE_128", text))

    def test_maximum_counted_utf8_length_is_not_truncated(self):
        self.payload("ÿ" * 128)
        self.assertEqual(self.result().barcodes[0].text, "ÿ" * 128)
        self.record.text_length = 257
        with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
            self.result()

    def test_invalid_count_padding_and_utf8_are_rejected(self):
        for payload, length in ((b"x\x00z", 1), (b"\xc3", 1), (b"\xf0\x9f\x98\x80", 4)):
            with self.subTest(payload=payload):
                self.payload("")
                ctypes.memmove(ctypes.addressof(self.record), payload, len(payload))
                self.record.text_length = length
                with self.assertRaises(RuntimeError):
                    self.result()
        self.retail_payload("9638507", 2, 0)
        with self.assertRaisesRegex(RuntimeError, "EAN/UPC counted text"):
            self.result()

    def test_additive_typed_payloads_and_owned_reuse(self):
        cases = (
            (6, "CODE_39", " 00AZ-. $/+% "),
            (6, "CODE_39", "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"),
            (6, "CODE_39", "A" * 64),
            (7, "CODE_93", "\0\n\r\t\x1b\x7f 001"),
            (7, "CODE_93", "".join(chr(value) for value in range(120))),
            (7, "CODE_93", "".join(chr(value) for value in range(120, 128))),
            (7, "CODE_93", "\0" * 120),
        )
        for kind, symbology, text in cases:
            with self.subTest(symbology=symbology, text=repr(text)):
                self.payload(text, kind)
                result = self.result()
                self.payload("replacement")
                self.record.corners[0] = -1.
                actual = result.barcodes[0]
                self.assertEqual((actual.symbology, actual.text), (symbology, text))
                self.assertEqual(actual.corners[0], 10.)
                self.record.corners[0] = 10.

    def test_malformed_new_typed_payloads_reject_then_reuse(self):
        cases = {
            6: ("", "A" * 65, "*", "lowercase", "A\0B", "\n", "é", "_"),
            7: ("", "A" * 121, "é", "\x80", "😀"),
        }
        for kind, texts in cases.items():
            for text in texts:
                with self.subTest(kind=kind, text=repr(text)):
                    self.payload(text, kind)
                    with self.assertRaises(RuntimeError):
                        self.result()
                    self.payload("\0\n", 7)
                    self.assertEqual(self.result().barcodes[0].text, "\0\n")

    def test_new_types_keep_counted_padding_and_unknown_id_checks(self):
        for kind, text in ((6, "ABC"), (7, "\0A"), (19, "00123")):
            with self.subTest(kind=kind):
                self.payload(text, kind)
                ctypes.memmove(ctypes.addressof(self.record) + _Record.text.offset
                               + self.record.text_length + 1, b"x", 1)
                with self.assertRaisesRegex(BackendResponseError, "invalid native barcode record") as caught:
                    self.result()
                self.assertEqual((caught.exception.code, caught.exception.operation),
                                 ("invalid_response", "decode_regions_gray"))
        for kind in (0, 1, 2, 3, 4, 8, 9, 13, 21, 99):
            self.payload("00", kind)
            with self.assertRaisesRegex(RuntimeError, "invalid native barcode symbology"):
                self.result()

    def test_old_abi_is_rejected_before_scanner_construction(self):
        library = SimpleNamespace(barry_abi_version=Mock(return_value=15),
                                  barry_scanner_new=Mock())
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "old-library"
            artifact.touch()
            with patch("barry.native.c.CDLL", return_value=library):
                with self.assertRaisesRegex(BackendError, "requires C ABI 16, found 15") as caught:
                    inspect_backend(artifact)
                error = caught.exception
                self.assertEqual((error.code, error.operation, error.field, error.expected, error.observed,
                                  error.path, error.platform_key),
                                 ("abi_mismatch", "inspect_backend", "abi_version", 16, 15,
                                  artifact.resolve(), platform_key()))
        library.barry_scanner_new.assert_not_called()

    def test_matching_abi_with_obsolete_options_or_capability_fails_before_binding(self):
        for options, mask, message in ((5, 0xfee70, "options contract 6"),
                                       (6, 0x7ee70, "thirteen-family C capability"),
                                       (6, 0x7fff0, "thirteen-family C capability")):
            with self.subTest(options=options, mask=mask), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / "mixed-library"
                artifact.touch()
                library = SimpleNamespace(barry_abi_version=Mock(return_value=16),
                    barry_options_contract_version=Mock(return_value=options),
                    barry_supported_symbologies=Mock(return_value=mask))
                with patch("barry.native.c.CDLL", return_value=library):
                    with self.assertRaisesRegex(BackendError, message) as caught:
                        inspect_backend(artifact)
                    error = caught.exception
                    expected = (("options_mismatch", "options_contract", 6, options) if options != 6 else
                                ("capability_mismatch", "capability_mask", 0xfee70, mask))
                    self.assertEqual((error.code, error.field, error.expected, error.observed), expected)
                    if options != 6:
                        library.barry_supported_symbologies.assert_not_called()

    def test_checked_identity_probes_once_per_open_and_inspection_allocates_nothing(self):
        library = Mock()
        library.barry_abi_version.return_value = 16
        library.barry_options_contract_version.return_value = 6
        library.barry_supported_symbologies.return_value = 0xfee70
        library.barry_scanner_new.return_value = 123
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory, "product")
            artifact.touch()
            with (patch("barry.native.c.CDLL", return_value=library) as load,
                  patch.dict(os.environ, BARRY_NATIVE_LIBRARY=str(Path(directory, "wrong")))):
                checked = inspect_backend(artifact)
                library.barry_scanner_new.assert_not_called()
                library.barry_clock_now.assert_not_called()
                with NativeScanner(artifact) as scanner:
                    self.assertEqual(scanner.backend_info, checked)
                    self.assertIs(scanner.backend_info, scanner.backend_info)
                self.assertEqual(scanner.backend_info.path, artifact.resolve())
                self.assertEqual((checked.abi_version, checked.options_contract, checked.capability_mask,
                                  checked.platform_key), (16, 6, 0xfee70, platform_key()))
                with self.assertRaises(FrozenInstanceError):
                    checked.capability_mask = 0
                self.assertEqual(load.call_count, 2)
                for probe in (library.barry_abi_version, library.barry_options_contract_version,
                              library.barry_supported_symbologies):
                    self.assertEqual(probe.call_count, 2)
                library.barry_scanner_new.assert_called_once_with(0)
                library.barry_scanner_free.assert_called_once_with(123)

    def test_backend_load_failures_keep_identity_and_do_not_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            selected = Path(directory, "selected")
            environment = Path(directory, "environment")
            environment.touch()
            with (patch.dict(os.environ, BARRY_NATIVE_LIBRARY=str(environment)),
                  patch("barry.native.c.CDLL") as load):
                with self.assertRaises(BackendError) as caught:
                    NativeScanner(selected)
                self.assertEqual((caught.exception.code, caught.exception.path, caught.exception.operation),
                                 ("not_found", selected.resolve(), "NativeScanner"))
                load.assert_not_called()
                load.side_effect = OSError("not a library")
                with self.assertRaises(BackendError) as caught:
                    inspect_backend()
                self.assertEqual((caught.exception.code, caught.exception.path, caught.exception.observed),
                                 ("load_failed", environment.resolve(), None))
                self.assertIsInstance(caught.exception.__cause__, OSError)
                load.assert_called_once_with(str(environment.resolve()))
                load.side_effect = None
                load.return_value = SimpleNamespace(barry_abi_version=Mock(return_value=16))
                with self.assertRaises(BackendError) as caught:
                    inspect_backend()
                self.assertEqual(caught.exception.code, "missing_export")
                self.assertIsInstance(caught.exception.__cause__, AttributeError)

    def test_unsupported_process_is_actionable_before_library_load(self):
        with (patch("barry.native.sys.platform", "unknown-platform"),
              patch("barry.native.platform.machine", return_value="unknown-cpu"),
              patch("barry.native.c.CDLL") as load):
            with self.assertRaises(BackendError) as caught:
                inspect_backend("product")
        error = caught.exception
        self.assertEqual((error.code, error.operation, error.field, error.path),
                         ("unsupported_platform", "inspect_backend", "platform_key", Path("product").absolute()))
        self.assertIn("unknown-platform/unknown-cpu", error.platform_key)
        load.assert_not_called()

    def test_backend_info_cli_reports_missing_product_without_opening_owner(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from barry.backend_info import main

        with (tempfile.TemporaryDirectory() as directory, redirect_stderr(StringIO()) as errors,
              redirect_stdout(StringIO()) as output):
            missing = Path(directory, "missing.so")
            self.assertNotEqual(main(["--library", str(missing)]), 0)
            self.assertEqual(output.getvalue(), "")
            self.assertIn("not_found", errors.getvalue())
            self.assertIn(str(missing.resolve()), errors.getvalue())
            self.assertIn("matching Barry native product", errors.getvalue())

    def test_databar_checked_arm_is_owned_and_long_text_is_not_linear_capped(self):
        from barry.results import result_to_dict

        primary = "10ABC"
        secondary = "\x1d".join(["21" + "0" * 20] * 13)
        self.payload(primary + "\x1d" + secondary, 16)
        arm = _DataBarInfo(layout=6, data_rows=11, linkage=3, packet_count=2,
                           primary_length=len(primary), secondary_offset=len(primary) + 1,
                           packet_bytes_length=6)
        arm.packets[:2] = (_DataBarPacketSpan(0, 3, 1, 0), _DataBarPacketSpan(3, 3, 2, 0))
        arm.packet_bytes[:6] = b"91A\x00\xff\x1d"
        self.record.data_bar_info = arm
        self.assertGreater(self.record.text_length, 256)
        checked = Mock(return_value=ctypes.pointer(self.record.data_bar_info))
        self.scanner._library = SimpleNamespace(barry_barcode_data_bar=checked)
        retained = self.result()
        checked.assert_called_once()
        barcode, = retained.barcodes
        info = barcode.data_bar_info
        self.assertEqual(info, DataBarInfo("EXPANDED_STACKED", 11, "CC_B", 5, 6,
                                         (DataBarPacket("]e1", b"91A"), DataBarPacket("]e2", b"\x00\xff\x1d"))))
        with self.assertRaises(FrozenInstanceError):
            info.linkage = "STANDALONE"
        with self.assertRaises(FrozenInstanceError):
            info.extra_packets[0].bytes = b"changed"
        self.record.data_bar_info = _DataBarInfo()
        self.payload("replacement")
        # Restore the selected absent sentinel for a legacy linear record.
        p = self.record.pdf417_info
        p.error_correction_level = p.eci = p.macro_segment_index = -1
        self.assertIsNone(self.result().barcodes[0].data_bar_info)
        checked.assert_called_once()
        wire = json.loads(json.dumps(result_to_dict(retained)))["barcodes"][0]
        self.assertEqual(wire["text"], primary + "\x1d" + secondary)
        self.assertEqual(wire["data_bar_info"]["extra_packets"],
                         [{"identifier": "]e1", "bytes": [57, 49, 65]},
                          {"identifier": "]e2", "bytes": [0, 255, 29]}])
        for changes in ({"data_bar_info": None}, {"symbology": "CODE_128"}, {"votes": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(barcode, **changes)

    def test_databar_ambiguous_layout_preserves_evidence_under_either_subtype_bit(self):
        text = "0113112345678906"
        self.payload(text, 16)
        self.scanner._library = SimpleNamespace(
            barry_barcode_data_bar=Mock(side_effect=lambda _: ctypes.pointer(self.record.data_bar_info)))
        for layout, rows, observed, compatible, excluded in (
                (1, 1, "OMNIDIRECTIONAL_OR_TRUNCATED", ("OMNIDIRECTIONAL", "TRUNCATED"), "LIMITED"),
                (7, 2, "STACKED_UNSPECIFIED", ("STACKED", "STACKED_OMNIDIRECTIONAL"), "EXPANDED_STACKED")):
            self.record.data_bar_info = _DataBarInfo(layout=layout, data_rows=rows, primary_length=len(text))
            for subtype in compatible:
                result = self.result(SymbologySelection(("GS1_DATABAR",), databar_subtypes=(subtype,)))
                self.assertEqual(result.barcodes[0].data_bar_info.layout, observed)
            for subtypes in ((), (excluded,)):
                with self.assertRaisesRegex(RuntimeError, "DataBar barcode is outside the requested subtype"):
                    self.result(SymbologySelection(("GS1_DATABAR",), databar_subtypes=subtypes))

    def test_databar_null_accessor_rejects_before_reading_arm(self):
        self.payload("0113112345678906", 16)
        checked = Mock(return_value=None)
        self.scanner._library = SimpleNamespace(barry_barcode_data_bar=checked)
        with self.assertRaisesRegex(RuntimeError, "invalid native DataBar metadata"):
            self.result()
        checked.assert_called_once()

    def test_dotcode_snapshot_owns_binary_controls_and_excludes_foreign_arms(self):
        from barry.results import barcode_payload_display, result_to_dict

        self.payload("", 17)
        self.record.votes, self.record.scanlines = 1, 0
        arm = _DotCodeInfo(payload_length=4, rows=13, columns=12, mask=3, eci_count=1)
        arm.payload[:4] = b"\0\xffA\0"
        arm.eci_controls[0] = _DotCodeECI(0, 899)
        self.record.dotcode_info = arm
        checked = Mock(return_value=ctypes.pointer(self.record.dotcode_info))
        self.scanner._library = SimpleNamespace(barry_barcode_dotcode=checked)
        retained = self.result()
        checked.assert_called_once()
        barcode, = retained.barcodes
        details = barcode.dotcode_info
        self.assertEqual(details, DotCodeInfo(b"\0\xffA\0", False, 13, 12, 3, 0,
                                             False, False, None, ((0, 899),), None, None))
        with self.assertRaises(FrozenInstanceError):
            details.mask = 0
        self.record.dotcode_info = _DotCodeInfo()
        self.payload("replacement")
        self.record.votes = self.record.scanlines = 2
        p = self.record.pdf417_info
        p.error_correction_level = p.eci = p.macro_segment_index = -1
        self.assertIsNone(self.result().barcodes[0].dotcode_info)
        checked.assert_called_once()
        self.assertEqual(barcode_payload_display(barcode), "Binary (4 bytes): 00ff4100")
        wire = result_to_dict(retained)["barcodes"][0]
        self.assertEqual(wire["dotcode_info"]["payload_bytes"], [0, 255, 65, 0])
        self.assertEqual(wire["dotcode_info"]["eci_controls"], [[0, 899]])
        self.assertIsNone(wire["pdf417_info"])
        for changes in ({"dotcode_info": None}, {"symbology": "AZTEC"}, {"votes": 2}, {"text": "A"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(barcode, **changes)

    def test_dotcode_strict_text_ignores_unknown_empty_segments_only(self):
        info = DotCodeInfo(b"Caf\xe9", True, 13, 12, 3, 0, False, False,
                           "05", ((0, 899), (0, 3), (4, 811799)), 1, 35)
        barcode = replace(self.result().barcodes[0], symbology="DOTCODE", text="Café",
                          votes=1, scanlines=0, dotcode_info=info)
        self.assertEqual(barcode.text, "Café")
        self.assertEqual(replace(info, gs1=True, macro_format=None).eci_controls, info.eci_controls)
        with self.assertRaises(ValueError):
            replace(barcode, dotcode_info=replace(info, eci_controls=((0, 899), (1, 3))))
        for changes in ({"macro_format": "５６"}, {"sequence_index": None}, {"columns": 13},
                        {"mask": 4}, {"corrected_codewords": 999}, {"eci_controls": [(0, 3)]},
                        {"payload_bytes": bytearray(b"test")}, {"eci_controls": ((5, 3),)},
                        {"gs1": True}, {"reader_programming": True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(info, **changes)

    def test_databar_value_rejects_mutable_packets_and_impossible_metadata(self):
        with self.assertRaises(ValueError):
            DataBarPacket("]e2", bytearray(b"\xff"))
        packet = DataBarPacket("]e2", b"\xff")
        for rows, linkage, offset, packets in (
            (True, "STANDALONE", None, ()), (2, "STANDALONE", None, ()),
            (1, "STANDALONE", None, (packet,)), (1, "LINKED_UNREAD", 16, ()),
            (1, "CC_A", 16, (packet,)), (1, "CC_B", 18, (packet,)),
            (1, "CC_B", 16, [packet]), (1, "CC_B", 16, (packet, packet)),
        ):
            with self.subTest(rows=rows, linkage=linkage, offset=offset, packets=packets), self.assertRaises(ValueError):
                DataBarInfo("LIMITED", rows, linkage, 16, offset, packets)

    def aztec_payload(self, raw=b"\0\xffA\0", sequence_id=b"ID\0", text=""):
        self.payload(text, 14)
        self.record.votes, self.record.scanlines = 1, 0
        aztec = self.record.aztec_info
        ctypes.memset(ctypes.addressof(aztec), 0, ctypes.sizeof(aztec))
        aztec.compact, aztec.layers, aztec.data_codewords = 1, 4, 32
        aztec.payload_length, aztec.sequence_id_length = len(raw), len(sequence_id)
        aztec.payload[:len(raw + sequence_id)] = raw + sequence_id
        aztec.sequence_index, aztec.sequence_count = (0, 2) if sequence_id else (-1, 0)
        aztec.has_text = bool(text)
        return aztec

    def test_aztec_active_arm_snapshots_and_json_copy(self):
        from barry.results import barcode_payload_display, result_to_dict
        aztec = self.aztec_payload()
        aztec.eci_count = 2
        aztec.eci_controls[0].assignment = 999999
        aztec.eci_controls[1].offset, aztec.eci_controls[1].assignment = 2, 3
        result = self.result()
        barcode = result.barcodes[0]
        self.assertIsNone(barcode.pdf417_info)
        self.assertEqual(barcode_payload_display(barcode), "Binary (4 bytes): 00ff4100")
        with self.assertRaises(FrozenInstanceError):
            barcode.aztec_info.has_text = True
        self.pdf_payload()
        self.assertIsNone(self.result().barcodes[0].aztec_info)
        info = json.loads(json.dumps(result_to_dict(result)))["barcodes"][0]["aztec_info"]
        self.assertEqual(info["payload_bytes"], [0, 255, 65, 0])
        self.assertEqual(info["sequence_id_bytes"], [73, 68, 0])
        self.assertEqual(info["eci_controls"], [[0, 999999], [2, 3]])

    def test_aztec_validation_bounds_tails_text_and_order(self):
        for field, value in (("payload_length", 8192), ("sequence_id_length", 8192),
                             ("has_text", 2), ("compact", 2), ("layers", 5),
                             ("data_codewords", 0), ("corrected_codewords", 1665),
                             ("mode_corrected_codewords", 6), ("eci_count", 1665),
                             ("sequence_index", 2), ("sequence_count", 27),
                             ("reader_initialization", 1), ("gs1", 2)):
            with self.subTest(field=field):
                setattr(self.aztec_payload(), field, value)
                with self.assertRaisesRegex(RuntimeError, "invalid native Aztec"):
                    self.result()
        a = self.aztec_payload()
        a.payload[8191] = 1
        with self.assertRaisesRegex(RuntimeError, "invalid native Aztec"):
            self.result()
        a = self.aztec_payload()
        a.eci_count = 2
        a.eci_controls[0].offset = 2
        with self.assertRaisesRegex(RuntimeError, "invalid native Aztec ECI"):
            self.result()
        a = self.aztec_payload(raw=b"\xc3\xa9", sequence_id=b"", text="é")
        a.eci_count, a.eci_controls[0].assignment = 1, 26
        self.assertEqual(self.result().barcodes[0].text, "é")
        a.eci_controls[0].assignment = 3
        with self.assertRaisesRegex(RuntimeError, "invalid native Aztec text"):
            self.result()
        a = self.aztec_payload(raw=b"", sequence_id=b"")
        a.has_text = 1
        self.assertTrue(self.result().barcodes[0].aztec_info.has_text)

    def maxicode_payload(self, raw=b"A\x1dB", *, mode=2, text="A\x1dB", has_text=True):
        self.payload(text, 15)
        self.record.votes, self.record.scanlines = 1, 0
        info = self.record.maxicode_info
        ctypes.memset(ctypes.addressof(info), 0, ctypes.sizeof(info))
        info.mode, info.has_text, info.sequence_index = mode, has_text, -1
        info.payload_length = len(raw)
        info.payload[:len(raw)] = raw
        if mode in (2, 3):
            postal, country, service = ((b"001234567", b"840", b"007") if mode == 2
                                        else (b"AB12  ", b"124", b"001"))
            info.postal_code_length = len(postal)
            info.postal_code[:len(postal)] = postal
            info.country_code[:], info.service_class[:] = country, service
        return info

    def test_maxicode_carrier_metadata_and_json_snapshots(self):
        from barry import MaxiCodeInfo
        from barry.results import barcode_payload_display, result_to_dict

        info = self.maxicode_payload()
        info.primary_corrected_codewords, info.secondary_corrected_codewords = 10, 40
        info.eci_count, info.eci_controls[0].offset, info.eci_controls[0].assignment = 1, 2, 3
        info.sequence_index, info.sequence_count = 1, 2
        result = self.result()
        barcode, = result.barcodes
        self.assertEqual((barcode.symbology, barcode.votes, barcode.scanlines), ("MAXICODE", 1, 0))
        self.assertIsNone(barcode.aztec_info)
        self.assertIsNone(barcode.pdf417_info)
        self.assertEqual(barcode_payload_display(barcode), "A\x1dB")
        expected = MaxiCodeInfo(b"A\x1dB", True, 2, "001234567", "840", "007",
                                10, 40, ((2, 3),), 1, 2)
        self.assertEqual(barcode.maxicode_info, expected)
        with self.assertRaises(FrozenInstanceError):
            barcode.maxicode_info.has_text = False
        self.maxicode_payload(mode=3)
        carrier = self.result().barcodes[0].maxicode_info
        self.assertEqual((carrier.postal_code, carrier.country_code, carrier.service_class),
                         ("AB12  ", "124", "001"))
        self.pdf_payload()
        self.assertIsNone(result_to_dict(self.result())["barcodes"][0]["maxicode_info"])
        serialized = json.loads(json.dumps(result_to_dict(result)))["barcodes"][0]["maxicode_info"]
        self.assertEqual(serialized, {
            "payload_bytes": [65, 29, 66], "has_text": True, "mode": 2,
            "postal_code": "001234567", "country_code": "840", "service_class": "007",
            "primary_corrected_codewords": 10, "secondary_corrected_codewords": 40,
            "eci_controls": [[2, 3]], "sequence_index": 1, "sequence_count": 2,
        })

    def test_maxicode_text_segments_opaque_bytes_and_empty_text(self):
        from barry.results import barcode_payload_display

        info = self.maxicode_payload(b"\x00\xe9\xc3\xa9\xff", mode=5, text="\0ééÿ")
        info.secondary_corrected_codewords = 56
        info.eci_count = 2
        info.eci_controls[0].offset, info.eci_controls[0].assignment = 2, 26
        info.eci_controls[1].offset, info.eci_controls[1].assignment = 4, 3
        self.assertEqual(self.result().barcodes[0].text, "\0ééÿ")
        for assignment in (26, 999999):
            with self.subTest(assignment=assignment):
                info = self.maxicode_payload(b"\0\xff", mode=6, text="", has_text=False)
                info.eci_count, info.eci_controls[0].assignment = 1, assignment
                barcode = self.result().barcodes[0]
                self.assertEqual(barcode_payload_display(barcode), "Binary (2 bytes): 00ff")
                self.assertEqual(barcode.maxicode_info.eci_controls, ((0, assignment),))
                carrier = barcode.maxicode_info
                self.assertEqual((carrier.postal_code, carrier.country_code, carrier.service_class),
                                 (None, None, None))
                info.has_text = 1
                with self.assertRaisesRegex(RuntimeError, "invalid native MaxiCode text"):
                    self.result()

        info = self.maxicode_payload(b"", mode=4, text="")
        barcode = self.result().barcodes[0]
        self.assertTrue(barcode.maxicode_info.has_text)
        self.assertEqual(barcode_payload_display(barcode), "")
        info.eci_count, info.eci_controls[0].assignment, info.has_text = 1, 0, 0
        barcode = self.result().barcodes[0]
        self.assertFalse(barcode.maxicode_info.has_text)
        self.assertEqual(barcode_payload_display(barcode), "Binary (0 bytes): ")
        self.maxicode_payload(b"\xff", mode=4, text="", has_text=False)
        with self.assertRaisesRegex(RuntimeError, "invalid native MaxiCode text"):
            self.result()

    def test_maxicode_accepts_counted_capacity_and_coincident_eci_offsets(self):
        raw = b"\xff" * 144
        info = self.maxicode_payload(raw, mode=4, text="ÿ" * 144)
        info.eci_count = 144
        for control in info.eci_controls:
            control.offset, control.assignment = 144, 3
        decoded = self.result().barcodes[0].maxicode_info
        self.assertEqual(decoded.payload_bytes, raw)
        self.assertEqual(decoded.eci_controls, ((144, 3),) * 144)

    def test_maxicode_rejects_invalid_counts_tails_carrier_controls_and_evidence(self):
        for field, value in (("payload_length", 145), ("eci_count", 145), ("has_text", 2),
                             ("mode", 1), ("mode", 7), ("postal_code_length", 0),
                             ("postal_code_length", 10), ("primary_corrected_codewords", 11),
                             ("secondary_corrected_codewords", 41), ("sequence_index", 0),
                             ("sequence_count", 1), ("sequence_count", 9)):
            with self.subTest(field=field, value=value):
                setattr(self.maxicode_payload(), field, value)
                with self.assertRaisesRegex(RuntimeError, "invalid native MaxiCode"):
                    self.result()
        for mode, field, index, value in ((2, "payload", 3, 1), (2, "postal_code", 0, 65),
                                          (3, "postal_code", 0, 97), (3, "postal_code", 6, 32),
                                          (2, "country_code", 1, 0), (2, "service_class", 1, ord("/")),
                                          (4, "country_code", 0, 48), (5, "postal_code", 0, 48),
                                          (6, "service_class", 0, 48)):
            with self.subTest(mode=mode, field=field, index=index):
                getattr(self.maxicode_payload(mode=mode), field)[index] = value
                with self.assertRaisesRegex(RuntimeError, "invalid native .*MaxiCode"):
                    self.result()
        for pairs in (((4, 26),), ((1, 1000000),), ((2, 3), (1, 3))):
            with self.subTest(pairs=pairs):
                info = self.maxicode_payload()
                info.eci_count = len(pairs)
                for item, (offset, assignment) in zip(info.eci_controls, pairs):
                    item.offset, item.assignment = offset, assignment
                with self.assertRaisesRegex(RuntimeError, "invalid native MaxiCode ECI"):
                    self.result()
        self.maxicode_payload().eci_controls[143].assignment = 3
        with self.assertRaisesRegex(RuntimeError, "invalid native MaxiCode ECI padding"):
            self.result()
        self.maxicode_payload()
        self.record.scanlines = 1
        with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
            self.result()
        self.maxicode_payload()
        self.assertEqual(self.result().barcodes[0].maxicode_info.payload_bytes, b"A\x1dB")

    def pdf_payload(self, raw=b"A\0\xff", text="", has_text=False, variant=1):
        self.payload(text, 12)
        self.record.votes, self.record.scanlines = 1, 0
        pdf = self.record.pdf417_info
        ctypes.memset(ctypes.addressof(pdf), 0, ctypes.sizeof(pdf))
        pdf.has_text, pdf.variant = has_text, variant
        pdf.rows, pdf.columns = (14, 1) if variant == 3 else (6, 2)
        pdf.error_correction_level = -1 if variant == 3 else 2
        pdf.error_correction_codewords = 7 if variant == 3 else 8
        pdf.eci = pdf.macro_segment_index = -1
        pdf.payload[:len(raw)] = raw
        pdf.payload_length = len(raw)
        return pdf

    def test_pdf_full_compact_micro_owned_binary_and_exact_text_survive_reuse(self):
        from barry import Pdf417ECI, Pdf417MacroInfo
        for variant in (1, 2, 3):
            raw = b" \0\xe9\x1d "
            text = " \0é\x1d "
            pdf = self.pdf_payload(raw, text, True, variant)
            pdf.eci, pdf.eci_control_count = 3, 1
            pdf.eci_controls[0].control, pdf.eci_controls[0].assignment = 927, 3
            pdf.reader_initialization = 1
            pdf.macro_segment_index, pdf.macro_last_segment = 99998, 1
            pdf.macro_file_id, pdf.macro_file_id_length = b"000899", 6
            pdf.macro_optional_fields[:3], pdf.macro_optional_count = (923, 0, 1), 3
            retained = self.result().barcodes[0]
            self.pdf_payload(b"replacement", variant=variant)
            self.assertEqual(retained.text, text)
            info = retained.pdf417_info
            self.assertEqual(info.payload_bytes, raw)
            self.assertEqual(info.variant, ("full", "compact", "micro")[variant - 1])
            self.assertEqual(retained.symbology, "PDF417")
            self.assertEqual(info.subtype, "MICROPDF417" if variant == 3 else "STANDARD")
            self.assertEqual(info.error_correction_level, None if variant == 3 else 2)
            self.assertEqual(info.eci_controls, (Pdf417ECI(0, 927, 3),))
            self.assertEqual(info.macro_info, Pdf417MacroInfo(99998, "000899", True, (923, 0, 1)))
            self.assertTrue(info.reader_initialization)
            self.assertIsNone(retained.qr_info)
            self.assertIsNone(retained.data_matrix_info)
            with self.assertRaises(AttributeError):
                info.eci = 26
            binary = self.result().barcodes[0]
            self.pdf_payload(b"", "", True, variant)
            self.assertFalse(binary.pdf417_info.has_text)
            self.assertEqual(binary.pdf417_info.payload_bytes, b"replacement")
            self.assertEqual(binary.text, "")
            self.assertTrue(self.result().barcodes[0].pdf417_info.has_text)

    def test_pdf_variant_is_selected_under_its_family_without_relabeling(self):
        for variant, subtype, excluded in ((1, "STANDARD", "MICROPDF417"),
                                            (2, "STANDARD", "MICROPDF417"),
                                            (3, "MICROPDF417", "STANDARD")):
            self.pdf_payload(variant=variant)
            selected = SymbologySelection(("PDF417",), pdf417_subtypes=(subtype,))
            self.assertEqual(self.result(selected).barcodes[0].pdf417_info.subtype, subtype)
            for subtypes in ((), (excluded,)):
                with self.assertRaisesRegex(RuntimeError, "PDF417 barcode is outside the requested subtype"):
                    self.result(SymbologySelection(("PDF417",), pdf417_subtypes=subtypes))

    def test_pdf_payload_capacity_and_all_counted_zero_tails(self):
        self.pdf_payload(bytes(range(256)) * 16)
        self.assertEqual(len(self.result().barcodes[0].pdf417_info.payload_bytes), 4096)
        for field, value in (("payload_length", 4097), ("eci_control_count", 929),
                             ("macro_file_id_length", 2785), ("macro_optional_count", 929)):
            pdf = self.pdf_payload()
            setattr(pdf, field, value)
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "PDF417"):
                self.result()
        for corrupt in (
            lambda p: p.payload.__setitem__(4095, 1),
            lambda p: setattr(p.eci_controls[927], "offset", 1),
            lambda p: setattr(p.eci_controls[927], "control", 927),
            lambda p: setattr(p.eci_controls[927], "assignment", 3),
            lambda p: p.macro_optional_fields.__setitem__(927, 1),
            lambda p: ctypes.memmove(ctypes.addressof(p) + type(p).macro_file_id.offset + 2784, b"x", 1),
        ):
            corrupt(self.pdf_payload())
            with self.assertRaisesRegex(RuntimeError, "PDF417"):
                self.result()

    def test_pdf_invalid_metadata_layout_and_absence_reject_then_reuse(self):
        for field, value in (
            ("has_text", 2), ("reader_initialization", 2), ("macro_last_segment", 2),
            ("rows", 2), ("columns", 31), ("variant", 0), ("variant", 3),
            ("error_correction_level", -1), ("error_correction_level", 9),
            ("error_correction_codewords", 7), ("corrected_codewords", -1),
            ("corrected_codewords", 9), ("eci", 3), ("macro_segment_index", -2),
            ("macro_segment_index", 99999), ("macro_last_segment", 1),
        ):
            with self.subTest(field=field, value=value):
                pdf = self.pdf_payload()
                setattr(pdf, field, value)
                with self.assertRaisesRegex(RuntimeError, "PDF417"):
                    self.result()
                self.pdf_payload()
                self.assertEqual(self.result().barcodes[0].pdf417_info.payload_bytes, b"A\0\xff")
        self.pdf_payload(text="not available")
        with self.assertRaisesRegex(RuntimeError, "PDF417"):
            self.result()
        pdf = self.pdf_payload(variant=3)
        pdf.rows = 13
        with self.assertRaisesRegex(RuntimeError, "PDF417 layout"):
            self.result()
        self.pdf_payload()
        self.payload("00", 6)
        self.record.votes = self.record.scanlines = 2
        with self.assertRaisesRegex(RuntimeError, "absent PDF417"):
            self.result()

    def test_pdf_eci_controls_are_ordered_bounded_and_charset_is_last(self):
        from barry import Pdf417ECI
        controls = ((0, 927, 899), (1, 926, 810899), (1, 925, 811799), (3, 927, 26))
        pdf = self.pdf_payload()
        pdf.eci_control_count, pdf.eci = len(controls), 26
        for item, values in zip(pdf.eci_controls, controls):
            item.offset, item.control, item.assignment = values
        self.assertEqual(self.result().barcodes[0].pdf417_info.eci_controls,
                         tuple(Pdf417ECI(*values) for values in controls))
        for offset, control, assignment in ((4, 927, 3), (0, 928, 3), (0, 927, 900),
                                           (0, 926, 899), (0, 926, 810900),
                                           (0, 925, 810899), (0, 925, 811800)):
            pdf = self.pdf_payload()
            pdf.eci_control_count, pdf.eci = 1, assignment if control == 927 else -1
            item = pdf.eci_controls[0]
            item.offset, item.control, item.assignment = offset, control, assignment
            with self.subTest(control=control, assignment=assignment), self.assertRaisesRegex(RuntimeError, "ECI"):
                self.result()
        pdf = self.pdf_payload()
        pdf.eci_control_count = 2
        for item, offset in zip(pdf.eci_controls, (2, 1)):
            item.offset, item.control, item.assignment = offset, 925, 810900
        with self.assertRaisesRegex(RuntimeError, "ECI"):
            self.result()

    def test_pdf_text_is_strict_segment_aware_and_independent_of_last_charset(self):
        pdf = self.pdf_payload(b"A\xc3\xa9\xe9", "Aéé", True)
        pdf.eci_control_count, pdf.eci = 2, 3
        for item, offset, assignment in zip(pdf.eci_controls, (1, 3), (26, 3)):
            item.offset, item.control, item.assignment = offset, 927, assignment
        self.assertEqual(self.result().barcodes[0].text, "Aéé")
        self.payload("wrong", 12)
        with self.assertRaisesRegex(RuntimeError, "PDF417 text"):
            self.result()
        pdf = self.pdf_payload(b"\xff", "ÿ", True)
        with self.assertRaisesRegex(RuntimeError, "PDF417 text"):
            self.result()
        pdf.eci, pdf.eci_control_count = 4, 1
        pdf.eci_controls[0].control, pdf.eci_controls[0].assignment = 927, 4
        with self.assertRaisesRegex(RuntimeError, "PDF417 text"):
            self.result()

    def test_pdf_macro_counted_triplets_and_optional_codeword_bounds(self):
        for file_id in (b"", b"00", b"00x", b"900", b"0\000"):
            pdf = self.pdf_payload()
            pdf.macro_segment_index = 0
            pdf.macro_file_id, pdf.macro_file_id_length = file_id, len(file_id)
            with self.subTest(file_id=file_id), self.assertRaisesRegex(RuntimeError, "Macro"):
                self.result()
        pdf = self.pdf_payload()
        pdf.macro_segment_index = 0
        pdf.macro_file_id, pdf.macro_file_id_length = b"000", 3
        pdf.macro_optional_fields[0], pdf.macro_optional_count = 929, 1
        with self.assertRaisesRegex(RuntimeError, "Macro"):
            self.result()

    def dm_payload(self, raw, text="", has_text=False):
        self.payload(text, 11)
        self.record.votes, self.record.scanlines = 1, 0
        self.record.dm_payload[:] = bytes(4096)
        self.record.dm_payload[:len(raw)] = raw
        self.record.dm_payload_length = len(raw)
        d = self.record.dm_info
        for name, _ in type(d)._fields_:
            setattr(d, name, 0)
        d.has_text, d.rows, d.columns = has_text, 144, 144
        d.eci = d.sequence_index = d.sequence_file_id = d.application_indicator = -1

    def test_dm_counted_binary_maximum_is_owned_without_text(self):
        raw = bytes(range(256)) * 16
        self.dm_payload(raw)
        result = self.result().barcodes[0]
        self.record.dm_payload[0] = 99
        self.record.dm_info.rows = 10
        self.assertEqual(result.symbology, "DATA_MATRIX")
        self.assertEqual(result.text, "")
        self.assertIsNone(result.qr_info)
        self.assertEqual(result.data_matrix_info.payload_bytes, raw)
        self.assertFalse(result.data_matrix_info.has_text)
        self.assertEqual(result.data_matrix_info.rows, 144)

    def test_dm_available_empty_and_nul_text_metadata_survive_reuse(self):
        self.dm_payload(b"", has_text=True)
        self.assertTrue(self.result().barcodes[0].data_matrix_info.has_text)
        raw = b"00\0\x1d"
        self.dm_payload(raw, "00\0\x1d", True)
        d = self.record.dm_info
        d.eci, d.gs1, d.fnc1_position = 26, 1, 1
        d.macro, d.sequence_index, d.sequence_count, d.sequence_file_id = 5, 1, 2, 64516
        d.reader_programming, d.corrected_codewords = 1, 2178
        result = self.result().barcodes[0]
        self.dm_payload(b"other")
        self.assertEqual(result.text, raw.decode("ascii"))
        self.assertEqual(result.data_matrix_info.payload_bytes, raw)
        self.assertEqual(result.data_matrix_info.sequence_file_id, 64516)
        self.assertTrue(result.data_matrix_info.gs1)

    def test_dm_transcoded_text_has_independent_count_and_embedded_nul(self):
        raw, text = b"\x00\xe9\x00", "\x00é\x00"
        self.dm_payload(raw, text, True)
        self.record.dm_info.eci = 3
        self.assertEqual(self.record.dm_payload_length, 3)
        self.assertEqual(self.record.text_length, 4)
        retained = self.result().barcodes[0]
        self.dm_payload(b"changed")
        self.assertEqual(retained.text, text)
        self.assertEqual(retained.text.encode("utf-8"), b"\x00\xc3\xa9\x00")
        self.assertEqual(retained.data_matrix_info.payload_bytes, raw)
        self.assertEqual(retained.data_matrix_info.eci, 3)
        self.assertTrue(retained.data_matrix_info.has_text)

    def test_dm_industry_fnc1_preserves_original_preceding_codeword(self):
        for indicator in (66, 91, 98, 123, 130, 229):
            self.dm_payload(b"A\x1d")
            self.record.dm_info.fnc1_position = 2
            self.record.dm_info.application_indicator = indicator
            self.assertEqual(self.result().barcodes[0].data_matrix_info.application_indicator, indicator)
        for indicator in (-1, 65, 92, 97, 124, 129, 230, 255):
            self.dm_payload(b"A\x1d")
            self.record.dm_info.fnc1_position = 2
            self.record.dm_info.application_indicator = indicator
            with self.assertRaises(RuntimeError):
                self.result()

    def test_dm_invalid_counts_metadata_and_absence_are_rejected(self):
        for field, value in (("rows", 9), ("columns", 143), ("eci", -2),
                             ("has_text", 2), ("gs1", 1), ("macro", 1),
                             ("sequence_index", 0), ("sequence_count", 1),
                             ("reader_programming", 2), ("application_indicator", 0)):
            with self.subTest(field=field):
                self.dm_payload(b"\0\xff")
                setattr(self.record.dm_info, field, value)
                with self.assertRaisesRegex(RuntimeError, "Data Matrix"):
                    self.result()
        self.dm_payload(b"x")
        self.record.dm_payload_length = 4097
        with self.assertRaises(RuntimeError):
            self.result()
        self.dm_payload(b"x")
        self.record.dm_payload[1] = 1
        with self.assertRaises(RuntimeError):
            self.result()
        self.dm_payload(b"x", "unavailable")
        with self.assertRaises(RuntimeError):
            self.result()
        self.dm_payload(b"x")
        self.payload("00", 6)
        self.record.votes = self.record.scanlines = 2
        with self.assertRaisesRegex(RuntimeError, "absent Data Matrix"):
            self.result()

    def qr_payload(self, text):
        self.payload(text, 10)
        self.record.votes, self.record.scanlines = 1, 0
        q = self.record.qr_info
        q.version, q.level, q.mask, q.corrected_codewords, q.fnc1 = 40, 3, 7, 12, 0
        q.application_indicator, q.sequence_index, q.sequence_count, q.sequence_parity = -1, -1, 0, -1
        q.subtype = 2

    def test_qr_long_control_unicode_text_metadata_and_owned_snapshot(self):
        text = "00\0\n\r\t\x1dé😀漢字" * 100
        self.qr_payload(text)
        result = self.result()
        actual = result.barcodes[0]
        self.assertEqual((actual.text, actual.symbology, actual.votes, actual.scanlines),
                         (text, "QR_CODE", 1, 0))
        self.assertEqual(actual.qr_info, QRInfo(40, "H", 7, 12, 0, -1, -1, 0, -1, "MODEL_2"))
        self.qr_payload("replacement")
        self.record.qr_info.version = 1
        self.assertEqual(actual.text, text)
        self.assertEqual(actual.qr_info.version, 40)
        with self.assertRaises(AttributeError):
            actual.qr_info.mask = 0
        self.qr_payload("")
        self.assertEqual(self.result().barcodes[0].text, "")

    def test_named_qr_metadata_and_exact_subtype_admission(self):
        from barry.results import result_to_dict

        self.qr_payload("01234")
        for subtype_id, version, level, corrections, subtype, name in (
                (1, 14, 3, 396, "MODEL_1", "H"),
                (3, 1, 4, 0, "MICRO_QR", "DETECTION_ONLY"),
                (3, 2, 0, 5, "MICRO_QR", "L"),
                (3, 3, 1, 8, "MICRO_QR", "M"),
                (3, 4, 2, 14, "MICRO_QR", "Q")):
            q = self.record.qr_info
            q.subtype, q.version, q.level, q.corrected_codewords, q.mask = subtype_id, version, level, corrections, 3
            selection = SymbologySelection(("QR_CODE",), qr_subtypes=(subtype,))
            result = self.result(selection)
            owned = result.barcodes[0].qr_info
            self.assertEqual((owned.subtype, owned.error_correction), (subtype, name))
            self.assertEqual(result_to_dict(result)["barcodes"][0]["qr_info"]["subtype"], subtype)
            for excluded in ((), ("MODEL_2",)):
                with self.assertRaisesRegex(RuntimeError, "QR barcode is outside the requested subtype"):
                    self.result(SymbologySelection(("QR_CODE",), qr_subtypes=excluded))
            q.corrected_codewords += 1
            with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
                self.result(selection)

        q.subtype, q.version, q.level, q.corrected_codewords = 3, 4, 2, 0
        for name, value in (("mask", 4), ("fnc1", 1), ("version", 5), ("level", 3)):
            old = getattr(q, name)
            setattr(q, name, value)
            with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
                self.result()
            setattr(q, name, old)
        q.sequence_index, q.sequence_count, q.sequence_parity = 0, 2, 42
        with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
            self.result()
        q.subtype = 1
        self.assertEqual(self.result().barcodes[0].qr_info.sequence_count, 2)
        q.fnc1 = 1
        with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
            self.result()

    def test_qr_capacity_and_counted_zero_tail(self):
        self.qr_payload("😀" * 2048)
        self.assertEqual(len(self.result().barcodes[0].text.encode("utf-8")), 8192)
        self.record.text_length = 8193
        with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
            self.result()
        self.qr_payload("ok")
        ctypes.memmove(ctypes.addressof(self.record) + _Record.text.offset + 8192, b"x", 1)
        with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
            self.result()
        self.qr_payload("ok")
        ctypes.memmove(ctypes.addressof(self.record) + _Record.text.offset, b"\xed\xa0\x80", 3)
        self.record.text_length = 3
        with self.assertRaisesRegex(RuntimeError, "invalid native barcode UTF-8"):
            self.result()

    def test_qr_metadata_headers_evidence_and_linear_absence_are_validated(self):
        for field, value in (("version", 0), ("version", 41), ("level", -1), ("level", 4),
                             ("mask", 8), ("corrected_codewords", -1),
                             ("corrected_codewords", 3707), ("fnc1", 3),
                             ("application_indicator", 0), ("sequence_index", 0),
                             ("sequence_count", 17), ("sequence_parity", 0), ("subtype", 0), ("subtype", 4)):
            with self.subTest(field=field, value=value):
                self.qr_payload("valid")
                setattr(self.record.qr_info, field, value)
                with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
                    self.result()
        self.qr_payload("part\0\x1d")
        q = self.record.qr_info
        q.fnc1, q.application_indicator = 2, 222
        q.sequence_index, q.sequence_count, q.sequence_parity = 15, 16, 255
        q.corrected_codewords = 3706
        self.assertEqual(self.result().barcodes[0].qr_info.sequence_index, 15)
        for indicator in (100, 164, 191, 196, 223, 255):
            q.application_indicator = indicator
            with self.assertRaisesRegex(RuntimeError, "invalid native QR"):
                self.result()
        q.application_indicator = 222
        for votes, scanlines in ((2, 0), (1, 1), (0, 0)):
            self.record.votes, self.record.scanlines = votes, scanlines
            with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
                self.result()
        self.payload("00", 6)
        self.record.votes = self.record.scanlines = 2
        with self.assertRaisesRegex(RuntimeError, "invalid native absent QR metadata"):
            self.result()

    def test_dense_physical_line_evidence_survives_native_storage_reuse(self):
        self.retail_payload("96385074", 2, 0)
        result = self.result()
        self.record.text = b"00000000"
        self.record.corners[0] = 0.
        self.record.votes = 2
        actual = result.barcodes[0]
        self.assertEqual((actual.symbology, actual.text, actual.votes, actual.scanlines),
                         ("EAN_UPC", "96385074", 19, 19))
        self.assertEqual(actual.ean_upc_info, EanUpcInfo("EAN_8"))
        self.assertEqual(actual.corners, (10., 12., 42., 12., 42., 35., 10., 35.))

    def test_twenty_one_recovery_lines_are_valid(self):
        self.record.votes = 21
        self.record.scanlines = 21
        actual = self.result().barcodes[0]
        self.assertEqual((actual.votes, actual.scanlines), (21, 21))

    def test_invalid_evidence_counts_remain_rejected(self):
        for votes, scanlines in ((1, 19), (2, 22), (20, 19), (22, 21)):
            with self.subTest(votes=votes, scanlines=scanlines):
                self.record.votes, self.record.scanlines = votes, scanlines
                with self.assertRaisesRegex(RuntimeError, "invalid native barcode record"):
                    self.result()


@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust",
                     "Actual ctypes surface requires BARRY_TEST_BACKEND=rust")
class ActualAztecAbiTests(unittest.TestCase):
    def test_c_compiler_and_ctypes_measure_native_alignment_and_two_record_stride(self):
        from barry.native import (_AztecECI, _AztecInfo, _DataMatrixInfo, _ExecutionInfo,
                                  _MaxiCodeECI, _MaxiCodeInfo, _Pdf417ECI, _Pdf417Info, _RegionRecord)
        compiler = shlex.split(os.environ.get("CC") or "cc")
        if not shutil.which(compiler[0]):
            self.skipTest(f"C compiler unavailable: {compiler[0]}")
        types = (
            ("BarryAztecECI", _AztecECI), ("BarryAztecInfo", _AztecInfo),
            ("BarryMaxiCodeECI", _MaxiCodeECI), ("BarryMaxiCodeInfo", _MaxiCodeInfo),
            ("BarryDataBarPacketSpan", _DataBarPacketSpan), ("BarryDataBarInfo", _DataBarInfo),
            ("BarryDotCodeECI", _DotCodeECI), ("BarryDotCodeInfo", _DotCodeInfo),
            ("BarryPdf417ECI", _Pdf417ECI), ("BarryPdf417Info", _Pdf417Info),
            ("BarryEanUpcInfo", _EanUpcInfo), ("BarryItfInfo", _ItfInfo),
            ("BarryHanXinECI", _HanXinECI), ("BarryHanXinInfo", _HanXinInfo),
            ("BarrySymbologySelection", _SymbologySelection),
            ("BarryQRInfo", _QRInfo), ("BarryDataMatrixInfo", _DataMatrixInfo),
            ("BarryRegion", _RegionRecord), ("BarryExecutionInfo", _ExecutionInfo),
            ("BarryBarcode", _Record),
        )
        fields = [(name, typ, [field for field, _ in typ._fields_ if field != "format_info"])
                  for name, typ in types]
        fields[-1][2].extend(("pdf417_info", "aztec_info", "maxicode_info", "data_bar_info",
                              "dotcode_info", "ean_upc_info", "itf_info", "han_xin_info"))
        exprs, expected = [], []
        for name, typ, members in fields:
            exprs.extend((f"sizeof({name})", f"_Alignof({name})"))
            expected.extend((ctypes.sizeof(typ), ctypes.alignment(typ)))
            for member in members:
                exprs.append(f"offsetof({name}, {member})")
                expected.append(getattr(typ, member).offset)
        exprs.append("sizeof(BarryBarcode[2])")
        expected.append(ctypes.sizeof(_Record * 2))
        program = '#include "barry.h"\n#include <stdio.h>\nint main(void) {\n' + "\n".join(
            f'printf("%zu\\n", (size_t)({expr}));' for expr in exprs) + "\nreturn 0;\n}\n"
        include = Path(__file__).resolve().parents[1] / "bindings" / "c"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "layout.c"
            executable = Path(directory) / ("layout.exe" if os.name == "nt" else "layout")
            source.write_text(program)
            subprocess.run([*compiler, "-std=c11", "-I", str(include), str(source),
                            "-o", str(executable)], check=True, capture_output=True)
            measured = subprocess.check_output([str(executable)], text=True)
        self.assertEqual(list(map(int, measured.split())), expected)
        self.assertEqual(_Record.aztec_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(_Record.maxicode_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(_Record.data_bar_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(ctypes.sizeof(_DataBarInfo), 720)
        self.assertEqual(_Record.dotcode_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(ctypes.sizeof(_DotCodeInfo), 9612)
        self.assertEqual(_Record.ean_upc_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(ctypes.sizeof(_EanUpcInfo), 2)
        self.assertEqual(_Record.itf_info.offset, _Record.pdf417_info.offset)
        self.assertEqual(ctypes.sizeof(_ItfInfo), 1)
        self.assertEqual((_Record.han_xin_info.offset, ctypes.sizeof(_HanXinInfo),
                          _HanXinInfo.eci_controls.offset, ctypes.sizeof(_HanXinECI),
                          _HanXinECI.assignment.offset), (17360, 25268, 7860, 8, 4))
        self.assertEqual((ctypes.sizeof(_SymbologySelection), ctypes.alignment(_SymbologySelection)), (40, 4))
        self.assertEqual([getattr(_SymbologySelection, field).offset for field, _ in _SymbologySelection._fields_],
                         list(range(0, 40, 4)))
        self.assertEqual((ctypes.sizeof(_QRInfo), ctypes.alignment(_QRInfo), _QRInfo.subtype.offset), (40, 4, 36))
        self.assertEqual((_Record.qr_info.offset, _Record.dm_payload.offset, _Record.dm_info.offset,
                          _Record.pdf417_info.offset, ctypes.sizeof(_Record), ctypes.alignment(_Record)),
                         (13168, 13208, 17308, 17360, 42632, 8))

    def test_micro_qr_detection_only_uses_real_nondefault_ctypes_calls(self):
        from barry import Region
        from barry.geometry import polygon_iou
        from barry_testdata import _qr_micro

        # The pinned writer verifies the known M1 format class and mask before rendering.
        matrix = _qr_micro.encode("01234", version=1, error="DETECTION_ONLY", mask=3).matrix
        width, height, stride, pitch = 640, 480, 653, 8
        left, top = 276, 196
        right, bottom = left + len(matrix) * pitch, top + len(matrix) * pitch
        pixels = bytearray(b"\xff" * ((height - 1) * stride + width))
        for row, modules in enumerate(matrix):
            line = b"".join((b"\0" if module else b"\xff") * pitch for module in modules)
            for y in range(top + row * pitch, top + (row + 1) * pitch):
                start = y * stride + left
                pixels[start:start + len(line)] = line
        image = (bytes(pixels), width, height, stride)
        region = Region(left, top, right, bottom,
                        tuple(map(float, (left, top, right, top, right, bottom, left, bottom))))
        selected = SymbologySelection(("QR_CODE",), qr_subtypes=("MICRO_QR",),
                                     pdf417_subtypes=(), databar_subtypes=("LIMITED",))
        excluded = replace(selected, qr_subtypes=("MODEL_2",))
        empty = replace(selected, qr_subtypes=())
        with NativeScanner(max_participants=1) as scanner:
            found = scanner.find_regions_gray(*image, symbologies=selected)
            self.assertTrue(any(polygon_iou(item.corners, region.corners) >= .8 for item in found.regions))
            for result in (scanner.scan_gray(*image, symbologies=selected),
                           scanner.decode_regions_gray(*image, [region], symbologies=selected)):
                record, = result.barcodes
                self.assertEqual((record.symbology, record.text), ("QR_CODE", "01234"))
                self.assertEqual(record.qr_info, QRInfo(1, "DETECTION_ONLY", 3, 0, 0, -1, -1, 0, -1, "MICRO_QR"))
            self.assertEqual(scanner.scan_gray(*image, symbologies=excluded).barcodes, ())
            self.assertEqual(scanner.decode_regions_gray(*image, [region], symbologies=excluded).barcodes, ())
            self.assertEqual(scanner.find_regions_gray(*image, symbologies=empty).regions, ())

    def test_han_xin_byte_only_native_scan_and_supplied_decode_survive_close(self):
        from barry import HanXinInfo, Region
        from barry.geometry import polygon_iou
        from barry_testdata import _hanxin_named

        witness = next(item for item in _hanxin_named.definitions()
                       if item["case_id"] == "hanxin-opaque-binary")
        width, height, pixels, corners = _hanxin_named.frame(witness, {"pixels_per_module": 5})
        image = pixels, width, height, width
        left, top, right, _, _, bottom, _, _ = corners
        region = Region(left, top, right, bottom, tuple(map(float, corners)))
        only = SymbologySelection(("HAN_XIN",))
        old = SymbologySelection(tuple(name for name in SUPPORTED_SYMBOLOGIES if name != "HAN_XIN"))
        with NativeScanner(max_participants=1) as scanner:
            found = scanner.find_regions_gray(*image, symbologies=only)
            self.assertTrue(any(polygon_iou(item.corners, region.corners) >= .8 for item in found.regions))
            scan = scanner.scan_gray(*image)
            supplied = scanner.decode_regions_gray(*image, [region], symbologies=only)
            self.assertFalse(any(row.symbology == "HAN_XIN"
                                 for row in scanner.scan_gray(*image, symbologies=old).barcodes))
            self.assertEqual(scanner.decode_regions_gray(*image, [region], symbologies=old).barcodes, ())
        for result in (scan, supplied):
            barcode, = result.barcodes
            self.assertEqual(barcode.symbology, "HAN_XIN")
            self.assertIsNone(barcode.text_or_none)
            self.assertEqual(barcode.han_xin_info, HanXinInfo(b"\0\xff\x1d", False, 3, 3, 2, 0, False))

    def test_itf_real_checked_accessor_requires_active_tag_and_canonical_counted_digits(self):
        check = _load_library(None, operation="test_itf")[0].barry_barcode_itf
        record = _Record()
        record.symbology, record.votes, record.scanlines = 19, 2, 21
        pointer = ctypes.byref(record)
        self.assertFalse(check(None))
        for subtype, text in ((1, b"10012345000018"), (2, b"00123"), (2, b"10012345000017"),
                              (3, b"10012345000017")):
            with self.subTest(subtype=subtype, text=text):
                record.itf_info = _ItfInfo(subtype)
                ctypes.memset(ctypes.addressof(record) + _Record.text.offset, 0, _Record.text.size)
                record.text, record.text_length = text, len(text)
                accepted = check(pointer)
                self.assertTrue(accepted)
                self.assertEqual(ctypes.addressof(accepted.contents),
                                 ctypes.addressof(record) + _Record.itf_info.offset)
        for tag, subtype, text in ((5, 3, b"10012345000017"), (8, 1, b"00"), (9, 3, b"10012345000017"),
                                   (19, 0, b"00"), (19, 4, b"00"), (19, 1, b"10012345000017"),
                                   (19, 2, b"00A23"), (19, 3, b"10012345000018")):
            with self.subTest(tag=tag, subtype=subtype, text=text):
                record.symbology, record.itf_info = tag, _ItfInfo(subtype)
                ctypes.memset(ctypes.addressof(record) + _Record.text.offset, 0, _Record.text.size)
                record.text, record.text_length = text, len(text)
                self.assertFalse(check(pointer))

    def test_retail_real_checked_accessor_requires_tag_and_exact_counted_ascii(self):
        check = _load_library(None, operation="test_retail")[0].barry_barcode_ean_upc
        record = _Record()
        record.symbology, record.votes, record.scanlines = 18, 2, 21
        record.text = b"400638133393105"
        record.text_length = 15
        record.ean_upc_info = _EanUpcInfo(1, 2)
        pointer = check(ctypes.byref(record))
        self.assertTrue(pointer)
        self.assertEqual(ctypes.addressof(pointer.contents), ctypes.addressof(record) + _Record.ean_upc_info.offset)
        self.assertFalse(check(None))
        for obj, field, value in ((record, "symbology", 1), (record, "text_length", 14),
                                  (record, "text", b"40063813339310A"), (record.ean_upc_info, "subtype", 0),
                                  (record.ean_upc_info, "subtype", 5), (record.ean_upc_info, "supplement_length", 3)):
            with self.subTest(field=field, value=value):
                original = getattr(obj, field)
                setattr(obj, field, value)
                self.assertFalse(check(ctypes.byref(record)))
                setattr(obj, field, original)

    def test_dotcode_real_checked_accessor_rejects_malformed_counted_arm(self):
        check = _load_library(None, operation="test_dotcode")[0].barry_barcode_dotcode
        record = _Record()
        record.symbology, record.votes, record.scanlines = 17, 1, 0
        arm = record.dotcode_info
        arm.rows, arm.columns, arm.payload_length, arm.eci_count = 13, 12, 4, 1
        arm.payload[:4] = b"\0\xffA\0"
        arm.eci_controls[0] = _DotCodeECI(0, 899)
        pointer = ctypes.byref(record)
        self.assertTrue(check(pointer))
        for field, value in (("rows", 12), ("has_text", 1), ("gs1", 2), ("mask", 4),
                             ("payload_length", 3686), ("eci_count", 736),
                             ("sequence_index", 1), ("corrected_codewords", 739)):
            with self.subTest(field=field):
                old = getattr(arm, field)
                setattr(arm, field, value)
                self.assertFalse(check(pointer))
                setattr(arm, field, old)
        arm.eci_controls[0] = _DotCodeECI(5, 899)
        self.assertFalse(check(pointer))
        arm.eci_controls[0] = _DotCodeECI(0, 899)
        arm.payload[4] = 1
        self.assertFalse(check(pointer))
        arm.payload[4] = 0
        self.assertTrue(check(pointer))
        record.symbology = 16
        self.assertFalse(check(pointer))

    def test_databar_real_checked_accessor_rejects_noncanonical_counted_arm(self):
        check = _load_library(None, operation="test_databar")[0].barry_barcode_data_bar
        record = _Record()
        record.symbology, record.votes, record.scanlines = 16, 2, 21
        primary = b"0113112345678906"
        record.text = primary
        record.text_length = len(primary)
        good = _DataBarInfo(layout=4, data_rows=1, linkage=3, primary_length=len(primary),
                            secondary_offset=len(primary), packet_count=2, packet_bytes_length=5)
        good.packets[:2] = (_DataBarPacketSpan(0, 3, 1, 0), _DataBarPacketSpan(3, 2, 2, 0))
        good.packet_bytes[:5] = b"91A\x00\xff"
        record.data_bar_info = good
        pointer = check(ctypes.byref(record))
        self.assertTrue(pointer)
        self.assertEqual(ctypes.addressof(pointer.contents), ctypes.addressof(record) + _Record.data_bar_info.offset)
        self.assertFalse(check(None))
        for name, value in (("layout", 0), ("data_rows", 2), ("linkage", 2), ("packet_count", 55),
                            ("packet_bytes_length", 385), ("primary_length", 15), ("secondary_offset", 17),
                            ("reserved", 1)):
            with self.subTest(name=name):
                setattr(record.data_bar_info, name, value)
                self.assertFalse(check(ctypes.byref(record)))
                record.data_bar_info = good
        for i, span in ((0, _DataBarPacketSpan(1, 3, 1, 0)), (1, _DataBarPacketSpan(3, 2, 2, 1)),
                        (2, _DataBarPacketSpan(0, 0, 1, 0))):
            with self.subTest(i=i):
                record.data_bar_info.packets[i] = span
                self.assertFalse(check(ctypes.byref(record)))
                record.data_bar_info = good
        record.data_bar_info.packet_bytes[6] = 1
        self.assertFalse(check(ctypes.byref(record)))
        record.data_bar_info = good
        record.votes = 1
        self.assertFalse(check(ctypes.byref(record)))
        record.votes = 2
        record.symbology = 15
        self.assertFalse(check(ctypes.byref(record)))

    def test_maxicode_ctypes_stride_operations_selection_and_retained_details(self):
        from PIL import Image

        import barry
        from barry.geometry import polygon_iou
        from barry.results import result_to_dict
        from barry_testdata import _maxicode, _scenes

        carrier_payload, opaque_payload = b"A\x1dB", b"\xff\0"
        encoded = (
            _maxicode.encode(carrier_payload, mode=2, primary="001234567840007"),
            _maxicode.encode(opaque_payload, mode=4, eci=900001),
        )
        pitch, margin = 8, 24
        left, top = margin, margin
        bodies = []
        with Image.new("L", (2 * (32 * pitch + margin) + margin, 32 * pitch + 2 * margin), 255) as frame:
            for symbol in encoded:
                raster, body, geometry = _scenes._hex_label(symbol, pitch, 0)
                with raster, raster.resize(tuple(geometry["label_size"]), Image.Resampling.LANCZOS) as label:
                    frame.paste(label, (left, top))
                    bodies.append(tuple(value + (left, top)[idx % 2] for idx, value in enumerate(body)))
                    left += label.width + margin
            width, height = frame.size
            image = (frame.tobytes(), width, height, width)

        selected = barry.SymbologySelection(("MAXICODE",))
        with NativeScanner(max_participants=1) as scanner:
            retained = scanner.scan_gray(*image)
            carrier, opaque = sorted(retained.barcodes, key=lambda item: item.left)
            for barcode, body, payload in zip((carrier, opaque), bodies, (carrier_payload, opaque_payload)):
                self.assertEqual((barcode.symbology, barcode.votes, barcode.scanlines), ("MAXICODE", 1, 0))
                self.assertEqual(barcode.maxicode_info.payload_bytes, payload)
                self.assertGreaterEqual(polygon_iou(barcode.corners, body), .80)
            details = carrier.maxicode_info
            self.assertEqual((details.mode, details.postal_code, details.country_code, details.service_class),
                             (2, "001234567", "840", "007"))
            self.assertEqual(carrier.text, "A\x1dB")
            self.assertFalse(opaque.maxicode_info.has_text)
            self.assertEqual(opaque.maxicode_info.eci_controls, ((0, 900001),))
            snapshot = result_to_dict(retained)

            localized = scanner.find_regions_gray(*image, symbologies=selected)
            self.assertEqual(len(localized.regions), 2)
            for found, body in zip(sorted(localized.regions, key=lambda item: item.left), bodies):
                self.assertGreaterEqual(polygon_iou(found.corners, body), .80)
            supplied = scanner.decode_regions_gray(*image, localized.regions, symbologies=selected)
            self.assertEqual(supplied.localization_ms, 0)
            self.assertEqual([item.maxicode_info for item in sorted(supplied.barcodes, key=lambda item: item.left)],
                             [carrier.maxicode_info, opaque.maxicode_info])

            for selection in (tuple(name for name in barry.SUPPORTED_SYMBOLOGIES if name != "MAXICODE"), ()):
                self.assertFalse(any(item.symbology == "MAXICODE"
                                     for item in scanner.scan_gray(*image,
                                         symbologies=barry.SymbologySelection(selection)).barcodes))
            self.assertFalse(scanner.scan_gray(b"\xff" * 64, 8, 8, 8, symbologies=selected).barcodes)
        self.assertEqual(result_to_dict(retained), snapshot)

    @staticmethod
    def raster(*names):
        from barry import Region
        # Packed grids independently authored by the pinned Zint writer.
        source = (Path(__file__).resolve().parents[1] /
                  "src/rust/src/aztec/grid_vectors.rs").read_text()
        vectors = source.split('r#"\n', 1)[1].split('"#;', 1)[0]
        grids = {name: (int(side), bytes.fromhex(packed + ("0" if len(packed) % 2 else "")))
                 for name, side, packed in map(str.split, vectors.splitlines())}
        pitch = 4 if "full-32" in names else 8
        sides = [grids[name][0] * pitch for name in names]
        width, height = sum(sides) + 32 * (len(names) + 1), max(sides) + 64
        stride = width + 13
        pixels = bytearray(b"\xff" * ((height - 1) * stride + width))
        regions, left, top = [], 32, 32
        for name, size in zip(names, sides):
            side, packed = grids[name]
            for row in range(side):
                line = bytearray()
                for column in range(side):
                    bit = row * side + column
                    line.extend(bytes([0 if packed[bit // 8] & (128 >> (bit % 8)) else 255]) * pitch)
                for offset in range(pitch):
                    start = (top + row * pitch + offset) * stride + left
                    pixels[start:start + size] = line
            right, bottom = left + size, top + size
            corners = tuple(map(float, (left, top, right, top, right, bottom, left, bottom)))
            regions.append(Region(left, top, right, bottom, corners))
            left = right + 32
        return (bytes(pixels), width, height, stride), regions

    def test_aztec_multi_record_scan_localize_supplied_masks_and_reuse(self):
        import barry
        from barry.geometry import polygon_iou
        from barry.results import result_to_dict
        binary, text = b"\0\xffA\0", b"BARRY42"
        image, bodies = self.raster("compact-binary", "full-1")
        selection = {"symbologies": barry.SymbologySelection(("AZTEC",))}

        def assert_records(records):
            self.assertEqual(len(records), 2)
            for record, body, raw, compact in zip(sorted(records, key=lambda item: item.left),
                                                  bodies, (binary, text), (True, False)):
                self.assertEqual((record.symbology, record.votes, record.scanlines), ("AZTEC", 1, 0))
                self.assertGreaterEqual(polygon_iou(record.corners, body.corners), .80)
                self.assertIsNone(record.pdf417_info)
                self.assertEqual(record.aztec_info.payload_bytes, raw)
                self.assertEqual(record.aztec_info.compact, compact)
                self.assertEqual(record.aztec_info.has_text, not compact)
                self.assertEqual(record.text, "" if compact else "BARRY42")

        with NativeScanner(max_participants=1) as scanner:
            assert_records(scanner.scan_gray(*image).barcodes)
            assert_records(scanner.scan_gray(*image, **selection).barcodes)
            regions = scanner.find_regions_gray(*image, **selection).regions
            self.assertEqual(len(regions), 2)
            for actual, expected in zip(sorted(regions, key=lambda item: item.left), bodies):
                self.assertGreaterEqual(polygon_iou(actual.corners, expected.corners), .80)
            supplied = scanner.decode_regions_gray(*image, regions, **selection)
            self.assertEqual(supplied.localization_ms, 0)
            assert_records(supplied.barcodes)
            for excluded in ((), tuple(name for name in barry.SUPPORTED_SYMBOLOGIES if name != "AZTEC")):
                options = {"symbologies": barry.SymbologySelection(excluded)}
                self.assertFalse(scanner.scan_gray(*image, **options).barcodes)
                self.assertFalse(scanner.decode_regions_gray(*image, bodies, **options).barcodes)
            expired = scanner.scan_gray(*image, budget_ms=1, **selection)
            self.assertEqual(expired.stop_reason, "deadline")
            self.assertFalse(expired.barcodes)
            limited = scanner.scan_gray(*image, max_regions=1, **selection)
            self.assertEqual(limited.stop_reason, "region_limit")
            self.assertEqual(len(limited.barcodes), 1)
            long_image, _ = self.raster("full-32")
            retained = scanner.scan_gray(*long_image, **selection)
            self.assertEqual(retained.barcodes[0].aztec_info.payload_bytes, binary * 192)
            snapshot = result_to_dict(retained)
            short_image, _ = self.raster("utf8")
            short = scanner.scan_gray(*short_image, **selection).barcodes[0]
            self.assertEqual(short.text, "é")
            self.assertEqual(short.aztec_info.eci_controls, ((0, 26),))
            self.assertEqual(short.aztec_info.payload_bytes, b"\xc3\xa9")
            append_image, _ = self.raster("append")
            append = scanner.scan_gray(*append_image, **selection).barcodes[0].aztec_info
            self.assertEqual((append.sequence_index, append.sequence_count, append.sequence_id_bytes), (1, 4, b"ID42"))
            damaged, damaged_bodies = self.raster("beyond-radius")
            candidates = scanner.find_regions_gray(*damaged, **selection).regions
            self.assertTrue(any(polygon_iou(item.corners, damaged_bodies[0].corners) >= .80
                                for item in candidates))
            self.assertFalse(scanner.scan_gray(*damaged, **selection).barcodes)
            self.assertFalse(scanner.decode_regions_gray(*damaged, damaged_bodies, **selection).barcodes)
            rune, _ = self.raster("rune")
            self.assertFalse(scanner.scan_gray(*rune, **selection).barcodes)
            from barry_testdata import _aztec
            from barry_testdata.aztec_fixtures import scenes
            encoded = {"compact-text": _aztec.encode(text, compact=True, layers=1),
                       "compact-binary": _aztec.encode(binary, compact=True, layers=1)}
            for name, frame, truth in scenes(encoded):
                with frame:
                    if name != "mixed-qr":
                        continue
                    width, height = frame.size
                    mixed = scanner.scan_gray(frame.tobytes(), width, height, width)
                rows = {record.symbology: record for record in mixed.barcodes}
                self.assertEqual(len(mixed.barcodes), 2)
                self.assertEqual(set(rows), {"AZTEC", "QR_CODE"})
                self.assertEqual(rows["AZTEC"].aztec_info.payload_bytes, text)
                self.assertEqual(rows["QR_CODE"].text, "BARRY QR")
                self.assertIsNone(rows["QR_CODE"].aztec_info)
                self.assertGreaterEqual(polygon_iou(rows["AZTEC"].corners, truth[0]), .80)
                self.assertGreaterEqual(polygon_iou(rows["QR_CODE"].corners, truth[1]), .80)
        self.assertEqual(result_to_dict(retained), snapshot)

if __name__ == "__main__":
    unittest.main()
