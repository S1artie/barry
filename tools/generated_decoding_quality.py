# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Authenticated generated-image decoding gates; no optional runtime loads on import.

Images are reusable source-bound inputs. Each invocation owns fresh evidence and
exactly two real engines; results and failed images are never retried or reused.

Linear default: --symbology all (200/type, profile4/seed0, 500ms/max32).
QR: --symbology QR_CODE (only the frozen 6ac310 1000-image cohort).
Data Matrix: --symbology DATA_MATRIX (only the frozen a76c69 1000-image cohort).
Final runs supply --build-proof and --consumer-commands from
prepare_consumers.py prepare with exactly one deployment scope.
Preparation authorizes only that target; no quality invocation builds.
The rust-first-localized-v1 gate requires exact typed payload/multiplicity,
compatible polygon IoU >= .80, both inclusive clocks, and no deadline for every type.
The opt-in pdf417-rust-localized-v1 policy requires --fixed-inputs and Rust:
200 calls per existing type (frozen sparse QR/DM parents), 1000 per stacked type.
It never generates missing inputs; full/compact and Micro strata are diagnostics.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from copy import deepcopy
import csv
from datetime import datetime, timezone
import hashlib
from functools import partial
import importlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import signal
import sys
import tempfile
import time
import uuid
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


QUALITY_PROFILE = {
    'profile_version': 4, 'geometry_level': 2, 'resolution_lift': 0,
    'category_levels': {'packaging': 0, 'motion-blur': 0, 'defocus': 2,
                        'low-light': 0, 'overexposure': 0, 'jpeg-artifacts': 0,
                        'uneven-light': 0, 'combined': 1},
    'physical_damage': {'probability': .5, 'max_body_fraction': .02,
                        'size_modules': [.5, 2.0], 'marks': [1, 3]},
}
QR_CONTRACT_SHA256 = '6ac310ec4d8978540074bcd6a967b42e53d9a7838121ebbdfc4303e5c644fc32'
QR_MANIFEST_SHA256 = '88ccadfaa654e13580e62ba05b243e09ac4bcb54fed1ea5a7ec4b30bb2b8c020'
DM_CONTRACT_SHA256 = 'a76c692047135a7bc1ecfcf0f6fe89ba403732760e436a796300e9e57d553952'
DM_MANIFEST_SHA256 = 'd6771c821894713a7ead7fc572114eaaa046cf76e7e9d0ec2fd057fec3b77d51'
LINEAR_CONTRACTS = {
    'EAN_13': '7b0b07a2e766b0f253840b2f1cc732a61e9f1552344e8bedd433966752978758',
    'EAN_8': 'e087c077b93b303bbecd7ad669de7515b929c3f9ce2e8ef8a4c3e95ff74634ec',
    'UPC_A': '13ce75c892094baf51b551d13cfbbcd0180731aa26ee34e98c571671d5816209',
    'UPC_E': '3acac013bf93cd41b0e3395f1aec0c043624ab41adeb73aebb8aedca18920607',
    'CODE_128': '079efc1f99426e50c855385f6c99a217b3d30694e87a02235f3d609b3e9d3249',
    'CODE_39': '1a6a17fd7bd34544a8d32c5ee0ebd67becbb0baf206a047575434c2c8644757b',
    'CODE_93': 'a522cf9312b4418eec0123aee6854272e1b419c8e5f67fecbb57e8a9b3201637',
    'ITF': '3392c4cacd0d7910154837cef3994bc9e5428636059ab0e387cd01c8ddfb88a5',
    'ITF_14': 'c4f7c34e316ac3342427bbe2edfc07bc53f1ad13a1f66556e8e3c3b9cabf60a5',
}
QR_QUALITY_PROFILE = deepcopy(QUALITY_PROFILE)
QR_QUALITY_PROFILE['profile_version'] = 3
QR_QUALITY_PROFILE['geometry_level'] = 0
QR_QUALITY_PROFILE['category_levels'] = {name: 0 for name in QUALITY_PROFILE['category_levels']}
DM_QUALITY_PROFILE = deepcopy(QR_QUALITY_PROFILE)
DM_QUALITY_PROFILE['profile_version'] = 4
_MATRIX = frozenset(('QR_CODE', 'DATA_MATRIX'))
_PDF417 = frozenset(('PDF417', 'MICROPDF417'))
_EAN_UPC = frozenset(('EAN_13', 'EAN_8', 'UPC_A', 'UPC_E'))
_LINEAR = frozenset(('CODE_128', 'CODE_39', 'CODE_93', 'ITF', 'ITF_14'))
_LEGACY_FORMATS = _EAN_UPC | _LINEAR | _MATRIX | _PDF417
_GRADED_FORMATS = _LEGACY_FORMATS | {'AZTEC', 'MAXICODE', 'GS1_DATABAR', 'DOTCODE', 'EAN_UPC'}
_BYTE_FORMATS = _PDF417 | {'DATA_MATRIX', 'AZTEC', 'MAXICODE', 'GS1_DATABAR', 'DOTCODE', 'HAN_XIN'}
_AZTEC_IDENTITY_FIELDS = ('compact', 'layers', 'eci_controls', 'gs1', 'reader_initialization',
                          'sequence_index', 'sequence_count')
_MAXICODE_IDENTITY_FIELDS = ('mode', 'postal_code', 'country_code', 'service_class',
                             'sequence_index', 'sequence_count', 'eci_controls')
_CATEGORIES = ('clean', 'packaging', 'motion-blur', 'defocus', 'low-light',
               'overexposure', 'jpeg-artifacts', 'uneven-light', 'combined')
BUDGET_MS = 500
MAX_REGIONS = 32
WORKERS = 2
INITIALIZATION_TIMEOUT = 60
REQUEST_TIMEOUT = 5
MODES = ('rust', 'java', 'wasm', 'wasm-threads')
QUALIFICATION_POLICY = 'rust-first-localized-v1'
PDF417_POLICY = 'pdf417-rust-localized-v1'
PDF417_CORE_POLICY = 'pdf417-rust-core-count-localized-v1'
PDF417_POLICIES = (PDF417_POLICY, PDF417_CORE_POLICY)
QUALIFICATION_POLICIES = (QUALIFICATION_POLICY, *PDF417_POLICIES)


def policy_identity(policy=QUALIFICATION_POLICY):
    """Canonical live acceptance facts, distinct from historical diagnostics."""
    if policy not in QUALIFICATION_POLICIES:
        raise ValueError('unknown qualification policy: ' + str(policy))
    result = {'name': policy, 'success_floor': {'numerator': 9, 'denominator': 10},
              'polygon_iou_minimum': .80, 'api_clock_limit_ms': BUDGET_MS,
              'public_wrapper_clock_limit_ms': BUDGET_MS, 'deadline_eligible': False,
              'matching': 'maximum-cardinality-typed-payload-compatible-polygons',
              'payload_multiplicity': 'exact',
              'type_equivalence': 'UPC_A12-identical-leading-zero-EAN_13-only',
              'linear_count_per_type': 200,
              'matrix_count_per_type': 200 if policy in PDF417_POLICIES else 1000, 'seed': 0}
    if policy in PDF417_POLICIES:
        result.update(pdf417_count_per_type=1000, target_scope='rust',
                      fixed_inputs_required=True, matrix_parent_count_per_type=1000)
    if policy == PDF417_CORE_POLICY:
        result.update(execution_profile='shared-pool-v2',
                      image_admission='serial-between-two-ready-owners',
                      symbology_mask=8191, options_contract=2, protocol_version=2,
                      paired_existing_floor='max(180,immutable-baseline-successes)')
    return result


def _helpers():
    from test_support import canonical, read_json, file_hash
    return canonical, read_json, file_hash


def _registry():
    from barry_testdata._encoding import LINEAR_SYMBOLOGIES
    return (*LINEAR_SYMBOLOGIES, 'QR_CODE', 'DATA_MATRIX')


def _selection(values, qualification_policy=QUALIFICATION_POLICY):
    policy_identity(qualification_policy)
    values = tuple(values)
    matrices = _MATRIX | (_PDF417 if qualification_policy in PDF417_POLICIES else frozenset())
    if (not values or any(type(v) is not str for v in values)
            or len(values) != len(set(values))
            or ('all' in values and values != ('all',))
            or any(v not in _EAN_UPC | _LINEAR | matrices | {'all'} for v in values)
            or (any(v in matrices for v in values) and len(values) != 1)
            or (qualification_policy in PDF417_POLICIES
                and values != ('all',) and not (len(values) == 1 and values[0] in matrices))):
        raise ValueError('select all linear types or a dedicated supported matrix type')
    registry = (*_registry(), *('PDF417', 'MICROPDF417')) if qualification_policy in PDF417_POLICIES else _registry()
    return tuple(t for t in registry if
                 (values == ('all',) and t not in matrices) or t in values)


def measurement_count(selected, qualification_policy=QUALIFICATION_POLICY):
    policy_identity(qualification_policy)
    return (1000 if any(k in _PDF417 for k in selected)
            or qualification_policy == QUALIFICATION_POLICY and any(k in _MATRIX for k in selected) else 200)


def quality_profile(selected, qualification_policy=QUALIFICATION_POLICY):
    if qualification_policy in PDF417_POLICIES:
        return None  # Per-cohort authenticated contracts, never the legacy generator profile.
    return (QR_QUALITY_PROFILE if tuple(selected) == ('QR_CODE',) else
            DM_QUALITY_PROFILE if tuple(selected) == ('DATA_MATRIX',) else QUALITY_PROFILE)


def fixed_input_identity(path, *, data_root=None, source_root=None):
    from rust_first_fixed_inputs import verify_inventory, read_member
    path = Path(path).absolute()
    raw_before, _ = read_member(path)
    inventory = verify_inventory(path, root=ROOT if data_root is None else data_root,
                                 source_root=source_root)
    raw_after, _ = read_member(path)
    if raw_before != raw_after or inventory.get('suite') != PDF417_POLICY:
        raise ValueError('fixed inputs changed or declare another suite')
    return {'path': str(path), 'sha256': hashlib.sha256(raw_after).hexdigest(),
            'schedule': deepcopy(inventory['schedule'])}, inventory


def fixed_datasets(inventory, selected, *, data_root=None):
    _, _, file_hash = _helpers()
    result = {}
    for cohort in inventory['cohorts']:
        kind = cohort['symbology']
        if kind in selected:
            path = Path(cohort['path'])
            path = path if path.is_absolute() else (ROOT if data_root is None else Path(data_root)) / path
            result[kind] = {'path': str(path.absolute()),
                            'manifest_sha256': file_hash(path / 'manifest.json'),
                            **{name: deepcopy(cohort[name]) for name in
                               ('parent_count', 'measurement_count', 'selected_indices')}}
    if set(result) != set(selected):
        raise ValueError('fixed input cohort scope mismatch')
    return result


def passes_type(symbology: str, successes: int, total: int) -> bool:
    if type(symbology) is not str or symbology not in _GRADED_FORMATS:
        raise ValueError('unknown symbology')
    if (type(successes) is not int or type(total) is not int
            or total <= 0 or not 0 <= successes <= total):
        raise ValueError('successes/total must be built-in integer counters with 0 <= successes <= total and total > 0')
    return 10 * successes >= 9 * total


def _required(symbology, count):
    passes_type(symbology, 0, count)
    return (9 * count + 9) // 10


def historical_passes_type(symbology, successes, total):
    """Original, separately reported floors; never live qualification."""
    if type(symbology) is not str or symbology not in _LEGACY_FORMATS:
        raise ValueError('unknown historical symbology')
    passes_type(symbology, successes, total)
    if symbology in _PDF417:
        raise ValueError('no historical PDF417 qualification floor')
    return (100 * successes >= 95 * total if symbology in _EAN_UPC
            else 100 * successes > (95 if symbology in _MATRIX else 80) * total)


def historical_required(symbology, count):
    if type(symbology) is not str or symbology not in _LEGACY_FORMATS:
        raise ValueError('unknown historical symbology')
    passes_type(symbology, 0, count)
    if symbology in _PDF417:
        raise ValueError('no historical PDF417 qualification floor')
    return ((95 * count + 99) // 100 if symbology in _EAN_UPC
            else (95 if symbology in _MATRIX else 80) * count // 100 + 1)


def _clock(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _finite(value):
    if type(value) is float and not math.isfinite(value):
        return False
    if isinstance(value, dict):
        return all(type(k) is str and _finite(v) for k, v in value.items())
    if isinstance(value, (tuple, list)):
        return all(_finite(v) for v in value)
    return value is None or type(value) in (str, int, float, bool)


def _barcode_shape(barcode, formats=_LEGACY_FORMATS):
    if (type(barcode) is not dict or type(barcode.get('text')) is not str
            or type(barcode.get('symbology')) is not str
            or barcode['symbology'] not in formats or not _finite(barcode)):
        return False
    for field in ('left', 'top', 'right', 'bottom', 'fit_error'):
        if field in barcode and type(barcode[field]) not in (int, float):
            return False
    for field in ('votes', 'scanlines'):
        if field in barcode and (type(barcode[field]) is not int or barcode[field] < 0):
            return False
    if 'corners' in barcode:
        corners = barcode['corners']
        if (type(corners) not in (list, tuple) or len(corners) != 8
                or any(type(v) not in (int, float) for v in corners)):
            return False
    return True


def _same_value(expected, symbology, barcode):
    text, kind = barcode['text'], barcode['symbology']
    if text == expected and kind == symbology:
        return True
    return ((symbology == 'UPC_A' and len(expected) == 12 and expected.isascii()
             and expected.isdigit() and kind == 'EAN_13' and text == '0' + expected)
            or (symbology == 'EAN_13' and len(expected) == 13 and expected.startswith('0')
                and expected.isascii() and expected.isdigit()
                and kind == 'UPC_A' and text == expected[1:]))


def historical_grade_linear_result(expected: str, symbology: str, barcodes: list[dict],
                                   elapsed_ms: float | None, outer_elapsed_ms: float | None,
                                   complete: bool | None, stop_reason: str | None,
                                   *, error: str | None = None) -> dict:
    """Original linear payload/dual-clock score, without geometry/deadline gating."""
    if type(expected) is not str or type(symbology) is not str or symbology not in _EAN_UPC | _LINEAR:
        raise ValueError('invalid expected identity')
    protocol = []
    valid_barcodes = type(barcodes) is list and all(_barcode_shape(b) for b in barcodes)
    if not valid_barcodes:
        protocol.append('malformed or nonfinite barcode records')
        barcodes = []
    ordinary_error = type(error) is str and bool(error)
    if ((complete is not None or not ordinary_error) and type(complete) is not bool
            or (stop_reason is not None or not ordinary_error)
            and (type(stop_reason) is not str
                 or stop_reason not in ('complete', 'deadline', 'region_limit', 'work_limit'))):
        protocol.append('missing or malformed completion metadata')
    for name, value in (('elapsed_ms', elapsed_ms), ('outer_elapsed_ms', outer_elapsed_ms)):
        if not _clock(value) and (value is not None or not ordinary_error):
            protocol.append('missing, negative or nonfinite ' + name)
    if error is not None and (type(error) is not str or not error):
        protocol.append('malformed error field')
    diagnostic = '; '.join(([str(error)[:4096]] if error else []) + protocol) or None
    found = any(_same_value(expected, symbology, b) for b in barcodes)
    exact = len(barcodes) == 1 and found
    within = (_clock(elapsed_ms) and _clock(outer_elapsed_ms)
              and elapsed_ms <= BUDGET_MS and outer_elapsed_ms <= BUDGET_MS)
    if diagnostic:
        status = 'error'
    elif not within:
        status = 'over_budget'
    elif not barcodes:
        status = 'no_decode'
    elif not exact:
        status = 'payload_mismatch'
    else:
        status = 'success'
    return {'status': status, 'success': status == 'success', 'error': diagnostic,
            'protocol_error': bool(protocol), 'barcodes': barcodes,
            'elapsed_ms': elapsed_ms if _clock(elapsed_ms) else None,
            'outer_elapsed_ms': outer_elapsed_ms if _clock(outer_elapsed_ms) else None,
            'complete': complete if type(complete) is bool else None,
            'stop_reason': stop_reason if type(stop_reason) is str and stop_reason in
                           ('complete', 'deadline', 'region_limit', 'work_limit') else None,
            'found_value': found, 'found_value_with_extras': found and len(barcodes) > 1,
            'strict_non_deadline': exact and not diagnostic and within and stop_reason != 'deadline',
            'partial': complete is False}


def _aztec_reference_identity(ref, payload):
    """Validate recipe truth without depending on the decoder's display projection."""
    identity = tuple(ref[field] for field in _AZTEC_IDENTITY_FIELDS)
    compact, layers, controls, gs1, reader_init, index, count = identity
    sequence_hex = ref['sequence_id_bytes_hex']
    sequence = bytes.fromhex(sequence_hex)
    if (sequence.hex() != sequence_hex or len(payload) + len(sequence) > 8192
            or any(type(flag) is not bool for flag in (compact, gs1, reader_init))
            or type(layers) is not int or not 1 <= layers <= (4 if compact else 32)
            or ref['variant'] != ('compact' if compact else 'full')
            or type(index) is not int or type(count) is not int
            or not ((index == -1 and count == 0 and not sequence) or 0 <= index < count <= 26 and count >= 2)):
        raise ValueError('invalid Aztec reference layout/controls')
    if type(controls) is not list or len(controls) > 1664:
        raise ValueError('invalid Aztec reference ECI controls')
    previous = 0
    for control in controls:
        if (type(control) is not list or len(control) != 2
                or any(type(v) is not int for v in control)
                or not previous <= control[0] <= len(payload) or not 0 <= control[1] <= 999999):
            raise ValueError('invalid Aztec reference ECI offset/assignment')
        previous = control[0]
    return (payload, sequence, *identity)


def _maxicode_identity(info, text):
    return (bytes(info['payload_bytes']), text if info['has_text'] else None,
            *(info[field] for field in _MAXICODE_IDENTITY_FIELDS))


def retail_reference_info(ref):
    """Authenticate counted retail truth and the envelope used by optional reads."""
    from barry.geometry import polygon_area, polygon_iou, polygon_overlap
    from raw_protocol import request_options, single_symbology_mask, supplied_quads, validate_ean_upc_info

    subtype, primary, suffix = (ref[key] for key in ('retail_subtype', 'retail_primary', 'retail_supplement'))
    info = {'subtype': subtype, 'supplement': suffix}
    options = request_options(BUDGET_MS, single_symbology_mask('EAN_UPC'), 15, 1, MAX_REGIONS)
    validate_ean_upc_info({'symbology': 'EAN_UPC', 'text': ref['value'], 'ean_upc_info': info,
                          'votes': 2, 'scanlines': 2}, options)
    if type(primary) is not str or ref['value'] != primary + (suffix or ''):
        raise ValueError('inconsistent retail reference digits')
    primary_quad, full_quad = supplied_quads([list(ref['primary_corners']), list(ref['corners'])])
    if suffix is None:
        if polygon_iou(primary_quad, full_quad) < 1 - 1e-8:
            raise ValueError('bare retail reference has conflicting polygons')
    elif (polygon_area(full_quad) <= polygon_area(primary_quad)
          or polygon_overlap(primary_quad, full_quad) < 1 - 1e-8):
        raise ValueError('supplemented retail reference lacks an enclosing combined polygon')
    return info


def itf_reference_info(ref):
    """Check independent physical subtype and exact counted truth under unrestricted ITF options."""
    from raw_protocol import request_options, single_symbology_mask, validate_itf_info

    info = {'subtype': ref['itf_subtype']}
    options = request_options(BUDGET_MS, single_symbology_mask('ITF'), 15, 0, MAX_REGIONS)
    validate_itf_info({'symbology': 'ITF', 'text': ref['value'], 'itf_info': info,
                       'votes': 2, 'scanlines': 2}, options)
    return info


def qr_reference_info(ref):
    """Bind the ordinary decoded text to its independently produced QR evidence."""
    from raw_protocol import validate_qr_info

    info = {'subtype': ref['qr_subtype'], 'version': ref['qr_version'],
            'error_correction': ref['qr_error'], 'mask': ref['qr_mask']}
    text = ref['value']
    payload_hex = ref['payload_bytes_hex']
    payload = bytes.fromhex(payload_hex)
    # The ordinary writers use ASCII, except for Micro QR's Kanji recipes.
    encoding = 'shift_jis' if info['subtype'] == 'MICRO_QR' else 'ascii'
    if (payload.hex() != payload_hex or type(ref['byte_length']) is not int
            or ref['byte_length'] != len(payload) or payload.decode(encoding) != text):
        raise ValueError('invalid counted QR reference bytes')
    validate_qr_info({'symbology': 'QR_CODE', 'text': text, 'votes': 1, 'scanlines': 0,
                      'fit_error': 0., 'left': 0, 'top': 0, 'right': 1, 'bottom': 1,
                      'qr_info': {**info, 'corrected_codewords': 0, 'fnc1': 0,
                                  'application_indicator': -1, 'sequence_index': -1,
                                  'sequence_count': 0, 'sequence_parity': -1}})
    return info


def pdf417_reference_subtype(ref):
    """Verify the recipe's subtype against its independently recorded physical variant."""
    variant = ref['variant']
    subtype = {'full': 'STANDARD', 'compact': 'STANDARD', 'micro': 'MICROPDF417'}.get(variant)
    if subtype is None or ref['pdf417_subtype'] != subtype:
        raise ValueError('invalid PDF417 reference subtype/variant')
    return subtype


def _pdf417_reference_info(ref, symbology, payload, *, typed):
    from raw_protocol import validate_pdf417_info, validate_retained_pdf417_info

    if typed:
        pdf417_reference_subtype(ref)
        if (type(ref['byte_length']) is not int or ref['byte_length'] != len(payload)
                or hashlib.sha256(payload).hexdigest() != ref['payload_sha256']):
            raise ValueError('invalid counted PDF417 reference bytes')
    info = {'payload_bytes': list(payload), 'has_text': False, 'variant': ref['variant'],
            'rows': ref['rows'], 'columns': ref['columns'], 'error_correction_level': ref['ecc'],
            'error_correction_codewords': ref['ecc_codewords'], 'corrected_codewords': 0,
            'eci': ref['eci'], 'eci_controls': [] if ref['eci'] is None else [[0, 927, ref['eci']]],
            'reader_initialization': False, 'macro_info': None}
    validate = validate_pdf417_info if typed else validate_retained_pdf417_info
    validate({'symbology': symbology, 'text': '', 'pdf417_info': info,
              'votes': 1, 'scanlines': 0, 'fit_error': 0.,
              'left': 0, 'top': 0, 'right': 1, 'bottom': 1})
    semantics = ('size-dependent-codewords' if info['variant'] == 'micro' else 'level-0-through-8')
    if ref.get('ecc_semantics') != semantics:
        raise ValueError('invalid reference ECC semantics')
    del info['corrected_codewords'], info['has_text']
    if not typed:
        # Older qualification compared the initial ECI, not the complete control stream.
        del info['eci_controls'], info['reader_initialization'], info['macro_info']
    return info


def _matches_evidence(barcode, symbology, field, truth):
    return barcode['symbology'] == symbology and all(
        barcode[field][key] == value for key, value in truth.items())


def grade_result(references, symbology, barcodes, elapsed_ms, outer_elapsed_ms, complete,
                 stop_reason, *, error=None, budget_ms=BUDGET_MS, request_options=None, accept_deadline=False):
    """Exact typed multiplicity with one compatible maximum-cardinality matching.

    References are evaluator-provided truth only; none enters the consumer packet.
    The budget belongs to the caller's declared evaluation policy. Frozen
    campaigns keep the original 500 ms default and reject deadline stops.
    """
    from barry.geometry import polygon_iou
    from test_support import maximum_matching
    from raw_protocol import (
        supplied_quads, validate_aztec_info, validate_data_matrix_info, validate_maxicode_info,
        validate_data_bar_info, validate_dotcode_info, validate_pdf417_info, validate_qr_info,
        validate_retained_pdf417_info, validate_retained_qr_info,
        OPTIONS_CONTRACT_VERSION, SYMBOLOGY_NAMES, validate_ean_upc_info, validate_itf_info,
        PROTOCOL_VERSION, validate_han_xin_info,
    )
    current = (request_options is not None
               and request_options.get('options_contract') == OPTIONS_CONTRACT_VERSION)
    han_xin_epoch = request_options is not None and request_options.get('protocol_version') == PROTOCOL_VERSION
    formats = _GRADED_FORMATS | {'HAN_XIN'} if han_xin_epoch else _GRADED_FORMATS
    if symbology not in (SYMBOLOGY_NAMES if current else _GRADED_FORMATS) or symbology == 'HAN_XIN' and not han_xin_epoch:
        raise ValueError('invalid expected symbology')
    if not _clock(budget_ms):
        raise ValueError('invalid grading budget')
    if type(references) is not list:
        raise ValueError('authenticated reference list required')
    aztec_truth = []
    maxicode_truth = []
    databar_truth = []
    dotcode_truth = []
    han_xin_truth = []
    retail_truth = []
    typed_qr = symbology == 'QR_CODE' and (current or any(
        type(ref) is dict and 'qr_subtype' in ref for ref in references))
    typed_pdf = symbology == 'PDF417' and (current or any(
        type(ref) is dict and 'pdf417_subtype' in ref for ref in references))
    qr_truth, pdf_truth = [], []
    typed_itf = symbology == 'ITF' and (current or any(
        type(ref) is dict and 'itf_subtype' in ref for ref in references))
    itf_truth = []
    for ref in references:
        if (type(ref) is not dict or ref.get('symbology', symbology) != symbology
                or (symbology not in _BYTE_FORMATS and type(ref.get('value')) is not str)):
            raise ValueError('invalid expected identity')
        try:
            supplied_quads([list(ref['corners'])])
            if typed_qr:
                qr_truth.append(qr_reference_info(ref))
            if symbology == 'EAN_UPC':
                retail_truth.append(retail_reference_info(ref))
            if typed_itf:
                itf_truth.append(itf_reference_info(ref))
            if symbology in _BYTE_FORMATS:
                payload_hex = ref['payload_bytes_hex']
                payload = bytes.fromhex(payload_hex)
                if payload.hex() != payload_hex:
                    raise ValueError('invalid counted reference bytes')
                if symbology == 'AZTEC':
                    aztec_truth.append(_aztec_reference_identity(ref, payload))
                elif symbology == 'MAXICODE':
                    text = ref['value']
                    info = {'payload_bytes': list(payload), 'has_text': text is not None,
                            'primary_corrected_codewords': 0, 'secondary_corrected_codewords': 0,
                            **{field: ref[field] for field in _MAXICODE_IDENTITY_FIELDS}}
                    validate_maxicode_info({'symbology': symbology, 'text': '' if text is None else text,
                                            'votes': 1, 'scanlines': 0, 'maxicode_info': info})
                    maxicode_truth.append(_maxicode_identity(info, text))
                elif symbology == 'GS1_DATABAR':
                    from generated_special_cases import data_bar_reference_info
                    databar_truth.append((payload, data_bar_reference_info(ref['data_bar_info'], ref['value'], payload)))
                elif symbology == 'DOTCODE':
                    from generated_special_cases import dotcode_reference_info
                    info = dotcode_reference_info(ref['dotcode_info'], ref['value'], payload)
                    del info['corrected_codewords']
                    dotcode_truth.append(info)
                elif symbology == 'HAN_XIN':
                    from generated_special_cases import han_xin_reference_info
                    han_xin_truth.append(han_xin_reference_info(ref['han_xin_info'], ref['value'], payload))
            if symbology in _PDF417:
                pdf_truth.append(_pdf417_reference_info(ref, symbology, payload, typed=typed_pdf))
        except (ValueError, KeyError, TypeError, UnicodeError) as exc:
            raise ValueError('invalid reference payload/polygon') from exc
    protocol = []
    valid = type(barcodes) is list and all(_barcode_shape(b, formats) for b in barcodes)
    if (valid and len(barcodes) > MAX_REGIONS
            and (request_options is not None or symbology in ('GS1_DATABAR', 'DOTCODE', 'EAN_UPC'))):
        protocol.append('more than 32 barcode records')
    if valid:
        try:
            for barcode in barcodes:
                supplied_quads([list(barcode['corners'])])
                qr = barcode.get('qr_info')
                if current or typed_qr or type(qr) is dict and 'subtype' in qr:
                    validate_qr_info(barcode, request_options if current else None)
                else:
                    validate_retained_qr_info(barcode)
                validate_data_matrix_info(barcode)
                pdf = barcode.get('pdf417_info')
                if (current or typed_pdf or barcode['symbology'] == 'PDF417'
                        and type(pdf) is dict and pdf.get('variant') == 'micro'):
                    validate_pdf417_info(barcode, request_options if current else None)
                else:
                    validate_retained_pdf417_info(barcode)
                # Retained protocol-2 rows never had the nullable Aztec field.
                if 'aztec_info' in barcode or barcode['symbology'] == 'AZTEC':
                    validate_aztec_info(barcode)
                # Retained protocol-2/3 rows never had the nullable MaxiCode field.
                if (symbology == 'MAXICODE' or 'maxicode_info' in barcode
                        or barcode['symbology'] == 'MAXICODE'):
                    validate_maxicode_info(barcode)
                # Older authenticated journals lack this protocol-5 field.
                if (symbology == 'GS1_DATABAR' or barcode['symbology'] == 'GS1_DATABAR'
                        or 'data_bar_info' in barcode):
                    validate_data_bar_info(barcode, request_options if current else None)
                # Retained raw-process 5 and earlier journals do not have the DotCode arm.
                if (symbology == 'DOTCODE' or barcode['symbology'] == 'DOTCODE' or 'dotcode_info' in barcode):
                    validate_dotcode_info(barcode)
                if han_xin_epoch:
                    validate_han_xin_info(barcode)
                elif 'han_xin_info' in barcode:
                    raise ValueError('Han Xin metadata is not part of this raw epoch')
                if request_options is not None:
                    validate_ean_upc_info(barcode, request_options)
                elif 'ean_upc_info' in barcode or barcode['symbology'] == 'EAN_UPC':
                    from raw_protocol import request_options as retail_options, supported_mask
                    validate_ean_upc_info(barcode, retail_options(budget_ms, supported_mask('rust'), 15, 1, MAX_REGIONS))
                if current or (typed_itf and barcode['symbology'] == 'ITF') or 'itf_info' in barcode:
                    from raw_protocol import request_options as expected_options, supported_mask
                    if current and barcode['symbology'] not in SYMBOLOGY_NAMES:
                        raise ValueError('retired result family')
                    options = request_options if current else expected_options(
                        budget_ms, supported_mask('rust'), 15, 0, MAX_REGIONS)
                    validate_itf_info(barcode, options)
        except (ValueError, KeyError, TypeError, UnicodeError) as exc:
            valid = False
            protocol.append(str(exc))
    if not valid:
        protocol.append('malformed barcode records')
        barcodes = []
    ordinary_error = type(error) is str and bool(error)
    if ((complete is not None or not ordinary_error) and type(complete) is not bool
            or (stop_reason is not None or not ordinary_error) and
            (type(stop_reason) is not str
             or stop_reason not in ('complete', 'deadline', 'region_limit', 'work_limit'))):
        protocol.append('missing or malformed completion metadata')
    if type(complete) is bool and stop_reason in ('complete', 'deadline', 'region_limit', 'work_limit'):
        if complete != (stop_reason == 'complete'):
            protocol.append('inconsistent completion metadata')
    for name, value in (('elapsed_ms', elapsed_ms), ('outer_elapsed_ms', outer_elapsed_ms)):
        if not _clock(value) and (value is not None or not ordinary_error):
            protocol.append('missing, negative or nonfinite ' + name)
    if error is not None and not ordinary_error:
        protocol.append('malformed error field')
    diagnostic = '; '.join(([str(error)[:4096]] if ordinary_error else []) + protocol) or None
    def compatible_payload(ref, barcode):
        if symbology == 'DATA_MATRIX':
            return (barcode['symbology'] == symbology and
                    bytes(barcode['data_matrix_info']['payload_bytes']) ==
                    bytes.fromhex(ref['payload_bytes_hex']))
        return _same_value(ref['value'], symbology, barcode)

    if typed_qr:
        compatible = [
            [_matches_evidence(barcode, symbology, 'qr_info', info) and barcode['text'] == ref['value']
             for ref, info in zip(references, qr_truth, strict=True)]
            for barcode in barcodes]
    elif symbology in _PDF417:
        compatible = [
            [_matches_evidence(barcode, symbology, 'pdf417_info', info) for info in pdf_truth]
            for barcode in barcodes]
    elif symbology == 'AZTEC':
        def aztec_matches(barcode):
            if barcode['symbology'] != 'AZTEC':
                return [False] * len(aztec_truth)
            info = barcode['aztec_info']
            identity = (bytes(info['payload_bytes']), bytes(info['sequence_id_bytes']),
                        *(info[field] for field in _AZTEC_IDENTITY_FIELDS))
            return [identity == truth for truth in aztec_truth]

        compatible = [aztec_matches(barcode) for barcode in barcodes]
    elif symbology == 'MAXICODE':
        def maxicode_matches(barcode):
            if barcode['symbology'] != 'MAXICODE':
                return [False] * len(maxicode_truth)
            # Correction counts are evidence for controlled named mutations only.
            identity = _maxicode_identity(barcode['maxicode_info'], barcode['text'])
            return [identity == truth for truth in maxicode_truth]

        compatible = [maxicode_matches(barcode) for barcode in barcodes]
    elif symbology == 'GS1_DATABAR':
        compatible = [
            [barcode['symbology'] == symbology
             and barcode['text'].encode('ascii') == payload and barcode['data_bar_info'] == info
             for payload, info in databar_truth]
            for barcode in barcodes]
    elif symbology == 'DOTCODE':
        compatible = [
            [barcode['symbology'] == symbology and all(barcode['dotcode_info'][key] == value
                                                     for key, value in truth.items())
             for truth in dotcode_truth]
            for barcode in barcodes]
    elif symbology == 'HAN_XIN':
        compatible = [
            [_matches_evidence(barcode, symbology, 'han_xin_info', info)
             and barcode['text'] == ('' if ref['value'] is None else ref['value'])
             for ref, info in zip(references, han_xin_truth, strict=True)]
            for barcode in barcodes]
    elif symbology == 'EAN_UPC':
        compatible = [
            [barcode['symbology'] == symbology and barcode['text'] == ref['value']
             and barcode['ean_upc_info'] == info for ref, info in zip(references, retail_truth, strict=True)]
            for barcode in barcodes]
    elif typed_itf:
        compatible = [
            [barcode['symbology'] == 'ITF' and barcode['text'] == ref['value']
             and barcode['itf_info'] == info for ref, info in zip(references, itf_truth, strict=True)]
            for barcode in barcodes]
    else:
        compatible = [[compatible_payload(ref, barcode) for ref in references] for barcode in barcodes]
    ious = [[polygon_iou(barcode['corners'], ref['corners']) for ref in references]
            for barcode in barcodes]
    payload_pairs = maximum_matching([[j for j, ok in enumerate(row) if ok]
                                      for row in compatible], len(references))
    pairs = maximum_matching([[j for j, ok in enumerate(row) if ok and ious[i][j] >= .80]
                              for i, row in enumerate(compatible)], len(references))
    exact = bool(references) and len(payload_pairs) == len(references) == len(barcodes)
    geometry = bool(references) and len(pairs) == len(references) == len(barcodes)
    within = (_clock(elapsed_ms) and _clock(outer_elapsed_ms)
              and elapsed_ms <= budget_ms and outer_elapsed_ms <= budget_ms)
    status = ('error' if diagnostic else 'over_budget' if not within else
              'deadline' if not accept_deadline and stop_reason == 'deadline' else 'no_decode' if not barcodes else
              'payload_mismatch' if not exact else 'geometry_mismatch' if not geometry else 'success')
    return {'status': status, 'success': status == 'success', 'error': diagnostic,
            'protocol_error': bool(protocol), 'barcodes': barcodes,
            'elapsed_ms': elapsed_ms if _clock(elapsed_ms) else None,
            'outer_elapsed_ms': outer_elapsed_ms if _clock(outer_elapsed_ms) else None,
            'elapsed_overshoot_ms': max(0., elapsed_ms - budget_ms) if _clock(elapsed_ms) else None,
            'outer_overshoot_ms': max(0., outer_elapsed_ms - budget_ms) if _clock(outer_elapsed_ms) else None,
            'complete': complete if type(complete) is bool else None,
            'stop_reason': stop_reason if type(stop_reason) is str else None,
            'payload_success': exact, 'geometry_success': geometry,
            'found_value': bool(payload_pairs),
            'found_value_with_extras': bool(payload_pairs) and len(barcodes) > len(payload_pairs),
            'unreferenced_payload_observations': len(barcodes) - len(payload_pairs),
            'reference_payload_coverage': len(payload_pairs) / len(references) if references else 0.,
            'reference_geometry_coverage': len(pairs) / len(references) if references else 0.,
            'raw_joint_success': exact and geometry and not diagnostic,
            'deadline_partial_joint': exact and geometry and not diagnostic and within and stop_reason == 'deadline',
            'unverified_decoded_indices': [i for i in range(len(barcodes))
                                           if i not in {p for p, _ in pairs}],
            'matches': [{'prediction': i, 'truth': j, 'polygon_iou': ious[i][j]} for i, j in pairs],
            'strict_non_deadline': status == 'success' and stop_reason != 'deadline', 'partial': complete is False}


def grade_qr_result(references, barcodes, elapsed_ms, outer_elapsed_ms, complete,
                    stop_reason, *, error=None, budget_ms=BUDGET_MS):
    return grade_result(references, 'QR_CODE', barcodes, elapsed_ms, outer_elapsed_ms,
                        complete, stop_reason, error=error, budget_ms=budget_ms)


def grade_datamatrix_result(references, barcodes, elapsed_ms, outer_elapsed_ms, complete,
                            stop_reason, *, error=None, budget_ms=BUDGET_MS):
    return grade_result(references, 'DATA_MATRIX', barcodes, elapsed_ms, outer_elapsed_ms,
                        complete, stop_reason, error=error, budget_ms=budget_ms)


def _safe_components(path, boundary):
    path, boundary = Path(path).absolute(), Path(boundary).absolute()
    if not path.is_relative_to(boundary):
        raise ValueError('path escapes dataset boundary: ' + str(path))
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError('symlink dataset path: ' + str(component))
        if component == boundary:
            break


def _frozen_pdf417_manifest(root, symbology, count):
    """Read frozen bytes only; encoder identity/replay is a freeze-time obligation."""
    canonical, read_json, file_hash = _helpers()
    root = Path(root)
    _safe_components(root, root)
    _safe_components(root / 'manifest.json', root)
    manifest = read_json(root / 'manifest.json')
    contract = manifest['contract']
    if (manifest.get('kind') != 'synthetic-barcode-dataset' or manifest.get('status') != 'complete'
            or manifest.get('schema_version') != 1 or count != 1000
            or contract.get('symbology') != symbology or contract.get('count') != count
            or contract.get('seed') != 0 or contract.get('generator_version') != 9
            or contract.get('generation_profile', {}).get('input', {}).get('profile_version') != 5
            or hashlib.sha256(canonical(contract)).hexdigest() != manifest.get('contract_sha256')
            or len(manifest['entries']) != count):
        raise ValueError('incompatible frozen PDF417 parent contract')
    owned = {'manifest.json'}
    for index, entry in enumerate(manifest['entries']):
        if type(entry.get('index')) is not int or entry['index'] != index:
            raise ValueError('frozen PDF417 parent index/order mismatch')
        for field in ('image', 'reference'):
            name = entry[field]
            pure = PurePosixPath(name)
            if (str(pure) != name or len(pure.parts) != 2 or pure.parts[0] != 'images'
                    or any(part in ('.', '..') for part in pure.parts) or '\\' in name or name in owned):
                raise ValueError('escaped or duplicate frozen PDF417 member')
            owned.add(name)
            member = root / name
            _safe_components(member, root)
            if file_hash(member) != entry[field + '_sha256']:
                raise ValueError('frozen PDF417 member changed')
    actual = set()
    for member in root.rglob('*'):
        _safe_components(member, root)
        name = member.relative_to(root).as_posix()
        if member.is_dir():
            if name != 'images':
                raise ValueError('foreign frozen PDF417 directory')
        else:
            actual.add(name)
    if actual != owned:
        raise ValueError('missing or foreign frozen PDF417 member')
    return manifest


def _authenticated_manifest(root, symbology, count, contract=None):
    """Use public load, permitting only preserved benign Finder file extras."""
    if symbology in _PDF417:
        return _frozen_pdf417_manifest(root, symbology, count)
    from barry_testdata import _contract, load
    canonical, read_json, file_hash = _helpers()
    root = Path(root)
    _safe_components(root, root)
    _safe_components(root / 'manifest.json', root)
    manifest = read_json(root / 'manifest.json')
    if type(manifest) is not dict:
        raise ValueError('malformed dataset manifest: ' + str(root))
    if symbology in _MATRIX:
        contract_sha, manifest_sha = ((QR_CONTRACT_SHA256, QR_MANIFEST_SHA256)
                                     if symbology == 'QR_CODE' else
                                     (DM_CONTRACT_SHA256, DM_MANIFEST_SHA256))
        if (count != 1000 or manifest.get('contract_sha256') != contract_sha
                or file_hash(root / 'manifest.json') != manifest_sha):
            raise ValueError(symbology + ' requires the immutable approved 1000-image ' + contract_sha[:6] + ' cohort')
        current = manifest['contract']
    elif count == 200 and symbology in LINEAR_CONTRACTS:
        if manifest.get('contract_sha256') != LINEAR_CONTRACTS[symbology]:
            raise ValueError('linear gate requires the frozen approved 200-image cohort')
        current = manifest['contract']
    else:
        current = contract if contract is not None else _contract(symbology, count, 0, deepcopy(QUALITY_PROFILE))
    if (manifest.get('contract') != current or manifest.get('contract_sha256') !=
            hashlib.sha256(canonical(current)).hexdigest()):
        raise ValueError('dataset is not the exact current quality contract: ' + str(root))
    entries = manifest.get('entries')
    if type(entries) is not list or len(entries) != count:
        raise ValueError('dataset count mismatch')
    owned = {'manifest.json'}
    for index, entry in enumerate(entries):
        if type(entry) is not dict or type(entry.get('index')) is not int or entry['index'] != index:
            raise ValueError('dataset index/order mismatch')
        for key in ('image', 'reference'):
            name = entry[key]
            pure = PurePosixPath(name)
            if (str(pure) != name or len(pure.parts) != 2 or pure.parts[0] != 'images'
                    or any(p in ('..', '.') for p in pure.parts) or '\\' in name):
                raise ValueError('escaped manifest member')
            if name in owned:
                raise ValueError('duplicate indexed dataset member')
            owned.add(name)
    extras = []
    for path in root.rglob('*'):
        _safe_components(path, root)
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            if relative != 'images':
                raise ValueError('foreign dataset directory: ' + str(path))
        elif relative not in owned:
            if not path.is_file() or not (path.name == '.DS_Store' or path.name.startswith('._')):
                raise ValueError('foreign dataset member: ' + str(path))
            extras.append(path)
    if extras:
        # Temporary hardlinks authenticate precisely the original manifest-listed
        # bytes. No samples from this view escape, and originals are untouched.
        with tempfile.TemporaryDirectory(prefix='barry-quality-input-') as temporary:
            view = Path(temporary)
            (view / 'images').mkdir()
            for name in sorted(owned):
                source = root / name
                _safe_components(source, root)
                os.link(source, view / name)
            samples = load(view)
    else:
        samples = load(root)
    categories = Counter(sample.category for sample in samples)
    if count in (200, 1000):
        expected = {kind: count // (5 if kind == 'clean' else 10) for kind in _CATEGORIES}
        if categories != expected:
            raise ValueError('fixed quality category coverage mismatch')
    for sample in samples:
        if (len(sample.barcodes) != 1 or sample.barcodes[0].symbology != symbology
                or not 768 <= min(sample.width, sample.height) <= 1536
                or not 1024 <= max(sample.width, sample.height) <= 2048):
            raise ValueError('invalid quality truth/dimensions')
    return manifest


def ensure_dataset(symbology: str, count: int, *, cache_root: Path) -> Path:
    if symbology not in _registry() or type(count) is not int or count not in (200, 1000):
        raise ValueError('quality datasets require a supported type and count 200 or 1000')
    cache_root = Path(cache_root).absolute()
    if count == 200 and symbology in LINEAR_CONTRACTS:
        destination = cache_root / symbology.lower() / 'count-200-seed-0' / LINEAR_CONTRACTS[symbology]
        _safe_components(destination, cache_root)
        _authenticated_manifest(destination, symbology, count)
        return destination
    if symbology in _MATRIX:
        if count != 1000:
            raise ValueError(symbology + ' requires the frozen 1000-image cohort')
        fingerprint = QR_CONTRACT_SHA256 if symbology == 'QR_CODE' else DM_CONTRACT_SHA256
        destination = cache_root / (symbology.lower() + '/count-1000-seed-0') / fingerprint
        _safe_components(destination, cache_root)
        _authenticated_manifest(destination, symbology, count)
        return destination
    raise ValueError("historical quality requires an explicitly supplied frozen cohort")



def _native_proof(backend, explicit, java_launcher):
    from rust_build_proof import authenticate_build
    guidance = f'python tools/build.py --target {"wasm" if backend == "wasm-threads" else backend}'
    if backend == 'java' and os.name != 'posix':
        raise RuntimeError('Generated Java requires POSIX process-group containment; use a POSIX host. ' + guidance)
    if explicit is None:
        raise RuntimeError(f'{backend} requires an explicit current build proof. Rebuild with {guidance}')
    try:
        return authenticate_build(Path(explicit), required_targets=(backend,),
                                  java_launcher=java_launcher)
    except Exception as exc:
        raise RuntimeError(f'Explicit {backend} build proof is missing/stale: {exc}. Rebuild with {guidance}') from exc


def _execution_snapshot(backend, build_proof, qualification):
    _, _, file_hash = _helpers()
    java_launcher = qualification['java_runtime']['executable'] if backend == 'java' else None
    result = {'native': _native_proof(backend, build_proof, java_launcher),
              'sources': {name: file_hash(ROOT / name) for name in (
                  'tools/generated_decoding_quality.py', 'tools/isolated_worker.py',
                  'tools/raw_protocol.py', 'tools/generated_evidence.py',
                  'tools/consumer_receipts.py')}}
    return result


def _quality_session(target, commands=None):
    from consumer_receipts import QualitySession
    if target not in MODES:
        raise ValueError('unknown deployment target')
    return QualitySession(target, commands)


def _new_output(root):
    root = Path(root).absolute()
    _safe_components(root, root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / ('run-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + uuid.uuid4().hex)
    path.mkdir(exist_ok=False)
    return path


def _cases(dataset, symbology, count):
    _, read_json, _ = _helpers()
    manifest = _authenticated_manifest(dataset, symbology, count)
    cases = []
    for entry in manifest['entries']:
        ref = read_json(dataset / entry['reference'])
        parameters = ref['recipe']['parameters']
        encoding = parameters['encoding']
        strata = {'category': entry['category'],
                  'resolution': str(ref['image']['width']) + 'x' + str(ref['image']['height']),
                  'damage': 'marked' if parameters.get('physical_damage', {}).get('marks') else 'unmarked'}
        if symbology == 'QR_CODE':
            strata.update(qr_version=str(encoding['version']), error_correction=encoding['error'],
                          mode=encoding['mode'], payload_bytes=str(encoding['byte_length']),
                          metadata_quality='complete-synthetic-truth')
        elif symbology == 'DATA_MATRIX':
            strata.update(dm_rows=str(encoding['rows']), dm_columns=str(encoding['columns']),
                          dm_shape='square' if encoding['rows'] == encoding['columns'] else 'rectangle',
                          encoding=encoding['encoding'], eci=str(encoding['eci']), gs1=str(encoding['gs1']),
                          payload_bytes=str(encoding['byte_length']),
                          text_view='available' if ref['objects'][0]['value'] is not None else 'byte-only',
                          metadata_quality='complete-synthetic-truth')
        elif symbology in _PDF417:
            truth = ref['objects'][0]
            strata.update({name: str(truth[name]) for name in
                           ('variant', 'rows', 'columns', 'ecc', 'ecc_codewords', 'ecc_semantics', 'eci')})
            strata['layout'] = str(truth['rows']) + 'x' + str(truth['columns'])
            strata.update(payload_bytes=str(truth['byte_length']),
                          payload_role=str(parameters.get('pdf417_coverage', {}).get('role', 'unknown')),
                          encoding=str(truth['encoding']), row_height=str(truth['row_height']),
                          text_view='available' if truth['value'] is not None else 'byte-only',
                          metadata_quality='complete-synthetic-truth')
        cases.append({'symbology': symbology, 'index': entry['index'],
                      'filename': Path(entry['image']).name,
                      'image_id': symbology + '/' + Path(entry['image']).name,
                      'dataset': str(dataset), 'entry': entry,
                      'expected': (list(bytes.fromhex(ref['objects'][0]['payload_bytes_hex']))
                                   if symbology in {'DATA_MATRIX'} | _PDF417 else ref['objects'][0]['value']),
                      'truth': ref['objects'][0],
                      'category': entry['category'], 'width': ref['image']['width'],
                      'height': ref['image']['height'], 'recipe': parameters,
                      'normalized_sha256': ref['image']['normalized_sha256'],
                      'strata': strata,
                      'source_sha512': ref['image']['source_sha512']})
    return cases


def case_schedule(datasets, selected, count, *, qualification_policy=QUALIFICATION_POLICY,
                  fixed_inputs=None, data_root=None, source_root=None):
    """Rebuild exact original-index identities, never trust a claimed schedule hash."""
    if qualification_policy == QUALIFICATION_POLICY:
        return [case for kind in selected for case in _cases(Path(datasets[kind]['path']), kind, count)]
    if qualification_policy not in PDF417_POLICIES or fixed_inputs is None:
        raise ValueError('new policy requires authenticated fixed inputs')
    path = fixed_inputs['path'] if isinstance(fixed_inputs, dict) else fixed_inputs
    identity, inventory = fixed_input_identity(path, data_root=data_root, source_root=source_root)
    if isinstance(fixed_inputs, dict) and fixed_inputs != identity:
        raise ValueError('fixed input identity changed')
    if datasets != fixed_datasets(inventory, selected, data_root=data_root):
        raise ValueError('datasets differ from frozen complete parents/selection')
    cases = []
    for kind in selected:
        facts = datasets[kind]
        if facts['measurement_count'] != count:
            raise ValueError('fixed measurement count mismatch')
        parents = _cases(Path(facts['path']), kind, facts['parent_count'])
        indices = facts['selected_indices']
        if (any(type(i) is not int or not 0 <= i < len(parents) for i in indices)
                or indices != sorted(set(indices)) or len(indices) != count):
            raise ValueError('invalid frozen original indices')
        cases.extend(parents[index] for index in indices)
    observed = [{key: case[key] for key in ('symbology', 'index', 'image_id')} for case in cases]
    expected = [row for row in identity['schedule'] if row['symbology'] in selected]
    if observed != expected:
        raise ValueError('reconstructed schedule differs from frozen selection')
    return cases


def _input_metadata(datasets):
    from decoding_qualification import file_metadata
    _, read_json, _ = _helpers()
    expected = {}
    for facts in datasets.values():
        dataset = Path(facts['path'])
        manifest = dataset / 'manifest.json'
        _safe_components(dataset, dataset)
        _safe_components(manifest, dataset)
        expected[str(manifest.absolute())] = {'sha256': facts['manifest_sha256']}
        for entry in read_json(manifest)['entries']:
            for field in ('image', 'reference'):
                _safe_components(dataset / entry[field], dataset)
                expected[str((dataset / entry[field]).absolute())] = {'sha256': entry[field + '_sha256']}
    return file_metadata(expected)


def browser_observation_error(record, normalized_sha256, execution, engine=None):
    """Authenticate observed pixels/mode; transport clocks never replace API clocks."""
    if record.get('browser_pixel_sha256') != normalized_sha256:
        return 'browser received pixels differ from authenticated normalized input'
    lifecycle = record.get('browser_lifecycle')
    if (type(lifecycle) is not dict or lifecycle.get('execution') != execution
            or lifecycle.get('engine') not in ('chromium', 'firefox', 'webkit')
            or (engine is not None and lifecycle['engine'] != engine)
            or any(type(lifecycle.get(name)) is not int or lifecycle[name] <= 0
                   for name in ('node_pid', 'browser_pid'))
            or type(lifecycle.get('owned_pids')) is not list
            or not lifecycle['owned_pids']
            or any(type(pid) is not int or pid <= 0 for pid in lifecycle['owned_pids'])
            or len(set(lifecycle['owned_pids'])) != len(lifecycle['owned_pids'])):
        return 'malformed or mismatched browser lifecycle observation'
    transport = record.get('browser_transport')
    durations = ('queueMs', 'requestMs', 'responseMs', 'totalMs', 'page_input_ms',
                 'page_round_trip_ms', 'node_input_ms', 'node_request_ms')
    if type(transport) is not dict or any(not _clock(transport.get(name)) for name in durations):
        return 'malformed browser transport observation'
    return None


def _live_request_options(target):
    from raw_protocol import request_options, supported_mask
    return request_options(BUDGET_MS, supported_mask(target), 15, 0, MAX_REGIONS)


def _scan_case(worker, case):
    from generated_evidence import prepare_campaign_input
    from raw_protocol import validate_execution
    from test_support import canonical
    started = time.monotonic()
    try:
        image, ref = prepare_campaign_input(case)
        image.close()
    except Exception as exc:
        return {'error': str(exc)[:4096], 'error_kind': 'input',
                'wall_ms': (time.monotonic() - started) * 1000}
    expected_options = _live_request_options(worker.target)
    packet = {'filename': str((Path(case['dataset']) / case['entry']['image']).absolute()),
              'sha512': ref['image']['source_sha512'],
              'symbology_mask': expected_options['enabled_mask'],
              **{key: expected_options[key] for key in ('budget_ms', 'max_regions',
                                                        'ean_upc_subtypes', 'supplement_policy')}}
    try:
        record = worker.scan(packet, REQUEST_TIMEOUT)
        if type(record) is not dict or not _finite(record):
            return {'error': 'malformed/nonfinite worker response', 'error_kind': 'protocol'}
        required = {'barcodes', 'elapsed_ms', 'outer_elapsed_ms', 'complete', 'stop_reason'}
        if not record.get('error') and not required.issubset(record):
            return {'error': 'incomplete worker response', 'error_kind': 'protocol'}
        if not record.get('error'):
            if canonical(record.get('request_options')) != canonical(expected_options):
                return {**record, 'error': 'production request options lost or changed', 'error_kind': 'protocol'}
            try:
                validate_execution(record.get('execution'), worker.ready_info['execution'])
            except (ValueError, KeyError, TypeError) as exc:
                return {**record, 'error': str(exc), 'error_kind': 'protocol'}
        if not record.get('error') and worker.target in ('wasm', 'wasm-threads'):
            problem = browser_observation_error(
                record, ref['image']['normalized_sha256'],
                'threads' if worker.target == 'wasm-threads' else 'serial')
            if problem:
                return {**record, 'error': problem, 'error_kind': 'protocol'}
        return record
    except Exception as exc:
        return {'error': str(exc)[:4096], 'error_kind': 'worker'}


def _outcome(case, record):
    if 'truth' not in case:
        return {**case, 'status': 'not_run', 'error': 'input inventory unavailable', 'success': False}
    graded = grade_result([case['truth']], case['symbology'], record.get('barcodes', []),
                          record.get('elapsed_ms'), record.get('outer_elapsed_ms'),
                          record.get('complete'), record.get('stop_reason'), error=record.get('error'))
    historical = (historical_grade_linear_result(
        case['expected'], case['symbology'], record.get('barcodes', []),
        record.get('elapsed_ms'), record.get('outer_elapsed_ms'),
        record.get('complete'), record.get('stop_reason'), error=record.get('error'))
        if case['symbology'] not in _MATRIX | _PDF417 else graded)
    historical_fields = ({} if case['symbology'] in _PDF417 else
                         {'historical_status': historical['status'], 'historical_success': historical['success']})
    return {**case, **graded, **historical_fields,
            'error_kind': 'protocol' if graded['protocol_error'] else record.get('error_kind'),
            **{name: deepcopy(record[name]) for name in
               ('browser_lifecycle', 'browser_pixel_sha256', 'browser_transport',
                'execution', 'request_options', 'owner_pid', 'admission_started', 'admission_finished') if name in record},
            'protocol_error': graded['protocol_error'] or record.get('error_kind') == 'protocol',
            'wall_ms': record.get('wall_ms') if _clock(record.get('wall_ms')) else None,
            'transport_wall_ms': record.get('transport_wall_ms') if _clock(record.get('transport_wall_ms')) else None,
            'localization_ms': record.get('localization_ms') if _clock(record.get('localization_ms')) else None}


def _distribution(rows, field):
    values = sorted(r[field] for r in rows if _clock(r.get(field)))
    if not values:
        return {'count': 0, 'min': None, 'p50': None, 'p95': None, 'max': None}
    return {'count': len(values), 'min': values[0], 'p50': values[math.ceil(.5 * len(values)) - 1],
            'p95': values[math.ceil(.95 * len(values)) - 1], 'max': values[-1]}


def _strata_summary(rows):
    """Diagnostic strata only: never new floors, pruning, or denominator repair."""
    names = sorted({name for row in rows for name in row.get('strata', {})})
    result = {}
    for name in names:
        groups = {}
        for row in rows:
            value = str(row.get('strata', {}).get(name, 'unknown'))
            group = groups.setdefault(value, {'scheduled': 0, 'successes': 0,
                                               'payload_successes': 0, 'geometry_successes': 0,
                                               'deadline_partials_with_joint_result': 0})
            group['scheduled'] += 1
            group['successes'] += row.get('status') == 'success'
            group['payload_successes'] += bool(row.get('payload_success'))
            group['geometry_successes'] += bool(row.get('geometry_success'))
            group['deadline_partials_with_joint_result'] += bool(row.get('deadline_partial_joint'))
        result[name] = groups
    return result


def _summarize(rows, selected, count, output, *, schedule=None):
    per_type = {}
    for kind in selected:
        subset = [r for r in rows if r['symbology'] == kind]
        successes = sum(r['status'] == 'success' for r in subset)
        expected = ({(r['index'], r['image_id']) for r in schedule if r['symbology'] == kind}
                    if schedule is not None else None)
        unique = (len(subset) == count and len({r['index'] for r in subset}) == count
                  and ({(r['index'], r['image_id']) for r in subset} == expected if expected is not None
                       else {r['index'] for r in subset} == set(range(count))))
        per_type[kind] = {'scheduled': count, 'completed': sum(r['status'] != 'not_run' for r in subset),
                          'successes': successes, 'required_successes': _required(kind, count),
                          'denominator': count, 'success_rate': successes / count,
                          'threshold': '>=90%',
                          'passed': unique and passes_type(kind, successes, count),
                          'failed_image_list': str(output / 'failures' / (kind + '.txt')),
                          'statuses': dict(Counter(r['status'] for r in subset)),
                          'categories': dict(Counter(r.get('category') for r in subset if r.get('category'))),
                          'partials': sum(bool(r.get('partial')) for r in subset),
                          'found_value_with_extras': sum(bool(r.get('found_value_with_extras')) for r in subset),
                          'strict_non_deadline': sum(bool(r.get('strict_non_deadline')) for r in subset),
                          'strata': _strata_summary(subset),
                          'api_clock_ms': _distribution(subset, 'elapsed_ms'),
                          'outer_clock_ms': _distribution(subset, 'outer_elapsed_ms')}
        if kind not in _PDF417:
            historical_successes = sum(r.get('historical_success') is True for r in subset)
            per_type[kind]['historical_metrics'] = {
                'policy': 'historical-generated-v1', 'successes': historical_successes,
                'required_successes': historical_required(kind, count),
                'threshold': '>=95%' if kind in _EAN_UPC else '>95%' if kind in _MATRIX else '>80%',
                'passed': unique and historical_passes_type(kind, historical_successes, count)}
    return per_type


def attempt_phase(selected, qualification_policy=QUALIFICATION_POLICY):
    selected = tuple(selected)
    if qualification_policy in PDF417_POLICIES:
        return qualification_policy + '-' + (
            selected[0].lower() if len(selected) == 1 else 'existing-linear')
    policy_identity(qualification_policy)
    return ('generated-qr' if selected == ('QR_CODE',) else
            'generated-datamatrix' if selected == ('DATA_MATRIX',) else
            'generated-linear-' + '-'.join(selected))


def _cleanup_ok(cleanup):
    return (type(cleanup) is list and len(cleanup) == WORKERS
            and all(type(c) is dict and c.get('shutdown_acknowledged') is True
                    and c.get('shutdown_error') is None and c.get('reaped') is True
                    and type(c.get('exitcode')) is int and c['exitcode'] == 0 for c in cleanup))


def _readiness_ok(cleanup):
    return (_cleanup_ok(cleanup)
            and all(type(c.get('pid')) is int and c['pid'] > 0 and c.get('ready') is True
                    and _clock(c.get('initialization_started'))
                    and _clock(c.get('ready_monotonic'))
                    and _clock(c.get('initialization_seconds'))
                    and c['ready_monotonic'] >= c['initialization_started']
                    and c['initialization_seconds'] == c['ready_monotonic'] - c['initialization_started']
                    and c['initialization_seconds'] <= INITIALIZATION_TIMEOUT for c in cleanup)
            and len({c['pid'] for c in cleanup}) == WORKERS)


def run_quality(symbologies: tuple[str, ...], *, backend: str = 'rust',
                count: int | None = None, cache_root: Path = ROOT / 'build/testdata',
                output_root: Path = ROOT / 'build/decoding-quality',
                build_proof: Path | None = None, consumer_commands: Path | None = None,
                qualification_policy: str = QUALIFICATION_POLICY,
                fixed_inputs: Path | None = None, data_root=None, source_root=None) -> dict:
    policy = policy_identity(qualification_policy)
    if backend not in MODES:
        raise ValueError('backend must be one of ' + ', '.join(MODES))
    values = tuple(symbologies)
    selected = _selection(values, qualification_policy)
    if qualification_policy == PDF417_CORE_POLICY:
        raise ValueError(f'{qualification_policy} is replay-only with its recorded protocol-2 owners; '
                         'use tools/test.py --suite quality for current products')
    if qualification_policy in PDF417_POLICIES:
        if backend != 'rust' or fixed_inputs is None:
            raise ValueError(qualification_policy + ' requires Rust and --fixed-inputs')
        frozen, inventory = fixed_input_identity(fixed_inputs, data_root=data_root, source_root=source_root)
    elif fixed_inputs is not None:
        raise ValueError('--fixed-inputs requires a PDF417 policy')
    expected_count = measurement_count(selected, qualification_policy)
    count = expected_count if count is None else count
    if type(count) is not int or count != expected_count:
        raise ValueError('live qualification requires the exact policy measurement count')
    if (build_proof is None) != (consumer_commands is None):
        raise ValueError('--build-proof and --consumer-commands must be supplied together')
    if build_proof is None:
        raise ValueError('all deployments require authenticated --build-proof and --consumer-commands')
    if qualification_policy not in PDF417_POLICIES:
        for kind in selected:
            ensure_dataset(kind, count, cache_root=Path(cache_root))
    output = _new_output(output_root)
    from generated_evidence import DurableRows, atomic_json
    _, _, file_hash = _helpers()
    if qualification_policy in PDF417_POLICIES:
        cases = [dict(row, filename=None, expected=None) for row in frozen['schedule']
                 if row['symbology'] in selected]
    else:
        cases = [{'symbology': k, 'index': i, 'image_id': f'{k}/index-{i:06d}',
                  'filename': None, 'expected': None} for k in selected for i in range(count)]
    rows, workers, pending, errors = [], [], {}, []
    peak_outstanding = 0
    ready_at = {}
    executor = None
    snapshot = after = None
    datasets = {}
    input_metadata_before = input_metadata_after = None
    qualification = None
    special_bundle = special_summary = None
    interrupted = 0
    fatal = False
    identity_stable = False
    started = time.monotonic()
    durable = DurableRows(output / 'outcomes.jsonl')
    identity = {'kind': 'generated-decoding-quality', 'backend': backend,
                'qualification_policy': policy,
                'profile': deepcopy(quality_profile(selected, qualification_policy)),
                'started_at': datetime.now(timezone.utc).isoformat(), 'count': count, 'seed': 0,
                'selected_types': list(selected), 'budget_ms': BUDGET_MS,
                'max_regions': MAX_REGIONS, 'workers': WORKERS,
                'initialization_timeout_seconds': INITIALIZATION_TIMEOUT,
                'transfer_watchdog_seconds': REQUEST_TIMEOUT}
    identity['request_options'] = _live_request_options(backend)
    if qualification_policy in PDF417_POLICIES:
        identity['fixed_inputs'] = frozen
    def record(case, result):
        row = _outcome(case, result)
        rows.append(row)
        durable.append(row)
        return row
    try:
        from decoding_qualification import authentication, snapshot as freeze_snapshot
        qualification = authentication(build_proof, consumer_commands, backend=backend,
                                       qualification_policy=qualification_policy,
                                       data_root=data_root, source_root=source_root,
                                       **({'fixed_inputs': fixed_inputs} if qualification_policy in PDF417_POLICIES else {}))
        if qualification.get('commands'):
            identity['cohort_id'] = qualification['cohort_id']
        identity['qualification'] = qualification
        identity['source_snapshot'] = freeze_snapshot(output / 'source-snapshot.json', qualification)
        selected = _selection(values, qualification_policy)
        identity['selected_types'] = list(selected)
        snapshot = _execution_snapshot(backend, build_proof, qualification)
        snapshot['qualification'] = qualification
        identity['before'] = snapshot
        # Publish the starting identity only after both independent input
        # inventories have been authenticated, before any decoder owner starts.
        if qualification_policy in PDF417_POLICIES:
            datasets = fixed_datasets(inventory, selected, data_root=data_root)
            cases = case_schedule(datasets, selected, count, qualification_policy=qualification_policy,
                                  fixed_inputs=qualification['fixed_inputs'],
                                  data_root=data_root, source_root=source_root)
            identity['schedule'] = [{key: case[key] for key in ('symbology', 'index', 'image_id')}
                                    for case in cases]
        else:
            for kind in selected:
                dataset = ensure_dataset(kind, count, cache_root=Path(cache_root))
                datasets[kind] = {'path': str(dataset), 'manifest_sha256': file_hash(dataset / 'manifest.json')}
                replacement = _cases(dataset, kind, count)
                cases = [c for c in cases if c['symbology'] != kind] + replacement
            cases.sort(key=lambda c: (selected.index(c['symbology']), c['index']))
        identity['datasets'] = datasets
        # Identity is immutable once published; final input facts have their own
        # exclusively created file, rather than rewriting the starting snapshot.
        atomic_json(output / 'inputs.json', datasets)
        input_metadata_before = _input_metadata(datasets)
        atomic_json(output / 'input-metadata.json', input_metadata_before)
        from generated_special_cases import prepare_special_cases
        special_bundle = prepare_special_cases(output, selected)
        identity['special_case_inputs'] = {
            key: deepcopy(special_bundle[key]) for key in ('marker', 'selected_types', 'datasets')}
        from decoding_qualification import register_attempt
        identity['attempt'] = register_attempt(qualification, attempt_phase(selected, qualification_policy), backend, output)
        atomic_json(output / 'identity.json', identity)
        from isolated_worker import IsolatedWorker
        executor = ThreadPoolExecutor(max_workers=WORKERS)
        factory = (_quality_session if not qualification.get('commands') else
                   partial(_quality_session, commands=qualification['commands']))
        for _ in range(WORKERS):
            workers.append(IsolatedWorker(backend, ROOT, factory=factory, require_shutdown_ack=True))
        readiness = [executor.submit(w.wait_ready, INITIALIZATION_TIMEOUT) for w in workers]
        try:
            remaining = set(readiness)
            while remaining:
                done, remaining = wait(remaining, return_when=FIRST_COMPLETED)
                for future in done:
                    future.result()
                    ready_at[workers[readiness.index(future)].process.pid] = time.monotonic()
        except BaseException:
            for worker in workers:
                worker.close(force=True)
            raise
        from raw_protocol import validate_ready, supported_mask
        allocation = qualification['allocation']
        for worker in workers:
            ready = validate_ready(worker.ready_info, 'scan', backend)
            execution = ready['execution']
            if (ready['supported_symbologies'] != supported_mask(backend)
                    or execution['available_cpus'] != allocation['available_cpus']
                    or execution['participant_limit'] != allocation['resolved_participants']):
                raise ValueError('ready allocation/capability differs from prepared command receipt')
        queue = iter(cases)
        for worker in workers:
            case = next(queue, None)
            if case is not None:
                pending[executor.submit(_scan_case, worker, case)] = (worker, case)
        peak_outstanding = max(peak_outstanding, len(pending))
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            completed = []
            for future in done:
                worker, case = pending.pop(future)
                result = future.result()
                row = record(case, result)
                failed_transport = (worker.closed or row.get('protocol_error')
                                    or result.get('error_kind') in ('timeout', 'worker', 'protocol', 'input', 'scan'))
                if failed_transport:
                    fatal = True
                    errors.append(f"{case['image_id']}: {row.get('error') or 'worker became unhealthy'}")
                completed.append(worker)
            if fatal:
                # Let the other already scheduled bounded request finish so its
                # measured outcome is retained; never schedule or retry another.
                for future, (_, case) in list(pending.items()):
                    record(case, future.result())
                    pending.pop(future)
                for worker in workers:
                    worker.close(force=True)
                break
            for worker in completed:
                case = next(queue, None)
                if case is not None:
                    pending[executor.submit(_scan_case, worker, case)] = (worker, case)
            peak_outstanding = max(peak_outstanding, len(pending))
    except BaseException as exc:
        fatal = True
        if isinstance(exc, KeyboardInterrupt):
            interrupted = 130
        elif hasattr(exc, 'signum'):
            interrupted = 128 + exc.signum
        errors.append(f'{type(exc).__name__}: {exc}'[:4096])
    finally:
        for worker in workers:
            try:
                worker.close(force=fatal)
            except BaseException as exc:
                fatal = True
                errors.append('cleanup: ' + str(exc)[:4096])
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=False)
        for future, (_, case) in list(pending.items()):
            try:
                record(case, future.result())
            except BaseException as exc:
                record(case, {'error': str(exc)[:4096], 'error_kind': 'worker'})
        seen = {(r['symbology'], r['index']) for r in rows}
        for case in cases:
            if (case['symbology'], case['index']) not in seen:
                row = {**case, 'status': 'not_run', 'success': False,
                       'error': 'not scheduled because execution was incomplete'}
                rows.append(row)
                durable.append(row)
        durable.close()
    def reauthenticate():
        nonlocal after, identity_stable, input_metadata_after
        if snapshot is None:
            return
        try:
            after_qualification = authentication(build_proof, consumer_commands, backend=backend,
                                                qualification_policy=qualification_policy,
                                                data_root=data_root, source_root=source_root,
                                                **({'fixed_inputs': fixed_inputs} if qualification_policy in PDF417_POLICIES else {}))
            after = _execution_snapshot(backend, build_proof, after_qualification)
            after['qualification'] = after_qualification
            stable = after == snapshot
            for kind, facts in datasets.items():
                _authenticated_manifest(Path(facts['path']), kind, facts.get('parent_count', count))
                stable = stable and file_hash(Path(facts['path']) / 'manifest.json') == facts['manifest_sha256']
            input_metadata_after = _input_metadata(datasets)
            stable = stable and input_metadata_before == input_metadata_after
            identity_stable = stable
            if not stable:
                errors.append('input/execution identity changed during run')
        except Exception as exc:
            errors.append('final authentication: ' + str(exc)[:4096])
            identity_stable = False
    reauthenticate()
    if not (output / 'identity.json').exists():
        atomic_json(output / 'identity.json', identity)
    cleanup = [{'pid': w.process.pid, 'shutdown_acknowledged': w.shutdown_acknowledged,
                'shutdown_error': w.shutdown_error, 'exitcode': w.process.exitcode,
                'reaped': not w.process.is_alive(), 'ready': w.ready,
                'ready_metadata': w.ready_info,
                'initialization_started': w.initialization_started,
                'ready_monotonic': ready_at.get(w.process.pid),
                'initialization_seconds': (ready_at[w.process.pid] - w.initialization_started)
                    if w.process.pid in ready_at else None} for w in workers]
    clean = _readiness_ok(cleanup)
    # Random owners and their bounded requests are drained and closed before
    # independent Unlimited functional checks. These never enter random metrics.
    if special_bundle is not None:
        from generated_special_cases import execute_special_cases, authenticate_special_cases
        try:
            blocked = ('; '.join(errors) or 'ordinary owner lifecycle/identity was incomplete'
                       if fatal or not identity_stable or not clean or errors else None)
            special_summary = execute_special_cases(
                special_bundle, [{'target': backend, 'backend': backend,
                                  'command': qualification['commands'][backend]}],
                operations=('scan',), blocked_reason=blocked)
            special_summary = authenticate_special_cases(
                special_summary, output_root=output, expected_types=selected,
                expected_calls=[(backend, 'scan')])
        except Exception as exc:
            fatal = True
            errors.append('special-case authentication/execution: ' + str(exc)[:4096])
        reauthenticate()
    scheduled = cases if qualification_policy in PDF417_POLICIES else None
    per_type = _summarize(rows, selected, count, output, schedule=scheduled)
    coverage = (len(rows) == len(selected) * count
                and len({(r['symbology'], r['index'], r['image_id']) for r in rows}) == len(rows)
                and (scheduled is None or
                     {(r['symbology'], r['index'], r['image_id']) for r in rows} ==
                     {(r['symbology'], r['index'], r['image_id']) for r in scheduled})
                and all(v['completed'] == count for v in per_type.values()))
    complete = (coverage and identity_stable and clean and not fatal and not errors
                and special_summary is not None and special_summary['complete'])
    passed = (complete and all(v['passed'] for v in per_type.values())
              and special_summary['passed'])
    exit_code = interrupted or (0 if passed else 1 if complete else 2)
    (output / 'failures').mkdir()
    failed = [r for r in rows if r['status'] != 'success']
    with (output / 'failed-images.txt').open('x') as stream:
        stream.writelines(r['image_id'] + '\n' for r in failed)
    for kind in selected:
        with (output / 'failures' / (kind + '.txt')).open('x') as stream:
            stream.writelines(r['image_id'] + '\n' for r in failed if r['symbology'] == kind)
    with (output / 'failed-images.csv').open('x', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('image_id', 'status', 'expected', 'observed', 'elapsed_ms', 'outer_elapsed_ms', 'error'))
        for row in failed:
            writer.writerow((row['image_id'], row['status'], row.get('expected'),
                             json.dumps(row.get('barcodes', []), allow_nan=False), row.get('elapsed_ms'),
                             row.get('outer_elapsed_ms'), row.get('error')))
    summary = {**{k: v for k, v in identity.items() if k != 'before'},
               'complete': bool(complete), 'passed': bool(passed), 'exit_code': exit_code,
               'output_dir': str(output), 'per_type': per_type, 'errors': errors,
               'special_cases': special_summary,
               'identity_stable': identity_stable, 'before': snapshot, 'after': after,
               'input_metadata_before': input_metadata_before, 'input_metadata_after': input_metadata_after,
               'process_cleanup': cleanup, 'scheduled': len(selected) * count,
               'peak_outstanding_calls': peak_outstanding,
               'completed': sum(r['status'] != 'not_run' for r in rows),
               'statuses': dict(Counter(r['status'] for r in rows)),
               'error_categories': dict(Counter(r.get('error_kind') or 'unspecified' for r in rows if r['status'] == 'error')),
               'api_clock_ms': _distribution(rows, 'elapsed_ms'),
               'outer_clock_ms': _distribution(rows, 'outer_elapsed_ms'),
               'worker_wall_ms': _distribution(rows, 'wall_ms'),
               'transport_wall_ms': _distribution(rows, 'transport_wall_ms'),
               'strata': _strata_summary(rows),
               'run_wall_seconds': time.monotonic() - started}
    summary['finished_at'] = datetime.now(timezone.utc).isoformat()
    summary['outcomes_sha256'] = file_hash(output / 'outcomes.jsonl')
    atomic_json(output / 'summary.json', summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbology', nargs='+', default=['all'], metavar='TYPE')
    parser.add_argument('--backend', choices=MODES, default='rust')
    parser.add_argument('--qualification-policy', choices=QUALIFICATION_POLICIES,
                        default=QUALIFICATION_POLICY)
    parser.add_argument('--cache-root', type=Path, default=ROOT / 'build/testdata')
    parser.add_argument('--output-root', type=Path, default=ROOT / 'build/decoding-quality')
    parser.add_argument('--build-proof', type=Path)
    parser.add_argument('--fixed-inputs', type=Path, help='authenticated PDF417-suite inventory')
    parser.add_argument('--data-root', type=Path, help='explicit frozen inventory/data owner')
    parser.add_argument('--source-root', type=Path, help='digest-matching archived producer source owner')
    parser.add_argument('--consumer-commands', type=Path, help='authenticated prepared target-scoped consumer inventory')
    args = parser.parse_args(argv)
    from isolated_worker import cancellation_signals, Cancelled
    try:
        with cancellation_signals():
            result = run_quality(tuple(args.symbology), backend=args.backend,
                                 cache_root=args.cache_root, output_root=args.output_root,
                                 build_proof=args.build_proof, consumer_commands=args.consumer_commands,
                                 qualification_policy=args.qualification_policy, fixed_inputs=args.fixed_inputs,
                                 data_root=args.data_root, source_root=args.source_root)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return result['exit_code']
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Cancelled as exc:
        return 128 + exc.signum


if __name__ == '__main__':
    raise SystemExit(main())
