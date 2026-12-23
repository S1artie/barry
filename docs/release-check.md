# Public source boundary and build CI

## Check and export

Use Python 3.12 or later, from the standalone public repository root:

```sh
python3 tools/check_release.py
python3 tools/check_release.py --export /absolute/fresh/barry-public
```

The first command audits source only. The second audits before creating its
output, then exports the same approved bytes. The destination must be absolute,
outside this source tree, nonexistent (including broken symlinks), and have an
existing parent directory (resolved before source-overlap checks). The exporter
never merges, replaces or follows an
existing destination. An unsuccessful copy removes only the directory it just
created. Successful output is a compact JSON summary with the file count and a
SHA256 of sorted relative-path/file-digest pairs. It is not a signed release
attestation or evidence that a build or runtime passed.

The checker does not invoke Git, parse `.gitignore`, import Barry, consult a
parent workspace, install packages, or require generated products. It reads only
the public tree and the explicitly selected export destination. A copied public
tree has the same membership rules even with no `.git` directory.

### Membership and metadata

* Header-bearing code is allowed only under the maintained five library roots
  `src/{rust,java,wasm,python,flutter}` and the binding, example, sample app, tool, test
  and workflow subtrees listed in the checker, plus explicitly classified
  manifests. An unknown
  root or source location does not acquire public status by carrying an MIT comment.
* **Every maintained non-code source file** needs its exact project-relative path in
  `LICENSE-ASSETS.json` schema 1. This includes Markdown, notices, JSON,
  lockfiles, array fragments and approved fixture resources.
  Each entry declares `license`, `kind`, `notice` (a nonempty list of exact
  exported notice paths), and nonempty `provenance`. There are no blanket JSON,
  binary, image or generated-data suffix exceptions.
* The two exact, hash-indexed store badge SVGs are checkout-only marketing
  artwork. The checker validates their bytes when present but never exports
  them. Docker also omits them from its context. The README uses hosted
  copies, not package-relative asset links.
* Historical localization research tools and checkpoints stay in the checkout
  and are excluded from public source exports, source archives and Docker.
* Immutable `generated-data` and `generated-fixture` entries require SHA256
  identities. Header-exempt Rust arrays must still be bracket-only data;
  parse-only adapter/property fixtures are exempt only at indexed fixture paths.
  `assets/mod.rs` is ordinary code, not an array exception. An exception never
  silently licenses arbitrary code in an unknown source tree.
* Ordinary source must begin with the exact language-appropriate MIT sentence,
  followed near it by SPDX MIT and `Copyright (c) 2026 Barry contributors`
  comments. Required shebang, Python encoding and XML declarations may precede
  the sentence. The checker does not rewrite headers, arrays or licenses.
* Stale index keys, missing notice references, missing required third-party
  notices, unresolved grants such as `NOASSERTION`, and missing package MIT
  metadata fail. Source package notice inputs are checked without demanding a
  preexisting wheel/JAR/AAR or pretending their member inventories were audited.
  Packaging and actual product inspection remain separate release gates.
* Git data, local tools/environments/caches, all build/dist/target/node_modules
  trees, and reserved non-source directories are excluded at
  every depth. They are not traversed. Bytecode and known platform cache files
  are excluded too. All source symlinks are rejected, including internal aliases;
  no symlink can reintroduce an excluded directory or escape the root.
* Setuptools' generated `*.egg-info` trees and root `PKG-INFO` are packaging
  metadata, not maintained source. An sdist's exact generated root `setup.cfg`
  egg-info stanza is excluded only alongside `PKG-INFO`; authored configuration
  and same-named nested source still require normal classification.
* Unknown files fail rather than being silently discarded. High-confidence
  credential signatures, private keys, credential/signing filenames and
  proprietary SDK identifiers fail with a path and fixed diagnostic, never the
  matched contents. This is a useful defensive check, **not** an exhaustive
  secret scanner or a legal/provenance determination. Review unusual additions.

Approved files retain their exact bytes, permission bits and captured file
access/modification timestamps in the export. Source bytes and modification
times are never rewritten. Directories are newly created; filesystem ownership,
creation time and extended attributes are platform-dependent, not a portability
promise. A changing source invalidates the export instead of yielding a mixed
release.

The root MIT grant covers Barry code and explicitly authorized data.
Third-party Apache/BSD/Segno and dependency obligations remain their own. In
particular Zig's top-level MIT license is **not** a grant for every bundled
Apple declaration: its SDK15.1-derived `libSystem.tbd` has no inline grant, and
redistribution review remains unresolved unless established separately. Those
tool installations/declarations are excluded from source export. Their identities
and upstream notices must still accompany products where the build stages them;
copying notices alone does not establish redistribution authority.

## GitHub Releases from version tags

The Docker workflow distinguishes **creation of a protected version tag** from
a branch build of the same commit. Only the former can offer a release.
The following is an operator procedure, not part of local builds or source export.

1. Prepare the version in the public repository. In `CHANGELOG.md`, keep `## Next`
   first and put the matching release section directly below it. For example,
   `## v1.1.3` supplies the notes for `v1.1.3`. Include a nonempty body and only
   one matching heading. The body ends at the next level-two heading outside
   a code fence or at EOF. The release title is exactly `v1.1.3`.
2. Run `python3 tools/release_version.py check` against the proposed commit.
   The canonical version in `Cargo.toml` and all projected versions must be
   `1.1.3` in this example. The workflow never changes versions or creates
   tags. Only an authorized maintainer may create a new lightweight or
   annotated protected tag on a reviewed commit. Do not move or reuse tags.
3. Inspect the tagged **Docker full build** run. It runs `--docker --suite all`,
   not `all-small`. A failed run keeps available test diagnostics, never
   release downloads. Success provides nine SDK tarballs, one SwiftPM ZIP,
   the overview, SHA-256 list and report as 13 individual Actions artifacts.
   The names use the version alone, e.g. `barry-rust-1.1.3.tar.zst`.
4. Follow [the tagged build review procedure](testing.md#reviewing-a-tagged-docker-build).
   Check the original downloads and confirm redistribution rights, including
   the Apple hold above. Only then copy the approval comment from the build
   summary into **Review deployments** and choose **Approve and deploy**.
   The job checks the same bytes and existing tag, verifies a draft before
   publishing, and reports the release URL. It never rebuilds, signs or deploys
   to registries.

The build and publication jobs run on GitHub-hosted Linux x86_64 runners.
[Detached SDK testing](testing.md#independent-final-download-acceptance) is
optional. It neither blocks nor authorizes publication. A cross-build alone
does not establish runtime compatibility.

For a partial upload, an existing draft/release or a missing acknowledgement,
inspect the reported ID, remote asset inventory, hashes and tag before taking
any further action. A lost response does not imply a failed write. Do not
retry the write, delete assets, overwrite a release or promote another run.
Disabling the release path and cancelling pending approvals leaves existing
downloads and releases untouched.

## Historical manual public-only CI

The former `.github/workflows/build.yml` is not part of the current checkout.
The record below summarizes the operator authorization and three stages for
the retained products; the maintained Docker workflow runs `all-small` for snapshots and `all` for release tags via
[`docker-build.yml`](testing.md#docker-functional-builds).

1. Audit/export on Linux, then transfer a tarball of **only that public tree**.
2. On native Linux x86_64 (`ubuntu-24.04`), Linux ARM64
   (`ubuntu-24.04-arm`) and macOS arm64 (`macos-15`), verify the observed
   producer architecture, materialize the tarball outside any checkout,
   install native llvm-lipo and explicitly provision other prerequisites, then
   run the identical `tools/build.py --target all` with outbound network blocked,
   followed by `tools/test.py --suite all --publication "$PWD/dist/publication.json"`.
   The runner selects the exact source-bound publication, runs Cargo/discovery/
   Node commands and real serial/threaded browser, Rust/C/Python/Java generated
   consumers once. Generated smoke is not redundantly invoked separately.
   Shared `tools/generated_controls.py --output ABSOLUTE_FRESH_DIR` also prepares
   the real mobile inputs. The Android regression consumer builds the actual AAR/Prefab
   app offline and runs `zipalign -v -c -P 16 4` through its build driver.
3. A separate Intel macOS consumer matrix (`macos-15-intel`) downloads products and original receipts from
   **each** Linux producer (`linux-x86_64`, `linux-arm64`), authenticates them,
   links all three iOS slices with Xcode, runs the macOS C/Python/JNI consumers
   and an available x86_64 iOS simulator, and compares the native input hashes
   afterward. It never invokes Cargo or builds/replaces Barry libraries.
   Artifacts are uniquely named `<producer>-apple-consumption` (and
   `<producer>-apple-failure`); the ARM producer is not replaced by the x86 lane.

The ARM lane is a native ARM64 producer, not an emulated x86 full host or a
reduced target/test selection. Its Python, JDK17+, Node, C/C++/CMake, Rust, Zig,
Windows cross-tools, llvm-lipo and browser engines stay native ARM64.
Only the unchanged official x86_64 Android host tools use explicit QEMU
linux-user/binfmt execution. The separately named administrator step installs
native QEMU on that disposable runner, disables its distro x86 handler and
registers the inspected interpreter with **empty flags** (no F/P/O/C).
No public build/provision/helper command performs privileged setup.

All producers compare maintained-source membership, contents and executable
modes before preparation, after explicit provisioning and after offline
consumers. Source facts and actual native prerequisite paths/hashes/ELF
architectures/kernel identity are retained in final release evidence, without
per-target copies of the source tree. Cross-host
macOS consumers also compare source before/after preparation and consumption.
Neither source export nor setup may regenerate recipes or import host receipts.
Browser preparation retains fresh ignored schema1/closure2 local receipts,
unchanged schema3 tracked recipe and byte-exact prepared-command sidecars.

Clean functional controls require exact finished payload/type/multiplicity and
independent snapshots, not exhaustive configured-search completion. Mobile consumers
and the cross-host Python CI probe retain actual completion/stop/timing facts;
an exact committed work-limit partial is not silently relabeled complete.
Empty-format and validated1-ms deadline controls keep their separate assertions.

No registry credentials, publication or signing credentials are present.
Android NDK setup alone may acquire the pinned official archive and accept its
package-required agreement automatically; no unrelated SDK or agreement is included.
Missing other SDK packages, offline dependencies, products, simulator runtimes or
functional results fail the job. The workflow does not represent unexecuted device or
arm64/16KiB Android runtime coverage as success: APK build/alignment is not
runtime evidence. Run the documented Android `run-smoke.py` separately on each
required authorized device/emulator, and retain its real evidence. Physical
iOS/device signing is a separate gate too.

The macOS fence uses separate `network-bind`, `network-inbound` and
`network-outbound` rules: loopback TCP and Unix-domain IPC are allowed, external
connections are not. A broad `allow network*` rule with a local-address filter
is not an equivalent outbound policy. CI first exercises Unix IPC/loopback and
requires an immediate policy/no-route rejection of an external TEST-NET address;
an in-progress connection or timeout is not accepted as proof of isolation.

### Authorized input manifest

Pass an HTTPS URL in the workflow's required `authorized_inputs_url` input. It
must serve JSON with the following shape (substitute real archive URLs and real
64-lowercase-hex SHA256 values, not these explanatory strings):

```json
{
  "schema_version": 1,
  "hosts": {
    "linux-x86_64": {
      "authorization": "authorized for this CI execution",
      "android_closure": {"url": "https://your-host/linux-authorized-closure.tar.gz", "sha256": "actual archive SHA256"}
    },
    "darwin-arm64": {
      "authorization": "authorized for this CI execution",
      "android_closure": {"url": "https://your-host/macos-authorized-closure.tar.gz", "sha256": "actual archive SHA256"}
    },
    "linux-arm64": {
      "authorization": "authorized for this CI execution",
      "android_closure": {"url": "https://your-host/linux-arm64-authorized-closure.tar.gz", "sha256": "actual archive SHA256"},
      "android_x86_runtime": {"url": "https://your-host/x86-runtime.tar.gz", "sha256": "actual archive SHA256"}
    }
  }
}
```

The three producer records are mandatory; extra historical host entries do
not authorize producers. Each `android_closure` is specific to that native
producer's SDK/cache. Archive SHA256 values must
be exactly 64 lowercase hexadecimal characters. CI preserves the manifest digest,
selected archive digests and explicit authorization, **not** the manifest or
archive URLs, which may carry short-lived credentials.

The `ndk` object is optional. Without it, Android-selected setup reuses a suitable
installed NDK or downloads the pinned official archive, accepting only its required
package agreement. An optional offline `ndk` object uses the same `url`/`sha256`
shape as `android_closure` and must identify the original official
**27.2.12479018/r27c** host ZIP. The provisioner independently checks its pinned
upstream digest; an installed SDK tar is not an NDK archive.

Each host's `android_closure` tar contains these prerequisite paths:

* `android-sdk/platforms/android-35/android.jar`
* `android-sdk/build-tools/35.0.0/` including runnable `zipalign`, `aapt2`, etc.
* `android-sdk/cmake/3.22.1/` and its host tools, plus any authorized SDK metadata
  and license records needed for a strictly offline build.
* `gradle-home/` with the complete provisioned Gradle8.9/AGP8.7.3 dependency and
  plugin/transform closure needed by `tools/consumers/android` (not merely an empty
  cache or a list of dependencies).

On Linux ARM64 the closure must still include executable official x86_64
SDK CMake/Ninja, build tools/zipalign and cached AGP aapt2.

Linux ARM64 additionally requires a separate exact-hash `android_x86_runtime`
tar, unpacked into a dedicated ignored runtime root and selected with standard
`QEMU_LD_PREFIX`. It contains `lib64/ld-linux-x86-64.so.2`, x86_64 libc and the
complete required x86 userspace closure, with only relative, confined symlinks.
It must contain `source-provenance.json` with precisely `source_url` (a public
credential-free HTTPS source reference, without query/fragment) and a nonempty
`notices` list of paths relative to the runtime root. Include complete applicable
notices and exact corresponding-source/build provenance, never absolute symlinks
into the operator's machine. For example:

```json
{
  "source_url": "https://public-source-host/exact-runtime-source",
  "notices": ["notices/COPYING", "notices/source-and-build.txt"]
}
```

CI records actual QEMU binary SHA256, version, Ubuntu source-package version
and copyright; it combines that with the authorized runtime's provenance into
an ignored absolute `BARRY_ANDROID_HOST_PROVENANCE` file. This observed identity
is not a fabricated publisher pin. `tools/android_host.py` validates enabled
handler magic/mask/empty flags/interpreter, native QEMU dependencies and complete
runtime custody, then executes both official NDK API24 compile/link probes and
the actual SDK CMake/Ninja/zipalign/cached aapt2 before app staging. Missing
compatibility fails before NDK acquisition/agreement mutation. No other QEMU
loader/debug/guest-environment overrides are allowed. The runtime is propagated
only for Android execution; Gradle/JDK and normal host tools stay native ARM64.

The emulator/runtime/configuration identities, local source/license evidence and
probe results accompany Android custody in release/failure evidence; their tool
binaries are not Barry runtime payloads or maintained source. Handler/runtime/
interpreter drift invalidates offline reuse and retained-scope receipts. The
provisioner never acquires QEMU or this userspace, accepts unrelated agreements,
or registers handlers. See [the contributor setup contract](native-build.md#official-android-tools-on-linux-arm64).

The workflow reuses a suitable `android-sdk/ndk/27.2.12479018`, or connects the
separately verified selected NDK there. Include no Barry source, AARs, native binaries,
signing keys or user credentials in prerequisite bundles. The
workflow rejects prebuilt Barry-named members, checks archive digests and uses
safe tar extraction. The operator remains responsible for lawful acquisition,
the authorized closure and its provenance; a caller-provided digest is unsigned
consistency evidence, not a trusted-publisher signature. Archive URLs can contain
short-lived access parameters and are not written to uploaded evidence.

Explicit CI acquisition pins Rust1.99.1, nightly-2026-10-23, Zig0.14.1,
cargo-zigbuild0.20.1, Maven3.10.0, wasm-bindgen0.2.130, Node26.12.0,
Playwright1.64.1/pinned engines and Gradle8.9 (official distribution SHA256).
The native llvm-lipo minimum is 23.1.1, not a patch/major pin. Each Ubuntu
producer installs signed apt.llvm.org `llvm-23` for Noble; the Apple arm64
producer installs Homebrew `llvm`. The Intel Apple consumer does not need
llvm-lipo provisioning. See [installation and custody](native-build.md#installing-llvm-lipo-for-ios-builds).
One JDK17+ compiles Java8-compatible artifacts and the Android consumer and runs
Java verification; no separate JDK8 installation is required. This is not fresh
Java8-runtime qualification. CI selects Python3.12.3; standalone source use
requires Python3.12+ and host C/C++/CMake prerequisites.
Python build packages and all archives follow `tools/native-provision.json`.

The offline fence denies outbound network but permits loopback for actual
browser worker smokes. Library recipes must retain empty/unset SDKROOT,
SDK-free Zig linking, no xcrun/Apple sysroot, original unwinding and real symbol
resolution. Receipts record actual producer tools, target scope, compiler/linker
invocations, deployment minima, static consumer flags, source/assets and notices.
The Linux execution trace is additional evidence of actual tool/file access,
not a substitute for the binary/provenance audits. Both Linux producers trace
by OS, not an x86-only host check; ARM evidence distinguishes native cross-tools
from Android's emulated host-tool route and retains unchanged SDK-free Apple
checks. Xcode may link the separate
Apple consumers, never substitute for Linux-to-Apple library compilation.
Barry authenticates the installed llvm-lipo before SDK-free iOS assembly;
provisioning does not download or compile LLVM.

The archived release includes the selected final `dist/` products,
`dist/README.md`, `dist/LICENSE` and `dist/publication.json`, the matching
generation files, referenced proofs and their products, test outcomes,
generated mobile controls and source/tool identities.
Snapshots, compiler/package work, temporary signing bundles, rollback copies
and ordinary build logs are not final release members.
Inspect failures and report exactly what was exercised; this workflow file by
itself is not verification evidence or a license review approval.

A workflow edit, fixture pass or QEMU Android probe alone is not native ARM64
acceptance. Retain fresh source-bound all-product/full-test/example/browser
output from an actual ARM64 Linux host.
macOS/simulator execution remains distinct from cross-build/link-only Windows,
Android-device and iOS-device evidence; existing historical failures/legal holds
remain unchanged. No performance claim follows from QEMU functional execution.

## Python source and wheel checks

**Source packaging only.** In an environment with packaging tools already
provisioned (`build==1.3.0`, `setuptools==84.1.0`, `packaging==25.0`,
`pyproject-hooks==1.2.0`), run from an audited export:

```sh
packages=$(mktemp -d)
python -m build --no-isolation --outdir "$packages" .
```

Compare the sdist against the audited source export, including file bytes, not
just a required-file count. It retains the complete public build/test/browser/
mobile source closure, including `src/python/src/barry/*.py` runtime sources,
`tests/barry_testdata` and its notices, and the Flutter app sources and grants.
Generated package metadata is additional; historical research and
local products are not included. The second output of `python -m build` is
only a `py3-none-any` template. Neither it nor a direct sdist install includes
a native library. Verify in a clean environment with a local `WHEELHOUSE`
of setuptools 77+ and its dependencies:

```sh
unset PYTHONPATH BARRY_NATIVE_LIBRARY BARRY_NATIVE_RELEASE
python -m venv "$packages/plain"
"$packages/plain/bin/python" -m pip install --no-index --only-binary=:all: --find-links "$WHEELHOUSE" 'setuptools>=77'
"$packages/plain/bin/python" -m pip install --no-index --no-deps --no-build-isolation "$packages"/barry_scanner-*.tar.gz
"$packages/plain/bin/barry-backend-info"
```

The last command **must fail** with `not_found` in the absence of a separately
provided backend. A successful import or `barry --help` is not a scanner test.
Do not publish the template or treat the sdist as a runtime fallback.

**Native wheel assembly.** On native macOS arm64 or glibc Linux x86_64/arm64,
use a fresh export or extracted sdist root. Provisioning is explicit acquisition
before going offline. With a complete installation, use `--scope python --record`
instead to authenticate it without downloading. Windows and Intel macOS are
consumers only. For the host-only editable route, extraction and a first read,
follow the [two development recipes](../src/python/README.md#build-from-source).

```sh
python3 -m venv .venv
.venv/bin/python tools/provision_native.py --scope python
# Offline from here
.venv/bin/python tools/build.py --target python
```

Inspect the six `py3-none-<platform>` wheels in `dist/python/` separately:
each must contain the `barry` runtime, its matching native library, and
runtime-applicable notices. There is no installed `python` package,
generator, test module or model file. Generator-only notices must also be absent.

Check each wheel against this build's sdist, then try a nonmatching musl
target. The last command must fail with no matching distribution, without
falling back to source or a glibc binary:

```sh
for wheel in dist/python/*.whl; do
  .venv/bin/python tests/fixtures/detached/python/archives.py "$wheel" dist/python/barry_scanner-*.tar.gz || exit 1
done
.venv/bin/python -m pip download --no-index --no-deps --only-binary=:all: --platform musllinux_1_2_x86_64 --find-links ./dist/python --dest "$(mktemp -d)" barry-scanner
```

Install with `--no-index --only-binary=:all: --no-deps --find-links ./dist/python`
and the requirement `barry-scanner` into a fresh environment. Run
`barry-backend-info` and the raw first scan with the workspace unavailable
and `BARRY_NATIVE_LIBRARY` and `PYTHONPATH` cleared. Check the process key,
bundled path, ABI, options and mask. Separately test the file CLI without
Pillow (diagnostic) and with the [local images extra](python-desktop.md#optional-codecs-and-installed-typing).
The library wheel must not expose `barry_testdata`. Exercise `barry --help`
from an unrelated working directory.

Also prove the standard editable mapping in an isolated audited export with
explicit offline setup:

```sh
python -m pip install --no-index --no-deps --no-build-isolation -e /absolute/export
```

Without runtime `PYTHONPATH` additions, `barry.__file__` must resolve to the
export's `src/python/src/barry/__init__.py`, `barry.native.__file__` to
`src/python/src/barry/native.py`, and `python -m barry --help` must work from
unrelated cwd. Source-only helper roots can be exposed separately; no maintained
source alias or runtime `PYTHONPATH` injection is part of the installation.
These are distribution-boundary proofs, not native inference or format qualification.
