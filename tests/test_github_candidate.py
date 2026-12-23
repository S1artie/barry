# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the producer/consumer boundary without credentials or network access."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import github_candidate as producer
import github_release as release
import release_packages


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.root / 'build packages'
        self.directory.mkdir()
        self.version = '1.1.3'
        self.names = producer.upload_names(self.version)
        self.paths = {key: self.directory / name for key, name in self.names.items()}
        for key, path in self.paths.items():
            if key == 'xcframework':
                with zipfile.ZipFile(path, 'x') as archive:
                    archive.writestr('Barry.xcframework/SDK-BUILD.json', b'{}')
            elif key != 'checksums':
                path.write_bytes(key.encode())
        self.paths['checksums'].write_bytes(release_packages.checksums(
            {p.name: p for p in self.paths.values() if p != self.paths['checksums']}))
        self.pin = self.digest('checksums')
        self.steps = {key: {'outcome': 'success', 'outputs': {'artifact-id': str(index),
                                                              'artifact-digest': self.digest(key)}}
                      for index, key in enumerate(self.names, 1)}
        self.candidate = dict(version=self.version, tag='v1.1.3', repository='example/barry',
                              run_id=123, attempt=2, test_run='20261223T080803Z-f01529dd5ad6',
                              sha='c' * 40, notes_sha256=hashlib.sha256(b'Notes').hexdigest(),
                              assets=self.seal(), pin=self.pin)
        self.entries = [dict(name=name, id=entry['id'], digest='sha256:' + entry['sha256'],
                             size_in_bytes=entry['size'], expired=False)
                        for name, entry in self.candidate['assets'].items()]
        self.remote = {f"actions/artifacts/{row['id']}/zip": self.directory / row['name'] for row in self.entries}
        self.env = dict(BARRY_RELEASE_ENABLED='true', BARRY_RELEASE_READY='true', GITHUB_EVENT_NAME='push',
                        GITHUB_REF_PROTECTED='true', GITHUB_REF='refs/tags/v1.1.3', GITHUB_REPOSITORY='example/barry',
                        GITHUB_RUN_ID='123', GITHUB_RUN_ATTEMPT='2')

    def digest(self, key):
        return hashlib.sha256(self.paths[key].read_bytes()).hexdigest()

    def seal(self):
        return producer.seal_assets(self.directory, self.version, self.pin, self.steps)

    def get(self, path):
        self.assertEqual(path, 'actions/runs/123/artifacts?per_page=100')
        return dict(total_count=len(self.entries), artifacts=self.entries)

    def download(self, path, dest):
        with dest.open('xb') as output:
            output.write(self.remote[path].read_bytes())

    def test_round_trip_inspects_original_zip_and_report_bytes(self):
        destination = self.root / 'release'
        release.retrieve(self, json.loads(json.dumps(self.candidate)), destination)
        self.assertEqual({p.name: p.read_bytes() for p in self.paths.values()},
                         {p.name: p.read_bytes() for p in destination.iterdir()})

    def test_rejects_missing_failed_or_misbound_upload(self):
        report = self.steps.pop('report')
        with self.assertRaises(KeyError):
            self.seal()
        self.steps['report'] = report
        report['outcome'] = 'failure'
        with self.assertRaises(ValueError):
            self.seal()
        self.steps['report'] = self.steps['overview']
        with self.assertRaises(ValueError):
            self.seal()
        self.steps['report'] = report
        report['outcome'] = 'success'
        report['outputs']['artifact-id'] = self.steps['overview']['outputs']['artifact-id']
        with self.assertRaises(ValueError):
            self.seal()

    def test_fresh_identity_and_original_chapter_required_even_with_a_passing_build(self):
        self.enterContext(patch.object(release.github_tag, 'commit', return_value=self.candidate['sha']))
        changelog = self.root / 'CHANGELOG.md'
        changelog.write_text('## Next\n## v1.1.3\nNotes\n', encoding='utf-8')
        self.assertEqual(release.approved_source(self.candidate, self.env, self.root), 'Notes')
        for key, value in dict(GITHUB_REF_PROTECTED='false', BARRY_RELEASE_ENABLED='', BARRY_RELEASE_READY='false',
                               GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_RUN_ID='456', GITHUB_RUN_ATTEMPT='3',
                               GITHUB_REPOSITORY='unrelated/barry', GITHUB_REF='refs/tags/v1.1.4').items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                release.approved_source(self.candidate, self.env | {key: value}, self.root)
        changelog.write_text('## Next\n## v1.1.3\nDifferent\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'notes'):
            release.approved_source(self.candidate, self.env, self.root)

    def test_stale_expired_replaced_or_incomplete_inventory_stops_before_download(self):
        original = self.entries
        for index, rows in enumerate((original[:-1], original + [original[0]], original[:-1] + [original[0]],
                                      *(original[:-1] + [original[-1] | diff] for diff in (
                                          dict(id=45), dict(expired=True), dict(size_in_bytes=0),
                                          dict(digest='sha256:' + '0' * 64), dict(name='../release'))))):
            self.entries = rows
            dest = self.root / f'bad-{index}'
            with self.subTest(case=index), self.assertRaises(ValueError):
                release.retrieve(self, self.candidate, dest)
            self.assertFalse(dest.exists())

    def test_swapped_payload_rejected_even_with_recomputed_checksum_list(self):
        self.paths['rust'].write_bytes(b'fake')  # same size as the original
        with self.assertRaisesRegex(ValueError, 'checksums'):
            release.retrieve(self, self.candidate, self.root / 'tampered')
        self.paths['checksums'].write_bytes(release_packages.checksums(
            {p.name: p for p in self.paths.values() if p != self.paths['checksums']}))
        with self.assertRaisesRegex(ValueError, 'approved list'):
            release.retrieve(self, self.candidate, self.root / 'swapped')
        with self.assertRaisesRegex(ValueError, 'changed during upload'):
            self.seal()

    def test_zip_extraction_is_not_a_valid_artifact_download(self):
        self.paths['xcframework'].write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'invalid downloaded artifact'):
            release.retrieve(self, self.candidate, self.root / 'decompressed')
