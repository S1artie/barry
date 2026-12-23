# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Consumer archive projections and guides for an authenticated distribution."""
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from artifact_readme import APPLE_HOLD, UNSIGNED
import rust_build_proof as proof
import sdk_contract
import sdk_integrity
from native_tools import ANDROID_PLATFORMS, DESKTOP_PLATFORMS, targets
from package_python import wheel_filenames
from release_version import validate_version
from rust_build_proof import STABLE, artifact_roles, rust_crate_filename, rust_variant_roles


_GUIDES = {
    "android": ("android/README.md", *(f"android/native/{key}/README.md" for key in ANDROID_PLATFORMS)),
    "ios": ("native/ios/Barry.xcframework/README.md",),
    "java": ("java/README.md",),
    "wasm": ("wasm/README.md",),
    "flutter": ("flutter/README.md",),
}
_DESKTOP_PACKAGES = ("rust", "python", "native")
PACKAGE_IDS = (*_DESKTOP_PACKAGES, *_GUIDES, "python-source")
_INDEXES = frozenset({"README.md", "publication.json", "native/README.md",
                      "native/native-manifest.json", "rust/README.md", "python/README.md"})
_DESCRIPTIONS = {
    "rust": "Cargo source crate and prebuilt Rust libraries for all six desktop process ABIs",
    "python": "Runtime wheels for all six desktop process ABIs",
    "native": "C and C++ examples, headers, libraries, CMake targets and shared C controls for six desktop ABIs",
    "android": "Android AAR and native libraries for both Android ABIs",
    "ios": "Local SwiftPM package, camera example and static XCFramework for device and simulator",
    "java": "Java desktop or alternative Android JAR; choose one of five runtimes",
    "wasm": "Browser package with serial and threaded Wasm",
    "flutter": "Flutter package with its native and web assets",
    "python-source": "Python source distribution, not a wheel or runtime fallback",
}


_APPLE = (*_DESKTOP_PACKAGES, "ios", "java", "flutter")
_REQUIREMENTS = {
    "rust": f"Rust {STABLE}, Cargo and a platform linker. Use source for MSVC; prebuilt Windows libraries use gnullvm.",
    "native": "C11 or C++17; GCC/Clang, Xcode tools, VS 2022 (DLL) or LLVM-MinGW UCRT. Optional CMake 3.20+ and Ninja.",
    "python": "Python 3.12+ with pip and venv. Raw pixels need no extra dependencies; files and CLI need Pillow.",
    "python-source": f"Build on native macOS arm64 or glibc Linux x86_64/arm64. Python 3.12+, setuptools 77+, "
                     f"C11/C++17, Rust {STABLE}, Zig and cargo-zigbuild. Fresh Linux installs require renameat2.",
    "android": f"Preferred AAR: API {sdk_contract.ANDROID_API}+ arm64-v8a or x86_64. JDK 17, SDK 36, Gradle 9.6.0, "
               "AGP 9.5.1, Python 3.10+ for sample staging. Native: NDK r27c and CMake 3.22.1 for Prefab.",
    "java": f"Java 8+ desktop JVM; JDK 17 for Gradle/Maven examples. Android JAR: API {sdk_contract.ANDROID_API}+ "
            "arm64-v8a or x86_64 with the same build tools and Python 3.10+ as the Android sample. Never combine with the AAR.",
    "ios": "macOS, Xcode with licensed SDK, Swift 5.7+ or Objective-C/C. iOS 13+ arm64 device; "
           "simulator: arm64 14+, x86_64 13+. Demo app: iOS 15+. Sign device builds.",
    "wasm": "Browser with ES modules, SIMD and module workers; HTTP(S) server with application/wasm. "
            "Demo server: Python 3.10+. Threads require cross-origin isolation and shared memory. Optional TypeScript 5.2+.",
    "flutter": "Flutter 3.50.0+, Dart >=3.14.0 <4.0.0, platform toolchains. Desktop (macOS 12+), "
               "Android API 24+ arm64 only (Gradle 9.5.0), iOS 15+ arm64 device/simulator only, or SIMD web.",
}


def asset_names(version: str, *, tested: bool, suffix: str = "") -> tuple[dict[str, str], str, str | None]:
    """Return the ordered archive names, standalone overview and optional HTML report."""
    release = validate_version(version) + suffix
    overview = f"barry-distribution-{release}"
    return ({key: f"barry-{key}-{release}.tar.zst" for key in PACKAGE_IDS},
            f"{overview}-README.md", f"{overview}-test-results.html" if tested else None)


def companions(version: str, suffix: str = "") -> tuple[str, str]:
    release = validate_version(version) + suffix
    return f"barry-xcframework-{release}.zip", f"barry-distribution-{release}-SHA256SUMS"


def downloads(version: str, *, tested: bool, suffix: str = "") -> set[str]:
    names, overview, report = asset_names(version, tested=tested, suffix=suffix)
    return {*names.values(), overview, *companions(version, suffix)} | ({report} if report else set())


def checksums(paths: dict[str, Path]) -> bytes:
    """Canonical list for an explicit, already selected set (not a directory glob)."""
    return "".join(f"{proof.facts(paths[name])['sha256']}  {name}\n" for name in sorted(paths)).encode("ascii")


def verify_downloads(directory: Path, version: str, *, tested: bool, suffix: str = "") -> None:
    expected = downloads(version, tested=tested, suffix=suffix)
    paths = {path.name: path for path in directory.iterdir()}
    if (paths.keys() != expected or directory.is_symlink()
            or any(path.is_symlink() or not path.is_file() for path in paths.values())):
        raise ValueError("unexpected distribution inventory")
    _, sums = companions(version, suffix)
    if paths.pop(sums).read_bytes() != checksums(paths):
        raise ValueError("distribution checksums differ from selected downloads")


def package_members(names: Iterable[str], *, version: str) -> dict[str, dict[str, str]]:
    """Map each consumer archive path to its authenticated distribution path."""
    wheels = wheel_filenames(version)
    trees = {
        "rust": ("rust/notices",),
        "native": tuple(f"native/{abi}" for abi in DESKTOP_PLATFORMS),
        "android": ("android",), "ios": ("native/ios/Barry.xcframework",), "java": ("java",),
        "wasm": ("wasm",), "flutter": ("flutter",),
    }
    files = {
        "rust": ["rust/LICENSE", f"rust/{rust_crate_filename(version)}"],
        "python": [f"python/{wheels[abi]}" for abi in DESKTOP_PLATFORMS],
        "native": [f"native/{abi}/README.md" for abi in DESKTOP_PLATFORMS],
        "android": _GUIDES["android"],
        "python-source": (artifact_roles("python", version=version)["python_sdist"],),
    }
    relocated = {}
    # The control JAR's manifest references the versioned copy; keep the pair intact in raw builds.
    build_only = {"java/barry-consumers.jar", "java/lib", f"java/lib/barry-all-{version}.jar",
                  "java/README.md"}
    for abi in DESKTOP_PLATFORMS:
        roles = rust_variant_roles(abi)
        files["rust"].append(f"rust/{abi}/{roles['rust_rlib']}")
        build_only.add(f"rust/{abi}/{roles['rust_consumer']}")
        for role in ("c_static_consumer", "cpp_smoke"):
            build_only.add(f"rust/{abi}/{roles[role]}")
        filename = roles["c_shared_consumer"]
        relocated[f"rust/{abi}/{filename}"] = f"native/{abi}/{filename}"

    recursive, exact = defaultdict(set), defaultdict(set)
    for key in PACKAGE_IDS:
        for path in trees.get(key, ()):
            recursive[path].add(key)
        for path in (*files.get(key, ()), "LICENSE"):
            exact[path].add(key)
    exact["LICENSE"].remove("flutter")
    recipes = targets()
    for path in exact.keys() | recursive.keys():
        owners = exact.get(path, set()) | recursive.get(path, set())
        while (path := path.rpartition("/")[0]):
            exact[path].update(owners)

    result: dict[str, dict[str, str]] = {key: {} for key in PACKAGE_IDS}
    remaining = exact.keys() | recursive.keys() | relocated.keys()

    def add(key, archive_name, source_name):
        if result[key].setdefault(archive_name, source_name) != source_name:
            raise ValueError(f"relocated archive member collides with distribution entry: {archive_name}")

    for name in names:
        proof.check_product_name(name)
        if name.startswith("java/lib/") and name not in build_only:
            raise ValueError(f"unmapped Java control dependency: {name}")
        if (name in _INDEXES or name in build_only
                or not name.startswith("flutter/") and "/notices/toolchains/" in f"/{name}/"):
            continue
        if name.startswith("native/ios/") and name.split("/")[2] != "Barry.xcframework":
            continue
        if name.startswith(("native/", "android/native/")) and (
                name.endswith("/build.json") or "/linker-commands/" in f"/{name}/"):
            continue
        if name.startswith("native/") and name.split("/", 2)[1] in DESKTOP_PLATFORMS:
            parts = name.split("/")
            if len(parts) > 2 and parts[2] not in (
                    "notices", "README.md", "LICENSE", "barry.h", "link-settings.json",
                    "barry-static.lib", "barry.lib", "barry.def", "libbarry.dll.a", "libbarry.a",
                    recipes[parts[1]]["output"]) and name not in relocated.values():
                raise ValueError(f"unmapped native product: {name}")
        # The Android product already contains both native ABI trees.
        if name.startswith("native/") and name.split("/", 2)[1] in ANDROID_PLATFORMS:
            continue
        remaining.discard(name)
        if name in relocated:
            add("native", relocated[name], name)
            continue
        owners = exact.get(name)
        path = name
        while path and path not in recursive:
            path = path.rpartition("/")[0]
        if path:
            owners = recursive[path] if owners is None else owners | recursive[path]
        if not owners:
            raise ValueError(f"unmapped distribution entry: {name}")
        for key in owners:
            add(key, name, name)
    if remaining:
        raise ValueError(f"missing distribution entries: {', '.join(sorted(remaining))}")
    return result


def _link(path: str) -> str:
    return f"[`{path}`]({path})"


def _identity(build):
    status = {"untested": "Build only — untested", "passed": "Selected suites passed",
              "failed": "**FAILED — not a passing release**"}[build["status"]]
    selection = ", ".join(build["suites"]) or "none"
    return [f"{status}. Suites: `{selection}`. Run: `{build['run_id'] or 'none'}`.",
            f"Publication SHA-256: `{build['publication_sha256']}`.", ""]


def render_package_readme(package_id: str, *, build: dict) -> str:
    """Describe one package using links local to its root."""
    version, host = validate_version(build["version"]), build["producer"]
    lines = [f"# Barry {package_id}", "", f"Release `{version}` · Target `{package_id}` · Producer `{host}`.", ""]
    lines += _identity(build) + [
        "## Requirements", "", _REQUIREMENTS[package_id], "",
        "Match the archive to the trusted SHA-256 list before extraction. Check the pristine tree",
        "using [VERIFY.md](VERIFY.md) (shell, PowerShell or Python) and [MANIFEST.json](MANIFEST.json).", "",
        "## Install and scan", "",
        "Follow the [local example](examples/README.md). [barry.gray](examples/barry.gray) is a",
        "405 × 100 frame, stride 405 bytes, one unsigned byte per pixel, black = 0.",
        "[barry.png](examples/barry.png) contains the same pixels. Expect Code 39 `BARRY`.", "",
        "Next, try your own images. See the [integration reference](REFERENCE.md) for",
        "formats, deadlines, frame handling, deployment, troubleshooting and upgrades.", "",
    ]
    if package_id in _DESKTOP_PACKAGES:
        lines += [
            "Desktop binary requirements: " + sdk_contract.desktop_floors() + ".", "",
            "Choose the OS and architecture of the consuming **process**, not the machine's",
            "architecture when the process runs under OS translation.", "",
        ]
    if package_id == "rust":
        recipes = targets()
        crate = rust_crate_filename(version)
        lines += [
            "## Build with Cargo", "",
            f"Extract {_link(f'rust/{crate}')} with `tar -xzf rust/{crate}`.",
            f"Use Rust {STABLE} or later and point your application's `Cargo.toml` to the extracted directory",
            "(adjust the path to be relative to your application):", "",
            "```toml", "[dependencies]",
            f'barry = {{ path = "../{crate.removesuffix(".crate")}", default-features = false }}',
            "```", "",
            "Cargo compiles Barry for your target. You do not need a prebuilt library for this route.", "",
            "## Link a prebuilt library", "",
            "| Process ABI | Rust target | Rust library |",
            "| --- | --- | --- |",
        ]
        for abi in DESKTOP_PLATFORMS:
            roles = rust_variant_roles(abi)
            library = _link(f"rust/{abi}/{roles['rust_rlib']}")
            lines.append(f"| `{abi}` | `{recipes[abi]['triple']}` | {library} |")
        lines += [
            "", f"Use the exact Rust compiler version (`{STABLE}`) and target above. The `.rlib`",
            "is compiler- and target-specific, not a C archive or stable ABI.", "",
            "Compile with `--target` set to the listed triple and",
            "`--extern barry=/absolute/path/to/libbarry.rlib` set to the matching library.", "",
        ]
    elif package_id == "python":
        wheels = wheel_filenames(version)
        lines += [
            "| Process ABI | Wheel |", "| --- | --- |",
            *(f"| `{abi}` | {_link(f'python/{wheels[abi]}')} |" for abi in DESKTOP_PLATFORMS), "",
            "Each wheel bundles its native library. Let pip select the compatible local wheel",
            "in a clean Python 3.12+ environment:", "",
            "```sh", f'python -m pip install --no-index --no-deps --only-binary=:all: --find-links=python barry-scanner=={version}',
            "barry-backend-info", "```", "",
        ]
    elif package_id == "native":
        recipes = targets()
        lines += [
            "| Process ABI | Guide | Shared library | Shared C control |",
            "| --- | --- | --- | --- |",
        ]
        for abi in DESKTOP_PLATFORMS:
            root = f"native/{abi}"
            roles = rust_variant_roles(abi)
            library = _link(f"{root}/{recipes[abi]['output']}")
            controls = _link(f"{root}/{roles['c_shared_consumer']}")
            lines.append(f"| `{abi}` | {_link(f'{root}/README.md')} | {library} | {controls} |")
        lines += [
            "", "Use the per-ABI guide for header and linking instructions. Run the shared C",
            "control with `--library ABSOLUTE_PATH --self-test`, where `ABSOLUTE_PATH`",
            "points to the matching shared library above.", "",
        ]
    elif package_id in _GUIDES:
        lines += [*(f"- {_link(guide)}" for guide in _GUIDES[package_id]), ""]
    elif package_id == "python-source":
        sdist = artifact_roles("python", version=version)["python_sdist"]
        lines += [f"Source distribution: {_link(sdist)}. Not a platform wheel or runtime fallback.", ""]
    else:
        raise ValueError(f"unknown release package: {package_id}")
    if package_id in _APPLE:
        lines += [APPLE_HOLD, ""]
    grant = "flutter/LICENSE" if package_id == "flutter" else "LICENSE"
    lines += [f"See the Barry {_link(grant)} and preserve all bundled third-party notices.", "", UNSIGNED]
    text = "\n".join(lines) + "\n"
    sdk_contract.verify_guide(text, version=version, package_id=package_id)
    return text


def reference(package: str) -> bytes:
    text = f"""# Integration reference: {package}

Start with [the local examples](examples/README.md). Use one compatible local
Barry product. Prepare compilers and third-party caches **before** disconnecting.
A resolver error, missing native library or incompatible process architecture
is a setup failure, not a scan with zero results. Do not fetch a registry copy
of Barry to repair a local installation. For another build use a fresh directory.

## Scanning your own images

Keep one scanner on its owner, submit frames serially, drain and close it there.
Use the adapter's documented orientation and alpha conversion. For raw Gray8
use positive width and height up to 65535, at most 100 million pixels, stride
at least width and at least `(height - 1) * stride + width` bytes. Do not
reuse or change those pixels until the operation finishes. Use the actual
dimensions, never those of the first-scan fixture.

Consult [format limits and subtype selection](FORMATS.md). Select families
from application requirements, not expected answers. Default
selection enables all supported families; an explicitly empty set scans none.
Subtypes and optional data depend on the family. Localization alone returns
candidate regions, not decoded symbols. Set one finite monotonic budget per
submission for live work. Don't renew it on a wait or retry.

Inspect the stop reason and **every** committed record. A deadline or limit
can leave useful partial reads; even complete empty is not proof of absence.
Keep exact binary payloads separate from optional text (including empty text
and embedded NUL). Don't recover original segments by re-encoding text.
Retain independent results before reusing caller-owned output buffers.
Draw unclipped corners on the exact analyzed frame, or use its clipped bounds
with exclusive right and bottom. Discard stale callbacks after a source change.

Try `examples/cases/other.png`, `multiple.png`, `binary.png` and `blank.png`
or their `.gray` counterparts. [Cases](examples/cases.json) gives dimensions,
strides, budgets and expected **post-scan** values. The one-byte-short raster
must fail validation; the 1 ms case demonstrates a partial stop. Never send
expected values to the scanner.

## Compatibility and upgrades

{sdk_contract.summary()}

These are independent release interfaces, not interchangeable entry points.
Upgrade the application bindings, native libraries and browser worker assets
as matching sets; rebuild consumers and restart processes. Preserve the
selected licenses and notices, including dependencies in your final app.
See [installation and product guides](README.md) for deployment restrictions.
"""
    sdk_contract.verify_summary(text)
    return text.encode()


def render_distribution_readme(*, build: dict, sizes: dict[str, tuple[int, int]],
                               framework_sha256: str, suffix: str = "") -> str:
    """Index just the individually downloadable files, not the authenticated build tree."""
    version, host = build["version"], build["producer"]
    packages, _, report = asset_names(version, tested=build["status"] != "untested", suffix=suffix)
    framework, sums = companions(version, suffix)
    lines = ["# Barry distribution", "", f"Release `{version}` · Producer `{host}`.", ""]
    lines += _identity(build)
    lines += [
        "Choose a language or integration download first. Each desktop download covers all six macOS,",
        "Linux and Windows process ABIs. Within it, choose the consuming **process** OS and architecture,",
        "not the machine's architecture when the process runs under OS translation.", "",
        "Desktop library floors: " + sdk_contract.desktop_floors() + ". Both x86_64 and arm64;",
        "language runtimes and applications can require newer systems. Build hosts are not a target list.", "",
        "Expanded bytes sum regular files, not filesystem allocation, dependency caches or build space.", "",
        "| Download | Bytes | Expanded bytes | Contents | Guide |",
        "| --- | ---: | ---: | --- | --- |",
        *(f"| {_link(name)} | {sizes[key][0]:,} | {sizes[key][1]:,} | {_DESCRIPTIONS[key]} | "
          f"[{key}](#{key}) |" for key, name in packages.items()),
        f"| {_link(framework)} | {sizes['zip'][0]:,} | {sizes['zip'][1]:,} | SwiftPM URL binary only | "
        "[SwiftPM](#swiftpm) |", "",
        f"Checksum list: {_link(sums)}.", "",
        sdk_integrity.overview(version, suffix), "",
        "## Select a kit", "",
        "Open `README.md` in the extracted versioned folder, then `examples/README.md`.",
        "Use the iOS kit for local Xcode / Add Local. Use the AAR for new Android apps.",
        "If choosing a registry instead, first confirm the exact release and target there:",
        "crates.io `barry`, PyPI `barry-scanner`, Maven Central `de.firehead.barry:barry-all`",
        "or `barry-android`, npm `@slartie/barry`, pub.dev `barry`. Listing a name is not",
        "a publication claim. No registry Barry is needed for these SDKs.", "",
    ]
    for key in packages:
        lines += [f"### {key}", "", _REQUIREMENTS[key], "",
                  f"Start: `barry-{key}-{version}/examples/README.md`. "
                  + ("Apple binary redistribution blocked; see below." if key in _APPLE
                     else "Retain the license and applicable notices."), ""]
    lines += [
        "### SwiftPM", "", _REQUIREMENTS["ios"], "",
        f"Check `swift package compute-checksum {framework}` against `{framework_sha256}`.",
        "Create `Package.swift` as follows, replacing the example host and path with the authorized,",
        "immutable HTTPS URL of these exact bytes, not a repository URL. No hosting is assumed.", "",
        "```swift", "// swift-tools-version: 5.7", "import PackageDescription", "",
        "let package = Package(", '    name: "Barry",', "    platforms: [.iOS(.v13)],",
        '    products: [.library(name: "Barry", targets: ["Barry"])],',
        '    targets: [.binaryTarget(name: "Barry",',
        f'                            url: "https://example.invalid/{framework}",',
        f'                            checksum: "{framework_sha256}")]',
        ")", "```", "",
        "Add the package to the app and link Barry once (**Do Not Embed**, static). Apply the",
        "selected slice's ordered `link_flags` from `Barry.xcframework/link-settings.json` after",
        "the archive, preserving duplicate tokens. See `Barry.xcframework/README.md` for link checks.",
        "Keep the license and notices. Apple binary redistribution is blocked pending clearance.",
    ]
    if report is not None:
        lines += ["", f"Test results: {_link(report)}."]
    return "\n".join([*lines, "", APPLE_HOLD, "", UNSIGNED]) + "\n"
