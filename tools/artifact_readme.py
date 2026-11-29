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


TARGETS = {
    "rust": "Desktop Rust libraries and protocol controls",
    "native": "Target-specific C/JNI libraries and unsigned Apple static package",
    "java": "Java runtime alternatives, API documentation and protocol consumer",
    "android": "Android AAR/Prefab and raw JNI packages",
    "wasm": "Browser ESM with serial and threaded Wasm",
    "flutter": "One Flutter path package with bundled native code assets and the serial/threaded web worker",
    "python": "Six desktop Python wheels with bundled native runtimes, plus a local source archive",
    "desktop": "Frozen Python/Qt desktop sample for the producer host",
    "java-gui": "Swing desktop sample with its sibling Java runtime",
}
JAVA_RUNTIME_ROLES = ("java_jar", "java_android_jar", "java_linux_jar", "java_macos_jar", "java_windows_jar")
PRODUCERS = "macOS arm64, Linux x86_64 and Linux arm64"
UNSIGNED = (
    "Receipts bind bytes and build inputs; they are not publisher signatures, runtime "
    "qualification, quality acceptance or permission to redistribute."
)
APPLE_HOLD = "Resolve the Apple declaration rights before distribution; build success is not a grant."
DESKTOP_HOLD = (
    "Redistribution requires exact corresponding source and build provenance for the shipped "
    "Qt/PySide/FFmpeg and other covered components, and preservation of applicable LGPL "
    "replacement/relinking and reverse-engineering rights. Notices alone do not clear these holds."
)
C_SAMPLE = """# Run in a scratch copy of the result, not the receipt-bound original.
cat > check-barry.c <<'EOF'
#include "barry.h"
int main(void) {
    const BarrySymbologySelection selection = barry_symbology_selection_default();
    return barry_abi_version() != 16 || barry_options_contract_version() != 6
        || barry_supported_symbologies() != 0xfee70 || sizeof(selection) != 40
        || selection.enabled != 0xfee70 || selection.qr_subtypes != 7 || selection.pdf417_subtypes != 3
        || selection.databar_subtypes != 127 || selection.databar_read_linked_component != 1;
}
EOF"""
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
        commands = _code("sh", C_SAMPLE + f"\n{arch}-w64-mingw32-clang -I. check-barry.c ./{static} {ordered} -o check-static.exe")
        imports = f" Use {_link('libbarry.dll.a')} with GNU-compatible drivers when using that import format." if gnu_import else ""
        loading = (
            f"For DLL linking use {_link('barry.lib')} (the C-only COFF import library) with the matching "
            "Windows target, e.g. `clang-cl check-barry.c barry.lib /Fe:check-shared.exe` in the matching "
            f"MSVC/Windows SDK environment. Put `{shared}` beside the executable. {_link(static)} contains "
            "the static implementation; it is not interchangeable with the import library." + imports
        )
    elif target.startswith("android-"):
        driver = f"{triple}{abi_minimum}-clang"
        commands = _code("sh", C_SAMPLE + f"\n# Select your NDK's {driver} on PATH.\n"
                         f"{driver} -I. check-barry.c ./{static} {ordered} -o check-static\n"
                         f"{driver} -I. check-barry.c ./{shared} -o check-shared")
        loading = (f"Run only on the matching Android architecture. Put `{shared}` in the app's "
                   "matching JNI ABI directory; ordinary desktop library search rules do not apply. "
                   "Use the Android AAR guide for Prefab and packaged JNI loading.")
    else:
        compiler, rpath = "cc", "$ORIGIN"
        if target.startswith("macos-"):
            compiler += " -arch " + target.removeprefix("macos-")
            rpath = "@loader_path"
        commands = _code("sh", C_SAMPLE + f"\n{compiler} -std=c11 -I. check-barry.c ./{static} {ordered} -o check-static\n"
                         f"{compiler} -std=c11 -I. check-barry.c ./{shared} '-Wl,-rpath,{rpath}' -o check-shared\n"
                         "./check-static && ./check-shared")
        loading = (f"Keep `{shared}` beside the example executable or configure your application's loader "
                   f"search path. The example embeds `{rpath}` with the literal spelling shown. "
                   "For C++, include the same header and link the same library from a C++ driver.")
    return (
        f"Include {_link(header)}. Choose {_link(static)} for static linking or {_link(shared)} for "
        "shared loading; do not combine them. The archive must precede its compiler-reported system "
        "link arguments, in order. See [link-settings.json](link-settings.json) for the exact record. "
        "Use a matching target toolchain/sysroot, not the compiler for an unrelated host.\n\n"
        f"{commands}\n\n{loading}"
    )


def _rust(host: str, roles: dict[str, str]) -> str:
    from native_tools import DESKTOP_PLATFORMS, targets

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
    return f"""# Barry desktop Rust libraries and controls

Producer: `{host}`. {scope} Select the row for the **consuming process**,
including when it runs under OS translation. The executables do not require a
Rust toolchain. Run the matching `barry-consumer` (`.exe` on Windows)
with `--self-test` to check raw protocol 10 and the supported formats.

| Process ABI / C SDK | Rust triple | Minimum | Standalone Rust library | Runtime controls |
| --- | --- | --- | --- | --- |
{table}

For your own Rust application, prefer Cargo using the source crate or an unpacked
`.crate`, with `default-features = false`. For direct linking, use the exact
recorded `rustc`, the row's `--target TRIPLE` and
`--extern barry=/absolute/path/to/libbarry.rlib`. The rlib is compiler/target
specific; it is not a C archive or a stable ABI.

C ABI 15 / options contract 6 libraries, headers, and static linker settings
are in the matching [native group](../native/README.md), not copied here.
The C static and C++ controls link Barry statically. The C shared control requires
`--library ABSOLUTE_PATH` before its normal options: use the matching native
manifest's `.dylib`, `.so` or `barry.dll` from this generation. No loader path
search is used to locate Barry. In a staged proof tree, use the sibling native
product in the same release rather than the installed links shown here.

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
for every machine. C ABI 15, JNI 11 and options contract 6 are included; C clients do not need a JVM.
Use the Java runtime JARs or Android AAR instead of replacing their authenticated JNI payloads.

{guide}

[Build receipt](build.json) · [MIT license](LICENSE) · [Third-party notices](notices/).
The receipt records compiler/link/binary inspection. It records no runtime execution for this
product; check separate evidence for an actual matching consumer run. {UNSIGNED}
""", version=version)


def write_native(directory: Path, *, host: str, definitions: Mapping[str, dict], version: str) -> None:
    """List only the finished native platforms immediately before writing the manifest."""
    rows = []
    for key, recipe in definitions.items():
        if not key.startswith("ios-") and (directory / key / "README.md").is_file():
            rows.append(f"| [{key}]({key}/README.md) | `{recipe['triple']}` | {_floor(key, recipe['minimum'])} |")
    if (directory / "ios/README.md").is_file():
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
        smoke = _code("sh", C_SAMPLE + "\n" + command)
        slice_rows.append(f"| [{key}](slices/{key}/README.md) | `{slice_settings['triple']}` | iOS {minimum} |")
        _write(slice_dir, f"""# Barry original static slice — {key}

Produced on `{host}`. Target `{slice_settings['triple']}`, deployment floor iOS {minimum}.
Use an authorized Xcode/SDK for final linkage; this is the static C ABI 15 / options 6 library,
not a JNI runtime or a separately launchable program. Link {_link(archive.name)} after
compiling with [barry.h](barry.h), then keep the recorded system-link settings in order.

{smoke}

This checks linkage only. Run through a signed/configured app in the matching device or
simulator environment to prove runtime behavior. {APPLE_HOLD}

[Link settings](link-settings.json) · [MIT license](LICENSE) · [Third-party notices](notices/)
· [iOS product and receipt](../../README.md).
""", version=version)
    framework_rows = []
    for entry in entries:
        identifier = entry["LibraryIdentifier"]
        archive_path = f"{identifier}/{entry['LibraryPath']}"
        header_dir = f"{identifier}/{entry['HeadersPath']}"
        platform = "simulator" if entry.get("SupportedPlatformVariant") == "simulator" else "device"
        framework_rows.append(
            f"| {platform} ({', '.join(entry['SupportedArchitectures'])}) | {_link(archive_path)} | "
            f"{_link(header_dir + '/barry.h')}, {_link(header_dir + '/module.modulemap')} |"
        )
    simulator = next(entry for entry in entries if entry.get("SupportedPlatformVariant") == "simulator")
    example = "ios-simulator-arm64"
    simulator_path = simulator["LibraryIdentifier"] + "/" + simulator["LibraryPath"]
    simulator_headers = simulator["LibraryIdentifier"] + "/" + simulator["HeadersPath"]
    command = _apple_command(simulator_path, simulator_headers, example, slices[example], link_flags[example])
    _write(framework, "\n".join([
        "# Barry static XCFramework", "",
        f"Produced on `{host}`. [Info.plist](Info.plist) declares these two entries:", "",
        "| Platform | Archive | C header and Swift module |", "| --- | --- | --- |", *framework_rows, "",
        "Add this XCFramework to the Xcode target's link frameworks as **Do Not Embed** (static).",
        "In Swift use `import Barry`; in C include `barry.h`. Use an authorized Xcode and matching SDK.",
        "Set the consumer's deployment target to at least its slice floor:",
        *(f"- `{key}`: iOS {minimum}" for key, minimum in sorted(slices.items())), "",
        "Apply the ordered system libraries/frameworks from [link-settings.json](link-settings.json)",
        "to the final application link; keep the order recorded for the active slice. Example C",
        "link-only check for the arm64 simulator from this directory:", "",
        _code("sh", C_SAMPLE + "\n" + command), "",
        "The package is unsigned and is not a runnable app. Sign the final application separately",
        "with the destination-appropriate identity/provisioning. No device or simulator runtime",
        "execution is implied by packaging or by a successful link. " + APPLE_HOLD, "",
        "[MIT license](LICENSE) · [Third-party notices](notices/).",
    ]), version=version)
    archive = f"{framework.name}.tar.gz"
    _write(directory, "\n".join([
        "# Barry for iOS", "",
        f"Produced on `{host}`. The C-only ABI 15 / options 6 product is not a Java runtime.",
        f"Use the [two-entry XCFramework]({framework.name}/README.md) directly, or start with {_link(archive)}:", "",
        _code("sh", f'scratch=$(mktemp -d)\ntar -tzf {archive}\ntar -xzf {archive} -C "$scratch"'), "",
        "It contains the device arm64 archive and a single universal simulator archive built from",
        f"the two original simulator slices (also delivered together as {_link('libbarry-simulator.a')}).", "",
        "| Original slice | Rust target | Floor |", "| --- | --- | --- |", *slice_rows, "",
        "Use the framework guide for C/Swift integration, required system linkage and final app",
        "linking/signing. Neither compilation nor the unsigned static package proves runtime execution.",
        APPLE_HOLD, "",
        f"[Build receipt](build.json) · [MIT license]({framework.name}/LICENSE) · [Third-party notices]({framework.name}/notices/).",
    ]), version=version)


def _android_loading(*, runtime_jar: str | None = None, aar: str | None = None) -> str:
    guide = """The Java still-image route needs no CameraX, NDK, Prefab or camera permission.
Choose the loading route before constructing an owner. For an extracted APK native library
(required for the AAR), configure the app module:

```groovy
android {
    defaultConfig { minSdk 24; ndk { abiFilters 'arm64-v8a', 'x86_64' } }
    packaging { jniLibs { useLegacyPackaging = true; keepDebugSymbols += ['**/libbarry.so'] } }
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
file must be canonical and not group/world writable. Size/hash, ABI 15, JNI 11, options contract 6
and the twelve-family mask are verified before use; no search or fallback. Test final APK page
alignment and actual ART separately from ELF build checks. Consume committed records even on
a deadline; incomplete empty is inconclusive. Reuse the owner for a stream, then drain and close.

For live preview only, supply CameraX. The independent analyzer recipe uses 1.6.2; the optional
library compile API is `androidx.camera:camera-core:1.3.4`. `ScannerAndroid.findRegions` and
`RegionDecoderAndroid.decodeRegions` use full raw `ImageProxy` coordinates. Release each delivered
proxy in `finally` after synchronous use. Android framework and CameraX classes are not bundled.
Keep the shipped R8 rules: preserve JNI callback names as well as native method declarations."""
    if runtime_jar is not None:
        guide += """

Alternatively keep the embedded Android JNI resources and supply existing, canonical, executable,
owner-private app storage (mode 0700; no shared/external path):

```java
final File directory = new File(context.getCodeCacheDir(), "barry");
if (!directory.isDirectory() && !directory.mkdir()) {
    throw new java.io.IOException("Cannot create Barry private directory");
}
NativeLibrary.initialize(directory.getCanonicalFile());
```

For APK JNI packaging from this runtime JAR, extract both resources into the conventional
Android app directories. From the variant directory, set `app` to your Gradle application module:

```sh
app=/absolute/path/to/app
mkdir -p "$app/src/main/jniLibs/arm64-v8a" "$app/src/main/jniLibs/x86_64"
unzip -p RUNTIME_JAR META-INF/barry/native/android-arm64/libbarry.so > "$app/src/main/jniLibs/arm64-v8a/libbarry.so"
unzip -p RUNTIME_JAR META-INF/barry/native/android-x86_64/libbarry.so > "$app/src/main/jniLibs/x86_64/libbarry.so"
```

Do not use private extraction when platform policy forbids executable app-writable storage. Prefer
AAR/Prefab for new Android applications. The JAR's R8 rules are `META-INF/proguard/barry.pro`.""".replace(
            "RUNTIME_JAR", shlex.quote(runtime_jar))
    return guide


def _aar(host: str, roles: dict[str, str]) -> str:
    aar, native = roles["android_aar"], roles["android_native_package"]
    return f"""# Barry Android AAR and Prefab

Packaged on `{host}`. Android API 24+, `arm64-v8a` and `x86_64`; the shipped ELF segments
support 16 KiB pages. {_link(aar)} contains Java 8 bytecode, Android adapter, two
`jni/<abi>/libbarry.so` libraries, C ABI 15 / options 6 header and shared libraries in Prefab,
`consumer-rules.pro` and notices. The separate raw native products and receipts are under
{_link(native)}. Use the AAR or one Android-capable runtime JAR, not both.

{_android_loading(aar=aar)}

Inspect this AAR with `unzip -l {aar}`. For **native C/C++** (not Java still images),
enable `android.buildFeatures.prefab = true` and use:

```cmake
find_package(barry REQUIRED CONFIG)
target_link_libraries(your_target PRIVATE barry::barry)
```

The AAR's `classes.jar` is not a self-contained runtime JAR and cannot perform private JNI
extraction. Barry code and binaries are MIT-licensed; see `LICENSE` in the AAR.
Bundled components retain their own terms; keep `notices/README.md`, its notices and the
native receipt notices with redistributed bytes. {UNSIGNED}
"""


def _pom(path: Path) -> tuple[str, str, str]:
    root = ET.parse(path).getroot()
    return root.findtext("{*}groupId"), root.findtext("{*}artifactId"), root.findtext("{*}version")


def _java(directory: Path, host: str, roles: dict[str, str]) -> str:
    sources, javadoc = roles["java_sources_jar"], roles["java_javadoc_jar"]
    common = (directory / sources).parent
    rows = []
    for role in JAVA_RUNTIME_ROLES:
        jar = directory / roles[role]
        group, artifact, version = _pom(jar.parent / "pom.xml")
        with ZipFile(jar) as bundle:
            entries = bundle.namelist()
            metadata = bundle.read("META-INF/barry/native.properties").decode("ascii")
        keys = next(line.removeprefix("platforms=").split(",") for line in metadata.splitlines()
                    if line.startswith("platforms="))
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
            manual.append(f"For a manual desktop classpath use `java -cp '{jar.name}:/path/to/app.jar' your.Main` (`;` on Windows).")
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
{android}
""")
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
""")
    consumer = roles["java_consumer_jar"]
    sample_library = roles["java_consumer_library"]
    all_jar = Path(roles["java_jar"])
    all_pom = all_jar.parent / "pom.xml"
    group, artifact, version = _pom(directory / all_pom)
    return "\n".join([
        "# Barry Java runtime distributions", "",
        f"Packaged on `{host}`. Java 8 API/bytecode (JDK 17+ for build), JNI 11, C ABI 15 and options 6.",
        "Process OS and architecture determine selection; a 64-bit CPU does not imply a matching JVM.", "",
        "## Desktop: install one local runtime", "",
        "Install **one** supplied runtime and its matching POM, not a second native JAR. From this directory:", "",
        _code("sh", "mvn -o org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file \\\n"
              f"  -Dfile={all_jar} -DpomFile={all_pom} \\\n"
              f"  -Dsources={sources} -Djavadoc={javadoc}"), "",
        f"Use the same local repository in your application and depend on `{group}:{artifact}:{version}`.",
        "Offline installation assumes the install plugin is already available. No Barry producer toolchain,",
        "model download or Central release is required. Java 8: `java -jar your-app.jar`; JDK 24+ classpath:",
        "`java --enable-native-access=ALL-UNNAMED -jar your-app.jar`. JDK 17+ is the producer requirement.", "",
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
        "The thirteen family/detail pairings are:", "",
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
        "Minimum targets: glibc 2.17 on Linux (not musl); macOS 11; Windows 10 with UCRT; Android API 24",
        "with 16 KiB-aligned native libraries. Android-capable JARs require an explicit loading route.",
        "See [shared sources, API reference and notices](common/README.md).", "",
        "## Run the raw protocol 11 consumer", "",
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
        "and legal review. " + APPLE_HOLD + " " + DESKTOP_HOLD,
        UNSIGNED,
    ])


def _python(host: str, roles: dict[str, str]) -> str:
    sdist = roles["python_sdist"]
    wheels = "\n".join(f"- `{role.removeprefix('python_wheel_')}`: {_link(name)}"
                       for role, name in roles.items() if role.startswith("python_wheel_"))
    return f"""# Barry Python

Packaged on `{host}`. Select the wheel for your 64-bit Python 3.12+ process:

{wheels}

Each wheel installs the ctypes API, CLI, matching C ABI 15/options 6 library
and notices; no separate native download, compiler, Qt or ML runtime is needed.
{_link(sdist)} is the audited source archive for development, not an installable
native fallback on PyPI.

Set `WHEEL` to the matching wheel path:

```sh
venv=$(mktemp -d)
python3 -m venv "$venv"
"$venv/bin/python" -m pip install --no-index --no-deps "$WHEEL"
"$venv/bin/barry-backend-info"
```

Check the absolute path, platform key, ABI 16, options contract 6 and capability mask 1044080
(`0xfee70`) before opening the scanner. Select the library for the 64-bit **Python process**,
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
Only the image CLI/adapter needs Pillow. With a local Pillow wheelhouse:

```sh
"$venv/bin/python" -m pip install --no-index --find-links "$WHEELHOUSE" "$WHEEL[images]"
"$venv/bin/barry" /absolute/image.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
```

macOS wheels target 11+, and Windows wheels need Windows 10+ with the Universal
CRT. Linux wheels require glibc 2.17 or newer, not musl. Raw grayscale input
needs no Pillow. The `typecheck` extra is for checker tooling only; the wheel includes
inline types. Barry code and binaries are MIT-licensed. The wheel carries the grant at
`barry_scanner-<version>.dist-info/licenses/LICENSE`; bundled components retain their own terms.
Preserve the entire licenses directory.
{APPLE_HOLD}
{UNSIGNED}
"""


def _desktop(directory: Path, host: str, roles: dict[str, str]) -> str:
    bundle, binary = roles["desktop_bundle"], roles["desktop_binary"]
    macos = bundle.endswith(".app")
    resources = f"{bundle}/Contents/Resources" if macos else f"{bundle}/_internal"
    notice_path = f"{resources}/notices"
    native_dir = directory / bundle / ("Contents/Frameworks/native" if macos else "_internal/native")
    native = sorted(path.relative_to(directory).as_posix() for path in native_dir.glob("*/*") if path.suffix in (".dylib", ".so"))
    native_text = ", ".join(_link(name) for name in native)
    versions = _json(directory / "dependency-notices.json")
    python_version = versions["upstream_notices"]["installed_versions"]["python"]
    wheels = ", ".join(f"`{name} {fact['version']}`" for name, fact in sorted(versions["wheels"].items()))
    if macos:
        delivery = (f"Use `open ./{bundle}` or the direct executable below. The outer app is ad-hoc signed; "
                    "it is not Developer ID signed or notarized. Match the native producer architecture. "
                    "The embedded core targets macOS 11+, but the frozen runtime and Qt also set their own minimums.")
    else:
        archive = roles["desktop_archive"]
        delivery = (f"Start with {_link(bundle)} or unpack {_link(archive)} into a fresh directory "
                    f"using `scratch=$(mktemp -d); tar -xzpf {archive} -C \"$scratch\"; cd \"$scratch\"`. "
                    "Keep the entire onedir tree. Match the producer architecture and a compatible glibc host; "
                    "the frozen Python/Qt closure does not inherit the core's glibc 2.17 minimum. You need "
                    "a graphical session with Qt's X11/XCB and desktop OpenGL system libraries.")
    return f"""# Barry frozen Python/Qt desktop sample

Produced on `{host}`. {delivery}

```sh
./{binary} /absolute/image.png
```

The app carries Python {python_version}, Qt and its associated wheel dependencies ({wheels}),
image codecs and the matching native scanner {native_text}. Keep the whole bundle with its
libraries and plugins. It requires no system Python or JNI.
Opening an image is not inference: click Detect or Find Regions. A display is required.
Permit camera access in OS privacy settings only when using live capture.

Barry's sample code and scanner binary are MIT-licensed; see
[Barry's MIT license]({notice_path}/LICENSE-Barry-MIT). Retain the separate
[dependency and source notices]({notice_path}/) and native receipt in the bundle.
See [exact runtime component custody](dependency-notices.json),
[Qt/FFmpeg audit](qt-module-audit.json), and the bundled
[source and replacement guide]({notice_path}/GUI-SOURCE-AND-REPLACEMENT.md).
{DESKTOP_HOLD} {UNSIGNED}
"""


def _java_gui(host: str, roles: dict[str, str]) -> str:
    gui, library = roles["java_gui_jar"], roles["java_gui_library"]
    return f"""# Barry Swing sample

Packaged on `{host}`. Keep {_link(gui)} with {_link(library)} in its sibling `lib/`
directory; the executable JAR manifest selects that exact runtime. Java 8+ with Swing/AWT,
a supported desktop JNI process (macOS 11+, Linux/glibc 2.17+, Windows 10/UCRT, matching
64-bit architecture) and a graphical display are required. Use an executable local `java.io.tmpdir`.

```sh
java -jar {gui} /absolute/image.png
java -cp '{gui}:{library}' de.firehead.barry.gui.BarryGui /absolute/image.png
```

Use `;` for the Windows classpath. {NATIVE_ACCESS} Do not add another Barry runtime JAR.
Open an image, then select Detect or Find Regions. This is an interactive integration sample;
it is not the line-protocol consumer in the Java distribution. The Barry sample and
runtime are MIT-licensed; see `META-INF/LICENSE` in the sibling runtime JAR.
Bundled components retain their terms and notices under `META-INF/barry/notices/`. {UNSIGNED}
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
        text = _python(host, paths)
    elif target == "desktop":
        text = _desktop(directory, host, paths)
    elif target == "java-gui":
        text = _java_gui(host, paths)
    else:
        raise ValueError(f"not a direct target guide: {target}")
    _write(directory, text, version=version if target == "rust" else None)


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
    if has_apple or "flutter" in proofs or "rust" in proofs and any(host.endswith("-apple-darwin") for host in hosts):
        lines.append(APPLE_HOLD)
    if "desktop" in proofs:
        lines.append(DESKTOP_HOLD)
    lines.append("")
    return "\n".join(lines)


def write_overview(directory: Path, proofs: Mapping[str, dict], *, links: Mapping[str, str] | None = None) -> None:
    """Write the byte-identical release/canonical overview before publication inventory."""
    _write(directory, render_overview(proofs, links=links))
