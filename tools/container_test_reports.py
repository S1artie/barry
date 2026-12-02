# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Authenticate detached native test evidence without replaying or regrading it."""
from __future__ import annotations

from collections import defaultdict
import json
import os

from generated_evidence import valid_duration, validate_timing
from test import FUNCTIONAL_PHASES, SMALL_SUITES, resolve_suite
from test_support import canonical, file_hash, read_json

CONTAINER_PUBLICATION = "/workspace/project/dist/publication.json"
ATTEMPT_STATUS = {0: "passed", 1: "failed", 2: "error"}
REPORT_MEMBERS = (
    "results.json",
    "generated-smoke/results.json",
    "outcomes.jsonl",
    "special-cases/outcomes.jsonl",
    "generated-smoke/outcomes.jsonl",
    "generated-smoke/special-cases/outcomes.jsonl",
)
_PYTHON_PASS = frozenset(("passed", "skipped", "expected_failure"))
_PYTHON_FAIL = frozenset(("failed", "error", "unexpected_success", "subtest_failure", "subtest_error", "blocked"))
_SMOKE_COLLECTIONS = ("outcomes", "cpp_witnesses", "raw10", "raw11", "browser_selftests", "errors")


def _document(path, *, schema):
    report = read_json(path)
    if (type(report) is not dict or type(report.get("schema_version")) is not int
            or report["schema_version"] not in schema or report.get("qualification") is not False):
        raise ValueError(f"unexpected native test report schema or qualification: {path}")
    if "timing" in report:
        validate_timing(report["timing"])
    return report


def _validate_elapsed(row):
    if type(row) is dict and "elapsed_ms" in row and not valid_duration(row["elapsed_ms"]):
        raise ValueError("invalid native test elapsed_ms")


def _bind_journal(root, identity, name):
    if (type(identity) is not dict or identity.get("path") != name
            or not (root / name).is_file() or file_hash(root / name) != identity.get("sha256")):
        raise ValueError(f"native test report does not bind its journal: {name}")


def _bind_special(root, special):
    if type(special) is not dict:
        raise ValueError("native test report has an invalid special-case summary")
    _bind_journal(root, {"path": special.get("outcomes_path"), "sha256": special.get("outcomes_sha256")},
                  "special-cases/outcomes.jsonl")


def validate_ordinary_coverage(report, owners=None):
    """Match the complete ordered journal to the nonempty planned request groups."""
    plan = report.get("ordinary_plan")
    if type(plan) is not list or (not plan and not report.get("special_only")):
        raise ValueError("missing ordinary smoke shard plan")
    outcomes = iter(report["outcomes"])
    for owner, shard in enumerate(plan, 1):
        if (type(shard) is not dict or set(shard) != {"target", "operation", "participants", "cases"}
                or type(shard["target"]) is not str or not shard["target"]
                or shard["operation"] not in ("scan", "decode_regions", "find_regions")
                or type(shard["participants"]) is not int or shard["participants"] < 1
                or type(shard["cases"]) is not list or not shard["cases"]):
            raise ValueError("invalid ordinary smoke shard plan")
        if owners is not None and len(owners.get(owner, ())) != len(shard["cases"]):
            raise ValueError("ordinary smoke journal has incomplete or unplanned shard coverage")
        for case in shard["cases"]:
            row = next(outcomes, None)
            if (row is None or (row.get("target"), row.get("operation")) != (shard["target"], shard["operation"])
                    or case != {key: row.get(key) for key in ("control", "check", "options")}):
                raise ValueError("ordinary smoke journal differs from planned cases")
    if next(outcomes, None) is not None or owners is not None and set(owners) != set(range(1, len(plan) + 1)):
        raise ValueError("ordinary smoke journal contains unplanned cases")


def _ordinary_smoke(root, report, *, completed):
    _bind_journal(root, report["ordinary_journal"], "outcomes.jsonl")
    by_collection = defaultdict(dict)
    with (root / "outcomes.jsonl").open("rb") as stream:
        for line in stream:
            record = json.loads(line)
            if (type(record) is not dict or set(record) != {"collection", "owner", "ordinal", "row"}
                    or type(record["collection"]) is not str or record["collection"] not in _SMOKE_COLLECTIONS
                    or any(type(record[key]) is not int or record[key] < 0 for key in ("owner", "ordinal"))
                    or type(record["row"]) is not dict or canonical(record) != line):
                raise ValueError("native smoke has a malformed ordinary journal row")
            rows = by_collection[record["collection"]].setdefault(record["owner"], [])
            if len(rows) != record["ordinal"]:
                raise ValueError("native smoke ordinary journal has duplicate or out-of-order rows")
            rows.append(record["row"])
    for collection in _SMOKE_COLLECTIONS:
        owners = by_collection[collection]
        if [row for owner in sorted(owners) for row in owners[owner]] != report.get(collection, []):
            raise ValueError(f"native smoke ordinary journal differs from summary: {collection}")
    if completed and report["schema_version"] == 2:
        validate_ordinary_coverage(report, by_collection["outcomes"])


def _completed_special(root, summary):
    calls = summary.get("expected_calls")
    if (type(calls) is not list or not calls or any(not _members(call) or len(call) != 2 for call in calls)
            or len({tuple(call) for call in calls}) != len(calls)):
        raise ValueError("native smoke has no unambiguous named owner inventory")
    owners = {tuple(call) for call in calls}
    seen, successes = set(), 0
    fields = ("target", "operation", "symbology", "case_id")
    with (root / "special-cases/outcomes.jsonl").open("rb") as stream:
        for line in stream:
            row = json.loads(line)
            if (type(row) is not dict or canonical(row) != line
                    or any(type(row.get(field)) is not str or not row[field] for field in fields)
                    or ("selection" in row and type(row["selection"]) is not str)
                    or row.get("status") not in ("success", "failed")
                    or row.get("passed") is not (row["status"] == "success")):
                raise ValueError("native smoke named journal has an invalid completed outcome")
            key = tuple(row[field] for field in fields) + (row.get("selection"),)
            if key in seen or key[:2] not in owners:
                raise ValueError("native smoke named journal has duplicate or unplanned work")
            seen.add(key)
            successes += row["passed"]
    if (not _counts(summary, ("scheduled", "completed")) or summary["scheduled"] != len(seen)
            or summary["completed"] != len(seen) or summary["passed"] is not (successes == len(seen))):
        raise ValueError("native smoke named journal contradicts its verdict")
    return seen


def _validate_small_smoke(report, special, named):
    from generated_smoke import (DEPLOYMENTS, OPERATIONS, SMALL_NAMED_CASE, SMALL_NAMED_FAMILY,
                                 SMALL_WITNESS, _itf_cases, _small_scan_cases)
    from raw_protocol import SYMBOLOGY_NAMES

    scopes = {(target, operation) for target in DEPLOYMENTS for operation in OPERATIONS}
    filename = f"{SMALL_NAMED_FAMILY.lower()}-{SMALL_WITNESS}.gray"
    itf_cases = [{"control": filename, "check": check, "options": options}
                 for check, _, options in _itf_cases(None, small=True)]
    scan_cases = [{"control": file, "check": check, "options": options}
                  for check, file, options in _small_scan_cases()] + itf_cases
    plan = report["ordinary_plan"]
    if (report.get("selected_types") != list(SYMBOLOGY_NAMES) or len(plan) != len(scopes)
            or {(row["target"], row["operation"]) for row in plan} != scopes
            or any(row["cases"] != (scan_cases if row["operation"] == "scan" else itf_cases) for row in plan)):
        raise ValueError("small smoke must run the fixed family and ITF checks on every deployment and operation")
    if (special.get("selected_types") != [SMALL_NAMED_FAMILY] or special.get("case_id") != SMALL_NAMED_CASE
            or {tuple(call) for call in special["expected_calls"]} != scopes
            or named != {(*scope, SMALL_NAMED_FAMILY, SMALL_NAMED_CASE, None) for scope in scopes}):
        raise ValueError("small smoke must replay the fixed named case on every deployment and operation")
    for collection, targets in (
            ("cpp_witnesses", {"cpp"}), ("raw11", set(DEPLOYMENTS) - {"ctypes"}),
            ("browser_selftests", {"wasm", "wasm-threads"})):
        rows = report.get(collection, [])
        if len(rows) != len(targets) or {row.get("target") for row in rows} != targets:
            raise ValueError(f"small smoke has incomplete {collection} coverage")


def _smoke(run, expected_code=None, *, scheduled=False, small=False):
    path = run / "generated-smoke/results.json"
    report = _document(path, schema=(1, 2)) if os.path.lexists(path) else None
    if report is not None:
        if report.get("kind") != "generated-functional-smoke":
            raise ValueError("unexpected native generated smoke producer")
        if report.get("profile") != ("small" if small else None) or (small and report["schema_version"] != 2):
            raise ValueError("native generated smoke profile differs from the suite request")
        for collection in _SMOKE_COLLECTIONS[1:-1]:
            rows = report.get(collection)
            if type(rows) is list:
                for row in rows:
                    _validate_elapsed(row)
    if expected_code in (0, 1) and (report is None or report.get("passed") is not (expected_code == 0)):
        raise ValueError("missing or mismatched native generated smoke verdict")
    if expected_code is not None and expected_code not in (0, 1) and report and report.get("passed") is True:
        raise ValueError("native generated smoke error claims a passing verdict")
    if report is not None and "special_cases" in report:
        _bind_special(path.parent, report["special_cases"])
    if report is not None and "ordinary_journal" in report:
        _ordinary_smoke(path.parent, report, completed=expected_code in (0, 1))
    elif (scheduled or report is not None and report["schema_version"] == 2) and expected_code in (0, 1):
        raise ValueError("missing native generated smoke ordinary journal")
    if scheduled and expected_code in (0, 1):
        special = report.get("special_cases")
        outcomes = report.get("outcomes")
        if (type(special) is not dict or special.get("complete") is not True
                or type(special.get("passed")) is not bool or special.get("errors") != []
                or report.get("errors") != [] or report.get("special_only") is not False
                or type(outcomes) is not list or not outcomes
                or any(type(row.get("passed")) is not bool for row in outcomes)
                or (all(row["passed"] for row in outcomes) and special["passed"]) != (expected_code == 0)
                or any(row.get("passed") is not True for key in _SMOKE_COLLECTIONS[1:-1]
                       for row in report.get(key, ()))):
            raise ValueError("native generated smoke verdict contradicts completed outcomes")
        named = _completed_special(path.parent, special)
        if small:
            _validate_small_smoke(report, special, named)
        elif "case_id" in special:
            raise ValueError("full smoke cannot use a reduced named-case scope")


def _argv(value):
    return type(value) is list and bool(value) and all(type(arg) is str and bool(arg) for arg in value)


def _members(value):
    return type(value) is list and all(type(member) is str and bool(member) for member in value)


def _counts(value, keys):
    return (type(value) is dict and value.keys() >= set(keys)
            and all(type(value[key]) is int and value[key] >= 0 for key in keys))


def _terminal_shard(phase, child, members):
    code = child["returncode"]
    verdict = child["verdict"]
    if verdict == 2 or code is None:
        return False
    if phase == "node":
        counts = child.get("counts")
        statuses = ("pass", "fail", "cancelled", "skipped", "todo")
        if (not _counts(counts, ("tests", *statuses)) or counts["tests"] <= 0
                or sum(counts[key] for key in statuses) != counts["tests"]
                or child["argv"][-len(members):] != members
                or "--test" not in child["argv"] or code != verdict
                or verdict != int(bool(counts["fail"] or counts["cancelled"]))):
            raise ValueError("Node shard verdict contradicts terminal test evidence")
        return True

    cases = child.get("cases")
    if (type(cases) is not list or any(type(case) is not dict or type(case.get("id")) is not str
                                      or type(case.get("status")) is not str for case in cases)
            or sorted(case["id"] for case in cases) != sorted(members)):
        raise ValueError(f"{phase} shard terminal IDs differ from the plan")
    statuses = [case["status"] for case in cases]
    if phase == "rust":
        counts = child.get("counts")
        facts = ("passed", "failed", "ignored")
        if (not set(statuses) <= set(facts) or not _counts(counts, (*facts, "measured", "filtered_out"))
                or any(counts[key] != statuses.count(key) for key in facts) or counts["measured"] != 0
                or code not in ((1, 101) if verdict else (0,)) or verdict != int("failed" in statuses)):
            raise ValueError("Rust shard verdict contradicts terminal test evidence")
    else:
        fixtures = child.get("fixtures")
        if (type(fixtures) is not list or any(type(fixture) is not dict
                                             or fixture.get("status") not in ("error", "skipped")
                                             for fixture in fixtures)
                or not set(statuses) <= _PYTHON_PASS | _PYTHON_FAIL or code != verdict
                or verdict != int(any(status in _PYTHON_FAIL for status in statuses)
                                  or any(fixture["status"] == "error" for fixture in fixtures))):
            raise ValueError("Python shard verdict contradicts terminal test evidence")
    return True


def validate_phase_detail(detail, phase, suite, workers, code):
    """Validate a driver checkpoint against the actual outer command exit."""
    ordinary = code in (0, 1)
    if (type(detail) is not dict or detail.get("phase") != phase or detail.get("suite") != suite
            or type(detail.get("workers")) is not int or detail["workers"] != workers
            or ("returncode" in detail and (type(detail["returncode"]) is not int
                                          or detail["returncode"] != (code if ordinary else 2)))
            or (ordinary and (detail.get("returncode") != code or "error" in detail))):
        raise ValueError(f"{phase} phase detail contradicts its scope or exit code")
    planned, children = detail.get("planned"), detail.get("children")
    if type(planned) is not list or type(children) is not list:
        raise ValueError(f"{phase} phase has no shard inventory")
    shards, seen = {}, set()
    for plan in planned:
        if (type(plan) is not dict or type(plan.get("key")) is not str or not plan["key"]
                or plan["key"] in shards or not _members(plan.get("members"))
                or (ordinary and not plan["members"])
                or len(set(plan["members"])) != len(plan["members"]) or seen.intersection(plan["members"])):
            raise ValueError(f"{phase} phase has duplicate or invalid planned members")
        shards[plan["key"]] = plan["members"]
        seen.update(plan["members"])
    _validate_elapsed(detail.get("discovery"))
    _validate_elapsed(detail.get("enumeration"))
    if ordinary and phase == "rust" and workers > 1:
        enumeration = detail.get("enumeration")
        if (type(enumeration) is not dict or not _argv(enumeration.get("argv"))
                or enumeration["argv"][-3:] != ["--list", "--format", "terse"]
                or type(enumeration.get("returncode")) is not int or enumeration["returncode"] != 0):
            raise ValueError("Rust phase has no successful inventory enumeration")
    covered = set()
    complete = set()
    for child in children:
        if (type(child) is not dict or type(child.get("key")) is not str or child["key"] not in shards
                or child["key"] in covered
                or "returncode" not in child or (child["returncode"] is not None and type(child["returncode"]) is not int)
                or any(key in child and (type(child[key]) is not list or any(type(row) is not dict for row in child[key]))
                       for key in ("cases", "fixtures"))
                or child.get("state") not in ("not_run", "running", "completed", "error")
                or (child.get("argv") != [] if child["state"] == "not_run" else not _argv(child.get("argv")))
                or type(child.get("verdict")) is not int or child["verdict"] not in (0, 1, 2)
                or (child["state"] == "not_run" and child["returncode"] is not None)
                or (child["verdict"] in (0, 1) and (child["returncode"] is None or child["state"] != "completed"))):
            raise ValueError(f"{phase} phase has duplicate, unplanned or invalid shard evidence")
        _validate_elapsed(child)
        for case in child.get("cases", ()):
            _validate_elapsed(case)
        key = child["key"]
        covered.add(key)
        if _terminal_shard(phase, child, shards[key]):
            if phase == "rust":
                members = shards[key]
                if (child["counts"]["filtered_out"] != len(seen) - len(members)
                        or (workers > 1 and (child["argv"][-len(members):] != members or "--exact" not in child["argv"]))
                        or (workers == 1 and (len(shards) != 1 or child["argv"][-1] != "--test-threads=1"))):
                    raise ValueError("Rust shard did not run its exact planned filters")
            complete.add(key)
    if ordinary and (not shards or complete != shards.keys() or max(child["verdict"] for child in children) != code):
        raise ValueError(f"{phase} phase is incomplete or contradicts its shard verdicts")


def _scheduled_functional(run, report, suite, exit_code):
    workers, rows = report.get("workers"), report["commands"]
    phases = FUNCTIONAL_PHASES[suite]
    if (type(workers) is not int or workers < 1 or (suite == "rust" and workers != 1) or any(
            row.get("phase") != phase or not valid_duration(row.get("elapsed_ms"))
            for row, phase in zip(rows, phases))):
        raise ValueError("functional phase sequence or worker budget differs from the suite")
    for index, row in enumerate(rows):
        phase, code = row["phase"], row["returncode"]
        last_error = exit_code == 2 and index == len(rows) - 1
        if code not in (0, 1) and not last_error:
            raise ValueError("functional work follows an incomplete phase")
        if phase == "smoke":
            _smoke(run, code, scheduled=True, small=suite in SMALL_SUITES)
        elif "detail" in row:
            validate_phase_detail(row["detail"], phase, suite, workers, code)
        elif not last_error or code in (0, 1) and not isinstance(row.get("detail_error"), str):
            raise ValueError(f"missing functional {phase} phase evidence")
    if "smoke" in phases and (not rows or rows[-1]["phase"] != "smoke"):
        _smoke(run, scheduled=True, small=suite in SMALL_SUITES)


def _functional(run, report, suite, exit_code, publication, publication_sha256):
    integration = "smoke" in FUNCTIONAL_PHASES[suite]
    if ("publication" not in report or "publication_sha256" not in report
            or report["publication"] != (publication if integration else None)
            or report["publication_sha256"] != (publication_sha256 if integration else None)):
        raise ValueError("functional test report publication differs from the suite request")
    commands = report.get("commands")
    phase_count = len(FUNCTIONAL_PHASES[suite])
    if (type(commands) is not list or len(commands) > phase_count
            or any(type(row) is not dict or type(row.get("returncode")) is not int
                   or type(row.get("argv")) is not list or not row["argv"]
                   or any(type(arg) is not str for arg in row["argv"]) for row in commands)):
        raise ValueError("functional test report has invalid command evidence")
    if exit_code == 2:
        if "passed" in report and (report["passed"] is not False or not isinstance(report.get("error"), str)):
            raise ValueError("functional test report contradicts the suite error")
    elif (len(commands) != phase_count or "error" in report
          or any(row["returncode"] < 0 or report["schema_version"] == 2 and row["returncode"] not in (0, 1)
                 for row in commands)
          or all(row["returncode"] == 0 for row in commands) != (exit_code == 0)
          or report.get("passed") is not (exit_code == 0)):
        raise ValueError("functional test report is incomplete or contradicts the exit code")

    if report["schema_version"] == 2:
        _scheduled_functional(run, report, suite, exit_code)
    else:
        for row in commands:
            _validate_elapsed(row)
        if integration:
            _smoke(run, commands[-1]["returncode"] if exit_code != 2 else None)


def _quality(run, report, cohorts, all_enabled, exit_code, publication, publication_sha256):
    settings = report.get("settings")
    identity = report.get("publication")
    if (type(settings) is not dict or settings.get("selected_types") != list(cohorts)
            or settings.get("all_enabled") is not all_enabled or type(identity) is not dict
            or identity.get("path") != publication or ("sha256" in identity or exit_code != 2)
            and identity.get("sha256") != publication_sha256):
        raise ValueError("quality test report scope or publication differs from the suite request")
    if (type(report.get("exit_code")) is not int or report["exit_code"] != exit_code
            or report.get("passed") is not (exit_code == 0) or report.get("complete") is not (exit_code != 2)):
        raise ValueError("quality test report contradicts the exit code")
    families, special, ordinary = (report.get(key) for key in ("per_type", "special", "outcomes"))
    if (type(families) is not dict or not families.keys() <= set(cohorts)
            or any(type(gate) is not dict or type(gate.get("passed")) is not bool
                   or any(type(gate.get(key)) is not int or gate[key] < 0 for key in ("successes", "required", "scheduled"))
                   for gate in families.values())):
        raise ValueError("quality test report has invalid per-family gates")
    if exit_code != 2:
        if (families.keys() != set(cohorts) or type(special) is not dict or special.get("complete") is not True
                or type(special.get("passed")) is not bool or report.get("errors") != []
                or (all(gate["passed"] for gate in families.values()) and special["passed"]) != (exit_code == 0)):
            raise ValueError("quality test report has incomplete or inconsistent gate summaries")
    if ordinary is not None or exit_code != 2:
        _bind_journal(run, ordinary, "outcomes.jsonl")
    if special is not None:
        _bind_special(run, special)


def validate_native_report(run, *, suites, exit_code, publication, publication_sha256):
    """Check staged evidence against the actual runner status and original selection."""
    suite, cohorts, all_enabled = resolve_suite(suites)
    result = run / "results.json"
    if not suites or type(exit_code) is not int or exit_code not in ATTEMPT_STATUS:
        raise ValueError("native test evidence requires a suite request and a supported exit code")
    integration = suite != "quality" and "smoke" in FUNCTIONAL_PHASES[suite]
    for name in REPORT_MEMBERS[1:]:
        expected = integration if name.startswith("generated-smoke/") else suite == "quality"
        if not expected and os.path.lexists(run / name):
            raise ValueError(f"unexpected native evidence for suite {suite}: {name}")
    if not os.path.lexists(result):
        if exit_code == 2:
            if integration:
                _smoke(run, small=suite in SMALL_SUITES)
            return None
        raise ValueError("test runner did not provide a completed native report")
    if suite == "quality":
        schemas = (4,)
    elif suite == "rust" or suite in SMALL_SUITES:
        schemas = (2,)
    else:
        schemas = (1,) if suite == "developer" else (1, 2)
    report = _document(result, schema=schemas)
    if report.get("suite") != suite:
        raise ValueError("native test report belongs to a different suite")
    if suite == "quality":
        _quality(run, report, cohorts, all_enabled, exit_code, publication, publication_sha256)
    else:
        _functional(run, report, suite, exit_code, publication, publication_sha256)
    return report
