# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent grading replay/tamper boundaries, without inference or campaigns."""
import base64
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

import decoding_qualification as qualification
import generated_decoding_quality as quality
import generated_special_cases as specials
from test_generated_decoding_quality_contract import linear_record, linear_truth


from test_generated_special_cases import special_fixture, special_result


class GeneratedReplayAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / 'run'
        self.output.mkdir()
        self.auth = {'target_scope': 'rust', 'cohort_id': 'a' * 64,
                     'source_cohort_id': 'b' * 64, 'commands': {'rust': ['/owned/consumer']},
                     'build_proof': {'path': str(self.root / 'build.json')},
                     'qualification_policy': quality.policy_identity()}
        self.cases = [{'symbology': 'EAN_8', 'index': i, 'expected': '12345670',
                       'truth': linear_truth(), 'image_id': f'EAN_8/{i}.png',
                       'dataset': str(self.root / 'dataset'), 'filename': f'{i}.png',
                       'width': 100, 'height': 100, 'source_sha512': 'c' * 128,
                       'normalized_sha256': 'd' * 64, 'entry': {'index': i}}
                      for i in range(200)]
        dataset = self.root / 'dataset'
        dataset.mkdir()
        (dataset / 'manifest.json').write_text(json.dumps(self.cases))
        digest = hashlib.sha256((dataset / 'manifest.json').read_bytes()).hexdigest()
        self.datasets = {'EAN_8': {'path': str(dataset), 'manifest_sha256': digest}}
        source = b'owned independent source fixture\n'
        facts = {'sha256': hashlib.sha256(source).hexdigest(), 'bytes': len(source)}
        self.auth['sources'] = {'owned.rs': facts, 'tools/generated_special_cases.py': facts}
        snapshot = self.output / 'source-snapshot.json'
        snapshot.write_text(json.dumps({'schema_version': 2, 'models': {},
            'hash_only_nonexecution': {}, 'files': {
                name: {**facts, 'encoding': 'base64',
                       'content': base64.b64encode(source).decode('ascii')}
                for name in self.auth['sources']}}))
        self.source_snapshot = {'path': str(snapshot.resolve()),
                                'sha256': hashlib.sha256(snapshot.read_bytes()).hexdigest()}
        self.metadata = qualification.file_metadata({str(dataset / 'manifest.json'): {'sha256': digest}})
        self.rows = [quality._outcome(case, {'barcodes': [linear_record()],
                     'elapsed_ms': 500., 'outer_elapsed_ms': 500.,
                     'complete': False, 'stop_reason': 'region_limit'}) for case in self.cases]
        self.initial = {'kind': 'generated-decoding-quality', 'backend': 'rust',
                        'qualification_policy': quality.policy_identity(),
                        'selected_types': ['EAN_8'], 'count': 200, 'seed': 0,
                        'profile': quality.QUALITY_PROFILE, 'budget_ms': 500, 'max_regions': 32,
                        'workers': 2, 'initialization_timeout_seconds': 60,
                        'transfer_watchdog_seconds': 5, 'started_at': '2026-01-01T00:00:00+00:00',
                        'cohort_id': self.auth['cohort_id'], 'qualification': self.auth,
                        'source_snapshot': self.source_snapshot,
                        'before': {'qualification': self.auth}}
        self.report = {**deepcopy(self.initial), 'after': {'qualification': self.auth},
                       'complete': True, 'passed': True, 'exit_code': 0, 'identity_stable': True,
                       'errors': [], 'output_dir': str(self.output),
                       'finished_at': '2026-01-01T00:01:00+00:00',
                       'datasets': self.datasets, 'input_metadata_before': self.metadata,
                       'input_metadata_after': self.metadata, 'scheduled': 200, 'completed': 200,
                       'process_cleanup': [{'shutdown_acknowledged': True, 'shutdown_error': None,
                                            'exitcode': 0, 'reaped': True, 'ready': True,
                                            'pid': pid, 'initialization_started': 1.,
                                            'ready_monotonic': 2., 'initialization_seconds': 1.}
                                           for pid in (1001, 1002)]}
        # Replace authenticated source/input boundaries, not grading or replay.
        # Retained rows use real journal, summary and immutable attempts.
        for active in (patch.object(qualification, 'ROOT', self.root),
                       patch.object(quality, '_cases', side_effect=lambda path, kind, count: deepcopy(self.cases)),
                       patch.object(quality, '_execution_snapshot', side_effect=lambda *args: {}),
                       patch.object(quality, '_input_metadata', return_value=self.metadata)):
            active.start()
            self.addCleanup(active.stop)
        # General random replay tests isolate the separately exercised corpus
        # boundary; the special replay regressions below retain its real journal.
        active = patch.object(specials, 'authenticate_special_cases',
                              side_effect=lambda summary, **kwargs: deepcopy(summary))
        self.special_authenticator = active.start()
        self.addCleanup(active.stop)
        self.special_authentication_patch = active
        self.report['attempt'] = qualification.register_attempt(
            self.auth, quality.attempt_phase(('EAN_8',)), 'rust', self.output)
        for name, value in (('identity.json', self.initial), ('inputs.json', self.datasets),
                            ('input-metadata.json', self.metadata)):
            (self.output / name).write_text(json.dumps(value))
        self.publish()

    def publish(self, *, recompute_summary=True):
        special_inputs = {'marker': 'predetermined-special-cases-v1',
                          'selected_types': list(self.report['selected_types']), 'datasets': []}
        self.initial['special_case_inputs'] = deepcopy(special_inputs)
        self.report['special_case_inputs'] = deepcopy(special_inputs)
        self.report.setdefault('special_cases', {
            **deepcopy(special_inputs), 'errors': [], 'complete': True, 'passed': True})
        self.report['special_cases']['selected_types'] = list(self.report['selected_types'])
        (self.output / 'identity.json').write_text(json.dumps(self.initial))
        journal = self.output / 'outcomes.jsonl'
        journal.write_text(''.join(json.dumps(row, allow_nan=False) + '\n' for row in self.rows))
        self.report['outcomes_sha256'] = hashlib.sha256(journal.read_bytes()).hexdigest()
        if recompute_summary:
            self.report['per_type'] = quality._summarize(
                self.rows, tuple(self.report['selected_types']), self.report['count'], self.output)
            from collections import Counter
            self.report['statuses'] = dict(Counter(row['status'] for row in self.rows))
        (self.output / 'summary.json').write_text(json.dumps(self.report, allow_nan=False))

    def replay(self):
        return qualification.authenticate_generated_report(
            self.output / 'summary.json', self.auth, not_after='2026-01-02T00:00:00+00:00')

    def test_real_grader_and_independent_replay_accept_identical_owned_observations(self):
        self.assertEqual(self.replay()['selected_types'], ['EAN_8'])
        self.assertEqual(self.report['per_type']['EAN_8']['successes'], 200)
        self.assertEqual(self.report['per_type']['EAN_8']['required_successes'], 180)

    def test_completed_failed_quality_can_be_audited_but_not_qualified(self):
        for row in self.rows[:21]:
            row.update(quality._outcome(row, dict(row, barcodes=[linear_record('wrong')])))
        self.report.update(passed=False, exit_code=1)
        self.publish()
        with self.assertRaisesRegex(ValueError, 'failed, incomplete'):
            self.replay()
        identity = qualification.authenticate_generated_report(
            self.output / 'summary.json', self.auth, require_pass=False,
            not_after='2026-01-02T00:00:00+00:00')
        self.assertEqual(identity['selected_types'], ['EAN_8'])
        self.assertEqual(self.report['per_type']['EAN_8']['successes'], 179)
        self.report.update(passed=True, exit_code=0)
        self.publish()
        with self.assertRaisesRegex(ValueError, 'pass flag differs'):
            qualification.authenticate_generated_report(
                self.output / 'summary.json', self.auth, require_pass=False,
                not_after='2026-01-02T00:00:00+00:00')

    def test_matrix_replay_preserves_counted_binary_and_control_text(self):
        from test_generated_datamatrix_quality import dm_record, truth
        quad = [0., 0., 100., 0., 100., 100., 0., 100.]
        qr_text = ' \x00\x1d\nexact '
        qr = {'text': qr_text, 'symbology': 'QR_CODE', 'corners': quad,
              'left': 0, 'top': 0, 'right': 100, 'bottom': 100,
              'votes': 1, 'scanlines': 0, 'fit_error': 0.,
              'qr_info': {'version': 1, 'error_correction': 'M', 'mask': 2,
                          'corrected_codewords': 0, 'fnc1': 0, 'application_indicator': -1,
                          'sequence_index': -1, 'sequence_count': 0, 'sequence_parity': -1}}
        binary = b'\x00\xff\x80\x1d  '
        for kind, reference, record, expected in (
                ('QR_CODE', {'symbology': 'QR_CODE', 'value': qr_text, 'corners': quad}, qr, qr_text),
                ('DATA_MATRIX', truth(binary), dm_record(binary), list(binary))):
            self.cases = [dict(self.cases[0], symbology=kind, index=i,
                              image_id=f'{kind}/{i}.png', filename=f'{i}.png',
                              expected=expected, truth=reference, entry={'index': i})
                          for i in range(1000)]
            self.rows = [quality._outcome(case, {'barcodes': [deepcopy(record)],
                'elapsed_ms': 500., 'outer_elapsed_ms': 500., 'complete': True,
                'stop_reason': 'complete'}) for case in self.cases]
            dataset = self.root / 'dataset'
            (dataset / 'manifest.json').write_text(json.dumps(self.cases))
            digest = hashlib.sha256((dataset / 'manifest.json').read_bytes()).hexdigest()
            self.datasets.clear()
            self.datasets[kind] = {'path': str(dataset), 'manifest_sha256': digest}
            self.metadata.clear()
            self.metadata.update(qualification.file_metadata({
                str(dataset / 'manifest.json'): {'sha256': digest}}))
            fields = {'selected_types': [kind], 'count': 1000,
                      'profile': quality.QR_QUALITY_PROFILE if kind == 'QR_CODE' else quality.DM_QUALITY_PROFILE}
            self.initial.update(fields)
            self.report.update(fields, scheduled=1000, completed=1000)
            self.report['attempt'] = qualification.register_attempt(
                self.auth, quality.attempt_phase((kind,)), 'rust', self.output)
            for name, value in (('identity.json', self.initial), ('inputs.json', self.datasets),
                                ('input-metadata.json', self.metadata)):
                (self.output / name).write_text(json.dumps(value))
            self.publish()
            self.assertEqual(self.replay()['selected_types'], [kind])
            self.assertEqual(self.report['per_type'][kind]['required_successes'], 900)

    def test_browser_replay_binds_received_pixels_mode_runtime_and_retains_transport(self):
        self.auth.update(target_scope='wasm', commands={'wasm': ['/owned/browser']},
                         runtime={'browser': {'engine': 'chromium'}})
        fields = {'backend': 'wasm', 'qualification': self.auth,
                  'before': {'qualification': self.auth}}
        self.initial.update(fields)
        self.report.update(fields, after={'qualification': self.auth})
        self.report['attempt'] = qualification.register_attempt(
            self.auth, quality.attempt_phase(('EAN_8',)), 'wasm', self.output)
        lifecycle = {'node_pid': 3001, 'browser_pid': 3002, 'owned_pids': [3001, 3002],
                     'engine': 'chromium', 'execution': 'serial'}
        transport = {name: 900. for name in ('queueMs', 'requestMs', 'responseMs', 'totalMs',
            'page_input_ms', 'page_round_trip_ms', 'node_input_ms', 'node_request_ms')}
        self.rows = [quality._outcome(case, dict(row, browser_lifecycle=deepcopy(lifecycle),
                     browser_pixel_sha256=case['normalized_sha256'],
                     browser_transport=deepcopy(transport))) for case, row in zip(self.cases, self.rows)]
        (self.output / 'identity.json').write_text(json.dumps(self.initial))
        self.publish()
        self.assertEqual(self.replay()['backend'], 'wasm')
        self.assertEqual(self.rows[0]['browser_transport'], transport)
        self.assertTrue(self.rows[0]['success'])
        original = deepcopy(self.rows)
        for mutate in (
                lambda row: row.update(browser_pixel_sha256='0' * 64),
                lambda row: row['browser_lifecycle'].update(execution='threads'),
                lambda row: row['browser_lifecycle'].update(engine='firefox'),
                lambda row: row['browser_lifecycle'].update(node_pid=True),
                lambda row: row['browser_transport'].pop('node_request_ms')):
            self.rows = deepcopy(original)
            mutate(self.rows[0])
            self.publish()
            with self.assertRaises(ValueError):
                self.replay()

    def test_rehashed_truth_geometry_clocks_types_and_false_success_cannot_qualify(self):
        original = deepcopy(self.rows)
        mutations = (
            lambda row: row['truth'].update(value='forged'),
            lambda row: row['truth'].update(corners=[50., 0., 150., 0., 150., 100., 50., 100.]),
            lambda row: row.update(expected='forged'),
            lambda row: row.update(source_sha512='0' * 128),
            lambda row: row['barcodes'][0].update(corners=[50., 0., 150., 0., 150., 100., 50., 100.]),
            lambda row: row['barcodes'][0].update(symbology='EAN_13'),
            lambda row: row['barcodes'][0].update(text='wrong'),
            lambda row: row.update(elapsed_ms=500.000001),
            lambda row: row.update(outer_elapsed_ms=500.000001),
            lambda row: row.update(outer_elapsed_ms=None),
            lambda row: row.update(stop_reason='deadline'),
            lambda row: row.update(success=False),
            lambda row: row.update(status='no_decode'),
            lambda row: row.update(payload_success=False),
            lambda row: row.update(geometry_success=False),
            lambda row: row['matches'][0].update(polygon_iou=.1))
        for mutate in mutations:
            self.rows = deepcopy(original)
            mutate(self.rows[0])
            self.publish()
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                self.replay()

    def test_rehashed_failed_rows_and_green_summary_are_not_accepted(self):
        for row in self.rows[:21]:
            row.update(quality._outcome(row, dict(row, barcodes=[linear_record('wrong')])))
        self.publish()
        self.report['per_type']['EAN_8'].update(successes=200, passed=True)
        self.publish(recompute_summary=False)
        with self.assertRaisesRegex(ValueError, 'retained outcomes do not qualify'):
            self.replay()

    def test_altered_policy_target_scope_summary_starting_identity_and_lifecycle_fail(self):
        original = deepcopy(self.report)
        mutations = (
            lambda report: report.update(qualification_policy={'name': 'historical-generated-v1'}),
            lambda report: report.update(backend='java'),
            lambda report: report.update(selected_types=['CODE_128']),
            lambda report: report.update(count=1000),
            lambda report: report.update(cohort_id='0' * 64),
            lambda report: report['per_type']['EAN_8'].update(successes=199),
            lambda report: report.update(complete=False),
            lambda report: report['process_cleanup'][0].update(reaped=False),
            lambda report: report['process_cleanup'][0].update(shutdown_acknowledged=False),
            lambda report: report['process_cleanup'][0].update(exitcode=9),
            lambda report: report['process_cleanup'][0].update(ready=False),
            lambda report: report['process_cleanup'][0].update(pid=1002),
            lambda report: report['process_cleanup'][0].update(initialization_seconds=61.),
            lambda report: report['before'].update(native={'execution_identity': 'forged'}))
        for mutate in mutations:
            self.report = deepcopy(original)
            mutate(self.report)
            self.publish(recompute_summary=False)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                self.replay()
        self.report = original
        self.publish()
        (self.output / 'identity.json').write_text(json.dumps(dict(self.initial, budget_ms=1000)))
        with self.assertRaisesRegex(ValueError, 'starting identity'):
            self.replay()

    def test_attempt_ledger_tamper_and_duplicate_schedule_fail(self):
        ledger = qualification.attempt_path(self.auth, quality.attempt_phase(('EAN_8',)), 'rust')
        original = ledger.read_bytes()
        altered = json.loads(original)
        altered['output_dir'] = '/different/favorable-retry'
        ledger.write_text(json.dumps(altered))
        with self.assertRaisesRegex(ValueError, 'attempt ledger'):
            self.replay()
        ledger.write_bytes(original)
        self.rows[-1] = deepcopy(self.rows[0])
        self.publish()
        with self.assertRaisesRegex(ValueError, 'missing/duplicate'):
            self.replay()

    def test_rehashed_source_snapshot_bytes_and_membership_cannot_be_forged(self):
        snapshot = self.output / 'source-snapshot.json'
        original = snapshot.read_bytes()
        for mutate in (
                lambda doc: doc['files'].update(extra=deepcopy(doc['files']['owned.rs'])),
                lambda doc: doc['files']['owned.rs'].update(content=base64.b64encode(b'changed').decode('ascii'))):
            document = json.loads(original)
            mutate(document)
            snapshot.write_text(json.dumps(document))
            pointer = {'path': str(snapshot.resolve()),
                       'sha256': hashlib.sha256(snapshot.read_bytes()).hexdigest()}
            self.report['source_snapshot'] = pointer
            self.initial['source_snapshot'] = pointer
            (self.output / 'identity.json').write_text(json.dumps(self.initial))
            self.publish()
            with self.assertRaisesRegex(ValueError, 'source snapshot'):
                self.replay()

    def test_historical_policy_and_rebuilt_same_source_do_not_bypass_attempt_exclusivity(self):
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            qualification.register_attempt(dict(self.auth, cohort_id='e' * 64),
                quality.attempt_phase(('EAN_8',)), 'rust', self.root / 'retry')
        with self.assertRaisesRegex(ValueError, 'current qualification policy'):
            qualification.register_attempt(dict(self.auth, qualification_policy={}),
                'different-phase', 'rust', self.root / 'old-policy')


class Pdf417SparseReplayTests(unittest.TestCase):
    """Retain real journals/ledgers; mock only frozen corpus/execution boundaries."""
    def setUp(self):
        from test_generated_datamatrix_quality import dm_record, truth
        self.fixture = GeneratedReplayAuthenticationTests('runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        fixture = self.fixture
        payload = b'\x00\xff\x80\x1d  '
        parents = [dict(fixture.cases[0], symbology='DATA_MATRIX', index=i,
                        image_id=f'DATA_MATRIX/{i:06d}.png', filename=f'{i:06d}.png',
                        expected=list(payload), truth=truth(payload), entry={'index': i})
                   for i in range(1000)]
        self.indices = list(range(0, 1000, 5))
        fixture.cases = [parents[i] for i in self.indices]
        self.schedule = [{key: case[key] for key in ('symbology', 'index', 'image_id')}
                         for case in fixture.cases]
        self.frozen = {'path': str(fixture.root / 'fixed-inputs.json'),
                       'sha256': 'f' * 64, 'schedule': deepcopy(self.schedule)}
        facts = next(iter(fixture.datasets.values()))
        fixture.datasets.clear()
        fixture.datasets['DATA_MATRIX'] = {**facts, 'parent_count': 1000,
            'measurement_count': 200, 'selected_indices': self.indices}
        fixture.auth.update(qualification_policy=quality.policy_identity(quality.PDF417_POLICY),
                            fixed_inputs=deepcopy(self.frozen))
        fixture.rows = [quality._outcome(case, {'barcodes': [dm_record(payload)],
            'elapsed_ms': 500., 'outer_elapsed_ms': 500., 'complete': True,
            'stop_reason': 'complete'}) for case in fixture.cases]
        fixture.source_snapshot['fixed_inputs'] = deepcopy(self.frozen)
        common = {'qualification_policy': fixture.auth['qualification_policy'],
                  'qualification': fixture.auth, 'profile': None, 'selected_types': ['DATA_MATRIX'],
                  'fixed_inputs': deepcopy(self.frozen), 'schedule': deepcopy(self.schedule),
                  'source_snapshot': fixture.source_snapshot, 'before': {'qualification': fixture.auth}}
        fixture.initial.update(deepcopy(common))
        fixture.report.update(deepcopy(common), after={'qualification': fixture.auth})
        fixture.report['attempt'] = qualification.register_attempt(
            fixture.auth, quality.attempt_phase(('DATA_MATRIX',), quality.PDF417_POLICY),
            'rust', fixture.output)
        for active in (
                patch.object(quality, '_cases', return_value=parents),
                patch.object(quality, 'fixed_input_identity',
                             return_value=(deepcopy(self.frozen), {})),
                patch.object(quality, 'fixed_datasets', return_value=deepcopy(fixture.datasets))):
            active.start()
            self.addCleanup(active.stop)
        self.publish()

    def publish(self):
        fixture = self.fixture
        if 'tools/generated_special_cases.py' in fixture.auth['sources']:
            for document in (fixture.initial, fixture.report):
                document['special_case_inputs']['selected_types'] = ['DATA_MATRIX']
            fixture.report['special_cases']['selected_types'] = ['DATA_MATRIX']
        from collections import Counter
        fixture = self.fixture
        journal = fixture.output / 'outcomes.jsonl'
        journal.write_text(''.join(json.dumps(row) + '\n' for row in fixture.rows))
        fixture.report['outcomes_sha256'] = hashlib.sha256(journal.read_bytes()).hexdigest()
        fixture.report['per_type'] = quality._summarize(
            fixture.rows, ('DATA_MATRIX',), 200, fixture.output, schedule=self.schedule)
        fixture.report['statuses'] = dict(Counter(row['status'] for row in fixture.rows))
        for name, value in (('identity.json', fixture.initial), ('inputs.json', fixture.datasets),
                            ('input-metadata.json', fixture.metadata), ('summary.json', fixture.report)):
            (fixture.output / name).write_text(json.dumps(value))

    def replay(self, **options):
        return qualification.authenticate_generated_report(
            self.fixture.output / 'summary.json', self.fixture.auth,
            not_after='2026-01-02T00:00:00+00:00', **options)

    def install_special_evidence(self, *, missed=False):
        fixture = self.fixture
        fixture.special_authentication_patch.stop()
        bundle = special_fixture(fixture.output)
        source_dataset, source_cases = deepcopy(bundle['datasets'][0]), deepcopy(bundle['cases'])
        active = patch.object(specials, '_dataset',
                              side_effect=lambda *args, **kwargs: (deepcopy(source_dataset), deepcopy(source_cases)))
        active.start()
        self.addCleanup(active.stop)
        result = special_result()
        if missed:
            result['barcodes'] = []
        # Use actual Session ownership orchestration, checks, durable journal and
        # replay; only the executable and source/image owners are substituted.
        class Session:
            def __init__(self, *args, **kwargs):
                pass
            def scan(self, *args, **kwargs):
                return deepcopy(result)
            def close(self):
                pass
        with patch('consumers.Session', Session):
            summary = specials.execute_special_cases(
                bundle, [{'target': 'rust', 'backend': 'rust', 'command': ['/owned/consumer']}])
        inputs = {key: deepcopy(bundle[key]) for key in ('marker', 'selected_types', 'datasets')}
        fixture.initial['special_case_inputs'] = inputs
        fixture.report.update(special_case_inputs=deepcopy(inputs), special_cases=summary,
                              passed=not missed, exit_code=1 if missed else 0)
        self.publish()
        return bundle

    def test_special_decode_miss_fails_complete_green_random_replay(self):
        self.install_special_evidence(missed=True)
        self.assertEqual(self.fixture.report['per_type']['DATA_MATRIX']['successes'], 200)
        self.assertTrue(self.fixture.report['per_type']['DATA_MATRIX']['passed'])
        self.assertTrue(self.fixture.report['special_cases']['complete'])
        self.assertEqual(self.replay(require_pass=False)['selected_types'], ['DATA_MATRIX'])
        with self.assertRaises(ValueError):
            self.replay()
        self.fixture.report.update(passed=True, exit_code=0)
        self.publish()
        with self.assertRaisesRegex(ValueError, 'pass flag differs'):
            self.replay(require_pass=False)

    def test_special_replay_rejects_rehashed_missing_duplicate_and_false_green_rows(self):
        self.install_special_evidence()
        self.assertEqual(self.replay()['selected_types'], ['DATA_MATRIX'])
        journal = self.fixture.output / 'special-cases/outcomes.jsonl'
        original = journal.read_bytes()
        summary = deepcopy(self.fixture.report['special_cases'])
        row = json.loads(original)
        missed = deepcopy(row)
        missed['result']['barcodes'] = []
        changed_input = deepcopy(row)
        changed_input['input']['raw_sha256'] = '0' * 64
        changed_truth = deepcopy(row)
        changed_truth['result']['barcodes'][0]['text'] = 'forged'
        for rows in ([], [row, deepcopy(row)], [missed], [changed_input], [changed_truth]):
            journal.write_text(''.join(json.dumps(value) + '\n' for value in rows))
            self.fixture.report['special_cases'] = dict(summary,
                outcomes_sha256=hashlib.sha256(journal.read_bytes()).hexdigest())
            self.publish()
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.replay(require_pass=False)

    def test_current_special_inventory_cannot_downgrade_to_retained_random_only(self):
        self.install_special_evidence()
        summary = deepcopy(self.fixture.report['special_cases'])
        self.fixture.report['special_cases'].pop('marker')
        self.publish()
        with self.assertRaisesRegex(ValueError, 'special result marker'):
            self.replay(require_pass=False)
        self.fixture.report['special_cases'] = summary
        for document in (self.fixture.initial, self.fixture.report):
            document.pop('special_case_inputs')
        self.fixture.report.pop('special_cases')
        # Write directly: fixture publication intentionally normalizes its scope.
        for name, value in (('identity.json', self.fixture.initial),
                            ('summary.json', self.fixture.report)):
            (self.fixture.output / name).write_text(json.dumps(value))
        for retained in (False, True):
            with self.subTest(retained=retained), self.assertRaisesRegex(ValueError, 'special-case inventory'):
                self.replay(retained_baseline=retained, require_pass=False)

    def test_sparse_binary_replay_uses_authenticated_policy_not_legacy_matrix1000(self):
        self.assertEqual(self.replay()['qualification_policy'], quality.policy_identity(quality.PDF417_POLICY))
        self.assertEqual(self.fixture.report['per_type']['DATA_MATRIX']['required_successes'], 180)
        self.assertEqual([row['index'] for row in self.fixture.rows], self.indices)

    def test_rehashed_renumbered_duplicate_removed_and_identity_forged_rows_fail(self):
        original = deepcopy(self.fixture.rows)
        for mutation in (
                lambda rows: rows.pop(),
                lambda rows: rows.__setitem__(-1, deepcopy(rows[0])),
                lambda rows: rows[1].update(index=1),
                lambda rows: rows[0].update(image_id='forged')):
            self.fixture.rows = deepcopy(original)
            mutation(self.fixture.rows)
            self.publish()
            with self.assertRaises(ValueError):
                self.replay()

    def test_inventory_and_selected_schedule_bind_summary_snapshot_and_attempt(self):
        original = deepcopy(self.fixture.report)
        for mutate in (
                lambda doc: doc['fixed_inputs'].update(sha256='0' * 64),
                lambda doc: doc['fixed_inputs'].update(path='/different/fixed-inputs.json'),
                lambda doc: doc['schedule'][0].update(index=999),
                lambda doc: doc['source_snapshot']['fixed_inputs'].update(sha256='0' * 64),
                lambda doc: doc['attempt']['fixed_inputs'].update(sha256='0' * 64)):
            self.fixture.report = deepcopy(original)
            mutate(self.fixture.report)
            self.publish()
            with self.assertRaises(ValueError):
                self.replay()

    def test_sparse_replay_rejects_changed_selection_clocks_and_invalid_owner_lifecycle(self):
        original_report, original_rows = deepcopy(self.fixture.report), deepcopy(self.fixture.rows)
        for mutate in (
                lambda report: report['process_cleanup'][0].update(exitcode=1),
                lambda report: report['process_cleanup'][0].update(reaped=False),
                lambda report: report['process_cleanup'][0].update(shutdown_acknowledged=False),
                lambda report: report['datasets']['DATA_MATRIX']['selected_indices'].__setitem__(0, 1)):
            self.fixture.report = deepcopy(original_report)
            mutate(self.fixture.report)
            self.publish()
            with self.assertRaises(ValueError):
                self.replay()
        for field in ('elapsed_ms', 'outer_elapsed_ms'):
            self.fixture.report = deepcopy(original_report)
            self.fixture.rows = deepcopy(original_rows)
            self.fixture.rows[0][field] = 500.000001
            self.publish()
            with self.assertRaises(ValueError):
                self.replay()

    def test_retained_baseline_replay_never_calls_live_build_authentication(self):
        fixture = self.fixture
        # This fixture explicitly authenticates pre-feature source membership.
        fixture.auth['sources'].pop('tools/generated_special_cases.py')
        fixture.initial.pop('special_case_inputs')
        fixture.report.pop('special_case_inputs')
        fixture.report.pop('special_cases')
        snapshot_path = fixture.output / 'source-snapshot.json'
        document = json.loads(snapshot_path.read_text())
        document['files'].pop('tools/generated_special_cases.py')
        source_names = ('tools/generated_decoding_quality.py', 'tools/evaluate.py',
                        'tools/raw_protocol.py', 'tools/verify_synthetic_testdata.py')
        for name in source_names:
            data = (name + ' retained evaluator\n').encode()
            facts = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
            fixture.auth['sources'][name] = facts
            document['files'][name] = {**facts, 'encoding': 'base64',
                                      'content': base64.b64encode(data).decode()}
        snapshot_path.write_text(json.dumps(document))
        fixture.source_snapshot['sha256'] = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()
        fixture.auth['proof'] = {'target': 'rust', 'artifacts': {'rust_consumer': 'barry-consumer'}}
        proof_path = Path(fixture.auth['build_proof']['path']).resolve()
        retained = {'native': {**fixture.auth['proof'], 'build_proof': str(proof_path),
                              'artifacts': {'rust_consumer': str(proof_path.parent / 'products/barry-consumer')}},
                    'sources': {name: fixture.auth['sources'][name]['sha256'] for name in source_names},
                    'qualification': fixture.auth}
        fixture.initial.update(qualification=fixture.auth, before=retained,
                               source_snapshot=fixture.source_snapshot)
        fixture.report.update(qualification=fixture.auth, before=retained, after=retained,
                              source_snapshot=fixture.source_snapshot)
        self.publish()
        with patch.object(quality, '_execution_snapshot', side_effect=AssertionError('no fresh scan authorization')):
            self.assertEqual(self.replay(retained_baseline=True)['selected_types'], ['DATA_MATRIX'])
            fixture.report['before']['native']['target'] = 'forged'
            self.publish()
            with self.assertRaises(ValueError):
                self.replay(retained_baseline=True)


if __name__ == '__main__':
    unittest.main()
