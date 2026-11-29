# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""One native owner, one active call and one replaceable pending request."""
from __future__ import annotations

from dataclasses import dataclass
from collections import deque
import threading
import time

from barry.errors import BackendResponseError, OwnerError

from .model import AnalysisKey


@dataclass(frozen=True, slots=True)
class Event:
    """Independent cross-thread delivery, not a live view of scanner scratch.

    ``kind`` is ready/completed/closed. ``key`` and ``frame`` identify completed
    work; ``result`` is its snapshot (or ready library path), ``error`` is optional
    diagnostic text, ``elapsed_ms`` includes queue delay, and ``execution`` carries
    ready-time allocation metadata. Unused fields retain None/zero defaults.
    """
    kind: str
    key: object = None
    frame: object = None
    result: object = None
    error: str | None = None
    elapsed_ms: float = 0
    execution: object = None


class ScanWorker:
    """Confine scanner creation, calls and close to one non-daemon owner thread.

    A condition guards configuration, one replaceable pending frame and events.
    Reset cannot interrupt native execution: configuration identity suppresses its
    eventual delivery. No caller may destroy application state before is_closed.
    """
    def __init__(self, factory=None, *, max_participants=0):
        """Start the owner; zero participants preserves the scanner's automatic limit."""
        import barry
        barry._execution_options(max_participants)
        if factory is None:
            from barry.native import NativeScanner
            factory = NativeScanner
        self._max_participants = max_participants
        self._factory = (lambda: factory(max_participants=max_participants)) if max_participants else factory
        self._condition = threading.Condition()
        self._configuration = None
        self._pending = None
        self._events = deque()
        self._closing = False
        self._ready_at = None
        self.closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name="Barry native owner", daemon=False)
        self._thread.start()

    @property
    def is_closed(self):
        """True after cleanup acknowledges closure and the owner thread exits."""
        return self.closed.is_set() and not self._thread.is_alive()

    def reset(self, session, generation, settings):
        """Retire pending/completed work, even when new configuration values compare equal."""
        with self._condition:
            if self._closing:
                return
            # Object identity matters: resetting to equal values still cancels.
            self._configuration = (session, generation, settings)
            self._pending = None
            self._events = deque(e for e in self._events if e.kind != "completed")
            self._condition.notify()

    def submit(self, frame):
        """Replace pending input and return its key, or None before ready/after close.

        The original submission clock is retained through queueing so native
        deadline-aware entrypoints do not restart a budget when execution begins.
        """
        started = time.perf_counter()
        with self._condition:
            if (self._closing or self._ready_at is None or started < self._ready_at
                    or self._configuration is None):
                return None
            session, generation, settings = self._configuration
            key = AnalysisKey(session, generation, settings, frame.id)
            self._pending = (self._configuration, key, frame, started)
            self._condition.notify()
            return key

    def poll(self):
        """Transfer queued event ownership to the polling UI and empty the mailbox."""
        with self._condition:
            events = list(self._events)
            self._events.clear()
            return events

    def request_close(self):
        """Request asynchronous drain/close, discarding work without joining the UI."""
        with self._condition:
            self._closing = True
            self._ready_at = None
            self._configuration = self._pending = None
            self._events.clear()
            self._condition.notify()

    def _run(self):
        """Create/use/free native state here; publish only still-authorized snapshots."""
        scanner = None
        terminal_error = None
        try:
            try:
                scanner = self._factory()
                library_path = scanner.backend_info.path
                execution = scanner.execution_info
            except Exception as error:
                with self._condition:
                    self._events.append(Event("ready", error=str(error) or type(error).__name__))
                return
            with self._condition:
                if not self._closing:
                    self._ready_at = time.perf_counter()
                    self._events.append(Event("ready", result=library_path, execution=execution))
            while True:
                with self._condition:
                    self._condition.wait_for(lambda: self._closing or self._pending is not None)
                    if self._closing:
                        break
                    configuration, key, frame, started = self._pending
                    self._pending = None
                result, error = None, None
                try:
                    operation = scanner.scan_gray if key.settings.operation == "detect" else scanner.find_regions_gray
                    result = operation(*frame.gray.gray_args, submitted_at=started,
                                       budget_ms=key.settings.budget_ms, max_regions=key.settings.max_regions,
                                       symbologies=key.settings.symbologies)
                except (OwnerError, BackendResponseError) as failure:
                    # A failed owner is terminal even when this frame's settings have changed.
                    terminal_error = str(failure) or type(failure).__name__
                    self.request_close()
                    break
                except Exception as failure:
                    error = str(failure) or type(failure).__name__
                with self._condition:
                    if not self._closing and configuration is self._configuration:
                        # GUI polling can be slower than native completion. Keep
                        # only the newest independent completion, never a frame queue.
                        self._events = deque(e for e in self._events if e.kind != "completed")
                        self._events.append(Event("completed", key, frame, result, error,
                                                  (time.perf_counter() - started) * 1000))
        finally:
            try:
                if scanner is not None:
                    scanner.close()
            except Exception as failure:
                terminal_error = terminal_error or str(failure) or type(failure).__name__
            with self._condition:
                self._events.append(Event("closed", error=terminal_error))
                self.closed.set()


class LatestIo:
    """Independent bounded codec/metadata worker; closing never joins the UI."""
    def __init__(self, processor, name="Barry metadata"):
        """Start one processor owner; requests/results must carry caller-checked identity."""
        self._processor = processor
        self._condition = threading.Condition()
        self._pending = None
        self._events = deque()
        self._closing = False
        self.closed = threading.Event()
        self._thread = threading.Thread(target=self._run, name=name, daemon=False)
        self._thread.start()

    @property
    def is_closed(self):
        """True after cleanup acknowledges closure and the owner thread exits."""
        return self.closed.is_set() and not self._thread.is_alive()

    def submit(self, request):
        """Replace the pending request; an already executing processor is not interrupted."""
        with self._condition:
            if not self._closing:
                self._pending = request
                self._condition.notify()

    def cancel(self):
        """Clear pending/delivered work; in-flight results still need caller generation checks."""
        with self._condition:
            self._pending = None
            self._events.clear()

    def poll(self):
        """Drain request/result/error triples, transferring their references to the caller."""
        with self._condition:
            result = list(self._events)
            self._events.clear()
            return result

    def request_close(self):
        """Retire pending deliveries and ask the owner to exit after its active call."""
        with self._condition:
            self._closing = True
            self._pending = None
            self._events.clear()
            self._condition.notify()

    def _run(self):
        """Run processors outside the condition; capture failures as diagnostic strings."""
        try:
            while True:
                with self._condition:
                    self._condition.wait_for(lambda: self._closing or self._pending is not None)
                    if self._closing:
                        return
                    request, self._pending = self._pending, None
                result, error = None, None
                try:
                    result = self._processor(request)
                except Exception as failure:
                    error = str(failure) or type(failure).__name__
                with self._condition:
                    if not self._closing:
                        self._events.append((request, result, error))
        finally:
            self.closed.set()
