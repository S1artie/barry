# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Frozen independent Han Xin witnesses; no external writer at test runtime."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from . import _hanxin_named, _hanxin_vectors

BWIPP = Path(__file__).with_name('hanxin-bwipp.json')
FORWARD = Path(_hanxin_vectors.__file__)
BWIPP_SHA256 = '717b185ab9042d913768fe8a913a7af5deed8b0b404bac93aa33a9eb40eb2dba'


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def _gs1():
    data = BWIPP.read_bytes()
    if _sha(data) != BWIPP_SHA256:
        raise ValueError('pinned BWIPP Han Xin fixture file changed')
    return {entry['id']: entry for entry in json.loads(data)['rows']}


def definitions():
    """Independent message and geometry expectations for the named witnesses."""
    gs1 = tuple({'case_id': 'hanxin-' + label,
                 'construction': {'writer': 'BWIPP', 'witness': label,
                                  'modules_sha256': entry['matrix_sha256']},
                 'expected': {'symbology': 'HAN_XIN', 'value': bytes.fromhex(entry['payload_hex']).decode('ascii'),
                              'payload_bytes_hex': entry['payload_hex'], 'encoding': 'ascii',
                              'han_xin_info': {**{k: entry[k] for k in ('version', 'level', 'mask')},
                                               'gs1': True, 'eci_controls': []}},
                 'mutations': []} for label, entry in _gs1().items())
    # `1111` at an ordinary mode boundary is outside the emitted ordinary
    # allowlist (BWIPP `hanxin.ind`). These are malformed tag probes, not
    # representations of adaptive Unicode or compacted URI.
    prefix = _hanxin_vectors.numeric_bits("001")
    malformed = (("invalid-initial-tag", "1111", False),
                 ("invalid-tag-after-prefix-near-valid", prefix + "1111", True),
                 ("gs1-eci-rejected", "1110000110000001101011111111", False))
    return gs1 + tuple({"case_id": "hanxin-" + name,
                        "construction": {"writer": "independent-v1", "bits": bits,
                                         "level": 1, "mask": 0, "neighbor": neighbor},
                        "expected": {"symbology": "HAN_XIN"}, "mutations": []}
                       for name, bits, neighbor in malformed)


def frame(definition, renderer):
    witness = definition['construction']['witness']
    entry = _gs1()[witness]
    side = 21 + 2 * entry['version']
    flat = entry['matrix']
    if len(flat) != side**2 or _sha(flat.encode('ascii')) != entry['matrix_sha256'] or set(flat) - {'0', '1'}:
        raise ValueError('invalid Han Xin BWIPP module witness')
    matrix = tuple(tuple(map(int, flat[start:start + side])) for start in range(0, len(flat), side))
    if entry['version'] == 1 and matrix != _hanxin_vectors.map_v1(
            entry['bits'], level=entry['level'], mask=entry['mask'], alternating_tail=True):
        raise ValueError('independent forward mapper disagrees with BWIPP module witness')
    return _hanxin_named.frame_matrix(matrix, pitch=int(renderer['pixels_per_module']))


def rejection_frame(definition, renderer):
    """Create an ECC-valid unread body, optionally next to an independent positive."""
    construction = definition["construction"]
    level, mask = construction["level"], construction["mask"]
    pitch = int(renderer["pixels_per_module"])
    matrix = _hanxin_vectors.map_v1(construction["bits"], level=level, mask=mask)
    if not construction["neighbor"]:
        w, h, pixels, corners = _hanxin_named.frame_matrix(matrix, pitch=pitch)
        return w, h, pixels, [], [corners]
    # Tile the independently verified V1 renderer twice without touching
    # either quiet halo; use the validated forward numeric mapping for the neighbor.
    import numpy as np

    digits = "00012345"
    accepted = _hanxin_vectors.map_v1(_hanxin_vectors.numeric_bits(digits), level=level, mask=mask)
    w, h, first, corners = _hanxin_named.frame_matrix(matrix, pitch=pitch)
    _, _, second, right = _hanxin_named.frame_matrix(accepted, pitch=pitch)
    merged = np.concatenate(tuple(np.frombuffer(data, np.uint8).reshape(h, w) for data in (first, second)), axis=1)
    right = [coord + w if i % 2 == 0 else coord for i, coord in enumerate(right)]
    expected = {"symbology": "HAN_XIN", "value": digits, "payload_bytes_hex": digits.encode("ascii").hex(),
                "encoding": "ascii", "han_xin_info": {"version": 1, "level": level, "mask": mask,
                                                        "gs1": False, "eci_controls": []}}
    return w * 2, h, merged.tobytes(), [(expected, right)], [corners, right]
