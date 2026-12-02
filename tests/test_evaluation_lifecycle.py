# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Real child-process lifecycle fixtures; no decoding, models or native builds."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import multiprocessing as mp
from multiprocessing.util import Finalize
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from isolated_worker import IsolatedWorker
from raw_protocol import (ProcessConsumer, manifest_entry, request_options, retained_linked_component_request_options,
                          retained_subtype_request_options)
from test_raw_protocol import WIRE_ECHO

EXECUTION = {"available_cpus": 4, "participant_limit": 2, "pool_helpers": 3,
             "participants_used": 2, "peak_participants": 2}


def ready_info():
    return {"ready": True, "operation": "scan", "protocol_version": 11, "options_contract": 6,
            "supported_symbologies": 0xfee70,
            "execution": {**EXECUTION, "participants_used": 0, "peak_participants": 0}}



def empty_result():
    return {"barcodes": [], "complete": True, "stop_reason": "complete",
            "elapsed_ms": 1.25, "outer_elapsed_ms": 2.5, "localization_ms": 0.5,
            "execution": EXECUTION}


def finish_process(root, delay):
    """Model post-ack multiprocessing finalization, not scanner.close()."""
    root = Path(root)
    (root / "finalizing").touch()
    time.sleep(delay)
    (root / "finalized").touch()


class LifecycleSession:
    """A spawned scanner with independently observable construction and teardown."""
    def __init__(self, target, *, root, close_mode="ok", initialize=None):
        self.root = Path(root)
        self.close_mode = close_mode
        self.calls = 0
        self.ready_info = ready_info()
        if close_mode in ("finalize", "finalize_hang"):
            Finalize(None, finish_process,
                     args=(str(self.root), 2 if close_mode == "finalize" else 30),
                     exitpriority=0)
        if initialize is not None:
            initialize.wait(30)
        (self.root / "initialized").write_text(str(os.getpid()))

    def scan(self, pixels, width, height, stride, *, budget_ms=100, max_regions=32,
             symbology_mask=None, ean_upc_subtypes=15, supplement_policy=0,
             itf_subtypes=7, itf_min_length=0, itf_max_length=-1, **physical):
        self.calls += 1
        (self.root / "scanned").write_text(str(self.calls))
        return {**empty_result(), "worker_pid": os.getpid(), "calls": self.calls,
                "budget_ms": budget_ms, "max_regions": max_regions,
                "request_options": request_options(budget_ms, symbology_mask, ean_upc_subtypes,
                                                   supplement_policy, max_regions, itf_subtypes=itf_subtypes,
                                                   itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                                                   **physical)}

    def close(self):
        (self.root / "closing").touch()
        if self.close_mode == "raise":
            raise RuntimeError("owned fixture close failed")
        if self.close_mode == "exit":
            os._exit(0)
        if self.close_mode == "nonzero":
            os._exit(7)
        if self.close_mode == "hang":
            time.sleep(30)
        (self.root / "closed").touch()



def nested_command(root):
    """An actual supervised consumer whose descendant ignores graceful stop."""
    root = Path(root)
    descendant_ready = root / "descendant-ready"
    descendant_code = (
        "import signal,time\nfrom pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(descendant_ready)!r}).touch()\n"
        "time.sleep(60)\n"
    )
    response = empty_result()
    code = (
        "import json,os,subprocess,sys,time\nfrom pathlib import Path\n"
        f"child=subprocess.Popen([sys.executable,'-u','-c',{descendant_code!r}])\n"
        f"while not Path({str(descendant_ready)!r}).exists(): time.sleep(0.005)\n"
        f"Path({str(root / 'pids.json')!r}).write_text(json.dumps({{"
        "'consumer':os.getpid(),'descendant':child.pid,'owner':os.getppid(),"
        "'group':os.getpgrp(),'descendant_group':os.getpgid(child.pid)}))\n"
        f"print({json.dumps(ready_info())!r},flush=True)\n"
        "for line in sys.stdin:\n"
        "    fields=line.rstrip('\\n').split('\\t')\n"
        f"    response=json.loads({json.dumps(response)!r})\n"
        + WIRE_ECHO + "    print(json.dumps(response),flush=True)\n"
    )
    return [sys.executable, "-u", "-c", code, "--ready"]


class InheritedConsumerSession:
    def __init__(self, target, *, root):
        self.root = Path(root)
        self.consumer = ProcessConsumer(nested_command(root), initialization_timeout=15,
                                        request_timeout=5, own_process_group=False)
        self.ready_info = self.consumer.ready_info

    def scan(self, pixels, width, height, stride, *, budget_ms=100, max_regions=32,
             symbology_mask=None, ean_upc_subtypes=15, supplement_policy=0,
             itf_subtypes=7, itf_min_length=0, itf_max_length=-1, **physical):
        if pixels[0] == 9:
            os._exit(9)
        entry = manifest_entry("current", pixels, width, height, stride, self.root)
        return self.consumer.scan(entry, budget_ms=budget_ms, max_regions=max_regions,
                                  symbology_mask=symbology_mask, ean_upc_subtypes=ean_upc_subtypes,
                                  supplement_policy=supplement_policy, itf_subtypes=itf_subtypes,
                                  itf_min_length=itf_min_length, itf_max_length=itf_max_length, **physical)

    def close(self):
        self.consumer.close()
        # This is unreachable if the nested transport signals its owner group.
        (self.root / "consumer-joined").write_text(str(self.consumer.process.returncode))


class IsolatedWorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="barry-worker-lifecycle-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        Image.new("L", (2, 1), 1).save(self.root / "normal.png")
        Image.new("L", (2, 1), 9).save(self.root / "crash.png")

    def worker(self, *, close_mode="ok", initialize=None, acknowledged=True, root=None):
        root = self.root if root is None else root
        root.mkdir(exist_ok=True)
        worker = IsolatedWorker(
            "rust", self.root,
            factory=partial(LifecycleSession, root=root, close_mode=close_mode,
                            initialize=initialize),
            require_shutdown_ack=acknowledged)
        self.addCleanup(worker.close, force=True)
        return worker

    def assert_reaped(self, worker, exitcode=0):
        self.assertTrue(worker.closed)
        self.assertFalse(worker.process.is_alive())
        self.assertEqual(worker.process.exitcode, exitcode)
        worker.process.join(timeout=0)

    def test_ready_is_explicit_without_warmup_and_normal_close_acknowledges(self):
        worker = self.worker()
        worker.wait_ready(15)
        self.assertTrue(worker.ready)
        self.assertTrue((self.root / "initialized").exists())
        self.assertFalse((self.root / "scanned").exists())
        record = worker.scan({"filename": "normal.png", "budget_ms": 500, "max_regions": 32}, 5)
        self.assertEqual((record["budget_ms"], record["max_regions"]), (500, 32))
        worker.close()
        self.assertTrue(worker.shutdown_acknowledged)
        self.assertIsNone(worker.shutdown_error)
        self.assertTrue((self.root / "closed").exists())
        self.assert_reaped(worker)
        worker.close()
        self.assertTrue(worker.shutdown_acknowledged)

    def test_exact_options_cross_spawn_without_truth_and_invalid_call_keeps_owner(self):
        worker = self.worker()
        worker.wait_ready(15)
        for budget, mask, subtypes, policy, itf, lower, upper, qr, pdf, databar, linked in (
                (2**64 - 1, 0, 0, 2, 0, 0, 0, 1, 0, 4, 0),
                (1001, 0x42e70, 15, 1, 2, 5, 5, 4, 1, 64, 1),
                (0, 0x20000, 8, 3, 7, 2**31 - 1, -1, 7, 2, 127, 0)):
            record = worker.scan({"filename": "normal.png", "budget_ms": budget,
                                  "symbology_mask": mask, "max_regions": 7,
                                  "ean_upc_subtypes": subtypes, "supplement_policy": policy,
                                  "itf_subtypes": itf, "itf_min_length": lower, "itf_max_length": upper,
                                  "qr_subtypes": qr, "pdf417_subtypes": pdf, "databar_subtypes": databar,
                                  "databar_read_linked_component": linked,
                                  "expected": "not-transmitted"}, 5)
            self.assertEqual(record["request_options"], {
                "protocol_version": 11, "options_contract": 6, "budget_ms": budget,
                "enabled_mask": mask, "max_regions": 7, "ean_upc_subtypes": subtypes,
                "supplement_policy": policy, "itf_subtypes": itf,
                "itf_min_length": lower, "itf_max_length": upper,
                "qr_subtypes": qr, "pdf417_subtypes": pdf, "databar_subtypes": databar,
                "databar_read_linked_component": linked})
            self.assertEqual(record["owner_pid"], worker.process.pid)
            self.assertGreaterEqual(record["admission_finished"], record["admission_started"])
        for options in ({"budget_ms": 2**64}, {"symbology_mask": 0x3fff0}, {"budget_ms": True},
                        {"symbology_mask": 0, "supplement_policy": 5}, {"itf_subtypes": 8},
                        {"itf_max_length": False}, {"itf_min_length": 5, "itf_max_length": 4},
                        {"symbology_mask": 0, "qr_subtypes": 8},
                        {"symbology_mask": 0, "pdf417_subtypes": True},
                        {"symbology_mask": 0, "databar_subtypes": 128},
                        {"symbology_mask": 0, "databar_read_linked_component": False},
                        {"symbology_mask": 0, "databar_read_linked_component": 2}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                worker.scan({"filename": "normal.png", **options}, 5)
        self.assertFalse(worker.closed)
        self.assertEqual(worker.scan({"filename": "normal.png"}, 5)["calls"], 4)

    def test_worker_rejects_old_or_truth_bearing_packets_before_image_work(self):
        for packet in ({"filename": "normal.png"},
                       {"filename": "normal.png", "sha512": None, "budget_ms": 500,
                        "symbology_mask": 65535, "max_regions": 32, "protocol_version": 5},
                       {"filename": "normal.png", "sha512": None, "budget_ms": 500,
                        "enabled_mask": 0x3fff0, "ean_upc_subtypes": 15, "supplement_policy": 0,
                        "max_regions": 32, "protocol_version": 7},
                       {"filename": "normal.png", "sha512": None,
                        **retained_subtype_request_options(500, 0x7ee70, 15, 0, 32)},
                       {"filename": "normal.png", "sha512": None,
                        **retained_linked_component_request_options(500, 0x7ee70, 15, 0, 32)},
                       {"filename": "normal.png", "sha512": None,
                        **request_options(500, 0x7ee70, 15, 0, 32),
                        "expected": "must-not-enter-scanner"}):
            with self.subTest(packet=packet):
                worker = self.worker()
                worker.wait_ready(15)
                worker.connection.send(packet)
                message = worker._receive(time.monotonic() + 5)
                self.assertEqual(message["kind"], "fatal")
                self.assertIn("invalid protocol11 worker request", message["error"])
                worker.close(force=True)
                self.assertFalse(worker.process.is_alive())
                self.assertFalse((self.root / "scanned").exists())

    def test_malformed_itf_options_are_rejected_before_image_and_owner_is_reusable(self):
        worker = self.worker()
        worker.wait_ready(15)
        options = request_options(500, 0, 15, 0, 32)
        worker.connection.send({**options, "filename": "missing.png", "sha512": None,
                                "itf_min_length": 5, "itf_max_length": 4})
        reply = worker._receive(time.monotonic() + 5)
        self.assertEqual(reply["record"]["error_kind"], "validation")
        self.assertIn("invalid ITF selection", reply["record"]["error"])
        self.assertFalse((self.root / "scanned").exists())
        record = worker.scan({"filename": "normal.png", "itf_subtypes": 2, "itf_max_length": 0}, 5)
        self.assertEqual(record["owner_pid"], worker.process.pid)
        self.assertEqual(record["calls"], 1)
        self.assertEqual(record["request_options"]["itf_max_length"], 0)

    def test_delayed_process_finalization_exits_cleanly_after_session_ack(self):
        worker = self.worker(close_mode="finalize")
        worker.wait_ready(15)
        worker.close()
        self.assert_reaped(worker)
        self.assertTrue(worker.shutdown_acknowledged)
        self.assertIsNone(worker.shutdown_error)
        self.assertTrue((self.root / "closed").exists())
        self.assertTrue((self.root / "finalized").exists())

    def test_hung_process_finalization_fails_even_after_session_ack(self):
        worker = self.worker(close_mode="finalize_hang")
        worker.wait_ready(15)
        started = time.monotonic()
        worker.close()
        self.assertLess(time.monotonic() - started, 12)
        self.assertTrue(worker.shutdown_acknowledged)
        self.assertIsNotNone(worker.shutdown_error)
        self.assertTrue(worker.closed)
        self.assertFalse(worker.process.is_alive())
        self.assertNotEqual(worker.process.exitcode, 0)
        self.assertTrue((self.root / "closed").exists())
        self.assertTrue((self.root / "finalizing").exists())
        self.assertFalse((self.root / "finalized").exists())


    def test_close_exception_is_error_acknowledgment_with_reaped_child(self):
        worker = self.worker(close_mode="raise")
        worker.wait_ready(15)
        # A successful call cannot conceal an independently failed teardown.
        self.assertNotIn("error", worker.scan({"filename": "normal.png"}, 5))
        worker.close()
        self.assertTrue(worker.shutdown_acknowledged)
        self.assertIn("owned fixture close failed", worker.shutdown_error)
        self.assertTrue((self.root / "closing").exists())
        self.assertFalse((self.root / "closed").exists())
        self.assert_reaped(worker)

    def test_missing_acknowledgment_fails_even_with_zero_exit(self):
        worker = self.worker(close_mode="exit")
        worker.wait_ready(15)
        worker.close()
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertIn("missing worker shutdown acknowledgment", worker.shutdown_error)
        self.assert_reaped(worker)

    def test_nonzero_teardown_is_visible_and_reaped(self):
        worker = self.worker(close_mode="nonzero")
        worker.wait_ready(15)
        worker.close()
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertIn("code 7", worker.shutdown_error)
        self.assert_reaped(worker, 7)

    def test_hung_close_has_bounded_missing_acknowledgment_and_reaps(self):
        worker = self.worker(close_mode="hang")
        worker.wait_ready(15)
        started = time.monotonic()
        worker.close()
        self.assertLess(time.monotonic() - started, 12)
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertIn("timed out after 5 seconds", worker.shutdown_error)
        self.assertTrue(worker.closed)
        self.assertFalse(worker.process.is_alive())
        self.assertIsNotNone(worker.process.exitcode)

    def test_queued_readiness_does_not_restart_original_initialization_deadline(self):
        worker = self.worker()
        self.assertTrue(worker.connection.poll(15), "child never queued readiness")
        deadline = worker.initialization_started + 0.1
        time.sleep(max(0, deadline - time.monotonic()) + 0.02)
        with self.assertRaises(TimeoutError):
            worker.wait_ready(0.1)
        self.assertFalse(worker.ready)
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertTrue(worker.closed)
        self.assertFalse(worker.process.is_alive())
        self.assertFalse((self.root / "scanned").exists())

    def test_both_concurrent_waits_retain_their_individual_spawn_deadlines(self):
        workers = [self.worker(root=self.root / str(index)) for index in range(2)]
        for worker in workers:
            self.assertTrue(worker.connection.poll(15))
        latest_deadline = max(worker.initialization_started + 0.1 for worker in workers)
        time.sleep(max(0, latest_deadline - time.monotonic()) + 0.02)
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(worker.wait_ready, 0.1) for worker in workers]
            for future in futures:
                with self.assertRaises(TimeoutError):
                    future.result(timeout=10)
        self.assertTrue(all(worker.closed and not worker.process.is_alive() for worker in workers))
        self.assertTrue(all(not worker.ready and not worker.shutdown_acknowledged for worker in workers))

    def test_force_close_never_claims_shutdown_acknowledgment(self):
        worker = self.worker()
        worker.wait_ready(15)
        worker.close(force=True)
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertIn("force-closed", worker.shutdown_error)
        self.assertFalse(worker.process.is_alive())

    def test_legacy_scan_still_includes_initialization_in_request_deadline(self):
        release = mp.get_context("spawn").Event()
        worker = self.worker(initialize=release, acknowledged=False)
        record = worker.scan({"filename": "normal.png"}, 0.1)
        self.assertEqual(record["error_kind"], "timeout")
        self.assertFalse(worker.ready)
        self.assertFalse(worker.process.is_alive())
        self.assertFalse((self.root / "scanned").exists())

    def test_legacy_session_reuses_scanner_and_retains_unacknowledged_shutdown(self):
        worker = self.worker(close_mode="raise", acknowledged=False)
        first = worker.scan({"filename": "normal.png"}, 15)
        second = worker.scan({"filename": "normal.png"}, 5)
        self.assertEqual((first["calls"], second["calls"]), (1, 2))
        self.assertEqual(first["worker_pid"], second["worker_pid"])
        worker.close()
        self.assertTrue((self.root / "closing").exists())
        self.assertFalse(worker.shutdown_acknowledged)
        self.assertIsNone(worker.shutdown_error)
        self.assert_reaped(worker)


@unittest.skipUnless(os.name == "posix", "descendant containment requires POSIX process groups")
class ProcessGroupLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="barry-group-lifecycle-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        Image.new("L", (2, 1), 1).save(self.root / "normal.png")
        Image.new("L", (2, 1), 9).save(self.root / "crash.png")

    def assert_process_stopped(self, pid):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            # An adopted zombie cannot execute or retain pipe descriptors; its
            # final wait belongs to the host's reaper, not the tested owner.
            if state.returncode != 0 or not state.stdout.strip() or state.stdout.strip().startswith("Z"):
                return
            time.sleep(0.02)
        self.fail(f"owned process {pid} remained alive after group cleanup")

    def test_inherited_consumer_and_descendant_are_contained_on_normal_force_and_crash(self):
        for mode in ("normal", "force", "crash"):
            with self.subTest(mode=mode):
                root = self.root / mode
                root.mkdir()
                worker = IsolatedWorker("rust", self.root,
                                        factory=partial(InheritedConsumerSession, root=root),
                                        require_shutdown_ack=True)
                self.addCleanup(worker.close, force=True)
                worker.wait_ready(20)
                pids = json.loads((root / "pids.json").read_text())
                self.assertEqual(pids["owner"], worker.process.pid)
                self.assertEqual(pids["group"], worker.process.pid)
                self.assertEqual(pids["descendant_group"], worker.process.pid)
                if mode == "crash":
                    record = worker.scan({"filename": "crash.png"}, 5)
                    self.assertEqual(record["error_kind"], "worker")
                    self.assertEqual(worker.process.exitcode, 9)
                else:
                    worker.close(force=mode == "force")
                self.assertTrue(worker.closed)
                self.assertFalse(worker.process.is_alive())
                self.assert_process_stopped(pids["consumer"])
                self.assert_process_stopped(pids["descendant"])
                if mode == "normal":
                    self.assertEqual((root / "consumer-joined").read_text(), "0")
                    self.assertTrue(worker.shutdown_acknowledged)
                    self.assertIsNone(worker.shutdown_error)
                    self.assertEqual(worker.process.exitcode, 0)
                else:
                    self.assertFalse(worker.shutdown_acknowledged)
                    self.assertIsNotNone(worker.shutdown_error)

    def test_standalone_exiting_group_permission_race_still_contains_descendant(self):
        consumer = ProcessConsumer(nested_command(self.root), initialization_timeout=15,
                                   request_timeout=5)
        self.addCleanup(consumer.close, force=True)
        pids = json.loads((self.root / "pids.json").read_text())
        killpg = os.killpg
        initial = True

        def exiting_group(pid, sig):
            nonlocal initial
            if initial:
                initial = False
                raise PermissionError(1, "group owner is exiting")
            return killpg(pid, sig)

        with patch("raw_protocol.os.killpg", side_effect=exiting_group):
            consumer.close(force=True)
        self.assertTrue(consumer._closed)
        self.assertIsNotNone(consumer.process.returncode)
        self.assertFalse(consumer._reader.is_alive())
        self.assertTrue(consumer.process.stdout.closed)
        self.assert_process_stopped(pids["consumer"])
        self.assert_process_stopped(pids["descendant"])

    def test_standalone_persistent_permission_failure_is_observable_and_cleanup_remains_retryable(self):
        consumer = ProcessConsumer(nested_command(self.root), initialization_timeout=15,
                                   request_timeout=5)
        self.addCleanup(consumer.close, force=True)
        pids = json.loads((self.root / "pids.json").read_text())
        with patch("raw_protocol.os.killpg", side_effect=PermissionError(1, "not permitted")):
            with self.assertRaises(PermissionError):
                consumer.close()
        self.assertFalse(consumer._closed)
        consumer.close(force=True)
        self.assertTrue(consumer._closed)
        self.assertFalse(consumer._reader.is_alive())
        self.assertTrue(consumer.process.stdout.closed)
        self.assert_process_stopped(pids["consumer"])
        self.assert_process_stopped(pids["descendant"])

    def test_standalone_consumers_retain_default_separate_group_sweeps(self):
        for force in (False, True):
            with self.subTest(force=force):
                root = self.root / str(force)
                root.mkdir()
                consumer = ProcessConsumer(nested_command(root), initialization_timeout=15,
                                           request_timeout=5)
                self.addCleanup(consumer.close, force=True)
                pids = json.loads((root / "pids.json").read_text())
                self.assertEqual(pids["group"], consumer.process.pid)
                self.assertEqual(pids["descendant_group"], consumer.process.pid)
                self.assertNotEqual(pids["group"], os.getpgrp())
                consumer.close(force=force)
                self.assertIsNotNone(consumer.process.returncode)
                self.assertFalse(consumer._reader.is_alive())
                self.assertTrue(consumer.process.stdout.closed)
                self.assert_process_stopped(pids["consumer"])
                self.assert_process_stopped(pids["descendant"])



if __name__ == "__main__":
    unittest.main()
