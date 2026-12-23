# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Check a freshly extracted Barry SDK, after verifying the archive against a trusted digest."""
import hashlib
import json
from pathlib import Path
import os
import re
import stat
import sys
import unicodedata


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate manifest key: {key}')
        result[key] = value
    return result


def _attributes(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError(f'linked entry: {path}')
    return info


def _manifest(root):
    info = _attributes(root)
    if not stat.S_ISDIR(info.st_mode) or (os.name == 'posix' and stat.S_IMODE(info.st_mode) != 0o755):
        raise ValueError(f'expected a regular SDK directory (POSIX mode 755): {root}')
    manifest = root / 'MANIFEST.json'
    info = _attributes(manifest)
    if not stat.S_ISREG(info.st_mode) or (os.name == 'posix' and stat.S_IMODE(info.st_mode) != 0o644):
        raise ValueError('expected a regular MANIFEST.json (POSIX mode 644)')
    return manifest.read_bytes()


def _entries(root):
    # Enumerate actual names, never resolve a manifest path or descend into a link.
    for path in root.iterdir():
        info = _attributes(path)
        yield path, info
        if stat.S_ISDIR(info.st_mode):
            yield from _entries(path)


def verify(root: Path, *, manifest_sha256: str | None = None) -> dict:
    raw = _manifest(root)
    if manifest_sha256 is not None and hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise ValueError('MANIFEST.json does not match the trusted digest')
    data = json.loads(raw, object_pairs_hook=_unique)
    if (type(data['schema_version']) is not int or data['schema_version'] != 1
            or root.name != f"barry-{data['package']}-{data['version']}"):
        raise ValueError('wrong SDK manifest or versioned folder')
    expected = data['files']
    if not isinstance(expected, dict) or not expected:
        raise ValueError('invalid SDK inventory')
    seen = set()
    for path, attributes in _entries(root):
        name = path.relative_to(root).as_posix()
        if name == 'MANIFEST.json':
            continue
        if name not in expected:
            raise ValueError(f'extra entry: {name}')
        alias = unicodedata.normalize('NFD', name).casefold()
        if (alias in seen or alias == 'manifest.json' or path.name.casefold() == '.git'
                or path.name.endswith(('.', ' ')) or re.search(r'[\\:*?"<>|\x00-\x1f\x7f]', path.name)
                or re.fullmatch(r'aux|con|nul|prn|conin\$|conout\$|(?:com|lpt)[1-9¹²³]',
                                path.name.split('.')[0].rstrip().casefold())):
            raise ValueError(f'unsafe or aliased entry: {name}')
        seen.add(alias)
        mode = attributes.st_mode
        if stat.S_ISDIR(mode):
            info = {'kind': 'dir'}
        elif stat.S_ISREG(mode):
            with path.open('rb') as stream:
                info = {'kind': 'file', 'size': attributes.st_size,
                        'sha256': hashlib.file_digest(stream, 'sha256').hexdigest()}
        else:
            raise ValueError(f'not a file or directory: {name}')
        fact = expected[name]
        permission = fact['mode']
        info['mode'] = stat.S_IMODE(mode) if os.name == 'posix' else permission
        if (type(permission) is not int or not 0 <= permission <= 0o777 or info != fact
                or ('size' in info and type(fact['size']) is not int)):
            raise ValueError(f'changed entry: {name}')
    if len(seen) != len(expected):
        missing = [name for name in expected if unicodedata.normalize('NFD', name).casefold() not in seen]
        raise ValueError(f'missing entries: {missing}' if missing else 'aliased SDK entries')
    return data


if __name__ == '__main__':
    try:
        trusted = Path(__file__).absolute().parent
        if len(sys.argv) > 2:
            sys.exit('Usage: python -I -B verify.py [versioned-folder]')
        if len(sys.argv) == 2:
            pin = hashlib.sha256(_manifest(trusted)).hexdigest()
            metadata = verify(Path(sys.argv[1]).absolute(), manifest_sha256=pin)
        else:
            metadata = verify(trusted)
        print('Inventory matches:', metadata['package'], metadata['version'], 'suite status:', metadata['status'])
    except (OSError, KeyError, TypeError, ValueError) as error:
        sys.exit(f'Invalid SDK: {error}')
    if os.name != 'posix':
        print('POSIX permission bits were not checked on this platform.')
