# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Synthetic protocol tests; set BARRY_RAW_STDIN_BUILD_PROOF for the built Rust owner."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from raw_protocol import (ALL_FAMILIES, RAW_STDIN_TRANSPORT, ProcessConsumer, manifest_entry, protocol_path, request_options,
                          retained_itf_request_options, retained_linked_component_request_options,
                          retained_subtype_request_options, supported_mask, symbology_id, symbology_names,
                          validate_aztec_info, validate_data_bar_info, validate_dotcode_info,
                          validate_itf_info, validate_maxicode_info, validate_pdf417_info, validate_qr_info,
                          validate_ready, validate_result, validate_retained_itf_ready,
                          validate_retained_itf_result, validate_retained_linked_component_ready,
                          validate_retained_linked_component_result, validate_retained_linked_component_result_barcode,
                          validate_retained_pdf417_info, validate_retained_qr_info,
                          validate_retained_subtype_ready, validate_retained_subtype_result)

MATRIX_NULLS = {"qr_info": None, "data_matrix_info": None, "pdf417_info": None}
LIVE_MATRIX_NULLS = {**MATRIX_NULLS, "han_xin_info": None}


def pdf_record(payload=b'A', *, variant='full', has_text=True, eci=None, controls=None, retained=True):
    """Independent response fixture; the audit imports the retained-era form."""
    micro = variant == 'micro'
    return {'text': payload.decode({None: 'ascii', 3: 'latin1', 26: 'utf-8'}[eci]) if has_text else '',
            'symbology': 'MICROPDF417' if micro and retained else 'PDF417',
            'corners': [0., 0., 100., 0., 100., 100., 0., 100.],
            'left': 0, 'top': 0, 'right': 100, 'bottom': 100,
            'votes': 1, 'scanlines': 0, 'fit_error': 0.,
            'qr_info': None, 'data_matrix_info': None,
            'pdf417_info': {'payload_bytes': list(payload), 'has_text': has_text,
                            'variant': variant, 'rows': 11 if micro else 12,
                            'columns': 1 if micro else 3, 'error_correction_level': None if micro else 2,
                            'error_correction_codewords': 7 if micro else 8, 'corrected_codewords': 0,
                            'eci': eci, 'eci_controls': ([[0, 927, eci]] if eci is not None else [])
                                if controls is None else controls,
                            'reader_initialization': False, 'macro_info': None}}


class PdfProtocolTests(unittest.TestCase):
    def test_byte_only_payload_and_nonzero_correction_are_valid(self):
        for variant in ('full', 'compact', 'micro'):
            barcode = pdf_record(b'\x00\xff\x80\x1d  ', variant=variant, has_text=False, retained=False)
            barcode['pdf417_info']['corrected_codewords'] = 3
            validate_pdf417_info(barcode)
            barcode['text'] = 'guessed'
            with self.assertRaises(ValueError):
                validate_pdf417_info(barcode)

    def test_required_only_for_stacked_types_and_exact_field_membership(self):
        validate_pdf417_info({'symbology': 'QR_CODE'})
        for info in (None, {}, {'payload_bytes': []}):
            barcode = pdf_record()
            barcode['pdf417_info'] = info
            with self.subTest(info=info), self.assertRaises(ValueError):
                validate_pdf417_info(barcode)
        barcode = pdf_record()
        barcode['symbology'] = 'CODE_93'
        with self.assertRaises(ValueError):
            validate_pdf417_info(barcode)

    def test_strict_text_uses_charset_segments_not_last_charset_for_whole_payload(self):
        barcode = pdf_record(b'\xe9\xc3\xa9', has_text=False)
        barcode['text'] = 'éé'
        barcode['pdf417_info'].update(has_text=True, eci=26, eci_controls=[[0, 927, 3], [1, 927, 26]])
        validate_pdf417_info(barcode)
        barcode['pdf417_info']['eci_controls'][1][0] = 2
        with self.assertRaises(ValueError):
            validate_pdf417_info(barcode)
        for payload, eci in ((b'\xe9', None), (b'\xff', 26)):
            invalid = pdf_record(payload, has_text=False, eci=eci)
            invalid['pdf417_info']['has_text'] = True
            with self.assertRaises(ValueError):
                validate_pdf417_info(invalid)

    def test_eci_interpretations_preserve_offsets_and_do_not_invent_text(self):
        barcode = pdf_record(b'A', has_text=False, controls=[[0, 925, 811799], [1, 926, 900]])
        validate_pdf417_info(barcode)
        barcode['pdf417_info']['has_text'] = True
        barcode['text'] = 'A'
        with self.assertRaises(ValueError):
            validate_pdf417_info(barcode)
        for controls in ([[1, 925, 810900], [0, 927, 3]], [[0, 925, 810899]],
                         [[0, 926, 810900]], [[0, 927, 900]], [[2, 927, 3]]):
            with self.subTest(controls=controls), self.assertRaises(ValueError):
                validate_pdf417_info(pdf_record(b'A', has_text=False, controls=controls))

    def test_layout_variant_type_and_correction_bounds(self):
        from copy import deepcopy
        for variant, changes in (('full', {'variant': 'micro'}), ('micro', {'rows': 12}),
                                 ('full', {'error_correction_codewords': 7}),
                                 ('micro', {'error_correction_level': 0}),
                                 ('full', {'corrected_codewords': 9}),
                                 ('full', {'rows': True}), ('full', {'rows': 90, 'columns': 30})):
            barcode = pdf_record(variant=variant, retained=False)
            barcode['pdf417_info'].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_pdf417_info(barcode)
        for field in ('qr_info', 'data_matrix_info'):
            barcode = deepcopy(pdf_record())
            barcode[field] = {}
            with self.assertRaises(ValueError):
                validate_pdf417_info(barcode)

    def test_macro_raw_optional_fields_and_numeric_sentinel(self):
        barcode = pdf_record()
        macro = {'segment_index': 99998, 'file_id': 'FILE', 'last_segment': True,
                 'optional_fields': [923, 0, 1, 923, 1, 12]}
        barcode['pdf417_info']['macro_info'] = macro
        validate_pdf417_info(barcode)
        macro['optional_fields'] = [923, 1, 902, 927, 26, 12, 900, 1, 913, 255, 927, 26, 1]
        validate_pdf417_info(barcode)
        for words in ([0, 1], [923, 7, 1], [923, 0], [923, 0, 1, 923, 0, 2],
                      [923, 1, 2], [923, 1, 928]):
            macro['optional_fields'] = words
            with self.subTest(words=words), self.assertRaises(ValueError):
                validate_pdf417_info(barcode)
        macro.update(optional_fields=[], segment_index=99999)
        with self.assertRaises(ValueError):
            validate_pdf417_info(barcode)

    def test_subtype_is_derived_from_variant_and_retired_family_is_historical_only(self):
        for variant, own, sibling in (("full", 1, 2), ("compact", 1, 2), ("micro", 2, 1)):
            barcode = pdf_record(variant=variant, retained=False)
            with self.subTest(variant=variant):
                validate_pdf417_info(barcode, request_options(0, 0x800, 15, 0, 32, pdf417_subtypes=own))
                for family, subtypes in ((0x800, sibling), (0x800, 0), (0, own)):
                    request = request_options(0, family, 15, 0, 32, pdf417_subtypes=subtypes)
                    with self.assertRaisesRegex(ValueError, "outside the original selection"):
                        validate_pdf417_info(barcode, request)
        historical = pdf_record(variant="micro")
        validate_retained_pdf417_info(historical)
        with self.assertRaisesRegex(ValueError, "retired"):
            validate_pdf417_info(historical)
        with self.assertRaisesRegex(ValueError, "variant/family"):
            validate_retained_pdf417_info({**historical, "symbology": "PDF417"})


def qr_record(subtype="MICRO_QR", version=1, level="DETECTION_ONLY", mask=0):
    return {"symbology": "QR_CODE", "text": "12345", "votes": 1, "scanlines": 0, "fit_error": 0.0,
            "left": 0, "top": 0, "right": 1, "bottom": 1, "corners": [0, 0, 1, 0, 1, 1, 0, 1],
            "qr_info": {"subtype": subtype, "version": version, "error_correction": level, "mask": mask,
                        "corrected_codewords": 0, "fnc1": 0, "application_indicator": -1,
                        "sequence_index": -1, "sequence_count": 0, "sequence_parity": -1}}


class QrProtocolTests(unittest.TestCase):
    def test_physical_version_level_and_mask_classes(self):
        for version, levels in enumerate((("DETECTION_ONLY",), ("L", "M"), ("L", "M"), ("L", "M", "Q")), 1):
            for level in levels:
                validate_qr_info(qr_record(version=version, level=level, mask=3))
        validate_qr_info(qr_record("MODEL_1", 14, "H", 7))
        validate_qr_info(qr_record("MODEL_2", 40, "H", 7))
        for changes in (
            {"subtype": 3}, {"subtype": "MICROPDF417"}, {"version": True}, {"version": 0}, {"version": 5},
            {"error_correction": "L"}, {"version": 2, "error_correction": "Q"},
            {"version": 3, "error_correction": "Q"}, {"version": 4, "error_correction": "H"},
            {"version": 2}, {"mask": 4}, {"corrected_codewords": 1}, {"fnc1": 1},
            {"sequence_index": 0, "sequence_count": 2, "sequence_parity": 1},
            {"subtype": "MODEL_1", "version": 15, "error_correction": "L"},
            {"subtype": "MODEL_2", "version": 41, "error_correction": "L"}, {"subtype": "MODEL_1"},
        ):
            barcode = qr_record()
            barcode["qr_info"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_qr_info(barcode)

    def test_historical_metadata_never_gains_a_subtype(self):
        barcode = qr_record("MODEL_2", 40, "H", 7)
        with self.assertRaises(ValueError):
            validate_retained_qr_info(barcode)
        del barcode["qr_info"]["subtype"]
        validate_retained_qr_info(barcode)
        with self.assertRaises(ValueError):
            validate_qr_info(barcode)


def aztec_record(payload=b"A", *, text="A", has_text=True, eci_controls=()):
    """Independent protocol fixture; counted arrays contain unsigned bytes."""
    return {**LIVE_MATRIX_NULLS, "symbology": "AZTEC", "votes": 1, "scanlines": 0, "text": text,
            "maxicode_info": None,
            "data_bar_info": None,
            "dotcode_info": None, "ean_upc_info": None,
            "itf_info": None,
            "aztec_info": {"payload_bytes": list(payload), "has_text": has_text,
                           "compact": True, "layers": 1, "data_codewords": 9,
                           "corrected_codewords": 0, "mode_corrected_codewords": 0,
                           "eci_controls": list(eci_controls), "gs1": False,
                           "reader_initialization": False, "sequence_index": -1,
                           "sequence_count": 0, "sequence_id_bytes": []}}


class AztecProtocolTests(unittest.TestCase):
    def test_counted_controls_and_text_projection(self):
        for record in (
            aztec_record(b"", text=""),
            aztec_record(b"\x00\xffA\x00", text="", has_text=False),
            aztec_record(b"\xc3\xa9", text="é", eci_controls=([0, 26],)),
            aztec_record(b"A\xff\xc3\xa9", text="Aÿé", eci_controls=([1, 3], [2, 26])),
            aztec_record(b"B", text="", has_text=False, eci_controls=([1, 999999],)),
        ):
            with self.subTest(record=record):
                validate_aztec_info(record)
        record = aztec_record()
        record["aztec_info"].update(sequence_count=26, sequence_index=25, sequence_id_bytes=[0, 255])
        validate_aztec_info(record)

    def test_malformed_arrays_and_wrong_tags_rejected(self):
        for changes in (
            {"payload_bytes": [True]}, {"payload_bytes": [-1]}, {"payload_bytes": [256]},
            {"sequence_id_bytes": [1]}, {"sequence_count": 1, "sequence_index": 0},
            {"sequence_count": 2, "sequence_index": 2},
            {"payload_bytes": [0] * 8192, "sequence_id_bytes": [1]},
            {"eci_controls": [[0, 26]] * 1665}, {"eci_controls": [[1, 3], [0, 26]]},
            {"eci_controls": [[2, 26]]}, {"eci_controls": [[0, 1000000]]},
            {"eci_controls": [[0, 999999]]}, {"has_text": False},
            {"layers": 5}, {"compact": 1}, {"data_codewords": 15},
            {"corrected_codewords": 9}, {"mode_corrected_codewords": 6},
        ):
            with self.subTest(changes=list(changes)), self.assertRaises(ValueError):
                record = aztec_record()
                record["aztec_info"].update(changes)
                validate_aztec_info(record)
        for record in ({"symbology": "QR_CODE"}, {**aztec_record(), "symbology": "QR_CODE"},
                       {**aztec_record(), "aztec_info": None}, {**aztec_record(), "votes": 2}):
            with self.subTest(record=record), self.assertRaises(ValueError):
                validate_aztec_info(record)
        validate_aztec_info({"symbology": "QR_CODE", "aztec_info": None})


def maxicode_record():
    return {**LIVE_MATRIX_NULLS, "symbology": "MAXICODE", "votes": 1, "scanlines": 0,
            "text": "A\x1dB", "aztec_info": None,
            "data_bar_info": None,
            "dotcode_info": None, "ean_upc_info": None,
            "itf_info": None,
            "maxicode_info": {"mode": 2, "payload_bytes": [65, 29, 66], "has_text": True,
                              "postal_code": "001234567", "country_code": "840", "service_class": "007",
                              "primary_corrected_codewords": 0, "secondary_corrected_codewords": 1,
                              "eci_controls": [], "sequence_index": -1, "sequence_count": 0}}


class MaxiCodeProtocolTests(unittest.TestCase):
    def test_carrier_strings_and_append_are_exact(self):
        record = maxicode_record()
        for metadata in ({"mode": 2}, {"mode": 3, "postal_code": "AB12  "},
                         {"mode": 5, "postal_code": None, "country_code": None, "service_class": None,
                          "secondary_corrected_codewords": 56, "sequence_count": 8, "sequence_index": 7}):
            with self.subTest(metadata=metadata):
                validate_maxicode_info({**record, "maxicode_info": {**record["maxicode_info"], **metadata}})
        for metadata in ({"postal_code": 1234567}, {"postal_code": "𝟘"}, {"mode": 3, "postal_code": "AB12"},
                         {"mode": 6}, {"country_code": "84"}, {"service_class": 7},
                         {"sequence_index": 0}, {"sequence_count": 2, "sequence_index": 2},
                         {"primary_corrected_codewords": 11}, {"secondary_corrected_codewords": 41}):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                validate_maxicode_info({**record, "maxicode_info": {**record["maxicode_info"], **metadata}})

    def test_preserves_unsupported_and_invalid_encoding_as_bytes(self):
        record = maxicode_record()
        info = record["maxicode_info"]
        info.update(payload_bytes=[255, 195, 169, 0], eci_controls=[[1, 26]])
        record["text"] = "ÿé\x00"
        validate_maxicode_info(record)
        record["text"] = ""
        info.update(has_text=False)
        for controls in ([[0, 26]], [[4, 900001]]):
            info["eci_controls"] = controls
            validate_maxicode_info(record)
        for controls in ([[5, 26]], [[3, 26], [1, 3]], [[0, True]]):
            info["eci_controls"] = controls
            with self.assertRaises(ValueError):
                validate_maxicode_info(record)
        info.update(payload_bytes=[], eci_controls=[], has_text=True)
        validate_maxicode_info(record)


def databar_record(*, retained=False):
    """ISO 24723 example, with no GS between predefined AI 01 and the upper."""
    matrix_nulls = MATRIX_NULLS if retained else LIVE_MATRIX_NULLS
    return {**matrix_nulls, "symbology": "GS1_DATABAR", "votes": 2, "scanlines": 21,
            "text": "01131123456789061701061510A123456", "aztec_info": None, "maxicode_info": None,
            "dotcode_info": None, "ean_upc_info": None,
            "itf_info": None,
            "data_bar_info": {"layout": "LIMITED", "data_rows": 1, "linkage": "CC_A",
                              "primary_length": 16, "secondary_offset": 16, "extra_packets": []}}


def han_xin_record(payload=b"A", *, text="A", has_text=True, controls=None, **physical):
    return {"symbology": "HAN_XIN", "text": text, "votes": 1, "scanlines": 0,
            "han_xin_info": {"payload_bytes": list(payload), "has_text": has_text,
                             "eci_controls": [] if controls is None else controls, "gs1": False,
                             "version": 1, "level": 1, "mask": 0, "corrected_codewords": 0, **physical}}


EXECUTION = {"available_cpus": 4, "participant_limit": 2, "pool_helpers": 3,
             "participants_used": 2, "peak_participants": 2}


def ready_info(operation="scan", capability=ALL_FAMILIES):
    return {"ready": True, "operation": operation, "protocol_version": 11,
            "options_contract": 6, "supported_symbologies": capability,
            "execution": {**EXECUTION, "participants_used": 0, "peak_participants": 0}}


WIRE_ECHO = (
    "    budget,enabled,subtypes,policy,itf,mn,mx,qr,pdf,db,linked,cap=map(int,fields[3:15])\n"
    "    response['request_options']={'protocol_version':11,'options_contract':6,'budget_ms':budget,"
    "'enabled_mask':enabled,'ean_upc_subtypes':subtypes,'supplement_policy':policy,"
    "'itf_subtypes':itf,'itf_min_length':mn,'itf_max_length':mx,"
    "'qr_subtypes':qr,'pdf417_subtypes':pdf,'databar_subtypes':db,"
    "'databar_read_linked_component':linked,'max_regions':cap}\n"
)


class ResultProtocolTests(unittest.TestCase):
    @staticmethod
    def response(options, *barcodes):
        nullable = dict.fromkeys(("aztec_info", "maxicode_info", "data_bar_info", "dotcode_info",
                                 "ean_upc_info", "itf_info"))
        matrix_nulls = LIVE_MATRIX_NULLS if options["protocol_version"] == 11 else MATRIX_NULLS
        return {"barcodes": [{**matrix_nulls, **nullable, **barcode} for barcode in barcodes],
                "request_options": options,
                "complete": True, "stop_reason": "complete", "elapsed_ms": 1, "localization_ms": 0,
                "execution": EXECUTION}

    def test_all_new_words_are_type_and_value_exact_before_reading_payload(self):
        options = request_options(500, 0, 15, 0, 32, qr_subtypes=1, pdf417_subtypes=1, databar_subtypes=1)
        result = self.response(options)
        self.assertIs(validate_result(result, "scan", options), result)
        for key in ("qr_subtypes", "pdf417_subtypes", "databar_subtypes", "databar_read_linked_component"):
            for echo in ({**options, key: True}, {**options, key: 0},
                         {name: value for name, value in options.items() if name != key}):
                with self.subTest(key=key, echo=echo), self.assertRaisesRegex(RuntimeError, "options identity"):
                    validate_result({**result, "request_options": echo, "barcodes": [None]}, "scan", options)

    def test_disabled_nonmatrix_family_and_missing_nullable_arms_fail_closed(self):
        enabled = request_options(0, 0x10, 15, 0, 32)
        record = {"symbology": "CODE_128", "text": "same pixels"}
        result = self.response(enabled, record)
        self.assertIs(validate_result(result, "scan", enabled), result)
        disabled = request_options(0, 0, 15, 0, 32)
        with self.assertRaisesRegex(ValueError, "outside the original selection"):
            validate_result(self.response(disabled, record), "scan", disabled)
        wire = result["barcodes"][0]
        for arm in (key for key in wire if key.endswith("_info")):
            incomplete = {key: value for key, value in wire.items() if key != arm}
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                validate_result({**result, "barcodes": [incomplete]}, "scan", enabled)

    def test_qr_and_pdf_sibling_mismatches_reject_the_entire_result(self):
        options = request_options(0, 0xa00, 15, 0, 32, qr_subtypes=4, pdf417_subtypes=2)
        qr, pdf = qr_record(), pdf_record(variant="micro", retained=False)
        result = self.response(options, qr, pdf)
        self.assertIs(validate_result(result, "scan", options), result)
        for rejected in (qr_record("MODEL_2", 1, "L"), pdf_record(), pdf_record(variant="micro")):
            with self.subTest(rejected=rejected), self.assertRaises(ValueError):
                validate_result(self.response(options, qr, pdf, rejected), "scan", options)
        for mask, qr_subtypes in ((0xa00, 0), (0x800, 4)):
            excluded = {**options, "enabled_mask": mask, "qr_subtypes": qr_subtypes}
            with self.assertRaises(ValueError):
                validate_result(self.response(excluded, pdf, qr), "scan", excluded)

    def test_databar_ambiguous_layouts_use_intersection_not_request_labels(self):
        for layout, rows, accepted, rejected in (
            ("OMNIDIRECTIONAL_OR_TRUNCATED", 1, (1, 2, 3), (0, 4, 16)),
            ("STACKED_UNSPECIFIED", 2, (4, 8, 12), (0, 2, 16)),
            ("STACKED", 2, (4,), (0, 8)),
            ("STACKED_OMNIDIRECTIONAL", 2, (8,), (0, 4)),
            ("LIMITED", 1, (16,), (0, 1)),
            ("EXPANDED", 1, (32,), (0, 64)),
            ("EXPANDED_STACKED", 2, (64,), (0, 32)),
        ):
            barcode = databar_record()
            barcode["data_bar_info"].update(layout=layout, data_rows=rows)
            for subtypes in accepted + rejected:
                with self.subTest(layout=layout, subtypes=subtypes):
                    options = request_options(0, 0x8000, 15, 0, 32, databar_subtypes=subtypes)
                    response = self.response(options, barcode)
                    if subtypes in accepted:
                        self.assertEqual(validate_result(response, "scan", options)["barcodes"],
                                         [barcode])
                        self.assertEqual(barcode["data_bar_info"]["layout"], layout)
                    else:
                        with self.assertRaisesRegex(ValueError, "outside the original selection"):
                            validate_result(response, "scan", options)

    def test_linked_component_result_respects_the_request_without_changing_record_construction(self):
        off = request_options(0, 0x8000, 15, 0, 32, databar_read_linked_component=0)
        on = request_options(0, 0x8000, 15, 0, 32)
        self.assertEqual(on["databar_read_linked_component"], 1)
        for linkage in ("CC_A", "CC_B"):
            barcode = databar_record()
            barcode["data_bar_info"]["linkage"] = linkage
            validate_data_bar_info(barcode)
            for operation in ("scan", "decode_regions"):
                self.assertEqual(validate_result(self.response(on, barcode), operation, on)["barcodes"], [barcode])
                with self.assertRaisesRegex(ValueError, "linked component"):
                    validate_result(self.response(off, barcode), operation, off)
        for linkage in ("LINKED_UNREAD", "STANDALONE"):
            primary = databar_record()
            primary["text"] = primary["text"][:16]
            primary["data_bar_info"].update(linkage=linkage, secondary_offset=None)
            result = self.response(off, primary)
            self.assertIs(validate_result(result, "scan", off), result)

    def test_retained_raw9_preserves_its_literal_identity_and_never_matches_live_options(self):
        historical = retained_subtype_request_options(500, 0x8000, 15, 0, 32, databar_subtypes=16)
        live = request_options(500, 0x8000, 15, 0, 32, databar_subtypes=16)
        self.assertEqual(historical, {**{k: v for k, v in live.items() if k != "databar_read_linked_component"},
                                      "protocol_version": 9, "options_contract": 5})
        response = self.response(historical, databar_record(retained=True))
        self.assertIs(validate_retained_subtype_result(response, "scan", historical), response)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_retained_subtype_result({**response, "request_options": {
                **historical, "databar_read_linked_component": 1}}, "scan", historical)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_result(response, "scan", live)
        with self.assertRaisesRegex(ValueError, "expected request identity"):
            validate_result(response, "scan", historical)
        old_ready = {**ready_info(capability=0x7ee70), "protocol_version": 9, "options_contract": 5,
                     "abi_version": 14, "bridge_version": 10}
        self.assertIs(validate_retained_subtype_ready(old_ready, "scan", "java"), old_ready)
        with self.assertRaisesRegex(ValueError, "raw11 readiness"):
            validate_ready(old_ready, "scan", "java")

    def test_retained_raw8_has_its_literal_selection_and_family_namespace(self):
        old = retained_itf_request_options(500, 0x7fe70, 15, 0, 32,
                                           itf_subtypes=2, itf_min_length=5, itf_max_length=5)
        self.assertEqual(old, {"protocol_version": 8, "options_contract": 4, "budget_ms": 500,
                               "enabled_mask": 0x7fe70, "ean_upc_subtypes": 15, "supplement_policy": 0,
                               "itf_subtypes": 2, "itf_min_length": 5, "itf_max_length": 5, "max_regions": 32})
        historical_qr = qr_record("MODEL_2", 1, "L")
        del historical_qr["qr_info"]["subtype"]
        result = self.response(old, historical_qr, pdf_record(variant="micro"), {
            "symbology": "ITF", "text": "00123", "votes": 2, "scanlines": 3,
            "itf_info": {"subtype": "IATA_2_OF_5"}})
        self.assertIs(validate_retained_itf_result(result, "scan", old), result)
        new = request_options(500, ALL_FAMILIES, 15, 0, 32)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_result(result, "scan", new)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_retained_itf_result({**result, "request_options": {**old, "qr_subtypes": 7}}, "scan", old)

    def test_retained_epochs_reject_new_capability_even_for_geometry_and_empty_decodes(self):
        readiness = ready_info()
        for protocol, contract, mask, abi, bridge, build, ready, result in (
            (8, 4, 0x7fe70, 13, 9, retained_itf_request_options, validate_retained_itf_ready,
             validate_retained_itf_result),
            (9, 5, 0x7ee70, 14, 10, retained_subtype_request_options, validate_retained_subtype_ready,
             validate_retained_subtype_result),
            (10, 6, 0x7ee70, 15, 11, retained_linked_component_request_options,
             validate_retained_linked_component_ready, validate_retained_linked_component_result),
        ):
            with self.subTest(protocol=protocol):
                old = {**readiness, "protocol_version": protocol, "options_contract": contract,
                       "supported_symbologies": mask, "abi_version": abi, "bridge_version": bridge}
                self.assertIs(ready(old, "scan", "java"), old)
                self.assertEqual(supported_mask("rust", protocol_version=protocol), mask)
                self.assertNotIn("HAN_XIN", symbology_names(mask, protocol_version=protocol))
                with self.assertRaises(ValueError):
                    ready({**old, "supported_symbologies": 0xfee70}, "scan", "java")
                with self.assertRaises(ValueError):
                    build(500, 0x80000, 15, 0, 32)
                with self.assertRaises(ValueError):
                    symbology_id("HAN_XIN", protocol_version=protocol)
                options = build(500, 0x10, 15, 0, 32)
                plain = {"symbology": "CODE_128", "text": "old"}
                snapshot = self.response(options, plain)
                self.assertIs(result(snapshot, "scan", options), snapshot)
                with self.assertRaisesRegex(ValueError, "han_xin_info"):
                    result(self.response(options, {**plain, "han_xin_info": None}), "scan", options)
                with self.assertRaisesRegex(ValueError, "unknown symbology"):
                    result(self.response(options, {**plain, "symbology": "HAN_XIN"}), "scan", options)
                wrong_mask = {**options, "enabled_mask": 0x80000}
                with self.assertRaisesRegex(ValueError, "mask bits"):
                    result(self.response(wrong_mask), "scan", wrong_mask)
                geometry = {key: value for key, value in self.response(wrong_mask).items()
                            if key not in ("barcodes", "localization_ms")}
                with self.assertRaisesRegex(ValueError, "mask bits"):
                    result({**geometry, "regions": []}, "find_regions", wrong_mask)

    def test_raw10_and_raw11_share_the_options_contract_not_the_epoch(self):
        old = retained_linked_component_request_options(1000, 0x7ee70, 15, 1, 32)
        current = request_options(1000, 0x7ee70, 15, 1, 32)
        self.assertEqual({**old, "protocol_version": 11}, current)
        result = self.response(old, databar_record(retained=True))
        validate_retained_linked_component_result_barcode(result["barcodes"][0], old)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_result(result, "scan", current)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_retained_linked_component_result({**result, "request_options": current}, "scan", old)
        off = {**old, "databar_read_linked_component": 0}
        with self.assertRaisesRegex(ValueError, "linked component"):
            validate_retained_linked_component_result({**result, "request_options": off}, "scan", off)

    def test_han_xin_gs1_controls_and_native_text_preserve_exact_payloads(self):
        options = request_options(500, 0x80000, 15, 0, 32)
        records = (
            han_xin_record(b"\x1d001\x1d\x1d", text="\x1d001\x1d\x1d", gs1=True),
            han_xin_record(b"", text="", gs1=True),
            han_xin_record(b"", text="", controls=[[0, 999999]]),
            han_xin_record(b"A\xd6\xd0\0", text="A中\0"),
            han_xin_record(b"A\xd6\xd0\0", text="", has_text=False),
            han_xin_record(b"0\xc3\xa9\x00", text="0é\0", controls=[[1, 999999], [1, 26], [4, 899]]),
            han_xin_record(b"\x00\xff", text="", has_text=False, controls=[[0, 26]]),
            han_xin_record(b"\x00A", text="A", controls=[[0, 25]]),
        )
        response = self.response(options, *records)
        self.assertIs(validate_result(response, "scan", options), response)
        self.assertIs(validate_result(response, "decode_regions", options), response)
        with self.assertRaisesRegex(RuntimeError, "options identity"):
            validate_result({**response, "request_options": {**options, "enabled_mask": 0xfee70}}, "scan", options)
        with self.assertRaisesRegex(ValueError, "outside the original selection"):
            disabled = {**options, "enabled_mask": 0x7ee70}
            validate_result({**response, "request_options": disabled}, "scan", disabled)

    def test_han_xin_rejects_malformed_typed_arm_and_text(self):
        options = request_options(500, 0x80000, 15, 0, 32)
        baseline = han_xin_record(b"001", text="001", corrected_codewords=4)
        for details in (
            {"payload_bytes": [True]}, {"payload_bytes": [256]}, {"payload_bytes": [1] * 46},
            {"has_text": 1}, {"version": True}, {"version": 85}, {"level": 0},
            {"level": 5}, {"mask": 4}, {"corrected_codewords": 5},
            {"eci_controls": [[3, 26], [2, 26]]}, {"eci_controls": [[4, 26]]},
            {"eci_controls": [[False, 26]]}, {"eci_controls": [[0, 1000000]]},
            {"eci_controls": [(0, 26)]}, {"eci_controls": [[0, 26]] * 15},
            {"eci_controls": [[0, 999999]] * 6},
            {"eci_controls": [[0, 26]], "gs1": True}, {"gs1": 0}, {"unknown": 1},
        ):
            with self.subTest(details=details), self.assertRaisesRegex(ValueError, "Han Xin"):
                malformed = {**baseline, "han_xin_info": {**baseline["han_xin_info"], **details}}
                validate_result(self.response(options, malformed), "scan", options)
        for malformed in (
            {**baseline, "han_xin_info": None},
            {**baseline, "votes": 2},
            {**baseline, "text": "01"},
            {**baseline, "text": "\ud800"},
            {**baseline, "text": "0" * 85},
            han_xin_record(b"001", text="", has_text=False),
            han_xin_record(b"\xff", text="\ufffd", controls=[[0, 26]]),
            han_xin_record(b"A", text="A", controls=[[0, 899]]),
            han_xin_record(b"$", text="$", controls=[[0, 170]]),
        ):
            with self.subTest(malformed=malformed), self.assertRaisesRegex(ValueError, "Han Xin"):
                validate_result(self.response(options, malformed), "scan", options)
        options = {**options, "enabled_mask": 0x10}
        with self.assertRaisesRegex(ValueError, "non-Han Xin"):
            validate_result(self.response(options, {**baseline, "symbology": "CODE_128"}), "scan", options)

    def test_han_xin_maximum_banks_keep_their_own_version_and_level_bounds(self):
        options = request_options(0, 0x80000, 15, 0, 32)
        count = 7827
        numeric = han_xin_record(b"0" * count, text="0" * count, version=84, corrected_codewords=622)
        eci_only = han_xin_record(b"", text="", controls=[[0, 26]] * 2176, version=84)
        corrected = han_xin_record(version=84, level=4, corrected_codewords=2332)
        result = self.response(options, numeric, eci_only, corrected)
        self.assertIs(validate_result(result, "scan", options), result)
        for original, field, value in ((numeric, "payload_bytes", [48] * (count + 1)),
                                       (eci_only, "eci_controls", [[0, 26]] * 2177),
                                       (corrected, "corrected_codewords", 2333),
                                       (numeric, "level", 2)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Han Xin"):
                malformed = {**original, "han_xin_info": {**original["han_xin_info"], field: value}}
                validate_result(self.response(options, malformed), "scan", options)

    def test_han_xin_result_extensions_do_not_escape_to_find_regions(self):
        options = request_options(0, 0x80000, 15, 0, 32)
        geometry = {"left": 0, "top": 0, "right": 1, "bottom": 1,
                    "corners": [0, 0, 1, 0, 1, 1, 0, 1]}
        result = {"regions": [geometry], "request_options": options, "complete": True,
                  "stop_reason": "complete", "elapsed_ms": 1, "execution": EXECUTION}
        self.assertIs(validate_result(result, "find_regions", options), result)
        for arm in (None, han_xin_record()["han_xin_info"]):
            with self.subTest(arm=arm), self.assertRaisesRegex(RuntimeError, "geometry-only"):
                validate_result({**result, "regions": [{**geometry, "han_xin_info": arm}]},
                                "find_regions", options)


class ConsumerProtocolTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="barry-protocol-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.entry = manifest_entry("000001", b"\xff", 1, 1, 1, self.root)

    def command(self, *, operation="scan", acknowledgment=None, prefix="", request="", ready=True,
                barcode=None, no_barcodes=False, echo=True):
        if acknowledgment is None:
            acknowledgment = ready_info(operation)
        response = {"complete": True, "stop_reason": "complete", "elapsed_ms": 1.25,
                    "outer_elapsed_ms": 2.5, "localization_ms": 0.5,
                    "barcodes": [] if no_barcodes else [barcode if barcode is not None else
                                 {**LIVE_MATRIX_NULLS, "symbology": "CODE_128", "text": "\x00\n\u00ff exact  ",
                                  "aztec_info": None,
                                  "maxicode_info": None, "data_bar_info": None, "dotcode_info": None,
                                  "ean_upc_info": None, "itf_info": None}],
                    "execution": EXECUTION}
        if operation == "find_regions":
            for key in ("barcodes", "localization_ms"):
                del response[key]
            response["regions"] = []
        code = (
            "import json,sys,time\nfrom pathlib import Path\n" + prefix + "\n"
            + ("print(" + repr(json.dumps(acknowledgment)) + ",flush=True)\n" if ready else "")
            + "for line in sys.stdin.buffer:\n"
            + "    fields=line.decode('utf-8').rstrip('\\n').split('\\t')\n"
            + "    Path(" + repr(str(self.root / "request.json")) + ").write_text(json.dumps(fields))\n"
            + "    response=json.loads(" + repr(json.dumps(response)) + ")\n"
            + (WIRE_ECHO if echo else "")
            + ("    " + request + "\n" if request else "")
            + "    print(json.dumps(response),flush=True)\n"
        )
        return [sys.executable, "-u", "-c", code, *(["--ready"] if ready else [])]

    def consumer(self, command, **kwargs):
        consumer = ProcessConsumer(command, **kwargs)
        self.addCleanup(consumer.close)
        return consumer

    def test_readiness_waits_for_initialization_without_request_or_inference(self):
        initialized = self.root / "initialized"
        consumer = self.consumer(
            self.command(prefix="time.sleep(0.05)\nPath(" + repr(str(initialized)) + ").touch()"),
            initialization_timeout=3, request_timeout=0.5)
        self.assertTrue(initialized.exists())
        self.assertFalse((self.root / "request.json").exists())
        result = consumer.scan(self.entry, budget_ms=400, max_regions=32)
        self.assertEqual(result["outer_elapsed_ms"], 2.5)
        self.assertEqual(result["elapsed_ms"], 1.25)
        self.assertEqual(result["barcodes"][0]["text"], "\x00\n\u00ff exact  ")
        self.assertGreaterEqual(result["transport_wall_ms"], 0)

    def test_each_operation_acknowledgment_and_request_shape(self):
        for operation in ("scan", "find_regions", "decode_regions"):
            with self.subTest(operation=operation):
                consumer = self.consumer(self.command(operation=operation), operation=operation,
                                         initialization_timeout=3, request_timeout=1)
                options = {"itf_subtypes": 2, "itf_min_length": 5, "itf_max_length": -1,
                           "qr_subtypes": 1, "pdf417_subtypes": 2, "databar_subtypes": 64,
                           "databar_read_linked_component": 0}
                if operation == "scan":
                    consumer.scan(self.entry, **options)
                elif operation == "find_regions":
                    consumer.find_regions(self.entry, **options)
                else:
                    path = self.root / "regions.json"
                    path.write_text("[[0,0,1,0,1,1,0,1]]")
                    consumer.decode_regions(self.entry, path, **options)
                consumer.close()
                fields = json.loads((self.root / "request.json").read_text())
                expected = ["1", "1", "1", "0", "1044080", "15", "0", "2", "5", "-1", "1", "2", "64", "0",
                            "1" if operation == "decode_regions" else "32", self.entry["path"]]
                if operation == "decode_regions":
                    expected.append(str(path))
                self.assertEqual(fields, expected)

    def test_unlimited_transport_override_preserves_wire_budgets_and_finite_watchdog(self):
        path = self.root / "regions.json"
        path.write_text("[[0,0,1,0,1,1,0,1]]")
        for operation in ("scan", "find_regions", "decode_regions"):
            with self.subTest(operation=operation):
                owner = self.consumer(self.command(operation=operation), operation=operation,
                                      initialization_timeout=3, request_timeout=120, unlimited_request_timeout=240)
                args = (self.entry, path) if operation == "decode_regions" else (self.entry,)
                with patch.object(owner, "_send", wraps=owner._send) as send:
                    for budget, watchdog in ((None, 240), (1, 120), (0, 240), (1000, 120)):
                        before = time.monotonic()
                        result = getattr(owner, operation)(*args, budget_ms=budget)
                        sent_deadline = send.call_args.args[1]
                        self.assertGreaterEqual(sent_deadline, before + watchdog)
                        self.assertLessEqual(sent_deadline, time.monotonic() + watchdog)
                        self.assertEqual(result["request_options"]["budget_ms"], budget or 0)
                owner.close()

    def test_unicode_windows_paths_survive_wire_and_argv_quoting(self):
        drive = "C:\\Bárry 📷\\fixture a.gray"
        unc = "\\\\server\\shared folder\\Bárry 📷.gray"
        # Exercise argv quoting before a final backslash, independently of file I/O.
        args = ["--library", "C:\\Bárry 📷\\barry.dll", "contains spaces\\"]
        command = self.command(prefix=f"assert sys.argv[2:] == {args!r}", no_barcodes=True)
        for request_timeout in (None, 3):
            with self.subTest(request_timeout=request_timeout):
                consumer = self.consumer([*command, *args], initialization_timeout=3,
                                         request_timeout=request_timeout)
                with patch("raw_protocol.Path", PureWindowsPath):
                    for path in (drive, unc, "\\\\?\\" + drive, "\\\\?\\UNC\\" + unc[2:]):
                        result = consumer.scan({**self.entry, "path": path}, symbology_mask=0)
                        self.assertEqual(result["barcodes"], [])
                        self.assertEqual(json.loads((self.root / "request.json").read_text())[-1], path)
                    for path in ("C:file.gray", "\\file.gray", "\\\\server", drive + "\t",
                                 "\\\\.\\C:\\device", "\\\\?\\GLOBALROOT\\Device\\file"):
                        with self.assertRaises(ValueError):
                            protocol_path(path)
                consumer.close()

    def test_localization_has_no_itf_result_arm(self):
        command = self.command(operation="find_regions", request=(
            "response['regions'].append({'left':0,'top':0,'right':1,'bottom':1,"
            "'corners':[0,0,1,0,1,1,0,1],'itf_info':None})"))
        with self.assertRaisesRegex(RuntimeError, "geometry-only localization"):
            self.consumer(command, operation="find_regions").find_regions(self.entry)

    def test_invalid_acknowledgment_is_startup_failure_and_reaps_owner(self):
        acknowledgments = [
            {"ready": True, "operation": "find_regions"},
            {"ready": 1, "operation": "scan"},
            {"ready": True, "operation": "scan", "extra": True},
            {"ready": False, "operation": "scan"},
            {"error": "construction failed"}, [],
            {**ready_info(), "protocol_version": 8},
            {**ready_info(), "options_contract": 4},
            {**ready_info(), "protocol_version": 9, "options_contract": 5},
            {**ready_info(capability=0x7ee70), "protocol_version": 10},
            {**ready_info(), "supported_symbologies": 0x7ee70},
            {**ready_info(), "supported_symbologies": 0x7fe70},
            {**ready_info(), "supported_symbologies": 0x3fff0},
            {**ready_info(), "supported_symbologies": 0xffff},
        ]
        real_popen = subprocess.Popen
        for acknowledgment in acknowledgments:
            with self.subTest(acknowledgment=acknowledgment):
                processes = []
                def spawn(*args, **kwargs):
                    process = real_popen(*args, **kwargs)
                    processes.append(process)
                    return process
                with patch("raw_protocol.subprocess.Popen", side_effect=spawn):
                    with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                        ProcessConsumer(self.command(acknowledgment=acknowledgment), initialization_timeout=3)
                self.assertIsNotNone(processes[0].poll())
                self.assertTrue(processes[0].stdout.closed)
                self.assertFalse((self.root / "request.json").exists())

    def test_constructor_eof_is_initialization_failure(self):
        with self.assertRaisesRegex(RuntimeError, "initialization failed.*disconnected during initialization"):
            ProcessConsumer([sys.executable, "-c", "raise SystemExit(1)", "--ready"],
                            initialization_timeout=3, request_timeout=1)

    def test_partial_readiness_line_cannot_bypass_initialization_watchdog(self):
        command = [sys.executable, "-u", "-c",
                   'import sys,time;sys.stdout.write(\'{"ready":true\');sys.stdout.flush();time.sleep(30)',
                   "--ready"]
        with self.assertRaisesRegex(TimeoutError, "initialization watchdog"):
            ProcessConsumer(command, initialization_timeout=0.1, request_timeout=5)

    def test_request_watchdog_is_separate_and_fatal_without_retry(self):
        consumer = self.consumer(self.command(prefix="time.sleep(0.1)", request="time.sleep(30)"),
                                 initialization_timeout=3, request_timeout=0.05)
        with self.assertRaisesRegex(TimeoutError, "request watchdog"):
            consumer.scan(self.entry)
        self.assertIsNotNone(consumer.process.poll())
        self.assertFalse(consumer._reader.is_alive())
        with self.assertRaisesRegex(RuntimeError, "consumer exited"):
            consumer.scan(self.entry)
        consumer.close()

    @unittest.skipUnless(os.name == "posix", "process groups require POSIX")
    def test_supervised_cleanup_closes_inherited_pipe_after_owner_exit(self):
        prefix = ("import subprocess\n"
                  "subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])")
        consumer = self.consumer(self.command(prefix=prefix),
                                 initialization_timeout=3, request_timeout=1)
        consumer.close()
        self.assertIsNotNone(consumer.process.returncode)
        self.assertFalse(consumer._reader.is_alive())

    def test_readiness_also_required_without_watchdogs(self):
        with self.assertRaisesRegex(ValueError, "requires --ready"):
            ProcessConsumer(self.command(ready=False))
        consumer = self.consumer(self.command())
        self.assertFalse((self.root / "request.json").exists())
        result = consumer.scan(self.entry)
        self.assertEqual(result["outer_elapsed_ms"], 2.5)
        self.assertNotIn("transport_wall_ms", result)

    def test_new_response_requires_aztec_metadata_on_ingress(self):
        valid = aztec_record(b"\x00\xffA\x00", text="", has_text=False)
        consumer = self.consumer(self.command(barcode=valid))
        self.assertEqual(consumer.scan(self.entry)["barcodes"], [valid])
        for barcode in ({"symbology": "QR_CODE", "text": ""}, {**valid, "aztec_info": None}):
            with self.subTest(barcode=barcode), self.assertRaisesRegex(ValueError, "aztec_info"):
                self.consumer(self.command(barcode=barcode)).scan(self.entry)

    def test_new_response_requires_maxicode_arm_on_every_record(self):
        valid = maxicode_record()
        consumer = self.consumer(self.command(barcode=valid))
        self.assertEqual(consumer.scan(self.entry)["barcodes"], [valid])
        for barcode in ({"symbology": "QR_CODE", "text": "", "aztec_info": None},
                        {**valid, "maxicode_info": None}, {**valid, "symbology": "AZTEC", "aztec_info": None}):
            with self.subTest(barcode=barcode), self.assertRaises(ValueError):
                self.consumer(self.command(barcode=barcode)).scan(self.entry)

    def test_databar_raw_requires_nullable_metadata_on_ingress(self):
        valid = databar_record()
        quads = self.root / "regions.json"
        quads.write_text("[[0,0,1,0,1,1,0,1]]")
        for operation in ("scan", "decode_regions"):
            with self.subTest(operation=operation):
                consumer = self.consumer(self.command(operation=operation, barcode=valid), operation=operation)
                response = (consumer.scan(self.entry) if operation == "scan"
                            else consumer.decode_regions(self.entry, quads))
                self.assertEqual(response["barcodes"], [valid])
        missing = {key: value for key, value in valid.items() if key != "data_bar_info"}
        foreign = {**missing, "symbology": "QR_CODE"}
        for barcode in (missing, foreign, {**valid, "data_bar_info": None}, {**valid, "symbology": "QR_CODE"}):
            with self.subTest(barcode=barcode), self.assertRaises(ValueError):
                self.consumer(self.command(barcode=barcode)).scan(self.entry)
        validate_data_bar_info({**foreign, "data_bar_info": None})

    def test_databar_wire_counts_layout_join_and_packets(self):
        valid = databar_record()
        validate_data_bar_info(valid)
        for layout, rows in (("OMNIDIRECTIONAL_OR_TRUNCATED", 1), ("STACKED", 2),
                             ("STACKED_OMNIDIRECTIONAL", 2), ("LIMITED", 1),
                             ("EXPANDED", 1), ("EXPANDED_STACKED", 2), ("EXPANDED_STACKED", 11),
                             ("STACKED_UNSPECIFIED", 2)):
            for linkage in ("STANDALONE", "LINKED_UNREAD"):
                with self.subTest(layout=layout, rows=rows, linkage=linkage):
                    primary = {**valid, "text": valid["text"][:16],
                               "data_bar_info": {**valid["data_bar_info"], "layout": layout, "data_rows": rows,
                                                 "linkage": linkage, "secondary_offset": None}}
                    validate_data_bar_info(primary)
        expanded = {**valid, "text": "10ABC\x1d21123", "data_bar_info": {
            "layout": "EXPANDED", "data_rows": 1, "linkage": "CC_B", "primary_length": 5,
            "secondary_offset": 6, "extra_packets": [],
        }}
        validate_data_bar_info(expanded)
        validate_data_bar_info({**expanded, "text": "10ABC\x1d(21)2D-data"})
        with self.assertRaises(ValueError):
            validate_data_bar_info({**expanded, "text": "10ABC\x1d\x1d(21)2D-data"})
        expanded["text"] = "10ABC\x1d21" + "1" * 504
        validate_data_bar_info(expanded)
        with self.assertRaises(ValueError):
            validate_data_bar_info({**expanded, "text": expanded["text"] + "1"})
        first = {"identifier": "]e1", "bytes": [57, 49, 65]}
        last = {"identifier": "]e2", "bytes": [0, 255, 29] * 75}
        packets = [first] * 53 + [last]  # Both transport limits are exact.
        expanded["text"] = "10ABC"
        expanded["data_bar_info"].update(secondary_offset=5, extra_packets=packets)
        validate_data_bar_info(expanded)
        for malformed in (
            [], [last, first], packets + [first], packets[:-1] + [{**last, "bytes": last["bytes"] + [0]}],
            [first, last, last], [{**first, "bytes": [57, 49, 29]}], [{**first, "bytes": [57, 32, 65]}],
            [{**first, "bytes": [57, 49, 65, 29, 29, 66]}], [{**last, "bytes": [True]}],
            [{**last, "bytes": [-1]}], [{**last, "bytes": [256]}], [{**last, "bytes": (1,)}],
            [{**last, "identifier": "]e0"}], [{**last, "offset": 0}],
        ):
            with self.subTest(packet_count=len(malformed)), self.assertRaises(ValueError):
                validate_data_bar_info({
                    **expanded, "data_bar_info": {**expanded["data_bar_info"], "extra_packets": malformed},
                })

    def test_databar_wire_rejects_invalid_text_and_independent_evidence(self):
        valid = databar_record()
        for changes in (
            {"text": "01131123456789071701061510A123456"}, {"text": "é"}, {"text": valid["text"] + "\x00"},
            {"text": "0113112345678906\x1d17010615"}, {"text": "01131123456789061701061510A123456\x1d"},
            {"votes": True}, {"votes": 1}, {"votes": 21, "scanlines": 20}, {"scanlines": 22},
            {"qr_info": {}}, {"pdf417_info": {}},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_data_bar_info({**valid, **changes})
        for changes in (
            {"layout": "TRUNCATED"}, {"data_rows": True}, {"data_rows": 2}, {"linkage": "CC_C"},
            {"linkage": "LINKED_UNREAD"}, {"primary_length": 15}, {"primary_length": True},
            {"secondary_offset": 17}, {"secondary_offset": None}, {"secondary_offset": False},
            {"extra_packets": [{"identifier": "]e2", "bytes": []}]}, {"extra_packets": ()},
            {"unknown": 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_data_bar_info({**valid, "data_bar_info": {**valid["data_bar_info"], **changes}})
        with self.assertRaises(ValueError):
            validate_data_bar_info({
                **valid, "text": "10ABC21123", "data_bar_info": {
                    **valid["data_bar_info"], "layout": "EXPANDED", "primary_length": 5, "secondary_offset": 5,
                },
            })

    def test_dotcode_wire_keeps_consecutive_eci_and_rejects_crossed_metadata(self):
        valid = {**LIVE_MATRIX_NULLS, "symbology": "DOTCODE", "text": "", "votes": 1, "scanlines": 0,
                 "maxicode_info": None, "aztec_info": None, "data_bar_info": None, "ean_upc_info": None,
                 "itf_info": None,
                 "dotcode_info": {"payload_bytes": [0, 255, 65, 0], "has_text": False,
                                  "rows": 16, "columns": 23, "mask": 3, "corrected_codewords": 1,
                                  "gs1": False, "reader_programming": False, "macro_format": None,
                                  "eci_controls": [[0, 26], [0, 811799]], "sequence_index": 1, "sequence_count": 2}}
        consumer = self.consumer(self.command(barcode=valid))
        self.assertEqual(consumer.scan(self.entry, symbology_mask=0x10000)["barcodes"], [valid])
        for changes in (
            {"payload_bytes": [False]}, {"rows": 17}, {"mask": 4}, {"corrected_codewords": 999},
            {"sequence_index": 0}, {"sequence_count": None}, {"macro_format": "05"},
            {"gs1": True, "reader_programming": True},
            {"eci_controls": [[1, 26], [0, 811799]]}, {"eci_controls": [[5, 26]]}, {"has_text": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_dotcode_info({**valid, "dotcode_info": {**valid["dotcode_info"], **changes}})
        for crossed in ({**valid, "symbology": "QR_CODE"}, {**valid, "votes": 2},
                        {**valid, "maxicode_info": {}}, {**valid, "dotcode_info": None}):
            with self.assertRaises(ValueError):
                validate_dotcode_info(crossed)
        with self.assertRaises(ValueError):
            validate_dotcode_info({k: v for k, v in valid.items() if k != "dotcode_info"})
        # The first unknown charset covers no bytes and must not mask the strict UTF-8 view.
        compatible = {**valid, "text": "é\0", "dotcode_info": {
            **valid["dotcode_info"], "has_text": True, "payload_bytes": [195, 169, 0],
            "eci_controls": [[0, 811799], [0, 26]]}}
        validate_dotcode_info(compatible)
        validate_dotcode_info({**compatible, "dotcode_info": {**compatible["dotcode_info"], "gs1": True}})

    def test_public_call_clock_excludes_delayed_transport(self):
        consumer = self.consumer(self.command(request="time.sleep(0.08)"),
                                 initialization_timeout=3, request_timeout=1)
        record = consumer.scan(self.entry, budget_ms=500, max_regions=32)
        self.assertEqual(record["elapsed_ms"], 1.25)
        self.assertEqual(record["outer_elapsed_ms"], 2.5)
        self.assertGreaterEqual(record["transport_wall_ms"], 50)

    def test_outer_clock_remains_optional_for_unrelated_supervised_consumers(self):
        response = {"barcodes": [], "complete": True, "stop_reason": "complete",
                    "elapsed_ms": 1.25, "localization_ms": 0.5, "execution": EXECUTION}
        code = (
            "import json,sys\n"
            "print(" + repr(json.dumps(ready_info())) + ",flush=True)\n"
            "for line in sys.stdin:\n"
            "    fields=line.rstrip('\\n').split('\\t')\n"
            f"    response=json.loads({json.dumps(response)!r})\n"
            + WIRE_ECHO + "    print(json.dumps(response),flush=True)\n"
        )
        consumer = self.consumer([sys.executable, "-u", "-c", code, "--ready"],
                                 initialization_timeout=3, request_timeout=1)
        record = consumer.scan(self.entry, budget_ms=500, max_regions=32)
        self.assertEqual(record["elapsed_ms"], 1.25)
        self.assertNotIn("outer_elapsed_ms", record)
        self.assertIn("transport_wall_ms", record)

    @unittest.skipUnless(shutil.which("node"), "Node is required for browser preload containment")
    def test_node_startup_preload_cannot_run_in_supervised_consumer(self):
        marker = self.root / "preload-executed"
        preload = self.root / "preload.cjs"
        preload.write_text(
            "require('node:fs').writeFileSync(" + json.dumps(str(marker)) + ", 'injected');\n"
            "throw new Error('unexpected inherited Node preload');\n")
        script = self.root / "consumer.cjs"
        script.write_text(
            "const fs = require('node:fs');\n"
            "const lines = require('node:readline').createInterface({input: process.stdin});\n"
            "console.log(JSON.stringify(" + json.dumps(ready_info()) + "));\n"
            "lines.on('line', line => {\n"
            "  const fields = line.split('\\t');\n"
            "  const byte = fs.readFileSync(fields[15])[0];\n"
            "  const [budget_ms,enabled_mask,ean_upc_subtypes,supplement_policy,itf_subtypes,itf_min_length,"
            "itf_max_length,qr_subtypes,pdf417_subtypes,databar_subtypes,databar_read_linked_component,max_regions]"
            " = fields.slice(3,15).map(Number);\n"
            "  console.log(JSON.stringify({complete: true, stop_reason: 'complete',\n"
            "    elapsed_ms: 0, outer_elapsed_ms: 0, localization_ms: 0, barcodes: [], byte,\n"
            "    request_options: {protocol_version:11, options_contract:6, budget_ms, enabled_mask, ean_upc_subtypes,"
            "supplement_policy,itf_subtypes,itf_min_length,itf_max_length,qr_subtypes,pdf417_subtypes,"
            "databar_subtypes,databar_read_linked_component,max_regions},\n"
            "    execution: " + json.dumps(EXECUTION) + "}));\n"
            "});\n")
        with patch.dict(os.environ, {"NODE_OPTIONS": "--require=" + str(preload)}):
            consumer = self.consumer([shutil.which("node"), str(script), "--ready"],
                                     initialization_timeout=3, request_timeout=1)
            result = consumer.scan(self.entry)
            consumer.close()
        self.assertEqual(result["byte"], 255)
        self.assertFalse(marker.exists(), "Node executed untrusted inherited code before readiness")
        self.assertEqual(consumer.process.returncode, 0)

    def test_eof_finalization_uses_shutdown_grace_without_premature_signal(self):
        finalized = self.root / "finalized"
        code = (
            "import sys,time\nfrom pathlib import Path\n"
            "print(" + repr(json.dumps(ready_info())) + ",flush=True)\n"
            "for line in sys.stdin: pass\n"
            "time.sleep(2)\nPath(" + repr(str(finalized)) + ").touch()\n")
        consumer = self.consumer([sys.executable, "-u", "-c", code, "--ready"],
                                 initialization_timeout=3, request_timeout=1)
        consumer.close()
        self.assertEqual(consumer.process.returncode, 0)
        self.assertTrue(finalized.exists())

    def test_invalid_options_preserve_consumer_reuse_and_normal_close(self):
        consumer = self.consumer(self.command(no_barcodes=True), initialization_timeout=3, request_timeout=1)
        for budget in (True, -1, 2**64, 1.5):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                consumer.scan(self.entry, budget_ms=budget)
        for mask in (True, -1, 1, 0x80, 0x100, 0x1000, 0x3fff0, 0x7fe70, 0x100000, 0x30002):
            with self.subTest(mask=mask), self.assertRaises(ValueError):
                consumer.scan(self.entry, symbology_mask=mask)
        with self.assertRaises(ValueError):
            symbology_id("MICROPDF417")
        self.assertEqual(symbology_names(ALL_FAMILIES), (
            "CODE_128", "CODE_39", "CODE_93", "QR_CODE", "DATA_MATRIX", "PDF417",
            "AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE", "EAN_UPC", "ITF", "HAN_XIN"))
        self.assertEqual(symbology_names(0x18000), ("GS1_DATABAR", "DOTCODE"))
        self.assertEqual(symbology_names(0), ())
        for kwargs in ({"ean_upc_subtypes": 16}, {"ean_upc_subtypes": True}, {"supplement_policy": 5},
                       {"itf_subtypes": 8}, {"itf_subtypes": True}, {"itf_min_length": -1},
                       {"itf_min_length": False}, {"itf_min_length": 2**31}, {"itf_max_length": -2},
                       {"itf_max_length": True}, {"itf_max_length": 2**31},
                       {"itf_min_length": 5, "itf_max_length": 4},
                       {"qr_subtypes": 8}, {"qr_subtypes": True}, {"qr_subtypes": -1},
                       {"pdf417_subtypes": 4}, {"pdf417_subtypes": 1.0},
                       {"databar_subtypes": 128}, {"databar_subtypes": False},
                       *({"databar_read_linked_component": value} for value in (False, True, 2, -1, 1.0, None))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                consumer.scan(self.entry, symbology_mask=0, **kwargs)
        self.assertFalse((self.root / "request.json").exists())
        for mask in (0, 0x8000, 0x10000, 0x20000, 0x18000, 0x40000, 0x80000, 0x7ee70, ALL_FAMILIES):
            response = consumer.scan(self.entry, symbology_mask=mask, ean_upc_subtypes=8, supplement_policy=3)
            self.assertEqual(response["request_options"], {
                "enabled_mask": mask, "ean_upc_subtypes": 8, "supplement_policy": 3,
                "protocol_version": 11, "options_contract": 6, "budget_ms": 0, "max_regions": 32,
                "itf_subtypes": 7, "itf_min_length": 0, "itf_max_length": -1,
                "qr_subtypes": 7, "pdf417_subtypes": 3, "databar_subtypes": 127,
                "databar_read_linked_component": 1})
        off_parent = consumer.scan(self.entry, symbology_mask=0, databar_read_linked_component=0)
        self.assertEqual(off_parent["request_options"]["databar_read_linked_component"], 0)
        consumer.close()
        self.assertEqual(consumer.process.returncode, 0)

    def test_retail_echo_is_child_owned_and_attachment_matches_actual_request(self):
        valid = {**LIVE_MATRIX_NULLS, "symbology": "EAN_UPC", "text": "400638133393105", "votes": 2, "scanlines": 3,
                 "aztec_info": None, "maxicode_info": None, "data_bar_info": None, "dotcode_info": None,
                 "itf_info": None,
                 "ean_upc_info": {"subtype": "EAN_13", "supplement": "05"}}
        opts = {"symbology_mask": 0x20000, "ean_upc_subtypes": 1, "supplement_policy": 2}
        self.assertEqual(self.consumer(self.command(barcode=valid)).scan(self.entry, **opts)["barcodes"], [valid])
        for command in (self.command(barcode=valid, echo=False),
                        self.command(barcode=valid, request="response['request_options']['supplement_policy']=0")):
            with self.assertRaisesRegex(RuntimeError, "options identity"):
                self.consumer(command).scan(self.entry, **opts)
        for changes in ({"ean_upc_subtypes": 2}, {"supplement_policy": 3}, {"supplement_policy": 0}):
            with self.assertRaisesRegex(ValueError, "retail digits"):
                self.consumer(self.command(barcode=valid)).scan(self.entry, **{**opts, **changes})

    def test_itf_echo_and_ingress_preserve_exact_subtype_and_request(self):
        valid = {**LIVE_MATRIX_NULLS, "symbology": "ITF", "text": "00123", "votes": 2, "scanlines": 3,
                 "aztec_info": None, "maxicode_info": None, "data_bar_info": None, "dotcode_info": None,
                 "ean_upc_info": None, "itf_info": {"subtype": "IATA_2_OF_5"}}
        opts = {"symbology_mask": 0x40000, "itf_subtypes": 2, "itf_min_length": 5, "itf_max_length": 5}
        quads = self.root / "regions.json"
        quads.write_text("[[0,0,1,0,1,1,0,1]]")
        self.assertEqual(self.consumer(self.command(barcode=valid)).scan(self.entry, **opts)["barcodes"], [valid])
        decoder = self.consumer(self.command(operation="decode_regions", barcode=valid), operation="decode_regions")
        self.assertEqual(decoder.decode_regions(self.entry, quads, **opts)["barcodes"], [valid])
        for patch in ("['itf_max_length']=4", "['itf_min_length']=True", ".pop('itf_subtypes')"):
            command = self.command(barcode=valid, request=f"response['request_options']{patch}")
            with self.subTest(patch=patch), self.assertRaisesRegex(RuntimeError, "options identity"):
                self.consumer(command).scan(self.entry, **opts)
        for changes in ({"itf_subtypes": 1}, {"itf_min_length": 0, "itf_max_length": 0},
                        {"itf_min_length": 6, "itf_max_length": -1}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "ITF"):
                self.consumer(self.command(barcode=valid)).scan(self.entry, **{**opts, **changes})
        for barcode in ({key: value for key, value in valid.items() if key != "itf_info"},
                        {**valid, "itf_info": None}, {**valid, "symbology": "CODE_128"}):
            with self.subTest(barcode=barcode), self.assertRaisesRegex(ValueError, "ITF"):
                self.consumer(self.command(barcode=barcode)).scan(self.entry)

    def test_itf_wire_semantics_are_independent_of_checksum_valid_iata_text(self):
        request = request_options(0, 0x40000, 15, 0, 32)
        base = {"symbology": "ITF", "votes": 2, "scanlines": 21}
        for subtype, text in (("STANDARD", "10012345000018"), ("STANDARD", "0" * 128),
                              ("ITF_14", "10012345000017"), ("IATA_2_OF_5", "0"),
                              ("IATA_2_OF_5", "0" * 81), ("IATA_2_OF_5", "10012345000017")):
            with self.subTest(subtype=subtype, text=text):
                validate_itf_info({**base, "itf_info": {"subtype": subtype}, "text": text}, request)
        for subtype, text in (("STANDARD", "0"), ("STANDARD", "10012345000017"),
                              ("ITF_14", "10012345000018"), ("IATA_2_OF_5", "000０3"),
                              ("IATA_2_OF_5", "0" * 82), ("IATA_2_OF_5", "0\n"), ("ITF", "00")):
            with self.subTest(subtype=subtype, text=text), self.assertRaises(ValueError):
                validate_itf_info({**base, "itf_info": {"subtype": subtype}, "text": text}, request)
        for changes in ({"votes": True}, {"votes": 1}, {"scanlines": 22}, {"qr_info": {}},
                        {"itf_info": {"subtype": "IATA_2_OF_5", "extra": True}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_itf_info({**base, "itf_info": {"subtype": "IATA_2_OF_5"}, "text": "0", **changes}, request)

    def test_target_budget_boundaries_and_participation_validation(self):
        from raw_protocol import validate_budget, validate_execution
        for target, limit in (("rust", 2**64 - 1), ("java", 2**63 - 1), ("wasm", 2**53 - 1)):
            self.assertEqual(validate_budget(limit, target), limit)
            with self.assertRaises(ValueError):
                validate_budget(limit + 1, target)
        for changes in ({"peak_participants": 3}, {"participant_limit": 5},
                        {"participants_used": True}, {"pool_helpers": 4}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_execution({**EXECUTION, **changes})

    def test_java_ready_requires_current_paired_identity_and_zero_image_work(self):
        ready = {**ready_info(), "abi_version": 16, "bridge_version": 12}
        self.assertEqual(validate_ready(ready, "scan", "java"), ready)
        for changes in ({"bridge_version": 11}, {"abi_version": 15}, {"abi_version": True},
                        {"execution": EXECUTION}, {"supported_symbologies": 2047}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_ready({**ready, **changes}, "scan", "java")
        with self.assertRaises(ValueError):
            validate_ready(ready_info(), "scan", "java")

    def test_watchdog_and_operation_validation_happens_before_spawn(self):
        with patch("raw_protocol.subprocess.Popen") as spawn:
            for value in (0, -1, float("inf"), float("nan"), True):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    ProcessConsumer(["consumer", "--ready"], request_timeout=value)
            with self.assertRaisesRegex(ValueError, "requires --ready"):
                ProcessConsumer(["consumer"], initialization_timeout=60)
            with self.assertRaisesRegex(ValueError, "operation mismatch"):
                ProcessConsumer(["consumer", "--localize"], operation="scan")
            with self.assertRaisesRegex(ValueError, "specified once"):
                ProcessConsumer(["consumer", "--ready", "--ready"])
            spawn.assert_not_called()



    def test_raw_stdin_command_preparation_binds_transport(self):
        from prepare_consumers import authenticate_preparation, prepare_command_document

        base = [sys.executable, "--participants", "1"]
        document = {"schema_version": 3, "kind": "rust-first-consumers", "target_scope": "rust",
                    "selftest_commands": {"rust": base}, "allocation": {"requested_participants": 1}}
        for suffix, raw_stdin in ((["--ready"], True), (["--ready", "--raw-stdin"], False),
                                  (["--raw-stdin", "--ready"], True)):
            with self.subTest(suffix=suffix, raw_stdin=raw_stdin):
                document["evaluation_commands"] = {"rust": [*base, *suffix]}
                with self.assertRaisesRegex(ValueError, "scoped consumer commands"):
                    authenticate_preparation(document, None, raw_stdin=raw_stdin)
        base.insert(1, "--raw-stdin")
        document["evaluation_commands"] = {"rust": [*base, "--ready", "--raw-stdin"]}
        with self.assertRaisesRegex(ValueError, "no operation, readiness or transport flags"):
            authenticate_preparation(document, None, raw_stdin=True)
        with self.assertRaisesRegex(ValueError, "only supported for Rust"):
            prepare_command_document(None, target="java", raw_stdin=True)

    def test_raw_stdin_requires_matching_argv_and_ready_transport(self):
        base = self.command()
        with patch("raw_protocol.subprocess.Popen") as spawn:
            with self.assertRaisesRegex(ValueError, "input transport mismatch"):
                ProcessConsumer(base, target="rust", raw_stdin=True)
            with self.assertRaisesRegex(ValueError, "input transport mismatch"):
                ProcessConsumer([*base, "--raw-stdin"], target="rust")
            with self.assertRaisesRegex(ValueError, "only supported for Rust"):
                ProcessConsumer([*base, "--raw-stdin"], target="java", raw_stdin=True)
            spawn.assert_not_called()

        for acknowledgment, raw_stdin in ((ready_info(), True),
                ({**ready_info(), "input_transport": "raw-stdin-v2"}, True),
                ({**ready_info(), "input_transport": RAW_STDIN_TRANSPORT}, False)):
            with self.subTest(acknowledgment=acknowledgment, raw_stdin=raw_stdin):
                command = self.command(acknowledgment=acknowledgment)
                if raw_stdin:
                    command.append("--raw-stdin")
                real_popen = subprocess.Popen
                processes = []

                def capture(*args, **kwargs):
                    proc = real_popen(*args, **kwargs)
                    processes.append(proc)
                    return proc

                with patch("raw_protocol.subprocess.Popen", side_effect=capture):
                    with self.assertRaisesRegex(RuntimeError, "invalid consumer readiness"):
                        ProcessConsumer(command, target="rust", raw_stdin=raw_stdin, initialization_timeout=3)
                self.assertIsNotNone(processes[0].poll())
                self.assertTrue(processes[0].stdout.closed)

    def test_raw_stdin_sends_exact_segments_under_one_deadline(self):
        acknowledgment = {**ready_info("decode_regions"), "input_transport": RAW_STDIN_TRANSPORT}
        response = {"complete": True, "stop_reason": "complete", "elapsed_ms": 1.25,
                    "outer_elapsed_ms": 2.5, "localization_ms": 0, "barcodes": [], "execution": EXECUTION}
        code = (
            "import json,sys\n"
            f"print({json.dumps(acknowledgment)!r},flush=True)\n"
            "stream=sys.stdin.buffer\n"
            "for line in stream:\n"
            "    fields=line.decode('ascii').rstrip('\\n').split('\\t')\n"
            "    quad_len,pixel_len=map(int,fields[15:])\n"
            "    quads=json.loads(stream.read(quad_len)); pixels=list(stream.read(pixel_len))\n"
            f"    response={{**json.loads({json.dumps(response)!r}),'pixels':pixels,'quads':quads}}\n"
            + WIRE_ECHO + "    print(json.dumps(response),flush=True)\n"
            "print('{\"closed\":true}',flush=True)\n"
        )
        consumer = self.consumer([sys.executable, "-u", "-c", code, "--ready", "--raw-stdin"],
                                 target="rust", raw_stdin=True, operation="decode_regions",
                                 initialization_timeout=3, request_timeout=1)
        entry = {"width": 2, "height": 2, "stride": 4}
        plane = b"\0\t\r\n\xfe\xffunused last-row padding"
        quads = [[0, 0, 1, 0, 1, 1, 0, 1]]
        for changes in ({"data": bytearray(plane)}, {"data": plane[:4]}, {"max_regions": 0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                consumer.decode_regions(entry, quads, **{"data": plane, **changes})
        with patch.object(consumer, "_send", wraps=consumer._send) as send, \
                patch.object(consumer, "_receive", wraps=consumer._receive) as receive:
            result = consumer.decode_regions(entry, quads, data=plane, databar_read_linked_component=0)
            self.assertEqual(send.call_count, 3)
            (header, deadline), (quad_data, quad_deadline), (pixels, pixel_deadline) = (
                call.args for call in send.call_args_list)
            self.assertEqual((quad_deadline, pixel_deadline, receive.call_args.args[0]), (deadline,) * 3)
            self.assertEqual(header.split(b"\t"),
                             [b"2", b"2", b"4", b"0", b"1044080", b"15", b"0", b"7", b"0",
                              b"-1", b"7", b"3", b"127", b"0", b"1", str(len(quad_data)).encode(), b"6\n"])
            self.assertIsInstance(pixels, memoryview)
            self.assertTrue(pixels.readonly)
            self.assertIs(pixels.obj, plane)
        self.assertEqual((result["quads"], result["pixels"]), (quads, list(plane[:6])))
        self.assertEqual(result["request_options"]["databar_read_linked_component"], 0)
        self.assertEqual(result["outer_elapsed_ms"], 2.5)
        self.assertEqual(consumer.decode_regions(entry, [], data=plane)["quads"], [])
        consumer.close()
        self.assertEqual(consumer.process.returncode, 0)

    def test_raw_stdin_continues_after_backpressure_without_changing_bytes(self):
        acknowledgment = {**ready_info(), "input_transport": RAW_STDIN_TRANSPORT}
        response = {"complete": True, "stop_reason": "complete", "elapsed_ms": 1.25,
                    "outer_elapsed_ms": 2.5, "localization_ms": 0, "barcodes": [], "execution": EXECUTION}
        code = (
            "import hashlib,json,sys,time\n"
            f"print({json.dumps(acknowledgment)!r},flush=True)\n"
            "stream=sys.stdin.buffer\n"
            "for line in stream:\n"
            "    fields=line.decode('ascii').rstrip('\\n').split('\\t')\n"
            "    time.sleep(0.05)\n"
            "    digest=hashlib.sha256(stream.read(int(fields[16]))).hexdigest()\n"
            f"    response={{**json.loads({json.dumps(response)!r}),'digest':digest}}\n"
            + WIRE_ECHO + "    print(json.dumps(response),flush=True)\n"
        )
        consumer = self.consumer([sys.executable, "-u", "-c", code, "--ready", "--raw-stdin"],
                                 target="rust", raw_stdin=True, initialization_timeout=3, request_timeout=2)
        plane = bytes(range(256)) * 2048
        result = consumer.scan({"width": 1024, "height": 512, "stride": 1024}, data=plane)
        self.assertEqual(result["digest"], hashlib.sha256(plane).hexdigest())
        consumer.close()
        self.assertEqual(consumer.process.returncode, 0)

    def test_raw_stdin_backpressure_times_out_during_send_and_reaps(self):
        acknowledgment = {**ready_info(), "input_transport": RAW_STDIN_TRANSPORT}
        code = (f"import sys,time\nprint({json.dumps(acknowledgment)!r},flush=True)\n"
                "sys.stdin.buffer.readline()\ntime.sleep(30)\n")
        consumer = self.consumer([sys.executable, "-u", "-c", code, "--ready", "--raw-stdin"],
                                 target="rust", raw_stdin=True, initialization_timeout=3, request_timeout=0.1)
        with patch.object(consumer, "_receive", wraps=consumer._receive) as receive:
            with self.assertRaisesRegex(TimeoutError, "request watchdog"):
                consumer.scan({"width": 2048, "height": 2048, "stride": 2048}, data=bytes(2048**2))
            receive.assert_not_called()
        self.assertIsNotNone(consumer.process.poll())
        self.assertFalse(consumer._reader.is_alive())
        self.assertTrue(consumer.process.stdin.closed)
        self.assertTrue(consumer.process.stdout.closed)

    @staticmethod
    def _fixed_ean_plane():
        # EAN-13 for 4006381333931, independently specified by ISO digit/parity words.
        bits = (
            "101" "0001101" "0100111" "0101111" "0111101" "0001001" "0110011" "01010"
            "1000010" "1000010" "1000010" "1110100" "1000010" "1100110" "101"
        )
        row = b"\xff" * 178 + b"".join(b"\0\0\0" if bit == "1" else b"\xff\xff\xff" for bit in bits) + b"\xff" * 177
        packed = b"\0\t\n" + b"\xff" * (640 * 180 - 3) + row * 120 + b"\xff" * (640 * 180)
        strided = b"\0\t\n".join(packed[y * 640:(y + 1) * 640] for y in range(480))
        return ((strided, 643), (packed, 640)), (178, 180, 463, 180, 463, 300, 178, 300)

    @staticmethod
    def _header(width, height, stride, cap, quad_len, pixel_len, *, read_linked=1):
        return (f"{width}\t{height}\t{stride}\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t"
                f"{read_linked}\t{cap}\t{quad_len}\t{pixel_len}\n").encode("ascii")

    def _check_rust_raw_frames(self, command, ready):
        valid = self._header(1, 2, 4, 1, 0, 5) + b"\0\t\r\n\xff"
        second = self._header(3, 1, 3, 1, 0, 3, read_linked=0) + b"\n\0\r"
        run = subprocess.run(command, input=valid + second, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        acknowledgment, first, next_, closed = map(json.loads, run.stdout.splitlines())
        self.assertEqual(acknowledgment, ready)
        for response, linked in ((first, 1), (next_, 0)):
            self.assertEqual(response["request_options"],
                             request_options(0, 0, 15, 0, 1, databar_read_linked_component=linked))
            self.assertTrue(response["complete"])
            self.assertEqual(response["barcodes"], [])
        self.assertEqual(closed, {"closed": True})

        for extra, frame, diagnostic in (
            ([], b"0" * 512 + b"\n" + valid, "oversized or truncated raw stdin header"),
            ([], valid.split(b"\n", 1)[0], "oversized or truncated raw stdin header"),
            ([], valid[:-1], "cannot read raw stdin pixels"),
            ([], self._header(1, 1, 1, 1, 0, 1, read_linked=2), "invalid selection"),
            ([], self._header(1, 1, 1, 1, 0, 1, read_linked=-1), "invalid unsigned field"),
            ([], b"1\t1\t1\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t0\t1\n", "incorrect raw stdin field count"),
            ([], self._header(1, 2, 100_000_000, 1, 0, 100_000_001), "invalid raw stdin pixel extent"),
            ([], self._header(1, 1, 1, 1, 2, 1) + b"[]\0" + valid, "invalid raw stdin quad length"),
            (["--decode-regions"], self._header(1, 1, 1, 0, 65537, 1), "invalid raw stdin quad length"),
            (["--decode-regions"], self._header(1, 1, 1, 0, 2, 1) + b"[", "cannot read raw stdin quads"),
            (["--decode-regions"], self._header(1, 1, 1, 1, 2, 1) + b"[]\0", "region cap must equal supplied count"),
        ):
            with self.subTest(diagnostic=diagnostic, extra=extra, length=len(frame)):
                run = subprocess.run([*command, *extra], input=frame, capture_output=True, timeout=20)
                self.assertNotEqual(run.returncode, 0)
                acknowledgment, failure = map(json.loads, run.stdout.splitlines())
                self.assertEqual(acknowledgment["input_transport"], RAW_STDIN_TRANSPORT)
                self.assertIn(diagnostic, failure["error"])

    def test_real_rust_raw_stdin_matches_path_and_rejects_invalid_frames(self):
        proof = os.environ.get("BARRY_RAW_STDIN_BUILD_PROOF")
        if not proof:
            self.skipTest("set BARRY_RAW_STDIN_BUILD_PROOF after building the Rust consumer")
        from barry import Region
        from consumers import Session
        from prepare_consumers import authenticate_preparation, prepare_command_document

        document = prepare_command_document(proof, participants=1, raw_stdin=True)
        auth = authenticate_preparation(document, proof, raw_stdin=True)
        path_command = [*auth["commands"]["selftest_commands"]["rust"], "--ready"]
        raw_command = auth["commands"]["evaluation_commands"]["rust"]
        self.assertEqual(raw_command, [*path_command, "--raw-stdin"])
        controls, corners = self._fixed_ean_plane()
        supplied = [Region.from_quad(corners, width=640, height=480)]
        timing = {"elapsed_ms", "outer_elapsed_ms", "transport_wall_ms", "localization_ms"}
        for operation in ("scan", "find_regions", "decode_regions"):
            with self.subTest(operation=operation):
                kwargs = dict(operation=operation, initialization_timeout=60, request_timeout=5)
                path = Session("rust", path_command, **kwargs)
                self.addCleanup(path.close)
                raw = Session("rust", raw_command, raw_stdin=True, **kwargs)
                self.addCleanup(raw.close)
                for i, (plane, stride) in enumerate(controls):
                    entry = manifest_entry(f"ean fixture Bárry 📷 {i}", plane, 640, 480, stride, self.root)
                    args = (plane, 640, 480, stride)
                    opts = dict(budget_ms=None, symbology_mask=0x20000, ean_upc_subtypes=1,
                                databar_read_linked_component=i)
                    if operation == "decode_regions":
                        args += (supplied if i == 0 else [],)
                    expected = getattr(path, operation)(*args, entry, **opts)
                    with patch("consumers.tempfile.TemporaryDirectory", side_effect=AssertionError("raw quad file")):
                        actual = getattr(raw, operation)(*args, **opts)
                    self.assertEqual({k: v for k, v in actual.items() if k not in timing},
                                     {k: v for k, v in expected.items() if k not in timing})
                    self.assertTrue(actual["complete"])
                    if operation == "find_regions":
                        self.assertTrue(actual["regions"])
                    elif operation == "scan" or i == 0:
                        self.assertIn("4006381333931", [record["text"] for record in actual["barcodes"]])
                    else:
                        self.assertEqual(actual["barcodes"], [])
                    if operation == "decode_regions":
                        self.assertEqual(actual["localization_ms"], 0)
                        self.assertEqual(actual["request_options"]["max_regions"], 1 - i)
                path.close()
                raw.close()
                self.assertEqual(raw.consumer.process.returncode, 0)
                self.assertEqual(path.consumer.process.returncode, 0)
                if operation == "scan":
                    self._check_rust_raw_frames(raw_command, raw.ready_info)

    def test_real_c_variants_preserve_unicode_file_and_loader_boundaries(self):
        proof = os.environ.get("BARRY_RAW_STDIN_BUILD_PROOF")
        if not proof:
            self.skipTest("set BARRY_RAW_STDIN_BUILD_PROOF after building the desktop consumers")
        from prepare_consumers import authenticate_rust_product

        artifacts = authenticate_rust_product(proof)["product_artifacts"]
        controls, _ = self._fixed_ean_plane()
        plane, stride = controls[1]
        entry = manifest_entry("C fixture Bárry 📷", plane, 640, 480, stride, self.root)
        shared, native = artifacts["c_shared_consumer"], artifacts["c_shared"]
        for command in ([artifacts["c_static_consumer"]], [shared, "--library", native]):
            with self.subTest(command=command):
                consumer = self.consumer([*command, "--participants", "1", "--ready"],
                                         initialization_timeout=10, request_timeout=5)
                result = consumer.scan(entry, symbology_mask=0x20000, ean_upc_subtypes=1)
                self.assertIn("4006381333931", [record["text"] for record in result["barcodes"]])
                consumer.close()
                self.assertEqual(consumer.process.returncode, 0)
        cpp = subprocess.run([artifacts["cpp_smoke"], "--participants", "1", "640", "480", str(stride), entry["path"]],
                             input=b"", capture_output=True, timeout=10)
        self.assertEqual(cpp.returncode, 0, cpp.stderr)
        self.assertTrue(json.loads(cpp.stdout)["full_scan"])
        for args in (["--ready"], ["--library", Path(native).name, "--ready"]):
            run = subprocess.run([shared, *args], input=b"", capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, b"")
            self.assertIn(b"--library", run.stderr)
        bad_library = Path(entry["path"]).with_suffix(Path(native).suffix)
        bad_library.write_bytes(b"not a native library")
        run = subprocess.run([shared, "--library", str(bad_library), "--ready"],
                             input=b"", capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(json.loads(run.stdout), {"error": "cannot load specified Barry library"})
        if os.name == "nt":
            system_library = Path(os.environ["SystemRoot"]) / "System32" / "kernel32.dll"
            run = subprocess.run([shared, "--library", str(system_library), "--ready"],
                                 input=b"", capture_output=True, timeout=10)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(json.loads(run.stdout), {"error": "Barry library missing ABI symbol: barry_abi_version"})
        # A wire NUL is a protocol error, not a C string terminator or EOF.
        header = f"640\t480\t{stride}\t0\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t32\t{entry['path']}".encode("utf-8")
        run = subprocess.run([shared, "--library", native, "--ready"], input=header + b"\0\n" + header + b"\n",
                             capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        ready, rejected, accepted, closed = map(json.loads, run.stdout.splitlines())
        self.assertTrue(ready["ready"])
        self.assertEqual(rejected, {"error": "protocol control character"})
        self.assertTrue(accepted["complete"])
        self.assertEqual(closed, {"closed": True})


if __name__ == "__main__":
    unittest.main()
