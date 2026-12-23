# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Prepare and authenticate maintained consumers from a public build proof.

This module is deliberately independent of photographic qualification. Sources
are keyed relative to the public project root; external installed runtime and
product files retain absolute identities. Preparation never builds, downloads
or creates a scanner. Receipts bind current installed bytes and hardware/allocation
as well as commands, so stale selections fail closed.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
_NATIVE_PLATFORM_SOURCE = ROOT / "src/python/src/barry/native.py"
# Capture before importing evaluator dependencies: fresh disk bytes must not
# authenticate an already-loaded older implementation in a long-lived process.
_EXECUTION_SOURCES = tuple(ROOT / "tools" / name for name in (
    "prepare_consumers.py", "test_support.py", "runtime_identity.py",
    "rust_build_proof.py", "consumers.py", "raw_protocol.py",
    "generated_controls.py", "generated_smoke.py", "generated_smoke_presentation.py",
    "generated_special_cases.py", "test.py",
    "functional_workers.py", "functional_test_phase.py", "container_test_reports.py",
    "functional_node_reporter.mjs",
    "isolated_worker.py", "generated_evidence.py", "independent_decoding_audit.py",
    "consumer_receipts.py", "generated_decoding_quality.py", "qualification_runtime.py",
    "current_generated_quality.py",
    "decoding_qualification.py", "rust_first_fixed_inputs.py", "rust_first_evidence_audit.py",
    "prepare_java_fixtures.py", "historical_decoding_comparison.py",
    "public_release_controls.py", "generated_performance_iteration.py",
    "generated_conformance.py", "generated_benchmark.py",
    "browser_runtime.py", "browser_process_consumer.mjs", "browser_runtime_pins.json",
    "macos_process_table.py", "native-provision.json", "native_build.py", "native_tools.py",
    "native_audit.py", "artifact_readme.py", "sdk_contract.py", "sdk_native.py", "product_versions.py"))
_IMPORT_SOURCE_IDENTITIES = {
    path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
    for path in (*_EXECUTION_SOURCES, *(ROOT / "src/python/src/barry").glob("*.py"),
                 *(ROOT / "tests/barry_testdata").glob("*.py"),
                 ROOT / "tests/fixtures.py", ROOT / "tests/linear_fixtures.py",
                 ROOT / "tests/barry_testdata/default-profile.json")}

import test_support
from rust_build_proof import authenticate_build, canonical, rust_variant_roles
from runtime_identity import java_runtime_identity

TARGETS = ("rust", "java", "wasm", "wasm-threads")


@dataclass(frozen=True)
class _Publication:
    identity: dict
    proofs: dict
    products: dict


def load_publication(path=None, *, required_products=TARGETS, verifier=None):
    """Authenticate a complete installed selection once for a preparation phase."""
    if isinstance(path, _Publication):
        if not set(required_products) <= path.proofs.keys():
            raise ValueError("authenticated publication lacks a selected deployment")
        return path
    if verifier is None:
        from test import publication_products
        verifier = publication_products

    path = ROOT / "dist/publication.json" if path is None else Path(path)
    selection = identity(path)
    proofs, products = verifier(Path(selection["path"]), required_products=required_products)
    if identity(path) != selection:
        raise ValueError("publication selection changed during authentication")
    return _Publication(selection, proofs, products)


def _consumer_platform_key():
    from barry import native
    from native_tools import DESKTOP_PLATFORMS

    if Path(native.__file__).resolve() != _NATIVE_PLATFORM_SOURCE:
        raise RuntimeError("Barry source package must be installed from this checkout")
    key = native.platform_key()
    if key not in DESKTOP_PLATFORMS:
        raise ValueError(f"unsupported desktop consumer process platform: {key}")
    return key


def select_rust_product(auth):
    """Select exactly one process ABI from a fully authenticated Rust publication."""
    if auth.get("schema_version") != 5 or auth.get("target") != "rust":
        raise ValueError("current Rust dispatch requires a schema 5 publication")
    key = _consumer_platform_key()
    if key not in auth["rust_build_info"]["targets"]:
        raise ValueError(f"selected Rust publication lacks the {key} consumer slice")
    roles = {
        role: {"path": auth["artifacts"][f"{key}/{role}"],
               "sha256": auth["artifact_inventory"][f"{key}/{name}"]["sha256"]}
        for role, name in rust_variant_roles(key).items()
    }
    return {"platform": key, "roles": {**roles, **auth["native_artifacts"][key]}}


def _authenticated_product(build_proof, target, java_launcher, publication):
    """Authenticate the complete selection before choosing any Rust process slice."""
    if target != "rust" and publication is None:
        return authenticate_build(build_proof, required_targets=(target,), java_launcher=java_launcher), {}
    proof_identity = identity(build_proof)
    selected = (publication if isinstance(publication, _Publication)
                else load_publication(publication, required_products=(target,)))
    if target not in selected.proofs or str(selected.proofs[target]) != proof_identity["path"]:
        raise ValueError(f"{target} build proof is not in the authenticated publication")
    if (identity(selected.identity["path"]) != selected.identity
            or proof_identity != selected.products[target]["proof_file"]
            or identity(build_proof) != proof_identity):
        raise ValueError("publication selection or build proof changed during authentication")
    binding = {"publication": selected.identity}
    if target == "rust":
        binding["selected_rust"] = select_rust_product(selected.products[target])
    return selected.products[target], binding


def authenticate_rust_product(build_proof, *, publication=None):
    """Authenticate the selected desktop tools and native library paths for direct clients."""
    auth, binding = _authenticated_product(build_proof, "rust", None, publication)
    artifacts = inventory(_product_paths(auth, binding))
    require_inventory(artifacts)
    _require_selected_bytes(binding, artifacts)
    return {**auth, **binding, "product_artifacts": _product_artifacts(auth, binding)}


def selected_native_library(rust_selection):
    """Reconfirm the same process ABI and exact library bytes immediately before loading."""
    if _consumer_platform_key() != rust_selection["platform"]:
        raise ValueError("prepared Rust platform changed before native launch")
    library = rust_selection["roles"]["c_shared"]
    if identity(library["path"]) != library:
        raise ValueError("selected native library changed before launch")
    return library["path"]


def _product_artifacts(auth, binding):
    """Expose selected Rust tools and canonical native roles, never producer roles."""
    if "selected_rust" not in binding:
        return auth["artifacts"]
    return {role: fact["path"] for role, fact in binding["selected_rust"]["roles"].items()}


def _require_selected_bytes(binding, artifacts):
    """Check that the measured execution paths still carry the selected digests and modes."""
    selected = binding.get("selected_rust")
    if selected is None:
        return
    from rust_build_proof import rust_variant_modes

    for fact in selected["roles"].values():
        path = Path(fact["path"])
        name = _inventory_name(path, ROOT)
        if path.resolve() != path or artifacts[name]["sha256"] != fact["sha256"]:
            raise ValueError(f"selected Rust/native artifact changed: {path}")
    rust_variant_modes(Path(selected["roles"]["rust_consumer"]["path"]).parent, selected["platform"])


def json_hash(value):
    """Hash compact finite JSON without the build/test-support final newline."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def identity(path):
    """Return the resolved absolute path and SHA256 of one readable file."""
    path = Path(path).resolve()
    return {"path": str(path), "sha256": test_support.file_hash(path)}


def read_document(path):
    """Read strict finite JSON, rejecting duplicate keys and nonfinite values."""
    return test_support.read_json(path)


def require_inventory(inventory):
    """Reject empty inventories or any explicit unreadable-member failure."""
    if not inventory or any("error" in item for item in inventory.values()):
        raise ValueError("incomplete source/artifact inventory")


def participant_request(value):
    """Validate a nonnegative signed-32-bit participant request (0 means Auto)."""
    if type(value) is not int or not 0 <= value <= 2**31 - 1:
        raise ValueError("participants must be a nonnegative signed-32-bit integer (0 Auto)")
    return value


def hardware_profile():
    """Measure OS/CPU/affinity identity without initializing a decoder."""
    return {"system": platform.system(), "machine": platform.machine(),
            "release": platform.release(), "version": platform.version(),
            "cpu_count": os.cpu_count(),
            "process_cpu_count": getattr(os, "process_cpu_count", lambda: None)(),
            "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None}


def execution_allocation(target, participants, browser_runtime=None):
    """Bind one command allocation, not a fixed count baked into its binary."""
    participants = participant_request(participants)
    hardware = hardware_profile()
    if target in ("wasm", "wasm-threads"):
        available = browser_runtime.get("hardware_concurrency") if isinstance(browser_runtime, dict) else None
    else:
        available = hardware["process_cpu_count"]
        if available is None:
            available = len(hardware["affinity"]) if hardware["affinity"] is not None else hardware["cpu_count"]
    if type(available) is not int or available < 1:
        raise ValueError("runtime did not declare available computation participants")
    capacity = 1 if target == "wasm" else available
    if participants > capacity:
        raise ValueError("participants exceed initialized target computation capacity")
    return {"requested_participants": participants, "resolved_participants": participants or min(2, capacity),
            "available_cpus": available, "hardware": hardware}


def command_paths(commands):
    """Validate maintained argv shapes and return executable/class/bridge paths."""
    paths = set()
    for target, argv in commands.items():
        if (target not in TARGETS or not isinstance(argv, list) or not argv
                or not all(isinstance(arg, str) for arg in argv)):
            raise ValueError("invalid scoped consumer argv")
        if (len(argv) < 3 or argv[-2] != "--participants"
                or not argv[-1].isascii() or not argv[-1].isdecimal()
                or str(int(argv[-1])) != argv[-1]):
            raise ValueError("consumer command requires canonical --participants N")
        participant_request(int(argv[-1]))
        argv = argv[:-2]
        executable = Path(argv[0])
        if not executable.is_absolute() or not executable.is_file():
            raise ValueError("consumer executable must be an absolute real file")
        paths.add(executable.resolve())
        if target == "java":
            from consumers import JAVA_RUNTIME_OPTIONS
            if (len(argv) != 4 + len(JAVA_RUNTIME_OPTIONS)
                    or argv[1:1 + len(JAVA_RUNTIME_OPTIONS)] != list(JAVA_RUNTIME_OPTIONS)
                    or argv[1 + len(JAVA_RUNTIME_OPTIONS)] != "-cp"):
                raise ValueError("Java native-JNI launch profile changed")
            for name in argv[argv.index("-cp") + 1].split(os.pathsep):
                path = Path(name)
                members = set(path.rglob("*.class")) if path.is_dir() else {path}
                if not members or any(not member.is_file() for member in members):
                    raise ValueError("missing Java consumer classes")
                paths.update(members)
        elif target in ("wasm", "wasm-threads"):
            from browser_runtime import browser_recipe
            observer_arguments = 2 if sys.platform == "darwin" else 0
            if (len(argv) != 10 + observer_arguments or argv[2] != "--product" or argv[4] != "--execution"
                    or argv[6] != "--engine" or argv[8] != "--browser-executable"
                    or argv[5] != ("threads" if target == "wasm-threads" else "serial")
                    or not Path(argv[3]).is_absolute() or not Path(argv[3]).is_dir()):
                raise ValueError("browser command mode/product/argument shape mismatch")
            recipe = browser_recipe(argv[7], node_launcher=argv[0])
            if argv[1] != str(recipe["bridge"]) or argv[9] != str(recipe["executable"]):
                raise ValueError("browser command is not the maintained pinned bridge/runtime")
            paths.add(recipe["bridge"])
            if observer_arguments:
                if (argv[10] != "--observer-python"
                        or argv[11] != str(Path(sys.executable).absolute())):
                    raise ValueError("browser process observer must use the selected Python interpreter")
                paths.update((Path(argv[11]).resolve(strict=True), ROOT / "tools/macos_process_table.py"))
        elif len(argv) != 1:
            raise ValueError("native consumer command argument shape mismatch")
    return paths


def _evaluation_flags(target, raw_stdin):
    if type(raw_stdin) is not bool or (raw_stdin and target != "rust"):
        raise ValueError("raw stdin is only supported for Rust evaluation")
    return ("--ready", "--raw-stdin") if raw_stdin else ("--ready",)


def _prepared_command_scope(commands, required_targets, *, raw_stdin=False):
    """Validate one schema3 deployment's base/ready argv and declared allocation.

    Base commands carry no operation/readiness/transport switch. Evaluation
    adds --ready and, only for the explicitly selected Rust variant, --raw-stdin.
    Resolve runtime paths only after the scope and participant invariants hold.
    """
    requested = tuple(required_targets)
    if len(requested) != 1 or requested[0] not in TARGETS:
        raise ValueError("authentication requires exactly one deployment target")
    target = requested[0]
    flags = _evaluation_flags(target, raw_stdin)
    if (type(commands.get("schema_version")) is not int or commands["schema_version"] != 3
            or commands.get("kind") != "rust-first-consumers"
            or commands.get("target_scope") != target):
        raise ValueError("prepared consumer target scope mismatch")
    normal = commands.get("selftest_commands")
    evaluation = commands.get("evaluation_commands")
    if (not isinstance(normal, dict) or set(normal) != {target}
            or not isinstance(normal[target], list) or not normal[target]
            or not all(isinstance(arg, str) for arg in normal[target])
            or evaluation != {target: [*normal[target], *flags]}):
        raise ValueError("incomplete readiness-enabled scoped consumer commands")
    if any(arg in ("--ready", "--raw-stdin", "--localize", "--decode-regions", "--self-test",
                   "--self-test-localization", "--self-test-decode-regions", "--self-test-small") for arg in normal[target]):
        raise ValueError("prepared command must have no operation, readiness or transport flags")
    allocation = commands.get("allocation")
    if not isinstance(allocation, dict):
        raise ValueError("missing prepared execution allocation")
    participants = participant_request(allocation.get("requested_participants"))
    if normal[target][-2:] != ["--participants", str(participants)]:
        raise ValueError("prepared command allocation differs from declared participants")
    command_paths(normal)
    return target


def _product_paths(authenticated, binding):
    """Use selected Rust members; other targets keep their exact staged inventory."""
    if "selected_rust" in binding:
        return {Path(fact["path"]) for fact in binding["selected_rust"]["roles"].values()}
    directory = Path(authenticated["build_proof"]).parent / "products"
    return {directory / name for name in authenticated["artifact_inventory"]}


def _inventory_name(path, root):
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)

def inventory(paths, root=None):
    """Measure every selected member; unreadable inputs remain explicit failures."""
    root = ROOT if root is None else Path(root)
    result = {}
    for path in sorted(set(map(Path, paths))):
        key = _inventory_name(path, root)
        try:
            result[key] = {"sha256": test_support.file_hash(path), "bytes": path.stat().st_size}
        except OSError as error:
            result[key] = {"error": f"{type(error).__name__}: {error}"}
    return result


def publish(path, value):
    """Exclusively publish JSON and byte-exact browser custody beside it."""
    path = Path(path)
    stream = path.open("x", encoding="utf-8")
    sidecar = copied = None
    try:
        with stream:
            if "browser_runtime" in value:
                from browser_runtime import RECEIPT_PATH, file_facts
                receipt = Path(RECEIPT_PATH)
                expected = value["browser_runtime"].get("provisioning_files", {}).get(str(receipt))
                if expected is None or canonical(file_facts(receipt)) != canonical(expected):
                    raise ValueError("browser receipt changed before command publication")
                directory = path.with_name(path.name + ".receipts")
                directory.mkdir()
                sidecar = directory
                destination = directory / "browser-runtime.json"
                with destination.open("xb") as retained:
                    copied = destination
                    retained.write(receipt.read_bytes())
                if (canonical(file_facts(destination)) != canonical(expected)
                        or canonical(file_facts(receipt)) != canonical(expected)):
                    raise ValueError("browser receipt changed during command publication")
            json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
    except BaseException:
        path.unlink()
        if copied is not None:
            copied.unlink()
        if sidecar is not None:
            sidecar.rmdir()
        raise


def _source_inventory(authenticated, target):
    """Measure the public compiled, execution and generated-input source closure.

    Parent evaluator/SDK modules never enter this inventory. Imported neutral
    dependencies must still match their import-time bytes before preparation
    can publish a current identity.
    """
    paths = {ROOT / name for name in authenticated["sources"]}
    paths.update(ROOT / name for name in authenticated["assets"])
    paths.update(ROOT / "tools" / path.name for path in _EXECUTION_SOURCES)
    paths.update((ROOT / "tests/fixtures.py", ROOT / "tests/linear_fixtures.py"))
    paths.update((ROOT / "src/python/src/barry").glob("*.py"))
    paths.update((ROOT / "tests/barry_testdata").glob("*.py"))
    paths.add(ROOT / "tests/barry_testdata/default-profile.json")
    if target in ("wasm", "wasm-threads"):
        paths.update(ROOT / "tools" / name for name in (
            "browser_process_consumer.mjs", "browser_runtime.py", "browser_runtime_pins.json", "native-provision.json"))
    result = inventory(paths)
    if any(name in result and result[name].get("sha256") != checksum
           for name, checksum in _IMPORT_SOURCE_IDENTITIES.items()):
        raise ValueError("source changed after public execution dependency import")
    return result


def prepare_command_document(build_proof, *, target="rust", browser_command=None,
                     java_launcher=None, browser_engine="chromium", node_launcher=None, participants=0,
                     raw_stdin=False, publication=None):
    """Return an authenticated command document without writing it.

    target selects exactly one proof deployment. participants is caller-inclusive
    (0 Auto); browser_command, when supplied, must equal the maintained argv.
    Explicit launchers select installed runtimes, never acquisition/fallbacks.
    Private evaluators may bind their additional source inventory around this
    document, but must preserve and reauthenticate this public document unchanged.
    """
    if target not in TARGETS:
        raise ValueError("unknown deployment target")
    flags = _evaluation_flags(target, raw_stdin)
    participants = participant_request(participants)
    from consumers import JAVA_RUNTIME_OPTIONS
    runtime = None
    browser_runtime = None
    if target == "java":
        launcher = java_launcher or os.environ.get("BARRY_JAVA")
        if launcher is None:
            home = os.environ.get("JAVA_HOME")
            launcher = str(Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")) if home else "java"
        runtime = java_runtime_identity(launcher, JAVA_RUNTIME_OPTIONS)
        java_launcher = runtime["executable"]
    auth, binding = _authenticated_product(build_proof, target, java_launcher, publication)
    sources = _source_inventory(auth, target)
    require_inventory(sources)
    if target == "rust":
        command = [_product_artifacts(auth, binding)["rust_consumer"]]
    elif target == "java":
        command = [java_launcher, *JAVA_RUNTIME_OPTIONS, "-cp",
                   os.pathsep.join((auth["artifacts"]["java_jar"], auth["artifacts"]["java_consumer_jar"])),
                   "de.firehead.barry.tools.consumers.BarryConsumer"]
    else:
        from browser_runtime import browser_command as maintained_command, browser_runtime_identity
        command = maintained_command(auth, engine=browser_engine, node_launcher=node_launcher)
        if browser_command is not None and list(browser_command) != [*command, "--participants", str(participants)]:
            raise ValueError("browser command is not the authenticated target product/pinned runtime allocation")
        browser_runtime = browser_runtime_identity(auth, engine=browser_engine, node_launcher=node_launcher)
    allocation = execution_allocation(target, participants, browser_runtime)
    command = [*command, "--participants", str(participants)]
    value = {"schema_version": 3, "kind": "rust-first-consumers", "target_scope": target,
             "selftest_commands": {target: command},
             "evaluation_commands": {target: [*command, *flags]},
             "build_proof": identity(build_proof), "execution_identity": auth["execution_identity"],
             "sources": sources, "assets": auth["assets"],
             "runtime": auth["runtime"],
             "allocation": allocation, **binding}
    if runtime is not None:
        value["java_runtime"] = runtime
    if browser_runtime is not None:
        value["browser_runtime"] = browser_runtime
    _prepared_command_scope(value, (target,), raw_stdin=raw_stdin)
    paths = command_paths(value["selftest_commands"]) | _product_paths(auth, binding)
    if runtime is not None:
        paths.update(Path(name) for name in runtime["files"])
    if browser_runtime is not None:
        from browser_runtime import runtime_paths
        paths.update(runtime_paths(browser_runtime))
    value["artifacts"] = inventory(paths)
    require_inventory(value["artifacts"])
    _require_selected_bytes(binding, value["artifacts"])
    if (_authenticated_product(build_proof, target, java_launcher, publication) != (auth, binding)
            or _source_inventory(auth, target) != sources):
        raise ValueError("execution sources/products changed during preparation")
    if browser_runtime is not None:
        current_browser = browser_runtime_identity(auth, engine=browser_engine, node_launcher=node_launcher)
        if canonical(current_browser) != canonical(browser_runtime):
            raise ValueError("browser runtime changed during preparation")
    if runtime is not None and canonical(java_runtime_identity(java_launcher, JAVA_RUNTIME_OPTIONS)) != canonical(runtime):
        raise ValueError("Java runtime changed during preparation")
    if canonical(execution_allocation(target, participants, browser_runtime)) != canonical(allocation):
        raise ValueError("execution hardware/allocation changed during preparation")
    return value


def authenticate_preparation(commands, build_proof, *, required_targets=("rust",), raw_stdin=False,
                             publication=None):
    """Reauthenticate a command document and return its current product identity.

    required_targets contains exactly one deployment key. No command is launched
    until proof, sources, artifacts, installed runtime and allocation agree.
    The returned mapping includes commands/proof but no command-file pointer.
    """
    target = _prepared_command_scope(commands, required_targets, raw_stdin=raw_stdin)
    runtime = commands.get("java_runtime")
    launcher = None
    if target == "java":
        from consumers import JAVA_RUNTIME_OPTIONS
        if not runtime or canonical(java_runtime_identity(runtime["executable"], JAVA_RUNTIME_OPTIONS)) != canonical(runtime):
            raise ValueError("prepared Java runtime changed")
        launcher = runtime["executable"]
    elif runtime is not None:
        raise ValueError("unrelated Java runtime in non-Java preparation")
    selected_publication = commands.get("publication")
    if selected_publication is not None:
        if not isinstance(selected_publication, dict) or not isinstance(selected_publication.get("path"), str):
            raise ValueError("invalid prepared publication identity")
        if publication is None:
            publication = selected_publication["path"]
    elif target == "rust" or publication is not None:
        raise ValueError("prepared deployment has no current publication identity")
    auth, binding = _authenticated_product(build_proof, target, launcher, publication)
    if any(commands.get(name) != binding.get(name) for name in ("publication", "selected_rust")):
        raise ValueError("prepared publication or consuming Rust platform/artifact changed")
    product_artifacts = _product_artifacts(auth, binding)
    normal = commands["selftest_commands"][target]
    participants = commands["allocation"]["requested_participants"]
    allocation_args = ["--participants", str(participants)]
    if target == "rust" and normal != [product_artifacts["rust_consumer"], *allocation_args]:
        raise ValueError("Rust consumer is not the authenticated target product")
    if target == "java":
        from consumers import JAVA_RUNTIME_OPTIONS
        expected = [launcher, *JAVA_RUNTIME_OPTIONS, "-cp",
                    os.pathsep.join((auth["artifacts"]["java_jar"], auth["artifacts"]["java_consumer_jar"])),
                    "de.firehead.barry.tools.consumers.BarryConsumer", *allocation_args]
        if normal != expected:
            raise ValueError("Java command is not the authenticated target product")
    browser_runtime = commands.get("browser_runtime")
    if target in ("wasm", "wasm-threads"):
        from browser_runtime import browser_command, browser_runtime_identity
        if not isinstance(browser_runtime, dict):
            raise ValueError("missing prepared browser runtime")
        engine = browser_runtime.get("engine")
        expected_command = [*browser_command(auth, engine=engine, node_launcher=normal[0]), *allocation_args]
        if normal != expected_command:
            raise ValueError("browser command is not the authenticated target product/pinned runtime")
        current = browser_runtime_identity(auth, engine=engine, node_launcher=normal[0])
        if canonical(current) != canonical(browser_runtime):
            raise ValueError("prepared browser runtime changed")
    elif browser_runtime is not None:
        raise ValueError("unrelated browser runtime in non-browser preparation")
    allocation = execution_allocation(target, participants, browser_runtime)
    if (canonical(commands.get("allocation")) != canonical(allocation)
            or canonical(commands.get("runtime")) != canonical(auth["runtime"])):
        raise ValueError("prepared runtime/hardware/allocation continuity failure")
    sources = _source_inventory(auth, target)
    paths = command_paths(commands["selftest_commands"]) | _product_paths(auth, binding)
    if runtime:
        paths.update(Path(name) for name in runtime["files"])
    if browser_runtime is not None:
        from browser_runtime import runtime_paths
        paths.update(runtime_paths(browser_runtime))
    artifacts = inventory(paths)
    require_inventory(sources)
    require_inventory(artifacts)
    _require_selected_bytes(binding, artifacts)
    if (commands["build_proof"] != identity(build_proof)
            or commands.get("execution_identity") != auth["execution_identity"]
            or canonical(commands.get("assets")) != canonical(auth["assets"])
            or canonical(commands.get("sources")) != canonical(sources)
            or canonical(commands.get("artifacts")) != canonical(artifacts)):
        raise ValueError("prepared execution/source/artifact continuity failure")
    result = {**auth, "build_proof": identity(build_proof), "commands": commands,
              "proof": read_document(build_proof),
              "sources": sources, "assets": auth["assets"],
              "artifacts": artifacts, "product_artifacts": product_artifacts, **binding,
              "allocation": allocation}
    if browser_runtime is not None:
        result["runtime"] = {**auth["runtime"], "browser": browser_runtime}
    return result


def prepare_commands(build_proof, output, *, target="rust", browser_command=None,
                     java_launcher=None, browser_engine="chromium", node_launcher=None, participants=0,
                     raw_stdin=False, publication=None):
    """Prepare one exact deployment into a fresh JSON file and return its document.

    output must not exist. No compilation, installation or scanner initialization
    occurs; missing products or runtime identities fail before publication.
    """
    output = Path(output)
    if output.exists():
        raise ValueError("consumer output must be fresh")
    value = prepare_command_document(build_proof, target=target,
        browser_command=browser_command, java_launcher=java_launcher,
        browser_engine=browser_engine, node_launcher=node_launcher, participants=participants, raw_stdin=raw_stdin,
        publication=publication)
    output.parent.mkdir(parents=True, exist_ok=True)
    publish(output, value)
    return value


def authenticate_inputs(consumer_commands, build_proof, *, required_targets=("rust",), raw_stdin=False,
                        publication=None):
    """Authenticate an exact prepared file/proof pair; never search for releases."""
    before = identity(consumer_commands)
    result = authenticate_preparation(read_document(consumer_commands), build_proof,
                                      required_targets=required_targets, raw_stdin=raw_stdin, publication=publication)
    if identity(consumer_commands) != before:
        raise ValueError("prepared command file changed during authentication")
    return {**result, "consumer_commands": before}


def main(argv=None):
    """Run explicit proof-to-command preparation; return 2 on invalid inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--target", choices=TARGETS, default="rust")
    prepare.add_argument("--build-proof", type=Path, required=True)
    prepare.add_argument("--publication", type=Path, help="exact installed selection (Rust defaults to dist/publication.json)")
    prepare.add_argument("--output", type=Path, required=True)
    prepare.add_argument("--participants", type=int, default=0,
                         help="caller-inclusive allocation; 0 Auto, positive no greater than available CPUs")
    prepare.add_argument("--java-launcher")
    prepare.add_argument("--browser-engine", choices=("chromium", "firefox", "webkit"), default="chromium",
                         help="select the explicitly authenticated browser engine")
    prepare.add_argument("--node-launcher", help="must agree with PATH or BARRY_NODE selection of stable Node20+; browser use requires its exact provisioned closure")
    prepare.add_argument("--browser-command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        prepare_commands(args.build_proof, args.output, target=args.target,
                         browser_command=args.browser_command, java_launcher=args.java_launcher,
                         browser_engine=args.browser_engine, node_launcher=args.node_launcher,
                         participants=args.participants, publication=args.publication)
        return 0
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
