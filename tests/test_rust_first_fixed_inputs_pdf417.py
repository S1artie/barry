# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Metadata-only inventory replay; no writer, pixels, scanner or generation.

Tiny opaque files stand in for encoded image bytes. Current pure producer
schedules supply truth; no encoder or normalized-pixel claim is exercised.
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import random
import runpy
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
PROJECT_ROOT = ROOT
sys.path.insert(0, str(ROOT / "tests"))
import rust_first_fixed_inputs as fixed
from barry_testdata import _pdf417 as pdf


def hashed(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_bytes(fixed.canonical(value))


def writer():
    return {'schema_version': 1, 'name': 'zint', 'version': '2.15.0',
            'source_commit': '4896136bdbebb1a0908a5cc419513efa5bf4bf70',
            'source_archive_sha256': 'e7bdde26a4d7775dcb15172ae29cebf6c7503ac16b5e8793ab5919a12100e395',
            'binary_sha256': hashed(b'fixture writer identity'),
            'build': {'compiler': 'fixture', 'options': []}, 'linked_libraries': []}


def catalog():
    return {'version': 1, 'writer': writer(), 'witnesses': [
        {'rows': rows, 'columns': columns, 'ecc_codewords': checks, 'length': 1,
         'payload_hex': '80', 'matrix_sha256': hashed(f'{rows}/{columns}'.encode())}
        for rows, columns, checks in pdf.MICRO_SIZES]}


class FixedInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.root = Path(cls.temporary.name).resolve()
        source_paths = {name: f'tests/barry_testdata/{name}.py' for name in (
            '__init__', '_encoding', '_scenes', '_profiles', '_qr', '_damage', '_datamatrix', '_pdf417')}
        source_paths.update(images='src/python/src/barry/images.py', geometry='src/python/src/barry/geometry.py')
        sources = {}
        for name, relative in source_paths.items():
            destination = cls.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
            sources[name] = hashed(destination.read_bytes())
        profile_path = cls.root / 'tests/barry_testdata/default-profile.json'
        shutil.copyfile(PROJECT_ROOT / 'tests/barry_testdata/default-profile.json', profile_path)
        resolved = runpy.run_path(str(cls.root / source_paths['_profiles']))['resolve_profile'](
            json.loads(profile_path.read_bytes()))
        cls.cohorts, cls.manifest_hashes, cls.paths = [], {}, {}
        cls.references = {}
        for kind, count, _ in fixed.COHORTS + (('PDF417', 1000, ''), ('MICROPDF417', 1000, '')):
            contract = {'symbology': kind, 'count': count, 'seed': 0}
            if kind in pdf.SYMBOLOGIES:
                contract.update(generator_version=9, category_policy_version=2, phase_seed_version=1,
                                payload_policy_version=2, physical_damage_policy_version=1,
                                sources=sources, generation_profile=resolved, pdf417_encoder=writer(),
                                pdf417_coverage_version=2 if kind == 'PDF417' else 1,
                                environment={key: hashed(b'codec') if key == 'imaging_sha256' else 'fixture'
                                             for key in ('python_implementation', 'python_version', 'pillow_version',
                                                         'numpy_version', 'imaging_sha256', 'jpeg_version', 'zlib_version')})
                if kind == 'MICROPDF417':
                    contract['micropdf417_witness_catalog'] = catalog()
            fingerprint = hashed(fixed.canonical(contract))
            directory = cls.root / 'build/testdata' / kind.lower() / f'count-{count}-seed-0' / fingerprint
            (directory / 'images').mkdir(parents=True)
            cls.paths[kind] = directory
            streams = [random.Random(int.from_bytes(hashlib.sha256(fixed.canonical(
                [1, 0, kind, count, phase])).digest(), 'big')) for phase in ('content', 'scene', 'degradation')]
            entries = []
            for index in range(count):
                category = fixed.CATEGORIES[index % 10]
                image = f'images/{index:06d}' + ('.png' if category == 'clean' else '.jpg')
                reference_name = f'images/{index:06d}.json'
                image_bytes = f'opaque image {kind}/{index}'.encode()
                (directory / image).write_bytes(image_bytes)
                truth = {'symbology': kind, 'value': 'fixture', 'corners': [1, 1, 30, 1, 30, 20, 1, 20]}
                parameters = {}
                seeds = tuple(stream.getrandbits(128) for stream in streams)
                if kind in pdf.SYMBOLOGIES:
                    role = pdf.coverage(index, kind, catalog=contract.get('micropdf417_witness_catalog'))
                    payload, eci, encoding = pdf.scheduled_input(
                        index, seeds[0], kind, catalog=contract.get('micropdf417_witness_catalog'))
                    if kind == 'PDF417':
                        rows, columns, checks = 30, 10, role['ecc_codewords']
                    elif role['rows'] is not None:
                        rows, columns, checks = role['rows'], role['columns'], role['ecc_codewords']
                    else:
                        rows, columns, checks = next(size for size in reversed(pdf.MICRO_SIZES)
                                                     if size[1] == role['columns'])
                    truth.update(value=payload.decode(encoding) if encoding else None,
                                 payload_bytes_hex=payload.hex(), byte_length=len(payload), payload_sha256=hashed(payload),
                                 encoding=encoding, eci=eci, variant=role['variant'], rows=rows, columns=columns,
                                 bit_width=pdf.bit_width(role['variant'], columns), row_height=role['row_height'],
                                 ecc=role['ecc'], ecc_codewords=checks,
                                 ecc_semantics='size-dependent-codewords' if kind == 'MICROPDF417' else 'level-0-through-8')
                    parameters = {'encoding': deepcopy(truth), 'pdf417_coverage': role}
                elif kind == 'DATA_MATRIX':
                    # Shape alternates by cycle, independently of category.
                    parameters['encoding'] = {'rows': 16, 'columns': 16 if (index // 10) % 2 == 0 else 48}
                reference = {'schema_version': 1, 'kind': 'synthetic-barcode-reference', 'source': 'barry-synthetic',
                             'coverage': 'complete', 'coordinate_system': 'exif-normalized-grayscale-pixels',
                             'geometry_policy': 'full-body', 'contract_sha256': fingerprint,
                             'index': index, 'category': category,
                             'image': {'file': image, 'width': 64, 'height': 48,
                                       'source_sha512': hashlib.sha512(image_bytes).hexdigest(),
                                       'normalized_sha256': hashed(b'claimed normalized fixture')},
                             'recipe': {'content_seed': seeds[0], 'scene_seed': seeds[1],
                                        'degradation_seed': seeds[2], 'parameters': parameters}, 'objects': [truth]}
                write_json(directory / reference_name, reference)
                cls.references[kind, index] = reference
                entries.append({'index': index, 'category': category, 'image': image, 'reference': reference_name,
                                'image_sha256': hashed(image_bytes),
                                'reference_sha256': hashed((directory / reference_name).read_bytes())})
            manifest = {'schema_version': 1, 'kind': 'synthetic-barcode-dataset', 'status': 'complete',
                        'contract': contract, 'contract_sha256': fingerprint, 'entries': entries}
            write_json(directory / 'manifest.json', manifest)
            if kind not in pdf.SYMBOLOGIES:
                cls.cohorts.append((kind, count, fingerprint))
                if kind in fixed.MANIFEST_HASHES:
                    cls.manifest_hashes[kind] = hashed((directory / 'manifest.json').read_bytes())
        cls.cohort_patch = patch.object(fixed, 'COHORTS', tuple(cls.cohorts))
        cls.hash_patch = patch.object(fixed, 'MANIFEST_HASHES', cls.manifest_hashes)
        cls.cohort_patch.start()
        cls.hash_patch.start()
        cls.inventory = fixed.collect(cls.root, fixed.PDF417_SUITE, cls.paths['PDF417'], cls.paths['MICROPDF417'], source_root=cls.root)
        if cls.inventory['errors']:
            raise AssertionError(cls.inventory['errors'])
        cls.frozen = cls.root / 'inventory.json'
        write_json(cls.frozen, cls.inventory)

    @classmethod
    def tearDownClass(cls):
        cls.hash_patch.stop()
        cls.cohort_patch.stop()
        cls.temporary.cleanup()

    def replay(self, inventory):
        path = self.root / 'altered-inventory.json'
        write_json(path, inventory)
        return fixed.verify_inventory(path, self.root, source_root=self.root)

    def test_complete_parent_authentication_and_sparse_stratified_original_ids(self):
        result = fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
        self.assertEqual(sum(len(c['samples']) for c in result['cohorts']), 5800)
        self.assertEqual(len(result['schedule']), 4200)
        self.assertEqual(sum(len(c['members']) for c in result['cohorts']), 11613)
        for cohort in result['cohorts']:
            selected = cohort['selected_indices']
            expected = 1000 if cohort['symbology'] in pdf.SYMBOLOGIES else 200
            self.assertEqual(len(selected), expected)
            scheduled = [row for row in result['schedule'] if row['symbology'] == cohort['symbology']]
            self.assertEqual([row['index'] for row in scheduled], selected)
            for row in scheduled:
                self.assertEqual(row['image_id'], cohort['symbology'] + '/' + Path(cohort['samples'][row['index']]['image']['file']).name)
            if cohort['symbology'] in ('QR_CODE', 'DATA_MATRIX'):
                self.assertGreater(max(selected), 199)
                groups = defaultdict(list)
                for sample in cohort['samples']:
                    groups[sample['category'], sample.get('dm_shape', '')].append(sample)
                for population in groups.values():
                    ranked = sorted(population, key=lambda s: (hashed(s['image_id'].encode()), s['image_id']))
                    actual = [s['index'] for s in population if s['index'] in selected]
                    self.assertEqual(actual, sorted(s['index'] for s in ranked[:len(population) // 5]))
        self.assertTrue(any(s['truth']['value'] is None for s in result['cohorts'][-1]['samples']))

    def test_self_consistent_changed_selection_and_schedule_are_rejected(self):
        for change in ('remove', 'duplicate', 'renumber', 'identity', 'reselect'):
            altered = deepcopy(self.inventory)
            qr = next(c for c in altered['cohorts'] if c['symbology'] == 'QR_CODE')
            rows = [r for r in altered['schedule'] if r['symbology'] == 'QR_CODE']
            if change == 'remove':
                altered['schedule'].remove(rows[0])
            elif change == 'duplicate':
                altered['schedule'].append(deepcopy(rows[0]))
            elif change == 'renumber':
                rows[-1]['index'] = 199
            elif change == 'identity':
                rows[0]['image_id'] = 'QR_CODE/renamed.png'
            else:
                replacement = next(s for s in qr['samples'] if s['category'] == qr['samples'][rows[0]['index']]['category']
                                   and s['index'] not in qr['selected_indices'])
                qr['selected_indices'].remove(rows[0]['index'])
                qr['selected_indices'].append(replacement['index'])
                qr['selected_indices'].sort()
                rows[0].update(index=replacement['index'], image_id=replacement['image_id'])
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replay(altered)

    def test_frozen_normalized_identity_and_truth_cannot_be_rewritten(self):
        for change in ('normalized', 'bytes', 'member-path'):
            altered = deepcopy(self.inventory)
            sample = altered['cohorts'][-1]['samples'][0]
            if change == 'normalized':
                sample['image']['normalized_sha256'] = hashed(b'changed normalized identity')
            elif change == 'bytes':
                sample['truth']['payload_bytes_hex'] = '00'
            else:
                sample['image']['file'] = 'images/renamed.png'
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replay(altered)

    def test_unselected_parent_member_bytes_mtime_and_symlink_are_protected(self):
        qr = next(c for c in self.inventory['cohorts'] if c['symbology'] == 'QR_CODE')
        sample = next(s for s in qr['samples'] if s['index'] not in qr['selected_indices'])
        path = self.paths['QR_CODE'] / sample['image']['file']
        original, info = path.read_bytes(), path.stat()
        parent_info = path.parent.stat()
        try:
            path.write_bytes(b'x' * len(original))
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            with self.assertRaises(ValueError):
                fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
            path.write_bytes(original)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1))
            with self.assertRaises(ValueError):
                fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
            path.unlink()
            with self.assertRaises(ValueError):
                fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
            path.symlink_to(self.frozen)
            with self.assertRaises(ValueError):
                fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
        finally:
            if path.is_symlink():
                path.unlink()
            path.write_bytes(original)
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            os.utime(path.parent, ns=(parent_info.st_atime_ns, parent_info.st_mtime_ns))

    def test_current_source_and_profile_drift_are_rejected(self):
        for relative in ('tests/barry_testdata/_pdf417.py', 'tests/barry_testdata/default-profile.json'):
            path = self.root / relative
            original, info = path.read_bytes(), path.stat()
            try:
                path.write_bytes(original + b'\n')
                if relative.endswith('.json'):
                    changed = json.loads(original)
                    changed['geometry_level'] = (changed['geometry_level'] + 1) % 5
                    write_json(path, changed)
                with self.subTest(path=relative), self.assertRaises(ValueError):
                    fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
            finally:
                path.write_bytes(original)
                os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        contract = next(c['contract'] for c in self.inventory['cohorts'] if c['symbology'] == 'PDF417')
        sources, profile = fixed._producer_layout(self.root)
        for generator, runtime in (('src/barry/testdata', 'src/barry'),
                                   ('tests/barry_testdata', 'src/python'),
                                   ('tests/barry_testdata', 'src/python/src/barry')):
            with self.subTest(generator=generator, runtime=runtime), TemporaryDirectory() as temporary:
                archived = Path(temporary).resolve()
                for relative in (*sources.values(), profile):
                    historical = relative.replace('tests/barry_testdata/', generator + '/').replace(
                        'src/python/src/barry/', runtime + '/')
                    destination = archived / historical
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.root / relative, destination)
                # Each complete snapshot authenticates independently.
                fixed._current_contract(archived, contract)
                alternate = ('src/python/images.py' if runtime != 'src/python'
                             else 'src/python/src/barry/images.py')
                mixed = archived / alternate
                mixed.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / sources['images'], mixed)
                with self.assertRaisesRegex(ValueError, 'mixed, ambiguous or incomplete'):
                    fixed._current_contract(archived, contract)
                mixed.unlink()
                image = archived / f'{runtime}/images.py'
                original = image.read_bytes()
                image.write_bytes(original + b'\n')
                with self.assertRaisesRegex(ValueError, 'current producer source drift'):
                    fixed._current_contract(archived, contract)
                image.unlink()
                with self.assertRaisesRegex(ValueError, 'mixed, ambiguous or incomplete'):
                    fixed._current_contract(archived, contract)
                image.write_bytes(original)
                # Shared generator paths do not count as a second layout, but
                # two complete runtime trees always make a snapshot ambiguous.
                for relative in (*sources.values(), profile):
                    destination = archived / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.root / relative, destination)
                if runtime == 'src/python/src/barry':
                    for name in ('images', 'geometry'):
                        shutil.copyfile(self.root / sources[name], archived / f'src/python/{name}.py')
                with self.assertRaisesRegex(ValueError, 'mixed, ambiguous or incomplete'):
                    fixed._current_contract(archived, contract)
        with patch.object(fixed, 'ROOT', self.root):
            fixed._current_contract(self.root, contract)
        with TemporaryDirectory() as temporary:
            archived = Path(temporary).resolve()
            for relative in (*sources.values(), profile):
                flat = relative.replace('src/python/src/barry/', 'src/python/')
                destination = archived / flat
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / relative, destination)
            with patch.object(fixed, 'ROOT', archived), \
                 self.assertRaisesRegex(ValueError, 'current checkout requires the nested'):
                fixed._current_contract(archived, contract)

    def test_pdf_truth_semantic_tampering_rejected_without_rendering(self):
        for kind, index in (('PDF417', 0), ('PDF417', 1), ('MICROPDF417', 0), ('MICROPDF417', 350)):
            reference = self.references[kind, index]
            contract = next(c['contract'] for c in self.inventory['cohorts'] if c['symbology'] == kind)
            seeds = tuple(reference['recipe'][k] for k in ('content_seed', 'scene_seed', 'degradation_seed'))
            fixed._pdf_truth(reference, contract, seeds)
            for field, value in (('payload_bytes_hex', '00'), ('eci', 26), ('variant', 'compact' if kind == 'MICROPDF417' else 'micro'),
                                 ('ecc_codewords', 1), ('rows', 2), ('value', 'invented text')):
                altered = deepcopy(reference)
                altered['objects'][0][field] = value
                altered['recipe']['parameters']['encoding'][field] = value
                with self.subTest(kind=kind, index=index, field=field), self.assertRaises(ValueError):
                    fixed._pdf_truth(altered, contract, seeds)

    def test_failed_inventory_and_unknown_suite_are_not_replayable(self):
        for changes in ({'status': 'failed'}, {'suite': 'invented-suite'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.replay({**self.inventory, **changes})

    def test_legacy_default_shape_and_full_matrix_parents_are_preserved(self):
        result = fixed.collect(self.root, source_root=self.root)
        self.assertEqual(result['errors'], [])
        self.assertNotIn('suite', result)
        self.assertNotIn('schedule', result)
        self.assertEqual(sum(len(c['samples']) for c in result['cohorts']), 3800)
        self.assertTrue(all(c['count'] == 1000 for c in result['cohorts'][-2:]))
        self.replay(result)

    def test_missing_extra_and_incomplete_parent_inputs_fail_closed(self):
        directory = self.paths['PDF417']
        manifest_path = directory / 'manifest.json'
        manifest_bytes, manifest_stat = manifest_path.read_bytes(), manifest_path.stat()
        directory_stat = directory.stat()
        extra = directory / 'extra.bin'
        try:
            extra.write_bytes(b'unowned')
            with self.assertRaises(ValueError):
                fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
            extra.unlink()
            for change in ('incomplete', 'missing-entry', 'wrong-producer', 'wrong-profile', 'old-coverage'):
                manifest = json.loads(manifest_bytes)
                if change == 'incomplete':
                    manifest['status'] = 'building'
                elif change == 'missing-entry':
                    manifest['entries'].pop()
                elif change == 'wrong-producer':
                    manifest['contract']['generator_version'] = 8
                elif change == 'wrong-profile':
                    manifest['contract']['generation_profile']['input']['profile_version'] = 4
                else:
                    manifest['contract']['pdf417_coverage_version'] = 1
                manifest['contract_sha256'] = hashed(fixed.canonical(manifest['contract']))
                write_json(manifest_path, manifest)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    fixed.verify_inventory(self.frozen, self.root, source_root=self.root)
        finally:
            if extra.exists():
                extra.unlink()
            manifest_path.write_bytes(manifest_bytes)
            os.utime(manifest_path, ns=(manifest_stat.st_atime_ns, manifest_stat.st_mtime_ns))
            os.utime(directory, ns=(directory_stat.st_atime_ns, directory_stat.st_mtime_ns))

    def test_inventory_symlink_and_duplicate_json_keys_are_rejected(self):
        path = self.root / 'inventory-link.json'
        path.symlink_to(self.frozen)
        try:
            with self.assertRaises(ValueError):
                fixed.verify_inventory(path, self.root, source_root=self.root)
        finally:
            path.unlink()
        with self.assertRaises(ValueError):
            fixed.parse_json(b'{"suite":"pdf417-rust-localized-v1","suite":"rust-first-localized-v1"}')

    def test_cli_freeze_is_exclusive_and_verify_uses_declared_suite(self):
        output = self.root / 'cli-inventory.json'
        argv = ['rust_first_fixed_inputs.py', 'freeze', '--data-root', str(self.root),
                '--source-root', str(self.root), '--suite', fixed.PDF417_SUITE,
                '--pdf417-dataset', str(self.paths['PDF417']),
                '--micropdf417-dataset', str(self.paths['MICROPDF417']), '--output', str(output)]
        with patch.object(sys, 'argv', argv):
            self.assertEqual(fixed.main(), 0)
        original = output.read_bytes()
        with patch.object(sys, 'argv', argv), self.assertRaises(FileExistsError):
            fixed.main()
        self.assertEqual(output.read_bytes(), original)
        with patch.object(sys, 'argv', ['rust_first_fixed_inputs.py', 'verify',
                                       '--data-root', str(self.root), '--source-root', str(self.root),
                                       '--inventory', str(output)]):
            self.assertEqual(fixed.main(), 0)


if __name__ == '__main__':
    unittest.main()
