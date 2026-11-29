# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Immutable generated development selection/subset diagnostics, never qualification."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time
ROOT=Path(__file__).resolve().parents[1]

TARGETS = ("rust", "java", "wasm", "wasm-threads")
TYPES = ("EAN_13", "EAN_8", "UPC_A", "UPC_E", "CODE_128", "CODE_39",
         "CODE_93", "ITF", "ITF_14", "QR_CODE", "DATA_MATRIX")
SELECTION_KIND = "platform-development-selection"
SELECTION_ALGORITHM = "sha256-image-id-v1/category-and-dm-shape/exact-tenth"
def _now():
    return datetime.now(timezone.utc).isoformat()

def _canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("utf-8")

def _publish(path, value):
    """Exclusive publication: no replace/overwrite of any diagnostic evidence."""
    with Path(path).open("xb") as stream:
        stream.write(_canonical(value))
        stream.flush()
        os.fsync(stream.fileno())

def _hash(path, algorithm="sha256"):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()

def _read(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)

def _cleanup(worker, ready_at, owner):
    ready = ready_at.get(owner)
    return {"owner": owner, "pid": worker.process.pid, "ready": worker.ready,
            "initialization_started": worker.initialization_started,
            "ready_monotonic": ready,
            "initialization_seconds": ready - worker.initialization_started if ready is not None else None,
            "shutdown_acknowledged": worker.shutdown_acknowledged,
            "shutdown_error": worker.shutdown_error, "exitcode": worker.process.exitcode,
            "reaped": not worker.process.is_alive()}

def _clean(cleanup, count):
    from generated_decoding_quality import _clock, INITIALIZATION_TIMEOUT
    return (len(cleanup) == count
            and len({row["pid"] for row in cleanup}) == count
            and all(type(row["pid"]) is int and row["pid"] > 0
                    and row["ready"] is True and row["shutdown_acknowledged"] is True
                    and row["shutdown_error"] is None and row["reaped"] is True
                    and type(row["exitcode"]) is int and row["exitcode"] == 0
                    and _clock(row["initialization_seconds"])
                    and row["initialization_seconds"] <= INITIALIZATION_TIMEOUT
                    for row in cleanup))

def _unhealthy(worker, record):
    return (worker.closed or bool(record.get("error"))
            or record.get("error_kind") in ("input", "image", "scan", "worker", "protocol", "timeout", "validation"))

def _case_identity(case):
    # Selection/ranking does not inspect expected payloads or recognition output.
    names = ("symbology", "index", "image_id", "dataset", "entry", "category",
             "width", "height", "normalized_sha256", "source_sha512", "strata")
    return {name: case[name] for name in names}

def _selection(cache_root):
    from generated_decoding_quality import (
        LINEAR_CONTRACTS, QR_CONTRACT_SHA256, DM_CONTRACT_SHA256,
        _cases, _input_metadata)
    cache_root = Path(cache_root).absolute()
    cases, datasets = [], {}
    # Only these exact existing directories are legal. In particular do not call
    # ensure_dataset is read-only; historical inputs are always explicit.
    for kind in TYPES:
        count = 1000 if kind in ("QR_CODE", "DATA_MATRIX") else 200
        contract = (QR_CONTRACT_SHA256 if kind == "QR_CODE" else
                    DM_CONTRACT_SHA256 if kind == "DATA_MATRIX" else LINEAR_CONTRACTS[kind])
        dataset = cache_root / kind.lower() / f"count-{count}-seed-0" / contract
        loaded = _cases(dataset, kind, count)  # existing complete authentication
        datasets[kind] = {"path": str(dataset), "count": count,
                          "contract_sha256": contract,
                          "manifest_sha256": _hash(dataset / "manifest.json")}
        cases.extend(loaded)
    before = _input_metadata(datasets)
    groups = defaultdict(list)
    for case in cases:
        key = (case["symbology"], case["category"],
               case["strata"]["dm_shape"] if case["symbology"] == "DATA_MATRIX" else "")
        groups[key].append(case)
    selected, strata = [], []
    for key, members in sorted(groups.items()):
        if len(members) % 10:
            raise ValueError(f"stratum cannot supply an exact 10% quota: {key}: {len(members)}")
        quota = len(members) // 10
        if not quota:
            raise ValueError(f"empty selection quota: {key}")
        ranked = sorted(members, key=lambda case: (
            hashlib.sha256(case["image_id"].encode("utf-8")).hexdigest(), case["image_id"]))
        selected.extend(ranked[:quota])
        strata.append({"symbology": key[0], "category": key[1], "dm_shape": key[2] or None,
                       "population": len(members), "selected": quota})
    selected.sort(key=lambda case: (TYPES.index(case["symbology"]), case["index"]))
    counts = Counter(case["symbology"] for case in selected)
    if counts != {kind: 100 if kind in ("QR_CODE", "DATA_MATRIX") else 20 for kind in TYPES}:
        raise ValueError("stratified selection does not contain exactly 380 required cases")
    after = _input_metadata(datasets)
    if before != after:
        raise ValueError("corpus bytes/size/mtime changed during selection")
    manifest = {"schema_version": 1, "kind": SELECTION_KIND,
                "algorithm": SELECTION_ALGORITHM, "fraction": "1/10", "seed": 0,
                "qualification_eligible": False, "datasets": datasets,
                "strata": strata, "scheduled": len(selected),
                "cases": [_case_identity(case) for case in selected],
                "input_metadata": before}
    return manifest, selected

def select(args):
    destination = args.selection_manifest.absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    manifest, _ = _selection(args.cache_root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _publish(destination, manifest)
    return {"selection_manifest": str(destination), "sha256": _hash(destination),
            "scheduled": manifest["scheduled"], "exit_code": 0}

def _load_selection(path):
    manifest = _read(path)
    if (manifest.get("kind") != SELECTION_KIND or manifest.get("schema_version") != 1
            or set(manifest.get("datasets", {})) != set(TYPES)):
        raise ValueError("not a complete development selection manifest")
    # Recover the root only to locate the exact frozen cohorts; then reconstruct
    # every quota, rank, identity and metadata fact, not merely a caller hash.
    root = Path(manifest["datasets"][TYPES[0]]["path"]).parents[2]
    expected, cases = _selection(root)
    if manifest != expected:
        raise ValueError("selection manifest differs from deterministic authenticated selection")
    return manifest, cases

def _authentication(args):
    from decoding_qualification import authentication, file_metadata
    auth = authentication(args.build_proof, args.consumer_commands, backend=args.target)
    extra = [Path(__file__).resolve(), args.build_proof.absolute(), args.consumer_commands.absolute()]
    if args.mode == "subset":
        extra.append(args.selection_manifest.absolute())
    return {"deployment": auth,
            "diagnostic_files": file_metadata({str(path): {"sha256": _hash(path)} for path in extra})}

def _subset(cases, auth, target, durable):
    from isolated_worker import IsolatedWorker
    from generated_decoding_quality import (
        _quality_session, _scan_case, _outcome, INITIALIZATION_TIMEOUT, WORKERS)
    workers, ready_at, pending, rows, errors = [], {}, {}, [], []
    fatal, peak = False, 0
    executor = ThreadPoolExecutor(max_workers=WORKERS)

    def record(owner, case, observation):
        row = {**_outcome(case, observation), "owner": owner,
               "observation": observation, "qualification_eligible": False}
        rows.append(row)
        durable.append(row)
        return row

    def await_ready(owner, worker):
        worker.wait_ready(INITIALIZATION_TIMEOUT)
        ready_at[owner] = time.monotonic()

    try:
        factory = partial(_quality_session, commands=auth["deployment"]["commands"])
        for owner in range(WORKERS):
            workers.append(IsolatedWorker(target, ROOT, factory=factory, require_shutdown_ack=True))
        readiness = [executor.submit(await_ready, owner, worker)
                     for owner, worker in enumerate(workers)]
        for future in readiness:
            future.result()
        queue = iter(cases)
        for owner, worker in enumerate(workers):
            case = next(queue, None)
            if case is not None:
                pending[executor.submit(_scan_case, worker, case)] = (owner, case)
        peak = len(pending)
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            available = []
            for future in done:
                owner, case = pending.pop(future)
                observation = future.result()
                row = record(owner, case, observation)
                if _unhealthy(workers[owner], observation) or row.get("protocol_error"):
                    fatal = True
                    errors.append(f"{case['image_id']}: {row.get('error') or 'unhealthy owner'}")
                available.append(owner)
            if fatal:
                break  # drain the other already admitted request in finally
            for owner in sorted(available):
                case = next(queue, None)
                if case is not None:
                    pending[executor.submit(_scan_case, workers[owner], case)] = (owner, case)
            peak = max(peak, len(pending))
    except BaseException as exc:
        fatal = True
        errors.append(f"{type(exc).__name__}: {exc}"[:4096])
    finally:
        # There is no replacement, retry, or newly admitted work after failure.
        for future, (owner, case) in list(pending.items()):
            try:
                observation = future.result()
                row = record(owner, case, observation)
                fatal |= _unhealthy(workers[owner], observation) or bool(row.get("protocol_error"))
            except BaseException as exc:
                fatal = True
                record(owner, case, {"error": str(exc)[:4096], "error_kind": "worker"})
        for worker in workers:
            try:
                worker.close(force=fatal)
            except BaseException as exc:
                fatal = True
                errors.append("cleanup: " + str(exc)[:4096])
        executor.shutdown(wait=True, cancel_futures=False)
        seen = {(row["symbology"], row["index"]) for row in rows}
        for case in cases:
            if (case["symbology"], case["index"]) not in seen:
                row = {**case, "status": "not_run", "success": False,
                       "error": "execution incomplete; no replacement or retry",
                       "qualification_eligible": False}
                rows.append(row)
                durable.append(row)
    cleanup = [_cleanup(worker, ready_at, owner) for owner, worker in enumerate(workers)]
    return rows, cleanup, errors, fatal, peak

def _subset_summary(rows):
    from generated_decoding_quality import _distribution, _strata_summary
    result = {}
    for kind in TYPES:
        selected = [row for row in rows if row["symbology"] == kind]
        successes = sum(row.get("success") is True for row in selected)
        result[kind] = {"scheduled": len(selected), "completed": sum(row["status"] != "not_run" for row in selected),
                        "strict_successes": successes,
                        "strict_success_rate": successes / len(selected) if selected else None,
                        "statuses": dict(Counter(row["status"] for row in selected)),
                        "api_clock_ms": _distribution(selected, "elapsed_ms"),
                        "outer_clock_ms": _distribution(selected, "outer_elapsed_ms"),
                        "localization_clock_ms": _distribution(selected, "localization_ms"),
                        "strata": _strata_summary(selected)}
    return result

def run(args):
    from generated_evidence import DurableRows
    from decoding_qualification import snapshot
    from generated_decoding_quality import policy_identity, _input_metadata, _authenticated_manifest
    selection, cases = _load_selection(args.selection_manifest)
    output = args.output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir()
    started = time.monotonic()
    identity = {'schema_version': 1, 'kind': 'platform-development-subset', 'qualification_eligible': False, 'target': args.target, 'started_at': _now(), 'budget_ms': 500, 'max_regions': 32, 'owners': 2, 'calls_per_fresh_owner': None, 'initialization_timeout_seconds': 60, 'transport_watchdog_seconds': 5, 'warmup_calls': 0, 'retries': 0, 'output_dir': str(output), 'strict_grading_policy': policy_identity(), 'argv': sys.argv[1:]}
    _publish(output / 'invocation.json', identity)
    before = after = inputs = inputs_after = None
    rows, cleanup, errors, fatal, peak = ([], [], [], True, 0)
    try:
        before = _authentication(args)
        _publish(output / 'authentication-before.json', before)
        identity['source_snapshot'] = snapshot(output / 'source-snapshot.json', before['deployment'])
        inputs = {'selection_manifest': str(args.selection_manifest.absolute()), 'selection_sha256': _hash(args.selection_manifest), 'datasets': selection['datasets'], 'input_metadata': selection['input_metadata']}
        _publish(output / 'inputs-before.json', inputs)
        with DurableRows(output / 'outcomes.jsonl') as durable:
            rows, cleanup, errors, fatal, peak = _subset(cases, before, args.target, durable)
    except BaseException as exc:
        fatal = True
        errors.append(f'{type(exc).__name__}: {exc}'[:4096])
    stable = False
    try:
        if before is not None:
            after = _authentication(args)
            _publish(output / 'authentication-after.json', after)
            if inputs is not None:
                for kind, facts in selection['datasets'].items():
                    _authenticated_manifest(Path(facts['path']), kind, facts['count'])
                inputs_after = {**inputs, 'selection_sha256': _hash(args.selection_manifest), 'input_metadata': _input_metadata(selection['datasets'])}
                _publish(output / 'inputs-after.json', inputs_after)
                stable = before == after and inputs == inputs_after
            if not stable:
                errors.append('execution/input identity changed or could not be fully authenticated')
    except BaseException as exc:
        errors.append('final authentication: ' + str(exc)[:4096])
    scheduled = 380
    completed = sum((row['status'] != 'not_run' for row in rows))
    owner_count = 2
    complete = not fatal and (not errors) and stable and _clean(cleanup, owner_count) and (len(rows) == scheduled) and (completed == scheduled)
    if not _clean(cleanup, owner_count):
        errors.append('required owner readiness/acknowledged exit-0 reaping contract not satisfied')
    summary = {**identity, 'finished_at': _now(), 'run_wall_seconds': time.monotonic() - started, 'complete': complete, 'exit_code': 0 if complete else 2, 'scheduled': scheduled, 'completed': completed, 'statuses': dict(Counter((row['status'] for row in rows))), 'identity_stable': stable, 'process_cleanup': cleanup, 'peak_outstanding_calls': peak, 'errors': errors, 'authentication_before': before, 'authentication_after': after, 'inputs_before': inputs, 'inputs_after': inputs_after, 'outcomes_sha256': _hash(output / 'outcomes.jsonl') if (output / 'outcomes.jsonl').is_file() else None}
    summary['per_type'] = _subset_summary(rows)
    _publish(output / 'summary.json', summary)
    return summary

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='mode',required=True)
    selection=commands.add_parser('select')
    selection.add_argument('--selection-manifest',type=Path,required=True)
    selection.add_argument('--cache-root',type=Path,required=True)
    subset=commands.add_parser('subset')
    subset.add_argument('--target',choices=TARGETS,required=True)
    subset.add_argument('--build-proof',type=Path,required=True)
    subset.add_argument('--consumer-commands',type=Path,required=True)
    subset.add_argument('--output',type=Path,required=True)
    subset.add_argument('--selection-manifest',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        from isolated_worker import cancellation_signals
        with cancellation_signals():
            summary=select(args) if args.mode=='select' else run(args)
        print(json.dumps({key:summary[key] for key in ('exit_code','output_dir','selection_manifest','sha256','scheduled') if key in summary},sort_keys=True))
        return summary['exit_code']
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
        parser.exit(2,f'generated development diagnostic: {exc}\n')

if __name__=='__main__':raise SystemExit(main())
