# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Capture text-only generated image identities, never qualification scores.

Clean controls at indices 0, 10 and 20 are selected before any decoding.
Temporary pixels are disposed by TemporaryDirectory; historical inputs are not
read or modified. Source fingerprints deliberately remain separate from pixels.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('refusing existing control evidence')
    from barry_testdata import SUPPORTED_SYMBOLOGIES, _contract, _recipes, _render_one
    result = {'kind': 'generated-functional-input-identities', 'controls': {}}
    with TemporaryDirectory(prefix='barry-release-controls-') as temporary:
        base = Path(temporary)
        for name in SUPPORTED_SYMBOLOGIES:
            contract = _contract(name, 30, 0)
            directory = base / name
            (directory / 'images').mkdir(parents=True)
            selected = [(index, seeds) for index, seeds in _recipes(name, 30, 0) if index % 10 == 0]
            rows = []
            for index, seeds in selected:
                row = _render_one(directory, name, 30, '0' * 64, index, seeds,
                                  contract['generation_profile']['input'],
                                  contract.get('micropdf417_witness_catalog'))
                ref = json.loads((directory / row['reference']).read_bytes())
                rows.append({'index': index, 'image_sha256': row['image_sha256'],
                             'normalized_sha256': ref['image']['normalized_sha256'],
                             'width': ref['image']['width'], 'height': ref['image']['height'],
                             'objects': ref['objects']})
            result['controls'][name] = rows
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(result, stream, sort_keys=True, indent=2)
        stream.write('\n')
    print(json.dumps({'formats': len(result['controls']), 'controls': sum(map(len, result['controls'].values())),
                      'sha256': hashlib.sha256(args.output.read_bytes()).hexdigest()}))


if __name__ == '__main__':
    main()
