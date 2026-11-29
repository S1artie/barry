# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
from __future__ import annotations

from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from flutter_android_notices import android_notices
import flutter_native_notices as native
import indexed_notices
from flutter_app_notices import archive_notices
from flutter_apps import inventory, sdk_setup, verify_package
from flutter_notice_pack import ASSET, Notices, archive_reader, facts, publish, read_json, verify_assets
from flutter_sdk import require_supported_sdk
from flutter_web_notices import ICONS, MATERIAL_FONTS, RENDERER, ROBOTO, sdk_notices, verify_sdk_product
import rust_build_proof as proof


class FlutterPublicationTests(unittest.TestCase):
    version = '2.10.3'

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.package = self.root / 'dist/flutter'
        self.publication = self.package.parent / 'publication.json'
        self.build_proof = self.root / 'build/releases/selected/flutter/build.json'

    def file(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding='utf-8')
        return path

    def select(self, *, npm_version=None, schema=3):
        from package_flutter import GENERATED, web_asset, web_prefix

        browser_files = {'index.mjs': 'export {};\n',
                         'package.json': json.dumps({'name': '@slartie/barry', 'version': npm_version or self.version})}
        browser = {name: facts(data.encode()) for name, data in browser_files.items()}
        prefix = web_prefix(browser)
        assets = ''.join(f"    - path: '{prefix}/{name}'\n      platforms: [web]\n" for name in sorted(browser))
        for name, data in {
                'LICENSE': 'fixture license\n', 'lib/barry.dart': 'library barry;\n', 'notices/index.json': '{}\n',
                **{f'{prefix}/{name}': data for name, data in browser_files.items()},
                GENERATED: web_asset(browser).decode(),
                'pubspec.yaml': f'name: barry\nversion: {self.version}\nflutter:\n  assets:\n{assets}'}.items():
            self.file(self.package / name, data)
        members = inventory(self.package)
        self.selection = {'schema_version': schema, 'target_scope': ['flutter'],
                          'proofs': [self.build_proof.relative_to(self.root).as_posix()],
                          'products': [{'canonical': 'dist/flutter', 'files': members,
                                        'source': 'build/releases/selected/flutter/products/flutter'}]}
        if schema == 3:
            self.selection['library_version'] = self.version
        self.file(self.publication, json.dumps(self.selection))
        return proof.facts(self.publication)['sha256'], members

    def write_proof(self, members, *, version=None, bind_version=True):
        version = version or self.version
        tools = {'/producer/cargo': facts(b'producer binary bytes')}
        toolchains = {'channel': proof.STABLE, 'files': tools, 'rustc_verbose': 'rustc 1.99.1 (fixture)'}
        toolchains['identity'] = proof.toolchain_identity(toolchains)
        execution = {key: {} for key in ('sources', 'assets', 'execution_config', 'runtime', 'embedded_inputs')}
        artifact_facts = {f'flutter/{path}': fact for path, fact in members.items()}
        digest_input = {'target': 'flutter', **execution, 'tools': tools, 'artifacts': artifact_facts}
        if bind_version:
            digest_input['library_version'] = version
        producer = {'schema_version': 4, 'library_version': version, 'target': 'flutter',
                    'target_scope': ['flutter'], 'created_at': '2026-11-01T00:00:00+00:00',
                    'toolchains': toolchains, 'commands': [], 'artifact_inventory': artifact_facts,
                    'artifacts': proof.artifact_roles('flutter', version=self.version),
                    'execution_identity': proof.digest(digest_input), **execution}
        producer['build_identity'] = proof.digest(producer)
        self.file(self.build_proof, json.dumps(producer))

    def test_detached_package_uses_pinned_release_not_checkout(self):
        digest, members = self.select()
        package, actual, receipt = verify_package(self.package, digest)
        self.assertEqual((package, actual), (self.package, members))
        self.assertEqual(receipt['publication']['library_version'], self.version)
        self.assertEqual(receipt['publication']['authority'], 'pinned-adjacent')

    def test_detached_package_checks_nested_metadata_after_exact_inventory(self):
        digest, _ = self.select(npm_version='2.10.4')
        with self.assertRaisesRegex(ValueError, 'package.json'):
            verify_package(self.package, digest)

    def test_old_publication_is_not_version_evidence(self):
        digest, _ = self.select(schema=2)
        with self.assertRaisesRegex(ValueError, 'schema 3'):
            verify_package(self.package, digest)

    def test_notice_projection_checks_pinned_proof_and_execution_version(self):
        _, members = self.select()
        # This test exercises detached identity; command recipes are checked separately.
        with patch('package_flutter.verify_commands'):
            self.write_proof(members)
            build, _, _, _ = native._publication_inputs(self.publication, self.package, self.build_proof)
            self.assertEqual(build['library_version'], self.version)
            self.write_proof(members, version='2.10.4')
            with self.assertRaisesRegex(ValueError, 'library_version'):
                native._publication_inputs(self.publication, self.package, self.build_proof)
            self.write_proof(members, bind_version=False)
            with self.assertRaisesRegex(ValueError, 'execution identity'):
                native._publication_inputs(self.publication, self.package, self.build_proof)

    def test_registry_inventory_requires_exact_authenticated_version(self):
        from runpy import run_path

        tools = Path(__file__).resolve().parents[1] / 'tools'
        pub_members = run_path(str(tools / 'consumers/flutter/verify_registry.py'))['pub_members']
        output = (f'Publishing barry {self.version} to https://pub.dev:\n'
                  '├── LICENSE\n└── lib\n    └── barry.dart\nTotal compressed archive size: 1 KB.\n')
        self.assertEqual(pub_members(output, self.version), {'LICENSE', 'lib/barry.dart'})
        with self.assertRaisesRegex(ValueError, 'selected build'):
            pub_members(output, '2.10.30')


class OfflinePackTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name).resolve()
        (self.app / 'assets').mkdir()
        self.package = self.app / 'flutter'
        self.package.mkdir()

    def stage(self, *groups):
        return publish(self.app, self.package, groups, 'Coverage information.')[0]

    def test_identical_grant_one_file_distinct_attributions_and_copyrights(self):
        one, two = Notices(), Notices()
        shared = b'Complete common grant\r\nSecond clause\n'
        one.add('foo 1.0', shared)
        one.add('bar 1.1', shared)
        one.add('foo copyright', 'Copyright (c) Foo\n'.encode())
        one.add('bar copyright', 'Copyright (c) Bar\n'.encode())
        two.add('another attribution', shared)
        expected = self.stage(('Native', one), ('Flutter', two))
        index = read_json(self.app / ASSET)
        native, flutter = index['components']
        self.assertEqual(native['sections'][0]['label'], 'foo 1.0\nbar 1.1')
        self.assertEqual(native['sections'][0]['asset'], flutter['sections'][0]['asset'])
        self.assertEqual(len(expected), 4)
        self.assertEqual({(self.app / row['asset']).read_bytes() for row in native['sections']},
                         {shared, b'Copyright (c) Foo\n', b'Copyright (c) Bar\n'})

    def test_already_bundled_text_is_not_copied(self):
        path = 'assets/barry/' + '0' * 64 + '/notices/LICENSE'
        target = self.package / path
        target.parent.mkdir(parents=True)
        payload = 'Complete 👩🏽‍💻 grant\r\nFinal é\n'.encode()
        target.write_bytes(payload)
        notices = Notices()
        notices.add('Source notice', payload, asset='packages/barry/' + path)
        evidence = self.stage(('Web', notices))
        self.assertEqual(evidence['packages/barry/' + path], facts(payload))
        self.assertEqual(list((self.app / 'assets').iterdir()), [self.app / ASSET])
        target.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Changed bundled notice'):
            self.stage(('Web', notices))

    def test_stale_products_and_owned_output_preflight(self):
        first, second = Notices(), Notices()
        first.add('First rights holder', b'first\n')
        second.add('Second rights holder', b'Fresh grant\n')
        expected = self.stage(('Native', first))
        original = (self.app / ASSET).read_bytes()
        owned = next(key for key in expected if key != ASSET)
        stale = 'assets/offline-notice-' + '0' * 64 + '.txt'
        read = lambda key: (self.app / key).read_bytes()
        (self.app / stale).write_text('unowned')
        unrelated = self.app / 'assets/offline-notice-keep.txt'
        unrelated.write_text('not a generated asset')
        with self.assertRaisesRegex(ValueError, 'stale generated'):
            verify_assets([*expected, stale], read, expected)
        with self.assertRaisesRegex(ValueError, 'Duplicate bundled'):
            verify_assets([*expected, owned], read, expected)
        with self.assertRaisesRegex(ValueError, 'unowned'):
            self.stage(('Native', second))
        self.assertEqual(read(ASSET), original)
        self.assertEqual((self.app / stale).read_text(), 'unowned')
        (self.app / stale).unlink()
        (self.app / owned).write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'Changed previously staged notice'):
            self.stage(('Native', second))
        self.assertEqual(read(ASSET), original)
        (self.app / owned).write_bytes(b'first\n')
        updated = self.stage(('Native', second))
        self.assertFalse((self.app / owned).exists())
        self.assertTrue(unrelated.is_file())
        verify_assets(updated, read, updated)

    def test_unconfined_archive_keys_and_nested_legal_members(self):
        inner = BytesIO()
        with ZipFile(inner, 'w') as nested:
            nested.writestr('META-INF/LICENSES/Foo', b'full grant')
        data = BytesIO()
        with ZipFile(data, 'w') as archive:
            archive.writestr('classes.jar', inner.getvalue())
            archive.writestr('prebuilt/library/COPYRIGHT', b'distinct copyright')
        with ZipFile(data) as archive:
            self.assertEqual(dict(archive_notices(archive)), {
                'classes.jar!/META-INF/LICENSES/Foo': b'full grant',
                'prebuilt/library/COPYRIGHT': b'distinct copyright',
            })
        data = BytesIO()
        with ZipFile(data, 'w') as archive:
            archive.writestr('assets/flutter_assets/assets/../escape.txt', b'invalid')
        with ZipFile(data) as archive:
            with self.assertRaisesRegex(ValueError, 'Unconfined'):
                archive_reader(archive, 'assets/flutter_assets/')

    def test_old_index_migration_does_not_claim_unrelated_assets(self):
        (self.app / ASSET).write_text(json.dumps([{'packages': ['Old'], 'text': 'Old notice'}]))
        (self.app / 'assets/notices.txt').write_text('unrelated')
        notices = Notices()
        notices.add('Copyright', b'Exact copyright\n')
        self.stage(('Barry', notices))
        self.assertEqual((self.app / 'assets/notices.txt').read_text(), 'unrelated')
        self.assertEqual(read_json(self.app / ASSET)['components'][0]['title'], 'Barry')


CATEGORY_MAC = ('macos-arm64', 'macos-x86_64')


class NativeNoticeTests(unittest.TestCase):
    def test_linux_zig_receipt_binds_launcher_target_and_inventoried_tool(self):
        root = '/detached/producer'
        zig = f'{root}/.tools/native/zig/zig'
        binary = facts(b'pinned Zig executable')
        for arch, key in (('aarch64', 'linux-arm64'), ('x86_64', 'linux-x86_64')):
            triple = f'{arch}-linux-gnu.2.17'
            work = f'{root}/build/work/current/{key}'
            launcher = f'{work}/zig-driver'
            recipe = {'triple': f'{arch}-unknown-linux-gnu', 'minimum': '2.17'}
            linker = f'CARGO_TARGET_{arch.upper()}_UNKNOWN_LINUX_GNU_LINKER'
            env = {'BARRY_REAL_ZIG': zig, 'CARGO_ZIGBUILD_ZIG_PATH': launcher,
                   'BARRY_ZIG_LINK_TARGET': triple, 'BARRY_ZIG_LINK_LOGS': f'{work}/linker-logs',
                   linker: f'{work}/zig-clang'}
            with self.subTest(target=key):
                self.assertEqual(native._linux_zig_link(env, {zig: binary}, root, 'current', key, recipe),
                                 {'zig': zig, 'binary': binary, 'launcher': launcher, 'target': triple})
                for name, value in (('BARRY_REAL_ZIG', '/other/zig'), ('CARGO_ZIGBUILD_ZIG_PATH', zig),
                                    ('BARRY_ZIG_LINK_TARGET', f'{arch}-linux-gnu'),
                                    (linker, f'{work}/different-clang'),
                                    ('BARRY_ZIG_LINK_LOGS', f'{work}/old/linker-logs')):
                    with self.subTest(field=name), self.assertRaisesRegex(ValueError, 'unreviewed Zig linker'):
                        native._linux_zig_link({**env, name: value}, {zig: binary}, root, 'current', key, recipe)
                with self.assertRaisesRegex(ValueError, 'unreviewed Zig linker'):
                    native._linux_zig_link(env, {}, root, 'current', key, recipe)

    def test_exact_target_union_does_not_exclude_foreign_or_changed_inputs(self):
        policy = native._read_policy()
        jdk = next(key for key, (_, rule) in policy['tool_origins'].items() if rule == 'jdk')
        jdk = 'notices/toolchains/' + jdk
        host_grant = b'Unmistakable JDK grant for the exact producer.'
        mit = b'Barry LICENSE'
        original = {(target, 'notices/barry/LICENSE'): mit for target in CATEGORY_MAC}
        original.update({(target, jdk): host_grant for target in CATEGORY_MAC})
        additional = 'notices/crates/jni-sys-0.4.1/LICENSE'
        original[CATEGORY_MAC[0], additional] = b'Copyright on arm64'
        original[CATEGORY_MAC[1], additional] = b'Distinct copyright on x86_64'
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()

            def stage_index():
                for key, data in indexed_notices.render(original, mit).items():
                    path = root / indexed_notices.aar_path(key)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)

            stage_index()
            _, indexes = native._notice_index(root)
            for target in CATEGORY_MAC:
                binary = root / native._binary_member(target)
                binary.parent.mkdir(parents=True)
                binary.write_bytes(target.encode())
                policy['targets'][target].update(
                    binary=facts(target.encode()), index_sha256=native._digest(indexes[target]),
                    member_count=len(indexes[target]), tool_count=1,
                )
            with patch.object(native, '_read_policy', return_value=policy):
                docs, audit, _ = native.native_notices(root, CATEGORY_MAC)
                retained = {content for _, _, content in docs}
                self.assertTrue({original[target, additional] for target in CATEGORY_MAC} <= retained)
                self.assertNotIn(host_grant, retained)
                self.assertTrue(all(any(row.get('rule') == 'jdk' and row['disposition'] == 'excluded'
                                        for row in evidence['members'])
                                    for evidence in audit['targets'].values()))

                (root / native._binary_member(CATEGORY_MAC[1])).write_bytes(b'independent detached binary')
                docs, audit, gaps = native.native_notices(root, CATEGORY_MAC)
                self.assertIn(host_grant, {content for _, _, content in docs})
                self.assertEqual(audit['targets'][CATEGORY_MAC[1]]['selection'], 'unclassified')
                self.assertIn('pruning', gaps[0])

                # A valid byte-level repack still cannot reuse an attestation for
                # this binary after the complete target origin set has changed.
                original[CATEGORY_MAC[0], 'notices/crates/jni-sys-0.4.1/NOTICE'] = b'New applicable grant'
                stage_index()
                with self.assertRaisesRegex(ValueError, 'changed under attested native identity'):
                    native.native_notices(root, CATEGORY_MAC)

    def test_self_consistent_digest_does_not_accept_conflicting_rule(self):
        policy = native._read_policy()
        path = next(key for key, (_, rule) in policy['tool_origins'].items() if rule == 'jdk')
        policy['tool_origins'][path][1] = 'unknown'
        policy.pop('identity')
        policy['identity'] = native._digest(policy)
        with TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            (data / native.POLICY).write_text(json.dumps(policy))
            with patch.object(native, 'DATA', data):
                with self.assertRaisesRegex(ValueError, 'malformed Flutter native tool policy mapping'):
                    native._read_policy()

    def test_rust_html_retains_unicode_preformatted_grant_links_and_final_text(self):
        body = ('<!doctype html><html><head><title>Do not render</title></head><body>'
                '<h1>Copyright © A &amp; B</h1><p>Terms: <a href=\"https://example.org/license\">owner</a></p>'
                '<pre>  Original clause 👩🏽‍💻\n    Indented &lt;grant&gt;\n</pre><p>Final line é.</p></body></html>')
        text = native.render_rust_html(body.encode()).decode()
        self.assertIn('Copyright © A & B', text)
        self.assertIn('owner (https://example.org/license)', text)
        self.assertIn('  Original clause 👩🏽‍💻\n    Indented <grant>\n', text)
        self.assertTrue(text.endswith('Final line é.\n'))
        self.assertNotIn('Do not render', text)


class AndroidNoticeTests(unittest.TestCase):
    def test_inherited_apache_grant_and_unverified_declaration_are_distinct(self):
        with TemporaryDirectory() as temporary:
            home = Path(temporary)
            cache = home / 'caches/modules-2/files-2.1/com.example'
            child = cache / 'runtime/1/hash'
            parent = cache / 'parent/1/hash'
            child.mkdir(parents=True)
            parent.mkdir(parents=True)
            (child / 'runtime-1.pom').write_text(
                '<project><parent><groupId>com.example</groupId><artifactId>parent</artifactId>'
                '<version>1</version></parent></project>')
            (parent / 'parent-1.pom').write_text(
                '<project><licenses><license><name>Apache License, Version 2.0</name>'
                '<url>https://www.apache.org/licenses/LICENSE-2.0</url></license><license>'
                '<name>Opaque grant</name><url>https://example.invalid/terms</url></license>'
                '</licenses></project>')
            archive = child / 'runtime-1.jar'
            copyright_ = b'Copyright (c) Example Authors\n'
            with ZipFile(archive, 'w') as zip_:
                zip_.writestr('META-INF/COPYRIGHT', copyright_)
            docs, audit, gaps = android_notices(
                [{'module': 'com.example:runtime:1', 'file': str(archive)}], home, None, archive_notices)
            bodies = dict(docs)
            grant = bodies['com.example · com.example:runtime:1 · Apache License 2.0']
            self.assertIn(b'APPENDIX: How to apply the Apache License to your work.', grant)
            self.assertIn(copyright_, bodies.values())
            self.assertIn(b'Inherited from com.example:parent:1',
                          bodies['com.example · resolved coordinates and POM declarations'])
            self.assertTrue(any('full text for the POM grant Opaque grant is not verified' in gap for gap in gaps))
            self.assertEqual(audit['maven'][0]['grant_sources'][0]['sha256'], facts(grant)['sha256'])


class FlutterSdkTests(unittest.TestCase):
    def test_sdk_floor_is_numeric_not_revision_or_channel_pinned(self):
        for flutter, dart in (
            ('3.50.0', '3.14.0'),
            ('3.50.1', '3.14.0'),
            ('3.100.0+custom.1', '3.19.2'),
            ('3.51.0-0.2.pre', '3.15.0 (build 3.15.0-118.1.beta)'),
        ):
            with self.subTest(flutter=flutter, dart=dart):
                require_supported_sdk({'flutterVersion': flutter, 'dartSdkVersion': dart,
                                       'frameworkRevision': 'newer', 'channel': 'beta'})
        for flutter, dart in (
            ('3.9.99', '3.14.0'),
            ('3.50.0-0.4.pre', '3.14.0'),
            ('3.51.0', '3.14.0 (build 3.14.0-1.beta)'),
            ('3.51.0', '4.0.0'),
            ('latest', '3.14.0'),
        ):
            with self.subTest(flutter=flutter, dart=dart), self.assertRaises(ValueError):
                require_supported_sdk({'frameworkVersion': flutter, 'dartSdkVersion': dart})

    def test_app_preflight_accepts_equal_sdk_pubspec_timestamps_but_rejects_newer_manifest(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            cache = root / 'bin/cache'
            tools = root / 'packages/flutter_tools'
            launcher = root / 'bin/flutter'
            manifest, lock = tools / 'pubspec.yaml', tools / 'pubspec.lock'
            version = {'frameworkVersion': '3.50.1', 'dartSdkVersion': '3.14.0', 'channel': 'stable',
                       'frameworkRevision': 'a' * 40, 'engineRevision': 'b' * 40}
            for directory in ('artifacts/gradle_wrapper', 'artifacts/engine/common',
                              'artifacts/engine/darwin-x64', 'dart-sdk/bin',
                              'pkg/sky_engine', 'flutter_web_sdk/canvaskit'):
                (cache / directory).mkdir(parents=True, exist_ok=True)
            tools.mkdir(parents=True)
            for path in (launcher, launcher.with_name('dart'), manifest, lock, cache / 'flutter_tools.snapshot',
                         cache / 'dart-sdk/bin/dart', cache / 'pkg/sky_engine/LICENSE'):
                path.touch()
            version_json = json.dumps(version)
            (cache / 'flutter.version.json').write_text(version_json, encoding='utf-8')
            (cache / 'flutter_tools.stamp').write_text(version['frameworkRevision'] + ':', encoding='utf-8')
            for stamp in ('engine', 'engine-dart-sdk', 'flutter_sdk', 'flutter_web_sdk'):
                (cache / f'{stamp}.stamp').write_text(version['engineRevision'], encoding='utf-8')
            timestamp = 1_700_000_000
            for path in (manifest, lock):
                os.utime(path, (timestamp, timestamp))
            with patch('flutter_apps.shutil.which', return_value=str(launcher)), \
                    patch('flutter_apps.run', return_value=version_json) as run:
                self.assertEqual(sdk_setup(launcher, 'web-wasm', 'Darwin', 'arm64', {})[3], version)
                run.reset_mock()
                os.utime(manifest, (timestamp + 2, timestamp + 2))
                with self.assertRaisesRegex(ValueError, 'Flutter tool cache needs explicit initialization'):
                    sdk_setup(launcher, 'web-wasm', 'Darwin', 'arm64', {})
                run.assert_not_called()

    def test_changed_sdk_notices_do_not_claim_review_or_allow_mixed_renderers(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            sdk, site = root / 'sdk', root / 'web'
            renderer = dict.fromkeys(('canvaskit.js', 'canvaskit.wasm', 'skwasm.js', 'skwasm.wasm'), b'renderer')
            rev = 'a' * 40
            icon_license = b'Selected Material Icons grant\n'
            roboto_license = b'Selected Roboto grant\n'
            fonts = {ICONS: b'OTTOselected', ROBOTO: b'roboto'}
            files = {
                'LICENSE': b'SDK license\n', 'PATENT_GRANT': b'SDK patent grant\n',
                'DEPS': f"vars = {{\n  'skia_revision': '{rev}',\n}}\n".encode(),
                MATERIAL_FONTS + 'MaterialIcons-Regular.otf': fonts[ICONS],
                MATERIAL_FONTS + 'MaterialIcons_LICENSE.txt': icon_license,
                MATERIAL_FONTS + 'Roboto-Regular.ttf': fonts[ROBOTO],
                MATERIAL_FONTS + 'Roboto_LICENSE.txt': roboto_license,
                'engine/src/flutter/txt/third_party/fonts/Roboto-Regular.ttf': fonts[ROBOTO],
                **{RENDERER + name: data for name, data in renderer.items()},
            }
            for path, data in [(sdk / name, data) for name, data in files.items()] + [
                (site / 'canvaskit' / name, data) for name, data in renderer.items()
            ]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            notices = Notices()
            audit = sdk_notices(notices, sdk, web=True)
            self.assertIn(icon_license, notices.generated.values())
            self.assertEqual(audit['fonts'][ICONS]['input'], facts(fonts[ICONS]))
            self.assertTrue(any(rev in gap and 'not been reviewed' in gap for gap in notices.gaps))
            manifest = [{'family': family, 'fonts': [{'asset': asset}]}
                        for family, asset in [('MaterialIcons', ICONS), ('Roboto', ROBOTO)]]
            product = verify_sdk_product(fonts.__getitem__, manifest, roboto_license, audit, web_site=site)
            self.assertEqual(product['skia'], {'revision': rev, 'grant_status': 'unreviewed'})
            (site / 'canvaskit/skwasm.js').write_bytes(b'from a different SDK')
            with self.assertRaisesRegex(ValueError, 'bundled renderer'):
                verify_sdk_product(fonts.__getitem__, manifest, roboto_license, audit, web_site=site)


if __name__ == '__main__':
    unittest.main()
