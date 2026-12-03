# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Build scoped native releases and authenticate them without producer tools.

Local sealing rechecks live tool/source bytes. Portable consumption instead
binds current public sources/assets, recorded producer provenance and every
staged byte, then independently parses foreign binaries. Receipts are unsigned
consistency evidence, not publisher signatures or runtime qualification.
"""
from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import tarfile

import llvm_lipo
import native_audit
from native_tools import FLUTTER_IOS, FLUTTER_SHARED, HostTools, IOS_SLICES, JNI_PLATFORMS, general_notices, targets
import rust_build_proof as proof
import build_feedback as feedback
from product_versions import verify_guide
from release_version import library_version, validate_version

ROOT = proof.ROOT


def source_paths():
    """Enumerate the maintained native recipe and recognition source."""
    sources = {ROOT / name for name in ("Cargo.toml", "Cargo.lock", "src/rust/Cargo.toml", "bindings/c/barry.h",
               "tools/build.py", "tools/build_clean.py", "tools/rust_build_proof.py", "tools/native_build.py", "tools/native_tools.py",
               "tools/native_audit.py", "tools/zig_link.py", "tools/native-targets.json", "tools/provision_native.py",
               "tools/native-provision.json", "tools/android_ndk.py", "tools/android_host.py", "tools/build_feedback.py")}
    sources.add(ROOT / "tools/functional_workers.py")
    sources.update(ROOT / name for name in (
        "tools/llvm_lipo.py", "tools/native_host_dependencies.py", "tools/native_test_fixtures.py",
        "tools/desktop_linux_licenses.py", "tools/desktop_macos_licenses.py",
        "tools/artifact_readme.py", "tools/indexed_notices.py", "tools/release_version.py", "tools/product_versions.py"))
    if (ROOT / "LICENSE").is_file():
        sources.add(ROOT / "LICENSE")
    sources.update(p for p in proof.files(ROOT / "src/rust/src", {".rs"})
                   if "assets" not in p.parts and not p.name.endswith(("_tests.rs", "_vectors.rs")))
    sources.update(path for path in (ROOT / ".cargo/config", ROOT / ".cargo/config.toml",
                   ROOT / ".tools/cargo/config", ROOT / ".tools/cargo/config.toml") if path.exists())
    return sources


def source_inputs(*, version=None):
    """Bind the complete maintained recipe, recognition source and immutable data."""
    # This is the intended Apple SDK policy, not observation of linker children.
    configuration = {"abi": 16, "jni": 12, "options_contract": 6, "supported_symbologies": 0xfee70,
                     "rust": proof.STABLE, "profile": "release", "panic": "unwind", "targets": targets(),
                     "linux_link_policy": {"drop": "-Wl,-O1", "glibc": "2.17", "retain_a53_replay": True},
                     "apple_sdk_policy": {"macos_zigbuild_sdkroot": "", "ios_sdkroot": "absent",
                                          "xcrun": "never", "sdk_paths": "forbidden"}}
    version = library_version(ROOT) if version is None else validate_version(version)
    value = {"library_version": version, "sources": proof.inventory(source_paths()),
             "assets": proof.inventory(proof.asset_paths()), "configuration": configuration}
    return value, proof.digest(value)


def required_exports(jni, *, root=None):
    """Derive C and optional JNI exports from an explicit source root, without tool access."""
    root = ROOT if root is None else Path(root)
    header = (root / "bindings/c/barry.h").read_text()
    # Only external declarations are exports; the typed union selectors live in the header.
    exports = set(re.findall(r"^[A-Za-z_][^\n;{}]*?\b(barry_[A-Za-z0-9_]+)\s*\([^;{}]*\);", header, re.MULTILINE))
    if not exports:
        raise ValueError("C ABI header has no exports")
    if jni:
        # Require implemented entry points, never incidental symbol mentions.
        sources = [p.read_text() for p in proof.files(root / "src/rust/src", {".rs"}) if "assets" not in p.parts]
        exports.update(re.findall(r"\bfn\s+(Java_de_firehead_barry_internal_NativeBridge_[A-Za-z0-9_]+)\s*\(", "\n".join(sources)))
        exports.update(("Java_de_firehead_barry_internal_NativeBridge_abiVersion",
                        "Java_de_firehead_barry_internal_NativeBridge_bridgeVersion",
                        "Java_de_firehead_barry_internal_NativeBridge_optionsContractVersion",
                        "Java_de_firehead_barry_internal_NativeBridge_supportedSymbologyMask",
                        "Java_de_firehead_barry_internal_NativeBridge_create",
                        "Java_de_firehead_barry_internal_NativeBridge_process",
                        "Java_de_firehead_barry_internal_NativeBridge_close"))
    return sorted(exports)


def android_symbols(tools, key):
    """Collect exports of the selected ABI's authenticated API24 NDK stubs."""
    directory = tools.ndk_tools / "sysroot/usr/lib" / targets()[key]["triple"] / "24"
    names = set()
    for path in directory.glob("*.so"):
        if path.read_bytes()[:4] == b"\x7fELF":
            names.update(native_audit.elf(path.read_bytes())["exports"])
    if not names:
        raise ValueError(f"NDK API24 import stubs missing for {key}")
    return sorted(names)


def inspect(path, key, tools=None, *, symbols=None, static=False):
    """Audit either staged shared code or a distributed static implementation."""
    target = dict(targets()[key])
    if static:
        target["format"] = "archive"
    if target["family"] == "android" and not static and symbols is None and tools is not None:
        symbols = android_symbols(tools, key)
    return native_audit.inspect(path, target, required_exports(key in JNI_PLATFORMS), android_symbols=symbols)


def read_json(path):
    """Reject duplicate JSON keys in manifests, receipts and tool locks."""
    return json.loads(path.read_text(), object_pairs_hook=proof._unique_object)


def safe_path(directory, relative):
    """Resolve a release-owned relative path without traversal or symlinks."""
    if not proof.confined_posix(relative):
        raise ValueError("unsafe native receipt path")
    root = directory.resolve()
    path = root / relative
    if path.resolve().as_posix() != path.as_posix() or proof._local_link(path):
        raise ValueError("native receipt path escapes release or differs in case")
    return path


def windows_definition():
    """Describe only the C ABI in import libraries; JNI uses direct DLL loading."""
    return "LIBRARY barry.dll\nEXPORTS\n" + "".join("    " + name + "\n" for name in required_exports(False))


def parse_static_link_flags(output):
    """Return the final compiler's native-static-libs note, or fail if missing.

    Cargo emits diagnostics as JSON while direct rustc emits plain notes. Parse
    rendered messages rather than matching JSON-escaped newlines, and keep the
    compiler's ordering/repetitions: static system-library link order matters.
    """
    rendered = []
    for line in output.splitlines():
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            rendered.append(line)
            continue
        if isinstance(message, dict) and message.get("reason") == "compiler-message":
            rendered.append(message["message"].get("rendered") or "")
    flags = re.findall(r"native-static-libs:[ \t]*([^\n]+)", "\n".join(rendered))
    if not flags or not flags[-1].strip():
        raise ValueError("compiler omitted required native-static-libs; inspect the retained compiler log")
    return flags[-1].strip()


def toolchain_notices(tools, key=None):
    """Return inventory keys and paths for the selected product's notices."""
    notices = {}
    for name in general_notices(read_json(tools.lock)):
        path = Path(name) if Path(name).is_absolute() else ROOT / name
        inventory_name = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
        notices[inventory_name] = path
    if key in IOS_SLICES:
        notices.update({name: Path(name) for name in tools.provisioning[key]["packaging_source"]["notices"]})
    return notices


def stage_toolchain_notices(tools, product, key=None):
    """Attach exact provisioned tool notices without relabeling their licenses."""
    from build import copy
    for path in toolchain_notices(tools, key).values():
        copy(path, product / "notices/toolchains" / proof.digest(str(path))[:12] / path.name)


def authenticate_release(directory, required=JNI_PLATFORMS, *, expected_version=None, exact=False):
    """Authenticate all declared bytes, requiring the requested product subset.

    Default consumption requires all eight JNI products. Explicit Android/iOS
    consumers may accept a declared subset, or project their products from a
    complete release. No compiler, NDK, SDK or producer path is opened here.
    """
    directory = Path(directory).resolve()
    required = tuple(required)
    order = JNI_PLATFORMS + ("ios",)
    if not required or len(set(required)) != len(required) or set(required) - set(order):
        raise ValueError("invalid native release scope")
    manifest = read_json(directory / "native-manifest.json")
    if type(manifest) is not dict or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 3:
        raise ValueError("unsupported native manifest")
    version = library_version(ROOT) if expected_version is None else validate_version(expected_version)
    if manifest.get("library_version") != version:
        raise ValueError(f"{directory / 'native-manifest.json'}: library_version must be {version}")
    scope = manifest.get("target_scope")
    if not isinstance(scope, list) or not scope or scope != [key for key in order if key in scope] or set(required) - set(scope):
        raise ValueError("native target_scope is invalid or lacks required products")
    if exact and tuple(scope) != required:
        raise ValueError("explicit native release scope must exactly match the requested targets")
    if set(manifest.get("artifacts", {})) != set(scope) - {"ios"} or set(manifest.get("products", {})) != ({"ios"} if "ios" in scope else set()):
        raise ValueError("native manifest inventory differs from declared scope")
    if {p.name for p in directory.iterdir()} != set(scope) | {"native-manifest.json", "README.md"} or any(p.is_symlink() for p in directory.iterdir()):
        raise ValueError("unexpected/missing/symlinked native release member")
    if manifest.get("documentation") != {"README.md": proof.facts(directory / "README.md")}:
        raise ValueError("native release documentation changed")
    verify_guide(directory / "README.md", version)
    inputs, identity = source_inputs(version=version)
    if manifest.get("source_identity") != identity:
        raise ValueError("native release source identity is stale")
    for key in scope:
        entry = manifest["products"]["ios"] if key == "ios" else manifest["artifacts"][key]
        if not isinstance(entry, dict) or entry.get("receipt") != f"{key}/build.json":
            raise ValueError("native receipt does not match product")
        receipt_path = safe_path(directory, entry["receipt"])
        receipt = read_json(receipt_path)
        if type(receipt) is not dict:
            raise ValueError("invalid native receipt")
        if receipt.get("receipt_identity") != proof.digest({k: v for k, v in receipt.items() if k != "receipt_identity"}):
            raise ValueError("native receipt fingerprint mismatch")
        if (type(receipt.get("schema_version")) is not int or receipt["schema_version"] != 3
                or receipt.get("target") != key or receipt.get("target_scope") != scope):
            raise ValueError("native receipt scope mismatch")
        if receipt.get("library_version") != version:
            raise ValueError(f"{receipt_path}: library_version must be {version}")
        if receipt.get("features") != (["c-abi"] if key == "ios" else ["c-abi", "jni"]):
            raise ValueError("native receipt feature scope changed")
        if receipt.get("source_identity") != identity or any(proof.canonical(receipt.get(k)) != proof.canonical(v) for k, v in inputs.items()):
            raise ValueError("native receipt source/assets/configuration mismatch")
        validate_provenance(receipt, IOS_SLICES if key == "ios" else (key,))
        product = safe_path(directory, key)
        actual = proof.inventory((p for p in proof.files(product) if p != receipt_path), product)
        if proof.canonical(actual) != proof.canonical(receipt.get("inventory")):
            raise ValueError("native product inventory changed")
        verify_guide(product / "README.md", version)
        binary = safe_path(directory, entry["path"])
        contract = {"abi": 16, "jni": 0 if key == "ios" else 12, "options_contract": 6, "supported_symbologies": 0xfee70}
        if any(type(entry.get(k)) is not int or entry[k] != v for k, v in contract.items()):
            raise ValueError("native ABI/JNI/options/capability mismatch")
        if key == "ios":
            if entry["path"] != "ios/Barry.xcframework.tar.gz":
                raise ValueError("invalid iOS archive path")
            for slice_key in IOS_SLICES:
                slice_dir = product / "slices" / slice_key
                verify_guide(slice_dir / "README.md", version)
                if inspect(slice_dir / "libbarry.a", slice_key) != receipt["audit"][slice_key]:
                    raise ValueError("iOS slice metadata changed")
                validate_consumer_files(slice_dir, slice_key, receipt["link_flags"][slice_key])
            validate_xcframework(product / "Barry.xcframework", product / "slices")
            verify_guide(product / "Barry.xcframework/README.md", version)
            validate_archive(binary, product / "Barry.xcframework")
            settings = read_json(product / "Barry.xcframework/link-settings.json")
            if proof.canonical(settings) != proof.canonical(ios_link_settings(receipt["link_flags"])):
                raise ValueError("XCFramework consumer linkage changed")
            validate_notices(product / "Barry.xcframework")
        else:
            if entry["path"] != f"{key}/{targets()[key]['output']}":
                raise ValueError("native artifact path mismatch")
            validate_consumer_files(product, key, receipt["link_flags"][key])
            symbols = receipt.get("android_symbols")
            if targets()[key]["family"] == "android" and (not isinstance(symbols, list) or not symbols or symbols != sorted(set(symbols))):
                raise ValueError("missing/invalid recorded Android API24 import inventory")
            if inspect(binary, key, symbols=symbols) != receipt.get("audit"):
                raise ValueError("native binary audit changed")
            static = product / ("barry-static.lib" if targets()[key]["family"] == "mingw" else "libbarry.a")
            if inspect(static, key, static=True) != receipt.get("static_audit"):
                raise ValueError("native static archive audit changed")
            if targets()[key]["family"] == "mingw":
                if (product / "barry.def").read_text() != windows_definition():
                    raise ValueError("Windows import definition differs from C ABI exports")
                native_audit.import_library(product / "barry.lib", targets()[key]["architecture"], required_exports(False))
                if (product / "libbarry.dll.a").exists():
                    native_audit.import_library(product / "libbarry.dll.a", targets()[key]["architecture"])
            if targets()[key]["family"] == "zig":
                validate_linux_product(product / "linker-commands", key, receipt["commands"], receipt["tools"])
        expected = proof.facts(binary)
        if any(type(entry.get(k)) is not type(v) or entry.get(k) != v for k, v in expected.items()):
            raise ValueError("native manifest binary fingerprint mismatch")
        if receipt.get("artifact") != {"path": binary.name, **expected}:
            raise ValueError("native receipt binary fingerprint mismatch")
    return manifest


def valid_fact(value, *, links=False):
    """Validate recorded fingerprints without following their producer paths."""
    if (not isinstance(value, dict) or not {"sha256", "size"} <= value.keys()
            or not isinstance(value["sha256"], str) or re.fullmatch("[0-9a-f]{64}", value["sha256"]) is None
            or type(value["size"]) is not int or value["size"] < 0):
        return False
    if set(value) == {"sha256", "size"}:
        return True
    if not links or set(value) != {"sha256", "size", "type", "target"} or value["type"] != "symlink" or not isinstance(value["target"], str):
        return False
    import hashlib
    encoded = os.fsencode(value["target"])
    return bool(encoded) and value["sha256"] == hashlib.sha256(encoded).hexdigest() and value["size"] == len(encoded)


def validate_provenance(receipt, selected):
    """Check recorded tool closure and successful SDK-free commands, not paths."""
    inventories = receipt.get("tool_inventories")
    provisioning = receipt.get("provisioning")
    if not isinstance(inventories, dict) or set(inventories) != set(selected) or not isinstance(provisioning, dict) or set(provisioning) != set(selected) or receipt.get("sdks") != {}:
        raise ValueError("invalid native producer provenance scope")
    union = {}
    pins = {"zig": "0.14.1", "cargo-zigbuild": "0.20.1", "llvm-mingw": "20261104", "ndk": "27.2.12479018"}
    ios_source = None
    for key in selected:
        inventory = inventories[key]
        if not isinstance(inventory, dict) or not inventory:
            raise ValueError("empty native producer tool inventory")
        for name, fact in inventory.items():
            if not isinstance(name, str) or not name or not valid_fact(fact, links=True):
                raise ValueError("invalid recorded native producer fingerprint")
            if name in union and union[name] != fact:
                raise ValueError("inconsistent producer tool fingerprints")
            union[name] = fact
        family = targets()[key]["family"]
        names = ("zig", "cargo-zigbuild") if family == "zig" or key.startswith("macos-") else ("llvm-mingw",) if family == "mingw" else ("ndk",) if family == "android" else ()
        expected = {"rust": proof.STABLE, "versions": {name: pins[name] for name in names}, "files_identity": proof.digest(inventory)}
        if family == "android":
            import android_host
            execution = provisioning[key].get("host_execution") if isinstance(provisioning[key], dict) else None
            android_host.validate(execution, inventory)
            expected["host_execution"] = execution
        if key in IOS_SLICES:
            source = provisioning[key].get("packaging_source") if isinstance(provisioning[key], dict) else None
            version = llvm_lipo.validate_packaging(source, inventory)
            if ios_source is not None and source != ios_source:
                raise ValueError("inconsistent iOS llvm-lipo custody across slices")
            ios_source = source
            expected["versions"]["llvm-lipo"] = version
            expected["packaging_source"] = source
        if provisioning[key] != expected:
            raise ValueError("native pinned producer provisioning changed")
    if receipt.get("tools") != union:
        raise ValueError("native producer inventory projection changed")
    notice_sources = receipt.get("notice_sources")
    if not isinstance(notice_sources, dict) or not notice_sources:
        raise ValueError("native producer notice identities missing")
    for destination, origin in notice_sources.items():
        if not isinstance(origin, dict) or set(origin) != {"producer_path", "sha256", "size"}:
            raise ValueError("invalid native producer notice record")
        fact = {name: origin[name] for name in ("sha256", "size")}
        if union.get(origin["producer_path"]) != fact or receipt.get("inventory", {}).get(destination) != fact:
            raise ValueError("native toolchain notice does not match producer identity")
    commands = receipt.get("commands")
    if not isinstance(commands, list) or not commands:
        raise ValueError("native producer commands missing")
    for command in commands:
        if command.get("exit_code") != 0 or not isinstance(command.get("command"), list) or not command["command"]:
            raise ValueError("native producer command did not succeed")
        env = command.get("environment", {})
        text = " ".join(command["command"]) + " " + str(env.get("RUSTFLAGS", ""))
        if env.get("SDKROOT") or env.get("DEVELOPER_DIR") or any(token in text for token in ("-isysroot", "--sysroot=", "dynamic_lookup", "undefined,dynamic", "xcrun", "xcodebuild")):
            raise ValueError("native library provenance contains SDK or unresolved-import escape")
    for key in selected:
        if targets()[key]["family"] == "zig":
            linux_producer_lane(key, commands, inventories[key])
    flags = receipt.get("link_flags")
    if not isinstance(flags, dict) or set(flags) != set(selected) or any(not isinstance(value, str) or not value.strip() for value in flags.values()):
        raise ValueError("compiler-derived native static linkage missing")


def validate_notices(product, *, root=None):
    """Require exact public MIT/data notices without opening producer paths."""
    root = ROOT if root is None else Path(root)
    for path in proof.asset_paths(root):
        if "assets" not in path.parts and (product / "notices/barry" / path.name).read_bytes() != path.read_bytes():
            raise ValueError("native required redistribution notice mismatch")
    if (product / "LICENSE").read_bytes() != (root / "LICENSE").read_bytes():
        raise ValueError("native MIT license mismatch")
    for category in ("rust", "toolchains"):
        if not proof.files(product / "notices" / category):
            raise ValueError(f"native {category} redistribution notices missing")


def validate_consumer_files(product, key, flags, *, root=None):
    """Authenticate header/notices/static linkage against an explicit source root."""
    root = ROOT if root is None else Path(root)
    if (product / "barry.h").read_bytes() != (root / "bindings/c/barry.h").read_bytes():
        raise ValueError("native C ABI header mismatch")
    settings = {"target": key, "triple": targets()[key]["triple"], "native_static_libs": flags}
    if read_json(product / "link-settings.json") != settings:
        raise ValueError("native static consumer linkage changed")
    validate_notices(product, root=root)


def linux_link_records(directory):
    """Read the exact successful-link evidence set staged by the lane launcher."""
    paths = sorted(directory.glob("*.json"))
    if not paths or any(path.is_symlink() or not path.is_file() for path in paths):
        raise ValueError(f"missing or invalid Linux link receipts: {directory}")
    return [read_json(path) for path in paths]


def linux_link_environment(env, target, root, work, tools):
    """Bind the launcher to its target, exact work lane and inventoried driver."""
    zig = env.get("BARRY_REAL_ZIG")
    if not isinstance(zig, str):
        raise ValueError("Linux Zig driver identity missing")
    path = PurePosixPath(zig)
    triple = target.split(".", 1)[0].replace("-linux-", "-unknown-linux-", 1)
    linker = "CARGO_TARGET_" + triple.upper().replace("-", "_") + "_LINKER"
    linkers = {name: value for name, value in env.items() if name.startswith("CARGO_TARGET_") and name.endswith("_LINKER")}
    if (not path.is_absolute() or path.as_posix() != zig or ".." in path.parts
            or not (zig in tools or path.is_relative_to(root) and path.relative_to(root).as_posix() in tools)
            or env.get("BARRY_ZIG_LINK_TARGET") != target
            or env.get("BARRY_ZIG_LINK_LOGS") != (work / "linker-logs").as_posix()
            or env.get("CARGO_ZIGBUILD_ZIG_PATH") != (work / "zig-driver").as_posix()
            or linkers != {linker: (work / "zig-clang").as_posix()}
            or env.get("CARGO_TARGET_DIR") != (work / "cargo").as_posix()):
        raise ValueError("Linux Zig driver differs from its pinned lane")
    return zig


def linux_producer_lane(key, commands, tools):
    """Recover the producer-relative lane without opening any producer paths."""
    definition = targets()[key]
    target = definition["triple"].split("-")[0] + "-linux-gnu." + definition["minimum"]
    rows = [row for row in commands if row.get("lane") == key and row.get("purpose") == "compile"]
    if len(rows) != 1:
        raise ValueError("Linux native link requires exactly one compile lane")
    row, = rows
    log = PurePosixPath(row["log"])
    env = row["environment"]
    cargo = PurePosixPath(env.get("CARGO_TARGET_DIR", ""))
    if (len(log.parts) != 5 or log.parts[:2] != ("build", "logs") or log.parts[-2:] != (key, "build.log")
            or not cargo.is_absolute() or ".." in cargo.parts
            or cargo.parts[-5:] != ("build", "work", log.parts[2], key, "cargo")):
        raise ValueError("Linux native link evidence names the wrong generation")
    work = cargo.parent
    zig = linux_link_environment(env, target, cargo.parents[4], work, tools)
    return target, zig, cargo / definition["triple"] / "release/deps/libbarry.so"


def validate_linux_product(directory, key, commands, tools):
    """Require the final Linux link receipt for the exact shared-library output."""
    from zig_link import validate_record

    target, zig, output = linux_producer_lane(key, commands, tools)
    records = linux_link_records(directory)
    if len(records) != 1 or validate_record(records[0], target=target, zig=zig) != output.as_posix():
        raise ValueError("Linux shared link evidence names the wrong output")


def ios_link_settings(flags):
    """Describe per-slice system libraries for the separate final Apple app link."""
    return {"deployment_minimums": {key: targets()[key]["minimum"] for key in IOS_SLICES},
            "abi": 16, "jni": False, "options_contract": 6, "supported_symbologies": 0xfee70,
            "link_flags": flags, "swift": "import Barry", "runtime_verification": "not-executed"}


def validate_xcframework(directory, slices=None):
    """Require the deterministic two-entry plist and byte-exact audited slices."""
    value = plistlib.loads((directory / "Info.plist").read_bytes())
    libraries = value.get("AvailableLibraries", [])
    if value != xcframework_plist():
        raise ValueError("XCFramework plist differs from exact device/simulator contract")
    for item in libraries:
        library = safe_path(directory, item["LibraryIdentifier"] + "/" + item["LibraryPath"])
        if not library.is_file():
            raise ValueError("XCFramework library missing")
        headers = safe_path(directory, item["LibraryIdentifier"] + "/" + item["HeadersPath"])
        if (headers / "barry.h").read_bytes() != (ROOT / "bindings/c/barry.h").read_bytes():
            raise ValueError("XCFramework C ABI header mismatch")
        if (headers / "module.modulemap").read_text() != MODULEMAP:
            raise ValueError("XCFramework C module map mismatch")
        if slices is not None:
            if not item.get("SupportedPlatformVariant"):
                if library.read_bytes() != (slices / "ios-device-arm64/libbarry.a").read_bytes():
                    raise ValueError("XCFramework device archive differs from audited slice")
            else:
                data = library.read_bytes()
                magic, count = native_audit.unpack(data, ">II", 0)
                if magic not in (0xcafebabe, 0xcafebabf) or count != 2:
                    raise ValueError("XCFramework simulator is not a two-architecture universal archive")
                found = set()
                for index in range(count):
                    fmt, stride = (">IIIII", 20) if magic == 0xcafebabe else (">IIQQII", 32)
                    entry = native_audit.unpack(data, fmt, 8 + index * stride)
                    key = {0x100000c: "ios-simulator-arm64", 0x1000007: "ios-simulator-x86_64"}.get(entry[0])
                    if key is None or key in found:
                        raise ValueError("wrong/duplicate XCFramework simulator architecture")
                    found.add(key)
                    if data[entry[2]:entry[2] + entry[3]] != (slices / key / "libbarry.a").read_bytes():
                        raise ValueError("XCFramework simulator archive differs from audited slice")


MODULEMAP = 'module Barry { header "barry.h" export * }\n'


def xcframework_plist():
    """Return Apple's portable static framework directory description."""
    return {"XCFrameworkFormatVersion": "1.0", "CFBundlePackageType": "XFWK", "AvailableLibraries": [
        {"LibraryIdentifier": "ios-arm64", "LibraryPath": "libbarry.a", "HeadersPath": "Headers",
         "SupportedArchitectures": ["arm64"], "SupportedPlatform": "ios"},
        {"LibraryIdentifier": "ios-arm64_x86_64-simulator", "LibraryPath": "libbarry.a", "HeadersPath": "Headers",
         "SupportedArchitectures": ["arm64", "x86_64"], "SupportedPlatform": "ios", "SupportedPlatformVariant": "simulator"}]}


def validate_archive(path, source):
    """Compare a tarball's exact regular-file set and bytes without extracting it."""
    import hashlib
    expected = {(PurePosixPath(source.name) / p.relative_to(source).as_posix()).as_posix(): p for p in proof.files(source)}
    found = set()
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.isdir():
                continue
            if not member.isfile() or member.name not in expected or member.name in found:
                raise ValueError("unexpected member in XCFramework release archive")
            found.add(member.name)
            stream = archive.extractfile(member)
            if stream is None or hashlib.file_digest(stream, "sha256").hexdigest() != proof.facts(expected[member.name])["sha256"]:
                raise ValueError("XCFramework release archive differs from audited framework")
    if found != set(expected):
        raise ValueError("XCFramework release archive is incomplete")


def write_archive_members(archive, base, paths, *, link_root=None, preserve_modes=False, store_hardlinks=True):
    """Write sorted, deterministic PAX members to an already-open tar."""
    if link_root is not None:
        link_root = link_root.resolve(strict=True)
    for path in sorted(paths):
        symlink = path.is_symlink()
        if symlink:
            if link_root is None:
                raise ValueError("symlink in XCFramework archive")
            target = Path(os.readlink(path))
            if target.is_absolute() or not path.resolve(strict=True).is_relative_to(link_root):
                raise ValueError("archive symlink escapes the bundle")
        info = archive.gettarinfo(str(path), path.relative_to(base).as_posix())
        if not store_hardlinks:
            archive.inodes.clear()
        if info is None or not (info.isreg() or info.isdir() or info.issym() or info.islnk()):
            raise ValueError(f"unsupported archive member: {path}")
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        if preserve_modes and not symlink:
            info.mode &= 0o777
        else:
            info.mode = 0o777 if symlink else 0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644
        if info.isreg():
            with path.open("rb") as stream:
                archive.addfile(info, stream)
        else:
            archive.addfile(info)


def reproducible_archive(source, destination, *, allow_internal_symlinks=False, preserve_modes=False,
                         contents_only=False):
    """Archive deterministically as gzip, optionally retaining bounded desktop links."""
    from itertools import chain
    import gzip

    source = Path(source)
    source.resolve(strict=True)
    paths = source.rglob("*")
    if not contents_only:
        paths = chain((source,), paths)
    with destination.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed, tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
        write_archive_members(archive, source if contents_only else source.parent, paths,
                              link_root=source if allow_internal_symlinks else None,
                              preserve_modes=preserve_modes)


class NativeBuild:
    """Compile a fixed-order JNI subset and optionally all three iOS slices."""
    def __init__(self, builder, include_ios=True, keys=None, *, flutter_only=False):
        """Preflight selected products; private Flutter inputs need no XCFramework."""
        self.builder = builder
        self.include_ios = include_ios
        self.flutter_only = flutter_only
        requested = JNI_PLATFORMS if keys is None else tuple(keys)
        if len(set(requested)) != len(requested) or set(requested) - set(JNI_PLATFORMS) or not requested and not include_ios:
            raise ValueError("invalid native build key subset")
        self.jni_keys = tuple(key for key in JNI_PLATFORMS if key in requested)
        self.scope = self.jni_keys + (("ios",) if include_ios else ())
        if flutter_only and (self.jni_keys != FLUTTER_SHARED or not include_ios):
            raise ValueError("invalid Flutter-only native input scope")
        self.keys = self.jni_keys + ((FLUTTER_IOS if flutter_only else IOS_SLICES) if include_ios else ())
        self.version = builder.library_version
        self.tools = builder.tools(self.keys)
        self.inputs, self.identity = source_inputs(version=self.version)
        self.destination = builder.release / ("flutter/native-inputs" if flutter_only else "native/products/native")
        self.destination.mkdir(parents=True)
        self.manifest = {"schema_version": 3, "library_version": self.version,
                         "source_identity": self.identity, "target_scope": list(self.scope), "artifacts": {}}

        self.link_flags = {}

    def receipt(self, key, binary, audit):
        """Seal staged bytes only after live producer tools and sources reauthenticate."""
        from build import write_json
        product = self.destination / key
        current, identity = source_inputs(version=self.version)
        if current != self.inputs or identity != self.identity or self.tools.current_inventory() != self.tools.inventory:
            raise ValueError("native inputs changed during build; staging retained, publication refused")
        selected = IOS_SLICES if key == "ios" else (key,)
        lanes = (*selected, "ios") if key == "ios" else selected
        tools = {name: fact for member in selected for name, fact in self.tools.inventories[member].items()}
        value = {"schema_version": 3, "target": key, "target_scope": list(self.scope), "source_identity": self.identity, **self.inputs,
                 "features": ["c-abi"] if key == "ios" else ["c-abi", "jni"],
                 "tools": tools, "tool_inventories": {member: self.tools.inventories[member] for member in selected}, "sdks": {},
                 "link_flags": {member: self.link_flags[member] for member in selected},
                 "provisioning": {member: self.tools.provisioning[member] for member in selected},
                 "commands": self.builder.commands_for(lanes), "audit": audit,
                 "runtime_verification": "not-executed", "artifact": {"path": binary.name, **proof.facts(binary)},
                 "inventory": proof.inventory(proof.files(product), product)}
        value["notice_sources"] = {}
        for producer_path, path in toolchain_notices(self.tools, IOS_SLICES[0] if key == "ios" else key).items():
            relative = Path("notices/toolchains") / proof.digest(str(path))[:12] / path.name
            # iOS stores a complete notice closure with every individual archive.
            prefix = Path("slices/ios-device-arm64") if key == "ios" else Path()
            value["notice_sources"][str(prefix / relative)] = {"producer_path": producer_path, **proof.facts(path)}
        if key != "ios":
            static = product / ("barry-static.lib" if targets()[key]["family"] == "mingw" else "libbarry.a")
            value["static_audit"] = inspect(static, key, self.tools, static=True)
            if targets()[key]["family"] == "android":
                value["android_symbols"] = android_symbols(self.tools, key)
        validate_provenance(value, selected)
        value["receipt_identity"] = proof.digest(value)
        write_json(product / "build.json", value)
        return {"path": str(binary.relative_to(self.destination)), **proof.facts(binary), "abi": 16,
                "jni": 0 if key == "ios" else 12, "options_contract": 6, "supported_symbologies": 0xfee70,
                "receipt": f"{key}/build.json"}

    def notices(self, product, work, key):
        """Stage notices from actual data, compiled Cargo closure and provisioned tools."""
        from build import copy
        # All shipped immutable-data notices, compiler library notices and actual
        # Cargo dependency notices accompany each independently usable product.
        if (ROOT / "LICENSE").is_file():
            copy(ROOT / "LICENSE", product / "LICENSE")
        for path in proof.asset_paths():
            if "assets" not in path.parts:
                copy(path, product / "notices/barry" / path.name)
        tc = self.tools.tc
        for path in proof.files(tc / "share/doc/rust"):
            rel = path.relative_to(tc / "share/doc/rust")
            if rel.parts[0] == "licenses" or path.name in ("COPYRIGHT-library.html", "LICENSE-APACHE", "LICENSE-MIT", "COPYRIGHT"):
                copy(path, product / "notices/rust" / rel)
        registry = proof.cargo_home() / "registry/src"
        for manifest in self.builder.manifests_for(work.name):
            if manifest.is_relative_to(registry):
                for path in proof.files(manifest.parent):
                    if path.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "COPYRIGHT")):
                        copy(path, product / "notices/crates" / manifest.parent.name / path.relative_to(manifest.parent))
        stage_toolchain_notices(self.tools, product, key)

    def windows_imports(self, target, work, destination, env):
        """Generate audited C-only import libraries before the product is sealed."""
        from build import copy
        definition = destination / "barry.def"
        definition.write_text(windows_definition(), encoding="utf-8")
        output = work / "cargo" / target["triple"] / "release"
        for name in ("libbarry.dll.a", "barry.dll.a"):
            if (output / name).is_file():
                copy(output / name, destination / "libbarry.dll.a")
                native_audit.import_library(destination / "libbarry.dll.a", target["architecture"])
                break
        machine = "i386:x86-64" if target["architecture"] == "x86_64" else "arm64"
        self.builder.run([self.tools.dlltool, "-m", machine, "-D", "barry.dll", "-d", definition, "-l", destination / "barry.lib"],
                         env, "import-library.log", lane=work.name, purpose="package")
        native_audit.import_library(destination / "barry.lib", target["architecture"], required_exports(False))

    def compile(self, key, destination):
        """Compile SDK-free code and retain actual compiler static-link requirements."""
        from build import copy
        target = targets()[key]
        work = self.builder.workspace(key)
        env = self.tools.environment(self.builder, work, key)
        triple = target["triple"]
        cargo = self.tools.cargo
        command = [cargo, "rustc" if key in IOS_SLICES else "build"]
        build_target = triple
        if target["family"] == "zig" or key.startswith("macos-"):
            command = [self.tools.zigbuild, "zigbuild"]
            if target["family"] == "zig":
                build_target += "." + target["minimum"]
        command += ["--release", "--locked", "--offline", "--message-format=json-render-diagnostics", "--target", build_target,
                    "-p", "barry", "--no-default-features", "--features", "c-abi,jni" if key in JNI_PLATFORMS else "c-abi", "--lib"]
        if key in IOS_SLICES:
            command += ["--crate-type", "staticlib"]
        output = self.builder.run(command, env, "build.log", lane=key, purpose="compile")
        self.link_flags[key] = parse_static_link_flags(output)
        copy(work / "cargo" / triple / "release" / target["output"], destination / target["output"])
        if key in JNI_PLATFORMS and not self.flutter_only:
            static_name = "barry-static.lib" if target["family"] == "mingw" else "libbarry.a"
            copy(work / "cargo" / triple / "release/libbarry.a", destination / static_name)
        from build import write_json
        write_json(destination / "link-settings.json", {"target": key, "triple": triple, "native_static_libs": self.link_flags[key]})
        copy(ROOT / "bindings/c/barry.h", destination / "barry.h")
        if target["family"] == "zig":
            commands = self.builder.commands_for((key,))
            validate_linux_product(work / "linker-logs", key, commands, self.tools.inventories[key])
            for path in sorted((work / "linker-logs").glob("*.json")):
                copy(path, destination / "linker-commands" / path.name)
        if target["family"] == "mingw" and not self.flutter_only:
            self.windows_imports(target, work, destination, env)
        self.notices(destination, work, key)
        return work, env

    def ios(self):
        """Assemble static slices using LLVM lipo and Python, never Apple tooling."""
        from build import copy
        product = self.destination / "ios"
        audits = {}
        for key in IOS_SLICES:
            destination = product / "slices" / key
            work, env = self.compile(key, destination)
            audits[key] = inspect(destination / "libbarry.a", key, self.tools)
        work = self.builder.workspace("ios")
        # Packaging inherits the same sanitized environment as compile-only iOS.
        env = self.tools.environment(self.builder, work, IOS_SLICES[0])
        universal = product / "libbarry-simulator.a"
        self.builder.run([self.tools.lipo, "-create",
                          *(product / "slices" / key / "libbarry.a" for key in IOS_SLICES[1:]),
                          "-output", universal], llvm_lipo.environment(env), "lipo.log",
                         lane="ios", purpose="package")
        framework = product / "Barry.xcframework"
        framework.mkdir()
        metadata = xcframework_plist()
        for item in metadata["AvailableLibraries"]:
            destination = framework / item["LibraryIdentifier"]
            source = universal if item.get("SupportedPlatformVariant") else product / "slices/ios-device-arm64/libbarry.a"
            copy(source, destination / "libbarry.a")
            copy(ROOT / "bindings/c/barry.h", destination / "Headers/barry.h")
            (destination / "Headers/module.modulemap").write_text(MODULEMAP)
        (framework / "Info.plist").write_bytes(plistlib.dumps(metadata, fmt=plistlib.FMT_XML, sort_keys=True))
        validate_xcframework(framework, product / "slices")
        shutil.copytree(product / "slices/ios-device-arm64/notices", framework / "notices")
        if (ROOT / "LICENSE").is_file():
            copy(ROOT / "LICENSE", framework / "LICENSE")
        from build import write_json
        write_json(framework / "link-settings.json", ios_link_settings({key: self.link_flags[key] for key in IOS_SLICES}))
        from artifact_readme import write_ios
        write_ios(product, host=proof.host_triple(), framework=framework, version=self.version)
        archive = product / "Barry.xcframework.tar.gz"
        reproducible_archive(framework, archive)
        self.manifest["products"] = {"ios": self.receipt("ios", archive, audits)}

    def stage_flutter(self):
        """Stage only the exact native input slices of the unpublished Flutter lane."""
        if not self.flutter_only:
            raise ValueError("standalone Flutter staging requires an exact private native scope")
        for key in self.keys:
            relative = Path("ios/slices") / key if key in FLUTTER_IOS else Path(key)
            product = self.destination / relative
            with feedback.step(f"Compiling Flutter input {key}", live=True):
                self.compile(key, product)
                inspect(product / targets()[key]["output"], key, self.tools)
                validate_consumer_files(product, key, self.link_flags[key])
        if source_inputs(version=self.version) != (self.inputs, self.identity) or self.tools.current_inventory() != self.tools.inventory:
            raise ValueError("Flutter native inputs changed during compilation")
        return self.destination

    def build(self):
        """Build and locally seal every requested product, then authenticate the union."""
        if self.flutter_only:
            raise ValueError("private Flutter inputs cannot be a native publication")
        from artifact_readme import write_native, write_native_platform
        from build import write_json
        for key in self.jni_keys:
            with feedback.step(f"Compiling and authenticating native {key}", live=True):
                product = self.destination / key
                self.compile(key, product)
                binary = product / targets()[key]["output"]
                write_native_platform(product, host=proof.host_triple(), target=key, definition=targets()[key],
                                      version=self.version)
                self.manifest["artifacts"][key] = self.receipt(key, binary, inspect(binary, key, self.tools))
        if self.include_ios:
            with feedback.step("Compiling and packaging the three iOS slices", live=True):
                self.ios()
        write_native(self.destination, host=proof.host_triple(), definitions=targets(), version=self.version)
        self.manifest["documentation"] = {"README.md": proof.facts(self.destination / "README.md")}
        write_json(self.destination / "native-manifest.json", self.manifest)
        authenticate_release(self.destination, self.scope, expected_version=self.version)
        return self.destination
