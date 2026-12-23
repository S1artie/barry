# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Standalone runner publication fixtures shared by the report tests."""
from contextlib import redirect_stderr, redirect_stdout
from html import unescape
import io
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import test as test_cli


_RUN_ID = '20261129T010203Z-0123456789ab'
_HOSTILE = '</script><img src=x onerror=alert(1)>'


class StandaloneReportTestsMixin:
    def _invoke_standalone(self, root, *argv, developer_method='test_pass'):
        inventory = {'suites': {'developer': [f'report_child.Example.{developer_method}']}}
        with (patch.object(test_cli, 'ROOT', root),
              patch.object(test_cli, 'new_run_id', return_value=_RUN_ID),
              patch.object(test_cli, 'suite_inventory', return_value=inventory),
              patch.object(sys, 'argv', ['test.py', *argv]),
              patch.object(sys, 'path', sys.path.copy()),
              redirect_stdout(io.StringIO()) as stdout,
              redirect_stderr(io.StringIO()) as stderr):
            try:
                code = test_cli.main()
            except SystemExit as error:
                code = error.code
        return code, stdout.getvalue(), stderr.getvalue()

    def _developer_fixture(self, root):
        tests = root / 'tests'
        tests.mkdir()
        (tests / 'report_child.py').write_text(
            'import sys\nimport unittest\n'
            'class Example(unittest.TestCase):\n'
            '    def test_pass(self):\n'
            '        self.assertEqual(4, 2 * 2)\n'
            '    def test_assertion(self):\n'
            '        print("fixture head", flush=True)\n'
            '        print("y" * 6000, file=sys.stderr, flush=True)\n'
            f'        self.fail({_HOSTILE!r})\n', encoding='utf-8')

    def test_standalone_developer_pass_and_failure_publish_native_verdict(self):
        for method, expected in (('test_pass', 0), ('test_assertion', 1)):
            with (self.subTest(method=method), tempfile.TemporaryDirectory() as directory,
                  patch.object(test_cli, '_python_prerequisites'),
                  patch.dict(os.environ, {'BARRY_NATIVE_LIB': 'never-serialize-this-secret'})):
                root = Path(directory).resolve()
                self._developer_fixture(root)
                publication = Path("a folder's products/selection.json")
                result, stdout, stderr = self._invoke_standalone(
                    root, '--suite', 'developer', '--publication', str(publication), developer_method=method)
                run = root / 'build/test-runs' / _RUN_ID
                native = json.loads((run / 'results.json').read_bytes())
                view = (run / 'test-results.html').read_text(encoding='utf-8')
                verdict = 'FAILED' if expected else 'PASSED'
                self.assertEqual(result, expected, stderr)
                self.assertEqual(stdout.splitlines()[-1], f'Tests: {verdict} (exit {expected}) | HTML: {run}/test-results.html')
                self.assertIn(f'(exit {expected})', view)
                self.assertEqual(native['passed'], not expected)
                command, = native['commands']
                self.assertEqual(command['returncode'], expected)
                self.assertEqual([step['name'] for step in native['timing']['steps']],
                                 ['Preflight', 'Developer subprocess'])
                self.assertGreaterEqual(command['elapsed_ms'], 0)
                self.assertGreaterEqual(native['timing']['elapsed_ms'], command['elapsed_ms'])
                self.assertNotIn('never-serialize-this-secret', view)
                rerun = self._rerun_tokens(view)
                self.assertEqual(Path(rerun[0]), Path(sys.executable).absolute())
                self.assertEqual(rerun[1], 'tools/test.py')
                self.assertEqual(rerun[rerun.index('--publication') + 1], str(publication.resolve()))
                self.assertNotIn('--run-id', rerun)
                if expected:
                    self.assertIn('y' * 6000, stdout)
                    excerpt = command['excerpt']
                    self.assertLessEqual(len(excerpt.encode()), 4096)
                    self.assertIn('fixture head', excerpt)
                    self.assertIn(_HOSTILE, excerpt)
                    self.assertIn('output truncated', excerpt)
                    self.assertIn('&lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;', view)
                    self.assertNotIn(_HOSTILE, view)
                else:
                    self.assertNotIn('excerpt', command)

    def _rerun_tokens(self, view):
        match = re.search(r'<section id="rerun">.*?<pre tabindex="0"><code>(.*?)</code>', view, re.S)
        self.assertIsNotNone(match)
        return shlex.split(unescape(match.group(1)))

    def test_standalone_preflight_error_publishes_without_a_native_result(self):
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(test_cli, '_python_prerequisites', side_effect=RuntimeError('test prerequisite missing'))):
            root = Path(directory).resolve()
            code, stdout, stderr = self._invoke_standalone(root, '--suite', 'all')
            run = root / 'build/test-runs' / _RUN_ID
            self.assertEqual(code, 2)
            self.assertIn('test prerequisite missing', stderr)
            self.assertFalse((run / 'results.json').exists())
            self.assertEqual(stdout.splitlines()[-1], f'Tests: ERROR / INCOMPLETE (exit 2) | HTML: {run}/test-results.html')
            view = (run / 'test-results.html').read_text(encoding='utf-8')
            self.assertIn('test prerequisite missing', view)
            self.assertIn('No native test results were produced', view)
            self.assertIn('NOT RUN', view)
            self.assertIn('Preflight', view)

    def test_standalone_rust_runs_only_the_unfiltered_serial_library_harness(self):
        import rust_build_proof

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'tools').symlink_to(Path(test_cli.__file__).resolve().parent, target_is_directory=True)
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            (bin_dir / 'rustc').touch()
            cargo = bin_dir / 'cargo'
            cargo.write_text(
                f'#!{sys.executable}\n'
                'import sys\n'
                'assert sys.argv[1:] == ["test", "--locked", "--offline", "-p", "barry", "--lib", "--", '
                '"--test-threads=1"], sys.argv\n'
                'print("running 2 tests\\ntest fixture::passes ... ok\\ntest fixture::ignored ... ignored")\n'
                'print("test result: ok. 1 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out")\n',
                encoding='utf-8')
            cargo.chmod(0o755)
            with patch.object(rust_build_proof, 'toolchain_dir', return_value=root):
                code, stdout, stderr = self._invoke_standalone(root, '--suite', 'rust')
            self.assertEqual(code, 0, stdout + stderr)
            run = root / 'build/test-runs' / _RUN_ID
            result = json.loads((run / 'results.json').read_bytes())
            command, = result['commands']
            self.assertEqual(command['phase'], 'rust')
            child, = command['detail']['children']
            self.assertEqual({row['id']: row['status'] for row in child['cases']},
                             {'fixture::passes': 'passed', 'fixture::ignored': 'ignored'})
            self.assertFalse((run / 'generated-smoke').exists())
            self.assertIsNone(result['publication'])
            view = (run / 'test-results.html').read_text(encoding='utf-8')
            self.assertIn('<title>Barry tests · PASSED</title>', view)
            self.assertNotIn('Generated smoke', view)

    def test_standalone_keeps_phase_error_and_final_authentication_error(self):
        import browser_runtime
        import generated_controls
        import generated_smoke
        import prepare_consumers
        import rust_build_proof

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            for name in ('cargo', 'rustc'):
                (bin_dir / name).touch()
            proofs = {target: root / f'{target}-proof.json' for target in test_cli.REQUIRED_PRODUCTS}
            selection = SimpleNamespace(identity={'sha256': 'fixture'}, proofs=proofs,
                                        products={'rust': {'rust_build_info': {'scope': 'desktop'}}})
            prepared = {'rust': {'product_artifacts': {'c_shared': str(root / 'libfixture.so')}}}
            with (patch.object(test_cli, '_python_prerequisites'),
                  patch.object(browser_runtime, 'resolve_node', return_value=bin_dir / 'node'),
                  patch.object(generated_controls, 'generated_preflight'),
                  patch.object(generated_smoke, 'prepare_products', return_value=prepared),
                  patch.object(prepare_consumers, 'load_publication', side_effect=[selection, ValueError('final proof changed')]),
                  patch.object(rust_build_proof, 'toolchain_dir', return_value=root),
                  patch.object(test_cli, '_run_scheduled', return_value=(0, None))):
                code, stdout, stderr = self._invoke_standalone(root, '--suite', 'all')
            run = root / 'build/test-runs' / _RUN_ID
            self.assertEqual(code, 2)
            self.assertIn('final proof changed', stderr)
            native = json.loads((run / 'results.json').read_bytes())
            self.assertFalse(native['passed'])
            self.assertEqual(native['commands'][0]['returncode'], 0)
            self.assertIn('rust-phase.json', native['commands'][0]['detail_error'])
            self.assertIn('final proof changed', native['error'])
            self.assertEqual([step['name'] for step in native['timing']['steps']],
                             ['Preflight', 'Integration preparation', 'Rust subprocess',
                              'Final publication and input authentication'])
            view = (run / 'test-results.html').read_text(encoding='utf-8')
            self.assertIn('rust-phase.json', view)
            self.assertIn('final proof changed', view)
            self.assertIn('NOT RUN', view)
            self.assertTrue(stdout.endswith(f'HTML: {run}/test-results.html\n'))

    def test_standalone_quality_publishes_only_after_late_progress_resolution(self):
        import current_generated_quality as quality
        import test_report

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            runs = root / 'runs'
            last_line = quality.Progress.line
            render = test_report.write_report

            def fail_final_progress(progress, label, detail):
                last_line(progress, label, detail)
                if f'report={runs / _RUN_ID / "results.json"}' in detail:
                    progress.error = 'final progress fixture error'

            def inspect_existing_result(destination, **kwargs):
                native = json.loads((kwargs['run'] / 'results.json').read_bytes())
                self.assertEqual(native['exit_code'], kwargs['exit_code'])
                self.assertIn('progress reporting: final progress fixture error', native['errors'])
                return render(destination, **kwargs)

            with (patch.object(quality, 'RUN_ROOT', runs),
                  patch.object(quality.prepare_consumers, 'execution_allocation', side_effect=ValueError('quality preflight fixture error')),
                  patch.object(quality.Progress, 'line', fail_final_progress),
                  patch.object(test_report, 'write_report', side_effect=inspect_existing_result) as writer):
                publication = Path("products with spaces/current's selection.json")
                frozen = Path("prior's release/results.json")
                cache = Path('cache with spaces')
                selectors = ['quality-itf-allEnabled', 'quality-code128-allEnabled']
                code, stdout, stderr = self._invoke_standalone(
                    root, '--suite', selectors[0], '--suite', selectors[1], '--publication', str(publication),
                    '--persistent-test-data', '--cache-root', str(cache), '--frozen-nonretail', str(frozen), '--jobs', '2')
            writer.assert_called_once()
            self.assertEqual(code, 2, stderr)
            run = runs / _RUN_ID
            view = (run / 'test-results.html').read_text(encoding='utf-8')
            self.assertIn('final progress fixture error', view)
            argv = self._rerun_tokens(view)
            self.assertEqual([argv[i + 1] for i, token in enumerate(argv) if token == '--suite'], selectors)
            for option, path in (('--publication', publication), ('--cache-root', cache), ('--frozen-nonretail', frozen)):
                self.assertEqual(argv[argv.index(option) + 1], str(path.resolve()))
            self.assertEqual(argv[argv.index('--jobs') + 1], '2')
            self.assertIn('--persistent-test-data', argv)
            self.assertTrue(stdout.endswith(f'HTML: {run}/test-results.html\n'))

    def test_standalone_invalid_cli_does_not_reserve_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for argv in (('--suite', 'developer', '--jobs', '1'),
                         ('--suite', 'quality-itf', '--cache-root', 'old-cache'),
                         ('--suite', 'developer', '--run-id', 'not-an-id')):
                with self.subTest(argv=argv):
                    code, stdout, stderr = self._invoke_standalone(root, *argv)
                    self.assertEqual(code, 2)
                    self.assertIn('usage:', stderr)
                    self.assertNotIn('HTML:', stdout)
                    self.assertFalse((root / 'build').exists())

    def test_standalone_rejects_colliding_and_symlinked_attempts_without_writing(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                run = root / 'build/test-runs' / _RUN_ID
                run.parent.mkdir(parents=True)
                target = root / 'other' if symlink else run
                target.mkdir()
                if symlink:
                    run.symlink_to(target, target_is_directory=True)
                (target / 'results.json').write_bytes(b'prior evidence')
                code, stdout, stderr = self._invoke_standalone(root, '--suite', 'developer')
                self.assertEqual(code, 2)
                self.assertIn(str(run), stderr)
                self.assertNotIn('HTML:', stdout)
                self.assertEqual({entry.name for entry in target.iterdir()}, {'results.json'})
                self.assertEqual((target / 'results.json').read_bytes(), b'prior evidence')

    def test_private_run_id_keeps_native_evidence_only(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(test_cli, '_python_prerequisites'):
            root = Path(directory).resolve()
            self._developer_fixture(root)
            code, stdout, stderr = self._invoke_standalone(root, '--suite', 'developer', '--run-id', _RUN_ID)
            run = root / 'build/test-runs' / _RUN_ID
            self.assertEqual(code, 0, stderr)
            self.assertTrue((run / 'results.json').is_file())
            self.assertFalse((run / 'test-results.html').exists())
            self.assertNotIn('HTML:', stdout)

    def test_standalone_report_publication_failure_keeps_authoritative_exit(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(test_cli, '_python_prerequisites'):
            root = Path(directory).resolve()
            self._developer_fixture(root)
            run = root / 'build/test-runs' / _RUN_ID
            evidence = run / 'results.json'
            before = []

            def fail_link(source, destination):
                before.append(evidence.read_bytes())
                raise OSError('fixture HTML publication denied')

            with patch('test_report.os.link', side_effect=fail_link):
                code, stdout, stderr = self._invoke_standalone(root, '--suite', 'developer', developer_method='test_assertion')
            self.assertEqual(code, 1)
            self.assertIn(f'HTML report unavailable: fixture HTML publication denied | Evidence: {run}', stderr)
            self.assertNotIn('HTML:', stdout)
            self.assertEqual(before, [evidence.read_bytes()])
            self.assertFalse(json.loads(before[0])['passed'])
            self.assertEqual({entry.name for entry in run.iterdir()}, {'results.json'})

    def test_native_error_write_failure_still_publishes_standalone_error_view(self):
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(test_cli, '_python_prerequisites'),
              patch.object(test_cli, '_run_developer', side_effect=OSError('fixture subprocess failure')),
              patch('generated_evidence.atomic_json', side_effect=OSError('fixture result write denied'))):
            root = Path(directory).resolve()
            code, stdout, stderr = self._invoke_standalone(root, '--suite', 'developer')
            run = root / 'build/test-runs' / _RUN_ID
            self.assertEqual(code, 2)
            self.assertNotIn(str(run / 'results.json'), stdout)
            self.assertIn('fixture result write denied', stderr)
            self.assertFalse((run / 'results.json').exists())
            view = (run / 'test-results.html').read_text(encoding='utf-8')
            self.assertIn('fixture subprocess failure', view)
            self.assertIn('fixture result write denied', view)

    def test_standalone_legacy_result_has_no_fabricated_clock(self):
        from test_report import write_report

        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory).resolve() / _RUN_ID
            run.mkdir()
            destination = run / 'test-results.html'
            write_report(destination, run=run, report={'schema_version': 1, 'suite': 'developer', 'passed': True,
                         'commands': [{'argv': ['python3', '-m', 'unittest', 'example'], 'returncode': 0}]},
                         exit_code=0, selectors=['developer'], host='Standalone', engine=None, serial=False,
                         rerun_argv=None, elapsed_ms=None)
            view = destination.read_text(encoding='utf-8')
            self.assertIn('Not recorded', view)
            self.assertNotIn('Slowest measured steps', view)
