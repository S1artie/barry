# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Explicit line-oriented transport for independent unified consumers.

Scan and localization use sixteen TAB fields:
width,height,stride,budget_ms,enabled_mask,ean_upc_subtypes,supplement_policy,
itf_subtypes,itf_min_length,itf_max_length,qr_subtypes,pdf417_subtypes,databar_subtypes,
databar_read_linked_component,cap,path.
The linked-component word is 0 (primary only) or 1 (read the component).
ITF length words are signed decimal; zero is the canonical minimum and -1 is
the unbounded maximum.
Supplied decoding adds an absolute JSON path containing only eight-number quads.
Rust's explicit binary transport instead appends quad JSON and pixel lengths
to the first fifteen fields, followed by the two byte segments with no delimiter.
Budget 0 means unlimited; finite budgets are checked against the target representation.

The operation is fixed at process launch, not sent in each line. Stdout contains
only one JSON object per acknowledgment/response; stderr remains diagnostic.
There are no request IDs, concurrent requests, automatic retries or restarts.
Path callers own stable raw/region files until each synchronous response.
JSON results own their payload lists and metadata independently of child reuse.
"""
from __future__ import annotations
import json
import math
from pathlib import Path, PureWindowsPath
import subprocess
import os
import queue
import select
import signal
import threading
import time

from itertools import chain

if os.name == "nt":
    import _winapi
    import msvcrt
    from asyncio.windows_utils import PipeHandle, pipe as _windows_pipe

    class _WindowsPipeWriter(PipeHandle):
        @property
        def closed(self):
            return self.handle is None

        def write(self, pending: memoryview, deadline: float) -> int:
            """Wait for one overlapped write; drain canceled I/O before releasing its buffer."""
            operation, status = _winapi.WriteFile(self.handle, pending, overlapped=True)
            if status == _winapi.ERROR_IO_PENDING:
                try:
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("consumer request watchdog expired")
                        # Preserve the absolute deadline across timeouts and avoid INFINITE.
                        milliseconds = math.ceil(min(remaining, 4_294_967) * 1000)
                        if _winapi.WaitForSingleObject(operation.event, milliseconds) == _winapi.WAIT_OBJECT_0:
                            break
                except BaseException:
                    operation.cancel()
                    operation.GetOverlappedResult(True)
                    raise
            written, error = operation.GetOverlappedResult(False)
            if error:
                raise OSError(0, "consumer pipe write failed", None, error)
            return written

    def _spawn_windows_consumer(command, **kwargs):
        # Only the parent writer is overlapped. The child reads normal synchronous stdin.
        read_handle, write_handle = _windows_pipe(overlapped=(False, True), bufsize=64 * 1024)
        writer = _WindowsPipeWriter(write_handle)
        try:
            try:
                read_fd = msvcrt.open_osfhandle(read_handle, os.O_RDONLY | os.O_BINARY)
            except BaseException:
                _winapi.CloseHandle(read_handle)
                raise
            try:
                process = subprocess.Popen(command, stdin=read_fd, **kwargs)
            finally:
                os.close(read_fd)
        except BaseException:
            writer.close()
            raise
        process.stdin = writer
        return process

# Retired retail/ITF IDs and the old MicroPDF417 ID are not requestable bits.
OPERATIONS = {"scan": None, "find_regions": "--localize", "decode_regions": "--decode-regions"}
PROTOCOL_VERSION = 11
OPTIONS_CONTRACT_VERSION = 6
RAW_STDIN_TRANSPORT = "raw-stdin-v1"
_MAX_RAW_HEADER = 512
_MAX_RAW_QUADS = 64 * 1024
_MAX_RAW_EXTENT = 100_000_000
# The raw8 registry still had a separate MicroPDF417 family; raw9 and raw10
# share the subsequent registry, independently of any live additions.
_RAW8_SYMBOLOGY_IDS = {
    5: "CODE_128", 6: "CODE_39", 7: "CODE_93",
    10: "QR_CODE", 11: "DATA_MATRIX", 12: "PDF417", 13: "MICROPDF417", 14: "AZTEC",
    15: "MAXICODE", 16: "GS1_DATABAR", 17: "DOTCODE", 18: "EAN_UPC", 19: "ITF",
}
_RAW9_10_SYMBOLOGY_IDS = {i: name for i, name in _RAW8_SYMBOLOGY_IDS.items() if i != 13}
SYMBOLOGY_IDS = {**_RAW9_10_SYMBOLOGY_IDS, 20: "HAN_XIN"}
SYMBOLOGY_NAMES = tuple(SYMBOLOGY_IDS.values())
ALL_FAMILIES = sum(1 << (identifier - 1) for identifier in SYMBOLOGY_IDS)
RETAINED_ITF_ALL_FAMILIES = 0x7fe70
RETAINED_SUBTYPE_ALL_FAMILIES = 0x7ee70
RETAINED_LINKED_COMPONENT_ALL_FAMILIES = 0x7ee70
_RAW_CAPABILITIES = {
    8: RETAINED_ITF_ALL_FAMILIES,
    9: RETAINED_SUBTYPE_ALL_FAMILIES,
    10: RETAINED_LINKED_COMPONENT_ALL_FAMILIES,
    11: ALL_FAMILIES,
}
_RAW_SYMBOLOGY_IDS = {
    8: _RAW8_SYMBOLOGY_IDS, 9: _RAW9_10_SYMBOLOGY_IDS, 10: _RAW9_10_SYMBOLOGY_IDS, 11: SYMBOLOGY_IDS,
}
_RAW_FAMILY_IDS = {epoch: {name: i for i, name in ids.items()}
                   for epoch, ids in _RAW_SYMBOLOGY_IDS.items()}
RETAIL_SUBTYPES = ("EAN_13", "EAN_8", "UPC_A", "UPC_E")
RETAIL_WIDTHS = dict(zip(RETAIL_SUBTYPES, (13, 8, 12, 8)))
SUPPLEMENT_POLICIES = ("IGNORE", "READ_IF_FOUND", "REQUIRE_2", "REQUIRE_5", "REQUIRE_2_OR_5")
ITF_SUBTYPES = ("STANDARD", "IATA_2_OF_5", "ITF_14")
QR_SUBTYPES = ("MODEL_1", "MODEL_2", "MICRO_QR")
PDF417_SUBTYPES = ("STANDARD", "MICROPDF417")
DATABAR_SUBTYPES = ("OMNIDIRECTIONAL", "TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL",
                    "LIMITED", "EXPANDED", "EXPANDED_STACKED")
_ADDED_SUBTYPE_FIELDS = ("qr_subtypes", "pdf417_subtypes", "databar_subtypes")
_ITF_SELECTION_FIELDS = ("enabled_mask", "ean_upc_subtypes", "supplement_policy",
                         "itf_subtypes", "itf_min_length", "itf_max_length")
_LINKED_COMPONENT_FIELD = "databar_read_linked_component"
_SELECTION_FIELDS = (*_ITF_SELECTION_FIELDS, *_ADDED_SUBTYPE_FIELDS, _LINKED_COMPONENT_FIELD)
_ITF_REQUEST_FIELDS = {"protocol_version", "options_contract", "budget_ms", "max_regions", *_ITF_SELECTION_FIELDS}
_SUBTYPE_REQUEST_FIELDS = _ITF_REQUEST_FIELDS.union(_ADDED_SUBTYPE_FIELDS)
_REQUEST_FIELDS = _SUBTYPE_REQUEST_FIELDS | {_LINKED_COMPONENT_FIELD}
_MAX_ITF_BOUND = 2**31 - 1
# Allocation facts are fixed per process: available CPUs, allowed participants
# (caller included), and allocated pool helpers. Used/peak facts describe image
# work and must be zero at ready, not inferred from pool allocation.
EXECUTION_FIELDS = {"available_cpus", "participant_limit", "pool_helpers",
                    "participants_used", "peak_participants"}


def supported_mask(target, *, protocol_version=PROTOCOL_VERSION):
    """Return the common deployment capability for the specified raw epoch."""
    if type(protocol_version) is not int or protocol_version not in _RAW_CAPABILITIES:
        raise ValueError("unknown raw protocol version")
    return _RAW_CAPABILITIES[protocol_version]


def _validate_family_mask(mask, protocol_version):
    allowed = supported_mask(None, protocol_version=protocol_version)
    if type(mask) is not int or mask < 0 or mask & ~allowed:
        raise ValueError(f"unknown symbology mask bits for raw{protocol_version}")


def symbology_names(mask, *, protocol_version=PROTOCOL_VERSION):
    """Map exact integer bits to ordered names in the specified raw epoch."""
    _validate_family_mask(mask, protocol_version)
    return tuple(name for identifier, name in _RAW_SYMBOLOGY_IDS[protocol_version].items()
                 if mask & (1 << (identifier - 1)))


def single_symbology_mask(name, *, protocol_version=PROTOCOL_VERSION):
    """Return the wire bit for one canonical name in the specified raw epoch."""
    return 1 << (symbology_id(name, protocol_version=protocol_version) - 1)


def symbology_id(name, *, protocol_version=PROTOCOL_VERSION):
    """Map one canonical family to its explicit wire identifier for this raw epoch."""
    if type(protocol_version) is not int or protocol_version not in _RAW_FAMILY_IDS:
        raise ValueError("unknown raw protocol version")
    try:
        return _RAW_FAMILY_IDS[protocol_version][name]
    except (KeyError, TypeError) as error:
        raise ValueError("unknown symbology name") from error


def request_options(budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy, max_regions, *,
                    itf_subtypes=7, itf_min_length=0, itf_max_length=-1,
                    qr_subtypes=7, pdf417_subtypes=3, databar_subtypes=127,
                    databar_read_linked_component=1):
    """Return the ten selection words and call context, preserving disabled-parent choices."""
    return _linked_component_request_options(
        PROTOCOL_VERSION, OPTIONS_CONTRACT_VERSION, budget_ms, enabled_mask, ean_upc_subtypes,
        supplement_policy, max_regions, itf_subtypes, itf_min_length, itf_max_length,
        qr_subtypes, pdf417_subtypes, databar_subtypes, databar_read_linked_component)


def retained_linked_component_request_options(
        budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy, max_regions, *,
        itf_subtypes=7, itf_min_length=0, itf_max_length=-1,
        qr_subtypes=7, pdf417_subtypes=3, databar_subtypes=127, databar_read_linked_component=1):
    """Build the literal raw10/options6 envelope for read-only historical replay."""
    return _linked_component_request_options(
        10, 6, budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy, max_regions,
        itf_subtypes, itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes,
        databar_subtypes, databar_read_linked_component)


def _linked_component_request_options(protocol_version, options_contract, budget_ms, enabled_mask,
                                      ean_upc_subtypes, supplement_policy, max_regions, itf_subtypes,
                                      itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes,
                                      databar_subtypes, databar_read_linked_component):
    _validate_linked_component_word(databar_read_linked_component)
    return {**_subtype_request_fields(protocol_version, budget_ms, enabled_mask, ean_upc_subtypes,
                                      supplement_policy, max_regions, itf_subtypes, itf_min_length,
                                      itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes),
            "protocol_version": protocol_version, "options_contract": options_contract,
            _LINKED_COMPONENT_FIELD: databar_read_linked_component}


def retained_subtype_request_options(budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy,
                                     max_regions, *, itf_subtypes=7, itf_min_length=0, itf_max_length=-1,
                                     qr_subtypes=7, pdf417_subtypes=3, databar_subtypes=127):
    """Build the literal raw9/options5 envelope for read-only historical replay."""
    return {**_subtype_request_fields(9, budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy,
                                      max_regions, itf_subtypes, itf_min_length, itf_max_length,
                                      qr_subtypes, pdf417_subtypes, databar_subtypes),
            "protocol_version": 9, "options_contract": 5}


def _validate_linked_component_word(word):
    if type(word) is not int or word not in (0, 1):
        raise ValueError("invalid DataBar linked-component selection")


def _subtype_request_fields(protocol_version, budget_ms, enabled_mask, ean_upc_subtypes,
                            supplement_policy, max_regions, itf_subtypes, itf_min_length,
                            itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes):
    _validate_family_mask(enabled_mask, protocol_version)
    for value, subtypes, name in ((qr_subtypes, QR_SUBTYPES, "QR"),
                                  (pdf417_subtypes, PDF417_SUBTYPES, "PDF417"),
                                  (databar_subtypes, DATABAR_SUBTYPES, "DataBar")):
        if type(value) is not int or not 0 <= value < 1 << len(subtypes):
            raise ValueError(f"invalid {name} subtype selection")
    return {"budget_ms": budget_ms, "enabled_mask": enabled_mask,
            **_retail_and_itf_selection(ean_upc_subtypes, supplement_policy,
                                        itf_subtypes, itf_min_length, itf_max_length),
            "qr_subtypes": qr_subtypes, "pdf417_subtypes": pdf417_subtypes,
            "databar_subtypes": databar_subtypes, "max_regions": max_regions}


def retained_itf_request_options(budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy,
                                 max_regions, *, itf_subtypes=7, itf_min_length=0, itf_max_length=-1):
    """Build the literal raw8/options4 envelope for read-only historical replay."""
    _validate_family_mask(enabled_mask, 8)
    return {"protocol_version": 8, "options_contract": 4, "budget_ms": budget_ms,
            "enabled_mask": enabled_mask,
            **_retail_and_itf_selection(ean_upc_subtypes, supplement_policy,
                                        itf_subtypes, itf_min_length, itf_max_length),
            "max_regions": max_regions}


def _retail_and_itf_selection(ean_upc_subtypes, supplement_policy,
                              itf_subtypes, itf_min_length, itf_max_length):
    if (type(ean_upc_subtypes) is not int or not 0 <= ean_upc_subtypes <= 15
            or type(supplement_policy) is not int or not 0 <= supplement_policy < len(SUPPLEMENT_POLICIES)):
        raise ValueError("invalid EAN/UPC selection")
    if (type(itf_subtypes) is not int or not 0 <= itf_subtypes <= 7
            or type(itf_min_length) is not int or not 0 <= itf_min_length <= _MAX_ITF_BOUND
            or type(itf_max_length) is not int or not -1 <= itf_max_length <= _MAX_ITF_BOUND
            or itf_max_length != -1 and itf_min_length > itf_max_length):
        raise ValueError("invalid ITF selection")
    return {"ean_upc_subtypes": ean_upc_subtypes, "supplement_policy": supplement_policy,
            "itf_subtypes": itf_subtypes, "itf_min_length": itf_min_length, "itf_max_length": itf_max_length}


def validate_budget(value, target=None):
    """Encode None as unlimited zero, preserving exact integer milliseconds.

    Wasm uses JS safe integers, Java signed longs, native unsigned 64-bit values.
    These API budgets are not the supervisor's seconds-based transport timeout.
    """
    maximum = (2**53 - 1 if target in ("wasm", "wasm-threads") else
               2**63 - 1 if target == "java" else 2**64 - 1)
    if value is not None and (type(value) is not int or not 0 <= value <= maximum):
        raise ValueError("budget_ms is outside the target's exact nonnegative integer representation")
    return 0 if value is None else value


def validate_execution(value, allocation=None):
    """Validate allocation/participation consistency and return the same dictionary.

    With allocation supplied, CPU/limit/helper facts must match readiness.
    No CPU utilization or scheduling claim is derived from these counts.
    """
    if (type(value) is not dict or set(value) != EXECUTION_FIELDS
            or any(type(value[name]) is not int or value[name] < 0 for name in EXECUTION_FIELDS)):
        raise ValueError("invalid execution facts")
    available, limit = value["available_cpus"], value["participant_limit"]
    used, peak = value["participants_used"], value["peak_participants"]
    if (not 1 <= limit <= available or not 0 <= used <= limit or not 0 <= peak <= used
            or value["pool_helpers"] >= available
            or allocation is not None and any(value[name] != allocation[name] for name in
                                               ("available_cpus", "participant_limit", "pool_helpers"))):
        raise ValueError("inconsistent execution allocation or participation")
    return value


def validate_ready(value, operation, target=None, *, raw_stdin=False):
    """Accept only live raw11/options6 readiness, with ABI16/JNI12 for Java."""
    return _validate_ready(value, operation, target, raw_stdin,
                           PROTOCOL_VERSION, OPTIONS_CONTRACT_VERSION, 16, 12)


def validate_retained_linked_component_ready(value, operation, target=None, *, raw_stdin=False):
    """Authenticate a literal raw10/options6 readiness record in offline replay only."""
    return _validate_ready(value, operation, target, raw_stdin, 10, 6, 15, 11)


def validate_retained_subtype_ready(value, operation, target=None, *, raw_stdin=False):
    """Authenticate a literal raw9/options5 readiness record in offline replay only."""
    return _validate_ready(value, operation, target, raw_stdin, 9, 5, 14, 10)


def validate_retained_itf_ready(value, operation, target=None, *, raw_stdin=False):
    """Authenticate a literal raw8/options4 readiness record in offline replay only."""
    return _validate_ready(value, operation, target, raw_stdin, 8, 4, 13, 9)


def _validate_ready(value, operation, target, raw_stdin, protocol, options, abi, bridge):
    fields = {"ready", "operation", "protocol_version", "options_contract", "supported_symbologies", "execution"}
    jni_fields = {"abi_version", "bridge_version"}
    if raw_stdin:
        fields.add("input_transport")
    allowed = (fields,) if raw_stdin else (fields, fields | jni_fields)
    if (type(value) is not dict or set(value) not in allowed
            or (raw_stdin and (target != "rust" or value["input_transport"] != RAW_STDIN_TRANSPORT))
            or value.get("ready") is not True
            or value.get("operation") != operation
            or type(value.get("protocol_version")) is not int or value["protocol_version"] != protocol
            or type(value.get("options_contract")) is not int or value["options_contract"] != options
            or type(value.get("supported_symbologies")) is not int
            or value["supported_symbologies"] != supported_mask(target, protocol_version=protocol)):
        raise ValueError(f"invalid raw{protocol} readiness acknowledgment")
    validate_execution(value.get("execution"))
    if value["execution"]["participants_used"] != 0 or value["execution"]["peak_participants"] != 0:
        raise ValueError("readiness must precede all image work")
    if target == "java" or jni_fields & set(value):
        if (type(value.get("abi_version")) is not int or value["abi_version"] != abi
                or type(value.get("bridge_version")) is not int or value["bridge_version"] != bridge):
            raise ValueError(f"invalid ABI{abi}/JNI{bridge} readiness identity")
    return value


def validate_qr_info(barcode: dict, request=None) -> None:
    """Validate physical subtype and QR evidence, optionally against the submitted selection."""
    _validate_qr_info(barcode, request, retained=False)


def validate_retained_qr_info(barcode: dict) -> None:
    """Validate the historical subtype-free, Model 2-only QR metadata."""
    _validate_qr_info(barcode, None, retained=True)


def _validate_qr_info(barcode, request, *, retained):

    # QR uses one decoded-symbol observation, not linear scanline voting.
    # Negative sentinels represent absent application/sequence fields; their
    # combinations must agree with FNC1 and structured-append presence.
    info = barcode.get("qr_info")
    if barcode.get("symbology") != "QR_CODE":
        if info is not None:
            raise ValueError("linear barcode cannot carry QR metadata")
        return
    names = ("version", "error_correction", "mask", "corrected_codewords", "fnc1",
             "application_indicator", "sequence_index", "sequence_count", "sequence_parity")
    fields = set(names) if retained else {*names, "subtype"}
    if type(info) is not dict or set(info) != fields:
        raise ValueError("QR barcode requires complete qr_info")
    subtype = "MODEL_2" if retained else info["subtype"]
    if subtype not in QR_SUBTYPES or (request is not None and (
            not request["enabled_mask"] & single_symbology_mask("QR_CODE")
            or not request["qr_subtypes"] & (1 << QR_SUBTYPES.index(subtype)))):
        raise ValueError("QR subtype is invalid or outside the original selection")
    version, level = info["version"], info["error_correction"]
    if (any(type(info[name]) is not int for name in names if name != "error_correction")
            or info["corrected_codewords"] < 0 or info["fnc1"] not in (0, 1, 2)
            or not -1 <= info["application_indicator"] <= 255
            or not -1 <= info["sequence_index"] <= 15
            or not 0 <= info["sequence_count"] <= 16
            or not -1 <= info["sequence_parity"] <= 255):
        raise ValueError("invalid qr_info values")
    if subtype == "MICRO_QR":
        levels = (("DETECTION_ONLY",), ("L", "M"), ("L", "M"), ("L", "M", "Q"))
        if (not 1 <= version <= len(levels) or level not in levels[version - 1]
                or not 0 <= info["mask"] <= 3 or info["fnc1"] != 0 or info["sequence_count"] != 0
                or version == 1 and info["corrected_codewords"] != 0):
            raise ValueError("invalid Micro QR version, level, mask or controls")
    elif (not 1 <= version <= (14 if subtype == "MODEL_1" else 40)
          or level not in ("L", "M", "Q", "H") or not 0 <= info["mask"] <= 7):
        raise ValueError("invalid QR version, level or mask")
    if ((info["sequence_count"] == 0 and
         (info["sequence_index"] != -1 or info["sequence_parity"] != -1))
            or (info["sequence_count"] > 0 and
                (not 0 <= info["sequence_index"] < info["sequence_count"]
                 or info["sequence_parity"] < 0))
            or (info["fnc1"] != 2 and info["application_indicator"] != -1)
            or (info["fnc1"] == 2 and not (
                0 <= info["application_indicator"] <= 99
                or 165 <= info["application_indicator"] <= 190
                or 197 <= info["application_indicator"] <= 222))):
        raise ValueError("inconsistent qr_info presence")
    if (barcode.get("votes") != 1 or type(barcode.get("votes")) is not int
            or barcode.get("scanlines") != 0 or type(barcode.get("scanlines")) is not int
            or type(barcode.get("fit_error")) not in (int, float)
            or not math.isfinite(barcode["fit_error"]) or barcode["fit_error"] < 0
            or any(type(barcode.get(name)) is not int for name in ("left", "top", "right", "bottom"))
            or barcode["left"] < 0 or barcode["top"] < 0
            or barcode["right"] < barcode["left"] or barcode["bottom"] < barcode["top"]
            or type(barcode.get("text")) is not str
            or len(barcode["text"].encode("utf-8")) > 8192):
        raise ValueError("invalid QR payload or evidence")


def validate_data_matrix_info(barcode: dict) -> None:
    """Require counted logical bytes and complete ECC200 metadata."""

    # Counted bytes are authoritative even when the text view is absent.
    # Restrict dimensions to ECC200 layouts and cross-check GS1/FNC1/append
    # presence instead of accepting independently plausible but incoherent fields.
    info = barcode.get("data_matrix_info")
    if barcode.get("symbology") != "DATA_MATRIX":
        if info is not None:
            raise ValueError("non-Data-Matrix barcode cannot carry Data Matrix metadata")
        return
    names = ("payload_bytes", "has_text", "rows", "columns", "eci", "gs1",
             "corrected_codewords", "macro", "sequence_index", "sequence_count",
             "sequence_file_id", "reader_programming", "fnc1_position", "application_indicator")
    if type(info) is not dict or set(info) != set(names):
        raise ValueError("Data Matrix barcode requires complete data_matrix_info")
    payload = info["payload_bytes"]
    if (type(payload) is not list or len(payload) > 4096
            or any(type(value) is not int or not 0 <= value <= 255 for value in payload)):
        raise ValueError("invalid counted Data Matrix payload bytes")
    flags = ("has_text", "gs1", "reader_programming")
    integers = tuple(name for name in names if name not in flags and name != "payload_bytes")
    square = (10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40,
              44, 48, 52, 64, 72, 80, 88, 96, 104, 120, 132, 144)
    rectangles = ((8, 18), (8, 32), (12, 26), (12, 36), (16, 36), (16, 48))
    if (any(type(info[name]) is not bool for name in flags)
            or any(type(info[name]) is not int for name in integers)):
        raise ValueError("invalid Data Matrix metadata types")
    if ((info["rows"], info["columns"]) not in rectangles and not
            (info["rows"] == info["columns"] and info["rows"] in square)
            or not -1 <= info["eci"] <= 999999 or info["corrected_codewords"] < 0
            or info["macro"] not in (0, 5, 6)
            or not -1 <= info["sequence_index"] <= 15
            or not 0 <= info["sequence_count"] <= 16
            or not -1 <= info["sequence_file_id"] <= 64516
            or info["fnc1_position"] not in (0, 1, 2)
            or not -1 <= info["application_indicator"] <= 255):
        raise ValueError("invalid Data Matrix metadata values")
    if ((info["sequence_count"] == 0 and
         (info["sequence_index"] != -1 or info["sequence_file_id"] != -1))
            or (info["sequence_count"] > 0 and
                (not 0 <= info["sequence_index"] < info["sequence_count"]
                 or info["sequence_file_id"] < 1))
            or info["gs1"] != (info["fnc1_position"] == 1)
            or (info["fnc1_position"] != 2 and info["application_indicator"] != -1)
            or (info["fnc1_position"] == 2 and not (
                66 <= info["application_indicator"] <= 91
                or 98 <= info["application_indicator"] <= 123
                or 130 <= info["application_indicator"] <= 229))):
        raise ValueError("inconsistent Data Matrix metadata presence")
    if (type(barcode.get("text")) is not str
            or len(barcode["text"].encode("utf-8")) > 8192
            or (not info["has_text"] and barcode["text"] != "")
            or barcode.get("votes") != 1 or type(barcode.get("votes")) is not int
            or barcode.get("scanlines") != 0 or type(barcode.get("scanlines")) is not int
            or type(barcode.get("fit_error")) not in (int, float)
            or not math.isfinite(barcode["fit_error"]) or barcode["fit_error"] < 0
            or any(type(barcode.get(name)) is not int for name in ("left", "top", "right", "bottom"))
            or barcode["left"] < 0 or barcode["top"] < 0
            or barcode["right"] < barcode["left"] or barcode["bottom"] < barcode["top"]):
        raise ValueError("invalid Data Matrix text view or evidence")


def validate_pdf417_info(barcode: dict, request=None) -> None:
    """Validate unified PDF417 variant evidence and the requested subtype."""
    _validate_pdf417_info(barcode, request, retained=False)


def validate_retained_pdf417_info(barcode: dict) -> None:
    """Validate historical PDF evidence with a separate MicroPDF417 family."""
    _validate_pdf417_info(barcode, None, retained=True)


def _validate_pdf417_info(barcode, request, *, retained):

    # Full/Compact use level-derived parity; Micro uses its discrete layout
    # table and has no level. ECI controls carry offsets into logical bytes,
    # not Unicode characters, so strict text is reconstructed segment by segment.
    info = barcode.get("pdf417_info")
    kind = barcode.get("symbology")
    if not retained and kind == "MICROPDF417":
        raise ValueError("retired MicroPDF417 family")
    if kind != "PDF417" and not (retained and kind == "MICROPDF417"):
        if info is not None:
            raise ValueError("non-PDF barcode cannot carry PDF417 metadata")
        return
    fields = {"payload_bytes", "has_text", "variant", "rows", "columns",
              "error_correction_level", "error_correction_codewords",
              "corrected_codewords", "eci", "eci_controls",
              "reader_initialization", "macro_info"}
    if type(info) is not dict or set(info) != fields:
        raise ValueError("PDF barcode requires complete pdf417_info")
    variant = info["variant"]
    if (variant not in ("full", "compact", "micro")
            or retained and (variant == "micro") != (kind == "MICROPDF417")):
        raise ValueError("invalid PDF variant/family")
    if request is not None and (
            not request["enabled_mask"] & single_symbology_mask("PDF417")
            or not request["pdf417_subtypes"] & (2 if variant == "micro" else 1)):
        raise ValueError("PDF subtype is outside the original selection")
    payload = info["payload_bytes"]
    if (type(payload) is not list or len(payload) > 4096
            or any(type(v) is not int or not 0 <= v <= 255 for v in payload)
            or type(info["has_text"]) is not bool
            or type(info["reader_initialization"]) is not bool
            or any(type(info[k]) is not int for k in
                   ("rows", "columns", "error_correction_codewords", "corrected_codewords"))):
        raise ValueError("invalid PDF counted payload/metadata types")
    rows, columns = info["rows"], info["columns"]
    parity, level = info["error_correction_codewords"], info["error_correction_level"]
    if variant == "micro":
        layouts = {(r, c): e for c, rs, es in (
            (1, (11, 14, 17, 20, 24, 28), (7, 7, 7, 8, 8, 8)),
            (2, (8, 11, 14, 17, 20, 23, 26), (8, 9, 9, 10, 11, 13, 15)),
            (3, (6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
            (4, (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (8, 12, 14, 16, 18, 21, 26, 32, 38, 44, 50)),
        ) for r, e in zip(rs, es)}
        valid = level is None and layouts.get((rows, columns)) == parity
    else:
        valid = (3 <= rows <= 90
                 and 1 <= columns <= 30 and rows * columns <= 928
                 and type(level) is int and 0 <= level <= 8
                 and parity == 2 ** (level + 1) and rows * columns > parity + 1)
    if not valid or not 0 <= info["corrected_codewords"] <= parity:
        raise ValueError("invalid PDF variant/layout/correction")
    controls = info["eci_controls"]
    if type(controls) is not list or len(controls) > 928:
        raise ValueError("invalid PDF ECI controls")
    offset, charset, segments, opaque = 0, None, [], False
    for control in controls:
        if (type(control) is not list or len(control) != 3
                or any(type(v) is not int for v in control)):
            raise ValueError("invalid PDF ECI control triple")
        position, code, assignment = control
        limits = {927: (0, 899), 926: (900, 810899), 925: (810900, 811799)}
        if (not offset <= position <= len(payload) or code not in limits
                or not limits[code][0] <= assignment <= limits[code][1]):
            raise ValueError("invalid PDF ECI assignment/offset")
        if code == 927:
            segments.append((offset, position, charset))
            offset, charset = position, assignment
        else:
            segments.append((offset, position, charset))
            offset, opaque = position, True
    segments.append((offset, len(payload), charset))
    if (info["eci"] != charset or (info["eci"] is not None and type(info["eci"]) is not int)):
        raise ValueError("PDF last charset differs from ECI controls")
    text = barcode.get("text")
    if type(text) is not str or len(text.encode("utf-8", errors="strict")) > 8192:
        raise ValueError("invalid PDF strict text")
    if not info["has_text"]:
        if text != "":
            raise ValueError("byte-only PDF has text")
    else:
        try:
            if opaque:
                raise ValueError("unsupported PDF interpretation cannot claim text")
            codecs = {None: "ascii", 3: "iso-8859-1", 26: "utf-8"}
            expected = "".join(bytes(payload[a:b]).decode(codecs[eci], errors="strict")
                               for a, b, eci in segments)
        except (KeyError, UnicodeError) as error:
            raise ValueError("unsupported or invalid PDF strict text") from error
        if text != expected:
            raise ValueError("PDF text differs from strict byte segments")
    macro = info["macro_info"]
    # Macro optional fields remain raw codewords; validate their compaction
    # streams without interpreting them as another barcode payload.
    if macro is not None:
        if (type(macro) is not dict
                or set(macro) != {"segment_index", "file_id", "last_segment", "optional_fields"}
                or type(macro["segment_index"]) is not int or not 0 <= macro["segment_index"] <= 99998
                or type(macro["last_segment"]) is not bool
                or type(macro["file_id"]) is not str or not macro["file_id"]
                or len(macro["file_id"].encode("utf-8", errors="strict")) > 8192
                or type(macro["optional_fields"]) is not list or len(macro["optional_fields"]) > 928
                or any(type(v) is not int or not 0 <= v <= 928 for v in macro["optional_fields"])):
            raise ValueError("invalid PDF Macro metadata")
        words, position, selectors = macro["optional_fields"], 0, set()
        while position < len(words):
            if (words[position] != 923 or position + 2 >= len(words)
                    or words[position + 1] not in range(7) or words[position + 1] in selectors):
                raise ValueError("invalid PDF Macro optional selector")
            selector = words[position + 1]
            selectors.add(selector)
            position += 2
            start = position
            while position < len(words) and words[position] != 923:
                position += 1
            if position == start:
                raise ValueError("empty PDF Macro optional field")
            _validate_pdf_optional_stream(words[start:position], selector)
    if (barcode.get("qr_info") is not None or barcode.get("data_matrix_info") is not None
            or type(barcode.get("votes")) is not int or barcode["votes"] != 1
            or type(barcode.get("scanlines")) is not int or barcode["scanlines"] != 0
            or type(barcode.get("fit_error")) not in (int, float)
            or not math.isfinite(barcode["fit_error"]) or barcode["fit_error"] < 0
            or any(type(barcode.get(k)) is not int for k in ("left", "top", "right", "bottom"))
            or not 0 <= barcode["left"] <= barcode["right"]
            or not 0 <= barcode["top"] <= barcode["bottom"]):
        raise ValueError("invalid PDF physical evidence")


def validate_aztec_info(barcode: dict) -> None:
    """Require a tagged, bounded Aztec byte snapshot in each current raw record."""
    if type(barcode) is not dict or "aztec_info" not in barcode:
        raise ValueError("barcode requires nullable aztec_info")
    info = barcode["aztec_info"]
    if barcode.get("symbology") != "AZTEC":
        if info is not None:
            raise ValueError("non-Aztec barcode cannot carry Aztec metadata")
        return
    fields = {"payload_bytes", "has_text", "compact", "layers", "data_codewords",
              "corrected_codewords", "mode_corrected_codewords", "eci_controls", "gs1",
              "reader_initialization", "sequence_index", "sequence_count", "sequence_id_bytes"}
    if type(info) is not dict or set(info) != fields:
        raise ValueError("Aztec barcode requires complete aztec_info")
    payload, sequence_id = info["payload_bytes"], info["sequence_id_bytes"]
    if (type(payload) is not list or type(sequence_id) is not list
            or len(payload) + len(sequence_id) > 8192
            or any(type(v) is not int or not 0 <= v <= 255 for bank in (payload, sequence_id) for v in bank)
            or any(type(info[k]) is not bool for k in ("has_text", "compact", "gs1", "reader_initialization"))
            or any(type(info[k]) is not int for k in ("layers", "data_codewords", "corrected_codewords",
                                                     "mode_corrected_codewords", "sequence_index", "sequence_count"))):
        raise ValueError("invalid Aztec counted payload/metadata types")
    index, count = info["sequence_index"], info["sequence_count"]
    if not ((index == -1 and count == 0 and not sequence_id) or 0 <= index < count <= 26 and count >= 2):
        raise ValueError("invalid Aztec structured append")
    layers, data = info["layers"], info["data_codewords"]
    compact = info["compact"]
    if not 1 <= layers <= (4 if compact else 32):
        raise ValueError("invalid Aztec layers")
    width = 6 if layers <= 2 else 8 if layers <= 8 else 10 if layers <= 22 else 12
    words = ((88 if compact else 112) + 16 * layers) * layers // width
    if (not 1 <= data <= min(words - 3, 64 if compact else 2048)
            or not 0 <= info["corrected_codewords"] <= words - data
            or not 0 <= info["mode_corrected_codewords"] <= (5 if compact else 6)
            or info["reader_initialization"] and (
                (layers != 1 if compact else layers > 22) or data > (32 if compact else 1024)
                or data + (32 if compact else 1024) <= words)):
        raise ValueError("invalid Aztec mode/correction")
    controls = info["eci_controls"]
    if type(controls) is not list or len(controls) > 1664:
        raise ValueError("invalid Aztec ECI controls")
    previous = 0
    for control in controls:
        if (type(control) is not list or len(control) != 2
                or any(type(v) is not int for v in control)
                or not previous <= control[0] <= len(payload) or not 0 <= control[1] <= 999999):
            raise ValueError("invalid Aztec ECI offset/assignment")
        previous = control[0]
    text = barcode.get("text")
    if (type(text) is not str or type(barcode.get("votes")) is not int or barcode["votes"] != 1
            or type(barcode.get("scanlines")) is not int or barcode["scanlines"] != 0
            or any(barcode.get(k) is not None for k in ("qr_info", "data_matrix_info", "pdf417_info"))):
        raise ValueError("invalid Aztec result evidence")
    payload_bytes = bytes(payload)
    codec, start, parts = "ascii", 0, []
    try:
        for end, assignment in (*controls, (len(payload), 0)):
            if codec is None:
                raise UnicodeError("unsupported Aztec ECI")
            parts.append(payload_bytes[start:end].decode(codec, errors="strict"))
            start, codec = end, {3: "latin-1", 26: "utf-8"}.get(assignment)
        expected = "".join(parts)
        if len(expected.encode("utf-8")) > 8192:
            raise UnicodeError("Aztec text exceeds the public text bound")
    except UnicodeError:
        expected = None
    if info["has_text"] != (expected is not None) or text != (expected or ""):
        raise ValueError("invalid Aztec text projection")

def validate_maxicode_info(barcode: dict) -> None:
    """Validate exact independent MaxiCode bytes, carrier strings and text projection."""
    if type(barcode) is not dict or "maxicode_info" not in barcode:
        raise ValueError("barcode requires nullable maxicode_info")
    info = barcode["maxicode_info"]
    if barcode.get("symbology") != "MAXICODE":
        if info is not None:
            raise ValueError("non-MaxiCode barcode cannot carry MaxiCode metadata")
        return
    integer_fields = {"mode", "primary_corrected_codewords", "secondary_corrected_codewords",
                      "sequence_index", "sequence_count"}
    carrier_fields = ("postal_code", "country_code", "service_class")
    fields = {"payload_bytes", "has_text", "eci_controls", *carrier_fields, *integer_fields}
    if (type(info) is not dict or set(info) != fields or type(info["has_text"]) is not bool
            or any(type(info[k]) is not int for k in integer_fields)):
        raise ValueError("MaxiCode barcode requires complete maxicode_info")
    mode = info["mode"]
    payload, controls = info["payload_bytes"], info["eci_controls"]
    index, count = info["sequence_index"], info["sequence_count"]
    if (not 2 <= mode <= 6 or type(payload) is not list or len(payload) > 144
            or any(type(v) is not int or not 0 <= v <= 255 for v in payload)
            or type(controls) is not list or len(controls) > 144
            or not 0 <= info["primary_corrected_codewords"] <= 10
            or not 0 <= info["secondary_corrected_codewords"] <= (56 if mode == 5 else 40)
            or not ((index == -1 and count == 0) or 0 <= index < count <= 8 and count >= 2)):
        raise ValueError("invalid MaxiCode counted data, corrections or append")
    postal, country, service = (info[k] for k in carrier_fields)
    if mode in (2, 3):
        digits = "0123456789"
        set_a = " ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "".join(map(chr, range(34, 59)))
        if (type(postal) is not str
                or (not (1 <= len(postal) <= 9 and all(c in digits for c in postal)) if mode == 2
                    else not (len(postal) == 6 and all(c in set_a for c in postal)))
                or any(type(v) is not str or len(v) != 3 or any(c not in digits for c in v)
                       for v in (country, service))):
            raise ValueError("invalid MaxiCode carrier fields")
    elif (postal, country, service) != (None, None, None):
        raise ValueError("unexpected MaxiCode carrier fields")
    previous = 0
    for control in controls:
        if (type(control) is not list or len(control) != 2 or any(type(v) is not int for v in control)
                or not previous <= control[0] <= len(payload) or not 0 <= control[1] <= 999999):
            raise ValueError("invalid MaxiCode ECI transition")
        previous = control[0]
    text = barcode.get("text")
    if (type(text) is not str or type(barcode.get("votes")) is not int or barcode["votes"] != 1
            or type(barcode.get("scanlines")) is not int or barcode["scanlines"] != 0
            or any(barcode.get(k) is not None for k in ("qr_info", "data_matrix_info", "pdf417_info", "aztec_info"))):
        raise ValueError("invalid MaxiCode result evidence")
    data = bytes(payload)
    codec, start, parts = "latin-1", 0, []
    try:
        for end, assignment in (*controls, (len(data), 0)):
            if codec is None:
                raise UnicodeError("unsupported MaxiCode ECI")
            parts.append(data[start:end].decode(codec, errors="strict"))
            start, codec = end, {3: "latin-1", 26: "utf-8"}.get(assignment)
        expected = "".join(parts)
    except UnicodeError:
        expected = None
    if info["has_text"] != (expected is not None) or text != (expected or ""):
        raise ValueError("invalid MaxiCode text projection")


_DATABAR_ROW_COUNTS = {
    "OMNIDIRECTIONAL_OR_TRUNCATED": (1,), "STACKED": (2,), "STACKED_OMNIDIRECTIONAL": (2,),
    "LIMITED": (1,), "EXPANDED": (1,), "EXPANDED_STACKED": range(2, 12), "STACKED_UNSPECIFIED": (2,),
}
_DATABAR_LAYOUT_MASKS = {
    name: 1 << index for index, name in enumerate(DATABAR_SUBTYPES)
    if name not in ("OMNIDIRECTIONAL", "TRUNCATED")
}
_DATABAR_LAYOUT_MASKS.update(OMNIDIRECTIONAL_OR_TRUNCATED=0b0000011, STACKED_UNSPECIFIED=0b0001100)
_GS = b"\x1d"
_GS1_PREDEFINED_LENGTHS = {
    0: 20, 1: 16, 2: 16, 3: 16, 4: 18, 20: 4, 41: 16,
    **dict.fromkeys(range(11, 20), 8), **dict.fromkeys(range(31, 37), 10),
}


def _is_data_bar_text(data):
    return (bool(data) and not (data.startswith(_GS) or data.endswith(_GS)) and _GS + _GS not in data
            and all(value == 0x1d or 32 <= value <= 126 for value in data))


def _is_element_data(data):
    return data[:1].isdigit() and _is_data_bar_text(data)


def _data_bar_join_requires_gs(primary):
    """Use GS1's predefined lengths, not a changing registry of assigned AIs."""
    while primary:
        prefix = primary[:2]
        if len(prefix) != 2 or not prefix.isdigit():
            break
        size = _GS1_PREDEFINED_LENGTHS.get(int(prefix))
        if size is None:
            size = primary.find(_GS)
            if size == -1 and len(primary) >= 3:
                return True
            if size < 3:
                break
            size += 1
        if len(primary) < size:
            break
        primary = primary[size:]
    else:
        return False
    raise ValueError("invalid DataBar primary element at composite join")


def validate_data_bar_info(barcode: dict, request=None) -> None:
    """Validate DataBar evidence and compatibility without relabeling an ambiguous layout."""
    if type(barcode) is not dict or "data_bar_info" not in barcode:
        raise ValueError("barcode requires nullable data_bar_info")
    info = barcode["data_bar_info"]
    if barcode.get("symbology") != "GS1_DATABAR":
        if info is not None:
            raise ValueError("non-DataBar barcode cannot carry DataBar metadata")
        return
    fields = {"layout", "data_rows", "linkage", "primary_length", "secondary_offset", "extra_packets"}
    if type(info) is not dict or set(info) != fields:
        raise ValueError("DataBar barcode requires complete data_bar_info")
    layout, rows, linkage = info["layout"], info["data_rows"], info["linkage"]
    if (type(layout) is not str or layout not in _DATABAR_ROW_COUNTS
            or type(rows) is not int or rows not in _DATABAR_ROW_COUNTS[layout]
            or type(linkage) is not str or linkage not in ("STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B")):
        raise ValueError("invalid DataBar layout, rows or linkage")
    if request is not None and (
            not request["enabled_mask"] & single_symbology_mask("GS1_DATABAR")
            or not request["databar_subtypes"] & _DATABAR_LAYOUT_MASKS[layout]):
        raise ValueError("DataBar layout is outside the original selection")
    if request is not None and request.get(_LINKED_COMPONENT_FIELD) == 0 and linkage in ("CC_A", "CC_B"):
        raise ValueError("DataBar linked component is outside the original selection")
    text = barcode.get("text")
    votes, scanlines = barcode.get("votes"), barcode.get("scanlines")
    primary_length, secondary_offset = info["primary_length"], info["secondary_offset"]
    if (type(votes) is not int or type(scanlines) is not int or not 2 <= votes <= scanlines <= 21
            or type(text) is not str or len(text) > 512 or not text.isascii()
            or type(primary_length) is not int or not 1 <= primary_length <= len(text)
            or any(barcode.get(key) is not None for key in
                   ("qr_info", "data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info"))):
        raise ValueError("invalid DataBar text or physical evidence")
    data = text.encode("ascii")
    primary = data[:primary_length]
    if not _is_element_data(primary):
        raise ValueError("invalid DataBar primary text")
    if layout not in ("EXPANDED", "EXPANDED_STACKED"):
        if (primary_length != 16 or not primary.startswith(b"01") or not primary.isdigit()
                or (layout == "LIMITED" and primary[2] > ord("1"))
                or sum((value - 48) * (3 if i % 2 == 0 else 1)
                       for i, value in enumerate(primary[2:])) % 10 != 0):
            raise ValueError("invalid DataBar GTIN")
    packets = info["extra_packets"]
    if type(packets) is not list or len(packets) > 54:
        raise ValueError("invalid DataBar transmission list")
    if linkage in ("STANDALONE", "LINKED_UNREAD"):
        if secondary_offset is not None or packets or primary_length != len(data):
            raise ValueError("unverified DataBar secondary data")
        return
    if type(secondary_offset) is not int or not primary_length <= secondary_offset <= len(data):
        raise ValueError("invalid DataBar secondary offset")
    if secondary_offset == len(data):
        if secondary_offset != primary_length or not packets:
            raise ValueError("invalid empty DataBar secondary segment")
    else:
        separator = _data_bar_join_requires_gs(primary)
        if (secondary_offset != primary_length + separator
                or data[primary_length:secondary_offset] != (_GS if separator else b"")
                or not _is_data_bar_text(data[secondary_offset:])):
            raise ValueError("invalid DataBar text at composite join")
    total = 0
    for i, packet in enumerate(packets):
        if type(packet) is not dict or set(packet) != {"identifier", "bytes"}:
            raise ValueError("invalid DataBar transmission fields")
        identifier, payload = packet["identifier"], packet["bytes"]
        if (type(identifier) is not str or type(payload) is not list or len(payload) > 384 - total
                or any(type(value) is not int or not 0 <= value <= 255 for value in payload)):
            raise ValueError("invalid DataBar counted transmission bytes")
        total += len(payload)
        if identifier == "]e1":
            element = bytes(payload)
            if len(element) < 3 or not element[:2].isdigit() or not _is_element_data(element):
                raise ValueError("invalid DataBar ]e1 element data")
        elif identifier != "]e2" or linkage != "CC_B" or i != len(packets) - 1:
            raise ValueError("invalid DataBar transmission order or identifier")


def validate_dotcode_info(barcode: dict) -> None:
    """Authenticate the sole typed DotCode arm and its exact independent text view."""
    if type(barcode) is not dict or "dotcode_info" not in barcode:
        raise ValueError("barcode requires nullable dotcode_info")
    info = barcode["dotcode_info"]
    if barcode.get("symbology") != "DOTCODE":
        if info is not None:
            raise ValueError("non-DotCode barcode cannot carry DotCode metadata")
        return
    integers = {"rows", "columns", "mask", "corrected_codewords"}
    flags = {"has_text", "gs1", "reader_programming"}
    fields = {"payload_bytes", "macro_format", "eci_controls", "sequence_index", "sequence_count",
              *integers, *flags}
    if (type(info) is not dict or set(info) != fields
            or any(type(info[k]) is not int for k in integers)
            or any(type(info[k]) is not bool for k in flags)):
        raise ValueError("DotCode barcode requires complete dotcode_info")
    rows, columns = info["rows"], info["columns"]
    if not (5 <= rows <= 200 and 5 <= columns <= 200 and (rows + columns) % 2 == 1):
        raise ValueError("invalid DotCode lattice dimensions")
    site_words = (rows * columns // 2 - 2) // 9
    data_words = (2 * max(site_words - 3, 0) + 1) // 3
    if (not data_words or not 0 <= info["mask"] <= 3
            or not 0 <= info["corrected_codewords"] <= 3 + data_words // 2):
        raise ValueError("invalid DotCode mask or correction count")
    payload, controls = info["payload_bytes"], info["eci_controls"]
    if (type(payload) is not list or len(payload) > 3685
            or any(type(byte) is not int or not 0 <= byte <= 255 for byte in payload)
            or type(controls) is not list or len(controls) > 735):
        raise ValueError("invalid DotCode counted data")
    macro = info["macro_format"]
    index, count = info["sequence_index"], info["sequence_count"]
    if (macro is not None and (type(macro) is not str or len(macro) != 2
                               or not macro.isascii() or not macro.isdigit())
            or not ((index is None and count is None)
                    or (type(index) is int and type(count) is int and 2 <= count <= 35
                        and 1 <= index <= count))
            or info["gs1"] and info["reader_programming"]
            or macro is not None and (info["gs1"] or info["reader_programming"])):
        raise ValueError("invalid DotCode macro, append or GS1 controls")
    previous = 0
    for pair in controls:
        if (type(pair) is not list or len(pair) != 2 or any(type(part) is not int for part in pair)
                or not previous <= pair[0] <= len(payload) or not 0 <= pair[1] <= 811799):
            raise ValueError("invalid DotCode ECI transition")
        previous = pair[0]
    text = barcode.get("text")
    if (type(text) is not str or type(barcode.get("votes")) is not int or barcode["votes"] != 1
            or type(barcode.get("scanlines")) is not int or barcode["scanlines"] != 0
            or any(barcode.get(key) is not None for key in
                   ("qr_info", "data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info", "data_bar_info"))):
        raise ValueError("invalid DotCode result evidence")
    data = bytes(payload)
    if macro is not None:
        prefix = b"[)>\x1e" + macro.encode("ascii")
        if len(data) <= len(prefix) or not data.startswith(prefix) or not data.endswith(b"\x04"):
            raise ValueError("invalid DotCode counted macro envelope")
    codec, start, parts = "ascii", 0, []
    try:
        for end, assignment in (*controls, (len(data), 0)):
            if end != start:
                if codec is None:
                    raise UnicodeError("unsupported DotCode ECI")
                parts.append(data[start:end].decode(codec, errors="strict"))
            start, codec = end, {3: "latin-1", 26: "utf-8"}.get(assignment)
        expected = "".join(parts)
        if len(expected.encode("utf-8")) > 7370:
            raise UnicodeError("DotCode text exceeds the public text bound")
    except UnicodeError:
        expected = None
    if info["has_text"] != (expected is not None) or text != (expected or ""):
        raise ValueError("invalid DotCode text projection")


# (Total codewords, parity codewords at levels 1–4), one tuple per version.
# Zint hx_total_codewords/hx_data_codewords:
# https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.h#L38-L471
# Cross-checked against BWIPP hanxin.metrics:
# https://github.com/bwipp/postscriptbarcode/blob/3f2f6f316c6647411614caf34ce2893725f553eb/src/hanxin.ps.src#L183-L521
_HAN_XIN_CAPACITY = (
    (25, 4, 8, 12, 16), (37, 6, 12, 18, 22), (50, 8, 16, 24, 30),
    (54, 8, 16, 24, 32), (69, 12, 20, 32, 42), (84, 14, 26, 38, 50),
    (100, 16, 30, 46, 60), (117, 18, 36, 54, 70), (136, 22, 40, 62, 82),
    (155, 24, 46, 72, 94), (161, 26, 48, 74, 96), (181, 28, 54, 84, 108),
    (203, 32, 60, 94, 122), (225, 36, 68, 104, 136), (249, 40, 74, 114, 150),
    (273, 44, 82, 126, 164), (299, 48, 90, 138, 180), (325, 52, 98, 150, 196),
    (353, 56, 106, 162, 212), (381, 60, 114, 176, 228), (411, 66, 124, 190, 246),
    (422, 68, 126, 194, 254), (453, 72, 136, 208, 272), (485, 78, 146, 224, 290),
    (518, 82, 156, 238, 310), (552, 88, 166, 254, 332), (587, 94, 176, 270, 352),
    (623, 100, 186, 286, 372), (660, 106, 198, 302, 396), (698, 112, 210, 322, 418),
    (737, 118, 222, 340, 442), (754, 120, 226, 346, 452), (794, 128, 238, 366, 476),
    (836, 134, 250, 384, 502), (878, 140, 264, 404, 526), (922, 148, 276, 424, 554),
    (966, 154, 290, 444, 580), (1011, 162, 304, 466, 606), (1058, 170, 318, 486, 634),
    (1105, 176, 332, 508, 664), (1126, 180, 338, 518, 676), (1175, 188, 352, 540, 706),
    (1224, 196, 368, 564, 734), (1275, 204, 382, 586, 766), (1327, 212, 398, 610, 796),
    (1380, 220, 414, 634, 828), (1434, 230, 430, 660, 860), (1489, 238, 446, 684, 894),
    (1513, 242, 454, 696, 908), (1569, 252, 470, 722, 942), (1628, 260, 488, 748, 976),
    (1686, 270, 506, 776, 1012), (1745, 280, 524, 802, 1048), (1805, 288, 542, 830, 1084),
    (1867, 298, 560, 858, 1120), (1929, 308, 578, 888, 1158), (1992, 318, 598, 916, 1196),
    (2021, 324, 606, 930, 1212), (2086, 334, 626, 960, 1252), (2151, 344, 646, 990, 1290),
    (2218, 354, 666, 1020, 1326), (2286, 366, 686, 1052, 1372), (2355, 376, 706, 1084, 1414),
    (2425, 388, 728, 1116, 1456), (2496, 400, 748, 1148, 1498), (2528, 404, 758, 1162, 1516),
    (2600, 416, 780, 1196, 1560), (2673, 428, 802, 1230, 1604), (2749, 440, 824, 1264, 1650),
    (2824, 452, 848, 1300, 1694), (2900, 464, 870, 1334, 1740), (2977, 476, 894, 1370, 1786),
    (3056, 488, 916, 1406, 1834), (3135, 502, 940, 1442, 1882), (3171, 508, 952, 1458, 1902),
    (3252, 520, 976, 1496, 1952), (3334, 534, 1000, 1534, 2000), (3416, 546, 1024, 1572, 2050),
    (3500, 560, 1050, 1610, 2100), (3585, 574, 1076, 1650, 2152), (3671, 588, 1102, 1688, 2202),
    (3758, 602, 1128, 1728, 2254), (3798, 608, 1140, 1748, 2278), (3886, 622, 1166, 1788, 2332),
)

# Pinned Zint ECI assignment table:
# https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/docs/manual.pmd
# Barry's immutable codec mappings use Python standard codecs (docs/licensing.md).
_HAN_XIN_ECI_CODECS = {
    0: "cp437", 1: "latin-1", 2: "cp437", 3: "latin-1",
    **{i: f"iso8859-{i - 2}" for i in (*range(4, 14), *range(15, 19))},
    20: "shift_jis", 21: "cp1250", 22: "cp1251", 23: "cp1252", 24: "cp1256",
    25: "utf-16-be", 26: "utf-8", 27: "ascii", 28: "big5", 29: "gb2312",
    30: "euc_kr", 31: "gbk", 32: "gb18030", 33: "utf-16-le", 34: "utf-32-be", 35: "utf-32-le",
    170: "invariant",
}
_ISO646_NONINVARIANT = b"#$@[\\]^`{|}~"
_HAN_XIN_FIELDS = {"payload_bytes", "has_text", "version", "level", "mask",
                   "corrected_codewords", "gs1", "eci_controls"}


def validate_han_xin_info(barcode: dict) -> None:
    """Validate the tagged raw11 Han Xin snapshot without changing the received record."""
    if type(barcode) is not dict or "han_xin_info" not in barcode:
        raise ValueError("barcode requires nullable han_xin_info")
    info = barcode["han_xin_info"]
    if barcode.get("symbology") != "HAN_XIN":
        if info is not None:
            raise ValueError("non-Han Xin barcode cannot carry Han Xin metadata")
        return
    if (type(info) is not dict or set(info) != _HAN_XIN_FIELDS
            or any(type(info[key]) is not bool for key in ("has_text", "gs1"))
            or any(type(info[key]) is not int for key in ("version", "level", "mask", "corrected_codewords"))):
        raise ValueError("Han Xin barcode requires complete han_xin_info")
    version, level = info["version"], info["level"]
    if not (1 <= version <= len(_HAN_XIN_CAPACITY) and 1 <= level <= 4 and 0 <= info["mask"] <= 3):
        raise ValueError("invalid Han Xin version, level or mask")
    capacity = _HAN_XIN_CAPACITY[version - 1]
    parity = capacity[level]
    if not 0 <= info["corrected_codewords"] <= parity:
        raise ValueError("invalid Han Xin correction count")
    payload, controls, gs1 = info["payload_bytes"], info["eci_controls"], info["gs1"]
    # BWIPP 3f2f6f3 `hanxin.ind`, `termlen`, `addeci`: numeric is densest
    # (three bytes per ten bits, with 14 framing bits); even an extra mode
    # needs >=10 bits to contribute a byte. ECI takes >=12 bits per control.
    # At 84/L1 the 3264 data words bound these banks by 7827 and 2176.
    bits = 8 * (capacity[0] - parity)
    if (type(payload) is not list or len(payload) > (bits - 14) // 10 * 3
            or any(type(byte) is not int or not 0 <= byte <= 255 for byte in payload)
            or type(controls) is not list or len(controls) > bits // 12
            or gs1 and controls or not (gs1 or payload or controls)):
        raise ValueError("invalid Han Xin counted data")
    previous, control_bits = 0, 16 if gs1 else 0
    for pair in controls:
        if (type(pair) is not list or len(pair) != 2 or any(type(value) is not int for value in pair)
                or not previous <= pair[0] <= len(payload) or not 0 <= pair[1] <= 999999):
            raise ValueError("invalid Han Xin ECI offset or assignment")
        previous, assignment = pair
        control_bits += 12 if assignment < 128 else 20 if assignment < 16384 else 28
    if control_bits + (10 * len(payload) + 2) // 3 > bits:
        raise ValueError("Han Xin payload and controls exceed symbol capacity")
    text = barcode.get("text")
    if (type(text) is not str or type(barcode.get("votes")) is not int or barcode["votes"] != 1
            or type(barcode.get("scanlines")) is not int or barcode["scanlines"] != 0
            or any(barcode.get(field) is not None for field in (
                "qr_info", "data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info",
                "data_bar_info", "dotcode_info", "ean_upc_info", "itf_info"))):
        raise ValueError("invalid Han Xin result evidence")
    if not _valid_han_xin_text(payload, controls, text, info["has_text"], bits // 2):
        raise ValueError("invalid Han Xin text projection")


def _valid_han_xin_text(payload, controls, text, has_text, maximum):
    if (not has_text and text) or len(text) > maximum:
        return False
    data = bytes(payload)
    # Raw11 does not retain source modes. Untagged ASCII is deterministic;
    # untagged high bytes can either be native GB18030 or ambiguous binary.
    # An asserted text view must match GB18030 for this portion, but absence
    # cannot be rejected from the octets alone when that ambiguity is present.
    if not has_text:
        untagged_end = controls[0][0] if controls else len(data)
        if not data[:untagged_end].isascii():
            return True
    try:
        if 4 * len(text) > maximum and len(text.encode("utf-8")) > maximum:
            return False
        start, codec, text_offset = 0, "gb18030", 0
        for end, assignment in chain(controls, ((len(data), 0),)):
            if end != start:
                segment = data[start:end]
                if codec is None or codec == "invariant" and any(v in _ISO646_NONINVARIANT for v in segment):
                    return not has_text
                projected = segment.decode("ascii" if codec == "invariant" else codec)
                if has_text and not text.startswith(projected, text_offset):
                    return False
                text_offset += len(projected)
            start = end
            codec = _HAN_XIN_ECI_CODECS.get(assignment)
    except UnicodeError:
        return not has_text
    return has_text and text_offset == len(text)


def validate_ean_upc_info(barcode, request):
    """Verify owned, counted ASCII metadata against the actual submitted selection."""
    _validate_ean_upc_info(barcode, request, protocol_version=PROTOCOL_VERSION)


def validate_retained_ean_upc_info(barcode, request):
    """Verify historical retail evidence without retiring the then-live MicroPDF417 family."""
    _validate_ean_upc_info(barcode, request, protocol_version=8)


def _validate_ean_upc_info(barcode, request, *, protocol_version):
    if type(barcode) is not dict or "ean_upc_info" not in barcode:
        raise ValueError("missing retail result arm")
    info = barcode["ean_upc_info"]
    family = barcode.get("symbology")
    family_bit = single_symbology_mask(family, protocol_version=protocol_version)
    if not request["enabled_mask"] & family_bit:
        raise ValueError("barcode is outside the original selection")
    if family != "EAN_UPC":
        if info is not None:
            raise ValueError("nonretail result has retail metadata")
        return
    if (type(info) is not dict or set(info) != {"subtype", "supplement"}
            or type(info["subtype"]) is not str or info["subtype"] not in RETAIL_WIDTHS
            or any(barcode.get(key) is not None for key in (
                "qr_info", "data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info",
                "data_bar_info", "dotcode_info"))):
        raise ValueError("invalid retail result metadata")
    text, suffix = barcode.get("text"), info["supplement"]
    length = len(suffix) if type(suffix) is str else 0
    subtype, policy = info["subtype"], request["supplement_policy"]
    if (not request["ean_upc_subtypes"] & (1 << RETAIL_SUBTYPES.index(subtype))
            or suffix is not None and (type(suffix) is not str or length not in (2, 5))
            or type(text) is not str or not text.isascii() or not text.isdigit()
            or len(text) != RETAIL_WIDTHS[subtype] + length or length and text[-length:] != suffix
            or subtype == "EAN_13" and text.startswith("0")
            or subtype == "UPC_E" and text[0] not in "01"
            or policy == 0 and length or policy == 2 and length != 2
            or policy == 3 and length != 5 or policy == 4 and not length
            or type(barcode.get("votes")) is not int or type(barcode.get("scanlines")) is not int
            or not 2 <= barcode["votes"] <= barcode["scanlines"] <= 21):
        raise ValueError("invalid retail digits, physical evidence or request policy")


def validate_itf_info(barcode, request):
    """Check the canonical subtype, exact ASCII digits, physical evidence and request."""
    if type(barcode) is not dict or "itf_info" not in barcode:
        raise ValueError("missing ITF result arm")
    info = barcode["itf_info"]
    if barcode.get("symbology") != "ITF":
        if info is not None:
            raise ValueError("non-ITF result has ITF metadata")
        return
    if (type(info) is not dict or set(info) != {"subtype"}
            or type(info["subtype"]) is not str or info["subtype"] not in ITF_SUBTYPES
            or any(barcode.get(key) is not None for key in (
                "qr_info", "data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info",
                "data_bar_info", "dotcode_info", "ean_upc_info"))):
        raise ValueError("invalid ITF result metadata")
    text = barcode.get("text")
    if type(text) is not str or not text.isascii() or not text.isdigit():
        raise ValueError("invalid ITF digits")
    length = len(text)
    checksum_valid = length == 14 and sum(
        (ord(digit) - ord("0")) * (3 if index % 2 == 0 else 1)
        for index, digit in enumerate(text)
    ) % 10 == 0
    subtype = info["subtype"]
    if subtype == "STANDARD":
        valid_payload = 2 <= length <= 128 and length % 2 == 0 and not checksum_valid
    elif subtype == "IATA_2_OF_5":
        valid_payload = 1 <= length <= 81
    else:
        valid_payload = checksum_valid
    if (not valid_payload or not request["enabled_mask"] & single_symbology_mask("ITF")
            or not request["itf_subtypes"] & (1 << ITF_SUBTYPES.index(subtype))
            or length < request["itf_min_length"]
            or request["itf_max_length"] != -1 and length > request["itf_max_length"]
            or type(barcode.get("votes")) is not int or type(barcode.get("scanlines")) is not int
            or not 2 <= barcode["votes"] <= barcode["scanlines"] <= 21):
        raise ValueError("invalid ITF subtype, physical evidence or request bounds")


def _validate_pdf_optional_stream(words, selector):
    """Appendix G permits general compaction/ECI controls in optional fields."""

    # Numeric selectors start in numeric compaction, others in text. Track
    # pending mode changes to reject empty segments; packed byte groups must
    # fit six bytes and numeric groups must carry the leading decimal sentinel.
    mode, position, emitted = (902 if selector in (1, 2, 5, 6) else 900), 0, False
    pending = False
    while position < len(words):
        start = position
        while position < len(words) and words[position] < 900:
            position += 1
        data = words[start:position]
        if data:
            emitted, pending = True, False
            if mode == 902:
                for offset in range(0, len(data), 15):
                    number = 0
                    for word in data[offset:offset + 15]:
                        number = number * 900 + word
                    if len(str(number)) < 2 or str(number)[0] != "1":
                        raise ValueError("invalid PDF Macro numeric sentinel")
            elif mode in (901, 924):
                if mode == 924 and len(data) % 5:
                    raise ValueError("invalid PDF Macro byte group count")
                for offset in range(0, len(data) - len(data) % 5, 5):
                    number = 0
                    for word in data[offset:offset + 5]:
                        number = number * 900 + word
                    if number >= 1 << 48:
                        raise ValueError("PDF Macro byte group overflow")
                if len(data) % 5 and any(word > 255 for word in data[-(len(data) % 5):]):
                    raise ValueError("invalid PDF Macro byte tail")
        if position == len(words):
            break
        code = words[position]
        position += 1
        if code in (900, 901, 902, 924):
            if pending:
                raise ValueError("empty PDF Macro compaction segment")
            mode, pending = code, code != 900
        elif code == 913:
            if mode != 900 or position == len(words) or not 0 <= words[position] <= 255:
                raise ValueError("invalid PDF Macro byte shift")
            emitted = True
            position += 1
        elif code in (925, 926, 927):
            count = 2 if code == 926 else 1
            if position + count > len(words) or any(word >= 900 for word in words[position:position + count]):
                raise ValueError("truncated PDF Macro ECI")
            position += count
        else:
            raise ValueError("illegal control in PDF Macro optional field")
    if not emitted or pending:
        raise ValueError("empty PDF Macro optional payload")


def protocol_path(path) -> str:
    """Return an absolute path safe for TAB/newline framing; do not open it."""
    value = str(path)
    parsed = Path(value)
    if isinstance(parsed, PureWindowsPath):
        # pathlib accepts incomplete UNC drives and Win32 device namespaces as
        # absolute. The native file runner accepts only drive or UNC paths,
        # including their extended-length spellings.
        drive = parsed.drive
        allowed_extended = drive[4:8].upper() == "UNC\\" or (
            len(drive) == 6 and drive[4].isascii() and drive[4].isalpha() and drive[5] == ":")
        if (not parsed.root or drive.endswith("\\") or drive.startswith("\\\\.\\")
                or drive.startswith("\\\\?\\") and not allowed_extended):
            raise ValueError("path must have a fully qualified Windows drive or UNC share")
    if not parsed.is_absolute() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("path must be absolute without protocol/control characters")
    return value


def image_fields(entry: dict) -> tuple[int, int, int, str]:
    """Validate entry width/height pixels, byte stride and absolute raw path.

    Both dimensions are 1..65535 with at most 100 million pixels. Stride is at
    least width and last accessed byte must fit signed 64-bit indexing. Actual
    file length is checked by the reader, not here; final-row padding is optional.
    """
    width, height, stride, _ = _image_extent(entry)
    return width, height, stride, protocol_path(entry["path"])


def _image_extent(entry):
    width, height, stride = (entry[key] for key in ("width", "height", "stride"))
    if (type(width) is not int or type(height) is not int or not 1 <= width <= 65535
            or not 1 <= height <= 65535 or width * height > 100_000_000):
        raise ValueError("invalid image dimensions")
    if type(stride) is not int or not width <= stride <= 2**63 - 1:
        raise ValueError("invalid stride")
    extent = (height - 1) * stride + width
    if extent > 2**63 - 1:
        raise ValueError("invalid stride")
    return width, height, stride, extent


def supplied_quads(value) -> list[list[float]]:
    """Validate at most 128 finite convex quads, returning the same list.

    Each quad has eight alternating x/y image-pixel coordinates in perimeter
    order. Either winding is accepted; collinear turns and negligible area are
    rejected. Coordinates need not lie within the image; no clipping occurs.
    """
    if type(value) is not list or len(value) > 128:
        raise ValueError("at most 128 decoding quadrilaterals required")
    for quad in value:
        if type(quad) is not list or len(quad) != 8:
            raise ValueError("invalid decoding region")
        try:
            finite = all(type(x) in (int, float) and math.isfinite(x) for x in quad)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError("invalid decoding region")
        cross = []
        for i in range(4):
            a, b, c = 2*i, 2*((i+1)%4), 2*((i+2)%4)
            cross.append((quad[b]-quad[a])*(quad[c+1]-quad[b+1])
                         - (quad[b+1]-quad[a+1])*(quad[c]-quad[b]))
        area = sum((quad[2*i]-quad[0])*(quad[2*(i+1)+1]-quad[1])
                   - (quad[2*i+1]-quad[1])*(quad[2*(i+1)]-quad[0]) for i in (1, 2)) / 2
        if abs(area) <= 1e-9 or not (all(x > 0 for x in cross) or all(x < 0 for x in cross)):
            raise ValueError("invalid decoding region")
    return value


def manifest_entry(name: str, data: bytes, width: int, height: int, stride: int, directory: Path) -> dict:
    """Write supplied fixture bytes and return an absolute-path image entry.

    Name is one safe basename; directory is created if needed. Storage must
    cover the final pixel, not final-row padding; any supplied extra bytes are
    written unchanged. An existing same-name raw file is overwritten.
    """
    if (not name or Path(name).name != name or "\\" in name
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError("invalid raw fixture name")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (name + ".gray")
    entry = {"path": str(path.resolve()), "width": width, "height": height, "stride": stride}
    image_fields(entry)
    if len(data) < (height-1)*stride+width:
        raise ValueError("image buffer too small")
    path.write_bytes(data)
    return entry


def validate_result_barcode(barcode, request):
    """Validate a live record against its submitted family and selection words."""
    _validate_expected_request(request, (PROTOCOL_VERSION, OPTIONS_CONTRACT_VERSION), _REQUEST_FIELDS)
    _validate_result_barcode(barcode, request, protocol_version=PROTOCOL_VERSION)


def validate_retained_linked_component_result_barcode(barcode, request):
    """Validate one raw10 record without allowing the raw11 result arm or family."""
    _validate_expected_request(request, (10, 6), _REQUEST_FIELDS)
    _validate_result_barcode(barcode, request, protocol_version=10)


def _validate_result_barcode(barcode, request, *, protocol_version):
    if type(barcode) is not dict:
        raise ValueError("invalid consumer barcode record")
    if protocol_version != 11 and "han_xin_info" in barcode:
        raise ValueError(f"raw{protocol_version} barcode cannot carry han_xin_info")
    validate_aztec_info(barcode)
    validate_maxicode_info(barcode)
    validate_data_bar_info(barcode, None if protocol_version == 8 else request)
    validate_dotcode_info(barcode)
    _validate_ean_upc_info(barcode, request, protocol_version=protocol_version)
    validate_itf_info(barcode, request)
    # Raw8 left these matrix metadata checks to the archived grader.
    if protocol_version != 8:
        for arm in ("qr_info", "data_matrix_info", "pdf417_info"):
            if arm not in barcode:
                raise ValueError(f"barcode requires nullable {arm}")
        validate_qr_info(barcode, request)
        validate_data_matrix_info(barcode)
        validate_pdf417_info(barcode, request)
    if protocol_version == 11:
        validate_han_xin_info(barcode)


def validate_result(value, operation, expected_request, allocation=None):
    """Validate a live response and its exact original request echo; return it unchanged."""
    return _validate_result(value, operation, expected_request, allocation,
                            versions=(PROTOCOL_VERSION, OPTIONS_CONTRACT_VERSION), fields=_REQUEST_FIELDS)


def validate_retained_linked_component_result(value, operation, expected_request, allocation=None):
    """Apply raw10/options6 ingress checks without accepting Han Xin records or selections."""
    return _validate_result(value, operation, expected_request, allocation, versions=(10, 6), fields=_REQUEST_FIELDS)


def validate_retained_subtype_result(value, operation, expected_request, allocation=None):
    """Apply raw9 ingress checks without adding the live linked-component word."""
    return _validate_result(value, operation, expected_request, allocation,
                            versions=(9, 5), fields=_SUBTYPE_REQUEST_FIELDS)


def validate_retained_itf_result(value, operation, expected_request, allocation=None):
    """Apply historical raw8 ingress checks without applying the live family/subtype schema."""
    return _validate_result(value, operation, expected_request, allocation,
                            versions=(8, 4), fields=_ITF_REQUEST_FIELDS)


def _validate_expected_request(expected_request, versions, fields):
    if (type(expected_request) is not dict or set(expected_request) != fields
            or any(type(word) is not int for word in expected_request.values())
            or (expected_request["protocol_version"], expected_request["options_contract"]) != versions):
        raise ValueError("invalid expected request identity")
    _validate_family_mask(expected_request["enabled_mask"], versions[0])
    if _LINKED_COMPONENT_FIELD in fields:
        _validate_linked_component_word(expected_request[_LINKED_COMPONENT_FIELD])


def _validate_result(value, operation, expected_request, allocation, *, versions, fields):
    if operation not in OPERATIONS:
        raise ValueError("unknown consumer operation")
    _validate_expected_request(expected_request, versions, fields)
    if not isinstance(value, dict):
        raise RuntimeError("invalid consumer response")
    if "error" in value:
        raise RuntimeError(value["error"])
    required = {"regions"} if operation == "find_regions" else {"barcodes", "localization_ms"}
    if not required.union({"complete", "stop_reason", "elapsed_ms"}).issubset(value):
        raise RuntimeError("incomplete consumer response")
    echo = value.get("request_options")
    if (type(echo) is not dict or set(echo) != fields
            or any(type(echo[key]) is not int or echo[key] != word for key, word in expected_request.items())):
        raise RuntimeError("consumer production options identity mismatch")
    if operation == "find_regions":
        if ("barcodes" in value or type(value["regions"]) is not list
                or any(type(region) is not dict or set(region) != {"left", "top", "right", "bottom", "corners"}
                       for region in value["regions"])):
            raise RuntimeError("invalid geometry-only localization response")
    else:
        if type(value["barcodes"]) is not list:
            raise RuntimeError("invalid consumer barcode list")
        for barcode in value["barcodes"]:
            _validate_result_barcode(barcode, expected_request, protocol_version=versions[0])
    validate_execution(value.get("execution"), allocation)
    return value


class ProcessConsumer:
    """Persistent transport; watchdogs are opt-in and never measure API time.

    Readiness is required before any request. Initialization and request
    watchdogs, when configured, bound separate wall-clock windows.
    Transport failures are never restarted or retried. A supervised process
    owns a separate POSIX process group by default; an isolated parent may
    explicitly retain descendant-group ownership instead.

    ``process`` owns stdin/stdout; stderr is inherited. ``ready_info`` holds
    the validated JSON dictionary. ``operation`` and optional ``target`` bind
    all requests; ``request_timeout`` is seconds or None. ``own_process_group``
    permits descendant signaling only for a supervised POSIX new session.
    When configured, ``unlimited_request_timeout`` overrides only the watchdog
    for a request whose validated scanner budget is zero.

    State progresses launch -> ready -> sequential requests -> close.
    Supervised or raw stdin transport failures force-close; validation before
    transport does not. Unsupervised path failures propagate without automatic
    closure. EOF on stdin requests shutdown.
    Ready and request windows are absolute monotonic deadlines, never extended
    by partial writes, queued lines or JSON receipt. API elapsed/localization
    durations remain child-reported milliseconds, distinct from transport time.
    """

    def __init__(self, command: list[str], *, operation: str = "scan",
                 initialization_timeout: float | None = None,
                 request_timeout: float | None = None,
                 unlimited_request_timeout: float | None = None,
                 own_process_group: bool = True, target: str | None = None, raw_stdin: bool = False):
        """Launch a command and await readiness within one launch window.

        Positive finite watchdog seconds enable a queue reader and containment.
        The command must include an explicit --ready. Operation switches
        are added only when missing, conflicting switches are rejected. Command
        arguments are copied; injection-sensitive runtime environment overrides
        are stripped rather than silently changing the authenticated profile.
        Raw stdin must be selected both here and by an explicit --raw-stdin.
        """
        if operation not in OPERATIONS:
            raise ValueError("unknown consumer operation")
        for timeout in (initialization_timeout, request_timeout, unlimited_request_timeout):
            if timeout is not None and (type(timeout) not in (int, float)
                                        or not math.isfinite(timeout) or timeout <= 0):
                raise ValueError("consumer watchdog must be a positive finite duration")
        if unlimited_request_timeout is not None and request_timeout is None:
            raise ValueError("an unlimited watchdog override requires a default request watchdog")
        command = list(command)
        if type(raw_stdin) is not bool or (raw_stdin and target != "rust"):
            raise ValueError("raw stdin is only supported for Rust evaluation")
        if command.count("--raw-stdin") != int(raw_stdin):
            raise ValueError("consumer command input transport mismatch")
        flags = [arg for arg in command if arg in ("--localize", "--decode-regions")]
        expected = OPERATIONS[operation]
        if flags and flags != [expected]:
            raise ValueError("consumer command operation mismatch")
        if expected and not flags:
            command.append(expected)
        if command.count("--ready") > 1:
            raise ValueError("--ready may be specified once")
        if "--ready" not in command:
            raise ValueError(f"protocol{PROTOCOL_VERSION} consumer requires --ready")
        self.operation = operation
        self.target = target
        self.raw_stdin = raw_stdin
        self.request_timeout = request_timeout
        self.unlimited_request_timeout = unlimited_request_timeout
        self._supervised = initialization_timeout is not None or request_timeout is not None
        self.own_process_group = own_process_group
        self._closed = False
        self._failed = False
        self._reader = None
        self._lines = queue.Queue() if self._supervised else None
        env = os.environ.copy()
        # Exact launch profiles/linkage may not be overridden invisibly by the
        # supervisor's JVM/Node options, Python imports, or loader injection.
        for name in ("JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS", "CLASSPATH",
                     "NODE_OPTIONS", "NODE_PATH", "PWDEBUG", "PW_TEST_CONNECT_WS_ENDPOINT",
                     "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "PYTHONPATH", "LD_PRELOAD",
                     "LD_LIBRARY_PATH", "LD_AUDIT"):
            env.pop(name, None)
        for name in tuple(env):
            if name.startswith("DYLD_"):
                del env[name]
        if os.name == "posix":
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        elif os.name == "nt":
            env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32")
        started = time.monotonic()
        previous_mask = None
        try:
            # Publish the process handle before allowing cancellation to land,
            # matching evaluate.IsolatedWorker's process-group ownership.
            if self._supervised and hasattr(signal, "pthread_sigmask"):
                previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
            pipe_options = {"stdout": subprocess.PIPE, "env": env, "start_new_session":
                            self._supervised and self.own_process_group and os.name == "posix"}
            if os.name == "nt" and request_timeout is not None:
                self.process = _spawn_windows_consumer(command, **pipe_options)
            else:
                self.process = subprocess.Popen(command, stdin=subprocess.PIPE, **pipe_options)
        finally:
            if previous_mask is not None:
                try:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
                except BaseException:
                    if hasattr(self, "process"):
                        self.close(force=True)
                    raise
        try:
            if self._supervised:
                self._reader = threading.Thread(target=self._read_lines, name="barry-consumer-output", daemon=True)
                self._reader.start()
            deadline = None if initialization_timeout is None else started + initialization_timeout
            response = json.loads(self._receive(deadline, "initialization"))
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("consumer initialization watchdog expired")
            try:
                self.ready_info = validate_ready(response, operation, target, raw_stdin=raw_stdin)
            except ValueError as error:
                raise RuntimeError("invalid consumer readiness acknowledgment: " + str(error)) from error
        except BaseException as error:
            self._failed = True
            self.close(force=True)
            if isinstance(error, (KeyboardInterrupt, SystemExit, TimeoutError)):
                raise
            raise RuntimeError(f"consumer initialization failed: {error}") from error

    def _read_lines(self):
        """Queue complete stdout lines, EOF or reader errors for the owning thread."""
        try:
            while True:
                line = self.process.stdout.readline()
                self._lines.put(line)
                if not line:
                    return
        except Exception as error:
            self._lines.put(error)

    def _receive(self, deadline: float | None, stage: str) -> bytes:
        """Receive one line within the original deadline; EOF is never a response."""
        if self._lines is None:
            line = self.process.stdout.readline()
        else:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TimeoutError(f"consumer {stage} watchdog expired")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty as error:
                raise TimeoutError(f"consumer {stage} watchdog expired") from error
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"consumer {stage} watchdog expired")
            if isinstance(line, Exception):
                raise line
        if not line:
            raise RuntimeError(f"consumer disconnected during {stage}: {self.process.poll()}")
        return line

    def _send(self, segment: str | bytes | memoryview, deadline: float | None):
        """Write one segment, bounding pipe backpressure when supervised."""
        stream = self.process.stdin
        # All paths are UTF-8, with literal LF framing on both operating systems.
        pending = segment if isinstance(segment, memoryview) else memoryview(
            segment.encode("utf-8") if isinstance(segment, str) else segment)
        if os.name == "nt" and deadline is not None:
            # Windows select supports only sockets, not the subprocess pipe.
            while pending:
                if time.monotonic() >= deadline:
                    raise TimeoutError("consumer request watchdog expired")
                written = stream.write(pending, deadline)
                if written == 0:
                    raise BrokenPipeError("consumer pipe write transferred no bytes")
                pending = pending[written:]
            return
        # A hung reader must not defeat the request watchdog by filling stdin.
        fd = stream.fileno()
        if deadline is not None:
            os.set_blocking(fd, False)
        try:
            while pending:
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
                        raise TimeoutError("consumer request watchdog expired")
                try:
                    pending = pending[os.write(fd, pending):]
                except BlockingIOError:
                    continue
        finally:
            if deadline is not None:
                os.set_blocking(fd, True)

    def _request(self, operation, entry, budget_ms, max_regions, regions_path=None, symbology_mask=None,
                 ean_upc_subtypes=15, supplement_policy=0, *,
                 itf_subtypes=7, itf_min_length=0, itf_max_length=-1,
                 qr_subtypes=7, pdf417_subtypes=3, databar_subtypes=127,
                 databar_read_linked_component=1, data=None, quad_data=b""):
        """Validate options, send one request, and return its independent JSON snapshot.

        Caps are 1..128 except supplied decoding permits zero. Worker error
        objects become RuntimeError. Options must be echoed by the child, and
        returned typed records and physical evidence are checked on ingress.
        """
        if operation != self.operation:
            raise ValueError("consumer operation mismatch")
        budget_ms = validate_budget(budget_ms, self.target)
        capability = self.ready_info["supported_symbologies"]
        symbology_mask = capability if symbology_mask is None else symbology_mask
        options = request_options(budget_ms, symbology_mask, ean_upc_subtypes, supplement_policy, max_regions,
                                  itf_subtypes=itf_subtypes, itf_min_length=itf_min_length,
                                  itf_max_length=itf_max_length, qr_subtypes=qr_subtypes,
                                  pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                                  databar_read_linked_component=databar_read_linked_component)
        if symbology_mask & ~capability:
            raise ValueError("requested symbologies unsupported by this deployment")
        if type(max_regions) is not int or not (0 if operation == "decode_regions" else 1) <= max_regions <= 128:
            raise ValueError("invalid region cap")
        if self.raw_stdin:
            width, height, stride, extent = _image_extent(entry)
            if extent > _MAX_RAW_EXTENT or not isinstance(data, bytes) or len(data) < extent:
                raise ValueError("invalid raw stdin image buffer or extent")
            pixels = memoryview(data)[:extent]
        else:
            if data is not None:
                raise ValueError("path transport does not accept image bytes")
            width, height, stride, path = image_fields(entry)
        fields = [str(width), str(height), str(stride), str(budget_ms),
                  *(str(options[key]) for key in _SELECTION_FIELDS), str(max_regions)]
        if self.raw_stdin:
            fields.extend((str(len(quad_data)), str(extent)))
            header = ("\t".join(fields) + "\n").encode("ascii")
            if len(header) > _MAX_RAW_HEADER:
                raise ValueError("raw stdin header exceeds limit")
        else:
            fields.append(path)
            if regions_path is not None:
                fields.append(protocol_path(regions_path))
            header = "\t".join(fields) + "\n"
        p = self.process
        started = time.monotonic()
        timeout = self.request_timeout
        if budget_ms == 0 and self.unlimited_request_timeout is not None:
            timeout = self.unlimited_request_timeout
        deadline = None if timeout is None else started + timeout
        try:
            if self._closed or p.poll() is not None:
                raise RuntimeError(f"consumer exited: {p.returncode}")
            self._send(header, deadline)
            if self.raw_stdin:
                if quad_data:
                    self._send(quad_data, deadline)
                self._send(pixels, deadline)
            response = json.loads(self._receive(deadline, "request"))
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("consumer request watchdog expired")
            validate_result(response, operation, options, self.ready_info["execution"])
            if self._supervised:
                # IPC/serialization is diagnostic only; retain the consumer's
                # outer_elapsed_ms clock measured around its public API call.
                response["transport_wall_ms"] = (time.monotonic() - started) * 1000
            return response
        except BaseException:
            if self._supervised or self.raw_stdin:
                self._failed = True
                self.close(force=True)
            raise

    def scan(self, entry: dict, *, budget_ms: int | None = None, max_regions: int = 32,
             symbology_mask: int | None = None, ean_upc_subtypes: int = 15, supplement_policy: int = 0,
             itf_subtypes: int = 7, itf_min_length: int = 0, itf_max_length: int = -1,
             qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
             databar_read_linked_component: int = 1, data: bytes | None = None) -> dict:
        """Scan entry's stable raw file, or the explicit stdin plane.

        None mask selects readiness capability; zero selects no formats.
        Results contain barcodes, localization_ms, completion and stop reason.
        """
        return self._request("scan", entry, budget_ms, max_regions, symbology_mask=symbology_mask,
                             ean_upc_subtypes=ean_upc_subtypes, supplement_policy=supplement_policy,
                             itf_subtypes=itf_subtypes, itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                             qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                             databar_read_linked_component=databar_read_linked_component, data=data)

    def find_regions(self, entry: dict, *, budget_ms: int | None = None, max_regions: int = 32,
                     symbology_mask: int | None = None, ean_upc_subtypes: int = 15,
                     supplement_policy: int = 0, itf_subtypes: int = 7,
                     itf_min_length: int = 0, itf_max_length: int = -1,
                     qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
                     databar_read_linked_component: int = 1, data: bytes | None = None) -> dict:
        """Localize entry without decoding; return regions and completion/clock facts."""
        return self._request("find_regions", entry, budget_ms, max_regions, symbology_mask=symbology_mask,
                             ean_upc_subtypes=ean_upc_subtypes, supplement_policy=supplement_policy,
                             itf_subtypes=itf_subtypes, itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                             qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                             databar_read_linked_component=databar_read_linked_component, data=data)

    def decode_regions(self, entry: dict, regions_path, *, budget_ms: int | None = None,
                       max_regions: int | None = None, symbology_mask: int | None = None,
                       ean_upc_subtypes: int = 15, supplement_policy: int = 0, itf_subtypes: int = 7,
                       itf_min_length: int = 0, itf_max_length: int = -1,
                       qr_subtypes: int = 7, pdf417_subtypes: int = 3, databar_subtypes: int = 127,
                       databar_read_linked_component: int = 1, data: bytes | None = None) -> dict:
        """Decode source-pixel quads from a stable JSON path or, in stdin mode, a list.

        The caller owns inputs through the response. Default
        max_regions is its count; any supplied cap must match exactly, including
        empty input. No hidden localization or region truncation is requested.
        """
        if self.raw_stdin:
            path = None
            quads = supplied_quads(regions_path)
        else:
            path = protocol_path(regions_path)
            quads = supplied_quads(json.loads(Path(path).read_text(encoding="utf-8")))
        if max_regions is None:
            max_regions = len(quads)
        if type(max_regions) is not int or max_regions != len(quads):
            raise ValueError("region cap must equal supplied region count")
        quad_data = json.dumps(quads, separators=(",", ":"), allow_nan=False).encode("ascii") if self.raw_stdin else b""
        if len(quad_data) > _MAX_RAW_QUADS:
            raise ValueError("raw stdin quad JSON exceeds limit")
        return self._request("decode_regions", entry, budget_ms, max_regions, path, symbology_mask,
                             ean_upc_subtypes, supplement_policy, itf_subtypes=itf_subtypes,
                             itf_min_length=itf_min_length, itf_max_length=itf_max_length,
                             qr_subtypes=qr_subtypes, pdf417_subtypes=pdf417_subtypes, databar_subtypes=databar_subtypes,
                             databar_read_linked_component=databar_read_linked_component,
                             data=data, quad_data=quad_data)

    def close(self, *, force: bool = False):
        """Close stdin, reap the child and contain descendants this owner controls.

        Supervised normal shutdown allows four seconds before TERM, then two
        before kill/reap; force skips grace and uses KILL. Independently launched POSIX groups get
        a final kill sweep, retrying permission denial for one second. Inherited
        groups are never signaled. Unsupervised mode uses two five-second grace
        windows before kill unless force-closing raw stdin. Windows timed writes
        use cancelable overlapped I/O, with no separate writer to join. Reader
        join is bounded to avoid deadlocking on stdout held by a descendant.
        Once closed, repeats are no-ops; unexpected nonzero exit raises unless
        force or an earlier transport failure already explains it.
        """
        if self._closed:
            return
        p = self.process
        group_error = None
        try:
            if not p.stdin.closed:
                try:
                    p.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            if self._supervised:
                if not force:
                    try:
                        # Leave the enclosing five-second owner shutdown time
                        # to acknowledge/reap after this child's finalizers.
                        p.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        pass
                # Only an independently launched group may be signaled here.
                # Inherited consumers must never kill their enclosing owner.
                if self.own_process_group and os.name == "posix":
                    try:
                        os.killpg(p.pid, signal.SIGKILL if force else signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    except PermissionError as error:
                        group_error = error
                elif p.poll() is None:
                    p.kill() if force else p.terminate()
                try:
                    p.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                if self.own_process_group and os.name == "posix":
                    # Match the owner final-sweep contract: an exiting Darwin
                    # group can briefly return EPERM, but persistent denial is
                    # never evidence that descendants were contained.
                    deadline = time.monotonic() + 1
                    while True:
                        try:
                            os.killpg(p.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            group_error = None
                            break
                        except PermissionError as error:
                            group_error = error
                            if time.monotonic() >= deadline:
                                break
                            time.sleep(0.01)
                        else:
                            group_error = None
                            break
                    if group_error is not None:
                        raise group_error
            elif force and self.raw_stdin:
                if p.poll() is None:
                    p.kill()
                p.wait()
            else:
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    try:
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()
        finally:
            if self._reader is not None and self._reader.ident is not None:
                self._reader.join(timeout=2)
            # A surviving descendant (inherited or denied group cleanup) can
            # still hold stdout. Closing a TextIOWrapper while its reader blocks
            # would deadlock shutdown. Leave it retryable; the enclosing owner
            # or a later successful group sweep contains the descendant first.
            if self._reader is None or not self._reader.is_alive():
                p.stdout.close()
        self._closed = True
        if p.returncode and not (force or self._failed):
            raise RuntimeError(f"consumer exited: {p.returncode}")
