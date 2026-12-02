# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Input, grading, provenance and real-child contracts for the quality gate."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
PROJECT_ROOT = ROOT

import generated_decoding_quality as quality
from raw_protocol import OPTIONS_CONTRACT_VERSION, PROTOCOL_VERSION, request_options, supported_mask


QUAD = [0., 0., 100., 0., 100., 100., 0., 100.]
_OWNED_FAMILY = 'CODE_128'
_OWNED_PAYLOAD = 'BARRY-128'
_QUALITY_SUBTYPE_WORDS = {'ean_upc_subtypes': 15, 'supplement_policy': 0,
                          'itf_subtypes': 7, 'itf_min_length': 0, 'itf_max_length': -1,
                          'qr_subtypes': 7, 'pdf417_subtypes': 3, 'databar_subtypes': 127,
                          'databar_read_linked_component': 1}


def _quality_request(target):
    return {'protocol_version': PROTOCOL_VERSION, 'options_contract': OPTIONS_CONTRACT_VERSION,
            'budget_ms': 500, 'enabled_mask': supported_mask(target),
            **_QUALITY_SUBTYPE_WORDS, 'max_regions': 32}


def linear_record(text='12345670', symbology='EAN_8', corners=QUAD):
    return {'text': text, 'symbology': symbology, 'corners': list(corners)}


def linear_truth(value='12345670', symbology='EAN_8', corners=QUAD):
    return {'value': value, 'symbology': symbology, 'corners': list(corners)}


def aztec_truth(payload=b'\x00\xffA\x00', *, corners=QUAD, **fields):
    return {'symbology': 'AZTEC', 'value': None, 'corners': list(corners),
            'payload_bytes_hex': payload.hex(), 'variant': 'compact', 'compact': True,
            'layers': 1, 'eci_controls': [], 'gs1': False, 'reader_initialization': False,
            'sequence_index': -1, 'sequence_count': 0, 'sequence_id_bytes_hex': '', **fields}


def aztec_record(payload=b'\x00\xffA\x00', *, text='', corners=QUAD, **fields):
    return {'symbology': 'AZTEC', 'text': text, 'corners': list(corners), 'votes': 1, 'scanlines': 0,
            'qr_info': None, 'data_matrix_info': None, 'pdf417_info': None,
            'aztec_info': {'payload_bytes': list(payload), 'has_text': bool(text), 'compact': True,
                           'layers': 1, 'data_codewords': 9, 'corrected_codewords': 0,
                           'mode_corrected_codewords': 0, 'eci_controls': [], 'gs1': False,
                           'reader_initialization': False, 'sequence_index': -1,
                           'sequence_count': 0, 'sequence_id_bytes': [], **fields}}


def maxicode_truth(payload=b'A\x1dB', *, value='A\x1dB', corners=QUAD, **fields):
    return {'symbology': 'MAXICODE', 'value': value, 'corners': list(corners),
            'payload_bytes_hex': payload.hex(), 'mode': 2, 'postal_code': '001234567',
            'country_code': '840', 'service_class': '007', 'eci_controls': [],
            'sequence_index': -1, 'sequence_count': 0, **fields}


def maxicode_record(payload=b'A\x1dB', *, value='A\x1dB', corners=QUAD, **fields):
    return {'symbology': 'MAXICODE', 'text': '' if value is None else value,
            'corners': list(corners), 'votes': 1, 'scanlines': 0,
            'qr_info': None, 'data_matrix_info': None, 'pdf417_info': None, 'aztec_info': None,
            'maxicode_info': {'payload_bytes': list(payload), 'has_text': value is not None,
                              'mode': 2, 'postal_code': '001234567', 'country_code': '840',
                              'service_class': '007', 'eci_controls': [], 'sequence_index': -1,
                              'sequence_count': 0, 'primary_corrected_codewords': 0,
                              'secondary_corrected_codewords': 0, **fields}}


def dotcode_truth(payload=b'\xff\x00\xfe\xc3\xa9', *, value=None, corners=QUAD, **fields):
    return {'symbology': 'DOTCODE', 'value': value, 'corners': list(corners),
            'payload_bytes_hex': payload.hex(), 'dotcode_info': {
                'rows': 21, 'columns': 20, 'mask': 2, 'gs1': False, 'reader_programming': False,
                'macro_format': None, 'eci_controls': [[0, 811799], [3, 26]],
                'sequence_index': None, 'sequence_count': None, **fields}}


def dotcode_record(truth, *, corrections=0):
    text = truth['value']
    info = deepcopy(truth['dotcode_info'])
    if not info['rows'] % 2:
        info['rows'], info['columns'] = info['columns'], info['rows']
    return {'symbology': 'DOTCODE', 'text': '' if text is None else text,
            'corners': list(truth['corners']), 'votes': 1, 'scanlines': 0,
            'dotcode_info': {**info, 'has_text': text is not None,
                             'payload_bytes': list(bytes.fromhex(truth['payload_bytes_hex'])),
                             'corrected_codewords': corrections}}


class GradingContractTests(unittest.TestCase):
    def grade(self, *, expected='12345670', symbology='EAN_8', barcodes=None,
              references=None, elapsed=500., outer=500., complete=True,
              reason='complete', error=None):
        return quality.grade_result(
            [linear_truth(expected, symbology)] if references is None else references,
            symbology, [linear_record(expected, symbology)] if barcodes is None else barcodes,
            elapsed, outer, complete, reason, error=error)

    def test_all_individual_inclusive_ninety_percent_floors(self):
        for kind in quality._GRADED_FORMATS:
            for count in (200, 1000):
                threshold = 9 * count // 10
                self.assertFalse(quality.passes_type(kind, threshold - 1, count))
                self.assertTrue(quality.passes_type(kind, threshold, count))
                self.assertEqual(quality._required(kind, count), threshold)
        for counters in ((0, 0), (True, 200), (190, True), (190., 200),
                         (190, 200.), (-1, 200), (201, 200), (0, -1)):
            with self.subTest(counters=counters), self.assertRaises(ValueError):
                quality.passes_type('EAN_8', *counters)
        with self.assertRaises(ValueError):
            quality.passes_type('unknown', 1, 1)

    def test_historical_metrics_remain_separate_and_unchanged(self):
        for kind, required in (('EAN_8', 190), ('CODE_128', 161), ('QR_CODE', 951)):
            count = 1000 if kind == 'QR_CODE' else 200
            self.assertEqual(quality.historical_required(kind, count), required)
            self.assertFalse(quality.historical_passes_type(kind, required - 1, count))
            self.assertTrue(quality.historical_passes_type(kind, required, count))
        record = linear_record(corners=[50., 0., 150., 0., 150., 100., 50., 100.])
        strict = self.grade(barcodes=[record], complete=False, reason='deadline')
        historical = quality.historical_grade_linear_result(
            '12345670', 'EAN_8', [record], 500., 500., False, 'deadline')
        self.assertTrue(historical['success'])
        self.assertFalse(strict['success'])

    def test_exact_both_clock_boundaries_and_no_transport_substitution(self):
        self.assertTrue(self.grade()['success'])
        for name in ('elapsed', 'outer'):
            self.assertEqual(self.grade(**{name: 500.000001})['status'], 'over_budget')
            for value in (None, float('nan'), float('inf'), -float('inf'),
                          -1, True, '1', 10 ** 1000):
                row = self.grade(**{name: value})
                self.assertEqual(row['status'], 'error')
                self.assertTrue(row['protocol_error'])
                self.assertIsNone(row['elapsed_ms' if name == 'elapsed' else 'outer_elapsed_ms'])
                json.dumps(row, allow_nan=False)
        case = {'expected': '12345670', 'symbology': 'EAN_8', 'truth': linear_truth()}
        record = {'barcodes': [linear_record()], 'elapsed_ms': 500., 'outer_elapsed_ms': 500.,
                  'complete': False, 'stop_reason': 'region_limit',
                  'transport_wall_ms': 900., 'wall_ms': 1000.}
        row = quality._outcome(case, record)
        self.assertTrue(row['success'])
        self.assertEqual((row['transport_wall_ms'], row['wall_ms']), (900., 1000.))
        record['outer_elapsed_ms'] = None
        self.assertFalse(quality._outcome(case, record)['success'])

    def test_deadline_never_qualifies_but_finished_non_deadline_partials_can(self):
        row = self.grade(complete=False, reason='deadline')
        self.assertEqual(row['status'], 'deadline')
        self.assertTrue(row['deadline_partial_joint'])
        self.assertFalse(row['strict_non_deadline'])
        for reason in ('region_limit', 'work_limit'):
            row = self.grade(complete=False, reason=reason)
            self.assertTrue(row['success'])
            self.assertTrue(row['partial'])
        for kwargs in ({'complete': 1}, {'reason': None}, {'reason': 'invented'},
                       {'complete': False}, {'complete': True, 'reason': 'region_limit'},
                       {'error': ''}):
            self.assertTrue(self.grade(**kwargs)['protocol_error'])

    def test_status_precedence_and_terminal_ordinary_error(self):
        self.assertEqual(self.grade(error='owned failure', elapsed=501)['status'], 'error')
        self.assertEqual(self.grade(barcodes=[], elapsed=501)['status'], 'over_budget')
        self.assertEqual(self.grade(barcodes=[])['status'], 'no_decode')
        self.assertEqual(self.grade(barcodes=[linear_record('wrong')])['status'], 'payload_mismatch')
        row = self.grade(barcodes=[], elapsed=None, outer=None, complete=None,
                         reason=None, error='ordinary owned image failure')
        self.assertEqual(row['status'], 'error')
        self.assertFalse(row['protocol_error'])

    def test_aztec_exact_bytes_and_metadata_independent_of_display(self):
        def grade(expected, actual):
            return self.grade(symbology='AZTEC', references=[expected], barcodes=[actual])['status']

        expected = aztec_truth(value='review-only caption', presentation_text='also not evidence')
        self.assertEqual(grade(expected, aztec_record()), 'success')
        self.assertEqual(grade(expected, aztec_record(b'\x00\xffA')), 'payload_mismatch')
        self.assertEqual(grade(expected, linear_record(text='review-only caption')), 'payload_mismatch')
        self.assertEqual(grade(expected, aztec_record(reader_initialization=True)), 'payload_mismatch')
        self.assertEqual(grade(aztec_truth(reader_initialization=True),
                               aztec_record(reader_initialization=True)), 'success')
        # Display-identical UTF-8 and Latin-1 are not byte-identical.
        eci = aztec_truth(b'\xc3\xa9', eci_controls=[[0, 26]])
        self.assertEqual(grade(eci, aztec_record(b'\xc3\xa9', text='é', eci_controls=[[0, 26]])), 'success')
        self.assertEqual(grade(eci, aztec_record(b'\xe9', text='é', eci_controls=[[0, 3]])), 'payload_mismatch')

        controls = [[0, 25], [0, 27], [2, 26]]
        expected = aztec_truth(eci_controls=controls, gs1=True, layers=2,
                               sequence_index=1, sequence_count=3, sequence_id_bytes_hex='0058')
        actual = aztec_record(eci_controls=controls, gs1=True, layers=2, data_codewords=28,
                              sequence_index=1, sequence_count=3, sequence_id_bytes=[0, 88])
        self.assertEqual(grade(expected, actual), 'success')
        for field, value in (('eci_controls', [controls[1], controls[0], controls[2]]),
                             ('eci_controls', [*controls[:2], [3, 26]]), ('gs1', False),
                             ('layers', 3), ('sequence_index', 0), ('sequence_count', 4),
                             ('sequence_id_bytes', [88])):
            with self.subTest(field=field, value=value):
                changed = {**actual, 'aztec_info': {**actual['aztec_info'], field: value}}
                self.assertEqual(grade(expected, changed), 'payload_mismatch')
        self.assertTrue(quality.passes_type('AZTEC', 900, 1000))
        self.assertFalse(quality.passes_type('AZTEC', 899, 1000))

    def test_aztec_requires_joint_geometry_and_complete_typed_records(self):
        def grade(refs, records, **options):
            return self.grade(symbology='AZTEC', references=refs, barcodes=records, **options)

        # Compact layer 2 and Full layer 1 both have 19-by-19 modules.
        right = [x + 200 if i % 2 == 0 else x for i, x in enumerate(QUAD)]
        refs = [aztec_truth(layers=2), aztec_truth(variant='full', compact=False, corners=right)]
        records = [aztec_record(layers=2, corners=right), aztec_record(compact=False)]
        self.assertTrue(grade(refs, records)['payload_success'])
        self.assertEqual(grade(refs, records)['status'], 'geometry_mismatch')
        self.assertEqual(grade(refs, [records[0], records[0]])['status'], 'payload_mismatch')
        self.assertTrue(grade(refs, [aztec_record(compact=False, corners=right),
                                     aztec_record(layers=2)])['success'])
        for width, status in ((80., 'success'), (79.99, 'geometry_mismatch')):
            self.assertEqual(grade([aztec_truth()], [aztec_record(corners=[
                0., 0., width, 0., width, 100., 0., 100.])])['status'], status)
        self.assertEqual(grade([aztec_truth()], [aztec_record()], outer=500.01)['status'], 'over_budget')
        self.assertEqual(grade([aztec_truth()], [aztec_record()], complete=False, reason='deadline')['status'],
                         'deadline')
        incomplete = aztec_record()
        del incomplete['aztec_info']
        for malformed in (incomplete, aztec_record(data_codewords=0), aztec_record(compact=1),
                          aztec_record(eci_controls=[[2, 26], [1, 26]])):
            self.assertTrue(grade([aztec_truth()], [malformed])['protocol_error'])
        for malformed in (aztec_truth(variant='full'), aztec_truth(payload_bytes_hex='00FF4100'),
                          aztec_truth(eci_controls=[[True, 26]])):
            with self.assertRaisesRegex(ValueError, 'invalid reference'):
                grade([malformed], [aztec_record()])

    def test_databar_joint_identity_keeps_gs_and_packet_bytes_and_rejects_spurious_reads(self):
        text = '10ABC\x1d21123'
        info = {'layout': 'EXPANDED', 'data_rows': 1, 'linkage': 'CC_B',
                'primary_length': 5, 'secondary_offset': 6}
        truth = {'symbology': 'GS1_DATABAR', 'value': text, 'corners': QUAD,
                 'payload_bytes_hex': text.encode('ascii').hex(),
                 'data_bar_info': {**info, 'extra_packets': [{'identifier': ']e1', 'bytes_hex': '323139'}]}}
        record = {'symbology': 'GS1_DATABAR', 'text': text, 'corners': QUAD,
                  'votes': 2, 'scanlines': 3, 'data_bar_info': {
                      **info, 'extra_packets': [{'identifier': ']e1', 'bytes': list(b'219')}]}}

        def grade(records, references=None, **options):
            return self.grade(symbology='GS1_DATABAR', references=[truth] if references is None else references,
                              barcodes=records, **options)

        self.assertTrue(grade([record])['success'])
        self.assertEqual(truth['data_bar_info']['extra_packets'], [{'identifier': ']e1', 'bytes_hex': '323139'}])
        self.assertEqual(grade([record], elapsed=500.001)['status'], 'over_budget')
        self.assertEqual(grade([record], outer=500.001)['status'], 'over_budget')
        self.assertEqual(grade([record], complete=False, reason='deadline')['status'], 'deadline')
        for actual in (
            {**record, 'data_bar_info': {**record['data_bar_info'], 'linkage': 'CC_A'}},
            {**record, 'data_bar_info': {**info, 'extra_packets': []}},
            {**record, 'data_bar_info': {**info, 'extra_packets': [
                {'identifier': ']e1', 'bytes': list(b'211')}]}},
            {**record, 'text': '10ABC', 'data_bar_info': {**info, 'extra_packets': [],
                                                         'linkage': 'LINKED_UNREAD', 'secondary_offset': None}},
        ):
            self.assertEqual(grade([actual])['status'], 'payload_mismatch')
        for malformed in ({**record, 'votes': 1}, {**record, 'text': '10ABC<GS>21123'},
                          {**record, 'data_bar_info': {**record['data_bar_info'], 'secondary_offset': 5}}):
            self.assertTrue(grade([malformed])['protocol_error'])
        unrelated = {**linear_record(), 'data_bar_info': None}
        spurious = grade([record, unrelated])
        self.assertEqual(spurious['status'], 'payload_mismatch')
        self.assertEqual(spurious['unverified_decoded_indices'], [1])
        self.assertEqual(spurious['barcodes'], [record, unrelated])
        shifted = [v + (150 if i % 2 == 0 else 0) for i, v in enumerate(QUAD)]
        self.assertEqual(grade([record, record], [truth, {**truth, 'corners': shifted}])['status'],
                         'geometry_mismatch')
        self.assertTrue(grade([record, {**record, 'corners': shifted}],
                              [truth, {**truth, 'corners': shifted}])['success'])

    def test_dotcode_quality_compares_stable_counted_truth_not_correction_count(self):
        truth = dotcode_truth()
        expected = dotcode_record(truth, corrections=2)
        shifted = [v + (150 if i % 2 == 0 else 0) for i, v in enumerate(QUAD)]

        def grade(records, refs=None, **options):
            return self.grade(symbology='DOTCODE', references=[truth] if refs is None else refs,
                              barcodes=records, **options)

        self.assertEqual(grade([expected])['status'], 'success')
        transposed = dotcode_truth(rows=20, columns=21)
        self.assertTrue(grade([expected], [transposed])['success'])
        self.assertEqual((transposed['dotcode_info']['rows'], transposed['dotcode_info']['columns']), (20, 21))
        wrong_fold = {**expected, 'dotcode_info': {**expected['dotcode_info'], 'rows': 20, 'columns': 21}}
        self.assertFalse(grade([wrong_fold], [transposed])['success'])
        self.assertEqual(grade([expected], elapsed=500.001)['status'], 'over_budget')
        self.assertEqual(grade([expected], outer=500.001)['status'], 'over_budget')
        self.assertEqual(grade([expected], complete=False, reason='deadline')['status'], 'deadline')
        for field, value in (('mask', 1), ('rows', 23), ('eci_controls', [[0, 899], [3, 26]]),
                             ('payload_bytes', [254, 0, 254, 195, 169]),
                             ('sequence_index', 17), ('reader_programming', True)):
            actual = deepcopy(expected)
            actual['dotcode_info'][field] = value
            if field == 'sequence_index':
                actual['dotcode_info']['sequence_count'] = 35
            with self.subTest(field=field):
                self.assertEqual(grade([actual])['status'], 'payload_mismatch')
        for actual in ({**expected, 'votes': 2}, {**expected, 'text': 'hex:ff00fec3a9'},
                       {**expected, 'dotcode_info': None}):
            self.assertTrue(grade([actual])['protocol_error'])
        other = {**linear_record(), 'dotcode_info': None}
        self.assertEqual(grade([expected, other])['status'], 'payload_mismatch')
        self.assertEqual(self.grade(barcodes=[linear_record(), expected])['status'], 'payload_mismatch')
        refs = [truth, {**truth, 'corners': shifted}]
        self.assertEqual(grade([expected, expected], refs)['status'], 'geometry_mismatch')
        self.assertTrue(grade([{**expected, 'corners': shifted}, expected], refs)['success'])
        with self.assertRaisesRegex(ValueError, 'invalid reference'):
            grade([expected], [{**truth, 'dotcode_info': {**truth['dotcode_info'], 'corrected_codewords': 2}}])

    def test_maxicode_exact_carrier_bytes_text_eci_and_append(self):
        def grade(expected, actual):
            return self.grade(symbology='MAXICODE', references=[expected], barcodes=[actual])['status']

        self.assertEqual(grade(maxicode_truth(), maxicode_record()), 'success')
        self.assertEqual(grade(maxicode_truth(), maxicode_record(
            primary_corrected_codewords=2, secondary_corrected_codewords=1)), 'success')
        for fields in ({'postal_code': '1234567'}, {'country_code': '124'}, {'service_class': '008'},
                       {'sequence_index': 0, 'sequence_count': 2}):
            with self.subTest(fields=fields):
                self.assertEqual(grade(maxicode_truth(), maxicode_record(**fields)), 'payload_mismatch')
        payload = b'[)>\x1e01\x1d01A\x00\xff\x04'
        mode3 = {'mode': 3, 'postal_code': 'AB12  ', 'country_code': '124', 'eci_controls': [[0, 3]],
                 'sequence_index': 1, 'sequence_count': 2}
        options = {'value': payload.decode('latin-1'), **mode3}
        expected = maxicode_truth(payload, **options)
        self.assertEqual(grade(expected, maxicode_record(payload, **options)), 'success')
        for fields in ({'postal_code': 'AB12 B'}, {'sequence_index': 0}, {'sequence_count': 3},
                       {'eci_controls': [[0, 3], [1, 3]]}):
            with self.subTest(fields=fields):
                self.assertEqual(grade(expected, maxicode_record(payload, **{**options, **fields})),
                                 'payload_mismatch')
        stripped = payload[9:]
        self.assertEqual(grade(expected, maxicode_record(stripped, **{
            **options, 'value': stripped.decode('latin-1')})), 'payload_mismatch')
        no_carrier = {'postal_code': None, 'country_code': None, 'service_class': None}
        for mode in (4, 5, 6):
            fields = {'mode': mode, **no_carrier}
            self.assertEqual(grade(maxicode_truth(**fields), maxicode_record(**fields)), 'success')
        self.assertEqual(grade(maxicode_truth(mode=4, **no_carrier), maxicode_record(mode=6, **no_carrier)),
                         'payload_mismatch')
        self.assertEqual(grade(maxicode_truth(b'\xc3\xa9', value='é', eci_controls=[[0, 26]]),
                               maxicode_record(b'\xe9', value='é', eci_controls=[[0, 3]])),
                         'payload_mismatch')
        for payload, value, controls in ((b'', '', []), (b'\xff', None, [[0, 26]]),
                                         (b'\x00A', None, [[0, 25]]), (b'A\xc3\xa9', 'Aé', [[1, 26]])):
            with self.subTest(payload=payload, controls=controls):
                fields = {'value': value, 'eci_controls': controls}
                self.assertEqual(grade(maxicode_truth(payload, **fields), maxicode_record(payload, **fields)),
                                 'success')
        self.assertEqual(grade(maxicode_truth(b'', value=''), maxicode_record(b'', value=None)),
                         'error')

    def test_maxicode_rejects_malformed_records_and_matches_whole_bodies_once(self):
        def grade(refs, records):
            return self.grade(symbology='MAXICODE', references=refs, barcodes=records)

        ref, actual = maxicode_truth(), maxicode_record()
        missing = {key: value for key, value in actual.items() if key != 'maxicode_info'}
        malformed = [
            missing, {**actual, 'text': 'A B'},
            maxicode_record(mode=2.0), maxicode_record(country_code=840),
            maxicode_record(eci_controls=[[0, True]]), maxicode_record(eci_controls=[[2, 26], [1, 26]]),
            maxicode_record(sequence_index=False, sequence_count=2), maxicode_record(sequence_count=9),
            maxicode_record(primary_corrected_codewords=True), maxicode_record(secondary_corrected_codewords=41),
            maxicode_record(unexpected=True),
        ]
        for record in malformed:
            with self.subTest(record=record):
                self.assertTrue(grade([ref], [record])['protocol_error'])
        for wrong_ref in (maxicode_truth(value='A B'), maxicode_truth(mode=2.0),
                          maxicode_truth(service_class=7), maxicode_truth(payload_bytes_hex='411D42')):
            with self.assertRaisesRegex(ValueError, 'invalid reference'):
                grade([wrong_ref], [actual])

        right = [x + 200 if i % 2 == 0 else x for i, x in enumerate(QUAD)]
        refs = [ref, maxicode_truth(corners=right, service_class='008')]
        correct = maxicode_record(corners=right, service_class='008')
        self.assertTrue(grade(refs, [correct, actual])['success'])
        crossed = [maxicode_record(service_class='008'), maxicode_record(corners=right)]
        self.assertEqual(grade(refs, crossed)['status'], 'geometry_mismatch')
        spurious = {**linear_record(), 'maxicode_info': None}
        self.assertEqual(grade(refs, [correct, actual, spurious])['status'], 'payload_mismatch')
        self.assertEqual(grade([ref], [spurious])['status'], 'payload_mismatch')
        self.assertEqual(grade([ref], [actual, actual])['status'], 'payload_mismatch')
        for width, status in ((80., 'success'), (79.99, 'geometry_mismatch')):
            cropped = [0., 0., width, 0., width, 100., 0., 100.]
            self.assertEqual(grade([ref], [maxicode_record(corners=cropped)])['status'], status)

    def test_control_text_type_and_exact_multiplicity_without_repairs(self):
        for text in ('\x00\x1d\n', '  leading and trailing  ', '', '000123'):
            self.assertTrue(self.grade(expected=text, symbology='CODE_93')['success'])
            self.assertFalse(self.grade(expected=text, symbology='CODE_93',
                                       barcodes=[linear_record(text + ' ', 'CODE_93')])['success'])
        for record in (linear_record(' 12345670'), linear_record('12345670 '),
                       linear_record(symbology='EAN_13')):
            self.assertFalse(self.grade(barcodes=[record])['success'])
        for extra in (linear_record(), linear_record('wrong')):
            row = self.grade(barcodes=[linear_record(), extra])
            self.assertEqual(row['status'], 'payload_mismatch')
            self.assertTrue(row['found_value_with_extras'])
        refs = [linear_truth(), linear_truth()]
        self.assertTrue(self.grade(references=refs, barcodes=[linear_record(), linear_record()])['success'])
        self.assertFalse(self.grade(references=refs)['success'])

    def test_only_bidirectional_upca_ean13_equivalence(self):
        for value, kind, text, other in (
                ('123456789012', 'UPC_A', '0123456789012', 'EAN_13'),
                ('0123456789012', 'EAN_13', '123456789012', 'UPC_A')):
            self.assertTrue(self.grade(expected=value, symbology=kind,
                                       barcodes=[linear_record(text, other)])['success'])
            self.assertFalse(self.grade(expected=value, symbology=kind,
                                        barcodes=[linear_record(text, other, [50., 0., 150., 0., 150., 100., 50., 100.])])['success'])
        for value, kind, text, other in (
                ('123456789012', 'UPC_A', '123456789012', 'EAN_13'),
                ('01234567', 'UPC_E', '01234567', 'UPC_A'),
                ('01234567', 'ITF', '01234567', 'ITF_14'),
                ('01234567', 'ITF_14', '01234567', 'ITF'),
                ('1234567890123', 'EAN_13', '234567890123', 'UPC_A')):
            self.assertFalse(self.grade(expected=value, symbology=kind,
                                        barcodes=[linear_record(text, other)])['success'])

    def test_all_linear_formats_require_fitted_polygon_not_aabb(self):
        for kind in quality._EAN_UPC | quality._LINEAR:
            row = self.grade(symbology=kind, barcodes=[
                dict(linear_record(symbology=kind, corners=[50., 0., 150., 0., 150., 100., 50., 100.]),
                     left=0, top=0, right=100, bottom=100)])
            self.assertEqual(row['status'], 'geometry_mismatch')
            self.assertTrue(row['payload_success'])
        for width, expected in ((80., True), (79.999, False)):
            self.assertEqual(self.grade(barcodes=[linear_record(corners=[
                0., 0., width, 0., width, 100., 0., 100.])])['success'], expected)
        diamond = [50., 0., 100., 50., 50., 100., 0., 50.]
        self.assertFalse(self.grade(barcodes=[linear_record(corners=diamond)])['success'])

    def test_maximum_matching_and_payload_geometry_cannot_split_assignments(self):
        def shifted(x):
            return [v + (x if i % 2 == 0 else 0) for i, v in enumerate(QUAD)]
        refs = [linear_truth(corners=shifted(10)), linear_truth(corners=shifted(20))]
        row = self.grade(references=refs, barcodes=[
            linear_record(corners=shifted(10)), linear_record(corners=shifted(0))])
        self.assertTrue(row['success'])
        self.assertEqual({(p['prediction'], p['truth']) for p in row['matches']}, {(0, 1), (1, 0)})
        refs = [linear_truth('left'), linear_truth('right', corners=shifted(200))]
        row = self.grade(references=refs, barcodes=[
            linear_record('right'), linear_record('left', corners=shifted(200))])
        self.assertTrue(row['payload_success'])
        self.assertEqual(row['status'], 'geometry_mismatch')

    def test_three_payload_spatial_permutation_preserves_prediction_truth_indices(self):
        quads = [[x, 0., x + 100., 0., x + 100., 100., x, 100.]
                 for x in (0., 200., 400.)]
        refs = [linear_truth(value, 'CODE_39', corners)
                for value, corners in zip(('A', 'B', 'C'), quads)]
        row = self.grade(symbology='CODE_39', references=refs, barcodes=[
            linear_record(('A', 'B', 'C')[i], 'CODE_39', quads[i]) for i in (1, 2, 0)])
        self.assertTrue(row['success'])
        self.assertEqual({(pair['prediction'], pair['truth']) for pair in row['matches']},
                         {(0, 1), (1, 2), (2, 0)})
        self.assertEqual(row['unverified_decoded_indices'], [])

    def test_malformed_geometry_metadata_and_nonfinite_records_fail_closed(self):
        malformed = (None, {}, [None], [{'text': 1, 'symbology': 'EAN_8'}],
                     [{'text': '12345670', 'symbology': 'EAN_8'}],
                     [linear_record(corners=[float('nan')] * 8)],
                     [linear_record(corners=[0.] * 8)],
                     [dict(linear_record(), qr_info={})])
        for value in malformed:
            row = self.grade(barcodes=value) if value is not None else quality.grade_result(
                [linear_truth()], 'EAN_8', None, 1, 1, True, 'complete')
            self.assertEqual(row['status'], 'error')
            self.assertTrue(row['protocol_error'])
            json.dumps(row, allow_nan=False)

    def test_replay_is_identical_and_ignores_forged_success(self):
        case = {'expected': '12345670', 'symbology': 'EAN_8', 'truth': linear_truth()}
        row = quality._outcome(case, {'barcodes': [linear_record()], 'elapsed_ms': 500.,
                                    'outer_elapsed_ms': 500., 'complete': False,
                                    'stop_reason': 'deadline'})
        saved = json.loads(json.dumps(row, allow_nan=False))
        self.assertEqual(quality._outcome(case, saved), row)
        saved.update(success=True, status='success')
        self.assertEqual(quality._outcome(case, saved)['status'], 'deadline')

    def test_pooled_average_or_duplicate_rows_cannot_rescue_failed_type(self):
        rows = []
        for kind, successes in (('EAN_8', 179), ('CODE_128', 200)):
            rows.extend({'symbology': kind, 'index': i,
                         'status': 'success' if i < successes else 'no_decode'} for i in range(200))
        result = quality._summarize(rows, ('EAN_8', 'CODE_128'), 200, Path('/owned'))
        self.assertGreater(379 / 400, .9)
        self.assertFalse(result['EAN_8']['passed'])
        self.assertTrue(result['CODE_128']['passed'])
        for invalid in ([dict(rows[200], index=0) for _ in range(200)],
                        rows[200:] + [dict(rows[200])]):
            self.assertFalse(quality._summarize(invalid, ('CODE_128',), 200, Path('/owned'))['CODE_128']['passed'])


class _OwnedDatasetFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from barry_testdata import generate
        # Tiny generated fixtures use the current writer contract. Historical profile4
        # remains covered separately by the immutable CohortCacheTests parents.
        profile = json.loads((PROJECT_ROOT / 'tests/barry_testdata/default-profile.json').read_bytes())
        profile_patch = patch.object(quality, 'QUALITY_PROFILE', profile)
        profile_patch.start()
        cls.addClassCleanup(profile_patch.stop)
        cls.temporary = tempfile.TemporaryDirectory(prefix='barry-quality-contract-')
        cls.root = Path(cls.temporary.name)
        cls.dataset = generate(_OWNED_FAMILY, count=2, seed=0, output_dir=cls.root / 'original',
                               workers=1, profile=deepcopy(quality.QUALITY_PROFILE))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def clone(self, name):
        destination = self.root / name
        shutil.copytree(self.dataset, destination)
        self.addCleanup(shutil.rmtree, destination)
        return destination

    def inventory(self, path):
        return {str(p.relative_to(path)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                for p in path.rglob('*') if p.is_file()}


class SmallOwnedDatasetTests(_OwnedDatasetFixture):
    def test_actual_small_dataset_members_truth_and_count_seed_contract(self):
        from barry_testdata import _contract, _recipes
        manifest = quality._authenticated_manifest(self.dataset, _OWNED_FAMILY, 2)
        self.assertEqual([e['index'] for e in manifest['entries']], [0, 1])
        self.assertNotEqual(_contract(_OWNED_FAMILY, 200, 0, quality.QUALITY_PROFILE),
                            _contract(_OWNED_FAMILY, 1000, 0, quality.QUALITY_PROFILE))
        self.assertNotEqual(next(_recipes(_OWNED_FAMILY, 200, 0))[1],
                            next(_recipes(_OWNED_FAMILY, 1000, 0))[1])
        cases = quality._cases(self.dataset, _OWNED_FAMILY, 2)
        self.assertEqual({c['symbology'] for c in cases}, {_OWNED_FAMILY})
        for case in cases:
            ref = json.loads((self.dataset / case['entry']['reference']).read_text())
            self.assertEqual(case['expected'], ref['objects'][0]['value'])
            self.assertEqual(case['image_id'], _OWNED_FAMILY + '/' + Path(case['entry']['image']).name)

    def test_finder_only_hardlink_view_preserves_original_files_and_paths(self):
        root = self.clone('finder')
        (root / '.DS_Store').write_bytes(b'owned harmless Finder data')
        (root / 'images' / '._000000.png').write_bytes(b'owned harmless AppleDouble')
        before = self.inventory(root)
        quality._authenticated_manifest(root, _OWNED_FAMILY, 2)
        self.assertEqual(self.inventory(root), before)
        cases = quality._cases(root, _OWNED_FAMILY, 2)
        self.assertTrue(all(Path(c['dataset']) == root for c in cases))
        self.assertTrue(all((root / c['entry']['image']).is_file() for c in cases))

    def test_foreign_modified_and_symlink_members_are_refused_without_repair(self):
        for name, mutate in (
                ('foreign', lambda p: (p / 'foreign.txt').write_text('not owned')),
                ('modified', lambda p: next((p / 'images').glob('*.png')).write_bytes(b'broken')),
                ('link', lambda p: (p / '.DS_Store').symlink_to(self.dataset / 'manifest.json')),
                ('foreign_dir', lambda p: (p / 'foreign').mkdir())):
            with self.subTest(name=name):
                root = self.clone(name)
                mutate(root)
                before = self.inventory(root)
                with self.assertRaises((ValueError, OSError)):
                    quality._authenticated_manifest(root, _OWNED_FAMILY, 2)
                self.assertEqual(self.inventory(root), before)

    def test_changed_profile_or_environment_contract_is_not_reusable(self):
        from barry_testdata import _contract
        current = _contract(_OWNED_FAMILY, 2, 0, quality.QUALITY_PROFILE)
        changed_profile = deepcopy(current)
        changed_profile['generation_profile']['input']['category_levels']['defocus'] = 1
        changed_environment = deepcopy(current)
        changed_environment['environment']['numpy_version'] = 'different'
        changed_source = deepcopy(current)
        changed_source['sources']['_scenes'] = '0' * 64
        for contract in (changed_profile, changed_environment, changed_source):
            with self.assertRaises(ValueError):
                quality._authenticated_manifest(self.dataset, _OWNED_FAMILY, 2, contract)

    def test_actual_profile_change_owns_a_distinct_cohort_without_touching_original(self):
        from barry_testdata import generate
        before = self.inventory(self.dataset)
        changed = deepcopy(quality.QUALITY_PROFILE)
        changed['category_levels']['defocus'] = 1
        other = generate(_OWNED_FAMILY, count=2, seed=0, output_dir=self.root / 'original',
                         workers=1, profile=changed)
        self.addCleanup(shutil.rmtree, other)
        self.assertNotEqual(other, self.dataset)
        self.assertEqual(self.inventory(self.dataset), before)
        with patch.object(quality, 'QUALITY_PROFILE', changed):
            quality._authenticated_manifest(other, _OWNED_FAMILY, 2)
        with self.assertRaises(ValueError):
            quality._authenticated_manifest(other, _OWNED_FAMILY, 2)

    def test_preflight_checks_real_saved_pixels_and_closes_parent_image(self):
        from test_support import prepare_input
        cases = quality._cases(self.dataset, _OWNED_FAMILY, 2)
        image, ref = prepare_input(cases[0])
        try:
            self.assertEqual(hashlib.sha256(image.tobytes()).hexdigest(), ref['image']['normalized_sha256'])
        finally:
            image.close()




class PrerequisiteAndReportTests(unittest.TestCase):
    def test_import_is_stdlib_only(self):
        source = "import sys; sys.path.insert(0, 'tools'); import generated_decoding_quality; assert not any(n in sys.modules for n in ('torch','numpy','PIL','evaluate','barry_testdata','barry.decoding'))"
        subprocess.run([sys.executable, '-c', source], cwd=ROOT, check=True, capture_output=True, timeout=30)

    def test_invalid_arguments_create_no_output_or_workers(self):
        invalid = ((('EAN_8', 'EAN_8'), {}), (('all', 'EAN_8'), {}), (('ean8',), {}),
                   ((), {}), (('EAN_8',), {'backend': 'other'}),
                   (('EAN_8',), {'count': 2}), (('EAN_8',), {'count': True}),
                   (('EAN_8',), {'count': 1000}),
                   (('EAN_8',), {'qualification_policy': 'historical-generated-v1'}),
                   (('EAN_8',), {'build_proof': Path('not-native')}))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for types, kwargs in invalid:
                with self.subTest(types=types, kwargs=kwargs), self.assertRaises(ValueError):
                    quality.run_quality(types, cache_root=root / 'cache', output_root=root / 'reports', **kwargs)
            self.assertEqual(list(root.iterdir()), [])


    def test_missing_native_proofs_have_exact_requested_target_guidance(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(quality, 'ROOT', Path(directory)):
            for target in ('rust', 'java'):
                for proof in (None, Path(directory) / 'missing-build.json'):
                    with self.subTest(target=target, proof=proof), self.assertRaisesRegex(
                            RuntimeError, 'tools/build.py --target ' + target):
                        quality._native_proof(target, proof, java_launcher='/usr/bin/java')


    def test_rust_only_inventory_rejects_java_before_generated_inputs_or_engines(self):
        import decoding_qualification as qualification
        from isolated_worker import IsolatedWorker
        from qualification_fixtures import rust_preparation_fixture
        from test_qualification_runtime import runtime_packages
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with runtime_packages(root), rust_preparation_fixture(root) as paths, \
                    patch.object(qualification, 'ROOT', root / 'project'), \
                    patch.object(IsolatedWorker, '__init__', side_effect=AssertionError('unexpected owner')):
                with self.assertRaises(ValueError):
                    qualification.authentication(*paths, backend='java')
            self.assertFalse((root / 'cache').exists())
            self.assertFalse((root / 'reports').exists())

    def test_every_invocation_gets_fresh_exclusive_finite_reports(self):
        # Isolate durable reporting after the independently tested read-only
        # frozen-input boundary; missing build authentication must still retain
        # every scheduled identity and create fresh exclusive reports.
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(quality, 'ensure_dataset', return_value=Path(directory) / 'frozen-input'):
            first = quality.run_quality(('EAN_8',), output_root=Path(directory),
                build_proof=Path(directory) / 'missing-build.json',
                consumer_commands=Path(directory) / 'missing-commands.json')
            original = (Path(first['output_dir']) / 'outcomes.jsonl').read_bytes()
            second = quality.run_quality(('EAN_8',), output_root=Path(directory),
                build_proof=Path(directory) / 'missing-build.json',
                consumer_commands=Path(directory) / 'missing-commands.json')
            self.assertNotEqual(first['output_dir'], second['output_dir'])
            self.assertEqual((Path(first['output_dir']) / 'outcomes.jsonl').read_bytes(), original)
            for result in (first, second):
                root = Path(result['output_dir'])
                for filename in ('identity.json', 'summary.json'):
                    json.loads((root / filename).read_text(), parse_constant=lambda value: self.fail(value))
                self.assertTrue((root / 'failed-images.csv').is_file())
                self.assertEqual(len((root / 'failures/EAN_8.txt').read_text().splitlines()), 200)

    def test_live_quality_conjoins_independent_special_phase_after_random_owners_close(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        import time
        import decoding_qualification as qualification
        import generated_special_cases as specials
        from test_generated_special_cases import special_fixture, special_result
        from test_generated_datamatrix_quality import dm_record, truth
        for mode in ('miss', 'transport', 'random-floor'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory, ExitStack() as patches:
                root = Path(directory)
                dataset = root / 'random'
                dataset.mkdir()
                (dataset / 'manifest.json').write_text('{}')
                ordinary_cases = [{'symbology': 'DATA_MATRIX', 'index': i,
                                   'image_id': f'DATA_MATRIX/{i}', 'expected': list(b'9751220'),
                                   'truth': truth(b'9751220'), 'filename': f'{i}.png'}
                                  for i in range(1000)]
                ordinary = {'barcodes': [dm_record(b'9751220')], 'elapsed_ms': 1.,
                            'outer_elapsed_ms': 2., 'complete': True, 'stop_reason': 'complete'}
                owners, events, prepared = [], [], {}
                auth = {'cohort_id': 'a' * 64, 'commands': {'rust': ['/owned/consumer']},
                        'allocation': {'available_cpus': 4, 'resolved_participants': 2}}
                class Worker:
                    def __init__(self, *args, **kwargs):
                        self.process = SimpleNamespace(pid=1000 + len(owners), exitcode=0,
                                                       is_alive=lambda: False)
                        self.initialization_started = time.monotonic()
                        self.ready_info = ConstantChildSession("rust").ready_info
                        self.ready = True
                        self.closed = self.shutdown_acknowledged = False
                        self.shutdown_error = None
                        owners.append(self)
                    def wait_ready(self, *args):
                        return self.ready_info
                    def close(self, **kwargs):
                        self.closed = self.shutdown_acknowledged = True
                class SpecialSession:
                    def __init__(inner, *args, **kwargs):
                        self.assertTrue(all(owner.closed for owner in owners))
                        self.assertEqual(len(owners), 2)
                        self.assertEqual(kwargs['request_timeout'], 120)
                        events.append('special-open')
                    def scan(inner, *args, **kwargs):
                        self.assertEqual(kwargs, {'budget_ms': None, 'max_regions': 32,
                                                  'symbology_mask': supported_mask('rust')})
                        if mode == 'transport':
                            raise RuntimeError('special owner disconnected')
                        result = special_result()
                        result['barcodes'][0]['aztec_info'] = None
                        result['barcodes'][0]['maxicode_info'] = None
                        if mode == 'miss':
                            result['barcodes'] = []
                        return result
                    def close(inner):
                        events.append('special-close')
                def authenticate(*args, **kwargs):
                    events.append('authenticate')
                    return deepcopy(auth)
                def prepare(output, selected):
                    self.assertEqual(tuple(selected), ('DATA_MATRIX',))
                    prepared.update(special_fixture(output))
                    return deepcopy(prepared)
                def source_dataset(*args, **kwargs):
                    return deepcopy(prepared['datasets'][0]), deepcopy(prepared['cases'])
                def scan(worker, case):
                    result = deepcopy(ordinary)
                    if mode == 'random-floor' and case['index'] < 101:
                        result['barcodes'] = []
                    return result
                replacements = (
                    patch.object(quality, 'ensure_dataset', return_value=dataset),
                    patch.object(quality, '_cases', return_value=ordinary_cases),
                    patch.object(quality, '_authenticated_manifest', return_value={}),
                    patch.object(quality, '_input_metadata', return_value={}),
                    patch.object(quality, '_execution_snapshot', return_value={}),
                    patch.object(quality, '_scan_case', side_effect=scan),
                    patch.object(qualification, 'authentication', side_effect=authenticate),
                    patch.object(qualification, 'snapshot', return_value={}),
                    patch.object(qualification, 'register_attempt', return_value={}),
                    patch.object(specials, 'prepare_special_cases', side_effect=prepare),
                    patch.object(specials, '_dataset', side_effect=source_dataset),
                    patch('isolated_worker.IsolatedWorker', Worker),
                    patch('consumers.Session', SpecialSession))
                for replacement in replacements:
                    patches.enter_context(replacement)
                report = quality.run_quality(('DATA_MATRIX',), output_root=root / 'reports',
                                             build_proof=root / 'build.json',
                                             consumer_commands=root / 'commands.json')
                self.assertEqual(report['request_options'], request_options(500, supported_mask('rust'), 15, 0, 32))
                random = report['per_type']['DATA_MATRIX']
                self.assertEqual(random['denominator'], 1000)
                self.assertEqual(random['successes'], 899 if mode == 'random-floor' else 1000)
                self.assertEqual(random['required_successes'], 900)
                self.assertEqual(random['passed'], mode != 'random-floor')
                self.assertFalse(report['passed'])
                self.assertEqual(report['exit_code'], 2 if mode == 'transport' else 1)
                self.assertEqual(report['special_cases']['scheduled'], 1)
                self.assertEqual(report['special_cases']['passed'], mode == 'random-floor')
                self.assertEqual(events[-1], 'authenticate')
                self.assertEqual(events.count('special-open'), 1)
                self.assertLess(events.index('special-close'), len(events) - 1)
                self.assertEqual(len((Path(report['output_dir']) / 'outcomes.jsonl').read_text().splitlines()), 1000)


def _owned_barcode():
    return {**linear_record(_OWNED_PAYLOAD, _OWNED_FAMILY), 'left': 0, 'top': 0,
            'right': 100, 'bottom': 100, 'votes': 2, 'scanlines': 3, 'fit_error': .01,
            'qr_info': None, 'data_matrix_info': None, 'pdf417_info': None,
            'aztec_info': None, 'maxicode_info': None, 'data_bar_info': None,
            'dotcode_info': None, 'ean_upc_info': None, 'itf_info': None, 'han_xin_info': None}


class ConstantChildSession:
    """Real spawned consumer with independently fixed records; no truth packet."""
    def __init__(self, target, *, commands=None, allocation=None, close_mode='ok',
                 scan_mode='ok', fail_initialization=False):
        if fail_initialization:
            raise RuntimeError('owned initialization failure')
        self.close_mode = close_mode
        self.scan_mode = scan_mode
        self.target = target
        if allocation is None:
            allocation = {'available_cpus': 4, 'resolved_participants': 2}
        self.ready_info = {
            'ready': True, 'operation': 'scan', 'protocol_version': PROTOCOL_VERSION,
            'options_contract': OPTIONS_CONTRACT_VERSION, 'supported_symbologies': supported_mask(target),
            'execution': {'available_cpus': allocation['available_cpus'],
                          'participant_limit': allocation['resolved_participants'],
                          'pool_helpers': allocation['available_cpus'] - 1,
                          'participants_used': 0, 'peak_participants': 0}}

    def scan(self, data, width, height, stride, *, budget_ms, max_regions, symbology_mask,
             ean_upc_subtypes, supplement_policy, itf_subtypes, itf_min_length, itf_max_length,
             qr_subtypes, pdf417_subtypes, databar_subtypes, databar_read_linked_component):
        options = request_options(
            budget_ms, symbology_mask, ean_upc_subtypes, supplement_policy, max_regions,
            itf_subtypes=itf_subtypes, itf_min_length=itf_min_length, itf_max_length=itf_max_length,
            qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
            databar_read_linked_component=databar_read_linked_component)
        if options != _quality_request(self.target) or len(data) != stride * height:
            raise ValueError('unexpected public call contract')
        if self.scan_mode == 'crash':
            os._exit(19)
        if self.scan_mode == 'ordinary':
            raise ValueError('owned ordinary image error')
        participants = min(2, self.ready_info['execution']['participant_limit'])
        record = {'barcodes': [_owned_barcode()],
                  'elapsed_ms': 1., 'outer_elapsed_ms': 2., 'complete': True,
                  'stop_reason': 'complete', 'localization_ms': .5,
                  'execution': {**self.ready_info['execution'],
                                'participants_used': participants, 'peak_participants': participants},
                  'request_options': options}
        if self.scan_mode == 'nonfinite':
            record['elapsed_ms'] = float('nan')
        return record

    def close(self):
        if self.close_mode == 'raise':
            raise RuntimeError('owned close failure')
        if self.close_mode == 'exit':
            os._exit(0)


class RealSpawnContractTests(_OwnedDatasetFixture):
    def assert_successful_decode(self, record):
        self.assertNotIn('error', record, record)
        self.assertEqual(record['request_options'], _quality_request('rust'))
        grade = quality.grade_result(
            [linear_truth(_OWNED_PAYLOAD, _OWNED_FAMILY)], _OWNED_FAMILY, record['barcodes'],
            record['elapsed_ms'], record['outer_elapsed_ms'], record['complete'], record['stop_reason'],
            request_options=record['request_options'])
        self.assertTrue(grade['success'], grade)

    def test_two_real_workers_preflight_transport_and_shutdown_acceptance(self):
        from isolated_worker import IsolatedWorker
        cases = quality._cases(self.dataset, _OWNED_FAMILY, 2)
        workers = []
        try:
            workers = [IsolatedWorker('rust', ROOT, factory=ConstantChildSession,
                                      require_shutdown_ack=True) for _ in range(2)]
            with ThreadPoolExecutor(max_workers=2) as executor:
                ready = [executor.submit(worker.wait_ready, 60) for worker in workers]
                for future in ready:
                    future.result()
                futures = [executor.submit(quality._scan_case, worker, case)
                           for worker, case in zip(workers, cases)]
                records = [future.result() for future in futures]
            self.assertEqual(len({worker.process.pid for worker in workers}), 2)
            for worker, record in zip(workers, records, strict=True):
                self.assert_successful_decode(record)
                self.assertEqual(record['owner_pid'], worker.process.pid)
                self.assertEqual(record['barcodes'], [_owned_barcode()])
                self.assertEqual(record['outer_elapsed_ms'], 2.)
                self.assertEqual(record['elapsed_ms'], 1.)
        finally:
            for worker in workers:
                worker.close()
        cleanup = [{'shutdown_acknowledged': w.shutdown_acknowledged,
                    'shutdown_error': w.shutdown_error, 'reaped': not w.process.is_alive(),
                    'exitcode': w.process.exitcode} for w in workers]
        self.assertTrue(quality._cleanup_ok(cleanup))

    def test_real_close_error_and_missing_ack_cannot_qualify_even_perfect_scores(self):
        from isolated_worker import IsolatedWorker
        for mode in ('raise', 'exit'):
            with self.subTest(mode=mode):
                workers = []
                try:
                    for close_mode in ('ok', mode):
                        worker = IsolatedWorker('rust', ROOT,
                                                factory=partial(ConstantChildSession, close_mode=close_mode),
                                                require_shutdown_ack=True)
                        workers.append(worker)
                    with ThreadPoolExecutor(max_workers=2) as executor:
                        futures = [executor.submit(w.wait_ready, 60) for w in workers]
                        for future in futures:
                            future.result()
                    for worker, case in zip(workers, quality._cases(self.dataset, _OWNED_FAMILY, 2)):
                        record = quality._scan_case(worker, case)
                        self.assert_successful_decode(record)
                finally:
                    for worker in workers:
                        worker.close()
                self.assertTrue(all(not w.process.is_alive() for w in workers))
                self.assertTrue(workers[0].shutdown_acknowledged)
                self.assertEqual(workers[1].shutdown_acknowledged, mode == 'raise')
                self.assertIsNotNone(workers[1].shutdown_error)
                cleanup = [{'shutdown_acknowledged': w.shutdown_acknowledged,
                            'shutdown_error': w.shutdown_error, 'reaped': not w.process.is_alive(),
                            'exitcode': w.process.exitcode} for w in workers]
                self.assertFalse(quality._cleanup_ok(cleanup))


class ExplicitProductionOptionsTests(unittest.TestCase):
    def test_core_policy_preserves_selection_counts_and_grading(self):
        old = quality.policy_identity(quality.PDF417_POLICY)
        new = quality.policy_identity(quality.PDF417_CORE_POLICY)
        for key, value in old.items():
            if key != 'name':
                self.assertEqual(new[key], value)
        self.assertEqual((new['protocol_version'], new['symbology_mask']), (2, 8191))
        with self.assertRaisesRegex(ValueError, 'replay-only'):
            quality.run_quality(('PDF417',), qualification_policy=quality.PDF417_CORE_POLICY)
        for selector in (('all',), ('QR_CODE',), ('DATA_MATRIX',), ('PDF417',), ('MICROPDF417',)):
            self.assertEqual(quality._selection(selector, quality.PDF417_POLICY),
                             quality._selection(selector, quality.PDF417_CORE_POLICY))
            self.assertEqual(quality.measurement_count(selector, quality.PDF417_POLICY),
                             quality.measurement_count(selector, quality.PDF417_CORE_POLICY))
        self.assertNotEqual(quality.attempt_phase(('PDF417',), quality.PDF417_POLICY),
                            quality.attempt_phase(('PDF417',), quality.PDF417_CORE_POLICY))

    def test_full_supported_request_is_independent_of_cohort_and_truth(self):
        from types import SimpleNamespace
        from barry_testdata import SUPPORTED_SYMBOLOGIES
        packets = []
        for target in quality.MODES:
            execution = {'available_cpus': 4, 'participant_limit': 2, 'pool_helpers': 3,
                         'participants_used': 2, 'peak_participants': 2}
            def scan(packet, timeout):
                packets.append(packet)
                words = {key: packet.get(key, value) for key, value in _QUALITY_SUBTYPE_WORDS.items()}
                return {'barcodes': [], 'elapsed_ms': 1., 'outer_elapsed_ms': 1.,
                        'complete': True, 'stop_reason': 'complete', 'execution': execution,
                        'request_options': request_options(
                            budget_ms=packet['budget_ms'], enabled_mask=packet['symbology_mask'],
                            max_regions=packet['max_regions'], **words)}
            worker = SimpleNamespace(target=target, scan=scan, ready_info={'execution': execution})
            for kind in SUPPORTED_SYMBOLOGIES:
                case = {'dataset': '/frozen', 'entry': {'image': 'pixels.png'},
                        'symbology': kind, 'expected': 'must-not-enter-packet'}
                image = SimpleNamespace(close=lambda: None)
                with (patch('generated_evidence.prepare_campaign_input',
                            return_value=(image, {'image': {'source_sha512': 'a' * 128,
                                                          'normalized_sha256': 'b' * 64}})),
                      patch.object(quality, 'browser_observation_error', return_value=None)):
                    result = quality._scan_case(worker, case)
                self.assertNotIn('error', result)
                self.assertEqual(packets[-1]['symbology_mask'], supported_mask(target))
                self.assertEqual(result['request_options'], _quality_request(target))
                self.assertNotIn('symbology', packets[-1])
                self.assertNotIn('expected', packets[-1])

    def test_changed_production_options_fail_closed(self):
        from types import SimpleNamespace
        execution = {'available_cpus': 4, 'participant_limit': 2, 'pool_helpers': 3,
                     'participants_used': 2, 'peak_participants': 2}
        base = {'barcodes': [], 'elapsed_ms': 1., 'outer_elapsed_ms': 1.,
                'complete': True, 'stop_reason': 'complete', 'execution': execution}
        worker = SimpleNamespace(target='rust', ready_info={'execution': execution})
        case = {'dataset': '/frozen', 'entry': {'image': 'pixels.png'}}
        current = _quality_request('rust')
        word = 'databar_read_linked_component'
        raw9 = {key: value for key, value in current.items() if key != word}
        raw9.update(protocol_version=9, options_contract=5)
        raw8 = {key: value for key, value in raw9.items()
                if key not in ('qr_subtypes', 'pdf417_subtypes', 'databar_subtypes')}
        raw8.update(protocol_version=8, options_contract=4, enabled_mask=0x7fe70)
        for options in (None, {'protocol_version': 2, 'options_contract': 2,
                               'budget_ms': 500, 'max_regions': 32, 'symbology_mask': 8191},
                        {'protocol_version': 3, 'options_contract': 2,
                         'budget_ms': 500, 'max_regions': 32, 'symbology_mask': 32767},
                        {'protocol_version': 4, 'options_contract': 2,
                         'budget_ms': 500, 'max_regions': 32, 'symbology_mask': 512},
                        {'protocol_version': 6, 'options_contract': 2,
                         'budget_ms': 500, 'max_regions': 32, 'symbology_mask': 0x1ffff},
                        raw8, raw9, {**current, 'supplement_policy': False},
                        {**current, 'qr_subtypes': 2}, {**current, 'pdf417_subtypes': 1},
                        {**current, 'databar_subtypes': 63},
                        {**current, word: 0}, {**current, word: True},
                        {key: value for key, value in current.items() if key != word},
                        {key: value for key, value in current.items() if key != 'databar_subtypes'}):
            worker.scan = lambda packet, timeout: {**base, 'request_options': options}
            with patch('generated_evidence.prepare_campaign_input', return_value=(
                    SimpleNamespace(close=lambda: None), {'image': {'source_sha512': 'a' * 128}})):
                result = quality._scan_case(worker, case)
            self.assertEqual(result['error_kind'], 'protocol')


if __name__ == '__main__':
    unittest.main()
