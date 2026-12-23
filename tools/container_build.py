#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Container-only orchestration around the maintained public build owners.

Administration belongs to container_admin, not this unprivileged adapter. Export
receipts are unsigned consistency evidence, never quality or legal clearance.
"""
from __future__ import annotations

import argparse
import codecs
import errno
from itertools import chain
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import build as public_build
import check_release
from docker_distribution import ALL_SCOPE, raw_archive_name, write_archive, write_package_archive
from container_test_reports import ATTEMPT_STATUS, REPORT_MEMBERS, validate_native_report
from llvm_lipo import DOCUMENT as LIPO_CUSTODY
import rust_build_proof as proof
import test as public_test
from native_tools import JNI_PLATFORMS, IOS_SLICES
import release_packages
import sdk_contract
import sdk_delivery

ROOT = Path(__file__).resolve().parents[1]
SOURCE_STATE = "build/container-source-before.json"
NATIVE_LOCK = ".tools/native/provisioned.json"
_LOG_CHUNK = 64 * 1024


def _json(path):
    return json.loads(path.read_text(), object_pairs_hook=proof._unique_object)


def _write(path, value):
    public_build.write_json(path, value)


def _run(arguments, *, cwd=None, env=None):
    subprocess.run([str(argument) for argument in arguments], cwd=cwd or ROOT,
                   env=env, check=True)


def _python():
    python = ROOT / ".venv/bin/python"
    if not python.is_file() or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        raise ValueError("invoke container phases with this checkout's .venv/bin/python")
    return python


def _source_unchanged():
    check_release.verify_source_state(_json(ROOT / SOURCE_STATE))


def _public_identity():
    host = public_build.host_key()
    if (host not in ("linux-x86_64", "linux-arm64") or os.getuid() != 10001
            or os.getgid() != 10001 or os.environ.get("HOME") != "/home/barry"):
        raise ValueError("container public commands require native Linux barry UID/GID10001 and HOME=/home/barry")
    return host


def provision(*, suites: tuple[str, ...]) -> None:
    """Install public packages and explicitly prepare the complete host closure."""
    _public_identity()
    python = _python()
    _source_unchanged()
    suite, _, _ = public_test.resolve_suite(suites)
    developer = suite == "developer"
    command = [python, "-m", "pip", "install"]
    if developer:
        command.append("--only-binary=zint-bindings")
    command.extend(("-e", ".[dev]"))
    if developer:
        command.append("zxing-cpp")
    _run(command)
    _run([python, "tools/provision_native.py", "--scope", "all"])
    refresh()


def refresh() -> None:
    """Acquire/record browsers on this actual native worker and kernel."""
    _public_identity()
    _source_unchanged()
    _run([_python(), "tools/provision_native.py", "--scope", "all", "--record", "--browser"])
    _source_unchanged()


def _offline_fence():
    """Exercise the existing workflow's IPC/loopback/external-denial boundary."""
    with tempfile.TemporaryDirectory(prefix="barry-offline-") as directory:
        with socket.socket(socket.AF_UNIX) as server:
            address = str(Path(directory) / "ipc.sock")
            server.bind(address)
            server.listen(1)
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(address)
                peer, _ = server.accept()
                with peer:
                    client.sendall(b"ipc")
                    if peer.recv(3) != b"ipc":
                        raise ValueError("offline Unix IPC probe failed")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.socket() as client:
            client.connect(server.getsockname())
            peer, _ = server.accept()
            peer.close()
    with socket.socket() as remote:
        remote.setblocking(False)
        result = remote.connect_ex(("198.51.100.1", 443))
    if result not in {errno.EPERM, errno.EACCES, errno.ENETUNREACH, errno.EHOSTUNREACH}:
        raise ValueError("offline fence allowed an external connection attempt")
    _write(ROOT / "build/offline-fence.json", {
        "unix_ipc": True, "loopback_tcp": True,
        "external_connect_errno": result, "platform": sys.platform})


def _offline_environment():
    env = dict(os.environ, CARGO_NET_OFFLINE="true", PIP_NO_INDEX="1",
               npm_config_offline="true", PYTHONUNBUFFERED="1",
               PYTHONDONTWRITEBYTECODE="1")
    for name in ("SDKROOT", "DEVELOPER_DIR"):
        env.pop(name, None)
    return env


def build(*, serial=False) -> None:
    """Run the public all graph inside the container's real offline boundary."""
    _public_identity()
    python = _python()
    _source_unchanged()
    _offline_fence()
    arguments = [python, "tools/build.py", "--target", "all"]
    if serial:
        arguments.append("--serial")
    _run(arguments, env=_offline_environment())
    _source_unchanged()


def _member(root, relative):
    if not check_release.confined_name(relative):
        raise ValueError("export evidence path must be confined and project-relative")
    path = root / relative
    # No directory aliases, even if they happen to resolve inside this tree.
    current = root
    for part in Path(relative).parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"symlinked export evidence path: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("export evidence escapes source")
    return path


def _copy(source, destination):
    """Copy an already selected tree and compare complete file inventories."""
    if source.is_symlink():
        raise ValueError(f"unexpected export root symlink: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        before = proof.inventory(proof.product_members(source), source)
        shutil.copytree(source, destination, symlinks=True)
        after = proof.inventory(proof.product_members(destination), destination)
    else:
        before = proof.facts(source)
        public_build.copy(source, destination)
        after = proof.facts(destination)
    if before != after:
        raise ValueError(f"export copy changed: {source}")


def _selection(workers):
    publication = ROOT / "dist/publication.json"
    proofs, authenticated = public_test.publication_products(publication, workers=workers)
    selection = _json(publication)
    if tuple(selection["target_scope"]) != ALL_SCOPE:
        raise ValueError("container export requires the exact existing all target scope")
    native = _json(ROOT / "dist/native/native-manifest.json")
    if native.get("target_scope") != [*JNI_PLATFORMS, "ios"]:
        raise ValueError("container export requires all eight native platforms and iOS")
    for key in IOS_SLICES:
        if not (ROOT / "dist/native/ios/slices" / key / "libbarry.a").is_file():
            raise ValueError(f"container export missing iOS slice: {key}")
    return selection, proofs, authenticated


def _producer_host(authenticated):
    """Bind native provisioning and the Rust compiler target to the producer."""
    host = _public_identity()
    lock = _json(_member(ROOT, NATIVE_LOCK))
    if lock.get("host") != host:
        raise ValueError("container producer differs from native provisioning host")
    target = {"linux-x86_64": "x86_64-unknown-linux-gnu",
              "linux-arm64": "aarch64-unknown-linux-gnu"}[host]
    rust = authenticated["rust"]["rust_build_info"]
    if rust["producer"] != target:
        raise ValueError("container Rust receipt differs from producer architecture")
    return host


def _copy_release(selection, stage):
    paths = [_member(ROOT, relative) for relative in selection["proofs"]]
    generation = proof.selected_generation(paths, ROOT)

    def copy_selected(source):
        relative = source.relative_to(ROOT)
        _copy(_member(ROOT, relative.as_posix()), stage / relative)

    for name in ("README.md", "LICENSE", "publication.json"):
        copy_selected(generation / name)
    for path in paths:
        if path.name == "native-manifest.json":
            # This root (manifest, README and native target receipts/products)
            # was fully enumerated by native release authentication.
            copy_selected(path.parent)
        else:
            copy_selected(path)
            copy_selected(path.parent / "products")
    return stage / generation.relative_to(ROOT)


def _stream_runner(argv, log):
    console = getattr(sys.stdout, "buffer", None)
    decode = codecs.getincrementaldecoder("utf-8")(errors="replace") if console is None else None
    sys.stdout.flush()
    with log.open("xb") as saved, subprocess.Popen(
        argv, cwd=ROOT, env=_offline_environment(), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, bufsize=0,
    ) as runner:
        for chunk in iter(lambda: runner.stdout.read(_LOG_CHUNK), b""):
            saved.write(chunk)
            saved.flush()
            if console is None:
                sys.stdout.write(decode.decode(chunk))
                sys.stdout.flush()
            else:
                console.write(chunk)
                console.flush()
        if console is None:
            sys.stdout.write(decode.decode(b"", final=True))
            sys.stdout.flush()
        return runner.wait()


def _print_detail(label, value):
    print(f"{label}: {json.dumps(value, sort_keys=True)}", flush=True)


def _print_outcome(label, row):
    status = row.get("status")
    if status == "success" or status is None and row.get("passed") is True:
        return
    detail = {key: row[key] for key in ("target", "symbology", "operation", "case_id", "control",
                                        "check", "selection", "index", "ordinal", "stage", "kind")
              if key in row}
    detail["status"] = status or ("failed" if row.get("passed") is False else "error")
    reason = row.get("error") or row.get("reason")
    if reason:
        detail["reason"] = reason
    _print_detail(label, detail)


def _summarize_attempt(run, report, suites, exit_code):
    totals = ""
    scheduled = report is not None and report["schema_version"] == 2
    if report is None:
        print("Suite runner preflight/stage error: no native results.json; see runner.log", flush=True)
    elif report["suite"] == "quality":
        gates = []
        for kind in report["settings"]["selected_types"]:
            if kind in report["per_type"]:
                gate = report["per_type"][kind]
                verdict = "passed" if gate["passed"] else "failed"
                gates.append(f"{kind}={gate['successes']}/{gate['scheduled']} required={gate['required']} {verdict}")
        if gates:
            totals = " gates=[" + "; ".join(gates) + "]"
        for error in report.get("errors", ()):
            _print_detail("Quality stage error", error)
    else:
        commands = report["commands"]
        succeeded = sum(row["returncode"] == 0 for row in commands)
        totals = f" commands={len(commands)} passed={succeeded} nonzero={len(commands) - succeeded}"
        for row in commands:
            if row["returncode"] != 0:
                _print_detail("Failed command", {key: value for key, value in row.items() if key != "detail"})
                detail = row.get("detail", {})
                if "error" in detail:
                    _print_detail("Functional phase error", detail["error"])
                for child in detail.get("children", ()):
                    if child["verdict"] == 0:
                        continue
                    _print_detail("Failed shard", {key: child[key] for key in ("key", "argv", "returncode", "verdict", "error")
                                                   if key in child})
                    for case in (*child.get("cases", ()), *child.get("fixtures", ())):
                        if case.get("status") not in ("passed", "ignored", "expected_failure", "skipped"):
                            _print_detail("Functional case", case)
        if "error" in report:
            _print_detail("Functional stage error", report["error"])
    smoke = run / "generated-smoke/results.json"
    if smoke.is_file():
        smoke_report = _json(smoke)
        if not ((scheduled or "ordinary_journal" in smoke_report)
                and (run / "generated-smoke/outcomes.jsonl").is_file()):
            for key in ("outcomes", "cpp_witnesses", "raw10", "raw11", "browser_selftests", "errors"):
                for row in smoke_report.get(key, ()):
                    _print_outcome(f"Smoke {key}", row)
    for name in REPORT_MEMBERS:
        path = run / name
        if path.suffix != ".jsonl" or not path.is_file():
            continue
        with path.open("rb") as rows:
            for line_number, line in enumerate(rows, 1):
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("expected an outcome object")
                except ValueError as error:
                    if exit_code != 2:
                        raise ValueError(f"{name}:{line_number}: invalid native journal row") from error
                    _print_detail("Suite stage error", f"{name}:{line_number}: incomplete or invalid row: {error}")
                    continue
                if name == "generated-smoke/outcomes.jsonl" and "collection" in row:
                    collection, row = row.get("collection"), row.get("row")
                    if not isinstance(row, dict):
                        _print_detail("Suite stage error", f"{name}:{line_number}: invalid ordinary journal envelope")
                        continue
                    _print_outcome(f"Smoke {collection}", row)
                    continue
                _print_outcome(name, row)
    print(f"Container suite {json.dumps(suites)}: {ATTEMPT_STATUS[exit_code]}{totals}; "
          f"exit={exit_code}; reports=dist/tests/{run.name}/", flush=True)


def _run_suite(pending, suites, publication, publication_hash, selection, host):
    run_id = public_test.new_run_id()
    relative = f"build/test-runs/{run_id}"
    if os.path.lexists(_member(ROOT, relative)):
        raise ValueError(f"container test run already exists: {run_id}")
    run = pending / "tests" / run_id
    run.mkdir(parents=True, exist_ok=False)
    argv = [str(_python()), "tools/test.py", "--suite", *suites, "--publication", str(publication),
            "--run-id", run_id]
    started = time.monotonic()
    exit_code = _stream_runner(argv, run / "runner.log")
    elapsed_ms = (time.monotonic() - started) * 1000
    if exit_code not in ATTEMPT_STATUS:
        raise RuntimeError(f"container test runner exited without a suite verdict: {exit_code}")
    native = _member(ROOT, relative)
    if os.path.lexists(native) and not native.is_dir():
        raise ValueError(f"container test evidence is not a directory: {native}")
    for name in REPORT_MEMBERS:
        source = _member(native, name)
        if os.path.lexists(source):
            if not source.is_file():
                raise ValueError(f"container test evidence is not a regular file: {source}")
            _copy(source, run / name)
    report = validate_native_report(run, suites=suites, exit_code=exit_code,
                                    publication=str(publication), publication_sha256=publication_hash)
    attempt = {
        "schema_version": 2, "run_id": run_id, "host": host,
        "library_version": selection["library_version"], "publication_sha256": publication_hash,
        "suites": list(suites), "exit_code": exit_code, "status": ATTEMPT_STATUS[exit_code],
        "qualification": False,
        "elapsed_ms": elapsed_ms,
        "files": {name: proof.facts(run / name) for name in ("runner.log", *REPORT_MEMBERS)
                  if (run / name).is_file()},
    }
    _write(run / "attempt.json", attempt)
    _summarize_attempt(run, report, suites, exit_code)
    return run, report, attempt


def _compatibility_evidence(stage, host):
    if host != "linux-arm64":
        return
    import android_host
    custody = android_host.inspect()
    directory = stage / "build/container-android-host"
    _write(directory / "execution.json", custody)
    # These are actual live observations and package/license text, not a fake
    # /proc tree or a replacement for the existing sealed compatibility receipt.
    _write(directory / "namespace.json", {
        "user": os.readlink("/proc/self/ns/user"), "mount": os.readlink("/proc/self/ns/mnt"),
        "pid": os.readlink("/proc/self/ns/pid"), "uid": os.getuid(), "gid": os.getgid()})
    for name in custody["source_license"]["notices"]:
        source = Path(name) if Path(name).is_absolute() else ROOT / name
        _copy(source.resolve(strict=True), directory / "notices" / proof.digest(name)[:16] / source.name)
    _copy(Path(os.environ["BARRY_ANDROID_HOST_PROVENANCE"]), directory / "provenance.json")


def _authenticate_staged(stage, workers):
    """Use only staged modules in a fresh interpreter, without installed tools."""
    code = ("import json,pathlib,sys; root=pathlib.Path(sys.argv[1]); "
            "sys.path.insert(0,str(root/'tools')); import check_release,test; "
            "check_release.verify_source_state(json.loads((root/'build/container-source-before.json').read_text())); "
            "test.publication_products(root/'dist/publication.json',workers=int(sys.argv[2]))")
    _run([sys.executable, "-I", "-B", "-c", code, stage, str(workers)], cwd=stage, env={"PATH": ""})


def _output_path(output):
    if (not output.is_absolute() or output != Path(os.path.normpath(output))
            or output.parent.resolve() != output.parent or not output.parent.is_dir()
            or os.path.lexists(output)):
        raise ValueError("--output requires an absolute nonexistent directory with an existing non-symlink parent")
    root = ROOT.resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("--output must be outside the source tree and its ancestors")
    return output


def _deliver(pending, output):
    # Reserve exclusively, then move the whole delivery into that empty directory.
    output.mkdir(exist_ok=False)
    try:
        pending.rename(output)
    except BaseException:
        if pending.exists():
            output.rmdir()
        raise


def export_release(output: Path, *, suites: tuple[str, ...], serial=False, engine="docker",
                   snapshot=False) -> None:
    """Deliver verified archives when allowed and retain the original suite verdict."""
    from functional_workers import process_capacity

    workers = 1 if serial else process_capacity()
    output = _output_path(Path(output))
    public_test.resolve_suite(suites)
    _source_unchanged()
    publication = _member(ROOT, "dist/publication.json")
    publication_hash = proof.facts(publication)["sha256"]
    selection, _, authenticated = _selection(workers)
    host = _producer_host(authenticated)
    with tempfile.TemporaryDirectory(prefix=".barry-delivery-", dir=output.parent) as temporary:
        temporary = Path(temporary)
        pending = temporary / "result"
        pending.mkdir()
        run = attempt_hash = None
        if suites:
            run, report, attempt = _run_suite(pending, suites, publication, publication_hash, selection, host)
        _source_unchanged()
        _selection(workers)
        if proof.facts(publication)["sha256"] != publication_hash:
            raise ValueError("publication changed during container verification")
        if run is not None and attempt["exit_code"] and not (snapshot and attempt["exit_code"] == 1):
            _deliver(pending, output)
            return
        if run is not None:
            attempt_hash = proof.facts(run / "attempt.json")["sha256"]
        stage = temporary / "barry"
        check_release.export(stage, check_release.audit())
        # Copy only exact authenticated publication entries, not stale dist files.
        _copy(publication, stage / "dist/publication.json")
        if proof.facts(stage / "dist/publication.json")["sha256"] != publication_hash:
            raise ValueError("publication changed during container export")
        for row in selection["products"]:
            relative = row["canonical"]
            _copy(_member(ROOT, relative), stage / relative)
        generation = _copy_release(selection, stage)
        if proof.facts(generation / "publication.json") != proof.facts(stage / "dist/publication.json"):
            raise ValueError("generation publication differs from the selected distribution")
        for relative in ("build/offline-fence.json", SOURCE_STATE, NATIVE_LOCK, LIPO_CUSTODY,
                         ".tools/browser-runtime/receipt.json"):
            _copy(_member(ROOT, relative), stage / relative)
        if (_json(stage / NATIVE_LOCK).get("packaging_source", {}).get("provenance")
                != proof.facts(stage / LIPO_CUSTODY)):
            raise ValueError("container LLVM lipo custody differs from its provisioning lock")
        # Config files may be sealed compile inputs but never compiler installations.
        for relative in (".tools/cargo/config", ".tools/cargo/config.toml"):
            source = _member(ROOT, relative)
            if source.exists():
                _copy(source, stage / relative)
        _compatibility_evidence(stage, host)
        _source_unchanged()
        _authenticate_staged(stage, workers)
        version = selection["library_version"]
        dist = stage / "dist"
        dist_paths = {path.relative_to(dist).as_posix(): path for path in dist.rglob("*")}
        members = release_packages.package_members(dist_paths, version=version)
        sdk_contract.verify(dist, version)
        build = sdk_delivery.identity(version, host, publication_hash, attempt if run else None)
        packages = pending / "packages"
        packages.mkdir()
        names, overview, html = release_packages.asset_names(version, tested=run is not None)
        framework, sums = release_packages.companions(version)
        sizes = {}
        flutter_evidence = {}
        for key, name in names.items():
            package = sdk_delivery.assemble(dist, key, members[key], build, flutter_evidence=flutter_evidence)
            write_package_archive(packages / name, dist, package)
            sizes[key] = ((packages / name).stat().st_size, package.expanded_bytes())
            if key == "ios":
                sdk_delivery.write_framework(packages / framework, package)
                sdk_delivery.verify_framework(packages / framework, package)
                framework_facts = proof.facts(packages / framework)
                sizes["zip"] = (framework_facts["size"], package.expanded_bytes(framework=True))
        _write(ROOT / "build/container-build.json", {
            "schema_version": 3, "host": host, "publication_sha256": publication_hash,
            "suites": list(suites), "attempt_sha256": attempt_hash, "qualification": False,
            "flutter_obligations": flutter_evidence,
        })
        _copy(ROOT / "build/container-build.json", stage / "build/container-build.json")
        write_archive(pending / raw_archive_name(version), stage, chain(
            (dist, stage / "build", generation.parent, generation, stage / "build/container-build.json"),
            dist_paths.values(), generation.rglob("*")))
        guide = release_packages.render_distribution_readme(
            build=build, sizes=sizes, framework_sha256=framework_facts["sha256"])
        (packages / overview).write_text(guide, encoding="utf-8", newline="\n")
        if html is not None:
            from test_report import write_container_report

            write_container_report(packages / html, run=run, report=report, attempt=attempt,
                                   engine=engine, serial=serial)
            (packages / html).chmod(0o644)
        inputs = release_packages.downloads(version, tested=run is not None) - {sums}
        if {path.name for path in packages.iterdir()} != inputs:
            raise ValueError("unexpected SDK download set")
        (packages / sums).write_bytes(release_packages.checksums({name: packages / name for name in inputs}))
        _source_unchanged()
        _deliver(pending, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="phase", required=True)
    commands.add_parser("refresh")
    commands.add_parser("build").add_argument("--serial", action="store_true")
    for name in ("provision", "export", "build-and-export"):
        command = commands.add_parser(name)
        command.add_argument("--suites-json", default="[]")
        if name != "provision":
            command.add_argument("--output", type=Path, required=True)
        if name != "provision":
            command.add_argument("--serial", action="store_true")
            command.add_argument("--engine", choices=("docker", "podman"), default="docker")
            command.add_argument("--snapshot", action="store_true")
    args = parser.parse_args()
    try:
        suites = public_test.decode_suites_json(args.suites_json) if hasattr(args, "suites_json") else ()
    except ValueError as error:
        parser.error(str(error))
    if getattr(args, "snapshot", False) and not suites:
        parser.error("--snapshot requires a suite")
    if args.phase == "provision":
        provision(suites=suites)
    elif args.phase in ("export", "build-and-export"):
        if args.phase == "build-and-export":
            build(serial=args.serial)
        export_release(args.output, suites=suites, serial=args.serial, engine=args.engine,
                       snapshot=args.snapshot)
    elif args.phase == "build":
        build(serial=args.serial)
    else:
        refresh()


if __name__ == "__main__":
    main()
