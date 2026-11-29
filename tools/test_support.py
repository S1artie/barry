# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Shared deterministic input authentication and geometry matching for public tools.

Canonical JSON is ASCII, sorted, finite-only and newline terminated. Its bytes
are intentionally distinct from build-proof JSON; neither representation should
be substituted when replaying historical hashes. Images returned by prepare_input
are owned by the caller, which must close them even when decoding fails.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

TEST_RESULTS_HTML = "test-results.html"


def canonical(value):
    """Encode finite JSON values as canonical UTF-8 bytes, including a final LF."""
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                       separators=(',', ':')) + '\n').encode()


def digest(value):
    """Return the SHA256 hex digest of canonical(value), not of a file."""
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path, algorithm='sha256'):
    """Hash a readable file with hashlib; propagate missing-file/algorithm errors."""
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def read_json(path):
    """Read JSON, rejecting duplicate keys, nonfinite constants and overflow."""
    def unique(pairs):
        """Reject repeated keys before canonical hashing could hide ambiguity."""
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate JSON key: {key}')
            result[key] = value
        return result
    def bad(value):
        """Reject explicit NaN/Infinity tokens before canonical finite-value checks."""
        raise ValueError(f'nonfinite JSON: {value}')
    result = json.loads(Path(path).read_bytes(), object_pairs_hook=unique, parse_constant=bad)
    canonical(result)  # Reject overflowed finite-looking exponent literals too.
    return result


def maximum_matching(edges, truth_count):
    """Return sorted (prediction, truth) pairs with maximum cardinality.

    Edge order controls deterministic tie breaking. Truth indices must be in
    [0, truth_count); invalid visited edges raise ValueError. No IoU policy is
    imposed here: callers construct ordered eligibility edges themselves.
    """
    owners = [-1]*truth_count
    def augment(prediction, seen):
        """Find one augmenting path, sharing visited truth nodes within this search."""
        for truth in edges[prediction]:
            if truth < 0 or truth >= truth_count:
                raise ValueError("invalid matching edge")
            if truth in seen:
                continue
            seen.add(truth)
            if owners[truth] < 0 or augment(owners[truth], seen):
                owners[truth] = prediction
                return True
        return False
    for prediction in range(len(edges)):
        augment(prediction, set())
    return sorted((prediction, truth) for truth, prediction in enumerate(owners) if prediction >= 0)


def prepare_input(task):
    """Authenticate saved generated pixels/reference and return (caller-managed image, ref).

    task supplies dataset, entry, symbology and index. Both saved member hashes,
    source SHA512, normalized SHA256, dimensions and reference identity must
    agree before any consumer sees pixels. Failures close an allocated image.
    Campaign-specific size bounds belong to the campaign, not this loader.
    """
    from barry.images import load_gray
    root, entry = Path(task['dataset']), task['entry']
    image_path, ref_path = root / entry['image'], root / entry['reference']
    if file_hash(ref_path) != entry['reference_sha256'] or file_hash(image_path) != entry['image_sha256']:
        raise ValueError('saved member hash mismatch')
    ref = read_json(ref_path)
    if file_hash(image_path, 'sha512') != ref['image']['source_sha512']:
        raise ValueError('source SHA512 mismatch')
    image = load_gray(image_path)
    try:
        normalized = hashlib.sha256(image.tobytes()).hexdigest()
        if normalized != ref['image']['normalized_sha256'] or list(image.size) != [ref['image']['width'], ref['image']['height']]:
            raise ValueError('normalized pixel identity mismatch')
        obj = ref['objects'][0]
        if obj['symbology'] != task['symbology'] or ref['index'] != task['index']:
            raise ValueError('reference identity mismatch')
        return image, ref
    except BaseException:
        image.close()
        raise
