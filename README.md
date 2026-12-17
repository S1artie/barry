# Barry Barcode Scanner Library

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/barry-logo-full-dark.svg">
    <img src="assets/barry-logo-full.svg" alt="Barry logo" height="50" align="left">
  </picture>
  <a href="https://crates.io/crates/barry"><img src="https://img.shields.io/crates/v/barry?logo=rust" alt="Crates.io Version" height="20"></a><br>
  <a href="https://github.com/S1artie/barry/actions/workflows/docker-build.yml"><img src="https://github.com/S1artie/barry/actions/workflows/docker-build.yml/badge.svg" alt="Docker full build" height="20"></a><br clear="left">
</p>

[![Launch in your Browser](assets/web-app.svg)](https://s1artie.github.io/barry/)
[![Download on the App Store](https://raw.githubusercontent.com/S1artie/barry/32f8fd742a890c3eb9f1e8a78c192de045e929d9/assets/app-store.svg)](https://hither.link/6838954553)
[![Get it on Google Play](https://raw.githubusercontent.com/S1artie/barry/32f8fd742a890c3eb9f1e8a78c192de045e929d9/assets/google-play.svg)](https://play.google.com/store/apps/details?id=de.firehead.barry.scanner)

A barcode scanner/decoder library implemented from scratch in **Rust**, exposed through **Rust**, **C**, **Python**,**Java**, **Flutter** and **WebAssembly**.

## Features

Barry implements *production-quality* camera image based barcode decoding tech in the open-source space!

- Decoding of a large number of supported symbologies (see formats section below) from camera images
- Multiple barcodes (same or different symbology) per image supported
- Decoding works with blurry, distorted, rotated, grainy, tilted images (within certain bounds, of course)
- Fast decoder engine (sub-100ms on most hardware), especially when limiting the symbologies to look out for
- Detailed results - not just the barcode string, but any metadata imaginable is returned

## Use Barry in an application

Start with the [independent examples](examples/README.md). Choose **one** runtime
and take its inputs from a matching local delivery; you do not need a full
`all` build, a contributor checkout or a public package registry to use a built
product. When a dependency needs a pin, use the version in the product's own
metadata or the `library_version` in a checkout or raw archive's `dist/publication.json`.

| Runtime | Repository | What your application needs | First scan and lifetime |
| --- | --- | --- | --- |
| [Java desktop](docs/java-library.md) | [Maven Central](https://central.sonatype.com/artifact/de.firehead.barry/barry-all) | One desktop-capable runtime JAR and its matching POM, installed in your local Maven repository; sources and Javadoc are shared. | Open `ScannerAWT` in try-with-resources and call `scan(image)` on a `BufferedImage`. See the [file CLI](examples/java/README.md). |
| [Android](examples/android/README.md) | [Maven Central](https://central.sonatype.com/artifact/de.firehead.barry/barry-android) | The selected local `barry-<version>.aar`, not a second runtime JAR. Load the packaged JNI library before opening `de.firehead.barry.Scanner`. | Use `scanGray` for a still image. For a stream, the separate [CameraX analyzer](examples/android/camerax/) reuses one `ScannerAndroid`, releases each delivered proxy and closes the owner after draining. |
| [Rust](src/rust/README.md) | [crates.io](https://crates.io/crates/barry) | A Cargo path dependency on the library source (`src/rust`) or the unpacked `.crate`; a prebuilt `.rlib` is not a portable dependency. | Use `Scanner::try_new()`, borrow a checked `GrayFrame` for `scan_frame`, and drop the owner when finished. See the [file and worker examples](examples/rust/README.md). |
| [Python](docs/python-desktop.md) | [PyPI](https://pypi.org/project/barry-scanner/) | The `barry-scanner` wheel for the Python process OS/architecture. Import `barry`; `barry-backend-info` checks the bundled native scanner. No Qt or image codec is required for grayscale bytes. | Use `with NativeScanner() as scanner:` and `scanner.scan_gray(*frame.gray_args)` for a `barry.GrayFrame`. See the [Python examples](examples/python/README.md). |
| [Browser](docs/browser-library.md) | [npm](https://www.npmjs.com/package/@slartie/barry) | Deploy the **whole** versioned ESM/worker/Wasm package at one asset URL, not just the imported entry point. | `await createWorkerScanner({execution: 'serial'})`, `await scanner.scanGray(data, width, height, stride)`, then `await scanner.close()`. See the [picker](examples/browser/README.md) and [production deployment](examples/browser/production/). |
| [Flutter](src/flutter/README.md) | [pub.dev](https://pub.dev/packages/barry) | Build `--target flutter`, then add `dist/flutter/` as a path dependency. One package contains native code assets and both browser worker modes. | Open `BarryScanner`, call `scanGray` with a pitched `GrayFrame`, and await `close()`. |

Flutter app samples: [mobile rear-camera scanner](apps/barry-flutter-mobile/README.md)
and [desktop/browser image and camera workbench](apps/barry-flutter-gui/README.md).
The [opt-in consumer build](docs/flutter-apps.md) uses an existing assembled
Barry package; `tools/build.py --target flutter` builds the library only.

Open the owner once and submit one frame per call. **Read the committed records
before checking completion and the stop reason.** A deadline with a record is a
read you can keep. A completed empty result means the requested work finished
without a read; an incomplete empty result means it stopped before finishing.
Neither proves that the image contains no barcode. Preserve counted payload
bytes separately from optional text: unavailable text is not an empty string,
and encoding QR text does not recover the original segment bytes.

For a live preview, admit bounded work and associate each delivery with its
submitted frame and settings. A changed preview is not the image to draw on.
Fix invalid input and reuse a healthy owner. If admission is full, drop a
preview frame or defer a batch job; do not silently lose batch work. Repair a
deployment mismatch before opening another owner. Stop submitting and drain
before disposal; do not replay a call automatically after a terminal failure.

## Formats

The current family IDs are sparse. Each mask bit is `1 << (ID - 1)`.

| ID | Family | Mask bit |
| ---: | --- | --- |
| 5 | `CODE_128` | `0x10` |
| 6 | `CODE_39` | `0x20` |
| 7 | `CODE_93` | `0x40` |
| 10 | `QR_CODE` | `0x200` |
| 11 | `DATA_MATRIX` (ECC200) | `0x400` |
| 12 | `PDF417` | `0x800` |
| 14 | `AZTEC` (Compact and Full-Range, not Runes) | `0x2000` |
| 15 | `MAXICODE` | `0x4000` |
| 16 | `GS1_DATABAR` | `0x8000` |
| 17 | `DOTCODE` (AIM) | `0x10000` |
| 18 | `EAN_UPC` | `0x20000` |
| 19 | `ITF` | `0x40000` |
| 20 | `HAN_XIN` (interoperability profile) | `0x80000` |

Omission selects all thirteen families (`0xfee70`) and all subtypes; a family mask of `0` searches none. The former explicit mask `0x7ee70` still excludes Han Xin. IDs 1–4, 8–9 and 13 are retired and rejected. The current contracts are options 6, C ABI16, JNI12, raw process11 and browser worker/helper13. Deploy matching native and browser peers together. The library release number does not replace these compatibility contracts.

| Family | Independently selectable subtypes, in native ID order starting at 1 | All child bits |
| --- | --- | --- |
| QR Code | `MODEL_1`, `MODEL_2`, `MICRO_QR` | `0x7` |
| PDF417 | `STANDARD` (Full and Compact), `MICROPDF417` | `0x3` |
| GS1 DataBar | `OMNIDIRECTIONAL`, `TRUNCATED`, `STACKED`, `STACKED_OMNIDIRECTIONAL`, `LIMITED`, `EXPANDED`, `EXPANDED_STACKED` | `0x7f` |
| EAN/UPC | `EAN_13`, `EAN_8`, `UPC_A`, `UPC_E` | `0xf` |
| ITF | `STANDARD` (interleaved), `IATA_2_OF_5`, `ITF_14` | `0x7` |

A child mask uses `1 << (subtype ID - 1)` independently of the family mask. Leaving a child set unspecified enables all its subtypes; providing an empty set excludes just that family from scan, supplied decode and Find Regions. Selecting a child does not enable an excluded parent. Invalid selections are rejected even for disabled parents.

QR results expose the observed subtype with version, error-correction class and mask (`QRInfo`/Java `QRDetails`). Model 1 versions are 1–14; Model 2 versions are 1–40. Micro QR versions 1–4 mean M1–M4 and use masks 0–3; M1 is `DETECTION_ONLY` with zero corrected codewords. QR text is a UTF-8 representation, not the original segment bytes.

Full, Compact and Micro PDF417 all return `PDF417`. `Pdf417Info` (Java `Pdf417Details`) preserves the physical `full`, `compact` or `micro` variant, with selection subtype derived from it. Exact counted bytes are independent of optional strict text. `MICROPDF417` is a child name only; use the `PDF417` parent.

GS1 DataBar reports observed `DataBarInfo.layout` (Java `DataBarDetails`), not the selected child. `OMNIDIRECTIONAL_OR_TRUNCATED` is eligible if either single-row choice is enabled; `STACKED_UNSPECIFIED` is eligible if either stacked-14 choice is enabled. Neither result is relabeled, even with one matching child selected. A verified linked primary without an accepted CC-A or CC-B upper is `LINKED_UNREAD`, with primary-only text and geometry. Complete results expose byte boundaries and separate `]e1` or CC-B Basic Channel `]e2` packets; extra packet bytes are not part of ordinary text. Extended Channel (`]e3` with ECI) is not exposed. Linkage is not a subtype.

Linked component reading is on by default. Turn it off per request to decode
only the verified primary: linked symbols report `LINKED_UNREAD` without a
secondary offset or packets, and unlinked symbols remain `STANDALONE`. This
setting does not change Find Regions or standalone PDF417/MicroPDF417.

For interoperability, the first ordinary field of a verified method-0 CC-A or CC-B may omit its GS1 Application Identifier. Barry returns the exact text at `secondary_offset` without adding an identifier. This extension is not GS1-conforming; subsequent AI fields and separate transmissions still follow their existing rules.

MaxiCode is ID 15 (`MAXICODE`, mask `0x4000`). Modes 2–6 keep exact message bytes, optional text, carrier fields for modes 2 and 3, correction counts, ECI and individual structured-append parts. Mode 6 is reported as scanner-programming data and is never executed. Find Regions can locate the symbol body even when the payload cannot be read. Support is not a timing or photographic quality qualification.

DotCode is ID 17 (`DOTCODE`, mask `0x10000`). It reports exact bytes independently of optional strict text, the canonical grid dimensions (odd rows, even columns), observed mask, corrections and GS1, programming, macro, ECI and append metadata. Programming data is never executed and append parts are not assembled. Find Regions uses the original-pixel lattice alone; supplied decoding fits only near the supplied quad.

EAN/UPC is ID 18 (`EAN_UPC`, mask `0x20000`). Select its physical subtypes independently. The default `Ignore` reads only the primary; optional or required policies validate an attached two- or five-digit supplement. A verified pair appends those digits without a separator, reports the subtype and exact supplement separately, and returns combined bar geometry. Find Regions does not decode supplements.

ITF is ID 19 (`ITF`, mask `0x40000`). Select `STANDARD` (interleaved), `IATA_2_OF_5` and `ITF_14` independently. Optional inclusive digit bounds apply only after complete framing; they do not guarantee that a damaged symbol cannot yield an in-range read. Results retain the physical subtype and exact digits, including leading zeros.

Han Xin Code is ID 20 (`HAN_XIN`, mask `0x80000`). The interoperability profile supports numeric, text, binary, common Chinese and GB18030 modes, ECI, and BWIPP-compatible GS1 framing and separators. Results retain exact bytes, optional strict text, version, level, mask, changed payload codewords and ordered controls. Adaptive Unicode and compacted URI never produce a decoded record; Find Regions can still show independently supported geometry. This is not full ISO/IEC 20830 conformance.

```sh
.venv/bin/python -m barry /absolute/image.png --symbologies QR_CODE --qr-subtypes MICRO_QR
.venv/bin/python -m barry /absolute/image.png --symbologies PDF417 --pdf417-subtypes MICROPDF417
.venv/bin/python -m barry /absolute/image.png --symbologies GS1_DATABAR --no-databar-read-linked-component
.venv/bin/python -m barry /absolute/image.png --symbologies ITF \
  --itf-subtypes IATA_2_OF_5 --itf-min-length 5 --itf-max-length 5
```

Python also accepts `--databar-subtypes`; giving any subtype flag with no names selects no children for that family. See [testing](docs/testing.md#focused-physical-family-controls) for the independent source of a Micro QR example image.

Rust and Python use typed `SymbologySelection` with `qr_subtypes`,
`pdf417_subtypes` and `databar_subtypes`; Java uses `QrOptions`,
`Pdf417Options` and `DataBarOptions` builders for those enabled families.
In JavaScript/TypeScript pass
`symbologies: { enabled: ['QR_CODE'], qr: { subtypes: ['MICRO_QR'] } }`;
the sibling selector keys are `pdf417` and `dataBar`. Browser records expose
`qrInfo`, `pdf417Info` and `dataBarInfo`.

Barry locates linear barcodes from image structure: it combines signed transitions
along scan lines with directional edge analysis, then checks candidate regions
against the original pixels. Other barcode families use their own structural
finders. Recognition runs in Rust and needs no external reader or model files.

## Source layout

`src/` contains the Rust, Java, Wasm, Python and Flutter library implementation
roots. Python runtime modules live in `src/python/src/barry/`; setuptools uses
`src/python/src` as its package root.
For development, use the editable installation shown below.
Applications can use the wheel and native library without a checkout.

Source-only test-data generators live in `tests/barry_testdata` (import
`barry_testdata`). The independent Qt distribution lives in
`apps/barry-python-gui`, with its package under `apps/barry-python-gui/src/barry_gui`.
Both are included in the standalone source archive, not the runtime wheel.
See the [source guide](docs/source-guide.md).

## Build prerequisites

- **Supported native producers:** macOS arm64 and case-sensitive, glibc Linux
  x86_64/arm64 (`aarch64`). Intel macOS and Windows are targets/consumers only;
  a Rosetta x86_64 producer process is not supported.
- **Python3.12+**, with venv and pip. Frozen `desktop`/`all` requires an exact
  upstream source/notice pack for the selected interpreter. Explicit provisioning
  resolves official final CPython releases >=3.12.0 without per-patch pins;
  compatible PyInstaller/dependency wheels remain independently necessary.
- **C11/C++17-capable host `cc`/`c++`** (or `CC`/`CXX`). Independent C/C++
  examples use **CMake3.20+**.
- **Native llvm-lipo 23.1.1+ with AArch64 and X86 support** for `ios`, `native`,
  `flutter` and `all`. Install it before Barry provisioning; Barry never installs or
  builds LLVM. On Apple Silicon use `brew install llvm`; on Debian/Ubuntu use
  the official signed `llvm-23` repository for your distribution codename.
  See [installation and custody](docs/native-build.md#installing-llvm-lipo-for-ios-builds).
- **One JDK17+** for Java/Android selections. `JAVA_HOME` overrides automatic
  discovery from `javac` and `java` on `PATH` (following symlinks), then
  `/usr/libexec/java_home` on macOS.
  Java8 is the output API/bytecode target, not another required installed JDK.
- **Node20.0.0+ and compatible npm** for Wasm and Flutter package setup/build,
  ordinarily on `PATH`;
  a maintained LTS release is recommended and newer stable releases are accepted.
  Optional `BARRY_NODE` selects an explicit executable; invalid overrides do not
  fall back to PATH. Browser custody still binds exact installed bytes/version;
  upgrading Node requires explicit reprovisioning and fresh prepared commands.
  npm is needed for explicit package provisioning, not already-provisioned offline
  builds. Browser tests additionally need explicitly provisioned Playwright
  engines and OS libraries. Node packages browser glue; it is not a scanner
  runtime dependency. The unit lane also uses Node for its preload-containment regression.
- **Generated-test dependencies** install through `.[dev]`, including the bundled
  Zint writer and the source-only Model 1 QR writer shipped in `tests/barry_testdata`.
  No separate Zint sources, CMake build, CLI executable or writer environment
  variables are needed.
- **macOS:** `codesign` for the frozen GUI; arm64 hosts also need x86_64 execution
  support for the pinned Darwin Android NDK tools. Library cross-builds are
  SDK-free; separate iOS application consumers need authorized Xcode/SDK,
  signing and runtime inputs.
- **Linux:** a case-sensitive source/cache filesystem, Qt X11/OpenGL libraries
  and browser OS libraries. Displayed tests need a display or Xvfb+xauth. Use
  the existing [Ubuntu24.04 package command](docs/native-build.md#desktop-os-notice-and-source-inputs),
  including `libxcb-icccm4` and `libxcb-keysyms1`; other distributions need equivalents.
- **Linux arm64 Android selections:** explicitly prepared native ARM64 QEMU
  linux-user, an enabled x86_64 ELF `binfmt_misc` handler with empty flags, and
  a dedicated, source/notice-bound x86_64 loader/library root selected by
  `QEMU_LD_PREFIX`. See [Android host execution](docs/native-build.md#official-android-tools-on-linux-arm64).
  This is only for the unchanged official NDK/SDK/AGP host tools; Rust, Zig,
  LLVM-MinGW, llvm-lipo, Python, JDK, Node, all three browsers and Qt stay
  native ARM64. No whole-host emulation or unofficial Android compiler is used.
  Missing compatibility prerequisites fail before NDK acquisition or agreement
  mutation. Rust/desktop/Wasm/Python/iOS-only scopes need no QEMU.
- **Desktop/`all`:** prepare the exact [Python/Qt/codec/host-library notices and
  sources](docs/native-build.md#desktop-os-notice-and-source-inputs), including
  `BARRY_DESKTOP_SYSTEM_NOTICES` where required. The
  [licensing/redistribution holds](docs/native-build.md#licensing-and-authorization-boundaries)
  remain: notice acquisition alone does not clear binary/source correspondence,
  replacement obligations or unresolved Apple declaration rights.
- **Explicit provisioning**, rather than manual “version or newer” installation,
  supplies pinned Rust1.99.1/Cargo, threaded-Wasm nightly-2026-10-23, native
  cross-tools, Maven3.10.0 and Python packaging tools. Android-selected setup
  reuses/acquires only NDK27.2.12479018 and its package-required agreement.
  The full Android SDK/Gradle is needed for separate application consumers,
  not the library AAR.

## Container full build

The maintained `Dockerfile` adds an Ubuntu26.04 full build on a
**native** `linux/amd64` or `linux/arm64` worker. It reuses `--target all`
unchanged: every producer supplies all eight native/JNI platforms, all three
iOS slices, Java/Android, both Wasm modes, Python, Swing, Flutter and
six desktop Rust/C/C++ variants. Only the frozen Qt GUI is Linux producer-local.
Teaching examples and mobile applications remain separate.

To build and install into this checkout, run from the project root:

```sh
python3 tools/build.py --docker   # Docker with Buildx
python3 tools/build.py --podman  # Podman
python3 tools/build.py --docker --suite all
python3 tools/build.py --podman --suite quality-qrcode-allEnabled --suite quality-itf-allEnabled
```

Choose one engine. Both need a native Linux amd64 or arm64 worker (including
a compatible Docker Desktop or Podman Machine VM), plus Python3.14's Zstandard
support or `zstd` on `PATH` with Python3.12/3.13. On ARM64, the worker must allow
privileged private namespace setup for the Android host tools.
This route does not need the direct-host toolchains above. Both engines build
the full product matrix. Without `--suite` they stop at a verified build. With
`--suite`, they run the selected public tests in the same offline container
invocation as compilation. See the [test suite overview](#test-suites) for
selectors and expected duration.

Test output streams to stdout. Open `dist/tests/<run-id>/test-results.html` for the
verdict, phase timings, diagnostics and the command to build and test again.
The raw evidence remains beside it, separate from the downloads. A failed
suite exits 1 (a suite error exits 2) without installing a new release.
A successful build **replaces, not merges**, the products and other contents
of `dist/` except for the report history, which later container builds preserve.
Keep any other files you need from the old `dist/` elsewhere. The verified proof
generation is installed in `build/releases/`; earlier generations stay put.
The Rust controls include macOS, Linux and Windows variants even when the
builder is Linux. The frozen Qt GUI is a Linux product.

For downloads without workspace installation, see the
[direct Buildx commands](docs/native-build.md#native-worker-and-privilege-selection).
Successful builds produce two versioned Zstandard archives:
`barry-distribution-<version>.tar.zst` contains the selected products,
`README.md` and `LICENSE` at its root, with no root publication manifest.
`barry-distribution-raw-<version>.tar.zst` contains those files under `dist/`
plus `dist/publication.json`, the matching proof generation and the container
receipt. Installations retain the manifest and license in `dist/`, but keep
only the consumer download there, not the raw archive.
When a requested suite passes, the consumer archive also contains its
self-contained `test-results.html` at the root. Build-only archives omit it.
Keep producer downloads separate because their host products differ. See
[artifact layouts and verification](docs/native-build.md#tests-artifacts-and-consumption)
and [container functional tests](docs/testing.md#docker-functional-builds).

`Docker full build` CI runs `tools/build.py --docker --suite all-small`
on a native x86_64 Ubuntu 26.04 runner for PRs, pushes to any branch except
`gh-pages`, and manual dispatch. It runs the unit, generated-data, and
integration tests with reduced decoder smoke. Download the snapshot from the
workflow run's **Artifacts** section and open its `test-results.html`. Both
passing and failed snapshots include a compact UTC timestamp (`YYYYMMDDHHMM`)
and the seven-character commit prefix. A failed suite adds `-testsFailed`
before `.tar.zst` and still fails the job. An incomplete suite uploads diagnostics only.
Use `--snapshot-output DIR` with `--docker` or `--podman` and `--suite` to
request the same detached delivery without replacing your installed release.
The authorized-input direct-host/Apple-consumption workflow stays separate.
Configuration is not runtime acceptance or release qualification; existing
[legal holds](docs/native-build.md#licensing-and-authorization-boundaries) remain.

## Setup and complete build

Run these commands from the project repository root. `tools/build.py` is the one
project-wide Python orchestrator: it delegates compilation to Cargo/cargo-zigbuild,
Java packaging to Maven and Qt freezing to PyInstaller. Installing Python source,
acquiring tools, building products and running functional tests are separate steps.
**Teaching examples are excluded from every product build, including `all`.**
They build independently against the minimal products in the [example index](examples/README.md).

Replace the absolute paths with your installed, authorized inputs. Do not run
the full build until that complete prerequisite closure is available:

```sh
# Source/development installation (explicit online dependency installation).
/absolute/python3.12.3/bin/python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=zint-bindings -e '.[dev]' -e ./apps/barry-python-gui
# Optional override if automatic JDK discovery does not select the one you want:
# export JAVA_HOME=/absolute/build-jdk17-or-newer
# If required for non-dpkg/non-audited-Homebrew inputs, set the prepared manifest:
# export BARRY_DESKTOP_SYSTEM_NOTICES=/absolute/system-notices.json
# Linux arm64 Android selections only, after separate administrator setup:
# export QEMU_LD_PREFIX=/absolute/confined-x86-runtime
# export BARRY_ANDROID_HOST_PROVENANCE=/absolute/android-host-source-provenance.json

# Explicit online provisioning; required NDK setup is automatic.
.venv/bin/python tools/provision_native.py --scope all
.venv/bin/python tools/provision_native.py --browser

# Offline source checks, product build, then functional tests (not provisioning).
.venv/bin/python tools/check_release.py
.venv/bin/python tools/test.py --suite unit
.venv/bin/python tools/build.py --target all
.venv/bin/python tools/test.py --suite all --publication "$PWD/dist/publication.json"
```

See [Test suites](#test-suites) for coverage, expected duration, and shorter
alternatives to `--suite all`.

For only the Flutter path package:

```sh
.venv/bin/python tools/provision_native.py --scope flutter
.venv/bin/python tools/build.py --target flutter
```

Assembly needs native and Wasm producer tools, not Flutter, Xcode, CocoaPods,
JDK or Qt. Build the [detached Flutter consumer](tools/consumers/README.md#detached-flutter-app)
separately with its own provisioned Flutter SDK.

Browser tests need a receipt for the current host. If the receipt is missing,
stale, or from another host, explicitly run
`.venv/bin/python tools/provision_native.py --browser`, then prepare fresh test
commands. If it is malformed, see the
[browser provisioning guide](docs/browser-library.md#portable-browser-provisioning-and-authentication)
before retrying.

Both Linux architectures produce the same eleven native destinations, Java and
Android products, both Wasm modes and all six desktop Rust variants. Only the
frozen desktop app matches the producer's architecture. See
[public build CI](docs/release-check.md#manual-public-only-ci) for the full matrix
and cross-host consumer checks.

Desktop provisioning and builds automatically use `.tools/desktop-notices` under
this public project root; no export is needed. Set `BARRY_DESKTOP_NOTICES` only
to select an alternative absolute notice-pack path.
Explicit acquisition retains official Python HTTPS SHA256 metadata and checks
the exact source archive; it does not verify a Sigstore publisher signature.
Builds and record-only authentication stay offline. Existing schema1 packs must
remain untouched: acquire with
`.venv/bin/python tools/provision_desktop_notices.py --destination /absolute/fresh-pack --python-version X.Y.Z`
using the selected interpreter's exact version, then select it with
`BARRY_DESKTOP_NOTICES=/absolute/fresh-pack`. See
[source and notice obligations](docs/gui-distribution.md#explicit-noticesource-acquisition).

For an already installed suitable NDK, set `ANDROID_NDK_HOME`; incompatible
installations remain untouched while setup selects another suitable installation
or a separate pinned cache. An optional `--ndk-archive` supplies the official
host ZIP offline; conflicting installation destinations are refused.
Provisioning explicitly acquires other pinned tools/caches and the GUI notice/source
pack. Only Android-required NDK setup may acquire a missing dependency and accept
its package-required agreement automatically; non-Android builds do neither.

When all dependencies and packaging tools are already provisioned, refresh both
editable distributions explicitly without network access:

```sh
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation \
  -e . -e ./apps/barry-python-gui
```

This is contributor setup, never an automatic build/test action. Runtime imports
use the selected interpreter's standard editable mapping; helper commands expose
only their separate source roots as described in [testing](docs/testing.md).

### Library release version

Barry's public library releases start at `1.0.0`. Every product selected by
one build shares the `major.minor.patch` version in `[workspace.package]` in
`Cargo.toml`. From the public project root, maintainers use:

```sh
python3 tools/release_version.py check
python3 tools/release_version.py set X.Y.Z  # Replace X.Y.Z with the chosen version.
```

Choose a major increment for an incompatible public change, a minor increment
for backward-compatible additions, and a patch increment for compatible fixes.
There are no automatic increments, prefixes or release suffixes. `set` updates
the authority and its checked ecosystem projections; it does not tag, upload,
or grant permission to publish anything. A Java API change still needs separate
explicit review of its sealed signatures.

The **release version** identifies the library; a **generation** identifies one
build transaction. Two builds of the same release have different timestamp/UUID
generation IDs and separate proofs. Application and store build counters are separate.

### Targets and outputs

Select one with `.venv/bin/python tools/build.py --target TARGET`.
Paths below are relative to `dist/`; see `dist/README.md` for the exact selection
and substitute its library release for `<version>`.
Each result carries a guide, with license/notice paths and integration commands.

| Target | Products |
| --- | --- |
| `rust` | `rust/<platform>/`: standalone `libbarry.rlib` and Rust/C/C++ controls for six desktop process ABIs; matching C libraries, headers and link settings under `native/<platform>/` |
| `native` | `native/`: eight desktop/Android C ABI16/JNI12 platforms plus three-slice `ios/Barry.xcframework` and archive |
| `ios` | `native/ios/Barry.xcframework`, archive and three static slices |
| `android` | `android/barry-<version>.aar`, with two JNI ABIs and Prefab, plus `android/native/` |
| `java` | `java/{all,android,linux,macos,windows}/` with one alternative runtime JAR and consumer POM per directory; `java/common/` has sources, Javadoc and notices; `java/` also contains the protocol consumer. The build installs all five coordinates into the configured local Maven repository. |
| `wasm` | `wasm/`: complete serial/threaded browser and worker package |
| `flutter` | `flutter/`: installable path package with seven desktop/Android shared libraries, two iOS arm64 archives, a native owner hook and the complete browser tree |
| `python` | `python/`: six macOS/Linux/Windows wheels with bundled libraries and a local source archive; matching `native/` proof inputs |
| `desktop` | `desktop/barry-python-gui.app` (macOS), or `desktop/barry-python-gui/` and its archive (Linux), bundling the host library |
| `java-gui` | `java-gui/barry-java-gui.jar` and sibling `java-gui/lib/barry-all-<version>.jar` |
| `all` | Exact selection: `rust`, `native`, `java`, `android`, `wasm`, `python`, `desktop`, `java-gui`, `flutter` |
| `clean` | Remove disposable compilation output and unrecorded caches; preserve sealed releases and installed dependencies |

Smaller product selections do not inherit complete-test prerequisites. Targets
that do not build the browser closure need no Node/npm; unrelated Rust/native/Python
products need no JDK or Qt. Java/Android selections need a JDK; only `desktop` needs Qt/freezing
inputs. The broader [test lanes](docs/testing.md#explicit-prerequisites) may still
need Node, GUI dependencies, the bundled writer and prepared browser engines.

Provision the default Rust matrix with `tools/provision_native.py --scope rust`.
For producer-only development, provision with `--scope rust-host-only` and run
`tools/build.py --target rust --rust-host-only`. This installs only the producer
key under both groups; `all` and container builds always produce the full matrix.

`all` checks its prerequisites before building and reuses native and browser
products within that invocation. Flutter apps and teaching examples have
separate builds. Provision the six desktop native targets and Python packaging
tools with `tools/provision_native.py --scope python`; no Android/iOS SDK, JDK,
or Qt is needed. Packaging pins are build1.3.0, setuptools84.1.0, packaging25.0
and pyproject-hooks1.2.0. Every wheel contains the `barry` runtime, one matching
native scanner and its notices, not apps, generators, test tools or Qt.
The source archive remains a separate local contributor artifact.
The independent `barry-python-gui` distribution supplies the Qt package and
entrypoint; ordinary installed desktop use installs both distributions.

When publishing, a successful build replaces the selected outputs in `dist/`,
including edited or unrecorded prior results, without touching unrelated product
directories. `dist/publication.json` selects the exact products and proofs,
including `dist/README.md` and a byte-identical copy of the checkout `LICENSE`.
Final release generations are under `build/releases/<generation>/`; compiler/package work and
logs stay local under `build/work/<generation>/` and `build/logs/<generation>/`.
Publication rollback files stay under `build/transactions/<generation>/`.
Local publication stages results; it is not permission to distribute.
See [native-build.md](docs/native-build.md) for scoped provisioning, native subsets,
cache identities, licenses, receipt authentication and host limits.

### Build feedback and external parallelism

Build and provisioning progress goes to **stderr**: each high-level stage is
announced before work, commands are shell-quoted before execution, and `ok!`
appears only after success. Failures say `failed!` and retain the original error;
build command output and diagnostics remain in the local build logs. Stdout keeps
its machine-readable result records. Cached downloads are explicitly identified
and authenticated, not reported as newly acquired.

Cargo already compiles independent dependencies in parallel. Single-target and
explicitly serial builds keep Cargo's default or the standard `CARGO_BUILD_JOBS`
setting, if supplied. Explicit allocations are recorded with the build commands.

```sh
CARGO_BUILD_JOBS=4 .venv/bin/python tools/build.py --target rust
```

After preflight, `--target all` can run up to two independent product stages
within one release lock. Native and Wasm can start together; consumers wait
for their authenticated inputs. Java/Swing reserve exclusive Maven windows.
The executing worker (including a container) determines available CPUs. A
one-CPU worker runs serially; overlapping stages each get at most half the
worker's Cargo capacity, capped by `CARGO_BUILD_JOBS` if set. Concurrent progress
identifies the product lane on stderr.

After all product owners finish, independent proofs and staged copies are
checked in parallel up to the executing process's CPU capacity. Shared inputs
are checked together before the atomic selection. `--serial` keeps both
product builds and verification sequential:

```sh
.venv/bin/python tools/build.py --target all --serial
```

### Clean before rebuilding

```sh
.venv/bin/python tools/build.py --target clean --dry-run
.venv/bin/python tools/build.py --target clean
.venv/bin/python tools/build.py --target all # or another product target
```

Clean resets Cargo/Maven output, per-release Cargo/Zig caches, live Python
bytecode and eligible pip/npm download caches. It needs only Python, never
downloads or provisions tools, and shares the build's exclusive lock. Stop
direct Cargo/Maven/pip writers first. `--dry-run` changes nothing.

Final `dist/` products, sealed receipts/proofs/logs, historical snapshots, models,
testdata, environments and offline dependency stores remain intact. Every normal
build compiles in a fresh workspace; retaining prior products does
not reuse their compiler output. Clean is not a release-history purge.
Independent teaching examples retain their own native clean commands.
See the [exact cleanup boundaries](docs/native-build.md#cleaning-disposable-build-state).

For a full reset, use `clean-all` from the project checkout:

```sh
.venv/bin/python tools/build.py --target clean-all --dry-run
.venv/bin/python tools/build.py --target clean-all
```

`clean-all` empties `build/` and `dist/` in place, including published products,
release history, logs, generated test data and hidden files. The preview lists
only the roots; it does not count or inspect their contents. Save anything you
need before running it. An unsafe entry or filesystem error can stop the
single-pass purge after some entries have already been removed.

### Run the desktop applications

```sh
# macOS frozen Python GUI:
dist/desktop/barry-python-gui.app/Contents/MacOS/barry-python-gui /absolute/image.png
# Linux frozen Python GUI:
dist/desktop/barry-python-gui/barry-python-gui /absolute/image.png
# Swing: keep the manifest-selected barry-all JAR in its sibling lib/ directory.
"${JAVA_HOME:+$JAVA_HOME/bin/}java" --enable-native-access=ALL-UNNAMED \
  -jar dist/java-gui/barry-java-gui.jar /absolute/image.png
# Installed GUI with the matching platform wheel:
.venv/bin/barry-python-gui /absolute/image.png
# The real module entrypoint remains available:
.venv/bin/python -m barry_gui /absolute/image.png
```

Use `--enable-native-access=ALL-UNNAMED` only on JDKs that support/require it;
omit it on Java8. See the [Swing app](docs/java-samples.md#swing-gui) and
[Python app](apps/barry-python-gui/README.md) for individual builds and launch
prerequisites. The installed Python app uses the wheel's native library
unless explicitly overridden with `BARRY_NATIVE_LIBRARY`. Opening an image
does not run inference; click **Detect** or **Find Regions** explicitly.

## API conventions

Submit unsigned, 8-bit grayscale in row order. Width and height are 1–65535, with at most 100,000,000 pixels; stride is at least width. From the first submitted pixel the required byte length is `(height-1)*stride+width`; the last row needs no padding. Rust borrows the frame; JNI may copy a heap array, Python snapshots mutable buffers, and browser workers snapshot accepted input. Keep the producer stable while pixels are read. Results own their geometry, payload bytes and metadata across scanner reuse/close.

Options contract 6 defaults to Unlimited, region cap32, all thirteen families with all subtypes, and linked DataBar component reading enabled. Finite durations use one original monotonic deadline through independent result construction; partial results are not exhaustive truth. Python uses `budget_ms=None` for Unlimited; C/Rust use0. Explicit participant limits include the caller; automatic allocation is `min(2, available CPUs)`.

The current prototype shares one recognition thread across native handles in
the same loaded library. It occupies the parked caller's participant slot.
Concurrent frames wait under their original deadlines; a request can expire
before recognition starts. Helpers still measure pixels and locate candidates
while the owner decodes. Each Wasm module uses its own owner.

Fitted polygons use unclipped submitted-frame coordinates, with clipped, half-open output bounds. To display a cropped frame in its parent, add its pixel origin, not its byte offset. Find returns geometry, not payloads. If you pass those regions (or external corners) to a separate decode call, use the **same pixels**: each call has its own budget. Only successful reads are returned; do not zip the list of proposals with the list of reads.

## Generated data and testing

Quality tests use generated controls. Functional tests cover APIs and products,
not field accuracy or performance.

### Test suites

Use `.venv/bin/python tools/test.py --suite <selector>` for a standalone run,
or pass the same selector to `tools/build.py --docker` or `--podman`. Pick one
functional suite or combine quality selectors in the same family-mask mode.
Omitting `--suite` from a container build skips the optional test run.

Times are rough planning estimates for the test phase, excluding provisioning
and product builds. CPU quota, caches, and the number of workers can make a
large difference.

| `--suite` | What it tests | Expected duration |
| --- | --- | --- |
| `rust` | Rust library tests, single-threaded. No generated decoder smoke. | Around 40 minutes on a CI-class runner, including test compilation. |
| `unit` | Python APIs and records, build and packaging contracts, Qt state, and Node protocol tests. No built scanner required. | Several minutes. |
| `generated` | Barcode writers and test-data generation: determinism, independent fixture truth, and cache validation. No cross-runtime decoder smoke. | Several minutes, depending on rendering and filesystem speed. |
| `integration-small` | All Rust and Python integration tests, plus one positive and one negative Scan per barcode family on every backend. Keeps the IATA cross-operation checks, both Wasm modes and the C++ ABI witness. | Allow tens of minutes; Rust tests and starting the consumers still take time. |
| `integration` | All Rust and Python integration tests, plus full generated decoder smoke and named cases across Rust, C/C++, Python, Java, and both Wasm modes. | Allow several hours; full decoder smoke is the main variable. |
| `all-small` | `unit` + `generated` + `integration-small`. This is the GitHub snapshot suite. | Allow tens of minutes, including the unit and generator checks. |
| `all` | `unit` + `generated` + `integration`. Includes Rust tests once and full decoder smoke; excludes developer and quality tests. | Allow several hours, plus the unit and generator checks. |
| `developer` | Optional verification of generated QR codes using an independent reader. | A short run once optional dependencies are installed. |
| `quality` / `quality-<family>` | Rust decoder accuracy on all or selected generated cohorts, with percentage gates and mandatory named cases. Each scan enables only its cohort family. | Minutes per family; allow hours for all 13,000 images with one job. |
| `quality-allEnabled` / `quality-<family>-allEnabled` | Same accuracy gates and input cohorts, but each scan enables all supported families. | Usually slower than single-family mode; allow several hours for all cohorts with one job. |

See the [test guide](docs/testing.md#suite-runner) for prerequisites and
coverage details. For measured phase times, open `build/test-runs/<run-id>/test-results.html`
after a standalone run or `dist/tests/<run-id>/test-results.html` after a container run.

### Generate test data

Generators are available from a source checkout, not the library wheel.
With the runtime installed, expose the checkout's `tests` directory to run
`python -m barry_testdata`. The default output is the checkout's `build/testdata`
regardless of the working directory. A detached copy needs an explicit
`output_dir` or `--output-dir`; relative paths are resolved from the working
directory.

The CLI defaults to `--corpus both`, generating separate random and named
special cases; the Python random API is unchanged. See the
[test guide](docs/testing.md#generated-output-roots) for setup, output paths,
and how named cases are checked.

### Extended decoding quality

From this checkout, after the editable `.[dev]` setup and a current Rust-containing
publication (`tools/build.py --target rust` or `--target all`), choose a
command based on **which cohorts to run** and **which families to enable per
scan**. These are alternatives, not steps in a sequence.
The runner authenticates the full selection and uses the variant for the
current process, not the build producer.

**Run every cohort.** `quality` covers all twelve cohorts (13,000 ordinary
images: 2,000 EAN/UPC and 1,000 per other family). Each scan enables only the
family under test:

```sh
.venv/bin/python tools/test.py --suite quality
```

To scan those same cohorts with **all supported families enabled on every
image**, use:

```sh
.venv/bin/python tools/test.py --suite quality-allEnabled
```

**Run only selected cohorts.** Pass one `quality-<slug>` selector per family
you want to test. For example, to run just Code 39, EAN/UPC and QR Code:

```sh
.venv/bin/python tools/test.py --suite quality-code39 quality-eanupc quality-qrcode
```

To run only EAN/UPC and QR Code inputs but enable all supported families on
each scan, add `-allEnabled` to **every** selector:

```sh
.venv/bin/python tools/test.py --suite quality-eanupc-allEnabled quality-qrcode-allEnabled
```

List selectors after one `--suite` or repeat the flag. Duplicates run once;
adding a subset selector to the full suite in the same mode adds no coverage.
Use `tools/test.py --help` for the supported slugs. Selectors are per family,
not per subtype: `quality-qrcode` covers Model 1, Model 2 and Micro QR;
`quality-pdf417` covers Full, Compact and MicroPDF417. `quality-gs1databar`
covers the shape/linkage cohort; `quality-itf` grades all three subtypes
independently in one mixed cohort.

Ordinary scans use a 500 ms budget in single-family mode and 1,000 ms in
`-allEnabled` mode. Both graded clocks must be within budget. An exact payload
and geometry match can pass even if the scanner reports a deadline stop. Run
the two modes separately. Quality selectors cannot be combined with functional
suites, including `all`.

The lane streams ordinary and mandatory named inputs in memory by default.
Use `--persistent-test-data` to generate or validate selected datasets in
`build/testdata` (override with `--cache-root`). Both modes authenticate
`dist/publication.json` (override with `--publication`). GS1 DataBar requires
800/1,000 strict successes.
EAN/UPC requests `READ_IF_FOUND` on every image and requires 900/1,000 bare
and 900/1,000 supplemented successes independently. All-enabled runs use the same
retail settings on every image. Other families require 900/1,000; QR and PDF417
also have independent subtype floors. Mandatory named cases and focused
same-pixel selection checks are separate from ordinary counts. A subset pass is
not a full-quality pass.

Jobs are independent Rust owners, not threads inside a scanner or generator
workers. The default is half the available physical cores, rounded down, minimum
one. On macOS only the fastest core tier counts. If topology is unknown, the runner
warns and defaults to one job. Explicit jobs range from 1 through available logical
CPUs. More owners use more resources
and may contend for those deadlines; avoid competing builds and
scans when comparing reports. Stderr identifies the selected cohorts and mode,
then shows stage starts, five-second heartbeats, per-format progress and the
final verdict and report path. Stdout prints final ordinary counts by symbology:
`Success`, `Fail`, `Deadline stops`, `Over budget`, `Error` and
`Not run`. Named cases are excluded from these counts.

See the [quality lane report and grading contract](docs/testing.md#current-generated-quality-lane)
and the separate [guide to reproducing frozen campaigns](docs/testing.md#extended-decoding-quality-campaigns).

## More documentation

- [Source guide](docs/source-guide.md) and [public source export](docs/release-check.md)
- [C header](bindings/c/barry.h), [Java guide](docs/java-library.md), and [browser guide](docs/browser-library.md)
- [Runnable examples](examples/README.md), [Python desktop guide](docs/python-desktop.md), and [test guide](docs/testing.md)

## License

Barry source code and binaries are released under the [MIT License](LICENSE).
Third-party tables, dependencies, codecs and Qt retain
their own licenses and notices. Developer-only zint-bindings (Apache-2.0) bundles
libzint (BSD-3-Clause); neither is bundled in Barry's runtime library or relabeled MIT.
