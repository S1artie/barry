#!/bin/sh
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
# Link the Swift executable against one explicit, already-built XCFramework.
# Apple SDK discovery is restricted to this final consumer link, never Barry builds.
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${PYTHON:-python3}" - "$script_dir" "$@" <<'PY'
"""Select an XCFramework slice and preserve its compiler-recorded system linkage.

No library compilation, provisioning, codesigning or simulator launch is performed.
The receipt records this consumer link only, not native build authentication or
runtime success; authenticate the supplied native release before invoking it.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import subprocess
import sys


def unique_object(pairs):
    """Reject ambiguous duplicate fields in the compiler's link-settings document."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate link-settings key: {key}")
        result[key] = value
    return result


def capture(command):
    """Run explicit Xcode discovery, failing instead of selecting another compiler."""
    return subprocess.run(command, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def digest(path):
    """Hash a consumed file for the local, unsigned consumer-link receipt."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inside(root, relative):
    """Resolve packaged slice members without following paths outside the framework."""
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("invalid XCFramework member path")
    name = Path(relative)
    if name.is_absolute() or ".." in name.parts:
        raise ValueError("unsafe XCFramework member path")
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError("XCFramework member escapes framework")
    return path


def main():
    """Link exactly one architecture/platform, recording the actual SDK and command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xcframework", required=True, type=Path)
    parser.add_argument("--sdk", required=True, choices=("iphoneos", "iphonesimulator"))
    parser.add_argument("--target", required=True,
                        help="Swift target, e.g. arm64-apple-ios14.0-simulator")
    parser.add_argument("--output", required=True, type=Path,
                        help="fresh absolute executable path (not a directory or signed app)")
    args = parser.parse_args(sys.argv[2:])
    framework = args.xcframework.resolve(strict=True)
    if not args.output.is_absolute():
        parser.error("--output must be an absolute path")
    output = args.output.parent.resolve() / args.output.name
    receipt_path = output.with_name(output.name + ".link.json")
    log_path = output.with_name(output.name + ".link.log")
    if any(path.exists() or path.is_symlink() for path in (output, receipt_path, log_path)):
        parser.error("output/receipt/log already exists; select a fresh output path")
    match = re.fullmatch(r"(arm64|x86_64)-apple-ios([0-9]+(?:\.[0-9]+){0,2})(-simulator)?", args.target)
    if match is None:
        parser.error("--target must be an explicit versioned Swift iOS target triple")
    architecture, version, simulator = match.groups()
    simulator = simulator is not None
    if simulator != (args.sdk == "iphonesimulator") or (not simulator and architecture != "arm64"):
        parser.error("SDK/target mismatch: only arm64 device and arm64/x86_64 simulator are supported")
    key = ("ios-simulator-" if simulator else "ios-device-") + architecture
    minimums = {"ios-device-arm64": "13.0", "ios-simulator-arm64": "14.0", "ios-simulator-x86_64": "13.0"}
    settings_path = framework / "link-settings.json"
    settings = json.loads(settings_path.read_bytes(), object_pairs_hook=unique_object)
    contract = {"abi": 16, "options_contract": 6, "supported_symbologies": 0xfee70}
    if (any(type(settings.get(field)) is not int or settings[field] != value for field, value in contract.items())
            or settings.get("jni") is not False
            or settings.get("deployment_minimums") != minimums
            or not isinstance(settings.get("link_flags"), dict)
            or set(settings["link_flags"]) != set(minimums)):
        raise ValueError("XCFramework must carry current ABI16/options6 thirteen-family per-target link settings")
    requested_version = tuple(int(part) for part in version.split("."))
    requested_version += (0,) * (3 - len(requested_version))
    required_version = tuple(int(part) for part in minimums[key].split(".")) + (0,)
    if requested_version < required_version:
        parser.error(f"{key} requires iOS {minimums[key]} or later")
    flags_text = settings["link_flags"][key]
    if not isinstance(flags_text, str) or not flags_text.strip():
        raise ValueError(f"missing compiler-recorded link flags for {key}")
    # rustc emits a shell-like sequence, not a shell command. Pass every token,
    # including framework-name operands and duplicates, in exactly that order.
    # -Xlinker forwards these native linker flags through the Swift driver.
    flags = shlex.split(flags_text)
    plist_path = framework / "Info.plist"
    metadata = plistlib.loads(plist_path.read_bytes())
    if metadata.get("XCFrameworkFormatVersion") != "1.0" or metadata.get("CFBundlePackageType") != "XFWK":
        raise ValueError("not an XCFramework 1.0 package")
    matches = [item for item in metadata["AvailableLibraries"]
               if item.get("SupportedPlatform") == "ios"
               and item.get("SupportedPlatformVariant") == ("simulator" if simulator else None)
               and architecture in item.get("SupportedArchitectures", [])]
    if len(matches) != 1:
        raise ValueError("XCFramework has missing/ambiguous requested architecture")
    item = matches[0]
    slice_root = inside(framework, item["LibraryIdentifier"])
    library = inside(slice_root, item["LibraryPath"])
    headers = inside(slice_root, item["HeadersPath"])
    if not library.is_file() or library.name != "libbarry.a" or not (headers / "module.modulemap").is_file():
        raise ValueError("selected slice lacks libbarry.a or its C module map")
    source = Path(sys.argv[1]) / "BarrySmoke.swift"
    xcrun = shutil.which("xcrun")
    if xcrun is None:
        raise ValueError("final iOS consumer link requires an explicitly installed/selected Xcode and xcrun on macOS")
    compiler = capture([xcrun, "--sdk", args.sdk, "--find", "swiftc"])
    sdk = capture([xcrun, "--sdk", args.sdk, "--show-sdk-path"])
    sdk_version = capture([xcrun, "--sdk", args.sdk, "--show-sdk-version"])
    compiler_version = capture([compiler, "--version"])
    command = [compiler, "-O", "-parse-as-library", "-target", args.target,
               "-sdk", sdk, "-I", str(headers), str(source), str(library)]
    for flag in flags:
        command.extend(("-Xlinker", flag))
    command.extend(("-o", str(output)))
    output.parent.mkdir(parents=True, exist_ok=True)
    identities = {"source_sha256": digest(source), "archive_sha256": digest(library),
                  "header_sha256": digest(headers / "barry.h"),
                  "modulemap_sha256": digest(headers / "module.modulemap"),
                  "link_settings_sha256": digest(settings_path)}
    print(shlex.join(command), flush=True)
    # Retain failed-link diagnostics but never manufacture an output receipt.
    with log_path.open("x") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        raise ValueError(f"Swift consumer link failed ({result.returncode}); diagnostics: {log_path}")
    after = {"source_sha256": digest(source), "archive_sha256": digest(library),
             "header_sha256": digest(headers / "barry.h"),
             "modulemap_sha256": digest(headers / "module.modulemap"),
             "link_settings_sha256": digest(settings_path)}
    if identities != after:
        raise ValueError("consumer inputs changed during the link; no receipt written")
    receipt = {"schema_version": 1, "operation": "ios-swift-consumer-link", "target_key": key,
               "swift_target": args.target, "sdk": args.sdk, "sdk_path": sdk,
               "sdk_version": sdk_version, "swiftc": compiler, "swiftc_version": compiler_version,
               "command": command, "native_static_libs": flags_text, "inputs": identities,
               "executable": str(output), "executable_sha256": digest(output),
               "developer_dir": os.environ.get("DEVELOPER_DIR"),
               "runtime_verification": "not-executed", "codesigning": "not-performed"}
    with receipt_path.open("x") as stream:
        json.dump(receipt, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(f"Linked unsigned executable: {output}\nLink receipt: {receipt_path}\nDiagnostics: {log_path}")


try:
    main()
except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
    print(f"build-smoke: {error}", file=sys.stderr)
    sys.exit(1)
PY
