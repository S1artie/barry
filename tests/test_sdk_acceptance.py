# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the acceptance boundary without consumer compilers, downloads or networking."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_acceptance as acceptance
import sdk_acceptance_routes as routes


class DetachedAcceptanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='isolated customer ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.downloads = self.root / 'downloads'
        self.downloads.mkdir()
        release = '7.4.12-202612231234-123abcd-testsFailed'
        self.archive = self.downloads / f'barry-xcframework-{release}.zip'
        self.sums = self.downloads / f'barry-distribution-{release}-SHA256SUMS'
        self.report = self.root / 'result.json'
        self.build = dict(schema_version=1, package='ios', version='7.4.12', producer='linux-x86_64',
                          publication_sha256='5' * 64, status='failed', run_id='20261223-123400', suites=['unit'])
        with zipfile.ZipFile(self.archive, 'x') as source:
            info = zipfile.ZipInfo('Barry.xcframework/SDK-BUILD.json')
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            source.writestr(info, json.dumps(self.build))
        self.row = f'{acceptance.digest(self.archive)}  {self.archive.name}\n'.encode()
        self.sums.write_bytes(self.row)

    def invoke(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return acceptance.main(['--archive', str(self.archive), '--route', 'xcframework',
                                    '--host', acceptance.process_host(), '--checksums', str(self.sums),
                                    '--pin', hashlib.sha256(self.row).hexdigest(), '--evidence', str(self.report),
                                    '--launcher', str(self.root / 'no offline runner')])

    def test_digest_precedes_archive_parsing_and_never_replaces_evidence(self):
        self.archive.write_bytes(b'not a ZIP')
        self.assertEqual(self.invoke(), 1)
        data = json.loads(self.report.read_bytes())
        self.assertEqual(data['phase'], 'authentication')
        self.assertEqual(data['archive_sha256'], hashlib.sha256(b'not a ZIP').hexdigest())
        self.assertIn('digest', data['diagnostic'])
        with self.assertRaises(FileExistsError):
            self.invoke()
        self.assertEqual(json.loads(self.report.read_bytes()), data)

    def test_exact_row_and_independent_trust_are_required(self):
        for raw in (self.row * 2, self.row.replace(b'.zip', b'.zip.extra'), b''):
            with self.subTest(raw=raw):
                self.sums.write_bytes(raw)
                with self.assertRaises(ValueError):
                    acceptance.selected_digest(self.sums, acceptance.digest(self.sums), self.archive.name)
        self.sums.write_bytes(self.row)
        with self.assertRaisesRegex(ValueError, 'untrusted'):
            acceptance.selected_digest(self.sums, '0' * 64, self.archive.name)

    def test_missing_runner_is_not_a_pass_or_a_rewrite_of_a_failed_snapshot(self):
        before = {p.name: acceptance.digest(p) for p in self.downloads.iterdir()}
        # Avoid inheriting a test-launching checkout venv as a command search path.
        with patch.dict(os.environ, PATH=str(self.root)):
            self.assertEqual(self.invoke(), 2)
        data = json.loads(self.report.read_bytes())
        self.assertEqual(data['status'], 'unexecuted')
        self.assertEqual(data['publication'], self.build)
        self.assertEqual(data['archive_sha256'], before[self.archive.name])
        self.assertEqual(before, {p.name: acceptance.digest(p) for p in self.downloads.iterdir()})

    def test_streamed_directory_metadata_is_not_a_second_archive_entry(self):
        for extra in (None, 'sdk/licenses', 'sdk/LICENSES'):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w') as archive:
                for name in ('sdk', 'sdk/licenses', 'sdk/licenses/file', extra):
                    if name is None:
                        continue
                    entry = tarfile.TarInfo(name)
                    if name.endswith('/file'):
                        entry.size = 3
                        archive.addfile(entry, io.BytesIO(b'MIT'))
                    else:
                        entry.type = tarfile.DIRTYPE
                        entry.mode = 0o755
                        archive.addfile(entry)
            data.seek(0)
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as dest, \
                    tarfile.open(fileobj=data, mode='r|') as stream:
                if extra:
                    with self.assertRaisesRegex(ValueError, 'aliased or duplicate'):
                        acceptance.extract_tar(stream, dest)
                else:
                    acceptance.extract_tar(stream, dest)
                    self.assertEqual((Path(dest) / 'sdk/licenses/file').read_bytes(), b'MIT')

    def test_bad_windows_or_colliding_names_are_rejected_on_every_host(self):
        for name in ('/absolute', 'r/../escape', 'r/.', 'r//f', 'r/END.', 'r/NuL.txt', 'r/LPT¹',
                     'r/C:/escape', 'r\\a', 'r/a*', 'r/com9 .txt', 'r/foo:stream', 'r/hi\x01'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                acceptance.member(name, {})
        for name in ('r/é/a', 'r/É/a', 'r/e\u0301/b'):
            seen = {}
            acceptance.member('r/é/a', seen)
            with self.subTest(name=name), self.assertRaises(ValueError):
                acceptance.member(name, seen)

    def test_consumer_cannot_import_sibling_or_inherit_scanner_overrides(self):
        kit = self.root / 'only download' / 'barry-python-7.4.12'
        kit.mkdir(parents=True)
        home = self.root / 'fresh home'
        home.mkdir()
        sibling = self.downloads / 'foreign_scanner.py'
        sibling.write_text('raise RuntimeError("imported sibling product")', encoding='utf-8')
        with patch.dict(os.environ, PATH=str(self.root), PYTHONPATH=str(self.downloads), CLASSPATH=str(sibling),
                        BARRY_NATIVE_LIBRARY=str(sibling), BARRY_DIST=str(self.downloads),
                        CARGO_HOME=str(self.downloads), PIP_FIND_LINKS=str(self.downloads)):
            env = acceptance.environment(home, 'python')
        job = acceptance.Run(self.report, dict(phase='offline', root=str(kit), steps=[]))
        job.env = env
        out = job.run(sys.executable, '-S', '-c', '''import importlib.util, json, os
print(json.dumps([os.getcwd(), importlib.util.find_spec('foreign_scanner') is None,
                  [key for key in ('CLASSPATH', 'BARRY_NATIVE_LIBRARY', 'BARRY_DIST', 'PIP_FIND_LINKS')
                   if key in os.environ]]))''')
        self.assertEqual(json.loads(out), [str(kit), True, []])
        self.assertEqual(list(Path(env['CARGO_HOME']).iterdir()), [])
        with self.assertRaisesRegex(ValueError, 'not the selected local Barry'):
            routes.local(kit, sibling)

    def test_ambient_checkout_tool_search_is_rejected_before_execution(self):
        with patch.dict(os.environ, PATH=str(ROOT / 'tools')):
            with self.assertRaisesRegex(ValueError, 'checkout directory'):
                acceptance.environment(self.root, 'rust')

    def test_java_binary_record_requires_its_own_bytes_after_text_only_code39(self):
        case = dict(file='mixed.gray', width=661, height=192, stop='complete',
                    reads=[dict(family='DATA_MATRIX', text=None, hex='00ff'),
                           dict(family='CODE_39', text='BARRY', hex=None)])
        report = ('Frame 1: 661x192\nCODE_39: "BARRY"\nbounds=[1, 2, 20, 30] corners=[]\n'
                  'DATA_MATRIX: <unavailable>\n2 bytes: 00 ff\nbounds=[30, 2, 66, 30] corners=[]\nComplete: COMPLETE')
        valid, = routes.text_frames(report, 'java')
        self.assertCountEqual(valid[3], case['reads'])
        damaged = report.replace('2 bytes: 00 ff\n', '')
        with self.assertRaisesRegex(ValueError, 'mixed.gray'):
            routes.compare({'mixed': case}, ['mixed'], routes.text_frames(damaged, 'java'))

    def test_registry_or_sibling_flutter_resolution_is_not_the_path_package(self):
        project = self.root / 'kit/examples'
        config = project / '.dart_tool/package_config.json'
        config.parent.mkdir(parents=True)
        (project.parent / 'flutter').mkdir()
        for path in ('https://pub.dev/packages/barry', self.downloads.as_uri(), '../../other-sdk/flutter'):
            config.write_text(json.dumps({'packages': [{'name': 'barry', 'rootUri': path}]}), encoding='utf-8')
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'outside the extracted SDK'):
                routes.flutter_package(project)

    def test_unexpected_negative_success_is_preserved_as_a_failure(self):
        job = acceptance.Run(self.report, dict(root=str(self.root), phase='offline', steps=[]))
        with self.assertRaisesRegex(ValueError, 'unexpected invalid input'):
            job.run(sys.executable, '-I', '-c', 'print("success")', category='invalid input', code=1)
        step, = json.loads(self.report.read_bytes())['steps']
        self.assertEqual((step['status'], step['exit'], step['output'].strip()), ('failed', 0, 'success'))

    def test_same_size_stale_reads_lost_binary_bytes_and_false_complete_are_rejected(self):
        cases = {'binary': dict(file='binary.gray', width=256, height=192, stop='complete',
                                reads=[dict(family='DATA_MATRIX', text=None, hex='00ff')]),
                 'blank': dict(file='blank.gray', width=256, height=192, stop='complete', reads=[])}
        record = dict(symbology='DATA_MATRIX', text=None, payload_bytes=[0, 255])
        row = dict(index=0, width=256, height=192, complete=True, stop_reason='complete', barcodes=[record])
        for changed in (dict(index=1), dict(index=1, complete=False, stop_reason='deadline', barcodes=[])):
            frames = json.dumps(row) + '\n' + json.dumps({**row, **changed})
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'blank.gray'):
                routes.compare(cases, ['binary', 'blank'], routes.json_frames(frames, 'python'))
        for change in (dict(text=''), dict(payload_bytes=[255]), dict(payload_bytes=None)):
            frame = json.dumps({**row, 'barcodes': [{**record, **change}]})
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'binary.gray'):
                routes.compare(cases, ['binary'], routes.json_frames(frame, 'python'))
