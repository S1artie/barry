# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the printed recipes and shipped checkers in private, spaced paths."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import release_packages
import sdk_integrity

VERSION = '7.4.12'
SUFFIX = '-202612221010-a12bc34-testsFailed'
POSIX = os.name == 'posix'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(root):
    manifest = root / 'MANIFEST.json'
    data = dict(schema_version=1, package='native', version=VERSION, status='failed',
                suites=['unit'], producer='linux-arm64', publication_sha256='0' * 64,
                run_id='20261222T101000Z-a12bc34', files={})
    for path in root.rglob('*'):
        if path == manifest:
            continue
        fact = dict(kind='dir', mode=stat.S_IMODE(path.stat().st_mode) if POSIX else 0o755)
        if path.is_file():
            fact.update(kind='file', size=path.stat().st_size, sha256=digest(path))
        data['files'][path.relative_to(root).as_posix()] = fact
    manifest.write_bytes(json.dumps(data, sort_keys=True, separators=(',', ':')).encode() + b'\n')
    if POSIX:
        manifest.chmod(0o644)


class DetachedSDK(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='SDK input '))).resolve()
        self.root = self.base / 'verified reference' / f'barry-native-{VERSION}'
        self.root.mkdir(parents=True)
        if POSIX:
            self.root.chmod(0o755)
        for name, body in sdk_integrity.files().items():
            (self.root / name).write_bytes(body)
        shutil.copyfile(TOOLS / 'verify_sdk.py', self.root / 'verify.py')
        (self.root / 'empty folder').mkdir()
        (self.root / '.hidden').mkdir()
        (self.root / '.hidden/raw bytes').write_bytes(b'\x00\xff\r\n')
        seal(self.root)


class InventoryTests(DetachedSDK):
    def setUp(self):
        super().setUp()
        self.copy = self.base / 'other copy' / self.root.name
        shutil.copytree(self.root, self.copy)
        self.file = self.copy / '.hidden/raw bytes'
        self.manifest = self.copy / 'MANIFEST.json'

    def check_inventory(self, root, *, valid=False):
        commands = [[sys.executable, '-I', '-B', self.root / 'verify.py']]
        if POSIX and shutil.which('perl'):
            commands.append(['sh', self.root / 'verify.sh'])
        if not POSIX and shutil.which('pwsh'):
            commands.append(['pwsh', '-NoProfile', '-File', self.root / 'verify.ps1'])
        for command in commands:
            with self.subTest(checker=command[0], root=root):
                result = subprocess.run([*command, *([root] if root else [])], cwd=self.base,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode == 0, valid, result.stderr + result.stdout)
                if valid:
                    self.assertIn('Inventory matches', result.stdout)
                    self.assertIn('failed', result.stdout)
                else:
                    self.assertTrue(result.stderr, result.stdout)

    def test_detached_and_fresh_trees_and_same_length_change(self):
        self.check_inventory(None, valid=True)
        self.check_inventory(self.copy, valid=True)
        self.file.write_bytes(b'\x00\xfe\r\n')
        self.check_inventory(self.copy)
        self.file.write_bytes(b'\x00')
        self.check_inventory(self.copy)

    def test_wrong_root_missing_and_unlisted_directories(self):
        wrong = self.copy.rename(self.copy.with_name('barry-native-7.4.11'))
        self.check_inventory(wrong)
        wrong.rename(self.copy)
        extra = self.copy / '.extra'
        extra.mkdir()
        self.check_inventory(self.copy)
        extra.rmdir()
        (self.copy / 'empty folder').rmdir()
        self.check_inventory(self.copy)
        (self.copy / 'empty folder').mkdir()
        self.file.unlink()
        self.check_inventory(self.copy)

    def test_resealed_working_tree_cannot_supply_a_checker_or_manifest(self):
        marker = self.base / 'executed'
        (self.copy / 'verify.py').write_text("open('executed', 'w').close()")
        (self.copy / 'verify.sh').write_text('touch executed')
        (self.copy / 'verify.ps1').write_text('New-Item executed')
        seal(self.copy)
        self.check_inventory(self.copy)
        self.assertFalse(marker.exists())

    def test_malformed_or_escaping_manifest_path(self):
        original = self.manifest.read_bytes()
        for replacement in (b'../outside', b'/etc/passwd', b'a\\\\b', b'COM1.txt', b'./.hidden/raw bytes'):
            with self.subTest(path=replacement):
                self.manifest.write_bytes(original.replace(b'.hidden/raw bytes', replacement))
                self.check_inventory(self.copy)
        self.manifest.write_bytes(original.replace(b'"files":', b'"files":{},"files":'))
        self.check_inventory(self.copy)

    def test_duplicate_key_cannot_hide_a_different_inventory(self):
        manifest = self.root / 'MANIFEST.json'
        manifest.write_bytes(manifest.read_bytes().replace(b'"files":', b'"files":{},"files":'))
        self.check_inventory(None)

    @unittest.skipUnless(POSIX, 'nonportable names representable on POSIX')
    def test_nonportable_name_even_when_listed_in_manifest(self):
        original = self.root / '.hidden/raw bytes'
        for leaf in ('COM1.txt', 'path\\\\escape', '.git', 'trailing.'):
            with self.subTest(leaf=leaf):
                renamed = original.rename(original.with_name(leaf))
                seal(self.root)
                self.check_inventory(None)
                renamed.rename(original)

    def test_external_hard_link_with_identical_bytes(self):
        os.link(self.file, self.base / 'outside')
        self.check_inventory(self.copy)

    @unittest.skipUnless(POSIX, 'Unix modes and symlinks')
    def test_root_manifest_file_and_directory_modes_and_links(self):
        for path in (self.copy, self.manifest, self.file, self.copy / '.hidden'):
            with self.subTest(member=path):
                mode = stat.S_IMODE(path.stat().st_mode)
                path.chmod(mode ^ stat.S_IWGRP)
                self.check_inventory(self.copy)
                path.chmod(mode)
                outside = path.rename(self.base / 'outside')
                path.symlink_to(outside, target_is_directory=outside.is_dir())
                self.check_inventory(self.copy)
                path.unlink()
                outside.rename(path)

    @unittest.skipUnless(POSIX, 'named pipes')
    def test_nonregular_entry_is_not_opened(self):
        self.file.unlink()
        os.mkfifo(self.file)
        self.check_inventory(self.copy)

    @unittest.skipUnless(os.name == 'nt', 'Windows junctions')
    def test_windows_junction_without_symlink_privilege(self):
        for path in (self.copy, self.copy / '.hidden'):
            outside = path.rename(self.base / 'outside')
            subprocess.run(['cmd', '/c', 'mklink', '/J', path, outside], check=True, capture_output=True)
            self.check_inventory(self.copy)
            path.rmdir()
            outside.rename(path)


@unittest.skipUnless(POSIX or shutil.which('pwsh'), 'PowerShell 7.4+ required on Windows')
class DownloadTests(DetachedSDK):
    def setUp(self):
        super().setUp()
        self.downloads = self.base / 'single download'
        self.downloads.mkdir()
        names, _, _ = release_packages.asset_names(VERSION, tested=True, suffix=SUFFIX)
        self.archive = self.downloads / names['native']
        self.sums = self.downloads / release_packages.companions(VERSION, SUFFIX)[1]
        self.dest = self.downloads / 'Barry SDK'
        language = 'sh' if POSIX else 'powershell'
        self.script = sdk_integrity.overview(VERSION, SUFFIX).split(f'```{language}\n')[1].split('```')[0]
        self.archive.write_bytes(b'download bytes')
        self.row = self.checksum(self.archive)
        self.sums.write_bytes(self.row)

    @staticmethod
    def checksum(path):
        return f'{digest(path)}  {path.name}\n'.encode()

    def run_recipe(self, *, valid=False, check_only=False, script=None):
        script = script or self.script
        if check_only:
            script = script.replace("'Barry SDK'", "''")
        if POSIX:
            command = ['sh', '-c', script]
        else:
            command = ['pwsh', '-NoProfile', '-NonInteractive', '-Command', script]
        result = subprocess.run(command, cwd=self.downloads, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, valid, result.stdout + result.stderr)
        if valid:
            self.assertIn('Verified', result.stdout)
        else:
            self.assertTrue(result.stderr, result.stdout)

    def test_exact_row_without_other_downloads_and_graphical_check_only(self):
        self.sums.write_bytes(self.row + self.row.replace(b'.tar.zst', b'.tar.zst.old'))
        self.run_recipe(valid=True, check_only=True)
        self.assertFalse(self.dest.exists())
        for bad in (b'', self.row * 2, self.row.replace(b'native', b'Native'), self.row[1:],
                    self.row.replace(b'  ', b'  ../'), self.row.replace(b'.tar.zst', b'.tar.zst.old'),
                    self.row + self.row.replace(b'  ', b'   '), b'0' * 64 + self.row[64:]):
            with self.subTest(checksums=bad):
                self.sums.write_bytes(bad)
                self.run_recipe()
                self.assertFalse(self.dest.exists())

    @unittest.skipUnless(shutil.which('ssh-keygen'), 'OpenSSH 8.2+ required')
    def test_signature_verified_over_unchanged_bytes_with_pinned_public_key(self):
        key = self.base / 'disposable key'
        other = self.base / 'different key'
        for path in (key, other):
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', path], check=True)
        signature = self.base / 'external signature'
        signature.write_bytes(subprocess.run(['ssh-keygen', '-Y', 'sign', '-n', 'barry-downloads', '-f', key],
                                             input=self.row, capture_output=True, check=True).stdout)
        pin = self.base / 'trusted signers'
        if POSIX:
            script = self.script.replace("sig=''", f"sig='{signature}'").replace('/trusted/allowed_signers', f"'{pin}'")
        else:
            script = self.script.replace("$sig = ''", f"$sig = '{signature}'").replace(r'C:\trusted\allowed_signers', str(pin))
        pin.write_bytes(b'barry-release ' + key.with_suffix('.pub').read_bytes())
        self.run_recipe(script=script, valid=True, check_only=True)
        pin.write_bytes(b'barry-release ' + other.with_suffix('.pub').read_bytes())
        self.run_recipe(script=script)
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(shutil.which('unzip') if POSIX else shutil.which('7z'), 'ZIP extractor required')
    def test_framework_only_and_existing_destination(self):
        framework = self.downloads / release_packages.companions(VERSION, SUFFIX)[0]
        with zipfile.ZipFile(framework, 'x') as archive:
            archive.writestr('Barry.xcframework/Info.plist', b'original')
        self.sums.write_bytes(self.checksum(framework))
        script = self.script.replace(self.archive.name, framework.name)
        self.run_recipe(valid=True, script=script)
        payload = self.dest / 'Barry.xcframework/Info.plist'
        self.assertEqual(payload.read_bytes(), b'original')
        payload.write_bytes(b'already here')
        self.run_recipe(script=script)
        self.assertEqual(payload.read_bytes(), b'already here')

    @unittest.skipUnless(shutil.which('zstd') if POSIX else shutil.which('7z'), 'SDK extractor required')
    def test_scripted_extraction_with_hidden_bytes_empty_directories_and_local_windows_zip(self):
        tar = self.base / 'SDK source.tar'
        with tarfile.open(tar, 'w') as stream:
            stream.add(self.root, arcname=self.root.name)
        if shutil.which('zstd'):
            self.archive.write_bytes(subprocess.run(['zstd', '-qc', tar], capture_output=True, check=True).stdout)
        elif sys.version_info >= (3, 14):
            from compression import zstd
            self.archive.write_bytes(zstd.compress(tar.read_bytes()))
        else:
            self.skipTest('Creating the SDK fixture needs zstd or Python 3.14+')
        self.sums.write_bytes(self.checksum(self.archive))
        script = self.script.replace('$makeZip = $false', '$makeZip = $true')
        self.run_recipe(valid=True, script=script)
        roots = [self.dest / self.root.name]
        if not POSIX:
            roots.append(self.dest / 'ZIP check' / self.root.name)
            with zipfile.ZipFile(self.dest / f'{self.root.name}.local.zip') as archive:
                self.assertEqual(archive.read(f'{self.root.name}/.hidden/raw bytes'), b'\x00\xff\r\n')
        for root in roots:
            self.assertEqual((root / '.hidden/raw bytes').read_bytes(), b'\x00\xff\r\n')
            self.assertTrue((root / 'empty folder').is_dir())
            self.assertEqual(digest(root / 'MANIFEST.json'), digest(self.root / 'MANIFEST.json'))
            if POSIX and shutil.which('perl'):
                subprocess.run(['sh', root / 'verify.sh'], cwd=self.downloads, check=True, capture_output=True)
