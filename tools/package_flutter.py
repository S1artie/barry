# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Assemble and verify an exact, installable Flutter package from staged inputs."""
from __future__ import annotations

from pathlib import Path, PurePosixPath
import re
import shlex

import indexed_notices
import native_build
from native_tools import FLUTTER_IOS, FLUTTER_SHARED, targets
import rust_build_proof as proof

ROOT = proof.ROOT
SOURCE = Path("src/flutter")
AUTHORED = frozenset({
    "README.md", "CHANGELOG.md", "pubspec.yaml", "hook/build.dart", "native/owner.c", "native/owner.h",
    "example/main.dart",
    "lib/barry.dart", "lib/src/model.dart", "lib/src/backend.dart", "lib/src/native_backend.dart",
    "lib/src/native_result.dart", "lib/src/ffi.g.dart", "lib/src/owner.g.dart", "lib/src/web_backend.dart", "lib/src/web_result.dart",
})
GENERATED = "lib/src/web_asset.g.dart"
NATIVE_KEYS = FLUTTER_SHARED + FLUTTER_IOS
BROWSER_SOURCE = frozenset({
    "index.mjs", "index.d.ts", "worker-client.mjs", "worker-entry.mjs", "frame-input.mjs",
    "barry-error.mjs", "databar-result.mjs", "dotcode-result.mjs", "symbology-selection.mjs",
    "thread-pool.mjs", "rayon-helper.mjs",
})
BROWSER_GENERATED = frozenset({
    f"{mode}/{member}" for mode in ("serial", "threads")
    for member in ("barry_wasm.js", "barry_wasm_bg.wasm", "barry_wasm.d.ts", "barry_wasm_bg.wasm.d.ts")
})
BROWSER_LEGAL = frozenset({"LICENSE", "THIRD-PARTY-NOTICES.md", "LICENSE-ASSETS.json"})


def relative_native(key):
    return Path("ios/slices") / key if key in FLUTTER_IOS else Path(key)


def binary_member(key):
    return f"runtime/{key}/{targets()[key]['output']}"


def settings_member(key):
    return f"runtime/{key}/link-settings.json"


def required_files():
    return AUTHORED | {GENERATED, "LICENSE", "native/barry.h", "notices/index.json", "notices/README.md",
                       *(binary_member(key) for key in NATIVE_KEYS), *(settings_member(key) for key in FLUTTER_IOS)}


def source_paths():
    """Inputs are a closed package manifest, not the Dart SDK or a pub cache."""
    return {ROOT / SOURCE / name for name in AUTHORED}


def portable_name(name):
    path = PurePosixPath(name)
    return (not path.is_absolute() and path.as_posix() == name
            and not any(part in (".", "..") for part in path.parts)
            and not any(char in "\\:\r\n\t\0" for char in name))


def browser_inventory(directory):
    """Validate the intact browser closure and its notice identities by relative path."""
    actual = proof.inventory(proof.files(directory), directory)
    notice = native_build.read_json(directory / "NOTICE-MANIFEST.json")
    if type(notice) is not dict or set(notice) != {"schemaVersion", "files"} or notice["schemaVersion"] != 1:
        raise ValueError("invalid Flutter browser notice manifest")
    noticed = set()
    for row in notice["files"]:
        name = row["destination"]
        if (not portable_name(name) or name in noticed
                or (name not in BROWSER_LEGAL and not name.startswith("notices/"))
                or actual.get(name, {}).get("sha256") != row["sha256"]):
            raise ValueError(f"invalid Flutter browser notice: {name!r}")
        noticed.add(name)
    if not BROWSER_LEGAL <= noticed or not {"notices/wasm-bindgen-rayon/workerHelpers.no-bundler.js",
                                           "notices/barry/NOTICE-DotCode", "notices/barry/NOTICE-HanXin"} <= noticed:
        raise ValueError("incomplete Flutter browser notice inventory")
    if set(actual) != noticed | BROWSER_SOURCE | BROWSER_GENERATED | {"README.md", "package.json", "NOTICE-MANIFEST.json"}:
        raise ValueError("incomplete or unexpected Flutter browser package member")
    for name in BROWSER_SOURCE | BROWSER_LEGAL:
        origin = ROOT / "src/wasm/js" / name if name in BROWSER_SOURCE else ROOT / name
        if actual[name] != proof.facts(origin):
            raise ValueError(f"Flutter browser content differs from current source: {name}")
    metadata = native_build.read_json(directory / "package.json")
    if metadata != native_build.read_json(ROOT / "src/wasm/package.json"):
        raise ValueError("Flutter browser metadata differs from current source")
    for mode in ("serial", "threads"):
        with (directory / mode / "barry_wasm_bg.wasm").open("rb") as wasm:
            if wasm.read(8) != b"\0asm\1\0\0\0":
                raise ValueError(f"invalid {mode} WebAssembly header")
        # The browser producer bundles the wasm-bindgen glue with esbuild,
        # which emits a declaration and a separate named-export block.
        glue = (directory / mode / "barry_wasm.js").read_bytes()
        exports = re.search(rb"(?m)^export \{\n([^{}]+)\n\};$", glue)
        handshake = b"ownerProfileProtocolVersion13"
        if (b"\nfunction " + handshake + b"(" not in glue or exports is None
                or handshake not in [name.strip() for name in exports[1].split(b",")]):
            raise ValueError(f"invalid worker13 {mode} glue")
    return actual


def capture_inputs(native, browser, android_symbols):
    """Record exact staged input facts, independent binary audits and notice origins."""
    if not android_symbols or android_symbols != sorted(set(android_symbols)):
        raise ValueError("Flutter requires authenticated Android API24 import symbols")
    matrix = targets()
    license_fact = proof.facts(ROOT / "LICENSE")
    native_inputs = {}
    for key in NATIVE_KEYS:
        product = native / relative_native(key)
        binary = product / matrix[key]["output"]
        settings_path = product / "link-settings.json"
        settings = native_build.read_json(settings_path)
        native_build.validate_consumer_files(product, key, settings["native_static_libs"])
        notices = proof.inventory(proof.files(product / "notices"), product)
        if notices.get("notices/barry/LICENSE") != license_fact:
            raise ValueError(f"native notices lack Barry's canonical MIT copy: {key}")
        native_inputs[key] = {"binary": proof.facts(binary), "notices": notices,
                              "audit": native_build.inspect(binary, key, symbols=android_symbols if key == "android-arm64" else None)}
        if key in FLUTTER_IOS:
            native_inputs[key]["link_settings"] = proof.facts(settings_path)
    return {"native": native_inputs, "android_symbols": android_symbols, "browser": browser_inventory(browser)}


def web_prefix(browser):
    return f"assets/barry/{proof.digest(browser)}"


def pubspec(browser):
    """Generate platform-filtered assets and the Dart asset key from one inventory."""
    template = (ROOT / SOURCE / "pubspec.yaml").read_text(encoding="utf-8").rstrip()
    prefix = web_prefix(browser)
    lines = [template, "", "flutter:", "  assets:"]
    for name in sorted(browser):
        # YAML single-quoted scalar: avoid delimiter semantics in notice filenames.
        entry = f"{prefix}/{name}".replace("'", "''")
        lines += [f"    - path: '{entry}'", "      platforms: [web]"]
    return ("\n".join(lines) + "\n").encode()


def web_asset(browser):
    return ("// Generated by tools/package_flutter.py. Do not edit.\n"
            "const barryWebEntry =\n"
            f"    '{web_prefix(browser)}/index.mjs';\n").encode()


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def assemble(output, native, browser, inputs):
    """Create one fresh package; retain proofs in the build lane, not the upload set."""
    from build import copy

    output.mkdir(parents=True)
    for name in sorted(AUTHORED - {"pubspec.yaml"}):
        copy(ROOT / SOURCE / name, output / name)
    _write(output / "pubspec.yaml", pubspec(inputs["browser"]))
    _write(output / GENERATED, web_asset(inputs["browser"]))
    copy(ROOT / "bindings/c/barry.h", output / "native/barry.h")
    matrix = targets()
    originals = {}
    for key, member in inputs["native"].items():
        product = native / relative_native(key)
        copy(product / matrix[key]["output"], output / binary_member(key))
        if key in FLUTTER_IOS:
            copy(product / "link-settings.json", output / settings_member(key))
        for name in member["notices"]:
            originals[key, name] = (product / name).read_bytes()
    for name, content in indexed_notices.render(originals, (ROOT / "LICENSE").read_bytes()).items():
        _write(output / indexed_notices.aar_path(name), content)
    for name in inputs["browser"]:
        copy(browser / name, output / web_prefix(inputs["browser"]) / name)
    verify(output, inputs)


def verify(output, inputs):
    """Verify portably without producer paths, a Flutter SDK, or a toolchain."""
    if (set(inputs) != {"native", "android_symbols", "browser"} or set(inputs["native"]) != set(NATIVE_KEYS)
            or not isinstance(inputs["android_symbols"], list) or not inputs["android_symbols"]
            or inputs["android_symbols"] != sorted(set(inputs["android_symbols"]))):
        raise ValueError("invalid Flutter embedded input closure")
    prefix = web_prefix(inputs["browser"])
    if browser_inventory(output / prefix) != inputs["browser"]:
        raise ValueError("packaged Flutter browser tree differs from the staged browser product")
    notices = indexed_notices.read_prepared_aar(output)
    origins = indexed_notices.receipt_origins({key: {"inventory": row["notices"]} for key, row in inputs["native"].items()})
    indexed_notices.resolve(notices, origins)
    expected = required_files() | {indexed_notices.aar_path(name) for name in notices} | {
        f"{prefix}/{name}" for name in inputs["browser"]}
    actual = {path.relative_to(output).as_posix() for path in proof.files(output)}
    if actual != expected:
        raise ValueError(f"unexpected/missing Flutter package members: {sorted(actual ^ expected)}")
    if (output / "pubspec.yaml").read_bytes() != pubspec(inputs["browser"]) or (output / GENERATED).read_bytes() != web_asset(inputs["browser"]):
        raise ValueError("generated Flutter asset declarations differ from exact browser members")
    for name, origin in [(name, ROOT / SOURCE / name) for name in AUTHORED - {"pubspec.yaml"}] + [
            ("LICENSE", ROOT / "LICENSE"), ("native/barry.h", ROOT / "bindings/c/barry.h")]:
        if proof.facts(output / name) != proof.facts(origin):
            raise ValueError(f"Flutter package source differs from {origin.name}: {name}")
    for key, row in inputs["native"].items():
        binary = output / binary_member(key)
        fields = {"binary", "notices", "audit"} | ({"link_settings"} if key in FLUTTER_IOS else set())
        if set(row) != fields or proof.facts(binary) != row["binary"]:
            raise ValueError(f"packaged Flutter native binary differs from staged {key} input")
        if native_build.inspect(binary, key, symbols=inputs["android_symbols"] if key == "android-arm64" else None) != row["audit"]:
            raise ValueError(f"packaged Flutter binary audit differs for {key}")
        if key in FLUTTER_IOS:
            path = output / settings_member(key)
            settings = native_build.read_json(path)
            if (proof.facts(path) != row["link_settings"] or set(settings) != {"target", "triple", "native_static_libs"}
                    or settings["target"] != key or settings["triple"] != targets()[key]["triple"]):
                raise ValueError(f"packaged Flutter static link settings differ for {key}")
    return actual


def verify_commands(commands):
    """Require one recorded build for each embedded runtime, plus both glue steps."""
    definitions = targets()
    lanes = {}
    for row in commands:
        lanes.setdefault(row["lane"], {})[Path(row["log"]).name] = row
    expected = {key: {"build.log"} for key in NATIVE_KEYS}
    for key in FLUTTER_SHARED:
        if key.startswith("windows-") and "import-library.log" in lanes.get(key, {}):
            expected[key].add("import-library.log")
    expected.update({"flutter": {"rustc-version.log"}, "wasm": {"bindgen-version.log", "package.log"},
                     "wasm/serial": {"build.log", "bindgen.log"}, "wasm/threads": {"build.log", "bindgen.log"}})
    if "rustc-version.log" in lanes.get("wasm", {}):
        expected["wasm"].add("rustc-version.log")
    if {lane: set(rows) for lane, rows in lanes.items()} != expected:
        raise ValueError("Flutter dependency commands differ from the one-build-per-runtime closure")
    for key in (*NATIVE_KEYS, "wasm/serial", "wasm/threads"):
        row = lanes[key]["build.log"]
        argv, env = row["command"], row["environment"]
        recipe = definitions.get(key)
        target = "wasm32-unknown-unknown" if recipe is None else recipe["triple"] + (
            "." + recipe["minimum"] if recipe["family"] == "zig" else "")
        package = "barry-wasm" if recipe is None else "barry"
        zig = recipe is not None and (recipe["family"] == "zig" or key.startswith("macos-"))
        entry = ["cargo-zigbuild", "zigbuild"] if zig else ["cargo", "rustc" if key in FLUTTER_IOS else "build"]
        if (row["purpose"] != "compile" or [Path(argv[0]).name, *argv[1:2]] != entry
                or not {"--locked", "--offline", "--release", "--target", "-p"} <= set(argv)
                or argv[argv.index("--target") + 1:][:1] != [target] or argv[argv.index("-p") + 1:][:1] != [package]
                or env.get("CARGO_NET_OFFLINE") != "true" or env.get("SDKROOT")):
            raise ValueError(f"Flutter compile provenance differs for {key}")
        if recipe is not None:
            features = "c-abi" if key in FLUTTER_IOS else "c-abi,jni"
            if ("--features" not in argv or argv[argv.index("--features") + 1:][:1] != [features]
                    or "--no-default-features" not in argv):
                raise ValueError(f"Flutter native ABI compile features differ for {key}")
        else:
            threaded = key.endswith("threads")
            if (shlex.split(env.get("RUSTFLAGS", "")) != (list(proof.THREAD_FLAGS) if threaded else [])
                    or ("-Zbuild-std=panic_abort,std" in argv) != threaded):
                raise ValueError(f"Flutter Wasm mode provenance differs for {key}")
            bindgen = lanes[key]["bindgen.log"]
            if bindgen["purpose"] != "package" or Path(bindgen["command"][0]).name != "wasm-bindgen":
                raise ValueError(f"Flutter bindgen provenance differs for {key}")
    row = lanes["wasm"]["package.log"]
    if row["purpose"] != "package" or len(row["command"]) < 2 or Path(row["command"][1]).name != "package_browser.mjs":
        raise ValueError("Flutter browser packager provenance differs")


def verify_shared_inputs(documents, native_directory):
    """Check integrated byte identity and command reuse via portable sibling receipts."""
    flutter = documents["flutter"]
    inputs = flutter["embedded_inputs"]
    browser = {}

    def browser_commands(document):
        return [row for row in document["commands"] if row["lane"].partition("/")[0] == "wasm"
                and not row["log"].endswith("/rustc-version.log")]

    for mode in ("wasm", "wasm-threads"):
        other = documents[mode]
        if browser_commands(flutter) != browser_commands(other):
            raise ValueError("Flutter and browser dependency commands differ")
        for name, fact in other["artifact_inventory"].items():
            browser[name.removeprefix("wasm/")] = fact
    if browser != inputs["browser"]:
        raise ValueError("Flutter browser bytes differ from integrated staged products")
    ios = native_build.read_json(native_directory / "ios/build.json")
    matrix = targets()
    for key, row in inputs["native"].items():
        if key in FLUTTER_IOS:
            receipt = ios
            prefix = f"slices/{key}/"
            audit = receipt["audit"][key]
        else:
            receipt = native_build.read_json(native_directory / key / "build.json")
            prefix = ""
            audit = receipt["audit"]
        inventory = receipt["inventory"]
        notices = {name.removeprefix(prefix): fact for name, fact in inventory.items() if name.startswith(prefix + "notices/")}
        if (inventory[prefix + matrix[key]["output"]] != row["binary"]
                or notices != row["notices"] or audit != row["audit"]
                or (key in FLUTTER_IOS and inventory[prefix + "link-settings.json"] != row["link_settings"])
                or (key == "android-arm64" and receipt["android_symbols"] != inputs["android_symbols"])):
            raise ValueError(f"Flutter {key} bytes or audit differ from the integrated native product")
        if [cmd for cmd in flutter["commands"] if cmd["lane"] == key] != [
                cmd for cmd in receipt["commands"] if cmd["lane"] == key]:
            raise ValueError(f"Flutter {key} commands differ from the integrated native product")
