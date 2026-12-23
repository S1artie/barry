#!/bin/sh
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
set -eu
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${PYTHON:-python3}" -I - "$script_dir" "$@" <<'PY'
"""Authenticate an explicit iOS input before linking a first scan or the UIKit app."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import runpy
import shlex
import shutil
import subprocess
import sys


TARGETS = {
    ("iphoneos", "arm64"): ("ios-device-arm64", "13.0"),
    ("iphonesimulator", "arm64"): ("ios-simulator-arm64", "14.0"),
    ("iphonesimulator", "x86_64"): ("ios-simulator-x86_64", "13.0"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_fields)


def consumer_verifier(script_dir, root, expected):
    """Use trusted checkout code, or authenticate the packaged verifier before loading it."""
    origin = script_dir.parents[1]
    if origin != root:
        return runpy.run_path(str(origin / "tools/verify_sdk.py"))["verify"]
    manifest = root / "MANIFEST.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing or symlinked MANIFEST.json")
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("MANIFEST.json does not match the trusted digest")
    verifier = root / "verify.py"
    fact = json.loads(raw, object_pairs_hook=unique_fields)["files"]["verify.py"]
    if verifier.is_symlink() or not verifier.is_file() or fact["kind"] != "file":
        raise ValueError("untrusted SDK verifier: verify.py")
    source = verifier.read_bytes()
    if hashlib.sha256(source).hexdigest() != fact["sha256"]:
        raise ValueError("untrusted SDK verifier: verify.py")
    # Execute only the authenticated bytes, never reopen a replaceable path.
    scope = {"__name__": "verify_sdk", "__file__": str(verifier)}
    exec(compile(source, str(verifier), "exec"), scope)
    return scope["verify"]


def verify_consumer(root, expected, verifier):
    identity = verifier(root, manifest_sha256=expected)
    del identity["files"]
    if identity["package"] != "ios" or identity["status"] not in ("untested", "passed", "failed"):
        raise ValueError("expected an iOS SDK manifest")
    ios = root / "native/ios"
    framework = ios / "Barry.xcframework"
    if set(ios.parent.iterdir()) != {ios} or set(ios.iterdir()) != {framework}:
        raise ValueError("expected only the consumer XCFramework under native/ios")
    if read_json(framework / "SDK-BUILD.json") != identity:
        raise ValueError("framework identity or verdict differs from the SDK")
    metadata = plistlib.loads((framework / "Info.plist").read_bytes())
    entries = metadata["AvailableLibraries"]
    if (metadata["XCFrameworkFormatVersion"] != "1.0" or metadata["CFBundlePackageType"] != "XFWK"
            or len(entries) != 2):
        raise ValueError("expected two XCFramework entries")
    for variant, name, architectures in ((None, "ios-arm64", ["arm64"]),
                                         ("simulator", "ios-arm64_x86_64-simulator", ["arm64", "x86_64"])):
        matches = [entry for entry in entries if entry.get("SupportedPlatformVariant") == variant]
        if (len(matches) != 1 or matches[0]["LibraryIdentifier"] != name
                or matches[0]["SupportedPlatform"] != "ios" or matches[0]["SupportedArchitectures"] != architectures
                or matches[0]["LibraryPath"] != "libbarry.a" or matches[0]["HeadersPath"] != "Headers"):
            raise ValueError(f"wrong XCFramework entry for {name}")
        for member in ("libbarry.a", "Headers/barry.h", "Headers/module.modulemap"):
            path = framework / name / member
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"missing XCFramework input: {name}/{member}")
    settings = read_json(framework / "link-settings.json")
    floors = dict(TARGETS.values())
    if (settings["deployment_minimums"] != floors or set(settings["link_flags"]) != set(floors)
            or settings["abi"] != 16 or settings["options_contract"] != 6
            or settings["supported_symbologies"] != 0xfee70 or settings["jni"] is not False):
        raise ValueError("incompatible Barry link settings")
    for key in floors:
        if not shlex.split(settings["link_flags"][key]):
            raise ValueError(f"missing compiler linkage for {key}")
    config = (root / "examples/ios/BarryNative.xcconfig").read_text().splitlines()
    for (sdk, arch), (key, _) in TARGETS.items():
        condition = f"[sdk={sdk}*][arch={arch}]"
        prefix = f"OTHER_LDFLAGS{condition} = $(inherited) "
        expected_flags = [arg for token in shlex.split(settings["link_flags"][key]) for arg in ("-Xlinker", token)]
        actual = [shlex.split(line.removeprefix(prefix)) for line in config if line.startswith(prefix)]
        if actual != [expected_flags]:
            raise ValueError(f"project linkage differs for {key}")
    return settings, {"manifest_sha256": expected, "link_settings_sha256": digest(framework / "link-settings.json")}


def verify_release(framework):
    from native_build import authenticate_release, ios_link_settings
    authenticate_release(framework.parent.parent, required=("ios",))
    receipt = framework.parent / "build.json"
    path = framework / "link-settings.json"
    settings = read_json(path)
    if settings != ios_link_settings(read_json(receipt)["link_flags"]):
        raise ValueError("selected XCFramework link settings differ from native receipt")
    return settings, {"native_receipt_sha256": digest(receipt), "link_settings_sha256": digest(path)}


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
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--xcframework", type=Path, help="full native release, requires public sources and receipts")
    source.add_argument("--consumer-sdk", type=Path, help="detached iOS SDK root")
    parser.add_argument("--manifest-sha256", help="independently trusted consumer MANIFEST.json SHA-256")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--verify-only", action="store_true", help="validate inputs without Xcode")
    action.add_argument("--arch", choices=("arm64", "x86_64"), help="link the detached Swift and Objective-C scans")
    action.add_argument("--destination", help="build the camera app at this explicit Xcode destination")
    parser.add_argument("--sdk", choices=("iphoneos", "iphonesimulator"))
    parser.add_argument("--output", type=Path, help="fresh absolute output directory")
    args = parser.parse_args(sys.argv[2:])
    if sys.version_info < (3, 12):
        raise ValueError("Python 3.12+ is required by public native receipt authentication")
    script_dir = Path(sys.argv[1]).resolve()
    if args.consumer_sdk:
        if not args.consumer_sdk.is_absolute() or not args.manifest_sha256:
            parser.error("--consumer-sdk requires an absolute SDK path and --manifest-sha256")
        root = args.consumer_sdk.resolve(strict=True)
        framework = root / "native/ios/Barry.xcframework"
        verifier = consumer_verifier(script_dir, root, args.manifest_sha256)
        script_dir = root / "examples/ios"

        def verify():
            return verify_consumer(root, args.manifest_sha256, verifier)
    else:
        if args.manifest_sha256 is not None or args.arch:
            parser.error("--manifest-sha256 and --arch are for --consumer-sdk only")
        if not args.xcframework.is_absolute():
            parser.error("--xcframework must be an absolute path")
        framework = args.xcframework.resolve(strict=True)
        if framework.name != "Barry.xcframework" or framework.parent.name != "ios":
            raise ValueError("select <native-release>/ios/Barry.xcframework")
        root = framework.parent.parent
        tools = script_dir.parents[1] / "tools"
        if not (tools / "native_build.py").is_file():
            raise ValueError("full release authentication requires the public source wrapper")
        sys.path.insert(0, str(tools))

        def verify():
            return verify_release(framework)

    settings, identities = verify()
    if args.verify_only:
        print(json.dumps(identities, sort_keys=True))
        return
    if not args.sdk or not args.output or not args.output.is_absolute():
        parser.error("building requires --sdk and an absolute --output path")
    if args.arch and (args.sdk, args.arch) not in TARGETS:
        parser.error("unsupported SDK and architecture combination")
    output = args.output.parent.resolve() / args.output.name
    if output.is_relative_to(root) or output.exists() or output.is_symlink():
        raise ValueError("--output must be a fresh directory outside the selected input")
    if args.destination is not None and not args.destination.strip():
        parser.error("--destination must identify an installed simulator or explicit device destination")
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
    for (sdk, arch), (key, _) in TARGETS.items():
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
    output.parent.mkdir(parents=True, exist_ok=True)
    config = output / "BarryNative.xcconfig"
    if args.arch:
        subprocess.run(["sh", script_dir / "link-scans.sh", output, args.arch, args.sdk,
                        app_targets[args.arch]], check=True)
        config.write_text("\n".join(lines) + "\n")
        if verify()[1] != identities:
            raise ValueError("SDK changed during scan compilation")
        print("Linked Swift and Objective-C fixture and image scans; none has been executed.")
        return
    output.mkdir()
    config.write_text("\n".join(lines) + "\n")
    # Xcode writes workspace state beside the project. Give both routes a
    # disposable project and the same bundled simulator fixture.
    if args.consumer_sdk:
        shutil.copyfile(root / "examples/barry.gray", output / "barry.gray")
        script_dir = shutil.copytree(script_dir, output / "Camera")
    else:
        import sdk_fixture
        from sdk_ios import app_files
        (output / "barry.gray").write_bytes(sdk_fixture.files()["examples/barry.gray"])
        script_dir = output / "Camera"
        for name, data in app_files().items():
            path = script_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    shutil.copyfile(config, script_dir / "BarryNative.xcconfig")
    command = [xcodebuild, "-project", str(script_dir / "BarryExample.xcodeproj"),
               "-scheme", "BarryExample", "-configuration", "Debug", "-sdk", args.sdk,
               "-destination", args.destination, "-derivedDataPath", str(output / "DerivedData"),
               "CODE_SIGNING_ALLOWED=NO", "build"]
    print(shlex.join(command), flush=True)
    with (output / "xcodebuild.log").open("x") as log:
        status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
    if status:
        raise ValueError(f"xcodebuild failed ({status}); see {output / 'xcodebuild.log'}")
    if verify()[1] != identities:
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
