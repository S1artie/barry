# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Inspect explicit packed inputs, not a source checkout or unpacked staging tree."""
import hashlib
import sys
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path


def main(wheel, sdist):
    with zipfile.ZipFile(wheel) as z:
        assert z.namelist().count('barry/py.typed') == 1
        info, = (n for n in z.namelist() if n.endswith('.dist-info/METADATA'))
        metadata = BytesParser().parsebytes(z.read(info))
        assert metadata['Name'] == 'barry-scanner'
        assert 'typecheck' in metadata.get_all('Provides-Extra', [])
        native, = (n for n in z.namelist() if n.endswith(('.dylib', '.so', '.dll')))
        assert native.startswith('barry/_native/') and z.getinfo(native).file_size > 0
        wheel_info = BytesParser().parsebytes(z.read(info.removesuffix('METADATA') + 'WHEEL'))
        tag, = wheel_info.get_all('Tag')
        assert tag.startswith('py3-none-') and not tag.endswith('-any')
        assert wheel_info['Root-Is-Purelib'] == 'false' and wheel.name.endswith('-' + tag + '.whl')
    with tarfile.open(sdist, 'r:gz') as source:
        member, = (m for m in source if m.name.split('/')[1:] == ['src', 'python', 'src', 'barry', 'py.typed'])
        assert member.isfile() and member.name.split('/')[0].endswith('-' + metadata['Version'])
        root = member.name.split('/')[0]
        with source.extractfile(f'{root}/src/python/README.md') as readme:
            description = readme.read().rstrip(b'\r\n')
        with source.extractfile(f'{root}/PKG-INFO') as package_info:
            source_metadata = BytesParser().parse(package_info)
        assert description
        for info in (metadata, source_metadata):
            assert info['Description-Content-Type'].split(';', 1)[0] == 'text/markdown'
            assert info.get_payload(decode=True).rstrip(b'\r\n') == description
    for path in (wheel, sdist):
        print(path.resolve(), hashlib.sha256(path.read_bytes()).hexdigest(), 'py.typed')


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
