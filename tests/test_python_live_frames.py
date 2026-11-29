# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Real ctypes owner with event gates at scan entry; no camera, Qt or codecs."""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Event, current_thread
from time import perf_counter
import unittest
from unittest.mock import patch

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/python"
sys.path.insert(0, str(EXAMPLES))
try:
    import live_frames as live
finally:
    sys.path.pop(0)


@contextmanager
def gated_calls(count):
    """Observe construction/dispatch/release; every result comes from super().scan_gray."""
    loop = asyncio.get_running_loop()
    entered = asyncio.Queue()
    releases = [Event() for _ in range(count)]
    calls = []
    owners = []
    exits = []

    class ObservedScanner(live.NativeScanner):
        def __init__(self, **options):
            super().__init__(**options)
            owners.append(current_thread())

        def scan_gray(self, data, *geometry, **options):
            index = len(calls)
            calls.append((current_thread(), data, options, perf_counter()))
            loop.call_soon_threadsafe(entered.put_nowait, index)
            if not releases[index].wait(15):
                raise AssertionError("test did not release admitted call")
            return super().scan_gray(data, *geometry, **options)

        def __exit__(self, *exc):
            super().__exit__(*exc)
            exits.append(current_thread())

    with patch.object(live, "NativeScanner", ObservedScanner):
        try:
            yield entered, releases, calls, owners, exits
        finally:
            for release in releases:
                release.set()


def frame(value):
    return live.GrayFrame.packed(bytes([value]), width=1, height=1)


@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust", "requires the selected native product")
class LiveFramesTests(unittest.IsolatedAsyncioTestCase):
    async def test_preview_bounds_both_directions_and_preserves_identity(self):
        with gated_calls(3) as (entered, releases, calls, owners, exits):
            async with live.open_stream(settings=live.Settings(None)) as stream:
                stream.submit(frame(1))
                await asyncio.wait_for(entered.get(), 5)
                stream.submit(frame(2))
                stream.submit(frame(3))
                actual = frame(4)
                accepted_before = perf_counter()
                chosen = stream.submit(actual)
                accepted_after = perf_counter()
                self.assertEqual(stream.replaced_inputs, 2)
                releases[0].set()
                self.assertEqual(await asyncio.wait_for(entered.get(), 5), 1)
                stream.submit(frame(5))
                releases[1].set()
                self.assertEqual(await asyncio.wait_for(entered.get(), 5), 2)
                # Both earlier operations returned, without a receiver blocked on either.
                kept = await asyncio.wait_for(stream.receive(), 5)
                self.assertEqual(stream.replaced_outputs, 1)
                self.assertEqual(kept.request.frame_id, chosen)
                self.assertIs(kept.request.frame, actual)
                self.assertIsNone(calls[1][2]['budget_ms'])
                self.assertLessEqual(accepted_before, calls[1][2]['submitted_at'])
                self.assertLessEqual(calls[1][2]['submitted_at'], accepted_after)
                releases[2].set()
                last = await asyncio.wait_for(stream.receive(), 5)
            self.assertEqual([row[1] for row in calls], [b'\x01', b'\x04', b'\x05'])
            self.assertEqual(len(owners), 1)
            self.assertIsNot(owners[0], current_thread())
            self.assertFalse(owners[0].daemon)
            self.assertFalse(owners[0].is_alive())
            self.assertEqual(exits, owners)
            self.assertTrue(all(row[0] is owners[0] for row in calls))
            self.assertIsInstance(kept.outcome, live.DecodingResult)
            self.assertIsInstance(last.outcome, live.DecodingResult)
            self.assertIsNot(kept.outcome, last.outcome)

    async def test_queued_submission_spends_original_budget(self):
        with gated_calls(2) as (entered, releases, calls, _, _):
            async with live.open_stream(settings=live.Settings(1)) as stream:
                stream.submit(frame(1))
                await asyncio.wait_for(entered.get(), 5)
                second = stream.submit(frame(2))
                # Hold the first call until the second's real 1 ms budget has
                # elapsed. This timer never decides whether either call is active.
                end = perf_counter() + 0.010
                while (remaining := end - perf_counter()) > 0:
                    await asyncio.sleep(remaining)
                releases[0].set()
                await asyncio.wait_for(entered.get(), 5)
                await asyncio.wait_for(stream.receive(), 5)
                releases[1].set()
                delivery = await asyncio.wait_for(stream.receive(), 5)
                self.assertEqual(delivery.request.frame_id, second)
                self.assertEqual(calls[1][2]['budget_ms'], 1)
                self.assertGreater(calls[1][3] - calls[1][2]['submitted_at'], 0.001)
                self.assertFalse(delivery.outcome.complete)
                self.assertEqual(delivery.outcome.stop_reason, 'deadline')
                self.assertEqual(delivery.outcome.barcodes, ())

    async def test_equal_reset_retires_completed_active_and_pending(self):
        with gated_calls(3) as (entered, releases, calls, _, _):
            settings = live.Settings(None)
            async with live.open_stream(settings=settings) as stream:
                stream.submit(frame(1))
                await asyncio.wait_for(entered.get(), 5)
                stream.submit(frame(2))
                releases[0].set()
                await asyncio.wait_for(entered.get(), 5)
                stream.submit(frame(3))
                replacement = live.Settings(None)
                self.assertEqual(settings, replacement)
                stream.reset(replacement)
                new_id = stream.submit(frame(4))
                releases[1].set()
                await asyncio.wait_for(entered.get(), 5)
                releases[2].set()
                kept = await asyncio.wait_for(stream.receive(), 5)
                self.assertEqual((kept.request.frame_id, kept.request.generation), (new_id, 1))
                self.assertIs(kept.request.settings, replacement)
                self.assertEqual(stream.replaced_outputs, 0)
            self.assertEqual([row[1] for row in calls], [b'\x01', b'\x02', b'\x04'])

    async def test_stop_during_admitted_call_wakes_receiver_then_drains(self):
        with gated_calls(1) as (entered, releases, calls, owners, exits):
            async with live.open_stream() as stream:
                stream.submit(frame(1))
                await asyncio.wait_for(entered.get(), 5)
                stream.submit(frame(2))
                waiter = asyncio.create_task(stream.receive())
                await asyncio.sleep(0)
                stream.stop()
                with self.assertRaisesRegex(RuntimeError, 'stopped'):
                    stream.submit(frame(3))
                with self.assertRaisesRegex(RuntimeError, 'stopped'):
                    await asyncio.wait_for(waiter, 5)
                close = asyncio.create_task(stream.close())
                await asyncio.sleep(0)
                self.assertFalse(close.done())
                self.assertEqual(exits, [])
                releases[0].set()
                await asyncio.wait_for(close, 5)
            self.assertEqual(len(calls), 1)
            self.assertEqual(exits, owners)
            self.assertFalse(owners[0].is_alive())

    async def test_request_error_does_not_poison_owner(self):
        async with live.open_stream(settings=live.Settings(0)) as stream:
            stream.submit(frame(1))
            bad = await asyncio.wait_for(stream.receive(), 5)
            self.assertIsInstance(bad.outcome, live.RequestError)
            self.assertEqual(bad.outcome.code, 'invalid_field')
            stream.reset(live.Settings(None, live.SymbologySelection(())))
            stream.submit(frame(2))
            good = await asyncio.wait_for(stream.receive(), 5)
            self.assertTrue(good.outcome.complete)
            self.assertEqual(good.outcome.barcodes, ())

    async def test_batch_pulls_one_input_per_delivery(self):
        consumed = []

        def producer():
            for index in range(4):
                consumed.append(index)
                yield frame(index)

        seen = []
        async for item in live.scan_batch(producer()):
            seen.append(item.request.frame_id)
            self.assertEqual(len(consumed), len(seen))
        self.assertEqual(seen, [1, 2, 3, 4])

    async def test_open_failure_is_not_an_empty_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(live.BackendError) as failure:
                async with live.open_stream(Path(directory) / 'missing-library'):
                    self.fail('unexpected ready')
            self.assertEqual(failure.exception.code, 'not_found')

    def test_isolated_cli_uses_installed_package(self):
        # Copy the example alone: -I removes checkout/PYTHONPATH from resolution.
        # For artifact acceptance run this module with the detached wheel venv.
        with tempfile.TemporaryDirectory() as directory:
            script = shutil.copy(EXAMPLES / 'live_frames.py', directory)
            for mode in ('batch', 'preview'):
                run = subprocess.run([sys.executable, '-I', script, '--library', os.environ['BARRY_NATIVE_LIBRARY'],
                                      '--mode', mode], cwd=directory, check=True, text=True, capture_output=True,
                                     timeout=30)
                records = [json.loads(line) for line in run.stdout.splitlines()]
                ids = [item['frame_id'] for item in records]
                if mode == 'batch':
                    self.assertEqual(ids, [1, 2])
                else:
                    self.assertIn(ids, ([1, 3], [3]))
                for item in records:
                    self.assertEqual(item['result']['barcodes'], [])
                    self.assertEqual(item['result']['complete'], item['result']['stop_reason'] == 'complete')
                    self.assertIsNotNone(item['result']['execution'])
