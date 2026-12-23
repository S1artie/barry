# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Source-only edge cases; pass --dist DIST to exercise a retained real publication."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import package_flutter
import sdk_flutter
import sdk_flutter_notices as notices


class FlutterAppTests(unittest.TestCase):
    def test_locked_path_and_declared_assets_resolve_from_both_app_locations(self):
        from sdk_fixture import files as cases
        version = '7.4.12'
        members = {**sdk_flutter.files(version), **cases()}
        manifest = members['examples/pubspec.yaml'].decode()
        lock = members['examples/pubspec.lock'].decode()
        path, = re.findall(r'(?m)^    path: (.+)$', manifest)
        locked, = re.findall(r'(?m)^      path: "([^"]+)"$', lock)
        self.assertEqual(path, locked)
        self.assertIn(f'    source: path\n    version: "{version}"', lock)
        self.assertEqual(lock.count('    source: path\n'), 1)
        self.assertNotIn('dependency_overrides:', manifest)
        for package, pin in re.findall(r'(?m)^  (\w+): (\d+\.\d+\.\d+)$', manifest):
            self.assertRegex(lock, rf'(?m)^  {package}:\n    dependency: "direct main"\n'
                                   rf'(?:    [^\n]*\n)+?    version: "{re.escape(pin)}"$')
        assets = re.findall(r'(?m)^    - (.+)$', manifest)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'unpacked Flutter SDK'
            library = root / 'flutter'
            library.mkdir(parents=True)
            for name in ('examples', 'barry_scan'):
                app = root / name
                app.mkdir()
                self.assertEqual((app / path).resolve(strict=True), library)
                for asset in assets:
                    target = app / asset
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(members[f'examples/{asset}'])
                    self.assertTrue(target.resolve().is_relative_to(app))
            self.assertEqual((root / 'barry_scan/barry.gray').stat().st_size, 405 * 100)
        self.assertEqual({name for name in members if name.endswith(('.jar', '.iml', 'local.properties'))
                          or '/.dart_tool/' in name or '/.gradle/' in name}, set())

    def test_changed_dependency_checksums_require_new_review(self):
        lock = (ROOT / 'apps/barry-flutter-gui/pubspec.lock').read_bytes()
        changed = re.sub(rb'(?m)(sha256: "?)[a-f0-9]{64}', rb'\g<1>' + b'0' * 64, lock, count=1)
        with self.assertRaisesRegex(ValueError, 'unreviewed example dependency graph'):
            sdk_flutter._app_lock(changed, '7.4.12')

    def test_unreviewed_template_obligation_blocks_before_reading_any_runner(self):
        index = json.loads((ROOT / 'LICENSE-ASSETS.json').read_bytes())
        row = index['entries']['apps/barry-flutter-gui/macos/Runner/Info.plist']
        row['notice'].append('other/LICENSE')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'LICENSE-ASSETS.json').write_text(json.dumps(index), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'runner obligations'):
                notices.runner_inputs(root)


class FlutterNoticeTests(unittest.TestCase):
    def test_acquisition_review_accepts_the_checkout_but_rejects_changed_tool_inputs(self):
        recipe = (ROOT / 'tools/native-provision.json').read_bytes()
        notices._review_acquisitions(hashlib.sha256(recipe).hexdigest())
        changed = json.loads(recipe)
        changed['downloads']['zig']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'producer acquisitions'):
            notices._review_acquisitions(hashlib.sha256(json.dumps(changed, indent=2).encode()).hexdigest())

    def test_share_barcode_conditions_without_losing_credits_or_exceptions(self):
        def source(name):
            return (ROOT / 'src/rust' / Path(name).name).read_text(encoding='utf-8')

        mit = {}
        text = notices._data(source, mit.__setitem__)
        self.assertIn('Copyright (c) 2004-2024 Terry Burton', next(iter(mit.values())))
        for name in ('NOTICE-DotCode', 'NOTICE-PDF417', 'NOTICE-HanXin', 'NOTICE-MaxiCode'):
            data = source(name).split('SPDX-License-Identifier: MIT')[0]
            for credit in re.findall(r'(?m)^.*Copyright.*$', data):
                self.assertIn(credit, text)
            conditions = data[data.index('Redistribution and use'):]
            self.assertEqual(' '.join(text.split()).count(' '.join(conditions.split())), 1, name)
        for name in ('NOTICE-Code128', 'NOTICE-LinearFormats'):
            self.assertIn(source(name).strip(), text)

    def test_unrecognized_linked_tool_cannot_be_excluded_as_an_acquisition(self):
        for source in ('zig/lib/new-runtime/LICENSE', 'llvm-mingw/share/new-driver/NOTICE',
                       'android-ndk-27.2.12479018/sources/new-library/LICENSE'):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'unclassified'):
                notices._tool_decision('android-arm64', source, 'aarch64-unknown-linux-gnu')


def verify_retained(dist: Path):
    """Independent inventory and attribution checks on a real, non-republished selection."""
    build, text, report = notices.review(dist, evidence=True)
    inputs = build['embedded_inputs']
    original = dist / 'flutter'
    members = {p.relative_to(dist).as_posix(): p.relative_to(dist).as_posix()
               for p in (original, *original.rglob('*'))}
    guide = (ROOT / 'src/flutter/README.md').read_text(encoding='utf-8')
    generated = sdk_flutter.project_verified(dist, members, build, text, guide)
    checks = unittest.TestCase()
    checks.assertFalse(generated.keys() & members.keys())
    names = generated.keys() | members.keys()
    checks.assertEqual({name for name in names if '/notices/' in name or name.endswith(
        ('/notices', '/LICENSE', 'LICENSE-ASSETS.json', 'NOTICE-MANIFEST.json', 'THIRD-PARTY-NOTICES.md',
         'THIRD-PARTY-NOTICES.txt'))}, {'flutter/LICENSE', 'flutter/THIRD-PARTY-NOTICES.txt'})
    checks.assertEqual(len(inputs['native']), 9)
    for key in inputs['native']:
        name = 'flutter/' + package_flutter.binary_member(key)
        checks.assertEqual(members[name], name)
        if key.startswith('ios-'):
            settings = f'flutter/runtime/{key}/link-settings.json'
            checks.assertEqual(members[settings], settings)
    web = inputs['browser']
    old = 'flutter/' + package_flutter.web_prefix(web) + '/'
    checks.assertFalse(any(name.startswith(old) for name in names))
    module, = (n for n in generated if n.endswith('/package.json'))
    prefix = module.removesuffix('package.json')
    metadata = json.loads(generated[module])
    runtime = {name for name in web if not name.startswith('notices/') and name.endswith(('.mjs', '.js', '.ts', '.wasm'))}
    checks.assertEqual(set(metadata['files']), runtime)
    for name in runtime:
        checks.assertEqual(members[prefix + name], old + name)
    facts = {name: web[name] for name in runtime}
    facts['package.json'] = {'sha256': hashlib.sha256(generated[module]).hexdigest(), 'size': len(generated[module])}
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    checks.assertEqual(prefix, 'flutter/assets/barry/' + digest + '/')
    entry = prefix.removeprefix('flutter/')
    spec = generated['flutter/pubspec.yaml'].decode()
    declared = re.findall(r"(?m)^    - path: '([^']+)'\n      platforms: \[web\]$", spec)
    checks.assertCountEqual(declared, [entry + name for name in facts])
    checks.assertIn(entry + 'index.mjs', generated['flutter/lib/src/web_asset.g.dart'].decode())
    checks.assertNotIn(b'notices/README.md', generated['flutter/README.md'])
    for asset in ('LICENSE', 'THIRD-PARTY-NOTICES.txt'):
        checks.assertIn(f'    - {asset}\n', spec)
    combined = text.decode()
    runner_grant = (ROOT / 'apps/barry-flutter-common/LICENSE-Flutter').read_text(encoding='utf-8')
    checks.assertEqual(combined.count(runner_grant.strip()), 1)
    pins = generated['examples/lib/notice_hashes.dart'].decode().removeprefix('const noticeHashes = ').rstrip(';\n')
    checks.assertEqual(json.loads(pins), {
        'LICENSE': hashlib.sha256((original / 'LICENSE').read_bytes()).hexdigest(),
        'THIRD-PARTY-NOTICES.txt': hashlib.sha256(text).hexdigest(),
    })
    checks.assertEqual(combined.count((ROOT / 'src/rust/LICENSE-Code128').read_text().strip()), 1)
    for credit in ('1991-2023 Unicode', '1991-2024 Unicode', '2015 The rust-jni-sys Developers',
                   'Copyright 2022 Google Inc.', 'MinGW-w64 runtime licensing', 'Todd C. Miller',
                   'LLVM Exceptions to the Apache 2.0 License', 'Copyright (c) Zig contributors',
                   'Copyright (c) 2018 Jorge Aparicio', 'Copyright (c) 2004-2024 Terry Burton'):
        checks.assertIn(credit, combined)
    for exclusion in ('COPYRIGHT-library.html', 'matching.go', 'notices/toolchains/', 'Fuchsia Authors',
                      'GNU GENERAL PUBLIC LICENSE', 'License for the OpenJDK'):
        checks.assertNotIn(exclusion, combined)
    checks.assertEqual(len(report['origins']), sum(len(row['notices']) for row in inputs['native'].values())
                       + sum(name.startswith('notices/') or name in package_flutter.BROWSER_LEGAL for name in web))
    for _, _, _, _, sections, reason in report['origins']:
        checks.assertTrue(reason)
        for label in sections:
            if label not in ('flutter/LICENSE', 'rayon-helper.mjs'):
                checks.assertIn(label + '\n' + '=' * len(label), combined)
    print(f"Reviewed {len(report['origins'])} origins; {len(text)} notice bytes; web digest {digest}")


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--dist':
        verify_retained(Path(sys.argv[2]))
    else:
        unittest.main()
