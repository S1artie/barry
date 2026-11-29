# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Current-quality selection, custody, progress and owner scheduling contracts."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from collections import Counter
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import queue
from subprocess import CalledProcessError
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import current_generated_quality as quality
from generated_evidence import DurableRows
import test as test_cli
import test_support
from generated_decoding_quality import grade_result
import raw_protocol
from test_generated_decoding_quality_contract import (
    aztec_record, aztec_truth, dotcode_record, linear_record, maxicode_record, maxicode_truth,
)


class QuietProgress:
    phase = 'preflight'
    error = None

    def __init__(self):
        self.draining = threading.Event()
        self.scan_counts = []

    def stage(self, phase, detail=''):
        self.phase = phase
        if phase == 'drain':
            self.draining.set()

    def update(self, detail):
        if detail.startswith('scanning '):
            self.scan_counts.append(int(detail.split()[1].split('/')[0]))

    def line(self, label, detail):
        pass


def planned_tasks(kind, count, start=0):
    cases = [{'ordinal': start + i, 'symbology': kind, 'index': i, 'entry': {
        'image': f'{i}.png', 'image_sha256': f'image-{kind}-{i}',
        'reference': f'{i}.json', 'reference_sha256': f'truth-{kind}-{i}',
    }} for i in range(count)]
    if kind == 'AZTEC':
        for i, case in enumerate(cases):
            case['aztec_variant'] = 'compact' if i // 10 % 2 == 0 else 'full'
    elif kind == 'MAXICODE':
        for i, case in enumerate(cases):
            case['maxicode_mode'] = 2 + i // 10 % 5
    elif kind == 'GS1_DATABAR':
        from barry_testdata._databar import LINKAGES, SHAPES

        for i, case in enumerate(cases):
            case.update(databar_shape=SHAPES[i // len(LINKAGES) % len(SHAPES)],
                        databar_linkage=LINKAGES[i % len(LINKAGES)])
    elif kind == 'EAN_UPC':
        for case in cases:
            case['retail_strata'] = quality._retail_strata(case['index'])
    return cases


def row_for(task, status='success'):
    return {**quality._row(task), 'status': status}


ALLOCATION = {'available_cpus': 2, 'resolved_participants': 2}
EXECUTION = {'available_cpus': 2, 'participant_limit': 2, 'pool_helpers': 1,
             'participants_used': 0, 'peak_participants': 0}
READY = {'ready': True, 'operation': 'scan', 'protocol_version': 11, 'options_contract': 6,
         'supported_symbologies': 0xfee70, 'execution': EXECUTION}
SELECTION_DEFAULTS = {'itf_subtypes': 7, 'itf_min_length': 0, 'itf_max_length': -1,
                      'qr_subtypes': 7, 'pdf417_subtypes': 3, 'databar_subtypes': 127,
                      'databar_read_linked_component': 1}
NULLABLE_INFO = dict.fromkeys(('qr_info', 'data_matrix_info', 'pdf417_info', 'aztec_info',
                              'maxicode_info', 'data_bar_info', 'dotcode_info', 'ean_upc_info', 'itf_info'))


def raw_scan(options, barcodes, **changes):
    if options['protocol_version'] == 11:
        barcodes = [{'han_xin_info': None, **record} for record in barcodes]
    return {'request_options': options, 'barcodes': [{**NULLABLE_INFO, **record} for record in barcodes],
            'elapsed_ms': 2., 'outer_elapsed_ms': 3., 'localization_ms': 1.,
            'complete': True, 'stop_reason': 'complete', 'execution': EXECUTION, **changes}


def mixed_record(truth):
    kind, text = truth['symbology'], truth['value']
    barcode = {**NULLABLE_INFO, 'symbology': kind, 'text': text or '',
               'corners': truth['corners'], **truth['rect'], 'fit_error': 0., 'votes': 1, 'scanlines': 0}
    if kind == 'QR_CODE':
        barcode['qr_info'] = {
            'subtype': truth['qr_subtype'], 'version': truth['qr_version'],
            'error_correction': truth['qr_error'], 'mask': truth['qr_mask'], 'corrected_codewords': 0,
            'fnc1': 0, 'application_indicator': -1, 'sequence_index': -1, 'sequence_count': 0, 'sequence_parity': -1,
        }
    else:
        eci = truth['eci']
        barcode['pdf417_info'] = {
            'variant': truth['variant'], 'payload_bytes': list(bytes.fromhex(truth['payload_bytes_hex'])),
            'has_text': False, 'rows': truth['rows'], 'columns': truth['columns'], 'error_correction_level': truth['ecc'],
            'error_correction_codewords': truth['ecc_codewords'], 'corrected_codewords': 0, 'eci': eci,
            'eci_controls': [] if eci is None else [[0, 927, eci]], 'reader_initialization': False, 'macro_info': None,
        }
        barcode['text'] = ''
    return barcode


def retain_observation(root, task, truth, barcode, status='success', *, stop_reason='complete'):
    root = root / task['symbology']
    root.mkdir(exist_ok=True)
    task['dataset'] = root
    ref = {'index': task['index'], 'objects': [truth], 'image': {'normalized_sha256': 'pixels'}}
    path = root / task['entry']['reference']
    path.write_bytes(test_support.canonical(ref))
    task['entry']['reference_sha256'] = test_support.file_hash(path)
    if status in ('error', 'not_run'):
        return {**row_for(task, status), 'error': 'fixture failure'}
    if status == 'geometry_mismatch':
        barcode = {**barcode, 'corners': [v + 200 for v in barcode['corners']]}
    if status == 'payload_mismatch':
        barcode = {**barcode, 'text': 'incorrect'}
    result = raw_scan(task['request_options'], [] if status == 'no_decode' else [barcode],
                      elapsed_ms=501 if status == 'over_budget' else 2.,
                      complete=stop_reason == 'complete', stop_reason=stop_reason)
    observed, error, grade = quality._grade_ordinary(task, ref, result, budget_ms=result['request_options']['budget_ms'])
    if observed != status:
        raise AssertionError(f'fixture expected {status}, got {observed}: {error}')
    return {**row_for(task, observed), 'result': result, 'grade': grade, 'normalized_sha256': 'pixels'}


def linear_observation(root, task, status='success', **changes):
    barcode = {**linear_record('ABC123', task['symbology']), 'ean_upc_info': None}
    return retain_observation(root, task, {**barcode, 'value': barcode['text']}, barcode, status, **changes)


def retail_record(truth, **changes):
    return {'text': truth['value'], 'symbology': 'EAN_UPC', 'corners': truth['corners'],
            'votes': 2, 'scanlines': 3, 'itf_info': None,
            'ean_upc_info': {'subtype': truth['retail_subtype'], 'supplement': truth['retail_supplement']},
            'han_xin_info': None,
            **changes}


def maxicode_row(root, task, mask, record=None, *, budget_ms=500):
    ref = {'index': task['index'], 'objects': [maxicode_truth()], 'image': {'normalized_sha256': 'pixels'}}
    path = root / task['entry']['reference']
    path.write_bytes(test_support.canonical(ref))
    task['dataset'] = root
    task['entry']['reference_sha256'] = test_support.file_hash(path)
    result = {'barcodes': [maxicode_record() if record is None else record],
              'elapsed_ms': 2.0, 'outer_elapsed_ms': 3.0, 'complete': True,
              'stop_reason': 'complete', 'request_options': {
                  'protocol_version': 6, 'options_contract': 2, 'budget_ms': budget_ms,
                  'max_regions': 32, 'symbology_mask': mask}}
    status, error, grade = quality._grade_ordinary(task, ref, result, budget_ms=budget_ms)
    return {**row_for(task, status), 'result': result, 'grade': grade, 'normalized_sha256': 'pixels',
            **({'error': error} if error else {})}


@contextmanager
def fake_preflight(root, *, count=1):
    publication = root / 'publication.json'
    publication.write_bytes(b'public selection fixture\n')
    proof_path = root / 'proof.json'
    command = ['rust-consumer', '--participants', '0', '--ready']
    prepared = {'evaluation_commands': {'rust': command}}
    auth = {'allocation': ALLOCATION, 'commands': prepared, 'build_proof': {'path': str(proof_path)},
            'consumer_commands': {'path': 'commands'}, 'execution_identity': 'fixture',
            'selected_rust': {'platform': 'macos-arm64', 'roles': {}}}

    def authenticate(path, *, required_products):
        if path != publication or required_products != ('rust',):
            raise AssertionError('wrong explicit publication scope')
        return {'rust': proof_path}, {'rust': {'execution_identity': auth['execution_identity']}}

    with (patch('barry_testdata.default_count', return_value=count), patch.object(quality, 'RUN_ROOT', root / 'runs'),
          patch.object(quality.prepare_consumers, 'execution_allocation', return_value=ALLOCATION),
          patch.object(quality.prepare_consumers, 'prepare_commands', return_value=prepared),
          patch.object(quality.prepare_consumers, 'authenticate_inputs', return_value=auth),
          patch.object(quality, 'generated_preflight', return_value={'writer': 'fixture'}),
          patch.object(quality, '_physical_cores', return_value=('fixture', 2)),
          redirect_stderr(io.StringIO())):
        def invoke(cache=None, *, selected_types=('CODE_128',), all_enabled=False, suite_args=None,
                   persistent=True, jobs=1, final_report=None):
            if suite_args is None:
                code = quality.run_quality(publication, cache, jobs, selected_types=selected_types,
                                           all_enabled=all_enabled, python_preflight=lambda suite: None,
                                           authenticate_publication=authenticate, persistent_test_data=persistent,
                                           final_report=final_report)
            else:
                args = ['test.py', '--suite', *suite_args, '--publication', str(publication), '--jobs', str(jobs)]
                if persistent:
                    args.append('--persistent-test-data')
                with (patch.object(sys, 'argv', args), patch.object(sys, 'path', sys.path.copy()),
                      patch.object(test_cli, '_python_prerequisites'),
                      patch.object(test_cli, 'publication_products', side_effect=authenticate)):
                    code = test_cli.main()
            run, = (root / 'runs').iterdir()
            report = test_support.read_json(run / 'results.json')
            rows = [json.loads(line) for line in (run / 'outcomes.jsonl').read_text().splitlines()]
            return code, report, rows
        yield publication, invoke


class PolicyAndReportTests(unittest.TestCase):
    def test_quality_selectors_dispatch_canonical_types_in_both_modes(self):
        from barry_testdata import SUPPORTED_SYMBOLOGIES

        selectors = ('code128', 'code39', 'code93', 'qrcode', 'datamatrix', 'pdf417',
                     'aztec', 'maxicode', 'gs1databar', 'dotcode', 'eanupc', 'itf', 'hanxin')
        self.assertEqual(set(raw_protocol.SYMBOLOGY_NAMES), set(SUPPORTED_SYMBOLOGIES))
        for suffix in ('', '-allEnabled'):
            cases = [(f'quality-{slug}{suffix}', (kind,))
                     for slug, kind in zip(selectors, raw_protocol.SYMBOLOGY_NAMES, strict=True)]
            cases.append((f'quality{suffix}', raw_protocol.SYMBOLOGY_NAMES))
            for selector, types in cases:
                with (self.subTest(selector=selector),
                      patch.object(sys, 'argv', ['test.py', '--suite', selector]),
                      patch.object(sys, 'path', sys.path.copy()),
                      patch.object(quality, 'run_quality', return_value=1) as run):
                    self.assertEqual(test_cli.main(), 1)
                    run.assert_called_once()
                    self.assertEqual(run.call_args.kwargs['selected_types'], types)
                    self.assertIs(run.call_args.kwargs['all_enabled'], bool(suffix))
                    self.assertIs(run.call_args.kwargs['persistent_test_data'], False)

    def test_quality_aggregate_subsumes_explicit_members(self):
        self.assertIn('HAN_XIN', raw_protocol.SYMBOLOGY_NAMES)
        self.assertNotIn('quality-itf14', test_cli.QUALITY_SUITES)
        for suffix in ('', '-allEnabled'):
            args = ['test.py', '--suite', f'quality-dotcode{suffix}', '--suite', f'quality{suffix}']
            with (self.subTest(suffix=suffix), patch.object(sys, 'argv', args),
                  patch.object(sys, 'path', sys.path.copy()),
                  patch.object(quality, 'run_quality', return_value=0) as run):
                self.assertEqual(test_cli.main(), 0)
                run.assert_called_once()
                self.assertEqual(run.call_args.kwargs['selected_types'], raw_protocol.SYMBOLOGY_NAMES)

    def test_cli_keeps_explicit_frozen_report_path(self):
        args = ['test.py', '--suite', 'quality-allEnabled', '--persistent-test-data',
                '--frozen-nonretail', 'prior/results.json']
        with (patch.object(sys, 'argv', args), patch.object(sys, 'path', sys.path.copy()),
              patch.object(quality, 'run_quality', return_value=0) as run):
            self.assertEqual(test_cli.main(), 0)
        self.assertEqual(run.call_args.kwargs['frozen_nonretail'], Path('prior/results.json'))
        self.assertTrue(run.call_args.kwargs['all_enabled'])
        self.assertIs(run.call_args.kwargs['persistent_test_data'], True)

    def test_reject_invalid_suite_selection_before_dispatch(self):
        for args, diagnostic in (
            (['quality-eanupc', 'quality-code39-allEnabled'], 'cannot mix'),
            (['quality-unknown'], 'invalid choice'),
            (['quality-eanupc-allenabled'], 'invalid choice'),
            (['quality-ean8'], 'invalid choice'),
            (['quality-ean13-allEnabled'], 'invalid choice'),
            (['quality-upca'], 'invalid choice'),
            (['quality-upce-allEnabled'], 'invalid choice'),
            (['quality-micropdf417'], 'invalid choice'),
            (['quality-micropdf417-allEnabled'], 'invalid choice'),
            (['all', 'quality-eanupc'], 'functional suite'),
            (['unit', '--suite', 'generated'], 'functional suite'),
            (['unit', '--jobs', '1'], 'only valid with quality'),
            (['unit', '--cache-root', 'unused'], 'only valid with quality'),
            (['unit', '--frozen-nonretail', 'unused'], 'only valid with quality'),
            (['unit', '--persistent-test-data'], 'only valid with quality'),
            (['quality-code128', '--cache-root', 'unused'], 'require --persistent-test-data'),
            (['quality-code128', '--frozen-nonretail', 'unused'], 'require --persistent-test-data'),
            (['quality-eanupc', '--jobs', '0'], 'at least 1'),
        ):
            with (self.subTest(args=args), patch.object(sys, 'argv', ['test.py', '--suite', *args]),
                  patch.object(test_cli, 'suite_inventory') as inventory,
                  patch.object(quality, 'run_quality') as run, redirect_stderr(io.StringIO()) as stderr,
                  self.assertRaises(SystemExit) as exit_info):
                test_cli.main()
            self.assertEqual(exit_info.exception.code, 2)
            self.assertIn(diagnostic, stderr.getvalue())
            inventory.assert_not_called()
            run.assert_not_called()

    def test_coverage_rejects_duplicate_substitution_and_omission(self):
        cases = planned_tasks('EAN_8', 2)
        with tempfile.TemporaryDirectory() as directory, DurableRows(Path(directory) / 'rows') as journal:
            outcomes = quality.Outcomes(cases, journal, QuietProgress())
            outcomes.record(row_for(cases[1]))  # Completion order need not be planned order.
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                outcomes.record(row_for(cases[1]))
            with self.assertRaisesRegex(ValueError, 'substituted'):
                outcomes.record({**row_for(cases[0]), 'reference_sha256': 'foreign'})
            with self.assertRaisesRegex(ValueError, 'missing'):
                outcomes.require_coverage()
            outcomes.record(row_for(cases[0]))
            outcomes.require_coverage()
        self.assertEqual(outcomes.successes, 2)

    def test_inclusive_floors_are_never_pooled(self):
        cases = planned_tasks('CODE_128', 1000) + planned_tasks('GS1_DATABAR', 1000, 1000)
        named = {'complete': True, 'passed': True}
        with tempfile.TemporaryDirectory() as directory:
            for ean, databar, expected in ((900, 800, 0), (900, 799, 1), (899, 1000, 1)):
                with self.subTest(ean=ean, databar=databar), DurableRows(Path(directory) / f'{ean}-{databar}') as journal:
                    outcomes = quality.Outcomes(cases, journal, QuietProgress())
                    thresholds = {'CODE_128': ean, 'GS1_DATABAR': databar}
                    for case in cases:
                        missed = case['index'] >= thresholds[case['symbology']]
                        outcomes.record(row_for(case, 'no_decode' if missed else 'success'))
                    outcomes.require_coverage()
                    summary = outcomes.summary()
                    self.assertEqual(summary['CODE_128']['required'], 900)
                    self.assertEqual(summary['GS1_DATABAR']['required'], 800)
                    self.assertEqual({kind: item['successes'] for kind, item in summary.items()}, thresholds)
                    self.assertEqual(quality._verdict(summary, named, []), (True, expected == 0, expected))
        self.assertEqual(quality._required_successes('DOTCODE', 1000), 900)

    def test_retail_quota_and_floors_do_not_pool_halves(self):
        from barry_testdata import default_count

        self.assertEqual(sum(default_count(kind) for kind in raw_protocol.SYMBOLOGY_NAMES), 14_000)
        cases = planned_tasks('EAN_UPC', default_count('EAN_UPC'))
        self.assertEqual(len(cases), 2000)
        self.assertEqual(Counter((case['retail_strata']['subtype'], case['retail_strata']['supplement_length'])
                                 for case in cases),
                         {(subtype, length): 250 if length == 0 else 125
                          for subtype in ('EAN_8', 'EAN_13', 'UPC_A', 'UPC_E') for length in (0, 2, 5)})
        for bare, supplemented, passed in ((900, 900, True), (899, 1000, False), (1000, 899, False)):
            with self.subTest(bare=bare, supplemented=supplemented):
                outcomes = quality.Outcomes(cases, None, None)
                seen = Counter()
                for case in cases:
                    physical_addon = bool(case['retail_strata']['supplement_length'])
                    limit = supplemented if physical_addon else bare
                    pos = seen[physical_addon]
                    seen[physical_addon] += 1
                    status = 'success' if pos < limit else ('not_run' if pos % 2 else 'error')
                    outcomes.record(row_for(case, status))
                outcomes.require_coverage()
                item = outcomes.summary()['EAN_UPC']
                self.assertEqual((item['scheduled'], item['successes'], item['passed']),
                                 (2000, bare + supplemented, passed))
                halves = item['by_supplement_presence']
                self.assertEqual([(half['scheduled'], half['required'], half['failures']) for half in halves.values()],
                                 [(1000, 900, 1000 - bare), (1000, 900, 1000 - supplemented)])
                for half in halves.values():
                    counts = half['counts_by_status']
                    self.assertEqual(counts.get('error', 0) + counts.get('not_run', 0), half['failures'])

    def test_mixed_family_floors_use_scheduled_subtypes_not_pooled_successes(self):
        from barry_testdata._family_mix import schedule

        for kind, quotas in (
                ('QR_CODE', {'MODEL_1': 150, 'MODEL_2': 700, 'MICRO_QR': 150}),
                ('PDF417', {'STANDARD': 700, 'MICROPDF417': 300})):
            for short in (None, next(reversed(quotas))):
                with self.subTest(kind=kind, failed_subtype=short):
                    cases = planned_tasks(kind, 1000)
                    for case, (subtype, rank) in zip(cases, schedule(kind, 1000), strict=True):
                        case['family_strata'] = {'subtype': subtype, 'local_rank': rank}
                    outcomes = quality.Outcomes(cases, None, None)
                    limits = {subtype: count * 9 // 10 for subtype, count in quotas.items()}
                    if short is not None:
                        limits[short] -= 1
                        limits[next(iter(quotas))] += 1
                    for case in reversed(cases):
                        subtype, rank = (case['family_strata'][key] for key in ('subtype', 'local_rank'))
                        outcomes.record(row_for(case, 'success' if rank < limits[subtype] else
                                                'error' if rank % 2 else 'not_run'))
                    outcomes.require_coverage()
                    item = outcomes.summary()[kind]
                    self.assertEqual((item['successes'], item['required'], item['passed']), (900, 900, short is None))
                    for subtype, facts in item['by_subtype'].items():
                        self.assertEqual((facts['scheduled'], facts['required'], facts['successes'], facts['passed']),
                                         (quotas[subtype], quotas[subtype] * 9 // 10,
                                          limits[subtype], subtype != short))
                        self.assertEqual(sum(facts['counts_by_status'].values()), quotas[subtype])

    def test_current_report_schedule_requires_canonical_family_order_and_exact_ten_words(self):
        types = ['QR_CODE', 'PDF417', 'GS1_DATABAR']
        self.assertEqual(quality._named_operations(types), ('scan', 'decode_regions', 'find_regions'))
        for all_enabled, budget, policy in ((False, 500, quality.POLICY), (True, 1000, quality.ALL_ENABLED_POLICY)):
            masks = dict(zip(types, (0xfee70,) * 3 if all_enabled else (0x200, 0x800, 0x8000), strict=True))
            requests = {kind: {'protocol_version': 11, 'options_contract': 6, 'enabled_mask': mask,
                               'max_regions': 32, 'budget_ms': budget, 'ean_upc_subtypes': 15,
                               'supplement_policy': int(all_enabled), **SELECTION_DEFAULTS}
                        for kind, mask in masks.items()}
            counts = dict.fromkeys(types, 1000)
            report = {'schema_version': 4, 'policy': policy,
                      'settings': {'selected_types': types, 'all_enabled': all_enabled, 'seed': 0,
                      'profile': 'packaged default', 'budget_ms': budget, 'max_regions': 32,
                      'symbology_masks_by_type': masks, 'request_options_by_type': requests, 'counts_by_type': counts}}
            self.assertEqual(quality._report_schedule(report, mode='current'), (masks, requests, counts))
            previous = 'current-generated-rust-quality-all-enabled-v7' if all_enabled else 'current-generated-rust-quality-v6'
            self.assertEqual(quality._report_schedule({**report, 'policy': previous}, mode='current'),
                             (masks, requests, counts))
            old_masks = dict.fromkeys(types, 0x7ee70) if all_enabled else masks
            for epoch, mode, contract in ((9, 'subtypes-raw9', 5), (10, 'linked-component-raw10', 6)):
                retained = {kind: {**options, 'enabled_mask': old_masks[kind],
                                  'protocol_version': epoch, 'options_contract': contract}
                            for kind, options in requests.items()}
                if epoch == 9:
                    for options in retained.values():
                        del options['databar_read_linked_component']
                legacy = {'policy': previous, 'settings': {**report['settings'],
                          'symbology_masks_by_type': old_masks, 'request_options_by_type': retained}}
                self.assertEqual(quality._report_schedule(legacy, mode=mode), (old_masks, retained, counts))
                for wrong_report, wrong_mode in ((legacy, 'current'), (report, mode)):
                    with self.assertRaisesRegex(ValueError, 'replay scope'):
                        quality._report_schedule(wrong_report, mode=wrong_mode)
            for key, value in (('selected_types', list(reversed(types))),
                               ('selected_types', ['QR_CODE', 'PDF417', 'MICROPDF417', 'GS1_DATABAR']),
                               ('request_options_by_type', {**requests, 'QR_CODE': {**requests['QR_CODE'], 'qr_subtypes': 2}})):
                forged = {'policy': policy, 'settings': {**report['settings'], key: value}}
                with self.subTest(all_enabled=all_enabled, key=key), self.assertRaisesRegex(ValueError, 'replay scope'):
                    quality._report_schedule(forged, mode='current')

    def test_deadline_result_must_match_truth_and_both_clocks_at_either_budget(self):
        kind = 'CODE_128'
        barcode = linear_record('ABC123', kind)
        task = planned_tasks(kind, 1)[0]
        ref = {'index': 0, 'objects': [{**barcode, 'value': barcode['text']}],
               'image': {'normalized_sha256': 'pixels'}}
        shifted = {**barcode, 'corners': [v + 200 for v in barcode['corners']]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task['dataset'] = root
            reference = root / task['entry']['reference']
            reference.write_bytes(test_support.canonical(ref))
            task['entry']['reference_sha256'] = test_support.file_hash(reference)
            journal = root / 'journal'
            for mask, budget in ((raw_protocol.single_symbology_mask(kind), 500),
                                 (raw_protocol.ALL_FAMILIES, 1000)):
                options = task['request_options'] = quality._ordinary_options(kind, mask, budget)
                exact = raw_scan(options, [barcode], elapsed_ms=budget, outer_elapsed_ms=budget,
                                 complete=False, stop_reason='deadline')
                for changes, expected in (
                    ({}, 'success'),
                    ({'barcodes': []}, 'no_decode'),
                    ({'barcodes': [{**exact['barcodes'][0], 'text': 'wrong'}]}, 'payload_mismatch'),
                    ({'barcodes': exact['barcodes'] * 2}, 'payload_mismatch'),
                    ({'barcodes': [{**exact['barcodes'][0], 'corners': shifted['corners']}]}, 'geometry_mismatch'),
                    ({'elapsed_ms': budget + .01}, 'over_budget'),
                    ({'outer_elapsed_ms': budget + .01}, 'over_budget'),
                ):
                    with self.subTest(budget=budget, changes=changes):
                        status, error, grade = quality._grade_ordinary(task, ref, {**exact, **changes}, budget_ms=budget)
                        self.assertEqual((status, error), (expected, None))
                        self.assertEqual(grade['success'], expected == 'success')
                        self.assertFalse(grade['strict_non_deadline'])
                for current, expected in ((True, 'success'), (False, 'deadline')):
                    status, error, grade = quality._grade_ordinary(task, ref, exact, budget_ms=budget,
                                                                   accept_deadline=current)
                    self.assertEqual((status, error), (expected, None))
                    row = {**row_for(task, status), 'result': exact, 'grade': grade, 'normalized_sha256': 'pixels'}
                    journal.write_bytes(test_support.canonical(row))
                    facts = quality._replay_ordinary(journal, test_support.file_hash(journal), [task],
                                                     accept_deadline=current)[kind]
                    self.assertEqual((facts['passed'], facts['counts_by_status']), (current, {expected: 1}))
                    if current:
                        self.assertEqual(facts['deadline_stops'], 1)
                    else:
                        self.assertNotIn('deadline_stops', facts)
                    with self.assertRaisesRegex(ValueError, 'retained grade differs'):
                        quality._replay_ordinary(journal, test_support.file_hash(journal), [task],
                                                 accept_deadline=not current)

    def test_han_xin_gates_share_frozen_scene_truth_but_reject_substituted_results(self):
        from barry_testdata._scenes import CATEGORIES

        kind = 'HAN_XIN'
        inputs = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for all_enabled, mask, budget in ((False, 0x80000, 500), (True, 0xfee70, 1000)):
                request = quality._ordinary_options(kind, mask, budget)
                contracts, planned = quality._plan_memory({kind: 1000}, {kind: request})
                contract, fingerprint = contracts[kind]
                self.assertEqual(contract['generator_version'], 18)
                self.assertEqual(contract['generation_profile']['input']['profile_version'], 5)
                self.assertEqual(Counter(task['category'] for task in planned),
                                 {name: 1000 * CATEGORIES.count(name) // 10 for name in set(CATEGORIES)})
                self.assertEqual(sum(task['category'] == 'clean' for task in planned), 200)
                self.assertEqual(quality._required_successes(kind, len(planned)), 900)
                self.assertEqual((request['enabled_mask'], request['budget_ms'], request['max_regions']),
                                 (mask, budget, 32))
                task, _, pixels = quality._materialize(planned[0])
                inputs.append((fingerprint, task['entry'], pixels))
                ref = task['grading_reference']
                obj, = ref['objects']
                info = {**obj['han_xin_info'], 'payload_bytes': list(bytes.fromhex(obj['payload_bytes_hex'])),
                        'has_text': obj['value'] is not None, 'corrected_codewords': 0}
                xs, ys = obj['corners'][::2], obj['corners'][1::2]
                barcode = {'text': obj['value'] or '', 'symbology': kind, 'corners': obj['corners'],
                           'left': min(xs), 'right': max(xs), 'top': min(ys), 'bottom': max(ys),
                           'votes': 1, 'scanlines': 0, 'fit_error': 0., 'han_xin_info': info}
                good = raw_scan(request, [barcode], elapsed_ms=budget, outer_elapsed_ms=budget)
                status, error, grade = quality._grade_ordinary(task, ref, good, budget_ms=budget)
                self.assertEqual((status, error), ('success', None))
                row = {**row_for(task, status), 'result': good, 'grade': grade}
                journal = root / 'journal'

                cached = SimpleNamespace(materialized={0: task}, tail_dimensions={})

                def replay(record, *, regenerate=False):
                    journal.write_bytes(test_support.canonical(record))
                    return quality._replay_ordinary(
                        journal, test_support.file_hash(journal), planned[:1],
                        replayed=quality.Outcomes(planned[:1], None, None, memory=True), dispatched=1,
                        live=None if regenerate else cached)

                self.assertEqual(replay(row, regenerate=True)[kind]['counts_by_status'], {'success': 1})
                for changes, expected in (
                    ({'request_options': {**request, 'enabled_mask': 0x80000 if all_enabled else 0xfee70}},
                     'changed ordinary replay request'),
                    ({'elapsed_ms': budget + .01}, 'retained grade differs'),
                    ({'outer_elapsed_ms': budget + .01}, 'retained grade differs'),
                    ({'complete': False, 'stop_reason': 'deadline'}, 'retained grade differs'),
                    ({'barcodes': good['barcodes'] * 2}, 'retained grade differs'),
                    ({'barcodes': [{**good['barcodes'][0], 'han_xin_info': {
                        **info, 'mask': (info['mask'] + 1) % 4}}]}, 'retained grade differs'),
                    ({'barcodes': [{**good['barcodes'][0], 'corners': [v + 100 for v in obj['corners']]}]},
                     'retained grade differs'),
                ):
                    with self.subTest(all_enabled=all_enabled, changes=changes), self.assertRaisesRegex(ValueError, expected):
                        replay({**row, 'result': {**good, **changes}})
                with self.assertRaisesRegex(ValueError, 'substituted outcome identity'):
                    replay({**row, 'reference_sha256': '0' * 64})
        self.assertEqual(*inputs)

    def test_retail_grade_requires_exact_subtype_suffix_multiplicity_and_combined_geometry(self):
        primary = [0, 0, 50, 0, 50, 100, 0, 100]
        whole = [0, 0, 100, 0, 100, 100, 0, 100]
        truth = {'symbology': 'EAN_UPC', 'value': '1234567000003', 'corners': whole,
                 'retail_subtype': 'EAN_8', 'retail_primary': '12345670',
                 'retail_supplement': '00003', 'primary_corners': primary}
        record = retail_record(truth)
        options = raw_protocol.request_options(500, 0x20000, 15, 1, 32)

        def grade(ref, records):
            return grade_result([ref], 'EAN_UPC', records, 1, 1, True, 'complete', request_options=options)

        for records, status in (
            ([record], 'success'),
            ([{**record, 'corners': primary}], 'geometry_mismatch'),
            ([record, record], 'payload_mismatch'),
            ([retail_record(truth, text='12345670', corners=primary,
                            ean_upc_info={'subtype': 'EAN_8', 'supplement': None})], 'payload_mismatch'),
            ([retail_record(truth, text='1234567003',
                            ean_upc_info={'subtype': 'EAN_8', 'supplement': '03'})], 'payload_mismatch'),
            ([retail_record(truth, ean_upc_info={'subtype': 'UPC_E', 'supplement': '00003'})], 'payload_mismatch'),
            ([retail_record(truth, text='123456700003',
                            ean_upc_info={'subtype': 'EAN_8', 'supplement': '0003'})], 'error'),
        ):
            with self.subTest(status=status, records=records):
                self.assertEqual(grade(truth, records)['status'], status)
        for changes in ({'retail_subtype': 'EAN_13'},
                        {'retail_supplement': '0003', 'value': '123456700003'},
                        {'primary_corners': whole}, {'corners': primary}, {'corners': [v + 200 for v in whole]},
                        {'retail_primary': '12345671'}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'reference payload/polygon'):
                grade({**truth, **changes}, [record])

        bare = {**truth, 'value': truth['retail_primary'], 'retail_supplement': None, 'corners': primary}
        self.assertEqual(grade(bare, [retail_record(bare)])['status'], 'success')
        self.assertEqual(grade(bare, [record])['status'], 'payload_mismatch')
        with self.assertRaisesRegex(ValueError, 'reference payload/polygon'):
            grade({**bare, 'corners': whole}, [retail_record(bare)])

        old = {'symbology': 'EAN_13', 'value': '0123456789012', 'corners': whole}
        retained = grade_result([old], 'EAN_13', [linear_record('123456789012', 'UPC_A', whole)],
                                1, 1, True, 'complete')
        self.assertEqual(retained['status'], 'success')

    def test_aztec_variant_counts_use_planned_truth_without_additional_gates(self):
        cases = planned_tasks('AZTEC', 20)
        with tempfile.TemporaryDirectory() as directory, DurableRows(Path(directory) / 'rows') as journal:
            outcomes = quality.Outcomes(cases, journal, QuietProgress())
            with self.assertRaisesRegex(ValueError, 'substituted'):
                outcomes.record({**row_for(cases[0]), 'aztec_variant': 'full'})
            for case in reversed(cases):
                index = case['index']
                status = {0: 'no_decode', 1: 'geometry_mismatch'}.get(index, 'success')
                outcomes.record(row_for(case, status))
            outcomes.require_coverage()
        summary = outcomes.summary()
        aztec = summary['AZTEC']
        self.assertEqual((aztec['scheduled'], aztec['successes'], aztec['required']), (20, 18, 18))
        self.assertEqual(aztec['by_variant'], {
            'compact': {'scheduled': 10, 'successes': 8,
                        'counts_by_status': {'success': 8, 'no_decode': 1, 'geometry_mismatch': 1}},
            'full': {'scheduled': 10, 'successes': 10, 'counts_by_status': {'success': 10}},
        })
        self.assertEqual(quality._verdict(summary, {'complete': True, 'passed': True}, []), (True, True, 0))
        with redirect_stdout(io.StringIO()) as stdout:
            quality._print_results_table(summary)
        self.assertEqual([row.split() for row in stdout.getvalue().splitlines()[1:4]], [
            ['AZTEC', '18', '2', '0', '0', '0', '0'], ['compact', '8', '2', '-', '0', '0', '0'],
            ['full', '10', '0', '-', '0', '0', '0'],
        ])

    def test_maxicode_preparation_schedules_two_hundred_images_in_each_mode(self):
        from collections import Counter

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / 'contract'
            dataset.mkdir()
            (dataset / 'manifest.json').write_bytes(test_support.canonical({
                'contract_sha256': dataset.name, 'contract': {'symbology': 'MAXICODE'},
                'entries': [{'index': index} for index in range(1000)],
            }))
            with patch('barry_testdata.generate', return_value=dataset):
                _, planned = quality.prepare_inputs(root, ('MAXICODE',), 1000, QuietProgress())
        self.assertEqual(Counter(task['maxicode_mode'] for task in planned), dict.fromkeys(range(2, 7), 200))
        self.assertEqual([task['maxicode_mode'] for task in planned],
                         [2 + index // 10 % 5 for index in range(1000)])

    def test_databar_pairing_denominators_come_from_schedule_and_replay(self):
        from barry_testdata._databar import LINKAGES, SHAPES

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / 'contract'
            dataset.mkdir()
            entry = planned_tasks('GS1_DATABAR', 1)[0]['entry']
            (dataset / 'manifest.json').write_bytes(test_support.canonical({
                'contract_sha256': dataset.name, 'contract': {'symbology': 'GS1_DATABAR'},
                'entries': [{**entry, 'index': index} for index in range(1000)],
            }))
            with patch('barry_testdata.generate', return_value=dataset):
                _, planned = quality.prepare_inputs(root, ('GS1_DATABAR',), 1000, QuietProgress())
            path = root / 'outcomes.jsonl'
            with DurableRows(path) as journal:
                outcomes = quality.Outcomes(planned, journal, QuietProgress())
                for task in reversed(planned):
                    outcomes.record({**row_for(task, 'not_run'), 'error': 'aborted'})
                outcomes.require_coverage()
            summary = outcomes.summary()['GS1_DATABAR']
            pairs = summary['by_shape_and_linkage']
            self.assertEqual(summary['required'], 800)
            self.assertEqual(pairs, quality.replay_databar(path, test_support.file_hash(path), planned, 0x8000))
            for pair_index, (shape, linkage) in enumerate((s, l) for s in SHAPES for l in LINKAGES):
                expected = 48 if pair_index < 13 else 47
                self.assertEqual(pairs[shape][linkage],
                                 {'scheduled': expected, 'successes': 0, 'counts_by_status': {'not_run': expected}})

    def test_maxicode_mode_replay_uses_scheduled_members_and_retains_failures(self):
        cases = planned_tasks('MAXICODE', 50)
        mask = 0x4000
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = [maxicode_row(root, cases[0], mask), maxicode_row(
                root, cases[1], mask, maxicode_record(
                    mode=6, postal_code=None, country_code=None, service_class=None))]
            rows.extend({**row_for(task, 'not_run'), 'error': 'aborted'} for task in cases[2:])
            path = root / 'outcomes.jsonl'
            with DurableRows(path) as journal:
                outcomes = quality.Outcomes(cases, journal, QuietProgress())
                with self.assertRaisesRegex(ValueError, 'substituted'):
                    outcomes.record({**rows[0], 'maxicode_mode': 3})
                for row in reversed(rows):
                    outcomes.record(row)
                outcomes.require_coverage()
            summary = outcomes.summary()
            per_mode = summary['MAXICODE']['by_mode']
            self.assertEqual(per_mode, quality.replay_maxicode(path, test_support.file_hash(path), cases, mask))
            self.assertEqual(per_mode['2'], {
                'scheduled': 10, 'successes': 1,
                'counts_by_status': {'success': 1, 'payload_mismatch': 1, 'not_run': 8}})
            for mode in ('3', '4', '5', '6'):
                self.assertEqual(per_mode[mode], {
                    'scheduled': 10, 'successes': 0, 'counts_by_status': {'not_run': 10}})
            self.assertEqual(summary['MAXICODE']['required'], 45)
            with redirect_stdout(io.StringIO()) as stdout:
                quality._print_results_table(summary)
            self.assertIn('1/10', stdout.getvalue().splitlines()[2])

            with self.assertRaisesRegex(ValueError, 'changed.*request'):
                quality.replay_maxicode(path, test_support.file_hash(path), cases, 0x7fff)
            legacy_rows = deepcopy(rows)
            for row in legacy_rows:
                if row['result'] is not None:
                    row['result']['request_options']['protocol_version'] = 4
            path.write_bytes(b''.join(map(test_support.canonical, legacy_rows)))
            checksum = test_support.file_hash(path)
            self.assertEqual(quality.replay_maxicode(path, checksum, cases, mask, protocol_version=4), per_mode)
            with self.assertRaisesRegex(ValueError, 'changed.*request'):
                quality.replay_maxicode(path, checksum, cases, mask)
            for tampered, diagnostic in (
                ([{**rows[0], 'grade': rows[1]['grade']}, *rows[1:]], 'grade differs'),
                ([{**rows[0], 'maxicode_mode': 3}, *rows[1:]], 'substituted'),
                (rows[:-1], 'missing MaxiCode'),
            ):
                with self.subTest(diagnostic=diagnostic):
                    path.write_bytes(b''.join(map(test_support.canonical, tampered)))
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        quality.replay_maxicode(path, test_support.file_hash(path), cases, mask)

    def test_maxicode_selectors_keep_cohort_and_bind_both_named_masks(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory).resolve()
            task, = planned_tasks('MAXICODE', 1)
            source_manifest = root / 'manifest.json'
            source_manifest.write_bytes(b'{}\n')
            manifest = {'symbology': 'MAXICODE', 'contract_sha256': 'contract',
                        'manifest_sha256': test_support.file_hash(source_manifest), 'path': str(root)}
            reports = []
            for suffix, mask in (('', 0x4000), ('-allEnabled', 0xfee70)):
                with self.subTest(suffix=suffix):
                    expected = {'MAXICODE': mask}

                    def ordinary(command, allocation, jobs, outcomes, stats, errors, progress):
                        live_task, = outcomes.planned
                        self.assertEqual(live_task['request_options']['enabled_mask'], mask)
                        outcomes.record(retain_observation(root, live_task, maxicode_truth(),
                                                           {**maxicode_record(), 'ean_upc_info': None}))
                        stats['dispatched'] = 1

                    run_root = root / str(mask)
                    run_root.mkdir()
                    with (fake_preflight(run_root) as (_, invoke),
                          patch.object(quality, 'prepare_inputs', return_value=([manifest], [task])),
                          patch.object(quality, 'prepare_special_cases', return_value={'cases': []}),
                          patch.object(quality, 'scan_ordinary', side_effect=ordinary),
                          patch.object(quality, 'execute_special_cases',
                                       return_value={'complete': True, 'passed': True}) as execute,
                          patch.object(quality, 'authenticate_special_cases',
                                       side_effect=lambda summary, **_: summary) as replay):
                        code, report, rows = invoke(suite_args=[f'quality-maxicode{suffix}'])
                    self.assertEqual((code, report['errors']), (0, []))
                    self.assertEqual(report['settings']['symbology_masks_by_type'], expected)
                    self.assertEqual(execute.call_args.kwargs['masks_by_type'], expected)
                    self.assertEqual(replay.call_args.kwargs['masks_by_type'], expected)
                    self.assertEqual(quality._case_identity(task), {
                        key: rows[0][key] for key in quality._case_identity(task)})
                    reports.append((report['input_fingerprint'], report['per_type']))
            self.assertEqual(reports[0], reports[1])

    def test_named_gate_is_required_and_runs_after_an_ordinary_miss(self):
        cases = planned_tasks('CODE_128', 2)
        for ordinary_status, named_ok, stdout_error, expected in (
            ('success', False, None, 1), ('geometry_mismatch', True, None, 1),
            ('error', False, None, 2), ('success', True, None, 0),
            ('success', True, OSError('closed pipe'), 2),
            ('success', True, ValueError('closed stream'), 2),
        ):
            with self.subTest(ordinary=ordinary_status, named=named_ok, stdout=stdout_error), \
                    tempfile.TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                stdout = io.StringIO()
                if stdout_error is not None:
                    stdout.flush = Mock(side_effect=stdout_error)
                with fake_preflight(root) as (_, invoke), redirect_stdout(stdout):
                    closed = threading.Event()

                    def ordinary(command, allocation, jobs, outcomes, stats, errors, progress):
                        stats.update(dispatched=1 if ordinary_status == 'error' else len(cases),
                                     owners_initialized=1, owners_closed=1, peak_outstanding=1)
                        for task in outcomes.planned[:stats['dispatched']]:
                            outcomes.record(linear_observation(root, task, ordinary_status))
                        if ordinary_status == 'error':
                            errors.append('injected scan protocol error')
                        closed.set()

                    def execute(bundle, deployments, *, operations, blocked_reason, masks_by_type):
                        self.assertTrue(closed.is_set())
                        self.assertEqual([(item['target'], item['backend']) for item in deployments], [('rust', 'rust')])
                        self.assertEqual(operations, ('scan',))
                        self.assertEqual(masks_by_type, {'CODE_128': 0x10})
                        self.assertEqual(bool(blocked_reason), ordinary_status == 'error')
                        return {'complete': not blocked_reason, 'passed': named_ok}

                    with (patch.object(quality, 'prepare_inputs', return_value=([], cases)),
                          patch.object(quality, 'prepare_special_cases', return_value={'cases': [{'symbology': 'CODE_128'}]}),
                          patch.object(quality, 'scan_ordinary', side_effect=ordinary),
                          patch.object(quality, 'execute_special_cases', side_effect=execute) as executed,
                          patch.object(quality, 'authenticate_special_cases', side_effect=lambda summary, **_: summary)):
                        code, report, rows = invoke()
                    executed.assert_called_once()
                    self.assertEqual((code, report['exit_code']), (expected, expected))
                    self.assertEqual((report['complete'], report['passed']), (expected != 2, expected == 0))
                    stages = [step['name'] for step in report['timing']['steps']]
                    self.assertLess(stages.index('ordinary-replay'), stages.index('named-case-checking'))
                    self.assertLess(stages.index('named-case-checking'), stages.index('final-authentication'))
                    self.assertEqual(len(rows), 2)
                    expected_cells = {
                        'success': ['2', '0', '0', '0', '0', '0'],
                        'geometry_mismatch': ['0', '2', '0', '0', '0', '0'],
                        'error': ['0', '0', '0', '0', '1', '1'],
                    }
                    self.assertEqual(stdout.getvalue().splitlines()[1].split(),
                                     ['CODE_128', *expected_cells[ordinary_status]])
                    if ordinary_status == 'success' and not named_ok:
                        self.assertTrue(report['per_type']['CODE_128']['passed'])
                        self.assertFalse(report['special']['passed'])
                    if stdout_error is not None:
                        self.assertTrue(report['per_type']['CODE_128']['passed'])
                        self.assertTrue(report['special']['passed'])
                        self.assertIn(f'writing ordinary results to stdout: {type(stdout_error).__name__}: {stdout_error}',
                                      report['errors'])
                    if ordinary_status == 'error':
                        self.assertEqual([row['status'] for row in rows], ['error', 'not_run'])
                        self.assertEqual(report['per_type']['CODE_128']['scheduled'], 2)
                        self.assertEqual(rows[0]['request_options'], rows[1]['request_options'])
                        self.assertIn('injected scan protocol error', report['errors'])

    def test_repeated_subset_selection_reports_only_scheduled_formats_in_order(self):
        from barry_testdata import default_count
        self.assertEqual(default_count('EAN_UPC'), 2000)
        self.assertEqual(default_count('CODE_128'), 1000)
        observations = (('success', 'complete'), ('no_decode', 'deadline'), ('payload_mismatch', 'complete'),
                        ('geometry_mismatch', 'complete'), ('success', 'deadline'), ('over_budget', 'deadline'))
        types = ('CODE_128', 'CODE_39', 'AZTEC')
        expected_masks = {'CODE_128': 0x10, 'CODE_39': 0x20, 'AZTEC': 0x2000}
        cases = (planned_tasks('CODE_128', len(observations)) + planned_tasks('CODE_39', 1, len(observations))
                 + planned_tasks('AZTEC', 1, len(observations) + 1))

        def ordinary(command, allocation, jobs, outcomes, stats, errors, progress):
            self.assertEqual({task['symbology']: task['request_options']['enabled_mask']
                              for task in outcomes.planned}, expected_masks)
            stats['dispatched'] = len(cases)
            replies = (*observations, ('success', 'complete'), ('success', 'complete'))
            for task, (status, stop_reason) in reversed(list(zip(outcomes.planned, replies, strict=True))):
                row = (retain_observation(root, task, aztec_truth(), {**aztec_record(), 'ean_upc_info': None})
                       if task['symbology'] == 'AZTEC' else linear_observation(root, task, status, stop_reason=stop_reason))
                outcomes.record(row)

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as stdout:
            root = Path(directory).resolve()
            with (fake_preflight(root) as (_, invoke),
                  patch.object(quality, 'prepare_inputs', return_value=([], cases)) as prepare,
                  patch.object(quality, 'prepare_special_cases', side_effect=lambda run, selected: {
                      'cases': [], 'selected_types': list(selected)}) as prepare_named,
                  patch.object(quality, 'scan_ordinary', side_effect=ordinary),
                  patch.object(quality, 'execute_special_cases', side_effect=lambda bundle, *args, **kwargs: {
                      **bundle, 'complete': True, 'passed': True}) as execute,
                  patch.object(quality, 'authenticate_special_cases', side_effect=lambda summary, **_: summary) as replay):
                code, report, rows = invoke(suite_args=[
                    'quality-aztec', 'quality-code39', '--suite', 'quality-code128', 'quality-aztec'])
            run, = (root / 'runs').iterdir()
            html = run / test_support.TEST_RESULTS_HTML
            self.assertTrue(html.is_file(), html)
            self.assertIn('Deadline stops: 3 (including passes).', html.read_text())
        self.assertEqual(code, 1)
        self.assertEqual((report['schema_version'], report['policy']), (4, 'current-generated-rust-quality-v7'))
        self.assertEqual(report['settings']['input_storage'], 'persistent')
        settings = report['settings']
        self.assertEqual(settings['selected_types'], list(types))
        self.assertIs(settings['all_enabled'], False)
        self.assertEqual(settings['symbology_masks_by_type'], expected_masks)
        self.assertEqual(prepare.call_args.args[1], types)
        self.assertEqual(prepare_named.call_args.args[1], types)
        self.assertEqual(execute.call_args.kwargs['masks_by_type'], expected_masks)
        self.assertEqual(replay.call_args.kwargs['masks_by_type'], expected_masks)
        self.assertEqual(replay.call_args.kwargs['expected_types'], types)
        self.assertEqual(report['special']['selected_types'], list(types))
        self.assertEqual(set(report['per_type']), set(types))
        self.assertEqual({kind: report['per_type'][kind]['scheduled'] for kind in types},
                         {'CODE_128': len(observations), 'CODE_39': 1, 'AZTEC': 1})
        self.assertEqual(report['ordinary_execution']['scheduled'], len(cases))
        self.assertEqual({row['symbology'] for row in rows}, set(types))
        code128 = report['per_type']['CODE_128']
        self.assertEqual(code128['counts_by_status'], {'success': 2, 'no_decode': 1, 'payload_mismatch': 1,
                                                      'geometry_mismatch': 1, 'over_budget': 1})
        self.assertEqual(code128['deadline_stops'], 3)
        self.assertEqual(report['per_type']['CODE_39']['counts_by_status'], {'success': 1})
        header, first, second, third, compact, full, legend, delivery = stdout.getvalue().splitlines()
        self.assertRegex(header, r'^Symbology\s+Success\s+Fail\s+Deadline stops\s+Over budget\s+Error\s+Not run$')
        self.assertEqual(first.split(), ['CODE_128', '2', '3', '3', '1', '0', '0'])
        self.assertEqual(second.split(), ['CODE_39', '1', '0', '0', '0', '0', '0'])
        self.assertEqual(third.split(), ['AZTEC', '1', '0', '0', '0', '0', '0'])
        self.assertIn('Deadline stops include successful results', legend)
        self.assertEqual(delivery, f'Tests: FAILED (exit 1) | HTML: {html}')

    def test_preflight_failure_prints_no_ordinary_rows(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as stdout:
            root = Path(directory).resolve()
            with (fake_preflight(root) as (_, invoke),
                  patch.object(quality, 'generated_preflight', side_effect=ValueError('writer unavailable')),
                  redirect_stderr(io.StringIO()) as stderr):
                code, report, rows = invoke(all_enabled=True, persistent=False)
        self.assertEqual((code, report['exit_code'], report['per_type'], rows), (2, 2, {}, []))
        self.assertEqual((report['schema_version'], report['suite'], report['policy']),
                         (4, 'quality', 'current-generated-rust-quality-all-enabled-v8'))
        self.assertEqual(report['settings']['input_storage'], 'memory')
        self.assertNotIn('cache_root', report['settings'])
        self.assertEqual(report['settings']['selected_types'], ['CODE_128'])
        self.assertIs(report['settings']['all_enabled'], True)
        self.assertEqual(report['settings']['symbology_masks_by_type'], {'CODE_128': raw_protocol.ALL_FAMILIES})
        self.assertIn('phase=preflight start: mode=all-enabled selected_types=CODE_128',
                      stderr.getvalue().splitlines()[0])
        self.assertEqual(stdout.getvalue(), 'No ordinary quality results available.\n')
        self.assertEqual([step['name'] for step in report['timing']['steps']], ['preflight', 'finalizing'])

    def test_final_callback_observes_late_progress_failure_after_result_update(self):
        observed = []
        emit = quality.Progress._emit

        def fail_final(progress, label, detail):
            if label == 'error':
                progress.error = 'final progress stream failed'
            else:
                emit(progress, label, detail)

        def capture(run, report, exit_code):
            observed.append((report, exit_code))
            self.assertEqual(test_support.read_json(run / 'results.json')['errors'], report['errors'])

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            with (fake_preflight(Path(directory)) as (_, invoke),
                  patch.object(quality, 'generated_preflight', side_effect=ValueError('writer unavailable')),
                  patch.object(quality.Progress, '_emit', fail_final)):
                code, report, _ = invoke(persistent=False, final_report=capture)
        (final, final_code), = observed
        self.assertEqual((code, final_code, final['exit_code']), (2, 2, 2))
        self.assertEqual(report['errors'][-1], 'progress reporting: final progress stream failed')

    def test_container_quality_run_id_selects_exclusive_report_and_canonical_cohorts(self):
        run_id = '20261129T010203Z-0123456789ab'
        alias_id = '20261129T010203Z-0123456789ac'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (fake_preflight(root) as (publication, _), redirect_stdout(io.StringIO()),
                  patch.object(test_cli, '_python_prerequisites'),
                  patch.object(quality, 'generated_preflight', side_effect=ValueError('fixture writer error')) as writer):
                base = ['test.py', '--suite', 'quality-itf-allEnabled', '--suite', 'quality-qrcode-allEnabled',
                        '--publication', str(publication), '--run-id']

                def run(selected):
                    with patch.object(sys, 'argv', [*base, selected]), patch.object(sys, 'path', sys.path.copy()):
                        return test_cli.main()

                self.assertEqual(2, run(run_id))
                selected = root / 'runs' / run_id
                result = selected / 'results.json'
                original = result.read_bytes()
                report = json.loads(original)
                self.assertEqual(report['settings']['selected_types'], ['QR_CODE', 'ITF'])
                self.assertIs(report['settings']['all_enabled'], True)
                self.assertIs(report['complete'], False)
                self.assertIn('fixture writer error', report['errors'][0])

                alias = selected.with_name(alias_id)
                alias.symlink_to(selected, target_is_directory=True)
                self.assertEqual(2, run(run_id))
                self.assertEqual(2, run(alias_id))
                self.assertEqual(original, result.read_bytes())
                self.assertTrue(alias.is_symlink())
                self.assertEqual({run_id, alias_id}, {path.name for path in selected.parent.iterdir()})
                writer.assert_called_once_with()

                for invalid in ('../' + run_id, run_id.upper(), '20260230T010203Z-0123456789ab'):
                    with self.subTest(invalid=invalid), self.assertRaises(SystemExit) as error:
                        run(invalid)
                    self.assertEqual(2, error.exception.code)

    def test_identical_atomic_publication_replacement_invalidates_verdict(self):
        cases = planned_tasks('CODE_128', 1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with fake_preflight(root) as (publication, invoke), redirect_stdout(io.StringIO()):
                def ordinary(command, allocation, jobs, outcomes, stats, errors, progress):
                    stats['dispatched'] = 1
                    outcomes.record(linear_observation(root, outcomes.planned[0]))
                    replacement = root / 'new.json'
                    replacement.write_bytes(publication.read_bytes())
                    os.replace(replacement, publication)

                with (patch.object(quality, 'prepare_inputs', return_value=([], cases)),
                      patch.object(quality, 'prepare_special_cases', return_value={'cases': []}),
                      patch.object(quality, 'scan_ordinary', side_effect=ordinary),
                      patch.object(quality, 'execute_special_cases', return_value={'complete': True, 'passed': True}),
                      patch.object(quality, 'authenticate_special_cases', side_effect=lambda summary, **_: summary)):
                    code, report, rows = invoke()
                self.assertEqual(code, 2)
                self.assertEqual(rows[0]['status'], 'success')
                self.assertIn('changed during execution', report['errors'][0])


class ConcurrencyPolicyTests(unittest.TestCase):
    def test_darwin_uses_fastest_physical_tier_and_preserves_explicit_override(self):
        for fastest, total, logical, expected in ((4, 8, 8, 2), (1, 1, 1, 1), (7, 7, 14, 3),
                                                  (8, 8, 16, 4), (8, 8, 7, 3)):
            with self.subTest(fastest=fastest, total=total, logical=logical):
                topology = {'hw.perflevel0.physicalcpu': fastest, 'hw.physicalcpu': total}
                with (patch.object(quality.sys, 'platform', 'darwin'),
                      patch.object(quality.subprocess, 'check_output',
                                   side_effect=lambda args, **_: f'{topology[args[-1]]}\n'.encode('ascii'))):
                    auto = quality.resolve_jobs(None, logical)
                    self.assertEqual((auto['physical_cores'], auto['resolved_jobs']),
                                     (min(fastest, logical), expected))
                    self.assertIsNone(auto['topology_warning'])
                    self.assertEqual(quality.resolve_jobs(1, logical)['resolved_jobs'], 1)
                    self.assertEqual(quality.resolve_jobs(logical, logical)['resolved_jobs'], logical)

    def test_invalid_job_counts_are_rejected(self):
        for bad in (0, -1, '2', True, 2.5, 17):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, '--jobs'):
                quality.resolve_jobs(bad, 16)

    def test_darwin_missing_fastest_tier_does_not_use_all_cores(self):
        def sysctl(args, **_):
            if args[-1] == 'hw.physicalcpu':
                return b'8\n'
            raise CalledProcessError(1, args)

        with (patch.object(quality.sys, 'platform', 'darwin'),
              patch.object(quality.subprocess, 'check_output', side_effect=sysctl)):
            result = quality.resolve_jobs(None, 8)
        self.assertEqual(result['resolved_jobs'], 1)
        self.assertIsNone(result['physical_cores'])
        self.assertIn('topology unavailable', result['topology_warning'])

    def test_linux_siblings_partition_restricted_affinity_across_sockets(self):
        from functional_workers import linux_core_groups

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            distributions = {2: '0,2,8-9\n', 8: '0,2,8-9\n', 5: '1,5,11\n',
                             17: '17,25\n', 19: '19,27\n', 27: '19,27\n'}
            for cpu, values in distributions.items():
                path = root / f'cpu{cpu}/topology/thread_siblings_list'
                path.parent.mkdir(parents=True)
                path.write_text(values)
            permitted = set(distributions)
            self.assertEqual(len(linux_core_groups(permitted, root)), 4)
            path = root / 'cpu27/topology/thread_siblings_list'
            for invalid in ('27\n', '27-19\n', '19,\n', '19\n'):
                path.write_text(invalid)
                with self.subTest(topology=invalid), self.assertRaises(ValueError):
                    linux_core_groups(permitted, root)
            path.unlink()
            with self.assertRaises(OSError):
                linux_core_groups(permitted, root)

    def test_unknown_topology_defaults_serial_and_explicit_still_works(self):
        with patch.object(quality, '_physical_cores', side_effect=FileNotFoundError('missing sysfs')):
            for requested, expected in ((None, 1), (6, 6)):
                result = quality.resolve_jobs(requested, 8)
                self.assertIsNone(result['physical_cores'])
                self.assertEqual(result['physical_core_source'], 'unknown')
                self.assertEqual(result['resolved_jobs'], expected)
                self.assertIn('missing sysfs', result['topology_warning'])


class OwnerSchedulingTests(unittest.TestCase):
    def test_memory_owner_leases_bound_rendering_and_drain_on_generation_error(self):
        from hashlib import sha256

        for jobs in (1, 2):
            with (self.subTest(jobs=jobs), tempfile.TemporaryDirectory() as directory,
                  redirect_stdout(io.StringIO())):
                root = Path(directory).resolve()
                rendering, requests, closed = [], [], []
                request_started, second_started, allow_failure, draining, release = (
                    threading.Event() for _ in range(5))

                def materialize(task):
                    ordinal = task['ordinal']
                    rendering.append(ordinal)
                    if ordinal == 1:
                        second_started.set()
                        self.assertTrue(request_started.wait(5))
                        if jobs == 2:
                            self.assertTrue(allow_failure.wait(5))
                        raise RuntimeError('fixture generation failure')
                    data = b'\x01'
                    projection = {'index': ordinal, 'category': task['category'],
                                  'image': {'normalized_sha256': sha256(data).hexdigest()},
                                  'objects': [{'symbology': 'CODE_128', 'value': 'x',
                                               'corners': [0, 0, 1, 0, 1, 1, 0, 1]}]}
                    entry = {'index': ordinal, 'image': f'{ordinal}.png', 'reference': f'{ordinal}.json',
                             'image_sha256': 'a' * 64, 'reference_sha256': 'b' * 64}
                    return ({**task, 'entry': entry, 'grading_reference': projection},
                            {'width': 1, 'height': 1}, data)

                class Owner:
                    ready_info = {**READY, 'input_transport': 'raw-stdin-v1'}

                    def __init__(self, *args, **options):
                        if not options['raw_stdin']:
                            raise AssertionError('path owner started for memory quality')

                    def scan(self, data, width, height, stride, entry, **options):
                        if entry is not None:
                            raise AssertionError('path-backed request in memory quality')
                        requests.append(data)
                        request_started.set()
                        if not release.wait(5):
                            raise AssertionError('test did not release the admitted request')
                        return raw_scan(quality._ordinary_options('CODE_128', 16, 500), [])

                    def close(self):
                        closed.append(release.is_set())

                class ObservedProgress(quality.Progress):
                    def stage(self, phase, message):
                        super().stage(phase, message)
                        if phase == 'drain':
                            draining.set()

                with (fake_preflight(root, count=4) as (_, invoke),
                      patch.object(quality, 'Progress', ObservedProgress),
                      patch.object(quality, '_materialize', side_effect=materialize),
                      patch.object(quality, 'Session', Owner),
                      patch.object(quality.raw_protocol, 'manifest_entry',
                                   side_effect=AssertionError('memory raw file'))):
                    reply = queue.Queue()

                    def run():
                        try:
                            reply.put(invoke(persistent=False, jobs=jobs))
                        except Exception as error:
                            reply.put(error)

                    thread = threading.Thread(target=run)
                    thread.start()
                    try:
                        self.assertTrue(request_started.wait(5))
                        if jobs == 2:
                            self.assertTrue(second_started.wait(5))
                        self.assertEqual(sorted(rendering), list(range(jobs)))
                        self.assertFalse(closed)
                        if jobs == 2:
                            allow_failure.set()
                            self.assertTrue(draining.wait(5))
                    finally:
                        allow_failure.set()
                        release.set()
                        thread.join(8)
                    self.assertFalse(thread.is_alive())
                    result = reply.get_nowait()
                    if isinstance(result, Exception):
                        raise result
                code, report, rows = result
                self.assertEqual(code, 2)
                self.assertEqual(sorted(rendering), [0, 1])
                self.assertEqual(requests, [b'\x01'])
                self.assertEqual(closed, [True] * jobs)
                rows.sort(key=lambda row: row['ordinal'])
                self.assertEqual([row['status'] for row in rows], ['no_decode', 'error', 'not_run', 'not_run'])
                self.assertFalse(any('image_sha256' in row or 'normalized_sha256' in row
                                     for row in rows[1:]))
                self.assertIsNone(report['input_fingerprint'])
                self.assertIsNone(report['manifests'][0]['manifest_sha256'])
                self.assertEqual(len(report['errors']), 1)

    def test_selected_and_all_enabled_budgets_reach_request_and_both_grading_clocks(self):
        for all_enabled, mask, budget, elapsed, outer, stop, grade in (
                (False, 0x10, 500, 500, 500, 'complete', 'success'),
                (False, 0x10, 500, 700, 700, 'complete', 'over_budget'),
                (True, raw_protocol.ALL_FAMILIES, 1000, 700, 1000, 'complete', 'success'),
                (True, raw_protocol.ALL_FAMILIES, 1000, 1000.01, 1000, 'complete', 'over_budget'),
                (True, raw_protocol.ALL_FAMILIES, 1000, 1000, 1000.01, 'complete', 'over_budget'),
                (True, raw_protocol.ALL_FAMILIES, 1000, 700, 700, 'deadline', 'success')):
            with (self.subTest(mask=mask, elapsed=elapsed, outer=outer, stop=stop),
                  tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO())):
                root = Path(directory).resolve()
                with fake_preflight(root) as (_, invoke):
                    _, (task,) = quality.prepare_inputs(root / 'cache', ('CODE_128',), 1, QuietProgress())
                    truth, = test_support.read_json(task['dataset'] / task['entry']['reference'])['objects']
                    owner = Mock(ready_info=READY)
                    owner.scan.return_value = raw_scan(
                        raw_protocol.request_options(budget, mask, 15, int(all_enabled), 32),
                        [linear_record(truth['value'], 'CODE_128', truth['corners'])],
                        elapsed_ms=elapsed, outer_elapsed_ms=outer, complete=stop == 'complete', stop_reason=stop)
                    with patch.object(quality, 'Session', return_value=owner):
                        code, report, rows = invoke(root / 'cache', all_enabled=all_enabled)
                self.assertEqual((code, [row['status'] for row in rows]), (int(grade != 'success'), [grade]))
                owner.scan.assert_called_once()
                self.assertEqual(owner.scan.call_args.kwargs,
                                 {'symbology_mask': mask, 'budget_ms': budget, 'max_regions': 32,
                                  'ean_upc_subtypes': 15, 'supplement_policy': int(all_enabled),
                                  **SELECTION_DEFAULTS})
                owner.close.assert_called_once()
                self.assertEqual(report['settings']['budget_ms'], budget)
                self.assertEqual(report['per_type']['CODE_128']['deadline_stops'], int(stop == 'deadline'))
                self.assertEqual(report['special']['selected_types'], ['CODE_128'])
                self.assertEqual((report['special']['scheduled'], report['special']['passed']), (0, True))

    def test_retail_calls_keep_optional_policy_independent_of_case_truth(self):
        from PIL import Image

        refs = []
        tasks = planned_tasks('EAN_UPC', 5)
        for task in (tasks[0], tasks[4]):
            suffix = '01' if task['index'] == 4 else None
            full = [0, 0, 4, 0, 4, 4, 0, 4]
            truth = {'symbology': 'EAN_UPC', 'value': '12345670' + (suffix or ''),
                     'retail_subtype': 'EAN_8', 'retail_primary': '12345670', 'retail_supplement': suffix,
                     'corners': full, 'primary_corners': [0, 0, 2, 0, 2, 4, 0, 4] if suffix else full}
            refs.append((task, truth))
        with tempfile.TemporaryDirectory() as directory:
            for (task, truth), (budget, mask) in (
                    (pair, load) for pair in refs for load in ((500, 0x20000), (1000, raw_protocol.ALL_FAMILIES))):
                with self.subTest(index=task['index'], mask=mask):
                    options = raw_protocol.request_options(budget, mask, 15, 1, 32)
                    owner = Mock()
                    owner.scan.return_value = {'barcodes': [retail_record(truth)], 'complete': True,
                                               'stop_reason': 'complete', 'elapsed_ms': 1, 'outer_elapsed_ms': 1,
                                               'request_options': options}
                    ref = {'image': {'normalized_sha256': 'pixels'}, 'objects': [truth]}
                    with patch.object(quality.test_support, 'prepare_input', return_value=(Image.new('L', (4, 4)), ref)):
                        row = quality._decode((owner, Path(directory)), {
                            **task, 'request_options': quality._ordinary_options('EAN_UPC', mask, budget)})
                    self.assertEqual(row['status'], 'success')
                    self.assertEqual(row['request_options'], options)
                    self.assertEqual(owner.scan.call_args.kwargs,
                                     {'budget_ms': budget, 'symbology_mask': mask, 'max_regions': 32,
                                      'ean_upc_subtypes': 15, 'supplement_policy': 1,
                                      **SELECTION_DEFAULTS})

    def exercise_slots(self, jobs, fail_first=False):
        from PIL import Image

        cases = planned_tasks('CODE_128', 2) + planned_tasks('AZTEC', 1, 2)
        for task in cases:
            task['request_options'] = raw_protocol.request_options(
                500, raw_protocol.single_symbology_mask(task['symbology']), 15, 0, 32)
        start = threading.Barrier(jobs + 1, timeout=5)
        release = [threading.Event() for _ in cases]
        entered = [threading.Event() for _ in cases]
        attempts, paths, active, closed = [], {}, set(), []
        lock = threading.Lock()
        progress = QuietProgress()
        stats = {'dispatched': 0, 'peak_outstanding': 0, 'owners_initialized': 0, 'owners_closed': 0}
        errors = []
        test = self

        class Owner:
            ready_info = READY

            def __init__(self, target, command, **options):
                test.assertEqual((target, command), ('rust', ['consumer']))
                test.assertEqual(options, {'operation': 'scan', 'initialization_timeout': 60, 'request_timeout': 5})

            def scan(self, data, width, height, stride, entry, **options):
                n = data[0]
                path = Path(entry['path'])
                with lock:
                    test.assertNotIn(self, active)
                    active.add(self)
                    attempts.append(n)
                    if self in paths:
                        test.assertEqual(path, paths[self])
                    else:
                        test.assertNotIn(path, paths.values())
                        paths[self] = path
                try:
                    test.assertEqual(path.name, 'current.gray')
                    test.assertEqual((width, height, stride), (2, 2, 2))
                    test.assertEqual(options, {'budget_ms': 500, 'max_regions': 32,
                                               'symbology_mask': 0x10 if n < 2 else 8192,
                                               'ean_upc_subtypes': 15, 'supplement_policy': 0,
                                               **SELECTION_DEFAULTS})
                    entered[n].set()
                    if n < jobs:
                        start.wait()
                    test.assertTrue(release[n].wait(5), f'call {n} did not receive release')
                    test.assertEqual(path.read_bytes(), data)
                    if fail_first and n == 0:
                        raise RuntimeError('fixture request failed')
                    return {'elapsed_ms': 2.0, 'outer_elapsed_ms': 3.0, 'complete': True,
                            'stop_reason': 'complete', 'barcodes': [],
                            'request_options': cases[n]['request_options']}
                finally:
                    with lock:
                        active.remove(self)

            def close(self):
                with lock:
                    test.assertFalse(active, 'owners must close after all outstanding work drains')
                    test.assertTrue(paths[self].exists(), 'owner must close before its scratch is removed')
                    closed.append(self)

        def prepare(task):
            ordinal = task['ordinal']
            corners = [0., 0., 2., 0., 2., 2., 0., 2.]
            if task['symbology'] == 'AZTEC':
                from test_generated_decoding_quality_contract import aztec_truth
                truth = aztec_truth(corners=corners)
            else:
                truth = {'symbology': task['symbology'], 'value': '55123457', 'corners': corners}
            return Image.frombytes('L', (2, 2), bytes([ordinal]) * 4), {
                'image': {'normalized_sha256': f'pixels-{ordinal}'}, 'objects': [truth],
            }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rows'
            with (DurableRows(path) as journal, patch.object(quality, 'Session', Owner),
                  patch.object(quality.test_support, 'prepare_input', side_effect=prepare)):
                outcomes = quality.Outcomes(cases, journal, progress)
                thread = threading.Thread(
                    target=quality.scan_ordinary,
                    args=(['consumer'], ALLOCATION, jobs, outcomes, stats, errors, progress))
                thread.start()
                try:
                    start.wait()  # Exactly jobs independent calls have reached actual scan.
                    self.assertEqual(set(attempts), set(range(jobs)))
                    self.assertFalse(entered[2].is_set())
                    release[0].set()
                    if fail_first:
                        self.assertTrue(progress.draining.wait(5))
                        self.assertFalse(entered[2].is_set())
                        self.assertFalse(closed)
                    elif jobs == 2:
                        self.assertTrue(entered[2].wait(5), 'free slot did not admit next image')
                        self.assertIn(1, attempts)
                    else:
                        self.assertTrue(entered[1].wait(5))
                        self.assertFalse(entered[2].is_set())
                finally:
                    for event in release:
                        event.set()
                    thread.join(10)
                self.assertFalse(thread.is_alive())
            rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(stats['peak_outstanding'], jobs)
        self.assertEqual(stats['owners_initialized'], len(closed))
        self.assertEqual(stats['owners_closed'], jobs)
        self.assertTrue(all(not path.exists() for path in paths.values()))
        self.assertEqual(len(attempts), len(rows))
        self.assertEqual(progress.scan_counts, sorted(progress.scan_counts))
        self.assertEqual(progress.scan_counts[-1], len(rows))
        self.assertEqual(progress.scan_counts[0], 0)
        self.assertEqual({row['ordinal']: row['status'] for row in rows},
                         {0: 'error', 1: 'no_decode'} if fail_first else dict.fromkeys(range(3), 'no_decode'))
        for row in rows:
            ordinal = row['ordinal']
            self.assertEqual((row['symbology'], row['index'], row['normalized_sha256']),
                             (cases[ordinal]['symbology'], cases[ordinal]['index'], f'pixels-{ordinal}'))
        self.assertEqual(bool(errors), fail_first, errors)
        if fail_first:
            self.assertIn('fixture request failed', errors[0])
        if jobs == 1:
            self.assertEqual(attempts, [0, 1, 2])

    def test_two_in_flight_and_refill_only_the_returned_slot(self):
        self.exercise_slots(2)

    def test_protocol_failure_drains_late_outcome_without_new_admission(self):
        self.exercise_slots(2, fail_first=True)

    def test_one_job_serializes_scan_and_raw_reuse(self):
        self.exercise_slots(1)

    def test_obsolete_ready_contract_stops_before_admission(self):
        for changed in ({'protocol_version': 10}, {'supported_symbologies': 0x7ee70}):
            stats = {'dispatched': 0, 'peak_outstanding': 0, 'owners_initialized': 0, 'owners_closed': 0}
            errors, progress = [], QuietProgress()
            owner = Mock(ready_info={**READY, **changed})
            with self.subTest(ready=changed), tempfile.TemporaryDirectory() as directory, \
                    DurableRows(Path(directory) / 'rows') as journal, \
                    patch.object(quality, 'Session', return_value=owner):
                outcomes = quality.Outcomes(planned_tasks('AZTEC', 1), journal, progress)
                quality.scan_ordinary(['consumer'], ALLOCATION, 1, outcomes, stats, errors, progress)
                owner.scan.assert_not_called()
                owner.close.assert_called_once()
                self.assertEqual(stats['dispatched'], 0)
                self.assertEqual(journal.count, 0)
                self.assertIn('invalid raw11 readiness acknowledgment', errors[0])

    def test_owner_startup_failure_retains_cleanup_errors(self):
        stats = {'dispatched': 0, 'peak_outstanding': 0, 'owners_initialized': 0, 'owners_closed': 0}
        errors, cleanup = [], []
        progress = QuietProgress()

        class Owner:
            ready_info = READY

            def close(self):
                cleanup.append('closed')
                raise RuntimeError('close failed')

        with tempfile.TemporaryDirectory() as directory, DurableRows(Path(directory) / 'rows') as journal:
            outcomes = quality.Outcomes(planned_tasks('EAN_8', 2), journal, progress)
            with patch.object(quality, 'Session', side_effect=[Owner(), RuntimeError('startup failed')]):
                quality.scan_ordinary(['consumer'], ALLOCATION, 2, outcomes, stats, errors, progress)
            self.assertEqual(cleanup, ['closed'])
            self.assertEqual(stats['dispatched'], 0)
            self.assertEqual(journal.count, 0)
        self.assertIn('startup failed', errors[0])
        self.assertIn('close failed', errors[1])


class ProgressTests(unittest.TestCase):
    def test_timer_reports_stalled_preparation_and_journaled_scan_progress(self):
        class ControlledTicks:
            def __init__(self):
                self.waits, self.responses = queue.Queue(), queue.Queue()
                self.stopped = False

            def wait(self, timeout):
                self.waits.put(timeout)
                return self.responses.get(timeout=5)

            def is_set(self):
                return self.stopped

            def set(self):
                self.stopped = True
                self.responses.put(True)

        elapsed = 100.
        ticks, output = ControlledTicks(), io.StringIO()
        with patch.object(quality, 'time', SimpleNamespace(monotonic=lambda: elapsed)), redirect_stderr(output):
            progress = quality.Progress()
            progress._stop = ticks
            progress.start('mode=single-format selected_types=QR_CODE')
            try:
                self.assertEqual(ticks.waits.get(timeout=5), 5.)
                progress.stage('preparing', 'preparing QR_CODE (10/13), generate or validate')
                for seconds in (105., 110.):
                    elapsed = seconds
                    ticks.responses.put(False)
                    self.assertEqual(ticks.waits.get(timeout=5), 5.)
                progress.stage('preparing', 'preparing another family')
                progress.stage('scanning', 'scanning 0/3 (0.0%), in_flight=2/2, strict_successes=0')
                elapsed = 115.
                ticks.responses.put(False)
                self.assertEqual(ticks.waits.get(timeout=5), 5.)
                progress.update('scanning 1/3 (33.3%), in_flight=1/2, strict_successes=1')
                elapsed = 120.
                ticks.responses.put(False)
                self.assertEqual(ticks.waits.get(timeout=5), 5.)
            finally:
                progress.stop()
            timing = progress.timing_snapshot()
            ticks.responses.put(False)
            lines = [line for line in output.getvalue().splitlines() if 'heartbeat' in line]
        self.assertEqual(len(lines), 4)
        self.assertTrue(all('phase=preparing' in line and 'preparing QR_CODE (10/13)' in line for line in lines[:2]))
        self.assertIn('scanning 0/3', lines[2])
        self.assertIn('scanning 1/3', lines[3])
        self.assertEqual(timing['steps'], [{'name': 'preflight', 'elapsed_ms': 0.},
                                           {'name': 'preparing', 'elapsed_ms': 10000.},
                                           {'name': 'preparing', 'elapsed_ms': 0.},
                                           {'name': 'scanning', 'elapsed_ms': 10000.}])


class CurrentCacheTests(unittest.TestCase):
    def test_memory_artifacts_match_persistent_bytes_and_fingerprint_for_all_families(self):
        import barry_testdata as producer

        counts = dict.fromkeys(raw_protocol.SYMBOLOGY_NAMES, 2)
        requests = {kind: quality._ordinary_options(kind, raw_protocol.single_symbology_mask(kind), 500)
                    for kind in counts}
        contracts, scheduled = quality._plan_memory(counts, requests)
        with tempfile.TemporaryDirectory() as directory:
            manifests, persistent = quality.prepare_inputs(Path(directory), tuple(counts), 2, QuietProgress())
            entries = {}
            original = producer._render_artifact
            for plan, written in reversed(list(zip(scheduled, persistent, strict=True))):
                captured = []

                def capture(*args):
                    artifact = original(*args)
                    captured.extend(artifact[:3])
                    return artifact

                with patch.object(producer, '_render_artifact', side_effect=capture):
                    observed, image, pixels = quality._materialize(plan)
                with self.subTest(kind=plan['symbology'], index=plan['index']):
                    entry, canonical_ref, encoded_image = captured
                    self.assertEqual(entry, written['entry'])
                    self.assertEqual(canonical_ref, (written['dataset'] / entry['reference']).read_bytes())
                    self.assertEqual(encoded_image, (written['dataset'] / entry['image']).read_bytes())
                    saved, saved_ref = test_support.prepare_input(written)
                    with saved:
                        self.assertEqual(saved.size, (image['width'], image['height']))
                        self.assertEqual(saved.tobytes(), pixels)
                    self.assertEqual(saved_ref['image']['normalized_sha256'],
                                     observed['grading_reference']['image']['normalized_sha256'])
                    for label in ('family_strata', 'itf_strata', 'retail_strata', 'dotcode_strata',
                                  'aztec_variant', 'maxicode_mode', 'databar_shape', 'databar_linkage'):
                        self.assertEqual(observed.get(label), written.get(label))
                    entries.setdefault(plan['symbology'], {})[plan['index']] = entry
            self.assertEqual(quality._completed_fingerprint(quality._memory_manifests(contracts, entries)),
                             quality.input_fingerprint(manifests))

    def test_memory_replay_rebuilds_only_materialized_rows_and_rejects_rehashed_alterations(self):
        import barry_testdata as producer

        kind = 'QR_CODE'
        request = quality._ordinary_options(kind, raw_protocol.single_symbology_mask(kind), 500)
        _, planned = quality._plan_memory({kind: 2}, {kind: request})
        observed, image, _ = quality._materialize(planned[0])
        result = raw_scan(request, [])
        status, error, grade = quality._grade_ordinary(observed, observed['grading_reference'], result)
        row = {**quality._row(observed), 'status': status, 'grade': grade, 'result': result,
               'normalized_sha256': image['normalized_sha256'], **({'error': error} if error else {})}
        tail = {**quality._row(planned[1]), 'status': 'not_run', 'error': 'interrupted'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'journal'

            def replay(rows):
                path.write_bytes(b''.join(map(test_support.canonical, rows)))
                replayed = quality.Outcomes(planned, None, None, memory=True)
                return quality._replay_ordinary(path, test_support.file_hash(path), planned, replayed=replayed,
                                                dispatched=1, allocation=ALLOCATION)

            with patch.object(producer, '_render_artifact', wraps=producer._render_artifact) as render:
                self.assertEqual(replay([row, tail])[kind]['counts_by_status'], {'no_decode': 1, 'not_run': 1})
                self.assertEqual([call.args[3] for call in render.call_args_list], [0])
            missing_digest = {key: value for key, value in row.items() if key != 'image_sha256'}
            for label, rows in (
                    ('encoded', [{**row, 'image_sha256': '0' * 64}, tail]),
                    ('normalized', [{**row, 'normalized_sha256': '0' * 64}, tail]),
                    ('omitted digest', [missing_digest, tail]),
                    ('swapped subtype', [{**row, 'family_strata': {**row['family_strata'], 'subtype': 'foreign'}}, tail]),
                    ('altered result', [{**row, 'result': {**result, 'outer_elapsed_ms': 999.}}, tail]),
                    ('altered grade', [{**row, 'grade': {**grade, 'success': True}}, tail]),
                    ('missing row', [row]),
                    ('out-of-prefix admission', [row, {**tail, 'status': 'error'}])):
                with self.subTest(label=label), self.assertRaises(ValueError):
                    replay(rows)

    def test_dotcode_dimensions_include_unmaterialized_ordinals_without_rendering(self):
        from barry_testdata import _dotcode

        kind = 'DOTCODE'
        request = quality._ordinary_options(kind, raw_protocol.single_symbology_mask(kind), 500)
        _, planned = quality._plan_memory({kind: 3}, {kind: request})
        outcomes = quality.Outcomes(planned, None, None, memory=True)
        for task in planned:
            outcomes.record({**quality._row(task), 'status': 'not_run', 'error': 'interrupted'})
        scheduled = _dotcode.scheduled

        def layout(index, seed):
            if index == 1:
                raise RuntimeError('writer failed')
            return scheduled(index, seed)

        with (patch.object(_dotcode, 'scheduled', side_effect=layout) as writer,
              patch('barry_testdata._scenes.render', side_effect=AssertionError('rendered a skipped case'))):
            outcomes.complete_dimensions()
        self.assertEqual([call.args for call in writer.call_args_list],
                         [(task['index'], task['seeds'][0]) for task in planned])
        summary = outcomes.summary()[kind]
        dimensions = summary['by_stratum']['dimensions']
        self.assertEqual(sum(cell['scheduled'] for cell in dimensions.values()), summary['scheduled'])
        self.assertEqual(dimensions['unverified']['counts_by_status'], {'not_run': 1})
        self.assertEqual(outcomes.integrity_errors, ['DotCode dimensions unverified at ordinal 1'])

    def test_frozen_membership_is_read_only_and_never_overrides_retail(self):
        from barry_testdata import _contract

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cache, fresh = root / 'old-cache', root / 'fresh'
            prior_path = root / 'results.json'
            contract = _contract('CODE_39', 1000, 0)
            contract_hash = test_support.digest(contract)
            dataset = cache / 'code_39' / 'count-1000-seed-0' / contract_hash
            dataset.mkdir(parents=True)
            path = dataset / 'manifest.json'
            manifest = {'schema_version': 1, 'kind': 'synthetic-barcode-dataset', 'status': 'complete',
                        'contract': contract, 'contract_sha256': contract_hash,
                        'entries': [{'index': i} for i in range(1000)]}
            path.write_bytes(test_support.canonical(manifest))
            item = {'symbology': 'CODE_39', 'path': str(dataset), 'contract_sha256': contract_hash,
                    'manifest_sha256': test_support.file_hash(path)}
            report = {'schema_version': 2, 'suite': 'quality', 'policy': 'current-generated-rust-quality-all-enabled-v3',
                      'complete': True, 'passed': False, 'qualification': False, 'manifests': [item],
                      'input_fingerprint': quality.input_fingerprint([item]),
                      'settings': {'seed': 0, 'count_per_type': 1000, 'profile': 'packaged default',
                                   'cache_root': str(cache), 'selected_types': ['CODE_39'], 'budget_ms': 500}}
            prior_path.write_bytes(test_support.canonical(report))
            before = path.stat().st_mtime_ns, prior_path.stat().st_mtime_ns
            types = ('CODE_39', 'EAN_UPC')
            identity, selected = quality._frozen_source(prior_path, types)
            self.assertEqual(identity, {'path': str(prior_path), 'sha256': test_support.file_hash(prior_path)})
            self.assertEqual(selected, {'CODE_39': item})
            with (patch('barry_testdata.load', return_value=range(1000)) as load,
                  patch('barry_testdata.generate', side_effect=ValueError('fixture fresh retail')) as generate,
                  self.assertRaisesRegex(ValueError, 'fixture fresh retail')):
                quality.prepare_inputs(fresh, types, None, QuietProgress(), frozen_manifests=selected)
            load.assert_called_once_with(dataset)
            generate.assert_called_once_with('EAN_UPC', 2000, seed=0, output_dir=fresh)
            self.assertEqual((path.stat().st_mtime_ns, prior_path.stat().st_mtime_ns), before)
            self.assertEqual(quality._frozen_source(prior_path, (*types, 'QR_CODE', 'PDF417'))[1], selected)
            with self.assertRaisesRegex(ValueError, 'lacks:.*DATA_MATRIX'):
                quality._frozen_source(prior_path, (*types, 'DATA_MATRIX'))
            with self.assertRaisesRegex(ValueError, 'manifest hash mismatch'):
                quality._load_frozen_manifest({**item, 'manifest_sha256': '0' * 64}, 'CODE_39', 1000)
            with self.assertRaises(ValueError):  # The real loader refuses the missing member inventory.
                quality.prepare_inputs(fresh, types[:1], None, QuietProgress(), frozen_manifests=selected)
            report['manifests'][0] = {**item, 'path': str(cache / 'elsewhere' / contract_hash)}
            prior_path.write_bytes(test_support.canonical(report))
            with self.assertRaisesRegex(ValueError, 'hash-addressed identity'):
                quality._frozen_source(prior_path, types)

    def test_frozen_report_skips_old_qr_and_both_pdf_cohorts_and_requires_producer17(self):
        from barry_testdata import generate

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cache, fresh = root / 'old-cache', root / 'fresh'
            archive = root / 'results.json'
            types = ('QR_CODE', 'PDF417')
            old_types = ('QR_CODE', 'PDF417', 'MICROPDF417', 'GS1_DATABAR')
            items = [{'symbology': kind, 'path': str(cache / kind.lower() / 'count-1000-seed-0' / ('a' * 64)),
                      'contract_sha256': 'a' * 64, 'manifest_sha256': 'b' * 64} for kind in old_types]
            archive.write_bytes(test_support.canonical({
                'schema_version': 2, 'suite': 'quality', 'policy': 'current-generated-rust-quality-all-enabled-v3',
                'complete': True, 'qualification': False, 'manifests': items,
                'input_fingerprint': quality.input_fingerprint(items),
                'settings': {'seed': 0, 'count_per_type': 1000, 'profile': 'packaged default',
                             'cache_root': str(cache), 'selected_types': list(old_types)},
            }))
            _, frozen = quality._frozen_source(archive, (*types, 'GS1_DATABAR'))
            self.assertEqual(frozen, {'GS1_DATABAR': items[-1]})
            before = archive.read_bytes()
            with patch('barry_testdata.generate', side_effect=lambda *args, **kwargs: generate(*args, workers=1, **kwargs)):
                manifests, cases = quality.prepare_inputs(fresh, types, 10, QuietProgress(), frozen_manifests=frozen)
            self.assertEqual(archive.read_bytes(), before)
            self.assertFalse(cache.exists())
            self.assertEqual(Counter((case['symbology'], case['family_strata']['subtype']) for case in cases), {
                ('QR_CODE', 'MODEL_1'): 2, ('QR_CODE', 'MODEL_2'): 7, ('QR_CODE', 'MICRO_QR'): 1,
                ('PDF417', 'STANDARD'): 7, ('PDF417', 'MICROPDF417'): 3,
            })
            for item in manifests:
                dataset = Path(item['path'])
                path = dataset / 'manifest.json'
                manifest = test_support.read_json(path)
                self.assertTrue(dataset.is_relative_to(fresh))
                self.assertEqual(manifest['contract']['generator_version'], 17)
                self.assertEqual(test_support.file_hash(path), item['manifest_sha256'])
                manifest['contract']['generator_version'] = 14
                path.write_bytes(test_support.canonical(manifest))
                with (self.subTest(kind=item['symbology']),
                      patch('barry_testdata.generate', return_value=dataset),
                      self.assertRaisesRegex(ValueError, 'requires producer17')):
                    quality.prepare_inputs(fresh, (item['symbology'],), 10, QuietProgress(), frozen_manifests=frozen)

    def test_mixed_replay_rejects_rehashed_subtype_request_payload_clock_and_manifest_substitutions(self):
        from barry_testdata import generate

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cache = root / 'cache'
            types = ('QR_CODE', 'PDF417')
            counts = dict.fromkeys(types, 10)
            requests = {kind: quality._ordinary_options(kind, 0xfee70, 1000) for kind in types}
            with patch('barry_testdata.generate', side_effect=lambda *args, **kwargs: generate(*args, workers=1, **kwargs)):
                manifests, _ = quality.prepare_inputs(cache, types, 10, QuietProgress())
            report = {'manifests': manifests, 'input_fingerprint': quality.input_fingerprint(manifests),
                      'settings': {'cache_root': str(cache), 'frozen_nonretail': None}}
            tasks = quality._replay_report_inputs(report, requests, counts, mode='current')
            qr_index = next(task['ordinal'] for task in tasks if task['family_strata']['subtype'] == 'MODEL_1')
            pdf_index = next(task['ordinal'] for task in tasks if task['family_strata']['subtype'] == 'STANDARD')
            stopped = next(task['ordinal'] for task in tasks if task['family_strata']['subtype'] == 'MICRO_QR')
            rows = []
            for task in tasks:
                ref = test_support.read_json(task['dataset'] / task['entry']['reference'])
                if task['ordinal'] == stopped:
                    rows.append({**row_for(task, 'not_run'), 'error': 'fixture stopped'})
                    continue
                barcode = mixed_record(ref['objects'][0])
                result = raw_scan(task['request_options'], [barcode], elapsed_ms=1000, outer_elapsed_ms=1000)
                status, error, grade = quality._grade_ordinary(task, ref, result, budget_ms=1000)
                self.assertEqual((status, error), ('success', None))
                rows.append({**row_for(task, status), 'result': result, 'grade': grade,
                             'normalized_sha256': ref['image']['normalized_sha256']})

            journal = root / 'outcomes.jsonl'

            def replay(records, planned=tasks):
                journal.write_bytes(b''.join(map(test_support.canonical, records)))
                return quality.replay_ordinary(journal, test_support.file_hash(journal), planned)

            facts = replay(list(reversed(rows)))
            self.assertEqual(facts['QR_CODE']['by_subtype']['MICRO_QR']['counts_by_status'], {'not_run': 1})
            self.assertEqual(facts['PDF417']['by_subtype']['MICROPDF417']['successes'], 3)
            for index, change in (
                    (qr_index, lambda row: row['result']['barcodes'][0]['qr_info'].update(subtype='MODEL_2')),
                    (qr_index, lambda row: row['result']['barcodes'][0]['qr_info'].update(version=14)),
                    (qr_index, lambda row: row['result']['barcodes'][0]['qr_info'].update(mask=7)),
                    (qr_index, lambda row: row['result']['barcodes'][0]['qr_info'].update(error_correction='H')),
                    (qr_index, lambda row: row['result']['barcodes'][0].update(text='different')),
                    (pdf_index, lambda row: row['result']['barcodes'][0]['pdf417_info'].update(reader_initialization=True)),
                    (pdf_index, lambda row: row['result']['barcodes'][0]['pdf417_info'].update(variant='compact')),
                    (pdf_index, lambda row: row['result']['barcodes'][0]['pdf417_info']['eci_controls'].append(
                        [0, 925, 810900])),
                    (pdf_index, lambda row: row['result']['barcodes'][0]['pdf417_info']['payload_bytes'].append(65)),
                    (pdf_index, lambda row: row['result']['barcodes'][0].update(
                        corners=[coordinate + 10000 for coordinate in row['result']['barcodes'][0]['corners']])),
                    (pdf_index, lambda row: row['result'].update(elapsed_ms=1000.00001)),
                    (pdf_index, lambda row: row['result'].update(outer_elapsed_ms=1000.00001)),
                    (pdf_index, lambda row: row['result'].update(complete=False, stop_reason='deadline'))):
                forged = deepcopy(rows)
                change(forged[index])
                with self.subTest(index=index, change=change), self.assertRaisesRegex(ValueError, 'grade differs'):
                    replay(forged)
            forged = deepcopy(rows)
            forged[stopped]['family_strata']['subtype'] = 'MODEL_2'
            with self.assertRaisesRegex(ValueError, 'substituted outcome'):
                replay(forged)

            forged, changed_tasks = deepcopy(rows), deepcopy(tasks)
            wrong = {**requests['QR_CODE'], 'qr_subtypes': 2}
            changed_tasks[qr_index]['request_options'] = wrong
            forged[qr_index]['request_options'] = forged[qr_index]['result']['request_options'] = wrong
            with self.assertRaisesRegex(ValueError, 'invalid ordinary replay request'):
                replay(forged, changed_tasks)

            task = tasks[stopped]
            sidecar_path = task['dataset'] / task['entry']['reference']
            sidecar = test_support.read_json(sidecar_path)
            obj = sidecar['objects'][0]
            obj['qr_mask'] = (obj['qr_mask'] + 1) % 4
            sidecar_path.write_bytes(test_support.canonical(sidecar))
            manifest_path = task['dataset'] / 'manifest.json'
            manifest = test_support.read_json(manifest_path)
            manifest['entries'][task['index']]['reference_sha256'] = test_support.file_hash(sidecar_path)
            manifest_path.write_bytes(test_support.canonical(manifest))
            manifests[0]['manifest_sha256'] = test_support.file_hash(manifest_path)
            report['input_fingerprint'] = quality.input_fingerprint(manifests)
            with self.assertRaisesRegex(ValueError, 'independently scheduled family subtype or payload'):
                quality._replay_report_inputs(report, requests, counts, mode='current')

    def test_retail_ordinary_replay_reauthenticates_results_errors_and_not_run(self):
        from barry_testdata import generate

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            generate('EAN_UPC', 5, seed=0, workers=1, output_dir=root / 'cache')
            _, tasks = quality.prepare_inputs(root / 'cache', ('EAN_UPC',), 5, QuietProgress())
            options = raw_protocol.request_options(1000, raw_protocol.ALL_FAMILIES, 15, 1, 32)
            rows = []
            for task in tasks:
                task['request_options'] = options
                ref = test_support.read_json(task['dataset'] / task['entry']['reference'])
                if task['index'] in (1, 4):
                    status = 'error' if task['index'] == 1 else 'not_run'
                    row = {**row_for(task, status), 'error': 'injected failure'}
                else:
                    result = raw_scan(options, [retail_record(ref['objects'][0])])
                    status, error, grade = quality._grade_ordinary(task, ref, result, budget_ms=1000)
                    self.assertEqual((status, error), ('success', None))
                    row = {**row_for(task, status), 'result': result, 'grade': grade,
                           'normalized_sha256': ref['image']['normalized_sha256']}
                rows.append(row)

            path = root / 'rows.jsonl'

            def replay(records):
                path.write_bytes(b''.join(map(test_support.canonical, records)))
                return quality.replay_ordinary(path, test_support.file_hash(path), tasks)

            stats = replay(rows)['EAN_UPC']
            self.assertEqual(stats['by_supplement_presence']['bare']['counts_by_status'], {'success': 3, 'error': 1})
            self.assertEqual(stats['by_subtype_and_supplement_length']['EAN_8']['2']['counts_by_status'], {'not_run': 1})
            for index, key, field, value, diagnostic in (
                (0, 'result', 'request_options', {**options, 'budget_ms': 500}, 'replay request'),
                (1, 'request_options', 'ean_upc_subtypes', True, 'substituted'),
                (4, 'request_options', 'supplement_policy', 0, 'substituted'),
                (4, 'retail_strata', 'supplement_length', 5, 'substituted'),
                (0, 'grade', 'success', False, 'retained grade differs'),
            ):
                forged = deepcopy(rows)
                forged[index][key] = {**forged[index][key], field: value}
                with self.subTest(index=index, field=field), self.assertRaisesRegex(ValueError, diagnostic):
                    replay(forged)
            with self.assertRaisesRegex(ValueError, 'missing ordinary'):
                replay(rows[:-1])
            ref_path = tasks[-1]['dataset'] / tasks[-1]['entry']['reference']
            ref_path.write_bytes(ref_path.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'changed reference.*ordinal 4'):
                replay(rows)

    def test_itf_ordinary_replay_authenticates_truth_and_ten_selection_words_for_every_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tasks, rows = [], []
            options = raw_protocol.request_options(500, 0x40000, 15, 0, 32)
            schedule = (
                ('STANDARD', '001234', 'success'),
                ('STANDARD', '001234', 'success'),
                ('IATA_2_OF_5', '0012345', 'error'),
                ('STANDARD', '001234', 'success'),
                ('STANDARD', '001234', 'success'),
                ('ITF_14', '00000000000000', 'not_run'),
            )
            for task, (subtype, text, status) in zip(planned_tasks('ITF', len(schedule)), schedule, strict=True):
                index, entry = task['index'], task['entry']
                barcode = {**linear_record(text, 'ITF'), 'votes': 2, 'scanlines': 3,
                           'ean_upc_info': None, 'itf_info': {'subtype': subtype}}
                truth = {**barcode, 'value': text, 'itf_subtype': subtype}
                reference = root / entry['reference']
                ref = {'index': index, 'objects': [truth], 'image': {'normalized_sha256': 'pixels'}}
                reference.write_bytes(test_support.canonical(ref))
                entry.update(index=index, reference_sha256=test_support.file_hash(reference))
                task = quality._plan_case(index, root, entry, 'ITF', 16)
                self.assertEqual(task['itf_strata'], {'subtype': subtype, 'digit_count': len(text)})
                task['request_options'] = options
                tasks.append(task)
                if status == 'success':
                    result = raw_scan(options, [barcode])
                    observed, error, grade = quality._grade_ordinary(task, ref, result)
                    self.assertEqual((observed, error), ('success', None))
                    row = {**row_for(task), 'result': result, 'grade': grade, 'normalized_sha256': 'pixels'}
                else:
                    row = {**row_for(task, status), 'error': 'fixture failure'}
                rows.append(row)

            path = root / 'rows.jsonl'

            def replay(records, planned=tasks):
                path.write_bytes(b''.join(map(test_support.canonical, records)))
                return quality.replay_ordinary(path, test_support.file_hash(path), planned)

            stats = replay(list(reversed(rows)))['ITF']
            self.assertEqual(stats['counts_by_status'], {'success': 4, 'error': 1, 'not_run': 1})
            self.assertEqual({kind: item['scheduled'] for kind, item in stats['by_subtype'].items()},
                             {'STANDARD': 4, 'IATA_2_OF_5': 1, 'ITF_14': 1})
            self.assertFalse(stats['passed'])
            words = ('enabled_mask', 'ean_upc_subtypes', 'supplement_policy', 'itf_subtypes',
                     'itf_min_length', 'itf_max_length', 'qr_subtypes', 'pdf417_subtypes', 'databar_subtypes',
                     'databar_read_linked_component')
            for index in (0, 2, 5):
                for word in words:
                    forged = deepcopy(rows)
                    forged[index]['request_options'] = {key: value for key, value in options.items() if key != word}
                    with self.subTest(status=rows[index]['status'], missing=word), \
                            self.assertRaisesRegex(ValueError, 'substituted'):
                        replay(forged)
                for key, field, value in (
                        ('request_options', 'itf_max_length', 4),
                        ('itf_strata', 'subtype', 'foreign'),
                        ('itf_strata', 'digit_count', 15)):
                    forged = deepcopy(rows)
                    forged[index][key] = {**forged[index][key], field: value}
                    with self.subTest(status=rows[index]['status'], changed=field), \
                            self.assertRaisesRegex(ValueError, 'substituted'):
                        replay(forged)
            forged = deepcopy(rows)
            forged[0]['result']['request_options'] = {**options, 'itf_max_length': 4}
            with self.assertRaisesRegex(ValueError, 'replay request'):
                replay(forged)
            for change in ({'itf_info': {'subtype': 'IATA_2_OF_5'}}, {'text': '00123456'}):
                forged = deepcopy(rows)
                forged[0]['result']['barcodes'][0].update(change)
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'retained grade differs'):
                    replay(forged)
            for index, fields in (
                    (2, {'itf_subtype': 'STANDARD', 'value': '001234'}),
                    (5, {'value': '001234'})):
                task = tasks[index]
                reference = task['dataset'] / task['entry']['reference']
                original = reference.read_bytes()
                ref = json.loads(original)
                ref['objects'][0].update(fields)
                reference.write_bytes(test_support.canonical(ref))
                try:
                    # Even a new journal/sidecar hash cannot substitute the independent physical schedule.
                    planned, forged = deepcopy(tasks), deepcopy(rows)
                    checksum = test_support.file_hash(reference)
                    planned[index]['entry']['reference_sha256'] = checksum
                    forged[index]['reference_sha256'] = checksum
                    with self.subTest(index=index, fields=fields), self.assertRaisesRegex(ValueError, 'ITF'):
                        replay(forged, planned)
                finally:
                    reference.write_bytes(original)
            # A valid 8-digit IATA reference cannot replace the scheduled 7-digit truth either.
            index = 2
            task = tasks[index]
            reference = task['dataset'] / task['entry']['reference']
            ref = test_support.read_json(reference)
            ref['objects'][0]['value'] = '00123456'
            reference.write_bytes(test_support.canonical(ref))
            planned, forged = deepcopy(tasks), deepcopy(rows)
            checksum = test_support.file_hash(reference)
            planned[index]['entry']['reference_sha256'] = forged[index]['reference_sha256'] = checksum
            with self.assertRaisesRegex(ValueError, 'digit count'):
                replay(forged, planned)

    def test_retained_subtype_raw9_ordinary_marks_keep_exact_nine_word_echoes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task, = planned_tasks('CODE_128', 1)
            options = raw_protocol.retained_subtype_request_options(500, 0x10, 15, 0, 32)
            task.update(dataset=root, request_options=options)
            path = root / task['entry']['reference']
            path.write_bytes(test_support.canonical({
                'index': 0, 'objects': [{'symbology': 'CODE_128', 'value': 'ABC123'}],
                'image': {'normalized_sha256': 'pixels'},
            }))
            task['entry']['reference_sha256'] = test_support.file_hash(path)
            row = {**row_for(task, 'no_decode'), 'grade': {'retained': True},
                   'normalized_sha256': 'pixels', 'result': raw_scan(options, [])}
            journal = root / 'journal'
            journal.write_bytes(test_support.canonical(row))
            with patch.object(quality, '_grade_ordinary', side_effect=AssertionError('historical regrade')):
                with self.assertRaisesRegex(ValueError, 'current ordinary replay'):
                    quality.replay_ordinary(journal, test_support.file_hash(journal), [task])
                report = quality._replay_ordinary(
                    journal, test_support.file_hash(journal), [task], retained_subtypes=True)
                self.assertEqual(report['CODE_128']['counts_by_status'], {'no_decode': 1})
                row['result']['request_options'] = {**options, 'databar_read_linked_component': 1}
                journal.write_bytes(test_support.canonical(row))
                with self.assertRaisesRegex(ValueError, 'changed ordinary replay request'):
                    quality._replay_ordinary(journal, test_support.file_hash(journal), [task], retained_subtypes=True)

    def test_retained_linked_raw10_rejects_live_barcode_schema_even_when_rehashed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task, = planned_tasks('CODE_128', 1)
            options = raw_protocol.retained_linked_component_request_options(1000, 0x7ee70, 15, 1, 32)
            task['request_options'] = options
            row = linear_observation(root, task)
            journal = root / 'journal'

            def replay(evidence, *, retained=True):
                journal.write_bytes(test_support.canonical(evidence))
                return quality._replay_ordinary(journal, test_support.file_hash(journal), [task],
                                                retained_linked=retained)

            self.assertEqual(replay(row)['CODE_128']['counts_by_status'], {'success': 1})
            with self.assertRaisesRegex(ValueError, 'current ordinary replay'):
                replay(row, retained=False)
            forged = deepcopy(row)
            forged['result']['barcodes'][0]['han_xin_info'] = None
            with self.assertRaisesRegex(ValueError, 'raw10 barcode cannot carry han_xin_info'):
                replay(forged)

    def test_retained_itf_raw8_ordinary_marks_keep_six_words_and_original_grade(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task, = planned_tasks('ITF', 1)
            task.update(dataset=root, itf_strata={'subtype': 'STANDARD', 'digit_count': 6})
            truth = {'symbology': 'ITF', 'value': '001234', 'itf_subtype': 'STANDARD'}
            path = root / task['entry']['reference']
            path.write_bytes(test_support.canonical({
                'index': 0, 'objects': [truth], 'image': {'normalized_sha256': 'pixels'},
            }))
            task['entry']['reference_sha256'] = test_support.file_hash(path)
            journal = root / 'journal'
            barcode = {**linear_record('001234', 'ITF'), 'votes': 2, 'scanlines': 3, 'itf_info': {'subtype': 'STANDARD'}}
            for mask, budget, supplemental, policy in (
                    (0x40000, 500, 0, 'current-generated-rust-quality-v5'),
                    (0x7fe70, 1000, 1, 'current-generated-rust-quality-all-enabled-v6')):
                options = {'enabled_mask': mask, 'budget_ms': budget, 'max_regions': 32, 'protocol_version': 8,
                           'options_contract': 4, 'ean_upc_subtypes': 15, 'supplement_policy': supplemental,
                           'itf_subtypes': 7, 'itf_min_length': 0, 'itf_max_length': -1}
                task['request_options'] = options
                report = {'policy': policy, 'settings': {
                    'all_enabled': bool(supplemental), 'selected_types': ['ITF'], 'seed': 0, 'profile': 'packaged default',
                    'budget_ms': budget, 'max_regions': 32, 'counts_by_type': {'ITF': 1000},
                    'symbology_masks_by_type': {'ITF': mask}, 'request_options_by_type': {'ITF': options},
                }}
                self.assertEqual(quality._report_schedule(report, mode='itf-raw8'),
                                 ({'ITF': mask}, {'ITF': options}, {'ITF': 1000}))
                row = {**row_for(task), 'grade': {'retained': True}, 'normalized_sha256': 'pixels',
                       'result': raw_scan(options, [barcode])}
                journal.write_bytes(test_support.canonical(row))
                sha256 = test_support.file_hash(journal)
                with patch.object(quality, '_grade_ordinary', side_effect=AssertionError('historical regrade')):
                    with self.assertRaisesRegex(ValueError, 'current ordinary replay'):
                        quality.replay_ordinary(journal, sha256, [task])
                    facts = quality._replay_ordinary(journal, sha256, [task], retained_itf=True)
                self.assertEqual(facts['ITF']['by_subtype']['STANDARD']['counts_by_status'], {'success': 1})
                self.assertNotIn('qr_subtypes', row['request_options'])

    def test_retained_ean_raw7_ordinary_marks_do_not_enter_the_current_grader(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task, = planned_tasks('ITF', 1)
            options = quality.retained_ean_options(1000, 0x3fff0, 1, 32)
            task.update(dataset=root, request_options=options)
            path = root / task['entry']['reference']
            path.write_bytes(test_support.canonical({
                'index': 0, 'objects': [{'symbology': 'ITF', 'value': '0012'}],
                'image': {'normalized_sha256': 'pixels'},
            }))
            task['entry']['reference_sha256'] = test_support.file_hash(path)
            journal = root / 'journal'
            journal.write_bytes(test_support.canonical({
                **row_for(task), 'grade': {'retained': True}, 'normalized_sha256': 'pixels',
                'result': {'request_options': options},
            }))
            sha256 = test_support.file_hash(journal)
            with patch.object(quality, '_grade_ordinary', side_effect=AssertionError('historical regrade')):
                with self.assertRaisesRegex(ValueError, 'current ordinary replay'):
                    quality.replay_ordinary(journal, sha256, [task])
                report = quality._replay_ordinary(journal, sha256, [task], retained_ean=True)
            self.assertEqual(report['ITF']['counts_by_status'], {'success': 1})
            self.assertNotIn('by_subtype', report['ITF'])

    def test_independent_roots_mixed_cache_and_read_only_reuse(self):
        kinds = ('EAN_UPC', 'CODE_39')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / 'first', root / 'second'
            progress = QuietProgress()
            cold_manifests, cold_cases = quality.prepare_inputs(first, kinds, 2, progress)
            partial, _ = quality.prepare_inputs(second, kinds[:1], 2, progress)
            self.assertFalse((second / 'code_39').exists())

            def snapshot(manifests):
                return {path: (test_support.file_hash(path), path.stat().st_mtime_ns)
                        for item in manifests for path in Path(item['path']).rglob('*') if path.is_file()}

            before, partial_before = snapshot(cold_manifests), snapshot(partial)
            warm_manifests, warm_cases = quality.prepare_inputs(first, kinds, 2, progress)
            mixed_manifests, mixed_cases = quality.prepare_inputs(second, kinds, 2, progress)
            self.assertEqual(before, snapshot(warm_manifests))
            self.assertEqual(partial_before, snapshot(mixed_manifests[:1]))
            self.assertEqual(quality.input_fingerprint(cold_manifests), quality.input_fingerprint(warm_manifests))
            self.assertEqual(quality.input_fingerprint(cold_manifests), quality.input_fingerprint(mixed_manifests))
            self.assertEqual(len(cold_cases), 4)
            for left, warm, right in zip(cold_cases, warm_cases, mixed_cases, strict=True):
                self.assertEqual(quality._case_identity(left), quality._case_identity(warm))
                self.assertEqual(quality._case_identity(left), quality._case_identity(right))
                first_image, first_ref = test_support.prepare_input(left)
                try:
                    second_image, second_ref = test_support.prepare_input(right)
                    try:
                        self.assertEqual(first_ref['image']['normalized_sha256'], second_ref['image']['normalized_sha256'])
                    finally:
                        second_image.close()
                finally:
                    first_image.close()

    def test_tampered_current_destination_fails_before_scanner_start_and_is_not_repaired(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cache = root / 'cache'
            _, cases = quality.prepare_inputs(cache, ('EAN_UPC',), 1, QuietProgress())
            case, = cases
            path = case['dataset'] / case['entry']['image']
            modified = path.read_bytes() + b'tamper'
            path.write_bytes(modified)
            modified_mtime = path.stat().st_mtime_ns
            with fake_preflight(root) as (_, invoke), patch.object(quality, 'Session') as owner:
                code, report, rows = invoke(cache, selected_types=('EAN_UPC',))
            owner.assert_not_called()
            self.assertEqual((code, rows), (2, []))
            self.assertFalse(report['complete'])
            self.assertIn('preparing', report['errors'][0])
            self.assertIn(str(path), report['errors'][0])
            self.assertEqual(path.read_bytes(), modified)
            self.assertEqual(path.stat().st_mtime_ns, modified_mtime)

    def test_dotcode_strata_and_retained_grades_replay_from_the_same_authenticated_cohort(self):
        from barry_testdata._dotcode import coverage

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            first, planned = quality.prepare_inputs(root / 'cache', ('DOTCODE',), 3, QuietProgress())
            repeated, same = quality.prepare_inputs(root / 'cache', ('DOTCODE',), 3, QuietProgress())
            self.assertEqual(first, repeated)
            self.assertEqual(planned, same)
            for task in planned:
                with self.subTest(index=task['index']):
                    strata = task['dotcode_strata']
                    self.assertEqual({key: strata[key] for key in coverage(task['index'])}, coverage(task['index']))
                    ref = test_support.read_json(task['dataset'] / task['entry']['reference'])
                    self.assertEqual((strata['rows'], strata['columns']), tuple(
                        ref['objects'][0]['dotcode_info'][key] for key in ('rows', 'columns')))
                    self.assertEqual(strata['category'], task['entry']['category'])

            for mask, budget in ((0x10000, 500), (0x1ffff, 500), (0x1ffff, 1000)):
                task = planned[0]
                ref = test_support.read_json(task['dataset'] / task['entry']['reference'])
                result = {'barcodes': [dotcode_record(ref['objects'][0])], 'elapsed_ms': budget,
                          'outer_elapsed_ms': budget, 'complete': True, 'stop_reason': 'complete',
                          'request_options': {'protocol_version': 6, 'options_contract': 2, 'budget_ms': budget,
                                              'max_regions': 32, 'symbology_mask': mask}}
                status, error, grade = quality._grade_ordinary(task, ref, result, budget_ms=budget)
                self.assertEqual((status, error), ('success', None))
                row = {**row_for(task, status), 'result': result, 'grade': grade,
                       'normalized_sha256': ref['image']['normalized_sha256']}
                path = root / f'outcomes-{mask}-{budget}.jsonl'
                with DurableRows(path) as journal:
                    outcomes = quality.Outcomes(planned, journal, QuietProgress())
                    outcomes.record(row)
                    for remaining in planned[1:]:
                        outcomes.record({**row_for(remaining, 'not_run'), 'error': 'aborted'})
                    outcomes.require_coverage()
                checksum = test_support.file_hash(path)
                expected = outcomes.summary()['DOTCODE']['by_stratum']
                self.assertEqual(quality.replay_dotcode(path, checksum, planned, mask, budget_ms=budget), expected)
                with self.assertRaisesRegex(ValueError, 'changed DotCode replay request'):
                    quality.replay_dotcode(path, checksum, planned, mask, budget_ms=1500-budget)
                for strata in expected.values():
                    self.assertEqual(sum(item['scheduled'] for item in strata.values()), 3)
                    self.assertEqual(sum(item['successes'] for item in strata.values()), 1)
                with self.assertRaisesRegex(ValueError, 'changed DotCode replay request'):
                    quality.replay_dotcode(path, checksum, planned, 0xffff, budget_ms=budget)
                lines = path.read_bytes().splitlines(keepends=True)
                wrong = {**row, 'dotcode_strata': {**row['dotcode_strata'], 'rows': row['dotcode_strata']['rows'] + 2}}
                path.write_bytes(test_support.canonical(wrong) + b''.join(lines[1:]))
                with self.assertRaisesRegex(ValueError, 'substituted DotCode replay ordinal'):
                    quality.replay_dotcode(path, test_support.file_hash(path), planned, mask, budget_ms=budget)


if __name__ == '__main__':
    unittest.main()
