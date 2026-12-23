# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Resolve authenticated, explicitly provisioned tools without acquiring software.

Libraries never use an Apple SDK. Darwin shared links use Zig's declarations;
iOS only compiles static archives. An Apple SDK belongs to the separate final
application link, not to this resolver or its provenance inventories.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import llvm_lipo
import rust_build_proof as proof
import build_feedback as feedback

ROOT = proof.ROOT
MANIFEST = ROOT / "tools/native-targets.json"
JNI_PLATFORMS = ("macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64", "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64")
ANDROID_PLATFORMS = ("android-arm64", "android-x86_64")
DESKTOP_PLATFORMS = tuple(key for key in JNI_PLATFORMS if key not in ANDROID_PLATFORMS)
IOS_SLICES = ("ios-device-arm64", "ios-simulator-arm64", "ios-simulator-x86_64")
FLUTTER_SHARED = tuple(key for key in JNI_PLATFORMS if key != "android-x86_64")
FLUTTER_IOS = ("ios-device-arm64", "ios-simulator-arm64")


def targets():
    """Return the fixed-order, current C ABI target recipes; reject inventory drift."""
    value = json.loads(MANIFEST.read_text(), object_pairs_hook=proof._unique_object)
    if (value["schema_version"] != 2 or tuple(value["targets"]) != JNI_PLATFORMS + IOS_SLICES
            or any(type(value.get(key)) is not int or value[key] != expected for key, expected in
                   (("abi", 16), ("jni", 12), ("options_contract", 6), ("supported_symbologies", 1044080)))):
        raise ValueError("invalid native target manifest inventory")
    return value["targets"]


def desktop_link_flags(key, flags):
    """Interpret compiler static-link flags through the selected target driver."""
    words = shlex.split(flags)
    if key.startswith("linux-"):
        # cargo-zigbuild does this for Rust links; direct Zig C/C++ links
        # use the same bundled unwind implementation, not host libgcc_s.
        return ["-lunwind" if word == "-lgcc_s" else word for word in words]
    return words


def executable(value):
    """Resolve an executable without dereferencing target-driver argv[0] aliases."""
    path = Path(shutil.which(str(value)) or value).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"required native tool missing: {path}; run explicit provisioning, not build-time installation")
    return path


def output(args):
    """Read a tool's version output; failures are fatal, never a fallback signal."""
    with feedback.command(args):
        result = subprocess.run([str(arg) for arg in args], check=True, capture_output=True, text=True)
        return result.stdout.strip()


def read_lock(path):
    if not path.is_file():
        raise ValueError(f"native provisioning lock missing: {path}; explicitly run tools/provision_native.py --scope <scope>")
    value = json.loads(path.read_text(), object_pairs_hook=proof._unique_object)
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("invalid native provisioning lock")
    return value


def _lock_path():
    return Path(os.environ.get("BARRY_NATIVE_TOOL_LOCK", ROOT / ".tools/native/provisioned.json"))


def locked_lipo():
    """Authenticate iOS prerequisites before any unrelated Android setup."""
    proof.host_triple()
    return llvm_lipo.authenticate_locked(read_lock(_lock_path()))


def general_notices(lock, *, root=None):
    """Separate LLVM-only notices, including those recorded by older locks."""
    notices = lock.get("notices", [])
    if not isinstance(notices, list):
        raise ValueError("invalid native provisioning notices")
    packaging = lock.get("packaging_source")
    root = ROOT if root is None else root
    packaging_notices = packaging.get("notices", {}) if isinstance(packaging, dict) else {}
    llvm_paths = {Path(name) if Path(name).is_absolute() else root / name for name in packaging_notices}
    return [name for name in notices if (Path(name) if Path(name).is_absolute() else root / name) not in llvm_paths]


class HostTools:
    """Authenticate the exact requested tool closure before any compilation.

    ``requested`` contains distinct JNI keys and/or iOS slice keys. ``sdks`` is
    deliberately empty. Inventories bind producer bytes; portable consumption
    checks their recorded structure, never opens these producer filesystem paths.
    """
    def __init__(self, requested, *, require_lock=True, lipo_custody=None):
        """Resolve and inventory only the requested pinned target prerequisites.

        Missing tools, unsupported hosts and invalid release overrides fail
        before compilation. No tool or SDK is installed here; require_lock
        controls provisioning-receipt checks, not an alternate build recipe.
        """
        proof.host_triple()
        if "_JNI_SYS_TEST" in os.environ:
            raise ValueError("_JNI_SYS_TEST is forbidden in release builds: it requests jni-sys libjvm linkage")
        self.requested = tuple(requested)
        self.definitions = targets()
        if not self.requested or len(set(self.requested)) != len(self.requested) or set(self.requested) - self.definitions.keys():
            raise ValueError("invalid requested native target inventory")
        self.prefix = ROOT / ".tools/native"
        self.lock = _lock_path()
        lock = read_lock(self.lock) if require_lock else {}
        self.lipo_paths = set()
        self.packaging_source = None
        ios = bool(set(self.requested) & set(IOS_SLICES))
        if ios:
            if require_lock:
                self.lipo, self.packaging_source = llvm_lipo.authenticate_locked(lock)
            elif lipo_custody is not None:
                self.lipo = Path(lipo_custody["selection_path"])
                self.packaging_source = llvm_lipo.packaging(lipo_custody)
            else:
                raise ValueError("explicit provisioning must inspect the installed llvm-lipo before recording")
            self.lipo_paths = llvm_lipo.projected_files(self.packaging_source["custody"])
        elif lipo_custody is not None:
            raise ValueError("llvm-lipo custody supplied outside iOS provisioning")
        self.include_lipo_document = ios and require_lock
        self.android_execution = None
        if any(key.startswith("android-") for key in self.requested):
            import android_host
            self.android_execution = android_host.inspect()
        self.tc = proof.toolchain_dir(proof.STABLE)
        self.cargo = executable(self.tc / "bin/cargo")
        self.rustc = executable(self.tc / "bin/rustc")
        base = {self.cargo.resolve(), self.rustc.resolve()}
        base.update(p.resolve() for p in (self.tc / "lib").glob("*") if p.is_file())
        self.paths = set(base)
        self.target_paths = {}
        self.sdks = {}
        self.linkers = {}
        self.ndk_tools = None
        for key in self.requested:
            selected = set(base)
            target = self.definitions[key]
            selected.update(proof.files(self.tc / "lib/rustlib" / target["triple"] / "lib"))
            family = target["family"]
            if family == "zig" or key.startswith("macos-"):
                self.zig = executable(os.environ.get("BARRY_ZIG", self.prefix / "zig/zig"))
                self.zigbuild = executable(os.environ.get("BARRY_CARGO_ZIGBUILD", self.prefix / "bin/cargo-zigbuild"))
                if output([self.zig, "version"]) != "0.14.1":
                    raise ValueError("native release requires provisioned Zig0.14.1")
                if output([self.zigbuild, "--version"]) != "cargo-zigbuild 0.20.1":
                    raise ValueError("native release requires cargo-zigbuild0.20.1")
                selected.update((self.zig.resolve(), self.zigbuild.resolve()))
                selected.update(proof.files(self.zig.parent / "lib"))
                selected.add(Path(sys.executable).resolve())
            elif family == "mingw":
                self.mingw = Path(os.environ.get("BARRY_LLVM_MINGW", self.prefix / "llvm-mingw")).resolve()
                arch = "x86_64" if target["architecture"] == "x86_64" else "aarch64"
                linker = executable(self.mingw / "bin" / f"{arch}-w64-mingw32-clang")
                self.linkers[key] = linker
                self.dlltool = executable(self.mingw / "bin/llvm-dlltool")
                for directory in (self.mingw / "bin", self.mingw / f"{arch}-w64-mingw32", self.mingw / "lib"):
                    selected.update(p.resolve() for p in directory.rglob("*") if p.is_file())
            elif family == "android":
                self._ndk()
                linker = executable(self.ndk_tools / "bin" / (target["triple"] + "24-clang"))
                self.linkers[key] = linker
                selected.add(self.ndk / "source.properties")
                for directory in (self.ndk_tools / "bin", self.ndk_tools / "lib", self.ndk_tools / "sysroot"):
                    selected.update(proof.installed_files(directory))
                selected.update(Path(name) if Path(name).is_absolute() else ROOT / name
                                for name in self.android_execution.get("files", {}))
            self.target_paths[key] = selected
            self.paths.update(selected)
        if ios:
            self.paths.update(self.lipo_paths)
        if self.include_lipo_document:
            self.paths.add(ROOT / llvm_lipo.DOCUMENT)
        if require_lock:
            if self.android_execution is not None and lock.get("android_host_execution") != self.android_execution:
                raise ValueError("Android host execution compatibility changed or missing; explicitly re-provision")
            notices = general_notices(lock)
            if not notices:
                raise ValueError("native provisioning lock must include toolchain redistribution notices")
            notice_paths = {Path(name) if Path(name).is_absolute() else ROOT / name for name in notices}
            self.paths.update(notice_paths)
            for paths in self.target_paths.values():
                paths.update(notice_paths)
        current = self.current_inventory()
        if require_lock:
            for name, expected in current.items():
                if lock["files"].get(name) != expected:
                    raise ValueError(f"native tool absent from provisioning lock or changed: {name}; explicitly re-provision")
        self.inventory = current
        self.inventories = {}
        self.provisioning = {}
        pins = {"zig": "0.14.1", "cargo-zigbuild": "0.20.1", "llvm-mingw": "20261104", "ndk": "27.2.12479018"}
        for key, paths in self.target_paths.items():
            names = {str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path) for path in paths}
            if key in IOS_SLICES:
                names.update(map(str, self.lipo_paths))
                if self.include_lipo_document:
                    names.add(llvm_lipo.DOCUMENT)
                pins["llvm-lipo"] = self.packaging_source["custody"]["version"]
            self.inventories[key] = {name: current[name] for name in sorted(names)}
            family = self.definitions[key]["family"]
            selected = ("zig", "cargo-zigbuild") if family == "zig" or key.startswith("macos-") else ("llvm-mingw",) if family == "mingw" else ("ndk",) if family == "android" else ("llvm-lipo",)
            for name in selected:
                if require_lock and lock.get("versions", {}).get(name) != pins[name]:
                    raise ValueError(f"missing pinned provisioning identity: {name}={pins[name]}")
            self.provisioning[key] = {"rust": proof.STABLE, "versions": {name: pins[name] for name in selected}, "files_identity": proof.digest(self.inventories[key])}
            if family == "android":
                import android_host
                android_host.validate(self.android_execution, self.inventories[key])
                self.provisioning[key]["host_execution"] = self.android_execution
            if key in IOS_SLICES:
                self.provisioning[key]["packaging_source"] = self.packaging_source
                if require_lock:
                    llvm_lipo.validate_packaging(self.packaging_source, self.inventories[key])

    def current_inventory(self):
        """Rehash every live prerequisite with absolute LLVM custody keys."""
        return {**proof.inventory(self.paths),
                **llvm_lipo.file_inventory(self.lipo_paths)}

    def _ndk(self):
        """Discover installed tools only; acquisition belongs to Android entrypoints."""
        import android_ndk
        if self.ndk_tools is not None:
            return
        self.ndk = android_ndk.discover(self.prefix)
        if self.ndk is None:
            raise ValueError("NDK27.2.12479018 missing; select an Android build/provision entrypoint for setup")
        self.ndk_tools = self.ndk / "toolchains/llvm/prebuilt" / android_ndk.host_tag()
        import android_host
        android_host.probe_ndk(self.ndk, self.android_execution)

    def environment(self, builder, work, key, *, executable=False):
        """Return an isolated SDK-free target environment with unwind preserved."""
        target = self.definitions[key]
        env = builder.environment(proof.STABLE, work)
        if target["family"] != "android":
            for name in tuple(env):
                if name.startswith("QEMU_"):
                    env.pop(name)
        for name in ("SDKROOT", "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET", "IPHONEOS_DEPLOYMENT_TARGET", "CMAKE_OSX_SYSROOT", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "LD_LIBRARY_PATH", "LD_PRELOAD", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "CFLAGS", "CXXFLAGS", "LDFLAGS", "CARGO_ZIGBUILD_RUSTC_VERSION"):
            env.pop(name, None)
        env.update(CARGO_PROFILE_RELEASE_CODEGEN_UNITS="1", CARGO_PROFILE_RELEASE_LTO="thin", CARGO_PROFILE_RELEASE_PANIC="unwind")
        flags = ["-C", "panic=unwind"]
        if not executable:
            flags.append("--print=native-static-libs")
        if target["family"] == "apple":
            env["MACOSX_DEPLOYMENT_TARGET" if key.startswith("macos-") else "IPHONEOS_DEPLOYMENT_TARGET"] = target["minimum"]
            if key.startswith("macos-"):
                # Zig0.14.1's unversioned target defaults to macOS13 and ignores
                # -mmacosx-version-min for its final link. Override the target
                # passed by the pinned wrapper using Zig's OS-version syntax.
                zig_target = target["triple"].split("-")[0] + "-macos." + target["minimum"] + "-none"
                # Flutter embeds this same thin dylib in a framework and
                # rewrites its install name. Reserve load-command space at link.
                flags += ["-C", "link-arg=-target", "-C", "link-arg=" + zig_target]
                if not executable:
                    flags += ["-C", "link-arg=-Wl,-install_name,@rpath/libbarry.dylib",
                              "-C", "link-arg=-Wl,-headerpad,0x100"]
                # Pinned cargo-zigbuild 0.20.1 otherwise calls xcrun on a Mac.
                # Empty is its explicit None sentinel, never an SDK path/sysroot.
                env["SDKROOT"] = ""
        if target["family"] == "zig" or key.startswith("macos-"):
            env["PATH"] = str(self.zig.parent) + os.pathsep + env["PATH"]
            env["ZIG_GLOBAL_CACHE_DIR"] = str(work / "zig-cache")
            env["CARGO_ZIGBUILD_CACHE_DIR"] = str(work / "zigbuild-cache")
            env["CARGO_ZIGBUILD_PYTHON_PATH"] = str(Path(sys.executable).resolve())
            if target["family"] == "zig":
                triple = target["triple"].replace("-", "_")
                # cargo-zigbuild owns CC_<target>. rustc recognizes the -clang
                # suffix and leaves linker selection to that compiler driver.
                env.pop(f"CC_{triple}", None)
                env.pop("CARGO_BIN_EXE_cargo-zigbuild", None)
                # A kernel shebang cannot quote a venv path. Keep sys.argv[0]
                # in the lane so rust_cc can authenticate its CC wrapper there.
                entry = "import sys\nsys.path.insert(0, " + repr(str(ROOT / "tools")) + ")\n"
                for name, function in (("zig-driver", "main"), ("zig-clang", "rust_cc")):
                    launcher = work / name
                    script = launcher.with_suffix(".py")
                    script.write_text(entry + f"from zig_link import {function}\nraise SystemExit({function}())\n",
                                      encoding="utf-8")
                    command = shlex.join([sys.executable, "-I", str(script)])
                    launcher.write_bytes(os.fsencode(f'#!/bin/sh\nexec {command} "$@"\n'))
                    launcher.chmod(0o755)
                env[f"CARGO_TARGET_{triple.upper()}_LINKER"] = str(work / "zig-clang")
                env["BARRY_REAL_ZIG"] = str(self.zig)
                env["BARRY_ZIG_LINK_LOGS"] = str(work / "linker-logs")
                env["BARRY_ZIG_LINK_TARGET"] = target["triple"].replace("-unknown-", "-", 1) + "." + target["minimum"]
                env["CARGO_ZIGBUILD_ZIG_PATH"] = str(work / "zig-driver")
                flags += ["-C", "link-arg=-static-libgcc"]
                if not executable:
                    flags += ["-C", "link-arg=-Wl,-soname,libbarry.so"]
            else:
                env["CARGO_ZIGBUILD_ZIG_PATH"] = str(self.zig)
        elif target["family"] == "mingw":
            flags += ["-C", "target-feature=+crt-static"]
            if executable:
                flags += ["-C", "link-arg=-Wl,--subsystem,console:10.0"]
        elif target["family"] == "android":
            flags += ["-C", "link-arg=-Wl,-z,max-page-size=16384", "-C", "link-arg=-Wl,-z,common-page-size=16384", "-C", "link-arg=-Wl,-z,relro,-z,now", "-C", "link-arg=-Wl,-soname,libbarry.so"]
            import android_host
            env = android_host.environment(self.android_execution, env)
        if key in self.linkers:
            env["CARGO_TARGET_" + target["triple"].upper().replace("-", "_") + "_LINKER"] = str(self.linkers[key])
        env["RUSTFLAGS"] = " ".join(flags)
        return env

    def desktop_driver(self, key, env, *, cpp=False):
        """Select the pinned C or C++ driver, floor and final executable link options."""
        target = self.definitions[key]
        arch = target["triple"].split("-")[0]
        minimum = target["minimum"]
        family = target["family"]
        if family == "mingw":
            name = f"{arch}-w64-mingw32-clang" + ("++" if cpp else "")
            return [executable(self.mingw / "bin" / name), "-static", "-municode",
                    "-Wl,--subsystem,console:10.0"]
        if key.startswith("macos-"):
            triple = f"{arch}-macos.{minimum}-none"
        elif family == "zig":
            triple = env["BARRY_ZIG_LINK_TARGET"]
        else:
            raise ValueError(f"not a desktop executable target: {key}")
        command = [env["CARGO_ZIGBUILD_ZIG_PATH"], "c++" if cpp else "cc", "-target", triple]
        if key == "linux-arm64":
            from zig_link import FIX
            command.append(FIX)
        return command

