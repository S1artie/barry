# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Real file mutations exercise runtime cohort identity, not reader mock replies."""
from contextlib import contextmanager
import hashlib
from pathlib import Path, PurePosixPath
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

import qualification_runtime as runtime


@contextmanager
def runtime_packages(root):
    """Small installed-distribution metadata; actual source/native/data bytes."""
    distributions, specs = {}, {}
    for name, module in (('Pillow', 'PIL'), ('numpy', 'numpy')):
        package = root / module
        package.mkdir()
        origin = package / '__init__.py'
        origin.write_text('VALUE = 1\n')
        native = root / (module + '.libs') / 'kernel.dylib'
        native.parent.mkdir()
        native.write_bytes(b'original numerical runtime bytes')
        metadata = root / (name + '-1.0.dist-info')
        metadata.mkdir()
        (metadata / 'METADATA').write_text('Name: ' + name + '\nVersion: 1.0\n')
        (metadata / 'RECORD').write_text('installed owned files\n')
        files = [PurePosixPath(path.relative_to(root).as_posix()) for path in
                 (origin, native, metadata / 'METADATA', metadata / 'RECORD')]
        distributions[name] = SimpleNamespace(
            version='1.0', files=files, locate_file=lambda path: root / str(path))
        specs[module] = SimpleNamespace(origin=str(origin), submodule_search_locations=[str(package)])
    with patch.object(runtime.importlib.metadata, 'distribution', side_effect=distributions.__getitem__), \
            patch.object(runtime.importlib.util, 'find_spec', side_effect=specs.__getitem__):
        yield specs


def identity_hash(value):
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class RuntimePackageIdentityTests(unittest.TestCase):
    def test_same_version_source_or_native_replacement_invalidates_old_cohort(self):
        for changed in ('numpy/__init__.py', 'numpy.libs/kernel.dylib'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                with runtime_packages(root):
                    before = runtime.package_runtime_identity()
                    (root / changed).write_bytes(b'different installed code, same distribution version')
                    after = runtime.package_runtime_identity()
                    self.assertEqual(before['numpy']['version'], after['numpy']['version'])
                    self.assertNotEqual(identity_hash(before), identity_hash(after))

    def test_import_caches_are_stable_but_new_native_members_are_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_packages(root):
                before = runtime.package_runtime_identity()
                cache = root / 'numpy/__pycache__/__init__.cpython-test.pyc'
                cache.parent.mkdir()
                cache.write_bytes(b'ordinary import-generated cache')
                self.assertEqual(identity_hash(before), identity_hash(runtime.package_runtime_identity()))
                (root / 'numpy.libs/new-kernel.dylib').write_bytes(b'new loadable native code')
                self.assertNotEqual(identity_hash(before), identity_hash(runtime.package_runtime_identity()))

    def test_same_bytes_at_a_shadowed_import_origin_are_not_the_installed_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with runtime_packages(root) as specs:
                foreign = root / 'foreign/numpy'
                foreign.mkdir(parents=True)
                (foreign / '__init__.py').write_bytes((root / 'numpy/__init__.py').read_bytes())
                specs['numpy'] = SimpleNamespace(origin=str(foreign / '__init__.py'),
                                                 submodule_search_locations=[str(foreign)])
                with self.assertRaises(ValueError):
                    runtime.package_runtime_identity()


if __name__ == '__main__':
    unittest.main()
