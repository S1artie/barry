# Native releases and explicit provisioning

**Integrating an existing product?** Start with the
[application routes](../README.md#use-barry-in-an-application) or the
[independent examples](../examples/README.md), not provisioning. Take one
matching local Java runtime/POM or Android AAR, a Cargo path crate, a Python
wheel with its bundled native library, or a complete deployed browser asset tree. Keep
the selected product's notices. The toolchains below are for **producing** the
library, not prerequisites for opening a scanner from a built artifact.

Run commands from this public repository root. `tools/build.py` is the single meta-build entrypoint; Cargo/cargo-zigbuild and Maven are delegated build tools, not competing full-build systems. Builds never search a parent workspace or provision unrelated dependencies. For direct-host builds, the sole automatic setup exception is the pinned NDK and its package-required agreement when Android native products are selected. Source installation, other explicit provisioning, product builds and functional tests remain separate direct-host actions. Source build success, binary inspection and actual runtime scanning are separate evidence. **Independent teaching examples are never compiled by `build.py`, including `--target all`; see [their index](../examples/README.md).** Full-build protocol/regression consumers live under `tools/consumers/`.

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

Include [barry.h](../bindings/c/barry.h) in C11 or C++17 with the target's
default packing. End any reduced `#pragma pack` scope first and remove `/Zp4`
or `-fpack-struct`. The header checks public layouts without changing your
packing state. A runtime version check cannot detect an undersized array.
`BarryBarcode` has 8-byte alignment and a 42,632-byte stride on the supported
64-bit targets. The 40-byte `BarryQRInfo` has its
physical `subtype` at offset 36, separate from version, level and mask. Native
level code `4` means `DETECTION_ONLY` (M1 only). `barry_barcode_pdf417()`
selects the `PDF417` arm for Full (variant 1), Compact (2) and Micro (3).
`barry_barcode_aztec()` returns null for null or non-Aztec input. Its pointer
borrows the active detail from your record, not from the scanner. Keep that
record alive and unchanged until you finish using the pointer.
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

Fresh tool extraction on a Linux **producer** also needs libc `renameat2`
(normally glibc 2.28+ or a backport), a kernel permitting it and a cache
filesystem supporting `RENAME_NOREPLACE`. Setup probes exclusive publication
before downloading tools. On failure, use a compatible host and filesystem,
or authenticate already installed tools with `--scope <scope> --record`.
A conflicting install is a separate error: preserve it and select a fresh
destination. This is not a new binary runtime floor: Linux consumers still
need glibc 2.17+. Quote source, virtualenv and cache paths containing spaces.

## Maintained Docker full build

The root `Dockerfile` is an additive public-only Ubuntu26.04 route, not a
replacement build graph. It calls the same selected-venv
`tools/build.py --target all`; direct-host provisioning and smaller targets
below remain unchanged. Each native producer builds all eight JNI/native
platforms and the three iOS slices, Java JARs, Android AAR, both browser modes,
Python wheels and sdist, and the Flutter package. The six Rust/C/C++ desktop
product variants span macOS, Linux and Windows. This route does not build
independent examples or set up mobile application SDKs or Gradle.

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
`publication.json`, and the individual downloads in `dist/packages/`, plus any
report history in `dist/tests/`. Under the normal build/clean lock, the importer
verifies the package set against the raw proof transport, checks the selection
against the host checkout's source and Cargo configuration, and verifies the
standalone HTML report when tests were requested.
It installs the proof generation at its original ID in `build/releases/` and
commits the selection by publishing `dist/publication.json` last. A conflicting
generation or test-run ID, or an incompatible checkout/configuration, fails
without replacing the previous selection. Errors before commit restore the old
products, downloads and reports; if restoration itself fails, the error names the preserved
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
Node22/npm and JDK17; there is no Python patch pin.

The no-recommends OS install explicitly includes `libatk-wrapper-java-jni`:
Ubuntu's JDK runtime inventory contains the accessibility bridge symlink, whose
native target is required for complete runtime authentication. Missing libraries
remain errors; the container does not relax the Java inventory.

The common root setup installs browser OS libraries through the maintained
locked Playwright CLI in disposable storage. `environment` explicitly installs
the editable Python library and complete native/browser closure, then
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
`base-ARCH` and all downstream stages. Refresh the `environment-ARCH` layer
when the Python environment changes.
Podman provisions anew for every invocation; only the shared base can be cached.

During `base-common` setup, the administrator installs native `llvm-23`
from the signed apt.llvm.org Resolute repository with a repository-scoped key.
Container provisioning records the installed `/usr/bin/llvm-lipo-23` and its
dependencies; it does not download or compile LLVM.

For these explicit refreshes, replace the build command's cache filter (with
`ARCH=amd64` or `ARCH=arm64` matching its native worker):

```sh
# Fresh Python environment, preserving old cached layers:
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
Match the output to the route and suite verdict:

| Outcome | Buildx `--target artifacts` | Buildx `--target delivery` | Verified checkout install | Detached `--snapshot-output DIR` |
| --- | --- | --- | --- | --- |
| Build only | 9 SDK tarballs, SwiftPM ZIP, overview and SHA-256 list, flat | `packages/` and internal raw transport | Products and `dist/packages/`; no new report | Requires a suite |
| Suite passes (0) | Same 12 files plus HTML report | `packages/`, internal raw transport and `tests/` | Products, `dist/packages/` and `dist/tests/<run-id>/` | `DIR/packages/` and `DIR/tests/<run-id>/` |
| Suite fails (1) | No release export | `tests/` only, unless snapshot mode also requested | New diagnostics only | Verified `DIR/packages/` marked `-testsFailed`, plus `DIR/tests/<run-id>/` |
| Suite error or incomplete (2) | No release export | `tests/` only | New diagnostics only | `DIR/tests/<run-id>/` only |

`--target artifacts` rejects snapshot mode. A successful `delivery` transport is
**not** a passing verdict. Use `tools/build.py --docker` or `--podman` for automatic
verification and the original suite exit status. No target reruns tests to gate
a release. Detached snapshots never install a release.

Start with `barry-distribution-<version>-README.md`. It links the exact
`barry-<id>-<version>.tar.zst` downloads and, for tested sets, the standalone
`barry-distribution-<version>-test-results.html`. The version comes from the
authenticated publication. Choose `rust` for the Cargo source crate and prebuilt Rust libraries,
`python` for runtime wheels, or `native` for C and C++ examples, CMake targets,
libraries, headers and the shared C self-test. Each desktop download covers all six macOS, Linux and Windows process
ABIs (`x86_64` and `arm64`). Inside the archive, choose the consuming process
ABI, including under OS translation, rather than the machine's architecture.
The six integration and source downloads remain separate: `android`, `ios`,
`java`, `wasm`, `flutter` and `python-source`.
Consumer tarballs omit producer receipts, linker logs and unpacked
`notices/toolchains/` trees.
The static C and C++ regression executables stay with the standalone Rust
product. Each opaque wheel, JAR, AAR, crate and sdist retains its original bytes.
Keep the applicable licenses and notices, including those inside dependencies.

The overview measures each archive in bytes; expanded sizes are regular-file
totals, not filesystem allocation or build space. Use the root `README.md`
for prerequisites and the first scan. `REFERENCE.md` covers integration,
independent result lifetimes, format limits, deployment and upgrades.
After the known-answer check, try your own files and the different-sized
frames in `examples/cases/`. Expected values in `examples/cases.json` are
for comparison **after** scanning, never recognition hints.

Use the Java SDK's thin application and one runtime instead of a protocol
launcher. For the protocol self-test, use the standalone Java build:
keep `java/barry-consumers.jar` with `java/lib/barry-all-<version>.jar`.
The internal raw transport retains both; the Java SDK contains neither.
Use the Android kit for the AAR, not alongside a Barry JAR. Stage application
license assets under `assets/barry/`, not `assets/barry-licenses/`.

The Rust download includes one Cargo-generated `rust/barry-<version>.crate`.
Extract it with `tar -xzf` and use the extracted directory as a Cargo `path`
dependency with `default-features = false`. Cargo builds Barry for your
target; the included `.rlib`s are for direct linking instead.

The `barry-consumer` Rust protocol and regression executable is available in
standalone builds and the internal raw transport, not in the Rust download.

The Android tarball keeps the AAR under `android/` and both standalone ABI
trees under `android/native/`, without a duplicate top-level `native/` tree.
The iOS kit contains the expanded framework once. The single-root
`barry-xcframework-<version>.zip` is the alternative SwiftPM URL download;
its listed SHA-256 is also the `swift package compute-checksum` value. The
standalone native build retains the separate slices and framework gzip.

The Flutter SDK uses `flutter/LICENSE` as its sole Barry grant. Its compact
`flutter/THIRD-PARTY-NOTICES.txt` carries the applicable third-party terms;
the full build and registry retain the source inventories. Preserve mandatory
source headers and expose the bundled terms with the application. Do not copy
individual web assets from the other package: the entry point, asset directory
hash and pubspec are specific to this view. A changed or unmapped component
requires a new review before export. This does not resolve Apple rights.

The internal `barry-distribution-raw-<version>.tar.zst` transport is not a
consumer download. Its `build/container-build.json` uses schema 3 and records the
actual `host`, exact `publication_sha256`, requested `suites` array,
`attempt_sha256` (null for build-only), `qualification:false`, and the reviewed
`flutter_obligations` mapping. The installer recomputes that mapping from the
raw products and rejects mismatched terms, exclusions or origins. The
staged release is still authenticated in a fresh process with staged tools and
custody before export. The raw archive contains no test reports. It
contains the proof closure, not a source or test replay workspace: it excludes
the checkout, installed tools, caches and logs. The complete staged product
notices remain in this internal transport.
Keep downloads from different producers separate rather than merging their products.

### Verify and extract an SDK

The 12-file build-only set is **untested**. Each archive identifies the exact
publication and original suite verdict. A failed snapshot is never a release.
The versioned `barry-distribution-<version>-SHA256SUMS` lists every other file
once, including the overview and any report. From a complete download run
`sha256sum -c "$sums"` (macOS: `shasum -a 256 -c "$sums"`), where `sums` names
that list. For a single SDK or the SwiftPM ZIP, use the matching overview's
**Verify before extraction** block from a trusted source. Set `archive` to its
exact basename. Both blocks require one exact row and compare the entire digest
before extraction. You need no sibling SDKs. A list from the same untrusted
server is not authentication: use a trusted channel or a pinned signature.

Ordinary builds do not sign. Only an authorized operator with an independently
selected key may sign the final list with OpenSSH 8.2+; put `sig` outside the
download directory. Verify **before** checking the hashes. Pin the public key's
fingerprint independently; create `/trusted/allowed_signers` from that public key
as `barry-release ssh-ed25519 <base64-public-key>`, never from the signature.

```sh
python3 tools/sign_downloads.py sign "$sums" --key /secure/release --signature "$sig"
python3 tools/sign_downloads.py verify "$sums" --allowed-signers /trusted/allowed_signers --signature "$sig"
# Equivalent consumer verification without a checkout:
ssh-keygen -Y verify -f /trusted/allowed_signers -I barry-release -n barry-downloads -s "$sig" < "$sums"
```

Run the whole block from a private downloads directory; set `sig` to the
detached signature path if using a signature. Stop on any error. Use a new
destination for each extraction. Snapshot suffixes apply to download names,
not the `barry-<id>-<version>/` folders inside. The POSIX commands use awk,
`sha256sum` or `shasum`, and `zstd` plus tar to preserve SDK modes. On Windows,
use PowerShell 7.4+ with 7-Zip 24.09+ on PATH. The optional `makeZip` step
creates a local Windows ZIP and checks its round trip against the original,
including hidden members. It is not a release artifact or a POSIX transport.
For graphical extraction, first run the verification block with an empty
`dest`, then extract the Zstandard layer and the entire tar into separate
fresh directories. Never merge with a previous extraction.

Before running examples or creating any build state, enter the newly verified
versioned folder. See `VERIFY.md` for optional inventory checks:

- macOS/Linux: `sh verify.sh` (Perl 5.16+ with core JSON::PP and Digest::SHA).
- Windows: `pwsh -NoProfile -File ./verify.ps1` (PowerShell 7.4+).
- Python 3.11+: `python3 -I -B verify.py` (Windows `py -3 -I -B verify.py`).

To check a different tree, run one of these commands **from a fresh trusted
extraction**, adding the absolute path of the other versioned folder as its
only argument. The checker compares that tree's manifest with the trusted
one before checking the inventory. Do not execute code from the other tree.
Open `README.md` for installation; `examples/` contains first-scan instructions
and a Code 39 `BARRY` frame in raw and PNG forms.

`MANIFEST.json` schema 1 contains `package`, `version`, `producer`,
`publication_sha256`, `suites`, `run_id` (null if untested), `status`
(`untested`, `passed` or `failed`) and `files`, sorted by root-relative path.
Each file or directory records `kind` and numeric POSIX `mode`; files add
`size` and `sha256`. No links are permitted. Windows does not check POSIX
modes. The manifest excludes itself; the outer digest covers it. The framework's
`SDK-BUILD.json` carries the same identity and verdict without the SDK inventory.

Product-only extraction does not install a verified workspace selection. Do
not extract raw over an existing checkout. Workspace installation and CI
compare every archive to its exact raw product mapping, verify the package
guides and overview, verify any standalone HTML against the detached attempt,
and authenticate the raw proof closure and license before selecting it.

Receipts are unsigned consistency evidence, not publisher signatures. Full
native acceptance additionally consumes the wheel and C self-test on the
matching native base/environment without producer tool installations;
merely configuring Docker is not that evidence.

The `Docker full build` workflow uses one native x86_64 `ubuntu-26.04` runner
for PRs, pushes to any branch except `gh-pages`, and manual dispatch. It runs
`tools/build.py --docker --suite all-small --snapshot-output DIR`, which runs
the unit, generated-data, and integration tests with reduced decoder smoke.
The workflow uploads each of the 13 snapshot files separately for a passing
or completed failed suite. Every basename includes the compact UTC timestamp
and short commit hash, plus `-testsFailed` on failure. It uploads diagnostics
alone on an incomplete suite, then enforces the original verdict.
The existing manual authorized-input direct-host and Linux-to-Apple consumers
remain unchanged. Staged notices do **not** clear Apple declaration rights;
all [licensing holds](#licensing-and-authorization-boundaries) still apply.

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
- **Pinned tools:** use [scoped provisioning](#scoped-provisioning-and-tool-custody)
  for Rust and threaded Wasm toolchains, native cross-tools, Maven and Python
  packaging. The [test prerequisites](testing.md#explicit-prerequisites) also
  cover Node unit dependencies and the writers supplied through `.[dev]`.

### Setup and complete build

The following clean-checkout sequence assumes all administrator-managed OS and
authorized inputs are already installed. Replace the absolute paths. Before
`all`, complete the [licensing review](#licensing-and-authorization-boundaries) below.

```sh
# Explicit source install:
/absolute/python3.12.3/bin/python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=zint-bindings -e '.[dev]'
# Optional override if automatic JDK discovery does not select the one you want:
# export JAVA_HOME=/absolute/build-jdk17-or-newer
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
or a JDK. The [detached Flutter consumer](../tools/consumers/README.md#detached-flutter-app)
uses its own provisioned Flutter SDK.

For an environment with all dependencies and packaging tools already provisioned,
refresh the editable installation explicitly offline:

```sh
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .
```

Use the selected virtualenv interpreter. Editable refresh is contributor setup,
not a build/test action; do not inject runtime sources into `PYTHONPATH`.
See the [source guide](source-guide.md) for the editable layout.
For browser setup failures, see [browser custody](#browser-custody).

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
23.1.1+ (both AArch64 and X86 readers). Python/JDK17+/Node/Pillow and Chromium,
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
(`rust`, `wasm`, `python`, `ios`, or non-Android native subsets) do not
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
`ios`, `android`, `all`. `rust` provisions
the six desktop cross-targets; `rust-host-only` provisions only the producer ABI.
Neither needs Java, Android, iOS or browser tools. `ios` needs the three stds and
native llvm-lipo, not a JDK/browser/NDK/Apple SDK. `android` needs two NDK targets
and Java compilation, not foreign desktop libraries or Gradle. `python` provisions six desktop native
targets and Python packaging tools: build1.3.0, setuptools84.1.0, packaging25.0
and pyproject-hooks1.2.0 from the pinned wheel URLs/SHA256 in
`tools/native-provision.json`. It does not need a JDK or a mobile SDK.
Explicit `--install-tools`, `--rust-std`, `--python`,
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
closure, not just a matching version. Keep acquisition evidence and notices
with their authenticated tools.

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
| `rust` | `rust/barry-<version>.crate` and `rust/<platform>/` standalone `libbarry.rlib` and Rust/C/C++ controls for six desktop process ABIs; matching C libraries, headers and link settings under `native/<platform>/` |
| `native` | `native/`: eight desktop/Android C/JNI platforms plus the three-slice `ios/Barry.xcframework` and archive |
| `ios` | `native/ios/Barry.xcframework`, archive and three static slices |
| `android` | `android/barry-<version>.aar`, with two JNI ABIs and Prefab, plus `android/native/` |
| `java` | `java/{all,android,linux,macos,windows}/`: alternative runtime JARs and consumer POMs; `java/common/` holds shared sources, Javadoc and notices. The build also supplies the protocol consumer and installs all five coordinates into the configured local Maven repository. |
| `wasm` | `wasm/`: complete serial/threaded browser and worker package |
| `flutter` | `flutter/`: installable path package with seven desktop/Android shared libraries, two iOS arm64 archives, a native owner hook and the complete browser tree |
| `python` | `python/`: six macOS/Linux/Windows wheels with bundled libraries and a local source archive; matching `native/` proof inputs |
| `all` | Exactly `rust`, `native`, `java`, `android`, `wasm`, `python` and `flutter` |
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

The exact `all` selection is `("rust", "native", "java", "android", "wasm",
"python", "flutter")`; native builds before Rust in the same transaction.
It includes the full JNI matrix, three iOS slices, Android AAR, both browser
modes, Python wheels and sdist, all six Rust variants and the Flutter
package—not Flutter apps, private mobile apps or teaching examples.
Smaller selections do not inherit full-build or test prerequisites. Targets
without the browser closure need no Node/npm; Rust/native/Python do not need
a JDK. For local publication and proof paths see [products and receipts](#products-and-receipts).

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
`tools/provision_native.py --scope python`. No Android/iOS SDK or JDK is
needed. Packaging pins are build 1.3.0, setuptools 84.1.0, packaging 25.0 and
pyproject-hooks 1.2.0. `python` creates an audited source archive and a private wheel template with
`-m build --no-isolation` and `PIP_NO_INDEX=1`. It projects the six desktop
libraries and their notices into six `py3-none-<platform>` wheels. `all` reuses
its already-selected native outputs; a standalone Python build can use
`BARRY_NATIVE_RELEASE=/absolute/sealed/native` to select an authenticated
release instead of rebuilding the six libraries. The source archive still
retains public contributor inputs without compiled binaries. The wheels
install `barry`, its ctypes CLI, `py.typed` and the matching ABI16 library.
`[images]` adds Pillow for the [file CLI and image adapter](python-desktop.md#optional-codecs-and-installed-typing).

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
authenticated inputs, and Java reserves an exclusive Maven window. The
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
| Meta-build Maven output | Exact project directories under `build/work/<generation>/{java,android}/maven/`; direct legacy output in `src/java/target/`, `tools/consumers/java/target/` |
| Host/native compiler caches | `build/work/<generation>/<lane>/{cargo,zig-cache,zigbuild-cache}` for `rust` and the declared desktop/Android/iOS architecture lanes (also the exact legacy `build/releases/<generation>/work/` locations) |
| Browser compiler caches | `build/work/<generation>/wasm/{serial,threads}/cargo/` (also the exact legacy release staging locations) |
| Live Python bytecode | Maintained Python/example/helper/test/tool source trees only; no snapshot, generated, dependency, installation or environment traversal |
| Unrecorded acquisition caches | `.tools/pip/cache/http-v2/`, `.tools/npm/cache/_cacache/`; recorded product/provisioning overlaps are refused |

Ordinary clean does not purge whole `build/`, `.cache/`, `.tools/` or arbitrary
`target/` directories. Retained material includes `dist/`, sealed release files and historical
snapshots, `build/logs/`, `build/transactions/`, proofs, receipts, failures and
every unlisted work component, including generated drivers and bindgen output.
Source, model assets, `build/testdata/`, lockfiles, the editable installation,
installed tools, Cargo/Maven registries, browser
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


## Python runtime and Linux host prerequisites

Shared Python runtime authentication uses `LIBDIR` and `INSTSONAME` from the
selected interpreter's `sysconfig` (`LDLIBRARY` only when `INSTSONAME` is absent).
Ubuntu's versioned runtime, such as `libpython3.14.so.1.0`, does not require an
unversioned development symlink. macOS framework runtimes retain their framework
path; a missing configured runtime remains an error.

Install compiler and CMake prerequisites before provisioning. Normal Barry
builds never install these administrator-managed packages. For example, on
Ubuntu 24.04:

```sh
sudo apt-get update
sudo apt-get install --yes build-essential cmake
```

Install browser-engine OS dependencies appropriate to the pinned Playwright
release as well before browser execution; downloading engines does not install
Linux system libraries. Other distributions must use their equivalent packages.

## Licensing and authorization boundaries

Review [licensing](licensing.md#external-components-and-unresolved-review) before
the full build and resolve external rights before any binary redistribution.
Tool acquisition hashes, compiled-product audits and the local `publication.json`
do not grant SDK/dependency redistribution rights. In particular, Zig0.14.1's
unmarked Apple `libSystem.tbd` and cargo-zigbuild0.20.1's embedded iconv/charset
declarations retain an unresolved path-specific rights review. Neighboring
APSL/BSD notices and Zig's MIT grant do not clear those files.

A successful local build, source export audit or technical license inspection
does not waive these holds. Apple SDKs, unrelated Android SDK packages and
final device-signing permissions remain
separately authorized inputs. The required pinned NDK agreement is the only
automatic acceptance exception, not a redistribution grant.

## Products and receipts

Each invocation takes a dist lock and stages exclusive final results under
`build/releases/<generation>/`. Work, logs and publication transactions are
private sibling trees under `build/`, keyed by the same generation. Publication
authenticates and stages the new generation, then replaces the selected product
paths, `dist/README.md` and `dist/LICENSE`. Retiring obsolete application
outputs requires proof that the previous publication owned them. A collision
with unrelated files blocks retirement. Displaced products stay in the
transaction backup and are restored if publication fails.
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
build, browser execution, mobile runtime or quality qualification.

```text
dist/README.md
dist/LICENSE
dist/rust/barry-<version>.crate
dist/rust/<platform>/{libbarry.rlib,barry-consumer,barry-c-static,barry-c-shared,barry-cpp-smoke} # Windows EXEs end in .exe
dist/native/native-manifest.json
dist/native/<platform>/{shared-library,static-library,barry.h,link-settings.json,build.json,notices/}
dist/native/ios/{slices/,Barry.xcframework/,Barry.xcframework.tar.gz,build.json}
dist/android/{barry-<version>.aar,native/}
dist/java/{all,android,linux,macos,windows}/ # variant JAR and POM per directory
dist/java/common/{barry-sources.jar,barry-javadoc.jar,notices/}
dist/java/{barry-consumers.jar,lib/barry-all-<version>.jar}
dist/wasm/
dist/python/{barry_scanner-<version>-py3-none-<platform>.whl,barry_scanner-<version>.tar.gz}
dist/flutter/
dist/publication.json
```

`<version>` is the `library_version` in the checkout or raw archive's
`dist/publication.json`; each consumer archive also states it in its root `README.md`.

Choose the Rust control for the consuming **process ABI**, not the producer or
physical CPU. Run it from `dist/rust/<platform>/`. The shared C control takes
`--library ABSOLUTE_PATH` before its normal options; use the matching shared
library under `dist/native/<platform>/`. Windows keeps its static archive
separate from the import libraries.

Schema 3 native manifests/receipts declare a fixed-order `target_scope` and seal
the root and per-result guides with the products. Schema 5 Rust proofs record
the producer and target scope separately and bind the Cargo source crate,
each executable, standalone rlib and native sibling receipt. Other target proofs remain schema 4.
Proofs seal source/config/assets and artifacts without copying source snapshots.
The schema 3 publication selects their shared `library_version`, distinct
from its build generation ID.
Independent subsets cannot qualify a complete matrix. Portable consumption
checks recorded producer provenance and every declared member, including
notices, without opening the producer's compiler/JDK/cache paths. Local sealing
additionally rechecks live producer tools. These are unsigned consistency
records, not trusted publisher signatures or runtime qualification.

Binary audits cover Mach-O/ELF/PE/static archives, Android API24 imports and16KiB LOAD/RELRO layout, exact XCFramework membership and byte-exact simulator-slice extraction. Product trees and XCFramework archives must not contain symlinks. Apple floor/undefined-import checks cannot be waived because compilation succeeded. Every declared product is audited even when a consumer requires only a subset. Preserve the complete declared release.

Windows static implementations may contain COFF references to allowlisted system DLLs. Those references must match the target machine, cannot satisfy Barry's required definitions, and never turn an import-only archive into a static implementation.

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
The [packaged protocol CLI](java-samples.md#packaged-protocol-regression-consumer)
uses `lib/barry-all-<version>.jar` at the location declared by its manifest.
For a file scan, use the [Java image CLI](../examples/java/README.md).
The [Android picker](../examples/android/README.md)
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

See [testing](testing.md) for unit/generated/integration/developer lanes, independent controls and actual browser consumers. Complete-test prerequisites are broader than any one product: the full test lane requires authenticated zint-bindings from `.[dev]`, stable Node20.0.0+, exactly provisioned browser engines/host closure, real selected product receipts and appropriate host runtime inputs. It does not acquire dependencies or rebuild missing products. The commands above are instructions, not a claim that these checks have already passed. An ABI/API smoke or compiled mobile link is not a full quality gate. Compatible Mac/Android/iOS runtime execution, application behavior, package inventories and numerical/ownership checks remain required; missing hardware/authorized SDKs must be reported as unexercised, not replaced by build claims. Neither build success nor functional generated controls authorize publication or establish physical-device, photographic, timing or general quality qualification.
