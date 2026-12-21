# Native releases and explicit provisioning

**Integrating an existing product?** Start with the
[application routes](../README.md#use-barry-in-an-application) or the
[independent examples](../examples/README.md), not provisioning. Take one
matching local Java runtime/POM or Android AAR, a Cargo path crate, a Python
wheel with its bundled native library, or a complete deployed browser asset tree. Keep
the selected product's notices. The toolchains below are for **producing** the
library, not prerequisites for opening a scanner from a built artifact.

Run commands from this public repository root. `tools/build.py` is the single meta-build entrypoint; Cargo/cargo-zigbuild, Maven and PyInstaller remain its delegated build tools, not competing full-build systems. Builds never search a parent workspace or provision unrelated dependencies. For direct-host builds, the sole automatic setup exception is the pinned NDK and its package-required agreement when Android native products are selected. Source installation, other explicit provisioning, product builds and functional tests remain separate direct-host actions. Source build success, binary inspection and actual runtime scanning are separate evidence. **Independent teaching examples are never compiled by `build.py`, including `--target all`; see [their index](../examples/README.md).** Full-build protocol/regression consumers live under `tools/consumers/`.

- [Build prerequisites](#build-prerequisites)
- [Setup and complete build](#setup-and-complete-build)
- [Maintained Docker full build](#maintained-docker-full-build)
- [Targets and outputs](#targets-and-outputs)

## Products and capabilities

Every maintained target exposes thirteen families under options contract 6.
Native interfaces use C ABI16 and JNI12; process consumers speak raw11. Browser
clients, workers and threaded helpers use protocol 13 and negotiate the owner
profile at startup. Keep their glue and Wasm in the same delivered package.
The library release identifies the selected Java API along with the other
products; it is independent of JNI12 and the other compatibility contracts.
Capability `0xfee70` (1044080) covers IDs 5–7, 10–12 and 14–20; IDs 1–4,
8–9 and 13 are retired. The old standalone MicroPDF417 bit (`0x1000`)
is rejected; use `PDF417` (ID 12, `0x800`) with its Micro subtype instead.
See the [complete family and subtype tables](barcode-formats.md#format-and-subtype-selection).

`BarrySymbologySelection` is passed by value: ten 32-bit words, 40 bytes,
4-byte alignment. In byte-offset order (`0, 4, …, 36`) the fields are
`enabled`, `ean_upc_subtypes`, `supplement_policy`, `itf_subtypes`,
`itf_min_length`, `itf_max_length`, `qr_subtypes`, `pdf417_subtypes`,
`databar_subtypes`, `databar_read_linked_component`. The two length words are
signed; all others are unsigned. `barry_symbology_selection_default()` returns
`{0xfee70, 15, 0, 7, 0, -1, 7, 3, 127, 1}`: all families and child sets,
EAN/UPC supplement Ignore, no ITF digit bounds. All words are validated
even with the corresponding parent disabled. A zero child mask excludes that
family from work without changing the submitted selection.

`BarryBarcode` has a 42,632-byte stride on supported 64-bit targets. The 40-byte `BarryQRInfo` has its
physical `subtype` at offset 36, separate from version, level and mask. Native
level code `4` means `DETECTION_ONLY` (M1 only). `barry_barcode_pdf417()`
selects the `PDF417` arm for Full (variant 1), Compact (2) and Micro (3).
`barry_barcode_data_bar()` exposes the observed DataBar layout, not a request
subtype. `barry_barcode_ean_upc()` and `barry_barcode_itf()` expose the
retail and ITF arms. `barry_barcode_han_xin()` checks the Han Xin-only counted
bytes, ordered ECI, GS1 metadata and observed symbol parameters before exposing the ABI16 arm.
Counted binary payloads and optional strict text remain independent where available.
Rebuild callers with the matching header, including
FFI declarations and result-array allocation; do not hand-pad the selection
or interpret a stale product's records.

Supported native producers are macOS arm64, Linux x86_64 and Linux arm64. Linux architecture spellings `aarch64` and `arm64` select the same `aarch64-unknown-linux-gnu` / `linux-arm64` producer. macOS x86_64 remains a target/consumer only; to produce on Apple Silicon run the toolchain natively, not in a Rosetta x86_64 process. Windows is a product target, not a producer. Linux producers require glibc and a case-sensitive filesystem; musl/Alpine is not supported. Host support does not itself establish runtime qualification of every target, and emulated Android host-tool execution is functional evidence, not a performance claim.

| Product key | Rust target | Compatibility floor |
| --- | --- | --- |
| macos-x86_64 | x86_64-apple-darwin | macOS11 |
| macos-arm64 | aarch64-apple-darwin | macOS11 |
| linux-x86_64 | x86_64-unknown-linux-gnu | glibc2.17 |
| linux-arm64 | aarch64-unknown-linux-gnu | glibc2.17 |
| windows-x86_64 | x86_64-pc-windows-gnullvm | Windows10/UCRT |
| windows-arm64 | aarch64-pc-windows-gnullvm | Windows arm64/UCRT |
| android-arm64 | aarch64-linux-android | API24/arm64-v8a/16KiB pages |
| android-x86_64 | x86_64-linux-android | API24/x86_64/16KiB pages |
| ios-device-arm64 | aarch64-apple-ios | iOS13 |
| ios-simulator-arm64 | aarch64-apple-ios-sim | iOS14 |
| ios-simulator-x86_64 | x86_64-apple-ios | iOS13 |

The first eight products include C ABI16 and JNI12 in each shared library, without starting or linking a JVM. They also include static implementations, headers and compiler-recorded system-link flags. Windows distinguishes the static implementation `barry-static.lib` from the DLL import library `barry.lib`. Linux is glibc-only, not musl/Alpine. All architectures are64bit. iOS is a separate three-slice C-only static product, never a Java JAR resource.

Linux worktrees and tool caches require a case-sensitive filesystem. When running Linux under Docker on macOS, use a Docker volume rather than a case-insensitive APFS bind mount: the Linux NDK contains distinct `xt_RATEEST.h` and `xt_rateest.h` headers. Do not drop or rename either file to make extraction succeed.

## Maintained Docker full build

The root `Dockerfile` is an additive public-only Ubuntu26.04 route, not a
replacement build graph. It calls the same selected-venv
`tools/build.py --target all`; direct-host provisioning and smaller targets
below remain unchanged. Each native producer builds all eight JNI/native
platforms and the three iOS slices, Java JARs, Android AAR, both browser modes,
Python wheels and sdist, Swing and Flutter. The six Rust/C/C++ desktop product
variants span macOS, Linux and Windows; only the frozen Qt app is Linux
producer-local. This route does not build a frozen macOS app or independent
examples, and does not set up mobile application SDKs or Gradle.

### Build and install into this checkout

```sh
python3 tools/build.py --docker   # Docker with Buildx
python3 tools/build.py --podman  # Podman
python3 tools/build.py --docker --suite all
```

Choose one engine. Its active backend (including a compatible Docker Desktop
or Podman Machine Linux VM), not the client process, selects `linux/amd64` or
`linux/arm64`. Neither command requests whole-image emulation. Host Python
needs `compression.zstd` (Python3.14) or the `zstd` CLI on `PATH` for Python3.12/3.13.
The commands do not install host dependencies or configure engine connections.
Omit `--suite` for a build without the optional public test campaign. Use the
same [selectors as `tools/test.py`](testing.md#docker-functional-builds) to run
tests in the offline build invocation. Omit `--target` or use `--target all`;
`--native-targets`, `--no-publish`, `--rust-host-only` and `--dry-run` are
incompatible with either engine.
Pass `--serial` to either engine to build and verify products sequentially.
Otherwise, the Linux worker resolves its own CPU capacity for build overlap
and per-product verification; the installer uses the client's capacity. Any
selected suites still run after the product build, with their own scheduling.

Docker uses an invocation-owned Buildx builder and removes it without changing
the default builder. When suites are selected, that builder raises the per-step
log cap from 2 MiB to 64 MiB so long test runs can stream their final verdict.
Podman builds the matching base stage from the same `Dockerfile` and
`.dockerignore`. It provisions in one container, then uses a
temporary local image for a separate offline container that compiles, runs
any selected tests and exports the delivery. `podman cp` copies the finalized
delivery back to the client without a checkout bind mount and works with a
remote client. Podman removes its own containers and image tags, not shared
images or caches. Allow worker disk space for the temporary provisioned image
and the full build.

On success, `dist/` contains the selected products, `README.md`, `LICENSE`,
`publication.json` and `barry-distribution-<version>.tar.zst`, plus any report
history in `dist/tests/`. Under the normal build/clean lock, the importer
verifies both archives, checks the exact selection against the host checkout's
source and Cargo configuration, and verifies the report when tests were requested.
It installs the proof generation at its original ID in `build/releases/` and
commits the selection by publishing `dist/publication.json` last. A conflicting
generation or test-run ID, or an incompatible checkout/configuration, fails
without replacing the previous selection. Errors before commit restore the old
products and reports; if restoration itself fails, the error names the preserved
backup. Container builds preserve prior report history; save anything else you
want to keep from the old `dist/` before a successful replacement. The raw
archive is temporary on this route.

Independent product proofs and staged copies are verified in parallel up to
the executing process's CPU count, capped by Linux affinity and quota. Shared
native/Wasm/Flutter checks and the final installation still have a barrier.

### Native worker and privilege selection

Use a native Docker/BuildKit worker matching the selected platform; `BUILDARCH`,
`TARGETARCH`, observed process architecture and `build.host_key()` must agree.
The only supported Docker platforms are `linux/amd64` and `linux/arm64`.
ARM64 instructions never redirect to an amd64 image. Source is copied into the
image and audited into a fresh case-sensitive `/workspace/project`; no host
worktree, tool tree, credential, cache or Docker socket is mounted.

From this public root on native amd64, select a new ordinary builder explicitly:

```sh
builder="barry-amd64-$(date -u +%Y%m%dT%H%M%S)"
docker buildx create --name "$builder" --driver docker-container
docker buildx build --builder "$builder" --platform linux/amd64 \
  --target artifacts --no-cache-filter provision-amd64,build-amd64 \
  --progress=plain \
  --output "type=local,dest=$PWD/build/docker-amd64" .
```

On native ARM64, create a dedicated builder without changing the default:

```sh
builder="barry-arm64-$(date -u +%Y%m%dT%H%M%S)"
docker buildx create --name "$builder" --driver docker-container \
  --buildkitd-flags '--allow-insecure-entitlement security.insecure'
docker buildx build --builder "$builder" --platform linux/arm64 \
  --allow security.insecure --target artifacts \
  --no-cache-filter provision-arm64,build-arm64 \
  --progress=plain \
  --output "type=local,dest=$PWD/build/docker-arm64" .
```

Output destinations must be fresh and outside the Docker context or under
ignored `build/`; never merge two producers. Remove only your disposable builder
when finished with `docker buildx rm "$builder"`. Do not run setup-qemu, change
Docker-VM/global binfmt handlers, or use whole-image x86 emulation as native ARM
evidence.

The ARM environment/provision/build stages alone use
`RUN --security=insecure` and require the explicit `security.insecure`
entitlement. This **is privileged BuildKit execution**, not an unprivileged
build claim. The container-only system-Python administrator installs native
Ubuntu `qemu-user` and stages authenticated Debian trixie amd64 package data
without executing foreign maintainer scripts. Ubuntu remains the build OS;
only official Android x86_64 host tools use the confined Debian runtime.
Exact package/source/index/hash/license evidence and actual Ubuntu QEMU
provenance remain with the private compatibility setup.

Each privileged RUN creates its own user/mount/PID namespace and private
user-namespace-owned `binfmt_misc` instance. It requires Linux6.7+ kernel support,
the util-linux mapping/mount options and sufficient explicit privilege; unsupported
setup fails before NDK acquisition or agreement mutation. It registers exactly
one inspectable x86_64 ELF handler with empty flags and native ARM QEMU, then
drops to UID/GID10001, clears capabilities and enables no-new-privileges before
the public command. No parent handler is disabled, changed or snapshot-substituted.
The real `android_host` inspector and unchanged two-ABI API24/16KiB child-linker
probes remain authoritative. `QEMU_LD_PREFIX` is the only QEMU override.

Outer/inner Tini forward to process groups and bound namespace teardown.
Ubuntu26's [util-linux2.41.3](https://packages.ubuntu.com/resolute/util-linux)
[unshare implementation](https://github.com/util-linux/util-linux/blob/v2.41.3/sys-utils/unshare.c)
blocks INT/TERM in its waiting parent and has no `--forward-signals` option;
[Tini process-group forwarding](https://github.com/krallin/tini/tree/v0.19.0#process-group-killing)
is therefore part of this boundary. The namespace disappears with its bounded
process tree, including failing commands. Native amd64 RUNs stay sandboxed,
need no namespace administration and set no QEMU environment.

Podman requests `--privileged` only for the two ARM64 phase containers, not for
the base build or any amd64 step. The worker must support the same private
namespace and capability checks; use a rootful Podman connection if the
rootless worker cannot provide them. The command does not elevate the client
or switch the connection. Compilation, any selected public tests and export
run in the second container with `--network=none`, including on ARM64.

### Preparation, immutable custody and cache freshness

OS installation and namespace registration are image-only administrator work.
All public pip/provision/build/test/export commands use UID/GID10001,
`HOME=/home/barry` and the selected `.venv/bin/python`. Ubuntu owns Python3.14,
Node22/npm and JDK17; there is no Python patch pin. The existing official HTTPS
resolver must admit the running canonical final CPython >=3.12.0 and retain its
exact schema2 metadata/source identity; wheel/freezer support is independently
required. `/usr/share/doc/python3.14-minimal/copyright` supplies distro Python
notice custody. Dpkg state, package copyrights and common-license texts remain
available; no new Docker-specific Python resolver bypasses existing checks.

The no-recommends OS install explicitly includes `libatk-wrapper-java-jni`:
Ubuntu's JDK runtime inventory contains the accessibility bridge symlink, whose
native target is required for complete runtime authentication. Missing libraries
remain errors; the container does not relax the Java inventory.

The common root setup installs browser OS libraries through the maintained
locked Playwright CLI in disposable storage. `environment` explicitly installs
the editable Python distributions and complete native/browser closure, then
records it. Only `developer` adds the documented ML and independent reader
dependencies during online preparation; installation errors are setup errors,
not test results. `provision` explicitly refreshes current-worker/kernel browser
custody with `tools/provision_native.py --scope all --record --browser`.
`tools/browser_runtime_pins.json` stays byte-identical; observations go only to
`.tools/browser-runtime/receipt.json`. Prepared-command
`<output-filename>.receipts/browser-runtime.json` snapshots remain byte-exact
and separate from that live receipt. Another architecture/kernel's receipt
cannot authorize launch, and replacing the live receipt cannot refresh old
prepared commands. Malformed receipts are preserved for explicit resolution,
never automatically overwritten.

The direct Buildx commands above force fresh `provision-ARCH,build-ARCH` stages
so kernel custody and tests cannot be satisfied by old layers. Cache only
same-architecture environment layers, never mounted/shared venvs, node_modules,
tools or receipts across architectures. The usable `base` and `environment`
targets finish as barry. A deliberate OS refresh invalidates `base-common`,
`base-ARCH` and all downstream stages. Python runtime/source-pack drift or a
schema1 pack requires a fresh `environment-ARCH` rebuild, preserving the old
layers/packs; do not rewrite a pack to fit the interpreter.
Podman provisions anew for every invocation; only the shared base can be cached.

During `base-common` setup, the administrator installs native `llvm-23`
from the signed apt.llvm.org Resolute repository with a repository-scoped key.
Container provisioning records the installed `/usr/bin/llvm-lipo-23` and its
dependencies; it does not download or compile LLVM.

For these explicit refreshes, replace the build command's cache filter (with
`ARCH=amd64` or `ARCH=arm64` matching its native worker):

```sh
# Fresh Python acquisition pack/environment, preserving old cached layers:
--no-cache-filter "environment-$ARCH,provision-$ARCH,build-$ARCH"
# Deliberate OS package refresh, then rebuild every architecture-specific phase:
--no-cache-filter "base-common,base-$ARCH,environment-$ARCH,provision-$ARCH,build-$ARCH"
```

Audited source membership, bytes and modes are captured before editable
installation in `build/container-source-before.json`, checked after preparation
and checked again after build/tests/export. Maintained recipes are not
machine-observation stores. The combined build, test and export RUN uses
`--network=none`, offline Cargo/pip/npm and unset Apple SDK overrides. The offline fence must
prove Unix IPC and loopback work while external TEST-NET connections are
immediately denied; evidence is `build/offline-fence.json`. The namespace adapter
does not attach another network namespace or require ptrace.

### Tests, artifacts and consumption

Both engines build the full matrix and verify the publication even without a
test request. A selected suite runs once against the freshly compiled checkout,
in the same offline invocation as compilation. `all` runs unit, generated and
integration, including generated Rust/C/ctypes/Java and both Wasm consumers and
mandatory named cases. It excludes developer and quality campaigns.

The checkout commands stream test output and report the verdict and report
location. Open `dist/tests/<run-id>/test-results.html` for phase timings,
diagnostics and rerun commands. On a failed suite (exit 1) or runner error
(exit 2), only diagnostics are installed; the previous release stays selected.
See [container test reports and selectors](testing.md#docker-functional-builds).

For direct Buildx, pass a JSON selector array, for example
`--build-arg 'TEST_SUITES_JSON=["all"]'`; omitting it is equivalent to `[]`.
Keep the matching native builder/platform, its ARM-only entitlement where
applicable, and the two-stage cache filter from the commands above.
The default `artifacts` target exports only the release archive pair and fails
if a requested suite prevents release export. To retrieve detached reports,
use `--target delivery` instead: it exports the archive pair alone for build-only,
the pair plus `tests/` for a passing suite, or `tests/` alone for a failed suite
or suite error. A successful `delivery` transport is **not** a passing verdict;
use the checkout installer (`tools/build.py --docker` or `--podman`) for automatic
verification and the suite's exit status. No target reruns tests to gate a release.
The wrapper's opt-in `--snapshot-output DIR` uses verified archive transport
even after a completed failed suite. It retains only the consumer archive and
detached diagnostics, without installing a release. Direct `--target artifacts`
does not accept snapshot mode.

The version of both archives comes from the authenticated publication:

| Download | Contents |
| --- | --- |
| `barry-distribution-<version>.tar.zst` | Selected products, `README.md` and `LICENSE` at archive root; also `test-results.html` at the root when a suite passes. No root `publication.json`. |
| `barry-distribution-raw-<version>.tar.zst` | Selected products, `README.md`, `LICENSE` and `publication.json` under `dist/`; the single generation under `build/releases/<generation>/`, with both Wasm proof trees and matching `README.md`, `LICENSE` and `publication.json`; and `build/container-build.json`. No enclosing checkout directory. |

The root `LICENSE` in the consumer archive and `dist/LICENSE` in the raw archive
both match the checkout grant.
Barry source code and binaries are MIT-licensed; bundled third-party components
retain their own licenses and notices.

The raw archive's `build/container-build.json` uses schema 2 and records the
actual `host`, exact `publication_sha256`, requested `suites` array,
`attempt_sha256` (null for build-only), and `qualification:false`. The
staged release is still authenticated in a fresh process with staged tools and
custody before export. The raw archive contains no test reports. It
contains the proof closure, not a source or test replay workspace: it excludes
the checkout, installed tools, caches and logs. Product notices remain included,
and the frozen Qt GUI matches the producer's Linux architecture. Keep downloads
from different producers separate rather than merging their products.

For product-only consumption of a download from a trusted source, extract the
product archive into a new directory and read its `README.md`:

```sh
archive=/absolute/path/to/barry-distribution-VERSION.tar.zst  # use the delivered version
extracted=$(mktemp -d)
tar --zstd -xpf "$archive" -C "$extracted"
```

Product-only extraction does not install a verified workspace selection. Do
not extract raw over an existing checkout. Workspace installation and CI
compare the consumer archive's products to raw `dist/` minus `dist/publication.json`,
verify the root HTML against the detached attempt when a suite was requested,
and authenticate the raw proof closure and license before selecting it.

Receipts are unsigned consistency evidence, not publisher signatures. Full
native acceptance additionally consumes the wheel/C self-test and displayed
frozen GUI on the matching native base/environment without producer tool
installations; merely configuring Docker is not that evidence. Preserve the
GUI's unchanged schema2 `notices/upstream/manifest.json`, installed exact Python
version, required versions, resolved pins and adjacent metadata. This output is
not the full loadable source-acquisition pack and does not claim source archives
were shipped or acquired merely from retrieval instructions.

The `Docker full build` workflow uses one native x86_64 `ubuntu-26.04` runner
for PRs, pushes to any branch except `gh-pages`, and manual dispatch. It runs
`tools/build.py --docker --suite all-small --snapshot-output DIR`, which runs
the unit, generated-data, and integration tests with reduced decoder smoke.
The workflow uploads the consumer snapshot on a passing or failed suite, with
the compact UTC timestamp and short commit hash in both names and `-testsFailed`
on failure. It uploads diagnostics alone on an incomplete suite, then enforces
the original verdict.
The existing manual authorized-input direct-host and Linux-to-Apple consumers
remain unchanged. Distro ownership
and upstream notice packs do **not** clear Apple declaration rights or
Qt/PySide/FFmpeg corresponding-source/replacement obligations; all
[licensing holds](#licensing-and-authorization-boundaries) still apply.

## Explicit provisioning

### Build prerequisites

- **Producer:** macOS arm64 or case-sensitive glibc Linux x86_64/arm64. Intel
  macOS, Rosetta producer processes and Windows are not supported producers.
- **Host tools:** Python 3.12+ with venv and pip, and C11/C++17-capable `cc`/`c++`
  (or `CC`/`CXX`). Independent C/C++ examples also need CMake 3.20+.
- **iOS slices (`ios`, `native`, `flutter`, `all`):** install native
  [llvm-lipo 23.1.1+ with AArch64 and X86 support](#installing-llvm-lipo-for-ios-builds)
  before provisioning. Barry does not install or compile LLVM.
- **Java and Android:** one JDK 17+ for compiling, strict doclint and runtime
  checks. Java 8 is the bytecode/API target, not a second JDK. See
  [JDK and Android NDK discovery](#jdk-and-android-ndk-discovery). Mac arm64 must
  be able to execute the NDK's `darwin-x86_64` tools; Linux arm64 needs the
  [confined Android host-tool setup](#official-android-tools-on-linux-arm64)
  before NDK or agreement changes. The full Android SDK/Gradle and authorized
  Xcode/Apple SDK, signing and runtime inputs are separate app-consumer needs.
- **Wasm and Flutter:** stable Node 20.0.0+ (a maintained LTS is recommended)
  and compatible npm for explicit package provisioning. Already-provisioned
  offline builds do not need npm. Node packages browser glue; it is not a
  scanner runtime dependency. See [browser custody](#browser-custody) for
  discovery, reprovisioning and Playwright engines; actual browser execution
  additionally needs appropriate host libraries.
- **Frozen Qt (`desktop`, `all`):** the selected interpreter's exact upstream
  [source and notice closure and desktop libraries](#desktop-os-notice-and-source-inputs).
  Provisioning resolves official final CPython releases >=3.12.0 without
  per-patch pins; compatible freezer and dependency wheels are separately
  required. macOS also needs `codesign`. Displayed Linux tests require a display
  or Xvfb with xauth. [Licensing holds](#licensing-and-authorization-boundaries)
  are not cleared by notice acquisition.
- **Pinned tools:** use [scoped provisioning](#scoped-provisioning-and-tool-custody)
  for Rust and threaded Wasm toolchains, native cross-tools, Maven and Python
  packaging. The [test prerequisites](testing.md#explicit-prerequisites) also
  cover GUI/Node unit dependencies and the writers supplied through `.[dev]`.

### Setup and complete build

The following clean-checkout sequence assumes all administrator-managed OS and
authorized inputs are already installed. Replace the absolute paths. Before
`all`, also complete the [desktop inputs](#desktop-os-notice-and-source-inputs)
and [licensing review](#licensing-and-authorization-boundaries) below.

```sh
# Explicit source install; use a Python patch release supported by the GUI pack.
/absolute/python3.12.3/bin/python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=zint-bindings -e '.[dev]' -e ./apps/barry-python-gui
# Optional override if automatic JDK discovery does not select the one you want:
# export JAVA_HOME=/absolute/build-jdk17-or-newer
# Where needed, prepare this schema1 manifest before freezing:
# export BARRY_DESKTOP_SYSTEM_NOTICES=/absolute/system-notices.json
# Linux arm64 Android selections only, after independent administrator setup:
# export QEMU_LD_PREFIX=/absolute/confined-x86-runtime
# export BARRY_ANDROID_HOST_PROVENANCE=/absolute/android-host-source-provenance.json

# Explicit acquisition of other tools; the required NDK may also bootstrap at build entry.
.venv/bin/python tools/provision_native.py --scope all
# Optional offline NDK archive input: --ndk-archive /absolute/android-ndk-r27c-HOST.zip
.venv/bin/python tools/provision_native.py --browser

# Offline source audit and build; Android alone may perform required NDK setup.
.venv/bin/python tools/check_release.py
.venv/bin/python tools/build.py --target all
```

Run functional tests separately using the [suite runner](testing.md#suite-runner).
For only the Flutter path package:

```sh
.venv/bin/python tools/provision_native.py --scope flutter
.venv/bin/python tools/build.py --target flutter
```

Assembly needs native and Wasm producer tools, not Flutter, Xcode, CocoaPods,
a JDK or Qt. The [detached Flutter consumer](../tools/consumers/README.md#detached-flutter-app)
uses its own provisioned Flutter SDK.

For an environment with all dependencies and packaging tools already provisioned,
refresh both editable distributions explicitly offline:

```sh
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation \
  -e . -e ./apps/barry-python-gui
```

Use the selected virtualenv interpreter. Editable refresh is contributor setup,
not a build/test action; do not inject runtime sources into `PYTHONPATH`.
See the [source guide](source-guide.md) for the editable layout.
For setup failures, see [browser custody](#browser-custody) and
[desktop notice acquisition](#desktop-os-notice-and-source-inputs).

### JDK and Android NDK discovery

Java setup/build uses `JAVA_HOME` when set; an invalid override fails without
PATH fallback. Otherwise it follows symlinks from `javac`, then `java` on PATH,
and selects the first home with a JDK `release` file and both `bin/java` and
`bin/javac`. If PATH only exposes macOS launcher stubs, discovery falls back
to `/usr/libexec/java_home -F` and checks the returned home for the same files.
All build tools, including Maven, use the selected home. JDK17+ remains
required. Set `JAVA_HOME` explicitly if discovery fails or selects a different
JDK than you want. Discovery installs nothing.

Installed-tool inventories retain symlink identities and hash resolved regular
targets when present. Distribution JDK `lib/src.zip` links may point into an
uninstalled optional source package; provisioning records those dangling links
without requiring that package. Required compiler/runtime files remain required.

Android-selected build and provisioning commands reuse NDK27.2.12479018 (r27c)
or acquire the SHA256-pinned official host archive. NDK selection prefers a
suitable `ANDROID_NDK_HOME` or `ANDROID_NDK_ROOT`,
then `ndk/27.2.12479018` under existing `ANDROID_HOME`, `ANDROID_SDK_ROOT` or
Android Studio default SDK roots (`~/Library/Android/sdk`, `~/Android/Sdk`),
then `.tools/native/android-ndk` or `.tools/native/android-ndk-27.2.12479018`.
Incompatible candidates are reported and preserved, even an explicit older NDK.
Acquisition uses the separate versioned cache, with an exclusive setup lock,
post-lock recheck, SHA256 verification before safe extraction, required host-tool
validation and atomic publication into an absent destination. Conflicts and
symlink destinations fail without overwrite. `--ndk-archive` remains an optional
authenticated offline input. Do not share case-insensitive caches with Linux.

Only the pinned package's `android-sdk-license` reference is accepted. Official
repository metadata is checked against pinned raw and SDK-normalized text hashes
and cached for offline reuse. SDK `TrimStringAdapter` normalization precedes SHA1:
the acceptance is `24333f8a63b6825ea9c5514f83c2829b004d1fee`, not the raw XML-text hash.
Acceptance appends only a missing matching token under the setup lock, preserving
all prior entries, in the selected SDK root's `licenses` directory or otherwise
`.tools/native/licenses`. No blanket `sdkmanager --licenses` runs. Authenticated
reuse stays offline and adds no duplicate entry. Read-only authentication and
non-Android selections neither acquire nor accept. Receipt continuation records
the selected NDK/agreement facts, preserves previous locks and refuses unrelated
tool drift; old Java8 installation dependencies are not carried into new receipts.
An already matching SDK acceptance also reuses the bundled pinned official
package/license facts offline when no repository metadata cache exists.

### Official Android tools on Linux arm64

The full matrix uses native ARM64 Rust/Cargo, Zig0.14.1, cargo-zigbuild0.20.1,
official LLVM-MinGW20261104/UCRT Linux-aarch64 and installed native llvm-lipo
23.1.1+ (both AArch64 and X86 readers). Python/JDK17+/Node/Qt/Pillow/FFmpeg and Chromium,
Firefox and WebKit must also be native ARM64. The same eleven target slices,
eight JNI products, Java8-compatible bytecode, glibc2.17/UCRT/deployment floors,
API24/16KiB audits and Linux ARM64 Cortex-A53 erratum proof apply on every host.
Apple library compilation remains SDK-free. This is not an x86 container
relabeled ARM64, a replacement Android compiler or an ARM64-flavored NDK.

Google's pinned official r27c Linux archive is x86_64-hosted on both Linux
producers. Its hash, revision and internal `linux-x86_64` directory remain
unchanged. An administrator must independently prepare all of the following
**before** Android-selected provisioning or building:

1. Native ARM64 QEMU linux-user capable of executing x86_64 ELF programs, with
   its exact binary/native dependencies, actual version, source provenance and
   applicable licenses available for read-only custody.
2. Enabled kernel `binfmt_misc` and an enabled x86_64 ELF handler whose actual
   magic/mask and interpreter select that inspectable QEMU binary. Use **empty
   flags**: `F` hides a cached interpreter inode from path-based authentication,
   and `P`, `O` and `C` change argv/file/credential semantics. A handler name,
   executable permission bit or manually prefixed QEMU command is not enough.
3. A dedicated x86_64 runtime root containing `lib64/ld-linux-x86-64.so.2`,
   x86_64 libc and all required loader dependencies. Set the standard
   `QEMU_LD_PREFIX` to its absolute root. Every symlink must be relative and
   resolve inside that closure; do not point it at `/`, a shared host root,
   arbitrary system libraries or a moving container filesystem.
4. An absolute `BARRY_ANDROID_HOST_PROVENANCE` JSON file, recording the actual
   emulator SHA256 and source/notice evidence for both the emulator and runtime:

```json
{
  "emulator": {
    "sha256": "actual emulator SHA256",
    "source_url": "https://public-source-host/exact-qemu-source",
    "notices": ["/absolute/qemu-copyright"]
  },
  "runtime": {
    "source_url": "https://public-source-host/exact-runtime-source",
    "notices": ["/absolute/confined-x86-runtime/notices/COPYING"]
  }
}
```

Use exact, publicly attributable source revisions and complete source/build/
license evidence, not merely a matching upstream version. Keep source URLs
credential-free; never retain signed download URLs in evidence. QEMU and foreign
userspace are host-only prerequisites, not Barry runtime bundle members.
Recording their notices does not imply permission to redistribute them.

Public `build.py`, `provision_native.py` and `tools/android_host.py` neither
install QEMU/userspace nor mount/register kernel handlers or run root commands.
The CI workflow has a separately named administrator prerequisite step confined
to the ephemeral ARM runner. On a contributor machine, arrange that setup
outside Barry commands; do not run public provisioning as root.
No other `QEMU_*` variables are allowed: loader/debug/guest-environment overrides
would change the authenticated execution environment. The selected prefix is
propagated to Android tools, not used to select native ARM64 tools.

`tools/android_host.py` inspects the actual handler, interpreter, native
dependencies, version, runtime membership/bytes/internal symlinks, source/
license evidence and execution environment. Explicit Android preflight executes
both unchanged NDK API24 drivers by real path and compiles/links fresh disposable
probes for both ABIs, including child LLD execution and API24/16KiB ELF audits.
Version-only success cannot replace this proof. The app consumer also exercises
the actual SDK CMake, Ninja, zipalign and cached AGP aapt2 before staging;
Gradle and JDK remain native ARM64. SDK/cache tools are never rewritten.

Missing or drifted compatibility prerequisites fail before NDK acquisition,
agreement mutation, Barry compilation or publication. Non-Android selections
(`rust`, `desktop`, `wasm`, `python`, `ios`, or non-Android native subsets) do not
require compatibility setup. Full `native`, `java`, `android` and `all` do.
Offline reuse authenticates the same compatibility custody; NDK receipt
continuation and retained scopes cannot bless unrelated tool/runtime drift.
Per-Android product `host_execution` provenance distinguishes direct execution
from QEMU, binds the producer and inventoried emulator/runtime/configuration
identities, and remains portable without accessing producer paths.
All host observations remain in ignored local receipts or run evidence, never
tracked target/tool/browser recipes. Maintained inputs stay immutable.

### Scoped provisioning and tool custody

Smaller explicit actions are independent; choose only the required scope:

```sh
.venv/bin/python tools/provision_native.py --scope rust
.venv/bin/python tools/provision_native.py --scope rust-host-only
.venv/bin/python tools/provision_native.py --scope python
# Reauthenticate an installed native closure without acquisition:
.venv/bin/python tools/provision_native.py --scope native --record
```

Scopes are `rust`, `rust-host-only`, `native`, `java`, `wasm`, `flutter`, `python`,
`desktop`, `ios`, `android`, `all` (use `java` for `java-gui`). `rust` provisions
the six desktop cross-targets; `rust-host-only` provisions only the producer ABI.
Neither needs Java, Android, iOS or browser tools. `ios` needs the three stds and
native llvm-lipo, not a JDK/browser/NDK/Apple SDK. `android` needs two NDK targets
and Java compilation, not foreign desktop libraries or Gradle. `python` provisions six desktop native
targets and Python packaging tools: build1.3.0, setuptools84.1.0, packaging25.0
and pyproject-hooks1.2.0 from the pinned wheel URLs/SHA256 in
`tools/native-provision.json`. It does not need JDK, Qt or a mobile SDK.
`desktop` retains the pinned GUI closure. Explicit `--install-tools`, `--rust-std`, `--python`,
`--maven` actions remain available; normal builds invoke none of them.
`--scope SCOPE --record` authenticates already installed inputs without
acquisition unless another acquisition action is explicitly added.

Barry's own artifacts installed into the configured Maven repository under
`de/firehead/barry/` are build outputs, not provisioning inputs. Third-party
Maven inputs remain authenticated. If Android setup reports drift from a
previous provisioning run after updating the build tools, refresh the installed
Android prerequisite receipt offline with
`.venv/bin/python tools/provision_native.py --scope android --record`.
Do not delete `.tools/`; the refresh retains the previous receipt as evidence.

| Input | Local default or selection | Explicit override |
| --- | --- | --- |
| Rust/stds | `.tools/rustup`, pinned1.99.1 and nightly-2026-10-23 | `RUSTUP_HOME` |
| Cargo cache | `.tools/cargo` | `CARGO_HOME` |
| Zig0.14.1 | `.tools/native/zig/zig` | `BARRY_ZIG` |
| cargo-zigbuild0.20.1 | `.tools/native/bin/cargo-zigbuild` | `BARRY_CARGO_ZIGBUILD` |
| LLVM-MinGW20261104 | `.tools/native/llvm-mingw` | `BARRY_LLVM_MINGW` |
| Android NDK27.2 | suitable SDK install or `.tools/native/android-ndk-27.2.12479018` | `ANDROID_NDK_HOME` candidate |
| Native llvm-lipo 23.1.1+ | exact selection in the lock; explicit provisioning discovers PATH then Homebrew candidates | `BARRY_LLVM_LIPO` |
| Maven3.10.0 | `.tools/native/maven/bin/mvn` | `BARRY_MAVEN` |
| Maven repository | `.tools/maven/repository` | `BARRY_MAVEN_REPOSITORY` |
| JDK17+ | resolved PATH `javac`, then `java`; macOS system lookup if neither identifies a JDK | `JAVA_HOME` |
| Node20.0.0+ | installed stable executable on PATH | optional `BARRY_NODE` |
| Native tool lock | `.tools/native/provisioned.json` | `BARRY_NATIVE_TOOL_LOCK` |
| Browser recipe (tracked) | `tools/browser_runtime_pins.json` (schema3) | none |
| Browser receipt (ignored) | `.tools/browser-runtime/receipt.json` (schema1, closure2) | none |

### Installing llvm-lipo for iOS builds

Any build that includes iOS (`ios`, default `native` and `all`) needs native
llvm-lipo **23.1.1 or newer** with AArch64 and X86 support. This is a minimum,
not a patch/major pin. NDK LLVM18 cannot read the LLVM23-bearing Rust objects.
Java, Android and native subsets without iOS do not need llvm-lipo.
Install it yourself; Barry never acquires, builds or upgrades LLVM or changes
global PATH. On native macOS arm64 (or a supported Linux host using Homebrew):

```sh
brew install llvm
export BARRY_LLVM_LIPO="$(brew --prefix llvm)/bin/llvm-lipo"
```

For Debian/Ubuntu `amd64` or `arm64`, confirm your actual codename has a signed
LLVM23 repository in the [official apt.llvm.org listings](https://apt.llvm.org/).
Example signed-by setup (requires `curl` and GnuPG; do not substitute an
incompatible codename or disable APT signature verification):

```sh
(
  set -eu
  . /etc/os-release
  codename=${VERSION_CODENAME:?Set this to the actual distribution codename}
  keydir=$(mktemp -d)
  trap 'rm -f "$keydir/source.asc" "$keydir/keyring.gpg"; rmdir "$keydir"' EXIT
  curl --fail --silent --show-error https://apt.llvm.org/llvm-snapshot.gpg.key -o "$keydir/source.asc"
  primary=$(gpg --batch --show-keys --with-colons "$keydir/source.asc" |
    awk -F: '$1 == "pub" { primary = 1; next } $1 == "fpr" && primary { print $10; primary = 0 }')
  test "$primary" = 6084F3CF814B57C1CF12EFD515CF4D18AF4F7421
  gpg --batch --dearmor --output "$keydir/keyring.gpg" "$keydir/source.asc"
  sudo install -m 0644 "$keydir/keyring.gpg" /usr/share/keyrings/llvm-archive-keyring.gpg
  printf 'deb [signed-by=/usr/share/keyrings/llvm-archive-keyring.gpg] https://apt.llvm.org/%s/ llvm-toolchain-%s-23 main\n' \
    "$codename" "$codename" | sudo tee /etc/apt/sources.list.d/llvm-23.list >/dev/null
  sudo apt-get update
  sudo apt-get install --no-install-recommends llvm-23
)
export BARRY_LLVM_LIPO=/usr/bin/llvm-lipo-23
```

An explicit `BARRY_LLVM_LIPO` is authoritative; an invalid choice never falls
back. Without it, explicit provisioning searches PATH `llvm-lipo`, then
versioned `llvm-lipo-N` in descending numeric order, then Homebrew. Recognized
Homebrew and dpkg installations supply package ownership evidence automatically.
For other installations (including a compatible independent source build)
also set `BARRY_LLVM_LIPO_PROVENANCE` to a file with the exact executable SHA256,
an HTTPS source URL and absolute notice paths. Explicit evidence, when provided,
must be valid even for a package-owned tool.

Explicit provisioning authenticates native architecture, installed bytes,
dependency/package/notice facts and a create/list/thin roundtrip for both
architectures; the real iOS build additionally validates Rust archive slices.
After a compatible upgrade, reprovision the relevant scope before building
again. Offline builds keep using the locked, exact compatible executable and
dependency bytes, not a newly discovered package. Nothing from this host tool
is linked into the delivered Barry binaries.

### Browser custody

Node is discovered on PATH unless `BARRY_NODE` selects an explicit executable.
An invalid override fails without fallback. Upgrading Node requires explicit
browser reprovisioning and fresh prepared commands.

Browser preparation reads the shared schema3 Playwright/engine recipe and records a single current-host schema1 receipt under `.tools/browser-runtime/receipt.json`. Its `recipe` SHA256/size binds the recipe's exact bytes; `closure` retains `closure_version: 2`, actual Node version/executable/library/OS facts, npm packages and complete engine identities. No installed hashes, absolute paths or OS identities are written back to the tracked recipe. The shared Node floor and upstream artifact checksums remain in `tools/native-provision.json`; npm/Cargo lockfiles remain authoritative and unchanged by preparation.

Missing, stale or wrong-host receipts fail before Node execution during offline authentication. Run `.venv/bin/python tools/provision_native.py --browser` explicitly, then create fresh prepared commands. Only successful explicit provisioning can replace a structurally valid stale receipt; malformed or unknown-schema receipts fail without acquisition or overwrite. Preserve and resolve the invalid file before retrying explicit preparation. No old checked-in host inventory is imported, and another machine's receipt is never a fallback. If the recipe changes after a command loads it, restart the command; cached recipe choices cannot authorize changed bytes. See [browser library](browser-library.md#portable-browser-provisioning-and-authentication).

Provisioning populates the local caches before recording exact installed files,
notices, compiler/std archives and tool identities in the native tool lock.
Offline Cargo uses the root lockfile and populated Cargo cache; offline Maven
uses `.tools/maven/repository` and the pinned Maven executable. A stale/missing
cache member is an actionable provisioning failure, not permission for a build
to fetch unrelated tools. Only Android-selected entrypoints may acquire their
required pinned NDK and agreement. `--record` alone authenticates current files;
it never acquires or accepts. Overrides must select the complete compatible
closure, not just a matching version. Keep acquisition evidence and notice packs with
their authenticated tools.

Generated tests use developer-only `zint-bindings==1.2.2` (Apache-2.0) with
bundled libzint2.15.0 (BSD-3-Clause), installed through `.[dev]` above, plus the
independent source-only Model 1 QR writer under `tests/barry_testdata`.
The binary-only selection avoids an unexpected source compilation; if no wheel
matches an unusual interpreter/platform, select a supported CPython/wheel platform.
No separate Zint source build, CLI or writer environment variables are required.
Generation authenticates installed binding/native bytes and never installs them.
The writer is not a Barry production/runtime dependency.

## Immutable maintained inputs

The documented default installation, preparation, build and test sequence must
leave maintained source membership, contents and executable modes unchanged.
Portable dependency choices, locks, engine revisions and authoritative upstream
artifact checksums are maintained inputs, not generated installed inventories.
Host observations belong in ignored installation receipts; generated products,
controls and test results stay in existing build/output roots. This does not
authorize resetting user edits, hiding tracked changes or weakening hashes.

Source archives and sdists include the deterministic browser recipe and omit
`.tools/`, local receipts and installed dependencies. CI uses the existing public
source auditor to compare source membership, SHA256/size and modes before setup,
after explicit provisioning and after build/test execution, including exported
sources without Git metadata. Ignored receipts/output are outside that inventory.
The existing Android-only NDK/agreement bootstrap exception remains unchanged;
it does not permit browser or unrelated dependency acquisition during builds.
Exact official Python source/notice acquisition and offline replay also remain
unchanged; browser receipt migration does not replace or repair Python packs.

## Native linker boundaries

Linux x86_64 and ARM64 use the pinned Zig glibc 2.17 link target. Their build
receipts record the incoming and effective link commands and diagnostics. The
launcher drops only Zig's ignored `-Wl,-O1`; compiler optimization flags are
unchanged. The ARM64 receipt also identifies the final Cortex-A53 erratum-fixing
link, not the unpublished intermediate.

The macOS library contract excludes Apple SDK declarations. Both architectures
use pinned Zig/cargo-zigbuild and target macOS 11 explicitly. Shared outputs must
declare `@rpath/libbarry.dylib`, use two-level imports, have no embedded RPATH,
and retain that deployment floor.

An empty outer `SDKROOT` is cargo-zigbuild's no-SDK sentinel, not proof about its
linker process. On the observed macOS producer, pinned rustc instead provided
an Xcode SDK to the linker for both architectures. Do not treat those links as
SDK-free evidence. Qualifying a replacement requires child process and file
traces that prove which declarations were used.

iOS compile-only commands remove `SDKROOT` and build `staticlib` with
precompiled stds, `--no-default-features --features c-abi` and the original
deployment minima. LLVM lipo and Python plist packaging produce the XCFramework.

Final macOS/iOS application links may separately use authorized Apple SDKs. They must not replace the SDK-free Barry libraries under test. System allocator/thread/clock/math/TLS/unwinder implementations remain operating-system responsibilities, not Barry-provided replacements or unresolved-import bypasses. Toolchain declaration licensing is distinct from source export; see [licensing](licensing.md).

## Library release version

Barry's public library releases start at `1.0.0`. Every product selected by
one build shares the `major.minor.patch` version in `[workspace.package]` in
`Cargo.toml`. From the public project root, maintainers use:

```sh
python3 tools/release_version.py check
python3 tools/release_version.py set X.Y.Z  # Replace X.Y.Z with the chosen version.
```

Choose a major increment for an incompatible public change, a minor increment
for backward-compatible additions, and a patch increment for compatible fixes.
There are no automatic increments. The `set` argument and package versions use
bare `X.Y.Z`, with no prefix or release suffix.

Before running `set`, insert `## vX.Y.Z` as the first release heading below the
`## Next` section in [CHANGELOG.md](../CHANGELOG.md). Move the notes included in
the release into that chapter and keep `Next` for later work. Use column-zero
level-two headings for `Next` and all releases. `set` refuses to write version
files if the first release heading does not match the requested version, and
never edits the changelog. `check` does not require the changelog.

`set` updates the authority and its checked ecosystem projections; it does not
tag, upload or authorize publication. A Java API change still needs explicit
review of its sealed signatures.

The release version identifies the library; a generation identifies one build
transaction. Two builds of the same release have different timestamp/UUID
generation IDs and separate proofs. Application versions and store build
counters are separate.

## Offline build graph

### Targets and outputs

Select a target with `.venv/bin/python tools/build.py --target TARGET`.
Paths below are relative to `dist/`; use its generated README for the exact
selection, license and notice paths, integration commands and library version.

| Target | Products |
| --- | --- |
| `rust` | `rust/<platform>/`: standalone `libbarry.rlib` and Rust/C/C++ controls for six desktop process ABIs; matching C libraries, headers and link settings under `native/<platform>/` |
| `native` | `native/`: eight desktop/Android C/JNI platforms plus the three-slice `ios/Barry.xcframework` and archive |
| `ios` | `native/ios/Barry.xcframework`, archive and three static slices |
| `android` | `android/barry-<version>.aar`, with two JNI ABIs and Prefab, plus `android/native/` |
| `java` | `java/{all,android,linux,macos,windows}/`: alternative runtime JARs and consumer POMs; `java/common/` holds shared sources, Javadoc and notices. The build also supplies the protocol consumer and installs all five coordinates into the configured local Maven repository. |
| `wasm` | `wasm/`: complete serial/threaded browser and worker package |
| `flutter` | `flutter/`: installable path package with seven desktop/Android shared libraries, two iOS arm64 archives, a native owner hook and the complete browser tree |
| `python` | `python/`: six macOS/Linux/Windows wheels with bundled libraries and a local source archive; matching `native/` proof inputs |
| `desktop` | `desktop/barry-python-gui.app` (macOS), or `desktop/barry-python-gui/` and its archive (Linux), bundling the host library |
| `java-gui` | `java-gui/barry-java-gui.jar` and sibling `java-gui/lib/barry-all-<version>.jar` |
| `all` | Exactly `rust`, `native`, `java`, `android`, `wasm`, `python`, `desktop`, `java-gui` and `flutter` |
| `clean` | Remove disposable compilation output and unrecorded caches; preserve sealed releases and installed dependencies |
| `clean-all` | **Destructive:** empties `build/` and `dist/`, including products, logs, receipts and generated test data. See [cleanup boundaries and dry run](#cleaning-disposable-build-state). |

```sh
.venv/bin/python tools/build.py --target rust
.venv/bin/python tools/build.py --target rust --rust-host-only
.venv/bin/python tools/build.py --target native
.venv/bin/python tools/build.py --target native --native-targets macos-arm64,ios
.venv/bin/python tools/build.py --target ios
.venv/bin/python tools/build.py --target android
.venv/bin/python tools/build.py --target java
.venv/bin/python tools/build.py --target wasm
.venv/bin/python tools/build.py --target flutter
.venv/bin/python tools/build.py --target python
.venv/bin/python tools/build.py --target desktop
.venv/bin/python tools/build.py --target java-gui
.venv/bin/python tools/build.py --target all
```

`native` defaults to eight JNI platforms plus iOS. `--native-targets` is accepted
only with `--target native`; duplicate or unknown keys fail. `rust` stages
the matching native desktop libraries before building controls for macOS, Linux
and Windows, for x86_64 and ARM64. Provision that matrix with `--scope rust`.
For producer-only development, provision `--scope rust-host-only`; the matching
build flag is valid only with standalone `--target rust`. Both Rust modes publish
`native` alongside `rust`. An explicit
`BARRY_NATIVE_RELEASE` for standalone Rust must authenticate at exactly the
requested scope; the build never picks up unrelated `dist` files.

The exact `all` selection remains `("rust", "native", "java", "android", "wasm",
"python", "desktop", "java-gui", "flutter")`; native builds before Rust in the
same transaction. It includes the full JNI matrix, three iOS slices, Android AAR,
both browser modes, Python wheels and sdist, all six Rust variants, both desktop
GUIs and Flutter package—not Flutter apps, private mobile apps or teaching examples.
Smaller selections do not inherit full-build or test prerequisites. Targets
without the browser closure need no Node/npm; Rust/native/Python do not need
a JDK or Qt. For local publication and proof paths see [products and receipts](#products-and-receipts).

Use `--no-publish` with `--target ios` or `--target android` when a local
integration consumes the fresh `build_proof` paths printed by the producer.
The build still seals and authenticates its products under `build/releases/`
but leaves `dist/` and its publication index untouched.

`flutter` alone compiles the six desktop shared libraries, Android arm64 and separate arm64 iOS device/simulator archives, plus the complete serial/threaded browser product. It selects only `dist/flutter/`, directly usable as a path dependency. It neither consumes nor updates old `dist/native/` or `dist/wasm/` directories. In `all`, Flutter embeds the verified shared outputs byte-for-byte without rebuilding those inputs. Explicit `tools/provision_native.py --scope flutter` prepares the producer tools. Flutter, consumer app links and consumer SDKs are separate; see [Flutter package use](../src/flutter/README.md) and [detached checks](../tools/consumers/README.md#detached-flutter-app).

Java requires all eight platforms; `BARRY_NATIVE_RELEASE=/absolute/sealed/native` explicitly selects a portable authenticated release instead of rebuilding it. Maven compiles, tests and builds strict Javadoc once offline. Packaging makes five alternative runtime/POM pairs (`barry-all`, `barry-android`, `barry-linux`, `barry-macos`, `barry-windows`) and installs them in the explicit local Maven repository with common sources/Javadoc. Select only one runtime. Android runs scoped offline `clean compile` and packages the AAR without replacing the Maven runtimes. Its AAR contains two JNI entries, Java8 classes, minSdk24, keep rules and Prefab2 `barry::barry`; no desktop/iOS libraries or duplicate native resources inside classes.jar.

Each Java runtime uses the library release version. Its five exported OSGi
packages are `de.firehead.barry` and its `.input`, `.input.symbologies`,
`.output` and `.symbologies` packages; `.internal` is not an export. Use a
range that admits the version in the corresponding POM and bundle manifest.
Recompile clients that used the old root enums or flat option constructors.
Reusing the same JNI generation does not make these classes interchangeable.
See the [Java install and migration guide](java-library.md).

The Java/Android consumer rules retain JNI callbacks and the reflective
`DecodingResult` initializer that registers native result assembly. The initializer's
class may still be renamed; removing its initialization can stop optimized consumers
before any scan. Verify a non-debuggable optimized release as well as minified debug
smokes: debuggable R8 builds disable optimization and obfuscation.

Provision Python packaging and the six desktop native targets with
`tools/provision_native.py --scope python`. No Android/iOS SDK, JDK or Qt is
needed. Packaging pins are build 1.3.0, setuptools 84.1.0, packaging 25.0 and
pyproject-hooks 1.2.0. `python` creates an audited source archive and a private wheel template with
`-m build --no-isolation` and `PIP_NO_INDEX=1`. It projects the six desktop
libraries and their notices into six `py3-none-<platform>` wheels. `all` reuses
its already-selected native outputs; a standalone Python build can use
`BARRY_NATIVE_RELEASE=/absolute/sealed/native` to select an authenticated
release instead of rebuilding the six libraries. The source archive still
retains public contributor inputs without compiled binaries. The wheels
install `barry`, its ctypes CLI, `py.typed` and the matching ABI16 library.
`[images]` adds codecs; the independent `barry-python-gui` distribution owns
the GUI package, entrypoint and Pillow/PySide6 requirements.

Desktop needs only the host C library and Python/Qt, not Java or a JNI matrix. macOS emits `dist/desktop/barry-python-gui.app`; Linux emits `dist/desktop/barry-python-gui/` and `dist/desktop/barry-python-gui.tar.gz`. Packaging audits actual Qt/FFmpeg members and rejects GPL/nonfree configurations; notice/source/replacement obligations remain separate from that technical audit. Native library bytes are restored after freezing and only the outer Mac app is ad-hoc signed. This is not notarization or physical-camera proof.

### Build feedback and external parallelism

Build and provisioning progress goes to stderr: stages are announced before
work, commands are shell-quoted, and `ok!` or `failed!` records the outcome.
Failures keep their original diagnostics; build command output stays in
`build/logs/<generation>/`. Stdout retains machine-readable build results.
Cached downloads are identified and authenticated rather than reported as new.

Cargo already compiles independent dependencies in parallel. Single-target
and explicitly serial builds use Cargo's default or the supplied
`CARGO_BUILD_JOBS`; explicit allocations are recorded with the commands.

```sh
CARGO_BUILD_JOBS=4 .venv/bin/python tools/build.py --target rust
.venv/bin/python tools/build.py --target all --serial
```

After preflight, `all` can overlap up to two independent product stages under
one release lock. Native and Wasm can start together; consumers wait for their
authenticated inputs, and Java/Swing reserve exclusive Maven windows. The
executing worker, including a container, determines CPU capacity. A one-CPU
worker runs serially; overlapping stages each get at most half the worker's
Cargo capacity, capped by `CARGO_BUILD_JOBS` if set. Progress on stderr identifies
each active lane. After builds finish, independent proof and staged-copy checks
can run up to the process's CPU capacity; shared-input checks and atomic
publication still have barriers. `--serial` makes both build and verification
sequential.

## Cleaning disposable build state

```sh
.venv/bin/python tools/build.py --target clean --dry-run
.venv/bin/python tools/build.py --target clean
.venv/bin/python tools/build.py --target rust # or any normal product target
```

Both cleanup targets use only Python: no compiler checks, builds, installation,
downloads, Android setup, agreement acceptance or image inference. Ordinary
`clean --dry-run` preflights its candidates and reports checkout-relative paths and logical
sizes without changing bytecode, files, locks or directories. Successful clean
reports actual removals separately from already-absent candidates; a repeated
clean is harmless. Logical bytes are not guaranteed physical/APFS space recovery.
`--dry-run` is available for `clean` and `clean-all`; `--native-targets` remains native-build-only.

| Disposable state | Exact public-root locations |
| --- | --- |
| Direct Cargo output | `target/` |
| Meta-build Maven output | Exact project directories under `build/work/<generation>/{java,android,java-gui}/maven/`; direct legacy output in `src/java/target/`, `tools/consumers/java/target/`, `apps/barry-java-gui/target/` |
| Host/native compiler caches | `build/work/<generation>/<lane>/{cargo,zig-cache,zigbuild-cache}` for `rust` and the declared desktop/Android/iOS architecture lanes (also the exact legacy `build/releases/<generation>/work/` locations) |
| Browser compiler caches | `build/work/<generation>/wasm/{serial,threads}/cargo/` (also the exact legacy release staging locations) |
| Live Python bytecode | Maintained Python/app/example/helper/test/tool source trees only; no snapshot, generated, dependency, installation or environment traversal |
| Unrecorded acquisition caches | `.tools/pip/cache/http-v2/`, `.tools/npm/cache/_cacache/`; recorded product/provisioning overlaps are refused |

Ordinary clean does not purge whole `build/`, `.cache/`, `.tools/` or arbitrary
`target/` directories. Retained material includes `dist/`, sealed release files and historical
snapshots, `build/logs/`, `build/transactions/`, proofs, receipts, failures and
every unlisted work component, including PyInstaller staging/TOCs, generated drivers, bindgen output
and packaged desktop copies. Source, model assets, `build/testdata/`, lockfiles,
both editable distributions, installed tools, Cargo/Maven registries, browser
engines, SDKs, notices, source archives and provisioning receipts are preserved.
Independent teaching examples are outside the meta-build: use their native build
tools for their own cleanup. The public cleaner never searches a parent workspace.

For an explicit full output reset, run `tools/build.py --target clean-all`
(preview with `--dry-run`). This empties both `build/` and `dist/`, including
hidden files, published artifacts, receipts, logs, generated test data and
unrecognized output. The directory roots stay; files elsewhere, including
direct `target/` output and `.tools/`, are not selected.
Back up anything you want to keep. Its `--dry-run` checks only the roots and
lock; `planned` is `null` because there is no inventory. Mutating purge reports
actual deletions from one descriptor-relative walk. It can make read-only
subdirectories owned by the caller writable for removal, without changing
file permissions or using elevated privileges. A surviving directory's mode
is restored if the purge fails.

Both mutating cleanup targets and normal meta-builds share `dist/.rust-first-build.lock`.
An existing lock is an error, including in preview: clean never removes stale
or foreign locks. **Stop direct Cargo/Maven/pip and other writers before cleaning**;
the meta-build lock cannot coordinate commands launched outside this tool.
Ordinary `clean` checks the entire batch and protected inventories before
deletion. `clean-all` validates both roots first but checks descendants as it
goes. Both refuse filesystem boundaries, nested Git metadata and special
files; symlinks inside the roots are unlinked, never followed. If `clean-all`
encounters an unsafe descendant or I/O error, it stops with the path, actual
removal counts and a nonzero exit status. Already deleted entries stay deleted.

Clean resets compilation state, not release retention. Normal product builds
already allocate fresh isolated release workspaces; retained final products are
not a compiler cache. Recipe changes make earlier source-bound receipts stale
against changed live sources; keep their historical bytes rather than rewriting
them or treating cleanup as renewed runtime/quality qualification.


## Desktop OS, notice and source inputs

Prepare these inputs before selecting `desktop` or `all`; the build is not an
administrator package installer or a corresponding-source downloader.

Shared Python runtime authentication uses `LIBDIR` and `INSTSONAME` from the
selected interpreter's `sysconfig` (`LDLIBRARY` only when `INSTSONAME` is absent).
Ubuntu's versioned runtime, such as `libpython3.14.so.1.0`, does not require an
unversioned development symlink. macOS framework runtimes retain their framework
path; a missing configured runtime remains an error.

Install Linux GUI OS dependencies explicitly before freezing, following
[Qt's Linux requirements](https://doc.qt.io/qt-6/linux-requirements.html).
For Ubuntu24.04 X11, `libxcb-icccm4` and `libxcb-keysyms1` are required in addition
to the normal X11/OpenGL libraries. Headless displayed checks also need `xvfb`
and `xauth`; `QT_QPA_PLATFORM=offscreen` unit tests do not prove an X11 launch.
Normal Barry builds never install these administrator-managed packages.

For example, on Ubuntu24.04, explicitly install the compiler/CMake and X11 Qt
runtime prerequisites before provisioning:

```sh
sudo apt-get update
sudo apt-get install --yes build-essential cmake \
  libgl1 libegl1 libopengl0 libfontconfig1 libfreetype6 libdbus-1-3 \
  libx11-xcb1 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 \
  libxcb-icccm4 libxcb-keysyms1 libxcb-image0 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 \
  libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 xvfb xauth
```

Install browser-engine OS dependencies appropriate to the pinned Playwright
release as well before browser execution; downloading engines does not install
Linux system libraries. Other distributions must use their equivalent packages.

Linux desktop tarballs retain executable permissions and relative symlinks that
resolve inside the bundle. Absolute, dangling or escaping links are rejected.
XCFramework archives keep the separate strict policy: no symlinks are allowed.

`--scope desktop` and `--scope all` explicitly install PyInstaller6.16.0,
PySide6/Qt6.12.0 and Pillow13.0.0, then acquire the version-bound upstream pack at
`.tools/desktop-notices` under the public project root automatically, without
an environment export. Optional `BARRY_DESKTOP_NOTICES` selects an alternative
absolute path for both provisioning and offline builds. That pack retains
Qt/PySide, FFmpeg, zstd and exact Python source archives and their notices.
Explicit acquisition retains official python.org Sigstore-bundle SHA256 metadata
and checks the exact release archive. It reads an HTTPS checksum, not a verified
publisher signature; unavailable/invalid metadata fails without version substitution.
Normal builds and `--scope desktop --record` stay offline. Schema1 or incomplete
packs require explicit acquisition into a fresh absolute path with
`tools/provision_desktop_notices.py --destination /absolute/fresh-pack --python-version X.Y.Z`,
then `BARRY_DESKTOP_NOTICES=/absolute/fresh-pack`; existing packs are not repaired
or overwritten. Use the actual selected interpreter's exact version.
Pack acquisition does not establish that wheel/vendor binaries correspond to
unmodified upstream sources. The actual bundled FFmpeg version/configuration and
Qt module inventory are audited; GPL/nonfree codec configurations and forbidden
optional modules fail.

Linux dpkg owners need their exact installed package metadata, copyright files
and referenced common-license texts available offline. macOS Homebrew owners
need the audited package version's Cellar notices, recipe, installation receipt,
source SBOM and configuration files. The currently audited owners are
Python3.14.8, OpenSSL3.6.5, mpdecimal4.0.1 and zstd1.5.7_1. Homebrew zstd's
incorporated MIT notices use the pinned archive already retained at
`.tools/desktop-notices/zstd/v1.5.7.tar.gz` (or the selected notice pack's
`zstd/v1.5.7.tar.gz`); an explicit absolute `BARRY_DESKTOP_ZSTD_SOURCE_ARCHIVE`
can select the same authenticated bytes.
Other Homebrew versions need the collector's supported audit extended;
an explicit manifest cannot override actual Homebrew ownership. Non-Homebrew
owners use an explicit matching manifest, never basename-based attribution.

For non-dpkg/non-Homebrew/vendor native inputs, supply an absolute
`BARRY_DESKTOP_SYSTEM_NOTICES` JSON manifest before the offline build:

```json
{
  "schema": 1,
  "libraries": [
    {"path": "/absolute/libvendor.so", "sha256": "EXACT_SHA256", "size": 123,
     "owner": "vendor:exact-version"}
  ],
  "owners": {
    "vendor:exact-version": {
      "metadata": {"version": "exact-version", "source": "exact source provenance"},
      "source_instructions": "Corresponding source, patches, build and replacement instructions",
      "notices": [
        {"path": "/absolute/COPYING", "sha256": "EXACT_SHA256", "size": 456}
      ]
    }
  }
}
```

Use actual resolved library bytes, sizes and complete applicable notices, including
incorporated source-header attributions; the illustrative hashes above are not
valid inputs. Every supplied record is authenticated, even if not selected.
Unknown or ambiguous ownership fails. Detailed collector contracts are in
`tools/desktop_linux_licenses.py` and `tools/desktop_macos_licenses.py`; see
[GUI distribution](gui-distribution.md) for exact source, notice and replacement
obligations. A real display, desktop permissions and camera hardware are separate
runtime prerequisites. The macOS app's ad-hoc signature is not notarization.

## Licensing and authorization boundaries

Review [licensing](licensing.md#external-components-and-unresolved-review) before
the full build and resolve external rights before any binary redistribution.
Tool acquisition hashes, compiled-product audits and the local `publication.json`
do not grant SDK/dependency redistribution rights. In particular, Zig0.14.1's
unmarked Apple `libSystem.tbd` and cargo-zigbuild0.20.1's embedded iconv/charset
declarations retain an unresolved path-specific rights review. Neighboring
APSL/BSD notices and Zig's MIT grant do not clear those files.

Frozen Qt/PySide/FFmpeg binaries also require the exact producer source, patches
and configuration, applicable notices, usable replacement/relinking and any
required installation information. Upstream pack version equality is explicitly
not proof of binary/source correspondence; copying notices alone is insufficient.
Retain the shared-library replacement mechanism and do not prohibit LGPL-permitted
debugging/reverse engineering. These legal holds are not waived by a successful
local build, source export audit or technical module/license inspection. Apple
SDKs, unrelated Android SDK packages and final device-signing permissions remain
separately authorized inputs. The required pinned NDK agreement is the only
automatic acceptance exception, not a redistribution grant.

## Products and receipts

Each invocation takes a dist lock and stages exclusive final results under
`build/releases/<generation>/`. Work, logs and publication transactions are
private sibling trees under `build/`, keyed by the same generation. Publication
authenticates and stages the new generation, then replaces the selected product
paths, `dist/README.md` and `dist/LICENSE` without consulting the prior
publication or checking the prior contents. Known legacy paths for the
selected targets are retired; unrelated products remain untouched. Displaced
products stay in the transaction backup and are restored if publication fails.
`dist/publication.json` switches
last and selects only the new generation's products and proofs. Do not infer
selection from other entries left in `dist/`.

Browser prepared-command publication inventories both the portable recipe and
local receipt as runtime artifacts, with only the recipe in execution-source
identity. It exclusively creates `<output-filename>.receipts/browser-runtime.json`
beside the command JSON and verifies the byte-exact receipt copy against the
document's recorded identity. Existing output/sidecar conflicts fail without
overwrite; a failed copy cannot publish a completed command document. Deleting
or changing the live receipt invalidates old preparation even if binaries remain
unchanged. A retained sidecar is historical custody, not a replacement live receipt.

CI's per-release evidence tarballs retain `.tools/browser-runtime/receipt.json`,
`.tools/native/provisioned.json`, the tracked browser recipe, products and
build/test evidence, including the selected generation's overview, grant and
publication. Prepared snapshots remain with `build/test-runs`.
Later explicit provisioning never rewrites earlier snapshots or release evidence.
Receipt consistency and isolated metadata fixtures do not establish full-platform
build, browser execution, GUI/mobile runtime or quality qualification.

```text
dist/README.md
dist/LICENSE
dist/rust/<platform>/{libbarry.rlib,barry-consumer,barry-c-static,barry-c-shared,barry-cpp-smoke} # Windows EXEs end in .exe
dist/native/native-manifest.json
dist/native/<platform>/{shared-library,static-library,barry.h,link-settings.json,build.json,notices/}
dist/native/ios/{slices/,Barry.xcframework/,Barry.xcframework.tar.gz,build.json}
dist/android/{barry-<version>.aar,native/}
dist/java/{all,android,linux,macos,windows}/ # variant JAR and POM per directory
dist/java/common/{barry-sources.jar,barry-javadoc.jar,notices/}
dist/java/{barry-consumers.jar,lib/barry-all-<version>.jar}
dist/java-gui/{barry-java-gui.jar,lib/barry-all-<version>.jar}
dist/wasm/
dist/python/{barry_scanner-<version>-py3-none-<platform>.whl,barry_scanner-<version>.tar.gz}
dist/desktop/barry-python-gui.app/                         # macOS
dist/desktop/{barry-python-gui/,barry-python-gui.tar.gz}   # Linux
dist/publication.json
```

`<version>` is the `library_version` in the checkout or raw archive's
`dist/publication.json`; the consumer archive also states it in `README.md`.

Choose the Rust control for the consuming **process ABI**, not the producer or
physical CPU. Run it from `dist/rust/<platform>/`. The shared C control takes
`--library ABSOLUTE_PATH` before its normal options; use the matching shared
library under `dist/native/<platform>/`. Windows keeps its static archive
separate from the import libraries.

Schema 3 native manifests/receipts declare a fixed-order `target_scope` and seal
the root and per-result guides with the products. Schema 5 Rust proofs record
the producer and target scope separately and bind each executable, standalone
rlib and native sibling receipt. Other target proofs remain schema 4.
Proofs seal source/config/assets and artifacts without copying source snapshots.
The schema 3 publication selects their shared `library_version`, distinct
from its build generation ID.
Independent subsets cannot qualify a complete matrix. Portable consumption
checks recorded producer provenance and every declared member, including
notices, without opening the producer's compiler/JDK/cache paths. Local sealing
additionally rechecks live producer tools. These are unsigned consistency
records, not trusted publisher signatures or runtime qualification.

Binary audits cover Mach-O/ELF/PE/static archives, Android API24 imports and16KiB LOAD/RELRO layout, exact XCFramework membership and byte-exact simulator-slice extraction. Apple floor/undefined-import checks cannot be waived because compilation succeeded. Every declared product is audited even when a consumer requires only a subset. Preserve the complete declared release.

Windows static implementations may contain COFF references to allowlisted system DLLs. Those references must match the target machine, cannot satisfy Barry's required definitions, and never turn an import-only archive into a static implementation.

### Run the desktop applications

```sh
# Frozen Qt app on macOS:
dist/desktop/barry-python-gui.app/Contents/MacOS/barry-python-gui /absolute/image.png
# Frozen Qt app on Linux:
dist/desktop/barry-python-gui/barry-python-gui /absolute/image.png
# Swing, with its manifest-selected barry-all JAR in the sibling lib/:
"${JAVA_HOME:+$JAVA_HOME/bin/}java" --enable-native-access=ALL-UNNAMED \
  -jar dist/java-gui/barry-java-gui.jar /absolute/image.png
# Installed Qt GUI with the matching platform wheel:
.venv/bin/barry-python-gui /absolute/image.png
.venv/bin/python -m barry_gui /absolute/image.png
```

Only use `--enable-native-access=ALL-UNNAMED` on Java versions that support it;
omit it on Java 8. Keep `dist/java-gui/lib/barry-all-<version>.jar` beside the
Swing application as its manifest specifies. See the [Swing guide](java-samples.md#swing-gui)
and [Python desktop guide](python-desktop.md#editable-development-and-the-optional-qt-desktop)
for individual setup. Installed Qt use needs the separate GUI distribution and
a compatible native library; it uses the matching wheel's library unless
explicitly overridden with `BARRY_NATIVE_LIBRARY`. Opening an image does not
run inference; click **Detect** or **Find Regions** explicitly.

## Consume matching artifacts

Use the same platform's header/library and retain notices/link-settings. Before
using records, check `barry_abi_version()` = 16,
`barry_options_contract_version()` = 6 and `barry_supported_symbologies()` =
`0xfee70`. Synchronous calls borrow immutable pixels; output records are
caller-owned. Counts, alignment/nonoverlap, capacity preflight, final-row
stride, exact bytes and teardown are specified in [barry.h](../bindings/c/barry.h).
C++ consumes that C ABI rather than another decoder.

For static C/C++ linking, use the actual ordered `native_static_libs` string in the selected `link-settings.json`; do not substitute macOS libraries on Linux or silently discard Rust's thread/math/dl/unwinder requirements. Shared-library consumers need an application-relative loader policy. Windows DLL import libraries are not static implementations or extra runtime DLLs; keep allocation/free in the library that owns the handle.

Python resolves the **running process** architecture: an x86_64 interpreter
under Rosetta needs `macos-x86_64`. Install the [library wheel](python-desktop.md)
in the application environment and run `barry-backend-info --library /absolute/path/to/library`
there. This reports the selected library, platform, ABI, options contract and
capability mask without opening a scanner or loading a codec. An explicit
`NativeScanner(path=...)` takes precedence over `BARRY_NATIVE_LIBRARY`;
an invalid explicit path is an error, not permission to try another library.

For Java, install the selected variant's JAR with its matching POM;
the distributed basename (e.g. `all/barry-all.jar`) is intentionally stable.
The packaged CLI and Swing apps use `lib/barry-all-<version>.jar` at the location
declared by their manifests. The [Android picker](../examples/android/README.md)
instead consumes the selected `barry-<version>.aar` directly. CameraX and Prefab are not needed
for a Java still-image scan.

For Rust, point Cargo at the library source or unpacked crate, not a producer's
target-bound `.rlib`. For a web application, copy the **entire** browser package
to a versioned directory under your deployment base; do not select only the
entry module or mix worker/helper generations. See the [crate guide](../src/rust/README.md)
and [browser deployment guide](browser-library.md).

Add the static XCFramework to an iOS application with **Do Not Embed**, preserve `link-settings.json`, and `import Barry`. Use counted record bytes rather than NUL-terminated Swift conversion. Complete regression consumers and commands are in [iOS tooling](../tools/consumers/ios/README.md) and [Android tooling](../tools/consumers/android/README.md); independent still-image and live-camera applications are under [examples](../examples/README.md).

### Independent teaching examples

The [example index](../examples/README.md) lists each app and its minimal Barry
inputs. A compatible delivery replaces the corresponding product build. Build
and run the chosen example separately with its codec or application-tool
dependencies provisioned; no example implicitly builds or downloads a Barry
release. Android's [picker](../examples/android/README.md) uses Gradle 8.9,
AGP 8.7.3 and SDK 35. The [CameraX analyzer](../examples/android/camerax/)
has its own Gradle 9.6.0 / AGP 9.5.1 project, JDK 17, SDK 36, build-tools
36.0.0 and CameraX 1.6.2. The library's optional CameraX compile dependency
is not the application's camera runtime. The [iOS camera scanner](../examples/ios/README.md)
needs Xcode and an authorized SDK; live capture requires a rear camera, user
permission and an explicitly signed device build.

The desktop file CLIs and local pickers demonstrate explicit scanning on a
normalized image. The live examples additionally own admission, frame identity
and teardown: a deadline may return committed reads, and closing the owner
does not make old results drawable on a different image. Building an app does
not establish runtime acceptance, especially camera permission or hardware use.

## Verification

```sh
.venv/bin/python tools/test.py --suite all --publication "$PWD/dist/publication.json"
```

See [testing](testing.md) for unit/generated/integration/developer lanes, independent controls and actual browser consumers. Complete-test prerequisites are broader than any one product: the full test lane requires authenticated zint-bindings from `.[dev]`, stable Node20.0.0+, exactly provisioned browser engines/host closure, GUI test dependencies, real selected product receipts and appropriate host runtime inputs. It does not acquire dependencies or rebuild missing products. The commands above are instructions, not a claim that these checks have already passed. An ABI/API smoke or compiled mobile link is not a full quality gate. Compatible Mac/Android/iOS runtime execution, actual UI behavior, package inventories and numerical/ownership checks remain required; missing hardware/authorized SDKs must be reported as unexercised, not replaced by build claims. Neither build success nor functional generated controls authorize publication or establish physical-device, photographic, timing or general quality qualification.
