# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Invoke the installed images-extra console script on the generated MicroPDF417 witness."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def main(controls):
    candidates = json.loads((controls / 'controls.json').read_bytes())['controls']
    witness, = (c for c in candidates if c['file'] == 'pdf-micro.gray')
    raw = (controls / witness['file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == witness['sha256']
    assert len(raw) == witness['width'] * witness['height']
    with tempfile.TemporaryDirectory() as directory:
        image = Path(directory, 'micro.pgm')
        image.write_bytes(f"P5\n{witness['width']} {witness['height']}\n255\n".encode('ascii') + raw)
        executable = Path(sys.executable).with_name('barry.exe' if sys.platform == 'win32' else 'barry')
        run = subprocess.run([executable, image,
                              '--symbologies', 'PDF417', '--pdf417-subtypes', 'MICROPDF417'],
                             cwd=directory, check=True, stdout=subprocess.PIPE)
    result = json.loads(run.stdout)
    assert result['transport'] == 'ctypes-abi16' and result['options_contract'] == 6
    assert result['complete'] and result['stop_reason'] == 'complete'
    record, = result['barcodes']
    assert record['symbology'] == 'PDF417' and record['pdf417_info']['variant'] == 'micro'
    assert bytes(record['pdf417_info']['payload_bytes']).hex() == witness['payloadHex']
    print(result['transport'], record['symbology'], record['pdf417_info']['variant'], witness['payloadHex'])


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
