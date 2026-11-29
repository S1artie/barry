# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent generated grading, strict JSON and member authentication."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import independent_decoding_audit as audit


BODY = [0, 0, 10, 0, 10, 10, 0, 10]


def barcode(text=' A\0\n ', corners=None):
    return {'text': text, 'symbology': 'QR_CODE', 'corners': list(BODY if corners is None else corners),
            'fit_error': 0.0, 'votes': 1, 'scanlines': 0,
            'qr_info': {'version': 1, 'error_correction': 'L', 'mask': 0,
                        'corrected_codewords': 0, 'fnc1': 0, 'application_indicator': -1,
                        'sequence_index': -1, 'sequence_count': 0, 'sequence_parity': -1}}
def result(*barcodes, **changes):
    row = {'barcodes': list(barcodes) if barcodes else [barcode()], 'complete': True,
           'stop_reason': 'complete', 'elapsed_ms': 500, 'outer_elapsed_ms': 500,
           'error': None, 'status': 'success', 'success': True}
    row.update(changes)
    return row


def reference(text=' A\0\n ', corners=None):
    return {'value': text, 'corners': list(BODY if corners is None else corners)}


class IndependentScoreTests(unittest.TestCase):
    def test_clocks_are_both_inclusive_and_not_rounded(self):
        self.assertTrue(audit.score(result(), [reference()]))
        for clock in ('elapsed_ms', 'outer_elapsed_ms'):
            self.assertFalse(audit.score(result(**{clock: 500.000001}), [reference()]))
            for malformed in (None, True, -1, float('nan'), float('inf')):
                with self.subTest(clock=clock, malformed=malformed), self.assertRaises(audit.AuditError):
                    audit.score(result(**{clock: malformed}), [reference()])
        self.assertTrue(audit.score(result(elapsed_ms=400, outer_elapsed_ms=400), [reference()], budget=400))
        self.assertFalse(audit.score(result(elapsed_ms=400, outer_elapsed_ms=400.01), [reference()], budget=400))

    def test_missing_clocks_never_inherit_success_summary(self):
        for key in ('elapsed_ms', 'outer_elapsed_ms', 'complete', 'stop_reason', 'barcodes'):
            row = result()
            row.pop(key)
            with self.subTest(key=key), self.assertRaises(audit.AuditError):
                audit.score(row, [reference()])

    def test_explicit_terminal_input_failure_counts_zero_without_invented_clocks(self):
        row = result(barcodes=[], elapsed_ms=None, outer_elapsed_ms=None,
                     complete=None, stop_reason=None, error='original input is unreadable',
                     error_kind='input', protocol_error=False)
        self.assertFalse(audit.score(row, [reference()]))
        self.assertFalse(audit.score(row, [reference()], kind='CODE_39'))
        for missing in ('elapsed_ms', 'complete', 'barcodes'):
            malformed = deepcopy(row)
            malformed.pop(missing)
            with self.subTest(missing=missing), self.assertRaises(audit.AuditError):
                audit.score(malformed, [reference()])
        malformed = deepcopy(row)
        malformed.update(error_kind='protocol', protocol_error=True)
        with self.assertRaises(audit.AuditError):
            audit.score(malformed, [reference()])

    def test_deadline_partial_is_not_qr_primary_success(self):
        self.assertFalse(audit.score(result(complete=False, stop_reason='deadline'), [reference()]))
        with self.assertRaises(audit.AuditError):
            audit.score(result(complete=True, stop_reason='deadline'), [reference()])
        self.assertTrue(audit.score(result(complete=False, stop_reason='work_limit'), [reference()]))

    def test_linear_timely_correct_partial_policy_and_alias_remain(self):
        linear = barcode('0123456789012')
        linear.update(symbology='EAN_13', qr_info=None, votes=3, scanlines=3)
        row = result(linear, complete=False, stop_reason='deadline')
        self.assertTrue(audit.score(row, [reference('123456789012')], kind='UPC_A'))
        row['outer_elapsed_ms'] = 500.01
        self.assertFalse(audit.score(row, [reference('123456789012')], kind='UPC_A'))

    def test_exact_counted_control_text_type_and_multiplicity(self):
        for changed in ('A\0\n', ' A\n ', ' A\0\n  ', ' A\ufffd\n '):
            self.assertFalse(audit.score(result(barcode(changed)), [reference()]))
        wrong_type = barcode()
        wrong_type.update(symbology='CODE_128', qr_info=None)
        self.assertFalse(audit.score(result(wrong_type), [reference()]))
        self.assertFalse(audit.score(result(barcode(), barcode()), [reference()]))
        self.assertTrue(audit.score(result(barcode(), barcode()), [reference(), reference()]))
        self.assertTrue(audit.score(result(barcode('')), [reference('')]))

    def test_duplicate_payload_geometry_requires_one_to_one_matching(self):
        distant = [20, 0, 30, 0, 30, 10, 20, 10]
        refs = [reference(), reference(corners=distant)]
        self.assertFalse(audit.score(result(barcode(), barcode()), refs))
        self.assertTrue(audit.score(result(barcode(corners=distant), barcode()), refs))

    def test_projective_polygon_not_axis_aligned_bounding_box(self):
        diamond = [5, 0, 10, 5, 5, 10, 0, 5]
        self.assertAlmostEqual(audit.polygon_iou(diamond, BODY), .5)
        self.assertFalse(audit.score(result(barcode(corners=diamond)), [reference()]))
        self.assertAlmostEqual(audit.polygon_iou(BODY, [0, 10, 10, 10, 10, 0, 0, 0]), 1)
        # 8/10 area is an inclusive .80 boundary with no AABB substitution.
        shrunk = [0, 0, 8, 0, 8, 10, 0, 10]
        self.assertTrue(audit.score(result(barcode(corners=shrunk)), [reference()]))
        shrunk[2] = shrunk[4] = 7.99999
        self.assertFalse(audit.score(result(barcode(corners=shrunk)), [reference()]))

    def test_nonfinite_crossed_degenerate_geometry_fails_closed(self):
        for corners in ([0, 0, 10, 10, 10, 0, 0, 10], [0] * 8,
                        [0, 0, float('nan'), 0, 10, 10, 0, 10]):
            with self.subTest(corners=corners), self.assertRaises(audit.AuditError):
                audit.score(result(barcode(corners=corners)), [reference()])

    def test_metadata_cannot_be_absent_or_fabricated_line_votes(self):
        for key in ('qr_info', 'votes', 'scanlines', 'fit_error', 'corners'):
            item = barcode()
            item.pop(key)
            with self.subTest(key=key), self.assertRaises((audit.AuditError, KeyError)):
                audit.score(result(item), [reference()])
        for change in ({'votes': 2}, {'scanlines': 1}, {'fit_error': -1}):
            item = barcode()
            item.update(change)
            with self.assertRaises(audit.AuditError):
                audit.score(result(item), [reference()])

    def test_claimed_success_and_expected_fields_are_not_oracles(self):
        row = result(barcode('wrong'), expected='wrong', truth=reference('wrong'), success=True)
        self.assertFalse(audit.score(row, [reference()]))
        row = result(success=False, status='payload_mismatch')
        self.assertTrue(audit.score(row, [reference()]))
class NeutralInputTests(unittest.TestCase):
    def test_parent_traversal_and_symlink_members_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ('../escape', '/absolute', 'images\\escape'):
                with self.assertRaises(audit.AuditError):
                    audit.member(directory, name)
            (directory / 'target').write_bytes(b'input')
            (directory / 'link').symlink_to(directory / 'target')
            with self.assertRaises(audit.AuditError):
                audit.member(directory, 'link')
    def test_strict_json_rejects_nonfinite_and_duplicate_identity_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'bad.json'
            for text in ('{"clock":NaN}', '{"cohort_id":"one","cohort_id":"two"}'):
                path.write_text(text)
                with self.assertRaises(audit.AuditError):
                    audit.document(path)
                with self.assertRaises(audit.AuditError):
                    audit.journal(path)

    def test_owner_ack_and_reap_are_both_required(self):
        from rust_first_evidence_audit import validate_lifecycle
        clean = [{"pid": pid, "shutdown_acknowledged": True,
                  "shutdown_error": None, "reaped": True, "exitcode": 0, "ready": True,
                  "initialization_started": 100., "ready_monotonic": 101.,
                  "initialization_seconds": 1.} for pid in (123, 124)]
        validate_lifecycle(clean, 1)
        for key, value in (("shutdown_acknowledged", False), ("reaped", False),
                           ("shutdown_error", "close failed"), ("exitcode", 1)):
            bad = deepcopy(clean)
            bad[0][key] = value
            with self.subTest(key=key), self.assertRaises(audit.AuditError):
                validate_lifecycle(bad, 1)
        with self.assertRaises(audit.AuditError):
            validate_lifecycle(clean[:1], 1)
