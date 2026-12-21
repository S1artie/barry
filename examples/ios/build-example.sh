#!/bin/sh
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${PYTHON:-python3}" - "$script_dir" "$@" <<'PY'
"""Authenticate explicit native inputs, then build only the independent UIKit app."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def xcquote(token):
    # Xcode expands $(...) even inside quoted values; rustc link tokens must not
    # inject build-setting expressions, comments, or extra xcconfig lines.
    if any(c in token for c in ("\n", "\r", "$")) or "//" in token:
        raise ValueError("unsupported xcconfig character in selected path/link token")
    return '"' + token.replace("\\", "\\\\").replace('"', '\\"') + '"'


def deployment_version(value):
    if not isinstance(value, str):
        raise ValueError("SDK/native deployment version must be a dotted numeric string")
    parts = value.split(".")
    if not 1 <= len(parts) <= 3 or any(not part.isascii() or not part.isdigit() for part in parts):
        raise ValueError(f"invalid SDK/native deployment version: {value!r}")
    return tuple(map(int, parts)) + (0,) * (3 - len(parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xcframework", required=True, type=Path)
    parser.add_argument("--sdk", required=True, choices=("iphoneos", "iphonesimulator"))
    parser.add_argument("--destination", required=True, help="explicit Xcode destination, preferably platform=…,id=UDID")
    parser.add_argument("--output", required=True, type=Path, help="fresh absolute output directory")
    args = parser.parse_args(sys.argv[2:])
    if sys.version_info < (3, 12):
        raise ValueError("Python 3.12+ is required by public native receipt authentication")
    if not args.xcframework.is_absolute() or not args.output.is_absolute():
        parser.error("--xcframework and --output must be absolute paths")
    framework = args.xcframework.resolve(strict=True)
    if framework.name != "Barry.xcframework" or framework.parent.name != "ios":
        raise ValueError("select <native-release>/ios/Barry.xcframework with its native-manifest.json and ios/build.json")
    output = args.output.parent.resolve() / args.output.name
    if output.exists() or output.is_symlink():
        raise ValueError("--output must not exist; select a fresh directory")
    if not args.destination.strip():
        parser.error("--destination must identify an installed simulator or explicit device destination")
    script_dir = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(script_dir.parents[1] / "tools"))
    from native_build import authenticate_release, ios_link_settings, read_json
    # Read-only authentication binds current source, all declared native receipt
    # bytes, ABI, exact slice archives/headers/modulemaps and compiler link settings.
    # It neither opens producer tools/SDK paths nor compiles/downloads Barry.
    authenticate_release(framework.parent.parent, required=("ios",))
    receipt_path = framework.parent / "build.json"
    receipt = read_json(receipt_path)
    settings_path = framework / "link-settings.json"
    settings = read_json(settings_path)
    if settings != ios_link_settings(receipt["link_flags"]):
        raise ValueError("selected XCFramework link settings differ from native receipt")
    xcrun = shutil.which("xcrun")
    xcodebuild = shutil.which("xcodebuild")
    if xcrun is None or xcodebuild is None:
        raise ValueError("install/select full Xcode on macOS (xcode-select or DEVELOPER_DIR)")
    sdk_path = subprocess.run([xcrun, "--sdk", args.sdk, "--show-sdk-path"],
                              check=True, text=True, stdout=subprocess.PIPE).stdout.strip()
    if not Path(sdk_path).is_dir():
        raise ValueError("selected iOS SDK is unavailable")
    sdk_settings_path = Path(sdk_path) / "SDKSettings.json"
    sdk_settings = read_json(sdk_settings_path)
    sdk_minimum = sdk_settings["SupportedTargets"][args.sdk]["MinimumDeploymentTarget"]
    deployment_version(sdk_minimum)
    app_minimum = max(("13.0", sdk_minimum), key=deployment_version)
    app_targets = {}
    # No Embed Frameworks phase exists: this XCFramework holds static archives.
    # Xcode chooses its exact device/universal-simulator slice. Conditional flags
    # preserve rustc's ordering and repeated tokens independently for each arch.
    xcquote(str(framework))
    lines = ["// Generated local app-only linkage; no source-tree modification.",
             "BARRY_XCFRAMEWORK = " + str(framework),
             "IPHONEOS_DEPLOYMENT_TARGET = " + app_minimum]
    targets = [("iphoneos", "arm64", "ios-device-arm64"),
               ("iphonesimulator", "arm64", "ios-simulator-arm64"),
               ("iphonesimulator", "x86_64", "ios-simulator-x86_64")]
    for sdk, arch, key in targets:
        minimum = max(("13.0", settings["deployment_minimums"][key],
                       sdk_minimum if sdk == args.sdk else "13.0"), key=deployment_version)
        lines.append(f"IPHONEOS_DEPLOYMENT_TARGET[sdk={sdk}*][arch={arch}] = {minimum}")
        if sdk == args.sdk:
            app_targets[arch] = minimum
        flags = shlex.split(settings["link_flags"][key])
        if not flags:
            raise ValueError(f"no recorded native linkage for {key}")
        tokens = [part for flag in flags for part in ("-Xlinker", flag)]
        lines.append(f"OTHER_LDFLAGS[sdk={sdk}*][arch={arch}] = $(inherited) "
                     + " ".join(xcquote(token) for token in tokens))
    output.mkdir(parents=True, exist_ok=False)
    config = output / "BarryNative.xcconfig"
    config.write_text("\n".join(lines) + "\n")
    identities = {"native_receipt_sha256": digest(receipt_path),
                  "link_settings_sha256": digest(settings_path)}
    command = [xcodebuild, "-project", str(script_dir / "BarryExample.xcodeproj"),
               "-scheme", "BarryExample", "-configuration", "Debug", "-sdk", args.sdk,
               "-destination", args.destination, "-derivedDataPath", str(output / "DerivedData"),
               "-xcconfig", str(config), "CODE_SIGNING_ALLOWED=NO", "build"]
    print(shlex.join(command), flush=True)
    with (output / "xcodebuild.log").open("x") as log:
        status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
    if status:
        raise ValueError(f"xcodebuild failed ({status}); see {output / 'xcodebuild.log'}")
    authenticate_release(framework.parent.parent, required=("ios",))
    if identities != {"native_receipt_sha256": digest(receipt_path),
                      "link_settings_sha256": digest(settings_path)}:
        raise ValueError("native inputs changed during app compilation")
    app = output / "DerivedData/Build/Products" / ("Debug-" + args.sdk) / "BarryExample.app"
    if not (app / "BarryExample").is_file():
        raise ValueError("xcodebuild did not produce the expected app executable")
    record = {"schema_version": 1, "operation": "ios-camera-example-build", "command": command,
              "xcframework": str(framework), "inputs": identities, "sdk_path": sdk_path,
              "sdk_minimum_deployment_target": sdk_minimum,
              "app_deployment_targets": app_targets,
              "app": str(app), "executable_sha256": digest(app / "BarryExample"),
              "codesigning": "not-performed", "runtime_verification": "not-executed"}
    (output / "example-build.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"Built unsigned app: {app}\nBuild log: {output / 'xcodebuild.log'}")


try:
    main()
except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
    print(f"build-example: {error}", file=sys.stderr)
    sys.exit(1)
PY
