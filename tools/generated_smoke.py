# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Execute explicit current products on predetermined generated functional inputs.

No build, download, private evidence, decoder-based input selection or timing
qualification occurs here. Every attempted scan/geometry/supplied outcome is retained,
including failures. Each persistent consumer runs one request at a time.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Lock
from time import monotonic_ns


from current_generated_quality import ALL_ENABLED_BUDGET_MS
from functional_workers import AdmissionCancelled, Job, SharedGate, positive_workers, run_jobs, session_shard_count
from generated_evidence import DurableRows, Timing, atomic_json
from generated_smoke_presentation import named_cases, ordinary_groups
from generated_special_cases import comparison_error

TARGETS = ("rust", "java", "wasm", "wasm-threads")
DEPLOYMENTS = ("rust", "c-static", "c-shared", "ctypes", "java", "wasm", "wasm-threads")
OPERATIONS = ("scan", "decode_regions", "find_regions")
SMALL_NAMED_FAMILY = "ITF"
SMALL_WITNESS = "itf-iata-00123"
SMALL_NAMED_CASE = "itf-iata-reversed"
_BROWSER_TARGETS = ("wasm", "wasm-threads")
_STARTUP_WATCHDOG = 60
_FINITE_WATCHDOG = 120
_UNLIMITED_WATCHDOG = 240

_FAMILY_WITNESSES = {
    "QR_CODE": ("qr_family_cases", {
        "qr-micro-m1-12345": ("--qr-micro", {"qr_subtypes": 4}),
    }),
    "PDF417": ("pdf417_family_cases", {
        "pdf417-compact-barry-417": ("--pdf417-compact", {"pdf417_subtypes": 1}),
        "pdf417-micro-barry-417": (None, {"pdf417_subtypes": 2}),
    }),
}

_PADDED_CHECKS = (("padded-stride-no-final-padding", {}), ("empty-formats", {"symbology_mask": 0}),
                  ("one-ms-deadline", {"budget_ms": 1}))
_PADDED_NAMES = frozenset(check for check, _ in _PADDED_CHECKS)
_REUSE_GROUPS = {
    "dm-binary.gray": "dm", "dm-short.gray": "dm",
    "pdf-full.gray": "pdf", "pdf-compact.gray": "pdf", "pdf-micro.gray": "pdf",
}


def _ordinary_shards(operation, selected, witnesses, workers, participants, *, independent):
    """Partition ordered requests without splitting a variant or persistent reuse group."""
    requests = []
    for control in selected:
        family = control["symbology"]
        if (operation == "find_regions" or family in (16, 17) and "baseline_index" not in control
                or family in (10, 12, 18, 19) and "decode_corners" in control):
            continue
        options = {"symbology_mask": 0x2000} if control.get("role") == "long-binary" else {}
        if family == 18:
            options["supplement_policy"] = 1
        requests.append(("exact", control, options))
    requests.extend(witnesses)
    if operation != "find_regions":
        padded = next((control for control in selected if control["file"] == "ean-independent.gray"), None)
        if padded is not None:
            requests.extend((check, padded, options) for check, options in _PADDED_CHECKS)
    if not requests or not independent or workers <= participants:
        return (requests,) if requests else ()

    groups = {}
    for index, (check, control, _) in enumerate(requests):
        name = control["file"]
        family = control.get("symbology")
        if check.startswith("maxicode-"):
            # Mixed MaxiCode witnesses have a body list, not a top-level type.
            key = ("family", 15)
        elif family in (14, 15):
            key = ("family", family)
        elif name in _REUSE_GROUPS:
            key = ("reuse", _REUSE_GROUPS[name])
        else:
            key = ("file", name)
        groups.setdefault(key, []).append(index)
    count = session_shard_count(len(groups), workers, participants)
    if count == 1:
        return (requests,)
    shards = [[] for _ in range(count)]
    for group in sorted(groups.values(), key=len, reverse=True):
        min(shards, key=len).extend(group)
    return tuple([requests[index] for index in sorted(shard)] for shard in shards)


def _canonical(value):
    """Freeze an independent result without dropping payload, geometry or timing fields."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def proof_assignments(values):
    """Parse unique TARGET=PATH assignments; never infer a product from dist/newest."""
    result = {}
    for assignment in values:
        target, separator, path = assignment.partition("=")
        if not separator or target not in TARGETS or not path or target in result:
            raise ValueError("--build-proof requires unique rust|java|wasm|wasm-threads=PATH assignments")
        result[target] = Path(path).resolve()
    if not result:
        raise ValueError("at least one explicit --build-proof TARGET=PATH is required")
    return result


def prepare_products(proofs, output, *, publication=None):
    """Prepare and reauthenticate all explicitly selected executable/runtime closures."""
    from prepare_consumers import load_publication, prepare_commands

    requested = tuple(target for target in TARGETS if target in proofs)
    if not requested or set(requested) != proofs.keys():
        raise ValueError("select explicit maintained smoke targets")
    selected = load_publication(publication, required_products=requested)
    for target in requested:
        prepare_commands(proofs[target], Path(output) / f"{target}-commands.json", target=target, publication=selected)
    return authenticate_products(proofs, output, selected.identity["path"])


def authenticate_products(proofs, output, publication):
    """Reauthenticate the complete publication once across all prepared products."""
    from prepare_consumers import authenticate_inputs, load_publication

    selected = load_publication(publication, required_products=tuple(proofs))
    return {
        target: authenticate_inputs(Path(output) / f"{target}-commands.json", proofs[target],
                                    required_targets=(target,), publication=selected)
        for target in TARGETS if target in proofs
    }




def _aztec_cases(controls, negatives, operation):
    """Positive variant/selection and geometry-only damage controls."""
    by_file = {item["file"]: item for item in controls}
    compact, full = (by_file[name] for name in ("aztec-compact.gray", "aztec-full.gray"))
    mask = 0x2000
    yield "aztec-only", compact, {"symbology_mask": mask}
    yield "aztec-only", full, {"symbology_mask": mask}
    for witness in negatives:
        yield "aztec-negative", witness, {"symbology_mask": mask}
    if operation != "find_regions":
        yield "aztec-old-subset", compact, {"symbology_mask": 0x40e70}
    yield "aztec-empty", full, {"symbology_mask": 0}
    yield "aztec-unknown-bit", compact, {"symbology_mask": 0x100000}
    yield "aztec-deadline", compact, {"symbology_mask": mask, "budget_ms": 1}


def _maxicode_cases(controls, negatives, multi, operation):
    from raw_protocol import supported_mask

    carrier = next(item for item in controls if item["role"] == "carrier" and item["symbology"] == 15)
    mask = 0x4000
    yield "maxicode-only", carrier, {"symbology_mask": mask}
    for witness in negatives:
        if operation != "decode_regions" or len(witness["corners"]) == 8:
            yield "maxicode-negative", witness, {"symbology_mask": mask}
    if operation != "find_regions":
        yield "maxicode-old-subset", carrier, {"symbology_mask": 0x42e70}
    yield "maxicode-empty", carrier, {"symbology_mask": 0}
    yield "maxicode-unknown-bit", carrier, {"symbology_mask": 0x100000}
    yield "maxicode-deadline", carrier, {"symbology_mask": mask, "budget_ms": 1}
    # Reuse the original mask and the same pixels after both exclusion and expiry.
    yield "maxicode-only", carrier, {"symbology_mask": mask}
    if operation == "scan":
        for witness in multi:
            yield "maxicode-multi", witness, {}
        yield "maxicode-all-enabled", carrier, {
            "symbology_mask": supported_mask("rust"), "budget_ms": ALL_ENABLED_BUDGET_MS}


def _databar_cases(controls, operation):
    from barry_testdata._databar import LINKAGES, SHAPES
    from raw_protocol import single_symbology_mask, supported_mask

    by_role = {control["role"]: control for control in controls}
    complete = by_role["databar-limited-iso-cc-a"]
    only = {"symbology_mask": 0x8000}
    ambiguous = by_role["databar-omnidirectional-standalone"]
    for control in controls:
        yield "databar-only", control, only
    if operation != "find_regions":
        yield "databar-old-subset", complete, {"symbology_mask": 0x46e70}
        yield "databar-detached-micro-only", by_role["databar-orphan-cc-b"], {
            "symbology_mask": single_symbology_mask("PDF417"), "pdf417_subtypes": 2}
    yield "databar-empty", complete, {"symbology_mask": 0}
    for mask in (0x100000, 0x108000):
        yield "databar-unknown-bit", complete, {"symbology_mask": mask}
    yield "databar-invalid-option", complete, {"symbology_mask": 0, "databar_subtypes": 128}
    yield "databar-invalid-option", complete, {"symbology_mask": 0, "databar_read_linked_component": 2}
    yield "databar-deadline", complete, {**only, "budget_ms": 1}
    yield "databar-only", complete, only
    for subtypes in (1, 2, 4, 0):
        yield "databar-subtypes", ambiguous, {**only, "databar_subtypes": subtypes}
    yield "databar-subtypes", complete, {**only, "databar_subtypes": 16, "pdf417_subtypes": 0}
    all_enabled = {"symbology_mask": supported_mask("rust")}
    for shape in SHAPES:
        for linkage in LINKAGES:
            role = f"databar-{shape}-{linkage.lower().replace('_', '-')}"
            yield "databar-all-enabled", by_role[role], all_enabled
    yield "databar-all-enabled", by_role["databar-limited-nearby-micro"], all_enabled
    # Keep the independent ISO linked control after the all-format family sweep.
    yield "databar-all-enabled", complete, all_enabled


def _dotcode_cases(control, operation):
    from raw_protocol import single_symbology_mask

    only = {"symbology_mask": single_symbology_mask("DOTCODE")}
    if operation != "find_regions":
        yield "dotcode-old-subset", control, {"symbology_mask": 0x4ee70}
    yield "dotcode-empty", control, {"symbology_mask": 0}
    for mask in (0x100000, 0x110000):
        yield "dotcode-unknown-bit", control, {"symbology_mask": mask}
    yield "dotcode-deadline", control, {**only, "budget_ms": 1}
    yield "dotcode-only", control, only
    yield "dotcode-databar-and-dotcode", control, {"symbology_mask": 0x18000}
    yield "dotcode-padded", control, only
    yield "dotcode-all-enabled", control, {"budget_ms": ALL_ENABLED_BUDGET_MS}


def _retail_cases(controls, operation):
    from raw_protocol import RETAIL_SUBTYPES, single_symbology_mask

    by_role = {control["role"]: control for control in controls}
    two = by_role["ean-upc-ean-13-4-05"]
    mixed = by_role["ean-upc-nearby-qr"]
    only = {"symbology_mask": single_symbology_mask("EAN_UPC"), "supplement_policy": 1}
    for rejected in ({"symbology_mask": 0x1ffff}, {"symbology_mask": 1},
                     {"ean_upc_subtypes": 16}, {"supplement_policy": 5},
                     {"symbology_mask": 0, "supplement_policy": 5}):
        yield "retail-invalid-option", two, {**only, **rejected}
    yield "retail-subtypes-empty", two, {**only, "ean_upc_subtypes": 0}
    yield "retail-family-excluded", mixed, {**only, "symbology_mask": single_symbology_mask("QR_CODE")}
    for role in ("ean-upc-ean-13-4-05", "ean-upc-ean-8-9-05",
                 "ean-upc-upc-a-0-05", "ean-upc-upc-e-1-05"):
        control = by_role[role]
        subtype = 1 << RETAIL_SUBTYPES.index(control["retailSubtype"])
        yield "retail-subtype-enabled", control, {**only, "ean_upc_subtypes": subtype}
        if operation != "find_regions":
            yield "retail-subtype-excluded", control, {**only, "ean_upc_subtypes": 15 ^ subtype}
    if operation == "decode_regions":
        duplicate = {**two, "decode_corners": two["decode_corners"] * 2}
        yield "retail-duplicate-proposals", duplicate, only
    yield "retail-padded", two, only


def _itf_cases(control, *, small=False):
    from raw_protocol import single_symbology_mask

    yield "itf-invalid-option", control, {"symbology_mask": 0x3fff0}
    if not small:
        for invalid in ({"symbology_mask": 0, "itf_subtypes": 8},
                        {"symbology_mask": 0, "itf_min_length": -1}, {"itf_max_length": -2},
                        {"itf_min_length": 5, "itf_max_length": 4}):
            yield "itf-invalid-option", control, invalid
    checked = {"symbology_mask": single_symbology_mask("ITF"), "itf_subtypes": 2,
               "itf_min_length": 5, "itf_max_length": 5}
    yield "itf-deadline", control, {**checked, "budget_ms": 1}
    yield "itf-padded", control, checked


def _small_scan_cases():
    """Prescribed ordinary Scan rows, independent of produced input and evidence."""
    from raw_protocol import SYMBOLOGY_NAMES, single_symbology_mask

    for family in SYMBOLOGY_NAMES:
        other = "CODE_128" if family == "DATA_MATRIX" else "DATA_MATRIX"
        options = {"symbology_mask": single_symbology_mask(family)}
        for verdict, source in (("positive", family), ("negative", other)):
            yield f"small-{family.lower()}-{verdict}", f"{source}-000000.gray", options


def _smoke_control(control):
    if control["symbology"] != 20:
        return control
    info = control["han_xin_info"]
    return {**control, "han_xin_info": {
        **info, "eci_controls": [[item["offset"], item["assignment"]] for item in info["eci_controls"]]}}


def _family_cases(family, controls):
    from raw_protocol import single_symbology_mask

    mask = single_symbology_mask(family)
    label, field, all_subtypes = (("qr", "qr_subtypes", 7) if family == "QR_CODE"
                                 else ("pdf417", "pdf417_subtypes", 3))
    for case_id, (_, words) in _FAMILY_WITNESSES[family][1].items():
        control = controls[case_id]
        own = words[field]
        for enabled, subtypes in ((mask, own), (mask, all_subtypes ^ own), (mask, 0), (0, own)):
            yield f"{label}-subtypes", control, {"symbology_mask": enabled, field: subtypes}
        yield f"{label}-invalid-option", control, {"symbology_mask": 0, field: all_subtypes + 1}
        if family == "PDF417":
            yield "pdf417-invalid-option", control, {"symbology_mask": 0x1000, **words}
        yield f"{label}-deadline", control, {"symbology_mask": mask, "budget_ms": 1, **words}
        yield f"{label}-subtypes", control, {"symbology_mask": mask, **words}


def _request_echo(options, default_mask, max_regions):
    from raw_protocol import request_options

    words = dict(options)
    return request_options(words.pop("budget_ms", 0), words.pop("symbology_mask", default_mask),
                           words.pop("ean_upc_subtypes", 15), words.pop("supplement_policy", 0),
                           max_regions, **words)


def _authenticated_named_controls(controls, scenes, bundle, family):
    expected = {case["case_id"]: case["control"] for case in bundle["cases"] if case["symbology"] == family}
    staged = [control for control in controls if control.get("role") in expected] + scenes
    indexed = {control["role"]: control for control in staged}
    stripped = {name: {key: val for key, val in control.items() if key not in ("file", "role")}
                for name, control in indexed.items()}
    if (len(staged) != len(expected) or _canonical(stripped) != _canonical(expected)
            or any(control["file"] != name + ".gray" for name, control in indexed.items())):
        raise ValueError(f"named {family} controls differ from the independent source corpus")
    return indexed


def _browser_proof(command, *, wire=None, timeout):
    """Bound the authenticated browser command and its inherited process group."""
    env = os.environ.copy()
    for name in ("NODE_OPTIONS", "NODE_PATH", "LD_PRELOAD", "LD_LIBRARY_PATH",
                 "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
        env.pop(name, None)
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    env["BARRY_NODE"] = command[0]
    with subprocess.Popen(command, stdin=subprocess.PIPE if wire is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                          start_new_session=os.name == "posix") as process:
        try:
            stdout, stderr = process.communicate(wire, timeout=timeout)
        except BaseException:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif process.poll() is None:
                process.kill()
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _browser_selftest(target, command, outcome, *, small=False):
    command = [*command, "--self-test-small" if small else "--self-test"]
    outcome["command"] = command
    try:
        proof = _browser_proof(command, timeout=480)
    except subprocess.TimeoutExpired as error:
        # communicate() supplies partial bytes on timeout even in text mode.
        outcome.update(stdout=(error.stdout or b"").decode("utf-8", errors="replace"),
                       stderr=(error.stderr or b"").decode("utf-8", errors="replace"))
        raise
    outcome.update(exit_code=proof.returncode, stdout=proof.stdout, stderr=proof.stderr)
    if proof.returncode != 0:
        raise AssertionError(f"browser subtype selftest exited {proof.returncode}: {proof.stderr}")
    expected = {"self_test": True, "operation": "scan", "engine": command[command.index("--engine") + 1],
                "execution": "threads" if target == "wasm-threads" else "serial"}
    if small:
        expected["profile"] = "small"
    if json.loads(proof.stdout) != expected:
        raise AssertionError("browser subtype selftest did not acknowledge the selected runtime")


def _native_proof(command, *, wire=None, timeout):
    """Run an authenticated native witness without loader overrides or text-mode input."""
    env = os.environ.copy()
    for name in ("LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES",
                 "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
        env.pop(name, None)
    result = subprocess.run(command, input=wire.encode("utf-8") if wire is not None else None,
                            capture_output=True, env=env, timeout=timeout, check=False)
    return subprocess.CompletedProcess(command, result.returncode, result.stdout.decode("utf-8"),
                                       result.stderr.decode("utf-8", errors="replace"))


def _require_body(result, control, present, family):
    from barry.geometry import polygon_iou

    regions = result.get("regions")
    # Raw process JSON uses a list; the in-process ctypes snapshot keeps a tuple.
    if not isinstance(regions, (list, tuple)) or "barcodes" in result:
        raise AssertionError("Find Regions did not return geometry only")
    if present:
        if not any(polygon_iou(region["corners"], control["corners"]) >= .80 for region in regions):
            raise AssertionError(f"{family} body was not localized")
    elif regions:
        raise comparison_error(f"negative {family} control produced a region", "Region count", 0, len(regions))


def _check_multi(result, control):
    from barry.geometry import polygon_iou
    from generated_special_cases import check_control_record
    from test_support import maximum_matching

    records = result["barcodes"]
    bodies = control["bodies"]
    if len(records) != len(bodies):
        raise comparison_error("wrong number of independently decoded bodies", "Body count", len(bodies), len(records))
    edges = []
    for record in records:
        compatible = []
        for index, body in enumerate(bodies):
            if polygon_iou(record["corners"], body["corners"]) < .80:
                continue
            try:
                check_control_record(record, {**control, **body})
            except AssertionError:
                continue
            compatible.append(index)
        edges.append(compatible)
    if len(maximum_matching(edges, len(bodies))) != len(bodies):
        raise AssertionError("decoded bodies do not jointly match exact independent truth and geometry")


def _raw11_witness(target, command, cases, directory, outcome):
    """Use the real process parser and prove it can decode after bad frames."""
    from generated_special_cases import check_body_result
    from raw_protocol import validate_ready, validate_result

    control = cases[0][0]
    dimensions = [control[key] for key in ("width", "height", "stride")]
    absent = directory / "invalid-request-must-not-open.gray"
    if absent.exists():
        raise ValueError("raw11 invalid-row image must not exist")
    # Indices after the budget follow the exact ten-word selection order.
    prefix = [0, 0, 15, 0, 7, 0, -1, 7, 3, 127, 1]

    def bad(index, value):
        words = prefix.copy()
        words[index] = value
        return [*words, 32, absent]

    requests = [
        ("raw7-shape", [*prefix[:4], 32, absent], "count"),
        ("raw8-shape", [*prefix[:7], 32, absent], "count"),
        ("raw9-shape", [*prefix[:10], 32, absent], "count"),
        ("retired-families", bad(1, 0x3fff0), "mask"),
        ("retired-micropdf417", bad(1, 0x1000), "mask"),
        ("unknown-itf-bit", bad(4, 8), "itf"),
        ("negative-minimum", bad(5, -1), "minimum"),
        ("invalid-unbounded-sentinel", bad(6, -2), "sentinel"),
        ("inverted-bounds", [*prefix[:5], 5, 4, *prefix[7:], 32, absent], "bounds"),
        ("hidden-qr-bit", bad(7, 8), "qr"),
        ("hidden-pdf417-bit", bad(8, 4), "pdf417"),
        ("hidden-databar-bit", bad(9, 128), "databar"),
        ("invalid-linked-component", bad(10, 2), "linked_component"),
        ("negative-linked-component", bad(10, -1), "linked_unsigned"),
    ]
    prepared = [(control, options, _request_echo(options, 0, 32)) for control, options in cases]
    fields = ("budget_ms", "enabled_mask", "ean_upc_subtypes", "supplement_policy", "itf_subtypes",
              "itf_min_length", "itf_max_length", "qr_subtypes", "pdf417_subtypes", "databar_subtypes",
              "databar_read_linked_component", "max_regions")
    rows = [dimensions + row for _, row, _ in requests]
    for control, _, request in prepared:
        rows.append([*(control[key] for key in ("width", "height", "stride")),
                     *(request[key] for key in fields), directory / control["file"]])
    wire = "".join("\t".join(map(str, row)) + "\n" for row in rows)
    browser = target in ("wasm", "wasm-threads")
    proof = (_browser_proof(command, wire=wire, timeout=120) if browser else
             _native_proof(command, wire=wire, timeout=120))
    outcome.update(command=command, exit_code=proof.returncode, stderr=proof.stderr,
                   requests=[*(label for label, _, _ in requests),
                             *(control["role"] + "-after-errors" for control, _, _ in prepared)],
                   request_options=[request for _, _, request in prepared], stdout=proof.stdout)
    if proof.returncode != 0:
        raise AssertionError(f"raw11 probe exited {proof.returncode}: {proof.stderr}")
    replies = [json.loads(line) for line in proof.stdout.splitlines()]
    if browser:
        closed = any(json.loads(line)["browser_lifecycle"]["event"] == "closed"
                     for line in proof.stderr.splitlines() if line.startswith('{"browser_lifecycle":'))
    else:
        closed = bool(replies) and replies.pop() == {"closed": True}
    if not closed or len(replies) != len(rows) + 1:
        raise AssertionError("raw11 probe did not return exact lifecycle and request coverage")
    ready = validate_ready(replies[0], "scan", target)
    diagnostics = {
        "rust": ("invalid selection", "invalid selection", "invalid selection",
                 "invalid unsigned field", "invalid selection", *("invalid selection",) * 4,
                 "invalid unsigned field"),
        "java": ("unsupported symbology mask", "unknown ITF subtype bits", "ITF bounds",
                 "invalid unsigned field", "ITF bounds",
                 "unknown QR subtype bits", "unknown PDF417 subtype bits", "unknown DataBar subtype bits",
                 "linked-component read flag", "invalid unsigned field"),
        "c": ("unsupported by this native owner", "invalid ITF subtype", *("invalid ITF digit bounds",) * 3,
              "invalid QR subtype", "invalid PDF417 subtype", "invalid DataBar subtype",
              *("invalid DataBar linked-component selection",) * 2),
        "browser": ("invalid symbology selection", "invalid ITF selection", "invalid ITF selection",
                    "invalid integer protocol field", "invalid ITF selection", *("invalid symbology selection",) * 3,
                    "invalid DataBar linked-component selection", "invalid integer protocol field"),
    }
    errors = dict(zip(("mask", "itf", "minimum", "sentinel", "bounds", "qr", "pdf417", "databar",
                       "linked_component", "linked_unsigned"),
                      diagnostics["browser" if browser else "c" if target.startswith("c-") else target], strict=True))
    errors["count"] = "field count"
    first_valid = 1 + len(requests)
    expected_fields = {"error", "fatal"} if browser else {"error"}
    for (label, _, kind), response in zip(requests, replies[1:first_valid], strict=True):
        message = response.get("error")
        if (set(response) != expected_fields or browser and response.get("fatal") is not False
                or not isinstance(message, str) or errors[kind] not in message):
            raise AssertionError(f"raw11 {label} did not reject before pixel I/O: {response!r}")
    for (control, options, request), response in zip(prepared, replies[first_valid:], strict=True):
        result = validate_result(response, "scan", request, ready["execution"])
        check_body_result(result, _smoke_control(control), "scan", **options)


def _cpp_witness(cpp, flag, control, directory, outcome):
    command = [str(cpp), flag, *(str(control[key]) for key in ("width", "height", "stride")),
               str(directory / control["file"])]
    proof = _native_proof(command, timeout=120)
    outcome.update(command=command, exit_code=proof.returncode, stdout=proof.stdout, stderr=proof.stderr)
    if proof.returncode != 0:
        raise AssertionError(f"C++ ABI16 witness exited {proof.returncode}: {proof.stderr}")
    result = json.loads(proof.stdout)
    if (result.get("cpp_abi") != 16
            or any(result.get(key) is not True for key in ("full_scan", "localize_then_supplied",
                                                           "capacity_preflight", "expiry_reuse", "owned_after_close"))):
        raise AssertionError("C++ witness did not acknowledge the ABI and operation coverage")
    if flag == "--han-xin-utf8" and result.get("typed_payload") != "HAN_XIN:" + control["text"]:
        raise AssertionError("C++ witness returned wrong counted Han Xin text")


def _record_count(records):
    return len(records) if isinstance(records, (list, tuple)) else None


def _participants(result):
    execution = result.get("execution")
    return execution.get("participants_used") if isinstance(execution, dict) else None


def run_smoke(proofs, output, *, symbologies=None, special_only=False, publication=None, workers=1, small=False):
    """Write evidence in a fresh directory and return true only if every call passes.

    A transport failure is recorded for each affected attempt, never retried with
    an easier image/format mask. Sessions retain the original public entry-clock
    semantics; budgets are forwarded once, not restarted after localization.
    """
    from consumers import Session
    from consumer_receipts import c_consumer_command
    from prepare_consumers import ROOT
    from generated_controls import generated_preflight, prepare_controls, prepare_small_controls
    from raw_protocol import SYMBOLOGY_IDS, single_symbology_mask, supported_mask
    from generated_special_cases import (authenticate_special_cases, check_body_result, check_control_result,
                                         control_regions, execute_special_cases, prepare_special_cases, select_types)

    if type(workers) is not int or workers < 1:
        raise ValueError("functional workers must be a positive integer")

    if small and (symbologies is not None or special_only):
        raise ValueError("small smoke has a fixed input selection")
    selected_types = select_types(symbologies)
    named_types = [SMALL_NAMED_FAMILY] if small else selected_types
    named_dotcode = "DOTCODE" in named_types
    named_retail = "EAN_UPC" in named_types
    named_itf = "ITF" in named_types
    named_databar = "GS1_DATABAR" in named_types
    named_families = [name for name in _FAMILY_WITNESSES if name in named_types]
    named_geometry = (named_dotcode or named_retail or named_itf or named_databar
                      or bool(named_families) or "HAN_XIN" in named_types)
    named_operations = OPERATIONS if named_geometry else OPERATIONS[:2]
    named_options = {"operations": named_operations, **({"dotcode_both_masks": True} if named_dotcode else {})}
    named_scope = {"case_id": SMALL_NAMED_CASE} if small else {}

    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f"refusing existing smoke directory: {output}")
    if publication is None:
        publication = ROOT / "dist/publication.json"
    timing = Timing()
    with timing.step("preflight"):
        generated_preflight()
        output.mkdir(parents=True, exist_ok=False)
    report = {"schema_version": 2, "kind": "generated-functional-smoke", "qualification": False,
              "proofs": {key: str(value) for key, value in proofs.items()}, "outcomes": [], "errors": [],
              "selected_types": selected_types, "special_only": special_only,
              "passed": False, "executable_transport_watchdogs_seconds": {
                  "initialization": _STARTUP_WATCHDOG, "finite_request": _FINITE_WATCHDOG,
                  "unlimited_request": _UNLIMITED_WATCHDOG}}
    if small:
        report["profile"] = "small"
    report_path = output / "results.json"
    journal_path = output / "outcomes.jsonl"
    journal = DurableRows(journal_path)
    recorder = Lock()
    ordinals = {}
    ordinary_details, named_details = {}, []
    gate = SharedGate()

    def retain(collection, owner, row, detail=None):
        key = collection, owner
        with recorder:
            ordinal = ordinals.get(key, 0)
            journal.append({"collection": collection, "owner": owner, "ordinal": ordinal, "row": row})
            ordinals[key] = ordinal + 1
            if detail is not None:
                ordinary_details[owner, ordinal] = detail

    def snapshot_comparison(mismatch):
        if mismatch is not None:
            try:
                encoded = _canonical(mismatch)
            except (TypeError, ValueError):
                return None
            if len(encoded) <= 4096:  # _canonical emits ASCII.
                return json.loads(encoded)
        return None

    def describe(project, *args, default):
        try:
            return project(*args)
        except (LookupError, TypeError, ValueError) as error:
            # Optional prose cannot invalidate a finished test attempt.
            print(f"Smoke report intent unavailable ({project.__name__}): {error}", file=sys.stderr)
            return default

    def checkpoint(*, final=False):
        """Only the coordinator materializes the original ordered report, after owners drain."""
        collections = {"outcomes": [], "errors": []}
        digest = hashlib.sha256()
        with journal_path.open("rb") as stream:
            for line in stream:
                if final:
                    digest.update(line)
                item = json.loads(line)
                collections.setdefault(item["collection"], []).append((item["owner"], item["ordinal"], item["row"]))
        for collection, rows in collections.items():
            rows.sort(key=lambda item: item[:2])
            report[collection] = [row for _, _, row in rows]
        if final:
            report["ordinary_journal"] = {"path": journal_path.name, "sha256": digest.hexdigest()}
        report["passed"] = (final and finished and (special_only or bool(report["outcomes"])) and not report["errors"]
                            and all(row["passed"] for row in report["outcomes"])
                            and report.get("special_cases", {}).get("complete") is True
                            and report["special_cases"]["passed"] is True)
        if final:
            report["timing"] = timing.snapshot()
            report["presentation"] = {
                "schema_version": 1,
                "ordinary_groups": describe(ordinary_groups, report.get("ordinary_plan", ()), default={}),
                "named_cases": describe(named_cases, presented_cases, named_operations, default=[])
                if bundle is not None else [],
                "ordinary_details": [
                    {"ordinal": index, **ordinary_details[owner, ordinal]}
                    for index, (owner, ordinal, _) in enumerate(collections["outcomes"], 1)
                    if (owner, ordinal) in ordinary_details
                ],
                "named_details": sorted(named_details, key=lambda row: (
                    row["target"], row["operation"], row["symbology"], row["case_id"], row["selection"] or "")),
            }
        atomic_json(report_path, report)

    @contextmanager
    def ordinary_case(owner, outcome, *, finite=False, stage="invocation/ownership"):
        with gate.hold(exclusive=finite):
            detail = None
            try:
                yield
            except AdmissionCancelled:
                raise
            except Exception as error:
                infrastructure = not isinstance(error, AssertionError) or "independent snapshot" in str(error)
                if infrastructure:
                    retain("errors", owner, {"target": outcome["target"], "operation": outcome["operation"],
                                            "stage": stage, "error": str(error)})
                outcome.update(passed=False, error=f"{type(error).__name__}: {error}")
                detail = {"status": "error" if infrastructure else "failed"}
                if (mismatch := snapshot_comparison(getattr(error, "mismatch", None))) is not None:
                    detail["mismatch"] = mismatch
            else:
                outcome["passed"] = True
            retain("outcomes", owner, outcome, detail)

    def probe(key, target, stage, run, *args, **details):
        outcome = {"target": target, **details}
        started = monotonic_ns()
        try:
            try:
                run(*args, outcome)
            finally:
                outcome["elapsed_ms"] = (monotonic_ns() - started) / 1e6
                timing.observe(f"witness probe: {target}/{stage}", outcome["elapsed_ms"])
            outcome["passed"] = True
        except Exception as error:
            outcome.update(passed=False, error=f"{type(error).__name__}: {error}")
            retain("errors", 0, {"target": target, "stage": stage, "error": outcome["error"]})
        retain(key, 0, outcome)

    bundle = None
    presented_cases = ()
    deployments = []
    special_started = False
    rust_native = None
    weights = {}
    phase_owner = 1
    finished = False

    def named_deployments():
        return [
            {"target": target, "backend": target, "command": command,
             **({"rust_native": rust_native} if target == "ctypes" else {})}
            for target, command in deployments
        ]

    def record_named_mismatch(detail):
        if (mismatch := snapshot_comparison(detail["mismatch"])) is not None:
            with recorder:
                named_details.append({**detail, "mismatch": mismatch})

    def run_named(blocked_reason=None):
        # Keep the executor's evidence available even if independent replay rejects it.
        with timing.step("named execution"):
            report["special_cases"] = execute_special_cases(
                bundle, named_deployments(), blocked_reason=blocked_reason, workers=workers, allocations=weights,
                shard_processes=True, request_timeout=_UNLIMITED_WATCHDOG,
                on_timing=lambda key, ms: timing.observe(f"named owner: {key}", ms),
                on_mismatch=record_named_mismatch, **named_options, **named_scope)
        with timing.step("named authentication"):
            report["special_cases"] = authenticate_special_cases(
                report["special_cases"], output_root=output, expected_types=named_types,
                expected_calls=[(target, operation) for target, _ in deployments for operation in named_operations],
                dotcode_both_masks=named_dotcode, workers=workers, allocations=None if blocked_reason else weights,
                shard_processes=True, **named_scope)

    try:
        with timing.step("deployment and named input preparation"):
            products = prepare_products(proofs, output / "preparation", publication=publication)
            bundle = prepare_special_cases(output, named_types, workers=workers)
        report["special_case_inputs"] = {key: bundle[key] for key in ("marker", "selected_types", "datasets")}
        presented_cases = ([case for case in bundle["cases"] if case["case_id"] == SMALL_NAMED_CASE]
                           if small else bundle["cases"])
        for target, auth in products.items():
            command = auth["commands"]["evaluation_commands"][target]
            deployments.append((target, command))
            if target == "rust":
                rust_native = auth["selected_rust"]
                deployments.extend((name, [*c_consumer_command(auth, name), "--ready"])
                                   for name in ("c-static", "c-shared"))
                report["selected_rust"] = rust_native
                deployments.append(("ctypes", None))
        for target, _ in deployments:
            source = target if target in products else "rust"
            weight = products[source]["allocation"]["resolved_participants"]
            if type(weight) is not int or weight < 1:
                raise ValueError(f"invalid prepared participant count for {target}: {weight!r}")
            weights[target] = weight
        aztec_negatives, maxicode_negatives, maxicode_multi = [], [], []
        databar_controls = []
        dotcode_controls = []
        retail_controls = []
        itf_controls = []
        family_controls = {}
        controls = []
        small_controls = {}
        small_directory = output / "controls"
        if small:
            # Keep the existing IATA witness and render only one clean print per family.
            case, = (case for case in bundle["cases"] if case["case_id"] == SMALL_WITNESS)
            path = Path(case["entry"]["path"])
            directory = path.parent
            itf_witness = {**case["control"], "file": path.name, "role": SMALL_WITNESS}
            with timing.step("ordinary input preparation"):
                manifest = prepare_small_controls(small_directory, workers=workers)
            small_controls = {control["file"]: _smoke_control(control) for control in manifest["controls"]}
            if (len(small_controls) != len(manifest["controls"]) or
                    {file: SYMBOLOGY_IDS[control["symbology"]] for file, control in small_controls.items()} !=
                    {f"{family}-000000.gray": family for family in selected_types}):
                raise ValueError("small smoke input inventory differs from the supported families")
            report["controls_sha256"] = hashlib.sha256((small_directory / "controls.json").read_bytes()).hexdigest()
        elif not special_only:
            with timing.step("ordinary input preparation"):
                manifest = prepare_controls(output / "controls", workers=workers)
            controls = [_smoke_control(control) for control in manifest["controls"]
                        if SYMBOLOGY_IDS[control["symbology"]] in selected_types]
            if "AZTEC" in selected_types:
                aztec_negatives = manifest["aztec_negative_checks"]
                if {item["role"] for item in aztec_negatives} != {"beyond-radius", "rune", "art"} or len(aztec_negatives) != 3:
                    raise ValueError("missing independent Aztec negative controls")
            if "MAXICODE" in selected_types:
                maxicode_negatives = manifest["maxicode_negative_checks"]
                maxicode_multi = manifest["maxicode_multi_checks"]
                if sorted(item["role"] for item in maxicode_negatives) != [
                        "aztec-lookalike", "bare-rings", "invalid-orientation", "uncorrectable-both",
                        "uncorrectable-secondary"]:
                    raise ValueError("missing independent MaxiCode negative controls")
                if len(maxicode_multi) != 2:
                    raise ValueError("missing independent MaxiCode mixed/duplicate controls")
            if named_databar:
                databar_controls = [control for control in controls if control["symbology"] == 16
                                    and "baseline_index" not in control] + manifest["databar_scene_checks"]
                ids = [control["role"] for control in databar_controls]
                expected = [case["case_id"] for case in bundle["cases"] if case["symbology"] == "GS1_DATABAR"]
                if len(ids) != len(expected) or set(ids) != set(expected):
                    raise ValueError("missing independent DataBar shape/linkage or read-state controls")
                # Keep source order within each shard, including invalid frames followed by reuse.
                indexed = {control["role"]: control for control in databar_controls}
                databar_controls = [indexed[case_id] for case_id in expected]
            if named_dotcode:
                dotcode_controls = [control for control in controls if control["symbology"] == 17
                                    and "baseline_index" not in control] + manifest["dotcode_scene_checks"]
                expected = {case["case_id"]: case["control"] for case in bundle["cases"]
                            if case["symbology"] == "DOTCODE"}
                if len(dotcode_controls) != len(expected) or any(
                        {key: value for key, value in control.items() if key not in ("file", "role")}
                        != expected.get(control["role"]) for control in dotcode_controls):
                    raise ValueError("named DotCode controls differ from the independent source corpus")
                if {control["role"] for control in dotcode_controls} != set(expected):
                    raise ValueError("missing or duplicate named DotCode controls")
                dotcode_witness = next(control for control in dotcode_controls if control["role"] == "dotcode-barry42")
            if named_retail:
                expected = {case["case_id"]: case["control"] for case in bundle["cases"]
                            if case["symbology"] == "EAN_UPC"}
                retail_controls = [control for control in controls if control["role"] in expected] + manifest["ean_upc_cases"]
                if len(retail_controls) != len(expected) or {
                        control["role"]: {key: value for key, value in control.items() if key not in ("file", "role")}
                        for control in retail_controls} != expected:
                    raise ValueError("named retail controls differ from the independent source corpus")
            if named_itf:
                expected = {case["case_id"]: case["control"] for case in bundle["cases"]
                            if case["symbology"] == "ITF"}
                itf_controls = [control for control in controls if control["role"] in expected] + manifest["itf_cases"]
                if len(itf_controls) != len(expected) or {
                        control["role"]: {key: value for key, value in control.items() if key not in ("file", "role")}
                        for control in itf_controls} != expected:
                    raise ValueError("named ITF controls differ from the independent source corpus")
                itf_witness = next(control for control in itf_controls if control["role"] == SMALL_WITNESS)
            for family in named_families:
                group, witnesses = _FAMILY_WITNESSES[family]
                family_controls[family] = _authenticated_named_controls(controls, manifest[group], bundle, family)
                if not witnesses.keys() <= family_controls[family].keys():
                    raise ValueError(f"missing required isolated {family} witnesses")
            directory = output / "controls"
            report["controls_sha256"] = hashlib.sha256((directory / "controls.json").read_bytes()).hexdigest()

        if not special_only:
            cpp_cases = []
            raw_cases = []
            if not small and "HAN_XIN" in selected_types:
                han_xin = next(control for control in manifest["controls"]
                               if control["file"] == "hanxin-utf8-eci.gray")
                cpp_cases.append(("--han-xin-utf8", han_xin))
                raw_cases.append(("HAN_XIN", han_xin, {}))
            if named_itf:
                cpp_cases.append(("--itf-iata", itf_witness))
                raw_cases.append(("ITF", itf_witness, {"itf_subtypes": 2, "itf_min_length": 5, "itf_max_length": 5}))
            for family, indexed in family_controls.items():
                for case_id, (flag, options) in _FAMILY_WITNESSES[family][1].items():
                    if flag is not None:
                        cpp_cases.append((flag, indexed[case_id]))
                    raw_cases.append((family, indexed[case_id], options))
            if named_databar:
                ambiguous = next(control for control in databar_controls
                                 if control["role"] == "databar-omnidirectional-standalone")
                cpp_cases.append(("--databar-omnidirectional", ambiguous))
                raw_cases.append(("GS1_DATABAR", ambiguous, {"databar_subtypes": 2}))
                complete = next(control for control in databar_controls if control["role"] == "databar-limited-iso-cc-a")
                raw_cases.append(("GS1_DATABAR", complete, {"databar_subtypes": 16}))
            if cpp_cases and "rust" in products:
                cpp = products["rust"]["product_artifacts"]["cpp_smoke"]
                for flag, control in cpp_cases:
                    probe("cpp_witnesses", "cpp", "ABI16 selection witness", _cpp_witness,
                          cpp, flag, control, directory, control=control["file"])
            if raw_cases:
                # Preserve nondefault inactive-child choices in each exact echo.
                raw_requests = [(control, {"symbology_mask": single_symbology_mask(family),
                                           "ean_upc_subtypes": 0, "qr_subtypes": 4, "pdf417_subtypes": 2,
                                           "databar_subtypes": 1, "databar_read_linked_component": 0, **nested})
                                for family, control, nested in raw_cases]
                for target, command in deployments:
                    if command is not None:
                        probe("raw11", target, "raw11 malformed-wire witness", _raw11_witness,
                              target, command, raw_requests, directory)
            if small or named_families or named_databar:
                for target in ("wasm", "wasm-threads"):
                    if target in products:
                        browser_probe = partial(_browser_selftest, small=True) if small else _browser_selftest
                        probe("browser_selftests", target, "browser public API selftest", browser_probe,
                              target, products[target]["commands"]["selftest_commands"][target])

        def run_owner(owner, target, command, operation, mask, requests):
            browser = target in _BROWSER_TARGETS
            snapshots = []
            session = None
            try:
                def require_snapshots(message):
                    if any(_canonical(value) != frozen for value, frozen in snapshots):
                        raise AssertionError(message)

                def invoke(data, entry, regions, options):
                    args = (data, entry["width"], entry["height"], entry["stride"])
                    if operation == "decode_regions":
                        return session.decode_regions(*args, regions, entry, **options)
                    return getattr(session, operation)(*args, entry, **options)

                with gate.hold(exclusive=browser):
                    try:
                        timeouts = {"initialization_timeout": _STARTUP_WATCHDOG,
                                    "request_timeout": _FINITE_WATCHDOG,
                                    "unlimited_request_timeout": _UNLIMITED_WATCHDOG} if command else {}
                        session = Session(target, command, operation=operation, **timeouts,
                                          **({"rust_native": rust_native} if target == "ctypes" else {}))
                    except Exception as error:
                        retain("errors", owner, {"target": target, "operation": operation,
                                                 "error": f"{type(error).__name__}: {error}"})
                        return

                for label, control, opts in requests:
                    if label != "exact":
                        continue
                    outcome = {"target": target, "operation": operation, "control": control["file"],
                               "check": label, "options": opts}
                    with ordinary_case(owner, outcome):
                        path = directory / control["file"]
                        data = path.read_bytes()
                        entry = {"path": str(path), **{key: control[key] for key in ("width", "height", "stride")}}
                        regions = control_regions(control) if operation == "decode_regions" else None
                        result = invoke(data, entry, regions, opts)
                        outcome["result"] = result
                        snapshots.append((result, _canonical(result)))
                        if control["symbology"] == 18:
                            check_body_result(result, control, operation, symbology_mask=mask, supplement_policy=1)
                        else:
                            check_control_result(result, control, operation)
                        require_snapshots("prior independent snapshot changed during reuse")

                for label, control, options in requests:
                    if label == "exact" or label in _PADDED_NAMES:
                        continue
                    family, check = label.split("-", 1)
                    outcome = {"target": target, "operation": operation, "control": control["file"],
                               "check": label, "options": options}
                    with ordinary_case(owner, outcome, finite=bool(options.get("budget_ms")), stage=label):
                        path = (small_directory if family == "small" else directory) / control["file"]
                        data = path.read_bytes()
                        width, height, stride = (control[k] for k in ("width", "height", "stride"))
                        if check == "padded":
                            padding = b"\xa5" * 17
                            data = padding.join(data[row * stride:row * stride + width] for row in range(height))
                            stride = width + len(padding)
                            path = output / f"{target}-{operation}-{family}-padded.gray"
                            path.write_bytes(data)
                        entry = {"path": str(path), "width": width, "height": height, "stride": stride}
                        regions = control_regions(control) if operation == "decode_regions" else None
                        if check in ("unknown-bit", "invalid-option"):
                            try:
                                invoke(data, entry, regions, options)
                            except ValueError:
                                outcome["rejected"] = True
                            else:
                                raise comparison_error("invalid selection accepted", "Invalid request",
                                                       "Rejected", "Accepted")
                        else:
                            result = invoke(data, entry, regions, options)
                            outcome["result"] = result
                            snapshots.append((result, _canonical(result)))
                            expected = _request_echo(options, mask, 32 if regions is None else len(regions))
                            if _canonical(result.get("request_options")) != _canonical(expected):
                                raise comparison_error(f"{family} response lost the submitted selection words",
                                                       "Request options", expected, result.get("request_options"))
                            if family == "small":
                                if check.endswith("-positive"):
                                    check_control_result(result, control, operation)
                                else:
                                    count = _record_count(result["barcodes"])
                                    if (count != 0 or result.get("complete") is not True
                                            or result.get("stop_reason") != "complete"):
                                        raise comparison_error(
                                            "other-family print did not give a complete no-read",
                                            "Other-family rejection",
                                            {"records": 0, "complete": True, "stop": "complete"},
                                            {"records": count, "complete": result.get("complete"),
                                             "stop": result.get("stop_reason")})
                            elif check == "deadline" and family in ("itf", "qr", "pdf417"):
                                field = "regions" if operation == "find_regions" else "barcodes"
                                if result[field] or result["execution"]["participants_used"]:
                                    raise comparison_error(
                                        f"expired {family} request entered recognition", "Expired request work",
                                        {"records": 0, "participants_used": 0},
                                        {"records": _record_count(result[field]), "participants_used": _participants(result)})
                            elif (family in ("retail", "itf", "qr", "pdf417")
                                  or family == "dotcode" and check in ("only", "all-enabled", "databar-and-dotcode", "padded")
                                  or family == "databar" and check in ("only", "all-enabled", "subtypes")):
                                check_body_result(result, control, operation, **{"symbology_mask": mask, **options})
                            elif family in ("dotcode", "databar"):
                                field = "regions" if operation == "find_regions" else "barcodes"
                                if not isinstance(result.get(field), (list, tuple)) or result[field]:
                                    raise AssertionError(f"{family} {check} request emitted unexpected {field}")
                            elif operation == "find_regions":
                                _require_body(result, control, check == "only" or control.get("body", False), family)
                            elif check == "multi":
                                _check_multi(result, control)
                            elif check == "all-enabled":
                                # Preserve the observed result; this single call is not a cohort score.
                                if result["barcodes"] or result.get("complete"):
                                    check_control_result(result, control, operation)
                            elif check == "only":
                                check_control_result(result, control, operation)
                                if family == "maxicode":
                                    from barry.geometry import polygon_iou
                                    overlap = polygon_iou(result["barcodes"][0]["corners"], control["corners"])
                                    if overlap < .80:
                                        raise comparison_error("MaxiCode body polygon IoU below .80",
                                                               "Body polygon IoU", "At least 0.80", overlap)
                            elif check == "old-subset":
                                if any(record.get("symbology") == family.upper() for record in result["barcodes"]):
                                    raise AssertionError(f"explicit old subset admitted {family}")
                            elif result.get("barcodes") != []:
                                raise AssertionError(f"negative, empty or expired {family} request emitted a barcode")
                            if check == "empty" and result.get("complete") is not True:
                                raise comparison_error("empty format selection must finish without search",
                                                       "Complete", True, result.get("complete"))
                            if check == "deadline" and result.get("stop_reason") != "deadline":
                                raise comparison_error("expired request lost its original deadline",
                                                       "Stop reason", "deadline", result.get("stop_reason"))
                        require_snapshots(f"prior independent snapshot changed during {family} reuse")
                padded_checks = [(check, control, options) for check, control, options in requests
                                 if check in _PADDED_NAMES]
                if not padded_checks:
                    return
                independent = padded_checks[0][1]
                with gate.hold():
                    try:
                        pixels = (directory / independent["file"]).read_bytes()
                        width, height = independent["width"], independent["height"]
                        stride = width + 17
                        padded = b"".join(pixels[row * width:(row + 1) * width]
                                          + (b"\xa5" * 17 if row + 1 < height else b"") for row in range(height))
                        path = output / f"{target}-{operation}-padded.gray"
                        path.write_bytes(padded)
                        padded_entry = {"path": str(path), "width": width, "height": height, "stride": stride}
                        regions = control_regions(independent) if operation == "decode_regions" else None
                    except Exception as error:
                        retain("errors", owner, {"target": target, "operation": operation,
                                                 "error": f"{type(error).__name__}: {error}"})
                        return
                for check, control, options in padded_checks:
                    outcome = {"target": target, "operation": operation, "control": control["file"],
                               "check": check, "options": options}
                    with ordinary_case(owner, outcome, finite=bool(options.get("budget_ms"))):
                        result = invoke(padded, padded_entry, regions, options)
                        outcome["result"] = result
                        snapshots.append((result, _canonical(result)))
                        if check == "padded-stride-no-final-padding":
                            check_control_result(result, independent, operation)
                        elif check == "empty-formats":
                            if result.get("barcodes") != [] or result.get("complete") is not True:
                                raise comparison_error(
                                    "explicit empty format set did not validate and return empty", "Empty format selection",
                                    {"barcode_count": 0, "complete": True},
                                    {"barcode_count": _record_count(result.get("barcodes")),
                                     "complete": result.get("complete")})
                        elif (result.get("barcodes") != [] or result.get("complete") is not False
                              or result.get("stop_reason") != "deadline"
                              or result.get("execution", {}).get("participants_used") != 0):
                            raise comparison_error(
                                "1-ms valid call did not return empty deadline without participants", "One-millisecond expiry",
                                {"barcode_count": 0, "complete": False, "stop_reason": "deadline", "participants_used": 0},
                                {"barcode_count": _record_count(result.get("barcodes")),
                                 "complete": result.get("complete"), "stop_reason": result.get("stop_reason"),
                                 "participants_used": _participants(result)})
                        require_snapshots("prior independent snapshot changed after options/reuse")
            finally:
                if session is not None:
                    with gate.hold(exclusive=browser, cleanup=True):
                        try:
                            session.close()
                            require_snapshots("independent snapshots changed after owner close")
                        except Exception as error:
                            retain("errors", owner, {"target": target, "operation": operation, "stage": "close/ownership",
                                                     "error": f"{type(error).__name__}: {error}"})

        jobs = []
        plan = []
        for target, command in ([] if special_only else deployments):
            mask = supported_mask(target)
            selected = [control for control in controls if mask & (1 << (control["symbology"] - 1))]
            has_aztec = "AZTEC" in named_types and bool(mask & 0x2000)
            has_maxicode = "MAXICODE" in named_types and bool(mask & 0x4000)
            has_databar = named_databar and bool(mask & 0x8000)
            has_dotcode = named_dotcode and bool(mask & 0x10000)
            has_retail = named_retail and bool(mask & 0x20000)
            has_itf = named_itf and bool(mask & 0x40000)
            active_families = [family for family in family_controls if mask & single_symbology_mask(family)]
            operations = (OPERATIONS
                          if has_aztec or has_maxicode or has_databar or has_dotcode or has_retail or has_itf or active_families
                          else OPERATIONS[:2])
            independent = command is not None
            resources = () if independent else (target,)
            for operation in operations:
                witnesses = []
                if small and operation == "scan":
                    witnesses.extend((check, small_controls[filename], options)
                                     for check, filename, options in _small_scan_cases())
                if has_aztec:
                    witnesses.extend(_aztec_cases(selected, aztec_negatives, operation))
                if has_maxicode:
                    witnesses.extend(_maxicode_cases(selected, maxicode_negatives, maxicode_multi, operation))
                if has_databar:
                    witnesses.extend(_databar_cases(databar_controls, operation))
                if has_dotcode:
                    witnesses.extend(_dotcode_cases(dotcode_witness, operation))
                if has_retail:
                    witnesses.extend(_retail_cases(retail_controls, operation))
                if has_itf:
                    witnesses.extend(_itf_cases(itf_witness, small=small))
                for family in active_families:
                    witnesses.extend(_family_cases(family, family_controls[family]))
                shards = ((witnesses,) if small else
                          _ordinary_shards(operation, selected, witnesses, workers, weights[target],
                                           independent=independent))
                for index, requests in enumerate(shards, 1):
                    owner = len(jobs) + 1
                    key = f"{target}/{operation}" + (f"/shard-{index}" if len(shards) > 1 else "")
                    plan.append({"target": target, "operation": operation, "participants": weights[target],
                                 "cases": [{"control": control["file"], "check": check, "options": options}
                                           for check, control, options in requests]})
                    jobs.append(Job(key, partial(run_owner, owner, target, command, operation, mask, requests),
                                    weight=weights[target], resources=resources))
        report["ordinary_plan"] = plan
        phase_owner = len(jobs) + 1
        if workers > 1:
            jobs.sort(key=lambda job: job.key.split("/")[1] != "scan")
        if jobs:
            with timing.step("ordinary execution"):
                run_jobs(jobs, workers, label="generated ordinary smoke", on_cancel=gate.cancel,
                         on_timing=lambda key, ms: timing.observe(f"ordinary owner: {key}", ms))
        else:
            run_jobs(jobs, workers, label="generated ordinary smoke", on_cancel=gate.cancel)
        # Reauthenticate before opening special owners, then again after they close.

        def authenticate_ordinary():
            if authenticate_products(proofs, output / "preparation", publication) != products:
                raise ValueError("prepared deployment or publication changed during smoke execution")
            if small:
                if hashlib.sha256((directory / itf_witness["file"]).read_bytes()).hexdigest() != itf_witness["sha256"]:
                    raise ValueError("small smoke witness input changed")
                if hashlib.sha256((small_directory / "controls.json").read_bytes()).hexdigest() != report["controls_sha256"]:
                    raise ValueError("small smoke control manifest changed")
                for control in small_controls.values():
                    if hashlib.sha256((small_directory / control["file"]).read_bytes()).hexdigest() != control["sha256"]:
                        raise ValueError("small smoke family input changed")
            elif not special_only:
                if hashlib.sha256((output / "controls/controls.json").read_bytes()).hexdigest() != report["controls_sha256"]:
                    raise ValueError("ordinary control manifest changed")
                family_members = [control for group in family_controls.values() for control in group.values()]
                for control in (*controls, *aztec_negatives, *maxicode_negatives, *maxicode_multi,
                                *databar_controls, *dotcode_controls, *retail_controls, *itf_controls, *family_members):
                    if hashlib.sha256((output / "controls" / control["file"]).read_bytes()).hexdigest() != control["sha256"]:
                        raise ValueError("ordinary control input changed")

        checkpoint()
        try:
            with timing.step("ordinary authentication"):
                authenticate_ordinary()
                if not report["errors"]:
                    from container_test_reports import validate_ordinary_coverage

                    validate_ordinary_coverage(report)
        except Exception as error:
            retain("errors", phase_owner, {"stage": "ordinary authentication",
                                            "error": f"{type(error).__name__}: {error}"})
        special_started = True
        try:
            run_named("ordinary lifecycle/identity failure" if report["errors"] else None)
        except (Exception, KeyboardInterrupt) as error:
            retain("errors", phase_owner, {"stage": "named execution/authentication",
                                            "error": f"{type(error).__name__}: {error}"})
        with timing.step("final authentication"):
            authenticate_ordinary()
        finished = True
    except (Exception, KeyboardInterrupt) as error:
        retain("errors", phase_owner, {"stage": "preparation/authentication", "error": f"{type(error).__name__}: {error}"})
        if bundle is not None and deployments and not special_started:
            try:
                run_named("ordinary preparation/lifecycle/identity failure")
            except Exception as blocked_error:
                retain("errors", phase_owner, {"stage": "blocked special authentication",
                                                "error": f"{type(blocked_error).__name__}: {blocked_error}"})
    finally:
        journal.close()
        checkpoint(final=True)
    print(report_path)
    return report["passed"]


def main():
    """Execute only explicitly selected proof targets; failed outcomes exit nonzero."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-proof", action="append", required=True, metavar="TARGET=PATH")
    parser.add_argument("--publication", type=Path, help="exact installed selection (default: dist/publication.json)")
    parser.add_argument("--output", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--symbology", nargs="+")
    selection.add_argument("--small", action="store_true", help="run a fixed integration sample across the selected targets")
    parser.add_argument("--special-only", action="store_true")
    parser.add_argument("--functional-workers", type=positive_workers, default=1, help=argparse.SUPPRESS)
    args = parser.parse_args()

    def interrupt(signum, _frame):
        raise KeyboardInterrupt(signal.Signals(signum).name)

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        passed = run_smoke(proof_assignments(args.build_proof), args.output,
                           symbologies=args.symbology, special_only=args.special_only, publication=args.publication,
                           workers=args.functional_workers, small=args.small)
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as error:
        parser.exit(2, f"generated smoke: {error}\n")
    finally:
        signal.signal(signal.SIGTERM, previous)
    report = json.loads((args.output / "results.json").read_text())
    infrastructure = bool(report["errors"] or report.get("special_cases", {}).get("errors"))
    raise SystemExit(0 if passed else 2 if infrastructure else 1)


if __name__ == "__main__":
    main()
