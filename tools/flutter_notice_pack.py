# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Content-addressed Flutter notice texts and strict offline index custody."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import stat
from tempfile import NamedTemporaryFile

ASSET = 'assets/offline_notices.json'
GENERATED = re.compile(r'assets/offline-notice-([0-9a-f]{64})\.txt')
WEB_PREFIX = 'packages/barry/'
WEB_ASSET = re.compile(r'packages/barry/assets/barry/[0-9a-f]{64}/.+')


def facts(data):
    return {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


def file_fact(path):
    with path.open('rb') as source:
        return {'sha256': hashlib.file_digest(source, 'sha256').hexdigest(),
                'size': os.fstat(source.fileno()).st_size}


def confined_name(name):
    if not isinstance(name, str) or not name or any(char in name for char in '\\:%?#'):
        return False
    path = PurePosixPath(name)
    return (not path.is_absolute() and path.as_posix() == name and '.' != name
            and '..' not in path.parts and all(ord(char) >= 32 and ord(char) != 127 for char in name))


def ordinary(path):
    return not any(part.is_symlink() or getattr(part, 'is_junction', lambda: False)()
                   for part in (path, *path.parents))


def confined_file(root, name):
    if not confined_name(name):
        raise ValueError(f'Unsafe notice member: {name!r}')
    path = root / name
    if not ordinary(path) or not path.is_file():
        raise ValueError(f'Missing or unconfined notice document: {path}')
    return path


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate notice JSON key: {key!r}')
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=_unique_pairs)


def index_keys(index, *, previous=False):
    # A pre-cutover pack owned only the index, never any text assets.
    if previous and isinstance(index, list) and index and all(
            isinstance(row, dict) and set(row) == {'packages', 'text'}
            and isinstance(row['packages'], list) and all(isinstance(p, str) for p in row['packages'])
            and isinstance(row['text'], str) for row in index):
        return set()
    if (not isinstance(index, dict) or set(index) != {'components', 'coverage'}
            or not isinstance(index['components'], list) or not isinstance(index['coverage'], str)):
        raise ValueError('Malformed offline notice index')
    titles, keys = set(), set()
    for component in index['components']:
        if (not isinstance(component, dict) or set(component) != {'title', 'sections'}
                or not isinstance(component['title'], str) or not component['title'].strip()
                or component['title'] in titles or not isinstance(component['sections'], list)
                or not component['sections']):
            raise ValueError('Malformed or duplicate offline notice component')
        titles.add(component['title'])
        sections = set()
        for section in component['sections']:
            if (not isinstance(section, dict) or set(section) != {'label', 'asset'}
                    or not isinstance(section['label'], str) or not section['label'].strip()):
                raise ValueError('Malformed offline notice section')
            asset = section['asset']
            if (not confined_name(asset) or not (GENERATED.fullmatch(asset) or WEB_ASSET.fullmatch(asset))
                    or asset in sections):
                raise ValueError(f'Unsafe or duplicate offline notice asset: {asset!r}')
            sections.add(asset)
        keys.update(sections)
    if not titles:
        raise ValueError('Empty offline notice index')
    return keys


class Notices:
    def __init__(self):
        self.entries = {}
        self.generated = {}
        self.gaps = set()

    def add(self, label, data, *, asset=None):
        if not data:
            self.gaps.add(f'{label}: empty notice document.')
            return
        source = facts(data)
        try:
            data.decode('utf-8')
        except UnicodeDecodeError:
            if asset is not None:
                raise ValueError(f'Bundled notice is not UTF-8: {asset}') from None
            data = data.decode('latin-1').encode('utf-8')
            self.gaps.add(f'{label}: non-UTF-8 notice rendered as ISO-8859-1.')
        rendered = facts(data)
        digest = rendered['sha256']
        entry = self.entries.setdefault(digest, {'labels': {}, 'asset': None, 'facts': rendered})
        entry['labels'][label] = source
        if asset is not None:
            # Prefer the existing package resource over any generated duplicate.
            if entry['asset'] is None:
                entry['asset'] = asset
        else:
            self.generated.setdefault(digest, data)

    def file(self, label, path):
        self.add(label, path.read_bytes())

    def sections(self):
        for digest, entry in self.entries.items():
            asset = entry['asset'] or f'assets/offline-notice-{digest}.txt'
            yield {'label': '\n'.join(entry['labels']), 'asset': asset}, entry['facts'], (
                None if entry['asset'] else self.generated[digest])


def _generated_keys(root):
    return {f'assets/{path.name}' for path in (root / 'assets').iterdir()
            if GENERATED.fullmatch(f'assets/{path.name}')}


def _write_asset(path, data, *, replace):
    with NamedTemporaryFile(dir=path.parent, prefix='.barry-notices-', delete=False) as stream:
        temporary = path.parent / os.path.basename(stream.name)
        try:
            stream.write(data)
            stream.close()
            if replace:
                temporary.replace(path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def publish(app, package, groups, coverage):
    assets = {}
    generated = {}
    components = []
    for title, notices in groups:
        sections = []
        for section, fact, body in notices.sections():
            asset = section['asset']
            if asset in assets and assets[asset] != fact:
                raise ValueError(f'Conflicting facts for notice asset: {asset}')
            assets[asset] = fact
            if body is not None:
                generated.setdefault(asset, body)
            sections.append(section)
        if sections:
            components.append({'title': title, 'sections': sections})
    index = {'components': components, 'coverage': coverage}
    if index_keys(index) != assets.keys():
        raise ValueError('Offline notice index does not describe its assets')
    for asset in assets.keys() - generated.keys():
        if file_fact(confined_file(package, asset.removeprefix(WEB_PREFIX))) != assets[asset]:
            raise ValueError(f'Changed bundled notice: {asset}')

    destination = app / ASSET
    if not ordinary(destination):
        raise ValueError(f'Refusing linked notice output: {destination}')
    previous = index_keys(read_json(confined_file(app, ASSET)), previous=True) if destination.exists() else set()
    owned = {key for key in previous if GENERATED.fullmatch(key)}
    old_files = _generated_keys(app) if destination.parent.exists() else set()
    if old_files != owned:
        raise ValueError(f'Missing or unowned generated notice assets: {sorted(old_files ^ owned)}')
    for asset in sorted(owned):
        expected = GENERATED.fullmatch(asset)[1]
        if file_fact(confined_file(app, asset))['sha256'] != expected:
            raise ValueError(f'Changed previously staged notice: {asset}')

    index_bytes = (json.dumps(index, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    destination.parent.mkdir(exist_ok=True)
    created = []
    try:
        for name in sorted(generated.keys() - owned):
            path = app / name
            _write_asset(path, generated[name], replace=False)
            created.append(path)
        _write_asset(destination, index_bytes, replace=True)
    except BaseException:
        for path in created:
            path.unlink()
        raise
    for name in sorted(owned - generated.keys()):
        (app / name).unlink()
    return ({ASSET: facts(index_bytes), **assets}, len(components),
            len(index_bytes) + sum(assets[name]['size'] for name in generated))


def verify_assets(names, read, expected):
    """Verify a product-relative asset inventory before it leaves the build tree."""
    names = list(names)
    if len(set(names)) != len(names):
        raise ValueError('Duplicate bundled Flutter asset keys')
    generated = {name for name in names if GENERATED.fullmatch(name)}
    if generated != {name for name in expected if GENERATED.fullmatch(name)}:
        raise ValueError('Missing or stale generated offline notice assets')
    if not expected.keys() <= set(names):
        raise ValueError(f'Missing offline notice assets: {sorted(expected.keys() - set(names))}')
    index_bytes = read(ASSET)
    index = json.loads(index_bytes, object_pairs_hook=_unique_pairs)
    if index_keys(index) != expected.keys() - {ASSET}:
        raise ValueError('Bundled notice index references unexpected assets')
    if facts(index_bytes) != expected[ASSET]:
        raise ValueError('Changed bundled offline notice index')
    for asset in expected.keys() - {ASSET}:
        data = read(asset)
        generated = GENERATED.fullmatch(asset)
        if facts(data) != expected[asset] or (generated and generated[1] != expected[asset]['sha256']):
            raise ValueError(f'Changed bundled offline notice asset: {asset}')
        data.decode('utf-8')


def archive_reader(archive, prefix):
    members = archive.infolist()
    names = [entry.filename for entry in members if entry.filename.startswith(prefix) and not entry.is_dir()]
    for entry in members:
        if entry.filename.startswith(prefix) and (
                not confined_name(entry.filename.rstrip('/')) or stat.S_ISLNK(entry.external_attr >> 16)):
            raise ValueError(f'Unconfined or linked Flutter archive member: {entry.filename}')
    return [name.removeprefix(prefix) for name in names], lambda name: archive.read(prefix + name)
