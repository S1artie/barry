# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise native LLVM selection hardware and package/portable custody boundaries."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import llvm_lipo
import native_host_dependencies as loader
from native_test_fixtures import elf, macho
import provision_native as provision
import rust_build_proof as proof


class LlvmLipoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        original_root = proof.ROOT
        tools = self.root / 'tools'
        tools.mkdir()
        (tools / 'native-provision.json').write_bytes((original_root / 'tools/native-provision.json').read_bytes())
        for owner, name, value in ((proof, 'ROOT', self.root), (provision, 'ROOT', self.root),
                                   (llvm_lipo.platform, 'system', 'Darwin'), (llvm_lipo.platform, 'machine', 'arm64')):
            setting = patch.object(owner, name, return_value=value) if callable(getattr(owner, name)) else patch.object(owner, name, value)
            setting.start()
            self.addCleanup(setting.stop)
        setting = patch.dict(os.environ, {}, clear=True)
        setting.start()
        self.addCleanup(setting.stop)

    def file(self, name, data, *, executable=False):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if executable:
            path.chmod(0o755)
        return path

    def json(self, name, value):
        return self.file(name, json.dumps(value).encode())

    def old_source_fixture(self):
        dylib = self.file('old-llvm/lib/libExample.dylib', macho())
        binary = self.file('old-llvm/bin/llvm-lipo', macho(kind=2, dependencies=('@rpath/libExample.dylib',),
                                                          rpaths=('@loader_path/../lib',)), executable=True)
        alias = self.root / 'llvm-lipo-24'
        alias.symlink_to(binary)
        notice = self.file('old-llvm/LICENSE', b'Llvm license bytes')
        evidence = self.json('old-llvm/provenance.json', {'sha256': proof.facts(binary)['sha256'],
                             'source_url': 'https://example.invalid/upstream/24.0.2.tar.xz', 'notices': [str(notice)],
                             'source_archive': {'url': 'https://example.invalid/old-source-cache'}})
        return alias, binary, dylib, evidence, notice

    def test_numeric_floor_has_no_upper_limit_and_admits_release_branch_suffix(self):
        for text, normalized in (
                ('LLVM version 23.1.1\n', '23.1.1'),
                ('  Debian LLVM version 23.1.5git\n  Optimized build.\n', '23.1.5'),
                ('Homebrew LLVM version 23.19.4', '23.19.4'),
                ('Vendor LLVM version 104.1.0-vendor+build', '104.1.0')):
            with self.subTest(text=text):
                self.assertEqual(llvm_lipo.require_compatible(text), normalized)
        with self.assertRaisesRegex(ValueError, r'>=23\.1\.1 with AArch64 and X86 support'):
            llvm_lipo.require_compatible('LLVM version 23.1.0')
        for bad in ('unrelated version 23.1.1', 'LLVM version 23.1', 'LLVM version 23.1.1.3',
                    'LLVM version 23.1.1\nLLVM version 24.1.1', 'LLVM version 23.1.1 LLVM version 24.1.1',
                    'LLVM version 23.1.1\nLLVM version malformed'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                llvm_lipo.parse_version(bad)

    def test_explicit_override_is_authoritative_before_unrelated_provision(self):
        invalid = self.file('wrong-machine', macho('x86_64', kind=2), executable=True)
        args = SimpleNamespace(scope='all', rust_std=False, install_tools=False, maven=False,
                               python=False, browser=False, record=False, ndk_archive=None)
        for override in ('', str(self.root / 'missing'), str(invalid)):
            with self.subTest(override=override), patch.dict(os.environ, {llvm_lipo.OVERRIDE: override}), \
                    patch.object(llvm_lipo, '_candidates', side_effect=AssertionError('falling back from override')), \
                    patch.object(loader, 'run', side_effect=AssertionError('executing missing/foreign tool')), \
                    patch.object(provision, 'require_executable', side_effect=AssertionError('unrelated prerequisite')), \
                    patch.object(provision, 'download', side_effect=AssertionError('LLVM acquisition')), \
                    self.assertRaisesRegex(ValueError, 'iOS packaging requires native llvm-lipo'):
                provision.preflight('all', args, {})
        self.assertFalse((self.root / '.tools').exists())

    def test_explicit_existing_source_build_and_live_portable_projection_drift(self):
        alias, binary, dylib, evidence, notice = self.old_source_fixture()
        os.environ.update({llvm_lipo.OVERRIDE: str(alias), llvm_lipo.PROVENANCE: str(evidence)})
        with patch.object(loader, 'run', return_value=SimpleNamespace(stdout='LLVM version 24.0.2\n', stderr='')):
            selected, custody = llvm_lipo.select()
        self.assertEqual(selected, alias)
        self.assertEqual(custody['resolved_path'], str(binary))
        self.assertEqual(custody['version'], '24.0.2')
        self.assertEqual(custody['origin'], 'explicit')
        self.assertEqual(custody['packages'], [])
        self.assertEqual(custody['dependencies'], {str(dylib): proof.facts(dylib)})
        source = llvm_lipo.packaging(custody)
        doc = self.file(llvm_lipo.DOCUMENT, llvm_lipo.document_bytes(custody))
        inventory = llvm_lipo.file_inventory(llvm_lipo.projected_files(custody))
        inventory[llvm_lipo.DOCUMENT] = proof.facts(doc)
        lock = {'packaging_source': source, 'files': inventory, 'versions': {'llvm-lipo': '24.0.2'}}
        with patch.object(llvm_lipo, '_managed', side_effect=AssertionError('manager rediscovery')), \
                patch.object(loader, 'run', side_effect=AssertionError('executed lipo at build time')):
            self.assertEqual(llvm_lipo.discover(locked=lock), alias)
            for member in (dylib, evidence, notice, doc):
                with self.subTest(member=member):
                    saved = member.read_bytes()
                    member.write_bytes(b'changed')
                    with self.assertRaisesRegex(ValueError, 'explicitly run tools/provision_native.py --scope ios'):
                        llvm_lipo.discover(locked=lock)
                    member.write_bytes(saved)
        with patch.object(llvm_lipo, '_minimum', return_value='23.1.1'), \
                patch.object(Path, 'open', side_effect=AssertionError('portable validation touched producer paths')):
            self.assertEqual(llvm_lipo.validate_packaging(source, inventory), '24.0.2')
            for key in (str(binary), str(evidence), str(dylib), str(notice), llvm_lipo.DOCUMENT):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    llvm_lipo.validate_packaging(source, {k: v for k, v in inventory.items() if k != key})
        tampered = deepcopy(source)
        tampered['custody']['version_output'] += 'edits\n'
        with self.assertRaisesRegex(ValueError, 'document or source projection changed'):
            llvm_lipo.validate_packaging(tampered, inventory)

    def test_macho_loader_walk_keeps_aliases_shared_images_and_detects_ambiguity(self):
        cache = '/usr/lib/libSystem.B.dylib'
        os_build = self.file('SystemVersion.plist', b'exact OS installation build')
        dylib = self.file('Cellar/formula/25.0.1/lib/libExample.dylib', macho(dependencies=(cache,)))
        alt = self.root / 'opt'
        alt.symlink_to(dylib.parent)
        binary = self.file('bin/llvm-lipo', macho(kind=2, dependencies=('@rpath/libExample.dylib',),
                                                rpaths=('@executable_path/../opt', '@loader_path/../alternate')),
                           executable=True)
        notice = self.file('COPYING', b'notice')
        evidence = self.json('proof.json', {'sha256': proof.facts(binary)['sha256'],
                            'source_url': 'https://example.invalid/llvm', 'notices': [str(notice)]})
        with patch.object(loader, 'MACOS_BUILD', os_build), patch.object(loader, '_cache_contains', return_value=True), \
                patch.object(loader, 'run', return_value=SimpleNamespace(stdout='LLVM version 25.0.1\n', stderr='')):
            custody = llvm_lipo.inspect(binary, provenance=evidence)
            self.assertEqual(custody['dependencies'][str(alt)], proof.facts(alt))
            self.assertEqual(custody['dependencies'][str(dylib)], proof.facts(dylib))
            self.assertEqual(custody['dependencies'][cache], proof.facts(os_build))
            self.assertNotIn(Path(cache), llvm_lipo.projected_files(custody))
            self.file('alternate/libExample.dylib', macho())
            with self.assertRaisesRegex(ValueError, 'missing or ambiguous Mach-O dependency'):
                llvm_lipo.inspect(binary, provenance=evidence)

    def test_homebrew_receipt_recipe_and_actual_keg_dependency_are_automatic(self):
        def keg(formula, version):
            relative = f'Cellar/{formula}/{version}_1'
            source_url = f'https://example.invalid/{formula}-{version}.tar.xz'
            checksum = '1' * 64
            recipe = f'class Test < Formula\n  stable do\n    url "{source_url}"\n    sha256 "{checksum}"\n  end\nend\n'
            self.file(f'{relative}/.brew/{formula}.rb', recipe.encode())
            self.json(f'{relative}/INSTALL_RECEIPT.json', {'arch': 'arm64', 'source': {'versions': {'stable': version}}})
            self.json(f'{relative}/sbom.spdx.json', {'packages': [{'name': formula, 'versionInfo': version,
                      'SPDXID': f'SPDXRef-Archive-{formula}-src', 'downloadLocation': source_url,
                      'checksums': [{'algorithm': 'SHA256', 'checksumValue': checksum}]}]})
            self.file(f'{relative}/LICENSE.txt', formula.encode())
            return relative

        lib = self.file(keg('zstd', '1.8.2') + '/lib/libzstd.dylib', macho())
        binary = self.file(keg('llvm', '25.0.0') + '/bin/llvm-lipo', macho(kind=2, dependencies=(str(lib),)), executable=True)
        with patch.object(llvm_lipo.homebrew, '_CELLARS', (self.root / 'Cellar',)), \
                patch.object(loader, 'run', return_value=SimpleNamespace(stdout='Homebrew LLVM version 25.0.0\n', stderr='')):
            custody = llvm_lipo.inspect(binary)
            self.assertEqual(custody['origin'], 'homebrew')
            self.assertEqual([record['name'] for record in custody['packages']], ['llvm', 'zstd'])
            self.assertEqual(custody['packages'][0]['version'], '25.0.0_1')
            self.assertEqual(custody['packages'][0]['source_version'], '25.0.0')
            self.assertEqual(custody['dependencies'], {str(lib): proof.facts(lib)})
            evidence = self.json('invalid.json', {'sha256': 'unrelated'})
            with patch.dict(os.environ, {llvm_lipo.OVERRIDE: str(binary), llvm_lipo.PROVENANCE: str(evidence)}), \
                    self.assertRaisesRegex(ValueError, 'invalid BARRY_LLVM_LIPO_PROVENANCE'):
                llvm_lipo.discover()

    def test_dpkg_ownership_uses_resolved_executable_dependencies_and_notices(self):
        binary = self.file('usr/lib/llvm-25/bin/llvm-lipo', elf('x86_64', dependencies=('libLLVM.so',), glibc=None), executable=True)
        alias = self.root / 'usr/bin/llvm-lipo-25'
        alias.parent.mkdir(parents=True)
        alias.symlink_to('../lib/llvm-25/bin/llvm-lipo')
        lib = self.file('usr/lib/libLLVM.so', elf('x86_64', dependencies=(), glibc=None))
        notice = self.file('usr/share/doc/llvm/copyright', b'Source: https://example.invalid/llvm\n')
        common = self.file('usr/share/common-licenses/Apache-2.0', b'common license')
        control = self.file('var/lib/dpkg/info/llvm:amd64.list', b'installed file membership')
        status = self.file('var/lib/dpkg/status', b'installed package records')
        owners = {str(binary): {'llvm:amd64'}, str(lib): {'llvm:amd64'}}
        records = {'llvm:amd64': {'binary_package': 'llvm', 'binary_identity': 'llvm:amd64',
                                  'binary_version': '1:25.0.0~vendor', 'architecture': 'amd64',
                                  'source_package': 'llvm-toolchain', 'source_version': '1:25.0.0~vendor'}}

        def run(args, env):
            self.assertNotIn('LD_PRELOAD', env)
            output = f'libLLVM.so => {lib} (0x0123)\n' if args[0] == 'ldd' else 'Debian LLVM version 25.0.0git\n'
            return SimpleNamespace(stdout=output, stderr='')

        real_paths = loader.paths
        with patch.object(llvm_lipo.platform, 'system', return_value='Linux'), \
                patch.object(llvm_lipo.platform, 'machine', return_value='AMD64'), \
                patch.dict(os.environ, {'LD_PRELOAD': '/injected.so'}), patch.object(loader, 'run', side_effect=run), \
                patch.object(llvm_lipo.debian, '_debian_inventory', return_value=(owners, records)) as ownership, \
                patch.object(llvm_lipo.debian, 'debian_notices', return_value=[notice, common]), \
                patch.object(llvm_lipo.debian, 'debian_control_files', return_value=[control]), \
                patch.object(llvm_lipo.debian, '_run', return_value='Homepage: https://example.invalid/llvm\n'), \
                patch.object(loader, 'paths', side_effect=lambda path: real_paths(status if str(path) == '/var/lib/dpkg/status' else path)):
            custody = llvm_lipo.inspect(alias)
        ownership.assert_called_once_with({str(binary), str(lib)})
        self.assertEqual(custody['origin'], 'dpkg')
        self.assertEqual(custody['version'], '25.0.0')
        package, = custody['packages']
        self.assertEqual(package['source_version'], '1:25.0.0~vendor')
        self.assertEqual(package['architecture'], 'amd64')
        self.assertEqual(set(custody['notices']), {str(notice), str(common)})
        self.assertEqual(custody['aliases'][str(alias)], proof.facts(alias))

    def test_record_uses_observed_version_and_drops_drifted_ios_without_rediscovery(self):
        import native_tools

        alias, _, dylib, evidence, _ = self.old_source_fixture()
        rust = self.root / 'rust'
        cargo = self.root / 'cargo'
        (cargo / 'registry').mkdir(parents=True)
        self.file('rust/bin/cargo', b'cargo', executable=True)
        self.file('rust/bin/rustc', b'rustc', executable=True)
        self.file('rust/share/doc/rust/LICENSE-MIT', b'Rust notice')
        requested = native_tools.IOS_SLICES
        for key in requested:
            triple = native_tools.targets()[key]['triple']
            self.file(f'rust/lib/rustlib/{triple}/lib/std', b'Rust std')
        lock_path = self.root / '.tools/native/provisioned.json'
        pins = json.loads((self.root / 'tools/native-provision.json').read_text())
        with patch.object(loader, 'run', return_value=SimpleNamespace(stdout='LLVM version 24.0.2\n', stderr='')):
            custody = llvm_lipo.inspect(alias, provenance=evidence)
        with patch.object(native_tools, 'ROOT', self.root), \
                patch.object(provision, 'PREFIX', lock_path.parent), \
                patch.object(proof, 'toolchain_dir', return_value=rust), \
                patch.object(proof, 'cargo_home', return_value=cargo), \
                patch.object(proof, 'find_java_home', return_value=None), \
                patch.object(llvm_lipo, 'select', side_effect=AssertionError('release must not rediscover LLVM')):
            provision.record(pins, 'ios', requested, lipo_custody=custody)
            lock_bytes = lock_path.read_bytes()
            initial = json.loads(lock_bytes)
            self.assertEqual(initial['versions']['llvm-lipo'], '24.0.2')
            tools = native_tools.HostTools(requested)
            for key in requested:
                self.assertEqual(tools.provisioning[key]['versions'], {'llvm-lipo': '24.0.2'})
                self.assertEqual(initial['packaging_source'], tools.provisioning[key]['packaging_source'])
            doc = self.root / llvm_lipo.DOCUMENT
            self.assertEqual(doc.read_bytes(), proof.canonical(custody) + b'\n')
            dylib.write_bytes(b'dependency drift')
            provision.record(pins, 'python', ())
            narrowed = json.loads(lock_path.read_text())
            self.assertIsNone(narrowed['packaging_source'])
            self.assertNotIn('llvm-lipo', narrowed['versions'])
            self.assertFalse(set(requested) & narrowed['targets'].keys())
            archives = list(lock_path.parent.glob('provisioned-*.json'))
            self.assertEqual(len(archives), 1)
            self.assertEqual(archives[0].read_bytes(), lock_bytes)
            self.assertEqual(doc.read_bytes(), proof.canonical(custody) + b'\n')

    def test_provisioning_roundtrip_uses_existing_real_object_fixtures(self):
        binary = self.root / 'ignored-by-command-fixture'
        commands = []
        slices = {}

        def run(args, env):
            commands.append(args[1:])
            if args[1] == '-create':
                for archive in args[2:4]:
                    slices[archive.stem] = archive.read_bytes()
                    from native_audit import archive as inspect_archive
                    self.assertEqual(inspect_archive(slices[archive.stem])['architecture'], archive.stem)
                args[-1].write_bytes(b'controlled universal fixture')
            elif args[1] == '-archs':
                return SimpleNamespace(stdout='x86_64 arm64\n', stderr='')
            else:
                args[-1].write_bytes(slices[args[3]])
            return SimpleNamespace(stdout='', stderr='')

        with patch.object(loader, 'run', side_effect=run):
            llvm_lipo.probe(binary)
        self.assertEqual([command[0] if isinstance(command[0], str) else command[1] for command in commands],
                         ['-create', '-archs', '-thin', '-thin'])


if __name__ == '__main__':
    unittest.main()
