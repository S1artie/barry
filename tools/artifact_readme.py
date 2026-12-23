# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Render result guides exclusively from staged products and portable proof data."""
from collections.abc import Mapping
import json
import plistlib
import shlex
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from release_version import validate_version
import sdk_contract as contract


TARGETS = {
    "rust": "Desktop Rust libraries and protocol controls",
    "native": "Target-specific C/JNI libraries and unsigned Apple static package",
    "java": "Java runtime alternatives, API documentation and protocol consumer",
    "android": "Android AAR/Prefab and raw JNI packages",
    "wasm": "Browser ESM with serial and threaded Wasm",
    "flutter": "One Flutter path package with bundled native code assets and the serial/threaded web worker",
    "python": "Six desktop Python wheels with bundled native runtimes, plus a local source archive",
}
JAVA_RUNTIME_ROLES = ("java_jar", "java_android_jar", "java_linux_jar", "java_macos_jar", "java_windows_jar")
PRODUCERS = "macOS arm64, Linux x86_64 and Linux arm64"
UNSIGNED = (
    "Receipts bind bytes and build inputs; they are not publisher signatures, runtime "
    "qualification, quality acceptance or permission to redistribute."
)
APPLE_HOLD = (
    "**Redistribution blocked for Apple-targeted binaries.** No clearance is supplied. Obtain independent, documented "
    "clearance for the exact Apple declaration inputs (including Zig's `libSystem.tbd` and "
    "cargo-zigbuild's iconv/charset declarations where used) and their use in these builds. "
    "Retain the decision with input versions and digests; notices and build success are not a grant."
)
_C_PROBE = f"""#include "barry.h"
static int incompatible(void) {{
    return barry_abi_version() != {contract.ABI}
        || barry_options_contract_version() != {contract.OPTIONS}
        || barry_supported_symbologies() != {contract.MASK:#x}
        || barry_symbology_selection_default().enabled != {contract.MASK:#x};
}}
"""
_IOS_SCAN = r"""
#include <stdio.h>
#include <stdlib.h>

int scan_frame(const uint8_t *gray, size_t len, uint32_t width, uint32_t height, size_t stride) {
    enum { capacity = 32 };
    if (incompatible()) return -1;
    BarryScanner *scanner = barry_scanner_new(0);
    if (!scanner) return -1;
    BarryBarcode *out = malloc(capacity * sizeof *out);
    if (!out) { barry_scanner_free(scanner); return -1; }
    size_t count;
    uint8_t complete;
    uint32_t stop;
    double elapsed, localization;
    BarryExecutionInfo execution;
    int status = barry_scan_gray(scanner, gray, len, width, height, stride,
        0, barry_symbology_selection_default(), 0, capacity, out, capacity,
        &count, &complete, &stop, &elapsed, &localization, &execution);
    barry_scanner_free(scanner);
    if (status == BARRY_OK) {
        if (!complete) printf("partial (stop=%u)\n", stop);
        if (!count) puts("no committed records");
        for (size_t i = 0; i < count; ++i) {
            printf("family %u: ", out[i].symbology);
            fwrite(out[i].text, 1, out[i].text_length, stdout);
            putchar('\n');
        }
    }
    free(out);
    return status;
}
"""
_C_MAIN = "int main(void) { return incompatible(); }"
NATIVE_ACCESS = (
    "On JDK 24+ add `--enable-native-access=ALL-UNNAMED` before `-jar` or `-cp` "
    "for classpath apps. For a named module grant access to the module that defines Barry. "
    "Do not pass this flag to Java 8."
)


def _write(directory: Path, text: str, *, version: str | None = None) -> None:
    if version is not None:
        heading, rest = text.split("\n\n", 1)
        text = f"{heading}\n\nLibrary release: `{version}`.\n\n{rest}"
    with (directory / "README.md").open("x", encoding="utf-8", newline="\n") as output:
        output.write(text.rstrip() + "\n")


def _link(path: str) -> str:
    return f"[`{path}`]({path})"


def _code(language: str, commands: str) -> str:
    return f"```{language}\n{commands}\n```"


def _c_sample(*, ios: bool = False) -> str:
    program = _C_PROBE + (_IOS_SCAN if ios else "") + _C_MAIN
    return "cat > check-barry.c <<'EOF'\n" + program + "\nEOF"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _role_paths(directory: Path, roles: Mapping[str, str | Path]) -> dict[str, str]:
    root = directory.resolve()
    return {role: (root / value).resolve().relative_to(root).as_posix() for role, value in roles.items()}


def _floor(target: str, minimum: str) -> str:
    if target.startswith("macos-"):
        return f"macOS {minimum}"
    if target.startswith("linux-"):
        return f"glibc {minimum} (not musl/Alpine)"
    if target.startswith("windows-"):
        return f"Windows {minimum.split('.')[0]} with UCRT"
    if target.startswith("android-"):
        return f"Android API {minimum}, 16 KiB page-aligned ELF segments"
    if target.startswith("ios-"):
        return f"iOS {minimum}"
    raise ValueError(f"unknown native target: {target}")


def _c_guide(target: str, header: str, static: str, shared: str, flags: str, *,
             triple: str, abi_minimum: str | None = None, gnu_import: bool = False) -> str:
    ordered = shlex.join(shlex.split(flags))
    if target.startswith("windows-"):
        arch = target.removeprefix("windows-").replace("arm64", "aarch64")
        commands = ("Save the following as `check-barry.c`:\n\n" + _code("c", _C_PROBE + _C_MAIN)
                    + "\n\nIn PowerShell with the matching LLVM-MinGW UCRT toolchain on PATH:\n\n"
                    + _code("powershell", f"{arch}-w64-mingw32-clang -std=c11 -I. check-barry.c ./{static} {ordered} -o check-static.exe\n"
                            "if ($LASTEXITCODE -eq 0) { .\\check-static.exe }"))
        imports = f" Use {_link('libbarry.dll.a')} with GNU-compatible drivers when using that import format." if gnu_import else ""
        loading = (
            f"For DLL linking use {_link('barry.lib')} (the C-only COFF import library) with the matching "
            "Windows target. Run `cl /std:c11 check-barry.c barry.lib /Fe:check-shared.exe` in the matching "
            f"MSVC/Windows SDK developer shell. Put `{shared}` beside `check-shared.exe` before running it. {_link(static)} contains "
            "the static implementation; it is not interchangeable with the import library." + imports
        )
    elif target.startswith("android-"):
        driver = f"{triple}{abi_minimum}-clang"
        abi = {"android-arm64": "arm64-v8a", "android-x86_64": "x86_64"}[target]
        commands = _code("sh", _c_sample() + f"""
# Bash on macOS/Linux. Select the authorized device from adb devices -l.
(
set -eu
: "${{ANDROID_HOME:?Set the Android SDK path}}" "${{ANDROID_SERIAL:?Select one device}}"
case $(uname -s) in
  Darwin) host=darwin-x86_64 ;;
  Linux) host=linux-x86_64 ;;
  *) exit 1 ;;
esac
cc="$ANDROID_HOME/ndk/27.2.12479018/toolchains/llvm/prebuilt/$host/bin/{driver}"
device() {{ "$ANDROID_HOME/platform-tools/adb" -s "$ANDROID_SERIAL" "$@"; }}
api=$(device shell -T getprop ro.build.version.sdk)
abi=$(device shell -T getprop ro.product.cpu.abi)
[ "$api" -ge {abi_minimum} ] && [ "$abi" = {abi} ] || {{
  echo "Need API {abi_minimum}+ {abi}; selected API $api $abi. Choose the matching directory or device." >&2
  exit 1
}}
flags=(-std=c11 -I. -fPIE -pie -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384)
"$cc" "${{flags[@]}}" check-barry.c ./{static} {ordered} -o check-static
"$cc" "${{flags[@]}}" check-barry.c -L. -lbarry -o check-shared
remote=$(device shell -T 'mktemp -d /data/local/tmp/barry.XXXXXXXX')
[[ "$remote" =~ ^/data/local/tmp/barry\\.[a-zA-Z0-9]{{8}}$ ]] || exit 1
cleanup() {{
  status=$?
  trap - EXIT
  device shell -T "rm -f $remote/check-static $remote/check-shared $remote/{shared} && rmdir $remote" || status=1
  exit "$status"
}}
trap cleanup EXIT
device push check-static check-shared "$remote/"
device shell -T "chmod 700 $remote/check-static $remote/check-shared"
device shell -T "$remote/check-static"
# Negative control: fail if this executable can load some other copy.
if missing=$(device shell -T "LD_LIBRARY_PATH=$remote $remote/check-shared" 2>&1); then
  echo "Unexpected shared success without {shared}" >&2
  exit 1
fi
case "$missing" in
  *"{shared}"*"not found"*) ;;
  *) echo "Unexpected loader failure: $missing" >&2; exit 1 ;;
esac
device push {shared} "$remote/{shared}"
device shell -T "LD_LIBRARY_PATH=$remote $remote/check-shared"
)""")
        loading = (f"Use NDK 27.2.12479018 and current platform-tools. `adb shell -T` must propagate "
                   "remote exit status (shell v2; never use `-x`). A nonzero probe or cleanup status "
                   "fails the check. For `Exec format error` verify ABI and compiler; for `CANNOT LINK "
                   f"EXECUTABLE` check that `{shared}` was pushed from this directory and that the "
                   "one-command search path points at the fresh directory. Do not rely on an installed "
                   "app's JNI directory. The explicit 16 KiB linker flags are not runtime evidence: "
                   "check `adb -s \"$ANDROID_SERIAL\" shell getconf PAGE_SIZE` and separately run on "
                   "4096- and 16384-byte Android systems. For application loading see the AAR guide.")
    else:
        compiler, rpath = "cc", "$ORIGIN"
        if target.startswith("macos-"):
            compiler += " -arch " + target.removeprefix("macos-")
            rpath = "@loader_path"
        commands = _code("sh", _c_sample() + f"\n{compiler} -std=c11 -I. check-barry.c ./{static} {ordered} -o check-static\n"
                         f"{compiler} -std=c11 -I. check-barry.c -L. -lbarry '-Wl,-rpath,{rpath}' -o check-shared\n"
                         "./check-static && ./check-shared")
        loading = (f"Keep `{shared}` beside the example executable or configure your application's loader "
                   f"search path. The example embeds `{rpath}` with the literal spelling shown. "
                   "For C++, include the same header and link the same library from a C++ driver.")
    return (
        f"Include {_link(header)}. Choose {_link(static)} for static linking or {_link(shared)} for "
        "shared loading; do not combine them. The archive must precede its compiler-reported system "
        "link arguments, in order. See [link-settings.json](link-settings.json) for the exact record. "
        "Use a matching target toolchain/sysroot, not the compiler for an unrelated host. Run in a "
        "scratch copy of this directory. The probes should exit zero with no output.\n\n"
        f"{commands}\n\n{loading}"
    )


def _rust(host: str, roles: dict[str, str]) -> str:
    from native_tools import DESKTOP_PLATFORMS, targets
    from raw_protocol import PROTOCOL_VERSION
    from rust_build_proof import STABLE
    from sdk_native import EAN_FIXTURE

    keys = tuple(key for key in DESKTOP_PLATFORMS if f"{key}/rust_rlib" in roles)
    rows = []
    recipes = targets()
    for key in keys:
        definition = recipes[key]
        rlib = _link(roles[f"{key}/rust_rlib"])
        runners = ", ".join(_link(roles[f"{key}/{role}"]) for role in
                            ("rust_consumer", "c_static_consumer", "c_shared_consumer", "cpp_smoke"))
        rows.append(f"| [{key}](../native/{key}/README.md) | `{definition['triple']}` | "
                    f"{_floor(key, definition['minimum'])} | {rlib} | {runners} |")
    table = "\n".join(rows)
    scope = "Explicit host-only development build." if len(keys) == 1 else "Full six-variant desktop build."
    sample = next((key for key in keys if recipes[key]["triple"] == host), keys[0])
    windows = next((key for key in keys if key.startswith("windows-")), None)
    windows_commands = ""
    if windows:
        windows_commands = "\n\nPowerShell, for example on " + windows + ":\n\n" + _code(
            "powershell", f"""py -3.12 make-ean.py
.\\{roles[f'{windows}/c_static_consumer']} --self-test
.\\{roles[f'{windows}/cpp_smoke']} 640 480 640 ean-independent.gray
$library = (Resolve-Path '../native/{windows}/barry.dll').Path
.\\{roles[f'{windows}/c_shared_consumer']} --library $library --self-test""")
    hold = APPLE_HOLD if any(key.startswith("macos-") for key in keys) else ""
    return f"""# Barry desktop Rust libraries and controls

Producer: `{host}`. {scope} Select the row for the **consuming process**,
including when it runs under OS translation. The executables do not require a
Rust toolchain. Run the matching `barry-consumer` (`.exe` on Windows)
with `--self-test` to check raw process protocol {PROTOCOL_VERSION} and the supported formats.

| Process ABI / C SDK | Rust triple | Minimum | Standalone Rust library | Runtime controls |
| --- | --- | --- | --- | --- |
{table}

For your own Rust application, prefer Cargo. Extract the
{_link(roles["rust_source_crate"])} source crate and use a `path` dependency
on the extracted directory with `default-features = false`.
For direct linking, use `rustc {STABLE}`, the row's `--target TRIPLE` and
`--extern barry=/absolute/path/to/libbarry.rlib`. The rlib is compiler/target
specific; it is not a C archive or a stable ABI.

{contract.native_label()} libraries, headers, and static linker settings
are in the matching [native group](../native/README.md), not copied here. {contract.FFI}
The C static and C++ controls link Barry statically. The C shared control requires
`--library ABSOLUTE_PATH` before its normal options: use the matching native
manifest's `.dylib`, `.so` or `barry.dll` from this generation. No loader path
search is used to locate Barry. In a staged proof tree, use the sibling native
product in the same release rather than the installed links shown here.

## Standalone controls

In a scratch copy of this directory, save the following as `make-ean.py`.
It creates `ean-independent.gray` once: 640 × 480 unsigned grayscale, stride 640,
307200 bytes. This EAN-13 regression input is separate from the SDK first scan.

{_code("python", EAN_FIXTURE)}

Use Python 3.12+ and a fresh output path. Substitute the process row above for
**every** platform directory and shared library. POSIX example for `{sample}`:

```sh
python3 make-ean.py
./{roles[f'{sample}/c_static_consumer']} --self-test
./{roles[f'{sample}/cpp_smoke']} 640 480 640 ean-independent.gray
./{roles[f'{sample}/c_shared_consumer']} --library "$(cd ../native/{sample} && pwd -P)/{recipes[sample]['output']}" --self-test
```{windows_commands}

Each command should exit zero. The C self-tests report `{{"self_test":true}}`.
Look for `"typed_payload":"EAN_UPC:4006381333931"`, subtype `EAN_13`,
`"full_scan":true` and `"owned_after_close":true` in the C++ JSON.
Missing input, a loader error or a nonzero exit is not an empty scan.
Preserve the MIT grant and applicable notices with redistributed binaries. {hold}

[MIT license](LICENSE) · [Third-party notices](notices/). {UNSIGNED}
"""


def write_native_platform(directory: Path, *, host: str, target: str, definition: dict, version: str) -> None:
    """Write a JNI platform guide alongside its library, before taking receipt inventory."""
    settings = _json(directory / "link-settings.json")
    shared = definition["output"]
    static = "barry-static.lib" if target.startswith("windows-") else "libbarry.a"
    guide = _c_guide(target, "barry.h", static, shared, settings["native_static_libs"],
                     triple=settings["triple"], abi_minimum=definition["minimum"],
                     gnu_import=(directory / "libbarry.dll.a").is_file())
    if target.startswith("windows-"):
        guide += " The exported C names are listed in [barry.def](barry.def)."
    elif target.startswith("macos-"):
        guide += "\n\n" + APPLE_HOLD
    _write(directory, f"""# Barry native library — {target}

Produced on `{host}` for `{settings['triple']}` / `{definition['architecture']}`.
Compatibility floor: {_floor(target, definition['minimum'])}. Match the process ABI and keep the
matching system runtime libraries available. This is a native target library, not a portable binary
for every machine. {contract.native_label(jni=True)}. C clients do not need a JVM.
{contract.FFI}
Use the Java runtime JARs or Android AAR instead of replacing their authenticated JNI payloads.

{guide}

Retain the [MIT license](LICENSE) and [third-party notices](notices/) with redistributed bytes.
The standalone product's `build.json` receipt records compiler/link/binary inspection, not
execution; it is not part of the SDK. Check separate evidence for an actual consumer run. {UNSIGNED}
""", version=version)


def write_native(directory: Path, *, host: str, definitions: Mapping[str, dict], version: str) -> None:
    """List only the finished native platforms immediately before writing the manifest."""
    rows = []
    has_apple = False
    for key, recipe in definitions.items():
        if not key.startswith("ios-") and (directory / key / "README.md").is_file():
            has_apple |= key.startswith("macos-")
            rows.append(f"| [{key}]({key}/README.md) | `{recipe['triple']}` | {_floor(key, recipe['minimum'])} |")
    if (directory / "ios/README.md").is_file():
        has_apple = True
        rows.append("| [iOS static package](ios/README.md) | device arm64; simulator arm64/x86_64 | see slice floors in the iOS guide |")
    _write(directory, "\n".join([
        "# Barry native target libraries", "",
        f"Produced on `{host}`. The supported producers are {PRODUCERS}; Intel macOS is a target/consumer only.",
        "Desktop and Android target families support two process architectures (x86_64 and arm64);",
        "this manifest may select a subset. Choose one matching library, not a producer-matching library.",
        "Linux targets require glibc and do not support musl/Alpine; Windows needs UCRT.", "",
        "| Result | Target | Compatibility floor |", "| --- | --- | --- |", *rows, "",
        "Select a result above and run its integration commands from that directory. To inspect the",
        "exact selected product/receipt paths here, run `python3 -m json.tool native-manifest.json`.",
        "Barry source code and binaries are MIT-licensed. Each result carries the grant and separate",
        "native dependency and toolchain notices.", "",
        *([APPLE_HOLD, ""] if has_apple else []),
        "[Native manifest](native-manifest.json) · [Distribution overview](../README.md).",
        "Binary audits and cross-builds do not demonstrate runtime execution. Check separately supplied",
        "consumer evidence for any platform on which you need runtime qualification.", UNSIGNED,
    ]), version=version)


def _apple_command(slice_path: str, header_dir: str, target: str, minimum: str, flags: str) -> str:
    simulator = target.startswith("ios-simulator-")
    sdk = "iphonesimulator" if simulator else "iphoneos"
    arch = target.rsplit("-", 1)[1]
    triple = f"{arch}-apple-ios{minimum}" + ("-simulator" if simulator else "")
    return (f'xcrun --sdk {sdk} clang -target {triple} -isysroot "$(xcrun --sdk {sdk} --show-sdk-path)" '
            f"-I{header_dir} check-barry.c {slice_path} {shlex.join(shlex.split(flags))} -o check-barry")


def write_ios(directory: Path, *, host: str, framework: Path, version: str) -> None:
    """Write original-slice, iOS result and framework guides before archiving the XCFramework."""
    settings = _json(framework / "link-settings.json")
    entries = plistlib.loads((framework / "Info.plist").read_bytes())["AvailableLibraries"]
    slices = settings["deployment_minimums"]
    link_flags = settings["link_flags"]
    slice_rows = []
    for key, minimum in sorted(slices.items()):
        slice_dir = directory / "slices" / key
        slice_settings = _json(slice_dir / "link-settings.json")
        (archive,) = sorted(slice_dir.glob("*.a"))
        command = _apple_command(f"./{archive.name}", ".", key, minimum, link_flags[key])
        smoke = _code("sh", _c_sample() + "\n" + command)
        slice_rows.append(f"| [{key}](slices/{key}/README.md) | `{slice_settings['triple']}` | iOS {minimum} |")
        _write(slice_dir, f"""# Barry original static slice — {key}

Produced on `{host}`. Target `{slice_settings['triple']}`, deployment floor iOS {minimum}.
Use an authorized Xcode/SDK for final linkage. This is static C only ({contract.native_label()}),
not a JNI runtime or a separately launchable program. Link {_link(archive.name)} after
compiling with [barry.h](barry.h), then keep the recorded system-link settings in order.
{contract.FFI} Run the link check in a scratch copy of the slice directory.

{smoke}

This checks linkage only. Run through a signed/configured app in the matching device or
simulator environment to prove runtime behavior. {APPLE_HOLD}

[Link settings](link-settings.json) · [MIT license](LICENSE) · [Third-party notices](notices/)
· [iOS product and receipt](../../README.md).
""", version=version)
    framework_rows = []
    commands = []
    for entry in entries:
        identifier = entry["LibraryIdentifier"]
        archive_path = f"{identifier}/{entry['LibraryPath']}"
        header_dir = f"{identifier}/{entry['HeadersPath']}"
        platform = "simulator" if entry.get("SupportedPlatformVariant") == "simulator" else "device"
        framework_rows.append(
            f"| {platform} ({', '.join(entry['SupportedArchitectures'])}) | {_link(archive_path)} | "
            f"{_link(header_dir + '/barry.h')}, {_link(header_dir + '/module.modulemap')} |"
        )
        for arch in entry["SupportedArchitectures"]:
            key = f"ios-{platform}-{arch}"
            commands.append(_apple_command(archive_path, header_dir, key, slices[key], link_flags[key])
                            + f"-{platform}-{arch}")
    _write(framework, "\n".join([
        "# Barry static XCFramework", "",
        f"{contract.native_label()}. No JNI or Java runtime. {contract.FFI}", "",
        f"Produced on `{host}`. [Info.plist](Info.plist) declares these two entries:", "",
        "| Platform | Archive | C header and Swift module |", "| --- | --- | --- |", *framework_rows, "",
        "Add this XCFramework to the Xcode target's link frameworks as **Do Not Embed** (static).",
        "In Swift use `import Barry`; in C include `barry.h`. Use an authorized Xcode and matching SDK.",
        "For SwiftPM use the distribution overview's Package.swift recipe and the exact SHA-256",
        "of the unchanged single-root ZIP. Supply an authorized immutable HTTPS artifact URL,",
        "not a repository URL or a tarball. The checksum cannot live inside the ZIP it identifies.",
        "The separate iOS SDK supports Add Local without hosting. Link Barry only once.", "",
        "Set the consumer's deployment target to at least its slice floor:",
        *(f"- `{key}`: iOS {minimum}; `OTHER_LDFLAGS = $(inherited) {link_flags[key]}`"
          for key, minimum in sorted(slices.items())), "",
        "Apply [link-settings.json](link-settings.json) in order on the final app target, after",
        "the static archive. Keep the module map beside its header. Do not mix the two arm64",
        "platforms. With Xcode selected, run these link checks in a scratch copy of this directory:", "",
        _code("sh", "\n".join([_c_sample(ios=True), *commands])), "",
        "`main` probes compatibility only. In your app call `scan_frame` (omit `main`) on a worker",
        "with immutable unsigned luminance through return, stride ≥ width and at least",
        "`(height - 1) * stride + width` bytes. The sample uses unlimited time and allocates",
        "all 32 large records on the heap. For streams reuse the scanner on its creating thread,",
        "then drain and free it there. Never restart a deadline or rescan to grow the buffer.",
        "Check status first. On success retain every committed record even on a partial stop;",
        "empty is not proof of absence. Count UTF-8 bytes, including NUL. Inspect family-specific",
        "text availability and exact binary fields separately; unavailable is not empty text.", "",
        "The package is unsigned and is not a runnable app. Sign the final application separately",
        "with the destination-appropriate identity/provisioning. No device or simulator runtime",
        "execution is implied by packaging or by a successful link. " + APPLE_HOLD, "",
        "Retain the [MIT license](LICENSE) and [third-party notices](notices/) with redistributed bytes.",
    ]), version=version)
    archive = f"{framework.name}.tar.gz"
    _write(directory, "\n".join([
        "# Barry for iOS", "",
        f"Produced on `{host}`. This static library ({contract.native_label()}) is not a Java runtime.",
        f"Use the [two-entry XCFramework]({framework.name}/README.md) directly, or start with {_link(archive)}:", "",
        _code("sh", f'scratch=$(mktemp -d)\ntar -tzf {archive}\ntar -xzf {archive} -C "$scratch"'), "",
        "It contains the device arm64 archive and a single universal simulator archive built from",
        f"the two original simulator slices (also delivered together as {_link('libbarry-simulator.a')}).", "",
        "| Original slice | Rust target | Floor |", "| --- | --- | --- |", *slice_rows, "",
        contract.FFI, "Use the framework guide for C/Swift integration, required system linkage and final app",
        "linking/signing. Neither compilation nor the unsigned static package proves runtime execution.",
        APPLE_HOLD, "",
        f"[Build receipt](build.json) · [MIT license]({framework.name}/LICENSE) · [Third-party notices]({framework.name}/notices/).",
    ]), version=version)


def _android_loading(*, runtime_jar: str | None = None, aar: str | None = None) -> str:
    guide = "The Java still-image route needs no CameraX, NDK, Prefab or camera permission.\n"
    if runtime_jar:
        guide += f"""
Choose **one** of routes A and B before constructing an owner. No fallback.
Keep this JAR as your only Barry dependency. Copy `META-INF/LICENSE` to
`app/src/main/assets/barry/LICENSE` and `META-INF/barry/notices/` to
`app/src/main/assets/barry/notices/`, preserving the tree. Expose both in
your app's accessible licenses and verify the delivered APK/splits. AGP reads
`META-INF/proguard/barry.pro`; apply it explicitly with other shrinkers.

### A. APK native packaging

From this variant directory, before building, point `app` at the application module:

```sh
set -e
app=/absolute/path/to/app
mkdir -p "$app/src/main/jniLibs/arm64-v8a" "$app/src/main/jniLibs/x86_64"
unzip -p {shlex.quote(runtime_jar)} META-INF/barry/native/android-arm64/libbarry.so > "$app/src/main/jniLibs/arm64-v8a/libbarry.so"
unzip -p {shlex.quote(runtime_jar)} META-INF/barry/native/android-x86_64/libbarry.so > "$app/src/main/jniLibs/x86_64/libbarry.so"
```
"""
    guide += """
For packaged loading (mandatory for the AAR), configure the app module (Groovy, AGP 9.5.1):

```groovy
android {
    defaultConfig { minSdk """ + contract.ANDROID_API + """; ndk { abiFilters 'arm64-v8a', 'x86_64' } }
    packaging { jniLibs { useLegacyPackaging = true; keepDebugSymbols += ['**/libbarry.so'] } }
}
androidComponents {
    onVariants(selector().all()) { variant ->
        variant.packaging.jniLibs.useLegacyPackagingFromBundle.set(true)
    }
}
""" + (f"dependencies {{ implementation files('/absolute/path/to/{aar}') }}\n" if aar else "") + """```

This must yield an extracted filesystem library (`android:extractNativeLibs="true"`). On a worker,
with caller-prepared luminance `gray`, dimensions and row `stride`, load the canonical library before
any owner is created. Handle `IOException` from canonicalization as a file/deployment error:

```java
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.Scanner;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import java.io.File;

NativeLibrary.loadPackaged(new File(context.getApplicationInfo().nativeLibraryDir,
    "libbarry.so").getCanonicalFile());
try (final Scanner scanner = new Scanner()) {
    final DecodingResult result = scanner.scanGray(gray, width, height, stride);
    for (final Barcode barcode : result.getBarcodes()) {
        android.util.Log.i("Barry", barcode.getSymbology() + ": " + barcode.getText().orElse("<unavailable>"));
    }
    android.util.Log.i("Barry", "Complete: " + result.isComplete() + "; stop: " + result.getStopReason());
}
```

Keep the selected ABI's library bytes intact: no stripping, rewrites or substitutions. The explicit
file must be canonical and not group/world writable. Size/hash and the native contract
(""" + contract.native_label(jni=True) + """) are verified before use; no search or fallback. Test final APK page
alignment and actual ART separately from ELF build checks. Consume committed records even on
a deadline; incomplete empty is inconclusive. Reuse the owner for a stream, then drain and close.

For live preview only, supply CameraX, for example
`implementation 'androidx.camera:camera-core:1.6.2'` plus matching camera2, lifecycle
and view artifacts for a preview. The optional library compile API is
`androidx.camera:camera-core:1.3.4`. `ScannerAndroid.findRegions` and
`RegionDecoderAndroid.decodeRegions` use full raw `ImageProxy` coordinates. Release each delivered
proxy in `finally` after synchronous use. Android framework and CameraX classes are not bundled.
Keep the shipped R8 rules: preserve JNI callback names as well as native method declarations."""
    if runtime_jar is not None:
        guide += """

### B. Private JAR extraction

Only where executable app-writable storage is permitted, keep the embedded JNI
resources instead of creating `jniLibs`. Android Gradle Plugin 9.5.1 drops
`.so` Java resources during merging. The Java SDK's `examples/android` private
route restores the two checked JAR entries in `MERGED_JAVA_RES` before packaging.
Do not use plain `implementation files(...)` alone: verify both classloader
resource paths and bytes in the finished APK. Before the first owner, **replace**
the `loadPackaged` call above with this code. Propagate `IOException` and
`android.system.ErrnoException`; never fall back to another location:

```java
final File directory = new File(context.getCodeCacheDir().getCanonicalFile(), "barry");
try {
    android.system.Os.mkdir(directory.getPath(), 0700);
} catch (final android.system.ErrnoException error) {
    if (error.errno != android.system.OsConstants.EEXIST) throw error;
}
if (!directory.equals(directory.getCanonicalFile())) {
    throw new java.io.IOException("Noncanonical Barry private directory");
}
final String path = directory.getPath();
final android.system.StructStat before = android.system.Os.lstat(path);
if (!android.system.OsConstants.S_ISDIR(before.st_mode) || before.st_uid != android.os.Process.myUid()) {
    throw new java.io.IOException("Not an app-owned directory");
}
android.system.Os.chmod(path, 0700);
final android.system.StructStat after = android.system.Os.lstat(path);
if (!android.system.OsConstants.S_ISDIR(after.st_mode) || after.st_uid != android.os.Process.myUid()
        || before.st_dev != after.st_dev || before.st_ino != after.st_ino || (after.st_mode & 07777) != 0700) {
    throw new java.io.IOException("Unsafe Barry private directory");
}
NativeLibrary.initialize(directory);
```

Now construct, use and close the scanner as above. Prefer packaged JNI for new apps.
Each defining loader extracts a fresh verified copy under a process-lifetime exclusive
lease. Later private loads reclaim only recognized abandoned partial and published
copies, not live, uncertain or legacy files. For legacy cleanup stop all app processes
first and use Android's app cache management; never sweep an active code cache."""
    return guide


def _aar(host: str, roles: dict[str, str]) -> str:
    aar, native = roles["android_aar"], roles["android_native_package"]
    return f"""# Barry Android AAR and Prefab

Packaged on `{host}`. Android API {contract.ANDROID_API}+, `arm64-v8a` and `x86_64`; the shipped ELF segments
support 16 KiB pages. {_link(aar)} contains Java 8 bytecode, Android adapter, two
`jni/<abi>/libbarry.so` libraries, matching C header and shared libraries in Prefab,
`consumer-rules.pro` and notices. The separate raw native products are under
{_link(native)}. Use the AAR or one Android-capable runtime JAR, not both. {contract.FFI}

{_android_loading(aar=aar)}

Inspect this AAR with `unzip -l {aar}`. For **native C/C++** (not Java still images),
enable `android.buildFeatures.prefab = true` and use:

```cmake
find_package(barry REQUIRED CONFIG)
target_link_libraries(your_target PRIVATE barry::barry)
```

The AAR's `classes.jar` is not a self-contained runtime JAR and cannot perform private JNI
extraction. Barry code and binaries are MIT-licensed; see `LICENSE` in the AAR.
Bundled components retain their own terms. Before building, copy the AAR grant and
notice tree to accessible app assets (replace `app` with the app module), for example
`unzip {aar} LICENSE 'notices/*' -d app/src/main/assets/barry/`.
In `notices/index.json`, resolve **both** `documents[].path` and `origins[].document`:
`META-INF/LICENSE` → `LICENSE`; replace the prefix `META-INF/barry/notices/` with
`notices/`, leaving the suffix untouched. These are AAR entries and paths relative
to APK `assets/barry/`. `original_path` identifies a source, not a packaged file.
Check every size and SHA-256, including the grant, against the verified product.
The Android SDK includes a runnable resolver and APK/split inspector in
`examples/android/check_android.py`. Packaging does not guarantee retention.
Keep native notices with any reused raw libraries. {UNSIGNED}
"""


def _pom(path: Path) -> tuple[str, str, str]:
    root = ET.parse(path).getroot()
    return root.findtext("{*}groupId"), root.findtext("{*}artifactId"), root.findtext("{*}version")


def _java(directory: Path, host: str, roles: dict[str, str]) -> str:
    from raw_protocol import PROTOCOL_VERSION

    sources, javadoc = roles["java_sources_jar"], roles["java_javadoc_jar"]
    common = (directory / sources).parent
    rows = []
    for role in JAVA_RUNTIME_ROLES:
        jar = directory / roles[role]
        group, artifact, version = _pom(jar.parent / "pom.xml")
        with ZipFile(jar) as bundle:
            entries = bundle.namelist()
            metadata = contract.java_properties(bundle)
        keys = metadata["platforms"].split(",")
        adapters = [suffix for suffix in ("AWT", "Android")
                    if all(f"de/firehead/barry/{owner}{suffix}.class" in entries
                           for owner in ("Scanner", "RegionDecoder"))]
        local_guide = (jar.parent / "README.md").relative_to(directory).as_posix()
        rows.append(f"| [{artifact}]({local_guide}) | {', '.join(f'`{key}`' for key in keys)} | {' and '.join(adapters)} |")
        attachment_flags = f"-Dsources=../{sources} -Djavadoc=../{javadoc}"
        command = f"mvn -o org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file -Dfile={jar.name} -DpomFile=pom.xml {attachment_flags}"
        android = ("\n\n## Android runtime setup\n\n" + _android_loading(runtime_jar=jar.name)) if "Android" in adapters else ""
        manual = []
        if "AWT" in adapters:
            manual.append("For a thin `app.jar` in this directory, replace `your.Main` with its entry point:")
            if any(key.startswith(("linux-", "macos-")) for key in keys):
                manual.append(f'- POSIX: `java -cp "app.jar:{jar.name}" your.Main`.')
            if any(key.startswith("windows-") for key in keys):
                manual.append(f'- Windows PowerShell: `java -cp "app.jar;{jar.name}" your.Main`.')
            manual.append("")
            manual.append(NATIVE_ACCESS)
        if "Android" in adapters:
            manual.append(f"For a local Android Gradle file use `implementation files('/absolute/path/to/{jar.name}')`.")
        manual_install = "\n".join(manual)
        _write(jar.parent, f"""# {artifact}

[{jar.name}]({jar.name}) is the Java 8 runtime for {', '.join(f'`{key}`' for key in keys)},
with {' and '.join(adapters)} adapter support. Use the [Java distribution guide](../README.md)
for compatibility floors, loader lifecycle and native access. This is an alternative to the other
variants, not an add-on. Build-from-source prerequisites include one JDK 17+.

Install the exact runtime plus [common sources and Javadoc](../common/README.md) into your local
Maven repository from this directory (Maven install plugin 3.1.3 must be available):

{_code('sh', command)}

Use the [consumer POM](pom.xml) or add the following Maven dependency:

```xml
<dependency>
  <groupId>{group}</groupId>
  <artifactId>{artifact}</artifactId>
  <version>{version}</version>
</dependency>
```

For Gradle after local Maven installation, add `mavenLocal()` to repositories and use
`implementation('{group}:{artifact}:{version}')`.
{manual_install}

Barry code and binaries are MIT-licensed; see `META-INF/LICENSE` in this JAR.
Bundled components retain their own terms under `META-INF/barry/notices/`. The
[common notice copy](../common/notices/README.md) is for inspection.
Preserve both grant and notices with redistributed bytes.
{APPLE_HOLD if any(key.startswith("macos-") for key in keys) else ""}
{android}
""", version=version)
    _write(common, f"""# Barry Java shared sources, API documentation and notices

- {_link(Path(sources).name)}: authored Java source attachments for IDEs and debugging, not a runtime.
- {_link(Path(javadoc).name)}: generated Java API reference. From here, extract it with
  `api=$(mktemp -d); unzip {Path(javadoc).name} -d "$api"`, then open `$api/index.html` in a browser.
- [Native notices](notices/README.md): the common runtime license/notice closure and original
  platform-path index. Each runtime carries its own self-contained copy of this closure.

Barry's Java code is MIT-licensed. Find the grant at `META-INF/LICENSE` in the sources
JAR and `resources/LICENSE` in the Javadoc JAR. Neither includes native dependency notices.
The reference covers every adapter; your variant may omit one. Choose exactly one runtime
from the [Java guide](../README.md). Building Java sources requires JDK 17+, targeting Java 8.
""", version=version)
    consumer = roles["java_consumer_jar"]
    sample_library = roles["java_consumer_library"]
    all_jar = Path(roles["java_jar"])
    all_pom = all_jar.parent / "pom.xml"
    group, artifact, version = _pom(directory / all_pom)
    return "\n".join([
        "# Barry Java runtime distributions", "",
        f"Packaged on `{host}`. Java 8 API/bytecode (JDK 17+ for build). {contract.native_label(jni=True)}.",
        "Process OS and architecture determine selection; a 64-bit CPU does not imply a matching JVM.", "",
        "## Desktop: install one local runtime", "",
        "Install **one** supplied runtime and its matching POM, not a second native JAR. From this directory:", "",
        _code("sh", "mvn -o org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file \\\n"
              f"  -Dfile={all_jar} -DpomFile={all_pom} \\\n"
              f"  -Dsources={sources} -Djavadoc={javadoc}"), "",
        f"Use the same local repository in your application and depend on `{group}:{artifact}:{version}`.",
        "Offline installation assumes the install plugin is already available. No Barry producer toolchain,",
        "model download or Central release is required. Maven installation does not set the runtime",
        "classpath. For a thin `app.jar` with entry point `your.Main` run:", "",
        _code("sh", f'java -cp "app.jar:{all_jar}" your.Main'), "",
        _code("powershell", f'java -cp "app.jar;{all_jar}" your.Main'), "",
        "Use `java -jar` only with an executable manifest that also resolves Barry, or a self-contained app.",
        NATIVE_ACCESS, "",
        "For an already oriented `BufferedImage image`, run off the UI thread:", "",
        _code("java", """import de.firehead.barry.ScannerAWT;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;

try (final ScannerAWT scanner = new ScannerAWT()) {
    final DecodingResult result = scanner.scan(image);
    for (final Barcode barcode : result.getBarcodes()) {
        System.out.println(barcode.getSymbology() + ": " + barcode.getText().orElse("<unavailable>"));
    }
    System.out.println("Complete: " + result.isComplete() + "; stop: " + result.getStopReason());
}"""), "",
        "Keep every returned record, even on a deadline. Completed empty means no read in this run;",
        "incomplete empty is inconclusive. Neither proves absence. `Optional.of(\"\")` is available empty text.",
        "For exact bytes use `ExactPayloadDetails`; never re-encode QR or concatenate DataBar packets.",
        "Reuse an owner across a stream; fix `IllegalArgumentException` input, retire a failed/closed owner",
        "on `IllegalStateException`, and fix deployment and restart after `UnsatisfiedLinkError`. Do not replay.", "",
        f"The {contract.MASK.bit_count()} family/detail pairings are:", "",
        "| Family | Java details |", "| --- | --- |",
        "| `CODE_39`, `CODE_93`, `CODE_128` | `LinearDetails` |",
        "| `EAN_UPC` | `EanUpcDetails` |", "| `ITF` | `ItfDetails` |",
        "| `GS1_DATABAR` | `DataBarDetails` |", "| `QR_CODE` | `QRDetails` |",
        "| `DATA_MATRIX` | `DataMatrixDetails` |", "| `PDF417` (including MicroPDF417) | `Pdf417Details` |",
        "| `AZTEC` | `AztecDetails` |", "| `MAXICODE` | `MaxiCodeDetails` |",
        "| `DOTCODE` | `DotCodeDetails` |", "| `HAN_XIN` | `HanXinDetails` |", "",
        "## Choose the runtime for the JVM process", "",
        "| Maven artifactId | Included native keys | Adapters |", "| --- | --- | --- |", *rows, "",
        "Select **one** variant per classpath or OSGi runtime; never mix variants as split-package",
        "bundles. The platform-specific guides give exact Maven, Gradle and manual install commands.",
        f"Minimum targets: {contract.desktop_floors()}; Android API {contract.ANDROID_API}",
        "with 16 KiB-aligned native libraries. Android-capable JARs require an explicit loading route.",
        "See [shared sources, API reference and notices](common/README.md).", "",
        f"## Run the raw process protocol {PROTOCOL_VERSION} consumer", "",
        "This process protocol is independent of JNI. Expect exit zero from the self-test.",
        f"Keep {_link(sample_library)} beside {_link(consumer)} as shown.",
        f"From here run `java -jar {consumer} --self-test`. This is a protocol control, not a GUI.", NATIVE_ACCESS, "",
        "## Loading and lifecycle", "",
        "Use a local writable and executable filesystem for the owner-private extraction directory",
        "(`-Djava.io.tmpdir=/absolute/private/tmp` if needed). The selected JNI resource is authenticated",
        "and loaded by absolute path. Unsupported process OS/architecture, incompatible distribution or",
        "absent selected resource fails with `UnsatisfiedLinkError` containing",
        "`Unsupported operating system or architecture for this Barry distribution`. There is no",
        "download, path-search or variant fallback. Hash/size, ABI and permissions errors remain integrity/load failures.", "",
        "## Local Maven installation", "",
        "Each variant has a consumer POM. Install the selected runtime with its POM and the",
        "common sources and Javadoc using the command in its variant guide.", "",
        "Barry code and binaries are MIT-licensed; see `META-INF/LICENSE` in each runtime JAR.",
        "Bundled components retain their own terms and notices under `META-INF/barry/notices/`.", "",
        "No publisher or signing material is included. Registry publication requires namespace rights",
        "and legal review. Only `barry-all`, `barry-macos` and copies of those runtimes here include macOS binaries.",
        APPLE_HOLD,
        UNSIGNED,
    ])


def _python(host: str, roles: dict[str, str], version: str) -> str:
    sdist = roles["python_sdist"]
    wheels = "\n".join(f"- `{role.removeprefix('python_wheel_')}`: {_link(name)}"
                       for role, name in roles.items() if role.startswith("python_wheel_"))
    return f"""# Barry Python

Packaged on `{host}`. Select the wheel for your 64-bit Python 3.12+ process:

{wheels}

Each wheel installs the ctypes API, CLI, matching native library ({contract.native_label()})
and notices; no separate native download, compiler, Qt or ML runtime is needed.
{_link(sdist)} is contributor source: ordinary pip/setuptools output lacks the native backend.
It is not a wheel fallback. For a working installation let pip select locally from this directory.
Use a fresh environment without a native library override:

```sh
venv=$(mktemp -d)
python3 -m venv "$venv"
"$venv/bin/python" -m pip install --no-index --find-links . --only-binary=:all: barry-scanner=={version}
"$venv/bin/barry-backend-info"
```

```powershell
py -3.12 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install --no-index --find-links . --only-binary=:all: barry-scanner=={version}
.\\.venv\\Scripts\\barry-backend-info.exe
```

Check the absolute path, platform key, ABI {contract.ABI}, options contract {contract.OPTIONS} and capability mask
{contract.MASK} (`{contract.MASK:#x}`) before opening the scanner. {contract.FFI} Select for the 64-bit **Python process**,
not just its machine. An explicit `path=` takes precedence over the environment; a bad explicit
choice fails instead of falling back. Fix mismatched products before submitting pixels.

```python
from barry import GrayFrame
from barry.native import NativeScanner

frame = GrayFrame.packed(bytes(16), width=4, height=4)
with NativeScanner() as scanner:
    result = scanner.scan_gray(*frame.gray_args)
    for barcode in result.barcodes:
        print(barcode.symbology, repr(barcode.text_or_none), barcode.payload_bytes_or_none)
    print(result.complete, result.stop_reason)
```

Keep committed records on a deadline. Empty is not proof of absence; unavailable text
differs from an available empty string. Reuse one owner on its thread, then close it.
Only the image CLI/adapter needs Pillow. Set `WHEELHOUSE` to a local directory with compatible Pillow wheels:

```sh
"$venv/bin/python" -m pip install --no-index --find-links . --find-links "$WHEELHOUSE" --only-binary=:all: 'barry-scanner[images]=={version}'
"$venv/bin/barry" /absolute/image.png
```

```powershell
.\\.venv\\Scripts\\python.exe -m pip install --no-index --find-links . --find-links "$env:WHEELHOUSE" --only-binary=:all: 'barry-scanner[images]=={version}'
.\\.venv\\Scripts\\barry.exe C:\\images\\example.png
```

Minimum targets: {contract.desktop_floors()}. Raw grayscale input
needs no Pillow. The `typecheck` extra is for checker tooling only; the wheel includes
inline types. Barry code and binaries are MIT-licensed. The wheel carries the grant at
`barry_scanner-{version}.dist-info/licenses/LICENSE`; bundled components retain their own terms.
Preserve the entire licenses directory. For macOS wheels: {APPLE_HOLD}
{UNSIGNED}
"""


def write_target(target: str, directory: Path, *, host: str, roles: Mapping[str, str | Path], version: str) -> None:
    """Write a canonical result and its subguides after assembly, before sealing."""
    paths = _role_paths(directory, roles)
    if target == "rust":
        text = _rust(host, paths)
    elif target == "java":
        text = _java(directory, host, paths)
    elif target == "android":
        text = _aar(host, paths)
    elif target == "python":
        text = _python(host, paths, version)
    else:
        raise ValueError(f"not a direct target guide: {target}")
    _write(directory, text, version=version)


def render_overview(proofs: Mapping[str, dict], *, links: Mapping[str, str] | None = None) -> str:
    """Describe only the proofs in this transaction, with no filesystem/producer dependency."""
    links = {} if links is None else links
    versions = {validate_version(selected.get("library_version"), f"{target} library_version")
                for target, selected in proofs.items()}
    if len(versions) != 1:
        raise ValueError("distribution overview requires one selected library_version")
    version = versions.pop()
    hosts = set()
    for selected in proofs.values():
        compiler = selected.get("toolchains", {}).get("rustc_verbose", "")
        hosts.update(line.removeprefix("host: ") for line in compiler.splitlines() if line.startswith("host: "))
    rows = []
    omitted = []
    for target, description in TARGETS.items():
        selected = proofs.get(target)
        if selected is None:
            omitted.append(target)
            continue
        if target == "native":
            description = "Selected native destinations: " + ", ".join(f"`{key}`" for key in selected["target_scope"])
        elif target == "rust":
            rust = selected["rust_build_info"]
            description += f" ({rust['scope']}): " + ", ".join(f"`{key}`" for key in rust["targets"])
        elif target == "wasm":
            description += "; both mode proofs select the same complete browser package" if "wasm-threads" in proofs else ""
        rows.append(f"| [{target}]({links.get(target, target + '/README.md')}) | {description} |")
    lines = [
        "# Barry build results", "",
        f"Library release: `{version}`.", "",
        "Choose the route for your application; consuming one product does not require building every target.",
        "Use a single desktop JAR/POM or the Android AAR, a Cargo path to the source or unpacked crate,",
        "the process-matching Python wheel, the complete versioned browser asset tree,",
        "or the Flutter `barry` path package.",
        "Open one owner, scan one frame, consume committed records even on a deadline, then drain and release",
        "the owner. Empty is not proof of absence; preserve optional text separately from exact bytes.", "",
        "Product links are relative to this index. Checkout installations and raw proof archives",
        "also contain `dist/publication.json`, which records the original artifact locations.",
        f"Supported producers: {PRODUCERS}. macOS x86_64 remains a supported target/consumer, not a producer.",
        "The individual guides identify the delivered files, process targets and installation steps.", "",
    ]
    if hosts:
        lines += ["Recorded Rust producer: " + ", ".join(f"`{host}`" for host in sorted(hosts)) + ".", ""]
    lines += [
        "| Result | Delivered by this selection |", "| --- | --- |", *rows,
    ]
    if omitted:
        lines += ["", "Not selected by this transaction: " + ", ".join(f"`{key}`" for key in omitted) + "."]
    if "native" in proofs and "ios" not in proofs["native"]["target_scope"]:
        lines += ["", "The iOS package was not selected."]
    lines += [
        "", "## License", "",
        "Barry source code and Barry binaries are licensed under the [MIT License](LICENSE).",
        "Bundled third-party components remain subject to their respective licenses and notices; "
        "see the notices supplied with each product.",
    ]
    lines += ["", UNSIGNED]
    native_keys = proofs["native"]["target_scope"] if "native" in proofs else ()
    has_apple = any(key.startswith("macos-") or key == "ios" for key in native_keys)
    if (has_apple or {"java", "flutter", "python"} & proofs.keys()
            or "rust" in proofs and any(key.startswith("macos-") for key in proofs["rust"]["rust_build_info"]["targets"])):
        lines.append(APPLE_HOLD)
    lines.append("")
    return "\n".join(lines)


def write_overview(directory: Path, proofs: Mapping[str, dict], *, links: Mapping[str, str] | None = None) -> None:
    """Write the byte-identical release/canonical overview before publication inventory."""
    _write(directory, render_overview(proofs, links=links))
