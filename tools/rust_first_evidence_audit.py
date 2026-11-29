#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independently close the four-target rust-first-localized-v1 generated cohort.

Authenticates complete passing or failing measurements, then scores immutable
sidecar truth with the independent historical audit's clipping/matching code.
Never scans, builds, retries, generates inputs, or rewrites an existing report.
Use --report TARGET=SUMMARY three times per target, --build-proof TARGET=PATH,
--consumer-commands TARGET=PATH, and --output FRESH_JSON. Rust must qualify;
Java/browser timing failures remain explicit independent target observations.

Opt-in --suite pdf417-rust-localized-v1 --target rust --fixed-inputs PATH
requires five final reports and three --baseline-report rust=PATH arguments,
plus --baseline-build-proof/--baseline-consumer-commands retained receipts.
It independently replays all 4200 final and 2200 paired historical calls.
Core-count --suite pdf417-rust-core-count-localized-v1 uses the SAME frozen
inventory and grading, authenticating only ADR0108's explicit ABI/options/shared
pool tooling transition from the retained PDF policy. Each protocol2 row binds
500ms/8191/max32, hardware/allocation, ready ownership and admission intervals.
Two persistent owners must acknowledge shutdown, exit zero and be reaped.
Only globally single-image serial admission is accepted for current performance;
historical policy authentication is never relaxed or relabelled.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

from independent_decoding_audit import (AuditError, document, full_matching, journal,
                                        number, polygon_iou, require, resolve, validate_barcode)
from rust_first_fixed_inputs import COHORTS, LEGACY_SUITE, verify_inventory

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ('rust', 'java', 'wasm', 'wasm-threads')
TYPES = tuple(kind for kind, _, _ in COHORTS)


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def shared_core_sources(proof_sources):
    """Compare only independently enumerated Rust inputs shared by all scopes.

    Each complete target receipt is authenticated separately. Native FFI and
    platform executor leaves intentionally differ in membership, not core policy.
    """
    from rust_build_proof import source_paths
    memberships = [
        {str(path.relative_to(ROOT)) for path in source_paths((target,))
         if path.is_relative_to(ROOT / 'src/rust')}
        for target in TARGETS
    ]
    common = set.intersection(*memberships)
    require(bool(common) and common.issubset(proof_sources),
            'missing independently enumerated shared Rust source')
    return {name: proof_sources[name] for name in sorted(common)}


def same_payload(reference, barcode, kind):
    if kind in ('PDF417', 'MICROPDF417'):
        info = barcode.get('pdf417_info')
        return (barcode['symbology'] == kind and type(info) is dict
                and bytes(info['payload_bytes']).hex() == reference['payload_bytes_hex']
                and all(info[actual] == reference[expected] for actual, expected in (
                    ('variant', 'variant'), ('rows', 'rows'), ('columns', 'columns'),
                    ('error_correction_level', 'ecc'),
                    ('error_correction_codewords', 'ecc_codewords'), ('eci', 'eci'))))
    if kind == 'DATA_MATRIX':
        return (barcode['symbology'] == kind and
                bytes(barcode['data_matrix_info']['payload_bytes']).hex() == reference['payload_bytes_hex'])
    value, text, actual = reference['value'], barcode['text'], barcode['symbology']
    return ((actual == kind and text == value)
            or (kind == 'UPC_A' and len(value) == 12 and value.isascii() and value.isdigit()
                and actual == 'EAN_13' and text == '0' + value)
            or (kind == 'EAN_13' and len(value) == 13 and value.startswith('0')
                and value.isascii() and value.isdigit() and actual == 'UPC_A' and text == value[1:]))


def independent_grade(row, references, kind, *, pdf_suite=False):
    """No producer grade/status/matches, expected text, or polygon implementation."""
    require(type(row.get('barcodes')) is list, 'missing raw barcode records')
    if row.get('error'):
        require(type(row['error']) is str, 'malformed raw error')
        return {'success': False, 'status': 'error'}
    require(type(row.get('complete')) is bool and row.get('stop_reason') in
            ('complete', 'deadline', 'region_limit', 'work_limit'), 'invalid completion metadata')
    require(row['complete'] == (row['stop_reason'] == 'complete'), 'inconsistent completion metadata')
    for key in ('elapsed_ms', 'outer_elapsed_ms'):
        require(number(row.get(key)) and row[key] >= 0, 'missing/nonfinite public clock: ' + key)
    for barcode in row['barcodes']:
        require(type(barcode) is dict, 'malformed raw barcode record')
        if (pdf_suite or kind in ('PDF417', 'MICROPDF417')) and barcode.get('symbology') in ('PDF417', 'MICROPDF417'):
            validate_pdf_barcode(barcode)
        else:
            require(barcode.get('pdf417_info') is None, 'non-PDF record carries PDF metadata')
            validate_barcode(barcode)
    barcodes = row['barcodes']
    exact_edges = [[j for j, ref in enumerate(references) if same_payload(ref, barcode, kind)]
                   for barcode in barcodes]
    edges = [[j for j in exact_edges[i]
              if polygon_iou(barcode['corners'], references[j]['corners']) >= .80]
             for i, barcode in enumerate(barcodes)]
    exact = bool(references) and full_matching(exact_edges, len(references))
    geometry = bool(references) and full_matching(edges, len(references))
    status = ('over_budget' if row['elapsed_ms'] > 500 or row['outer_elapsed_ms'] > 500 else
              'deadline' if row['stop_reason'] == 'deadline' else
              'no_decode' if not barcodes else 'payload_mismatch' if not exact else
              'geometry_mismatch' if not geometry else 'success')
    return {'success': status == 'success', 'status': status}


def audit_report(path, auth, normalized, *, root=ROOT, source_root=None):
    from decoding_qualification import authenticate_generated_report
    integrity = authenticate_generated_report(path, auth, require_pass=False,
                                              data_root=root, source_root=source_root)
    report = document(path, root=root)
    output = resolve(report['output_dir'], root=root)
    rows = journal(output / 'outcomes.jsonl', root=root)
    retained = {(row['symbology'], row['index']): row for row in rows}
    per_type = {}
    for kind in report['selected_types']:
        dataset = resolve(report['datasets'][kind]['path'], root=root)
        manifest = document(dataset / 'manifest.json', root=root)
        grades = []
        for entry in manifest['entries']:
            reference = document(dataset / entry['reference'], root=root)
            row = retained[kind, entry['index']]
            require(reference['image']['normalized_sha256'] == normalized[str(dataset / entry['image'])],
                    'normalized live pixels differ from immutable sidecar')
            grade = independent_grade(row, reference['objects'], kind)
            require(grade['success'] is row['success'] and grade['status'] == row['status'],
                    f'independent raw grade mismatch: {kind}/{entry["index"]}')
            grades.append(grade)
        successes = sum(grade['success'] for grade in grades)
        total = len(grades)
        recorded = report['per_type'][kind]
        require(successes == recorded['successes'] and
                dict(Counter(grade['status'] for grade in grades)) == recorded['statuses'],
                'independent type totals differ from report')
        per_type[kind] = {'successes': successes, 'scheduled': total,
                          'required_successes': (9 * total + 9) // 10,
                          'passed': 10 * successes >= 9 * total,
                          'statuses': dict(Counter(grade['status'] for grade in grades)),
                          'api_clock_ms': recorded['api_clock_ms'],
                          'outer_clock_ms': recorded['outer_clock_ms']}
    return {'integrity': integrity, 'passed': all(row['passed'] for row in per_type.values()),
            'complete': report['complete'], 'per_type': per_type,
            'process_cleanup': report['process_cleanup'], 'errors': report['errors'],
            'independent_matching': 'historical-independent-convex-clipping-and-augmenting-paths'}


def assignments(values, multiple=False):
    result = {}
    for value in values:
        target, separator, path = value.partition('=')
        require(separator and target in TARGETS and path, 'expected TARGET=PATH')
        if multiple:
            result.setdefault(target, []).append(Path(path).resolve())
        else:
            require(target not in result, 'duplicate target argument')
            result[target] = Path(path).resolve()
    require(set(result) == set(TARGETS), 'all four exact target scopes are required')
    return result


def legacy_main():
    from barry.images import load_gray
    from decoding_qualification import authentication, canonical_hash
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', action='append', required=True)
    parser.add_argument('--build-proof', action='append', required=True)
    parser.add_argument('--consumer-commands', action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--fixed-inputs', type=Path, required=True)
    parser.add_argument('--data-root', type=Path, default=ROOT)
    parser.add_argument('--source-root', type=Path, default=ROOT,
                        help='Producer source tree matching the frozen contracts; archived for historical replay.')
    args = parser.parse_args()
    reports, proofs, commands = (assignments(args.report, True), assignments(args.build_proof),
                                assignments(args.consumer_commands))
    require(all(len(paths) == 3 for paths in reports.values()), 'exactly three reports per target required')
    require(len({path for paths in reports.values() for path in paths}) == 12, 'duplicate report path')
    data_root, source_root = args.data_root.absolute(), args.source_root.absolute()
    fixed_inputs = resolve(args.fixed_inputs, root=data_root)
    baseline = verify_inventory(fixed_inputs, root=data_root, source_root=source_root)
    require(baseline.get('suite', LEGACY_SUITE) == LEGACY_SUITE,
            'legacy audit requires the exact historical linear/QR/DM inventory')
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve before expensive work; even failed audits are immutable evidence.
    with output.open('x', encoding='utf-8'):
        pass
    result = {'schema_version': 1, 'status': 'incomplete', 'started_at': datetime.now(timezone.utc).isoformat(),
              'auditor_sha256': checksum(__file__), 'targets': {}, 'errors': [],
              'limits': ['Selected generated cohorts only; no photo or universal field recall claim.',
                         'Only Rust is a hard performance gate; all target measurements remain visible.']}
    try:
        current = verify_inventory(fixed_inputs, root=data_root, source_root=source_root)
        require(baseline == current, 'fixed inputs changed before audit')
        normalized = {}
        for cohort in current['cohorts']:
            dataset = resolve(cohort['path'], root=data_root)
            manifest = document(dataset / 'manifest.json', root=data_root)
            for entry in manifest['entries']:
                image = load_gray(dataset / entry['image'])
                reference = document(dataset / entry['reference'], root=data_root)
                identity = reference['image']
                require((image.width, image.height) == (identity['width'], identity['height']),
                        'normalized dimensions differ from immutable truth')
                normalized[str(dataset / entry['image'])] = hashlib.sha256(image.tobytes()).hexdigest()
        shared = None
        for target in TARGETS:
            auth = authentication(proofs[target], commands[target], backend=target,
                                  data_root=data_root, source_root=source_root)
            common = {'policy': auth['qualification_policy'], 'assets': auth['assets'],
                      'core': shared_core_sources(auth['proof']['sources']),
                      'fixed_inputs_sha256': checksum(fixed_inputs)}
            if shared is None:
                shared = common
            require(common == shared, 'targets do not use one final shared policy/core/assets/input cohort')
            measured = [audit_report(path, auth, normalized, root=data_root, source_root=source_root)
                        for path in reports[target]]
            combined = {}
            for measurement in measured:
                require(not set(combined).intersection(measurement['per_type']), 'duplicate measured type')
                combined.update(measurement['per_type'])
            require(set(combined) == set(TYPES), 'missing format in full target suite')
            result['targets'][target] = {'passed': all(row['passed'] for row in combined.values()),
                                         'per_type': combined, 'reports': measured}
        require(baseline == verify_inventory(fixed_inputs, root=data_root, source_root=source_root),
                'fixed inputs changed during independent audit')
        result['shared_final_cohort_sha256'] = canonical_hash(shared)
        result['runtime_observations_authenticated'] = True
        result['rust_qualified'] = result['targets']['rust']['passed']
        result['status'] = 'passed' if result['rust_qualified'] else 'rust-gate-failed'
    except Exception as error:
        result['status'] = 'failed'
        result['errors'].append(type(error).__name__ + ': ' + str(error))
        raise
    finally:
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + '\n')
    print(output)
    return 0 if result['rust_qualified'] else 1


PDF_SUITE = 'pdf417-rust-localized-v1'
CORE_SUITE = 'pdf417-rust-core-count-localized-v1'
CORE_RUNTIME = {'profile': 'owned-rust-v2', 'flags': [], 'abi': 6,
                'options_contract': 2, 'protocol_version': 2,
                'execution_profile': 'shared-pool-v2', 'supported_symbologies': 8191,
                'allocation': 'caller-controlled', 'auto_participants': 'min(2,available-cpus)'}
HISTORICAL_RUNTIME = {'profile': 'owned-rust-v1', 'flags': [], 'abi': 5}
# Only production options/execution plumbing may change outside Rust recognition.
# Corpus writers, sidecars, geometry, inputs, models and package runtimes are NOT
# included. Both sides retain complete authenticated source-byte custody.
CORE_TOOLING_TRANSITION = frozenset((
    'tools/portable_decoding_reference_run.py', 'tools/consumers.py',
    'tools/raw_protocol.py', 'tools/evaluate.py', 'tools/decoding_qualification.py',
    'tools/generated_decoding_quality.py', 'tools/rust_first_evidence_audit.py',
    'tools/rust_build_proof.py', 'src/barry/__init__.py',
    'tools/ean_upc_reference_run.py', 'tools/qr_decoding_reference_run.py',
    'tools/decoding_reference_run.py', 'tools/platform_performance_iteration.py',
    'tools/conformance.py',
    'src/barry/native.py', 'src/barry/results.py', 'bindings/c/barry.h',
    'examples/c/barry_consumer.c', 'examples/cpp/barry_smoke.cpp'))
PDF_TYPES = TYPES + ('PDF417', 'MICROPDF417')


def validate_pdf_barcode(barcode):
    """Independent transport check: no producer validator or grading imports."""
    from independent_decoding_audit import quad
    require(type(barcode) is dict and barcode.get('symbology') in PDF_TYPES[-2:],
            'invalid stacked type')
    info = barcode.get('pdf417_info')
    fields = {'payload_bytes', 'has_text', 'variant', 'rows', 'columns',
              'error_correction_level', 'error_correction_codewords', 'corrected_codewords',
              'eci', 'eci_controls', 'reader_initialization', 'macro_info'}
    require(type(info) is dict and set(info) == fields, 'missing/extra PDF metadata')
    data = info['payload_bytes']
    require(type(data) is list and len(data) <= 4096 and
            all(type(v) is int and 0 <= v < 256 for v in data), 'invalid PDF bytes')
    require(all(type(info[k]) is bool for k in ('has_text', 'reader_initialization')) and
            all(type(info[k]) is int for k in
                ('rows', 'columns', 'error_correction_codewords', 'corrected_codewords')),
            'invalid PDF metadata scalar types')
    rows, cols, checks = info['rows'], info['columns'], info['error_correction_codewords']
    if barcode['symbology'] == 'PDF417':
        level = info['error_correction_level']
        require(info['variant'] in ('full', 'compact') and type(level) is int and 0 <= level <= 8
                and checks == 2 << level and 3 <= rows <= 90 and 1 <= cols <= 30
                and checks + 1 < rows * cols <= 928, 'invalid full/compact layout/ECC')
    else:
        # Independent normative layout/ECC inventory, not the writer's schedule.
        layouts = {
            1: {11: 7, 14: 7, 17: 7, 20: 8, 24: 8, 28: 8},
            2: {8: 8, 11: 9, 14: 9, 17: 10, 20: 11, 23: 13, 26: 15},
            3: {6: 12, 8: 14, 10: 16, 12: 18, 15: 21, 20: 26, 26: 32, 32: 38, 38: 44, 44: 50},
            4: {4: 8, 6: 12, 8: 14, 10: 16, 12: 18, 15: 21, 20: 26, 26: 32, 32: 38, 38: 44, 44: 50}}
        require(info['variant'] == 'micro' and info['error_correction_level'] is None and
                layouts.get(cols, {}).get(rows) == checks, 'invalid Micro layout/ECC')
    require(0 <= info['corrected_codewords'] <= checks, 'unbounded PDF corrections')
    require(barcode.get('qr_info') is None and barcode.get('data_matrix_info') is None,
            'stacked record has foreign metadata')
    quad(barcode.get('corners'))
    require(number(barcode.get('fit_error')) and barcode['fit_error'] >= 0 and
            type(barcode.get('votes')) is int and barcode['votes'] == 1 and
            type(barcode.get('scanlines')) is int and barcode['scanlines'] == 0 and
            all(type(barcode.get(k)) is int for k in ('left', 'top', 'right', 'bottom')) and
            0 <= barcode['left'] <= barcode['right'] and 0 <= barcode['top'] <= barcode['bottom'],
            'invalid PDF physical evidence')
    controls = info['eci_controls']
    require(type(controls) is list and len(controls) <= 928, 'invalid PDF controls')
    cursor, charset, pieces, opaque = 0, None, [], False
    for item in controls:
        require(type(item) is list and len(item) == 3 and
                all(type(v) is int for v in item), 'invalid PDF ECI triple')
        position, code, assignment = item
        require(cursor <= position <= len(data) and
                ((code == 927 and 0 <= assignment < 900) or
                 (code == 926 and 900 <= assignment < 810900) or
                 (code == 925 and 810900 <= assignment < 811800)), 'invalid PDF ECI control')
        if code == 927:
            pieces.append((cursor, position, charset))
            cursor, charset = position, assignment
        else:
            # Interpretation controls are retained, never guessed as a charset.
            pieces.append((cursor, position, charset))
            cursor, opaque = position, True
    pieces.append((cursor, len(data), charset))
    require(info['eci'] == charset and (charset is None or type(info['eci']) is int),
            'PDF ECI last assignment mismatch')
    text = barcode.get('text')
    require(type(text) is str, 'PDF text is not a string')
    try:
        require(len(text.encode('utf-8')) <= 8192, 'PDF text overflow')
        if info['has_text']:
            require(not opaque, 'unknown interpretation claims text')
            codecs = {None: 'ascii', 3: 'latin1', 26: 'utf-8'}
            expected = ''.join(bytes(data[a:b]).decode(codecs[e], errors='strict')
                               for a, b, e in pieces)
            require(text == expected, 'PDF text is not the strict declared byte view')
        else:
            require(text == '', 'byte-only PDF has text')
    except (UnicodeError, KeyError) as error:
        raise AuditError('invalid/unsupported PDF text interpretation') from error
    macro = info['macro_info']
    if macro is not None:
        require(type(macro) is dict and
                set(macro) == {'segment_index', 'file_id', 'last_segment', 'optional_fields'},
                'invalid PDF Macro shape')
        require(type(macro['segment_index']) is int and 0 <= macro['segment_index'] <= 99998 and
                type(macro['last_segment']) is bool and type(macro['file_id']) is str and
                bool(macro['file_id']) and type(macro['optional_fields']) is list and
                len(macro['optional_fields']) <= 928 and
                all(type(v) is int and 0 <= v <= 928 for v in macro['optional_fields']),
                'invalid PDF Macro values')
        try:
            require(len(macro['file_id'].encode('utf-8')) <= 8192, 'PDF Macro file id overflow')
        except UnicodeError as error:
            raise AuditError('invalid PDF Macro file id') from error
        optional = macro['optional_fields']
        starts = [i for i, word in enumerate(optional) if word == 923]
        require(not optional or starts and starts[0] == 0, 'Macro optional field lacks marker')
        selectors = set()
        for start, end in zip(starts, starts[1:] + [len(optional)]):
            require(end - start >= 3 and optional[start + 1] in range(7) and
                    optional[start + 1] not in selectors,
                    'invalid/duplicate/empty Macro field')
            selector = optional[start + 1]
            selectors.add(selector)
            independent_optional_stream(optional[start + 2:end], selector)


def independent_optional_stream(words, selector):
    """Validate compaction independently, retaining raw Appendix-G fields."""
    mode, cursor, emitted = ('numeric' if selector in (1, 2, 5, 6) else 'text'), 0, False
    pending = False
    while cursor < len(words):
        run = []
        while cursor < len(words) and words[cursor] < 900:
            run.append(words[cursor])
            cursor += 1
        emitted |= bool(run)
        if run:
            pending = False
        if mode == 'numeric':
            for offset in range(0, len(run), 15):
                group = run[offset:offset + 15]
                value = sum(word * 900 ** power for power, word in enumerate(reversed(group)))
                require(len(str(value)) >= 2 and str(value).startswith('1'), 'Macro numeric sentinel missing')
        if mode in ('bytes', 'six'):
            require(mode != 'six' or len(run) % 5 == 0, 'invalid Macro six-byte group')
            groups, tail = divmod(len(run), 5)
            for offset in range(groups):
                value = sum(word * 900 ** (4 - power) for power, word in enumerate(run[5 * offset:5 * offset + 5]))
                require(value < 2 ** 48, 'Macro byte group overflow')
            require(not tail or max(run[-tail:]) <= 255, 'Macro byte tail is not octets')
        if cursor == len(words):
            break
        control = words[cursor]
        cursor += 1
        if control in (900, 901, 902, 924):
            require(not pending, 'truncated Macro mode latch')
            mode = {900: 'text', 901: 'bytes', 902: 'numeric', 924: 'six'}[control]
            pending = control != 900
        elif control == 913:
            require(mode == 'text' and cursor < len(words) and words[cursor] <= 255,
                    'invalid Macro byte shift')
            emitted = True
            cursor += 1
        elif control in (925, 926, 927):
            arguments = 2 if control == 926 else 1
            require(cursor + arguments <= len(words) and
                    all(word < 900 for word in words[cursor:cursor + arguments]), 'truncated Macro ECI')
            cursor += arguments
        else:
            require(False, 'illegal nested/reserved Macro control')
    require(emitted and not pending, 'Macro optional field emits no data/truncated mode')


def frozen_cases(inventory, *, root=ROOT):
    """Reconstruct selection independently from complete authenticated parents."""
    from barry.images import load_gray
    cases, schedule = {}, []
    require(inventory.get('suite') == PDF_SUITE, 'wrong fixed inventory suite')
    require(tuple(c['symbology'] for c in inventory['cohorts']) == PDF_TYPES,
            'fixed inventory format membership/order changed')
    for cohort in inventory['cohorts']:
        kind = cohort['symbology']
        dataset = resolve(cohort['path'], root=root)
        manifest = document(dataset / 'manifest.json', root=root)
        parent_count = 1000 if kind in ('QR_CODE', 'DATA_MATRIX', 'PDF417', 'MICROPDF417') else 200
        count = 1000 if kind in PDF_TYPES[-2:] else 200
        require(cohort['parent_count'] == parent_count and cohort['measurement_count'] == count and
                len(manifest['entries']) == parent_count and
                [e['index'] for e in manifest['entries']] == list(range(parent_count)),
                'invalid frozen parent/measurement count or original indices')
        parents, groups = [], {}
        for entry in manifest['entries']:
            reference = document(dataset / entry['reference'], root=root)
            image = load_gray(dataset / entry['image'])
            require((image.width, image.height) ==
                    (reference['image']['width'], reference['image']['height']) and
                    hashlib.sha256(image.tobytes()).hexdigest() == reference['image']['normalized_sha256'],
                    'normalized pixels differ from authenticated truth')
            require(len(reference['objects']) == 1 and reference['objects'][0]['symbology'] == kind,
                    'unexpected frozen truth multiplicity/type')
            identity = kind + '/' + Path(entry['image']).name
            case = {'symbology': kind, 'index': entry['index'], 'image_id': identity,
                    'dataset': str(dataset), 'entry': entry, 'reference': reference}
            parents.append(case)
            encoding = reference['recipe']['parameters']['encoding']
            shape = ('square' if encoding['rows'] == encoding['columns'] else 'rectangle') if kind == 'DATA_MATRIX' else ''
            groups.setdefault((entry['category'], shape), []).append(case)
        if kind in ('QR_CODE', 'DATA_MATRIX'):
            indices = sorted(case['index'] for group in groups.values()
                             for case in sorted(group, key=lambda c: (
                                 hashlib.sha256(c['image_id'].encode('utf-8')).hexdigest(), c['image_id']))[:len(group) // 5])
        else:
            indices = list(range(parent_count))
        require(len(indices) == count and cohort['selected_indices'] == indices,
                'frozen selection differs from independently ranked parent')
        for index in indices:
            case = parents[index]
            key = kind, index
            require(key not in cases, 'duplicate frozen scheduled identity')
            cases[key] = case
            schedule.append({k: case[k] for k in ('symbology', 'index', 'image_id')})
    require(inventory['schedule'] == schedule and len(schedule) == 4200,
            'frozen complete schedule differs from independent reconstruction')
    return cases


def authenticate_grading_transition(report, historical, current, *, root=ROOT):
    """Authorize plumbing changes, not changed grading or unauthenticated bytes."""
    import ast
    import base64
    archive = document(resolve(report['output_dir'], root=root) / 'source-snapshot.json', root=root)['files']
    protected = {
        'tools/generated_decoding_quality.py': (
            'passes_type', '_required', 'historical_passes_type', 'historical_required',
            '_clock', '_finite', '_barcode_shape', '_same_value',
            'historical_grade_linear_result', 'grade_result', 'grade_qr_result',
            'grade_datamatrix_result', '_input_metadata', 'BUDGET_MS', 'MAX_REGIONS',
            '_EAN_UPC', '_LINEAR', '_MATRIX', '_PDF417'),
        'tools/raw_protocol.py': (
            'validate_qr_info', 'validate_data_matrix_info', 'validate_pdf417_info',
            '_validate_pdf_optional_stream'),
    }
    def comparison_path(name):
        # This retained grading-only comparison keeps the report's historical
        # keys intact. Fresh execution authentication never uses this locator.
        public = name.startswith(('src/', 'bindings/', 'examples/')) or name in (
            'tools/consumers.py', 'tools/raw_protocol.py', 'tools/rust_build_proof.py',
            'tools/decoding_qualification.py', 'tools/generated_decoding_quality.py',
            'tools/rust_first_evidence_audit.py')
        return (ROOT if public else Path(root)) / name
    for name in CORE_TOOLING_TRANSITION:
        if historical['sources'].get(name) == current['sources'].get(name):
            continue
        require(name in historical['sources'] and name in current['sources'],
                'tooling transition cannot add/remove evaluator membership: ' + name)
        require(checksum(comparison_path(name)) == current['sources'][name]['sha256'],
                'current transition source bytes changed: ' + name)
    for name, members in protected.items():
        old_bytes = base64.b64decode(archive[name]['content'], validate=True)
        new_bytes = comparison_path(name).read_bytes()
        require(hashlib.sha256(old_bytes).hexdigest() == historical['sources'][name]['sha256'] and
                hashlib.sha256(new_bytes).hexdigest() == current['sources'][name]['sha256'],
                'grading source bytes are not authenticated')
        def definitions(data):
            result = {}
            for node in ast.parse(data).body:
                names = ([node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                         else [target.id for target in node.targets if isinstance(target, ast.Name)]
                         if isinstance(node, ast.Assign) else [])
                for member in names:
                    if member in members:
                        require(member not in result, 'duplicate grading definition: ' + member)
                        result[member] = ast.dump(node, include_attributes=False)
            require(set(result) == set(members), 'missing protected grading definition')
            return result
        require(definitions(old_bytes) == definitions(new_bytes),
                'authorized tooling transition changed protected grading: ' + name)


def validate_core_execution(report, auth, rows):
    """Independent protocol/options/allocation/owner/admission replay; no scans."""
    require(auth.get('qualification_policy', {}).get('name') == CORE_SUITE and
            auth.get('target_scope') == 'rust' and auth.get('runtime') == CORE_RUNTIME and
            auth.get('proof', {}).get('runtime') == CORE_RUNTIME,
            'core-count execution requires the exact authorized Rust runtime')
    allocation = auth.get('allocation')
    require(type(allocation) is dict, 'missing authenticated execution allocation')
    available, limit = allocation.get('available_cpus'), allocation.get('resolved_participants')
    requested = allocation.get('requested_participants')
    require(type(available) is int and type(limit) is int and 1 <= limit <= available and
            type(requested) is int and 0 <= requested <= available and
            limit == (min(2, available) if requested == 0 else requested),
            'invalid authenticated participant allocation')
    hardware = allocation.get('hardware')
    require(type(hardware) is dict and
            all(type(hardware.get(k)) is str and hardware[k] for k in
                ('system', 'machine', 'release', 'version')),
            'missing recorded hardware identity')
    capacities = [hardware.get(k) for k in ('cpu_count', 'process_cpu_count')
                  if hardware.get(k) is not None]
    affinity = hardware.get('affinity')
    require(bool(capacities) and all(type(n) is int and n > 0 for n in capacities) and
            (affinity is None or type(affinity) is list and affinity and
             all(type(n) is int and n >= 0 for n in affinity) and len(set(affinity)) == len(affinity)),
            'invalid recorded hardware capacity')
    expected_available = hardware.get('process_cpu_count')
    if expected_available is None:
        expected_available = len(affinity) if affinity is not None else hardware.get('cpu_count')
    require(available == expected_available, 'execution allocation differs from recorded hardware')
    profile = report.get('execution_profile')
    require(type(profile) is dict and profile.get('profile') == 'shared-pool-v2' and
            type(profile.get('participants')) is int and profile['participants'] == limit and
            type(profile.get('available_cpus')) is int and profile['available_cpus'] == available,
            'report execution profile differs from authenticated allocation')
    require(profile.get('image_admission') == 'serial-between-two-ready-owners',
            'performance measurements require one image at a time')
    validate_lifecycle(report.get('process_cleanup'), report.get('peak_outstanding_calls'))
    cleanup = report['process_cleanup']
    require(set(profile) == {'profile', 'participants', 'available_cpus', 'image_admission'} and
            report['peak_outstanding_calls'] == 1, 'serial core admission overlapped owners')
    fields = {'available_cpus', 'participant_limit', 'pool_helpers',
              'participants_used', 'peak_participants'}
    def execution(value, *, ready=False, expired=False):
        require(type(value) is dict and set(value) == fields and
                all(type(value[k]) is int for k in fields) and
                value['available_cpus'] == available and value['participant_limit'] == limit and
                value['pool_helpers'] == available - 1 and
                (value['participants_used'] == value['peak_participants'] == 0 if ready else
                 (expired and value['participants_used'] == value['peak_participants'] == 0) or
                 1 <= value['peak_participants'] <= value['participants_used'] <= limit),
                'execution facts differ from hardware/ready/profile allocation')
    for owner in cleanup:
        ready = owner.get('ready_metadata')
        require(type(ready) is dict and ready.get('ready') is True and
                ready.get('operation') == 'scan' and
                all(type(ready.get(k)) is int and ready[k] == value for k, value in
                    (('protocol_version', 2), ('options_contract', 2), ('supported_symbologies', 8191))),
                'owner capability/options handshake changed')
        execution(ready.get('execution'), ready=True)
    owners = {owner['pid']: owner for owner in cleanup}
    seen, intervals = set(), []
    ready_at = max(owner['ready_monotonic'] for owner in cleanup)
    expected_options = {'budget_ms': 500, 'symbology_mask': 8191, 'max_regions': 32,
                        'protocol_version': 2, 'options_contract': 2}
    for row in rows:
        options = row.get('request_options')
        require(type(options) is dict and set(options) == set(expected_options) and
                all(type(options[k]) is int and options[k] == v for k, v in expected_options.items()),
                'row lost/changed explicit all-supported production options')
        pid = row.get('owner_pid')
        require(type(pid) is int and pid in owners, 'row is not bound to a persistent ready owner')
        seen.add(pid)
        execution(row.get('execution'),
                  expired=row.get('complete') is False and row.get('stop_reason') == 'deadline')
        start, finish = row.get('admission_started'), row.get('admission_finished')
        require(number(start) and number(finish) and ready_at <= start <= finish,
                'row admission precedes both owners ready or has invalid chronology')
        intervals.append((start, finish, pid))
    require(seen == set(owners), 'both persistent owners must process measured calls')
    active = {}
    observed_peak = 0
    for start, finish, pid in sorted(intervals):
        active = {owner: end for owner, end in active.items() if end > start}
        require(not active, 'image admissions overlap allocation')
        active[pid] = finish
        observed_peak = max(observed_peak, len(active))
    require(observed_peak == report['peak_outstanding_calls'], 'declared admission peak differs from rows')


def retained_baseline_auth(paths, proof_path, commands_path, final_auth, *, root=ROOT):
    """Read-only historical replay, never an authentication token for new scans."""
    from decoding_qualification import canonical_hash, authenticate_source_snapshot
    from rust_build_proof import digest, inventory as file_inventory, files, artifact_paths
    reports = [document(path, root=root) for path in paths]
    auth = reports[0]['qualification']
    require(all(report.get('qualification') == auth for report in reports), 'baseline source cohorts differ')
    transition = final_auth.get('qualification_policy', {}).get('name') == CORE_SUITE
    if transition:
        from generated_decoding_quality import policy_identity
        require(auth.get('qualification_policy') == policy_identity(PDF_SUITE) and
                final_auth['qualification_policy'] == policy_identity(CORE_SUITE) and
                auth.get('runtime') == HISTORICAL_RUNTIME and
                final_auth.get('runtime') == CORE_RUNTIME and
                auth['proof'].get('runtime') == HISTORICAL_RUNTIME and
                final_auth['proof'].get('runtime') == CORE_RUNTIME,
                'unauthorized baseline policy/runtime transition')
    require(auth.get('target_scope') == final_auth.get('target_scope') == 'rust' and
            (transition or auth['qualification_policy'] == final_auth['qualification_policy']) and
            auth.get('fixed_inputs') == final_auth.get('fixed_inputs') and
            auth['assets'] == final_auth['assets'], 'baseline policy/model/input identity changed')
    require(all(auth.get(k) == final_auth.get(k) for k in
                ('python', 'executable', 'executable_sha256', 'packages') +
                (() if transition else ('runtime',))),
            'baseline evaluator runtime changed')
    require(auth.get('cohort_id') == canonical_hash({k: v for k, v in auth.items() if k != 'cohort_id'}) and
            auth.get('source_cohort_id') == canonical_hash({
                'sources': auth['sources'], 'qualification_policy': auth['qualification_policy'],
                'fixed_inputs': auth['fixed_inputs']}),
            'baseline authentication fingerprint changed')
    for path, field in ((proof_path, 'build_proof'), (commands_path, 'consumer_commands')):
        require(auth[field] == {'path': str(path.resolve()), 'sha256': checksum(path)},
                'baseline retained receipt pointer changed')
    proof, commands = document(proof_path, root=root), document(commands_path, root=root)
    require(auth['proof'] == proof and proof.get('target') == 'rust' and
            type(proof.get('schema_version')) is int and proof['schema_version'] == 1 and
            proof.get('build_identity') == digest({k: v for k, v in proof.items() if k != 'build_identity'}),
            'baseline build receipt changed')
    require(commands.get('build_proof') == auth['build_proof'] and
            commands.get('sources') == auth['sources'] and
            commands.get('assets') == auth['assets'] and
            commands.get('artifacts') == auth['artifacts'] and
            commands.get('evaluation_commands') == auth['commands'] and
            type(commands.get('schema_version')) is int and commands['schema_version'] == 2 and
            commands.get('kind') == 'rust-first-consumers' and
            commands.get('selftest_commands') == {'rust': auth['commands']['rust'][:-1]} and
            commands.get('target_scope') == 'rust' and
            commands.get('execution_identity') == proof['execution_identity'] == auth['execution_identity'],
            'baseline prepared execution identity changed')
    snapshot_dir = proof_path.parent / 'snapshot'
    require(file_inventory(files(snapshot_dir), snapshot_dir) == proof['build_snapshot'],
            'baseline retained build source bytes/membership changed')
    require(all(proof['build_snapshot'].get(name) == facts for name, facts in proof['sources'].items()) and
            all(proof['build_snapshot'].get(name) == facts for name, facts in proof['assets'].items()),
            'baseline build snapshot not bound to execution sources/assets')
    require(file_inventory(artifact_paths(proof_path.parent / 'products', 'rust'),
                           proof_path.parent / 'products') == proof['artifact_inventory'],
            'baseline binary artifacts changed')
    expected_artifacts = {}
    for name, facts in proof['artifact_inventory'].items():
        path = proof_path.parent / 'products' / name
        key = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
        expected_artifacts[key] = {'sha256': facts['sha256'], 'bytes': facts['size']}
    require(auth['artifacts'] == expected_artifacts, 'baseline prepared artifact membership changed')
    from rust_build_proof import ROLES
    require(proof['artifacts'] == ROLES['rust'] and auth['commands'] == {
        'rust': [str(proof_path.parent / 'products' / ROLES['rust']['rust_consumer']), '--ready']},
        'baseline executable is not the retained Rust consumer')
    for key in ('assets', 'execution_config', 'toolchains') + (() if transition else ('runtime',)):
        require(proof[key] == final_auth['proof'][key], 'baseline protected build identity changed: ' + key)
    expected_execution = digest({'target': 'rust', 'sources': proof['sources'], 'assets': proof['assets'],
                                 'execution_config': proof['execution_config'], 'runtime': proof['runtime'],
                                 'tools': proof['toolchains']['files'], 'artifacts': proof['artifact_inventory']})
    require(proof['execution_identity'] == expected_execution, 'baseline execution digest changed')
    def recognition(name):
        return (name.startswith(('native/rust/src/', 'examples/rust/src/',
                                 'tools/consumers/rust/src/'))
                and name.endswith('.rs')) or name == 'native/rust/Cargo.toml'
    before, after = auth['sources'], final_auth['sources']
    require({k: v for k, v in before.items()
             if not recognition(k) and not (transition and k in CORE_TOOLING_TRANSITION)} ==
            {k: v for k, v in after.items()
             if not recognition(k) and not (transition and k in CORE_TOOLING_TRANSITION)},
            'baseline evaluator/model/protected source identity changed')
    require(all(before.get(name) == {'sha256': facts['sha256'], 'bytes': facts['size']}
                for name, facts in {**proof['sources'], **proof['assets']}.items()),
            'baseline prepared sources differ from build receipt')
    # Archived source bytes independently bind each report's historical evaluator.
    for path, report in zip(paths, reports):
        authenticate_source_snapshot(resolve(report['output_dir'], root=root), report['source_snapshot'], auth)
    if transition:
        authenticate_grading_transition(reports[0], auth, final_auth, root=root)
    return auth


def pdf_audit_report(path, auth, cases, *, baseline=False, root=ROOT, source_root=None):
    from decoding_qualification import authenticate_generated_report
    integrity = authenticate_generated_report(path, auth, require_pass=False, retained_baseline=baseline,
                                              root=root if baseline else ROOT,
                                              data_root=root, source_root=source_root)
    report = document(path, root=root)
    validate_lifecycle(report.get('process_cleanup'), report.get('peak_outstanding_calls'))
    core_policy = auth.get('qualification_policy', {}).get('name') == CORE_SUITE
    selected = report['selected_types']
    expected = {key: case for key, case in cases.items() if key[0] in selected}
    rows = journal(resolve(report['output_dir'], root=root) / 'outcomes.jsonl', root=root)
    if core_policy:
        validate_core_execution(report, auth, rows)
    require(len(rows) == len(expected) and
            all(type(row.get('index')) is int for row in rows) and
            {(row.get('symbology'), row.get('index')) for row in rows} == set(expected),
            'independent replay has missing/duplicate/sparse schedule members')
    per_type, retained = {}, {}
    for row in rows:
        require(not row.get('error') and not row.get('protocol_error'),
                'runtime/protocol error invalidates the PDF suite')
        key = row['symbology'], row['index']
        case = expected[key]
        require(row.get('image_id') == case['image_id'] and row.get('entry') == case['entry'] and
                row.get('truth') == case['reference']['objects'][0] and
                resolve(row.get('dataset', ''), root=root).resolve() == Path(case['dataset']).resolve() and
                resolve(report['datasets'][key[0]]['path'], root=root).resolve() == Path(case['dataset']).resolve(),
                'independent scheduled truth/identity changed')
        grade = independent_grade(row, case['reference']['objects'], key[0], pdf_suite=True)
        require(row.get('success') is grade['success'] and row.get('status') == grade['status'],
                'independent raw grade mismatch: ' + case['image_id'])
        retained[key] = {**grade, 'image_id': case['image_id'], 'elapsed_ms': row['elapsed_ms'],
                         'outer_elapsed_ms': row['outer_elapsed_ms'], 'stop_reason': row['stop_reason'],
                         'barcodes': row['barcodes'],
                         'extra_outputs': [barcode for barcode in row['barcodes']
                                           if not any(same_payload(ref, barcode, key[0]) and
                                                      polygon_iou(barcode['corners'], ref['corners']) >= .80
                                                      for ref in case['reference']['objects'])],
                         'extra_output_count': max(0, len(row['barcodes']) - len(case['reference']['objects']))}
        if core_policy:
            retained[key].update({name: row[name] for name in
                                  ('request_options', 'execution', 'owner_pid',
                                   'admission_started', 'admission_finished')})
        reference = case['reference']['objects'][0]
        retained[key]['strata'] = {'category': case['entry']['category']}
        if key[0] in PDF_TYPES[-2:]:
            retained[key]['strata'].update({name: str(reference[name]) for name in
                                          ('variant', 'rows', 'columns', 'ecc', 'ecc_codewords', 'eci',
                                           'encoding', 'row_height')})
            retained[key]['strata']['layout'] = str(reference['rows']) + 'x' + str(reference['columns'])
            retained[key]['strata']['payload_bytes'] = str(reference['byte_length'])
            parameters = case['reference']['recipe']['parameters']
            retained[key]['strata']['payload_role'] = str(parameters['pdf417_coverage']['role'])
    for kind in selected:
        grades = [grade for key, grade in retained.items() if key[0] == kind]
        successes = sum(g['success'] for g in grades)
        recorded = report['per_type'][kind]
        statuses = dict(Counter(g['status'] for g in grades))
        clocks = {name: independent_distribution(grades, field) for name, field in
                  (('api_clock_ms', 'elapsed_ms'), ('outer_clock_ms', 'outer_elapsed_ms'))}
        require(recorded['successes'] == successes and recorded['statuses'] == statuses and
                recorded['scheduled'] == len(grades) and
                all(recorded[name] == value for name, value in clocks.items()),
                'independent report totals/clocks changed')
        per_type[kind] = {'successes': successes, 'scheduled': len(grades),
                          'required_successes': (9 * len(grades) + 9) // 10,
                          'passed': successes * 10 >= len(grades) * 9, 'statuses': statuses,
                          **clocks, 'strata': independent_strata(grades)}
    return {'integrity': integrity, 'per_type': per_type, 'rows': retained,
            'process_cleanup': report['process_cleanup'],
            **({'execution_profile': report['execution_profile'], 'allocation': auth['allocation'],
                'execution_observations': [
                    {name: row[name] for name in
                     ('symbology', 'index', 'image_id', 'request_options', 'execution', 'owner_pid',
                      'admission_started', 'admission_finished')} for row in rows]}
               if core_policy else {})}


def independent_distribution(rows, field):
    values = sorted(row[field] for row in rows)
    require(bool(values) and all(number(v) and v >= 0 for v in values), 'invalid public clock sample')
    return {'count': len(values), 'min': values[0], 'max': values[-1],
            'p50': values[(len(values) + 1) // 2 - 1],
            'p95': values[(95 * len(values) + 99) // 100 - 1]}


def independent_strata(rows):
    result = {}
    for row in rows:
        for name, value in row['strata'].items():
            group = result.setdefault(name, {}).setdefault(str(value), {'scheduled': 0, 'successes': 0})
            group['scheduled'] += 1
            group['successes'] += row['success']
    return result


def validate_lifecycle(cleanup, peak):
    require(type(cleanup) is list and len(cleanup) == 2 and
            type(peak) is int and 1 <= peak <= 2, 'invalid two-owner concurrency/lifecycle')
    pids = set()
    for owner in cleanup:
        require(type(owner) is dict and type(owner.get('pid')) is int and owner['pid'] > 0 and
                owner['pid'] not in pids and owner.get('ready') is True and
                owner.get('shutdown_acknowledged') is True and owner.get('reaped') is True and
                owner.get('shutdown_error') is None and type(owner.get('exitcode')) is int and
                owner['exitcode'] == 0, 'owner not acknowledged/reaped/zero-exit')
        pids.add(owner['pid'])
        require(all(number(owner.get(k)) and owner[k] >= 0 for k in
                    ('initialization_started', 'ready_monotonic', 'initialization_seconds')) and
                owner['ready_monotonic'] >= owner['initialization_started'] and
                owner['initialization_seconds'] == owner['ready_monotonic'] - owner['initialization_started'] and
                owner['initialization_seconds'] <= 60, 'invalid owner initialization chronology')


def paired_comparison(baseline, final):
    require(set(baseline) == set(final) and len(baseline) == 2200, 'paired regression schedule differs')
    result = {}
    for kind in TYPES:
        keys = sorted(key for key in baseline if key[0] == kind)
        before, after = sum(baseline[k]['success'] for k in keys), sum(final[k]['success'] for k in keys)
        changes = {'gained': [], 'lost': [], 'changed_observations': []}
        for key in keys:
            old, new = baseline[key], final[key]
            require(old['image_id'] == new['image_id'], 'paired frozen identity differs')
            detail = {'symbology': kind, 'index': key[1], 'image_id': old['image_id'],
                      'baseline': old, 'final': new}
            if old != new:
                changes['changed_observations'].append(detail)
            if old['success'] != new['success']:
                changes['gained' if new['success'] else 'lost'].append(detail)
        result[kind] = {'baseline_successes': before, 'final_successes': after,
                        'nondecreasing': after >= before, **changes}
    return result


def scoped_assignments(values, count):
    result = []
    for value in values or []:
        target, separator, name = value.partition('=')
        require(target == 'rust' and separator and name, 'PDF suite requires rust=PATH')
        result.append(Path(name).resolve())
    require(len(result) == count and len(set(result)) == count,
            f'exactly {count} distinct Rust paths required')
    return result


def main():
    if not any(arg == '--suite' or arg.startswith('--suite=') for arg in sys.argv):
        return legacy_main()
    from decoding_qualification import authentication, canonical_hash
    from rust_first_fixed_inputs import verify_inventory
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=(PDF_SUITE, CORE_SUITE), required=True)
    parser.add_argument('--target', choices=('rust',), required=True)
    for name in ('report', 'build-proof', 'consumer-commands', 'baseline-report'):
        parser.add_argument('--' + name, action='append', required=True)
    for name in ('fixed-inputs', 'baseline-build-proof', 'baseline-consumer-commands', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--data-root', type=Path, default=ROOT)
    parser.add_argument('--source-root', type=Path, default=ROOT,
                        help='Producer source tree matching the frozen contracts; archived for historical replay.')
    args = parser.parse_args()
    reports = scoped_assignments(args.report, 5)
    baseline_reports = scoped_assignments(args.baseline_report, 3)
    require(not set(reports).intersection(baseline_reports), 'baseline/final reports overlap')
    proof, = scoped_assignments(args.build_proof, 1)
    commands, = scoped_assignments(args.consumer_commands, 1)
    data_root, source_root = args.data_root.absolute(), args.source_root.absolute()
    fixed_inputs = resolve(args.fixed_inputs, root=data_root)
    inventory = verify_inventory(fixed_inputs, root=data_root, source_root=source_root)
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8'):
        pass
    result = {'schema_version': 1, 'suite': args.suite, 'status': 'incomplete',
              'started_at': datetime.now(timezone.utc).isoformat(), 'auditor_sha256': checksum(__file__),
              'targets': {}, 'errors': [],
              'limits': ['Native Rust generated inputs only; no Java/Wasm or physical-camera qualification.']}
    try:
        cases = frozen_cases(inventory, root=data_root)
        auth = authentication(proof, commands, backend='rust', qualification_policy=args.suite,
                              fixed_inputs=fixed_inputs, data_root=data_root, source_root=source_root)
        historical = retained_baseline_auth(baseline_reports, args.baseline_build_proof.resolve(),
                                            args.baseline_consumer_commands.resolve(), auth,
                                            root=data_root)
        result['source_cohorts'] = {
            label: {key: token[key] for key in ('cohort_id', 'source_cohort_id', 'execution_identity',
                                               'build_proof', 'consumer_commands')}
            for label, token in (('baseline', historical), ('final', auth))}
        final, baseline, measurements = {}, {}, []
        combined = {}
        for paths, token, destination, retained in ((reports, auth, final, False),
                                                    (baseline_reports, historical, baseline, True)):
            for path in paths:
                measured = pdf_audit_report(path, token, cases, baseline=retained,
                                           root=data_root, source_root=source_root)
                require(not set(destination).intersection(measured['rows']), 'duplicate report selector')
                destination.update(measured.pop('rows'))
                if not retained:
                    require(not set(combined).intersection(measured['per_type']), 'duplicate final type')
                    combined.update(measured['per_type'])
                measurements.append({'baseline': retained, **measured})
        require(set(final) == set(cases) and len(final) == 4200 and
                set(combined) == set(PDF_TYPES) and set(baseline) == {k for k in cases if k[0] in TYPES},
                'incomplete 4200 final/2200 baseline/13-format suite')
        require(max(datetime.fromisoformat(document(p, root=data_root)['finished_at']) for p in baseline_reports) <=
                min(datetime.fromisoformat(document(p, root=data_root)['started_at']) for p in reports),
                'baseline does not precede final measurements')
        paired = paired_comparison(baseline, {k: v for k, v in final.items() if k[0] in TYPES})
        result['paired_regressions'] = paired
        for kind in TYPES:
            combined[kind]['required_successes'] = max(180, paired[kind]['baseline_successes'])
            combined[kind]['passed'] = combined[kind]['successes'] >= combined[kind]['required_successes']
        result['targets']['rust'] = {'per_type': combined, 'reports': measurements,
                                     'passed': all(v['passed'] for v in combined.values())}
        require(verify_inventory(fixed_inputs, root=data_root, source_root=source_root) == inventory and
                checksum(fixed_inputs) == auth['fixed_inputs']['sha256'],
                'fixed inputs/inventory changed during audit')
        require(authentication(proof, commands, backend='rust', qualification_policy=args.suite,
                               fixed_inputs=fixed_inputs, data_root=data_root, source_root=source_root) == auth,
                'final execution/evaluator/model identity changed during audit')
        result['fixed_inputs'] = {'path': str(fixed_inputs), 'sha256': checksum(fixed_inputs),
                                  'schedule_sha256': canonical_hash(inventory['schedule'])}
        result['runtime_observations_authenticated'] = True
        result['rust_qualified'] = (result['targets']['rust']['passed'] and
                                    all(v['nondecreasing'] for v in paired.values()))
        result['status'] = 'passed' if result['rust_qualified'] else 'rust-gate-failed'
    except Exception as error:
        result['status'] = 'failed'
        result['errors'].append(type(error).__name__ + ': ' + str(error))
        raise
    finally:
        result['finished_at'] = datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + '\n')
    print(output)
    return 0 if result['rust_qualified'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (AuditError, ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
