# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Generated evidence fixtures for the offline test report."""
from pathlib import Path
import json
import tempfile

from test_report_generated import project_quality, project_smoke


def _journal(run, name, rows, *, tail=""):
    path = run / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row) + "\n")
        stream.write(tail)


def _projection(project, run, report):
    groups = {}

    def group(path, status, **fields):
        groups[path] = {"status": status, **fields}

    return project(run, report, group), groups


def _named(case, status="success", *, selection=None, error=None, target="rust", family="ITF", operation="scan"):
    return {"target": target, "operation": operation, "symbology": family, "case_id": case,
            "status": status, "passed": status == "success", **({"selection": selection} if selection else {}),
            **({"error": error} if error else {})}


class GeneratedReportFixtures:
    def test_smoke_ordinary_mirror_and_two_named_selections(self):
        exact = {"target": "wasm-threads", "operation": "scan", "control": "symbol.gray", "check": "exact",
                 "passed": True, "result": {"barcodes": ["OMIT SUCCESSFUL PAYLOAD"]}}
        invalid = {**{key: exact[key] for key in ("target", "operation", "control", "passed")},
                   "check": "retail-invalid-option", "options": {"symbology_mask": 1024}, "rejected": True}
        family, case = "DATAMATRIX", "two-fixed-modules"
        variants = [_named(case, "failed", selection=selection, target="wasm-threads", family=family,
                           error="original correction-count assertion")
                    for selection in ("default-all", "family-only")]
        regions = _named(case, target="rust", family=family, operation="find_regions")
        for row in variants:
            row["result"] = {"barcodes": ["OMIT FAILED PAYLOAD"]}
        mismatches = [{"assertion": "Corrected codewords", "expected": 0, "observed": value} for value in (1, 2)]
        summary = {"passed": False, "outcomes": [exact, invalid],
                   "ordinary_plan": [{"target": "wasm-threads", "operation": "scan", "cases": [exact, invalid]}],
                   "ordinary_journal": {"path": "outcomes.jsonl"}, "errors": [],
                   "browser_selftests": [{"target": "wasm-threads", "passed": True, "elapsed_ms": 4}],
                   "raw11": [{"target": "rust", "passed": True, "elapsed_ms": 5}],
                   "timing": {"steps": [{"name": "ordinary owner: wasm-threads/scan", "elapsed_ms": 13},
                                        {"name": "named owner: wasm-threads/scan/shard-2", "elapsed_ms": 23}]},
                   "special_cases": {"scheduled": 3, "completed": 3, "complete": True, "passed": False,
                                     "expected_calls": [["wasm-threads", "scan"], ["rust", "find_regions"]], "errors": []},
                   "presentation": {"schema_version": 1, "ordinary_groups": {
                       "exact": {"title": "Exact decode", "descriptions": {"scan": "Read the known payload."}},
                       "retail-invalid-option": {"title": "Invalid option rejection",
                                                 "descriptions": {"scan": "Reject incompatible options."}}},
                       "named_cases": [{"symbology": family, "case_id": case, "title": "Two fixed modules",
                                        "design": "Two fixed modules are removed from the known symbol.",
                                        "expectations": {"scan": "Recover the payload with no corrected codewords.",
                                                         "find_regions": "Locate the damaged symbol."}}],
                       "named_details": [{**row, "mismatch": mismatch}
                                         for row, mismatch in zip(variants, mismatches, strict=True)]}}
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            _journal(run, "generated-smoke/outcomes.jsonl", [
                {"collection": "outcomes", "owner": 1, "ordinal": n, "row": row}
                for n, row in enumerate((exact, invalid))])
            _journal(run, "generated-smoke/special-cases/outcomes.jsonl", [*variants, regions])
            count, groups = _projection(project_smoke, run, summary)
        ordinary = ("Generated smoke", "wasm-threads", "scan")
        named = ("Generated smoke", "Named coverage", "wasm-threads", "scan")
        self.assertEqual(count, "7 smoke checks")
        self.assertEqual(groups[ordinary]["count"], "2/2 ordinary checks observed")
        self.assertEqual(groups[ordinary]["status"], "passed")
        exact_group = groups[(*ordinary, "Exact decode")]
        self.assertEqual(exact_group["count"], "1 passed")
        self.assertEqual(exact_group["purpose"], "Read the known payload.")
        rejection = groups[(*ordinary, "Invalid option rejection")]
        self.assertEqual(rejection["count"], "1 passed")
        self.assertEqual(rejection["status"], "passed")
        self.assertIn("no call duration was recorded", rejection["detail"])
        self.assertIsNone(rejection.get("elapsed_ms"))
        self.assertEqual(groups[(*ordinary, "Owner wall time")]["elapsed_ms"], 13)
        self.assertEqual(groups[(*named, "Owner wall time · shard-2")]["elapsed_ms"], 23)
        probe = ("Generated smoke", "Witness probes", "Browser public API self-test", "wasm-threads", "Probe 1")
        self.assertEqual(groups[probe]["elapsed_ms"], 4)
        wire = ("Generated smoke", "Witness probes", "Malformed-wire recovery", "rust", "Probe 1")
        self.assertEqual(groups[wire]["elapsed_ms"], 5)
        self.assertEqual(groups[named[:2]]["status"], "failed")
        self.assertEqual(groups[named[:2]]["count"], "3/3 named checks completed")
        family_group = groups[(*named, family)]
        self.assertEqual(family_group["count"], "2 failed")
        self.assertEqual(family_group["mismatch"], mismatches[0])
        first_miss = (*named, family, f"{case} [default-all]")
        self.assertEqual(family_group["example_path"], first_miss)
        card = groups[family_group["purpose_path"]]
        self.assertEqual(card["purpose"]["Design"], "Two fixed modules are removed from the known symbol.")
        self.assertIn("find_regions: Locate the damaged symbol.", card["purpose"]["Pass means"])
        coverage = card["purpose"]["Recorded variants"]
        self.assertIn("wasm-threads / scan [default-all, family-only] — failed", coverage)
        self.assertIn("rust / find_regions [no selection recorded] — passed", coverage)
        self.assertEqual(sum(isinstance(row.get("purpose"), dict) for row in groups.values()), 1)
        for variant, mismatch in zip(variants, mismatches, strict=True):
            selection = variant["selection"]
            miss = groups[(*named, family, f"{case} [{selection}]")]
            self.assertEqual(miss["status"], "failed")
            self.assertEqual(miss["mismatch"], mismatch)
            self.assertEqual(miss["reason"], "Corrected codewords")
            self.assertIn("original correction-count assertion", miss["detail"])
            self.assertIn(f"{family}/{case} [{selection}]", miss["detail"])
            self.assertEqual(miss["purpose_path"], family_group["purpose_path"])
            self.assertEqual(miss["focus"], {"target": "wasm-threads", "named": True, "family": family})
        self.assertNotIn("OMIT SUCCESSFUL PAYLOAD", repr(groups))
        self.assertNotIn("OMIT FAILED PAYLOAD", repr(groups))

    def test_smoke_green_with_unknown_labels_and_unsupported_or_malformed_presentation(self):
        ordinary = [{"target": "rust", "operation": "scan", "control": f"{check}.gray", "check": check,
                     "passed": True} for check in ("exact", "new-label", "bad-label")]
        report = {"ordinary_plan": [{"target": "rust", "operation": "scan", "cases": ordinary}],
                  "outcomes": ordinary}
        notes = {"exact": {"title": "Exact decode", "descriptions": {"scan": "Read the known payload."}},
                 "bad-label": {"title": "Do not show this title", "descriptions": {"scan": []}}}
        scope = ("Generated smoke", "rust", "scan")
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            for presentation in (None, {"schema_version": True, "ordinary_groups": notes},
                                 {"schema_version": 2, "ordinary_groups": notes}):
                count, groups = _projection(project_smoke, run, {**report, "presentation": presentation})
                other = groups[(*scope, "Other recorded checks")]
                self.assertEqual(count, "3 smoke checks")
                self.assertEqual((other["status"], other["count"]), ("passed", "3 passed"))
                self.assertIn("exact (1)", other["detail"])
                self.assertIn("new-label (1)", other["detail"])
                self.assertNotIn((*scope, "Exact decode"), groups)
            count, groups = _projection(project_smoke, run, {**report, "presentation": {
                "schema_version": 1, "ordinary_groups": notes,
                "ordinary_details": [None, {"ordinal": 1, "status": "error"}],
                "named_cases": [{}, None], "named_details": [None]}})
        self.assertEqual(count, "3 smoke checks")
        self.assertEqual(groups[scope]["count"], "3/3 ordinary checks observed")
        self.assertEqual(groups[(*scope, "Exact decode")]["count"], "1 passed")
        other = groups[(*scope, "Other recorded checks")]
        self.assertEqual((other["status"], other["count"]), ("passed", "2 passed"))
        self.assertIn("bad-label (1)", other["detail"])
        self.assertNotIn("exact", other["detail"])
        self.assertNotIn((*scope, "Do not show this title"), groups)
        self.assertNotIn(("Generated smoke", "Named control designs"), groups)

    def test_partial_smoke_groups_lifecycle_and_blocked_rows(self):
        lifecycle = {"kind": "lifecycle-error", "target": "rust", "operation": "scan", "error": "owner closed early"}
        blocked = [_named(f"blocked-{i}", "not_run", error="owner closed early") for i in range(2)]
        errored = {"target": "rust", "operation": "decode_regions", "control": "broken.gray", "check": "exact",
                   "passed": False, "error": "worker disconnected"}
        scheduled = {"target": "rust", "operation": "decode_regions", "cases": [errored, {"check": "padded"}]}
        summary = {"passed": False, "outcomes": [errored], "ordinary_plan": [scheduled],
                   "errors": [{"target": "rust", "operation": "decode_regions", "stage": "close/ownership",
                               "error": "owner closed early"}],
                   "presentation": {"schema_version": 1, "ordinary_details": [{"ordinal": 1, "status": "error"}],
                                    "ordinary_groups": {
                                        "exact": {"title": "Exact decode", "descriptions": {
                                            "decode_regions": "Read the known payload in the supplied region."}},
                                        "padded": {"title": "Padded input", "descriptions": {
                                            "decode_regions": "Read from the padded frame."}}}},
                   "special_cases": {"scheduled": 3, "completed": 1, "complete": False, "passed": False,
                                     "expected_calls": [["rust", "scan"]], "errors": [lifecycle, lifecycle, *blocked]}}
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            _journal(run, "generated-smoke/special-cases/outcomes.jsonl", [_named("first"), lifecycle, *blocked],
                     tail='{"target":')
            count, groups = _projection(project_smoke, run, summary)
        named = ("Generated smoke", "Named coverage")
        ordinary = ("Generated smoke", "rust", "decode_regions")
        self.assertEqual(count, "2 smoke checks")
        self.assertEqual(groups[ordinary]["status"], "error")
        self.assertEqual(groups[ordinary]["count"], "1/2 ordinary checks observed")
        self.assertEqual(groups[(*ordinary, "Exact decode")]["count"], "1 error")
        missing = groups[(*ordinary, "Padded input")]
        self.assertEqual(missing["count"], "1 unrecorded")
        self.assertEqual(missing["status"], "partial")
        self.assertIn("worker disconnected", groups[(*ordinary, "Exact decode", "Infrastructure error 1")]["reason"])
        self.assertNotIn((*ordinary, "Exact decode", "Miss examples"), groups)
        self.assertEqual(groups[named]["status"], "error")
        self.assertEqual(groups[(*named, "rust", "scan")]["status"], "error")
        self.assertIn("Detail unavailable/incomplete", groups[(*named, "Journal detail")]["reason"])
        diagnostics = [row for path, row in groups.items() if len(path) == 5 and path[:2] == named
                       and path[-1].startswith(("Infrastructure error", "Blocked"))]
        self.assertEqual({row["status"]: row["count"] for row in diagnostics}, {"error": "2 records", "not_run": "2 records"})
        self.assertNotIn((*named, "rust", "scan", "ITF", "Miss examples"), groups)

    def test_quality_keeps_recorded_subgate_with_sorted_miss_examples(self):
        family = {"scheduled": 1000, "successes": 916, "required": 900, "passed": False,
                  "counts_by_status": {"success": 916, "deadline": 84}, "by_subtype": {
                      "STANDARD": {"scheduled": 850, "successes": 783, "required": 765, "passed": True,
                                   "counts_by_status": {"success": 783, "deadline": 67}},
                      "IATA_2_OF_5": {"scheduled": 150, "successes": 133, "required": 135, "passed": False,
                                      "counts_by_status": {"success": 133, "deadline": 17}},
                  }}
        aztec = {"scheduled": 1000, "successes": 900, "required": 900, "passed": True,
                 "counts_by_status": {"success": 900, "no_decode": 100}, "by_variant": {
                     "compact": {"scheduled": 1000, "successes": 900, "counts_by_status": {"success": 900, "no_decode": 100}}}}
        report = {"settings": {"selected_types": ["AZTEC", "ITF"]}, "per_type": {"ITF": family, "AZTEC": aztec},
                  "complete": True, "passed": False, "special": {"scheduled": 1, "completed": 1, "complete": True,
                                                                  "passed": True, "expected_calls": [["rust", "scan"]]}}
        samples = [{"symbology": "ITF", "index": i, "ordinal": i + 1000, "status": "deadline",
                    "error": "public call did not complete", "itf_strata": {"subtype": "IATA_2_OF_5" if i >= 67 else "STANDARD"},
                    "result": {"elapsed_ms": 3, "outer_elapsed_ms": 4, "transport_wall_ms": 5}}
                   for i in reversed(range(84))]
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            _journal(run, "outcomes.jsonl", samples)
            _journal(run, "special-cases/outcomes.jsonl", [_named("case")])
            count, groups = _projection(project_quality, run, report)
        family_path = ("Quality", "ITF")
        subgate = (*family_path, "IATA_2_OF_5")
        aztec_path = ("Quality", "AZTEC")
        self.assertEqual(count, "5 quality gates")
        self.assertEqual([path for path in groups if len(path) == 2][:2], [aztec_path, family_path])
        self.assertEqual(groups[family_path]["status"], "failed")
        self.assertIn("916/1000 succeeded; 900 required", groups[family_path]["reason"])
        self.assertEqual(groups[subgate]["status"], "failed")
        self.assertIn("133/150 succeeded; 135 required", groups[subgate]["reason"])
        self.assertEqual(groups[subgate]["focus"], {"family": "ITF"})
        self.assertIsNone(groups[subgate].get("elapsed_ms"))
        self.assertIn("84 deadline", groups[family_path]["detail"])
        self.assertEqual(groups[aztec_path]["status"], "passed")
        self.assertIn("100 no decode", groups[aztec_path]["detail"])
        self.assertEqual(groups[(*aztec_path, "Variant: compact")]["status"], "observed")
        self.assertEqual(groups[("Quality", "Named gate")]["status"], "passed")
        self.assertIn("Showing 10 of 84", groups[(*family_path, "Miss examples")]["reason"])
        self.assertIn("Showing 10 of 17", groups[(*subgate, "Miss examples")]["reason"])
        self.assertEqual([p[-1] for p in groups if p[:-1] == subgate and p[-1].startswith("Sample ")],
                         [f"Sample {i}" for i in range(67, 77)])
        example = groups[(*subgate, "Sample 67")]
        self.assertEqual(example["status"], "observed")
        self.assertIn("outcomes.jsonl · ITF index 67 · ordinal 1067", example["detail"])
        self.assertIn("Scanner-reported time: 3 ms", example["detail"])
        self.assertIn("Public API wall time: 4 ms", example["detail"])
        self.assertIn("Transport wall time: 5 ms", example["detail"])
        self.assertIsNone(example["elapsed_ms"])

    def test_smoke_example_budget_keeps_each_group_and_bounds_excerpt(self):
        ordinary = [{"target": "rust", "operation": "scan", "control": f"{i}.gray", "check": f"group-{check}",
                     "passed": False, "error": "start Ω" + "🚫" * 2100 + "end !"}
                    for check in range(25) for i in range(11)]
        notes = {f"group-{check}": {"title": f"Behavior {check}", "descriptions": {"scan": f"Control {check}."}}
                 for check in range(25)}
        mismatch = {"assertion": "Deadline result", "expected": {"complete": False}, "observed": {"complete": True}}
        presentation = {"schema_version": 1, "ordinary_groups": notes,
                        "ordinary_details": [{"ordinal": 1, "status": "failed", "mismatch": mismatch}]}
        with tempfile.TemporaryDirectory() as directory:
            count, groups = _projection(project_smoke, Path(directory), {"outcomes": ordinary,
                                                                       "presentation": presentation})
        excerpts = {path: row for path, row in groups.items() if row.get("example")}
        self.assertEqual(count, "275 smoke checks")
        self.assertEqual(len(excerpts), 200)
        for check in range(25):
            path = ("Generated smoke", "rust", "scan", f"Behavior {check}")
            self.assertEqual(groups[path]["status"], "failed")
            self.assertIn("Showing 8 of 11", groups[(*path, "Miss examples")]["reason"])
            self.assertEqual(groups[path]["count"], "11 failed")
            first = excerpts[(*path, f"0.gray/group-{check}")]
            self.assertIn("generated-smoke/results.json · outcomes entry", first["detail"])
            if check == 0:
                self.assertEqual(groups[path]["mismatch"], mismatch)
                self.assertEqual(first["mismatch"], mismatch)
                self.assertEqual(first["reason"], "Deadline result")
                self.assertIn("Original assertion: start Ω", first["detail"])
                continue
            self.assertTrue(first["reason"].startswith("start Ω"))
            self.assertTrue(first["reason"].endswith("end !"))
            self.assertIn("[… truncated …]", first["reason"])
            self.assertLessEqual(len(first["reason"].encode("utf-8")), 4096)

    def test_smoke_failed_group_stays_visible_after_global_excerpts_are_exhausted(self):
        ordinary = [{"target": f"target-{i}", "operation": "scan", "control": "control.gray", "check": "exact",
                     "passed": False, "error": f"miss for target {i}"} for i in range(201)]
        with tempfile.TemporaryDirectory() as directory:
            _, groups = _projection(project_smoke, Path(directory), {"outcomes": ordinary})
        path = ("Generated smoke", "target-200", "scan", "Other recorded checks")
        self.assertEqual(groups[path]["status"], "failed")
        self.assertIn("miss for target 200", groups[path]["reason"])
        self.assertIn("Showing 0 of 1", groups[(*path, "Miss examples")]["reason"])
        self.assertNotIn((*path, "control.gray/exact"), groups)

    def test_partial_quality_observations_do_not_award_gate(self):
        report = {"settings": {"selected_types": ["ITF", "AZTEC"]}, "complete": False, "passed": False,
                  "per_type": {"ITF": {"scheduled": 1000, "successes": 0, "required": 900, "passed": False,
                                       "counts_by_status": {"not_run": 999, "deadline": 1}}},
                  "errors": ["owner startup failed", "final authentication: publication changed"]}
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            _journal(run, "outcomes.jsonl", [{"symbology": "ITF", "index": 0, "status": "deadline"}], tail='{"index":')
            count, groups = _projection(project_quality, run, report)
        quality = ("Quality",)
        self.assertEqual(count, "Quality gate count not recorded")
        self.assertEqual(groups[(*quality, "ITF")]["status"], "partial")
        self.assertEqual(groups[(*quality, "AZTEC")]["status"], "not_run")
        self.assertEqual(groups[(*quality, "Named gate")]["status"], "partial")
        self.assertIn("Detail unavailable/incomplete", groups[(*quality, "Ordinary journal detail")]["reason"])
        errors = [row["reason"] for row in groups.values() if row["status"] == "error"]
        self.assertEqual(errors, report["errors"])
