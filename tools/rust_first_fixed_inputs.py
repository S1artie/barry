#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Metadata-only fixed-cohort freeze/replay. Never imports Barry or an encoder.

Freeze (exclusive output): python3 tools/rust_first_fixed_inputs.py freeze --output PATH
Replay: python3 tools/rust_first_fixed_inputs.py verify --inventory PATH
The opt-in pdf417-rust-localized-v1 suite authenticates current producer sources
and PDF truth, freezes 5800 parent images and schedules 4200 original identities.
It requires --pdf417-dataset and --micropdf417-dataset; it never generates pixels.
Paths default to the public checkout; historical data/source roots are explicit.
Normalized pixel hashes are authenticated reference claims, not recomputed pixels.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import runpy
import stat
import sys

COHORTS = (
    ('EAN_13', 200, '7b0b07a2e766b0f253840b2f1cc732a61e9f1552344e8bedd433966752978758'),
    ('EAN_8', 200, 'e087c077b93b303bbecd7ad669de7515b929c3f9ce2e8ef8a4c3e95ff74634ec'),
    ('UPC_A', 200, '13ce75c892094baf51b551d13cfbbcd0180731aa26ee34e98c571671d5816209'),
    ('UPC_E', 200, '3acac013bf93cd41b0e3395f1aec0c043624ab41adeb73aebb8aedca18920607'),
    ('CODE_128', 200, '079efc1f99426e50c855385f6c99a217b3d30694e87a02235f3d609b3e9d3249'),
    ('CODE_39', 200, '1a6a17fd7bd34544a8d32c5ee0ebd67becbb0baf206a047575434c2c8644757b'),
    ('CODE_93', 200, 'a522cf9312b4418eec0123aee6854272e1b419c8e5f67fecbb57e8a9b3201637'),
    ('ITF', 200, '3392c4cacd0d7910154837cef3994bc9e5428636059ab0e387cd01c8ddfb88a5'),
    ('ITF_14', 200, 'c4f7c34e316ac3342427bbe2edfc07bc53f1ad13a1f66556e8e3c3b9cabf60a5'),
    ('QR_CODE', 1000, '6ac310ec4d8978540074bcd6a967b42e53d9a7838121ebbdfc4303e5c644fc32'),
    ('DATA_MATRIX', 1000, 'a76c692047135a7bc1ecfcf0f6fe89ba403732760e436a796300e9e57d553952'),
)
MANIFEST_HASHES = {
    'QR_CODE': '88ccadfaa654e13580e62ba05b243e09ac4bcb54fed1ea5a7ec4b30bb2b8c020',
    'DATA_MATRIX': 'd6771c821894713a7ead7fc572114eaaa046cf76e7e9d0ec2fd057fec3b77d51',
}
DEFAULT_INVENTORY = 'build/fixed-inputs.json'
CATEGORIES = ('clean', 'clean', 'packaging', 'motion-blur', 'defocus', 'low-light',
              'overexposure', 'jpeg-artifacts', 'uneven-light', 'combined')
ROOT = Path(__file__).resolve().parents[1]
LEGACY_SUITE = 'rust-first-localized-v1'
PDF417_SUITE = 'pdf417-rust-localized-v1'
SUITES = (LEGACY_SUITE, PDF417_SUITE)
MICRO_SIZES = tuple((rows, columns, ecc) for columns, rows_list, ecc_list in (
    (1, (11, 14, 17, 20, 24, 28), (7, 7, 7, 8, 8, 8)),
    (2, (8, 11, 14, 17, 20, 23, 26), (8, 9, 9, 10, 11, 13, 15)),
    (3, (6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
    (4, (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (8, 12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
) for rows, ecc in zip(rows_list, ecc_list))


def parse_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f'duplicate JSON key: {key}')
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError(f'nonfinite JSON value: {value}')

    return json.loads(data, object_pairs_hook=unique, parse_constant=nonfinite)


def _path(root, path):
    path = Path(path)
    path = path if path.is_absolute() else root / path
    require('..' not in path.parts, f'parent traversal forbidden: {path}')
    no_links(path)
    return path.absolute()


def _stored_path(root, path):
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def _writer_identity(writer):
    require(type(writer) is dict and set(writer) == {
        'schema_version', 'name', 'version', 'source_commit', 'source_archive_sha256',
        'binary_sha256', 'build', 'linked_libraries'}, 'invalid writer identity')
    require(type(writer['schema_version']) is int and writer['schema_version'] == 1
            and writer['name'] == 'zint' and writer['version'] == '2.15.0'
            and writer['source_commit'] == '4896136bdbebb1a0908a5cc419513efa5bf4bf70'
            and writer['source_archive_sha256'] == 'e7bdde26a4d7775dcb15172ae29cebf6c7503ac16b5e8793ab5919a12100e395',
            'incompatible pinned PDF writer')
    digest(writer['binary_sha256'])
    build = writer['build']
    require(type(build) is dict and set(build) == {'compiler', 'options'}
            and isinstance(build['compiler'], str) and build['compiler']
            and type(build['options']) is list
            and all(isinstance(option, str) for option in build['options']),
            'invalid writer build provenance')
    require(type(writer['linked_libraries']) is list, 'invalid writer libraries')
    paths = set()
    for library in writer['linked_libraries']:
        require(type(library) is dict and set(library) == {'path', 'sha256'}
                and isinstance(library['path'], str) and library['path']
                and Path(library['path']).name == library['path']
                and library['path'] not in paths, 'invalid writer library')
        paths.add(library['path'])
        digest(library['sha256'])


def _producer_layout(source_root):
    """Select one complete producer layout; never fill gaps from another tree."""
    modules = ('__init__', '_encoding', '_scenes', '_profiles', '_qr', '_damage',
               '_datamatrix', '_pdf417')
    layouts = []
    for generator, runtime in (('tests/barry_testdata', 'src/python/src/barry'),
                               ('tests/barry_testdata', 'src/python'),
                               ('src/barry/testdata', 'src/barry')):
        sources = {name: f'{generator}/{name}.py' for name in modules}
        sources.update(images=f'{runtime}/images.py', geometry=f'{runtime}/geometry.py')
        profile = f'{generator}/default-profile.json'
        members = frozenset((*sources.values(), profile))
        present = frozenset(name for name in members if _path(source_root, name).exists())
        layouts.append((sources, profile, members, present))
    candidates = [layout for layout in layouts if layout[2] == layout[3]]
    require(len(candidates) == 1, 'mixed, ambiguous or incomplete producer source layout')
    selected = candidates[0]
    # Flat and nested snapshots share generator files, not runtime files.
    require(all(layout[3] <= selected[2] for layout in layouts),
            'mixed, ambiguous or incomplete producer source layout')
    if Path(source_root).resolve() == ROOT.resolve():
        require(selected is layouts[0], 'current checkout requires the nested producer source layout')
    return selected[0], selected[1]


def _current_contract(source_root, contract):
    """Authenticate producer bytes and resolved policy without importing Barry."""
    symbology = contract['symbology']
    required = {'generator_version', 'symbology', 'count', 'seed', 'category_policy_version',
                'phase_seed_version', 'payload_policy_version', 'generation_profile', 'sources',
                'physical_damage_policy_version', 'environment', 'pdf417_encoder', 'pdf417_coverage_version'}
    if symbology == 'MICROPDF417':
        required.add('micropdf417_witness_catalog')
    require(set(contract) == required, 'invalid current PDF contract keys')
    for key, expected in (('generator_version', 9), ('category_policy_version', 2),
                          ('phase_seed_version', 1), ('payload_policy_version', 2),
                          ('physical_damage_policy_version', 1),
                          ('pdf417_coverage_version', 2 if symbology == 'PDF417' else 1)):
        require(type(contract[key]) is int and contract[key] == expected, f'incompatible {key}')
    source_paths, profile_name = _producer_layout(source_root)
    require(set(contract['sources']) == set(source_paths), 'invalid current producer source inventory')
    for name, path in source_paths.items():
        _, record = read_member(_path(source_root, path))
        require(record['sha256'] == digest(contract['sources'][name]), f'current producer source drift: {path}')
    # _profiles is explicitly stdlib-only. Loading it directly avoids importing
    # the source-only generator (and encoders, Pillow, NumPy or native code).
    profile_path = _path(source_root, source_paths['_profiles'])
    profile = runpy.run_path(str(profile_path))['resolve_profile']
    raw, _ = read_member(_path(source_root, profile_name))
    default = parse_json(raw)
    require(default['profile_version'] == 5 and contract['generation_profile'] == profile(default),
            'current default profile drift')
    environment = contract['environment']
    require(type(environment) is dict and set(environment) == {
        'python_implementation', 'python_version', 'pillow_version', 'numpy_version',
        'imaging_sha256', 'jpeg_version', 'zlib_version'}
        and all(isinstance(value, str) and value for value in environment.values()),
        'invalid codec environment')
    digest(environment['imaging_sha256'])
    _writer_identity(contract['pdf417_encoder'])
    if symbology == 'MICROPDF417':
        catalog = contract['micropdf417_witness_catalog']
        require(type(catalog) is dict and set(catalog) == {'version', 'writer', 'witnesses'}
                and type(catalog['version']) is int and catalog['version'] == 1
                and catalog['writer'] == contract['pdf417_encoder']
                and len(catalog['witnesses']) == len(MICRO_SIZES), 'invalid Micro witness catalog')
        for witness, (rows, columns, checks) in zip(catalog['witnesses'], MICRO_SIZES):
            require(set(witness) == {'rows', 'columns', 'ecc_codewords', 'length', 'payload_hex', 'matrix_sha256'}
                    and all(type(witness[key]) is int for key in ('rows', 'columns', 'ecc_codewords', 'length'))
                    and (witness['rows'], witness['columns'], witness['ecc_codewords']) == (rows, columns, checks)
                    and 1 <= witness['length'] <= 150
                    and witness['payload_hex'] == bytes(128 + i % 128 for i in range(witness['length'])).hex(),
                    'invalid Micro witness')
            digest(witness['matrix_sha256'])


def _pdf_truth(reference, contract, seeds):
    """Check byte/control/layout truth against the current deterministic recipe."""
    index, symbology = reference['index'], contract['symbology']
    recipe, truth = reference['recipe'], reference['objects'][0]
    require(tuple(recipe[key] for key in ('content_seed', 'scene_seed', 'degradation_seed')) == seeds,
            f'recipe seed mismatch: {index}')
    cycle, slot = divmod(index, 10)
    if symbology == 'PDF417':
        role = {'policy_version': 2, 'variant': ('full', 'compact')[(cycle + slot) % 2],
                'rows': None, 'columns': None, 'ecc': (2, 3, 4)[(cycle + slot) % 3],
                'ecc_codewords': 2 ** ((2, 3, 4)[(cycle + slot) % 3] + 1),
                'row_height': (3, 4)[(cycle + slot // 2) % 2],
                'role': ('digits', 'text')[(cycle + slot // 2) % 2]}
        rng = random.Random(f'pdf417-payload-v2:{seeds[0]}')
        alphabet = b'0123456789' if role['role'] == 'digits' else b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 /:-'
        length = rng.randint(24, 96)
        payload = bytes(rng.choice(alphabet.replace(b' ', b'') if i in (0, length - 1) else alphabet)
                        for i in range(length))
        eci, encoding = None, 'ascii'
    else:
        role = {'policy_version': 1, 'variant': 'micro', 'rows': None,
                'columns': 1 + (cycle + slot) % 4, 'ecc': None,
                'row_height': (2, 3, 4)[(cycle + slot) % 3],
                'role': ('digits', 'text', 'latin1', 'utf8', 'controls', 'binary')[(cycle + slot) % 6],
                'witness_index': None}
        if cycle < 34:
            rows, columns, checks = MICRO_SIZES[cycle]
            role.update(rows=rows, columns=columns, ecc_codewords=checks, role='size-witness', witness_index=cycle)
            payload = bytes.fromhex(contract['micropdf417_witness_catalog']['witnesses'][cycle]['payload_hex'])
            eci, encoding = None, None
        else:
            rng = random.Random(f'pdf417-payload-v1:{seeds[0]}')
            capacity = {1: 20, 2: 37, 3: 82, 4: 126}[role['columns']]
            budget = max(1, min(300, (capacity - 8) // 2))
            kind = role['role']
            eci, encoding = None, 'ascii'
            if kind == 'digits':
                payload = bytes(rng.choice(b'0123456789') for _ in range(rng.randint(1, budget * 2)))
            elif kind == 'text':
                payload = bytes(rng.choice(b'aBCdef0123 /:-_') for _ in range(rng.randint(1, budget)))
            elif kind == 'latin1':
                payload, eci, encoding = b'\xe9' * max(1, min(16, budget)), 3, 'iso-8859-1'
            elif kind == 'utf8':
                payload, eci, encoding = b'\xc3\xa9' * max(1, min(16, budget // 2)), 26, 'utf-8'
            elif kind == 'controls':
                payload = (b'\x00\t\n\x1d' * ((budget + 3) // 4))[:min(16, budget)]
            else:
                payload, encoding = bytes((0, 255, 128, 29, 1, 254))[:max(1, min(6, budget))], None
    require(recipe['parameters']['pdf417_coverage'] == role, f'PDF coverage recipe mismatch: {index}')
    expected = {'payload_bytes_hex': payload.hex(), 'byte_length': len(payload),
                'payload_sha256': hashlib.sha256(payload).hexdigest(), 'eci': eci, 'encoding': encoding,
                'value': payload.decode(encoding, errors='strict') if encoding else None,
                'variant': role['variant'], 'row_height': role['row_height'], 'ecc': role['ecc'],
                'ecc_semantics': 'size-dependent-codewords' if symbology == 'MICROPDF417' else 'level-0-through-8'}
    require(all(type(truth[key]) is type(value) and truth[key] == value for key, value in expected.items()),
            f'PDF exact truth mismatch: {index}')
    rows, columns, checks = truth['rows'], truth['columns'], truth['ecc_codewords']
    require(all(type(value) is int for value in (rows, columns, checks, truth['bit_width'])),
            f'invalid PDF dimensions: {index}')
    if symbology == 'MICROPDF417':
        require((rows, columns, checks) in MICRO_SIZES and columns == role['columns']
                and (role['rows'] is None or rows == role['rows']), f'invalid Micro layout: {index}')
        bit_width = 17 * columns + 21 + (10 if columns >= 3 else 0)
    else:
        require(3 <= rows <= 90 and 1 <= columns <= 30 and rows * columns <= 928
                and checks == role['ecc_codewords'] and rows * columns >= checks + 2,
                f'invalid PDF layout/capacity: {index}')
        bit_width = 17 * columns + (69 if role['variant'] == 'full' else 35)
    require(truth['bit_width'] == bit_width, f'PDF bit width mismatch: {index}')
    encoded = recipe['parameters']['encoding']
    require(all(encoded[key] == truth[key] for key in (
        'payload_bytes_hex', 'byte_length', 'payload_sha256', 'eci', 'encoding', 'variant',
        'rows', 'columns', 'bit_width', 'row_height', 'ecc', 'ecc_codewords', 'ecc_semantics')),
        f'PDF encoding recipe truth mismatch: {index}')


def _selection(symbology, samples):
    if symbology not in ('QR_CODE', 'DATA_MATRIX'):
        return [sample['index'] for sample in samples]
    groups = {}
    for sample in samples:
        groups.setdefault((sample['category'], sample.get('dm_shape', '')), []).append(sample)
    selected = []
    for key, population in sorted(groups.items()):
        require(len(population) % 5 == 0 and len(population) >= 5, f'invalid one-fifth stratum: {key}')
        ranked = sorted(population, key=lambda sample: (
            hashlib.sha256(sample['image_id'].encode('utf-8')).hexdigest(), sample['image_id']))
        selected.extend(sample['index'] for sample in ranked[:len(population) // 5])
    return sorted(selected)


def canonical(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                       separators=(',', ':')) + '\n').encode()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value, length=64):
    require(isinstance(value, str) and len(value) == length
            and all(c in '0123456789abcdef' for c in value), 'invalid digest')
    return value


def no_links(path):
    for part in (path, *path.parents):
        require(not part.is_symlink(), f'symlink forbidden: {part}')


def read_member(path):
    no_links(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode), f'not a regular file: {path}')
    data = path.read_bytes()
    after = path.stat()
    require((before.st_size, before.st_mtime_ns, before.st_ino) ==
            (after.st_size, after.st_mtime_ns, after.st_ino), f'changed during read: {path}')
    return data, {'size_bytes': len(data), 'mtime_ns': before.st_mtime_ns,
                  'sha256': hashlib.sha256(data).hexdigest()}


def collect(root, suite=LEGACY_SUITE, pdf417_dataset=None, micropdf417_dataset=None, *,
            source_root=None):
    root = _path(Path(root).absolute(), '.')
    source_root = _path(Path(ROOT if source_root is None else source_root).absolute(), '.')
    require(suite in SUITES, f'unknown fixed-input suite: {suite}')
    if suite == PDF417_SUITE:
        require(pdf417_dataset is not None and micropdf417_dataset is not None,
                'PDF suite requires both actual generated dataset paths')
    else:
        require(pdf417_dataset is None and micropdf417_dataset is None,
                'PDF dataset paths require the PDF suite')
    inventories, errors = [], []
    specifications = [(kind, count, fingerprint, root / 'build/testdata' /
                       f'{kind.lower()}/count-{count}-seed-0/{fingerprint}')
                      for kind, count, fingerprint in COHORTS]
    if suite == PDF417_SUITE:
        specifications.extend((kind, 1000, None, _path(root, path)) for kind, path in (
            ('PDF417', pdf417_dataset), ('MICROPDF417', micropdf417_dataset)))
    for symbology, count, fingerprint, directory in specifications:
        try:
            no_links(directory)
            directory_mtime = directory.stat().st_mtime_ns
            raw, manifest_record = read_member(directory / 'manifest.json')
            if symbology in MANIFEST_HASHES:
                require(manifest_record['sha256'] == MANIFEST_HASHES[symbology], 'pinned manifest SHA256 mismatch')
            manifest = parse_json(raw)
            require(manifest['schema_version'] == 1 and manifest['kind'] == 'synthetic-barcode-dataset'
                    and manifest['status'] == 'complete', 'incomplete/incompatible manifest')
            contract = manifest['contract']
            current_pdf = symbology in ('PDF417', 'MICROPDF417')
            if current_pdf:
                fingerprint = digest(manifest['contract_sha256'])
                _current_contract(source_root, contract)
                seed_streams = [random.Random(int.from_bytes(hashlib.sha256(canonical(
                    [1, 0, symbology, count, phase])).digest(), 'big'))
                    for phase in ('content', 'scene', 'degradation')]
            require(hashlib.sha256(canonical(contract)).hexdigest() == fingerprint == manifest['contract_sha256'],
                    'contract SHA256 mismatch')
            require(contract['symbology'] == symbology and type(contract['count']) is int
                    and contract['count'] == count and type(contract['seed']) is int and contract['seed'] == 0,
                    'contract type/count/seed mismatch')
            require(len(manifest['entries']) == count, 'entry count mismatch')
            members = {'manifest.json': manifest_record}
            samples = []
            images_mtime = (directory / 'images').stat().st_mtime_ns
            for index, entry in enumerate(manifest['entries']):
                require(type(entry['index']) is int and entry['index'] == index, f'entry order mismatch: {index}')
                category = entry['category']
                require(category == CATEGORIES[index % 10], f'category mismatch: {index}')
                stem = f'images/{index:06d}'
                require(entry['image'] == stem + ('.png' if category == 'clean' else '.jpg')
                        and entry['reference'] == stem + '.json', f'member name mismatch: {index}')
                data = {}
                for kind in ('image', 'reference'):
                    name = entry[kind]
                    require(name not in members, f'duplicate member: {name}')
                    data[kind], record = read_member(directory / name)
                    require(record['sha256'] == digest(entry[kind + '_sha256']), f'{name}: SHA256 mismatch')
                    members[name] = record
                reference = parse_json(data['reference'])
                constants = {'schema_version': 1, 'kind': 'synthetic-barcode-reference',
                             'source': 'barry-synthetic', 'coverage': 'complete',
                             'coordinate_system': 'exif-normalized-grayscale-pixels',
                             'geometry_policy': 'full-body', 'contract_sha256': fingerprint,
                             'index': index, 'category': category}
                require(all(reference[k] == v for k, v in constants.items()), f'reference envelope mismatch: {index}')
                identity = reference['image']
                width, height = identity['width'], identity['height']
                require(type(width) is int and type(height) is int and 0 < width <= 65535
                        and 0 < height <= 65535 and width * height <= 100000000,
                        f'invalid metadata dimensions: {index}')
                require(identity['file'] == entry['image'] and identity['source_sha512'] ==
                        hashlib.sha512(data['image']).hexdigest(), f'image identity mismatch: {index}')
                digest(identity['normalized_sha256'])
                require(len(reference['objects']) == 1 and reference['objects'][0]['symbology'] == symbology,
                        f'object type/count mismatch: {index}')
                corners = reference['objects'][0]['corners']
                require(len(corners) == 8 and all(type(v) in (int, float) and math.isfinite(v) for v in corners),
                        f'invalid geometry metadata: {index}')
                sample = {'index': index, 'category': category, 'image': identity}
                if suite == PDF417_SUITE:
                    sample.update(image_id=symbology + '/' + Path(entry['image']).name,
                                  truth=reference['objects'][0])
                    if symbology == 'DATA_MATRIX':
                        encoding = reference['recipe']['parameters']['encoding']
                        require(all(type(encoding[key]) is int and encoding[key] > 0
                                    for key in ('rows', 'columns')), f'invalid DM layout: {index}')
                        sample['dm_shape'] = 'square' if encoding['rows'] == encoding['columns'] else 'rectangle'
                    if current_pdf:
                        _pdf_truth(reference, contract, tuple(rng.getrandbits(128) for rng in seed_streams))
                samples.append(sample)
            actual = set()
            for path in directory.rglob('*'):
                require(not path.is_symlink(), f'symlink forbidden: {path}')
                name = path.relative_to(directory).as_posix()
                if path.is_dir():
                    require(name == 'images', f'unowned directory: {name}')
                else:
                    actual.add(name)
            require(actual == set(members), 'missing or unowned dataset members')
            if current_pdf:
                _current_contract(source_root, contract)
            require(directory.stat().st_mtime_ns == directory_mtime and
                    (directory / 'images').stat().st_mtime_ns == images_mtime, 'directory changed during collection')
            cohort = {'symbology': symbology, 'count': count, 'path': _stored_path(root, directory),
                      'contract': contract, 'contract_sha256': fingerprint,
                      'directory_mtime_ns': directory_mtime, 'images_directory_mtime_ns': images_mtime,
                      'members': members, 'samples': samples}
            if suite == PDF417_SUITE:
                selected = _selection(symbology, samples)
                measurement_count = 1000 if current_pdf else 200
                require(len(selected) == measurement_count, f'wrong measurement count: {symbology}')
                cohort.update(parent_count=count, measurement_count=measurement_count, selected_indices=selected)
            inventories.append(cohort)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            errors.append(f'{symbology} ({directory}): {error}')
    result = {'schema_version': 1, 'kind': 'rust-first-fixed-inputs',
              'scope': 'metadata-only; no normalized pixel decoding, recipe replay, encoder or current-source fingerprint comparison',
              'status': 'failed' if errors else 'complete', 'expected_images': 3800,
              'cohorts': inventories, 'errors': errors}
    if suite == PDF417_SUITE:
        schedule = [{'symbology': cohort['symbology'], 'index': index,
                     'image_id': cohort['samples'][index]['image_id']}
                    for cohort in inventories for index in cohort['selected_indices']]
        result.update(suite=suite, expected_images=5800, measurement_count=4200,
                      scope='metadata-only; current PDF producer/profile and exact byte truth; all parent members; frozen original-index schedule',
                      schedule=schedule)
        if not errors:
            require(sum(cohort['parent_count'] for cohort in inventories) == 5800
                    and len(schedule) == 4200, 'incomplete parent inventory or schedule')
            require(inventories[-2]['contract']['pdf417_encoder'] == inventories[-1]['contract']['pdf417_encoder']
                    and inventories[-2]['contract']['environment'] == inventories[-1]['contract']['environment'],
                    'PDF cohorts have different writer or codec identities')
    return result


def differences(expected, actual, path='$'):
    if type(expected) is not type(actual):
        yield path + ': type changed'
    elif isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = path + '/' + str(key)
            if key not in expected or key not in actual:
                yield child + ': membership changed'
            else:
                yield from differences(expected[key], actual[key], child)
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            yield path + ': length changed'
        for index, (left, right) in enumerate(zip(expected, actual)):
            yield from differences(left, right, path + '/' + str(index))
    elif expected != actual:
        yield path + ': value changed'


def verify_inventory(path, root=ROOT, *, source_root=None):
    """Replay the declared suite, including every parent and reconstructed subset.

    Return only a complete authenticated inventory; never generate, decode, fix,
    or trust a claimed selection/schedule (even if its hash is self-consistent).
    """
    root = _path(Path(root).absolute(), '.')
    path = _path(root, path)
    raw, _ = read_member(path)
    expected = parse_json(raw)
    require(type(expected) is dict and expected.get('status') == 'complete',
            'frozen baseline is failed; cannot pass preflight')
    suite = expected.get('suite', LEGACY_SUITE)
    require(suite in SUITES, f'unknown fixed-input suite: {suite}')
    options = {}
    if suite == PDF417_SUITE:
        cohorts = expected['cohorts']
        kinds = [kind for kind, _, _ in COHORTS] + ['PDF417', 'MICROPDF417']
        require([cohort['symbology'] for cohort in cohorts] == kinds, 'cohort membership/order changed')
        options = {'pdf417_dataset': cohorts[-2]['path'], 'micropdf417_dataset': cohorts[-1]['path']}
    actual = collect(root, suite=suite, source_root=source_root, **options)
    errors = list(differences(expected, actual)) + actual['errors']
    require(not errors, 'fixed-input replay failed: ' + '; '.join(errors))
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('freeze', 'verify'))
    parser.add_argument('--data-root', type=Path, default=ROOT,
                        help='Data/inventory owner; supply the recorded root for historical replay.')
    parser.add_argument('--source-root', type=Path, default=ROOT,
                        help='Public producer tree; historical replay requires matching archived bytes.')
    parser.add_argument('--inventory', type=Path, default=Path(DEFAULT_INVENTORY))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--suite', choices=SUITES, default=LEGACY_SUITE)
    parser.add_argument('--pdf417-dataset', type=Path)
    parser.add_argument('--micropdf417-dataset', type=Path)
    args = parser.parse_args()
    root = _path(args.data_root.absolute(), '.')
    require(args.operation == 'freeze' or args.output is None, '--output is only valid for freeze')
    if args.operation == 'verify':
        require(args.pdf417_dataset is None and args.micropdf417_dataset is None,
                'verify uses frozen dataset paths')
    inventory = _path(root, args.output or args.inventory)
    if args.operation == 'freeze':
        result = collect(root, suite=args.suite, pdf417_dataset=args.pdf417_dataset,
                         micropdf417_dataset=args.micropdf417_dataset, source_root=args.source_root)
        require(result['status'] == 'complete',
                'fixed-input prerequisites failed: ' + '; '.join(result['errors']))
        # Exclusive creation preserves failed evidence and forbids favorable overwrite.
        inventory.parent.mkdir(parents=True, exist_ok=True)
        no_links(inventory)
        with inventory.open('xb') as stream:
            stream.write(canonical(result))
        errors = result['errors']
    else:
        result = verify_inventory(inventory, root=root, source_root=args.source_root)
        errors = []
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    members = sum(len(cohort['members']) for cohort in result['cohorts'])
    print(f"{args.operation}: {len(result['cohorts'])} exact cohorts, "
          f"{result['expected_images']} images, {members} files; byte/mtime identity "
          + ('recorded' if args.operation == 'freeze' else 'unchanged'))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'fixed-input preflight failed: {error}', file=sys.stderr)
        sys.exit(1)
