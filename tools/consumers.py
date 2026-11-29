# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Sequential public product execution without corpus or campaign policy.

Callers select explicit authenticated products before opening a session. Each
session owns either one child protocol owner or one in-process ctypes handle.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
import time
from raw_protocol import (DATABAR_SUBTYPES, ITF_SUBTYPES, OPERATIONS, PDF417_SUBTYPES, QR_SUBTYPES,
                          RETAIL_SUBTYPES, SUPPLEMENT_POLICIES, ProcessConsumer,
                          request_options, supplied_quads, supported_mask, symbology_names, validate_budget,
                          validate_result_barcode)

JAVA_RUNTIME_OPTIONS = ()

class Session:
    """One sequential engine, constructed outside all measured public calls.

    Executable evaluation sessions retain independent initialization/request
    watchdogs and the protocol's shutdown and reaping contract.

    Instances are sequential, not a concurrent request multiplexer. ``target``
    names the deployment and ``operation`` fixes the API for the lifetime.
    ``consumer`` owns a child when a command is supplied; otherwise ``scanner``
    owns the authenticated native handle. ``ready_info`` borrows the child's
    validated readiness dictionary, or is None for the in-process path.

    Image methods borrow grayscale bytes only for the synchronous call. Width
    and height are pixels, stride is bytes per row, and storage need only reach
    ``(height - 1) * stride + width``: final-row padding is not required.
    By default executable calls read ``entry``'s absolute raw path, which
    callers must keep stable until the response. Explicit Rust stdin mode
    instead uploads the borrowed bytes and does not need an entry. Returned
    dictionaries are independent snapshots, not views into reusable scratch.
    """

    def __init__(self, target: str, command: list[str] | None = None, *, operation: str = "scan",
                 initialization_timeout: float | None = None,
                 request_timeout: float | None = None,
                 unlimited_request_timeout: float | None = None,
                 own_process_group: bool = True, raw_stdin: bool = False, rust_native=None):
        """Open an explicit product, without building or discovering alternatives.

        Watchdog durations are seconds and require a child command; they are
        distinct from per-call millisecond API budgets. A ctypes-only session
        consumes an authenticated Rust selection, or reauthenticates the explicit
        BARRY_BUILD_PROOF and BARRY_RUST_CONSUMER_COMMANDS before loading.
        Java commands may not override the authenticated JNI runtime profile.
        Raw stdin requires an explicit Rust command with --raw-stdin.
        Initialization errors propagate without a usable session.
        """
        if target not in ("rust", "java", "wasm", "wasm-threads", "c-static", "c-shared", "ctypes"):
            raise ValueError("unknown maintained consumer target")
        if operation not in OPERATIONS:
            raise ValueError("unknown consumer operation")
        if type(raw_stdin) is not bool or (raw_stdin and (target != "rust" or command is None)):
            raise ValueError("raw stdin requires an explicit Rust evaluation command")
        if command is None and target != "ctypes":
            raise ValueError("executable target requires an independent consumer command")
        if command is None and any(timeout is not None for timeout in (
                initialization_timeout, request_timeout, unlimited_request_timeout)):
            raise ValueError("in-process watchdogs require an isolated session owner")
        if rust_native is not None and (target != "ctypes" or command is not None):
            raise ValueError("Rust native selection is only for in-process ctypes")
        if target == "java":
            if command[1:1 + len(JAVA_RUNTIME_OPTIONS)] != list(JAVA_RUNTIME_OPTIONS) or any(arg.startswith("-XX:") for arg in command):
                raise ValueError("Java command must use the authenticated native-JNI profile")
        self.target = target
        self.operation = operation
        self.raw_stdin = raw_stdin
        self.consumer = (ProcessConsumer(command, operation=operation,
                                         initialization_timeout=initialization_timeout,
                                         request_timeout=request_timeout,
                                         unlimited_request_timeout=unlimited_request_timeout,
                                         own_process_group=own_process_group, target=target, raw_stdin=raw_stdin)
                         if command is not None else None)
        self.scanner = None
        if self.consumer is None:
            from barry.native import NativeScanner
            from prepare_consumers import authenticate_inputs, selected_native_library
            if rust_native is None:
                proof = os.environ.get("BARRY_BUILD_PROOF")
                commands = os.environ.get("BARRY_RUST_CONSUMER_COMMANDS")
                if not proof or not commands:
                    raise ValueError("ABI15 session requires BARRY_BUILD_PROOF and BARRY_RUST_CONSUMER_COMMANDS")
                rust_native = authenticate_inputs(commands, proof)["selected_rust"]
            self.scanner = NativeScanner(selected_native_library(rust_native))

        self.ready_info = self.consumer.ready_info if self.consumer is not None else None

    def _child_entry(self, entry, width, height, stride):
        if self.raw_stdin:
            return {"width": width, "height": height, "stride": stride}
        if entry is None:
            raise ValueError("external consumer requires raw fixture path")
        return entry

    def _mask(self, value):
        """Resolve None to deployment capability; preserve an explicit empty mask."""
        value = supported_mask(self.target) if value is None else value
        symbology_names(value)
        if value & ~supported_mask(self.target):
            raise ValueError("requested symbologies unsupported by this deployment")
        return value

    @staticmethod
    def _selection(options):
        from barry import EanUpcOptions, ItfOptions, SymbologySelection
        return SymbologySelection(
            symbology_names(options["enabled_mask"]),
            EanUpcOptions(tuple(name for bit, name in enumerate(RETAIL_SUBTYPES)
                               if options["ean_upc_subtypes"] & (1 << bit)),
                          SUPPLEMENT_POLICIES[options["supplement_policy"]]),
            ItfOptions(tuple(name for bit, name in enumerate(ITF_SUBTYPES)
                             if options["itf_subtypes"] & (1 << bit)),
                       min_length=options["itf_min_length"],
                       max_length=None if options["itf_max_length"] == -1 else options["itf_max_length"]),
            qr_subtypes=tuple(name for bit, name in enumerate(QR_SUBTYPES)
                              if options["qr_subtypes"] & (1 << bit)),
            pdf417_subtypes=tuple(name for bit, name in enumerate(PDF417_SUBTYPES)
                                  if options["pdf417_subtypes"] & (1 << bit)),
            databar_subtypes=tuple(name for bit, name in enumerate(DATABAR_SUBTYPES)
                                   if options["databar_subtypes"] & (1 << bit)),
            databar_read_linked_component=bool(options["databar_read_linked_component"]))

    def _operation(self, operation):
        """Reject operation changes before touching the session's engine."""
        if operation != self.operation:
            raise ValueError("consumer operation mismatch")

    @staticmethod
    def _result(result, outer_ms, options):
        """Copy the result and local API duration with the exact submitted options."""
        from barry.results import result_to_dict
        value = result_to_dict(result)
        for barcode in value.get("barcodes", ()):
            validate_result_barcode(barcode, options)
        value["outer_elapsed_ms"] = outer_ms
        value["request_options"] = options
        return value

    def scan(self, data: bytes, width: int, height: int, stride: int,
             entry: dict | None = None, *, budget_ms: int | None = None, max_regions: int = 32,
             symbology_mask: int | None = None, ean_upc_subtypes: int = 15, supplement_policy: int = 0,
             itf_subtypes: int = 7, itf_min_length: int = 0, itf_max_length: int = -1,
             qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
             databar_read_linked_component: int = 1) -> dict:
        """Localize then decode, capped at max_regions (normally 1..128).

        None/zero budget means unlimited; positive integer milliseconds retain
        the engine's deadline/partial-result semantics. None mask enables the
        deployment's formats; zero enables none. Only the path transport
        requires entry and ignores the in-memory image.
        """
        self._operation("scan")
        symbology_mask = self._mask(symbology_mask)
        options = request_options(validate_budget(budget_ms, self.target), symbology_mask,
                                  ean_upc_subtypes, supplement_policy, max_regions, itf_subtypes=itf_subtypes,
                                  itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                                  qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes,
                                  databar_subtypes=databar_subtypes,
                                  databar_read_linked_component=databar_read_linked_component)
        if type(budget_ms) is int and budget_ms == 0:
            budget_ms = None
        if self.consumer is not None:
            entry = self._child_entry(entry, width, height, stride)
            return self.consumer.scan(entry, budget_ms=budget_ms, max_regions=max_regions,
                                      symbology_mask=symbology_mask, ean_upc_subtypes=ean_upc_subtypes,
                                      supplement_policy=supplement_policy, itf_subtypes=itf_subtypes,
                                      itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                                      qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes,
                                      databar_subtypes=databar_subtypes,
                                      databar_read_linked_component=databar_read_linked_component,
                                      data=data if self.raw_stdin else None)
        start = time.perf_counter()
        result = self.scanner.scan_gray(data, width, height, stride,
                                        budget_ms=budget_ms, max_regions=max_regions,
                                        symbologies=self._selection(options))
        return self._result(result, (time.perf_counter() - start) * 1000, options)

    def find_regions(self, data: bytes, width: int, height: int, stride: int,
                     entry: dict | None = None, *, budget_ms: int | None = None, max_regions: int = 32,
                     symbology_mask: int | None = None, ean_upc_subtypes: int = 15,
                     supplement_policy: int = 0, itf_subtypes: int = 7,
                     itf_min_length: int = 0, itf_max_length: int = -1,
                     qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
                     databar_read_linked_component: int = 1) -> dict:
        """Return localization geometry, not decoded payloads, using scan options.

        Geometry stays in source-image pixel coordinates. Image ownership,
        external entry selection, format masks and budget units match scan().
        """
        self._operation("find_regions")
        symbology_mask = self._mask(symbology_mask)
        options = request_options(validate_budget(budget_ms, self.target), symbology_mask,
                                  ean_upc_subtypes, supplement_policy, max_regions, itf_subtypes=itf_subtypes,
                                  itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                                  qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes,
                                  databar_subtypes=databar_subtypes,
                                  databar_read_linked_component=databar_read_linked_component)
        if type(budget_ms) is int and budget_ms == 0:
            budget_ms = None
        if self.consumer is not None:
            entry = self._child_entry(entry, width, height, stride)
            return self.consumer.find_regions(entry, budget_ms=budget_ms, max_regions=max_regions,
                                              symbology_mask=symbology_mask, ean_upc_subtypes=ean_upc_subtypes,
                                              supplement_policy=supplement_policy, itf_subtypes=itf_subtypes,
                                              itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                                              qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes,
                                              databar_subtypes=databar_subtypes,
                                              databar_read_linked_component=databar_read_linked_component,
                                              data=data if self.raw_stdin else None)
        start = time.perf_counter()
        result = self.scanner.find_regions_gray(data, width, height, stride,
                                                budget_ms=budget_ms, max_regions=max_regions,
                                                symbologies=self._selection(options))
        return self._result(result, (time.perf_counter() - start) * 1000, options)

    def decode_regions(self, data: bytes, width: int, height: int, stride: int, regions,
                       entry: dict | None = None, *, budget_ms: int | None = None,
                       symbology_mask: int | None = None, ean_upc_subtypes: int = 15,
                       supplement_policy: int = 0, itf_subtypes: int = 7,
                       itf_min_length: int = 0, itf_max_length: int = -1,
                       qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
                       databar_read_linked_component: int = 1) -> dict:
        """Decode supplied convex image-space quadrilaterals without localization.

        Region normalization is shared with the Python API. The path transport
        keeps a temporary JSON file through the response; Rust stdin sends the
        quads inline. Both use the exact supplied count, including zero.
        """
        self._operation("decode_regions")
        budget = validate_budget(budget_ms, self.target)
        symbology_mask = self._mask(symbology_mask)
        if type(budget_ms) is int and budget_ms == 0:
            budget_ms = None
        import barry
        corners = barry._decoding_regions(regions)
        options = request_options(budget, symbology_mask, ean_upc_subtypes, supplement_policy, len(corners),
                                  itf_subtypes=itf_subtypes, itf_min_length=itf_min_length,
                                  itf_max_length=itf_max_length, qr_subtypes=qr_subtypes,
                                  pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                                  databar_read_linked_component=databar_read_linked_component)
        if self.consumer is not None:
            entry = self._child_entry(entry, width, height, stride)
            quads = [list(quad) for quad in corners]
            kwargs = dict(budget_ms=budget_ms, max_regions=len(quads), symbology_mask=symbology_mask,
                          ean_upc_subtypes=ean_upc_subtypes, supplement_policy=supplement_policy,
                          itf_subtypes=itf_subtypes, itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                          qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                          databar_read_linked_component=databar_read_linked_component)
            if self.raw_stdin:
                return self.consumer.decode_regions(entry, quads, data=data, **kwargs)
            supplied_quads(quads)
            with tempfile.TemporaryDirectory(prefix="barry-regions-") as directory:
                path = Path(directory) / "regions.json"
                path.write_text(json.dumps(quads, allow_nan=False), encoding="utf-8")
                return self.consumer.decode_regions(entry, path, **kwargs)
        start = time.perf_counter()
        result = self.scanner.decode_regions_gray(data, width, height, stride, regions,
                                                  budget_ms=budget_ms,
                                                  symbologies=self._selection(options))
        return self._result(result, (time.perf_counter() - start) * 1000, options)

    def close(self):
        """Release the child or native handle; child shutdown failures propagate.

        This is explicit ownership cleanup, not a context-manager hook. Repeated
        child closure is harmless; scanner closure follows NativeScanner rules.
        """
        if self.consumer is not None:
            self.consumer.close()
        if self.scanner is not None and hasattr(self.scanner, "close"):
            self.scanner.close()
