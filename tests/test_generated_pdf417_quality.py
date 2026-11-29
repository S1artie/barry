# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""PDF417 policy/grading/replay contracts without scanning or generating images."""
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
import decoding_qualification as qualification

QUAD = [0., 0., 100., 0., 100., 100., 0., 100.]


def pdf_truth(payload=b'\x00\xff\x80\x1d ', *, variant='micro', eci=None, corners=QUAD):
    micro = variant == 'micro'
    return {'symbology': 'MICROPDF417' if micro else 'PDF417', 'value': None,
            'payload_bytes_hex': payload.hex(), 'byte_length': len(payload),
            'payload_sha256': hashlib.sha256(payload).hexdigest(), 'encoding': None,
            'presentation_text': 'not decoder truth', 'variant': variant,
            'rows': 11 if micro else 12, 'columns': 1 if micro else 4,
            'ecc': None if micro else 2, 'ecc_codewords': 7 if micro else 8,
            'ecc_semantics': 'size-dependent-codewords' if micro else 'level-0-through-8',
            'eci': eci, 'row_height': 3, 'corners': list(corners)}


def pdf_record(payload=b'\x00\xff\x80\x1d ', *, variant='micro', eci=None, corners=QUAD,
               has_text=False, corrected=0):
    truth = pdf_truth(payload, variant=variant, eci=eci, corners=corners)
    return {'symbology': truth['symbology'], 'text': (payload.decode(
                {None: 'ascii', 3: 'latin-1', 26: 'utf-8'}[eci]) if has_text else ''),
            'corners': list(corners), 'left': 0, 'top': 0, 'right': 100, 'bottom': 100,
            'votes': 1, 'scanlines': 0, 'fit_error': 0.,
            'pdf417_info': {'payload_bytes': list(payload), 'has_text': has_text,
                'variant': variant, 'rows': truth['rows'], 'columns': truth['columns'],
                'error_correction_level': truth['ecc'],
                'error_correction_codewords': truth['ecc_codewords'],
                'corrected_codewords': corrected, 'eci': eci,
                'eci_controls': [] if eci is None else [[0, 927, eci]],
                'reader_initialization': False, 'macro_info': None}}


def response(record, **changes):
    return {'barcodes': [record], 'elapsed_ms': 500., 'outer_elapsed_ms': 500.,
            'complete': True, 'stop_reason': 'complete', **changes}


class Pdf417GradingTests(unittest.TestCase):
    def grade(self, reference=None, record=None, **changes):
        reference = pdf_truth() if reference is None else reference
        record = pdf_record() if record is None else record
        observation = response(record, **changes)
        return quality.grade_result([reference], reference['symbology'],
            observation['barcodes'], observation['elapsed_ms'], observation['outer_elapsed_ms'],
            observation['complete'], observation['stop_reason'])

    def test_binary_none_is_runnable_and_never_compares_presentation(self):
        case = {'symbology': 'MICROPDF417', 'expected': None, 'truth': pdf_truth()}
        row = quality._outcome(case, response(pdf_record(corrected=3)))
        self.assertTrue(row['success'])
        self.assertNotIn('historical_success', row)
        case['truth']['presentation_text'] = 'different irrelevant display'
        self.assertTrue(quality._outcome(case, response(pdf_record()))['success'])
        self.assertEqual(quality._outcome({'expected': None}, {})['status'], 'not_run')

    def test_bytes_variant_type_layout_ecc_eci_must_all_agree(self):
        truth = pdf_truth(b'ASCII', variant='full')
        original = pdf_record(b'ASCII', variant='full')
        mutations = (
            lambda b: b['pdf417_info']['payload_bytes'].append(0),
            lambda b: b['pdf417_info'].update(variant='compact'),
            lambda b: b.update(symbology='MICROPDF417'),
            lambda b: b['pdf417_info'].update(rows=13),
            lambda b: b['pdf417_info'].update(columns=5),
            lambda b: b['pdf417_info'].update(error_correction_level=3, error_correction_codewords=16),
            lambda b: b['pdf417_info'].update(eci=3, eci_controls=[[0, 927, 3]]),
            lambda b: b['pdf417_info'].update(corrected_codewords=9),
            lambda b: b.pop('pdf417_info'))
        self.assertTrue(self.grade(truth, original)['success'])
        for mutation in mutations:
            barcode = deepcopy(original)
            mutation(barcode)
            with self.subTest(mutation=mutation):
                self.assertFalse(self.grade(truth, barcode)['success'])
        for field in ('ecc_semantics', 'ecc_codewords', 'variant'):
            malformed = deepcopy(truth)
            malformed[field] = 'forged'
            with self.assertRaises(ValueError):
                self.grade(malformed, original)

    def test_strict_text_optional_but_never_lossy_or_guessed(self):
        for payload, eci in ((b' \x00\x1d\nexact ', None), (b'caf\xe9', 3), ('\u03bb'.encode(), 26)):
            truth = pdf_truth(payload, variant='compact', eci=eci)
            self.assertTrue(self.grade(truth, pdf_record(payload, variant='compact', eci=eci))['success'])
            record = pdf_record(payload, variant='compact', eci=eci, has_text=True)
            self.assertTrue(self.grade(truth, record)['success'])
            record['text'] += ' '
            self.assertTrue(self.grade(truth, record)['protocol_error'])
        invalid = pdf_record(b'\xff')
        invalid['pdf417_info']['has_text'] = True
        invalid['text'] = '\ufffd'
        self.assertTrue(self.grade(pdf_truth(b'\xff'), invalid)['protocol_error'])

    def test_exact_multiplicity_and_one_joint_payload_geometry_assignment(self):
        shifted = [v + (200 if i % 2 == 0 else 0) for i, v in enumerate(QUAD)]
        refs = [pdf_truth(b'left'), pdf_truth(b'right', corners=shifted)]
        records = [pdf_record(b'right'), pdf_record(b'left', corners=shifted)]
        grade = quality.grade_result(refs, 'MICROPDF417', records, 1., 1., True, 'complete')
        self.assertTrue(grade['payload_success'])
        self.assertFalse(grade['geometry_success'])
        for records in ([pdf_record()], [pdf_record(), pdf_record(), pdf_record()]):
            self.assertFalse(quality.grade_result([pdf_truth(), pdf_truth()], 'MICROPDF417',
                records, 1., 1., True, 'complete')['success'])
        self.assertTrue(quality.grade_result([pdf_truth(), pdf_truth()], 'MICROPDF417',
            [pdf_record(), pdf_record()], 1., 1., True, 'complete')['success'])

    def test_both_inclusive_clocks_deadline_and_independent_floors(self):
        self.assertTrue(self.grade()['success'])
        for field in ('elapsed_ms', 'outer_elapsed_ms'):
            self.assertEqual(self.grade(**{field: 500.000001})['status'], 'over_budget')
        self.assertEqual(self.grade(complete=False, stop_reason='deadline')['status'], 'deadline')
        for kind, count in (('PDF417', 1000), ('MICROPDF417', 1000), ('QR_CODE', 200), ('DATA_MATRIX', 200)):
            threshold = count * 9 // 10
            self.assertFalse(quality.passes_type(kind, threshold - 1, count))
            self.assertTrue(quality.passes_type(kind, threshold, count))
        for kind in quality._PDF417:
            with self.assertRaises(ValueError):
                quality.historical_required(kind, 1000)
        rows = [{'symbology': 'PDF417', 'index': i, 'status': 'success' if i < 900 else 'no_decode',
                 'strata': {'variant': 'full' if i < 500 else 'compact'}} for i in range(1000)]
        summary = quality._summarize(rows, ('PDF417',), 1000, Path('/evidence'))['PDF417']
        self.assertTrue(summary['passed'])
        self.assertNotIn('historical_metrics', summary)
        self.assertEqual(summary['strata']['variant']['compact']['scheduled'], 500)
        self.assertEqual(summary['strata']['variant']['compact']['successes'], 400)

    def test_cases_keep_complete_binary_truth_and_micro_strata(self):
        with tempfile.TemporaryDirectory() as temporary:
            dataset = Path(temporary)
            reference = {'objects': [pdf_truth()], 'image': {'width': 1024, 'height': 768,
                         'normalized_sha256': 'a' * 64, 'source_sha512': 'b' * 128},
                         'recipe': {'parameters': {'encoding': {},
                             'pdf417_coverage': {'role': 'size-witness'}}}}
            (dataset / 'truth.json').write_text(json.dumps(reference))
            entry = {'index': 99, 'image': 'images/000099.png', 'reference': 'truth.json', 'category': 'clean'}
            with patch.object(quality, '_authenticated_manifest', return_value={'entries': [entry]}):
                cases = quality._cases(dataset, 'MICROPDF417', 1000)
            self.assertEqual(cases[0]['expected'], [0, 255, 128, 29, 32])
            self.assertEqual(cases[0]['truth'], reference['objects'][0])
            self.assertEqual(cases[0]['index'], 99)
            self.assertEqual(cases[0]['strata']['payload_role'], 'size-witness')
            self.assertEqual(cases[0]['strata']['rows'], '11')


class Pdf417PolicyScheduleTests(unittest.TestCase):
    def test_new_policy_rejects_other_targets_missing_inventory_and_legacy_selectors_before_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            invalid = ((('all',), {'backend': 'java', 'fixed_inputs': root / 'missing'}),
                       (('all',), {}), (('EAN_8',), {'fixed_inputs': root / 'missing'}),
                       (('PDF417', 'MICROPDF417'), {'fixed_inputs': root / 'missing'}))
            for selectors, arguments in invalid:
                with self.assertRaises(ValueError):
                    quality.run_quality(selectors, qualification_policy=quality.PDF417_POLICY,
                                        output_root=root / 'reports', **arguments)
            self.assertEqual(list(root.iterdir()), [])
        self.assertEqual(quality.measurement_count(('QR_CODE',), quality.PDF417_POLICY), 200)
        self.assertEqual(quality.measurement_count(('QR_CODE',)), 1000)
        self.assertEqual(quality.measurement_count(('PDF417',), quality.PDF417_POLICY), 1000)
        phases = [quality.attempt_phase(selection, quality.PDF417_POLICY) for selection in
                  (quality._selection(('all',)), ('QR_CODE',), ('DATA_MATRIX',), ('PDF417',), ('MICROPDF417',))]
        self.assertEqual(len(set(phases)), 5)
        self.assertNotEqual(phases[1], quality.attempt_phase(('QR_CODE',)))

    def test_schedule_reconstructs_sparse_parent_indices_and_rejects_renumbering_or_forged_identity(self):
        parents = [{'symbology': 'QR_CODE', 'index': i, 'image_id': f'QR_CODE/{i:06d}.png'} for i in range(1000)]
        indices = list(range(0, 1000, 5))
        frozen = {'path': '/fixed-inputs.json', 'sha256': 'a' * 64,
                  'schedule': [parents[i] for i in indices]}
        facts = {'QR_CODE': {'path': '/parent', 'parent_count': 1000,
                            'measurement_count': 200, 'selected_indices': indices}}
        with patch.object(quality, 'fixed_input_identity', return_value=(deepcopy(frozen), {})), \
             patch.object(quality, 'fixed_datasets', return_value=deepcopy(facts)), \
             patch.object(quality, '_cases', return_value=parents) as load, \
             patch.object(quality, 'ensure_dataset', side_effect=AssertionError('no fallback')):
            cases = quality.case_schedule(facts, ('QR_CODE',), 200,
                qualification_policy=quality.PDF417_POLICY, fixed_inputs=frozen)
            load.assert_called_with(Path('/parent'), 'QR_CODE', 1000)
            self.assertEqual([case['index'] for case in cases], indices)
            rows = [dict(case, status='success') for case in cases]
            self.assertTrue(quality._summarize(rows, ('QR_CODE',), 200, Path('/e'), schedule=cases)['QR_CODE']['passed'])
            for mutated in ([dict(row, index=i) for i, row in enumerate(rows)],
                            [*rows[:-1], rows[0]],
                            [dict(row, image_id='forged') if i == 0 else row for i, row in enumerate(rows)]):
                self.assertFalse(quality._summarize(mutated, ('QR_CODE',), 200, Path('/e'), schedule=cases)['QR_CODE']['passed'])
            forged = deepcopy(frozen)
            forged['schedule'][0]['image_id'] = 'forged'
            with self.assertRaises(ValueError):
                quality.case_schedule(facts, ('QR_CODE',), 200,
                    qualification_policy=quality.PDF417_POLICY, fixed_inputs=forged)
            parents[0] = dict(parents[0], image_id='modified member')
            with self.assertRaisesRegex(ValueError, 'reconstructed schedule'):
                quality.case_schedule(facts, ('QR_CODE',), 200,
                    qualification_policy=quality.PDF417_POLICY, fixed_inputs=frozen)

    def test_pdf_parent_authentication_never_reconstructs_encoder_contract_or_pixels(self):
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary)
            (root / 'images').mkdir()
            entries = []
            for index in range(1000):
                entry = {'index': index, 'category': 'clean'}
                for field, extension in (('image', 'png'), ('reference', 'json')):
                    name = f'images/{index:06d}.{extension}'
                    data = f'frozen {field} {index}'.encode()
                    (root / name).write_bytes(data)
                    entry[field] = name
                    entry[field + '_sha256'] = hashlib.sha256(data).hexdigest()
                entries.append(entry)
            contract = {'generator_version': 9, 'symbology': 'PDF417', 'count': 1000, 'seed': 0,
                        'generation_profile': {'input': {'profile_version': 5}}}
            canonical, _, _ = quality._helpers()
            manifest = {'schema_version': 1, 'kind': 'synthetic-barcode-dataset', 'status': 'complete',
                        'contract': contract, 'contract_sha256': hashlib.sha256(canonical(contract)).hexdigest(),
                        'entries': entries}
            (root / 'manifest.json').write_text(json.dumps(manifest))
            for name in ('barry_testdata.load', 'barry_testdata.generate', 'barry_testdata._contract',
                         'barry_testdata._pdf417.identity', 'barry_testdata._pdf417.witness_catalog'):
                stack.enter_context(patch(name, side_effect=AssertionError('writer/pixel replay forbidden')))
            self.assertEqual(quality._authenticated_manifest(root, 'PDF417', 1000), manifest)
            (root / entries[-1]['reference']).write_bytes(b'changed frozen reference')
            with self.assertRaises(ValueError):
                quality._authenticated_manifest(root, 'PDF417', 1000)

    def test_input_metadata_authenticates_unselected_parent_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            entries = []
            for index in range(3):
                entry = {'index': index}
                for field in ('image', 'reference'):
                    path = root / f'{index}.{field}'
                    path.write_bytes(f'{field}-{index}'.encode())
                    entry[field] = path.name
                    entry[field + '_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
                entries.append(entry)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'entries': entries}))
            facts = {'QR_CODE': {'path': str(root), 'parent_count': 3, 'selected_indices': [0],
                                'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}}
            self.assertEqual(len(quality._input_metadata(facts)), 7)
            (root / '2.image').write_bytes(b'tampered unselected parent')
            with self.assertRaises(ValueError):
                quality._input_metadata(facts)


if __name__ == '__main__':
    unittest.main()
