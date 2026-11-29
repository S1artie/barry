# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Generated diagnostic timings followed by untimed mandatory named regressions."""
from __future__ import annotations
import argparse
import importlib.util
import hashlib
import json
import math
from pathlib import Path
import platform
import tempfile

ROOT = Path(__file__).resolve().parents[1]


from barry.images import timing_canvas
from barry import _decoding_options
from consumer_receipts import deployment_receipts
from consumers import Session
from raw_protocol import manifest_entry
from generated_special_cases import execute_special_cases, prepare_special_cases, select_types


def fixture_module():
    spec = importlib.util.spec_from_file_location('fixtures', ROOT / 'tests/fixtures.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stats(rows, field='elapsed_ms'):
    values = [r[field] for r in rows]
    return {'samples': len(values), 'median_ms': nearest_rank(values, .5),
            'p95_ms': nearest_rank(values, .95)}


def nearest_rank(values, percentile):
    if not values:
        raise ValueError("empty timing set")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * percentile) - 1)]


def generated_images():
    fixtures = fixture_module()
    yield 'synthetic-multi', 'multi', fixtures.multiple()[0]
    yield from ((name, 'negative', image) for name, image in fixtures.negatives().items())


def measure_prepared(prepared, receipts, *, settings, provenance, special_cases=None):
    report = {
        'protocol': 'rust-first-preloaded-diagnostic-v1',
        'qualification': False,
        'hardware': platform.platform(), 'machine': platform.machine(),
        'processor': platform.processor(), 'image_count': len(prepared),
        'dimensions': [1280, 720], 'passes': 5, 'targets': {},
        'settings': {'budget_ms': settings["budget_ms"], 'max_regions': settings["max_regions"],
                     'image_limit': settings.get("image_limit"), 'warmup_passes': 0,
                     'image_warmups': 0, 'jit_warmups': 0,
                     'initialization_timeout_seconds': 60,
                     'request_timeout_seconds': None},
        'historical_comparison': {'median_ms': 100, 'p95_ms': 250,
                                  'requires_complete': True,
                                  'qualification': False},
        'manifest': provenance.get('manifest'),
        'manifest_sha256': provenance.get('manifest_sha256'),
        'normalizer': provenance.get('normalizer', 'independent generated grayscale fixtures'),
        'files': provenance['files'],
        'inputs': [{'name': name, 'stratum': stratum,
                    'sha256': hashlib.sha256(data).hexdigest()}
                   for name, stratum, data, _ in prepared],
    }
    if special_cases is not None:
        report['special_cases_inputs'] = special_cases
    failed = False
    for target, receipt in receipts.items():
        identity = {'target': target, **receipt}
        samples, errors = [], []
        session = None
        try:
            session = Session(target, receipt['command'], initialization_timeout=60,
                              request_timeout=None)
            for measured in range(5):
                for name, stratum, data, entry in prepared:
                    row = {'name': name, 'stratum': stratum, 'pass': measured,
                           'input_sha256': hashlib.sha256(data).hexdigest()}
                    try:
                        response = session.scan(
                            data, 1280, 720, 1280, entry,
                            budget_ms=None if settings["budget_ms"] == 0 else settings["budget_ms"],
                            max_regions=settings["max_regions"])
                        row.update(response)
                        row['texts'] = [r['text'] for r in response['barcodes']]
                        for field in ('elapsed_ms', 'outer_elapsed_ms', 'localization_ms'):
                            if field not in response:
                                raise ValueError(f'consumer omitted {field}')
                            value = response[field]
                            if (isinstance(value, bool) or not isinstance(value, (int, float))
                                    or not math.isfinite(value) or value < 0):
                                raise ValueError(f'consumer returned invalid {field}')
                        if type(response.get('complete')) is not bool:
                            raise ValueError('consumer omitted boolean complete')
                    except Exception as exc:
                        row['error'] = f'{type(exc).__name__}: {exc}'
                        samples.append(row)
                        raise
                    samples.append(row)
                print(f'{target} measured {measured + 1}/5', flush=True)
        except Exception as exc:
            errors.append({'phase': 'initialize' if session is None else 'measure',
                           'error': f'{type(exc).__name__}: {exc}'})
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception as exc:
                    errors.append({'phase': 'close', 'error': f'{type(exc).__name__}: {exc}'})
        # Retain the scheduled denominator after a fatal owner failure; never restart.
        recorded = {(r['pass'], r['name'], r['stratum']) for r in samples}
        for measured in range(5):
            for name, stratum, data, _ in prepared:
                if (measured, name, stratum) not in recorded:
                    samples.append({'name': name, 'stratum': stratum, 'pass': measured,
                                    'input_sha256': hashlib.sha256(data).hexdigest(),
                                    'error': 'not run after owner failure'})
        valid = [r for r in samples if 'error' not in r]
        summary = stats(valid) if valid else None
        if summary is not None:
            summary.update(warmup_passes=0, outer_call=stats(valid, 'outer_elapsed_ms'),
                           localization=stats(valid, 'localization_ms'),
                           partial_samples=sum(not r['complete'] for r in valid))
            summary['meets_target'] = (not errors and len(valid) == len(prepared) * 5
                                       and summary['median_ms'] <= 100
                                       and summary['p95_ms'] <= 250
                                       and summary['partial_samples'] == 0)
        fingerprint = hashlib.sha256(json.dumps(
            {'identity': identity, 'settings': report['settings'], 'files': report['files'],
             'manifest_sha256': report['manifest_sha256'], 'normalizer': report['normalizer'],
             'inputs': report['inputs'],
             **({'special_cases_inputs': special_cases} if special_cases is not None else {})},
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        report['targets'][target] = {
            'fingerprint': fingerprint, 'identity': identity, 'summary': summary,
            'errors': errors, 'samples': samples,
            'strata': {s: {field: stats([r for r in valid if r['stratum'] == s], field)
                           for field in ('elapsed_ms', 'outer_elapsed_ms', 'localization_ms')}
                       for s in sorted({row[1] for row in prepared})
                       if any(r['stratum'] == s for r in valid)},
        }
        failed = failed or bool(errors) or summary is None or not summary['meets_target']
    if special_cases is not None:
        # Correctness is deliberately separate: all targets' timing passes and
        # owners have finished before any mandatory special-case image is read.
        ordinary_errors = [error for target in report['targets'].values() for error in target['errors']]
        try:
            report['special_cases'] = execute_special_cases(
                special_cases,
                [{'target': target, 'backend': target, 'command': receipt['command']}
                 for target, receipt in receipts.items()],
                operations=('scan',),
                blocked_reason=json.dumps(ordinary_errors, sort_keys=True) if ordinary_errors else None)
            failed = failed or not report['special_cases']['complete'] or not report['special_cases']['passed']
        except Exception as exc:
            # Keep completed timing evidence when special input authentication
            # fails instead of losing the report to a late exception.
            report['special_cases_error'] = f'{type(exc).__name__}: {exc}'
            failed = True
    return report, failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--targets', default='rust',
                        help='comma-separated rust, java, wasm, wasm-threads, c, c-static, c-shared')
    parser.add_argument('--build-proof', action='append', default=[], metavar='TARGET=PATH')
    parser.add_argument('--consumer-commands', action='append', default=[], metavar='TARGET=PATH')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/benchmark-results.json')
    parser.add_argument('--budget-ms', type=int, default=100,
                        help='diagnostic timeout: 1..1000 ms, 0 unlimited (default: explicit 100)')
    parser.add_argument('--max-regions', type=int, default=32)
    args = parser.parse_args()
    try:
        _decoding_options(None if args.budget_ms == 0 else args.budget_ms, args.max_regions)
        receipts = deployment_receipts(args.targets.split(','), args.build_proof,
                                       args.consumer_commands)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive reservation precedes pixel preparation and all owner construction.
    with output.open('x', encoding='utf-8') as destination:
        special_cases = prepare_special_cases(Path(str(output) + '.inputs'), select_types())
        with tempfile.TemporaryDirectory(prefix='barry-benchmark-raw-') as directory:
            prepared=[]
            for index,(name,stratum,image) in enumerate(generated_images()):
                data=image.tobytes()
                entry=manifest_entry(f'timing-{index}',data,1280,720,1280,Path(directory))
                prepared.append((name,stratum,data,entry))
            report, failed = measure_prepared(prepared, receipts,
                settings={'budget_ms':args.budget_ms,'max_regions':args.max_regions},
                provenance={'files':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
                    ('tools/generated_benchmark.py','tools/consumer_receipts.py','tools/consumers.py',
                     'tests/fixtures.py','tools/generated_special_cases.py',
                     'tests/barry_testdata/special_cases.py')}},
                special_cases=special_cases)
        json.dump(report, destination, indent=2, allow_nan=False)
        destination.write('\n')
    print(json.dumps({t: v['summary'] for t, v in report['targets'].items()}, indent=2))
    if failed:
        raise SystemExit(1)

if __name__=='__main__':main()
