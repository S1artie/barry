# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
from html.parser import HTMLParser
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from report_command_fixtures import ReportCommandFixtures
from report_generated_fixtures import GeneratedReportFixtures
from report_standalone_fixtures import StandaloneReportTestsMixin
from test_report import write_report


HOSTILE = '</script><img src=x onerror=alert(1)>'


def functional_fixture():
    fixture = 'setUpClass (test_sample.Broken)'
    cases = [
        {'id': 'test_sample.Checks.test_match', 'status': 'subtest_failure', 'elapsed_ms': 13,
         'subtests': [{'id': 'test_sample.Checks.test_match (control="sample")', 'status': 'subtest_failure',
                       'reason': f'Traceback (most recent call last):\n  {"path/" * 1900}\nAssertionError: {HOSTILE}'}]},
        {'id': 'test_sample.Checks.test_pass', 'status': 'passed', 'elapsed_ms': 1},
        {'id': 'test_sample.Checks.test_skip', 'status': 'skipped', 'reason': 'optional', 'elapsed_ms': 0.1},
        {'id': 'test_sample.Broken.test_alpha', 'status': 'blocked', 'fixture': fixture},
        {'id': 'test_sample.Broken.test_beta', 'status': 'blocked', 'fixture': fixture},
    ]
    child = dict(key='isolated', argv=['python3', 'worker.py'], elapsed_ms=31, state='completed',
                 returncode=1, verdict=1, cases=cases,
                 fixtures=[dict(id=fixture, status='error', reason='RuntimeError: missing fixture input')])
    python = dict(phase='python', argv=['python3', 'phase.py'], returncode=1, elapsed_ms=219,
                  detail=dict(planned=[dict(key='isolated', members=[row['id'] for row in cases])],
                              children=[child], returncode=1, discovery={'elapsed_ms': 104}))
    node = dict(phase='node', argv=['node', '--test'], returncode=0, elapsed_ms=288,
                detail=dict(planned=[dict(key='neutral', members=['tests/fixture.mjs'])],
                            returncode=0, children=[dict(key='neutral', verdict=0, state='completed',
                                                         returncode=0, counts={'tests': 7})]))
    return dict(schema_version=2, suite='unit', passed=False, commands=[python, node],
                timing=dict(elapsed_ms=620, steps=[dict(name='preflight', elapsed_ms=101)]))


def smoke_fixture(run, *, passed=False):
    smoke = run / 'generated-smoke'
    (smoke / 'special-cases').mkdir(parents=True)
    target, operation, family = 'wasm-threads', 'scan', 'DATA_MATRIX'
    case = 'dm-12x12-missing-fixed-diagonal'
    scope = dict(target=target, operation=operation)
    control = dict(control='dm-short.gray', check='exact', options={})
    statuses = ['success', 'success' if passed else 'failed']
    identity = dict(**scope, symbology=family, case_id=case)
    named_rows = [dict(identity, selection=selection, status=status, passed=status == 'success',
                       request_options={'symbology_mask': 1024})
                  for selection, status in zip(('default-all', 'single-family'), statuses, strict=True)]
    if not passed:
        named_rows[1]['error'] = 'AssertionError: wrong required special metadata: ' + HOSTILE
    with (smoke / 'special-cases/outcomes.jsonl').open('w', encoding='utf-8') as stream:
        for row in named_rows:
            stream.write(json.dumps(row) + '\n')
    description = 'Compare exact payload bytes with independently generated truth.'
    design = 'Remove two fixed modules outside the encoded data.'
    evidence = dict(
        passed=passed, outcomes=[dict(scope, **control, passed=True)],
        ordinary_plan=[dict(scope, cases=[control])],
        special_cases=dict(scheduled=2, completed=2, complete=True, passed=passed,
                           expected_calls=[[target, operation]]),
        presentation=dict(schema_version=1,
                          ordinary_groups={'exact': {'title': 'Exact decode', 'descriptions': {operation: description}}},
                          named_cases=[dict(symbology=family, case_id=case, title='Missing fixed diagonal',
                                            design=design, expectations={operation: 'Report zero corrected codewords.'})],
                          ordinary_details=[],
                          named_details=[] if passed else [dict(identity, selection='single-family',
                              mismatch={'assertion': 'Corrected codewords', 'expected': 0, 'observed': 1})]),
    )
    (smoke / 'results.json').write_text(json.dumps(evidence), encoding='utf-8')
    code = int(not passed)
    phases = [dict(phase=name, returncode=0, elapsed_ms=12) for name in ('rust', 'python')]
    phases.append(dict(phase='smoke', returncode=code, elapsed_ms=36))
    return dict(schema_version=2, suite='integration', commands=phases, passed=passed)


class _Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.text = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class OfflineReportTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run_dir = Path(temporary.name).resolve() / 'attempt'
        self.run_dir.mkdir()
        self.destination = self.run_dir.parent / 'test-results.html'

    def render(self, report, exit_code, *, selectors=('unit',), **overrides):
        args = dict(run=self.run_dir, report=report, exit_code=exit_code, selectors=selectors,
                    host='Standalone test host', engine=None, serial=False, rerun_argv=None, elapsed_ms=None)
        write_report(self.destination, **(args | overrides))
        return self.destination.read_text(encoding='utf-8')

    def test_functional_failures_have_literal_diagnostics_and_measured_leaf_clocks(self):
        argv = ['python3', 'tools/test.py', '--suite', 'unit', '--publication', "/path with spaces/it's here.json"]
        source = self.render(functional_fixture(), 1, rerun_argv=argv)
        page = _Page(source)
        self.assertIn('FAILED', page.text)
        self.assertIn('13 ms', ''.join(page.text))
        self.assertIn('3 tests', ''.join(page.text))
        self.assertIn('2 blocked methods', ''.join(page.text))
        self.assertIn('AssertionError: ' + HOSTILE, page.text)
        self.assertNotIn('img', {tag for tag, _ in page.tags})
        self.assertEqual(sum(tag == 'script' for tag, _ in page.tags), 1)
        self.assertIn('[excerpt truncated]', ''.join(page.text))
        self.assertEqual(page.text.count('RuntimeError: missing fixture input'), 2)  # excerpt plus brief, one article
        self.assertEqual(sum(tag == 'article' for tag, _ in page.tags), 2)
        self.assertIn('test_sample.Broken.test_alpha', page.text)
        self.assertIn('test_sample.Broken.test_beta', page.text)
        command = next(text for text in page.text if text.startswith('python3 tools/test.py'))
        self.assertEqual(shlex.split(command), argv)

    def test_zero_exit_with_missing_completion_stays_error_and_keeps_final_auth_error(self):
        report = functional_fixture()
        phase = report['commands'][0]
        phase['returncode'] = 0
        phase['detail']['returncode'] = 2
        phase['detail']['error'] = 'isolated: missing completion'
        child = phase['detail']['children'][0]
        child.update(state='error', verdict=2, returncode=0, cases=[], fixtures=[], error='missing completion')
        report.update(commands=[phase], error='ValueError: publication selection changed during test execution')
        source = self.render(report, 2)
        self.assertIn('ERROR / INCOMPLETE', source)
        self.assertIn('Actual process exit: 0', source)
        self.assertIn('Node</a><span class="badge not_run">NOT RUN', source)
        self.assertLess(source.index('missing completion'), source.index('publication selection changed'))
        self.assertNotIn('class="badge passed"', source)

    def test_node_duplicate_titles_use_file_identity_and_keep_tap_totals(self):
        report = functional_fixture()
        python, node = report['commands']
        python.update(returncode=0, detail={'planned': [], 'children': [], 'returncode': 0})
        failed, passed = 'tests/failing.test.mjs', 'tests/passing.test.mjs'
        node.update(returncode=1, detail={
            'returncode': 1, 'planned': [{'key': 'neutral', 'members': [failed, passed]}],
            'children': [dict(key='neutral', returncode=1, verdict=1, state='completed',
                              counts={'tests': 2}, cases=[
                                  dict(id='same title', file=failed, status='failed', reason='actual Node assertion'),
                                  dict(id='same title', file=passed, status='passed'),
                                  dict(id='file wrapper', file=failed, status='failed', wrapper=True),
                              ])],
        })
        source = self.render(report, 1)
        self.assertIn(f'Node › neutral › {failed} › same title', source)
        self.assertNotIn(f'Node › neutral › {passed} › same title', source)
        self.assertIn('actual Node assertion', source)
        self.assertIn('2 tests', source)
        self.assertNotIn('3 tests', source)

    def test_rust_panic_summary_uses_shard_not_case_wall_time(self):
        report = dict(suite='integration', commands=[dict(phase='rust', returncode=1, elapsed_ms=74, detail={
            'returncode': 1, 'planned': [{'key': 'default', 'members': ['fixture::broken']}],
            'children': [dict(key='default', returncode=101, verdict=1, state='completed',
                              elapsed_ms=56, cases=[dict(id='fixture::broken', status='failed', reason=(
                                  "thread 'fixture::broken' panicked at src/lib.rs:3:7:\nexpected rust panic\n"
                                  'note: run with `RUST_BACKTRACE=1` environment variable'))])],
        })])
        source = self.render(report, 1, selectors=('integration',))
        self.assertIn('Rust › default › fixture::broken', source)
        self.assertIn('<p>expected rust panic</p>', source)
        self.assertIn('1 test · 56 ms', source)
        self.assertIn('class="badge failed">FAILED</span> <span class="muted">Not recorded</span>', source)

    def test_log_only_is_bounded_even_when_decoding_invalid_utf8(self):
        (self.run_dir / 'runner.log').write_bytes(b'old line\n' + b'x' * 9000 + b'\x80\nfinal bootstrap error\n')
        source = self.render(None, 2, engine='podman', elapsed_ms=987,
                             rerun_argv=['python3', 'tools/build.py', '--podman', '--suite', 'unit'])
        self.assertIn('No native test results were produced', source)
        self.assertIn('987 ms', source)
        self.assertIn('\ufffd\nfinal bootstrap error', source)
        self.assertNotIn('old line', source)
        self.assertIn('Fresh build + same suite', source)

    def test_smoke_failure_promotes_the_comparison_and_links_the_case_design(self):
        source = self.render(smoke_fixture(self.run_dir), 1, selectors=('integration',), engine='podman',
                             rerun_argv=['python3', 'tools/build.py', '--podman', '--suite', 'integration'])
        page = _Page(source)
        article = source.split('<article', 1)[1].split('</article>', 1)[0]
        self.assertIn('Expected', article)
        self.assertIn('Observed', article)
        self.assertIn('<code>0</code>', article)
        self.assertIn('<code>1</code>', article)
        self.assertIn('single-family', article)
        self.assertIn('Remove two fixed modules outside the encoded data.', article)
        self.assertIn('Read case design and pass criteria', article)
        self.assertIn('Show check in evidence tree', article)
        self.assertIn('Evidence and rerun', article)
        self.assertIn('Use the suite rerun', article)
        self.assertIn('special-cases/outcomes.jsonl', article)
        self.assertNotIn('img', {tag for tag, _ in page.tags})
        self.assertIn(HOSTILE, ''.join(page.text))

    def test_legacy_command_level_success_does_not_invent_test_counts_or_clocks(self):
        report = dict(suite='generated', schema_version=1, passed=True,
                      commands=[dict(argv=['python3', '-m', 'unittest', 'test_sample'], returncode=0)])
        source = self.render(report, 0, selectors=('generated',))
        self.assertIn('PASSED', source)
        self.assertIn('Not recorded', source)
        self.assertIn('No runnable command recorded', source)
        self.assertNotIn('1 test', source)
        self.assertNotIn('Slowest measured steps', source)

    def test_exclusive_publication_does_not_replace_existing_view(self):
        self.destination.write_bytes(b'previous report')
        with self.assertRaises(FileExistsError):
            self.render(None, 2)
        self.assertEqual(self.destination.read_bytes(), b'previous report')

    def test_failed_publication_cleans_temporary_view_and_preserves_evidence(self):
        evidence = self.run_dir / 'results.json'
        evidence.write_bytes(b'{"passed":false}\n')
        with patch('test_report.os.link', side_effect=OSError('not published')):
            with self.assertRaisesRegex(OSError, 'not published'):
                self.render(functional_fixture(), 1)
        self.assertEqual(evidence.read_bytes(), b'{"passed":false}\n')
        self.assertEqual(list(self.destination.parent.iterdir()), [self.run_dir])


class GeneratedReportTests(GeneratedReportFixtures, unittest.TestCase):
    pass


class StandaloneReportTests(StandaloneReportTestsMixin, unittest.TestCase):
    pass


class ReportCommandTests(ReportCommandFixtures, unittest.TestCase):
    pass
