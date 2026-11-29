# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Stage a selected Barry .crate and known raw pixels in a new detached directory."""
import argparse
import gzip
import hashlib
import shutil
import tarfile
import tomllib
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('ean_fixture_gz', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    dest = args.destination.resolve()
    if dest.is_relative_to(source.parents[3]):
        parser.error('destination must be outside the project')
    dest.mkdir(exist_ok=False)
    with tarfile.open(args.archive, 'r:gz') as crate:
        members = crate.getmembers()
        for member in members:
            if not (member.isfile() or member.isdir()):
                raise ValueError(f'unexpected non-regular crate member: {member.name}')
        names = [m.name for m in members]
        roots = {Path(name).parts[0] for name in names}
        if len(roots) != 1 or len(set(names)) != len(names):
            raise ValueError('crate has ambiguous root or duplicate members')
        crate.extractall(dest, filter='data')
    unpacked = dest / roots.pop()
    manifest = tomllib.loads((unpacked / 'Cargo.toml').read_text())['package']
    assert manifest['name'] == 'barry' and unpacked.name == f"barry-{manifest['version']}"
    for name in (manifest['readme'], 'LICENSE', 'LICENSE-Code128', 'NOTICE-Code128', 'NOTICE-DotCode',
                 'NOTICE-LinearFormats', 'NOTICE-MaxiCode', 'NOTICE-PDF417', 'NOTICE-HanXin'):
        assert (unpacked / name).is_file() and (unpacked / name).stat().st_size > 0, name
    print('crate:', args.archive.resolve(), hashlib.sha256(args.archive.read_bytes()).hexdigest())
    print('rust-version:', manifest['rust-version'], 'members:', *sorted(names), sep='\n')
    unpacked.rename(dest / 'barry')
    shutil.copyfile(source / 'consumer.rs', dest / 'consumer.rs')
    for mode in ('defaults', 'no-defaults'):
        (dest / mode).mkdir()
        shutil.copyfile(source / mode / 'Cargo.toml', dest / mode / 'Cargo.toml')
    pixels = gzip.decompress(args.ean_fixture_gz.read_bytes())
    assert hashlib.sha256(pixels).hexdigest() == 'cb745b6da5deb58da0de719c7a35d4ec7a65be6ba11cc0b68887f24057c8dfef'
    (dest / 'ean.gray').write_bytes(pixels)
    print('detached crate and two independent manifests:', dest)


if __name__ == '__main__':
    main()
