# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Guide and metadata disagreement, independent of receipt byte authentication."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import artifact_readme as guides
import native_build
from native_test_fixtures import create_native_release
from native_tools import ANDROID_PLATFORMS, IOS_SLICES, JNI_PLATFORMS, targets
from raw_protocol import ALL_FAMILIES, PROTOCOL_VERSION, SYMBOLOGY_IDS
import rust_build_proof as proof
import sdk_contract as contract
import stage_java_natives
import test_native_build


class DeploymentContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_reference_rejects_stale_extra_prose_as_well_as_missing_families(self):
        summary = contract.summary()
        contract.verify_summary(summary)
        old = (
            f'JNI {PROTOCOL_VERSION}', 'C ABI 15', 'options contract 5', '12 families',
            'twelve-family mask', 'worker protocol 12', 'raw protocol 10', 'mask 0x7ee70',
        )
        for statement in old:
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                contract.verify_summary(summary + '\n' + statement)
        with self.assertRaisesRegex(ValueError, 'family list'):
            contract.verify_summary(summary.replace('`HAN_XIN`', '`MICROPDF417`'))

    def test_detached_format_reference_rejects_wrong_bit_or_missing_family(self):
        from sdk_delivery import _formats

        text = _formats().decode()
        for changed in (text.replace('`0x400`', '`0x800`'), text.replace('`CODE_39`', '`CODE_93`')):
            with self.assertRaisesRegex(ValueError, 'format table'):
                contract.verify_formats(changed)

    def test_example_cases_reject_stale_frames_missing_bytes_and_wrong_status(self):
        import sdk_fixture
        from PIL import Image

        samples = sdk_fixture.files()
        cases = json.loads(samples['examples/cases.json'])
        for name in ('multiple', 'blank', 'other', 'binary'):
            case = cases[name]
            with Image.open(BytesIO(samples[f'examples/cases/{name}.png'])) as png:
                self.assertEqual(png.size, (case['width'], case['height']))
                self.assertEqual(png.tobytes(), samples[case['file']])
        for scene, previous in (('other', 'multiple'), ('blank', 'other'), ('multiple', 'other'),
                                ('binary', 'blank'), ('partial', 'blank'), ('invalid', 'partial')):
            with self.subTest(scene=scene), self.assertRaises(ValueError):
                sdk_fixture.check_result(cases[scene], stop=cases[previous]['stop'], reads=cases[previous]['reads'])
        with self.assertRaises(ValueError):
            sdk_fixture.check_result(cases['binary'], stop='complete',
                                     reads=[dict(family='DATA_MATRIX', text='', hex='00ff')])
        sdk_fixture.check_result(cases['multiple'], stop='complete',
                                 reads=[dict(family='CODE_39', text='BARRY', hex=None),
                                        dict(family='DATA_MATRIX', text='DM', hex='444d')])

    def test_c_header_must_agree_with_public_ids_and_default_bits(self):
        header = (ROOT / 'bindings/c/barry.h').read_bytes()
        contract._header(header)
        for old, changed in ((b'BARRY_HAN_XIN=20', b'BARRY_HAN_XIN=13'),
                             (b'ABI16', b'ABI15'), (b'thirteen-family', b'twelve-family'),
                             (b'0xfee70u', b'0x7ee70u'), (b'options contract 6', b'options contract 5')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                contract._header(header.replace(old, changed))

    def test_java_jar_disagreement_including_duplicate_and_single_process_floor(self):
        keys = stage_java_natives.SCOPES['linux']
        native = create_native_release(self.root / 'native', {'library_version': '7.4.12'}, 'a' * 64, keys=keys)
        metadata = {'schema': '2', 'platforms': ','.join(keys), 'source_identity': native['source_identity']}
        for key in keys:
            entry = native['artifacts'][key]
            for field in ('abi', 'jni', 'options_contract', 'supported_symbologies'):
                metadata[field] = str(entry[field])
            metadata[f'{key}.minimum'] = stage_java_natives.MINIMUM[key]
            metadata[f'{key}.file'] = Path(entry['path']).name
            for field in ('size', 'sha256'):
                metadata[f'{key}.{field}'] = str(entry[field])

        def check(values, extra=''):
            stream = BytesIO()
            with ZipFile(stream, 'w') as archive:
                archive.writestr('META-INF/barry/native.properties',
                                 ''.join(f'{key}={value}\n' for key, value in values.items()) + extra)
            with ZipFile(stream) as jar:
                contract._java_runtime(jar, keys, native)

        check(metadata)
        for field, altered in (('abi', '15'), ('jni', '11'), ('options_contract', '5'),
                               ('supported_symbologies', str(ALL_FAMILIES ^ 1)),
                               ('linux-x86_64.minimum', 'glibc 2.18+'), ('platforms', keys[0])):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                check({**metadata, field: altered})
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            check(metadata, 'jni=11\n')

    def test_browser_manifest_cannot_override_the_worker_or_type_handshake(self):
        package = ROOT / 'src/wasm'
        data = json.loads((package / 'package.json').read_bytes())
        shutil.copytree(package / 'js', self.root, dirs_exist_ok=True)
        manifest = self.root / 'package.json'
        for version in ('1.2.3', '7.4.12'):
            data['version'] = version
            manifest.write_text(json.dumps(data), encoding='utf-8')
            contract._browser(self.root, version)
            with self.assertRaisesRegex(ValueError, 'version'):
                contract._browser(self.root, '7.4.11')
        for name, old, new in (('worker-entry.mjs', 'protocolVersion = 13', 'protocolVersion = 11'),
                               ('index.d.ts', 'workerProtocolVersion: 13', 'workerProtocolVersion: 12'),
                               ('index.d.ts', "'HAN_XIN'", "'CODE_39'"),
                               ('rayon-helper.mjs', '0xfee70', '0x7ee70'),
                               ('symbology-selection.mjs', '0x80000', '0x40000'),
                               ('package.json', '"optionsContractVersion": 6', '"optionsContractVersion": 5')):
            path = self.root / name
            original = path.read_text(encoding='utf-8')
            path.write_text(original.replace(old, new), encoding='utf-8')
            with self.subTest(name=name, old=old), self.assertRaises(ValueError):
                contract._browser(self.root, version)
            path.write_text(original, encoding='utf-8')

    def test_detached_apple_example_cannot_pin_an_old_abi_or_stride(self):
        import sdk_ios
        examples = sdk_ios.files('2.10.3')
        contract.verify_examples(examples, '2.10.3')
        for path, before, after in (('Scan.m', b'42632', b'42624'),
                                    ('Scan.swift', b'== 16', b'== 15'),
                                    ('NativeScan.swift', b'0xfee70', b'0xfee71')):
            key = 'examples/ios/' + path
            with self.subTest(path=path), self.assertRaises(ValueError):
                contract.verify_examples({key: examples[key].replace(before, after)}, '2.10.3')

    def test_scoped_sdk_installation_pins_and_process_floors(self):
        from release_packages import render_package_readme

        for version in ('1.2.3', '7.4.12'):
            build = {'version': version, 'producer': 'linux-arm64', 'status': 'untested',
                     'suites': [], 'run_id': None, 'publication_sha256': 'a' * 64}
            text = render_package_readme('python', build=build)
            self.assertIn(f'barry-scanner=={version}', text)
            for old, new in ((f'=={version}', '==1.0.0'), ('glibc 2.17', 'glibc 2.18'),
                             (guides.APPLE_HOLD, ''), ('Target `python`', 'Target `java`')):
                with self.subTest(version=version, old=old), self.assertRaises(ValueError):
                    contract.verify_guide(text.replace(old, new), version=version, package_id='python')
            java = render_package_readme('java', build=build)
            with self.assertRaisesRegex(ValueError, 'unrelated frozen GUI'):
                contract.verify_guide(java + '\nFrozen GUI redistribution blocked', version=version, package_id='java')
            with self.assertRaisesRegex(ValueError, 'integration reference'):
                contract.verify_guide(java + '\n' + contract.summary(), version=version, package_id='java')

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swift'), 'requires SwiftPM on macOS')
    def test_swiftpm_can_use_the_standalone_zip_recipe_without_an_ios_kit_or_registry(self):
        from release_packages import asset_names, companions, render_distribution_readme

        version = '7.4.12'
        archive = self.root / companions(version, '')[0]
        with ZipFile(archive, 'x') as out:
            out.writestr('Barry.xcframework/Info.plist', b'unsigned fixture')
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        names, _, _ = asset_names(version, tested=False, suffix='')
        sizes = {key: (100, 200) for key in names}
        sizes['zip'] = archive.stat().st_size, len(b'unsigned fixture')
        guide = render_distribution_readme(
            build={'version': version, 'producer': 'linux-arm64', 'status': 'untested',
                   'suites': [], 'run_id': None, 'publication_sha256': 'a' * 64},
            sizes=sizes, framework_sha256=digest)
        (self.root / 'Package.swift').write_text(guide.split('```swift\n')[1].split('```')[0])

        def swift(*args):
            return subprocess.check_output(['swift', 'package', *args], cwd=self.root, text=True, timeout=30)

        manifest = json.loads(swift('dump-package'))
        target, = manifest['targets']
        self.assertEqual('binary', target['type'])
        self.assertEqual('https://example.invalid/' + archive.name, target['url'])
        self.assertEqual(swift('compute-checksum', archive.name).strip(), target['checksum'])
        with ZipFile(archive, 'a') as out:
            out.writestr('extra', b'resealed')
        self.assertNotEqual(swift('compute-checksum', archive.name).strip(), target['checksum'])

    def test_wrong_component_holds_are_not_clearance(self):
        java = {'java': {'library_version': '2.10.3'}}
        overview = guides.render_overview(java)
        self.assertIn('Apple declaration', overview)
        self.assertNotIn('Qt/PySide/FFmpeg', overview)
        (self.root / 'java').mkdir()
        shutil.copyfile(ROOT / 'docs/java-library.md', self.root / 'java/README.md')
        shutil.copyfile(ROOT / 'LICENSE', self.root / 'LICENSE')
        path = self.root / 'README.md'
        path.write_text(overview, encoding='utf-8')
        contract._guide(self.root, '2.10.3', self.root, apple=True)
        for guide in (overview.replace(guides.APPLE_HOLD, ''), overview + '\nQt/PySide/FFmpeg',
                      overview.replace('java/README.md', 'java/absent.md'), overview + '\n[escape](../)',
                      overview + '\n`de.firehead.barry:barry-all:1.0.0`'):
            path.write_text(guide, encoding='utf-8')
            with self.assertRaises(ValueError):
                contract._guide(self.root, '2.10.3', self.root, apple=True)

    def _platforms(self, dist, version):
        # Reuse the native suite's small Mach-O/ELF/PE and simulator fat records.
        recipes = targets()
        settings = {'targets': recipes, 'abi': proof.runtime_for('java')['abi'], 'jni': proof.runtime_for('java')['jni'],
                    'options_contract': proof.runtime_for('rust')['options_contract'], 'supported_symbologies': ALL_FAMILIES}
        inputs = {'library_version': version, 'configuration': settings}
        native = dist / 'native'
        manifest = create_native_release(native, inputs, proof.digest(inputs))
        producer = 'x86_64-unknown-linux-gnu'
        for key in JNI_PLATFORMS:
            product = native / key
            (product / 'README.md').unlink()
            guides.write_native_platform(product, host=producer, target=key, definition=recipes[key], version=version)
            if key in ANDROID_PLATFORMS:
                shutil.copytree(product, dist / 'android/native' / key)

        ios = native / 'ios'
        fixture = test_native_build.NativeFrameworkTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        shutil.copytree(fixture.root, ios)
        framework = ios / 'Barry.xcframework'
        shutil.copyfile(ios / fixture.simulator.relative_to(fixture.root), ios / 'libbarry-simulator.a')
        flags = {key: '-lSystem -lc -lm' for key in IOS_SLICES}
        (framework / 'link-settings.json').write_text(json.dumps(native_build.ios_link_settings(flags)), encoding='utf-8')
        for key in IOS_SLICES:
            product = ios / 'slices' / key
            shutil.copyfile(ROOT / 'bindings/c/barry.h', product / 'barry.h')
            link = {'target': key, 'triple': recipes[key]['triple'], 'native_static_libs': flags[key]}
            (product / 'link-settings.json').write_text(json.dumps(link), encoding='utf-8')
        for product in [framework, *(ios / 'slices' / key for key in IOS_SLICES)]:
            shutil.copyfile(ROOT / 'LICENSE', product / 'LICENSE')
            shutil.copytree(native / 'macos-arm64/notices', product / 'notices')
        guides.write_ios(ios, host=producer, framework=framework, version=version)
        native_build.reproducible_archive(framework, ios / 'Barry.xcframework.tar.gz')
        (ios / 'build.json').write_text(json.dumps({**inputs, 'target': 'ios', 'link_flags': flags}), encoding='utf-8')
        manifest['target_scope'].append('ios')
        manifest['products'] = {'ios': {**settings, 'jni': 0}}
        (native / 'native-manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        (native / 'README.md').unlink()
        guides.write_native(native, host=producer, definitions=recipes, version=version)
        guides.write_overview(dist, {'native': manifest})

    def test_all_native_guides_and_probes_follow_selected_release_or_reject(self):
        for version in ('1.2.3', '7.4.12'):
            dist = self.root / version
            self._platforms(dist, version)
            verified = contract._native_products(dist, version)
            self.assertEqual(verified['products']['ios']['supported_symbologies'].bit_count(), len(SYMBOLOGY_IDS))
        for product, old, new in (
                ('native/macos-arm64', 'ABI 16', 'ABI 15'),
                ('native/linux-arm64', 'JNI 12', 'JNI 11'),
                ('native/linux-x86_64', 'glibc 2.17', 'glibc 2.28'),
                ('native/windows-arm64', 'barry_abi_version() != 16', 'barry_abi_version() != 15'),
                ('android/native/android-arm64', '13 families', '12 families'),
                ('native/ios/Barry.xcframework', 'iOS 14.0', 'iOS 13.0'),
                ('native/ios/slices/ios-device-arm64', '0xfee70', '0x7ee70'),
                ('native/ios', version, '7.4.11')):
            path = dist / product / 'README.md'
            original = path.read_text(encoding='utf-8')
            path.write_text(original.replace(old, new), encoding='utf-8')
            with self.subTest(product=product), self.assertRaises(ValueError):
                contract._native_products(dist, version)
            path.write_text(original, encoding='utf-8')
        header = dist / 'native/ios/Barry.xcframework/ios-arm64/Headers/barry.h'
        original = header.read_bytes()
        header.write_bytes(original + b'/* stale */')
        with self.assertRaisesRegex(ValueError, 'XCFramework C ABI header mismatch'):
            contract._native_products(dist, version)
        header.write_bytes(original)
        (dist / 'native/macos-x86_64/notices/rust/LICENSE-MIT').unlink()
        with self.assertRaisesRegex(ValueError, 'redistribution notices missing'):
            contract._native_products(dist, version)
