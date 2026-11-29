# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Bounded spawned scanner owners with explicit caller-selected sessions."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import math
import multiprocessing as mp
import os
from pathlib import Path
import signal
import threading
import time
import traceback


def _serve(connection, target: str, images: str, factory, require_shutdown_ack: bool = False):
    # Keep Java descendants in the worker's own process group so timeout/cancel
    # cannot leave an orphan scanner chewing CPU after the spawn is joined.
    if os.name == "posix": os.setsid()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT, signal.SIGTERM})
    session = None
    normal_shutdown = False
    try:
        from barry.images import load_gray
        session = factory(target)
        from raw_protocol import OPTIONS_CONTRACT_VERSION, PROTOCOL_VERSION, request_options, validate_budget, validate_ready
        metadata = validate_ready(session.ready_info, "scan", target)
        connection.send({"kind": "ready", "protocol_version": PROTOCOL_VERSION, "ready_metadata": metadata})
        while True:
            item = connection.recv()
            if item is None:
                normal_shutdown = True
                break
            if (type(item) is not dict or set(item) != {"filename", "sha512", "budget_ms",
                                                       "enabled_mask", "ean_upc_subtypes", "supplement_policy",
                                                       "itf_subtypes", "itf_min_length", "itf_max_length",
                                                       "qr_subtypes", "pdf417_subtypes", "databar_subtypes",
                                                       "databar_read_linked_component", "max_regions",
                                                       "protocol_version", "options_contract"}
                    or type(item.get("protocol_version")) is not int
                    or item["protocol_version"] != PROTOCOL_VERSION
                    or type(item.get("options_contract")) is not int
                    or item["options_contract"] != OPTIONS_CONTRACT_VERSION):
                raise RuntimeError(f"invalid protocol{PROTOCOL_VERSION} worker request")
            started = time.perf_counter()
            stage = "validation"
            try:
                if type(item["budget_ms"]) is not int:
                    raise ValueError("invalid worker budget")
                if type(item["max_regions"]) is not int or not 1 <= item["max_regions"] <= 128:
                    raise ValueError("invalid region cap")
                request_options(validate_budget(item["budget_ms"], target), item["enabled_mask"],
                                item["ean_upc_subtypes"], item["supplement_policy"], item["max_regions"],
                                itf_subtypes=item["itf_subtypes"], itf_min_length=item["itf_min_length"],
                                itf_max_length=item["itf_max_length"], qr_subtypes=item["qr_subtypes"],
                                pdf417_subtypes=item["pdf417_subtypes"], databar_subtypes=item["databar_subtypes"],
                                databar_read_linked_component=item["databar_read_linked_component"])
                stage = "image"
                path = Path(images) / item["filename"]
                if item.get("sha512"):
                    with path.open("rb") as stream:
                        actual = hashlib.file_digest(stream, "sha512").hexdigest()
                    if actual != item["sha512"]:
                        raise ValueError("corpus image SHA-512 differs from immutable manifest")
                with load_gray(path) as image:
                    data = image.tobytes()
                    width, height = image.size
                stage = "scan"
                record = session.scan(data, width, height, width,
                                      symbology_mask=item["enabled_mask"],
                                      ean_upc_subtypes=item["ean_upc_subtypes"], supplement_policy=item["supplement_policy"],
                                      itf_subtypes=item["itf_subtypes"], itf_min_length=item["itf_min_length"],
                                      itf_max_length=item["itf_max_length"], qr_subtypes=item["qr_subtypes"],
                                      pdf417_subtypes=item["pdf417_subtypes"], databar_subtypes=item["databar_subtypes"],
                                      databar_read_linked_component=item["databar_read_linked_component"],
                                      budget_ms=item["budget_ms"], max_regions=item["max_regions"])
                record.update(width=width, height=height, stride=width,
                              wall_ms=(time.perf_counter() - started) * 1000)
            except Exception as exc:
                record = {"error": traceback.format_exc(),
                          "error_kind": "validation" if stage == "scan" and isinstance(exc, ValueError) else stage,
                          "wall_ms": (time.perf_counter() - started) * 1000}
            record["owner_pid"] = os.getpid()
            record["admission_started"] = started
            record["admission_finished"] = time.perf_counter()
            connection.send({"kind": "result", "protocol_version": PROTOCOL_VERSION,
                             "filename": item["filename"], "record": record})
    except EOFError:
        pass
    except Exception:
        try: connection.send({"kind": "fatal", "error": traceback.format_exc()})
        except (BrokenPipeError, EOFError, OSError): pass
    finally:
        close_error = None
        try:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    close_error = traceback.format_exc()[-8192:]
            if require_shutdown_ack and normal_shutdown:
                try:
                    connection.send({"kind": "closed", "error": close_error})
                except (BrokenPipeError, EOFError, OSError):
                    pass
        finally:
            connection.close()


class IsolatedWorker:
    """Bounded synchronous transport; each process owns exactly one scanner."""
    def __init__(self, target: str, images: str | Path, *, factory,
                 require_shutdown_ack: bool = False):
        self.target = target
        self.ready = False
        self.closed = False
        self.require_shutdown_ack = require_shutdown_ack
        self.shutdown_acknowledged = False
        self.ready_info = None
        self.shutdown_error: str | None = None
        self._close_lock = threading.Lock()
        context = mp.get_context("spawn")
        self.connection, child = context.Pipe()
        self.process = context.Process(
            target=_serve,
            args=(child, target, str(Path(images).resolve()), factory, require_shutdown_ack))
        try:
            # Do not let cancellation land between spawning the OS process and
            # multiprocessing publishing its handle; cleanup needs that handle.
            previous_mask = None
            if hasattr(signal, "pthread_sigmask"):
                previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
            try:
                self.initialization_started = time.monotonic()
                self.process.start()
            finally:
                if previous_mask is not None:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
        except BaseException:
            self.close(force=True)
            raise
        finally:
            child.close()

    def _wait_ready(self, deadline: float) -> None:
        if self.closed:
            raise RuntimeError("worker is closed")
        if not self.ready:
            message = self._receive(deadline)
            from raw_protocol import PROTOCOL_VERSION, validate_ready
            if (not isinstance(message, dict) or message.get("kind") != "ready"
                    or message.get("protocol_version") != PROTOCOL_VERSION):
                error = message.get("error") if isinstance(message, dict) else None
                raise RuntimeError(error or "invalid worker initialization reply")
            try:
                self.ready_info = validate_ready(message.get("ready_metadata"), "scan", self.target)
            except ValueError as error:
                raise RuntimeError("invalid worker readiness metadata: " + str(error)) from error
            self.ready = True

    def wait_ready(self, timeout: float) -> None:
        """Wait against the original spawn time, never a fresh readiness window."""
        if (type(timeout) not in (int, float)
                or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("worker initialization timeout must be positive and finite")
        try:
            self._wait_ready(self.initialization_started + timeout)
        except (TimeoutError, EOFError, OSError, RuntimeError):
            self.close(force=True)
            raise

    def scan(self, item: dict, timeout: float) -> dict:
        from raw_protocol import PROTOCOL_VERSION, request_options, supported_mask, validate_budget, validate_result
        budget = validate_budget(item.get("budget_ms", 100), self.target)
        mask = item.get("symbology_mask", supported_mask(self.target))
        cap = item.get("max_regions", 32)
        if type(cap) is not int or not 1 <= cap <= 128:
            raise ValueError("invalid region cap")
        expected_options = request_options(budget, mask, item.get("ean_upc_subtypes", 15),
                                           item.get("supplement_policy", 0), cap,
                                           itf_subtypes=item.get("itf_subtypes", 7),
                                           itf_min_length=item.get("itf_min_length", 0),
                                           itf_max_length=item.get("itf_max_length", -1),
                                           qr_subtypes=item.get("qr_subtypes", 7),
                                           pdf417_subtypes=item.get("pdf417_subtypes", 3),
                                           databar_subtypes=item.get("databar_subtypes", 127),
                                           databar_read_linked_component=item.get("databar_read_linked_component", 1))
        if mask & ~supported_mask(self.target):
            raise ValueError("requested symbologies unsupported by this deployment")
        started = time.monotonic()
        deadline = started + timeout
        try:
            # Legacy photographic scans include initialization in this same
            # request deadline; explicit wait_ready uses the fixed spawn clock.
            self._wait_ready(deadline)
            # Deliberately do not transmit the expected label or dataset split.
            self.connection.send({**expected_options,
                                  "filename": item["filename"], "sha512": item.get("sha512")})
            message = self._receive(deadline)
            if (not isinstance(message, dict) or message.get("kind") != "result"
                    or type(message.get("protocol_version")) is not int or message["protocol_version"] != PROTOCOL_VERSION
                    or message.get("filename") != item["filename"]):
                error = message.get("error") if isinstance(message, dict) else None
                raise RuntimeError(error or "worker result identity mismatch")
            record = message.get("record")
            if not isinstance(record, dict):
                raise RuntimeError("invalid worker result record")
            if not record.get("error"):
                try:
                    validate_result(record, "scan", expected_options)
                except ValueError as error:
                    raise RuntimeError("invalid worker barcode: " + str(error)) from error
            if record.get("error_kind") == "scan":
                # Unexpected scanner failures may invalidate a native handle.
                # The failed image remains final; only the next image restarts.
                self.close(force=True)
            return record
        except TimeoutError:
            self.close(force=True)
            return _timeout_record(timeout, started)
        except (EOFError, OSError, RuntimeError) as exc:
            self.close(force=True)
            return {"error": str(exc), "error_kind": "worker",
                    "wall_ms": (time.monotonic() - started) * 1000}

    def _receive(self, deadline: float):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not self.connection.poll(remaining): raise TimeoutError
        # A queued reply is not permission to accept a late result. Check both
        # after polling and after receiving/deserializing the complete message.
        if time.monotonic() >= deadline: raise TimeoutError
        message = self.connection.recv()
        if time.monotonic() >= deadline: raise TimeoutError
        return message

    def close(self, *, force: bool = False):
        # Cancellation may close from the coordinator while scan is handling
        # a timeout or a broken pipe in its supervisor thread.
        with self._close_lock:
            if self.closed: return
            group_error = None
            try:
                if self.require_shutdown_ack and force:
                    self.shutdown_acknowledged = False
                    self._shutdown_failure("worker was force-closed without an acknowledged shutdown")
                if not force:
                    if self.require_shutdown_ack:
                        deadline = time.monotonic() + 5
                        try:
                            if self.process.is_alive():
                                self.connection.send(None)
                            message = self._receive(deadline)
                            if (not isinstance(message, dict)
                                    or set(message) != {"kind", "error"}
                                    or message["kind"] != "closed"
                                    or not (message["error"] is None
                                            or type(message["error"]) is str and message["error"])):
                                self._shutdown_failure("invalid worker shutdown acknowledgment")
                            else:
                                self.shutdown_acknowledged = True
                                if message["error"] is not None:
                                    self._shutdown_failure(message["error"])
                        except TimeoutError:
                            self._shutdown_failure("worker shutdown acknowledgment timed out after 5 seconds")
                        except (EOFError, OSError) as error:
                            self._shutdown_failure(f"missing worker shutdown acknowledgment: {error}")
                        # Acknowledgement closes the scanner, not the process.
                        # Finalizers share the original shutdown window.
                        if self.process.pid is not None:
                            self.process.join(timeout=max(0., deadline - time.monotonic()))
                            if self.shutdown_acknowledged and self.process.is_alive():
                                self._shutdown_failure(
                                    "worker process did not exit before its 5-second shutdown deadline")
                    elif self.process.is_alive():
                        try: self.connection.send(None)
                        except (EOFError, OSError): pass
                        self.process.join(timeout=1)
                # Kill the group even if the worker died unexpectedly: Java
                # can otherwise outlive its Python transport owner.
                if self.process.pid is not None and os.name == "posix":
                    try: os.killpg(self.process.pid, signal.SIGKILL if force else signal.SIGTERM)
                    except ProcessLookupError:
                        if self.process.is_alive():
                            self.process.kill() if force else self.process.terminate()
                    except PermissionError as error:
                        # Reap the owner before deciding whether this failure
                        # persists. The final group sweep must still succeed.
                        group_error = error
                elif self.process.is_alive():
                    self.process.kill() if force else self.process.terminate()
                if self.process.pid is not None: self.process.join(timeout=2)
                # A descendant may ignore SIGTERM after its Python parent has
                # exited. Escalate the whole group, not just a living parent.
                if self.process.pid is not None and os.name == "posix":
                    # Darwin can retain an exiting descendant's process group
                    # briefly after the direct owner was joined. Retry that
                    # exit race, but never treat persistent EPERM as containment.
                    sweep_deadline = time.monotonic() + 1
                    while True:
                        try: os.killpg(self.process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            group_error = None
                            break
                        except PermissionError as error:
                            group_error = error
                            if time.monotonic() >= sweep_deadline:
                                break
                            time.sleep(0.01)
                        else:
                            group_error = None
                            break
                if self.process.is_alive():
                    self.process.kill()
                    self.process.join(timeout=2)
                if self.process.is_alive():
                    raise RuntimeError("worker process could not be reaped after termination")
                if group_error is not None:
                    raise group_error
                if self.require_shutdown_ack and self.process.exitcode != 0:
                    self._shutdown_failure(f"worker exited with code {self.process.exitcode}")
            except Exception as error:
                self._shutdown_failure(f"worker cleanup failed: {error}")
                raise
            finally:
                self.connection.close()
            # If cancellation interrupted shutdown, leave this false so the
            # evaluator's protected final cleanup can retry the entire close.
            self.closed = True

    def _shutdown_failure(self, message: str) -> None:
        message = str(message)[-8192:]
        self.shutdown_error = (message if self.shutdown_error is None
                               else f"{self.shutdown_error}; {message}"[-8192:])


def _timeout_record(timeout: float, started: float) -> dict:
    return {"error": f"per-image deadline exceeded ({timeout:g} seconds); worker terminated and joined",
            "error_kind": "timeout", "timeout_seconds": timeout,
            "wall_ms": (time.monotonic() - started) * 1000}


class Cancelled(BaseException):
    def __init__(self, signum: int): self.signum = signum


@contextmanager
def cancellation_signals():
    previous = {}
    def cancel(signum, frame): raise Cancelled(signum)
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, cancel)
    try:
        yield
    finally:
        for signum, handler in previous.items(): signal.signal(signum, handler)


