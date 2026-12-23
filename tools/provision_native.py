#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Acquire a selected, pinned build closure, only when explicitly requested.

``--scope`` bootstraps a clean public checkout; the older individual actions
remain useful for separately authorized acquisitions. Builds call only the
narrow required-NDK setup path. Downloads and caches belong to the project unless
an explicit environment override selects another location. Apple SDKs are not
acquired. Android-selected setup may acquire only the pinned NDK and its agreement.

Examples (after explicitly installing the printed host prerequisites)::

    python3 -m venv .venv
    .venv/bin/python tools/provision_native.py --scope rust
    .venv/bin/python tools/provision_native.py --scope all --browser --ndk-archive /authorized/android-ndk-r27c-HOST.zip
    .venv/bin/python tools/provision_native.py --scope all --record

Use one JDK17+ from JAVA_HOME, java/javac on PATH or the macOS system lookup.
Stable Node20+ comes from PATH or optional BARRY_NODE. Compatible npm,
Python3.12+ and host cc/c++ are user prerequisites.
The final command records installed identities without acquiring anything.
"""
from __future__ import annotations

import sys

if sys.version_info < (3, 12):
    raise SystemExit("use Python3.12+; create .venv with python3.12 -m venv .venv and invoke its Python")

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import llvm_lipo
import native_tools
import rust_build_proof as proof
import build_feedback as feedback

ROOT = proof.ROOT
PREFIX = ROOT / ".tools/native"
SCOPES = ("rust", "rust-host-only", "native", "java", "wasm", "flutter", "python", "ios", "android", "all")


def run(args, *, env=None, cwd=ROOT, capture=False):
    """Run an explicit acquisition command, preserving failures and diagnostics."""
    command = [str(arg) for arg in args]
    with feedback.command(command, live=not capture):
        try:
            result = subprocess.run(command, cwd=cwd, env=env,
                                    check=True, text=True, capture_output=capture)
        except subprocess.CalledProcessError as error:
            if capture:
                print((error.stdout or "") + (error.stderr or ""), file=sys.stderr)
            raise
        return (result.stdout + result.stderr).strip() if capture else None


def host_key():
    """Select only official tool archive hosts; targets are selected separately."""
    proof.host_triple()
    return platform.system().lower() + "-" + proof.normalize_architecture()


def host_pins(pins):
    """Overlay host archives without changing shared versions or other hosts."""
    return {**pins["downloads"], **pins["hosts"][host_key()]["downloads"]}


def selected_targets(scope):
    """Return the exact native closure, never padding an Android/iOS-only scope."""
    if scope in ("native", "all"):
        return native_tools.JNI_PLATFORMS + native_tools.IOS_SLICES
    if scope == "flutter":
        return native_tools.FLUTTER_SHARED + native_tools.FLUTTER_IOS
    if scope == "java":
        return native_tools.JNI_PLATFORMS
    if scope in ("rust", "python"):
        return native_tools.DESKTOP_PLATFORMS
    if scope == "android":
        return tuple(key for key in native_tools.JNI_PLATFORMS if key.startswith("android-"))
    if scope == "ios":
        return native_tools.IOS_SLICES
    if scope == "rust-host-only":
        return (host_key().replace("darwin-", "macos-"),)
    return ()


def environment():
    """Keep Rust/npm caches local and reject inherited offline mode.

    Explicit RUSTUP_HOME/CARGO_HOME and cache overrides are honored. No rustup
    default, global Maven configuration, shell profile or license state is set.
    """
    env = os.environ.copy()
    for name in ("RUSTC", "RUSTDOC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTFLAGS", "RUSTDOCFLAGS",
                 "CARGO_ENCODED_RUSTFLAGS", "CARGO_ENCODED_RUSTDOCFLAGS", "SDKROOT", "DEVELOPER_DIR"):
        env.pop(name, None)
    env.update(CARGO_HOME=str(proof.cargo_home()),
               RUSTUP_HOME=str(Path(os.environ.get("RUSTUP_HOME", ROOT / ".tools/rustup")).expanduser().absolute()),
               RUSTUP_TOOLCHAIN=proof.STABLE, CARGO_NET_OFFLINE="false", RUSTUP_AUTO_INSTALL="0",
               RUSTUP_NO_UPDATE_CHECK="1", PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1",
               npm_config_cache=str(ROOT / ".tools/npm/cache"),
               PATH=os.pathsep.join((str(proof.cargo_home() / "bin"), env.get("PATH", ""))))
    return env


def verify(path, pin):
    """Authenticate archive bytes against recorded upstream SHA256, not a version."""
    if proof.facts(path)["sha256"] != pin["sha256"]:
        raise ValueError(f"pinned archive checksum mismatch: {path}")
    if "sha512" in pin:
        digest = hashlib.sha512()
        with Path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != pin["sha512"]:
            raise ValueError(f"upstream SHA512 mismatch: {path}")


def extract(path, destination, *, validate=None):
    """Unpack one authenticated tool root without overwriting an installation."""
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"refusing to overwrite provisioned tool: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".provision-", dir=destination.parent) as temporary:
        temporary = Path(temporary)
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                for item in archive.infolist():
                    relative = Path(item.filename)
                    if relative.is_absolute() or ".." in relative.parts or "\\" in item.filename:
                        raise ValueError("unsafe provisioning ZIP member")
                    mode = item.external_attr >> 16
                    target = temporary / relative
                    if not target.resolve().is_relative_to(temporary):
                        raise ValueError("escaping provisioning ZIP member")
                    if item.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    elif mode & 0o170000 == 0o120000:
                        link = archive.read(item).decode()
                        if Path(link).is_absolute() or not (target.parent / link).resolve().is_relative_to(temporary):
                            raise ValueError("unsafe provisioning ZIP symlink")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.symlink_to(link)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open("xb") as stream:
                            stream.write(archive.read(item))
                        target.chmod(mode & 0o777 or 0o644)
        else:
            with tarfile.open(path) as archive:
                archive.extractall(temporary, filter="data")
        children = list(temporary.iterdir())
        if len(children) != 1 or not children[0].is_dir():
            raise ValueError("provisioning archive must have one root directory")
        if validate is not None:
            validate(children[0])
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"refusing conflicting provisioned tool: {destination}")
        from android_ndk import publish_exclusive
        publish_exclusive(children[0], destination)


def download(pin, *, destination=None, allow_ndk=False):
    """Fetch pinned bytes atomically; only selected NDK setup can fetch an SDK."""
    if pin.get("sdk") and not (allow_ndk and pin.get("version") == "27.2.12479018"
                             and pin["url"].startswith("https://dl.google.com/android/repository/android-ndk-r27c-")):
        raise ValueError("SDK downloads are restricted to pinned Android-selected NDK setup")
    path = destination or PREFIX / "downloads" / pin["url"].rsplit("/", 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    cached = path.exists()
    with feedback.step(f"{'Authenticating cached' if cached else 'Downloading and verifying'} {path.name}"):
        if not cached:
            with tempfile.NamedTemporaryFile(prefix=".download-", dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    with urllib.request.urlopen(pin["url"]) as response:
                        shutil.copyfileobj(response, stream)
                    stream.close()
                    verify(temporary, pin)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
        verify(path, pin)
    return path


def require_executable(name, instruction):
    """Report the user's missing host prerequisite, without installing it."""
    try:
        return native_tools.executable(name)
    except ValueError as error:
        raise ValueError(f"{error}; {instruction}") from error


def preflight(scope, args, pins):
    """Check the complete selected authorization/prerequisite closure first."""
    host = host_key()
    full = args.scope is not None
    requested = selected_targets(scope)
    custody = None
    if set(requested) & set(native_tools.IOS_SLICES) and (full or args.install_tools or args.record):
        _, custody = llvm_lipo.select(verify_behavior=True)
    rust = full or args.rust_std or args.install_tools
    java = scope in ("java", "android", "all") and full or args.maven
    python = scope in ("python", "all") and full or args.python
    wasm = scope in ("wasm", "flutter", "all") and full
    if rust and scope not in ("ios", "flutter"):
        for name in (os.environ.get("CC", "cc"), os.environ.get("CXX", "c++")):
            require_executable(name, "install the host C/C++ compiler toolchain explicitly and place cc/c++ on PATH (or set CC/CXX)")
    if java:
        home = proof.java_home()
        require_executable(home / "bin/javac", "set JAVA_HOME to a JDK17+ installation; a JRE is insufficient")
        version = run([home / "bin/javac", "-version"], capture=True)
        major = version.split()[1].split(".")[0]
        if not major.isdigit() or int(major) < 17:
            raise ValueError("set JAVA_HOME to a JDK17+ installation supporting javac --release 8")
        existing_maven = os.environ.get("BARRY_MAVEN") or PREFIX / "maven/bin/mvn"
        if os.environ.get("BARRY_MAVEN") or Path(existing_maven).is_file():
            mvn = require_executable(existing_maven, "set BARRY_MAVEN to Maven3.10.0, or omit it for explicit pinned acquisition")
            if "Apache Maven " + pins["maven"] not in run([mvn, "--version"], env={**os.environ, "JAVA_HOME": str(home)}, capture=True):
                raise ValueError("existing Maven is not3.10.0; set BARRY_MAVEN to the pinned version or use a fresh installation")
    if python and sys.prefix == sys.base_prefix:
        raise ValueError("Python package acquisition requires an existing virtualenv: python3 -m venv .venv; .venv/bin/python tools/provision_native.py --scope python")
    if wasm or args.browser:
        from browser_runtime import resolve_node
        resolve_node()
        require_executable("npm", "install compatible npm explicitly and place npm on PATH")
    needs_ndk = any(key.startswith("android-") for key in requested)
    if needs_ndk:
        import android_host
        android_host.inspect()
    if args.ndk_archive:
        verify(args.ndk_archive, host_pins(pins)["ndk"])
    if args.ndk_archive and not needs_ndk:
        raise ValueError("the selected scope does not use the NDK; omit --ndk-archive")
    if host.startswith("linux-"):
        import android_ndk
        bootstrap = full and not args.record
        install = bootstrap or args.install_tools
        archives = set(_native_archives(requested)) if install else set()
        if wasm and (bootstrap or args.rust_std):
            archives.add("wasm-bindgen-cli")
        if (java and (bootstrap or args.maven) and not os.environ.get("BARRY_MAVEN")
                and not (PREFIX / "maven/bin/mvn").is_file()):
            archives.add("maven")
        if needs_ndk and (install or args.ndk_archive) and android_ndk.discover(PREFIX) is None:
            archives.add("ndk")
        if archives:
            selected = host_pins(pins)
            destinations = (PREFIX / selected[name]["destination"] for name in sorted(archives))
            for parent in sorted({path.parent for path in destinations if not path.exists()}):
                android_ndk.check_exclusive_install(parent)
    return requested, custody


def rustup_executable(pins, env):
    """Reuse an explicit/installed rustup or bootstrap the pinned local manager."""
    explicit = os.environ.get("BARRY_RUSTUP")
    if explicit:
        return require_executable(explicit, "set BARRY_RUSTUP to an existing rustup executable")
    owned = proof.cargo_home() / "bin/rustup"
    installed = owned if owned.is_file() else shutil.which("rustup")
    if installed:
        return native_tools.executable(installed)
    installer = download(host_pins(pins)["rustup-init"])
    installer.chmod(0o755)
    run([installer, "-y", "--no-modify-path", "--default-toolchain", "none", "--profile", "minimal"], env=env)
    return native_tools.executable(owned)


def provision_rust(pins, requested, *, wasm=False):
    """Install exact compiler/std closures from hash-pinned channel manifests.

    Seed rustup's content-addressed download cache with the package hashes from
    the authenticated manifest. Rustup then performs its ordinary installation
    checks too; no unpinned channel metadata or self-update can select a compiler.
    """
    # Read-only build discovery may reuse a user's installed toolchain. Explicit
    # acquisition instead creates project-local storage before proof resolves its home;
    # only an explicit RUSTUP_HOME may authorize writes outside this project.
    if not os.environ.get("RUSTUP_HOME"):
        (ROOT / ".tools/rustup").mkdir(parents=True, exist_ok=True)
    env = environment()
    rustup = rustup_executable(pins, env)
    definitions = native_tools.targets()
    compiler_tools = wasm or any(key.startswith("macos-") or definitions[key]["family"] == "zig" for key in requested)
    triples = {pins["hosts"][host_key()]["triple"]}
    triples.update(definitions[key]["triple"] for key in requested)
    if wasm:
        triples.add("wasm32-unknown-unknown")
    channels = (proof.STABLE, proof.NIGHTLY) if wasm else (proof.STABLE,)
    for channel in channels:
        manifest_pin = pins["rust_manifests"][channel]
        manifest_path = download(manifest_pin)
        manifest = tomllib.loads(manifest_path.read_text())
        host = pins["hosts"][host_key()]["triple"]
        targets = triples if channel == proof.STABLE else {host, "wasm32-unknown-unknown"}
        components = [("rustc", host), ("cargo", host)] + [("rust-std", target) for target in sorted(targets)]
        if channel == proof.NIGHTLY:
            components.append(("rust-src", "*"))
        if channel == proof.STABLE and compiler_tools:
            # Pinned Cargo CLI packages request stripping. Their rust-objcopy
            # needs the matching host libLLVM supplied by this component.
            components.append(("llvm-tools-preview", host))
        for package, target in components:
            entry = manifest["pkg"][package]["target"][target]
            if not entry.get("available"):
                raise ValueError(f"pinned Rust package unavailable: {channel}/{package}/{target}")
            archive_pin = {"url": entry["xz_url"], "sha256": entry["xz_hash"]}
            archive = download(archive_pin)
            cache = proof.rustup_home() / "downloads" / entry["xz_hash"]
            cache.parent.mkdir(parents=True, exist_ok=True)
            if not cache.exists():
                with tempfile.NamedTemporaryFile(prefix=".rustup-cache-", dir=cache.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                try:
                    shutil.copyfile(archive, temporary)
                    temporary.replace(cache)
                finally:
                    temporary.unlink(missing_ok=True)
            verify(cache, archive_pin)
        command = [rustup, "toolchain", "install", channel, "--profile", "minimal", "--no-self-update",
                   "--target", ",".join(sorted(targets))]
        if channel == proof.NIGHTLY:
            command += ["--component", "rust-src"]
        if channel == proof.STABLE and compiler_tools:
            command += ["--component", "llvm-tools-preview"]
        run(command, env=env)
        # Detect a changed upstream manifest even if installation itself succeeded.
        with urllib.request.urlopen(manifest_pin["url"]) as response:
            if hashlib.sha256(response.read()).hexdigest() != manifest_pin["sha256"]:
                raise ValueError(f"Rust channel manifest changed during provisioning: {channel}")
    cargo = proof.toolchain_dir(proof.STABLE) / "bin/cargo"
    # Cargo resolves the shared locked workspace graph even when only one product
    # is selected. This fetch authenticates that common resolver cache; it does
    # not acquire another product's compiler, stds, tools or runtime.
    run([cargo, "fetch", "--locked", "--manifest-path", ROOT / "Cargo.toml",
         *[arg for target in sorted(triples) for arg in ("--target", target)]], env=env)
    if wasm:
        nightly_env = {**env, "RUSTUP_TOOLCHAIN": proof.NIGHTLY}
        nightly = proof.toolchain_dir(proof.NIGHTLY)
        # build-std has a separate locked sysroot graph not covered by Cargo.lock.
        run([nightly / "bin/cargo", "fetch", "--locked", "--manifest-path",
             nightly / "lib/rustlib/src/rust/library/Cargo.toml", "--target", "wasm32-unknown-unknown"], env=nightly_env)
    return rustup


def install_crate(pins, name, binary, prefix):
    """Compile only an explicitly provisioned CLI from its exact source archive."""
    pin = host_pins(pins)[name]
    source = PREFIX / pin["destination"]
    if not source.exists():
        extract(download(pin), source)
    expected = ("wasm-bindgen " if name == "wasm-bindgen-cli" else "cargo-zigbuild ") + pin["version"]
    if binary.is_file():
        if run([binary, "--version"], capture=True) != expected:
            raise ValueError(f"existing CLI has wrong pinned version: {binary}; select a fresh explicit tool location")
        return
    env = environment()
    tc = proof.toolchain_dir(proof.STABLE)
    env["PATH"] = str(tc / "bin") + os.pathsep + env["PATH"]
    run([tc / "bin/cargo", "install", "--path", source, "--locked", "--root", prefix], env=env)


def _native_archives(requested):
    definitions = native_tools.targets()
    needs_zig = any(definitions[key]["family"] == "zig" or key.startswith("macos-") for key in requested)
    if needs_zig and not os.environ.get("BARRY_ZIG"):
        yield "zig"
    if not os.environ.get("BARRY_LLVM_MINGW") and any(definitions[key]["family"] == "mingw" for key in requested):
        yield "llvm-mingw"
    if needs_zig and not os.environ.get("BARRY_CARGO_ZIGBUILD"):
        yield "cargo-zigbuild"


def provision_native_tools(pins, requested):
    """Acquire only cross-compilers required by the selected native products."""
    selected = host_pins(pins)
    for name in _native_archives(requested):
        if name == "cargo-zigbuild":
            install_crate(pins, name, PREFIX / "bin/cargo-zigbuild", PREFIX)
        else:
            destination = PREFIX / selected[name]["destination"]
            if not destination.exists():
                extract(download(selected[name]), destination)


def provision_node_packages():
    """Install exactly the public lockfile, without automatically fetching engines."""
    from browser_runtime import resolve_node
    node = resolve_node()
    npm = require_executable("npm", "install compatible npm explicitly and place npm on PATH").resolve()
    env = environment()
    env["PATH"] = str(node.parent) + os.pathsep + env["PATH"]
    run([node, npm, "ci", "--no-audit", "--no-fund"], env=env, cwd=ROOT / "tools/browser")


def maven_home(mvn):
    """Resolve the real Maven distribution even when its launcher is an alias."""
    version = run([mvn, "-B", "-Dstyle.color=never", "--version"],
                  env={**environment(), "JAVA_HOME": str(proof.java_home())}, capture=True)
    if "Apache Maven 3.10.0" not in version:
        raise ValueError("native Java packaging requires pinned Maven3.10.0; explicitly provision --scope java or select BARRY_MAVEN")
    homes = [line.partition("Maven home:")[2].strip() for line in version.splitlines() if line.startswith("Maven home:")]
    if len(homes) != 1 or not Path(homes[0]).is_dir():
        raise ValueError("Maven3.10.0 must report exactly one installed Maven home; set BARRY_MAVEN to its real launcher")
    return Path(homes[0]).resolve()


def provision_maven(pins, *, android=False):
    """Fetch Maven and plugin transitives without building/installing Barry.

    Sample POMs depend on the as-yet unbuilt Barry JAR. Read their declared plugin
    coordinates instead of running sample go-offline (which would need that JAR).
    """
    if not os.environ.get("BARRY_MAVEN") and not (PREFIX / "maven/bin/mvn").is_file():
        extract(download(host_pins(pins)["maven"]), PREFIX / "maven")
    mvn = proof.maven_executable()
    env = {**environment(), "JAVA_HOME": str(proof.java_home())}
    if "Apache Maven " + pins["maven"] not in run([mvn, "--version"], env=env, capture=True):
        raise ValueError("set BARRY_MAVEN to Maven3.10.0 or remove that override to explicitly provision the pinned archive")
    command = [mvn, "-B", "-Dstyle.color=never", "-Dmaven.repo.local=" + str(proof.maven_repository()),
               "-f", ROOT / "src/java/pom.xml"]
    dependency = "org.apache.maven.plugins:maven-dependency-plugin:3.7.1:"
    run([*command, dependency + "go-offline"], env=env)
    ns = {"m": "http://maven.apache.org/POM/4.0.0"}
    coordinates = {"org.apache.maven.surefire:surefire-junit4:3.5.2"}
    poms = ("src/java",) if android else ("src/java", "tools/consumers/java", "examples/java")
    for project in poms:
        root = ET.parse(ROOT / project / "pom.xml").getroot()
        for plugin in root.findall("m:build/m:plugins/m:plugin", ns):
            group = plugin.findtext("m:groupId", "org.apache.maven.plugins", ns)
            artifact = plugin.findtext("m:artifactId", namespaces=ns)
            version = plugin.findtext("m:version", namespaces=ns)
            if not artifact or not version or "${" in version:
                raise ValueError(f"provisioning requires exact plugin coordinates: {project}")
            coordinates.add(f"{group}:{artifact}:{version}")
    for coordinate in sorted(coordinates):
        run([*command, dependency + "get", "-Dartifact=" + coordinate, "-Dtransitive=true"], env=env)


def provision_python(pins):
    """Install only the authenticated packaging wheels in the selected virtualenv."""
    wheels = [download(pin) for pin in pins["python_packaging"].values()]
    run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", *wheels])


def installed_files(directory):
    """Inventory installed tools, including aliases and their actual file bytes.

    Source exports reject symlinks. Installed distributions legitimately contain
    npm aliases and OS-managed JDK links; record both the link and its resolved
    regular target, when present. Optional JDK source-package links may dangle;
    preserve their identities without requiring the source package.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError(f"required installed tool directory missing: {directory}; explicitly provision its scope")
    result = set()
    for path in directory.rglob("*"):
        if path.is_symlink():
            result.add(path)
            resolved = path.resolve()
            if resolved.is_file():
                result.add(resolved)
        elif path.is_file():
            result.add(path)
    return result


def notice_paths(directories):
    """Retain real component notices, including inline Darwin declaration notices."""
    paths = set()
    for directory in directories:
        if directory.is_dir():
            paths.update(path.resolve() for path in directory.rglob("*") if path.is_file() and
                         path.name.upper().startswith(("LICENSE", "LICENCE", "NOTICE", "COPYING", "COPYRIGHT")))
    return paths


def save_record(destination, data):
    """Atomically replace one receipt, archiving its byte-exact previous content."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ValueError(f"refusing provisioning receipt symlink: {destination}")
    if destination.exists():
        old = destination.with_name(destination.stem + "-" + hashlib.sha256(destination.read_bytes()).hexdigest() + ".json")
        if not old.exists():
            shutil.copy2(destination, old)
    with tempfile.NamedTemporaryFile(prefix=".provision-lock-", dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def save_lock(destination, lock):
    data = (json.dumps(lock, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    save_record(destination, data)
    print(destination)


def retained_scope(previous, current_files):
    """Retain old scope metadata only while its referenced files still match."""
    old_files = previous.get("files", {})

    def unchanged(records):
        return (isinstance(records, dict) and bool(records)
                and all(old_files.get(name) == fact == current_files.get(name)
                        for name, fact in records.items()))

    def inventory_name(name):
        path = Path(name)
        return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else name

    notices = [name for name in previous.get("notices", ())
               if (key := inventory_name(name)) in old_files
               and current_files.get(key) == old_files[key]]
    targets = {key: records for key, records in previous.get("targets", {}).items()
               if unchanged(records)}
    execution = previous.get("android_host_execution")
    if execution is not None:
        import android_host
        try:
            android_host.validate(execution, current_files)
            if execution.get("mode") == "qemu" and android_host.inspect() != execution:
                execution = None
        except (ValueError, OSError, subprocess.SubprocessError):
            execution = None
    if execution is None:
        targets = {key: records for key, records in targets.items() if not key.startswith("android-")}
    declarations = {name: fact for name, fact in previous.get("darwin_declarations", {}).items()
                    if old_files.get(name) == fact == current_files.get(name)}
    packaging = previous.get("packaging_source")
    try:
        # Do not rediscover or execute lipo for Python/Rust-only provisioning.
        ios_targets = [key for key in targets if key in native_tools.IOS_SLICES]
        version = llvm_lipo.validate_packaging(packaging, current_files)
        if (not ios_targets or previous.get("versions", {}).get("llvm-lipo") != version
                or any(llvm_lipo.validate_packaging(packaging, targets[key]) != version for key in ios_targets)):
            raise ValueError("incomplete retained iOS scope")
    except ValueError:
        packaging = None
        targets = {key: records for key, records in targets.items() if key not in native_tools.IOS_SLICES}
    return {"notices": notices, "targets": targets,
            "darwin_declarations": declarations, "packaging_source": packaging,
            "android_host_execution": execution}


def record(pins, scope, requested, *, rust=False, wasm=False, java=False, python=False, browser=False,
           ndk_archive=None, ndk_setup=None, lipo_custody=None):
    """Seal installed identities, exact target inventory, notices and archive facts.

    This is local acquisition evidence, not a publisher signature. Previous locks
    remain immutable. Unchanged identities from earlier scopes remain usable;
    changed/missing old files are not silently carried forward as authenticated.
    """
    host = host_key()
    destination = Path(os.environ.get("BARRY_NATIVE_TOOL_LOCK", PREFIX / "provisioned.json"))
    old = json.loads(destination.read_text(), object_pairs_hook=proof._unique_object) if destination.exists() else {}
    paths = {Path(__file__).resolve(), Path(feedback.__file__).resolve(), ROOT / "tools/native-provision.json"}
    directories = []
    repository = proof.maven_repository()
    maven_products = repository / proof.MAVEN_PRODUCT_GROUP
    target_inventory = {}
    packaging_source = None
    android_execution = None
    if requested:
        tools = native_tools.HostTools(requested, require_lock=False, lipo_custody=lipo_custody)
        android_execution = getattr(tools, "android_execution", None)
        paths.update(Path(name) if Path(name).is_absolute() else ROOT / name for name in tools.inventory)
        target_inventory.update(getattr(tools, "inventories", {}))
        for name in ("zig", "mingw", "ndk"):
            value = getattr(tools, name, None)
            if value:
                directories.append(Path(value).parent if name == "zig" else Path(value))
        if lipo_custody is not None:
            packaging_source = tools.packaging_source
            for key in set(requested) & set(native_tools.IOS_SLICES):
                target_inventory[key][llvm_lipo.DOCUMENT] = packaging_source["provenance"]
                llvm_lipo.validate_packaging(packaging_source, target_inventory[key])
    if rust or requested or wasm:
        for channel in ((proof.STABLE, proof.NIGHTLY) if wasm else (proof.STABLE,)):
            tc = proof.toolchain_dir(channel)
            paths.update(proof.files(tc))
            directories.append(tc / "share/doc/rust")
        paths.update(proof.files(proof.cargo_home() / "registry"))
        for path in (proof.cargo_home() / "bin/rustup", PREFIX / "bin/cargo-zigbuild"):
            if path.is_file():
                paths.add(path.resolve())
        directories += [PREFIX / "sources/cargo-zigbuild", proof.cargo_home() / "registry/src"]
        rustup = os.environ.get("BARRY_RUSTUP") or shutil.which("rustup")
        if rustup:
            paths.add(native_tools.executable(rustup).resolve())
    if wasm or browser:
        from browser_runtime import resolve_node
        paths.add(resolve_node())
        paths.update(installed_files(ROOT / "tools/browser/node_modules"))
        paths.update((ROOT / "tools/browser/package.json", ROOT / "tools/browser/package-lock.json"))
        directories.append(ROOT / "tools/browser/node_modules")
        if wasm:
            paths.update(proof.files(ROOT / ".tools/wasm-bindgen"))
            directories.append(PREFIX / "sources/wasm-bindgen-cli")
        if browser:
            from browser_runtime import RECIPE_PATH, RECEIPT_PATH
            paths.update((RECIPE_PATH, RECEIPT_PATH))
    jdk = None
    if java:
        jdk = proof.java_home()
        mvn = proof.maven_executable()
        paths.add(mvn)
        home = maven_home(mvn)
        directories.extend((home, jdk))
        paths.update(installed_files(home))
        paths.update(installed_files(jdk))
        paths.update(proof.maven_prerequisites(repository))
    python_packages = {}
    python_notices = set()
    if python:
        try:
            from packaging.requirements import Requirement
        except ImportError as error:
            raise ValueError("missing Python packaging metadata support; explicitly provision --python in the selected venv") from error
        paths.update(proof.python_interpreter_paths())
        expected_python = {name: pin["version"] for name, pin in pins["python_packaging"].items()}
        pending = list(expected_python)
        while pending:
            name = pending.pop()
            try:
                distribution = importlib.metadata.distribution(name)
            except importlib.metadata.PackageNotFoundError as error:
                raise ValueError(f"missing Python packaging dependency {name}; explicitly provision --python in the selected venv") from error
            canonical = distribution.metadata["Name"]
            if canonical in python_packages:
                continue
            if name in expected_python and distribution.version != expected_python[name]:
                raise ValueError(f"Python package version changed: {name}")
            python_packages[canonical] = distribution.version
            for entry in distribution.files or ():
                path = Path(distribution.locate_file(entry))
                if path.is_file() and path.suffix != ".pyc":
                    paths.add(path.resolve())
                    if (path.name.upper().startswith(("LICENSE", "LICENCE", "NOTICE", "COPYING", "COPYRIGHT"))
                            or any(part.lower() in ("licenses", "licences") for part in path.parts)):
                        python_notices.add(path.resolve())
            for dependency in distribution.requires or ():
                requirement = Requirement(dependency)
                if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                    pending.append(requirement.name)
    notices = notice_paths(directories)
    notices.update(python_notices)
    # The entire Darwin declaration/header closure is recorded by path, rather
    # than assuming a top-level compiler LICENSE covers APSL/BSD/vendor stubs.
    declarations = {}
    zig = Path(os.environ.get("BARRY_ZIG", PREFIX / "zig/zig"))
    if requested and any(key.startswith(("macos-", "linux-")) for key in requested):
        for relative in ("lib/libc/darwin", "lib/libc/include/any-macos-any",
                         "lib/libc/include/aarch64-macos-any", "lib/libc/include/x86_64-macos-any"):
            directory = zig.parent / relative
            files = proof.files(directory) if directory.is_dir() else ()
            paths.update(files)
            declarations.update(proof.inventory(files))
    paths.update(notices)
    files = proof.inventory(paths)
    if lipo_custody is not None:
        files.update(llvm_lipo.file_inventory(llvm_lipo.projected_files(lipo_custody)))
        files[llvm_lipo.DOCUMENT] = packaging_source["provenance"]
        llvm_lipo.validate_packaging(packaging_source, files)
    # Do not roll superseded dependencies and notices into a new provisioning
    # recipe. save_lock archives the previous receipt without modifying its tools.
    recipe = "tools/native-provision.json"
    if old.get("files", {}).get(recipe) not in (None, files.get(recipe)):
        old = {}
    if old and old.get("host") in (None, host):
        import android_ndk
        retired_jdks = android_ndk.retired_jdk_roots(old, ROOT, jdk) if jdk is not None else set()
        for name, facts in old.get("files", {}).items():
            path = Path(name) if Path(name).is_absolute() else ROOT / name
            if path.is_relative_to(maven_products):
                continue
            if android_ndk.legacy_jdk_file(path) or any(path.is_relative_to(home) for home in retired_jdks):
                continue
            if name not in files and (path.is_file() or path.is_symlink()) and proof.facts(path) == facts:
                files[name] = facts
        old = {**old, "notices": native_tools.general_notices(old, root=ROOT)}
        retained = retained_scope(old, files)
        target_inventory = {**retained["targets"], **target_inventory}
        declarations = {**retained["darwin_declarations"], **declarations}
        notices.update(Path(name) if Path(name).is_absolute() else ROOT / name
                       for name in retained["notices"])
        if packaging_source is None:
            packaging_source = retained["packaging_source"]
        if android_execution is None:
            android_execution = retained["android_host_execution"]
    archives = {}
    selected = host_pins(pins)
    for name, pin in selected.items():
        path = PREFIX / "downloads" / pin["url"].rsplit("/", 1)[1]
        if path.is_file():
            verify(path, pin)
            archives[name] = {"path": str(path), **proof.facts(path), "url": pin["url"],
                              "checksum_source": pin.get("checksum_source", pin["url"])}
    if python:
        for name, pin in pins["python_packaging"].items():
            path = PREFIX / "downloads" / pin["url"].rsplit("/", 1)[1]
            if not path.is_file():
                raise ValueError(f"pinned packaging wheel missing: {path}; explicitly provision --scope python")
            verify(path, pin)
            archives["python-" + name] = {"path": str(path), **proof.facts(path),
                                         "url": pin["url"], "checksum_source": pin["url"]}
    if ndk_archive:
        verify(ndk_archive, selected["ndk"])
        archives["ndk"] = {"path": str(ndk_archive.resolve()), **proof.facts(ndk_archive),
                           "url": selected["ndk"]["url"], "acquisition": "authorized supplied local archive"}
    rust_archives = {}
    if rust or requested or wasm:
        for channel in ((proof.STABLE, proof.NIGHTLY) if wasm else (proof.STABLE,)):
            manifest_pin = pins["rust_manifests"][channel]
            manifest_path = PREFIX / "downloads" / manifest_pin["url"].rsplit("/", 1)[1]
            if not manifest_path.is_file():
                continue
            verify(manifest_path, manifest_pin)
            entries = {"manifest": {"path": str(manifest_path), **manifest_pin}}
            manifest = tomllib.loads(manifest_path.read_text())
            for package in manifest["pkg"].values():
                for entry in package.get("target", {}).values():
                    if "xz_url" not in entry:
                        continue
                    archive = PREFIX / "downloads" / entry["xz_url"].rsplit("/", 1)[1]
                    if archive.is_file():
                        archive_pin = {"url": entry["xz_url"], "sha256": entry["xz_hash"]}
                        verify(archive, archive_pin)
                        entries[archive.name] = {"path": str(archive), **proof.facts(archive), "url": entry["xz_url"]}
            rust_archives[channel] = entries
    versions = {name: pin["version"] for name, pin in selected.items() if name in archives}
    # HostTools performs the live target-specific checks even for externally
    # supplied toolchains, so their pinned versions also belong in this lock.
    if requested:
        definitions = native_tools.targets()
        families = {definitions[key]["family"] for key in requested}
        names = set()
        if "zig" in families or any(key.startswith("macos-") for key in requested):
            names.update(("zig", "cargo-zigbuild"))
        if "mingw" in families:
            names.add("llvm-mingw")
        if "android" in families:
            names.add("ndk")
        versions.update({name: selected[name]["version"] for name in names})
    versions = {**old.get("versions", {}), **versions}
    versions.pop("llvm-lipo", None)
    if packaging_source is not None:
        versions["llvm-lipo"] = packaging_source["custody"]["version"]
    setup = ndk_setup or old.get("ndk_setup")
    if setup is not None and (not isinstance(setup, dict) or setup.get("host_execution") != android_execution):
        if ndk_setup is not None:
            raise ValueError("Android compatibility changed between NDK setup and provisioning record")
        setup = None
    lock = {"schema_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
            "host": host, "scope": scope, "target_scope": list(requested),
            "versions": versions, "rust": proof.STABLE,
            "files": files, "targets": target_inventory,
            "notices": sorted(str(path) for path in notices), "archives": archives,
            "rust_archives": rust_archives,
            "python_packages": python_packages,
            "darwin_declarations": declarations, "declaration_provenance": pins["declaration_provenance"],
            "packaging_source": packaging_source,
            "android_host_execution": android_execution,
            "ndk_setup": setup if android_execution is not None else None,
            "sdks": {}, "sdk_acquisition": "Android-selected pinned NDK and package-required agreement only; no Apple SDK",
            "evidence": "unsigned local consistency evidence; not a redistribution license or publisher signature"}
    if lipo_custody is None:
        save_lock(destination, lock)
    else:
        document = ROOT / llvm_lipo.DOCUMENT
        previous_bytes = document.read_bytes() if document.is_file() else None
        save_record(document, llvm_lipo.document_bytes(lipo_custody))
        try:
            save_lock(destination, lock)
        except BaseException:
            if previous_bytes is None:
                document.unlink()
            else:
                save_record(document, previous_bytes)
            raise


def main():
    """Select acquisitions explicitly; no flag means no mutation or network."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=SCOPES, help="explicit clean-clone acquisition of exactly this build prerequisite closure")
    parser.add_argument("--install-tools", action="store_true", help="explicitly fetch pinned selected native cross-tools")
    parser.add_argument("--ndk-archive", type=Path, help="optional authenticated offline NDK27.2 host ZIP")
    parser.add_argument("--rust-std", action="store_true", help="explicitly acquire pinned compiler/std/Cargo-cache closure")
    parser.add_argument("--python", action="store_true", help="explicitly install pinned Python packaging dependencies into current venv")
    parser.add_argument("--maven", action="store_true", help="explicitly fetch pinned Maven and external plugin/dependency closure")
    parser.add_argument("--browser", action="store_true", help="explicit locked npm and pinned Playwright engine acquisition/authentication")
    parser.add_argument("--record", action="store_true", help="authenticate installed scope without acquisition unless other actions are selected")
    args = parser.parse_args()
    if not any((args.scope, args.install_tools, args.ndk_archive, args.rust_std, args.python, args.maven, args.browser, args.record)):
        parser.error("choose --scope or explicit acquisition/record actions")
    pins = json.loads((ROOT / "tools/native-provision.json").read_text(), object_pairs_hook=proof._unique_object)
    scope = args.scope or "native"
    # --scope --record is an offline authentication-only action; acquisition can
    # still be explicitly added with the legacy flags. --scope alone bootstraps.
    bootstrap = args.scope is not None and not args.record
    with feedback.step(f"Checking {scope} provisioning prerequisites", live=True):
        requested, lipo_custody = preflight(scope, args, pins)
    wasm = (bootstrap or args.rust_std) and scope in ("wasm", "flutter", "all")
    rust = bootstrap or args.rust_std
    java = bootstrap and scope in ("java", "android", "all") or args.maven
    python = bootstrap and scope in ("python", "all") or args.python
    if rust:
        with feedback.step("Preparing pinned Rust toolchains and target libraries", live=True):
            provision_rust(pins, requested, wasm=wasm)
    ndk_setup = None
    if any(key.startswith("android-") for key in requested) and (bootstrap or args.install_tools or args.ndk_archive):
        import android_ndk
        with feedback.step("Preparing the official Android NDK and required agreement", live=True):
            ndk_setup = android_ndk.ensure(pins, requested, archive=args.ndk_archive)
    if bootstrap or args.install_tools:
        with feedback.step("Preparing selected native cross-compilation tools", live=True):
            provision_native_tools(pins, requested)
    if wasm:
        with feedback.step("Preparing Wasm binding tools and packages", live=True):
            install_crate(pins, "wasm-bindgen-cli", ROOT / ".tools/wasm-bindgen/bin/wasm-bindgen", ROOT / ".tools/wasm-bindgen")
            if not args.browser:
                provision_node_packages()
    if java:
        with feedback.step("Preparing Maven and offline Java dependencies", live=True):
            provision_maven(pins, android=scope == "android")
    if python:
        with feedback.step("Preparing pinned Python dependencies", live=True):
            provision_python(pins)
    if args.browser:
        from browser_runtime import provision_browser
        with feedback.step("Preparing pinned browser packages and engines", live=True):
            provision_browser()
    if bootstrap or args.record:
        with feedback.step("Recording authenticated provisioning custody", live=True):
            record(pins, scope, requested, rust=rust or scope in ("rust", "rust-host-only"),
                   wasm=wasm or scope in ("wasm", "flutter", "all"),
                   java=java or scope in ("java", "android", "all"), python=python or scope in ("python", "all"),
                   browser=args.browser, ndk_archive=args.ndk_archive, ndk_setup=ndk_setup, lipo_custody=lipo_custody)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error
