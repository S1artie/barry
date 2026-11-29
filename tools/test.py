# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Run explicit public regression lanes without building or installing products.

The all lane is unit + generated + integration, never developer, quality or
historical qualification. Product selection comes only from Build.publish's exact current
publication document. There is no newest-release, parent-workspace or installed
editable-package fallback. Cargo's explicitly requested test command is the sole
compilation performed by this runner; product libraries are never rebuilt.
"""
from __future__ import annotations

import argparse
import codecs
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
from datetime import datetime, timezone
import uuid

from raw_protocol import SYMBOLOGY_NAMES

FOCUSED_UNSET = ("BARRY_TEST_BACKEND", "BARRY_NATIVE_LIB", "BARRY_NATIVE_LIBRARY", "BARRY_BUILD_PROOF",
                 "BARRY_RUST_CONSUMER_COMMANDS")

ROOT = Path(__file__).resolve().parents[1]

_UNITTEST_SUITES = ("unit", "generated", "integration", "developer")
FUNCTIONAL_PHASES = {
    "rust": ("rust",),
    "unit": ("python", "node"),
    "generated": ("python",),
    "integration": ("rust", "python", "smoke"),
    "developer": ("developer",),
    "all": ("rust", "python", "node", "smoke"),
}
SMALL_SUITES = {"integration-small": "integration", "all-small": "all"}
FUNCTIONAL_PHASES.update({small: FUNCTIONAL_PHASES[full] for small, full in SMALL_SUITES.items()})
ALL_ENABLED_SUFFIX = "-allEnabled"
QUALITY_SLUGS = {name.lower().replace("_", ""): name for name in SYMBOLOGY_NAMES}
QUALITY_SUITES = {
    selector + suffix: (kind, bool(suffix))
    for suffix in ("", ALL_ENABLED_SUFFIX)
    for selector, kind in [
        ("quality", None),
        *((f"quality-{slug}", kind) for slug, kind in QUALITY_SLUGS.items()),
    ]
}
REQUIRED_PRODUCTS = ("rust", "java", "wasm", "wasm-threads")
_RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}")


def add_suite_argument(parser, *, required):
    parser.add_argument("--suite", metavar="SUITE", choices=(*FUNCTIONAL_PHASES, *QUALITY_SUITES),
                        nargs="+", action="extend", required=required,
                        help="select one functional suite (all excludes developer and quality), or combine "
                             "quality selectors with spaces or repeated --suite; use -allEnabled on every "
                             "quality selector to search all formats on the selected cohorts")


def resolve_suite(selectors):
    """Return (suite, ordered quality cohorts, all-enabled); retain argv separately."""
    if not selectors:
        return None, (), False
    for name in selectors:
        if not isinstance(name, str) or name not in FUNCTIONAL_PHASES and name not in QUALITY_SUITES:
            raise ValueError(f"unknown suite selector: {name!r}")
    if all(name in QUALITY_SUITES for name in selectors):
        selections = [QUALITY_SUITES[name] for name in selectors]
        all_enabled = selections[0][1]
        if any(mode != all_enabled for _, mode in selections):
            raise ValueError("cannot mix single-format and -allEnabled quality suites")
        selected = {kind for kind, _ in selections}
        cohorts = (SYMBOLOGY_NAMES if None in selected
                   else tuple(kind for kind in SYMBOLOGY_NAMES if kind in selected))
        return "quality", cohorts, all_enabled
    if len(selectors) != 1:
        raise ValueError("a functional suite cannot be combined with another suite")
    return selectors[0], (), False


def decode_suites_json(value):
    selectors = json.loads(value)
    if type(selectors) is not list or any(type(name) is not str for name in selectors):
        raise ValueError("test suites JSON must be an array of selector strings")
    resolve_suite(selectors)
    return tuple(selectors)


def new_run_id():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]


def validate_run_id(run_id):
    if type(run_id) is not str or _RUN_ID.fullmatch(run_id) is None:
        raise ValueError("test run ID must be a UTC stamp followed by 12 lowercase hex digits")
    datetime.strptime(run_id[:16], "%Y%m%dT%H%M%SZ")
    return run_id


def create_test_run(directory, run_id=None):
    from generated_evidence import safe_directory

    return safe_directory(directory / (new_run_id() if run_id is None else validate_run_id(run_id)))


def suite_inventory(root=None):
    """Read the dependency-classified inventory and reject ambiguous lane ownership.

    IDs may name modules, classes or methods for mixed-dependency modules. Their
    public file must exist; inventory errors fail before unittest import/execution.
    The separation owner maintains this single inventory, not a second list here.
    """
    from test_support import read_json
    root = ROOT if root is None else root
    value = read_json(root / "tests/suite-inventory.json")
    if (not isinstance(value, dict) or value.get("schema_version") != 1
            or set(value.get("suites", {})) != set(_UNITTEST_SUITES)):
        raise ValueError("tests/suite-inventory.json has an invalid suite contract")
    node = value.get("node")
    if not isinstance(node, list) or not node:
        raise ValueError("suite inventory has no Node unit test files")
    for entry in node:
        if (not isinstance(entry, str) or Path(entry).parent != Path("tests")
                or not entry.endswith(".test.mjs") or not (root / entry).is_file()):
            raise ValueError(f"invalid Node unit test file: {entry!r}")
    if len(set(node)) != len(node):
        raise ValueError("duplicate Node unit test file")
    seen = set()
    for name in _UNITTEST_SUITES:
        entries = value["suites"][name]
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"suite inventory has no explicit IDs for {name}")
        for entry in entries:
            if (not isinstance(entry, str) or not entry.startswith("test_")
                    or any(not part.isidentifier() for part in entry.split("."))
                    or entry in seen or not (root / "tests" / (entry.split(".")[0] + ".py")).is_file()):
                raise ValueError(f"invalid or duplicate public unittest ID: {entry!r}")
            if any(entry.startswith(prior + ".") or prior.startswith(entry + ".") for prior in seen):
                raise ValueError(f"overlapping suite IDs: {entry}")
            seen.add(entry)
    return value


def _member(root, relative):
    """Resolve a project-relative publication member without path/symlink escapes."""
    from rust_build_proof import confined_posix

    if not confined_posix(relative):
        raise ValueError("publication member is not a canonical project-relative path")
    path = root / relative
    if path.resolve().parts != path.parts:
        raise ValueError("publication member has a symlinked or unconfined path")
    return path


def publication_products(path, *, required_products=REQUIRED_PRODUCTS, selection_root=None, workers=1):
    """Authenticate the exact selected proofs and published copies, never leftovers.

    Producer paths are provenance only: portable proof authentication checks the
    current source/config/assets/products without demanding a foreign compiler.
    selection_root may address an uninstalled tree without changing the source checkout.
    Native release receipts are also authenticated when present. These unsigned
    consistency records are not trusted-publisher signatures.
    """
    from build_feedback import product_checks
    import rust_build_proof as proof
    from artifact_readme import render_overview
    from product_versions import verify_product
    from release_version import validate_version
    from test_support import file_hash, read_json
    root = ROOT if selection_root is None else Path(selection_root).resolve()
    selected = read_json(path)
    if (not isinstance(selected, dict) or type(selected.get("schema_version")) is not int
            or selected["schema_version"] != 3
            or set(selected) != {"schema_version", "library_version", "target_scope", "products", "proofs"}):
        raise ValueError("--publication must be a schema 3 Build.publish selection")
    version = validate_version(selected["library_version"], f"{path}: library_version")
    scope = selected["target_scope"]
    allowed = {"rust", "native", "java", "android", "wasm", "flutter", "python", "desktop", "java-gui", "ios"}
    if (not isinstance(scope, list) or not scope or any(not isinstance(key, str) or key not in allowed for key in scope)
            or len(set(scope)) != len(scope)):
        raise ValueError("publication target_scope is empty, duplicate or unknown")
    paths = selected["proofs"]
    if (not isinstance(paths, list) or not paths or any(not isinstance(relative, str) for relative in paths)
            or len(set(paths)) != len(paths)):
        raise ValueError("publication requires unique explicit proofs")
    authenticated, proofs, documents, wasm_modes = {}, {}, {}, {}
    expected_copies = {}
    members = [_member(root, relative) for relative in paths]
    generation = proof.selected_generation(members, root)
    targets = {("native" if member.name == "native-manifest.json" else member.parent.name): member for member in members}
    if (len(targets) != len(members) or set(targets) - ({"native"} | set(proof.TARGETS))
            or "native" in targets and targets["native"].name != "native-manifest.json"):
        raise ValueError("duplicate or unknown product proof in publication")

    def authenticate(item):
        target, member = item
        if target == "native":
            from native_build import authenticate_release

            manifest = read_json(member)
            if not isinstance(manifest, dict) or not isinstance(manifest.get("target_scope"), list):
                raise ValueError("invalid native release scope in publication")
            document = authenticate_release(member.parent, required=tuple(manifest["target_scope"]), expected_version=version)
            return target, document, None, member.parent
        proof_file = {"path": str(member), "sha256": file_hash(member)}
        document = proof.authenticate_build(member, required_targets=(target,), expected_version=version)
        return target, document, proof_file, member.parent / "products"

    for target, document, proof_file, directory in product_checks(
            authenticate, ((target, (target, member)) for target, member in targets.items()),
            workers=workers, label="Verifying release proof"):
        documents[target] = document
        if target == "native":
            expected_copies["dist/native"] = directory
            continue
        authenticated[target] = {**document, "proof_file": proof_file}
        proofs[target] = Path(proof_file["path"])
        if target.startswith("wasm"):
            wasm_modes[target] = directory
        if target != "wasm-threads":
            expected_copies[f"dist/{target}"] = proof.projected_products(directory, target)
    if wasm_modes:
        proof.verify_wasm_projection(wasm_modes, documents)
    proof.verify_rust_projection(documents, expected_copies.get("dist/native"), standalone=scope == ["rust"])
    proof.verify_flutter_projection(documents, expected_copies.get("dist/native"))
    proof.verify_python_projection(documents, expected_copies.get("dist/native"))
    overview = generation / "README.md"
    if overview.is_symlink() or overview.read_bytes() != render_overview(documents).encode("utf-8"):
        raise ValueError("release overview differs from selected product facts")
    expected_copies["dist/README.md"] = overview
    license_copy = generation / "LICENSE"
    checkout_license = ROOT / "LICENSE"
    if (license_copy.is_symlink() or not license_copy.is_file()
            or checkout_license.is_symlink() or not checkout_license.is_file()
            or license_copy.read_bytes() != checkout_license.read_bytes()):
        raise ValueError("release LICENSE differs from the regular checkout grant")
    expected_copies["dist/LICENSE"] = license_copy
    expected = set(scope) - {"native", "ios"}
    if "wasm" in expected:
        expected.add("wasm-threads")
    native_expected = bool({"native", "rust", "ios", "java", "java-gui", "android", "desktop", "python"} & set(scope))
    if set(proofs) != expected or ("native" in documents) != native_expected:
        raise ValueError("publication scope differs from exact proof/native receipt inventory")
    missing = set(required_products) - set(proofs)
    if missing:
        if required_products == ("rust",):
            raise ValueError("selected publication lacks the Rust product; explicitly build tools/build.py --target rust")
        if required_products == ("python",):
            raise ValueError("selected publication lacks the Python product; explicitly build tools/build.py --target python")
        raise ValueError("selected publication lacks integration products: " + ", ".join(sorted(missing))
                         + ". Explicitly build the full public release with tools/build.py --target all first.")
    products = selected["products"]
    if not isinstance(products, list) or not products:
        raise ValueError("publication has no exact product-copy inventory")
    copies = {}
    for product in products:
        if (not isinstance(product, dict)
                or set(product) != {"canonical", "source", "prior_product", "files"}
                or product["canonical"] in copies):
            raise ValueError("invalid/duplicate publication copy entry")
        destination, source = _member(root, product["canonical"]), _member(root, product["source"])
        expected_source = expected_copies.get(product["canonical"])
        if expected_source is None or product["source"] != expected_source.relative_to(root).as_posix():
            raise ValueError("publication copy source does not match the selected proof closure")
        if destination.parent != root / "dist" or destination.is_symlink():
            raise ValueError("publication copy is not a direct non-symlink dist product")
        copies[product["canonical"]] = destination, source, product["files"]
    if copies.keys() != expected_copies.keys():
        raise ValueError("publication is missing or adds product copies relative to the selected proof closure")

    def verify_copy(item):
        destination, source, expected_files = item
        if (proof.published_inventory(source, destination.name) != expected_files
                or proof.published_inventory(destination, destination.name) != expected_files):
            raise ValueError(f"selected publication copy changed: dist/{destination.name}")
        target = destination.name
        if target == "rust":
            for key in authenticated["rust"]["rust_build_info"]["targets"]:
                proof.rust_variant_modes(destination / key, key)
        if target in authenticated:
            # Rebase roles for the standalone distribution's projected layout.
            roles = {role: Path(path).relative_to(source).as_posix()
                     for role, path in authenticated[target]["artifacts"].items()}
            verify_product(target, destination, roles, version)

    product_checks(verify_copy, copies.items(), workers=workers, label="Verifying published copy")
    for target, member in proofs.items():
        if file_hash(member) != authenticated[target]["proof_file"]["sha256"]:
            raise ValueError("selected build proof changed during authentication")
    if "rust" in authenticated:
        native = root / "dist/native"
        native_files = copies["dist/native"][2]
        authenticated["rust"] = {
            **authenticated["rust"],
            "native_artifacts": {
                key: {
                    role: {"path": str(native / relative), "sha256": native_files[relative]["sha256"]}
                    for role, relative in (
                        ("c_shared", documents["native"]["artifacts"][key]["path"]),
                        ("c_static", f"{key}/{'barry-static.lib' if key.startswith('windows-') else 'libbarry.a'}"),
                    )
                }
                for key in authenticated["rust"]["rust_build_info"]["targets"]
            },
        }
    return proofs, authenticated


def _python_prerequisites(suite):
    """Fail with the exact extras rather than silently skipping required lanes."""
    spec = importlib.util.find_spec("barry")
    if (spec is None or spec.origin is None
            or Path(spec.origin).resolve() != ROOT / "src/python/src/barry/__init__.py"):
        raise RuntimeError("Barry source package is not installed from this checkout; run "
                           ".venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .")
    required = ("PIL", "numpy")
    if suite in ("unit", "all"):
        required += ("PySide6",)
    if suite == "developer":
        required += ("torch", "zint", "zxingcpp")
    if sys.platform == "darwin" and suite in ("unit", "integration", "all"):
        required += ("psutil",)
    missing = [name for name in required if importlib.util.find_spec(name) is None]
    if missing:
        extras = ".[dev,ml]" if suite == "developer" else ".[dev]"
        if suite in ("unit", "all"):
            extras += " plus ./apps/barry-python-gui"
        raise RuntimeError("Missing Python test prerequisites: " + ", ".join(missing)
                           + f". Explicitly install {extras} into this interpreter ({sys.executable})"
                           + (" and the optional independent-reader package zxing-cpp" if suite == "developer" else "")
                           + "; the runner never installs packages.")


def _environment(suite):
    """Bind imports only to this public checkout and its explicitly selected tools."""
    env = os.environ.copy()
    # Do not inherit an outer test-support directory or unrelated editable source.
    paths = ["tools", "tests"]
    if suite in ("unit", "all"):
        paths.append("apps/barry-python-gui/src")
    if suite == "developer":
        paths.append("tools/developer")
    env["PYTHONPATH"] = os.pathsep.join(str(ROOT / directory) for directory in paths)
    env["PYTHONNOUSERSITE"] = "1"
    env["BARRY_PUBLIC_TEST_SUITE"] = suite
    # The Rust phase selects its own bounded libtest thread count per shard.
    # Child commands which launch their own libtest keep the isolated default.
    env["RUST_TEST_THREADS"] = "1"
    for key in FOCUSED_UNSET:
        env.pop(key, None)
    return env


def _run_scheduled(argv, env):
    """Forward cancellation to one phase and wait for its owner cleanup."""
    if os.name != "posix":
        return subprocess.run(argv, cwd=ROOT, env=env, check=False).returncode, None
    interrupted = None
    with subprocess.Popen(argv, cwd=ROOT, env=env, start_new_session=True) as process:
        def interrupt(signum, _frame):
            nonlocal interrupted
            if interrupted is None:
                interrupted = signal.Signals(signum).name
                process.send_signal(signal.SIGINT)

        previous = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            return process.wait(), interrupted
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def _run_developer(argv, env):
    """Stream combined output while retaining only a bounded diagnostic."""
    limit = 4096
    marker = "\n… output truncated …\n"
    payload = limit - len(marker.encode())
    head_size = payload // 2
    tail_size = payload - head_size
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    head = bytearray()
    tail = bytearray()
    total = 0
    with subprocess.Popen(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as process:
        while chunk := process.stdout.read1(limit):
            print(decoder.decode(chunk), end="", flush=True)
            total += len(chunk)
            remaining = max(0, head_size - len(head))
            head.extend(chunk[:remaining])
            tail.extend(chunk[remaining:])
            del tail[:-limit]
        print(decoder.decode(b"", final=True), end="", flush=True)
        code = process.wait()
    if not code:
        return code, None
    if total > limit:
        return code, head.decode(errors="replace") + marker + tail[-tail_size:].decode(errors="replace")
    return code, (head + tail).decode(errors="replace")


def _publish_report(run, report, exit_code, args, *, error=None, focused=None, timing=None):
    """Derive and publish the optional view after the evidence is finalized."""
    verdict = ("PASSED", "FAILED", "ERROR / INCOMPLETE")[exit_code]
    try:
        from test_report import write_report
        from test_report_commands import FocusedCommands, standalone_rerun_argv
        from test_support import TEST_RESULTS_HTML

        destination = run / TEST_RESULTS_HTML

        write_report(destination, run=run, report=report, exit_code=exit_code,
                     selectors=args.suite, host=f"Standalone · {platform.system()} {platform.machine()}",
                     engine=None, serial=False, rerun_argv=standalone_rerun_argv(args, python=sys.executable),
                     elapsed_ms=timing["elapsed_ms"] if timing is not None else None, error=error,
                     timing=timing if report is None else None,
                     focused=FocusedCommands(**focused) if focused is not None else None)
    except Exception as problem:
        # A presentation failure cannot replace the authoritative test exit.
        print(f"HTML report unavailable: {problem} | Evidence: {run}", file=sys.stderr, flush=True)
        # Keep the actual verdict visible even when no HTML path can be advertised.
        print(f"Tests: {verdict} (exit {exit_code}) | Evidence: {run}", flush=True)
    else:
        print(f"Tests: {verdict} (exit {exit_code}) | HTML: {destination}", flush=True)


def main():
    """Preflight the complete selected closure, then run applicable phases in order."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=("Functional suites: " + ", ".join(FUNCTIONAL_PHASES)
                + ". Quality suites: quality or quality-<slug>, optionally suffixed -allEnabled. Slugs: "
                + ", ".join(QUALITY_SLUGS) + "."))
    add_suite_argument(parser, required=True)
    parser.add_argument("--run-id", type=validate_run_id, help=argparse.SUPPRESS)
    parser.add_argument("--publication", type=Path, default=ROOT / "dist/publication.json")
    parser.add_argument("--persistent-test-data", action="store_true",
                        help="quality only: prepare, authenticate and retain generated files instead of streaming")
    parser.add_argument("--cache-root", type=Path,
                        help="with --persistent-test-data: generated cache (default: build/testdata)")
    parser.add_argument("--frozen-nonretail", type=Path, metavar="RESULTS_JSON",
                        help="with --persistent-test-data: reuse authenticated producer14 manifests for unchanged nonretail "
                             "cohorts; mixed QR/PDF417 and retail/ITF use current inputs")
    parser.add_argument("--jobs", type=int,
                        help="quality only: outstanding decodes (default: half the available physical cores,"
                             " counting only the fastest tier on macOS; minimum one)")
    args = parser.parse_args()
    try:
        suite, selected_types, all_enabled = resolve_suite(args.suite)
    except ValueError as error:
        parser.error(str(error))
    if suite == "quality":
        if args.jobs is not None and args.jobs < 1:
            parser.error("--jobs must be at least 1")
        if not args.persistent_test_data and (args.cache_root is not None or args.frozen_nonretail is not None):
            parser.error("--cache-root and --frozen-nonretail require --persistent-test-data")
        sys.path[:0] = [str(ROOT / name) for name in ("tools", "tests")]
        from current_generated_quality import run_quality

        def final_report(run, report, exit_code):
            _publish_report(run, report, exit_code, args)

        return run_quality(args.publication, args.cache_root, args.jobs,
                           selected_types=selected_types, all_enabled=all_enabled,
                           frozen_nonretail=args.frozen_nonretail,
                           persistent_test_data=args.persistent_test_data,
                           python_preflight=_python_prerequisites,
                           authenticate_publication=publication_products,
                           run_id=args.run_id,
                           final_report=final_report if args.run_id is None else None)
    if (args.jobs is not None or args.cache_root is not None or args.frozen_nonretail is not None
            or args.persistent_test_data):
        parser.error("--jobs, --cache-root, --frozen-nonretail and --persistent-test-data are only valid with quality suites")
    phases = FUNCTIONAL_PHASES[suite]
    base_suite = SMALL_SUITES.get(suite, suite)
    rust_only = suite == "rust"
    integration = "smoke" in phases
    run = evidence = None
    from generated_evidence import Timing, atomic_json

    timing = Timing()
    inventory = env = node = cargo = budget = None
    selection_hash = None
    inputs_authenticated = False
    exit_code = 2
    failure = None
    try:
        run = create_test_run(ROOT / "build/test-runs", args.run_id)
        with timing.step("Preflight"):
            if rust_only:
                inventory = {}
            else:
                inventory = suite_inventory()
                _python_prerequisites(base_suite)
            env = _environment(base_suite)
            sys.path[:0] = env["PYTHONPATH"].split(os.pathsep)
            if base_suite == "generated" or integration:
                from generated_controls import generated_preflight
                generated_preflight()
            if "node" in phases or integration:
                from browser_runtime import resolve_node
                node = resolve_node()
                # unittest's neutral Node containment case resolves through PATH too.
                env["PATH"] = str(node.parent) + os.pathsep + env.get("PATH", "")
                env["BARRY_PYTHON"] = str(Path(sys.executable).absolute())
            proofs = {}
            if integration:
                from prepare_consumers import load_publication
                selection = load_publication(args.publication.resolve(), verifier=publication_products)
                selection_hash = selection.identity["sha256"]
                proofs = selection.proofs
            if "rust" in phases:
                import rust_build_proof as proof
                toolchain = proof.toolchain_dir(proof.STABLE)
                cargo = toolchain / "bin/cargo"
                rustc = toolchain / "bin/rustc"
                if not cargo.is_file() or not rustc.is_file():
                    raise RuntimeError("Install the pinned Rust 1.99.1 toolchain explicitly with tools/provision_native.py --scope rust first")
                env.update(CARGO_HOME=str(proof.cargo_home()), RUSTUP_HOME=str(proof.rustup_home()),
                           RUSTC=str(rustc), RUSTDOC=str(toolchain / "bin/rustdoc"))
                env["PATH"] = str(toolchain / "bin") + os.pathsep + env.get("PATH", "")
            if integration:
                env.update(BARRY_TEST_BACKEND="rust", BARRY_BUILD_PROOF=str(proofs["rust"]))
                for target, path in proofs.items():
                    env[f"BARRY_{target.upper().replace('-', '_')}_BUILD_PROOF"] = str(path)
            scheduled = suite != "developer"
            if rust_only:
                # Preserve the snapshot's unfiltered, single-threaded libtest run.
                workers = 1
            elif scheduled:
                from functional_workers import resolve_workers
                budget = resolve_workers()
                workers = budget["workers"]
                print("Functional worker budget:", json.dumps(budget, sort_keys=True), flush=True)
        evidence = {"schema_version": 2 if scheduled else 1, "suite": suite,
                    "publication": str(args.publication.resolve()) if integration else None,
                    "publication_sha256": selection_hash, "commands": [], "qualification": False}
        if scheduled:
            evidence["workers"] = workers
        if integration:
            with timing.step("Integration preparation"):
                from generated_smoke import prepare_products
                prepared = prepare_products({target: proofs[target] for target in REQUIRED_PRODUCTS},
                                            run / "preparation", publication=selection)
                library = prepared["rust"]["product_artifacts"]["c_shared"]
                env.update(BARRY_NATIVE_LIB=library, BARRY_NATIVE_LIBRARY=library)
                for target in REQUIRED_PRODUCTS:
                    env[f"BARRY_{target.upper().replace('-', '_')}_CONSUMER_COMMANDS"] = str(run / "preparation" / f"{target}-commands.json")
        commands = []
        if scheduled:
            def driver(phase, *tool):
                detail = run / f"{phase}-phase.json"
                argv = [sys.executable, str(ROOT / "tools/functional_test_phase.py"),
                        "--phase", phase, "--suite", suite, "--functional-workers", str(workers),
                        "--report", str(detail), *tool]
                commands.append((phase, argv, detail))

            if "rust" in phases:
                driver("rust", "--cargo", str(cargo))
            if "python" in phases:
                driver("python")
            if "node" in phases:
                driver("node", "--node", str(node))
            if integration:
                smoke = [sys.executable, str(ROOT / "tools/generated_smoke.py"), "--output", str(run / "generated-smoke"),
                         "--publication", str(args.publication.resolve()),
                         "--functional-workers", str(budget["smoke_workers"])]
                if suite in SMALL_SUITES:
                    smoke.append("--small")
                for target in REQUIRED_PRODUCTS:
                    smoke.extend(("--build-proof", f"{target}={proofs[target]}"))
                commands.append(("smoke", smoke, None))
        else:
            commands.append(("developer", [sys.executable, "-u", "-m", "unittest", "-v",
                                           *inventory["suites"][suite]], None))
        command_error = None
        for phase, command, detail in commands:
            excerpt = None
            print("Running:", json.dumps(command), flush=True)
            with timing.step(f"{phase.capitalize()} subprocess"):
                if scheduled:
                    code, interrupted = _run_scheduled(command, env)
                else:
                    code, excerpt = _run_developer(command, env)
                    interrupted = None
            row = {"argv": command, "returncode": code, "elapsed_ms": timing.steps[-1]["elapsed_ms"]}
            if excerpt:
                row["excerpt"] = excerpt
            evidence["commands"].append(row)
            if scheduled:
                row["phase"] = phase
                print(f"Functional phase {phase}: exit={code} wall_ms={row['elapsed_ms']:.1f}",
                      flush=True)
                if detail is not None:
                    try:
                        from container_test_reports import validate_phase_detail
                        from test_support import read_json
                        phase_report = read_json(detail)
                        validate_phase_detail(phase_report, phase, suite, workers, code)
                        row["detail"] = phase_report
                    except (OSError, ValueError, RuntimeError) as error:
                        row["detail_error"] = str(error)
                        command_error = f"{phase} phase evidence: {error}"
                if interrupted is not None:
                    row["error"] = f"{phase} received {interrupted} before shutdown"
                    command_error = command_error or row["error"]
                if code not in (0, 1):
                    command_error = command_error or f"{phase} ended without an ordinary verdict (exit {code})"
            elif code < 0:
                command_error = row["error"] = f"test command ended without an ordinary verdict (exit {code})"
            if command_error is not None:
                evidence["command_error"] = command_error
            atomic_json(run / "results.json", evidence)
            if command_error is not None:
                break
        if integration:
            with timing.step("Final publication and input authentication"):
                # Authenticates selected copies again; execution must not race a new
                # publication or a mutable source/product/runtime replacement.
                from prepare_consumers import authenticate_inputs
                current_selection = load_publication(args.publication.resolve(), verifier=publication_products)
                if current_selection.identity != selection.identity:
                    raise ValueError("publication selection changed during test execution")
                for target in REQUIRED_PRODUCTS:
                    authenticate_inputs(run / "preparation" / f"{target}-commands.json", proofs[target],
                                        required_targets=(target,), publication=current_selection)
                inputs_authenticated = True
        if command_error is not None:
            raise RuntimeError(command_error)
        evidence.update(passed=all(row["returncode"] == 0 for row in evidence["commands"]),
                        timing=timing.snapshot())
        atomic_json(run / "results.json", evidence)
        print(run / "results.json")
        exit_code = 0 if evidence["passed"] else 1
    except (OSError, ValueError, RuntimeError, KeyError, KeyboardInterrupt) as error:
        failure = f"{type(error).__name__}: {error}"
        if run is not None and evidence is not None:
            evidence.update(passed=False, error=failure, timing=timing.snapshot())
            try:
                atomic_json(run / "results.json", evidence)
            except (OSError, ValueError, RuntimeError, KeyboardInterrupt) as write_error:
                diagnostic = f"writing {run / 'results.json'}: {type(write_error).__name__}: {write_error}"
                print(diagnostic, file=sys.stderr)
                failure = f"{failure}; {diagnostic}"
            else:
                print(run / "results.json")
        print(f"public test preflight/authentication: {error}", file=sys.stderr)
    if run is not None and args.run_id is None:
        focused = None
        if inventory is not None and env is not None:
            focused = dict(root=ROOT, suite=suite, python=sys.executable, inventory=inventory,
                           environment=env, node=node, cargo=cargo,
                           publication=evidence["publication"] if inputs_authenticated else None,
                           publication_sha256=selection_hash if inputs_authenticated else None,
                           proofs=proofs if inputs_authenticated else None,
                           smoke_workers=budget["smoke_workers"] if inputs_authenticated else None)
        _publish_report(run, evidence, exit_code, args, error=failure, focused=focused,
                        timing=evidence["timing"] if evidence is not None else timing.snapshot())
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
