#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Build fresh Barry products from this public source root.

Provisioning is separate except for selected Android NDK setup. One Build owns
exclusive staging, preflights its requested closure, records real commands,
seals exact inventories and atomically selects a successful publication.
Native recipes, binary audits and mobile packaging stay in their existing owners;
this module coordinates those products rather than adding another build graph.
"""
from __future__ import annotations

import sys

# Build/clean entrypoints must not create bytecode, especially during dry-run.
sys.dont_write_bytecode = True

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import redirect_stdout
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
from threading import Lock
import uuid

import rust_build_proof as proof
from build_clean import CleanError, build_lock, clean, clean_all
import build_feedback as feedback
from release_version import PYTHON_ARCHIVE_STEM, check_versions, java_api_baseline_name

ROOT = proof.ROOT

ALL_TARGETS = ("rust", "native", "java", "android", "wasm", "python", "desktop", "java-gui", "flutter")
ALL_BUILD_ORDER = ("native", "rust", *ALL_TARGETS[2:])
ALL_INPUTS = {
    "native": (), "wasm": (), "rust": ("native",), "java": ("native",),
    "android": ("native",), "python": ("native",), "desktop": ("native",),
    "java-gui": ("java",), "flutter": ("native", "wasm"),
}
# Android also uses Maven, but only to compile, with a separate output tree.
EXCLUSIVE_PRODUCTS = {"java", "java-gui"}


def write_json(path, value):
    """Create a new evidence object; collisions never overwrite prior evidence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def copy(source, destination):
    """Copy a required regular file once and preserve its source timestamps."""
    if source.is_symlink() or not source.is_file():
        raise RuntimeError(f"required regular build input/output missing: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    shutil.copystat(source, destination)


def executable(name):
    """Resolve an already-installed executable, never acquire one implicitly."""
    value = shutil.which(str(name))
    if value is None:
        raise RuntimeError(f"required packaging executable unavailable: {name}; provision it explicitly")
    return Path(value).resolve()


def host_key():
    """Select the build process's native product key, not a foreign target."""
    return proof.PRODUCER_TARGETS[proof.host_triple()]


def native_selection(value):
    """Parse explicit native product keys; iOS always denotes all three slices."""
    if value is None:
        return None
    from native_tools import JNI_PLATFORMS
    keys = value.split(",")
    allowed = JNI_PLATFORMS + ("ios",)
    if not keys or any(key not in allowed for key in keys) or len(set(keys)) != len(keys):
        raise ValueError("--native-targets requires distinct known keys: " + ",".join(allowed))
    return tuple(key for key in allowed if key in keys)


def rust_cargo_artifacts(output, release):
    """Select the feature-free dependency rlib and executable from Cargo's actual target artifacts."""
    artifacts = {}
    for line in output.splitlines():
        if not line.startswith("{"):
            continue
        message = json.loads(line)
        if message.get("reason") != "compiler-artifact":
            continue
        name = message["target"]["name"]
        if name == "barry":
            paths = [Path(path) for path in message["filenames"] if path.endswith(".rlib")]
            if message["features"] or len(paths) != 1:
                raise ValueError("Rust consumer dependency did not emit exactly one feature-free rlib")
            role, path = "rust_rlib", paths[0]
        elif name == "barry-consumer":
            role, path = "rust_consumer", Path(message["executable"])
        else:
            continue
        if (role in artifacts or path != path.resolve(strict=True) or not path.is_relative_to(release)
                or not path.is_file()):
            raise ValueError(f"invalid or duplicate Cargo artifact for {role}: {path}")
        artifacts[role] = path
    if set(artifacts) != {"rust_rlib", "rust_consumer"}:
        raise ValueError("Cargo omitted the Rust consumer executable or its standalone rlib")
    return artifacts


class Build:
    """One caller-owned release transaction; no shared mutable build products.

    Methods compile only their own declared prerequisites. Product reuse is
    confined to this Build, or to an explicitly authenticated native release.
    Only Android-selected entrypoints may bootstrap the pinned NDK and its
    required agreement. Failures retain logs/staging and old publication selection.
    """

    def __init__(self, release):
        """Retain an unstarted release and empty per-build caches without I/O."""
        self.release = Path(release)
        generation = self.release.name
        if generation in ("", ".", "..") or self.release != self.release.resolve():
            raise ValueError("build generation must be an absolute, normalized, non-symlink path")
        self.work_root = ROOT / "build/work" / generation
        self.log_root = ROOT / "build/logs" / generation
        self.transaction_root = ROOT / "build/transactions" / generation
        self.command_journals = {}
        self.cargo_jobs = None
        self.verification_workers = 1
        self.publications = []
        self.inputs = {}
        self.compiled_manifests = {}
        self.native_toolsets = {}
        self.java_library_products = None
        self.wasm_directory = None
        self.wasm_package_inventory = None
        self.flutter_inputs = None
        self.selected_targets = ()
        self.library_version = None
        self.rust_keys = ()
        self.rust_tools = None

    def capture(self, target):
        """Freeze independently enumerated source/assets/tools before compilation."""
        self.inputs[target] = {"sources": proof.inventory(proof.source_paths((target,), version=self.library_version)),
                               "assets": {} if target == "python" else proof.inventory(proof.asset_paths()),
                               "tools": self.rust_tool_inventory() if target == "rust" else proof.inventory(proof.tool_paths(target)),
                               "config": proof.execution_config(target)}

    def rust_tool_inventory(self):
        return {name: fact for key in self.rust_keys for name, fact in self.rust_tools.inventories[key].items()}

    def tools(self, keys):
        """Reuse an exact preflight toolset; never widen its requested target scope."""
        from native_tools import HostTools
        keys = tuple(keys)
        if keys not in self.native_toolsets:
            self.native_toolsets[keys] = HostTools(keys)
        return self.native_toolsets[keys]

    def preflight(self, selected, native_keys=None, *, rust_host_only=False):
        """Validate every selected prerequisite before the first compile or publish.

        Rust-only has no Java/browser/NDK/desktop dependency. Desktop needs only
        its host C product plus Python/Qt. Java requires the full JNI matrix;
        Android compiles only its two native ABIs and Java classes, without an
        installed Android SDK/Gradle application toolchain.
        """
        self.library_version = check_versions(ROOT)
        proof.host_triple()
        from native_build import authenticate_release
        from native_tools import ANDROID_PLATFORMS, DESKTOP_PLATFORMS, FLUTTER_IOS, FLUTTER_SHARED, IOS_SLICES, JNI_PLATFORMS
        self.selected_targets = tuple(selected)
        self.rust_keys = ((host_key(),) if rust_host_only else DESKTOP_PLATFORMS) if "rust" in selected else ()
        native = set()
        ios_slices = ()
        for target in selected:
            if target == "native":
                chosen = JNI_PLATFORMS + ("ios",) if native_keys is None else native_keys
                native.update(key for key in chosen if key != "ios")
                if "ios" in chosen:
                    ios_slices = IOS_SLICES
            elif target == "ios":
                ios_slices = IOS_SLICES
            elif target == "flutter":
                native.update(FLUTTER_SHARED)
                if not ios_slices:
                    ios_slices = FLUTTER_IOS
            elif target == "android":
                native.update(ANDROID_PLATFORMS)
            elif target in ("java", "java-gui"):
                native.update(JNI_PLATFORMS)
            elif target == "python":
                native.update(DESKTOP_PLATFORMS)
            elif target == "rust":
                native.update(self.rust_keys)
            elif target == "desktop":
                native.add(host_key())
        supplied = os.environ.get("BARRY_NATIVE_RELEASE")
        if supplied and native and not {"native", "ios", "flutter"}.intersection(selected):
            required = tuple(key for key in JNI_PLATFORMS if key in native)
            if self.selected_targets == ("rust",):
                authenticate_release(Path(supplied).resolve(), required=required, expected_version=self.library_version, exact=True)
            else:
                authenticate_release(Path(supplied).resolve(), required=required, expected_version=self.library_version)
            native.clear()
        ordered = tuple(key for key in JNI_PLATFORMS if key in native)
        if ios_slices:
            from native_tools import locked_lipo
            locked_lipo()
        if set(ordered) & set(ANDROID_PLATFORMS):
            import android_ndk
            pins = json.loads((ROOT / "tools/native-provision.json").read_text(),
                              object_pairs_hook=proof._unique_object)
            # A continued NDK setup may announce its updated provisioning
            # receipt. Stdout belongs exclusively to this build's proof rows.
            with redirect_stdout(sys.stderr):
                android_ndk.ensure(pins, ordered, continue_receipt=True)
        if ordered or ios_slices:
            chosen_tools = self.tools(ordered + ios_slices)
        else:
            chosen_tools = None
        if self.rust_keys:
            self.rust_tools = chosen_tools if chosen_tools is not None else self.tools(self.rust_keys)
        for target in selected:
            if target in ("native", "ios"):
                continue
            scopes = ("wasm", "wasm-threads") if target == "wasm" else (target,)
            for scope in scopes:
                self.capture(scope)
        if any(target in selected for target in ("java", "java-gui", "android")):
            jdk = proof.java_home()
            command = [str(jdk / "bin/javac"), "-version"]
            with feedback.command(command):
                output = subprocess.check_output(command, text=True, stderr=subprocess.STDOUT)
            major = int(output.split()[1].split(".")[0])
            if major < 17:
                raise ValueError("Java compilation requires JDK17+; set JAVA_HOME (output remains Java8-compatible)")
            command = [str(proof.maven_executable()), "-version"]
            with feedback.command(command):
                version = subprocess.check_output(command, env=dict(os.environ, JAVA_HOME=str(jdk)), text=True)
            if "Apache Maven 3.10.0" not in version:
                raise ValueError("explicitly provision Maven3.10.0 before building")
        if "wasm" in selected or "flutter" in selected:
            from browser_runtime import resolve_node
            resolve_node()
            bindgen = ROOT / ".tools/wasm-bindgen/bin/wasm-bindgen"
            command = [str(bindgen), "--version"]
            with feedback.command(command):
                version = subprocess.check_output(command, text=True).strip()
            if version != "wasm-bindgen 0.2.130":
                raise ValueError("explicitly provision wasm-bindgen0.2.130 before building")
        if "desktop" in selected:
            for distribution, version in (("PyInstaller", "6.16.0"), ("PySide6", "6.12.0"), ("Pillow", "13.0.0")):
                try:
                    actual = importlib.metadata.version(distribution)
                except importlib.metadata.PackageNotFoundError as error:
                    raise ValueError(f"{distribution}{version} missing; explicitly provision --scope desktop --python") from error
                if actual != version:
                    raise ValueError(f"desktop requires {distribution}=={version}, found {actual}; explicitly provision it")

    def python(self):
        """Build the source archive and embed the selected desktop libraries in six wheels."""
        import check_release
        import package_python
        from native_tools import DESKTOP_PLATFORMS

        native = self.native_release(DESKTOP_PLATFORMS)
        work = self.workspace("python")
        exported = work / "source"
        check_release.export(exported, check_release.audit(), staging=True)
        archives = work / "archives"
        products = self.release / "python/products/python"
        products.mkdir(parents=True)
        self.run([sys.executable, "-m", "build", "--no-isolation", "--outdir", archives, exported],
                 self.python_environment(), "build.log", lane="python", purpose="package")
        version = self.library_version
        template = archives / f"{PYTHON_ARCHIVE_STEM}-{version}-py3-none-any.whl"
        sdist = f"{PYTHON_ARCHIVE_STEM}-{version}.tar.gz"
        if {path.name for path in archives.iterdir()} != {template.name, sdist}:
            raise ValueError("Python packaging produced unexpected or missing template wheel/sdist members")
        copy(archives / sdist, products / sdist)
        package_python.assemble(template, native, products, version)
        expected = {Path(name).name for name in proof.artifact_roles("python", version=self.library_version).values()}
        if {path.name for path in products.iterdir()} != expected:
            raise ValueError("Python packaging produced unexpected or missing wheel/sdist members")
        return self.seal("python", work)

    def python_environment(self):
        """Keep packaging independent of compiler state and dependency acquisition."""
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL"):
            env.pop(key, None)
        env.update(PIP_NO_INDEX="1", PYTHONNOUSERSITE="1")
        return env

    def environment(self, channel, work):
        """Build with fixed code generation and offline, project-local caches.

        Inherited compiler/VM injection settings are removed. Native recipes may
        set SDKROOT to the empty cargo-zigbuild discovery opt-out, never an Apple
        SDK path. Consumer application linking is a separate operation.
        """
        tc = proof.toolchain_dir(channel)
        env = os.environ.copy()
        for key in tuple(env):
            if (key.startswith(("CARGO_PROFILE_", "CARGO_TARGET_", "CARGO_BUILD_")) and key != "CARGO_BUILD_JOBS") or key in {
                "RUSTFLAGS", "RUSTDOCFLAGS", "CARGO_ENCODED_RUSTFLAGS", "CARGO_ENCODED_RUSTDOCFLAGS",
                "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER", "RUSTC", "RUSTDOC", "RUSTC_BOOTSTRAP",
                "RUSTUP_TOOLCHAIN", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS",
                "SDKROOT", "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET", "IPHONEOS_DEPLOYMENT_TARGET",
                "BARRY_REAL_ZIG", "BARRY_ZIG_LINK_LOGS", "BARRY_ZIG_LINK_TARGET",
            }:
                env.pop(key, None)
        env.update(CARGO_HOME=str(proof.cargo_home()), RUSTUP_HOME=str(proof.rustup_home()),
                   RUSTUP_AUTO_INSTALL="0", CARGO_NET_OFFLINE="true", CARGO_TERM_COLOR="never",
                   CARGO_TARGET_DIR=str(work / "cargo"), RUSTC=str(tc / "bin/rustc"),
                   RUSTDOC=str(tc / "bin/rustdoc"), RUSTUP_TOOLCHAIN=channel,
                   CARGO_PROFILE_RELEASE_OPT_LEVEL="3", CARGO_PROFILE_RELEASE_DEBUG_ASSERTIONS="false",
                   RUSTFLAGS="", CARGO_INCREMENTAL="0",
                   PATH=os.pathsep.join((str(tc / "bin"), str(proof.cargo_home() / "bin"), env.get("PATH", ""))))
        if self.cargo_jobs is not None:
            env["CARGO_BUILD_JOBS"] = self.cargo_jobs
        return env

    def run(self, args, env, log, *, lane, purpose):
        """Execute and retain one real command; never fabricate compiler success."""
        if (not lane or Path(lane).is_absolute() or Path(lane).as_posix() != lane
                or any(part in (".", "..") for part in Path(lane).parts)
                or not log or Path(log).name != log or log in (".", "..")
                or purpose not in ("compile", "tool-version", "package", "verify")):
            raise ValueError("invalid command lane, log name or purpose")
        log = self.log_root / lane / log
        if log != log.resolve():
            raise ValueError(f"command log must not traverse symlinks: {log}")
        command = [str(arg) for arg in args]
        with feedback.command(command):
            result = subprocess.run(command, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("x", encoding="utf-8") as stream:
                stream.write(result.stdout)
            relative_log = log.relative_to(ROOT)
            # Each top-level lane has one writer. Dependent products read its
            # evidence only after that producer finishes.
            key = lane.partition("/")[0]
            cargo_action = (len(command) > 1 and
                            ((Path(command[0]).name == "cargo" and command[1] in ("build", "rustc"))
                             or (Path(command[0]).name == "cargo-zigbuild" and command[1] == "zigbuild")))
            if purpose == "compile" and cargo_action:
                manifests = self.compiled_manifests.setdefault(key, set())
                for line in result.stdout.splitlines():
                    try:
                        message = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(message, dict) and message.get("reason") == "compiler-artifact":
                        manifests.add(Path(message["manifest_path"]).resolve())
            recorded = {key: env[key] for key in sorted(env) if key.startswith(("CARGO_PROFILE_", "CARGO_TARGET_")) or key in {
                "CARGO_HOME", "CARGO_BUILD_JOBS", "RUSTUP_HOME", "RUSTUP_AUTO_INSTALL", "CARGO_NET_OFFLINE", "CARGO_TARGET_DIR",
                "CARGO_INCREMENTAL", "RUSTC", "RUSTDOC", "RUSTUP_TOOLCHAIN", "RUSTFLAGS", "SDKROOT",
                "MACOSX_DEPLOYMENT_TARGET", "IPHONEOS_DEPLOYMENT_TARGET", "JAVA_HOME", "CARGO_ZIGBUILD_ZIG_PATH",
                "BARRY_REAL_ZIG", "BARRY_ZIG_LINK_LOGS", "BARRY_ZIG_LINK_TARGET", "QEMU_LD_PREFIX"}}
            self.command_journals.setdefault(key, []).append(
                {"command": command, "log": str(relative_log), "exit_code": result.returncode,
                 "environment": recorded, "lane": lane, "purpose": purpose})
            if result.returncode:
                raise RuntimeError(f"build command failed ({result.returncode}); retained log: {log}\n{result.stdout[-8000:]}")
            return result.stdout

    def commands_for(self, lanes):
        """Merge lane journals in caller-specified order, never completion order."""
        return [row for lane in lanes for row in self.command_journals.get(lane, ())]

    def manifests_for(self, lane):
        """Return the sorted actual Cargo closure for one compiled lane."""
        if lane not in self.compiled_manifests:
            raise RuntimeError(f"missing actual compiled dependency metadata: {lane}")
        return sorted(self.compiled_manifests[lane])

    def workspace(self, name):
        """Allocate a fresh staging directory; repeated compilation is a bug."""
        work = self.work_root / name
        if not name or Path(name).name != name or name in (".", "..") or work != work.resolve():
            raise ValueError(f"invalid or symlinked build lane: {name}")
        work.mkdir(parents=True, exist_ok=False)
        return work

    def notices(self, target):
        """Collect actual compiled dependencies and compiler-library notices."""
        result = {}
        for path in proof.asset_paths():
            if path.parent.name != "assets":
                result[f"notices/barry/{path.name}"] = path
        channels = (proof.STABLE, proof.NIGHTLY) if target.startswith("wasm") else (proof.STABLE,)
        for channel in channels:
            tc = proof.toolchain_dir(channel)
            for path in proof.files(tc / "share/doc/rust"):
                rel = path.relative_to(tc / "share/doc/rust")
                if rel.parts[0] == "licenses" or path.name in ("COPYRIGHT-library.html", "LICENSE-APACHE", "LICENSE-MIT", "COPYRIGHT"):
                    result[f"notices/rust/{channel}/{rel}"] = path
        registry = proof.cargo_home() / "registry/src"
        scope = "wasm" if target.startswith("wasm") else target
        for manifest in self.manifests_for(scope):
            if manifest.parent.is_relative_to(registry):
                for path in proof.files(manifest.parent):
                    if path.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT")):
                        result[f"notices/crates/{manifest.parent.name}/{path.relative_to(manifest.parent)}"] = path
        if not any(Path(name).name == "COPYRIGHT-library.html" for name in result):
            raise RuntimeError("pinned Rust copyright inventory unavailable")
        return result

    def stage_notices(self, target, destination):
        """Attach the notice closure to an independently usable product."""
        for name, source in self.notices(target).items():
            copy(source, destination / name)

    def rust(self):
        """Cross-build standalone Rust and C/C++ controls against one native sibling."""
        from native_build import linux_link_records, read_json, stage_toolchain_notices
        from native_tools import desktop_link_flags

        keys, tools = self.rust_keys, self.rust_tools
        native = self.native_release(keys)
        host = proof.host_triple()
        self.rust_build_info = {"producer": host, "scope": "host-only" if len(keys) == 1 else "desktop",
                                "targets": list(keys), "variants": {},
                                "native_manifest": proof.facts(native / "native-manifest.json")}
        products = self.release / "rust/products"
        products.mkdir(parents=True)
        work = self.workspace("rust")
        for key in keys:
            definition = tools.definitions[key]
            triple, family = definition["triple"], definition["family"]
            lane = f"rust/{key}"
            variant_work = work / key
            variant_work.mkdir()
            env = tools.environment(self, variant_work, key, executable=True)
            if family == "mingw":
                cargo, target = [tools.cargo, "build"], triple
            else:
                cargo = [tools.zigbuild, "zigbuild"]
                target = f"{triple}.{definition['minimum']}" if family == "zig" else triple
            output = self.run([*cargo, "--release", "--locked", "--offline",
                               "--message-format=json-render-diagnostics", "--target", target,
                               "-p", "barry-consumer"], env, "build.log", lane=lane, purpose="compile")
            variant = products / key
            names = proof.rust_variant_roles(key)
            for role, source in rust_cargo_artifacts(output, variant_work / "cargo" / triple / "release").items():
                copy(source, variant / names[role])
            sibling = native / key
            flags = read_json(sibling / "link-settings.json")["native_static_libs"]
            static = [sibling / ("barry-static.lib" if family == "mingw" else "libbarry.a"),
                      *desktop_link_flags(key, flags)]
            header = "-I" + str(sibling)
            cc = tools.desktop_driver(key, env)
            for mode in ("static", "shared"):
                extra = [] if mode == "static" else ["-DBARRY_CONSUMER_SHARED"]
                link = static if mode == "static" else ["-ldl"] if family == "zig" else []
                self.run([*cc, "-O2", "-std=c11", header, *extra, ROOT / "tools/consumers/c/barry_consumer.c",
                          *link, "-o", variant / names[f"c_{mode}_consumer"]], env, f"c-{mode}.log",
                         lane=lane, purpose="compile")
            self.run([*tools.desktop_driver(key, env, cpp=True), "-O2", "-std=c++17", header,
                      ROOT / "tools/consumers/cpp/barry_smoke.cpp", *static, "-o", variant / names["cpp_smoke"]],
                     env, "cpp.log", lane=lane, purpose="compile")
            for role, name in names.items():
                (variant / name).chmod(0o644 if role == "rust_rlib" else 0o755)
            self.rust_build_info["variants"][key] = {
                "triple": triple, "tools": tools.inventories[key], "provisioning": tools.provisioning[key],
                "rustflags": env["RUSTFLAGS"], "native_receipt": proof.facts(sibling / "build.json"),
                "audits": proof.rust_variant_audits(variant, key),
            }
            if family == "zig":
                self.rust_build_info["variants"][key]["linux_links"] = linux_link_records(
                    variant_work / "linker-logs")
        self.stage_notices("rust", products)
        stage_toolchain_notices(tools, products)
        copy(ROOT / "LICENSE", products / "LICENSE")
        return self.seal("rust", work)

    def native(self, include_ios=True, keys=None):
        """Compile an exact matrix/subset; raw native compilation never needs Maven."""
        from native_build import NativeBuild
        self.native_directory = NativeBuild(self, include_ios=include_ios, keys=keys).build()
        return self.native_directory / "native-manifest.json"

    def stage_flutter_native(self):
        """Use current native outputs when available, never external sibling products."""
        from native_build import NativeBuild
        from native_tools import FLUTTER_SHARED
        native = getattr(self, "native_directory", None)
        if native is not None:
            if native != self.release / "native/products/native" or "native" not in self.selected_targets:
                raise ValueError("Flutter requires transaction-owned native inputs")
            return native
        return NativeBuild(self, keys=FLUTTER_SHARED, flutter_only=True).stage_flutter()

    def native_release(self, required):
        """Reuse only this build's products or an explicit current native receipt."""
        from native_build import authenticate_release
        directory = getattr(self, "native_directory", None)
        if directory is None and os.environ.get("BARRY_NATIVE_RELEASE"):
            supplied = Path(os.environ["BARRY_NATIVE_RELEASE"]).resolve(strict=True)
            exact = self.selected_targets == ("rust",)
            authenticated = authenticate_release(supplied, required=required, expected_version=self.library_version, exact=exact)
            directory = self.release / "native/products/native"
            shutil.copytree(supplied, directory, symlinks=True)
            if authenticate_release(directory, required=required, expected_version=self.library_version, exact=exact) != authenticated:
                raise ValueError("supplied native release changed during staging")
            self.native_directory = directory
        if directory is not None:
            authenticate_release(directory, required=required, expected_version=self.library_version)
            return directory
        self.native(include_ios=False, keys=required)
        return self.native_directory

    def ios(self):
        """Build all three static slices and the portable unsigned XCFramework."""
        return self.native(include_ios=True, keys=())

    def maven(self, project, work, name, extra=(), *, goals=("clean", "install"), purpose="compile"):
        """Run one offline lifecycle; install already includes test and verify.

        Requesting both verify and install repeats packaging in one invocation,
        which attempts to attach source/Javadoc artifacts twice.
        """
        env = self.environment(proof.STABLE, work)
        env["JAVA_HOME"] = str(proof.java_home())
        mvn = proof.maven_executable()
        version = self.run([mvn, "-version"], env, name + ".version", lane=work.name, purpose="tool-version")
        if "Apache Maven 3.10.0" not in version:
            raise ValueError("native Java packaging requires pinned Maven3.10.0")
        self.run([mvn, "-B", "-o", "-f", ROOT / project / "pom.xml", *goals,
                  "-Dmaven.repo.local=" + str(proof.maven_repository()),
                  "-Dbarry.python=" + sys.executable,
                  "-Dbarry.build.directory=" + str(work / "maven" / project),
                  *extra], env, name, lane=work.name, purpose=purpose)

    def check_java_api(self, jar: Path, lane: str) -> None:
        """Compare the compiled delivery surface with its checked-in release contract."""
        pom = ROOT / "src/java/pom.xml"
        baseline = ROOT / "src/java/api" / java_api_baseline_name(self.library_version)
        self.run([sys.executable, ROOT / "tools/java_api_baseline.py", "check",
                  "--jar", jar, "--pom", pom, "--baseline", baseline,
                  "--javap", proof.java_home() / "bin/javap"],
                 self.python_environment(), "api-baseline.log", lane=lane, purpose="verify")

    def java_library(self):
        """Compile once, assemble five runtimes and install their consumer artifacts."""
        if self.java_library_products is not None:
            return self.java_library_products
        from native_tools import JNI_PLATFORMS
        pom = ROOT / "src/java/pom.xml"
        version = self.library_version
        directory = self.native_release(JNI_PLATFORMS)
        work = self.workspace("java")
        maven_output = work / "maven/src/java"
        self.maven("src/java", work, "build.log",
                   ["-Dbarry.native.scope=full", "-Dbarry.native.release=" + str(directory)],
                   goals=("clean", "package"))
        variant_root = work / "variants"
        self.run([sys.executable, ROOT / "tools/package_java.py",
                  "--classes", maven_output / "classes", "--release", directory,
                  "--sources", maven_output / f"barry-all-{version}-sources.jar",
                  "--javadoc", maven_output / f"barry-all-{version}-javadoc.jar",
                  "--pom", pom, "--output", variant_root],
                 self.python_environment(), "package.log", lane="java", purpose="package")
        self.check_java_api(variant_root / "all/barry-all.jar", "java")
        host = {"Darwin": "macos", "Linux": "linux"}[platform.system()]
        self.maven("src/java", work, "osgi.log", [
            "-Dbarry.bundle.path=" + str(variant_root / "all/barry-all.jar"),
            "-Dbarry.bundle.host.path=" + str(variant_root / host / f"barry-{host}.jar"),
        ], goals=("surefire:test@osgi-bundle-smoke",), purpose="verify")
        env = dict(os.environ, JAVA_HOME=str(proof.java_home()))
        for variant in ("all", "android", "linux", "macos", "windows"):
            self.run([proof.maven_executable(), "-B", "-o",
                      "org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file",
                      "-Dmaven.repo.local=" + str(proof.maven_repository()),
                      "-Dfile=" + str(variant_root / variant / f"barry-{variant}.jar"),
                      "-DpomFile=" + str(variant_root / variant / "pom.xml"),
                      "-Dsources=" + str(variant_root / "common/barry-sources.jar"),
                      "-Djavadoc=" + str(variant_root / "common/barry-javadoc.jar")],
                     env, f"install-{variant}.log", lane="java", purpose="package")
        self.java_library_products = variant_root
        return self.java_library_products

    def java(self):
        """Stage the runtime variants, common attachments and protocol consumer."""
        library = self.java_library()
        work = self.work_root / "java"
        products = self.release / "java/products"
        shutil.copytree(library, products)
        self.maven("tools/consumers/java", work, "consumers.log")
        version = self.library_version
        roles = proof.artifact_roles("java", version=version)
        copy(work / f"maven/tools/consumers/java/barry-consumers-{version}.jar", products / roles["java_consumer_jar"])
        copy(library / roles["java_jar"], products / roles["java_consumer_library"])
        return self.seal("java", work)

    def java_gui(self):
        """Build Swing against the installed complete library, never an Android JAR."""
        library = self.java_library()
        work = self.workspace("java-gui")
        self.maven("apps/barry-java-gui", work, "build.log")
        products = self.release / "java-gui/products"
        version = self.library_version
        roles = proof.artifact_roles("java-gui", version=version)
        copy(work / f"maven/apps/barry-java-gui/barry-java-gui-{version}.jar", products / roles["java_gui_jar"])
        copy(library / "all/barry-all.jar", products / roles["java_gui_library"])
        return self.seal("java-gui", work)

    def android(self):
        """Compile Android-scoped Java classes and package AAR/Prefab, without install."""
        from native_build import authenticate_release
        from native_tools import ANDROID_PLATFORMS
        from zipfile import ZipFile
        directory = self.native_release(ANDROID_PLATFORMS)
        work = self.workspace("android")
        self.maven("src/java", work, "build.log", ["-Dbarry.native.scope=android", "-Dbarry.native.release=" + str(directory)],
                   goals=("clean", "compile"))
        products = self.release / "android/products/android"
        aar = products.parent / proof.artifact_roles("android", version=self.library_version)["android_aar"]
        self.run([sys.executable, ROOT / "tools/package_android.py", "--classes", work / "maven/src/java/classes",
                  "--release", directory, "--output", aar],
                 self.environment(proof.STABLE, work), "package.log", lane="android", purpose="package")
        classes = work / "android-api.jar"
        with ZipFile(aar) as archive, archive.open("classes.jar") as source, classes.open("xb") as output:
            shutil.copyfileobj(source, output)
        self.check_java_api(classes, "android")
        for key in ANDROID_PLATFORMS:
            shutil.copytree(directory / key, products / "native" / key)
            if proof.inventory(proof.files(directory / key), directory / key) != proof.inventory(proof.files(products / "native" / key), products / "native" / key):
                raise ValueError("Android raw artifact changed during packaging")
        authenticate_release(directory, required=ANDROID_PLATFORMS, expected_version=self.library_version)
        return self.seal("android", work)

    def stage_wasm(self):
        """Compile and package both browser modes once without selecting a product."""
        if self.wasm_directory is not None:
            return self.wasm_directory
        from browser_runtime import resolve_node
        work = self.workspace("wasm")
        bindgen = ROOT / ".tools/wasm-bindgen/bin/wasm-bindgen"
        version = self.run([bindgen, "--version"], self.environment(proof.STABLE, work),
                           "bindgen-version.log", lane="wasm", purpose="tool-version")
        if version.strip() != "wasm-bindgen 0.2.130":
            raise RuntimeError(f"expected wasm-bindgen 0.2.130, got {version.strip()}")
        for mode, channel in (("serial", proof.STABLE), ("threads", proof.NIGHTLY)):
            mode_work = work / mode
            mode_work.mkdir()
            env = self.environment(channel, mode_work)
            extra = []
            if mode == "threads":
                env["RUSTFLAGS"] = " ".join(proof.THREAD_FLAGS)
                extra = ["-Zbuild-std=panic_abort,std", "--features", "threads"]
            self.run([proof.toolchain_dir(channel) / "bin/cargo", "build", "--release", "--locked", "--offline",
                      "--message-format=json-render-diagnostics", "--target", "wasm32-unknown-unknown", "-p", "barry-wasm", *extra],
                     env, "build.log", lane=f"wasm/{mode}", purpose="compile")
            self.run([bindgen, "--target", "web", "--out-dir", mode_work / "bindgen", "--out-name", "barry_wasm",
                      mode_work / "cargo/wasm32-unknown-unknown/release/barry_wasm.wasm"],
                     env, "bindgen.log", lane=f"wasm/{mode}", purpose="package")
        notices = self.notices("wasm-threads")
        manifest = work / "notices.json"
        write_json(manifest, {"files": [{"source": str(source), "destination": name, "sha256": proof.facts(source)["sha256"]}
                                       for name, source in sorted(notices.items())]})
        output = self.release / "wasm/products/wasm"
        result = self.run([resolve_node(), ROOT / "tools/package_browser.mjs", "--serial-dir", work / "serial/bindgen",
                           "--threads-dir", work / "threads/bindgen", "--output", output, "--notices-manifest", manifest],
                          self.environment(proof.STABLE, work), "package.log", lane="wasm", purpose="package")
        packaged = json.loads(result, object_pairs_hook=proof._unique_object)
        self.wasm_package_inventory = {row["path"]: row["sha256"] for row in packaged["files"]}
        if Path(packaged["output"]) != output or len(packaged["files"]) != len(self.wasm_package_inventory):
            raise ValueError("browser packager returned invalid output provenance")
        self.wasm_directory = output
        return output

    def wasm(self):
        """Select both browser modes for independent publication."""
        output = self.stage_wasm()
        work = self.work_root / "wasm"
        shutil.copytree(output, self.release / "wasm-threads/products/wasm")
        return [self.seal("wasm", work), self.seal("wasm-threads", work)]

    def flutter(self):
        """Assemble captured native and browser output bytes as one path package."""
        import package_flutter
        from native_build import android_symbols
        from native_tools import FLUTTER_IOS, FLUTTER_SHARED, IOS_SLICES, JNI_PLATFORMS

        work = self.workspace("flutter")
        native, browser = self.stage_flutter_native(), self.stage_wasm()
        native_keys = JNI_PLATFORMS + IOS_SLICES if "native" in self.selected_targets else FLUTTER_SHARED + FLUTTER_IOS
        tools = self.tools(native_keys)
        inputs = package_flutter.capture_inputs(native, browser, android_symbols(tools, "android-arm64"))
        if {name: fact["sha256"] for name, fact in inputs["browser"].items()} != self.wasm_package_inventory:
            raise ValueError("Flutter browser input differs from the shared packager output")
        for key, row in inputs["native"].items():
            recipe = tools.definitions[key]
            built = self.work_root / key / "cargo" / recipe["triple"] / "release" / recipe["output"]
            if proof.facts(built) != row["binary"]:
                raise ValueError(f"Flutter input differs from the compiled {key} output")
        for mode in ("serial", "threads"):
            built = self.work_root / "wasm" / mode / "bindgen/barry_wasm_bg.wasm"
            if proof.facts(built) != inputs["browser"][f"{mode}/barry_wasm_bg.wasm"]:
                raise ValueError(f"Flutter browser input differs from compiled {mode} Wasm")
        self.flutter_inputs = inputs
        package_flutter.assemble(self.release / "flutter/products/flutter", native, browser, inputs)
        return self.seal("flutter", work)

    def desktop(self):
        """Freeze only the host Qt sample and its host C library; no Java/mobile graph."""
        from native_build import authenticate_release, reproducible_archive
        from native_tools import targets
        key = host_key()
        directory = self.native_release((key,))
        work = self.workspace("desktop")
        bootstrap = work / "barry_gui_launcher.py"
        bootstrap.write_text(
            "import os, pathlib, sys\n"
            "base = pathlib.Path(getattr(sys, '_MEIPASS', pathlib.Path(__file__).parent))\n"
            f"os.environ['BARRY_NATIVE_LIBRARY'] = str(base / 'native/{key}/{targets()[key]['output']}')\n"
            "from barry_gui.__main__ import main\nmain()\n", encoding="utf-8")
        env = self.environment(proof.STABLE, work)
        native = directory / key / targets()[key]["output"]
        command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--name", "barry-python-gui",
                   "--paths", ROOT / "src/python/src", "--paths", ROOT / "apps/barry-python-gui/src",
                   "--collect-all", "PIL", "--distpath", work / "packaged",
                   "--workpath", work / "pyinstaller", "--specpath", work,
                   "--additional-hooks-dir", ROOT / "tools/pyinstaller_hooks",
                   "--add-binary", f"{native}:native/{key}", "--add-data", f"{directory / key / 'build.json'}:native/{key}",
                   "--add-data", f"{directory / 'native-manifest.json'}:native"]
        for module in ("torch", "numpy", "pytra", "barry_developer", "barry_testdata", "tkinter",
                       "PySide6.QtCharts", "PySide6.QtGraphs", "PySide6.QtDataVisualization", "PySide6.QtPdf",
                       "PySide6.QtPdfWidgets", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick",
                       "PySide6.QtWebEngineWidgets", "PySide6.QtQuick3D", "PySide6.QtVirtualKeyboard"):
            command += ["--exclude-module", module]
        if sys.platform == "darwin":
            command += ["--windowed", "--osx-bundle-identifier", "de.firehead.barry.desktop"]
        self.run([*command, bootstrap], env, "build.log", lane="desktop", purpose="package")
        products = self.release / "desktop/products"
        products.mkdir(parents=True)
        bundle = products / ("barry-python-gui.app" if sys.platform == "darwin" else "barry-python-gui")
        shutil.copytree(work / "packaged" / bundle.name, bundle, symlinks=True)
        resources = bundle / "Contents/Resources" if sys.platform == "darwin" else bundle / "_internal"
        notices = resources / "notices"
        shutil.copytree(directory / key / "notices", notices / "native")
        if sys.platform == "darwin":
            info_path = bundle / "Contents/Info.plist"
            info = plistlib.loads(info_path.read_bytes())
            info.update(NSCameraUsageDescription="Barry uses the camera to scan barcodes locally on your device.",
                        NSHighResolutionCapable=True, CFBundleDisplayName="barry-python-gui",
                        CFBundleShortVersionString=self.library_version)
            info_path.write_bytes(plistlib.dumps(info))
            bundled_native = bundle / "Contents/Frameworks/native" / key / native.name
            # PyInstaller may rewrite Mach-O signatures. Restore the sealed core,
            # then sign only the outer app; never deep-rewrite authenticated JNI.
            bundled_native.unlink()
            copy(native, bundled_native)
        else:
            bundled_native = resources / "native" / key / native.name
        self.audit_qt(bundle)
        self.desktop_notices(notices, bundle, work, native)
        if sys.platform == "darwin":
            self.run([executable("codesign"), "--force", "--sign", "-", bundle], env,
                     "codesign.log", lane="desktop", purpose="package")
            self.run([executable("codesign"), "--verify", "--deep", "--strict", bundle], env,
                     "codesign-verify.log", lane="desktop", purpose="verify")
        if proof.facts(bundled_native) != proof.facts(native):
            raise ValueError("desktop packaging changed the distributed native library")
        if sys.platform != "darwin":
            reproducible_archive(bundle, products / "barry-python-gui.tar.gz", allow_internal_symlinks=True)
        authenticate_release(directory, required=(key,), expected_version=self.library_version)
        return self.seal("desktop", work)

    def desktop_notices(self, destination, bundle, work, native):
        """Bind actual frozen binaries to complete, separately provisioned notices."""
        from desktop_licenses import collect
        import provision_desktop_notices
        audit = json.loads((self.release / "desktop/products/qt-module-audit.json").read_text(encoding="utf-8"))
        versions = {row["av_version_info"] for row in audit["ffmpeg"]}
        if len(versions) != 1:
            raise ValueError("frozen codec instances need one explicitly provisioned source version")
        pack = Path(os.environ.get("BARRY_DESKTOP_NOTICES", str(ROOT / ".tools/desktop-notices")))
        upstream = provision_desktop_notices.copy(
            pack, destination / "upstream", {"ffmpeg": next(iter(versions))})
        toc = work / "pyinstaller/barry-python-gui" / ("BUNDLE-00.toc" if sys.platform == "darwin" else "COLLECT-00.toc")
        result = collect(bundle, toc, destination, native_source=native,
                         project_root=ROOT, upstream=upstream)
        write_json(self.release / "desktop/products/dependency-notices.json", result)

    def audit_qt(self, bundle):
        """Refuse optional GPL-only Qt modules in the actual frozen member inventory."""
        forbidden = ("Charts", "Graphs", "DataVisualization", "Pdf", "WebEngine", "Quick3D", "VirtualKeyboard")
        # PySide extensions use QtCharts; native libraries use libQt6Charts.
        # Reject either independently, including a bare native library.
        found = [str(path.relative_to(bundle)) for path in bundle.rglob("*")
                 if any(prefix + name in path.name for prefix in ("Qt", "Qt6") for name in forbidden)]
        if found:
            raise ValueError("frozen GUI contains excluded Qt modules: " + ", ".join(found))
        # Inspect the actual bundled codec implementation, not an installed
        # development copy or a filename-based assumption about FFmpeg's license.
        codecs = sorted({path.resolve() for path in bundle.rglob("*")
                         if path.is_file() and "avcodec" in path.name
                         and (path.suffix == ".dylib" or ".so" in path.name)})
        if not codecs:
            raise ValueError("frozen Qt Multimedia FFmpeg codec closure is missing")
        codec_facts = []
        # Match QLibrary's local/lazy default. Qt's optional FFmpeg stubs are
        # intentionally not a complete eagerly-bound OpenSSL/VAAPI runtime.
        # This calls the real binary's metadata functions, not media operations;
        # Barry's own native undefined-import/link audits remain independent.
        probe = ("import ctypes,json,os,sys; lib=ctypes.CDLL(sys.argv[1], mode=os.RTLD_LOCAL | os.RTLD_LAZY); result={}; "
                 "names=('avcodec_license','avcodec_configuration','av_version_info'); "
                 "[(setattr(getattr(lib,n),'restype',ctypes.c_char_p),"
                 "result.__setitem__(n,getattr(lib,n)().decode('utf-8','strict'))) for n in names]; "
                 "print(json.dumps(result))")
        for codec in codecs:
            command = [sys.executable, "-c", probe, str(codec)]
            with feedback.command(command):
                result = subprocess.check_output(command, text=True)
            facts = json.loads(result)
            configuration = shlex.split(facts["avcodec_configuration"])
            if (not facts["avcodec_license"].startswith("LGPL ")
                    or any(flag in configuration for flag in ("--enable-gpl", "--enable-nonfree"))):
                raise ValueError("bundled FFmpeg configuration is not the required LGPL-compatible closure")
            codec_facts.append({"path": str(codec.relative_to(bundle.resolve())),
                                "binary": proof.facts(codec), **facts})
        write_json(self.release / "desktop/products/qt-module-audit.json", {
            "forbidden_modules_absent": True,
            "codec_probe_loading": "QLibrary-default local/lazy; license metadata only",
            "qt_members": sorted(str(path.relative_to(bundle)) for path in bundle.rglob("*") if "Qt" in path.name),
            "ffmpeg": codec_facts,
            "scope": "actual packaged module membership; licenses and LGPL source/replacement obligations remain separate"})

    def seal(self, target, work):
        """Seal final products only after source/config/tool inputs remain byte-identical."""
        from artifact_readme import write_target
        from product_versions import verify_product

        directory = self.release / target
        products = directory / "products"
        version, host = self.library_version, proof.host_triple()
        roles = (proof.artifact_roles(target, rust_keys=self.rust_keys) if target == "rust"
                 else proof.artifact_roles(target, version=version, host=host))
        if not target.startswith("wasm") and target != "flutter":
            result_dir = proof.projected_products(products, target)
            write_target(target, result_dir, host=host, version=version,
                         roles={role: products / name for role, name in roles.items()})
        verify_product(target, products, roles, version)
        source_files = proof.source_paths((target,), host=host, version=version)
        assets = {} if target == "python" else proof.inventory(proof.asset_paths())
        if target == "python":
            env = self.python_environment()
            pins = json.loads((ROOT / "tools/native-provision.json").read_text())["python_packaging"]
            tools = {"files": proof.inventory(proof.tool_paths(target)), "channel": "python",
                     "python_version": platform.python_version(),
                     "packages": {name: pin["version"] for name, pin in pins.items()}}
        else:
            channel = proof.NIGHTLY if target == "wasm-threads" else proof.STABLE
            env = self.environment(channel, work)
            compiler = self.run([proof.toolchain_dir(channel) / "bin/rustc", "-vV"], env,
                                "rustc-version.log", lane=target, purpose="tool-version")
            if ("1.99.1" if channel == proof.STABLE else "nightly") not in compiler:
                raise RuntimeError(f"unexpected compiler identity for {target}: {compiler}")
            tool_paths = proof.tool_paths(target, rust_keys=self.rust_keys) if target == "rust" else proof.tool_paths(target)
            tools = {"files": proof.inventory(tool_paths), "rustc_verbose": compiler, "channel": channel}
        if target in ("java", "java-gui", "android"):
            tools["java_version"] = self.run([proof.java_home() / "bin/java", "-version"], env,
                                             "java-version.log", lane=target, purpose="tool-version")
        tools["identity"] = proof.toolchain_identity(tools)
        sources = proof.inventory(source_files)
        config, runtime = proof.execution_config(target), proof.runtime_for(target)
        if {"sources": sources, "assets": assets, "tools": tools["files"], "config": config} != self.inputs[target]:
            raise RuntimeError(f"{target} build inputs changed during compilation; staging retained, publication refused")
        artifacts = proof.inventory(proof.artifact_paths(directory / "products", target), directory / "products")
        lanes = ("wasm", "wasm-threads") if target.startswith("wasm") else (target,)
        extra = {}
        if target == "rust":
            extra["rust_build_info"] = self.rust_build_info
        if target == "flutter":
            from package_flutter import NATIVE_KEYS
            lanes = (*NATIVE_KEYS, "wasm", target)
            extra["embedded_inputs"] = self.flutter_inputs
        identity = proof.digest({"target": target, "library_version": version, "sources": sources, "assets": assets,
                                 "execution_config": config, "runtime": runtime, "tools": tools["files"],
                                 "artifacts": artifacts, **extra})
        value = {"schema_version": 5 if target == "rust" else 4, "library_version": version,
                 "target": target, "target_scope": [target],
                 "created_at": datetime.now(timezone.utc).isoformat(), "sources": sources, "assets": assets,
                 "execution_config": config, "runtime": runtime, "toolchains": tools,
                 "artifacts": roles, "artifact_inventory": artifacts, "execution_identity": identity,
                 "commands": self.commands_for(lanes),
                 **extra}
        value["build_identity"] = proof.digest(value)
        path = directory / "build.json"
        write_json(path, value)
        return path


    def _check_version(self):
        current = check_versions(ROOT)
        if current != self.library_version:
            raise ValueError(f"library_version changed during build: expected {self.library_version}, found {current}")

    def _authenticate_products(self, proofs, *, copy_files=None):
        """Reauthenticate the selected release and any planned publication copies."""
        from native_build import authenticate_release

        self._check_version()
        if proof.selected_generation(proofs, ROOT) != self.release:
            raise ValueError("publication generation differs from the active build")
        replacements, documents = {}, {}
        wasm_modes = {}

        targets = {("native" if path.name == "native-manifest.json" else path.parent.name): path for path in proofs}
        if (len(targets) != len(proofs)
                or "native" in targets and targets["native"].name != "native-manifest.json"):
            raise ValueError("invalid or duplicate product in the active build")

        def authenticate(item):
            target, path = item
            directory = path.parent / "products"
            if target == "native":
                source = path.parent
            elif target == "wasm-threads":
                source = None
            else:
                source = proof.projected_products(directory, target)
            # Snapshot before authentication so a later edit cannot become a selected copy.
            inventory = proof.published_inventory(source, target) if copy_files is not None and source is not None else None
            if target == "native":
                manifest = json.loads(path.read_text(), object_pairs_hook=proof._unique_object)
                document = authenticate_release(source, required=tuple(manifest["target_scope"]),
                                                expected_version=self.library_version)
            else:
                document = proof.authenticate_producer(path, required_targets=(target,), expected_version=self.library_version)
            return target, document, source, inventory, directory

        for target, document, source, inventory, directory in feedback.product_checks(
                authenticate, ((target, (target, path)) for target, path in targets.items()),
                workers=self.verification_workers, label="Authenticating producer proof"):
            documents[target] = document
            if source is not None:
                replacements[target] = source
                if copy_files is not None:
                    copy_files[target] = inventory
            if target.startswith("wasm"):
                wasm_modes[target] = directory
        if wasm_modes:
            proof.verify_wasm_projection(wasm_modes, documents)
        proof.verify_flutter_projection(documents, replacements.get("native"))
        proof.verify_python_projection(documents, replacements.get("native"))
        proof.verify_rust_projection(documents, replacements.get("native"), standalone=self.selected_targets == ("rust",))
        self._check_version()
        return documents, replacements

    def publish(self, proofs):
        """Reauthenticate, stage all copies, then atomically select the exact proofs.

        Stage and verify the new output before moving anything in dist. Prior
        outputs are displaced without inspection and retained for rollback.
        """
        from artifact_readme import write_overview

        copy_files = {}
        documents, replacements = self._authenticate_products(proofs, copy_files=copy_files)
        write_overview(self.release, documents)
        copy(ROOT / "LICENSE", self.release / "LICENSE")
        for name in ("README.md", "LICENSE"):
            replacements[name] = self.release / name
            copy_files[name] = proof.facts(replacements[name])
        dist = ROOT / "dist"
        if dist.is_symlink() or self.transaction_root != self.transaction_root.resolve():
            raise ValueError("publication paths must not traverse symlinks")
        dist.mkdir(exist_ok=True)
        flat_products = {
            "rust": {"barry-consumer", "barry-c-static", "barry-c-shared", "barry-cpp-smoke", "barry.h",
                     "libbarry.rlib", "libbarry.a", "libbarry.so", "libbarry.dylib", "LICENSE-Code128",
                     "NOTICE-LinearFormats", "NOTICE-MaxiCode", "NOTICE-PDF417", "NOTICE-DotCode", "NOTICE-HanXin",
                     "link-settings.json", "binary-audits.json", "notices-rust"},
            "java": {"barry.jar", "barry-sources.jar", "barry-javadoc.jar", "barry-consumers.jar",
                     "barry-examples.jar"},
            "desktop": {"Barry.app", "Barry", "Barry.tar.gz", "barry-python-gui",
                        "barry-python-gui.app", "barry-python-gui.tar.gz"},
            "java-gui": {"barry-java-gui.jar"},
        }
        obsolete = set().union(*(flat_products.get(target, ()) for target in self.selected_targets))
        if {"java", "java-gui"} <= set(self.selected_targets):
            obsolete.add("lib")
        selection_path = dist / "publication.json"
        staged = [(name, source, self.transaction_root / "staged" / name, copy_files[name])
                  for name, source in sorted(replacements.items())]
        committed = []
        self.transaction_root.mkdir(parents=True, exist_ok=False)
        temporary_selection = self.transaction_root / "publication.json"

        def replace_product(destination, source=None):
            prior = None
            if os.path.lexists(destination):
                prior = self.transaction_root / "prior-dist" / destination.name
                prior.parent.mkdir(parents=True, exist_ok=True)
                destination.rename(prior)
            if prior is not None or source is not None:
                committed.append((destination, prior))
            if source is not None:
                source.rename(destination)
            return prior

        def stage_product(item):
            name, source, temporary, expected = item
            if source.is_dir():
                shutil.copytree(source, temporary, symlinks=True)
            else:
                copy(source, temporary)
            if proof.published_inventory(temporary, name) != expected:
                raise ValueError(f"product changed during publication copy: {name}")

        try:
            feedback.product_checks(stage_product, ((item[0], item) for item in staged),
                                    workers=self.verification_workers, label="Verifying staged copy")
            # Only the new generation must still match its proof.
            self._check_version()
            for name in sorted(obsolete - replacements.keys()):
                replace_product(dist / name)
            for name, source, temporary, inventory in staged:
                destination = dist / name
                prior = replace_product(destination, temporary)
                self.publications.append({"canonical": str(destination.relative_to(ROOT)), "source": str(source.relative_to(ROOT)),
                                          "prior_product": str(prior.relative_to(ROOT)) if prior else None, "files": inventory})
            selection = {"schema_version": 3, "library_version": self.library_version,
                         "target_scope": list(self.selected_targets), "products": self.publications,
                         "proofs": [str(path.relative_to(ROOT)) for path in proofs]}
            release_selection = self.release / "publication.json"
            write_json(release_selection, selection)
            write_json(temporary_selection, selection)
            # A file can replace an old file or link atomically, but not a directory.
            if not selection_path.is_symlink() and selection_path.is_dir():
                replace_product(selection_path)
            temporary_selection.replace(selection_path)
        except BaseException:
            for destination, prior in reversed(committed):
                if os.path.lexists(destination):
                    failed = self.transaction_root / "failed-publication" / destination.name
                    failed.parent.mkdir(parents=True, exist_ok=True)
                    destination.rename(failed)
                if prior is not None:
                    prior.rename(destination)
            raise
        finally:
            for _, _, temporary, _ in staged:
                if temporary.is_dir():
                    shutil.rmtree(temporary)
                elif temporary.exists():
                    temporary.unlink()



def _build_product(builder, target, chosen=None):
    with feedback.step(f"Building {target}", live=True):
        if target == "native":
            from native_tools import JNI_PLATFORMS

            keys = JNI_PLATFORMS if chosen is None else tuple(key for key in chosen if key != "ios")
            built = builder.native(include_ios=chosen is None or "ios" in chosen, keys=keys)
        else:
            built = getattr(builder, target.replace("-", "_"))()
        return built if isinstance(built, list) else [built]


def _build_cpu_capacity():
    # Keep scheduling imports out of the help and clean command paths.
    from functional_workers import process_capacity

    return process_capacity()


def _build_all(builder, *, serial):
    if not serial:
        capacity = _build_cpu_capacity()
        builder.verification_workers = capacity
        allocation = max(1, capacity // 2)
        jobs = os.environ.get("CARGO_BUILD_JOBS", "default")
        if jobs != "default":
            requested = int(jobs)
            if requested == 0:
                raise ValueError("CARGO_BUILD_JOBS must not be zero")
            allocation = min(allocation, requested if requested > 0 else max(1, capacity + requested))
        builder.cargo_jobs = str(allocation)
        serial = capacity < 2
    if serial:
        return {target: _build_product(builder, target) for target in ALL_BUILD_ORDER}

    pending = list(ALL_BUILD_ORDER)
    running, built = {}, {}
    admission = Lock()
    failed = False

    def run_product(target):
        nonlocal failed
        try:
            with feedback.lane(target):
                return _build_product(builder, target)
        except BaseException:
            with admission:
                failed = True
            raise

    # Leaving the executor waits for admitted products, including on exceptions.
    with ThreadPoolExecutor(max_workers=2) as executor:
        while pending or running:
            for target, future in tuple(running.items()):
                if future.done():
                    built[target] = future.result()
                    del running[target]
            if len(running) < 2 and EXCLUSIVE_PRODUCTS.isdisjoint(running):
                for target in tuple(pending):
                    if not all(parent in built for parent in ALL_INPUTS[target]):
                        continue
                    exclusive = target in EXCLUSIVE_PRODUCTS
                    # Do not fill the reserved window by admitting later work.
                    if exclusive and running:
                        break
                    with admission:
                        if failed:
                            break
                        running[target] = executor.submit(run_product, target)
                    pending.remove(target)
                    if exclusive or len(running) == 2:
                        break
            if running:
                wait(running.values(), return_when=FIRST_COMPLETED)
    return built


def main():
    """Build selected products, or reset disposable output without provisioning."""
    from test import add_suite_argument, resolve_suite

    parser = argparse.ArgumentParser(description=__doc__)
    cleanup = {"clean": clean, "clean-all": clean_all}
    parser.add_argument("--target", choices=("rust", "native", "java", "wasm", "flutter", "python", "desktop", "java-gui", "ios", "android", "all", *cleanup), default="all")
    parser.add_argument("--native-targets", metavar="KEY[,KEY...]", help="explicit native-only subset; ios selects the complete XCFramework")
    parser.add_argument("--rust-host-only", action="store_true", help="build only the producer ABI (standalone Rust development)")
    parser.add_argument("--serial", action="store_true", help="build and verify all products sequentially, including in containers")
    parser.add_argument("--no-publish", action="store_true", help="authenticate the iOS or Android release without updating dist/")
    parser.add_argument("--dry-run", action="store_true", help="preview clean or clean-all without changing files")
    container = parser.add_mutually_exclusive_group()
    for engine, label in (("docker", "Docker Buildx"), ("podman", "Podman")):
        container.add_argument(f"--{engine}", dest="container_engine", action="store_const", const=engine,
                               help=f"build all with {label} and replace dist/ with the verified Linux distribution")
    add_suite_argument(parser, required=False)
    parser.add_argument("--snapshot-output", type=Path, metavar="DIR",
                        help="deliver a tested container snapshot to a new directory without installing it")
    parser.add_argument("--snapshot-commit", metavar="SHA",
                        help="include the first seven digits of this Git commit in the snapshot filename")
    args = parser.parse_args()
    suites = tuple(args.suite or ())
    if suites and not args.container_engine:
        parser.error("--suite requires --docker or --podman")
    if args.snapshot_output is not None and (not args.container_engine or not suites):
        parser.error("--snapshot-output requires --docker or --podman and --suite")
    if args.snapshot_commit is not None:
        if args.snapshot_output is None:
            parser.error("--snapshot-commit requires --snapshot-output")
        if not re.fullmatch(r"[0-9a-f]{40}", args.snapshot_commit):
            parser.error("--snapshot-commit requires a full lowercase Git SHA-1")
    try:
        resolve_suite(suites)
    except ValueError as error:
        parser.error(str(error))
    if args.rust_host_only and (args.container_engine or args.target != "rust"):
        parser.error("--rust-host-only is allowed only with standalone --target rust")
    if args.serial and args.target != "all":
        parser.error("--serial is allowed only with --target all")
    if args.container_engine:
        if args.target != "all" or args.native_targets is not None or args.no_publish or args.dry_run:
            parser.error(f"--{args.container_engine} only supports --target all and cannot be combined with "
                         "--native-targets, --no-publish or --dry-run")
        from docker_distribution import build_and_install
        return build_and_install(ROOT, engine=args.container_engine, suites=suites, serial=args.serial,
                                 snapshot_output=args.snapshot_output, snapshot_commit=args.snapshot_commit)
    if args.native_targets is not None and args.target != "native":
        parser.error("--native-targets is allowed only with --target native")
    if args.dry_run and args.target not in cleanup:
        parser.error("--dry-run is allowed only with --target clean or clean-all")
    if args.no_publish and args.target not in ("ios", "android"):
        parser.error("--no-publish is allowed only with --target ios or android")
    if args.target in cleanup:
        try:
            result = cleanup[args.target](ROOT, dry_run=args.dry_run)
        except CleanError as error:
            print(json.dumps(error.report, sort_keys=True), flush=True)
            raise
        print(json.dumps(result, sort_keys=True), flush=True)
        return
    try:
        proof.host_triple()
        chosen = native_selection(args.native_targets)
    except ValueError as error:
        parser.error(str(error))
    selected = ALL_TARGETS if args.target == "all" else (args.target,)
    release = ROOT / "build/releases" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12])
    with build_lock(ROOT, str(release)):
        release.mkdir(parents=True, exist_ok=False)
        try:
            builder = Build(release)
            with feedback.step("Checking selected build prerequisites", live=True):
                builder.preflight(selected, chosen, rust_host_only=args.rust_host_only)
            if args.target == "all":
                built_targets = _build_all(builder, serial=args.serial)
            else:
                built_targets = {args.target: _build_product(builder, args.target, chosen)}
            paths = [path for target in selected for path in built_targets[target]]
            native = getattr(builder, "native_directory", None)
            if native is not None:
                manifest = native / "native-manifest.json"
                if manifest not in paths and manifest.is_relative_to(release):
                    paths.append(manifest)
            if args.no_publish:
                with feedback.step("Authenticating selected products", live=True):
                    builder._authenticate_products(paths)
            else:
                with feedback.step("Authenticating and publishing selected products", live=True):
                    builder.publish(paths)
            for path in paths:
                print(json.dumps({"target": path.parent.name, "build_proof": str(path)}, sort_keys=True), flush=True)
        except BaseException as error:
            write_json(release / "failure.json", {"error": str(error), "type": type(error).__name__, "target_scope": list(selected)})
            raise


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error
