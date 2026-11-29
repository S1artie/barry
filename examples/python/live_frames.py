#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Scan owned grayscale frames from asyncio without sharing a native owner."""
from __future__ import annotations

import argparse
import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
from pathlib import Path
from queue import Queue
import sys
from threading import Thread
from time import perf_counter

from barry import DecodingResult, GrayFrame, SymbologySelection
from barry.errors import BackendError, BackendResponseError, OwnerError, RequestError, RequestTypeError
from barry.native import NativeScanner
from barry.results import result_to_dict


@dataclass(frozen=True, slots=True)
class Settings:
    budget_ms: int | None = 100
    symbologies: SymbologySelection | None = None


@dataclass(frozen=True, slots=True)
class Submission:
    frame_id: int
    generation: int
    frame: GrayFrame
    settings: Settings
    submitted_at: float


@dataclass(frozen=True, slots=True)
class Delivery:
    request: Submission
    outcome: DecodingResult | RequestError | RequestTypeError


class LiveFrames:
    """Use via open_stream(), from one event loop; draw on the delivered frame."""

    def __init__(self, path: Path | None, settings: Settings):
        self._path = path
        self._settings = settings
        self._loop = asyncio.get_running_loop()
        # At most one dispatched call, plus a shutdown sentinel. Only the owner
        # touches the scanner; only the event loop touches admission and delivery.
        self._commands: Queue[Submission | None] = Queue(maxsize=2)
        self._ready = asyncio.Event()
        self._changed = asyncio.Event()
        self._active = False
        self._stopped = False
        self._failure: BaseException | None = None
        self._pending: Submission | None = None
        self._completed: Delivery | None = None
        self._generation = 0
        self._frame_id = 0
        self.replaced_inputs = 0
        self.replaced_outputs = 0
        self._thread = Thread(target=self._run, name="Barry frame owner", daemon=False)

    def _run(self) -> None:
        try:
            with NativeScanner(path=self._path) as scanner:
                self._loop.call_soon_threadsafe(self._ready.set)
                while (job := self._commands.get()) is not None:
                    try:
                        delivery = Delivery(job, scanner.scan_gray(
                            *job.frame.gray_args, submitted_at=job.submitted_at,
                            budget_ms=job.settings.budget_ms, symbologies=job.settings.symbologies))
                    except (RequestError, RequestTypeError) as error:
                        delivery = Delivery(job, error)
                    # One callback per *dispatched* call; nothing else dispatches
                    # until _finish runs, even if the event loop stalls.
                    self._loop.call_soon_threadsafe(self._finish, delivery)
                    del job, delivery
        except BaseException as error:
            # Includes initialization/terminal failure. Wake startup and receive;
            # never replay a frame or substitute an empty successful scan.
            self._loop.call_soon_threadsafe(self._failed, error)

    def _failed(self, error: BaseException) -> None:
        self._failure = error
        self._pending = self._completed = None
        self._ready.set()
        self._changed.set()

    def _check_open(self) -> None:
        if self._failure is not None:
            raise self._failure
        if self._stopped:
            raise RuntimeError("frame stream stopped")

    def _finish(self, delivery: Delivery) -> None:
        self._active = False
        if self._stopped:
            return
        if delivery.request.generation == self._generation:
            if self._completed is not None:
                self.replaced_outputs += 1
            self._completed = delivery
            self._changed.set()
        if self._pending is not None:
            self._active = True
            self._commands.put_nowait(self._pending)
            self._pending = None

    def submit(self, frame: GrayFrame) -> int:
        """Offer an immutable preview, replacing only an as-yet-undispatched one."""
        submitted = perf_counter()  # application handoff, not camera acquisition
        self._check_open()
        self._frame_id += 1
        job = Submission(self._frame_id, self._generation, frame, self._settings, submitted)
        if self._active:
            if self._pending is not None:
                self.replaced_inputs += 1
            self._pending = job
        else:
            self._active = True
            self._commands.put_nowait(job)
        return job.frame_id

    async def receive(self) -> Delivery:
        """Take the newest completed analyzed frame (one receiver, no output backlog)."""
        while True:
            self._check_open()
            if self._completed is not None:
                result, self._completed = self._completed, None
                return result
            self._changed.clear()
            await self._changed.wait()

    def reset(self, settings: Settings) -> None:
        """Retire the source/settings generation, even if the settings compare equal."""
        self._check_open()
        self._generation += 1
        self._settings = settings
        self._pending = self._completed = None

    def stop(self) -> None:
        """Stop admission and invalidate delivery now; do not interrupt native code."""
        if not self._stopped:
            self._stopped = True
            self._pending = self._completed = None
            self._commands.put_nowait(None)
            self._changed.set()

    async def close(self) -> None:
        self.stop()
        await asyncio.to_thread(self._thread.join)  # joining only, never scanning
        if self._failure is not None:
            raise self._failure


@asynccontextmanager
async def open_stream(path: Path | None = None, settings: Settings = Settings()) -> AsyncIterator[LiveFrames]:
    stream = LiveFrames(path, settings)
    stream._thread.start()
    try:
        await stream._ready.wait()  # submission timestamps cannot predate owner readiness
        stream._check_open()
        yield stream
    finally:
        await stream.close()


async def scan_batch(frames: Iterable[GrayFrame], *, path: Path | None = None,
                     settings: Settings = Settings()) -> AsyncIterator[Delivery]:
    """Lossless batch admission: pull just one input per requested output."""
    async with open_stream(path, settings) as stream:
        for frame in frames:
            stream.submit(frame)
            yield await stream.receive()


def show(delivery: Delivery) -> None:
    value = delivery.outcome
    if isinstance(value, (RequestError, RequestTypeError)):
        raise value
    print(json.dumps({"frame_id": delivery.request.frame_id, "generation": delivery.request.generation,
                      "result": result_to_dict(value)}, allow_nan=False))


async def demo(path: Path | None, mode: str) -> None:
    # No file codec, camera, Qt or checkout required. The producer owns its pixels.
    frames = [GrayFrame.packed(bytes([luma]), width=1, height=1) for luma in (0, 255)]
    if mode == "batch":
        async for delivery in scan_batch(frames, path=path):
            show(delivery)
    else:
        async with open_stream(path) as stream:
            stream.submit(frames[0])
            stream.submit(frames[0])
            last = stream.submit(frames[1])  # replace the pending preview
            while True:
                delivery = await stream.receive()
                show(delivery)
                if delivery.request.frame_id == last:
                    break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, help="explicit matching native library")
    parser.add_argument("--mode", choices=("batch", "preview"), default="batch")
    args = parser.parse_args()
    try:
        asyncio.run(demo(args.library, args.mode))
    except (BackendError, BackendResponseError, OwnerError, RequestError, RequestTypeError) as error:
        sys.exit(f"{error.operation}: {error.code}: {error}")
