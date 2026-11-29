# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Target-scoped Rust qualification plumbing; never builds or infers."""
from __future__ import annotations

from collections import Counter

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
MODES = ("rust", "java", "wasm", "wasm-threads")
EXECUTABLE_MODES = MODES


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def file_metadata(expected, *, root=None):
    """Fresh byte/size/mtime authentication without changing prepared inventories."""
    result = {}
    for name, facts in sorted(expected.items()):
        path = Path(name)
        path = path if path.is_absolute() else (ROOT if root is None else Path(root)) / path
        before = path.stat()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = path.stat()
        if ((before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or digest != facts["sha256"]
                or ("bytes" in facts and after.st_size != facts["bytes"])):
            raise ValueError("source/artifact/input drift during metadata authentication: " + name)
        result[name] = {"sha256": digest, "bytes": after.st_size, "mtime_ns": after.st_mtime_ns}
    return result


def authentication(build_proof=None, consumer_commands=None, *, backend="rust",
                   qualification_policy="rust-first-localized-v1", fixed_inputs=None,
                   root=None, preparation_authenticator=None, data_root=None, source_root=None):
    """Authenticate exactly one prepared deployment, including source membership."""
    if backend not in MODES:
        raise ValueError("unknown qualification backend")
    from generated_decoding_quality import policy_identity, PDF417_POLICY, PDF417_CORE_POLICY, fixed_input_identity
    policy = policy_identity(qualification_policy)
    frozen = None
    if qualification_policy in (PDF417_POLICY, PDF417_CORE_POLICY):
        if backend != "rust" or fixed_inputs is None:
            raise ValueError("PDF417 qualification requires Rust and authenticated fixed inputs")
        frozen, _ = fixed_input_identity(fixed_inputs, data_root=data_root, source_root=source_root)
    elif fixed_inputs is not None:
        raise ValueError("fixed inputs require the PDF417 qualification policy")
    if build_proof is None or consumer_commands is None:
        raise ValueError("qualification requires --build-proof and --consumer-commands")
    from prepare_consumers import authenticate_inputs
    from qualification_runtime import package_runtime_identity
    authenticator = authenticate_inputs if preparation_authenticator is None else preparation_authenticator
    auth = authenticator(Path(consumer_commands), Path(build_proof), required_targets=(backend,))
    sources = auth["sources"]
    result = {"sources": sources, "python": platform.python_version(),
              "executable": sys.executable, "packages": package_runtime_identity(),
              "target_scope": backend, "qualification_policy": policy,
              "source_cohort_id": canonical_hash({"sources": sources, "qualification_policy": policy}),
              "build_proof": auth["build_proof"], "consumer_commands": auth["consumer_commands"],
              "proof": auth["proof"], "artifacts": auth["artifacts"], "assets": auth["assets"],
              "execution_identity": auth["execution_identity"],
              "runtime": auth["runtime"],
              "commands": auth["commands"]["evaluation_commands"]}
    if "allocation" in auth:
        result["allocation"] = auth["allocation"]
    if frozen is not None:
        result["fixed_inputs"] = frozen
        result["source_cohort_id"] = canonical_hash({
            "sources": sources, "qualification_policy": policy, "fixed_inputs": frozen})
    with Path(sys.executable).resolve().open("rb") as stream:
        result["executable_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    if backend == "java":
        result["java_runtime"] = auth["commands"]["java_runtime"]
        result["java_flags"] = list(auth["runtime"]["flags"])
    runtime_files = {name: facts for package in result["packages"].values()
                     for name, facts in package["files"].items()}
    result["file_metadata"] = file_metadata({**sources, **auth["artifacts"], **runtime_files}, root=root)
    result["cohort_id"] = canonical_hash(result)
    return result


def snapshot(path, auth, *, root=None, hash_only=()):
    from generated_evidence import freeze_sources
    pointer = freeze_sources(path, auth["sources"], root=ROOT if root is None else root,
                             hash_only=hash_only)
    if "fixed_inputs" in auth:
        pointer["fixed_inputs"] = auth["fixed_inputs"]
    return pointer


def authenticate_generated_report(path, auth, *, not_after=None, require_pass=True,
                                  retained_baseline=False, root=None, data_root=None, source_root=None):
    """Authenticate/regrade one final generated gate, retaining failed measurements.

    Default callers require qualification. The final all-target auditor explicitly
    permits complete red quality reports, never incomplete/lifecycle-invalid runs.
    Expected labels/polygons come from authenticated corpus members, not row claims.
    """
    if type(require_pass) is not bool:
        raise ValueError("require_pass must be a built-in bool")
    if type(retained_baseline) is not bool:
        raise ValueError("retained_baseline must be a built-in bool")
    import generated_decoding_quality as quality
    from test_support import read_json, file_hash
    policy = quality.policy_identity(auth.get("qualification_policy", {}).get("name"))
    if auth.get("target_scope") not in MODES or auth.get("qualification_policy") != policy:
        raise ValueError("generated replay requires the current target/policy authentication")
    new_policy = policy["name"] in (quality.PDF417_POLICY, quality.PDF417_CORE_POLICY)
    core_policy = policy["name"] == quality.PDF417_CORE_POLICY
    if retained_baseline and (not new_policy or auth["target_scope"] != "rust"):
        raise ValueError("retained baseline replay is only available to the Rust PDF417 audit")
    special_required = "tools/generated_special_cases.py" in auth.get("sources", {})
    if not special_required and not retained_baseline:
        raise ValueError("random-only replay requires authenticated retained-baseline sources")
    if new_policy:
        if auth["target_scope"] != "rust" or "fixed_inputs" not in auth:
            raise ValueError("new policy requires Rust fixed input authentication")
        frozen, _ = quality.fixed_input_identity(auth["fixed_inputs"]["path"],
                                               data_root=data_root, source_root=source_root)
        if frozen != auth["fixed_inputs"]:
            raise ValueError("fixed input authentication changed")
    path = Path(path)
    report = read_json(path)
    selected = tuple(report.get("selected_types", ()))
    try:
        selectors = (("all",) if new_policy and selected == quality._selection(("all",)) else selected)
        types = quality._selection(selectors, policy["name"])
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid generated target/type scope") from exc
    count = quality.measurement_count(selected, policy["name"])
    profile = quality.quality_profile(selected, policy["name"])
    if retained_baseline and any(kind in quality._PDF417 for kind in selected):
        raise ValueError("baseline may contain only existing-format regression selectors")
    if (selected != types or report.get("kind") != "generated-decoding-quality"
            or report.get("qualification_policy") != policy
            or report.get("backend") != auth["target_scope"]
            or type(report.get("count")) is not int or report["count"] != count
            or type(report.get("seed")) is not int or report["seed"] != 0
            or report.get("profile") != profile
            or report.get("budget_ms") != quality.BUDGET_MS
            or report.get("max_regions") != quality.MAX_REGIONS
            or report.get("workers") != quality.WORKERS
            or report.get("initialization_timeout_seconds") != quality.INITIALIZATION_TIMEOUT
            or report.get("transfer_watchdog_seconds") != quality.REQUEST_TIMEOUT
            or report.get("cohort_id") != auth["cohort_id"]
            or report.get("qualification") != auth
            or report.get("before") != report.get("after")
            or not isinstance(report.get("before"), dict)
            or report["before"].get("qualification") != auth
            or report.get("identity_stable") is not True
            or report.get("complete") is not True
            or type(report.get("passed")) is not bool
            or (require_pass and report["passed"] is not True)
            or type(report.get("exit_code")) is not int
            or report["exit_code"] != (0 if report["passed"] else 1)
            or report.get("errors") != []
            or not quality._readiness_ok(report.get("process_cleanup", []))):
        raise ValueError("generated gate is failed, incomplete, or from another final cohort/policy/scope")
    if retained_baseline and not special_required:
        # Replay is not an execution authorization: the auditor authenticates the
        # retained build/commands receipt. Never call live build authentication.
        native = report["before"].get("native")
        proof_path = Path(auth["build_proof"]["path"]).resolve()
        expected_native = {**auth["proof"], "build_proof": str(proof_path),
                           "artifacts": {role: str(proof_path.parent / "products" / name)
                                         for role, name in auth["proof"]["artifacts"].items()}}
        if (not isinstance(native, dict) or native != expected_native
                or report["before"].get("sources") != {
                    name: auth["sources"][name]["sha256"] for name in (
                        "tools/generated_decoding_quality.py", "tools/evaluate.py",
                        "tools/raw_protocol.py", "tools/verify_synthetic_testdata.py")}):
            raise ValueError("baseline execution snapshot differs from retained proof/sources")
    else:
        expected_snapshot = quality._execution_snapshot(
            auth["target_scope"], Path(auth["build_proof"]["path"]), auth)
        expected_snapshot["qualification"] = auth
        if report["before"] != expected_snapshot:
            raise ValueError("generated execution snapshot differs from authenticated current sources/build")
    start = datetime.fromisoformat(report["started_at"])
    finish = datetime.fromisoformat(report["finished_at"])
    cutoff = (datetime.now(timezone.utc) if not_after is None else
              datetime.fromisoformat(not_after) if isinstance(not_after, str) else not_after)
    if (start.tzinfo is None or finish.tzinfo is None or cutoff.tzinfo is None
            or not start <= finish <= cutoff):
        raise ValueError("generated reports must finish before the consuming phase starts")
    output = Path(report["output_dir"])
    if not output.is_absolute():
        output = (ROOT if root is None else Path(root)) / output
    if path.resolve() != (output / "summary.json").resolve():
        raise ValueError("generated report must name its exclusive run summary")
    authenticate_source_snapshot(output, report.get("source_snapshot"), auth)
    initial = read_json(output / "identity.json")
    if any(report.get(key) != value for key, value in initial.items()):
        raise ValueError("generated starting identity changed")
    special = None
    if special_required:
        from generated_special_cases import authenticate_special_cases
        special_inputs = initial.get("special_case_inputs")
        if (type(special_inputs) is not dict
                or special_inputs.get("marker") != "predetermined-special-cases-v1"
                or special_inputs.get("selected_types") != list(types)
                or set(special_inputs) != {"marker", "selected_types", "datasets"}
                or type(report.get("special_cases")) is not dict):
            raise ValueError("generated starting identity lacks the mandatory special-case inventory")
        special = authenticate_special_cases(
            report["special_cases"], output_root=output,
            expected_types=types, expected_calls=[(auth["target_scope"], "scan")])
        if (special_inputs != {key: special[key] for key in special_inputs}
                or not special["complete"] or special["errors"]):
            raise ValueError("generated special-case inventory or coverage differs from replay")
    elif "special_case_inputs" in initial or report.get("special_cases") is not None:
        raise ValueError("historical random-only sources cannot declare current special-case evidence")
    if (read_json(output / "inputs.json") != report.get("datasets")
            or read_json(output / "input-metadata.json") != report.get("input_metadata_before")):
        raise ValueError("generated input inventory changed")
    phase = quality.attempt_phase(types, policy["name"])
    ledger = attempt_path(auth, phase, auth["target_scope"], root=root)
    expected_attempt = attempt_identity(auth, phase, auth["target_scope"], output)
    if read_json(ledger) != expected_attempt or report.get("attempt") != expected_attempt:
        raise ValueError("generated immutable attempt ledger changed")
    rows_path = output / "outcomes.jsonl"
    if file_hash(rows_path) != report.get("outcomes_sha256"):
        raise ValueError("generated outcome journal changed")
    rows = [json.loads(line) for line in rows_path.read_text(encoding="utf-8").splitlines()]
    if core_policy:
        from rust_first_evidence_audit import validate_core_execution
        validate_core_execution(report, auth, rows)
    schedule = quality.case_schedule(report["datasets"], types, count,
                                    qualification_policy=policy["name"],
                                    fixed_inputs=auth.get("fixed_inputs"),
                                    data_root=data_root, source_root=source_root)
    expected_rows = {(case["symbology"], case["index"], case["image_id"]) for case in schedule}
    if (len(rows) != len(schedule) or len(expected_rows) != len(schedule)
            or any(type(row.get("index")) is not int for row in rows)
            or {(row.get("symbology"), row.get("index"), row.get("image_id")) for row in rows} != expected_rows):
        raise ValueError("generated prerequisite has missing/duplicate scheduled rows")
    if new_policy and (report.get("fixed_inputs") != auth["fixed_inputs"]
            or report.get("schedule") != [{key: case[key] for key in ("symbology", "index", "image_id")}
                                         for case in schedule]):
        raise ValueError("generated fixed inventory/schedule binding changed")
    if set(report["datasets"]) != set(types):
        raise ValueError("generated dataset scope differs from scheduled types")
    current_metadata = quality._input_metadata(report["datasets"])
    if (report.get("input_metadata_before") != current_metadata
            or report.get("input_metadata_after") != current_metadata):
        raise ValueError("generated inputs changed in bytes, size, or mtime")
    retained = {(row["symbology"], row["index"]): row for row in rows}
    replay = []
    for kind in types:
        facts = report["datasets"][kind]
        dataset = Path(facts["path"])
        if file_hash(dataset / "manifest.json") != facts["manifest_sha256"]:
            raise ValueError("generated manifest changed")
        for case in (case for case in schedule if case["symbology"] == kind):
            row = retained[kind, case["index"]]
            if any(row.get(name) != value for name, value in case.items()):
                raise ValueError("generated row truth differs from authenticated inputs")
            if auth["target_scope"] in ("wasm", "wasm-threads") and not row.get("error"):
                problem = quality.browser_observation_error(
                    row, case["normalized_sha256"],
                    "threads" if auth["target_scope"] == "wasm-threads" else "serial",
                    auth["runtime"]["browser"]["engine"])
                if problem:
                    raise ValueError(problem)
            graded = quality._outcome(case, row)
            derived = {name: value for name, value in graded.items()
                       if name not in case and name not in ("error", "error_kind")}
            if any(name not in row or type(row[name]) is not type(value)
                   or row[name] != value for name, value in derived.items()):
                raise ValueError("generated retained grading differs from replay")
            replay.append(graded)
    totals = quality._summarize(replay, types, count, output, **({"schedule": schedule} if new_policy else {}))
    qualified = (all(item["passed"] for item in totals.values())
                 and (special is None or special["passed"]))
    if (len(replay) != len(rows)
            or not all(item["completed"] == count for item in totals.values())
            or (require_pass and not qualified)):
        raise ValueError("generated retained outcomes do not qualify")
    if report["passed"] != qualified:
        raise ValueError("generated pass flag differs from independent replay")
    if (report.get("per_type") != totals or report.get("scheduled") != len(replay)
            or report.get("completed") != len(replay)
            or report.get("statuses") != dict(Counter(row["status"] for row in replay))):
        raise ValueError("generated summary differs from independent replay")
    return {"path": str(path.resolve()), "sha256": file_hash(path),
            "backend": auth["target_scope"], "selected_types": list(types),
            "qualification_policy": policy, "started_at": report["started_at"],
            "finished_at": report["finished_at"]}




def authenticate_source_snapshot(output, pointer, auth):
    """Authenticate exact archived membership without exposing private sources."""
    import base64
    from test_support import read_json, file_hash
    snapshot_path = Path(output) / "source-snapshot.json"
    expected_pointer = {"path": str(snapshot_path.resolve()), "sha256": file_hash(snapshot_path)}
    if "fixed_inputs" in auth:
        expected_pointer["fixed_inputs"] = auth["fixed_inputs"]
    if pointer != expected_pointer:
        raise ValueError("generated source snapshot pointer changed")
    snapshot = read_json(snapshot_path)
    if snapshot.get("schema_version") != 2:
        raise ValueError("invalid generated source snapshot schema")
    inventories = [snapshot.get(name) for name in ("files", "models", "hash_only_nonexecution")]
    if any(type(inventory) is not dict for inventory in inventories):
        raise ValueError("invalid generated source snapshot inventory")
    names = [name for inventory in inventories for name in inventory]
    if len(names) != len(set(names)) or set(names) != set(auth["sources"]):
        raise ValueError("generated source snapshot membership changed")
    for name, facts in auth["sources"].items():
        retained = next(inventory[name] for inventory in inventories if name in inventory)
        private = name == "tools/reference_sdk.py" or name.endswith(".pt")
        if private:
            if retained != facts or name in inventories[0]:
                raise ValueError("generated private source snapshot changed")
        else:
            try:
                data = base64.b64decode(retained["content"], validate=True)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("invalid generated source snapshot bytes") from exc
            if (retained != {**facts, "encoding": "base64", "content": retained["content"]}
                    or hashlib.sha256(data).hexdigest() != facts["sha256"]):
                raise ValueError("generated source snapshot bytes changed")


def attempt_path(auth, phase, mode, *, root=None):
    return (ROOT if root is None else Path(root)) / "build/qualification-attempts" / auth["source_cohort_id"] / phase / (mode + ".json")


def attempt_identity(auth, phase, mode, output):
    result = {"cohort_id": auth["cohort_id"], "source_cohort_id": auth["source_cohort_id"],
              "qualification_policy": auth["qualification_policy"], "phase": phase, "mode": mode,
              "output_dir": str(Path(output).resolve())}
    if "fixed_inputs" in auth:
        result["fixed_inputs"] = auth["fixed_inputs"]
    return result


def register_attempt(auth, phase, mode, output, *, root=None):
    """One immutable attempted phase per source cohort, even after rebuilding."""
    if auth.get("target_scope") != mode:
        raise ValueError("target-scoped authentication cannot register another backend")
    if not isinstance(auth.get("commands"), dict) or set(auth["commands"]) != {mode}:
        raise ValueError("attempt requires authenticated target-scoped consumer commands")
    from generated_decoding_quality import policy_identity
    policy = auth.get("qualification_policy", {})
    try:
        expected_policy = policy_identity(policy.get("name"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("attempt requires the current qualification policy") from exc
    if policy != expected_policy:
        raise ValueError("attempt requires the current qualification policy")
    from generated_decoding_quality import PDF417_POLICY, PDF417_CORE_POLICY
    if policy["name"] in (PDF417_POLICY, PDF417_CORE_POLICY) and (mode != "rust" or "fixed_inputs" not in auth):
        raise ValueError("PDF417 attempt requires Rust fixed inputs")
    path = attempt_path(auth, phase, mode, root=root)
    path.parent.mkdir(parents=True, exist_ok=True)
    identity = attempt_identity(auth, phase, mode, output)
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump(identity, stream, sort_keys=True)
            stream.write("\n")
    except FileExistsError as exc:
        raise ValueError("unchanged-cohort phase was already attempted; preserve its outcome and correct source before rerunning: "
                         + str(path)) from exc
    return identity
