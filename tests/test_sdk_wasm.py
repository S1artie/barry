# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Browser SDK notice relocation against the actual source attribution records."""
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_wasm


class BrowserNotices(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.dist = Path(work.name)
        package = self.dist / 'wasm'
        self.summary = package / 'THIRD-PARTY-NOTICES.md'
        self.manifest = package / 'NOTICE-MANIFEST.json'
        (package / 'notices/barry').mkdir(parents=True)
        text = (ROOT / self.summary.name).read_text()
        sources = {name: ROOT / name for name in ('LICENSE', 'LICENSE-ASSETS.json', self.summary.name)}
        for name in re.findall(r'\]\(src/rust/([^)]*)\)', text):
            sources['notices/barry/' + name] = ROOT / 'src/rust' / name
        records = []
        for dest, path in sources.items():
            data = path.read_bytes()
            (package / dest).write_bytes(data)
            records.append({'destination': dest, 'sha256': hashlib.sha256(data).hexdigest()})
        self.manifest.write_text(json.dumps({'schemaVersion': 1, 'files': records}))
        self.members = {'wasm/' + name: 'wasm/' + name for name in (*sources, self.manifest.name)}

    def test_detached_links_and_manifest_cover_unchanged_grants(self):
        original = self.summary.read_bytes()
        projected = sdk_wasm.compact(self.dist, self.members)
        self.assertEqual(self.summary.read_bytes(), original)
        self.assertTrue(self.members.keys().isdisjoint(projected))
        archive = {key: (self.dist / path).read_bytes() for key, path in self.members.items()} | projected
        text = archive['wasm/' + self.summary.name].decode()
        for link in re.findall(r'\]\((?!https?://)([^)]*)\)', text):
            self.assertIn('wasm/' + link, archive)
        self.assertIn('](notices/barry/LICENSE-Code128)', text)
        self.assertEqual(archive['wasm/LICENSE-ASSETS.json'], (ROOT / 'LICENSE-ASSETS.json').read_bytes())
        index = json.loads(archive['wasm/' + self.manifest.name])
        for row in index['files']:
            self.assertEqual(row['sha256'], hashlib.sha256(archive['wasm/' + row['destination']]).hexdigest())

    def test_missing_grant_or_changed_summary_cannot_be_resealed(self):
        incomplete = self.members.copy()
        del incomplete['wasm/notices/barry/LICENSE-Code128']
        with self.assertRaisesRegex(ValueError, 'inventory'):
            sdk_wasm.compact(self.dist, incomplete)
        self.summary.write_bytes(b'other terms')
        with self.assertRaisesRegex(ValueError, 'Changed browser notice'):
            sdk_wasm.compact(self.dist, self.members)
