# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent JSON, source, geometry and decoding evidence validation."""
from __future__ import annotations
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EAN = {'EAN_13', 'EAN_8', 'UPC_A', 'UPC_E'}
LINEAR = {'EAN_13', 'EAN_8', 'UPC_A', 'UPC_E', 'CODE_128', 'CODE_39', 'CODE_93', 'ITF', 'ITF_14'}


class AuditError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def object_hash(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def resolve(path, *, root=ROOT):
    path = Path(path)
    return path if path.is_absolute() else Path(root) / path


def digest(path, algorithm='sha256', *, root=ROOT):
    path = resolve(path, root=root)
    require(path.is_file() and not path.is_symlink(), 'missing/nonregular input: ' + str(path))
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def parse_json(text):
    def invalid(value):
        raise AuditError('nonfinite JSON number: ' + value)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(text, parse_constant=invalid, object_pairs_hook=unique)


def document(path, *, root=ROOT):
    return parse_json(resolve(path, root=root).read_text(encoding='utf-8'))


def journal(path, *, root=ROOT):
    result = []
    for index, line in enumerate(resolve(path, root=root).read_text(encoding='utf-8').splitlines()):
        require(bool(line.strip()), f'blank journal row {index}: {path}')
        value = parse_json(line)
        require(type(value) is dict, f'nonobject journal row {index}: {path}')
        result.append(value)
    return result


def metadata(path, *, root=ROOT):
    path = resolve(path, root=root)
    stat = path.stat()
    return {'path': str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
            'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns, 'sha256': digest(path, root=root)}


def member(directory, name):
    require(type(name) is str and '\\' not in name, 'invalid member name')
    path = directory / name
    require(not Path(name).is_absolute() and '..' not in Path(name).parts
            and path.resolve().is_relative_to(directory.resolve()), 'escaped input member: ' + name)
    require(not any(p.is_symlink() for p in [path, *path.parents]), 'symlink input: ' + str(path))
    return path


def number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def quad(value):
    require(type(value) in (list, tuple) and len(value) == 8 and all(number(v) for v in value),
            'missing/nonfinite polygon')
    points = list(zip(value[::2], value[1::2]))
    turns = [cross(points[i], points[(i + 1) % 4], points[(i + 2) % 4]) for i in range(4)]
    require(all(number(t) for t in turns) and
            (all(t > 0 for t in turns) or all(t < 0 for t in turns)), 'nonconvex/degenerate polygon')
    return points if turns[0] > 0 else list(reversed(points))


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def area(points):
    return abs(sum(a[0] * b[1] - a[1] * b[0]
                   for a, b in zip(points, points[1:] + points[:1]))) * .5


def polygon_iou(first, second):
    """Independent convex clipping, deliberately not the producer geometry code."""
    original, clip = quad(first), quad(second)
    clipped = original[:]
    for a, b in zip(clip, clip[1:] + clip[:1]):
        old, clipped = clipped, []
        if not old:
            break
        previous = old[-1]
        previous_d = cross(a, b, previous)
        for point in old:
            distance = cross(a, b, point)
            if (distance >= 0) != (previous_d >= 0):
                fraction = previous_d / (previous_d - distance)
                clipped.append((previous[0] + fraction * (point[0] - previous[0]),
                                previous[1] + fraction * (point[1] - previous[1])))
            if distance >= 0:
                clipped.append(point)
            previous, previous_d = point, distance
    intersection = area(clipped) if clipped else 0.0
    return intersection / (area(original) + area(clip) - intersection)


def full_matching(edges, size):
    owners = {}
    def visit(index, seen):
        for target in edges[index]:
            if target in seen:
                continue
            seen.add(target)
            if target not in owners or visit(owners[target], seen):
                owners[target] = index
                return True
        return False
    return len(edges) == size and all(visit(index, set()) for index in range(len(edges)))


def validate_data_matrix(barcode):
    """Validate counted ECC200 evidence independently of producers and graders."""
    info = barcode.get('data_matrix_info')
    fields = {'payload_bytes', 'has_text', 'rows', 'columns', 'eci', 'gs1',
              'corrected_codewords', 'macro', 'sequence_index', 'sequence_count',
              'sequence_file_id', 'reader_programming', 'fnc1_position', 'application_indicator'}
    require(type(info) is dict and set(info) == fields, 'Data Matrix metadata shape')
    payload = info['payload_bytes']
    require(type(payload) is list and len(payload) <= 4096
            and all(type(value) is int and 0 <= value <= 255 for value in payload),
            'invalid counted Data Matrix payload bytes')
    flags = {'has_text', 'gs1', 'reader_programming'}
    require(all(type(info[key]) is bool for key in flags)
            and all(type(info[key]) is int for key in fields - flags - {'payload_bytes'}),
            'Data Matrix metadata types')
    squares = (10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40,
               44, 48, 52, 64, 72, 80, 88, 96, 104, 120, 132, 144)
    rectangles = ((8, 18), (8, 32), (12, 26), (12, 36), (16, 36), (16, 48))
    require((info['rows'], info['columns']) in rectangles
            or (info['rows'] == info['columns'] and info['rows'] in squares),
            'unsupported Data Matrix dimensions')
    require(-1 <= info['eci'] <= 999999 and info['corrected_codewords'] >= 0
            and info['macro'] in (0, 5, 6)
            and -1 <= info['sequence_index'] <= 15 and 0 <= info['sequence_count'] <= 16
            and -1 <= info['sequence_file_id'] <= 64516
            and info['fnc1_position'] in (0, 1, 2)
            and -1 <= info['application_indicator'] <= 255, 'Data Matrix metadata ranges')
    require((info['sequence_count'] == 0
             and info['sequence_index'] == info['sequence_file_id'] == -1)
            or (1 <= info['sequence_count'] <= 16
                and 0 <= info['sequence_index'] < info['sequence_count']
                and 1 <= info['sequence_file_id'] <= 64516),
            'Data Matrix structured append metadata mismatch')
    require(info['gs1'] == (info['fnc1_position'] == 1)
            and ((info['fnc1_position'] != 2 and info['application_indicator'] == -1)
                 or (info['fnc1_position'] == 2
                     and (66 <= info['application_indicator'] <= 91
                          or 98 <= info['application_indicator'] <= 123
                          or 130 <= info['application_indicator'] <= 229))),
            'Data Matrix FNC1 metadata mismatch')
    require(info['has_text'] or barcode['text'] == '', 'unavailable Data Matrix text view')
    require(barcode['votes'] == 1 and barcode['scanlines'] == 0
            and barcode['qr_info'] is None, 'Data Matrix physical evidence/QR metadata mismatch')
    require(all(type(barcode.get(key)) is int for key in ('left', 'top', 'right', 'bottom'))
            and 0 <= barcode['left'] <= barcode['right']
            and 0 <= barcode['top'] <= barcode['bottom'], 'invalid Data Matrix bounds')


def validate_barcode(barcode):
    require(type(barcode) is dict and type(barcode.get('text')) is str
            and type(barcode.get('symbology')) is str, 'malformed barcode payload/type')
    require(barcode['symbology'] in LINEAR | {'QR_CODE', 'DATA_MATRIX'}, 'unknown barcode symbology')
    try:
        text_size = len(barcode['text'].encode('utf-8'))
    except UnicodeError as exc:
        raise AuditError('invalid payload text encoding') from exc
    require(text_size <= 8192, 'payload transport overflow')
    quad(barcode['corners'])
    require(number(barcode['fit_error']) and barcode['fit_error'] >= 0, 'invalid fit residual')
    for key in ('votes', 'scanlines'):
        require(type(barcode[key]) is int and barcode[key] >= 0, 'invalid physical evidence')
    if barcode['symbology'] == 'DATA_MATRIX':
        validate_data_matrix(barcode)
        return
    require(barcode.get('data_matrix_info') is None, 'non-Data-Matrix record has Data Matrix metadata')
    info = barcode['qr_info']
    if barcode['symbology'] != 'QR_CODE':
        require(info is None, 'linear record has QR metadata')
        return
    require(barcode['votes'] == 1 and barcode['scanlines'] == 0 and type(info) is dict,
            'QR physical evidence/metadata missing')
    fields = {'version', 'error_correction', 'mask', 'corrected_codewords', 'fnc1',
              'application_indicator', 'sequence_index', 'sequence_count', 'sequence_parity'}
    require(set(info) == fields and info['error_correction'] in ('L', 'M', 'Q', 'H'), 'QR metadata shape')
    require(all(type(info[key]) is int for key in fields - {'error_correction'}), 'QR metadata types')
    require(1 <= info['version'] <= 40 and 0 <= info['mask'] <= 7
            and 0 <= info['corrected_codewords'] and 0 <= info['fnc1'] <= 2,
            'QR metadata ranges')
    require((info['fnc1'] == 2 and (0 <= info['application_indicator'] <= 99
                                  or 165 <= info['application_indicator'] <= 190
                                  or 197 <= info['application_indicator'] <= 222))
            or (info['fnc1'] != 2 and info['application_indicator'] == -1), 'FNC1 metadata mismatch')
    require((info['sequence_count'] == 0 and info['sequence_index'] == info['sequence_parity'] == -1)
            or (1 <= info['sequence_count'] <= 16
                and 0 <= info['sequence_index'] < info['sequence_count']
                and 0 <= info['sequence_parity'] <= 255), 'structured append metadata mismatch')


def terminal_failure(row):
    required = {'barcodes', 'complete', 'stop_reason', 'elapsed_ms', 'outer_elapsed_ms'}
    require(required.issubset(row), 'terminal outcome is missing raw evidence fields')
    if not row.get('error'):
        return False
    require(type(row['error']) is str and bool(row['error']), 'malformed terminal error')
    return (row['barcodes'] == [] and row.get('error_kind') in ('input', 'worker')
            and row.get('protocol_error') is not True
            and all(row[name] is None for name in required - {'barcodes'}))


def score(row, references, *, kind='QR_CODE', budget=500):
    """Score frozen expectations, never row success/status/expected/matches fields."""
    require(type(row.get('barcodes')) is list, 'raw barcode list missing')
    if terminal_failure(row):
        return False
    require(type(row.get('complete')) is bool
            and row.get('stop_reason') in ('complete', 'deadline', 'region_limit', 'work_limit'),
            'raw completion metadata missing')
    require(row['complete'] == (row['stop_reason'] == 'complete'), 'inconsistent completion metadata')
    for name in ('elapsed_ms', 'outer_elapsed_ms'):
        require(number(row.get(name)) and row[name] >= 0, 'raw clock missing/nonfinite: ' + name)
    for barcode in row['barcodes']:
        validate_barcode(barcode)
    timely = row['elapsed_ms'] <= budget and row['outer_elapsed_ms'] <= budget
    barcodes = row['barcodes']
    if kind != 'QR_CODE':
        expected = references[0]['value']
        def same(barcode):
            text, actual_kind = barcode['text'], barcode['symbology']
            return ((text == expected and actual_kind == kind)
                    or (kind == 'UPC_A' and len(expected) == 12 and expected.isascii() and expected.isdigit()
                        and actual_kind == 'EAN_13' and text == '0' + expected)
                    or (kind == 'EAN_13' and len(expected) == 13 and expected.startswith('0')
                        and expected.isascii() and expected.isdigit()
                        and actual_kind == 'UPC_A' and text == expected[1:]))
        # Preserve the established linear timely-correct-partial policy, even
        # for a truthful deadline partial. QR has the stricter no-deadline rule.
        return timely and not row.get('error') and len(barcodes) == 1 and same(barcodes[0])
    exact = Counter((b['symbology'], b['text']) for b in barcodes) == Counter(
        ('QR_CODE', ref['value']) for ref in references)
    edges = [[j for j, ref in enumerate(references)
              if b['symbology'] == 'QR_CODE' and b['text'] == ref['value']
              and polygon_iou(b['corners'], ref['corners']) >= .8] for b in barcodes]
    return (bool(references) and timely and not row.get('error') and row['stop_reason'] != 'deadline'
            and exact and full_matching(edges, len(references)))


