# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Execute one functional test phase in the runner's prepared environment."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
from threading import Lock, RLock
from time import monotonic
import unittest

from functional_workers import Job, positive_workers, run_jobs
from generated_evidence import atomic_json, valid_duration
from test import FUNCTIONAL_PHASES, SMALL_SUITES, suite_inventory
from test_support import read_json


# Exact libtest IDs. One-millisecond calls whose reserved tail prevents work,
# pre-expired/injected clocks, and owner-local state do not require isolation.
RUST_SERIAL = frozenset("""
entry_clock_tests::queued_entry_time_is_total_elapsed_not_localization_work
execution::native::pool::tests::exhausted_shared_cpu_gate_retires_expired_frame_without_a_permit
execution::native::pool::tests::expired_reacquisition_drains_claimed_pixels_without_another_cpu_permit
execution::native::pool::tests::numerical_seed_helper_tail_and_failure_cleanup_retain_localization_union
execution::native::pool::tests::unwind_drains_actual_helper_reader_before_pixel_retirement
ffi::tests::c_large_budget_real_decode_then_empty_and_expired_calls_reset_usage_and_results
pdf417::frontend_tests::exact_source_subtype_selection_survives_start_locate_and_owner_reuse
pdf417::frontend_tests::image_only_admission_pauses_preserve_bodies_and_restart_discards_unfinished_groups
pdf417::frontend_tests::image_only_closed_side_cues_still_require_each_short_micro_rap_sequence
pdf417::public_tests::requested_sets_gate_mixed_pixels_before_conflicts_and_survive_reuse
pdf417::search::tests::future_absolute_deadline_interrupts_actual_source_work
pipeline::localization::parallel::tests::changed_known_qr_model_replays_generic_assembly_without_restarting_admission
pipeline::localization::parallel::tests::newly_eligible_frontier_candidate_gets_its_first_remaining_deadline_share
pipeline::localization::parallel::tests::original_source_share_does_not_become_the_call_deadline
""".split())

# These still run in parallel when they fit. They exercise four participants,
# two independent two-participant owners, or a test-local pool startup.
RUST_WIDE = frozenset("""
execution::native::pool::tests::concurrent_owners_share_pool_and_keep_distinct_participants_within_limit
execution::native::pool::tests::first_and_second_spawn_and_scratch_failures_join_then_allow_retry
execution::native::tests::parked_lanes_complete_repeated_samples_expiry_reuse_and_shutdown
execution::native::tests::sampled_rows_match_unpartitioned_global_coordinates_across_tiles
""".split())

PYTHON_CHEAP = frozenset("""
test_generated_decoding_quality_contract.GradingContractTests
test_generated_decoding_quality_contract.PrerequisiteAndReportTests
test_generated_decoding_quality_contract.ExplicitProductionOptionsTests
test_generated_datamatrix_quality.DataMatrixGradingTests
test_generated_datamatrix_quality.FrozenDataMatrixSelectionTests
test_generated_pdf417_quality.Pdf417GradingTests
test_generated_pdf417_quality.Pdf417PolicyScheduleTests
test_generated_policy_replay.GeneratedReplayAuthenticationTests
test_generated_policy_replay.Pdf417SparseReplayTests
test_public_build_transaction.PublicationRetirementTests
test_public_build_transaction.ReleaseProductionVersionTests
test_public_build_transaction.BuildCleanTests
test_public_build_transaction.BuildCleanCliTests
test_public_build_transaction.ContainerArtifactExportTests
test_public_build_transaction.DockerDistributionInstallTests
test_public_build_transaction.ContainerRuntimeStagingTests
test_public_build_transaction.PublicationProductReaderTests
test_public_source_boundary.PublicSourceBoundaryTests
test_public_source_boundary.ThirdPartySourceBoundaryTests
test_flutter_app_notices.FlutterPublicationTests
test_flutter_app_notices.OfflinePackTests
test_flutter_app_notices.NativeNoticeTests
test_flutter_app_notices.AndroidNoticeTests
test_flutter_app_notices.FlutterSdkTests
test_rust_build_proof.RustBuildProofTests
test_rust_build_proof.JavaHomeTests
test_release_version.ReleaseVersionTests
test_package_python.PlatformWheelTests
test_package_android.PackageAndroidTest
test_python_application_values.ApplicationValuesTests
test_raw_protocol.QrProtocolTests
test_raw_protocol.ResultProtocolTests
test_raw_protocol.PdfProtocolTests
test_raw_protocol.AztecProtocolTests
test_raw_protocol.MaxiCodeProtocolTests
""".split())
PYTHON_GENERATORS = {
    "test_generated_special_cases.SpecialCaseGateTests": 2,
    "test_synthetic_testdata_aztec.SyntheticAztecTests": 1,
    "test_synthetic_testdata_datamatrix.MatrixPolicyTests": 1,
    "test_synthetic_testdata_datamatrix.MatrixWriterTests": 2,
    "test_synthetic_testdata_ean_upc.RetailFixtureTests": 1,
    "test_synthetic_testdata_encoding.SyntheticEncodingTests": 1,
    "test_synthetic_testdata_family_subtypes.FamilySubtypeFixtureTests": 1,
    "test_synthetic_testdata_itf.ItfFixtureTests": 2,
    "test_synthetic_testdata_micro_qr.MicroQrFixtureTests": 1,
    "test_synthetic_testdata_pdf417.StackedPolicyTests": 1,
    "test_synthetic_testdata_pdf417.StackedWriterTests": 2,
    "test_synthetic_testdata_pdf417_mixed.MixedPdf417Tests": 1,
    "test_synthetic_testdata_qr.StandardQrTests": 1,
    "test_synthetic_testdata_qr.PhysicalDamageTests": 1,
    "test_synthetic_testdata_qr.QrDatasetTests": 2,
    "test_synthetic_testdata_scenes.SyntheticSceneGeometryTests": 1,
    "test_synthetic_testdata_scenes.SyntheticCameraEffectTests": 1,
}
PYTHON_DATASET_CLASS = "test_synthetic_testdata.SyntheticDatasetTests"
PYTHON_DATASET_EXCLUSIVE = frozenset((
    "test_determinism_across_serial_and_spawn_workers",
    "test_simultaneous_publication_and_real_filesystem_failure",
))
PYTHON_DATASET_WIDE = "test_seed_count_and_per_type_independence"
PYTHON_EXCLUSIVE_GENERATORS = frozenset("""
test_generated_automation_ownership.PublicAutomationIsolationTests
test_generated_decoding_quality_contract.SmallOwnedDatasetTests
test_pdf417_conventional.ConventionalWriterTests
test_generated_automation_ownership.GeneratedDefaultOwnershipTests
test_hanxin_producer.HanXinProducerTests
test_special_case_corpus.SpecialCaseCorpusTests
test_synthetic_testdata.SyntheticDatasetTests
""".split())
PYTHON_NATIVE = frozenset("""
test_application_frame_decode.ApplicationFrameDecodeTests
test_python_application_values.ApplicationFrameNativeTests
test_code39_regions.Code39CrossingRegionTests
test_region_decoding.DecodedOverlapTests
""".split())
# The isolated complement includes lifecycle/deadline owners, platform probes,
# AndroidSetupTests, every class with shared fixtures touching live outputs,
# and any new class not reviewed above.
PYTHON_NUMERICAL_LIMITS = dict.fromkeys((
    "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS", "BLIS_NUM_THREADS",
), "1")

NODE_NEUTRAL = frozenset((
    "tests/browser_api_values.test.mjs", "tests/browser_direct_contract.test.mjs",
    "tests/browser_process_consumer.test.mjs",
))
NODE_EXCLUSIVE = (
    "tests/browser_worker_contract.test.mjs", "tests/browser_process_observer.test.mjs",
)


class PhaseError(RuntimeError):
    pass


_EXCERPT_MARKER = b"\n... [truncated] ...\n"
_EXCERPT_HALF = (4096 - len(_EXCERPT_MARKER)) // 2


class _Excerpt:
    """Keep the beginning and end of a diagnostic stream, not the whole log."""

    def __init__(self):
        self.head = bytearray()
        self.tail = bytearray()
        self.truncated = False

    def feed(self, line):
        room = _EXCERPT_HALF - len(self.head)
        if len(line) > 2 * _EXCERPT_HALF:
            if room:
                self.head.extend(line[:room].encode("utf-8")[:room])
            self.tail[:] = (line[-_EXCERPT_HALF:] + "\n").encode("utf-8")[-_EXCERPT_HALF:]
            self.truncated = True
            return
        data = (line + "\n").encode("utf-8")
        if room:
            self.head.extend(data[:room])
        if len(data) > room:
            self.tail.extend(data[room:])
            if len(self.tail) > _EXCERPT_HALF:
                del self.tail[:-_EXCERPT_HALF]
                self.truncated = True

    def text(self):
        if self.truncated:
            return (self.head + _EXCERPT_MARKER + self.tail).decode("utf-8", errors="ignore").strip()
        return (self.head + self.tail).decode("utf-8").strip()


class Phase:
    """One synchronized checkpoint stream and the live subprocesses it owns."""

    def __init__(self, name, suite, workers, path):
        self.path = path
        self.name = name
        self.workers = workers
        self.report = dict(phase=name, suite=suite, workers=workers, planned=[], children=[],
                           returncode=2, error="phase did not complete")
        self.rows = {}
        self.lock = Lock()
        self.process_lock = RLock()
        self.processes = set()
        self.peak_processes = 0
        self.started = monotonic()
        self.stopped = False
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"phase report already exists: {path}")
        self.checkpoint()

    def checkpoint(self):
        atomic_json(self.path, self.report)

    def set_plan(self, entries):
        members = [member for entry in entries for member in entry["members"]]
        keys = [entry["key"] for entry in entries]
        if not entries or len(set(keys)) != len(keys) or len(set(members)) != len(members):
            raise PhaseError("phase plan is empty or overlapping")
        self.report["planned"] = entries
        self.rows = {key: dict(key=key, argv=[], returncode=None, verdict=2, state="not_run")
                     for key in keys}
        self.report["children"] = list(self.rows.values())
        self.checkpoint()

    def record(self, key, **fields):
        with self.lock:
            self.rows[key].update(fields)
            self.checkpoint()

    def stop(self):
        with self.process_lock:
            self.stopped = True
            for process in self.processes:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass

    def interrupt(self, signum, _frame):
        self.stop()
        raise KeyboardInterrupt(f"phase interrupted by {signal.Signals(signum).name}")

    def log(self, key, message):
        with self.lock:
            print(f"[{self.name}/{key}] {message}", flush=True)

    def execute(self, key, argv, observe, env=None):
        self.log(key, f"starting {shlex.join(argv)}")
        started = monotonic()
        with self.process_lock:
            if self.stopped:
                raise PhaseError("launch stopped by interrupt")
            process = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, errors="replace", start_new_session=(os.name == "posix"))
            self.processes.add(process)
            self.peak_processes = max(self.peak_processes, len(self.processes))
        try:
            with process:
                for raw_line in process.stdout:
                    line = raw_line.rstrip("\r\n")
                    self.log(key, line)
                    observe(line)
                code = process.wait()
        finally:
            with self.process_lock:
                self.processes.remove(process)
        elapsed = round((monotonic() - started) * 1000)
        self.log(key, f"finished: returncode={code}, elapsed_ms={elapsed}")
        return code, elapsed

    def child(self, key, argv, observe, inspect, *, env=None):
        self.record(key, argv=argv, state="running")
        try:
            code, elapsed = self.execute(key, argv, observe, env)
        except (OSError, PhaseError) as exc:
            self.record(key, state="error", error=str(exc))
            raise
        # Keep actual process facts even if the protocol evidence is absent or malformed.
        self.record(key, returncode=code, elapsed_ms=elapsed)
        fields = inspect(code)
        verdict = fields["verdict"]
        self.record(key, state="error" if verdict == 2 else "completed", **fields)
        if verdict == 2:
            raise PhaseError(f"{key}: {fields['error']}")
        return verdict


RUST_ID = r"[^\s:]+(?:::[^\s:]+)*"
RUST_LIST_ITEM = re.compile(rf"^({RUST_ID}): (test|benchmark)$")
RUST_OUTCOME = re.compile(rf"^test ({RUST_ID})(?: - should panic)? \.\.\. (ok|FAILED|ignored(?:, .*)?)$")
RUST_STDOUT = re.compile(rf"^---- ({RUST_ID}) stdout ----$")
RUST_RUNNING = re.compile(r"^running (\d+) tests?$")
RUST_SUMMARY = re.compile(r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; "
                          r"(\d+) measured; (\d+) filtered out(?:;.*)?$")
RUST_COUNTS = ("passed", "failed", "ignored", "measured", "filtered_out")


class RustVerdicts:
    def __init__(self):
        self.cases = []
        self.running = []
        self.summary = []
        self.failed = set()
        self.panics = {}
        self.failure_sections = 0
        self.block = None
        self.output = _Excerpt()

    def feed(self, line):
        self._capture(line)
        if match := RUST_OUTCOME.fullmatch(line):
            ident, state = match.groups()
            status = "ignored" if state.startswith("ignored") else {"ok": "passed", "FAILED": "failed"}[state]
            self.cases.append(dict(id=ident, status=status))
            if status == "failed":
                self.failed.add(ident)
        elif match := RUST_RUNNING.fullmatch(line):
            self.running.append(int(match[1]))
        elif match := RUST_SUMMARY.fullmatch(line):
            self.summary.append(match.groups())

    def _capture(self, line):
        self.output.feed(line)
        if line == "failures:" and self.failed:
            self.failure_sections += 1
            self.block = None
        elif self.failure_sections == 1:
            if (match := RUST_STDOUT.fullmatch(line)) and (ident := match[1]) in self.failed:
                # Captured stdout can itself print protocol-looking headings.
                self.panics[ident] = self.block = None if ident in self.panics else _Excerpt()
            elif self.block is not None:
                self.block.feed(line)

    def verdict(self, code, members=None, total=None):
        result = self._terminal(code, members, total)
        if result["verdict"] == 0:
            return result
        missing = False
        for case in self.cases:
            if case["status"] == "failed":
                block = self.panics.get(case["id"]) if self.failure_sections <= 2 else None
                if block is not None and (reason := block.text()):
                    case["reason"] = reason
                else:
                    missing = True
        if (missing or result["verdict"] == 2) and (excerpt := self.output.text()):
            result["excerpt"] = excerpt
        return result

    def _terminal(self, code, members, total):
        result = {"verdict": 2, "error": "unverified libtest terminal IDs/counts or Cargo status",
                  "cases": self.cases}
        if len(self.summary) != 1:
            return result
        summary, *numbers = self.summary[0]
        counts = dict(zip(RUST_COUNTS, map(int, numbers)))
        result["counts"] = counts
        ids = [case["id"] for case in self.cases]
        actual = Counter(case["status"] for case in self.cases)
        if (not ids or len(set(ids)) != len(ids) or self.running != [len(ids)]
                or (members is not None and set(ids) != set(members))
                or counts["filtered_out"] != (total - len(ids) if total is not None else 0)
                or counts["measured"] != 0
                or any(counts[name] != actual[name] for name in RUST_COUNTS[:3])):
            return result
        if not actual["failed"] and summary == "ok" and code == 0:
            result["verdict"] = 0
        elif actual["failed"] and summary == "FAILED" and code == 101:
            result["verdict"] = 1
        if result["verdict"] != 2:
            del result["error"]
        return result


def _rust_plan(inventory, workers):
    """Default to parallel; reserve capacity for helpers without changing allocations."""
    scopes = {"parallel": [], "wide": [], "serial": []}
    for ident in inventory:
        scope = "serial" if ident in RUST_SERIAL else "wide" if ident in RUST_WIDE else "parallel"
        scopes[scope].append(ident)
    return [
        dict(key=key, members=scopes[key], threads=min(cap, len(scopes[key])))
        for key, cap in (("parallel", max(1, workers // 2)), ("wide", max(1, workers // 4)), ("serial", 1))
        if scopes[key]
    ]


def rust_phase(phase, cargo):
    base = [cargo, "test", "--locked", "--offline", "-p", "barry", "--lib", "--"]
    if phase.workers == 1:
        key = "serial"
        phase.set_plan([dict(key=key, members=[], threads=1)])
        outcomes = RustVerdicts()

        def inspect(code):
            result = outcomes.verdict(code)
            if result["verdict"] != 2:
                phase.report["planned"][0]["members"] = sorted(case["id"] for case in result["cases"])
            return result

        return phase.child(key, [*base, "--test-threads=1"], outcomes.feed, inspect)

    inventory = []
    unexpected = []
    output = _Excerpt()

    def observe(line):
        output.feed(line)
        if match := RUST_LIST_ITEM.fullmatch(line):
            (inventory if match[2] == "test" else unexpected).append(match[1])
        elif line.endswith(": test") or line.endswith(": benchmark"):
            unexpected.append(line)

    argv = [*base, "--list", "--format", "terse"]
    support = phase.report["enumeration"] = {"argv": argv, "returncode": None}
    phase.checkpoint()
    code, elapsed = phase.execute("enumerate", argv, observe)
    support.update(returncode=code, elapsed_ms=elapsed)
    enumerated = code == 0 and inventory and len(inventory) == len(set(inventory)) and not unexpected
    if not enumerated and (excerpt := output.text()):
        support["excerpt"] = excerpt
    phase.checkpoint()
    if not enumerated:
        raise PhaseError("Cargo did not enumerate a unique, nonempty libtest inventory")
    entries = _rust_plan(inventory, phase.workers)
    if sum(len(entry["members"]) for entry in entries) != len(inventory):
        raise PhaseError("Rust partitions do not cover the inventory exactly once")
    phase.set_plan(entries)
    verdict = 0
    for entry in entries:
        outcomes = RustVerdicts()
        members = entry["members"]
        argv = [*base, "--exact", f"--test-threads={entry['threads']}", *members]
        verdict = max(verdict, phase.child(entry["key"], argv, outcomes.feed,
                                           lambda code: outcomes.verdict(code, members, len(inventory))))
    return verdict


def leaf_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from leaf_cases(item)
        elif isinstance(item, unittest.TestCase):
            yield item
        else:
            raise PhaseError(f"discovery returned a non-test leaf: {item!r}")


def checked_cases(suite, loader):
    if loader.errors:
        raise PhaseError("broken unittest discovery/loading:\n" + "\n".join(loader.errors))
    cases = {}
    for case in leaf_cases(suite):
        ident = case.id()
        if (not isinstance(ident, str) or len(ident.split(".")) < 3
                or any(not part.isidentifier() for part in ident.split(".")) or ident in cases):
            raise PhaseError(f"invalid or duplicate unittest leaf ID: {ident!r}")
        cases[ident] = case
    if not cases:
        raise PhaseError("unittest selected no cases")
    return cases


def python_cases(root, suite, inventory):
    """For all, discovery owns case selection; the lane inventory audits it."""
    loader = unittest.TestLoader()
    lanes = ("unit", "generated", "integration") if suite == "all" else (suite,)
    selectors = {selector for lane in lanes for selector in inventory["suites"][lane]}
    selected = (loader.discover(str(root / "tests"), pattern="test_*.py") if suite == "all"
                else loader.loadTestsFromNames(inventory["suites"][suite]))
    cases = checked_cases(selected, loader)
    resolved = set()
    for ident in cases:
        parts = ident.split(".")
        matches = selectors.intersection(".".join(parts[:i]) for i in range(1, len(parts) + 1))
        if len(matches) != 1:
            raise PhaseError(f"unittest case has {len(matches)} applicable inventory selectors: {ident}")
        resolved.update(matches)
    if missing := selectors - resolved:
        raise PhaseError(f"unresolved unittest inventory selectors: {', '.join(sorted(missing))}")
    return cases


@dataclass(frozen=True)
class PythonRule:
    weight: int
    exclusive: bool
    numerical: bool
    batch: bool = False


def python_rule(owner, budget):
    cls, _, method = owner.rpartition(".")
    if cls == PYTHON_DATASET_CLASS:
        if method in PYTHON_DATASET_EXCLUSIVE:
            return PythonRule(budget, True, True)
        return PythonRule(2 if method == PYTHON_DATASET_WIDE else 1, False, True)
    if owner in PYTHON_CHEAP:
        return PythonRule(1, False, True, batch=True)
    if owner in PYTHON_GENERATORS:
        return PythonRule(min(budget, PYTHON_GENERATORS[owner]), False, True)
    if owner in PYTHON_NATIVE:
        return PythonRule(min(budget, 2), False, False)
    return PythonRule(budget, True, owner in PYTHON_EXCLUSIVE_GENERATORS)


def python_plan(cases, budget):
    classes = defaultdict(list)
    for ident in cases:
        classes[ident.rsplit(".", 1)[0]].append(ident)
    fixture_owners = defaultdict(list)
    for owner, members in classes.items():
        test_type = type(cases[members[0]])
        module = test_type.__module__
        module_fixtures = any(hasattr(sys.modules[module], name) for name in ("setUpModule", "tearDownModule"))
        if owner == PYTHON_DATASET_CLASS and not module_fixtures and all(
                getattr(getattr(test_type, name), "__func__", None) is getattr(unittest.TestCase, name).__func__
                for name in ("setUpClass", "tearDownClass")):
            for ident in members:
                fixture_owners[ident].append((ident, [ident]))
        else:
            fixture_owners[module if module_fixtures else owner].append((owner, members))

    order = {ident: index for index, ident in enumerate(cases)}
    jobs, batches = [], defaultdict(list)
    for owner, selections in fixture_owners.items():
        rules = [python_rule(cls, budget) for cls, _ in selections]
        rule = PythonRule(max(rule.weight for rule in rules), any(rule.exclusive for rule in rules),
                          all(rule.numerical for rule in rules), all(rule.batch for rule in rules))
        members = [ident for _, ids in selections for ident in ids]
        if rule.batch:
            batches[rule].append((owner, members))
        else:
            jobs.append((owner, members, rule))
    for rule, candidates in batches.items():
        balanced = [[] for _ in range(min(budget, len(candidates)))]
        loads = [0] * len(balanced)
        for owner, members in sorted(candidates, key=lambda item: (-len(item[1]), item[0])):
            index = min(range(len(loads)), key=loads.__getitem__)
            balanced[index].append((owner, members))
            loads[index] += len(members)
        for index, batch in enumerate(balanced, 1):
            # Do not interleave two classes or modules with setUp/tearDown hooks,
            # even when separate standalone selectors were originally interleaved.
            ordered = sorted(batch, key=lambda item: order[item[1][0]])
            jobs.append((f"batch-{index}", [ident for _, ids in ordered for ident in ids], rule))
    return [dict(key=owner, members=members, weight=rule.weight, exclusive=rule.exclusive,
                 numerical=rule.numerical)
            for owner, members, rule in sorted(jobs, key=lambda job: (job[2].exclusive, order[job[1][0]]))]


PASS_STATES = frozenset(("passed", "skipped", "expected_failure"))
FAIL_STATES = frozenset(("failed", "error", "unexpected_success", "subtest_failure", "subtest_error", "blocked"))
PYTHON_CASE_STATES = PASS_STATES | FAIL_STATES
SUBTEST_STATES = ("skipped", "subtest_failure", "subtest_error")
FIXTURE_ID = re.compile(r"^(setUpClass|tearDownClass|setUpModule|tearDownModule) \((.+)\)$")


class PythonVerdicts(unittest.TextTestResult):
    """Record leaf verdicts, including unittest's synthetic fixture outcomes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = {}
        self.started = set()
        self.fixtures = []
        self.elapsed = {}

    def startTest(self, test):
        super().startTest(test)
        ident = test.id()
        if ident in self.started:
            raise PhaseError(f"unittest started a planned leaf twice: {ident}")
        self.started.add(ident)

    def outcome(self, test, status, reason=None):
        ident = test.id()
        if ident not in self.started:
            match = FIXTURE_ID.fullmatch(ident)
            if match is None or status not in ("error", "skipped"):
                raise PhaseError(f"unexpected unittest callback for {ident!r}")
            fixture, owner = match.groups()
            self.fixtures.append(dict(id=ident, fixture=fixture, owner=owner, status=status, reason=reason))
            return
        row = self.cases.setdefault(ident, {"id": ident, "status": status})
        if row["status"] in PASS_STATES or status in FAIL_STATES:
            row["status"] = status
            if reason is not None:
                row["reason"] = reason

    def addSuccess(self, test):
        super().addSuccess(test)
        self.outcome(test, "passed")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.outcome(test, "failed", self.failures[-1][1])

    def addError(self, test, err):
        super().addError(test, err)
        self.outcome(test, "error", self.errors[-1][1])

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        reason = str(reason)
        # unittest also calls addSkip with its internal _SubTest rather than
        # the containing case. Preserve the subtest annotation there.
        if isinstance(test, unittest.case._SubTest):
            self.subtest(test.test_case, test, "skipped", reason)
        else:
            self.outcome(test, "skipped", reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.outcome(test, "expected_failure", self.expectedFailures[-1][1])

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.outcome(test, "unexpected_success")

    def subtest(self, case, test, status, reason):
        self.outcome(case, status)
        self.cases[case.id()].setdefault("subtests", []).append(dict(id=test.id(), status=status, reason=reason))

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            failure = issubclass(err[0], test.failureException)
            self.subtest(test, subtest, "subtest_failure" if failure else "subtest_error",
                         (self.failures if failure else self.errors)[-1][1])

    def addDuration(self, test, elapsed):
        super().addDuration(test, elapsed)
        millis = elapsed * 1000
        if valid_duration(millis):
            self.elapsed[test.id()] = millis

    def finish(self, planned):
        if not self.started <= planned.keys() or not self.cases.keys() <= self.started:
            raise PhaseError("unittest callbacks do not agree with the shard leaf IDs")
        cases = []
        for ident, case in planned.items():
            if ident in self.cases:
                if ident in self.elapsed:
                    self.cases[ident]["elapsed_ms"] = self.elapsed[ident]
                cases.append(self.cases[ident])
                continue
            if ident not in self.started:
                owner = ident.rsplit(".", 1)[0]
                blocked = next((row for row in self.fixtures
                                if (row["fixture"] == "setUpClass" and row["owner"] == owner)
                                or (row["fixture"] == "setUpModule" and row["owner"] == type(case).__module__)), None)
                if blocked is not None:
                    cases.append(dict(id=ident, status="skipped" if blocked["status"] == "skipped" else "blocked",
                                      fixture=blocked["id"], reason=blocked["reason"]))
                    continue
            raise PhaseError(f"unittest case did not produce a terminal outcome: {ident}")
        return cases


def python_shard(manifest, output):
    members = read_json(manifest)
    if not isinstance(members, list) or not members or any(not isinstance(ident, str) for ident in members):
        raise PhaseError("invalid unittest shard manifest")
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(members)
    planned = checked_cases(suite, loader)
    if list(planned) != members:
        raise PhaseError("unittest shard did not load exactly its planned leaf IDs in order")
    result = unittest.TextTestRunner(verbosity=2, resultclass=PythonVerdicts).run(suite)
    cases = result.finish(planned)
    verdict = int(not result.wasSuccessful())
    atomic_json(output, dict(planned=list(planned), cases=cases, fixtures=result.fixtures, returncode=verdict))
    return verdict


def fixture_applies(fixture, owner, ident):
    if fixture.endswith("Class"):
        return ident.rsplit(".", 1)[0] == owner
    return ident.startswith(owner + ".")


def python_completion(code, output, members):
    if code not in (0, 1):
        return dict(verdict=2, error=f"unittest worker exited without normal status ({code})")
    try:
        value = read_json(output)
    except (OSError, ValueError) as exc:
        return dict(verdict=2, error=f"missing or unreadable unittest completion: {exc}")
    if not isinstance(value, dict) or value.get("planned") != members:
        return dict(verdict=2, error="unittest completion did not report the exact planned IDs")
    cases, fixtures = value.get("cases"), value.get("fixtures")
    if (not isinstance(cases, list) or not isinstance(fixtures, list)
            or any(not isinstance(row, dict) or not isinstance(row.get("status"), str)
                   or row["status"] not in PYTHON_CASE_STATES for row in cases)
            or any(not isinstance(row, dict) or row.get("status") not in ("skipped", "error")
                   or not isinstance(row.get("id"), str) for row in fixtures)
            or [row.get("id") for row in cases] != members):
        return dict(verdict=2, error="malformed or incomplete unittest case/fixture evidence")
    setup = {}
    for row in fixtures:
        match = FIXTURE_ID.fullmatch(row["id"])
        if (match is None or match.groups() != (row.get("fixture"), row.get("owner"))
                or not isinstance(row.get("reason"), str)
                or not any(fixture_applies(*match.groups(), ident) for ident in members)):
            return dict(verdict=2, error="unverified unittest fixture outcome")
        if match[1].startswith("setUp"):
            setup.setdefault(row["id"], row["status"])
    for row in cases:
        status = row["status"]
        fixture = row.get("fixture")
        if "elapsed_ms" in row and (fixture is not None or not valid_duration(row["elapsed_ms"])):
            return dict(verdict=2, error="invalid unittest case duration")
        if (fixture is not None or status == "blocked") and (
                not isinstance(fixture, str) or fixture not in setup
                or (status, setup[fixture]) not in (("blocked", "error"), ("skipped", "skipped"))
                or not fixture_applies(*FIXTURE_ID.fullmatch(fixture).groups(), row["id"])):
            return dict(verdict=2, error="unverified fixture-blocked unittest outcome")
        subtests = row.get("subtests", [])
        if (not isinstance(subtests, list) or any(
                not isinstance(item, dict) or item.get("status") not in SUBTEST_STATES
                or not isinstance(item.get("id"), str) or not isinstance(item.get("reason"), str)
                or (item["status"] != "skipped" and status not in FAIL_STATES) for item in subtests)):
            return dict(verdict=2, error="unverified unittest subtest outcome")
    failed = any(row["status"] in FAIL_STATES for row in cases) or any(row["status"] == "error" for row in fixtures)
    if type(value.get("returncode")) is not int or value["returncode"] != code or code != int(failed):
        return dict(verdict=2, error="unittest verdict disagrees with its exit status or cases", cases=cases, fixtures=fixtures)
    return dict(verdict=code, cases=cases, fixtures=fixtures)


def python_phase(phase, root, suite, inventory):
    # Discovery's load_tests hooks read this flag at import and stay authoritative.
    started = monotonic()
    inventory_suite = SMALL_SUITES.get(suite, suite)
    try:
        os.environ["BARRY_PUBLIC_TEST_SUITE"] = inventory_suite
        cases = python_cases(root, inventory_suite, inventory)
        entries = python_plan(cases, phase.workers)
        if {ident for entry in entries for ident in entry["members"]} != cases.keys():
            raise PhaseError("unittest shards do not cover all selected leaf IDs")
    finally:
        phase.report["discovery"] = {"elapsed_ms": (monotonic() - started) * 1000}
    phase.set_plan(entries)
    work = phase.path.with_name(phase.path.name + ".work")
    work.mkdir()

    def execute(entry, manifest, output):
        argv = [sys.executable, "-u", str(Path(__file__).resolve()), "--python-shard", str(manifest), str(output)]
        env = {**os.environ, **PYTHON_NUMERICAL_LIMITS} if entry["numerical"] else None
        diagnostic = _Excerpt()

        def inspect(code):
            fields = python_completion(code, output, entry["members"])
            if fields["verdict"] == 2 and (excerpt := diagnostic.text()):
                fields["excerpt"] = excerpt
            return fields

        return phase.child(entry["key"], argv, diagnostic.feed, inspect, env=env)

    jobs = []
    for index, entry in enumerate(entries):
        manifest, output = work / f"{index}.ids.json", work / f"{index}.result.json"
        atomic_json(manifest, entry["members"])
        jobs.append(Job(entry["key"], lambda entry=entry, manifest=manifest, output=output:
                        execute(entry, manifest, output), weight=entry["weight"], exclusive=entry["exclusive"]))
    return max(run_jobs(jobs, phase.workers, label="python", on_cancel=phase.stop))


def node_plan(files, budget):
    neutral = [file for file in files if file in NODE_NEUTRAL]
    isolated = [file for file in NODE_EXCLUSIVE if file in files]
    isolated.extend(file for file in files if file not in NODE_NEUTRAL and file not in NODE_EXCLUSIVE)
    entries = ([dict(key="neutral", members=neutral, concurrency=min(budget, 3))] if neutral else [])
    entries.extend(dict(key=Path(file).name.removesuffix(".test.mjs"), members=[file], concurrency=1)
                   for file in isolated)
    if {file for entry in entries for file in entry["members"]} != set(files):
        raise PhaseError("Node shards do not cover the suite inventory")
    return entries


NODE_SUMMARY = re.compile(r"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$")
NODE_SIGNAL = re.compile(r"^\s+signal: ['\"]SIG[A-Z0-9]+['\"]$")


class NodeVerdicts:
    def __init__(self):
        self.counts = {}
        self.malformed = False
        self.signaled = False
        self.output = _Excerpt()

    def feed(self, line):
        self.output.feed(line)
        if match := NODE_SUMMARY.fullmatch(line):
            name, number = match.groups()
            self.malformed |= name in self.counts
            self.counts[name] = int(number)
        elif NODE_SIGNAL.fullmatch(line):
            self.signaled = True

    def verdict(self, code, output, members):
        counts = self.counts
        if (not self.signaled and not self.malformed and len(counts) == 6 and counts["tests"] > 0
                and counts["tests"] == sum(value for key, value in counts.items() if key != "tests")
                and code == int(bool(counts["fail"] or counts["cancelled"]))):
            fields = dict(verdict=code, counts=counts)
        else:
            fields = dict(verdict=2, counts=counts, error=f"unverified Node TAP summary or process status ({code})")
        rows, complete = _node_details(output, members)
        if rows:
            fields["cases"] = rows
        if fields["verdict"] == 2 or not complete or not rows:
            fields["detail_error"] = "Node reporter detail unavailable or incomplete"
        attributed = any(row.get("file") and not row.get("wrapper") and row.get("reason")
                         and row["status"] in ("failed", "cancelled") for row in rows)
        if (fields["verdict"] == 2 or code == 1 and (not complete or not attributed)) and (excerpt := self.output.text()):
            fields["excerpt"] = excerpt
        return fields


def _node_details(output, members):
    """Attribute only to files from the actual shard plan; never use detail for totals."""
    planned = {os.path.abspath(member): member for member in members}
    rows = []
    try:
        with output.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.endswith("\n"):
                    return rows, False
                row = json.loads(line)
                if (type(row) is not dict or type(row.get("id")) is not str
                        or row.get("status") not in ("passed", "failed", "cancelled", "skipped", "todo")
                        or type(row.get("nesting")) is not int or row["nesting"] < 0
                        or "elapsed_ms" in row and not valid_duration(row["elapsed_ms"])
                        or "wrapper" in row and row["wrapper"] is not True
                        or any(name in row and type(row[name]) is not str for name in ("file", "reason", "stack"))):
                    return rows, False
                if "file" in row:
                    file = planned.get(os.path.abspath(row.pop("file")))
                    if file is not None:
                        row["file"] = file
                rows.append(row)
    except (OSError, ValueError):
        return rows, False
    return rows, True


def node_phase(phase, node, files):
    from browser_runtime import node_environment

    entries = node_plan(files, phase.workers)
    phase.set_plan(entries)
    work = phase.path.with_name(phase.path.name + ".work")
    work.mkdir()
    reporter = Path(__file__).with_name("functional_node_reporter.mjs").resolve()
    env = node_environment()
    verdict = 0
    for index, entry in enumerate(entries):
        output = work / f"{index}.jsonl"
        argv = [node, "--test", "--test-reporter=tap", "--test-reporter-destination=stdout",
                f"--test-reporter={reporter}", f"--test-reporter-destination={output}",
                f"--test-concurrency={entry['concurrency']}", *entry["members"]]
        outcomes = NodeVerdicts()
        verdict = max(verdict, phase.child(entry["key"], argv, outcomes.feed,
                                           lambda code: outcomes.verdict(code, output, entry["members"]), env=env))
    return verdict


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = Path.cwd()
    sys.path.insert(0, str(root / "tests"))
    if argv[:1] == ["--python-shard"]:
        shard = argparse.ArgumentParser(description="Execute an internal unittest shard")
        shard.add_argument("manifest", type=Path)
        shard.add_argument("output", type=Path)
        args = shard.parse_args(argv[1:])
        try:
            return python_shard(args.manifest, args.output)
        except (Exception, KeyboardInterrupt) as exc:
            print(f"unittest shard error: {exc}", file=sys.stderr, flush=True)
            return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("rust", "python", "node"), required=True)
    parser.add_argument("--suite", choices=tuple(name for name in FUNCTIONAL_PHASES if name != "developer"),
                        required=True)
    parser.add_argument("--functional-workers", type=positive_workers, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--cargo")
    parser.add_argument("--node")
    args = parser.parse_args(argv)
    if not args.report.is_absolute():
        parser.error("--report requires an absolute path")
    if ((args.phase == "rust") != bool(args.cargo) or (args.phase == "node") != bool(args.node)):
        parser.error("Rust needs --cargo and Node needs --node; neither is used by Python")
    if args.phase not in FUNCTIONAL_PHASES[args.suite]:
        parser.error("phase does not apply to the selected suite")
    if args.suite == "rust" and args.functional_workers != 1:
        parser.error("the rust suite requires a single libtest thread")
    try:
        phase = Phase(args.phase, args.suite, args.functional_workers, args.report)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"functional phase report: {exc}\n")
    handlers = {sig: signal.signal(sig, phase.interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        if args.phase == "rust":
            verdict = rust_phase(phase, args.cargo)
        else:
            inventory = suite_inventory(root)
            if args.phase == "python":
                verdict = python_phase(phase, root, args.suite, inventory)
            else:
                verdict = node_phase(phase, args.node, inventory["node"])
        phase.report["returncode"] = verdict
        del phase.report["error"]
    except (Exception, KeyboardInterrupt) as exc:
        phase.report["error"] = f"{type(exc).__name__}: {exc}"
        phase.log("phase", phase.report["error"])
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
        phase.checkpoint()
        phase.log("phase", f"peak_child_processes={phase.peak_processes}, "
                  f"elapsed_ms={round((monotonic() - phase.started) * 1000)}, returncode={phase.report['returncode']}")
    return phase.report["returncode"]


if __name__ == "__main__":
    raise SystemExit(main())
