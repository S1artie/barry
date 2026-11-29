# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Desktop ownership and scheduling; native product tests are separately gated."""
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

import barry
from barry.native import BackendInfo, platform_key, library_path
from barry_gui.model import AnalysisKey, DesktopState, Frame, Settings, sorted_images
from barry_gui.worker import ScanWorker, LatestIo


def pixel_frame(frame_id, pixel):
    return Frame(frame_id, barry.GrayFrame.packed(pixel, width=1, height=1))


class ReadyEngine:
    """Public ready values for controlled worker scheduling, not a native scan."""
    backend_info = BackendInfo(Path("/controlled/libbarry"), "linux-x86_64", 14, 5, 0x7ee70)
    execution_info = barry.ExecutionInfo(2, 1, 0, 0, 0)


def await_event(worker, kind, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for event in worker.poll():
            if event.kind == kind:
                return event
        threading.Event().wait(0.002)
    raise AssertionError(f"No {kind} event")


class DesktopStateTests(unittest.TestCase):
    def test_exact_analyzed_frame_independent_of_preview(self):
        state = DesktopState()
        analyzed = pixel_frame(1, b"\x10")
        preview = pixel_frame(2, b"\x20")
        key = AnalysisKey(state.session, state.generation, state.settings, analyzed.id)
        state.source = preview
        self.assertTrue(state.accept(key, analyzed, "result"))
        self.assertIs(state.analyzed, analyzed)
        self.assertIs(state.source, preview)
        self.assertFalse(state.accept(key, analyzed, "repeated"))
        state.invalidate()
        self.assertIsNone(state.result)
        self.assertIsNone(state.analyzed)
        self.assertFalse(state.accept(key, analyzed, "stale"))

    def test_every_request_identity_matters(self):
        state = DesktopState()
        frame = pixel_frame(9, b"x")
        for key in (AnalysisKey(1, 0, state.settings, 9),
                    AnalysisKey(0, 1, state.settings, 9),
                    AnalysisKey(0, 0, Settings("regions"), 9),
                    AnalysisKey(0, 0, state.settings, 8)):
            self.assertFalse(state.accept(key, frame, "bad"))

    def test_empty_subset_clears_source_reference_result(self):
        state = DesktopState()
        state.path = Path("one.png")
        state.files = [state.path]
        state.source = state.analyzed = pixel_frame(1, b"x")
        state.references = ("old",)
        state.result = "old"
        self.assertEqual(state.filter_files("Failed", None), [])
        self.assertIsNone(state.path)
        self.assertIsNone(state.source)
        self.assertIsNone(state.result)
        self.assertEqual(state.references, ())
        self.assertIsNone(state.neighbor(1))

    def test_sorted_navigation_is_clamped_and_no_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("z.png", "A.jpg", "b.AVIF", "ignored.txt")]
            for path in paths:
                path.touch()
            state = DesktopState()
            state.files = sorted_images(paths)
            state.filter_files("All", None)
            self.assertEqual([p.name for p in state.visible_files], ["A.jpg", "b.AVIF", "z.png"])
            self.assertEqual(state.neighbor(1).name, "A.jpg")
            state.path = state.visible_files[-1]
            self.assertEqual(state.neighbor(1), state.path)
            self.assertIsNone(state.result)

    def test_independent_unlimited_and_finite_settings(self):
        self.assertIsNone(Settings("detect").budget_ms)
        self.assertEqual(Settings("regions", 5000, 128).max_regions, 128)
        for args in (("bad", None, 32), ("detect", -1, 32), ("regions", 1 << 64, 32),
                     ("detect", 0, 32), ("detect", False, 32), ("detect", None, 129)):
            with self.assertRaises(ValueError):
                Settings(*args)


@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust", "requires the selected native library")
class NativeWorkerTests(unittest.TestCase):
    def test_real_worker_uses_offset_padded_frame_and_keeps_result_after_close(self):
        from fixtures import render
        image, _ = render("9780201379624", 1.5, 17, size=(281, 211), center=(140, 105))
        with image:
            pixels = image.tobytes()
            width, height = image.size
        stride, offset = width + 7, 3
        parent = bytearray(offset + (height - 1) * stride + width)
        for row in range(height):
            start = offset + row * stride
            parent[start:start + width] = pixels[row * width:(row + 1) * width]
        frame = Frame(8, barry.GrayFrame.from_buffer(memoryview(parent)[offset:],
                      width=width, height=height, stride=stride))
        worker = ScanWorker(max_participants=1)
        try:
            ready = await_event(worker, "ready", timeout=30)
            self.assertIsNone(ready.error)
            self.assertTrue(ready.result.is_file())
            settings = Settings(symbologies=barry.SymbologySelection(("EAN_UPC",)))
            worker.reset(1, 1, settings)
            packed = Frame(7, barry.GrayFrame.packed(pixels, width=width, height=height))
            worker.submit(packed)
            packed_event = await_event(worker, "completed", timeout=30)
            self.assertIsNone(packed_event.error)
            key = worker.submit(frame)
            parent[:] = bytes(len(parent))
            window_event = await_event(worker, "completed", timeout=30)
            self.assertIsNone(window_event.error)
            self.assertEqual(window_event.key, key)
            self.assertIs(window_event.frame, frame)
        finally:
            worker.request_close()
            self.assertTrue(worker.closed.wait(30))
        first, = packed_event.result.barcodes
        second, = window_event.result.barcodes
        self.assertEqual(first.text_or_none, "9780201379624")
        self.assertEqual((second.text_or_none, second.corners), (first.text_or_none, first.corners))


class WorkerTests(unittest.TestCase):
    def test_latest_pending_and_native_lifecycle_stay_on_owner(self):
        entered, release = threading.Event(), threading.Event()
        calls, owners = [], []
        class Engine(ReadyEngine):
            def __init__(self):
                owners.append(threading.get_ident())
            def scan_gray(self, data, width, height, stride, *, submitted_at, **options):
                owners.append(threading.get_ident())
                calls.append((data, options, submitted_at))
                if data == b"1":
                    entered.set()
                    if not release.wait(3):
                        raise RuntimeError("test gate not released")
                return data
            def find_regions_gray(self, *args, **kwargs):
                raise AssertionError("wrong operation")
            def close(self):
                owners.append(threading.get_ident())
        worker = ScanWorker(Engine)
        try:
            ready = await_event(worker, "ready")
            self.assertEqual(ready.result, Engine.backend_info.path)
            self.assertEqual(ready.execution, Engine.execution_info)
            worker.reset(1, 2, Settings("detect", None, 7))
            first = pixel_frame(1, b"1")
            before_submit = time.perf_counter()
            worker.submit(first)
            self.assertTrue(entered.wait(3))
            worker.submit(pixel_frame(2, b"2"))
            worker.submit(pixel_frame(3, b"3"))
            after_submit = time.perf_counter()
            release.set()
            event = await_event(worker, "completed")
            if event.frame.id != 3:
                event = await_event(worker, "completed")
            self.assertEqual(event.frame.id, 3)
            self.assertEqual([data for data, _, _ in calls], [b"1", b"3"])
            self.assertTrue(all(before_submit <= started <= after_submit for _, _, started in calls))
            self.assertEqual(calls[0][1], {"budget_ms": None, "max_regions": 7, "symbologies": None})
        finally:
            release.set()
            worker.request_close()
            self.assertTrue(worker.closed.wait(3))
        self.assertEqual(len(set(owners)), 1)
        self.assertNotEqual(owners[0], threading.get_ident())

    def test_equal_reset_invalidates_active_and_close_drains(self):
        entered = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        freed = threading.Event()
        class Engine(ReadyEngine):
            def find_regions_gray(self, data, *args, **kwargs):
                call = 0 if data == b"x" else 1
                entered[call].set()
                if not release[call].wait(3):
                    raise RuntimeError("test gate not released")
                return "geometry"
            def close(self):
                freed.set()
        worker = ScanWorker(Engine)
        try:
            await_event(worker, "ready")
            settings = Settings("regions", 1)
            worker.reset(1, 2, settings)
            worker.submit(pixel_frame(1, b"x"))
            self.assertTrue(entered[0].wait(3))
            worker.reset(1, 2, settings)
            worker.submit(pixel_frame(2, b"y"))
            release[0].set()
            self.assertTrue(entered[1].wait(3))
            self.assertEqual(worker.poll(), [], "pre-reset result was delivered for equal settings")
            worker.request_close()
            self.assertFalse(freed.is_set())
            self.assertFalse(worker.closed.is_set())
        finally:
            for gate in release:
                gate.set()
            worker.request_close()
            self.assertTrue(worker.closed.wait(3))
        self.assertTrue(freed.is_set())
        self.assertFalse(any(event.kind == "completed" for event in worker.poll()))
        self.assertIsNone(worker.submit(pixel_frame(2, b"x")))

    def test_participant_configuration_selection_and_budget_survive_stale_reset(self):
        entered, release = threading.Event(), threading.Event()
        allocations, calls = [], []
        class Engine(ReadyEngine):
            def __init__(self, *, max_participants):
                allocations.append(max_participants)
            def scan_gray(self, data, width, height, stride, *, submitted_at, **options):
                calls.append((data, options))
                if data == b"1":
                    entered.set()
                    release.wait(3)
                return data
            def close(self):
                pass
        worker = ScanWorker(Engine, max_participants=2)
        try:
            await_event(worker, "ready")
            self.assertEqual(calls, [])  # Construction is not image warmup.
            subtypes = ["EAN_13"]
            selection = barry.SymbologySelection(("QR_CODE", "EAN_UPC"),
                                                barry.EanUpcOptions(subtypes, "REQUIRE_2"))
            first = Settings("detect", 5000, 9, selection)
            subtypes.clear()
            worker.reset(1, 1, first)
            worker.submit(pixel_frame(1, b"1"))
            self.assertTrue(entered.wait(3))
            latest = Settings("detect", None, 7, barry.SymbologySelection(()))
            worker.reset(1, 1, latest)
            frame = pixel_frame(2, b"2")
            key = worker.submit(frame)
            release.set()
            event = await_event(worker, "completed")
            self.assertEqual(event.key, key)
            self.assertIs(event.frame, frame)
            self.assertEqual(event.key.settings, latest)
            self.assertEqual(calls, [
                (b"1", {"budget_ms": 5000, "max_regions": 9,
                         "symbologies": barry.SymbologySelection(("QR_CODE", "EAN_UPC"),
                             barry.EanUpcOptions(("EAN_13",), "REQUIRE_2"))}),
                (b"2", {"budget_ms": None, "max_regions": 7, "symbologies": latest.symbologies})])
            self.assertEqual(allocations, [2])
        finally:
            release.set()
            worker.request_close()
            self.assertTrue(worker.closed.wait(3))

    def test_queued_request_retains_submit_entry_instead_of_restarting_budget(self):
        entered, release = threading.Event(), threading.Event()
        clock, entries = [10.], []
        class Engine(ReadyEngine):
            def find_regions_gray(self, data, width, height, stride, *, submitted_at, budget_ms, **options):
                entries.append((submitted_at, budget_ms))
                if data == b"1":
                    entered.set()
                    release.wait(3)
                elapsed = (clock[0] - submitted_at) * 1000
                expired = elapsed >= budget_ms
                return barry.LocalizationResult((), not expired,
                    "deadline" if expired else "complete", elapsed)
            def close(self):
                pass
        with patch("barry_gui.worker.time.perf_counter", side_effect=lambda: clock[0]):
            worker = ScanWorker(Engine)
            try:
                await_event(worker, "ready")
                worker.reset(1, 1, Settings("regions", 5000))
                worker.submit(pixel_frame(1, b"1"))
                self.assertTrue(entered.wait(3))
                clock[0] = 20.
                worker.submit(pixel_frame(2, b"2"))
                clock[0] = 30.
                release.set()
                event = await_event(worker, "completed")
                if event.frame.id != 2:
                    event = await_event(worker, "completed")
                self.assertEqual(entries, [(10., 5000), (20., 5000)])
                self.assertEqual(event.result.stop_reason, "deadline")
                self.assertEqual(event.result.elapsed_ms, 10000.)
                self.assertEqual(event.elapsed_ms, 10000.)
            finally:
                release.set()
                worker.request_close()
                self.assertTrue(worker.closed.wait(3))

    def test_requests_are_not_accepted_until_native_initialization_is_ready(self):
        entered, release = threading.Event(), threading.Event()
        calls = []
        class Engine(ReadyEngine):
            def __init__(self):
                entered.set()
                release.wait(3)
            def scan_gray(self, *args, **options):
                calls.append(options)
                return "ready-call"
            def close(self):
                pass
        worker = ScanWorker(Engine)
        try:
            self.assertTrue(entered.wait(3))
            worker.reset(1, 1, Settings())
            frame = pixel_frame(1, b"x")
            self.assertIsNone(worker.submit(frame))
            self.assertEqual(calls, [])
            release.set()
            await_event(worker, "ready")
            self.assertIsNotNone(worker.submit(frame))
            event = await_event(worker, "completed")
            self.assertEqual(event.result, "ready-call")
            self.assertEqual(len(calls), 1)
        finally:
            release.set()
            worker.request_close()
            self.assertTrue(worker.closed.wait(3))

    def test_initialization_failure_is_actionable_and_closed(self):
        def fail():
            raise RuntimeError("wrong ABI")
        worker = ScanWorker(fail)
        self.assertTrue(worker.closed.wait(3))
        events = worker.poll()
        self.assertEqual(events[0].error, "wrong ABI")
        self.assertEqual(events[-1].kind, "closed")

    def test_metadata_latest_pending_is_independent(self):
        entered, release = threading.Event(), threading.Event()
        calls = []
        def process(value):
            calls.append(value)
            if value == 1:
                entered.set()
                release.wait(3)
            return value * 2
        io = LatestIo(process)
        try:
            io.submit(1)
            self.assertTrue(entered.wait(3))
            io.submit(2)
            io.submit(3)
            release.set()
            deadline = time.monotonic() + 3
            results = []
            while len(results) < 2 and time.monotonic() < deadline:
                results.extend(io.poll())
                threading.Event().wait(.002)
            self.assertEqual(calls, [1, 3])
            self.assertEqual([r[1] for r in results], [2, 6])
        finally:
            release.set()
            io.request_close()
            self.assertTrue(io.closed.wait(3))


class PlatformTests(unittest.TestCase):
    def test_process_alias_matrix_and_rejection(self):
        for system, prefix in (("darwin", "macos"), ("linux", "linux"), ("win32", "windows")):
            for machine, suffix in (("AMD64", "x86_64"), ("x86_64", "x86_64"), ("aarch64", "arm64"), ("arm64", "arm64")):
                self.assertEqual(platform_key(system, machine, 64), f"{prefix}-{suffix}")
        for args in (("darwin", "arm64", 32), ("linux", "i686", 32), ("freebsd", "arm64", 64),
                     ("android", "AMD64", 32), ("android", "armv7l", 32)):
            with self.assertRaises(RuntimeError):
                platform_key(*args)
        for machine, suffix in (("AMD64", "x86_64"), ("x86_64", "x86_64"),
                                ("aarch64", "arm64"), ("arm64", "arm64")):
            self.assertEqual(platform_key("android", machine, 64), "android-" + suffix)

    def test_windows_emulated_process_uses_interpreter_target(self):
        with patch("barry.native.sysconfig.get_platform", return_value="win-amd64"), \
             patch("barry.native.platform.machine", return_value="ARM64"):
            self.assertEqual(platform_key("win32", pointer_bits=64), "windows-x86_64")

    def test_direct_runtime_source_discovers_its_own_checkout_release(self):
        import barry.native
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            module = root / "src/python/src/barry/native.py"
            module.parent.mkdir(parents=True)
            module.touch()
            manifest = root / "pyproject.toml"
            manifest.write_text("[project]\nname = 'barry-scanner'\n")
            release = root / "dist/native/macos-arm64/libbarry.dylib"
            release.parent.mkdir(parents=True)
            release.write_bytes(b"fixture-not-a-library")
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.__file__", str(module)), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", return_value=module.parent):
                self.assertEqual(library_path(), release)
                release.unlink()
                legacy = root / "dist/rust/libbarry.dylib"
                legacy.parent.mkdir()
                legacy.write_bytes(b"stale-flat-library")
                self.assertEqual(library_path(), release)
                manifest.unlink()
                self.assertEqual(library_path(), module.parents[2] / "dist/native/macos-arm64/libbarry.dylib")
            installed = root / "venv/lib/python3.14/site-packages/barry/native.py"
            installed.parent.mkdir(parents=True)
            installed.touch()
            (installed.parents[4] / "pyproject.toml").write_text("[project]\nname = 'unrelated'\n")
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.__file__", str(installed)), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", return_value=installed.parent):
                self.assertEqual(library_path(), installed.parents[2] / "dist/native/macos-arm64/libbarry.dylib")

    def test_wheel_resource_selected_before_gui_resource_and_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            packages = Path(directory)
            wheel = packages / "barry/_native/macos-arm64/libbarry.dylib"
            gui = packages / "barry_gui/native/macos-arm64/libbarry.dylib"
            for resource in (wheel, gui):
                resource.parent.mkdir(parents=True)
                resource.write_bytes(b"fixture-not-a-library")
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", side_effect=lambda package: packages / package):
                self.assertEqual(library_path(), wheel)
                wheel.unlink()
                self.assertEqual(library_path(), gui)

    def test_explicit_packaged_environment_path_does_not_fallback(self):
        with patch.dict("os.environ", {"BARRY_NATIVE_LIBRARY": "/missing/private/libbarry.dylib"}):
            self.assertEqual(library_path(), Path("/missing/private/libbarry.dylib"))


if __name__ == "__main__":
    unittest.main()
