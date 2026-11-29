# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Current generated Rust quality at a chosen load, not performance evidence."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

from consumers import Session
from functional_workers import darwin_physical_cores, linux_core_groups
from generated_controls import generated_preflight
from generated_decoding_quality import (
    BUDGET_MS, grade_result, itf_reference_info, pdf417_reference_subtype,
    qr_reference_info, retail_reference_info,
)
from generated_evidence import DurableRows, Timing, atomic_json
from generated_special_cases import (
    RETAINED_EAN_ALL, RETAINED_EAN_ONLY, RETAINED_EAN_TYPES, retained_ean_options,
    authenticate_special_cases, execute_special_cases, prepare_special_cases, special_call_count,
)
import prepare_consumers
import raw_protocol
from test import create_test_run
import test_support

ROOT = Path(__file__).resolve().parents[1]
CACHE_ROOT = ROOT / 'build/testdata'
RUN_ROOT = ROOT / 'build/test-runs'
MAX_REGIONS = 32
POLICY = 'current-generated-rust-quality-v7'
ALL_ENABLED_POLICY = 'current-generated-rust-quality-all-enabled-v8'
_PREVIOUS_POLICIES = ('current-generated-rust-quality-v6',
                      'current-generated-rust-quality-all-enabled-v7')
ALL_ENABLED_BUDGET_MS = 1000
_MAXICODE_MODES = range(2, 7)
_MIXED_FAMILIES = ('QR_CODE', 'PDF417')
_FRESH_FAMILIES = frozenset(('EAN_UPC', 'ITF', 'HAN_XIN', *_MIXED_FAMILIES))
_PRODUCER14_TYPES = ('EAN_13', 'EAN_8', 'UPC_A', 'UPC_E', 'CODE_128', 'CODE_39', 'CODE_93',
                     'ITF', 'ITF_14', 'QR_CODE', 'DATA_MATRIX', 'PDF417', 'MICROPDF417',
                     'AZTEC', 'MAXICODE', 'GS1_DATABAR', 'DOTCODE')
_FROZEN_POLICIES = ('current-generated-rust-quality-v3',
                    'current-generated-rust-quality-all-enabled-v3',
                    'current-generated-rust-quality-all-enabled-v4')
_RETAINED_EAN_POLICIES = ('current-generated-rust-quality-v4',
                          'current-generated-rust-quality-all-enabled-v5')
_RETAINED_ITF_POLICIES = ('current-generated-rust-quality-v5',
                          'current-generated-rust-quality-all-enabled-v6')
_HEX = re.compile('[0-9a-f]{64}')
_HAN_XIN_COUNT = 1000
_HAN_XIN_PROFILE = {
    'profile_version': 5, 'geometry_level': 0, 'resolution_lift': 0,
    'category_levels': dict.fromkeys(('packaging', 'motion-blur', 'defocus', 'low-light',
                                      'overexposure', 'jpeg-artifacts', 'uneven-light', 'combined'), 0),
    'physical_damage': {'marks': [1, 3], 'max_body_fraction': .02, 'probability': .5,
                        'size_modules': [.5, 2.]},
}


def _ordinary_options(kind, mask, budget_ms, *, protocol_version=None):
    epoch = raw_protocol.PROTOCOL_VERSION if protocol_version is None else protocol_version
    broad = mask == raw_protocol.supported_mask('rust', protocol_version=epoch)
    if epoch == 9:
        build = raw_protocol.retained_subtype_request_options
    elif epoch == 10:
        build = raw_protocol.retained_linked_component_request_options
    else:
        build = raw_protocol.request_options
    return build(budget_ms, mask, 15, int(kind == 'EAN_UPC' or broad), MAX_REGIONS)


def _retail_strata(index):
    from barry_testdata._ean_upc import coverage
    subtype, length = coverage(index)
    return {'subtype': subtype, 'supplement_length': length}


def _itf_strata(index, ref):
    from barry_testdata._itf import coverage

    obj, = ref['objects']
    subtype, text = coverage(index), obj['value']
    if obj['symbology'] != 'ITF' or obj['itf_subtype'] != subtype or type(text) is not str:
        raise ValueError('reference differs from scheduled ITF subtype')
    itf_reference_info(obj)
    if subtype == 'IATA_2_OF_5' and not 7 <= len(text) <= 12:
        raise ValueError('reference differs from scheduled IATA length policy')
    return {'subtype': subtype, 'digit_count': len(text)}


def _check_itf_strata(task, ref):
    if task['itf_strata'] != _itf_strata(task['index'], ref):
        raise ValueError('reference differs from scheduled ITF subtype or digit count')


def _subtype_summary(kind, subtypes, scheduled, counts):
    result = {}
    for subtype in subtypes:
        total, statuses = scheduled[subtype], counts[subtype]
        required = _required_successes(kind, total)
        result[subtype] = {'scheduled': total, 'successes': statuses['success'],
                           'counts_by_status': dict(statuses), 'required': required,
                           'passed': total > 0 and statuses['success'] >= required}
    return result


def _retail_members(strata):
    length = strata['supplement_length']
    yield strata['subtype'], length
    yield 'bare' if length == 0 else 'supplemented', None


def _retail_keys():
    cells = [(subtype, length) for subtype in raw_protocol.RETAIL_SUBTYPES for length in (0, 2, 5)]
    return [*cells, ('bare', None), ('supplemented', None)]


def _retail_summary(scheduled, counts):
    def facts(key):
        total, statuses = scheduled[key], counts[key]
        return {'scheduled': total, 'successes': statuses['success'],
                'failures': total - statuses['success'], 'counts_by_status': dict(statuses)}

    by_subtype = {subtype: {str(length): facts((subtype, length)) for length in (0, 2, 5)}
                  for subtype in raw_protocol.RETAIL_SUBTYPES}
    by_presence = {}
    for presence in ('bare', 'supplemented'):
        item = facts((presence, None))
        required = _required_successes('EAN_UPC', item['scheduled'])
        by_presence[presence] = {**item, 'required': required,
                                 'passed': item['scheduled'] > 0 and item['successes'] >= required}
    return {'by_subtype_and_supplement_length': by_subtype, 'by_supplement_presence': by_presence}


def _check_retail_strata(task, ref):
    objects = ref['objects']
    if (type(objects) is not list or len(objects) != 1
            or type(objects[0]) is not dict or objects[0].get('symbology') != 'EAN_UPC'):
        raise ValueError('expected exactly one ordinary EAN/UPC reference')
    info = retail_reference_info(objects[0])
    observed = {'subtype': info['subtype'], 'supplement_length': len(info['supplement'] or '')}
    if observed != task['retail_strata'] or observed != _retail_strata(task['index']):
        raise ValueError('retail reference differs from scheduled subtype/supplement length')


def _required_successes(kind, total):
    tenths = 8 if kind == 'GS1_DATABAR' else 9
    return (tenths * total + 9) // 10


def _error(error):
    return f'{type(error).__name__}: {error}' if str(error) else type(error).__name__


def _physical_cores():
    if sys.platform == 'darwin':
        # Darwin numbers CPU tiers from highest to lowest performance.
        key = 'hw.perflevel0.physicalcpu'
        return f'sysctl {key}', darwin_physical_cores(key)
    if sys.platform == 'linux':
        return ('sched_getaffinity + sysfs thread_siblings_list',
                len(linux_core_groups(os.sched_getaffinity(0), Path('/sys/devices/system/cpu'))))
    raise ValueError(f'no physical topology provider for {sys.platform}')


def resolve_jobs(requested, available):
    """Resolve the coordinator limit independently of the Rust allocation."""
    if requested is not None and (type(requested) is not int or not 1 <= requested <= available):
        raise ValueError(f'--jobs must be an integer from 1 through {available} (available logical CPUs)')
    try:
        source, count = _physical_cores()
        if type(count) is not int or count < 1:
            raise ValueError(f'{source} did not report a positive physical CPU count')
        count = min(count, available)
        warning = None
    except (OSError, RuntimeError, ValueError, AttributeError, subprocess.CalledProcessError) as error:
        source, count = 'unknown', None
        choice = 'defaulting to one job' if requested is None else f'using explicit --jobs {requested}'
        warning = f'physical CPU topology unavailable ({_error(error)}); {choice}'
    return {'physical_core_source': source, 'physical_cores': count,
            'available_cpus': available, 'requested_jobs': requested,
            'resolved_jobs': requested if requested is not None else max(1, (count or 1) // 2),
            'topology_warning': warning}


class Progress:
    """Only the coordinator publishes state; the timer emits atomic snapshots."""

    def __init__(self):
        self._started = time.monotonic()
        self._timing = Timing()
        self._stage_started = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._tick, name='quality-progress')
        self.phase = 'preflight'
        self._detail = ''
        self.error = None

    def _emit(self, label, detail):
        line = f'quality elapsed={time.monotonic() - self._started:.1f}s phase={self.phase} {label}'
        try:
            print(f'{line}: {detail}' if detail else line, file=sys.stderr, flush=True)
        except (OSError, ValueError) as error:
            if self.error is None:
                self.error = _error(error)

    def update(self, detail):
        with self._lock:
            self._detail = detail

    def stage(self, phase, detail=''):
        with self._lock:
            now = time.monotonic()
            self._close_stage(now)
            self._stage_started = now
            self.phase, self._detail = phase, detail
            self._emit('start', detail)

    def _close_stage(self, now):
        if self._stage_started is not None:
            self._timing.observe(self.phase, (now - self._stage_started) * 1000)
            self._stage_started = None

    def timing_snapshot(self):
        with self._lock:
            self._close_stage(time.monotonic())
            return self._timing.snapshot()

    def line(self, label, detail):
        with self._lock:
            self._emit(label, detail)

    def _tick(self):
        deadline = self._started + 5
        while not self._stop.wait(max(0, deadline - time.monotonic())):
            with self._lock:
                if self._stop.is_set():
                    break
                self._emit('heartbeat', self._detail)
            deadline += 5
            now = time.monotonic()
            if deadline <= now:
                deadline = now + 5

    def start(self, selection):
        self.stage('preflight', f'{selection}; checking interpreter, writer and selected publication')
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join()


def _selection(path, authenticate_publication):
    """Read the selection across exact product authentication without a race."""
    def stamp():
        stat = path.stat()
        link = path.lstat()
        return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
                link.st_dev, link.st_ino, link.st_ctime_ns]

    before = stamp()
    current = prepare_consumers.load_publication(path, required_products=('rust',),
                                                  verifier=authenticate_publication)
    if stamp() != before:
        raise ValueError('publication selection changed during authentication')
    return {**current.identity, 'file_stamp': before}, current


def _prepared_identity(auth):
    return {name: auth[name] for name in ('build_proof', 'consumer_commands', 'execution_identity', 'selected_rust')}


def _dotcode_strata(index, ref):
    """Bind scheduled inputs to the authenticated symbol, not to a decoder's inferred size."""
    from barry_testdata._dotcode import coverage

    rule = coverage(index)
    if len(ref['objects']) != 1:
        raise ValueError('DotCode coverage requires one independently rendered symbol')
    obj, = ref['objects']
    info = obj['dotcode_info']
    rows, columns = info['rows'], info['columns']
    role = rule['role']
    if (obj['symbology'] != 'DOTCODE' or type(rows) is not int or type(columns) is not int
            or not (5 <= rows <= 200 and 5 <= columns <= 200 and (rows + columns) % 2 == 1)
            or columns != rule['width'] or ('vertical' if columns % 2 else 'horizontal') != rule['fold']
            or ('wide' if columns > rows else 'tall') != rule['shape']
            or info['mask'] != rule['writer_mask'] % 4
            or ref['recipe']['parameters']['encoding']['writer_mask'] != rule['writer_mask']
            or len(bytes.fromhex(obj['payload_bytes_hex'])) != rule['byte_length']
            or info['gs1'] is not (role == 'gs1') or (obj['value'] is None) != (role == 'binary')
            or info['eci_controls'] != ([[0, 26]] if role == 'eci' else [])):
        raise ValueError('DotCode reference differs from the scheduled writer strata')
    return {**rule, 'rows': rows, 'columns': columns, 'category': ref['category'], 'scene_slot': index % 10}


def _dotcode_members(strata):
    for field in ('writer_mask', 'primed', 'fold', 'length', 'shape', 'role', 'byte_length', 'category', 'scene_slot'):
        yield field, str(strata[field]).lower()
    if 'rows' in strata:
        yield 'dimensions', f"{strata['rows']}x{strata['columns']}"
    yield 'physical_design', '/'.join(str(strata[key]) for key in ('writer_mask', 'fold', 'length', 'shape'))


def _dotcode_summary(scheduled, counts):
    summary = {}
    for (axis, value), total in sorted(scheduled.items()):
        statuses = counts[axis, value]
        summary.setdefault(axis, {})[value] = {'scheduled': total, 'successes': statuses['success'],
                                               'counts_by_status': dict(statuses)}
    return summary


def _unlinked_absolute(path):
    if type(path) is not str:
        raise ValueError('non-string frozen nonretail path')
    result = Path(path)
    if not result.is_absolute() or str(result) != path or '..' in result.parts:
        raise ValueError(f'noncanonical frozen nonretail path: {path}')
    if any(part.is_symlink() for part in (result, *result.parents)):
        raise ValueError(f'symlink frozen nonretail path: {path}')
    return result


def _frozen_source(path, types):
    """Select only manifest members listed by the explicit prior quality report."""
    path = _unlinked_absolute(str(Path(path).absolute()))
    sha256 = test_support.file_hash(path)
    report = test_support.read_json(path)
    if (not isinstance(report, dict) or report.get('schema_version') != 2 or report.get('suite') != 'quality'
            or report.get('policy') not in _FROZEN_POLICIES or report.get('complete') is not True
            or report.get('qualification') is not False):
        raise ValueError('expected a completed prior producer14 quality report')
    settings = report['settings']
    if (type(settings.get('seed')) is not int or settings['seed'] != 0
            or type(settings.get('count_per_type')) is not int or settings['count_per_type'] != 1000
            or settings.get('profile') != 'packaged default'):
        raise ValueError('frozen nonretail report must name the seed-zero, 1,000-image default profile')
    cache = _unlinked_absolute(settings['cache_root'])
    listed = report['manifests']
    names = _PRODUCER14_TYPES
    members = {}
    for item in listed:
        if type(item) is not dict or set(item) != {'symbology', 'path', 'contract_sha256', 'manifest_sha256'}:
            raise ValueError('invalid frozen nonretail manifest identity')
        kind = item['symbology']
        if (kind not in names or kind in members
                or any(type(item[key]) is not str or not _HEX.fullmatch(item[key])
                       for key in ('contract_sha256', 'manifest_sha256'))):
            raise ValueError('unknown, duplicate or malformed frozen manifest identity')
        expected = cache / kind.lower() / 'count-1000-seed-0' / item['contract_sha256']
        if str(expected) != item['path']:
            raise ValueError(f'frozen {kind} manifest path does not match its hash-addressed identity')
        members[kind] = item
    if (list(members) != [kind for kind in names if kind in members]
            or list(members) != settings['selected_types']
            or input_fingerprint(listed) != report['input_fingerprint']
            or test_support.file_hash(path) != sha256):
        raise ValueError('frozen nonretail report manifest membership or hash changed')
    required = set(types) - _FRESH_FAMILIES
    if missing := required - members.keys():
        raise ValueError(f'frozen nonretail report lacks: {", ".join(sorted(missing))}')
    return {'path': str(path), 'sha256': sha256}, {kind: members[kind] for kind in required}


def _load_frozen_manifest(item, kind, count):
    from barry_testdata import load
    from barry_testdata._profiles import resolve_profile

    dataset = _unlinked_absolute(item['path'])
    path = _unlinked_absolute(str(dataset / 'manifest.json'))
    if test_support.file_hash(path) != item['manifest_sha256']:
        raise ValueError(f'frozen {kind} manifest hash mismatch: {path}')
    manifest = test_support.read_json(path)
    contract = manifest['contract']
    if (manifest['contract_sha256'] != item['contract_sha256']
            or test_support.digest(contract) != item['contract_sha256']
            or contract['symbology'] != kind or type(contract['generator_version']) is not int
            or contract['generator_version'] != 14 or type(contract['seed']) is not int or contract['seed'] != 0
            or type(contract['count']) is not int or contract['count'] != count or count != 1000
            or test_support.canonical(contract['generation_profile']['input'])
            != test_support.canonical(resolve_profile(None)['input'])):
        raise ValueError(f'frozen {kind} is not a canonical producer14 default cohort: {path}')
    if len(load(dataset)) != count or test_support.file_hash(path) != item['manifest_sha256']:
        raise ValueError(f'frozen {kind} manifest or membership changed: {path}')
    return dataset, manifest, item['manifest_sha256']


def _read_reference(task):
    path = task['dataset'] / task['entry']['reference']
    reference = path.read_bytes()
    if hashlib.sha256(reference).hexdigest() != task['entry']['reference_sha256']:
        raise ValueError(f'changed reference at ordinal {task["ordinal"]}: {path}')
    ref = json.loads(reference)
    if (type(ref) is not dict or test_support.canonical(ref) != reference
            or type(ref.get('index')) is not int or ref['index'] != task['index']
            or ('category' in task['entry'] and ref.get('category') != task['entry']['category'])):
        raise ValueError(f'changed reference schedule at ordinal {task["ordinal"]}: {path}')
    return ref


def _family_strata(kind, index, count, ref):
    from barry_testdata._family_mix import schedule

    subtype, local_rank = schedule(kind, count)[index]
    obj, = ref['objects']
    if obj['symbology'] != kind:
        raise ValueError(f'reference differs from scheduled {kind} family')
    if kind == 'QR_CODE':
        info = qr_reference_info(obj)
        if info['subtype'] != subtype:
            raise ValueError('reference differs from scheduled QR subtype')
        evidence = {key: value for key, value in info.items() if key != 'subtype'}
    else:
        if pdf417_reference_subtype(obj) != subtype:
            raise ValueError('reference differs from scheduled PDF417 subtype')
        # Standard includes alternating full/compact physical layouts.
        from barry_testdata._pdf417 import coverage
        expected = 'micro' if subtype == 'MICROPDF417' else coverage(local_rank, kind)['variant']
        if obj['variant'] != expected:
            raise ValueError('reference differs from scheduled PDF417 variant')
        evidence = {'variant': expected}
    return {'subtype': subtype, 'local_rank': local_rank, **evidence}


def _check_family_strata(task, ref):
    if task['family_strata'] != _family_strata(
            task['symbology'], task['index'], task['cohort_count'], ref):
        raise ValueError('reference differs from scheduled QR/PDF417 strata')


def _quality_contract(kind, count, seed):
    from barry_testdata import _contract

    return _contract(kind, count, seed, _HAN_XIN_PROFILE) if kind == 'HAN_XIN' else _contract(kind, count, seed)


def _check_han_xin_strata(task, ref):
    from barry_testdata._scenes import CATEGORIES

    obj, = ref['objects']
    strata = task['han_xin_strata']
    info = obj['han_xin_info']
    if (ref['category'] != CATEGORIES[task['index'] % len(CATEGORIES)]
            or obj['symbology'] != 'HAN_XIN' or info['gs1'] is not False
            or any(info[key] != strata[key] for key in ('version', 'level', 'mask'))):
        raise ValueError('Han Xin reference differs from its frozen scene/physical schedule')


def _plan_case(ordinal, dataset, entry, kind, producer, *, count=None, index=None, ref=None):
    index = entry['index'] if entry is not None else index
    task = {'ordinal': ordinal, 'symbology': kind, 'index': index}
    if entry is not None:
        task['entry'] = entry
    if dataset is not None:
        task['dataset'] = dataset
        if ref is None and (kind in ('DOTCODE', 'EAN_UPC', 'HAN_XIN') or kind == 'ITF' and producer == 16
                            or kind in _MIXED_FAMILIES and producer == 17):
            ref = _read_reference(task)
    if kind == 'AZTEC':
        from barry_testdata._aztec import coverage
        task['aztec_variant'] = 'compact' if coverage(index)['compact'] else 'full'
    elif kind == 'MAXICODE':
        from barry_testdata._maxicode import coverage
        task['maxicode_mode'] = coverage(index)['mode']
    elif kind == 'GS1_DATABAR':
        from barry_testdata._databar import coverage
        pairing = coverage(index)
        task.update(databar_shape=pairing['shape'], databar_linkage=pairing['linkage'])
    elif kind == 'DOTCODE':
        from barry_testdata._dotcode import coverage
        from barry_testdata._scenes import CATEGORIES

        task['dotcode_strata'] = (_dotcode_strata(index, ref) if ref is not None else
                                 {**coverage(index), 'category': CATEGORIES[index % 10], 'scene_slot': index % 10})
    elif kind == 'EAN_UPC':
        task['retail_strata'] = _retail_strata(index)
        if ref is not None:
            _check_retail_strata(task, ref)
    elif kind == 'ITF' and producer == 16:
        from barry_testdata._itf import coverage

        task['itf_strata'] = _itf_strata(index, ref) if ref is not None else {'subtype': coverage(index)}
    elif kind in _MIXED_FAMILIES and producer == 17:
        from barry_testdata._family_mix import schedule

        task['cohort_count'] = count
        if ref is None:
            subtype, rank = schedule(kind, count)[index]
            task['family_strata'] = {'subtype': subtype, 'local_rank': rank}
        else:
            task['family_strata'] = _family_strata(kind, index, count, ref)
    elif kind == 'HAN_XIN':
        from barry_testdata._hanxin import coverage

        if producer != 18:
            raise ValueError('Han Xin quality requires producer18')
        task['han_xin_strata'] = coverage(index)
        if ref is not None:
            _check_han_xin_strata(task, ref)
    return task


def prepare_inputs(cache_root, types, count, progress, *, frozen_manifests=None):
    """Validate or generate whole datasets before admitting any image work."""
    from barry_testdata import default_count, generate

    manifests, planned = [], []
    for position, kind in enumerate(types, 1):
        progress.stage('preparing', f'preparing {kind} ({position}/{len(types)}), generate or validate')
        resolved_count = (_HAN_XIN_COUNT if kind == 'HAN_XIN' else default_count(kind)) if count is None else count
        if frozen_manifests is not None and kind not in _FRESH_FAMILIES:
            dataset, manifest, checksum = _load_frozen_manifest(frozen_manifests[kind], kind, resolved_count)
        else:
            profile = {'profile': _HAN_XIN_PROFILE, 'workers': 1} if kind == 'HAN_XIN' else {}
            dataset = generate(kind, resolved_count, seed=0, output_dir=cache_root, **profile).absolute()
            path = dataset / 'manifest.json'
            checksum = test_support.file_hash(path)
            manifest = test_support.read_json(path)
            if test_support.file_hash(path) != checksum:
                raise ValueError(f'changed {kind} manifest after generator validation: {path}')
        if (manifest['contract_sha256'] != dataset.name
                or manifest['contract']['symbology'] != kind
                or len(manifest['entries']) != resolved_count):
            raise ValueError(f'changed {kind} manifest identity after validation: {dataset}')
        manifests.append({'symbology': kind, 'contract_sha256': manifest['contract_sha256'],
                          'path': str(dataset), 'manifest_sha256': checksum})
        producer = manifest['contract'].get('generator_version')
        if kind == 'ITF' and (type(producer) is not int or producer != 16):
            raise ValueError('mixed ITF requires producer16; a historical single subtype is not eligible')
        if kind in _MIXED_FAMILIES and (type(producer) is not int or producer != 17):
            raise ValueError(f'mixed {kind} requires producer17; historical inputs are not eligible')
        if kind == 'HAN_XIN' and manifest['contract'] != _quality_contract(kind, resolved_count, 0):
            raise ValueError('Han Xin quality requires the authenticated producer18/profile5 contract')
        for entry in manifest['entries']:
            planned.append(_plan_case(len(planned), dataset, entry, kind, producer, count=resolved_count))
    return manifests, planned


def _plan_memory(counts, requests, *, historical_manifests=None):
    """Authenticate each family once; only metadata and forward phase seeds are scheduled."""
    from barry_testdata import _recipes
    from barry_testdata._scenes import CATEGORIES

    planned, contracts = [], {}
    for kind, count in counts.items():
        contract = _quality_contract(kind, count, 0)
        fingerprint = test_support.digest(contract)
        if historical_manifests is not None:
            fingerprint = historical_manifests[kind]
            if type(fingerprint) is not str or not _HEX.fullmatch(fingerprint):
                raise ValueError('invalid historical memory contract fingerprint')
        contracts[kind] = (contract, fingerprint)
        for index, seeds in _recipes(kind, count, 0):
            task = _plan_case(len(planned), None, None, kind, contract['generator_version'],
                              count=count, index=index)
            planned.append({**task, 'contract': contract, 'contract_sha256': fingerprint,
                            'category': CATEGORIES[index % 10], 'seeds': seeds,
                            'request_options': requests[kind]})
    return contracts, planned


def _materialize(task):
    from barry_testdata import _render_artifact, _validate_artifact

    contract, fingerprint = task['contract'], task['contract_sha256']
    kind, index, seeds = task['symbology'], task['index'], task['seeds']
    count = contract['count']
    artifact = _render_artifact(kind, count, fingerprint, index, seeds, contract['generation_profile']['input'],
                                contract.get('micropdf417_witness_catalog'))
    ref = _validate_artifact(artifact, contract, fingerprint, index, seeds)
    observed = _plan_case(task['ordinal'], None, artifact[0], kind, contract['generator_version'],
                          count=count, ref=ref)
    for name in ('itf_strata', 'family_strata', 'dotcode_strata'):
        if name in task and any(observed[name].get(key) != value for key, value in task[name].items()):
            raise ValueError('materialized input differs from its scheduled stratum')
    _check_ordinary_strata(observed, ref)
    # Keep the independent grading projection, not the rendering parameters or encoded bytes.
    projection = {key: ref[key] for key in ('objects', 'index', 'category')}
    projection['image'] = {'normalized_sha256': ref['image']['normalized_sha256']}
    if kind == 'DOTCODE':
        projection['recipe'] = {'parameters': {'encoding': {
            'writer_mask': ref['recipe']['parameters']['encoding']['writer_mask']}}}
    return {**task, **observed, 'grading_reference': projection}, ref['image'], artifact[3]


def _memory_manifests(contracts, entries):
    from barry_testdata import _manifest

    manifests = []
    for kind, (contract, fingerprint) in contracts.items():
        members = entries.get(kind, {})
        digest = (test_support.digest(_manifest(contract, fingerprint, [members[i] for i in range(contract['count'])]))
                  if len(members) == contract['count'] else None)
        manifests.append({'symbology': kind, 'contract_sha256': fingerprint, 'manifest_sha256': digest,
                          'seed': contract['seed'], 'count': contract['count'], 'profile': 'packaged default'})
    return manifests


def input_fingerprint(manifests):
    return test_support.digest([(item['symbology'], item['contract_sha256'], item['manifest_sha256'])
                                for item in manifests])


def _completed_fingerprint(manifests):
    return input_fingerprint(manifests) if all(item['manifest_sha256'] is not None for item in manifests) else None


def _authenticate_memory_manifest_scope(contracts, declared):
    expected = _memory_manifests(contracts, {})
    if type(declared) is not list or len(declared) != len(expected):
        raise ValueError('changed memory manifest inventory')
    for actual, item in zip(declared, expected, strict=True):
        if type(actual) is not dict or set(actual) != set(item):
            raise ValueError('invalid memory manifest identity')
        digest = actual['manifest_sha256']
        if (digest is not None and (type(digest) is not str or not _HEX.fullmatch(digest))
                or test_support.canonical({**actual, 'manifest_sha256': None}) != test_support.canonical(item)):
            raise ValueError('changed memory generator contract or manifest identity')


def _case_identity(task):
    identity = {key: task[key] for key in ('ordinal', 'symbology', 'index')}
    for key in ('contract_sha256', 'category', 'request_options'):
        if key in task:
            identity[key] = task[key]
    if 'entry' in task:
        identity.update({key: task['entry'][key] for key in ('image', 'image_sha256', 'reference', 'reference_sha256')})
    if task['symbology'] == 'AZTEC':
        identity['aztec_variant'] = task['aztec_variant']
    elif task['symbology'] == 'MAXICODE':
        identity['maxicode_mode'] = task['maxicode_mode']
    elif task['symbology'] == 'GS1_DATABAR':
        identity.update(databar_shape=task['databar_shape'], databar_linkage=task['databar_linkage'])
    elif task['symbology'] == 'DOTCODE':
        identity['dotcode_strata'] = task['dotcode_strata']
    elif task['symbology'] == 'EAN_UPC':
        identity['retail_strata'] = task['retail_strata']
    elif 'itf_strata' in task:
        identity['itf_strata'] = task['itf_strata']
    elif 'family_strata' in task:
        identity['family_strata'] = task['family_strata']
    elif 'han_xin_strata' in task:
        identity['han_xin_strata'] = task['han_xin_strata']
    return identity


def _matches_case(row, task):
    identity = _case_identity(task)
    if any((key in row) != (key in identity) for key in ('itf_strata', 'family_strata', 'han_xin_strata')):
        return False
    for key, expected in identity.items():
        actual = row.get(key)
        if type(actual) is not type(expected) or actual != expected:
            return False
        if isinstance(expected, dict) and test_support.canonical(actual) != test_support.canonical(expected):
            return False
    return True


def _row(task):
    row = {**_case_identity(task), 'result': None, 'grade': None}
    if 'grading_reference' in task:
        row['normalized_sha256'] = task['grading_reference']['image']['normalized_sha256']
    elif 'contract' not in task:
        row['normalized_sha256'] = None  # Persistent and retained journal shape.
    return row


def _check_ordinary_strata(task, ref):
    if task['symbology'] == 'MAXICODE' and (not ref['objects'] or any(
            type(obj.get('mode')) is not int or obj['mode'] != task['maxicode_mode']
            for obj in ref['objects'])):
        raise ValueError('MaxiCode reference mode differs from the scheduled mode')
    if task['symbology'] == 'GS1_DATABAR' and (not ref['objects'] or any(
            obj['shape'] != task['databar_shape']
            or obj['data_bar_info']['linkage'] != task['databar_linkage'] for obj in ref['objects'])):
        raise ValueError('DataBar reference shape/linkage differs from the scheduled pairing')
    if task['symbology'] == 'DOTCODE' and _dotcode_strata(task['index'], ref) != task['dotcode_strata']:
        raise ValueError('DotCode reference strata differ from the scheduled and observed geometry')
    if task['symbology'] == 'EAN_UPC':
        _check_retail_strata(task, ref)
    if 'itf_strata' in task:
        _check_itf_strata(task, ref)
    if 'family_strata' in task:
        _check_family_strata(task, ref)
    if 'han_xin_strata' in task:
        _check_han_xin_strata(task, ref)


def _grade_ordinary(task, ref, result, *, budget_ms=BUDGET_MS, accept_deadline=True):
    _check_ordinary_strata(task, ref)
    grade = grade_result(ref['objects'], task['symbology'], result['barcodes'], result['elapsed_ms'],
                         result['outer_elapsed_ms'], result['complete'], result['stop_reason'],
                         budget_ms=budget_ms, request_options=task.get('request_options'),
                         accept_deadline=accept_deadline)
    # Raw response fields stay in one place; retain the derived grading facts.
    facts = {key: value for key, value in grade.items()
             if key not in ('status', 'error', 'barcodes', 'elapsed_ms',
                            'outer_elapsed_ms', 'complete', 'stop_reason')}
    return grade['status'], grade['error'], facts


def _maxicode_mode_summary(scheduled, counts):
    return {str(mode): {'scheduled': scheduled[mode], 'successes': counts[mode]['success'],
                        'counts_by_status': dict(counts[mode])}
            for mode in _MAXICODE_MODES}


def _databar_pairing(row):
    return row['databar_shape'], row['databar_linkage']


def _databar_pairings():
    from barry_testdata._databar import SHAPES, LINKAGES
    return ((shape, linkage) for shape in SHAPES for linkage in LINKAGES)


def _databar_pairing_summary(scheduled, counts):
    summary = {}
    for shape, linkage in _databar_pairings():
        key = shape, linkage
        summary.setdefault(shape, {})[linkage] = {
            'scheduled': scheduled[key], 'successes': counts[key]['success'],
            'counts_by_status': dict(counts[key])}
    return summary


def replay_maxicode(path, sha256, planned, symbology_mask, *, budget_ms=BUDGET_MS, protocol_version=6):
    """Replay MaxiCode grades and diagnostics from the journal without loading pixels."""
    return _replay_strata(path, sha256, planned, symbology_mask, budget_ms, protocol_version, 'MAXICODE',
                         lambda row: (row['maxicode_mode'],), _MAXICODE_MODES, _maxicode_mode_summary)


def replay_databar(path, sha256, planned, symbology_mask, *, budget_ms=BUDGET_MS, protocol_version=6):
    """Replay every scheduled physical DataBar pairing, including failures."""
    return _replay_strata(path, sha256, planned, symbology_mask, budget_ms, protocol_version, 'GS1_DATABAR',
                         lambda row: (_databar_pairing(row),), _databar_pairings(), _databar_pairing_summary)


def replay_dotcode(path, sha256, planned, symbology_mask, *, budget_ms=BUDGET_MS):
    """Authenticate retained DotCode outcomes and rebuild all scheduled denominators."""
    def members(task):
        return _dotcode_members(task['dotcode_strata'])

    keys = {member for task in planned if task['symbology'] == 'DOTCODE' for member in members(task)}
    return _replay_strata(path, sha256, planned, symbology_mask, budget_ms, 6, 'DOTCODE',
                          members, keys, _dotcode_summary)


def _replay_strata(path, sha256, planned, symbology_mask, budget_ms, protocol_version, kind, members, keys, summarize):
    label, first_protocol = {'MAXICODE': ('MaxiCode', 4), 'GS1_DATABAR': ('DataBar', 5), 'DOTCODE': ('DotCode', 6)}[kind]
    if type(protocol_version) is not int or not first_protocol <= protocol_version <= 6:
        raise ValueError(f'invalid retained {label} protocol epoch')
    cohort = [task for task in planned if task['symbology'] == kind]
    scheduled = Counter(member for task in cohort for member in members(task))
    counts = {key: Counter() for key in keys}
    # Retained options2 masks, epochs and per-report budgets are not current capabilities.
    options = {'protocol_version': protocol_version, 'options_contract': 2, 'symbology_mask': symbology_mask,
               'budget_ms': budget_ms, 'max_regions': MAX_REGIONS}
    seen, digest = set(), hashlib.sha256()
    with path.open('rb') as stream:
        for line in stream:
            digest.update(line)
            row = json.loads(line)
            if type(row) is not dict:
                raise ValueError('invalid ordinary replay row')
            ordinal = row.get('ordinal')
            if type(ordinal) is not int or not 0 <= ordinal < len(planned):
                raise ValueError(f'unexpected replay ordinal: {ordinal!r}')
            task = planned[ordinal]
            if task['symbology'] != kind and row.get('symbology') != kind:
                continue
            if (ordinal in seen or task['symbology'] != kind
                    or not _matches_case(row, task)):
                raise ValueError(f'duplicate or substituted {label} replay ordinal: {ordinal}')
            if test_support.canonical(row) != line:
                raise ValueError(f'noncanonical {label} replay row at ordinal {ordinal}')
            seen.add(ordinal)
            status = row['status']
            result = row['result']
            if result is not None or kind == 'DOTCODE':
                reference = (task['dataset'] / task['entry']['reference']).read_bytes()
                if hashlib.sha256(reference).hexdigest() != task['entry']['reference_sha256']:
                    raise ValueError(f'changed {label} replay reference at ordinal {ordinal}')
                ref = json.loads(reference)
                if type(ref.get('index')) is not int or ref['index'] != task['index']:
                    raise ValueError(f'changed {label} replay reference ordinal: {ordinal}')
            if result is None:
                error = row.get('error')
                if (status not in ('error', 'not_run') or row['grade'] is not None
                        or type(error) is not str or not error):
                    raise ValueError(f'invalid {label} replay failure at ordinal {ordinal}')
                if kind == 'DOTCODE' and _dotcode_strata(task['index'], ref) != task['dotcode_strata']:
                    raise ValueError(f'changed DotCode replay strata at ordinal {ordinal}')
            else:
                if (row['normalized_sha256'] != ref['image']['normalized_sha256']
                        or test_support.canonical(result.get('request_options')) != test_support.canonical(options)):
                    raise ValueError(f'changed {label} replay request or pixels at ordinal {ordinal}')
                status_expected, error, grade = _grade_ordinary(task, ref, result, budget_ms=budget_ms,
                                                               accept_deadline=False)
                if (status != status_expected or row.get('error') != error
                        or test_support.canonical(row['grade']) != test_support.canonical(grade)):
                    raise ValueError(f'{label} retained grade differs from replay at ordinal {ordinal}')
            for member in members(task):
                counts[member][status] += 1
    if digest.hexdigest() != sha256:
        raise ValueError(f'{label} replay journal hash changed')
    if len(seen) != len(cohort):
        raise ValueError(f'missing {label} replay coverage')
    return summarize(scheduled, counts)


def replay_ordinary(path, sha256, planned, *, allocation=None):
    """Regrade current rows against the original schedule, options and sidecars."""
    return _replay_ordinary(path, sha256, planned, allocation=allocation)


def _validate_replay_request(task, *, retained_ean, retained_itf, retained_subtypes, retained_linked=False):
    options = task.get('request_options')
    if type(options) is not dict:
        raise ValueError('missing ordinary replay request')
    kind, mask = task['symbology'], options.get('enabled_mask')
    if retained_ean:
        if (kind not in RETAINED_EAN_TYPES or 'itf_strata' in task
                or mask not in (RETAINED_EAN_ONLY, RETAINED_EAN_ALL)
                or mask == RETAINED_EAN_ONLY and kind != 'EAN_UPC'):
            raise ValueError('invalid retained EAN ordinary scope')
        expected = retained_ean_options(1000 if mask == RETAINED_EAN_ALL else 500, mask, 1, 32)
    elif retained_itf:
        broad = mask == raw_protocol.RETAINED_ITF_ALL_FAMILIES
        if kind != 'ITF' or 'itf_strata' not in task or not broad and mask != 0x40000:
            raise ValueError('invalid retained ITF ordinary scope')
        expected = raw_protocol.retained_itf_request_options(1000 if broad else 500, mask, 15, int(broad), 32)
    else:
        epoch = 9 if retained_subtypes else 10 if retained_linked else raw_protocol.PROTOCOL_VERSION
        versions = (epoch, 5 if retained_subtypes else raw_protocol.OPTIONS_CONTRACT_VERSION)
        advertised = raw_protocol.supported_mask('rust', protocol_version=epoch)
        if (kind not in raw_protocol.symbology_names(advertised, protocol_version=epoch)
                or kind == 'ITF' and 'itf_strata' not in task
                or kind == 'HAN_XIN' and 'han_xin_strata' not in task
                or (options.get('protocol_version'), options.get('options_contract')) != versions):
            raise ValueError('invalid current ordinary replay family or epoch')
        if kind in _MIXED_FAMILIES and 'family_strata' not in task:
            raise ValueError('missing current ordinary replay subtype stratum')
        broad = mask == advertised
        if not broad and mask != raw_protocol.single_symbology_mask(kind):
            raise ValueError('invalid current ordinary replay scope')
        expected = _ordinary_options(kind, mask, ALL_ENABLED_BUDGET_MS if broad else BUDGET_MS,
                                     protocol_version=epoch)
    if test_support.canonical(options) != test_support.canonical(expected):
        raise ValueError('invalid ordinary replay request')
    return options


def _replay_ordinary(path, sha256, planned, *, retained_ean=False, retained_itf=False, retained_subtypes=False,
                     retained_linked=False, accept_deadline=True, allocation=None,
                     replayed=None, live=None, dispatched=None):
    if replayed is None:
        replayed = Outcomes(planned, None, None)
    execution = None if allocation is None else _owner_execution(allocation)
    serial = any(task['symbology'] == 'HAN_XIN' for task in planned)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for line in stream:
            digest.update(line)
            row = json.loads(line)
            if type(row) is not dict or test_support.canonical(row) != line:
                raise ValueError('noncanonical ordinary replay row')
            ordinal = replayed._unseen_ordinal(row)
            if serial and ordinal != len(replayed.seen):
                raise ValueError('changed serial Han Xin quality journal order')
            task = planned[ordinal]
            result, status, normalized = row['result'], row['status'], row.get('normalized_sha256')
            materialized = None
            if (replayed.memory or serial and dispatched is not None) and (status == 'not_run') != (ordinal >= dispatched):
                raise ValueError('ordinary not_run rows are not the undispatched suffix')
            if replayed.memory:
                observed = 'image_sha256' in row
                if (status == 'not_run' and observed or observed != ('normalized_sha256' in row)
                        or not observed and result is not None):
                    raise ValueError(f'invalid materialization evidence at ordinal {ordinal}')
                if live is not None:
                    materialized = live.materialized.get(ordinal)
                    if observed != (materialized is not None):
                        raise ValueError(f'changed materialization at ordinal {ordinal}')
                elif observed:
                    materialized, _, pixels = _materialize(task)
                    del pixels
                task = materialized if materialized is not None else task
                ref = task.get('grading_reference')
                if ref is not None and normalized != ref['image']['normalized_sha256']:
                    raise ValueError(f'changed ordinary replay pixels at ordinal {ordinal}')
            else:
                ref = _read_reference(task)
                if normalized is not None and normalized != ref['image']['normalized_sha256']:
                    raise ValueError(f'changed ordinary replay pixels at ordinal {ordinal}')
            replayed.check_identity(row, task)
            if replayed.memory and set(row) - {'status', 'error'} != _row(task).keys():
                raise ValueError(f'unexpected memory evidence fields at ordinal {ordinal}')
            options = _validate_replay_request(task, retained_ean=retained_ean, retained_itf=retained_itf,
                                               retained_subtypes=retained_subtypes, retained_linked=retained_linked)
            if result is None:
                if ref is not None:
                    _check_ordinary_strata(task, ref)
                error = row.get('error')
                if (status not in ('error', 'not_run') or row['grade'] is not None
                        or type(error) is not str or not error or status == 'not_run' and normalized is not None):
                    raise ValueError(f'invalid ordinary replay failure at ordinal {ordinal}')
            else:
                if (ref is None or normalized is None or type(result) is not dict
                        or test_support.canonical(result.get('request_options')) != test_support.canonical(options)):
                    raise ValueError(f'changed ordinary replay request or pixels at ordinal {ordinal}')
                if retained_itf:
                    raw_protocol.validate_retained_itf_result(result, 'scan', options, execution)
                elif retained_subtypes:
                    raw_protocol.validate_retained_subtype_result(result, 'scan', options, execution)
                elif retained_linked:
                    raw_protocol.validate_retained_linked_component_result(result, 'scan', options, execution)
                elif not retained_ean:
                    raw_protocol.validate_result(result, 'scan', options, execution)
                if retained_ean or retained_itf or retained_subtypes:
                    # Historical marks are authenticated by the original journal digest.
                    _check_ordinary_strata(task, ref)
                    if (status not in ('success', 'deadline', 'over_budget', 'geometry_mismatch',
                                       'payload_mismatch', 'no_decode', 'error')
                            or type(row['grade']) is not dict):
                        raise ValueError(f'invalid historical mark at ordinal {ordinal}')
                else:
                    expected, error, grade = _grade_ordinary(task, ref, result, budget_ms=options['budget_ms'],
                                                             accept_deadline=accept_deadline)
                    if (status != expected or row.get('error') != error
                            or test_support.canonical(row['grade']) != test_support.canonical(grade)):
                        raise ValueError(f'ordinary retained grade differs from replay at ordinal {ordinal}')
            replayed.record(row, materialized)
    if digest.hexdigest() != sha256:
        raise ValueError('ordinary replay journal hash changed')
    replayed.require_coverage()
    if replayed.memory:
        replayed.complete_dimensions(None if live is None else live.tail_dimensions)
    return replayed.summary(include_deadline_stops=accept_deadline)


def _decode(slot, task):
    session, directory = slot
    row = _row(task)
    options = task['request_options']
    memory = directory is None
    materialized = None
    try:
        if memory:
            materialized, image, data = _materialize(task)
            task = materialized
            row = _row(task)
            ref = task['grading_reference']
            width, height = image['width'], image['height']
        else:
            image, ref = test_support.prepare_input(task)
            try:
                width, height = image.size
                data = image.tobytes()
            finally:
                image.close()
        row['normalized_sha256'] = ref['image']['normalized_sha256']
        raw = None if memory else raw_protocol.manifest_entry('current', data, width, height, width, directory)
        result = session.scan(data, width, height, width, raw, budget_ms=options['budget_ms'],
                              max_regions=options['max_regions'], symbology_mask=options['enabled_mask'],
                              ean_upc_subtypes=options['ean_upc_subtypes'], supplement_policy=options['supplement_policy'],
                              itf_subtypes=options['itf_subtypes'], itf_min_length=options['itf_min_length'],
                              itf_max_length=options['itf_max_length'], qr_subtypes=options['qr_subtypes'],
                              pdf417_subtypes=options['pdf417_subtypes'], databar_subtypes=options['databar_subtypes'],
                              databar_read_linked_component=options['databar_read_linked_component'])
        test_support.canonical(result)  # Unrepresentable protocol values cannot enter the journal.
        if test_support.canonical(result.get('request_options')) != test_support.canonical(options):
            raise ValueError('ordinary request options lost or changed')
        status, error, row['grade'] = _grade_ordinary(task, ref, result, budget_ms=options['budget_ms'])
        row['result'] = result
        row.update(status=status, **({'error': error} if error else {}))
    except (Exception, KeyboardInterrupt) as error:
        row.update(status='error', error=_error(error))
    return (row, materialized) if memory else row


class Outcomes:
    """Keep scheduled denominators and compare every retained member to its ordinal."""

    def __init__(self, planned, journal, progress, *, memory=False):
        self.planned, self.journal, self.progress = planned, journal, progress
        self.memory = memory
        self.entries = {}
        self.materialized = {}
        self.normalized = {}
        self.integrity_errors = []
        self.pending_dimensions = {}
        self.tail_dimensions = {}
        self.scheduled = Counter(task['symbology'] for task in planned)
        self.by_type = {kind: Counter() for kind in self.scheduled}
        self.deadline_stops = Counter()
        self.aztec_scheduled = Counter(task['aztec_variant'] for task in planned if task['symbology'] == 'AZTEC')
        self.by_aztec_variant = {variant: Counter() for variant in ('compact', 'full')}
        self.maxicode_scheduled = Counter(task['maxicode_mode'] for task in planned
                                          if task['symbology'] == 'MAXICODE')
        self.by_maxicode_mode = {mode: Counter() for mode in _MAXICODE_MODES}
        self.databar_scheduled = Counter(_databar_pairing(task) for task in planned
                                         if task['symbology'] == 'GS1_DATABAR')
        self.by_databar_pairing = {pairing: Counter() for pairing in _databar_pairings()} if self.databar_scheduled else {}
        self.dotcode_scheduled = Counter(member for task in planned if task['symbology'] == 'DOTCODE'
                                         for member in _dotcode_members(task['dotcode_strata']))
        self.by_dotcode_stratum = {member: Counter() for member in self.dotcode_scheduled}
        self.retail_scheduled = Counter(member for task in planned if task['symbology'] == 'EAN_UPC'
                                        for member in _retail_members(task['retail_strata']))
        self.by_retail_stratum = {key: Counter() for key in _retail_keys()} if self.retail_scheduled else {}
        subtype_orders = {'ITF': raw_protocol.ITF_SUBTYPES, 'QR_CODE': raw_protocol.QR_SUBTYPES,
                          'PDF417': raw_protocol.PDF417_SUBTYPES}
        self.subtypes_scheduled = {}
        for task in planned:
            strata = task.get('family_strata', task.get('itf_strata'))
            if strata is not None:
                self.subtypes_scheduled.setdefault(task['symbology'], Counter())[strata['subtype']] += 1
        self.by_subtype = {kind: {subtype: Counter() for subtype in subtype_orders[kind]}
                           for kind in self.subtypes_scheduled}
        self.seen = set()
        self.completed = self.successes = 0

    def _unseen_ordinal(self, row):
        ordinal = row['ordinal']
        if type(ordinal) is not int or not 0 <= ordinal < len(self.planned) or ordinal in self.seen:
            raise ValueError(f'unexpected or duplicate outcome ordinal: {ordinal!r}')
        return ordinal

    def check_identity(self, row, task=None):
        ordinal = self._unseen_ordinal(row)
        if not _matches_case(row, self.planned[ordinal] if task is None else task):
            raise ValueError(f'substituted outcome identity at ordinal {ordinal}')
        return ordinal

    def record(self, row, materialized=None):
        ordinal = self.check_identity(row, materialized)
        if self.journal is not None:
            self.journal.append(row)
        self.seen.add(ordinal)
        kind, status = row['symbology'], row['status']
        integrity = None
        if materialized is not None:
            from barry_testdata import _subtype_cohort

            if self.journal is not None:
                self.materialized[ordinal] = materialized
            self.entries.setdefault(kind, {})[row['index']] = materialized['entry']
            if _subtype_cohort(materialized['contract']):
                hashes = self.normalized.setdefault(kind, set())
                normalized = row['normalized_sha256']
                if normalized in hashes:
                    integrity = f'duplicate normalized subtype-cohort image at ordinal {ordinal}'
                    self.integrity_errors.append(integrity)
                hashes.add(normalized)
        counts = self.by_type[kind]
        counts[status] += 1
        result = row['result']
        if result is not None and result.get('stop_reason') == 'deadline':
            self.deadline_stops[kind] += 1
        if kind == 'AZTEC':
            self.by_aztec_variant[row['aztec_variant']][status] += 1
        elif kind == 'MAXICODE':
            self.by_maxicode_mode[row['maxicode_mode']][status] += 1
        elif kind == 'GS1_DATABAR':
            self.by_databar_pairing[_databar_pairing(row)][status] += 1
        elif kind == 'DOTCODE':
            strata = row['dotcode_strata']
            if self.memory and 'rows' not in strata:
                self.pending_dimensions[ordinal] = status
            for member in _dotcode_members(strata):
                if self.memory and member[0] == 'dimensions':
                    self.dotcode_scheduled[member] += 1
                self.by_dotcode_stratum.setdefault(member, Counter())[status] += 1
        elif kind == 'EAN_UPC':
            for member in _retail_members(row['retail_strata']):
                self.by_retail_stratum[member][status] += 1
        elif kind in self.by_subtype:
            strata = row.get('family_strata', row.get('itf_strata'))
            self.by_subtype[kind][strata['subtype']][status] += 1
        if status != 'not_run':
            self.completed += 1
            self.successes += status == 'success'
        total = self.scheduled[kind]
        if self.progress is not None and counts.total() == total:
            successes = counts['success']
            if kind == 'EAN_UPC':
                presence = _retail_summary(self.retail_scheduled, self.by_retail_stratum)['by_supplement_presence']
                detail = ', '.join(f'{label}={item["successes"]}/{item["scheduled"]} (required={item["required"]})'
                                   for label, item in presence.items())
                passed = all(item['passed'] for item in presence.values())
            elif kind in self.by_subtype:
                strata = self._subtype_facts(kind)
                detail = ', '.join(f'{label}={item["successes"]}/{item["scheduled"]} (required={item["required"]})'
                                   for label, item in strata.items())
                passed = successes >= _required_successes(kind, total) and all(item['passed'] for item in strata.values())
            else:
                required = _required_successes(kind, total)
                detail, passed = f'required={required}', successes >= required
            self.progress.line('format', f'{kind}: {successes}/{total} ({100 * successes / total:.1f}%) '
                               f'strict, {detail}, gate={"pass" if passed else "miss"}')
        return integrity

    def complete_dimensions(self, known=None):
        """Count unresolved DotCode layouts without scenes, codecs or invented observations."""
        from barry_testdata._dotcode import scheduled

        for ordinal, status in sorted(self.pending_dimensions.items()):
            task = self.planned[ordinal]
            if known is not None:
                value = known[ordinal]
            else:
                try:
                    barcode = scheduled(task['index'], task['seeds'][0])
                    value = f'{barcode.rows}x{barcode.columns}'
                except Exception:
                    value = 'unverified'
            if value == 'unverified':
                self.integrity_errors.append(f'DotCode dimensions unverified at ordinal {ordinal}')
            self.tail_dimensions[ordinal] = value
            member = ('dimensions', value)
            self.dotcode_scheduled[member] += 1
            self.by_dotcode_stratum.setdefault(member, Counter())[status] += 1
        self.pending_dimensions.clear()

    def require_coverage(self):
        if (len(self.seen) != len(self.planned)
                or self.journal is not None and self.journal.count != len(self.planned)):
            raise ValueError('missing ordinary outcome coverage')

    def _subtype_facts(self, kind):
        counts = self.by_subtype[kind]
        return _subtype_summary(kind, counts, self.subtypes_scheduled[kind], counts)

    def summary(self, *, include_deadline_stops=True):
        result = {}
        for kind, total in self.scheduled.items():
            counts = self.by_type[kind]
            successes = counts['success']
            item = result[kind] = {'scheduled': total, 'successes': successes, 'counts_by_status': dict(counts)}
            if include_deadline_stops:
                item['deadline_stops'] = self.deadline_stops[kind]
            if kind == 'EAN_UPC':
                item.update(_retail_summary(self.retail_scheduled, self.by_retail_stratum))
                halves = item['by_supplement_presence'].values()
                item.update(required=sum(half['required'] for half in halves),
                            passed=all(half['passed'] for half in halves))
            else:
                required = _required_successes(kind, total)
                item.update(required=required, passed=successes >= required)
            if kind in self.by_subtype:
                item['by_subtype'] = self._subtype_facts(kind)
                item['passed'] &= all(stratum['passed'] for stratum in item['by_subtype'].values())
        if 'AZTEC' in result:
            result['AZTEC']['by_variant'] = {
                variant: {'scheduled': self.aztec_scheduled[variant], 'successes': counts['success'],
                          'counts_by_status': dict(counts)}
                for variant, counts in self.by_aztec_variant.items()}
        if 'MAXICODE' in result:
            result['MAXICODE']['by_mode'] = _maxicode_mode_summary(self.maxicode_scheduled, self.by_maxicode_mode)
        if 'GS1_DATABAR' in result:
            result['GS1_DATABAR']['by_shape_and_linkage'] = _databar_pairing_summary(
                self.databar_scheduled, self.by_databar_pairing)
        if 'DOTCODE' in result:
            result['DOTCODE']['by_stratum'] = _dotcode_summary(self.dotcode_scheduled, self.by_dotcode_stratum)
        return result


def _owner_execution(allocation):
    available = allocation['available_cpus']
    return {
        'available_cpus': available, 'participant_limit': allocation['resolved_participants'],
        'pool_helpers': available - 1,
    }


def _ready(session, allocation, *, raw_stdin=False):
    ready = raw_protocol.validate_ready(session.ready_info, 'scan', 'rust', raw_stdin=raw_stdin)
    raw_protocol.validate_execution(ready['execution'], _owner_execution(allocation))


def scan_ordinary(command, allocation, jobs, outcomes, stats, errors, progress):
    """Render and scan inside an owner lease; drain before releasing owners."""
    owners, scratch = [], []
    limit = min(jobs, len(outcomes.planned))
    interrupted = False

    def interrupt(*unused):
        nonlocal interrupted
        interrupted = True

    def detail():
        total = len(outcomes.planned)
        return (f'scanning {outcomes.completed}/{total} ({100 * outcomes.completed / total:.1f}%), '
                f'in_flight={len(pending)}/{limit}, strict_successes={outcomes.successes}')

    def notice_failure():
        if interrupted and 'ordinary scan interrupted' not in errors:
            errors.append('ordinary scan interrupted')
        if progress.error and not any(message.startswith('progress reporting: ') for message in errors):
            errors.append(f'progress reporting: {progress.error}')

    def collect(future):
        slot, task = pending.pop(future)
        materialized = None
        try:
            row = future.result()
            if outcomes.memory:
                row, materialized = row
        except (Exception, KeyboardInterrupt) as error:
            row = {**_row(task), 'status': 'error', 'error': _error(error)}
        if row['status'] == 'error':
            errors.append(f"ordinary ordinal {task['ordinal']}: {row['error']}")
        try:
            integrity = outcomes.record(row, materialized)
            if integrity is not None:
                errors.append(integrity)
        except (Exception, KeyboardInterrupt) as error:
            errors.append(f"journaling ordinal {task['ordinal']}: {_error(error)}")
        free.append(slot)
        progress.update(detail())

    # Do not unwind between submitting a request and tracking its future.
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGINT, interrupt)
    pending = {}
    try:
        progress.stage('owner-startup', f'initialized 0/{limit} ordinary Rust owners')
        for index in range(limit):
            notice_failure()
            if errors:
                break
            directory = None
            if not outcomes.memory:
                storage = tempfile.TemporaryDirectory(prefix='barry-current-quality-')
                scratch.append(storage)
                directory = Path(storage.name)
            transport = {'raw_stdin': True} if outcomes.memory else {}
            session = Session('rust', command, operation='scan', initialization_timeout=60, request_timeout=5,
                              **transport)
            owners.append((session, directory))
            stats['owners_initialized'] += 1
            _ready(session, allocation, raw_stdin=outcomes.memory)
            progress.update(f'initialized {index + 1}/{limit} ordinary Rust owners')
        if errors or not limit:
            return
        free = list(reversed(owners))
        progress.stage('scanning', detail())
        with ThreadPoolExecutor(max_workers=limit) as executor:
            while True:
                notice_failure()
                if not errors:
                    try:
                        while free and stats['dispatched'] < len(outcomes.planned) and not interrupted:
                            task = outcomes.planned[stats['dispatched']]
                            slot = free.pop()
                            pending[executor.submit(_decode, slot, task)] = (slot, task)
                            stats['dispatched'] += 1
                            stats['peak_outstanding'] = max(stats['peak_outstanding'], len(pending))
                            progress.update(detail())
                    except (Exception, KeyboardInterrupt) as error:
                        errors.append(f'ordinary dispatch: {_error(error)}')
                notice_failure()
                if errors and progress.phase != 'drain':
                    progress.stage('drain', detail())
                if not pending:
                    break
                try:
                    done, _ = wait(pending, timeout=.2, return_when=FIRST_COMPLETED)
                except (Exception, KeyboardInterrupt) as error:
                    errors.append(f'ordinary wait: {_error(error)}')
                    progress.stage('drain', detail())
                    # A coordinator wait failure cannot discard already admitted work.
                    done = tuple(pending)
                for future in done:
                    collect(future)
    except (Exception, KeyboardInterrupt) as error:
        errors.append(f'{progress.phase}: {_error(error)}')
    finally:
        progress.stage('owner-close', f'closing {len(owners)} ordinary Rust owners')
        for index, (session, _) in enumerate(owners, 1):
            try:
                session.close()
                stats['owners_closed'] += 1
            except (Exception, KeyboardInterrupt) as error:
                errors.append(f'close ordinary owner {index}: {_error(error)}')
        for directory in scratch:
            try:
                directory.cleanup()
            except (Exception, KeyboardInterrupt) as error:
                errors.append(f'clean ordinary scratch {directory.name}: {_error(error)}')
        notice_failure()
        if previous is not None:
            signal.signal(signal.SIGINT, previous)


def _named_operations(types):
    directed = {'QR_CODE', 'PDF417', 'GS1_DATABAR', 'DOTCODE', 'EAN_UPC', 'ITF', 'HAN_XIN'}
    return ('scan', 'decode_regions', 'find_regions') if directed.intersection(types) else ('scan',)


def _named_phase(bundle, command, run, types, errors, progress, masks_by_type, *, memory=False):
    blocked = '; '.join(errors) or None
    operations = _named_operations(types)
    count = special_call_count(bundle['cases'], operations)
    progress.stage('named-case-checking', (
        f'{count} named Unlimited calls, serial' if blocked is None else f'blocked; recording {count} named not-run outcomes'))
    projections = {} if memory else None
    live = {'live_projections': projections} if memory else {}
    summary = execute_special_cases(bundle, [{'target': 'rust', 'backend': 'rust', 'command': command}],
                                    operations=operations, blocked_reason=blocked, masks_by_type=masks_by_type,
                                    **live)
    authenticated = authenticate_special_cases(summary, output_root=run, expected_types=types,
                                               expected_calls=[('rust', op) for op in operations],
                                               masks_by_type=masks_by_type,
                                               **({'input_storage': 'memory', **live} if memory else {}))
    if not authenticated['complete']:
        errors.append('mandatory named-case phase did not complete; see special summary errors')
    return authenticated


def _print_results_table(per_type):
    if not per_type:
        print('No ordinary quality results available.', flush=True)
        return
    columns = '{:<12}  {:>7}  {:>4}  {:>14}  {:>11}  {:>5}  {:>7}'
    lines = [columns.format('Symbology', 'Success', 'Fail', 'Deadline stops', 'Over budget', 'Error', 'Not run')]

    def append_row(label, facts, *, show_denominator=False):
        counts = facts['counts_by_status']
        failures = sum(counts.get(status, 0) for status in ('no_decode', 'payload_mismatch', 'geometry_mismatch'))
        success = facts['successes']
        lines.append(columns.format(label, f'{success}/{facts["scheduled"]}' if show_denominator else success,
                                    failures, facts.get('deadline_stops', '-'), counts.get('over_budget', 0),
                                    counts.get('error', 0), counts.get('not_run', 0)))

    for kind, item in per_type.items():
        append_row(kind, item)
        for variant, facts in item.get('by_variant', {}).items():
            append_row('  ' + variant, facts)
        for mode, facts in item.get('by_mode', {}).items():
            append_row('  mode ' + mode, facts, show_denominator=True)
        for shape, pairings in item.get('by_shape_and_linkage', {}).items():
            for linkage, facts in pairings.items():
                append_row(f'  {shape}/{linkage}', facts, show_denominator=True)
        for subtype, strata in item.get('by_subtype_and_supplement_length', {}).items():
            for length, facts in strata.items():
                append_row(f'  {subtype}/{length}', facts, show_denominator=True)
        for presence, facts in item.get('by_supplement_presence', {}).items():
            append_row(f'  {presence}', facts, show_denominator=True)
        for subtype, facts in item.get('by_subtype', {}).items():
            append_row(f'  {subtype}', facts, show_denominator=True)
        for axis, strata in item.get('by_stratum', {}).items():
            if axis in ('physical_design', 'dimensions'):
                continue  # Larger tables remain in the report rather than crowding the progress output.
            for value, facts in strata.items():
                append_row(f'  {axis}/{value}', facts, show_denominator=True)
    lines.append('Deadline stops include successful results and are counted separately for each family.')
    print('\n'.join(lines), flush=True)


def _verdict(per_type, special, errors):
    complete = not errors and bool(per_type) and special is not None and special['complete']
    passed = complete and all(item['passed'] for item in per_type.values()) and special['passed']
    return complete, passed, (0 if passed else 1 if complete else 2)


def run_quality(publication, cache_root, requested_jobs, *, selected_types: tuple[str, ...],
                all_enabled: bool, python_preflight, authenticate_publication, frozen_nonretail=None,
                persistent_test_data=False, run_id=None, final_report=None):
    """Return the public exit code and notify final_report(run, report, exit_code) if owned."""
    from barry_testdata import default_count
    memory = not persistent_test_data
    if memory and (cache_root is not None or frozen_nonretail is not None):
        raise ValueError('cache and frozen inputs require --persistent-test-data')

    masks_by_type = (dict.fromkeys(selected_types, raw_protocol.supported_mask('rust')) if all_enabled
                     else {kind: raw_protocol.single_symbology_mask(kind) for kind in selected_types})
    budget_ms = ALL_ENABLED_BUDGET_MS if all_enabled else BUDGET_MS
    requests = {kind: _ordinary_options(kind, mask, budget_ms) for kind, mask in masks_by_type.items()}
    progress = Progress()
    mode = 'all-enabled' if all_enabled else 'single-format'
    progress.start(f'mode={mode} selected_types={",".join(selected_types)}')
    run = journal = outcomes = bundle = command = special = None
    manifests, errors = [], []
    stats = {'owners_initialized': 0, 'owners_closed': 0, 'peak_outstanding': 0, 'dispatched': 0}
    report = {'schema_version': 4, 'suite': 'quality',
              'policy': ALL_ENABLED_POLICY if all_enabled else POLICY, 'qualification': False,
              'scope': 'current generated quality at selected load; not isolated performance evidence or historical qualification',
              'publication': {'path': str(publication.absolute())}, 'prepared_rust': None,
              'input_fingerprint': None, 'manifests': manifests,
              'settings': {'counts_by_type': {kind: _HAN_XIN_COUNT if kind == 'HAN_XIN' else default_count(kind)
                                              for kind in selected_types},
                           'input_storage': 'memory' if memory else 'persistent',
                           'frozen_nonretail': None, 'seed': 0, 'profile': 'packaged default',
                           'budget_ms': budget_ms, 'max_regions': MAX_REGIONS,
                           'selected_types': selected_types, 'all_enabled': all_enabled,
                           'symbology_masks_by_type': masks_by_type,
                           'request_options_by_type': requests,
                           'requested_jobs': requested_jobs},
              'ordinary_execution': stats, 'errors': errors}
    try:
        run = create_test_run(RUN_ROOT, run_id)
        journal = DurableRows(run / 'outcomes.jsonl')
        try:
            allocation = prepare_consumers.execution_allocation('rust', 0)
            settings = report['settings']
            settings.update(resolve_jobs(requested_jobs, allocation['available_cpus']),
                            per_owner_allocation=allocation)
            if 'HAN_XIN' in selected_types:
                if requested_jobs is not None and requested_jobs != 1:
                    raise ValueError('Han Xin quality requires --jobs 1 (no overlapping image work)')
                settings['resolved_jobs'] = 1
            if settings['topology_warning']:
                progress.line('warning', settings['topology_warning'])
            python_preflight('quality')
            report['writer'] = generated_preflight()
            publication = publication.absolute()
            try:
                selection, current = _selection(publication, authenticate_publication)
            except (OSError, ValueError, RuntimeError, KeyError) as error:
                raise ValueError(f'cannot authenticate {publication}; select a current Rust-containing '
                                 f'publication or explicitly build tools/build.py --target rust: {error}') from error
            report['publication'] = selection
            proof = current.proofs['rust']
            commands_path = run / 'rust-commands.json'
            prepared = prepare_consumers.prepare_commands(proof, commands_path, target='rust', raw_stdin=memory,
                                                          publication=current)
            auth = prepare_consumers.authenticate_inputs(commands_path, proof, required_targets=('rust',),
                                                         raw_stdin=memory, publication=current)
            if (prepared != auth['commands'] or allocation != auth['allocation']
                    or current.products['rust']['execution_identity'] != auth['execution_identity']):
                raise ValueError('selected Rust product/command/allocation changed during preflight')
            report['prepared_rust'] = _prepared_identity(auth)
            command = prepared['evaluation_commands']['rust']

            if memory:
                progress.stage('preparing', 'authenticating ordinary schedules without rendering')
                contracts, planned = _plan_memory(settings['counts_by_type'], requests)
                report['manifests'] = _memory_manifests(contracts, {})
            else:
                cache_root = (CACHE_ROOT if cache_root is None else cache_root).resolve()
                settings['cache_root'] = str(cache_root)
                frozen_manifests = None
                if frozen_nonretail is not None:
                    settings['frozen_nonretail'], frozen_manifests = _frozen_source(frozen_nonretail, selected_types)
                manifests, planned = prepare_inputs(cache_root, selected_types, None, progress,
                                                    frozen_manifests=frozen_manifests)
                planned = [{**task, 'request_options': requests[task['symbology']]} for task in planned]
                report.update(manifests=manifests, input_fingerprint=input_fingerprint(manifests))
            outcomes = Outcomes(planned, journal, progress, memory=memory)
            progress.stage('named-case-preparation', 'authenticating independent named input scope')
            if memory:
                from generated_special_cases import prepare_special_cases_memory

                bundle = prepare_special_cases_memory(run, selected_types)
            else:
                bundle = prepare_special_cases(run, selected_types)
            scan_ordinary(command, allocation, settings['resolved_jobs'], outcomes, stats, errors, progress)
        except (Exception, KeyboardInterrupt) as error:
            errors.append(f'{progress.phase}: {_error(error)}')

        if outcomes is not None:
            if stats['dispatched'] < len(outcomes.planned):
                progress.stage('marking-not-run', f'{len(outcomes.planned) - stats["dispatched"]} unattempted ordinary inputs')
                if not errors:
                    errors.append('ordinary admissions ended before planned coverage')
                reason = errors[0]
                for task in outcomes.planned[stats['dispatched']:]:
                    try:
                        outcomes.record({**_row(task), 'status': 'not_run', 'error': reason})
                    except (Exception, KeyboardInterrupt) as error:
                        errors.append(f"journaling unattempted ordinal {task['ordinal']}: {_error(error)}")
            try:
                outcomes.require_coverage()
            except ValueError as error:
                errors.append(_error(error))
            if memory:
                outcomes.complete_dimensions()
                errors.extend(error for error in outcomes.integrity_errors if error not in errors)
                manifests = _memory_manifests(contracts, outcomes.entries)
                report.update(manifests=manifests, input_fingerprint=_completed_fingerprint(manifests))
        try:
            journal.close()
            report['outcomes'] = {'path': 'outcomes.jsonl', 'sha256': test_support.file_hash(run / 'outcomes.jsonl')}
        except (Exception, KeyboardInterrupt) as error:
            errors.append(f'closing ordinary journal: {_error(error)}')
        else:
            if outcomes is not None:
                progress.stage('ordinary-replay', 'authenticating the ordinary outcome journal')
                try:
                    if memory:
                        checked = Outcomes(outcomes.planned, None, None, memory=True)
                        replayed = _replay_ordinary(run / 'outcomes.jsonl', report['outcomes']['sha256'],
                                                    outcomes.planned, allocation=allocation, replayed=checked,
                                                    live=outcomes, dispatched=stats['dispatched'])
                        if (checked.integrity_errors != outcomes.integrity_errors
                                or _memory_manifests(contracts, checked.entries) != manifests):
                            raise ValueError('ordinary input custody differs from the replayed journal')
                    else:
                        replayed = replay_ordinary(run / 'outcomes.jsonl', report['outcomes']['sha256'],
                                                   outcomes.planned, allocation=allocation)
                    if replayed != outcomes.summary():
                        raise ValueError('ordinary totals differ from the replayed journal')
                except (Exception, KeyboardInterrupt) as error:
                    errors.append(f'replaying ordinary journal: {_error(error)}')
                finally:
                    outcomes.materialized.clear()

        if bundle is not None:
            try:
                special = _named_phase(bundle, command, run, selected_types, errors, progress, masks_by_type,
                                       memory=memory)
            except (Exception, KeyboardInterrupt) as error:
                errors.append(f'named-case checking: {_error(error)}')

        if command is not None:
            progress.stage('final-authentication', 'checking manifest, publication and prepared command identities')
            try:
                if memory and outcomes is not None:
                    for kind, (contract, fingerprint) in contracts.items():
                        if test_support.digest(_quality_contract(kind, contract['count'], contract['seed'])) != fingerprint:
                            raise ValueError(f'{kind} generator contract changed during execution')
                elif not memory:
                    for item in manifests:
                        if test_support.file_hash(Path(item['path']) / 'manifest.json') != item['manifest_sha256']:
                            raise ValueError(f"manifest changed during execution: {item['path']}")
                prior = settings['frozen_nonretail']
                if prior is not None and test_support.file_hash(prior['path']) != prior['sha256']:
                    raise ValueError('frozen nonretail source report changed during execution')
                final_selection, final = _selection(publication, authenticate_publication)
                final_auth = prepare_consumers.authenticate_inputs(commands_path, proof, required_targets=('rust',),
                                                                   raw_stdin=memory, publication=final)
                if (final_selection != selection or final.proofs['rust'] != proof
                        or _prepared_identity(final_auth) != report['prepared_rust']):
                    raise ValueError('publication or prepared Rust product/command changed during execution')
            except (Exception, KeyboardInterrupt) as error:
                errors.append(f'final authentication: {_error(error)}')
    except (Exception, KeyboardInterrupt) as error:
        errors.append(f'{progress.phase}: {_error(error)}')
    finally:
        if journal is not None and not journal.stream.closed:
            try:
                journal.close()
            except (Exception, KeyboardInterrupt) as error:
                errors.append(f'closing ordinary journal: {_error(error)}')
        try:
            progress.stage('finalizing', 'writing the local quality verdict')
            if progress.error and f'progress reporting: {progress.error}' not in errors:
                errors.append(f'progress reporting: {progress.error}')
            per_type = outcomes.summary() if outcomes is not None else {}
            try:
                _print_results_table(per_type)
            except (OSError, ValueError) as error:
                errors.append(f'writing ordinary results to stdout: {_error(error)}')
            counts = Counter()
            for item in per_type.values():
                counts.update(item['counts_by_status'])
            stats.update(scheduled=sum(item['scheduled'] for item in per_type.values()),
                         completed=outcomes.completed if outcomes is not None else 0)
            complete, passed, exit_code = _verdict(per_type, special, errors)
            report.update(per_type=per_type, counts_by_status=dict(counts), special=special,
                          complete=complete, passed=passed, exit_code=exit_code)
            report['timing'] = progress.timing_snapshot()
            result = run / 'results.json' if run is not None else None
            if result is not None:
                try:
                    atomic_json(result, report)
                except (Exception, KeyboardInterrupt) as error:
                    errors.append(f'writing {result}: {_error(error)}')
                    exit_code, result = 2, None
                    report.update(complete=False, passed=False, exit_code=exit_code)
        finally:
            progress.stop()
    location = f'report={result}' if result is not None else 'report unavailable'
    progress.line({0: 'success', 1: 'miss', 2: 'error'}[exit_code],
                  f'{errors[0]}; {location}' if errors else location)
    if progress.error and f'progress reporting: {progress.error}' not in errors:
        # Publication of the report can outlast the last successful heartbeat.
        errors.append(f'progress reporting: {progress.error}')
        exit_code = 2
        report.update(complete=False, passed=False, exit_code=exit_code)
        if result is not None:
            try:
                atomic_json(result, report)
            except (Exception, KeyboardInterrupt) as error:
                progress.line('error', f'updating {result}: {_error(error)}')
    if run is not None and final_report is not None:
        final_report(run, report, exit_code)
    return exit_code


def _report_schedule(report, *, mode):
    settings = report['settings']
    all_enabled = settings['all_enabled']
    if type(all_enabled) is not bool:
        raise ValueError('invalid quality request scope')
    budget, cap = (1000 if all_enabled else 500), 32
    if mode == 'ean-upc-raw7':
        policies = (_RETAINED_EAN_POLICIES[all_enabled],)
        types = RETAINED_EAN_TYPES if all_enabled else ('EAN_UPC',)
        mask = RETAINED_EAN_ALL if all_enabled else RETAINED_EAN_ONLY
        masks = dict.fromkeys(types, mask)
        requests = dict.fromkeys(types, retained_ean_options(budget, mask, 1, cap))
    elif mode == 'itf-raw8':
        policies = (_RETAINED_ITF_POLICIES[all_enabled],)
        types = ('ITF',)
        mask = raw_protocol.RETAINED_ITF_ALL_FAMILIES if all_enabled else 0x40000
        masks = {'ITF': mask}
        requests = {'ITF': raw_protocol.retained_itf_request_options(budget, mask, 15, int(all_enabled), cap)}
    else:
        policies = (_PREVIOUS_POLICIES[all_enabled],)
        if mode == 'current' and report.get('schema_version') == 4:
            policies += (ALL_ENABLED_POLICY if all_enabled else POLICY,)
        budget, cap = (ALL_ENABLED_BUDGET_MS if all_enabled else BUDGET_MS), MAX_REGIONS
        selected = settings['selected_types']
        if type(selected) is not list or not selected:
            raise ValueError('invalid quality report family inventory')
        epoch = 9 if mode == 'subtypes-raw9' else 10 if mode == 'linked-component-raw10' else raw_protocol.PROTOCOL_VERSION
        advertised = raw_protocol.supported_mask('rust', protocol_version=epoch)
        types = tuple(kind for kind in raw_protocol.symbology_names(advertised, protocol_version=epoch)
                      if kind in selected)
        masks = {kind: advertised if all_enabled else raw_protocol.single_symbology_mask(kind) for kind in types}
        requests = {kind: _ordinary_options(kind, mask, budget, protocol_version=epoch)
                    for kind, mask in masks.items()}
    if mode in ('current', 'linked-component-raw10', 'subtypes-raw9') and report.get('schema_version') == 4:
        from barry_testdata import default_count

        counts = {kind: _HAN_XIN_COUNT if kind == 'HAN_XIN' else default_count(kind) for kind in types}
    else:
        counts = {kind: 2000 if kind == 'EAN_UPC' else 1000 for kind in types}
    expected = {'selected_types': list(types), 'seed': 0, 'profile': 'packaged default',
                'budget_ms': budget, 'max_regions': cap, 'counts_by_type': counts,
                'symbology_masks_by_type': masks, 'request_options_by_type': requests}
    if (report['policy'] not in policies
            or any(test_support.canonical(settings.get(key)) != test_support.canonical(value)
                   for key, value in expected.items())):
        raise ValueError('quality report policy or request differs from the explicit replay scope')
    return masks, requests, counts


def _replay_report_inputs(report, requests, counts, *, mode):
    subtype_recipes = mode in ('current', 'linked-component-raw10', 'subtypes-raw9')
    frozen = {}
    if subtype_recipes:
        settings = report['settings']
        cache = _unlinked_absolute(settings['cache_root'])
        prior = settings['frozen_nonretail']
        if prior is not None:
            identity, frozen = _frozen_source(prior['path'], counts)
            if identity != prior:
                raise ValueError('frozen nonretail source report receipt changed')
    manifests = report['manifests']
    if ([item['symbology'] for item in manifests] != list(counts)
            or input_fingerprint(manifests) != report['input_fingerprint']):
        raise ValueError('changed quality report manifest inventory')
    planned = []
    for item in manifests:
        if type(item) is not dict or set(item) != {'symbology', 'path', 'contract_sha256', 'manifest_sha256'}:
            raise ValueError('invalid quality report manifest identity')
        kind = item['symbology']
        count = counts[kind]
        producer = (18 if kind == 'HAN_XIN' else 15 if kind == 'EAN_UPC'
                    else 16 if kind == 'ITF' and mode != 'ean-upc-raw7'
                    else 17 if subtype_recipes and kind in _MIXED_FAMILIES else 14)
        dataset = _unlinked_absolute(item['path'])
        if subtype_recipes:
            if kind in frozen:
                if frozen[kind] != item:
                    raise ValueError(f'{kind} manifest differs from its frozen source')
            elif dataset != cache / kind.lower() / f'count-{count}-seed-0' / item['contract_sha256']:
                raise ValueError(f'{kind} manifest differs from its declared generated cache')
        path = _unlinked_absolute(str(dataset / 'manifest.json'))
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != item['manifest_sha256']:
            raise ValueError(f'changed quality report manifest: {path}')
        manifest = json.loads(data)
        contract = manifest['contract']
        if subtype_recipes and test_support.canonical(manifest) != data:
            raise ValueError(f'noncanonical quality report manifest: {path}')
        if (manifest['schema_version'] != 1 or manifest['kind'] != 'synthetic-barcode-dataset'
                or manifest['status'] != 'complete' or manifest['contract_sha256'] != item['contract_sha256']
                or dataset.name != test_support.digest(contract) or dataset.name != item['contract_sha256']
                or dataset.parent.name != f'count-{count}-seed-0' or dataset.parent.parent.name != kind.lower()
                or type(contract['generator_version']) is not int or contract['generator_version'] != producer
                or contract['symbology'] != kind or type(contract['seed']) is not int or contract['seed'] != 0
                or type(contract['count']) is not int or contract['count'] != count or len(manifest['entries']) != count):
            raise ValueError(f'changed quality report dataset identity: {dataset}')
        if kind == 'HAN_XIN' and contract != _quality_contract(kind, count, 0):
            raise ValueError('Han Xin quality replay requires the frozen producer18/profile5 contract')
        # Hash consistency alone cannot authenticate a replacement recipe or pixel bank.
        recipe_checked = subtype_recipes and (
            report.get('schema_version') == 4 or kind in frozen or kind in (*_MIXED_FAMILIES, 'GS1_DATABAR'))
        if recipe_checked:
            if kind in frozen:
                _load_frozen_manifest(item, kind, count)
            else:
                from barry_testdata import load
                from barry_testdata._profiles import resolve_profile

                profile = _HAN_XIN_PROFILE if kind == 'HAN_XIN' else resolve_profile(None)['input']
                if (test_support.canonical(contract['generation_profile']['input'])
                        != test_support.canonical(profile)
                        or len(load(dataset)) != count or test_support.file_hash(path) != item['manifest_sha256']):
                    raise ValueError(f'quality report recipe or manifest changed: {dataset}')
        for index, entry in enumerate(manifest['entries']):
            if (type(entry['index']) is not int or entry['index'] != index
                    or entry['reference'] != f'images/{index:06d}.json'):
                raise ValueError(f'changed quality report member schedule: {dataset}, {index}')
            image = _unlinked_absolute(str(dataset / entry['image']))
            _unlinked_absolute(str(dataset / entry['reference']))
            if (image.parent != dataset / 'images' or image.stem != f'{index:06d}'
                    or not recipe_checked and test_support.file_hash(image) != entry['image_sha256']):
                raise ValueError(f'changed quality report member image: {image}')
            task = _plan_case(len(planned), dataset, entry, kind, producer, count=count)
            planned.append({**task, 'request_options': requests[kind]})
    return planned


def replay_report(path, sha256, *, mode):
    """Replay current reports or authenticate literal historical reports."""
    if mode not in ('current', 'linked-component-raw10', 'subtypes-raw9', 'itf-raw8', 'ean-upc-raw7'):
        raise ValueError('select an explicit quality replay mode')
    retained_ean = mode == 'ean-upc-raw7'
    retained_itf = mode == 'itf-raw8'
    retained_subtypes = mode == 'subtypes-raw9'
    retained_linked = mode == 'linked-component-raw10'
    path = _unlinked_absolute(str(Path(path).absolute()))
    data = path.read_bytes()
    if type(sha256) is not str or not _HEX.fullmatch(sha256) or hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError('quality report receipt hash changed')
    report = json.loads(data)
    versions = (3,) if retained_ean or retained_itf else (3, 4)
    if (type(report) is not dict or test_support.canonical(report) != data
            or type(report.get('schema_version')) is not int or report['schema_version'] not in versions
            or report.get('suite') != 'quality' or report.get('qualification') is not False
            or type(report.get('complete')) is not bool or type(report.get('passed')) is not bool
            or type(report.get('exit_code')) is not int
            or (retained_ean or retained_itf) and report.get('complete') is not True):
        raise ValueError('invalid quality report for the explicit replay mode')
    masks, requests, counts = _report_schedule(report, mode=mode)
    accept_deadline = report['policy'] in (POLICY, ALL_ENABLED_POLICY)
    if 'HAN_XIN' in counts and report['schema_version'] != 4:
        raise ValueError('Han Xin quality requires schema4 input custody')
    settings = report['settings']
    if report['schema_version'] == 4:
        storage = settings.get('input_storage')
        if storage not in ('memory', 'persistent'):
            raise ValueError('invalid quality input storage')
    else:
        if 'input_storage' in settings:
            raise ValueError('legacy quality evidence requires its original storage policy')
        storage = 'persistent'
    memory = storage == 'memory'
    if memory:
        if 'cache_root' in settings or settings['frozen_nonretail'] is not None:
            raise ValueError('memory report cannot refer to a dataset cache')
        frozen_memory = ({item['symbology']: item['contract_sha256'] for item in report['manifests']}
                         if retained_linked or retained_subtypes else None)
        contracts, planned = _plan_memory(counts, requests, historical_manifests=frozen_memory)
        _authenticate_memory_manifest_scope(contracts, report['manifests'])
    else:
        planned = _replay_report_inputs(report, requests, counts, mode=mode)
    outcome = report['outcomes']
    if outcome['path'] != 'outcomes.jsonl':
        raise ValueError('unexpected quality journal path')
    journal = _unlinked_absolute(str(path.parent / outcome['path']))
    execution = report['ordinary_execution']
    serial = 'HAN_XIN' in counts
    dispatched = execution.get('dispatched')
    if serial:
        requested = settings.get('requested_jobs')
        resolved = settings.get('resolved_jobs')
        peak = execution.get('peak_outstanding')
        if (type(peak) is not int or peak != int(bool(dispatched)) or type(resolved) is not int or resolved != 1
                or requested is not None and (type(requested) is not int or requested != 1)
                or any(type(execution.get(key)) is not int or not 0 <= execution[key] <= 1
                       for key in ('owners_initialized', 'owners_closed'))
                or dispatched and execution['owners_initialized'] != 1):
            raise ValueError('Han Xin quality replay requires serial image admission')
    if memory or serial:
        if type(dispatched) is not int or not 0 <= dispatched <= len(planned):
            raise ValueError('invalid ordinary admission count')
    if memory:
        checked = Outcomes(planned, None, None, memory=True)
        facts = _replay_ordinary(journal, outcome['sha256'], planned,
                                 allocation=settings.get('per_owner_allocation'), retained_subtypes=retained_subtypes,
                                 retained_linked=retained_linked, accept_deadline=accept_deadline,
                                 replayed=checked, dispatched=dispatched)
        manifests = _memory_manifests(contracts, checked.entries)
        if frozen_memory is not None:
            # A retained receipt authenticates old source stamps, not the current
            # contract bytes. Each observed member above was still regenerated
            # and graded against its frozen identity and exact request.
            for item, declared in zip(manifests, report['manifests'], strict=True):
                contract, fingerprint = contracts[item['symbology']]
                if item['manifest_sha256'] is not None and test_support.digest(contract) != fingerprint:
                    if declared['manifest_sha256'] is None:
                        raise ValueError('missing completed historical memory manifest fingerprint')
                    item['manifest_sha256'] = declared['manifest_sha256']
        if (test_support.canonical(manifests) != test_support.canonical(report['manifests'])
                or _completed_fingerprint(manifests) != report['input_fingerprint']
                or any(error not in report['errors'] for error in checked.integrity_errors)):
            raise ValueError('memory input custody differs from the replayed journal')
    else:
        facts = _replay_ordinary(journal, outcome['sha256'], planned, retained_ean=retained_ean,
                                 retained_itf=retained_itf, retained_subtypes=retained_subtypes,
                                 retained_linked=retained_linked, accept_deadline=accept_deadline,
                                 allocation=settings.get('per_owner_allocation'), dispatched=dispatched)
    statuses = Counter()
    for tally in facts.values():
        statuses.update(tally['counts_by_status'])
    if memory and (statuses['error'] or statuses['not_run']) and not report['errors']:
        raise ValueError('interrupted ordinary replay is missing infrastructure errors')
    attempted = len(planned) - statuses['not_run']
    if (test_support.canonical(facts) != test_support.canonical(report['per_type'])
            or test_support.canonical(statuses) != test_support.canonical(report['counts_by_status'])
            or any(type(execution.get(key)) is not int or execution[key] < 0 for key in
                   ('scheduled', 'completed', 'dispatched', 'owners_initialized', 'owners_closed'))
            or execution['scheduled'] != len(planned)
            or execution['completed'] != attempted or execution['dispatched'] != attempted
            or report['complete'] and (execution['owners_initialized'] != execution['owners_closed']
                                       or attempted != len(planned))):
        raise ValueError('quality report totals differ from the replayed ordinary journal')
    operations = _named_operations(counts)
    special = authenticate_special_cases(
        report['special'], output_root=path.parent, expected_types=list(counts),
        expected_calls=[('rust', op) for op in operations],
        masks_by_type=masks, retained_ean=retained_ean, retained_itf=retained_itf,
        retained_subtypes=retained_subtypes, retained_linked=retained_linked, input_storage=storage)
    verdict = _verdict(facts, special, report['errors'])
    if verdict != (report['complete'], report['passed'], report['exit_code']):
        raise ValueError('quality report verdict differs from replay')
    return {'path': str(path), 'mode': mode, 'report_sha256': sha256, 'outcomes_sha256': outcome['sha256'],
            'publication_sha256': report['publication']['sha256'], 'input_fingerprint': report['input_fingerprint'],
            'ordinary_execution': execution, 'per_type': facts, 'special': special,
            'complete': verdict[0], 'passed': verdict[1], 'exit_code': verdict[2]}


if __name__ == '__main__':
    from argparse import ArgumentParser

    parser = ArgumentParser(description='Independently replay a frozen quality report without launching a consumer.')
    parser.add_argument('--replay', type=Path, required=True)
    parser.add_argument('--mode', choices=('current', 'linked-component-raw10', 'subtypes-raw9',
                                           'itf-raw8', 'ean-upc-raw7'), required=True)
    parser.add_argument('--sha256', required=True, help='expected receipt hash of results.json')
    args = parser.parse_args()
    print(json.dumps(replay_report(args.replay, args.sha256, mode=args.mode), sort_keys=True))
