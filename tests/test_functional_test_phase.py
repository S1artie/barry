# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise real phase and shard process boundaries with small test inventories."""
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from textwrap import dedent
import unittest

from browser_runtime import resolve_node
from functional_test_phase import NODE_EXCLUSIVE, NODE_NEUTRAL, node_plan, python_plan, python_rule
from rust_build_proof import STABLE, toolchain_dir


ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "tools/functional_test_phase.py"


class PhaseFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="functional-phase-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "tests").mkdir()
        self.attempts = 0

    def file(self, relative, source):
        path = self.root / relative
        path.write_text(dedent(source), encoding="utf-8")
        return path

    def inventory(self, unit):
        for lane in ("generated", "integration"):
            self.file(f"tests/test_{lane}_fixture.py", """
                import unittest
                class Fixture(unittest.TestCase):
                    def test_check(self):
                        self.assertTrue(True)
                """)
        self.file("tests/test_developer_fixture.py", """
            import os
            import unittest
            class Optional(unittest.TestCase):
                def test_not_functional(self):
                    self.fail('developer-only test was not removed from discovery')
            def load_tests(loader, tests, pattern):
                return unittest.TestSuite() if os.environ['BARRY_PUBLIC_TEST_SUITE'] == 'all' else tests
            """)
        node = "tests/browser_api_values.test.mjs"
        self.file(node, "// Unused by Python tests.\n")
        self.file("tests/suite-inventory.json", json.dumps(dict(schema_version=1, node=[node], suites={
            "unit": unit, "generated": ["test_generated_fixture"], "integration": ["test_integration_fixture"],
            "developer": ["test_developer_fixture.Optional"],
        })))

    def run_phase(self, phase, suite, workers, expected, *extra, env=None):
        self.attempts += 1
        report = self.root / f"attempt-{self.attempts}.json"
        process = subprocess.run([
            sys.executable, str(DRIVER), "--phase", phase, "--suite", suite,
            "--functional-workers", str(workers), "--report", str(report), *extra,
        ], cwd=self.root, env={**os.environ, **(env or {}), "PYTHONNOUSERSITE": "1"},
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        self.assertEqual(process.returncode, expected, process.stdout)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((data["phase"], data["suite"], data["workers"], data["returncode"]),
                         (phase, suite, workers, expected))
        self.assertEqual("error" in data, expected == 2)
        self.assertEqual([entry["key"] for entry in data["planned"]], [row["key"] for row in data["children"]])
        if expected < 2:
            self.assertEqual(max(row["verdict"] for row in data["children"]), expected)
        return data, process.stdout

    @staticmethod
    def cases(report):
        return {row["id"]: row for child in report["children"] for row in child.get("cases", ())}


class FunctionalPythonPhaseTests(PhaseFixture):
    def test_actual_discovery_overlaps_independent_owners_and_isolates_unknown_owner(self):
        self.file("tests/phase_fixture_support.py", """
            import os
            from pathlib import Path
            from time import monotonic, sleep
            import unittest

            def rendezvous(case, name, peer):
                case.assertEqual(os.environ['OMP_NUM_THREADS'], '1')
                case.assertEqual(os.environ['OPENBLAS_NUM_THREADS'], '1')
                if os.environ['PHASE_RENDEZVOUS'] != '1':
                    return
                state = Path(os.environ['PHASE_FIXTURE_STATE'])
                active = state / (name + '.active')
                active.touch()
                case.addCleanup(active.unlink)
                def wait_for(path):
                    deadline = monotonic() + 8
                    while not path.exists():
                        case.assertLess(monotonic(), deadline, f'no rendezvous with {peer}')
                        sleep(.01)
                wait_for(state / (peer + '.active'))
                (state / (name + '.saw-peer')).touch()
                wait_for(state / (peer + '.saw-peer'))

            class Inherited(unittest.TestCase):
                def test_inherited(self):
                    rendezvous(self, 'wheel', 'release')
            """)
        self.file("tests/test_package_python.py", """
            import phase_fixture_support as support
            class PlatformWheelTests(support.Inherited):
                pass
            """)
        self.file("tests/test_release_version.py", """
            import asyncio
            import unittest
            from phase_fixture_support import rendezvous
            class ReleaseVersionTests(unittest.IsolatedAsyncioTestCase):
                async def test_async(self):
                    await asyncio.sleep(0)
                    rendezvous(self, 'release', 'wheel')
            """)
        self.file("tests/test_z_exclusive.py", """
            import os
            from pathlib import Path
            import unittest
            class Guard(unittest.TestCase):
                def test_no_active_neighbors(self):
                    state = Path(os.environ['PHASE_FIXTURE_STATE'])
                    self.assertEqual(list(state.glob('*.active')), [])
                    if os.environ['PHASE_RENDEZVOUS'] == '1':
                        self.assertEqual({p.name for p in state.glob('*.saw-peer')},
                                         {'wheel.saw-peer', 'release.saw-peer'})
            """)
        self.inventory([
            "test_package_python.PlatformWheelTests", "test_release_version.ReleaseVersionTests", "test_z_exclusive.Guard",
        ])
        state = self.root / "state"
        state.mkdir()
        results = []
        for workers in (2, 1):
            data, log = self.run_phase("python", "all", workers, 0, env={
                "PHASE_FIXTURE_STATE": str(state), "PHASE_RENDEZVOUS": str(int(workers == 2)),
                "OMP_NUM_THREADS": "17", "OPENBLAS_NUM_THREADS": "17",
            })
            expected_ids = Counter((
                "test_generated_fixture.Fixture.test_check", "test_integration_fixture.Fixture.test_check",
                "test_package_python.PlatformWheelTests.test_inherited", "test_release_version.ReleaseVersionTests.test_async",
                "test_z_exclusive.Guard.test_no_active_neighbors",
            ))
            planned = Counter(ident for entry in data["planned"] for ident in entry["members"])
            terminal = Counter(row["id"] for child in data["children"] for row in child["cases"])
            self.assertEqual(planned, expected_ids)
            self.assertEqual(terminal, expected_ids)
            self.assertIn(f"peak_child_processes={workers}", log)
            self.assertIn("[python/batch-", log)
            self.assertTrue(next(entry for entry in data["planned"] if entry["key"] == "test_z_exclusive.Guard")["exclusive"])
            results.append({ident: row["status"] for ident, row in self.cases(data).items()})
        self.assertEqual(*results)

    def test_assertions_subtests_and_class_fixture_verdicts_do_not_block_later_jobs(self):
        self.file("tests/test_verdicts.py", """
            import unittest
            module_setups = 0
            def setUpModule():
                global module_setups
                module_setups += 1
            class AFirst(unittest.TestCase):
                class_setups = 0
                @classmethod
                def setUpClass(cls):
                    cls.class_setups += 1
                def test_assertion(self):
                    self.fail('ordinary assertion failure')
                def test_preserved_class_setup(self):
                    self.assertEqual((self.class_setups, module_setups), (1, 1))
                def test_subtests(self):
                    with self.subTest(index=1):
                        self.fail('subtest failure')
                    with self.subTest(index=2):
                        raise RuntimeError('subtest error')
            class BFixtureError(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise RuntimeError('class setup failure')
                def test_never_started(self):
                    self.fail('broken class setup was ignored')
                def test_second_blocked_method(self):
                    self.fail('broken class setup was ignored')
            class CFixtureSkip(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise unittest.SkipTest('fixture unavailable')
                def test_setup_skip(self):
                    self.fail('skipped class setup was ignored')
            class DNormal(unittest.TestCase):
                @unittest.skip('ordinary skip')
                def test_skip(self):
                    self.fail()
                @unittest.expectedFailure
                def test_expected_failure(self):
                    self.fail('expected')
                def test_subtest_skip(self):
                    with self.subTest(index=1):
                        self.skipTest('subtest only')
            """)
        self.file("tests/test_z_later.py", """
            import unittest
            class AfterFailure(unittest.TestCase):
                def test_passes(self):
                    self.assertTrue(True)
            """)
        self.inventory([
            "test_verdicts.AFirst.test_assertion", "test_verdicts.BFixtureError", "test_verdicts.CFixtureSkip",
            "test_verdicts.AFirst.test_preserved_class_setup", "test_verdicts.AFirst.test_subtests", "test_verdicts.DNormal",
            "test_z_later.AfterFailure",
        ])
        data, log = self.run_phase("python", "unit", 2, 1)
        ids = self.cases(data)
        self.assertGreaterEqual(data["discovery"]["elapsed_ms"], 0)
        self.assertEqual({ident.rsplit(".", 1)[1]: row["status"] for ident, row in ids.items()}, {
            "test_assertion": "failed", "test_preserved_class_setup": "passed", "test_subtests": "subtest_error",
            "test_never_started": "blocked", "test_setup_skip": "skipped", "test_expected_failure": "expected_failure",
            "test_second_blocked_method": "blocked",
            "test_skip": "skipped", "test_subtest_skip": "skipped", "test_passes": "passed",
        })
        row, later = data["children"]
        self.assertEqual(row["key"], "test_verdicts")
        self.assertEqual((row["returncode"], later["returncode"]), (1, 0))
        fixtures = {item["id"]: item for item in row["fixtures"]}
        self.assertEqual({key: item["status"] for key, item in fixtures.items()}, {
            "setUpClass (test_verdicts.BFixtureError)": "error", "setUpClass (test_verdicts.CFixtureSkip)": "skipped",
        })
        fixture = "setUpClass (test_verdicts.BFixtureError)"
        self.assertIn("class setup failure", fixtures[fixture]["reason"])
        for method in ("test_never_started", "test_second_blocked_method"):
            blocked = ids[f"test_verdicts.BFixtureError.{method}"]
            self.assertEqual(blocked["fixture"], fixture)
            self.assertNotIn("elapsed_ms", blocked)
        self.assertNotIn("elapsed_ms", ids["test_verdicts.CFixtureSkip.test_setup_skip"])
        self.assertIn("ordinary assertion failure", ids["test_verdicts.AFirst.test_assertion"]["reason"])
        for ident in ("test_verdicts.AFirst.test_assertion", "test_verdicts.AFirst.test_subtests",
                      "test_z_later.AfterFailure.test_passes"):
            self.assertGreaterEqual(ids[ident]["elapsed_ms"], 0)
        subtests = ids["test_verdicts.AFirst.test_subtests"]["subtests"]
        self.assertEqual([item["status"] for item in subtests], ["subtest_failure", "subtest_error"])
        self.assertIn("subtest failure", subtests[0]["reason"])
        self.assertIn("subtest error", subtests[1]["reason"])
        self.assertIn("ordinary assertion failure", log)
        self.assertIn("[python/test_z_later.AfterFailure]", log)

    def test_missing_worker_completion_is_infrastructure_error_with_partial_evidence(self):
        self.file("tests/test_vanishing.py", """
            import os
            import unittest
            class ACompleted(unittest.TestCase):
                def test_pass(self):
                    pass
            class BVanishing(unittest.TestCase):
                def test_process_disappears(self):
                    os._exit(0)
            class CUnstarted(unittest.TestCase):
                def test_cannot_run_after_infrastructure_error(self):
                    self.fail('unexpected admission')
            """)
        self.inventory(["test_vanishing"])
        data, log = self.run_phase("python", "unit", 2, 2)
        finished, missing, pending = data["children"]
        self.assertEqual((finished["returncode"], finished["cases"][0]["status"]), (0, "passed"))
        self.assertEqual((missing["returncode"], missing["verdict"], missing["state"]), (0, 2, "error"))
        self.assertEqual((pending["returncode"], pending["state"]), (None, "not_run"))
        self.assertIn("test_process_disappears", missing["excerpt"])
        self.assertNotIn("elapsed_ms", pending)
        self.assertIn("missing or unreadable unittest completion", log)

    def test_small_suites_keep_the_corresponding_python_coverage(self):
        self.file("tests/test_unit_fixture.py", """
            import unittest
            class Fixture(unittest.TestCase):
                def test_check(self):
                    self.assertEqual(bytes([66]), b'B')
            """)
        self.inventory(["test_unit_fixture"])
        for full, small in (("integration", "integration-small"), ("all", "all-small")):
            with self.subTest(suite=small):
                original, _ = self.run_phase("python", full, 1, 0)
                reduced, _ = self.run_phase("python", small, 1, 0)
                self.assertEqual({name: row["status"] for name, row in self.cases(original).items()},
                                 {name: row["status"] for name, row in self.cases(reduced).items()})

    def test_all_rejects_discovery_inventory_drift_before_execution(self):
        self.file("tests/test_coverage.py", """
            import unittest
            class Cases(unittest.TestCase):
                def test_suffix_change(self):
                    self.fail('unreconciled discovery must not execute')
            """)
        self.inventory(["test_coverage.Cases.test_suffix"])
        data, log = self.run_phase("python", "all", 2, 2)
        self.assertEqual(data["planned"], [])
        self.assertGreaterEqual(data["discovery"]["elapsed_ms"], 0)
        self.assertIn("unittest case has 0 applicable inventory selectors: test_coverage.Cases.test_suffix_change", log)

    def test_dataset_methods_overlap_as_processes_and_two_run_exclusively(self):
        self.file("tests/test_synthetic_testdata.py", """
            import os
            from pathlib import Path
            from time import monotonic, sleep
            import unittest

            class SyntheticDatasetTests(unittest.TestCase):
                def rendezvous(self, name, peer):
                    self.assertEqual(os.environ['OMP_NUM_THREADS'], '1')
                    root = Path(os.environ['BARRY_DATASET_FIXTURE'])
                    marker = root / (name + '.active')
                    temporary = marker.with_suffix('.pid')
                    temporary.write_text(str(os.getpid()))
                    temporary.replace(marker)
                    self.addCleanup(marker.unlink)
                    both = root / (name + '.overlap')
                    opposite = root / (peer + '.active')
                    deadline = monotonic() + 5
                    while not opposite.exists():
                        self.assertLess(monotonic(), deadline, 'independent methods did not overlap')
                        sleep(.01)
                    self.assertNotEqual(int(opposite.read_text()), os.getpid())
                    both.touch()
                    while not (root / (peer + '.overlap')).exists():
                        self.assertLess(monotonic(), deadline, 'peer did not observe the overlap')
                        sleep(.01)

                def test_other_independent_method(self):
                    self.rendezvous('other', 'nested')

                def test_seed_count_and_per_type_independence(self):
                    self.rendezvous('nested', 'other')

                def check_exclusive(self):
                    root = Path(os.environ['BARRY_DATASET_FIXTURE'])
                    self.assertFalse(list(root.glob('*.active')))
                    self.assertEqual(len(list(root.glob('*.overlap'))), 2)

                def test_determinism_across_serial_and_spawn_workers(self):
                    self.check_exclusive()

                def test_simultaneous_publication_and_real_filesystem_failure(self):
                    self.check_exclusive()
            """)
        self.inventory(["test_synthetic_testdata.SyntheticDatasetTests"])
        data, _ = self.run_phase("python", "unit", 3, 0, env={"BARRY_DATASET_FIXTURE": str(self.root)})
        planned = data["planned"]
        self.assertEqual(len(self.cases(data)), 4)
        self.assertEqual([(entry["weight"], entry["exclusive"]) for entry in planned],
                         [(1, False), (2, False), (3, True), (3, True)])
        self.assertEqual([len(entry["members"]) for entry in planned], [1, 1, 1, 1])

    def test_real_dataset_method_plan_preserves_exact_ids_and_class_fixture(self):
        from unittest.mock import patch
        from test_synthetic_testdata import SyntheticDatasetTests

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(SyntheticDatasetTests)
        cases = {case.id(): case for case in suite}
        method = lambda entry: entry["members"][0].rsplit(".", 1)[1]
        for budget in (1, 2, 8):
            with self.subTest(budget=budget):
                plan = python_plan(cases, budget)
                self.assertCountEqual([ident for entry in plan for ident in entry["members"]], cases)
                self.assertEqual({method(entry) for entry in plan if entry["exclusive"]}, {
                    "test_determinism_across_serial_and_spawn_workers",
                    "test_simultaneous_publication_and_real_filesystem_failure",
                })
                self.assertEqual({method(entry) for entry in plan if not entry["exclusive"] and entry["weight"] == 2},
                                 {"test_seed_count_and_per_type_independence"})
        with patch.object(SyntheticDatasetTests, "setUpClass", classmethod(lambda cls: None)):
            entry, = python_plan(cases, 8)
            self.assertTrue(entry["exclusive"])
            self.assertCountEqual(entry["members"], cases)

    def test_explicit_generator_and_native_resource_rules(self):
        for owner in ("test_synthetic_testdata_datamatrix.MatrixWriterTests",
                      "test_synthetic_testdata_qr.QrDatasetTests",
                      "test_generated_special_cases.SpecialCaseGateTests"):
            rule = python_rule(owner, 8)
            self.assertEqual((rule.weight, rule.exclusive, rule.numerical, rule.batch), (2, False, True, False))
            self.assertEqual(python_rule(owner, 1).weight, 1)
        native = python_rule("test_region_decoding.DecodedOverlapTests", 8)
        self.assertEqual((native.weight, native.exclusive, native.numerical), (2, False, False))
        for owner in ("test_native_build.AndroidSetupTests", "test_special_case_corpus.SpecialCaseCorpusTests",
                      "test_synthetic_testdata.SyntheticDatasetTests", "test_region_decoding.RegionDecodingTests",
                      "test_region_decoding.FutureUnreviewedClass"):
            with self.subTest(owner=owner):
                rule = python_rule(owner, 8)
                self.assertEqual((rule.weight, rule.exclusive), (8, True))


class FunctionalRustPhaseTests(PhaseFixture):
    def test_real_libtest_defaults_to_parallel_and_isolates_exact_exceptions(self):
        rustc = os.environ.get("RUSTC")
        if not rustc:
            try:
                rustc = str(toolchain_dir(STABLE) / "bin/rustc")
            except ValueError:
                self.skipTest("tiny libtest fixture requires an existing pinned rustc or explicit RUSTC")
        source = self.file("phase_harness.rs", """
            use std::sync::Barrier;

            static PAIR: Barrier = Barrier::new(2);
            fn rendezvous() {
                if std::env::var_os("BARRY_FIXTURE_OVERLAP").is_some() {
                    PAIR.wait();
                }
            }
            #[test] fn a_new_case() {
                rendezvous();
                println!("capture start: {}", "é".repeat(3000));
                if std::env::var_os("PHASE_FIXTURE_AMBIGUOUS_CAPTURE").is_some() {
                    println!("failures:");
                }
                panic!("fixture assertion");
            }
            #[test] fn b_new_case() { rendezvous(); }
            mod execution { mod native { mod tests {
                #[test] fn parked_lanes_complete_repeated_samples_expiry_reuse_and_shutdown() {}
                #[test] fn sampled_rows_match_unpartitioned_global_coordinates_across_tiles() {}
            } } }
            mod pdf417 { mod search { mod tests {
                #[test] fn future_absolute_deadline_interrupts_actual_source_work() {}
                #[test] fn future_absolute_deadline_interrupts_actual_source_work_extended() {}
            } } }
            #[test] #[ignore = "must remain ignored"] fn ignored() { panic!("unexpectedly ran ignored case"); }
            """)
        harness = self.root / "phase-harness"
        compile_result = subprocess.run([rustc, "--test", str(source), "-o", str(harness)], cwd=self.root,
                                        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
        self.assertEqual(compile_result.returncode, 0, compile_result.stdout)
        launcher = self.file("cargo", f"#!{sys.executable}\n" + dedent(f"""
            import os
            import subprocess
            import sys
            assert sys.argv[1:8] == ['test', '--locked', '--offline', '-p', 'barry', '--lib', '--'], sys.argv
            env = os.environ.copy()
            env.pop('BARRY_FIXTURE_OVERLAP', None)
            env.pop('RUST_TEST_NOCAPTURE', None)
            env['RUST_BACKTRACE'] = '0'
            if 'a_new_case' in sys.argv and '--test-threads=4' in sys.argv:
                env['BARRY_FIXTURE_OVERLAP'] = '1'
            sys.exit(subprocess.run([{str(harness)!r}, *sys.argv[8:]], env=env, timeout=5).returncode)
            """))
        launcher.chmod(0o755)
        from container_test_reports import validate_phase_detail

        isolated = "pdf417::search::tests::future_absolute_deadline_interrupts_actual_source_work"
        all_ids = None
        for budget, counts in ((2, (1, 1, 1)), (8, (4, 2, 1))):
            with self.subTest(budget=budget):
                sliced, log = self.run_phase("rust", "integration", budget, 1, "--cargo", str(launcher))
                parallel, wide, serial = sliced["planned"]
                self.assertEqual([entry["key"] for entry in sliced["planned"]], ["parallel", "wide", "serial"])
                self.assertEqual(tuple(entry["threads"] for entry in sliced["planned"]), counts)
                self.assertEqual(serial["members"], [isolated])
                self.assertCountEqual(parallel["members"], ["a_new_case", "b_new_case", "ignored", isolated + "_extended"])
                self.assertTrue(all(ident.startswith("execution::native::tests::") for ident in wide["members"]))
                self.assertEqual(sliced["enumeration"]["argv"][-3:], ["--list", "--format", "terse"])
                self.assertGreaterEqual(sliced["enumeration"]["elapsed_ms"], 0)
                self.assertEqual([row["returncode"] for row in sliced["children"]], [101, 0, 0])
                self.assertGreaterEqual(sliced["children"][0]["elapsed_ms"], 0)
                self.assertIn("fixture assertion", log)
                self.assertIn("[rust/parallel] test ignored ... ignored", log)
                self.assertLess(log.index("[rust/wide] finished:"), log.index(f"[rust/serial] test {isolated}"))
                validate_phase_detail(sliced, "rust", "integration", budget, 1)
                all_ids = self.cases(sliced)
                self.assertEqual(len(all_ids), 7)
                panic = all_ids["a_new_case"]["reason"]
                self.assertIn("capture start:", panic)
                self.assertIn("[truncated]", panic)
                self.assertIn("fixture assertion", panic)
                self.assertLessEqual(len(panic.encode("utf-8")), 4096)
                self.assertTrue(all("elapsed_ms" not in row for row in all_ids.values()))
                self.assertNotIn("reason", all_ids["b_new_case"])
                self.assertEqual(all_ids["ignored"]["status"], "ignored")
                self.assertEqual(all_ids[isolated + "_extended"]["status"], "passed")
        inline, _ = self.run_phase("rust", "integration", 1, 1, "--cargo", str(launcher))
        self.assertNotIn("enumeration", inline)
        self.assertEqual(inline["children"][0]["argv"][-1], "--test-threads=1")
        inline_ids = self.cases(inline)
        self.assertEqual({key: row["status"] for key, row in inline_ids.items()},
                         {key: row["status"] for key, row in all_ids.items()})
        self.assertIn("fixture assertion", inline_ids["a_new_case"]["reason"])
        ambiguous, _ = self.run_phase("rust", "integration", 1, 1, "--cargo", str(launcher),
                                      env={"PHASE_FIXTURE_AMBIGUOUS_CAPTURE": "1"})
        self.assertNotIn("reason", self.cases(ambiguous)["a_new_case"])
        self.assertIn("fixture assertion", ambiguous["children"][0]["excerpt"])


class FunctionalNodePhaseTests(PhaseFixture):
    def test_file_partition_matches_public_inventory_in_each_budget(self):
        inventory = json.loads((ROOT / "tests/suite-inventory.json").read_text(encoding="utf-8"))["node"]
        for budget in (1, 2, 8):
            with self.subTest(budget=budget):
                neutral, worker, observer = node_plan(inventory, budget)
                self.assertEqual(set(neutral["members"]), NODE_NEUTRAL)
                self.assertEqual((neutral["concurrency"], worker["concurrency"], observer["concurrency"]),
                                 (min(budget, 3), 1, 1))
                self.assertEqual((worker["members"], observer["members"]), tuple([file] for file in NODE_EXCLUSIVE))
                self.assertCountEqual(neutral["members"] + worker["members"] + observer["members"], inventory)

    def test_actual_node_tap_failure_preserves_isolated_file_verdicts(self):
        try:
            node = resolve_node()
        except ValueError as exc:
            self.skipTest(str(exc))
        self.file("tests/test_placeholder.py", "# Only needed for the inventory.\n")
        self.inventory(["test_placeholder"])
        source_inventory = ROOT / "tests/suite-inventory.json"
        target_inventory = self.root / "tests/suite-inventory.json"
        inventory = json.loads(target_inventory.read_text(encoding="utf-8"))
        inventory["node"] = json.loads(source_inventory.read_text(encoding="utf-8"))["node"]
        failed_file = "tests/browser_api_values.test.mjs"
        for file in inventory["node"]:
            if file == failed_file:
                body = dedent("""
                    test('parent', async t => {
                        await t.test('same title', () => assert.fail('ordinary neutral assertion'));
                    });
                    test('skipped fixture', { skip: 'not available' }, () => assert.fail('unexpected execution'));
                    test('todo fixture', { todo: 'known shortfall' }, () => assert.fail('not ready'));
                    // Report explicit cancellation without relying on process
                    // idleness while the test runner still has an IPC channel.
                    const controller = new AbortController();
                    test('cancelled fixture', { signal: controller.signal }, () => {
                        controller.abort(new Error('fixture requested abort'));
                    });
                    """)
            else:
                body = "test('same title', () => assert.ok(true));"
            self.file(file, f"import test from 'node:test';\nimport assert from 'node:assert/strict';\n{body}\n")
        target_inventory.write_text(json.dumps(inventory), encoding="utf-8")
        marker = self.root / "ambient-preload-ran"
        preload = self.file("ambient preload.cjs",
                            f"require('node:fs').writeFileSync({json.dumps(str(marker))}, 'loaded');\n")
        report, log = self.run_phase("node", "unit", 2, 1, "--node", str(node),
                                     env={"NODE_OPTIONS": f'--require "{preload}"'})
        self.assertFalse(marker.exists(), "Node test shards executed an ambient preload")
        self.assertEqual([row["verdict"] for row in report["children"]], [1, 0, 0])
        for entry, row in zip(report["planned"], report["children"]):
            self.assertEqual(row["argv"][-len(entry["members"]):], entry["members"])
            self.assertGreaterEqual(row["counts"]["tests"], len(entry["members"]))
        neutral = report["children"][0]
        self.assertEqual(neutral["counts"]["tests"], len(report["planned"][0]["members"]) + 4)
        rows = [row for row in neutral["cases"] if row["id"] == "same title"]
        self.assertCountEqual([row["file"] for row in rows], report["planned"][0]["members"])
        failed = next(row for row in rows if row["file"] == failed_file)
        self.assertEqual((failed["status"], failed["nesting"]), ("failed", 1))
        self.assertIn("ordinary neutral assertion", failed["reason"])
        self.assertIn("browser_api_values.test.mjs", failed["stack"])
        self.assertGreaterEqual(failed["elapsed_ms"], 0)
        self.assertTrue(all(row["status"] == "passed" for row in rows if row["file"] != failed_file))
        parent = next(row for row in neutral["cases"] if row["id"] == "parent")
        self.assertTrue(parent["wrapper"])
        outcomes = {row["id"]: row for row in neutral["cases"]}
        self.assertEqual((neutral["counts"]["skipped"], neutral["counts"]["todo"], neutral["counts"]["cancelled"]),
                         (1, 1, 1))
        self.assertEqual(outcomes["skipped fixture"]["status"], "skipped")
        self.assertEqual(outcomes["skipped fixture"]["reason"], "not available")
        self.assertEqual(outcomes["todo fixture"]["status"], "todo")
        self.assertIn("known shortfall", outcomes["todo fixture"]["reason"])
        self.assertEqual(outcomes["cancelled fixture"]["status"], "cancelled")
        self.assertIn("fixture requested abort", outcomes["cancelled fixture"]["reason"])
        self.assertIn("ordinary neutral assertion", log)

    @unittest.skipUnless(os.name == "posix", "uses the child process's signal exit")
    def test_signaled_file_retains_shard_diagnostic_instead_of_an_ordinary_failure(self):
        try:
            node = resolve_node()
        except ValueError as exc:
            self.skipTest(str(exc))
        self.file("tests/test_placeholder.py", "# Only needed for the inventory.\n")
        self.inventory(["test_placeholder"])
        self.file("tests/browser_api_values.test.mjs", """
            import test from 'node:test';
            test('signal before completion', () => process.kill(process.pid, 'SIGTERM'));
            """)
        report, log = self.run_phase("node", "unit", 2, 2, "--node", str(node))
        child, = report["children"]
        self.assertEqual((child["returncode"], child["verdict"], child["state"]), (1, 2, "error"))
        self.assertIn("SIGTERM", child["excerpt"])
        self.assertLessEqual(len(child["excerpt"].encode("utf-8")), 4096)
        self.assertIn("SIGTERM", log)


if __name__ == "__main__":
    unittest.main()
