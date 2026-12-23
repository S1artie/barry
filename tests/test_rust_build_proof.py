# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Build receipts over tiny real files; no compiler or build execution."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rust_build_proof as proof
import build_clean
import docker_distribution
import native_build
import native_tools
from native_test_fixtures import coff, elf, linux_link_fixture, macho, pe


VERSION = "1.0.1"
COMPILER = ("rustc 1.99.1 (fixture 2026-10-01)\ncommit-hash: fixture\n"
            "host: fixture-host\nrelease: 1.99.1\n")
NIGHTLY_COMPILER = ("rustc 1.100.0-nightly (fixture 2026-10-23)\ncommit-hash: fixture\n"
                    "host: fixture-host\nrelease: 1.100.0-nightly\n")
MANIFESTS = ("src/rust/Cargo.toml", "src/wasm/Cargo.toml", "tools/consumers/rust/Cargo.toml")
RUNTIME_CONTRACT = {"flags": [], "options_contract": 6, "protocol_version": 11,
                    "execution_profile": "shared-pool-v2", "allocation": "caller-controlled",
                    "auto_participants": "min(2,available-cpus)", "supported_symbologies": 1044080}
NATIVE_TOOL_SOURCES = {"tools/native_build.py", "tools/native_tools.py", "tools/native_audit.py",
                       "tools/native-targets.json", "tools/zig_link.py", "tools/provision_native.py",
                       "tools/native-provision.json", "tools/android_ndk.py", "tools/android_host.py", "tools/build_feedback.py",
                       "tools/llvm_lipo.py", "tools/native_host_dependencies.py", "tools/native_test_fixtures.py",
                       "tools/desktop_linux_licenses.py", "tools/desktop_macos_licenses.py"}
NATIVE_TARGETS = native_tools.MANIFEST.read_bytes()
REAL_TOOL_PATHS = proof.tool_paths
C_HEADER = (proof.ROOT / "bindings/c/barry.h").read_bytes()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def records(root, names):
    """Fixture-side receipt calculation, independent of production facts/inventory."""
    return {Path(name).as_posix(): {"sha256": hashlib.sha256((root / name).read_bytes()).hexdigest(),
                        "size": (root / name).stat().st_size} for name in sorted(names)}


def pom(artifact, version):
    return (f'<project xmlns="http://maven.apache.org/POM/4.0.0">'
            f'<modelVersion>4.0.0</modelVersion><groupId>de.firehead.barry</groupId>'
            f'<artifactId>{artifact}</artifactId><version>{version}</version></project>').encode()


def rust_executable(key, *, glibc="2.17"):
    """Encode bounded loader metadata for tiny non-running test products."""
    arch = key.split("-")[1]
    if key.startswith("windows-"):
        data = bytearray(pe(arch, exports=(), minimum=(10, 0)))
        struct.pack_into("<H", data, 150, 2)
        struct.pack_into("<I", data, 152 + 16, 0x1000)
        struct.pack_into("<H", data, 152 + 68, 3)
        struct.pack_into("<I", data, 152 + 240 + 36, 0x60000020)
        return bytes(data)
    if key.startswith("macos-"):
        arm = arch == "arm64"
        sign_size = 20 + 44 + 32
        length = 24 + 56 + 32 + 24 + 72 + (16 if arm else 0)
        entry = 32 + length
        limit = entry + 4
        dylib = b"/usr/lib/libSystem.B.dylib\0".ljust(32, b"\0")
        loader = b"/usr/lib/dyld\0".ljust(20, b"\0")
        commands = (struct.pack("<6I", 0x32, 24, 1, 11 << 16, 0, 0)
                    + struct.pack("<6I", 0xc, 56, 24, 0, 0, 0) + dylib
                    + struct.pack("<3I", 0xe, 32, 12) + loader
                    + struct.pack("<IIQQ", 0x80000028, 24, entry, 0)
                    + struct.pack("<II16sQQQQiiII", 0x19, 72, b"__TEXT", 0, limit, 0, limit, 7, 5, 0, 0))
        if arm:
            commands += struct.pack("<IIII", 0x1d, 16, limit, sign_size)
        data = (struct.pack("<8I", 0xfeedfacf, 0x100000c if arm else 0x1000007, 0 if arm else 3,
                            2, 6 if arm else 5, length, 0x80, 0) + commands + b"\0" * 4)
        if arm:
            signature = (struct.pack(">5I", 0xfade0cc0, sign_size, 1, 0, 20)
                         + struct.pack(">9I4BI", 0xfade0c02, 76, 0x20001, 2, 44, 0, 0, 1, limit,
                                       32, 2, 0, 12, 0) + hashlib.sha256(data).digest())
            data += signature
        return data
    loader = b"/lib64/ld-linux-x86-64.so.2\0" if arch == "x86_64" else b"/lib/ld-linux-aarch64.so.1\0"
    data = bytearray(64 + 3 * 56 + 4)
    data[:7] = b"\x7fELF\x02\x01\x01"
    interpreter = len(data)
    data += loader
    strings = b"\0libc.so.6\0GLIBC_" + glibc.encode() + b"\0"
    strtab = len(data)
    data += strings
    verneed = len(data)
    data += struct.pack("<HHIIIIHHII", 1, 1, 1, 16, 0, 0, 0, 2, 11, 0)
    dynamic = len(data)
    tags = ((1, 1), (5, strtab), (10, len(strings)), (0x6ffffffe, verneed),
            (0x6fffffff, 1), (0x6ffffffb, 0x8000000), (0, 0))
    data += b"".join(struct.pack("<qQ", *tag) for tag in tags)
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, 3, 62 if arch == "x86_64" else 183, 1,
                     64 + 3 * 56, 64, 0, 0, 64, 56, 3, 0, 0, 0)
    for index, (kind, flags, off, size) in enumerate(((1, 5, 0, len(data)), (3, 4, interpreter, len(loader)),
                                                     (2, 6, dynamic, len(tags) * 16))):
        struct.pack_into("<II6Q", data, 64 + index * 56, kind, flags, off, off, off, size, size, 1)
    return bytes(data)


def rust_archive(key, *, object_key=None, c_exports=()):
    def obj(target, exports=()):
        arch = target.split("-")[1]
        if target.startswith("macos-"):
            return macho(arch, exports=exports, kind=1)
        if target.startswith("linux-"):
            return elf(arch, exports=exports, kind=1)
        return coff(arch, exports=exports)

    data = bytearray(b"!<arch>\n")
    for name, body in ((b"lib.rmeta", obj(key)), (b"lib.rmeta-link", obj(key)),
                       (b"barry.z.rcgu.o", obj(object_key or key, c_exports))):
        length = str(len(body))
        header = name.ljust(16, b" ") + f"{0:<12}{0:<6}{0:<6}{100644:<8}{length:<10}`\n".encode()
        data += header + body + (b"\n" if len(body) % 2 else b"")
    return bytes(data)


class BuildReceipt:
    def __init__(self, root, target="rust", *, host_only=False, producer="x86_64-unknown-linux-gnu"):
        self.root, self.target = Path(root).resolve(), target
        self.host = None
        self.compiler = NIGHTLY_COMPILER if target == "wasm-threads" else COMPILER
        self.project_root = self.root / "project"
        self.directory = self.project_root / "build/releases/release" / target
        self.path = self.directory / "build.json"
        self.products = self.directory / "products"
        self.sources = {"Cargo.toml", "src/rust/Cargo.toml", "src/rust/src/lib.rs", "src/rust/src/execution/mod.rs",
                        "tools/build.py", "tools/build_clean.py", "tools/rust_build_proof.py", "tools/build_feedback.py",
                        "tools/artifact_readme.py", "tools/release_version.py", "tools/product_versions.py",
                        "tools/sdk_contract.py",
                        "tools/functional_workers.py"}
        self.assets = {"LICENSE", "src/rust/src/assets/DM_LAYOUT.rs", "src/rust/LICENSE-Code128",
                       "src/rust/NOTICE-Code128", "src/rust/NOTICE-LinearFormats",
                       "src/rust/NOTICE-MaxiCode", "src/rust/NOTICE-PDF417", "src/rust/NOTICE-DotCode",
                       "src/rust/NOTICE-HanXin"}
        self.rust_sources = {"src/rust/src/lib.rs", "src/rust/src/ffi.rs",
                             "src/rust/src/assets/DM_LAYOUT.rs", "src/rust/src/execution/mod.rs",
                             *("src/rust/src/execution/" + name + ".rs" for name in
                               ("native", "arm64", "serial", "threads"))}
        for name in self.sources | self.assets | self.rust_sources | set(MANIFESTS):
            self.put(self.project_root / name, (name + "\n").encode())
        self.put(self.project_root / "Cargo.toml",
                 ('[workspace]\nresolver = "2"\nmembers = []\n[workspace.package]\nversion = "' + VERSION
                  + '"\n[profile.release]\nopt-level = 3\n').encode())
        lock = "version = 4\n" + "".join(
            f'\n[[package]]\nname = "{name}"\nversion = "{VERSION}"\n'
            for name in ("barry", "barry-consumer", "barry-wasm"))
        self.put(self.project_root / "Cargo.lock", lock.encode())
        if target == "rust":
            self.sources.update({"tools/sdk_native.py", "tools/raw_protocol.py"})
            self.sources.update({"src/rust/src/ffi.rs", "src/rust/src/execution/native.rs", "src/rust/src/execution/arm64.rs",
                                 "tools/consumers/rust/Cargo.toml", "tools/consumers/rust/src/main.rs", "bindings/c/barry.h",
                                 "tools/consumers/c/barry_consumer.c", "tools/consumers/cpp/barry_smoke.cpp"})
            self.sources.add("src/rust/README.md")
            self.sources.update(self.rust_sources - self.assets)
            self.sources.update(NATIVE_TOOL_SOURCES)
            self.host = producer
            self.host_key = proof.PRODUCER_TARGETS[self.host]
            self.rust_keys = (self.host_key,) if host_only else native_tools.DESKTOP_PLATFORMS
            self.compiler = self.compiler.replace("fixture-host", self.host)
            self.roles = {f"{key}/{role}": f"{key}/{name}" for key in self.rust_keys for role, name in
                          (("rust_consumer", "barry-consumer"), ("rust_rlib", "libbarry.rlib"),
                           ("c_static_consumer", "barry-c-static"), ("c_shared_consumer", "barry-c-shared"),
                           ("cpp_smoke", "barry-cpp-smoke"))}
            self.roles = {role: path + (".exe" if role.startswith("windows-") and not role.endswith("/rust_rlib") else "")
                          for role, path in self.roles.items()}
            self.roles["rust_source_crate"] = f"barry-{VERSION}.crate"
            self.runtime = {**RUNTIME_CONTRACT, "profile": "owned-rust-v11", "abi": 16}
            packages = ["barry", "barry-consumer"]
        elif target == "java":
            self.sources.add("tools/raw_protocol.py")
            self.sources.update({"src/rust/src/ffi.rs", "src/rust/src/execution/native.rs",
                                 "src/rust/src/execution/arm64.rs", "src/java/src/main/java/de/firehead/barry/Scanner.java",
                                 "tools/consumers/java/src/main/java/de/firehead/barry/tools/consumers/BarryConsumer.java",
                                 "src/java/pom.xml", "tools/consumers/java/pom.xml", "tools/stage_java_natives.py",
                                 "tools/compile_java_android.py", "tools/indexed_notices.py", "tools/package_java.py",
                                 "tools/java_product.py",
                                 "tools/java_api_baseline.py", "src/java/api/1.0.1-jni12.txt",
                                 *NATIVE_TOOL_SOURCES})
            self.roles = {"java_jar": "all/barry-all.jar", "java_consumer_jar": "barry-consumers.jar",
                          "java_consumer_library": f"lib/barry-all-{VERSION}.jar",
                          "java_android_jar": "android/barry-android.jar", "java_linux_jar": "linux/barry-linux.jar",
                          "java_macos_jar": "macos/barry-macos.jar", "java_windows_jar": "windows/barry-windows.jar",
                          "java_sources_jar": "common/barry-sources.jar", "java_javadoc_jar": "common/barry-javadoc.jar"}
            self.runtime = {**RUNTIME_CONTRACT, "profile": "native-jni-v12",
                            "warmup": False, "abi": 16, "jni": 12}
            packages = ["barry"]
        else:
            mode = "threads" if target == "wasm-threads" else "serial"
            self.sources.update({f"src/rust/src/execution/{mode}.rs", "src/wasm/Cargo.toml",
                                 "src/wasm/src/lib.rs", "src/wasm/js/index.mjs", "src/wasm/package.json", "src/wasm/README.md",
                                 "src/wasm/js/frame-input.mjs", "src/wasm/js/barry-error.mjs",
                                 "tools/package_browser.mjs", "tools/browser/package.json", "tools/browser/package-lock.json",
                                 "tools/browser_runtime.py", "tools/native-provision.json", "tools/browser_runtime_pins.json",
                                 "LICENSE-ASSETS.json", "THIRD-PARTY-NOTICES.md"})
            self.roles = {"browser_entry": "wasm/index.mjs", "browser_worker": "wasm/worker-entry.mjs",
                          "browser_wasm": f"wasm/{mode}/barry_wasm_bg.wasm", "browser_package": "wasm"}
            self.runtime = {**RUNTIME_CONTRACT, "profile": f"rust-browser-{mode}-v13", "execution": mode, "worker_protocol": 13,
                            "auto_participants": "min(2,hardware-concurrency)" if mode == "threads" else "serial-one",
                            "rustflags": ["-C", "target-feature=+atomics,+bulk-memory", "-C", "link-arg=--shared-memory",
                                          "-C", "link-arg=--import-memory", "-C", "link-arg=--max-memory=4294967296",
                                          "-C", "link-arg=--export=__wasm_init_tls", "-C", "link-arg=--export=__tls_size",
                                          "-C", "link-arg=--export=__tls_align", "-C", "link-arg=--export=__tls_base"] if mode == "threads" else [],
                            "build_std": "panic_abort,std" if target == "wasm-threads" else None,
                            "required_wasm_features": ["simd128"]}
            packages = ["barry-wasm"]
        for name in self.sources - {"Cargo.toml", "Cargo.lock"}:
            if not (self.project_root / name).exists():
                self.put(self.project_root / name, (name + "\n").encode())
        if "tools/native-targets.json" in self.sources:
            self.put(self.project_root / "tools/native-targets.json", NATIVE_TARGETS)
        if target == "rust":
            self.put(self.project_root / "bindings/c/barry.h", C_HEADER)
        if target == "java":
            self.put(self.project_root / "src/java/pom.xml", pom("barry-all", VERSION))
        self.config = {"resolver": "2", "profile": {"release": {"opt-level": 3}}, "patch": {},
                       "packages": [{"name": name, "version": VERSION, "dependencies": []}
                                    for name in packages], "cargo_config": {}}
        self.tool_directory = self.project_root / "fixture-tools" / target
        self.put(self.tool_directory / "rustc", b"pinned compiler fixture")
        self.put(self.tool_directory / "runtime", b"pinned runtime fixture")
        self.product_names = {path for role, path in self.roles.items() if role != "browser_package"}
        if target != "rust":
            self.product_names.add("wasm/notices/LICENSE" if target.startswith("wasm") else "notices/LICENSE")
        self.product_names.add("wasm/README.md" if target.startswith("wasm") else "README.md")
        if target.startswith("wasm"):
            self.product_names.update("wasm/" + name for name in (
                "package.json", "index.d.ts", "worker-client.mjs", "rayon-helper.mjs", "thread-pool.mjs",
                "frame-input.mjs", "barry-error.mjs", "symbology-selection.mjs", "databar-result.mjs",
                "dotcode-result.mjs", f"{mode}/barry_wasm.js", "LICENSE", "LICENSE-ASSETS.json",
                "THIRD-PARTY-NOTICES.md", "NOTICE-MANIFEST.json"))
        if target == "java":
            self.product_names.update({
                "common/README.md",
                "common/notices/index.json", "common/notices/README.md",
                *(f"{variant}/{name}" for variant in ("all", "android", "linux", "macos", "windows")
                  for name in ("README.md", "pom.xml")),
            })
        for name in self.product_names:
            self.put(self.products / name, (name + " product\n").encode())
        if target.startswith("wasm"):
            self.put(self.products / "wasm/package.json",
                     json.dumps({"name": "@slartie/barry", "version": VERSION}).encode())
        if target == "java":
            self.java_products()
            self.put(self.products / self.roles["java_consumer_library"],
                     (self.products / self.roles["java_jar"]).read_bytes())
        if target == "rust":
            with patch.object(native_tools, "MANIFEST", self.project_root / "tools/native-targets.json"):
                self.rust_products()
        self.value = self.receipt()
        self.publish()

    def rust_products(self):
        self.native = self.directory.parent / "native/products/native"
        self.native_scope = {"target_scope": list(self.rust_keys)}
        self.put(self.native / "native-manifest.json", json.dumps(self.native_scope).encode())
        self.put(self.products / "README.md", f"# Rust fixture\n\nLibrary release: `{VERSION}`.\n".encode())
        for name in self.assets - {"src/rust/src/assets/DM_LAYOUT.rs"}:
            relative = "notices/barry/" + Path(name).name
            self.put(self.products / relative, (self.project_root / name).read_bytes())
            self.product_names.add(relative)
        self.put(self.products / "LICENSE", (self.project_root / "LICENSE").read_bytes())
        self.product_names.add("LICENSE")
        for relative in ("notices/toolchains/COPYING.LIB", f"notices/rust/{proof.STABLE}/COPYRIGHT-library.html"):
            self.put(self.products / relative, b"notices")
            self.product_names.add(relative)
        self.source_crate()
        self.rust_variants, self.rust_commands = {}, []
        producer = PurePosixPath("/offline producer/project")
        release = producer / "build/releases/release"
        tools = producer / "fixture-tools/rust"

        def command(lane, log, env, args, purpose="compile"):
            self.rust_commands.append({"log": f"build/logs/release/{lane}/{log}", "environment": env,
                                       "command": [str(arg) for arg in args], "exit_code": 0, "lane": lane,
                                       "purpose": purpose})

        for key in self.rust_keys:
            target = json.loads(NATIVE_TARGETS)["targets"][key]
            family, triple, minimum = target["family"], target["triple"], target["minimum"]
            apple, mingw = family == "apple", family == "mingw"
            pins = {"llvm-mingw": "20261104"} if mingw else {"zig": "0.14.1", "cargo-zigbuild": "0.20.1"}
            arch = triple.split("-")[0]
            subsystem = "-Wl,--subsystem,console:10.0"
            zig_target = f"{arch}-macos.{minimum}-none" if apple else f"{arch}-linux-gnu.{minimum}"
            flags = "-C panic=unwind " + (f"-C target-feature=+crt-static -C link-arg={subsystem}" if mingw else
                                         f"-C link-arg=-target -C link-arg={zig_target}" if apple else
                                         "-C link-arg=-static-libgcc")
            env = {"RUSTFLAGS": flags, "RUSTC": str(tools / "rustc"), "RUSTUP_TOOLCHAIN": proof.STABLE,
                   "CARGO_NET_OFFLINE": "true", "CARGO_INCREMENTAL": "0", "CARGO_PROFILE_RELEASE_OPT_LEVEL": "3",
                   "CARGO_PROFILE_RELEASE_DEBUG_ASSERTIONS": "false", "CARGO_PROFILE_RELEASE_CODEGEN_UNITS": "1",
                   "CARGO_PROFILE_RELEASE_LTO": "thin", "CARGO_PROFILE_RELEASE_PANIC": "unwind"}
            if apple:
                env.update(MACOSX_DEPLOYMENT_TARGET=minimum, SDKROOT="")
            backend = "cargo" if mingw else "cargo-zigbuild"
            paths = {"rustc", "runtime", "cargo", backend}
            env["CARGO_TARGET_DIR"] = (producer / "build/work/release/rust" / key / "cargo").as_posix()
            for name in paths - {"rustc", "runtime"}:
                self.put(self.tool_directory / name, name.encode())
            if mingw:
                linker = f"{arch}-w64-mingw32-clang"
                paths.add("clang-target-wrapper.sh")
                self.put(self.tool_directory / "clang-target-wrapper.sh", b"same compiler frontend for both driver aliases")
                paths.add(linker)
                self.put(self.tool_directory / linker, linker.encode())
                env["CARGO_TARGET_" + triple.upper().replace("-", "_") + "_LINKER"] = str(tools / linker)
            else:
                paths.add("zig")
                self.put(self.tool_directory / "zig", b"zig tool fixture")
                work = producer / "build/work/release/rust" / key
                zig = work / "zig-driver" if family == "zig" else tools / "zig"
                if family == "zig":
                    env.update(BARRY_REAL_ZIG=str(tools / "zig"), BARRY_ZIG_LINK_TARGET=zig_target,
                               BARRY_ZIG_LINK_LOGS=str(work / "linker-logs"))
                    env["CARGO_TARGET_" + triple.upper().replace("-", "_") + "_LINKER"] = str(work / "zig-clang")
                env["CARGO_ZIGBUILD_ZIG_PATH"] = str(zig)
            libstd = f"lib/rustlib/{triple}/lib/libstd-fixture.rlib"
            self.put(self.tool_directory / libstd, triple.encode())
            records_by_target = records(self.project_root, {f"fixture-tools/rust/{name}" for name in paths | {libstd}})
            provision = {"rust": proof.STABLE, "versions": pins, "files_identity": fingerprint(records_by_target)}
            lane = f"rust/{key}"
            command(lane, "build.log", env, [tools / backend, "build" if mingw else "zigbuild",
                    "--release", "--locked", "--offline", "--message-format=json-render-diagnostics",
                    "--target", triple + (".2.17" if family == "zig" else ""), "-p", "barry-consumer"])
            static_name = "barry-static.lib" if mingw else "libbarry.a"
            native = release / "native/products/native" / key
            for role in ("rust_consumer", "rust_rlib", "c_static_consumer", "c_shared_consumer", "cpp_smoke"):
                relative = self.roles[f"{key}/{role}"]
                binary = rust_archive(key) if role == "rust_rlib" else rust_executable(key)
                self.put(self.products / relative, binary).chmod(0o644 if role == "rust_rlib" else 0o755)
            linux_links = []
            for role, log in (("c_static_consumer", "c-static.log"), ("c_shared_consumer", "c-shared.log"), ("cpp_smoke", "cpp.log")):
                cpp, shared = role == "cpp_smoke", role == "c_shared_consumer"
                if mingw:
                    driver = [tools / (linker + ("++" if cpp else "")), "-static", "-municode", subsystem]
                else:
                    driver = [zig, "c++" if cpp else "cc", "-target", zig_target]
                    if key == "linux-arm64":
                        driver.append("-Wl,--fix-cortex-a53-843419")
                defines = ["-DBARRY_CONSUMER_SHARED"] if shared else []
                link = (["-ldl"] if family == "zig" else []) if shared else [native / static_name, "-lSystem"]
                src = producer / ("tools/consumers/cpp/barry_smoke.cpp" if cpp else "tools/consumers/c/barry_consumer.c")
                args = [*driver, "-O2", "-std=c++17" if cpp else "-std=c11", "-I" + str(native),
                        *defines, src, *link, "-o", release / "rust/products" / self.roles[f"{key}/{role}"]]
                command(lane, log, env, args)
                if family == "zig":
                    linux_links.append(linux_link_fixture([str(tools / "zig"), *map(str, args[1:])], zig_target))
            self.put(self.native / key / static_name, b"fixture static archive")
            self.put(self.native / key / target["output"], b"fixture shared library")
            native_receipt = {"tool_inventories": {key: records_by_target}, "provisioning": {key: provision},
                              "link_flags": {key: "-lSystem"}}
            self.put(self.native / key / "build.json", json.dumps(native_receipt).encode())
            self.rust_variants[key] = {"triple": triple, "tools": records_by_target, "provisioning": provision,
                                       "rustflags": flags, "audits": proof.rust_variant_audits(self.products / key, key),
                                       "native_receipt": records(self.native, [f"{key}/build.json"])[f"{key}/build.json"]}
            if family == "zig":
                deps = work / "cargo" / triple / "release/deps"
                for name in ("libbarry.so", "barry_consumer-0123456789abcdef"):
                    args = [str(tools / "zig"), "cc", "-target", zig_target, str(deps / "input.o"), "-Wl,-O1"]
                    if name.endswith(".so"):
                        args.append("-shared")
                    if key == "linux-arm64":
                        args.append("-Wl,--fix-cortex-a53-843419")
                    else:
                        args.append("-m64")
                    linux_links.append(linux_link_fixture([*args, "-o", str(deps / name)], zig_target))
                self.rust_variants[key]["linux_links"] = linux_links
        command("rust", "source-crate.log", {
            "RUSTC": str(tools / "rustc"), "RUSTUP_TOOLCHAIN": "1.99.1",
            "CARGO_NET_OFFLINE": "true", "RUSTFLAGS": "",
            "CARGO_TARGET_DIR": str(producer / "build/work/release/rust/cargo"),
        }, [tools / "cargo", "package", "--offline", "--locked", "--allow-dirty", "--package", "barry"], "package")
        command("rust", "rustc-version.log", {"RUSTC": str(tools / "rustc")}, [tools / "rustc", "-vV"], "tool-version")

    def source_crate(self, *, changed=None, version=VERSION):
        crate_root = self.project_root / "src/rust"
        members = {Path(source).relative_to("src/rust").as_posix(): (self.project_root / source).read_bytes()
                   for source in self.rust_sources | (self.assets - {"LICENSE"})}
        members.update({
            "Cargo.toml.orig": (crate_root / "Cargo.toml").read_bytes(),
            "Cargo.toml": (f'[package]\nname = "barry"\nversion = "{version}"\nrust-version = "1.99.1"\n'
                           'license = "MIT"\nlicense-file = "LICENSE"\nreadme = "README.md"\n').encode(),
            "Cargo.lock": b"version = 4\n", "README.md": (crate_root / "README.md").read_bytes(),
            "LICENSE": (self.project_root / "LICENSE").read_bytes(),
        })
        if changed is not None:
            name, contents = changed
            if contents is None:
                del members[name]
            else:
                members[name] = contents
        path = self.products / self.roles["rust_source_crate"]
        with tarfile.open(path, "w:gz") as archive:
            for name, contents in members.items():
                member = tarfile.TarInfo(f"barry-{VERSION}/{name}")
                member.size = len(contents)
                archive.addfile(member, BytesIO(contents))
        path.chmod(0o644)

    def java_products(self):
        group = "de.firehead.barry"
        exports = ",".join(f'{group}{suffix};version="{VERSION}"' for suffix in
                           ("", ".input", ".input.symbologies", ".output", ".symbologies"))
        for variant in ("all", "android", "linux", "macos", "windows"):
            artifact = f"barry-{variant}"
            self.put(self.products / variant / "pom.xml", pom(artifact, VERSION))
            with zipfile.ZipFile(self.products / variant / f"{artifact}.jar", "w") as jar:
                jar.writestr("META-INF/MANIFEST.MF",
                             f"Manifest-Version: 1.0\nBundle-SymbolicName: {group}.{variant}\n"
                             f"Bundle-Version: {VERSION}\nImplementation-Version: {VERSION}\nExport-Package: {exports}\n\n")
        artifact = "barry-consumers"
        maven = f"META-INF/maven/{group}/{artifact}"
        with zipfile.ZipFile(self.products / self.roles["java_consumer_jar"], "w") as jar:
            jar.writestr("META-INF/MANIFEST.MF",
                         f"Manifest-Version: 1.0\nClass-Path: {self.roles['java_consumer_library']}\n\n")
            jar.writestr(f"{maven}/pom.xml", pom(artifact, VERSION))
            jar.writestr(f"{maven}/pom.properties", f"groupId={group}\nartifactId={artifact}\nversion={VERSION}\n")

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def receipt(self):
        tools = ({name: fact for variant in self.rust_variants.values() for name, fact in variant["tools"].items()}
                 if self.target == "rust" else records(self.project_root, [str(path) for path in self.tool_directory.iterdir()]))
        value = {"schema_version": 5 if self.target == "rust" else 4,
                 "library_version": VERSION, "target": self.target, "target_scope": [self.target],
                 "created_at": "2026-11-05T00:00:00+00:00",
                 "sources": records(self.project_root, self.sources), "assets": records(self.project_root, self.assets),
                 "execution_config": deepcopy(self.config), "runtime": deepcopy(self.runtime),
                 "toolchains": {"files": tools, "rustc_verbose": self.compiler,
                                "channel": "nightly-2026-10-23" if self.target == "wasm-threads" else "1.99.1"},
                 "artifacts": self.roles, "artifact_inventory": records(self.products, self.product_names),
                 "commands": []}
        value["toolchains"]["identity"] = fingerprint(value["toolchains"])
        if self.target == "rust":
            value["rust_build_info"] = {"producer": self.host, "scope": "host-only" if len(self.rust_keys) == 1 else "desktop",
                                        "targets": list(self.rust_keys), "variants": self.rust_variants,
                                        "native_manifest": records(self.native, ["native-manifest.json"])["native-manifest.json"]}
            value["commands"] = self.rust_commands
        self.reidentify(value)
        return value

    @staticmethod
    def reidentify(value):
        value["execution_identity"] = fingerprint({"target": value["target"], "library_version": value["library_version"],
            "sources": value["sources"],
            "assets": value["assets"], "execution_config": value["execution_config"], "runtime": value["runtime"],
            "tools": value["toolchains"]["files"], "artifacts": value["artifact_inventory"],
            **({"rust_build_info": value["rust_build_info"]} if value["target"] == "rust" else {})})
        value["build_identity"] = fingerprint({k: v for k, v in value.items() if k != "build_identity"})

    def publish(self, value=None, *, reseal=True):
        value = deepcopy(self.value if value is None else value)
        if reseal:
            self.reidentify(value)
        self.path.write_text(json.dumps(value, allow_nan=False), encoding="utf-8")
        return value

    def authenticate(self, **kwargs):
        return proof.authenticate_build(self.path, required_targets=(self.target,), **kwargs)

    def authenticate_producer(self):
        return proof.authenticate_producer(self.path, required_targets=(self.target,))


@contextmanager
def owned_build_receipt(root, target="rust", **options):
    fixture = BuildReceipt(root, target, **options)
    with ExitStack() as stack:
        stack.enter_context(patch.object(proof, "ROOT", fixture.project_root))
        stack.enter_context(patch.object(native_build, "ROOT", fixture.project_root))
        stack.enter_context(patch.object(native_tools, "MANIFEST", fixture.project_root / "tools/native-targets.json"))
        def tool_paths(requested, *, rust_keys=None):
            if requested != target or (target == "rust" and tuple(rust_keys or ()) != fixture.rust_keys):
                raise AssertionError("unrelated tool discovery")
            return tuple(sorted(path for path in fixture.tool_directory.rglob("*") if path.is_file()))
        stack.enter_context(patch.object(proof, "tool_paths", side_effect=tool_paths))
        yield fixture


class JavaHomeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.bin = self.root / "usr/bin"
        self.bin.mkdir(parents=True)
        environment = patch.dict(os.environ, {"JAVA_HOME": "", "PATH": str(self.bin)})
        environment.start()
        self.addCleanup(environment.stop)
        self.enterContext(patch.object(proof.platform, "system", return_value="Linux"))

    def jdk(self, name):
        home = self.root / name
        (home / "bin").mkdir(parents=True)
        (home / "release").write_text('JAVA_VERSION="17"\n')
        for tool in ("java", "javac"):
            path = home / "bin" / tool
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
        return home

    def test_linux_alternatives_chains_resolve_to_the_complete_jdk(self):
        home = self.jdk("usr/lib/jvm/jdk-17")
        alternatives = self.root / "etc/alternatives"
        alternatives.mkdir(parents=True)
        for tool in ("java", "javac"):
            (alternatives / tool).symlink_to(home / "bin" / tool)
            (self.bin / tool).symlink_to(alternatives / tool)
        self.assertEqual(proof.java_home(), home)

    def test_compiler_home_wins_over_a_different_path_runtime(self):
        compiler_home = self.jdk("compiler-jdk")
        runtime_home = self.jdk("runtime-jdk")
        (self.bin / "javac").symlink_to(compiler_home / "bin/javac")
        (self.bin / "java").symlink_to(runtime_home / "bin/java")
        with patch.object(proof.platform, "system", return_value="Darwin"), \
                patch.object(proof.subprocess, "check_output", return_value=str(runtime_home)):
            self.assertEqual(proof.java_home(), compiler_home)

    def test_runtime_location_is_tried_when_compiler_location_is_a_wrapper(self):
        home = self.jdk("jdk")
        (self.bin / "java").symlink_to(home / "bin/java")
        wrapper = self.bin / "javac"
        wrapper.write_text("#!/bin/sh\nexit 0\n")
        wrapper.chmod(0o755)
        self.assertEqual(proof.java_home(), home)

    def test_explicit_home_wins_and_invalid_override_does_not_fall_back(self):
        path_home = self.jdk("path-jdk")
        explicit_home = self.jdk("explicit-jdk")
        self.enterContext(patch.object(proof.platform, "system", return_value="Darwin"))
        self.enterContext(patch.object(proof.subprocess, "check_output", return_value=str(path_home)))
        os.environ["PATH"] = str(path_home / "bin")
        os.environ["JAVA_HOME"] = str(explicit_home)
        self.assertEqual(proof.java_home(), explicit_home)
        for home in (self.root / "missing-jdk", explicit_home):
            with self.subTest(home=home):
                if home == explicit_home:
                    (home / "bin/javac").unlink()
                os.environ["JAVA_HOME"] = str(home)
                with self.assertRaisesRegex(ValueError, "JAVA_HOME.*PATH"):
                    proof.java_home()

    def test_unset_home_and_incomplete_path_have_actionable_failure(self):
        os.environ.pop("JAVA_HOME")
        with self.assertRaisesRegex(ValueError, "JAVA_HOME.*PATH"):
            proof.java_home()
        runtime_home = self.jdk("jre")
        (runtime_home / "bin/javac").unlink()
        (self.bin / "java").symlink_to(runtime_home / "bin/java")
        with self.assertRaisesRegex(ValueError, "JAVA_HOME.*PATH"):
            proof.java_home()

    def test_macos_uses_system_jdk_when_path_tools_are_launchers(self):
        for name in ("java", "javac"):
            wrapper = self.bin / name
            wrapper.write_text("#!/bin/sh\nexit 1\n")
            wrapper.chmod(0o755)
        home = self.jdk("Library/Java/JavaVirtualMachines/Temurin 25.jdk/Contents/Home")
        with patch.object(proof.platform, "system", return_value="Darwin"), \
                patch.object(proof.subprocess, "check_output", return_value=str(home) + "\n") as lookup:
            self.assertEqual(proof.java_home(), home)
        self.assertEqual(["/usr/libexec/java_home", "-F"], lookup.call_args.args[0])

    def test_macos_reports_no_jdk_when_system_lookup_fails_or_returns_an_incomplete_home(self):
        incomplete = self.jdk("jre")
        (incomplete / "bin/javac").unlink()
        with patch.object(proof.platform, "system", return_value="Darwin"), \
                patch.object(proof.subprocess, "check_output",
                             side_effect=[subprocess.CalledProcessError(1, "java_home"),
                                          FileNotFoundError("java_home"), "relative", str(incomplete)]):
            for _ in range(4):
                with self.assertRaisesRegex(ValueError, "JAVA_HOME.*PATH"):
                    proof.java_home()


class RustBuildProofTests(unittest.TestCase):
    def fixture(self, target="rust", **options):
        temporary = tempfile.TemporaryDirectory(prefix="barry-proof-")
        self.addCleanup(temporary.cleanup)
        context = owned_build_receipt(temporary.name, target, **options)
        fixture = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.assertEqual(fixture.authenticate()["execution_identity"], fixture.value["execution_identity"])
        return fixture

    def test_linux_arm_spellings_authenticate_compiled_sources_and_reject_mutation(self):
        for machine in ("aarch64", "arm64"):
            with self.subTest(machine=machine), \
                    patch.object(proof.platform, "system", return_value="Linux"), \
                    patch.object(proof.platform, "machine", return_value=machine), \
                    tempfile.TemporaryDirectory() as directory, owned_build_receipt(directory) as fixture:
                arm = fixture.project_root / "src/rust/src/execution/arm64.rs"
                self.assertIn(arm, proof.source_paths(("rust",)))
                self.assertEqual(proof.host_triple(), "aarch64-unknown-linux-gnu")
                self.assertEqual(fixture.authenticate()["target"], "rust")
                arm.write_bytes(arm.read_bytes() + b"changed compiled ARM execution")
                with self.assertRaisesRegex(ValueError, "source/assets membership or contents"):
                    fixture.authenticate()

    def test_all_exact_scopes_accept_independent_receipts(self):
        for target in ("rust", "java", "wasm", "wasm-threads"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                with owned_build_receipt(directory, target) as fixture:
                    result = fixture.authenticate()
                    self.assertEqual(result["target"], target)
                    self.assertEqual(result["artifacts"], {role: str(fixture.products / name)
                                                         for role, name in fixture.roles.items()})
                    for other in {"rust", "java", "wasm", "wasm-threads"} - {target}:
                        with self.assertRaises(ValueError):
                            proof.authenticate_build(fixture.path, required_targets=(other,))

    def test_removed_applications_are_not_current_or_mixed_proof_scopes(self):
        fixture = self.fixture("java")
        for target in ("desktop", "java-gui"):
            with self.subTest(target=target):
                fixture.publish({**fixture.value, "target": target, "target_scope": [target]})
                with self.assertRaisesRegex(ValueError, "invalid build target scope"):
                    proof.authenticate_build(fixture.path, required_targets=(target,))
                fixture.publish({**fixture.value, "target_scope": ["java", target]})
                with self.assertRaisesRegex(ValueError, "target scope"):
                    fixture.authenticate()

    def test_resealed_application_payloads_cannot_hide_in_java_products(self):
        for name in ("barry-java-gui.jar", "common/barry-python-gui.app/Contents/MacOS/barry-python-gui",
                     f"barry-python-gui-{VERSION}-linux-x86_64.tar.gz"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory, \
                    owned_build_receipt(directory, "java") as fixture:
                fixture.put(fixture.products / name, b"unselected application")
                fixture.product_names.add(name)
                fixture.publish(fixture.receipt())
                with self.assertRaisesRegex(ValueError, "retired application member"):
                    fixture.authenticate()

    def test_current_build_rejects_recorded_historical_runtime_without_a_shim(self):
        fixture = self.fixture()
        historical = deepcopy(fixture.value)
        historical["runtime"] = {"profile": "owned-rust-v1", "flags": [], "abi": 5}
        fixture.publish(historical)
        with self.assertRaisesRegex(ValueError, "runtime"):
            fixture.authenticate()
        historical["schema_version"] = 4
        historical["native_build_info"] = historical.pop("rust_build_info")
        fixture.publish(historical, reseal=False)
        with self.assertRaisesRegex(ValueError, "schema"):
            fixture.authenticate()

    def test_resealed_contract_and_capability_changes_are_rejected(self):
        fixture = self.fixture()
        for field, value in (("options_contract", 1), ("protocol_version", True), ("protocol_version", 3),
                             ("execution_profile", "shared-pool-v1"),
                             ("allocation", "fixed-two"), ("auto_participants", "two"),
                             ("supported_symbologies", 16383), ("participants", 2)):
            changed = deepcopy(fixture.value)
            changed["runtime"][field] = value
            fixture.publish(changed)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "runtime"):
                fixture.authenticate()

    def test_rust_authentication_requires_no_java_or_build(self):
        fixture = self.fixture()
        with patch.object(proof, "toolchain_dir", side_effect=AssertionError("tool installation forbidden")), \
                patch.object(proof.shutil, "which", side_effect=AssertionError("Java discovery forbidden")):
            self.assertEqual(fixture.authenticate()["rust_build_info"]["producer"], fixture.host)
        self.assertFalse((fixture.project_root / "src/java").exists())

    def test_changed_added_removed_live_members_rejected(self):
        fixture = self.fixture()
        groups = ((fixture.project_root, "src/rust/src/lib.rs"),
                  (fixture.project_root, "tools/build_clean.py"),
                  (fixture.project_root, "src/rust/src/assets/DM_LAYOUT.rs"),
                  (fixture.products, "linux-x86_64/barry-consumer"),
                  (fixture.products, "README.md"))
        for base, name in groups:
            path = base / name
            original = path.read_bytes()
            mode = path.stat().st_mode & 0o777
            for operation in ("change", "remove"):
                with self.subTest(name=name, operation=operation):
                    if operation == "change":
                        path.write_bytes(original + b"changed")
                    else:
                        path.unlink()
                    with self.assertRaises(ValueError):
                        fixture.authenticate()
                    path.write_bytes(original)
                    path.chmod(mode)
            extra = base / ("extra.rs" if base == fixture.project_root else "extra")
            if base == fixture.project_root:
                extra = base / "src/rust/src/extra.rs"
            extra.write_bytes(b"new member")
            with self.subTest(name=str(extra)), self.assertRaises(ValueError):
                fixture.authenticate()
            extra.unlink()

    def test_versioned_roles_follow_workspace_or_explicit_selected_version(self):
        fixture = self.fixture("java")
        workspace = fixture.project_root / "Cargo.toml"
        original = workspace.read_bytes()
        for version in (VERSION, "2.10.3"):
            workspace.write_bytes(original.replace(VERSION.encode(), version.encode()))
            with self.subTest(version=version):
                self.assertEqual(proof.artifact_roles("java")["java_jar"], "all/barry-all.jar")
                self.assertEqual(proof.artifact_roles("java")["java_consumer_library"], f"lib/barry-all-{version}.jar")
                self.assertEqual(proof.artifact_roles("android")["android_aar"], f"android/barry-{version}.aar")
                self.assertEqual(proof.artifact_roles("python")["python_wheel_linux-x86_64"],
                                 f"python/barry_scanner-{version}-py3-none-manylinux_2_17_x86_64.whl")
        self.assertEqual(proof.artifact_roles("android", version=VERSION)["android_aar"], f"android/barry-{VERSION}.aar")

    def test_portable_rust_roles_and_source_scope_do_not_depend_on_consumer_or_producer(self):
        fixture = self.fixture(producer="x86_64-unknown-linux-gnu")
        with patch.object(proof.platform, "system", return_value="Windows"), \
                patch.object(proof.platform, "machine", return_value="ARM64"):
            result = fixture.authenticate(expected_version=VERSION)
        self.assertEqual(result["rust_build_info"]["producer"], fixture.host)
        self.assertEqual(result["rust_build_info"]["targets"], list(native_tools.DESKTOP_PLATFORMS))
        self.assertEqual(Path(result["artifacts"]["windows-arm64/c_shared_consumer"]).name, "barry-c-shared.exe")
        self.assertEqual(Path(result["artifacts"]["macos-arm64/rust_consumer"]).name, "barry-consumer")
        self.assertFalse(any(role.endswith(("/c_static", "/c_shared")) for role in result["artifacts"]))
        self.assertIn("src/rust/src/execution/arm64.rs", result["sources"])

    def test_resealed_internal_package_version_is_checked_without_tools(self):
        fixture = self.fixture("wasm")
        product = fixture.products / "wasm/package.json"
        product.write_text(json.dumps({"name": "@slartie/barry", "version": "2.10.3"}))
        fixture.publish(fixture.receipt())
        with self.assertRaisesRegex(ValueError, r"package\.json version"):
            fixture.authenticate(expected_version=VERSION)

    def test_resealed_rust_source_crate_still_binds_version_sources_and_notices(self):
        fixture = self.fixture()
        for change, diagnostic in (
            ({"version": "2.10.3"}, "standalone Barry release"),
            ({"changed": ("src/lib.rs", b"changed")}, "differs from the checkout: src/lib.rs"),
            ({"changed": ("NOTICE-DotCode", None)}, "missing Rust source crate members: NOTICE-DotCode"),
            ({"changed": ("build.rs", b"unselected build script")}, "unexpected Rust source crate member"),
        ):
            with self.subTest(change=change):
                fixture.source_crate(**change)
                fixture.publish(fixture.receipt())
                with self.assertRaisesRegex(ValueError, diagnostic):
                    fixture.authenticate()

    def test_proof_version_must_match_the_selected_release(self):
        fixture = self.fixture()
        with self.assertRaisesRegex(ValueError, r"library_version must be 2\.10\.3"):
            fixture.authenticate(expected_version="2.10.3")
        value = deepcopy(fixture.value)
        value["library_version"] = "2.10.3"
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, rf"library_version must be {re.escape(VERSION)}$"):
            fixture.authenticate()

    def test_resealed_replacement_protocol_classpath_is_rejected(self):
        fixture = self.fixture("java")
        (fixture.products / fixture.roles["java_consumer_library"]).write_bytes(b"different runtime")
        value = deepcopy(fixture.value)
        value["artifact_inventory"] = records(fixture.products, fixture.product_names)
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "classpath"):
            fixture.authenticate()

    def test_android_compile_helper_is_bound_for_all_java_targets(self):
        fixture = self.fixture("java")
        fixture.put(fixture.project_root / "tools/package_android.py", b"packager")
        helper = fixture.project_root / "tools/compile_java_android.py"
        for target in ("java", "android"):
            with self.subTest(target=target):
                sources = proof.source_paths((target,))
                self.assertIn(helper, sources)
                self.assertIn(fixture.project_root / "tools/java_product.py", sources)
                self.assertIn(fixture.project_root / "tools/java_api_baseline.py", sources)
                self.assertIn(fixture.project_root / "src/java/api/1.0.1-jni12.txt", sources)
        helper.write_bytes(b"changed Android compilation")
        with self.assertRaisesRegex(ValueError, "source/assets membership or contents"):
            fixture.authenticate()

    def test_wasm_node_admission_sources_are_authenticated_without_native_node_discovery(self):
        for target in ("wasm", "wasm-threads"):
            fixture = self.fixture(target)
            for relative in ("tools/browser_runtime.py", "tools/native-provision.json",
                             "tools/browser_runtime_pins.json", "src/wasm/js/frame-input.mjs",
                             "src/wasm/js/barry-error.mjs"):
                path = fixture.project_root / relative
                original = path.read_bytes()
                self.assertIn(path, proof.source_paths((target,)))
                path.write_bytes(original + b"changed admission policy")
                with self.subTest(target=target, source=relative):
                    with self.assertRaisesRegex(ValueError, "source/assets membership or contents"):
                        fixture.authenticate()
                path.write_bytes(original)
            # Even a receipt rehashed after dropping one of the two runtime
            # dependencies must not authorize an undeployable package.
            for name in ("wasm/frame-input.mjs", "wasm/barry-error.mjs"):
                path = fixture.products / name
                content = path.read_bytes()
                path.unlink()
                value = deepcopy(fixture.value)
                del value["artifact_inventory"][name]
                fixture.publish(value)
                with self.subTest(target=target, omitted=name), self.assertRaisesRegex(ValueError, "missing"):
                    fixture.authenticate()
                path.write_bytes(content)
            historical = deepcopy(fixture.value)
            historical["runtime"]["worker_protocol"] = 10
            fixture.publish(historical)
            with self.assertRaisesRegex(ValueError, "runtime"):
                fixture.authenticate()
        native = self.fixture()
        self.assertNotIn(native.project_root / "tools/browser_runtime.py", proof.source_paths(("rust",)))
        self.assertNotIn(native.project_root / "tools/browser_runtime_pins.json", proof.source_paths(("rust",)))

    def test_tampered_recorded_maven_aar_is_rejected_by_producer_custody(self):
        fixture = self.fixture("java")
        prerequisites = fixture.root / "java-prerequisites"
        toolchain = prerequisites / "rust"
        jdk = prerequisites / "jdk"
        maven = prerequisites / "maven"
        repository = prerequisites / "repository"
        for relative in ("rust/bin/rustc", "rust/bin/cargo",
                         "rust/lib/rustlib/fixture-host/lib/std.rlib",
                         "jdk/bin/java", "jdk/bin/javac", "jdk/bin/javap", "jdk/lib/modules",
                         "maven/bin/mvn", "maven/boot/boot.jar", "maven/lib/core.jar",
                         "maven/conf/settings.xml"):
            fixture.put(prerequisites / relative, relative.encode())
        # A temporary recorded AAR, never a live dependency-cache mutation.
        archive = fixture.put(repository / "androidx/camera/camera-core/1.3.4/camera-core-1.3.4.aar",
                              b"")
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("classes.jar", b"test-owned API member")
        for version in ("0.1.0", "0.2.0"):
            fixture.put(repository / f"de/firehead/barry/barry-all/{version}/barry-all-{version}.jar", b"own output")
        with patch.object(proof, "toolchain_dir", return_value=toolchain), \
                patch.object(proof, "host_triple", return_value="fixture-host"), \
                patch.object(proof, "java_home", return_value=jdk), \
                patch.object(proof, "maven_repository", return_value=repository), \
                patch.object(proof, "maven_executable", return_value=maven / "bin/mvn"), \
                patch.object(proof.shutil, "which", side_effect=lambda command: command), \
                patch.object(proof.subprocess, "check_output",
                             return_value="Maven home: " + str(maven) + "\n"), \
                patch.object(proof, "tool_paths", side_effect=REAL_TOOL_PATHS):
            members = proof.tool_paths("java")
            self.assertIn(archive, members)
            for version in ("0.1.0", "0.2.0"):
                self.assertNotIn(repository / f"de/firehead/barry/barry-all/{version}/barry-all-{version}.jar", members)
            value = deepcopy(fixture.value)
            value["toolchains"]["files"] = proof.inventory(members)
            value["toolchains"]["identity"] = proof.toolchain_identity(value["toolchains"])
            fixture.publish(value)
            fixture.authenticate_producer()
            archive.write_bytes(b"tampered temporary AAR bytes")
            fixture.authenticate()
            with self.assertRaisesRegex(ValueError, "tool membership or contents"):
                fixture.authenticate_producer()

    def test_live_producer_tool_changes_do_not_require_consumer_tool_access(self):
        fixture = self.fixture()
        fixture.authenticate_producer()
        path = fixture.tool_directory / "runtime"
        original = path.read_bytes()
        for operation in ("change", "remove", "add"):
            with self.subTest(operation=operation):
                extra = fixture.tool_directory / "extra"
                if operation == "change":
                    path.write_bytes(original + b"changed")
                elif operation == "remove":
                    path.unlink()
                else:
                    extra.write_bytes(b"new tool")
                fixture.authenticate()
                with self.assertRaisesRegex(ValueError, "tool membership or contents"):
                    fixture.authenticate_producer()
                path.write_bytes(original)
                if extra.exists():
                    extra.unlink()

    def test_portable_consumption_never_opens_absolute_producer_paths(self):
        for target in ("rust", "java", "wasm", "wasm-threads"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                with owned_build_receipt(directory, target) as fixture:
                    value = deepcopy(fixture.value)
                    if target != "rust":
                        value["toolchains"]["files"] = {
                            "/producer-only/barry/" + Path(name).name: fact
                            for name, fact in value["toolchains"]["files"].items()}
                        value["toolchains"]["identity"] = fingerprint({
                            key: fact for key, fact in value["toolchains"].items() if key != "identity"})
                        fixture.publish(value)

                    def guard(method):
                        def guarded(path, *args, **kwargs):
                            if path.as_posix().startswith(("/producer-only/", "/offline producer/")):
                                raise AssertionError("portable consumer accessed a producer path")
                            return method(path, *args, **kwargs)
                        return guarded

                    with patch.object(Path, "open", guard(Path.open)), \
                            patch.object(Path, "stat", guard(Path.stat)), \
                            patch.object(Path, "resolve", guard(Path.resolve)), \
                            patch.object(proof, "tool_paths", side_effect=AssertionError("producer discovery")), \
                            patch.object(proof, "java_home", side_effect=AssertionError("producer JDK discovery")), \
                            patch.object(proof, "toolchain_dir", side_effect=AssertionError("producer compiler discovery")):
                        self.assertEqual(fixture.authenticate()["target"], target)

    def test_resealed_omitted_or_injected_inventory_members_rejected(self):
        fixture = self.fixture()
        for field in ("sources", "assets", "artifact_inventory"):
            for mutation in ("omit", "inject"):
                value = deepcopy(fixture.value)
                if mutation == "omit":
                    value[field].pop(next(iter(value[field])))
                else:
                    value[field]["invented.rs"] = {"sha256": "a" * 64, "size": 3}
                fixture.publish(value)
                with self.subTest(field=field, mutation=mutation), self.assertRaises(ValueError):
                    fixture.authenticate()
        for mutation in ("omit", "inject"):
            value = deepcopy(fixture.value)
            tools = value["toolchains"]["files"]
            if mutation == "omit":
                tools.pop(next(iter(tools)))
            else:
                tools["invented-tool"] = {"sha256": "a" * 64, "size": 3}
            fixture.publish(value)
            with self.subTest(tool=mutation), self.assertRaises(ValueError):
                fixture.authenticate()
            # Updating the top-level digest cannot make an inconsistent variant
            # projection authenticate without consulting the actual build files.
            value["toolchains"]["identity"] = fingerprint({
                key: fact for key, fact in value["toolchains"].items() if key != "identity"})
            fixture.publish(value)
            with self.subTest(resealed_tool=mutation), self.assertRaisesRegex(ValueError, "compiler inventory|exact target union"):
                fixture.authenticate()

    def test_resealed_runtime_config_compiler_roles_and_identity_tamper(self):
        fixture = self.fixture()
        mutations = [lambda p: p["runtime"].update(flags=["--relaxed"]),
                     lambda p: p["runtime"].update(abi=8),
                     lambda p: p["runtime"].update(abi=13, options_contract=4, protocol_version=8,
                                                   supported_symbologies=0x7fe70, profile="owned-rust-v8"),
                     lambda p: p["execution_config"]["profile"]["release"].update(**{"opt-level": 2}),
                     lambda p: p["toolchains"].update(channel="nightly"),
                     lambda p: p["toolchains"].update(rustc_verbose="rustc unpinned"),
                     lambda p: p["rust_build_info"].update(decoder_features=["c-abi"]),
                     lambda p: p["rust_build_info"]["variants"]["linux-x86_64"].update(rustflags="-C target-cpu=native"),
                     lambda p: p["artifacts"].update({"linux-x86_64/rust_consumer": "cpp-smoke"}),
                     lambda p: p["artifacts"].pop("windows-arm64/cpp_smoke")]
        for index, mutate in enumerate(mutations):
            value = deepcopy(fixture.value)
            mutate(value)
            fixture.publish(value)
            with self.subTest(index=index), self.assertRaises(ValueError):
                fixture.authenticate()
        value = deepcopy(fixture.value)
        value["execution_identity"] = "0" * 64
        value["build_identity"] = fingerprint({k: v for k, v in value.items() if k != "build_identity"})
        fixture.publish(value, reseal=False)
        with self.assertRaisesRegex(ValueError, "execution identity"):
            fixture.authenticate()

    def test_rust_scope_flags_and_all_compile_commands_are_bound(self):
        fixture = self.fixture()
        for mutation in (
                lambda p: p["rust_build_info"].update(scope="host-only"),
                lambda p: p["rust_build_info"]["targets"].reverse(),
                lambda p: p["rust_build_info"]["targets"].append("android-arm64"),
                lambda p: p["rust_build_info"]["targets"].append("linux-arm64"),
                lambda p: p["rust_build_info"]["variants"].pop("windows-arm64"),
                lambda p: p["rust_build_info"]["variants"]["macos-x86_64"].update(triple="aarch64-apple-darwin"),
                lambda p: p["commands"].pop(),
                lambda p: p["commands"].append(p["commands"][0]),
                lambda p: p["commands"][0]["environment"].update(RUSTFLAGS="-C debuginfo=0"),
                lambda p: p["commands"][0]["command"].append("--features=c-abi"),
                lambda p: p["commands"][2]["command"].remove("-DBARRY_CONSUMER_SHARED"),
                lambda p: p["commands"][1].update(command=["short"])):
            value = deepcopy(fixture.value)
            mutation(value)
            fixture.publish(value)
            with self.assertRaises(ValueError):
                fixture.authenticate()
        for key, arch in (("linux-x86_64", "X86_64"), ("linux-arm64", "AARCH64")):
            value = deepcopy(fixture.value)
            for row in value["commands"]:
                if row["lane"] == f"rust/{key}":
                    row["environment"][f"CARGO_TARGET_{arch}_UNKNOWN_LINUX_GNU_LINKER"] = "/foreign/clang"
            fixture.publish(value)
            with self.subTest(target=key), self.assertRaisesRegex(ValueError, "pinned lane"):
                fixture.authenticate()
        value = deepcopy(fixture.value)
        value["commands"][1]["command"].insert(-2, "-lbarry")
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "static consumer link flags"):
            proof.verify_rust_projection({"rust": fixture.authenticate(), "native": fixture.native_scope},
                                         fixture.native, standalone=True)

    def test_host_only_requires_the_producer_and_standalone_matching_native_scope(self):
        fixture = self.fixture(host_only=True, producer="aarch64-apple-darwin")
        selected = fixture.authenticate()
        info = selected["rust_build_info"]
        self.assertEqual((info["scope"], info["targets"]), ("host-only", ["macos-arm64"]))
        self.assertEqual({role.split("/")[0] for role in selected["artifacts"] if "/" in role}, {"macos-arm64"})
        self.assertEqual(Path(selected["artifacts"]["rust_source_crate"]).name, f"barry-{VERSION}.crate")
        documents = {"native": fixture.native_scope, "rust": selected}
        proof.verify_rust_projection(documents, fixture.native, standalone=True)
        with self.assertRaisesRegex(ValueError, "scopes differ"):
            proof.verify_rust_projection(documents, fixture.native)
        with self.assertRaisesRegex(ValueError, "scopes differ"):
            proof.verify_rust_projection({**documents, "java": {}}, fixture.native, standalone=True)
        with self.assertRaisesRegex(ValueError, "scopes differ"):
            proof.verify_rust_projection({"rust": selected, "native": {"target_scope": ["macos-arm64", "linux-arm64"]}},
                                         fixture.native, standalone=True)

    def test_native_manifest_and_each_native_receipt_are_generation_bound(self):
        fixture = self.fixture()
        selected = fixture.authenticate()
        documents = {"native": fixture.native_scope, "rust": selected}
        proof.verify_rust_projection(documents, fixture.native, standalone=True)
        with self.assertRaisesRegex(ValueError, "same-generation"):
            proof.verify_rust_projection(documents, fixture.native.with_name("other"), standalone=True)
        for name in ("native-manifest.json", "windows-arm64/build.json"):
            path = fixture.native / name
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "fingerprint"):
                proof.verify_rust_projection(documents, fixture.native, standalone=True)
            path.write_bytes(original)

    def test_resealed_misleading_binary_metadata_is_independently_rejected(self):
        fixture = self.fixture()
        linux = "linux-x86_64/barry-consumer"
        windows = "windows-arm64/barry-c-shared.exe"
        macos = "macos-arm64/barry-cpp-smoke"
        rlib = "windows-arm64/libbarry.rlib"
        signed = bytearray(rust_executable("macos-arm64"))
        signed[-1] ^= 1
        for relative, replacement in (
                (linux, rust_executable("linux-arm64")),
                (linux, rust_executable("linux-x86_64", glibc="2.28")),
                (linux, elf("x86_64")),
                (windows, rust_executable("windows-x86_64")),
                (windows, pe("arm64")),
                (macos, macho()),
                (macos, signed),
                (rlib, rust_archive("windows-arm64", object_key="windows-x86_64")),
                (rlib, rust_archive("windows-arm64", c_exports=("barry_abi_version",)))):
            path = fixture.products / relative
            before = path.read_bytes()
            path.write_bytes(replacement)
            value = deepcopy(fixture.value)
            value["artifact_inventory"] = records(fixture.products, fixture.product_names)
            fixture.publish(value)
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                fixture.authenticate()
            path.write_bytes(before)
        value = deepcopy(fixture.value)
        value["rust_build_info"]["variants"]["linux-x86_64"]["audits"]["rust_consumer"]["runtime_verification"] = "executed"
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "audit metadata"):
            fixture.authenticate()

    def test_exact_artifact_layout_and_execute_mode_survive_resealing(self):
        fixture = self.fixture()
        runner = fixture.products / "linux-x86_64/barry-consumer"
        if os.name != "nt":
            runner.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "Unix mode"):
                fixture.authenticate()
            runner.chmod(0o755)
        for name in ("linux-x86_64/libbarry.a", "libbarry.so", "notices/extra/libbarry.dll"):
            extra = fixture.put(fixture.products / name, b"unexpected native library")
            value = deepcopy(fixture.value)
            value["artifact_inventory"].update(records(fixture.products, [name]))
            fixture.publish(value)
            with self.subTest(name=name), self.assertRaises(ValueError):
                fixture.authenticate()
            extra.unlink()

    def test_posix_inventory_on_windows_and_archive_alias_rejection(self):
        base = PureWindowsPath("C:/Checkout")
        fact = {"sha256": "a" * 64, "size": 2}
        with patch.object(proof, "facts", return_value=fact):
            self.assertEqual(proof.inventory([base / "sources" / "Ünicode"], base=base), {"sources/Ünicode": fact})
        self.assertEqual(docker_distribution._name("dist/rust/windows-arm64/barry-consumer.exe"),
                         "dist/rust/windows-arm64/barry-consumer.exe")
        for name in ("C:/outside", "dist/name:stream", "dist/NUL.ext", "dist/name.", "../outside",
                     "dist/name ", "dist/./name", "dist/.GIT/index", "dist\\name"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "archive path"):
                docker_distribution._name(name)

    def test_cleanup_recognizes_current_and_historical_rust_proofs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            release = root / "build/releases/a/rust"
            release.mkdir(parents=True)
            cache = root / "build/work/a/rust/windows-arm64/cargo"
            cache.mkdir(parents=True)
            (cache / "temporary").write_bytes(b"cache")
            fact = {"sha256": "a" * 64, "size": 2}
            base = {"library_version": VERSION, "target": "rust", "target_scope": ["rust"], "sources": {}, "assets": {},
                    "toolchains": {"files": {"/foreign/producer/rustc": fact}},
                    "artifact_inventory": {"windows-arm64/barry-consumer.exe": fact}}
            info = {"targets": ["windows-arm64"], "variants": {"windows-arm64": {"tools": {}, "native_receipt": fact}},
                    "native_manifest": fact}
            path = release / "build.json"
            for value in ({**base, "schema_version": 4}, {**base, "schema_version": 5, "rust_build_info": info}):
                path.write_text(json.dumps(value))
                preview = build_clean.clean(root, dry_run=True)
                self.assertEqual(preview["roots"], ["build/work/a/rust/windows-arm64/cargo"])
            build_clean.clean(root)
            self.assertTrue(path.exists())
            self.assertFalse(cache.exists())

    def test_resealed_malformed_tool_provenance_is_rejected_without_live_discovery(self):
        fixture = self.fixture()
        original = fixture.value["toolchains"]["files"]
        name = next(iter(original))
        valid = deepcopy(original[name])
        malformed = ({}, {name: {**valid, "size": True}},
                     {name: {**valid, "size": -1}}, {name: {**valid, "size": 1.0}},
                     {name: {**valid, "sha256": "x" * 64}},
                     {name: {**valid, "unrecorded": "field"}},
                     {"../producer": valid}, {"producer\\tool": valid},
                     {name: {**valid, "type": "symlink", "target": "/incorrect-link-target"}})
        for files in malformed:
            value = deepcopy(fixture.value)
            value["toolchains"]["files"] = files
            value["toolchains"]["identity"] = fingerprint({
                key: fact for key, fact in value["toolchains"].items() if key != "identity"})
            fixture.publish(value)
            with self.subTest(files=files), \
                    patch.object(proof, "tool_paths", side_effect=AssertionError("live discovery")), \
                    self.assertRaises(ValueError):
                fixture.authenticate()
        for changed_provenance in ({"channel": "nightly"}, {"rustc_verbose": "rustc unpinned"}):
            value = deepcopy(fixture.value)
            value["toolchains"].update(changed_provenance)
            value["toolchains"]["identity"] = fingerprint({
                key: fact for key, fact in value["toolchains"].items() if key != "identity"})
            fixture.publish(value)
            with self.subTest(provenance=changed_provenance), self.assertRaises(ValueError):
                fixture.authenticate()

    def test_numeric_and_boolean_evidence_types_are_exact(self):
        fixture = self.fixture()
        for field in ("sources", "assets", "artifact_inventory"):
            value = deepcopy(fixture.value)
            member = next(iter(value[field]))
            value[field][member]["size"] = float(value[field][member]["size"])
            fixture.publish(value)
            with self.subTest(field=field), self.assertRaises(ValueError):
                fixture.authenticate()
        for field, key, replacement in (("runtime", "abi", 16.0), ("rust_build_info", "native_manifest",
                                                                      {"sha256": "a" * 64, "size": True})):
            value = deepcopy(fixture.value)
            value[field][key] = replacement
            fixture.publish(value)
            with self.subTest(field=field, replacement=replacement), self.assertRaises(ValueError):
                fixture.authenticate()
        for schema in (True, 1, 2, 3, 4, 5.0):
            value = deepcopy(fixture.value)
            value["schema_version"] = schema
            fixture.publish(value)
            with self.assertRaises(ValueError):
                fixture.authenticate()

    def test_fingerprint_duplicate_fields_invalid_scope_and_missing_proof(self):
        fixture = self.fixture()
        value = deepcopy(fixture.value)
        value["created_at"] = "edited without resealing"
        fixture.publish(value, reseal=False)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            fixture.authenticate()
        original = json.dumps(fixture.value)
        for duplicate in ('"target":"rust",', '"runtime":{},'):
            fixture.path.write_text("{" + duplicate + original[1:])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                fixture.authenticate()
        fixture.publish()
        for scope in ((), ("python",), ("rust", "rust"), ("rust", "java")):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                proof.authenticate_build(fixture.path, required_targets=scope)
        for scope in (None, [], ["rust", "rust"], ["java"], ["rust", "java"], "rust"):
            value = deepcopy(fixture.value)
            value["target_scope"] = scope
            fixture.publish(value)
            with self.subTest(recorded_scope=scope), self.assertRaisesRegex(ValueError, "scope"):
                fixture.authenticate()
        fixture.path.unlink()
        with self.assertRaises(FileNotFoundError):
            fixture.authenticate()

    def test_source_and_final_product_symlinks_are_rejected_without_snapshot(self):
        fixture = self.fixture()
        self.assertFalse((fixture.directory / "snapshot").exists())
        for path, target in ((fixture.project_root / "src/rust/src/alias.rs", "lib.rs"),
                             (fixture.products / "escape", fixture.project_root / "src/rust/src/lib.rs"),
                             (fixture.products / "alias", "README.md")):
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "symlink"):
                fixture.authenticate()
            path.unlink()

    def test_resealed_snapshot_field_and_escaping_log_are_rejected(self):
        fixture = self.fixture()
        value = {**fixture.value, "build_snapshot": {}}
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "unexpected build proof fields"):
            fixture.authenticate()
        value = deepcopy(fixture.value)
        value["commands"][0]["log"] = "../build.log"
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "private build log reference"):
            fixture.authenticate()

    def test_resealed_java_proof_cannot_omit_a_required_consumer_pom(self):
        fixture = self.fixture("java")
        (fixture.products / "android/pom.xml").unlink()
        value = deepcopy(fixture.value)
        del value["artifact_inventory"]["android/pom.xml"]
        fixture.publish(value)
        with self.assertRaisesRegex(ValueError, "required final product"):
            fixture.authenticate()

    def test_java_launcher_and_threaded_runtime_are_independently_bound(self):
        for target, mutate in (("java", lambda p: p["runtime"].update(warmup=0)),
                               ("wasm", lambda p: p["runtime"].update(participants=True)),
                               ("wasm-threads", lambda p: p["runtime"].update(participants=4))):
            with tempfile.TemporaryDirectory() as directory, owned_build_receipt(directory, target) as fixture:
                fixture.authenticate()
                if target == "java":
                    with self.assertRaisesRegex(ValueError, "launcher"):
                        fixture.authenticate(java_launcher=fixture.root / "other-java")
                    launcher = fixture.put(fixture.root / "consumer-jdk/bin/java", b"fixture Java executable\n")
                    launcher.chmod(0o755)
                    self.assertEqual(fixture.authenticate(java_launcher=launcher)["runtime"], fixture.runtime)
                    self.assertNotIn("java_launcher", fixture.runtime)
                    with self.assertRaisesRegex(ValueError, "launcher"):
                        fixture.authenticate(java_launcher=Path("relative-java"))
                value = deepcopy(fixture.value)
                mutate(value)
                fixture.publish(value)
                with self.assertRaisesRegex(ValueError, "runtime"):
                    fixture.authenticate()


if __name__ == "__main__":
    unittest.main()
