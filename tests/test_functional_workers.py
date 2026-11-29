# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import functional_workers as functional


class WorkerBudgetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.sysfs = self.root / "cpu"
        self.pmu = self.root / "pmu"
        self.proc = self.root / "proc"
        self.mount = self.root / "quota mount"

    def put(self, path, contents):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)

    def siblings(self, pairs, capacities=None):
        for index, pair in enumerate(pairs):
            for cpu in pair:
                self.put(self.sysfs / f"cpu{cpu}/topology/thread_siblings_list", ",".join(map(str, pair)))
                if capacities:
                    self.put(self.sysfs / f"cpu{cpu}/cpu_capacity", str(capacities[index]))

    def linux(self, allowed):
        with (patch.object(functional.sys, "platform", "linux"),
              patch.object(functional.os, "sched_getaffinity", return_value=set(allowed), create=True)):
            return functional.resolve_workers(cpu_root=self.sysfs, pmu_root=self.pmu, proc_root=self.proc)

    def membership(self, member, root, *, v1=False):
        mountpoint = str(self.mount).replace(" ", "\\040")
        kind = "cgroup cgroup rw,cpu,cpuacct" if v1 else "cgroup2 cgroup rw"
        self.put(self.proc / "mountinfo", f"42 12 0:31 {root} {mountpoint} rw - {kind}\n")
        membership = "3:cpu,cpuacct:" if v1 else "0::"
        self.put(self.proc / "cgroup", membership + member + "\n")

    def test_capacity_tier_and_smallest_v2_ancestor_quota(self):
        self.siblings([(i, i + 8) for i in range(8)], [200] * 4 + [100] * 4)
        self.membership("/team/service/job", "/team")
        self.put(self.mount / "service/job/cpu.max", "max 100000\n")
        self.put(self.mount / "service/cpu.max", "300000 100000\n")
        self.put(self.mount / "cpu.max", "max 100000\n")
        budget = self.linux(range(16))
        self.assertEqual((budget["workers"], budget["tier_cpus"], budget["quota"]), (3, 4, "3"))
        for quota, workers, shown in (("200000 100000", 2, "2"), ("150000 100000", 2, "3/2"),
                                      ("20000 100000", 1, "1/5"), ("max 100000", 4, "unlimited")):
            self.put(self.mount / "service/cpu.max", quota)
            with self.subTest(quota=quota):
                budget = self.linux(range(16))
                self.assertEqual((budget["workers"], budget["quota"]), (workers, shown))
                self.assertEqual(budget["smoke_workers"], 1 if shown == "3/2" else workers)
                self.assertEqual(budget["affinity"], list(range(16)))
                self.assertIn("cpu_capacity", budget["tier_source"])

    def test_v1_namespace_root_and_finite_leaf_under_unlimited_ancestor(self):
        self.membership("/job", "/outside/delegated", v1=True)
        for directory, amount, period in (("job", "1500", "1000"), (".", "-1", "250")):
            self.put(self.mount / directory / "cpu.cfs_quota_us", amount)
            self.put(self.mount / directory / "cpu.cfs_period_us", period)
        budget = self.linux(range(6))
        self.assertEqual((budget["workers"], budget["tier_cpus"], budget["quota"]), (2, 6, "3/2"))
        self.membership("/", "/outside/delegated", v1=True)
        self.assertEqual(self.linux(range(6))["quota"], "unlimited")
        self.put(self.mount / "cpu.cfs_quota_us", "500")
        self.assertEqual(self.linux(range(6))["workers"], 2)

    def test_missing_topology_falls_back_to_allowed_logical_cpus(self):
        with patch.object(functional.os, "cpu_count", return_value=80):
            budget = self.linux({2, 5, 8, 12, 17, 19})
        self.assertEqual((budget["workers"], budget["quota"]), (6, "unknown"))
        self.assertIn("logical", budget["tier_source"])

    def test_hybrid_masks_must_cover_whole_admitted_partition(self):
        self.siblings([(0, 4), (1, 5), (2,), (3,)])
        self.put(self.pmu / "cpu_core/cpus", "0-1,4-5")
        self.put(self.pmu / "cpu_atom/cpus", "2-3")
        fast = self.linux({1, 2, 3, 4, 5})
        self.assertEqual(fast["workers"], 2)
        self.assertIn("cpu_core/cpus", fast["tier_source"])
        for slow in ("2", "2-4", "2-,3"):
            self.put(self.pmu / "cpu_atom/cpus", slow)
            with self.subTest(slow=slow):
                self.assertEqual(self.linux(range(6))["workers"], 4)

    def test_darwin_tier_then_physical_then_process_count(self):
        def sysctl(args, **_):
            if args[-1] not in keys:
                raise subprocess.CalledProcessError(1, args)
            return str(keys[args[-1]]).encode("ascii")

        with (patch.object(functional.sys, "platform", "darwin"),
              patch.object(functional.subprocess, "check_output", side_effect=sysctl),
              patch.object(functional.os, "process_cpu_count", return_value=12, create=True)):
            for keys, expected in (({"hw.perflevel0.physicalcpu": 4, "hw.physicalcpu": 8}, 4),
                                   ({"hw.perflevel0.physicalcpu": 0, "hw.physicalcpu": 8}, 8), ({}, 12)):
                with self.subTest(keys=keys):
                    self.assertEqual(functional.resolve_workers()["workers"], expected)

    def test_unknown_process_count_is_never_zero(self):
        with (patch.object(functional.sys, "platform", "other"),
              patch.object(functional.os, "process_cpu_count", return_value=None, create=True)):
            self.assertEqual(functional.resolve_workers()["workers"], 1)


class AdmissionTests(unittest.TestCase):
    def test_waiting_shared_resource_does_not_block_a_fitting_neighbor(self):
        overlap = threading.Barrier(2, timeout=5)
        finished = threading.Event()

        def first():
            overlap.wait()
            finished.set()
            return "first"

        def browser_next():
            self.assertTrue(finished.is_set())
            return "second"

        def independent():
            overlap.wait()
            return "independent"

        jobs = [functional.Job("browser-a", first, resources=("browser",)),
                functional.Job("browser-b", browser_next, resources=("browser",)),
                functional.Job("native", independent)]
        with patch("builtins.print"):
            self.assertEqual(functional.run_jobs(jobs, 2, label="test"), ["first", "second", "independent"])

    def test_timing_observes_failed_and_drained_jobs_not_unadmitted_work(self):
        overlapping = threading.Barrier(2, timeout=5)
        cancelled = threading.Event()
        drained = threading.Event()
        coordinator = threading.get_ident()
        observations = []

        def fail():
            overlapping.wait()
            raise RuntimeError("owner failed")

        def drain():
            overlapping.wait()
            self.assertTrue(cancelled.wait(5))
            drained.set()

        def observe(key, elapsed_ms):
            self.assertEqual(threading.get_ident(), coordinator)
            self.assertGreaterEqual(elapsed_ms, 0)
            observations.append(key)

        jobs = [functional.Job("failed", fail), functional.Job("drained", drain),
                functional.Job("pending", lambda: self.fail("admitted after failure"))]
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "owner failed"):
            functional.run_jobs(jobs, 2, label="test", on_cancel=cancelled.set, on_timing=observe)
        self.assertEqual(observations, ["failed", "drained"])
        self.assertTrue(drained.is_set())

    def test_single_oversized_session_uses_all_credits_and_runs_alone(self):
        order = []
        with patch("builtins.print") as progress:
            functional.run_jobs([functional.Job("wide", lambda: order.append("wide"), weight=3),
                                 functional.Job("narrow", lambda: order.append("narrow"))], 2, label="test")
        self.assertEqual(order, ["wide", "narrow"])
        progress.assert_any_call("functional test start wide (credits=3)", flush=True)

    def test_exclusive_waiter_blocks_later_readers_and_cancellation_permits_cleanup(self):
        gate = functional.SharedGate()
        events = []

        def visit(name, exclusive):
            with gate.hold(exclusive=exclusive):
                events.append(name)

        with gate.hold():
            writer = threading.Thread(target=visit, args=("finite", True), daemon=True)
            writer.start()
            with gate._changed:
                self.assertTrue(gate._changed.wait_for(lambda: gate._writers_waiting == 1, timeout=5))
            reader = threading.Thread(target=visit, args=("unlimited", False), daemon=True)
            reader.start()
            self.assertEqual(events, [])
        writer.join(5)
        reader.join(5)
        self.assertEqual(events, ["finite", "unlimited"])
        gate.cancel()
        with self.assertRaises(functional.AdmissionCancelled), gate.hold():
            self.fail("work admitted after cancellation")
        with gate.hold(exclusive=True, cleanup=True):
            events.append("closed")
        self.assertEqual(events[-1], "closed")
