# Public tests and generated functional controls

Run these commands from the standalone public project root, not its parent
workspace. No camera images, annotation SDK, archived qualification baseline or
parent-workspace Python module belongs to this test closure. The source works
when copied to an unrelated directory with only public prerequisites installed.
All Barry generated-data automation belongs to this public tree. Proprietary SDK
and photographic qualification/acquisition adapters remain private and consume
public helpers. Historical generated quality campaigns are explicit public
commands, separate from ordinary discovery; functional checks neither replace
their results nor establish barcode quality.

## Generated output roots

In a source checkout, `barry_testdata.generate(..., output_dir=None)` and omitted
CLI `--output-dir` resolve to this checkout's `build/testdata`, even when invoked
from a parent workspace or an unrelated working directory. The source root is
derived from the generator module, not searched from the caller's directory.
Outside a source checkout (for example a detached generator copy), omitted output
fails before writing; supply API `output_dir` or CLI `--output-dir` explicitly.
Explicit relative paths retain caller-working-directory semantics. The generator
is source-only and is not installed by the runtime wheel. First install the
runtime editable in the selected interpreter, then expose only the helper root:

```sh
# From the public project root:
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --symbology EAN_UPC --count 1 --seed 61301 --workers 1
# Explicit caller-selected destination; relative output is relative to the caller:
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --symbology EAN_UPC --count 1 --seed 61302 --workers 1 \
  --output-dir /absolute/fresh/testdata
```

The CLI defaults to `--corpus both`: each summary retains random `count` and
`manifest` and adds `special_cases_count` and `special_cases_manifest`. The
Python `generate()` API remains random-only. Use `--corpus random` for the
original CLI summary, or generate only source-defined deviations:

```sh
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --corpus special --symbology all --output-dir "$PWD/build/named-cases"
```

Special-only generation rejects explicit `--count`, `--seed`, `--workers` and
`--profile`: these cannot reduce named membership. Separate manifests live at
`special-cases/<family-in-lowercase>/<contract-sha256>/`. All thirteen families
have explicit inventories, including authenticated empty inventories. Data
Matrix contains `dm-12x12-missing-fixed-diagonal` (independent
`9751220` bytes, 12×12 geometry and zero codeword corrections). Aztec contains
`aztec-compact1-single-data-bit` (independent `BARRY42` bytes, Compact layer 1
geometry and one payload-codeword correction). MaxiCode contains
`maxicode-mode4-single-secondary-error`: exact `BARRY42` bytes in mode 4 and
expected primary/secondary corrections of `0/1` for one independently identified
inverted module. Source/writer/environment custody, literal truth, recipes,
pixels and full-body geometry are replayed without
recognition. Corrupt destinations are refused, never repaired. Import named APIs
from `barry_testdata.special_cases`, not the random generator's package root.

From an unrelated working directory, use the absolute checkout interpreter and
absolute checkout `tests` path. Never add runtime source paths to `PYTHONPATH`:
the public import remains `barry` through its standard editable installation.

New generated automation defaults stay under this public root:

| Output | Default |
| --- | --- |
| Generated datasets | `build/testdata` |
| Generated decoding quality | `build/decoding-quality` |
| Qualification attempt ledger | `build/qualification-attempts` |
| Benchmark report | `build/benchmark-results.json` |
| Fixed-input inventory | `build/fixed-inputs.json` |
| Java fixture preparation | `build/java-fixtures` |
| Ordinary test-run evidence | `build/test-runs` |
| Installed container test-run evidence | `dist/tests/<run-id>` |

Conformance retains its UUID report leaf under public `build/`. Mandatory
selection, subset, smoke and control output arguments remain explicit; no command
silently reuses frozen parent-workspace inputs or refreshes committed fixtures.
Build outputs, Android/JavaScript caches, local environments and installed tools
are ignored, not restored by a source checkout. Preserve historical generated
data in place; source relocation is not permission to regenerate or relabel it.

## Explicit prerequisites

Use Python 3.12+ and install the desired extras explicitly into that interpreter:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=zint-bindings -e '.[dev]'
```

With dependencies and packaging tools already present, the explicit offline
refresh (not a build/test action) is:

```sh
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation -e .
```

Except for the Rust-only suite, the runner requires `barry` to resolve exactly
to this checkout's `src/python/src/barry/__init__.py`. It never installs or injects
runtime source paths to repair an absent or wrong editable installation.

The runner never installs packages, downloads a writer/browser, builds product
libraries or searches an old/newest release. The dev extra installs
`zint-bindings==1.2.2` (Apache-2.0), with bundled libzint2.15.0
(BSD-3-Clause). Model 1 QR uses the separate, source-only forward writer
[`_qr_model1.py`](../tests/barry_testdata/_qr_model1.py). No Zint CLI, separate
source build, writer environment variables, Segno, python-barcode or ReportLab
are needed. The wheel-only install above fails rather than unexpectedly compiling
the writer on an unsupported interpreter/platform; use a supported CPython/wheel
platform. Generation authenticates the installed binding and native file bytes,
not just a version string. Missing/incompatible writers fail before output or
test execution; writer-dependent suites are not counted as successful skips.
Base/runtime Barry imports need no writer or recognition startup.

New QR and PDF417 cohorts use producer17/profile5. EAN/UPC and ITF retain
producer15 and producer16 respectively, and the other ordinary recipes,
including DataBar, retain producer14. Cache identities bind source, writer and
profile. Historical manifests and replay do not define the current selector
registry. Preserve old bytes; do not use Model 2-only QR or split Standard/Micro
PDF417 datasets as new mixed cohorts. QR recipes bind subtype, version,
error-correction class and mask as well as independently rendered geometry and
payload. Linear recipes retain authenticated runs, not reconstructed codewords.

The unit lane needs stable Node 20.0.0+ for the worker, process,
options and error-boundary contracts. These tests do not load a Barry Wasm
product. Node is ordinarily found on PATH; optional
`BARRY_NODE` takes precedence and an invalid override fails without fallback.
These complete-test requirements do not add Node to unrelated product builds.

On macOS the dev extra includes **psutil7.2.2 (BSD-3-Clause)** for PID/parent/birth
observation without executing setuid `/bin/ps`. It must retain exited, unreaped
processes until their parent waits; dropping them would weaken ownership checks.
The maintained Python launcher passes its selected interpreter to the Node bridge.
Direct Node invocations must set `BARRY_PYTHON` to that absolute interpreter or
pass `--observer-python`. This test-tool dependency is not a barcode reader or a
production scanner dependency. Prepared custody includes its actual Python/native
package bytes and BSD notice. Nothing installs it during a test.

Run containerized browser owners with an actual orphan reaper (for example
Docker `--init`); keep PID-birth checks and shutdown failures enabled. The Rust
library lane retains its original unoptimized test profile. Tests run in
parallel by default; exact test IDs that depend on live deadlines, timed helper
handoffs or exclusive access to the shared executor run alone. A synthesized
elapsed time or an already-expired request does not by itself need isolation.
This policy does not establish that historical helper-claim timeouts are fixed.

Integration requires already compiled current Rust, Java, serial Wasm and
threaded Wasm products. Follow [native-build.md](native-build.md) for explicit
scope provisioning and `tools/build.py --target all`. The integration test command
also requires the installed pinned Rust 1.99.1/Cargo offline dependency closure,
JDK runtime and explicitly provisioned authenticated browser runtime. Browser
identity is host-specific; a macOS browser identity cannot authorize Linux.
No absent product is silently rebuilt or substituted.

## Docker functional builds

The [maintained native container route](native-build.md#maintained-docker-full-build)
always builds the complete `all` product selection. Without `--suite` the
optional public campaign is omitted, but the full matrix, offline fence,
source-state checks, publication authentication and export remain mandatory.
Both engines accept the [same suite selectors as `tools/test.py`](#suite-runner):

```sh
python3 tools/build.py --docker --suite all
python3 tools/build.py --podman --suite quality-qrcode-allEnabled --suite quality-itf-allEnabled
```

Choose one functional suite (`rust`, `unit`, `generated`, `integration`,
`integration-small`, `developer`, `all`, or `all-small`), or combine
[quality selectors](#current-generated-quality-lane) with spaces or repeated
`--suite` in the same mask mode. `all` runs unit, generated and integration
once, including generated Rust/C/ctypes/Java and serial/threaded browser scans,
all thirteen families and mandatory named cases. `all-small` keeps the same tests
except for the [reduced decoder smoke](#generated-smoke-contract). `developer`
alone adds its [optional dependencies](#optional-developer-tests) during online
preparation. Neither developer nor quality runs as part of `all` or `all-small`. Runner
options such as `--jobs`, persistent data and frozen/cache controls are
standalone only. Maven's existing build tests remain unchanged. Generated
browser smoke uses Chromium; provisioning Firefox and WebKit does not run them.

For direct Buildx use the [native builder commands](native-build.md#native-worker-and-privilege-selection)
with `--build-arg 'TEST_SUITES_JSON=["all"]'` or another JSON selector array; the
default is `[]`. Use a fresh output directory and keep the
`provision-ARCH,build-ARCH` cache filter. ARM alone needs the dedicated builder's
`security.insecure` entitlement for private Android compatibility setup. On
both architectures the runner executes once, as UID/GID10001 without
capabilities, in the same network-isolated invocation as compilation. Loopback
and Unix IPC remain available. The source state is checked again after tests.

For snapshots, `Docker full build` on native x86_64 `ubuntu-26.04` runs
`tools/build.py --docker --suite all-small --snapshot-output DIR`: unit,
generated-data, and integration tests with reduced decoder smoke. PRs,
pushes to any branch except `gh-pages`, and manual dispatch upload nine SDK
tarballs, the SwiftPM ZIP, overview, checksum list and HTML report individually after a passing or completed
failed suite. Every filename includes `YYYYMMDDHHMM` (UTC) followed by the
seven-character commit prefix, and `-testsFailed` for a failed suite. The
original verdict still determines job status. An incomplete suite uploads
diagnostics only. Manual direct-host and Apple-consumption checks and their
authorized inputs are separate.

The checkout build commands stream the runner's output to stdout, followed by
the suite verdict and report location. Start with `dist/tests/<run-id>/test-results.html`
for phase times, failures and scoped rerun commands. The single HTML file works
offline without its siblings. The installer preserves the authoritative
`attempt.json`, `runner.log`, and any native result JSON and outcome journals
beside it. Early runner errors may have a log but no native report.
Reports are not a replay workspace; there are no test images, prepared commands,
live browser receipts, binaries or caches. A verified passing suite includes
a standalone HTML report next to the downloads, with no raw test evidence in
the package set. Build-only runs add no report. The internal raw transport
contains no test reports. Infrastructure failures are not test results, and
functional success is not platform qualification or legal clearance.

| Verdict | Verified checkout install | Detached snapshot |
| --- | --- | --- |
| Build only | Products and `dist/packages/`, no new report | Requires a suite |
| Pass (0) | Products, `dist/packages/` and a new test run | `DIR/packages/` and diagnostics |
| Failed suite (1) | Diagnostics only; prior products and downloads unchanged | `DIR/packages/` marked `-testsFailed`, and diagnostics |
| Error/incomplete (2) | Diagnostics only; prior products and downloads unchanged | Diagnostics only |

For the same detached delivery locally, select `--snapshot-output DIR` on
either container engine with a suite. `DIR` must not exist, must be outside
the checkout, and must have an existing parent. Diagnostic evidence is under
`DIR/tests/<run-id>/`. This route does not install products or change the exit code.
A build or verification error cannot produce a snapshot, and Maven's packaging
tests remain mandatory. Add `--snapshot-commit SHA` to include the first seven
characters of a full Git SHA-1 in every download filename, immediately after
the UTC timestamp.

Direct Buildx `--target artifacts` exports the downloadable files at the output
root, without proof or diagnostics, and fails when a requested suite prevents
release export. Use `--target delivery` for diagnostics and internal verification
transport; transport status alone is not the suite verdict. For consumption,
choose a platform file from the standalone overview, [extract it into an empty
directory](native-build.md#tests-artifacts-and-consumption), and read its root guide.
Installation checks do not run Linux products on the host; actual Ubuntu26
runtime and namespace teardown require separate observations.

### Reviewing a tagged Docker build

A new protected `vX.Y.Z` tag takes the full `--docker --suite all` path.
It must match the source version and newest release chapter. See the
[release guide](release-check.md) before tagging. A passing run offers
the same 13 files individually, with plain versions; a failed suite offers
diagnostics, **not** release packages. A tag, a snapshot (including manual
dispatch on a tag), or a green suite alone never authorizes publication.

**Administrator setup, before enabling releases:**

1. Protect release tags with rulesets. Restrict creation to authorized
   maintainers tagging reviewed commits; forbid updates, deletions and
   bypass. Review the workflows and tools on those commits. Restrict access
   to the disposable SDK runners and authorize their inputs separately.
2. Pre-create the `github-release` environment. Under **Deployment branches
   and tags** select only one **Tag** rule, `v*.*.*`, and no branches.
   Configure **Required reviewers** with the individual maintainers allowed
   to release (a team alone is insufficient). Use **Prevent self-review**
   for independent review. If the person pushing or rerunning the build must
   also approve it, explicitly permit self-review and list them as a reviewer.
   Disable **Allow administrators to bypass configured protection rules**.
3. Check those settings in GitHub before setting the Actions **environment**
   variable `BARRY_RELEASE_READY` to `true` only on `github-release`. Do
   not define it at repository or organization scope. This certifies the
   setup, including the bypass setting, which GitHub's environment REST
   response does not always expose. Set the **repository** Actions variable
   `BARRY_RELEASE_ENABLED` to `true` last. Keep the path disabled if the
   plan or repository cannot enforce these controls. Clear readiness before
   changing protections. Only the protected publication job needs repository
   contents write access; do not provision a personal token.

**Reviewer checklist for each candidate:**

1. Find the waiting **Docker full build** run. Check its repository, tag,
   commit, run ID and attempt, original suite run and HTML verdict, and
   the proposed changelog body against the tagged source. Inspect the 13
   original downloads, overview links and all 12 checksum entries. Verify
   the SHA-256 of `barry-distribution-X.Y.Z-SHA256SUMS` against the **build
   summary**, not a digest derived solely from the downloads.
2. While the producer is waiting, manually dispatch [Detached SDK acceptance](#independent-final-download-acceptance)
   on that exact protected tag. From this repository, with `PRODUCER_RUN`
   and `PIN` set to the Docker run ID and trusted lowercase list digest,
   for example:

   ```sh
   gh workflow run sdk-acceptance.yml --ref v1.1.3 -f run="$PRODUCER_RUN" -f release=1.1.3 -f pin="$PIN"
   ```

   Review that run's `requested.json`: check repository, producer ID,
   attempt, commit, version, checksum pin and all targets. Require success
   for every consumer, its retained evidence and the `gate` job on that
   same SDK run and attempt. Check all separately required physical-device,
   runtime, camera, IDE and other observations. Unexecuted targets, missing
   evidence or unresolved failures are not passes.
3. Complete the [source and release checks](release-check.md), product and
   provenance review and redistribution clearance for these exact bytes,
   including third-party grants, notices and corresponding-source duties.
   In particular the Zig-bundled Apple `libSystem.tbd` grant remains
   unresolved unless independently cleared. A copied notice, a technical
   pass or the approval comment cannot resolve a hold. Stop and reject the
   deployment if any required decision is missing.
4. Only after clearance, on the **Docker** run choose **Review deployments**
   and select `github-release`. Enter exactly one line in the comment and
   choose **Approve and deploy**. For producer run `123`, attempt `3`, and
   SDK run `246`, attempt `1`, the comment is:

   ```text
   clearance=approved producer=123/3 sdk=246/1
   ```

   Substitute the actual numeric run IDs (not display numbers) and
   attempts. This records your affirmative release and rights decision.
   The job checks a fresh review by a required reviewer and the matching
   successful SDK evidence before creating any draft. Verify the resulting
   release URL and the original files after publication.

To stop promotion, disable `BARRY_RELEASE_ENABLED` and cancel pending runs.
Never bypass a missing review or rerun only the publisher. A different
producer attempt requires new evidence and approval. If evidence expires,
the tag moves, or an upload or acknowledgement fails, stop. Record the run,
attempt, tag, release or draft ID and observed state. Inspect GitHub read-only
and compare the remote assets and checksums before deciding on recovery.
Do not retry uncertain writes, replace a release, repair a draft by publishing
partial files, delete evidence, retag or substitute another run.

## Independent final-download acceptance

Use [sdk_acceptance.py](../tools/sdk_acceptance.py) **after** delivery, not
`tools/test.py`, a product-tree test, an editable installation or a second
build of the release. Run one route per disposable, native consumer machine
with only the declared toolchain on PATH. Do not mount a development checkout,
other kits or publisher caches. Copy `tools/sdk_acceptance.py`,
`tools/sdk_acceptance_routes.py` and `tools/sdk_fixture.py` together to a
separate driver directory, preserving the `tools/` layout. For SwiftPM also
copy `tools/consumers/ios/{build-smoke.sh,BarrySmoke.swift}`; for browsers
copy `tests/browser_sdk_smoke.mjs` and `tools/sdk_acceptance_flutter.mjs`.
These are test drivers, not replacement examples. Use 64-bit Python 3.12+
with pip and venv, and `zstd` for tarballs. Prepare licensed development
tools, browser binaries, IDEs, simulator runtimes and device access first.

Place **one original archive** and its exact `SHA256SUMS` in `downloads/`.
Obtain the SHA-256 of that list independently from a trusted source; the
digest of a list fetched alongside an untrusted archive is not authentication.
For example, from the driver directory, with `RELEASE` set to the exact
version including any snapshot suffix and `PIN` to the trusted lowercase
list digest, run:

```sh
python3 -I tools/sdk_acceptance.py --route native --host linux-x86_64 \
  --archive "downloads/barry-native-$RELEASE.tar.zst" \
  --checksums "downloads/barry-distribution-$RELEASE-SHA256SUMS" \
  --pin "$PIN" --evidence native-linux-x86_64.json
```

Use `python.exe` on Windows. The evidence filename must be new and outside
the download directory. The driver checks the exact row and bytes before
extraction, then checks the inventory and release identity before running
examples. It starts with a fresh spaced working path, home and package caches,
not your user or checkout configuration. Executables, compiler prerequisites
and the installed Rust toolchain are not package caches. Use an unmodified
tool installation and a clean, absolute PATH. Do not install Barry globally,
pass source or loader overrides, or rely on IDE settings from a previous run.

`--prepare` explicitly authorizes connected **non-Barry** preparation only
where required below. Each attempt starts empty; no cache is exported.
Consumption runs in a separate process with index access disabled and an
external network fence. Linux requires `unshare` with user/network namespaces
and `ip` (loopback only); macOS uses `sandbox-exec`. On Windows use a
disconnected disposable VM or a supervised isolation launcher. To replace the
default fence, pass `--launcher ABSOLUTE_EXECUTABLE`: it must start the given
command with its argument list, environment, cwd, stdin and exit status intact
in a network-isolated context. This is a trusted **machine prerequisite**,
not a script from the download. For example, a device lab can keep USB and
loopback available while blocking external traffic. Disconnect the device
and its companion services too. The worker requires immediate no-route or
policy denial for IPv4 and IPv6 TEST-NET; timeouts or an in-progress connection
are not proof. A probe checks the fence, it does not create one. Run without
credentials; retain logs privately.

Choose `--host` from `linux`, `macos` or `windows` followed by `-x86_64` or
`-arm64` for the **consumer process**. Follow the extracted guide's exact
tool requirements. Select the corresponding filename, not a build directory:

| `--route` | Download and additional setup |
| --- | --- |
| `native`, `rust`, `java` | Matching tarball. CMake + Ninja (both library forms; Windows Developer shell and LLVM-MinGW), preinstalled documented rustup release plus native linker, or JDK 17+ respectively. Rust starts with empty `CARGO_HOME`. |
| `python` | Runtime tarball, `--prepare` for the hash-locked Pillow wheelhouse. |
| `python-source-host`, `python-source-wheels` | `python-source` tarball, `--prepare` for the producer tools in the inner sdist; native Linux or Apple silicon only. Run separately. Six wheels built does not mean six platforms executed. |
| `android`, `android-kotlin`, `android-prefab`, `android-camera`, `android-studio` | Android tarball; `--prepare --device SERIAL`, JDK 17, verified local Gradle 9.6.0, authorized Android SDK and `adb`. Use one connected target. CameraX uses controlled frames, not a physical lens. |
| `java-android`, `java-private`, `java-studio` | Java tarball; same Android setup. Packaged JAR by default, private only in the explicit private job. |
| `ios` | iOS tarball; `--device UDID` of a booted simulator matching selected Xcode and architecture. Exercises actual Swift, Objective-C and Xcode scheme builds, launches the simulator app. `xcodebuild` is not a GUI observation. |
| `xcframework` | `barry-xcframework-$RELEASE.zip` alone. Full Xcode, SwiftPM checksum and ordered simulator/device links only; no fixture app ships in this ZIP. |
| `wasm` | Wasm tarball and browser tools below. Runs the shipped JS/TypeScript direct and worker demos, including negative controls. |
| `flutter-desktop`, `flutter-android`, `flutter-ios` | Flutter tarball and `--prepare`. Use the host desktop, `--device SERIAL` for Android arm64 (set `GRADLE_HOME` to verified 9.5.0), or `--device UDID` for an arm64 iOS simulator. |
| `flutter-web-js`, `flutter-web-wasm` | Flutter tarball, `--prepare`, browser tools and free loopback port 8080. Both serial and isolated threading, missing terms, isolation failure and first opening of legal views after server shutdown. |

For an ART job add `--art-target arm64-v8a-16384` (or `x86_64` and/or
`4096` in the same pattern) to require a specific ABI and page size.
An APK alignment check alone does not establish that runtime result.

For browser routes supply `--browser-tools ABSOLUTE_DIRECTORY` containing
`node_modules` with Playwright 1.64.1 and TypeScript 7.0.2, Node on PATH and
`--chromium ABSOLUTE_EXECUTABLE` for compatible Chromium. Install these
prerequisites outside the kit before starting. Browser camera probes use
controlled tracks, not a physical camera.

Studio jobs require a supervised graphical session. Pass `--studio` with
the absolute Android Studio launcher that waits for the IDE to close.
Use only the fresh profile it opens, trust the verified project, select
the documented local Gradle and JDK, sync and run the default project
**without** route or sample flags, enable Gradle offline mode and close Studio.
At the second launch sync again disconnected, then close Studio. The
driver checks the project and both sync logs before launching and exercising
the app on ART. CLI builds alone do not count as IDE imports.

Exit 0 applies only to the selected route. Exit 1 indicates a failed check;
2 means a missing prerequisite or unexecuted runner. Preserve the JSON
including the original publication and suite identity, command outputs,
tool versions, cache and isolation state, expected cases, failures and limits.
Never retry to erase a failure. No runtime, signing, camera, qualification,
redistribution or original suite pass follows from a compile or link.
Acceptance never edits the release or creates a new report download.

The manual [Detached SDK acceptance workflow](../.github/workflows/sdk-acceptance.yml)
takes an authorized Docker workflow run ID, exact release and trusted list
digest. For [a waiting tag](#reviewing-a-tagged-docker-build) use the plain
version without `v` on the tag itself. For snapshot inspection keep the UTC
timestamp, commit prefix and any `-testsFailed` suffix; the request remains
in the `acceptance-request` ZIP. The planner records the selected producer
attempt. Use only a reviewed revision on disposable `sdk-consumer`
runners labelled by host and hardware as in the matrix. Set runner variables
`SDK_DEVICE`, `SDK_STUDIO`, `SDK_BROWSER_TOOLS`, `SDK_CHROMIUM` and
`SDK_LAUNCHER` where applicable (an actual isolation launcher is needed for
connected Windows runners). Studio rows are attended. Each job downloads
only its exact file and checksum list as raw files, including the unopened
SwiftPM ZIP. The request inventory starts every
row as unexecuted: a missing runner, missing evidence or nonzero outcome
blocks promotion. Keep the separately uploaded diagnostics and require
the matrix gate **in addition to** the original suite verdict, rights review
and any separately required physical-device, camera or GUI observations.

## Suite runner

Times are rough planning estimates for the test phase, excluding provisioning
and product builds. CPU quota, caches and worker count can make a large difference.

| `--suite` | What it tests | Expected duration |
| --- | --- | --- |
| `rust` | Rust library tests, single-threaded. No generated decoder smoke. | Around 40 minutes on a CI-class runner, including test compilation. |
| `unit` | Python APIs and records, build and packaging contracts, and Node protocol tests. No built scanner required. | Several minutes. |
| `generated` | Barcode writers and test-data generation: determinism, independent fixture truth, and cache validation. No cross-runtime decoder smoke. | Several minutes, depending on rendering and filesystem speed. |
| `integration-small` | All Rust and Python integration tests, plus one positive and one negative Scan per barcode family on every backend. Keeps the IATA cross-operation checks, both Wasm modes and the C++ ABI witness. | Allow tens of minutes; Rust tests and starting the consumers still take time. |
| `integration` | All Rust and Python integration tests, plus full generated decoder smoke and named cases across Rust, C/C++, Python, Java, and both Wasm modes. | Allow several hours; full decoder smoke is the main variable. |
| `all-small` | `unit` + `generated` + `integration-small`. This is the GitHub snapshot suite. | Allow tens of minutes, including the unit and generator checks. |
| `all` | `unit` + `generated` + `integration`. Includes Rust tests once and full decoder smoke; excludes developer and quality tests. | Allow several hours, plus the unit and generator checks. |
| `developer` | Optional verification of generated QR codes using an independent reader. | A short run once optional dependencies are installed. |
| `quality` / `quality-<family>` | Rust decoder accuracy on all or selected [generated cohorts](#current-generated-quality-lane), with percentage gates and mandatory named cases. Each scan enables only its cohort family. | Minutes per family; allow hours for all 14,000 ordinary images with one job. |
| `quality-allEnabled` / `quality-<family>-allEnabled` | Same accuracy gates and input cohorts, but each scan enables all supported families. | Usually slower than single-family mode; allow several hours for all cohorts with one job. |

```sh
.venv/bin/python tools/test.py --suite rust
.venv/bin/python tools/test.py --suite unit
.venv/bin/python tools/test.py --suite generated
.venv/bin/python tools/test.py --suite integration \
  --publication "$PWD/dist/publication.json"
.venv/bin/python tools/test.py --suite all
.venv/bin/python tools/test.py --suite integration-small
.venv/bin/python tools/test.py --suite all-small
```

Standalone attempts write `build/test-runs/<run-id>/test-results.html`. Open it for
the verdict and rerun scope; logs, result JSON, journals and the command's
exit code remain authoritative. Legacy evidence may not have measured times
or a recorded rerun command.

`--suite` accepts one of `rust`, `unit`, `generated`, `integration`,
`integration-small`, `developer`, `all`, or `all-small`, or one or more
[quality selectors](#current-generated-quality-lane).
`--publication PATH` defaults to `dist/publication.json`, the atomic
exact selection written by a successful `Build.publish` or Docker installation.
It is not a directory scan. Integration requires its complete scope; quality
requires Rust.
Neither lane uses unrelated leftovers in `dist`. Each referenced proof, its
source/config/assets, native receipt when present, and exact published copies
are authenticated. Recorded producer-tool paths need not exist on a consuming host. Receipts are unsigned
consistency evidence, not trusted-publisher signatures.

`tests/suite-inventory.json` is the sole dependency-classified unittest inventory.
Mixed modules use class/method IDs so that each public case has one lane:

- **rust:** the unfiltered Rust library libtest harness, single-threaded, with
  the provisioned Rust toolchain and offline Cargo dependencies. No generated
  smoke, Python test dependencies, Node, or prebuilt publication is required.
- **unit:** public records/options/geometry, loader/build contracts
  and Node protocol/value tests using controlled peers; no actual Barry product or ML.
- **generated:** real public generator/writer cases, including deterministic
  serial/spawn output, seed independence, strict cache reuse, corrupt destination
  and forged writer rejection, and byte payloads. The authenticated writer is mandatory.
- **integration:** actual current native API/consumer execution with prepared
  proof-selected product paths, Cargo regressions and Java/browser/C/Python
  generated functional scans.
- **integration-small:** the same Rust and Python integration tests and product
  prerequisites as `integration`, with the reduced generated decoder smoke.
- **developer:** optional verification of generated QR codes using an independent
  reader, never part of `all`.
- **quality:** opt-in current generated Rust percentage regression, outside the
  unittest inventory. It uses no Cargo, Node, browser or ML runtime.

`all` is unit + generated + integration; `all-small` substitutes
`integration-small`. Neither includes developer or quality. After prerequisite
and product preflight they run Rust, Python, Node and generated smoke in that
order. The runner logs its process-visible worker budget, fast
or physical core source, and visible Linux cgroup quota. It resolves capacity
in the process doing the work, not on the Docker host. `--jobs` remains a
quality-only option.

Cargo can compile its selected debug test harness; it does not rebuild product
libraries. The Rust phase reserves two worker credits per ordinary test and
four per test with a wider executor allocation. Eight credits admit four
ordinary Rust tests or two wide tests; a one-worker run stays entirely serial.
`all` and `all-small` discover
Python tests once with `BARRY_PUBLIC_TEST_SUITE=all` and checks the discovered
IDs against the inventory, then runs fixture-preserving subprocess shards.
The independent `SyntheticDatasetTests` methods run in separate processes.
The serial/spawn determinism and competing-publication methods run alone;
the seed/count method reserves two credits for its generator workers.
Developer checks stay outside ordinary discovery. Node overlaps
neutral files in separate processes and runs real process observers and
worker lifecycle tests alone. Product execution is selected
with `BARRY_TEST_BACKEND=rust`, `BARRY_BUILD_PROOF`, and both `BARRY_NATIVE_LIB`
and `BARRY_NATIVE_LIBRARY` pointing at the authenticated host shared library.
The runner replaces inherited `PYTHONPATH` with this tree's `tools` and `tests`.
Runtime `barry` imports use the selected interpreter's standard editable mapping;
the runner does not expose runtime source paths or reuse parent-workspace test support.

The runner then invokes generated smoke against exactly those four product
proofs. Java's maintained Maven tests execute during `Build.java`'s offline
`clean install` lifecycle (which includes verification), not through a second Maven build in the test runner.
Node protocol tests alone are not evidence of executing Wasm; generated smoke
starts the authenticated actual browser consumers for serial and threaded Wasm.
Generated smoke uses whole worker credits from the executing process's CPU
affinity, topology and container quota. Ordinary and named Wasm, Rust, C and
Java operations use up to `floor(worker credits / scanner participants)`
independent persistent shards, limited by eligible case groups. Eight credits
admit four two-participant scanners, or eight serial Wasm scanners. A scanner
whose unchanged allocation exceeds the quota runs alone; in-process ctypes
keeps one owner per target because it shares the native execution pool.

Reuse sequences, padding/option probes and variants of one case stay together.
Finite requests and browser startup/teardown run exclusively. The ordinary
all-formats linked DataBar witness uses an unlimited scanner budget on all
deployments and operations, with unchanged correctness checks and no special
shard isolation. The named projected EAN/UPC `REQUIRE_2` scan takes the exclusive
request gate on both Wasm variants. For persistent smoke processes, the report
records separate transport watchdogs: 60 seconds for startup, 120 seconds for
finite requests and 240 seconds for unlimited requests, ordinary and named.
Transport limits do not set scanner deadlines; the 1 ms probes are unchanged.
The runner drains and authenticates ordinary work before starting fresh named
owners; quality, benchmark and conformance scheduling is unchanged.

The smoke report binds an ordered ordinary shard plan to its exact journal,
and named replay reconstructs the expected partitions and outcome coverage.
Phase commands and verdicts are retained in `build/test-runs/.../results.json`.
Functional stage times are not isolated scanner performance measurements.

### Detached application gates (outside `--suite all`)

`all` exercises products in the build environment. It does not install a wheel,
resolve two Maven generations, compile a customer's Cargo project, deploy a web
app below a non-root URL, or run on Android. Run those checks separately from a
fresh consumer directory outside the checkout. Authenticate the selected
publication first; use its exact library, wheel, sdist, JAR/POM and AAR, not
the newest file in a cache. Use separate writable cache/output roots and
explicitly provision all toolchains and locked dependencies **before** going
offline. Preserve the artifact hashes, tool versions, commands and outcomes.
A missing runtime is an unexecuted gate, not a pass.

* **JVM.** Use a provisioned JDK 17+ builder, a Java 8 runtime, an applicable
  modern JVM and a fresh Maven repository seeded with the offline plugins.
  Install the genuine, separately authenticated `0.2.0` JAR/POM and the
  selected release's JAR/POM with `maven-install-plugin:3.1.3:install-file`.
  Build and run a client against each coordinate in a separate JVM. Check the
  old artifact still has its original digest; use Felix to check that imports
  pinned to the producer version resolve and `[0.2,0.3)` cannot wire to it. Compare
  the exported API with its sealed signature and reject a changed protected
  signature under unchanged identity. Inspect all JAR variants and the AAR;
  run the [standalone file example](../examples/java/README.md) on a lossless
  rendering of the public EAN fixture (expected `4004282542797`).
* **Android.** Use the authenticated AAR in an independent Gradle project, not
  the desktop JAR or a source classpath. The [picker](../examples/android/README.md)
  and [ART smoke](../tools/consumers/android/README.md) use their own Gradle 8.9
  closure. The [CameraX sample](../examples/android/camerax/) needs JDK 17,
  Gradle 9.6.0, AGP 9.5.1, SDK 36/build-tools 36.0.0 and CameraX 1.6.2 cached
  explicitly. Run `:app:assembleDebug :app:connectedDebugAndroidTest` offline
  with `-PbarryAar="$AAR"` and the selected API 24+ supported ART device. Check
  acquired proxy release, frame-correct transforms and stop/restart; record
  API, ABI, page size and controlled input. An assembled APK is not an ART run.
* **Rust.** Use the supported floor toolchain and an offline Cargo registry
  seeded for both crate and examples. Record `rustc +1.99.1 -Vv`; separately
  check rustdoc (`cargo +1.99.1 test --locked --offline -p barry
  --no-default-features --doc`) and JNI (`cargo +1.99.1 check --locked --offline
  -p barry --features jni`). From the public root:

  ```sh
  cargo +1.99.1 package --locked --offline --allow-dirty -p barry
  .venv/bin/python tests/fixtures/detached/rust/prepare.py "$CRATE" \
    src/java/src/test/resources/fixtures/ean_13-000000.gray.gz "$RUN/rust"
  for mode in defaults no-defaults; do
    (cd "$RUN/rust/$mode" && cargo +1.99.1 tree --offline -e features &&
      cargo +1.99.1 run --release --offline -- ../ean.gray) || exit 1
  done
  (cd "$RUN/rust/barry" && cargo +1.99.1 doc --offline --no-deps)
  CARGO_HOME="$BARRY_EXAMPLE_CARGO_HOME" cargo +1.99.1 run --release --locked \
    --offline --manifest-path examples/rust/Cargo.toml --example frame_loop
  ```

  `$CRATE` is the archive just produced, `$RUN` a fresh external directory.
  The stager inspects the shipped README/licenses and sets the two consumers'
  path dependencies to the **unpacked** crate. Also run the file CLI and the
  documented source-path quickstart; none of these link a distributed `.rlib`.
* **Python.** Use a clean Python 3.12+ venv for the installed client, with
  `PYTHONPATH`, `MYPYPATH` and `BARRY_NATIVE_LIBRARY` unset. Select the wheel
  for the interpreter's process architecture and exercise its bundled library.
  Stage the public generated controls and copy the
  [detached client](../tests/fixtures/detached/python/) outside the project:

  ```sh
  unset PYTHONPATH MYPYPATH BARRY_NATIVE_LIBRARY
  .venv/bin/python tools/generated_controls.py --output "$RUN/controls"
  cp -R tests/fixtures/detached/python "$RUN/client"
  cp examples/python/live_frames.py "$RUN/client/"
  .venv/bin/python "$RUN/client/archives.py" "$WHEEL" "$SDIST"
  .venv/bin/python -m venv "$RUN/venv"
  V="$RUN/venv/bin"
  "$V/python" -m pip install --no-index --no-deps "$WHEEL"
  "$V/barry-backend-info"
  "$V/python" "$RUN/client/headless.py" "$RUN/controls"
  "$V/python" "$RUN/client/live_frames.py"
  "$V/python" -m pip install --no-index --find-links "$WHEELHOUSE" "$WHEEL[images,typecheck]"
  "$V/python" "$RUN/client/micro_cli.py" "$RUN/controls"
  (cd "$RUN/client" && "$V/python" -m mypy --strict --warn-unused-ignores \
    --python-version 3.12 consumer_types.py)
  ```

  The archive check verifies that the wheel and source archive both use the
  Python package README as their Markdown description.

  The wheelhouse must contain compatible Pillow, `mypy==1.19.1` and its
  transitive dependencies. No editable mapping, ML runtime or codec is needed
  for the headless test.
* **Browser.** Use Node 20+, npm, the provisioned TypeScript 7.0.2,
  esbuild 0.28.2 and pinned Playwright/browser closure on this host:

  ```sh
  .venv/bin/python tools/verify_browser_app.py --product "$PWD/dist/wasm" \
    --engines chromium,firefox,webkit
  ```

  This is an offline install of the packed product, not a source-tree import.
  Exercise the [production example](../examples/browser/production/) at
  `/lab/scanner/` with ordinary and isolated origins. Verify strict TypeScript,
  asset paths/hashes/MIME and missing-asset 404s, then actual serial and
  threaded scans, find/supplied decode and acknowledged close. Run
  `tools/browser_process_consumer.mjs` against the selected product with
  `--self-test` and `--self-test-localization` in both modes, and check crash
  containment separately. Set `BARRY_PYTHON` to the absolute test interpreter.
  Synthetic video through Chromium's media-device API is **not** evidence of
  physical camera behavior. Do not change user permission settings.

### Generated smoke contract

Generated smoke bounds executable owners with separate **60-second initialization**
and **120-second request** transport watchdogs. These contain hung processes; they
do not impose, extend or restart a scanner API budget. Unlimited scans on CPU
emulation can approach the former 30-second transport bound. Actual API/outer
times, completion/stop flags and transport failures remain in the raw outcomes;
this functional lane is not timing or quality qualification.

In the HTML report, expand a generated-smoke target and operation to see which
behaviors it exercised, such as exact decode, option rejection, padded input,
or deadline handling. **Named control designs** explains how the selected
controls were made and what each recorded operation checks. A failed group
links to a concrete check and shows expected versus observed values when
recorded; open **Evidence and rerun** for its request, assertion, evidence
location, and supported rerun scope. Older evidence may have check labels
without design notes or comparison values.

The generated lane tests named-corpus construction and authentication. The
full `integration` and `all` suites also require all their named cases to decode.
Every selected case must pass independent exact truth and required metadata.
Generated quality and conformance keep their own full named gates; benchmark
correctness checks run their gate after every target's measured passes.

`integration-small` and `all-small` run a fixed pair of Scan checks for each
supported family on Rust, static and shared C, Python `ctypes`, Java, and serial
and threaded Wasm. With only that family enabled, read one independently
generated clean print exactly, then require a complete no-read on a print
from another family. The HTML report lists both checks for each family.
These are family checks, not a sweep of every subtype.

The same deployments still run the padded IATA 2 of 5 positive, invalid
selection, one-millisecond deadline and named reversed-print checks for Scan,
Decode Regions and Find Regions. The suite also keeps the C++ ABI witness,
raw-process rejection and recovery, and both reduced browser API self-tests.

Special calls use fresh owners only after all ordinary owners close and use
Unlimited API budgets (cap32 for scan). Generated smoke defaults to each
backend's full family mask, with additional explicit selection probes; the
quality lane uses its requested family mode.
They execute serially and never enter random counts, grading percentages or
benchmark samples/statistics. `special-cases/outcomes.jsonl` retains each
target/operation/type/case result, failure, error or not-run row and lifecycle
errors. Current replay authenticates complete source-defined coverage and
regrades results; stored pass flags cannot override a miss. Authenticated
pre-feature retained reports keep their historical random-only interpretation.

A valid finite budget does not promise completed search, even for a tiny image.
Range/representation checks must not require a finite call to complete on every
runtime. Clean functional controls use Unlimited; explicit expiry and empty-format
checks retain their separate contracts.

Cargo receives `RUST_TEST_THREADS=1` so independent image-reading test cases do
not compete. This schedules the harness only: scanner participant allocations and
tests that explicitly create concurrent callers remain unchanged. It is not a
claim that every concurrent execution path is free of timing failures.

## Focused physical family controls

The named fixtures are authored independently of the scanner. Use the same
pixels while changing the request: a Model 2-only request must not read or locate a
Micro QR body; Standard PDF417 must admit Full and Compact but not Micro.
The DataBar single-row and unresolved stacked-14 controls must preserve their
ambiguous labels with either matching child enabled. Cases cover sibling-only
selection, parent-off and zero-child selection. The independent supplied quads
are geometry, not recognition hints. Find Regions checks geometry without
asserting that a readable payload exists, including damaged bodies.

`databar-cc-a-ai-less-text` and `databar-cc-a-literal-parentheses` reconstruct
the reported symbol rows at their measured pitch and height, without
retaining the screenshots or printed captions. They require the exact linked
bytes `2D-data` and `(21)2D-data`, respectively, at byte offset 16, together
with CC-A linkage and whole-symbol geometry.

The named Limited CC-A, Expanded CC-B variable join and Limited CC-B escape
fixtures reuse those same pixels for omitted, off and explicit-on requests on
each owner. Off must produce exactly the independently framed primary
(`0113112345678906`, `10ABC`, `0113112345678906`, respectively), with
`LINKED_UNREAD`, primary geometry and no secondary offset or packets. The
supplied owner exercises both full-body and primary quads; Unlimited Find
Regions must return the same geometry with either setting, ignoring timings.
Use `--special-only --symbology GS1_DATABAR` with fresh, matched build proofs
in the [product smoke command](#explicit-product-smoke-and-retained-failures).

For the CLI recheck, generate the named GS1 DataBar PNGs:

```sh
run=$(mktemp -d)
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --corpus special --symbology GS1_DATABAR --output-dir "$run"
image=$(printf '%s\n' "$run"/special-cases/gs1_databar/*/images/databar-cc-a-ai-less-text.png)
lib=/absolute/current/libbarry.dylib
.venv/bin/python -m barry "$image" --library "$lib" --symbologies GS1_DATABAR
.venv/bin/python -m barry "$image" --library "$lib" --symbologies GS1_DATABAR \
  --no-databar-read-linked-component
```

Expect `01123456789012312D-data` and CC-A offset 16 by default, versus
`0112345678901231` and `LINKED_UNREAD` with the preference off.

For a reusable image rather than a raw plane, generate the named Micro QR M1
control and pass its PNG to the CLI with a matching ABI16 host library:

```sh
run=$(mktemp -d)
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --corpus special --symbology QR_CODE --output-dir "$run"
.venv/bin/python -m barry \
  "$run"/special-cases/qr_code/*/images/qr-micro-m1-12345.png \
  --library /absolute/current/libbarry.dylib \
  --symbologies QR_CODE --qr-subtypes MICRO_QR
```

Use `libbarry.so` on Linux. The image's independent truth is text `12345`,
subtype `MICRO_QR`, version 1 and `DETECTION_ONLY`. The PNG is also input for
the [Java file example](../examples/java/README.md) and
[browser example](../examples/browser/README.md). For focused checks against
selected current products, add `--special-only --symbology QR_CODE PDF417
GS1_DATABAR` to the [generated smoke command](#explicit-product-smoke-and-retained-failures).
These are functional assertions, not observed outcomes or substitutes for the
ordinary quality gates.

## Optional developer tests

Optional developer execution requires explicit installation:

```sh
.venv/bin/python -m pip install --only-binary=zint-bindings -e '.[dev]' zxing-cpp
.venv/bin/python tools/test.py --suite developer
```

The developer lane requires zint-bindings to generate QR codes and zxing-cpp to
read them. It is not a scanner runtime test.

## Current generated quality lane

From the standalone checkout after installing editable `.[dev]` and building
a current Rust-containing publication (`tools/build.py --target rust` or
`--target all`), select the cohorts and scan mode. The Rust runner authenticates
the complete publication before choosing the
installed binary for the Python process's OS and CPU ABI. An incompatible or
absent host-only slice fails before launch. File and streamed requests use the
same selected binary, receipt and original timeouts. No local Rust compilation
or toolchain is needed to launch it.

These commands are alternatives. The first two select all thirteen cohorts;
the latter two select the same subset with different formats enabled per scan.

```sh
# All cohorts; only the cohort family enabled for each scan.
.venv/bin/python tools/test.py --suite quality
# All cohorts; all families enabled for each scan.
.venv/bin/python tools/test.py --suite quality-allEnabled
# Selected cohorts; only the cohort family enabled for each scan.
.venv/bin/python tools/test.py --suite quality-qrcode quality-pdf417 quality-gs1databar
# Same selected cohorts; all families enabled for each scan.
.venv/bin/python tools/test.py --suite quality-qrcode-allEnabled quality-pdf417-allEnabled quality-gs1databar-allEnabled
```

`quality` selects all thirteen cohorts. `quality-<slug>` selects one; slugs are
the family names lowercased with underscores removed (`EAN_UPC` → `eanupc`).
`quality-eanupc` requests only bit `0x20000`; `quality-eanupc-allEnabled` searches
all thirteen families (`0xfee70`) on the same retail inputs. EAN-13, EAN-8, UPC-A
and UPC-E are subtypes, not independent quality selectors.
`quality-qrcode` requests `0x200` and `quality-pdf417` requests `0x800`.
Use their `-allEnabled` forms on the same cohorts to search all families.
There is no live `quality-micropdf417` selector.
`quality-itf` requests only bit `0x40000`; `quality-itf-allEnabled` searches all
families on the same producer16/profile5 mixed inputs. There is no `quality-itf14`.
`quality-maxicode` requests only bit `0x4000`; `quality-maxicode-allEnabled`
searches all families on the same inputs, including named replay.
`quality-gs1databar` requests bit `0x8000`; `quality-gs1databar-allEnabled`
requests all formats on the same DataBar inputs.
`quality-dotcode` requests bit `0x10000`; `quality-dotcode-allEnabled` searches
all formats on the same DotCode cohort. Exact bytes and stable lattice/control
metadata must match. Correction counts are checked on named controls, not noisy
ordinary scenes.
Combine selectors with spaces or repeat `--suite`. The union runs once in
family ID order, regardless of argument order. An aggregate covers every cohort
in its mode. `quality-allEnabled` selects all cohorts and searches all formats;
suffix each per-format selector with `-allEnabled` to do the same on a subset.
Mixing modes or combining a functional lane (including `all`) with another suite
exits 2 before a run starts.

No archived inputs, network access or separate command preparation are needed
by default. Each admitted job renders one case for its Rust owner. The generator
encodes and normalizes the same PNG or JPEG bytes as the standalone exporter,
then transfers the grayscale plane to Rust without writing image, sidecar or
supplied-region files. Named controls also stream, after the ordinary owners close.
`--publication PATH` selects an exact Rust-containing publication.

Use `--persistent-test-data` to bulk-generate or validate ordinary datasets
before scanning, retain them in `build/testdata` (or `--cache-root PATH`), and
retain named inputs in the run directory. A corrupt current cache destination
fails without deletion or repair; memory runs do not access it. Only persistent
quality accepts `--cache-root` or `--frozen-nonretail RESULTS_JSON`. The latter
authenticates selected seed-zero producer14/default-profile nonretail manifests
from the named prior report, without regenerating or modifying them. EAN/UPC,
ITF, QR and PDF417 always use their current recipes.

```sh
.venv/bin/python tools/test.py --suite quality-allEnabled --jobs 1 --persistent-test-data \
  --frozen-nonretail /path/to/prior/results.json
```

The full ordinary lane scans **14,000 images**: one
**2,000-image** EAN/UPC cohort, and **1,000** images each for the other twelve
families, seed 0, packaged default profile. There are no count, profile,
threshold or backend switches.

`--jobs` is the maximum number of outstanding ordinary image jobs. Each slot
owns a persistent Rust process, with private raw scratch only in persistent
storage mode. Omission selects
`max(1, physical_cores // 2)`, e.g. 1 → 1, 7 → 3 and 8 → 4. On macOS
[`hw.perflevel0.physicalcpu`](https://developer.apple.com/documentation/kernel/1387446-sysctlbyname/determining_system_capabilities)
counts only the fastest tier, so a Mac with four performance and four efficiency
cores defaults to two jobs. Linux counts physical sibling groups within the
process affinity without distinguishing performance tiers. If the applicable
topology is unavailable, the runner reports it as unknown, warns, and defaults
to one. Explicit integers from 1 through the available logical CPU count work
even then; invalid values fail with exit 2. `--jobs` and `--persistent-test-data`
are quality-only. Jobs do not set generator process counts or change each scanner's
automatic `min(2, available CPUs)` participant limit. Extra owners consume
resources and can oversubscribe CPUs.

The Rust owner must support all thirteen families. Unsuffixed selectors request
only the cohort family; `-allEnabled` requests every supported family, not just
the selected cohorts. Ordinary calls request **500 ms** for selected-family
searches and **1,000 ms** for all-enabled searches, always with max 32 regions.
All ordinary requests enable every child of an enabled family, not the subtype
from fixture truth.

For QR, PDF417 and DataBar, named Find Regions controls request only the
structural families under test, including both in the DataBar/MicroPDF417
neighbor. That keeps exact structural multiplicity checkable without counting
untyped linear proposals as physical subtype observations. Named scan and
supplied decode retain the selected/all-enabled scope except for explicit
negative controls. The ordinary quality requests are unchanged.

Run `quality-hanxin` and `quality-hanxin-allEnabled` separately with `--jobs 1`
on the same frozen profile5 producer18 Han Xin cohort. Each needs 900/1,000
strict successes; the 500 ms and 1,000 ms gates do not include the named
Unlimited GS1 and exclusion controls. Do not run competing image or build work.
An exact, in-budget deadline result can count toward either gate.

Every ordinary EAN/UPC call and every ordinary all-enabled call enables all four
retail subtypes with **Read if found**, independent of the input's truth.
Ordinary ITF probes enable Standard, IATA and ITF-14 with unrestricted digit
length, independently of fixture truth. All three 90% floors apply separately:
630/700 Standard, 135/150 IATA and 135/150 ITF-14. Strict grading also requires
the exact subtype and digits, multiplicity, joint polygon overlap and both clocks.

The QR cohort schedules Model 1 / Model 2 / Micro QR in a 150/700/150 split.
In addition to the family floor, the separate subtype floors are 135/150,
630/700 and 135/150. Strict grading compares exact text and independently
scheduled subtype, version, error-correction class and mask. The PDF417 cohort
schedules 350 Full, 350 Compact and 300 Micro, with independent floors of
630/700 Standard and 270/300 Micro. Strict grading compares the physical
`full`/`compact`/`micro` variant, exact bytes and applicable layout/control
evidence. The Micro stratum covers all 34 legal MicroPDF417 sizes.
DataBar retains the seven physical print shapes × three linkage pairings, with
scheduled breakdowns for all 21 combinations. Grading checks observable layout
and exact component/packet truth, not a guessed seven-way layout.

Each nonretail family needs **900/1,000** strict successes except GS1 DataBar,
which needs **800/1,000**. EAN/UPC independently needs **900/1,000 bare** and
**900/1,000 supplemented** successes; a stronger half cannot make up for a miss in
the other. Each subtype schedules 250 bare, 125 two-digit and 125 five-digit
images. Strict grading requires exact family, payload, multiplicity, retail
subtype and counted supplement (including leading zeros and absence), joint
one-to-one geometry IoU ≥ .80 and both public grading clocks within budget.
The stop reason does not affect the grade. A supplemented input needs its combined
text and combined body geometry; a primary-only optional response is a miss.
Returned detections are not filtered by family.

Named cases use the requested family masks and are mandatory, serial Unlimited
calls after ordinary owners close. Named EAN/UPC cases exercise all five policies,
and the QR, PDF417 and DataBar cases exercise physical selection in full-image
scan, supplied-region decode and Find Regions independently of ordinary grading.
The regular MaxiCode cohort schedules 200 images each for modes 2–6. Its gate
checks exact bytes and carrier, ECI and append semantics, with exact correction
counts checked on controlled mutations rather than on ordinary noisy scenes.

Stderr identifies the selected cohorts and detection mode, then prints flushed
stage starts and a heartbeat every five elapsed seconds, including during cold
generation or validation. For example,
`phase=preparing ... preparing QR_CODE (4/12)` is a family count;
`phase=scanning ... scanning 427/13000 (3.3%), in_flight=4/4, strict_successes=390`
counts journaled outcomes and outstanding work, not CPU utilization. Format
totals appear as they finish. The final stderr line gives the verdict and report
path in a fresh `build/test-runs/<timestamp>-<id>/`. The schema-4 `results.json`
records `settings.input_storage` (`memory` or `persistent`), input/product identity,
job and per-owner allocations, per-family counts,
ordered `settings.selected_types`, `settings.all_enabled`, and full request
options by cohort. It reports EAN/UPC success and failure by subtype × supplement
length and by bare vs supplemented, using scheduled denominators (including
errors and not-run). It also reports QR, PDF417 and ITF subtype strata and
Aztec, MaxiCode, DataBar and DotCode diagnostics, separately from the named
verdict. Selected-family v7 and all-enabled v8 count exact results returned
within their respective 500 ms and 1,000 ms budgets even on a deadline stop.
Earlier reports retain their original budgets, masks, wire epochs and grading.
A subset pass covers only selected cohorts.
`outcomes.jsonl` retains scheduled input, request and strata identities even for
errored or unattempted work. Memory rows add artifact digests only once
materialized; result-bearing rows retain the actual echoed request. To regrade
the ordinary and mandatory named journals without scanner execution:

```sh
PYTHONPATH="$PWD/tools:$PWD/tests" .venv/bin/python tools/current_generated_quality.py \
  --replay /path/to/results.json --mode current --sha256 EXPECTED_REPORT_SHA256
```

For archived raw9/options5 quality reports use `--mode subtypes-raw9`.
That mode authenticates the original nine-word echoes and named schedule; it
does not add the live linked-component word or accept a raw9 owner.

Memory replay requires the matching generator, writer and codec contracts and
recreates only materialized members. Persistent replay uses the retained
manifests and datasets. Exit `0` means all gates passed, `1` means a complete
gate miss, and `2` means a prerequisite, integrity, protocol, owner or reporting error.

Stdout prints one final ordinary table in scheduled format order. `Success`
counts exact in-budget passes. `Fail` counts no decode, payload mismatch or
geometry mismatch; `Over budget` counts calls that fail the clock check.
`Deadline stops` counts every deadline stop, independently of pass or fail,
and is also recorded as `deadline_stops` for each family in `results.json`.
Inspect `result.stop_reason` in `outcomes.jsonl` for individual calls.
`Error` and `Not run` count errors and unattempted work separately. Named
results do not contribute. A partial run prints the available counters; if no
ordinary results are available, stdout says so instead. A failed stdout write is
a reporting error.

Fully materialized cohorts have the same input fingerprint and planned sequence
across storage modes, job counts and detection modes for the same generator
contract and selection. An incomplete memory cohort has no manifest digest or
aggregate fingerprint. Contention may change which calls meet their real deadlines;
avoid competing builds or image runs when comparing quality. Single-format results
measure recognition, not all-format discovery. Neither mode is an isolated
performance benchmark, a historical qualification result, or a change to
historical evidence admission rules.

## Extended decoding quality campaigns

`tools/generated_decoding_quality.py` replays frozen scanner campaigns, separate
from the current `tools/test.py --suite quality` lane. It runs one selected
backend per invocation. The historical policy fixes the counts; the CLI has no
`--count` option. `--symbology all` means the nine linear formats, not all thirteen:
invoke each matrix or stacked format separately.

| Policy | Each linear format | QR Code and Data Matrix, each | PDF417 and MicroPDF417, each |
| --- | ---: | ---: | ---: |
| `rust-first-localized-v1` (default) | 200 | 1,000 | Not included |
| `pdf417-rust-localized-v1` or `pdf417-rust-core-count-localized-v1` (Rust only) | 200 | 200 selected from each frozen 1,000-image parent | 1,000 |

A format passes at **90% or higher**: at least 180/200 or 900/1,000 strict
successes. A strict success requires matching payloads and types with exact
multiplicity, one-to-one fitted polygon IoU ≥ 0.80, both API and public-wrapper
clocks ≤ 500 ms, and no deadline stop. The scan uses a 500 ms budget and a
32-region cap. Named cases must pass separately and do not count toward those
percentages. By default each run writes `summary.json` (including `per_type`),
`outcomes.jsonl` and failed-image lists under `build/decoding-quality/run-*/`.
Exit status `1` means a complete run missed a gate; `2` means a prerequisite
failed or the run was incomplete.

**Frozen inputs required.** The quality runner neither generates missing cohorts
nor accepts newly generated substitutes. The current generator loader rejects
the oldest frozen linear, QR Code and Data Matrix cohorts in the live scan path,
even if their files are available. `--source-root` authenticates archived producer
sources where required; it does not switch the active loader. To reproduce those
runs, use the matching historical tool revision, its dependencies and the
original datasets. A clean current checkout and an `all` build are not enough.

On a compatible checkout with the original inputs, run from the public root.
Take the Rust proof path from the `proofs` array in `dist/publication.json`;
choose a fresh filename for the prepared commands:

```sh
proof="$PWD/build/releases/<generation>/rust/build.json"
commands="$PWD/build/quality-rust-commands.json"
.venv/bin/python tools/prepare_consumers.py prepare --target rust \
  --build-proof "$proof" --output "$commands"
.venv/bin/python tools/generated_decoding_quality.py --backend rust \
  --build-proof "$proof" --consumer-commands "$commands" \
  --cache-root /absolute/frozen-testdata --symbology QR_CODE
```

For the default policy, substitute `DATA_MATRIX` or `all` to run those cohorts.
For the stacked-format policies, select `--qualification-policy` explicitly
and pass `--fixed-inputs /absolute/frozen-inventory.json` with the recorded
`--data-root` and `--source-root`. The core-count policy admits one image at a
time; use the recorded participant allocation (`prepare --participants N`) for
a comparison. Do not run other scans or builds alongside timing measurements.

To **generate images and ground truth only**, without running or grading the
scanner, the current checkout can use:

```sh
PYTHONPATH="$PWD/tests" .venv/bin/python -m barry_testdata \
  --corpus random --symbology all --count 1000 --seed 0
```

### Historical campaign test harness

`tests/campaigns/generated_quality.py` owns the historical cohort cache cases,
the real producer7 Data Matrix1000 case and the frozen generated quality gates.
Its filename is deliberately outside `test_*.py` discovery. It is not part of
`unit`, `generated`, `integration` or `all`; no ordinary lane starts a historical
quality campaign. The small current-generator tests use current generation/load
contracts without claiming historical qualification.

Choose and authenticate all prerequisites explicitly, then invoke the campaign
directly (this is an expensive qualification command, not a relocation smoke):

```sh
.venv/bin/python tests/campaigns/generated_quality.py \
  --cache-root /absolute/campaign-cache \
  --build-proof /absolute/current/build-proof.json \
  --consumer-commands /absolute/current/consumer-commands.json \
  --backend rust \
  --data-root /absolute/frozen-data-root \
  --source-root /absolute/authenticated/archived-producer-root
```

The backend defaults to `rust` and accepts only the runner's existing `MODES`.
Pass these paths/options directly, not through the former `BARRY_TEST_*`
campaign environment configuration. Missing or corrupt requested prerequisites
fail rather than skip or generate replacement data. Current execution must match
its own exact public preparation proof/commands and public source closure.

Historical replay/fixed-input commands require explicit frozen datasets and
inventories. `--data-root` identifies the recorded data/inventory owner;
`--source-root` identifies a digest-matching producer source archive. Their
defaults are public-only, never an implicit parent lookup. An old producer9
contract may require the preserved pre-refactor producer source tree; current
source is not an interchangeable substitute. Missing archived source bytes are
a failed prerequisite, not an authentication waiver. Frozen linear200, QR1000,
DM1000 and stacked parent/sparse profiles retain their exact hashes, indices,
counts, timing and grading rules. They are reader/replay protocols, not recipes
to regenerate through the current generator. These commands do not overwrite
historical inputs, relabel old reports or clear retained failed quality gates.

## Canonical inputs shared with mobile regression consumers

```sh
.venv/bin/python tools/generated_controls.py --output "$PWD/build/mobile-controls"
```

The destination must be fresh. This command performs no decoding. It selects
**37 baseline controls** prior to adding named and fixed controls: for most
families use `count=30`, `seed=0`, indices **0, 10, 20**; EAN/UPC uses count 40,
indices **0, 10, 20, 30** and ITF uses count 60, indices **0, 40, 50**. Selection
precedes rendering. The command invokes the maintained generator recipes and
renderer directly; no private baseline module is imported and no easier image is selected after a
consumer fails. Only those predetermined baseline images are rendered, and their
source-bound contracts and independent sidecars remain under `baseline/`.
Saved and normalized image hashes are authenticated by the shared public input
helper before raw planes are written.

Additional fixed and named controls include independent
EAN-13 `4006381333931`; explicit Full, Compact and Micro witnesses under `PDF417`; and an
adjacent long binary Data Matrix followed by short text `A`. The independent EAN
is drawn from the public encoder's integer bar/space runs; Data Matrix uses the
authenticated independent writer at 26×26 modules. Binary bytes include NUL and
high bytes and are never passed through a text-only decoder. Nine Aztec controls
cover a long Full layer-32 binary result, a short binary result, both variants,
UTF-8 and segmented ECI, GS1, structured append and reader initialization.
The separate `aztec_negative_checks` array covers a valid body beyond the
payload correction radius, an unsupported Rune and concentric artwork.
Fifteen MaxiCode controls cover modes 2–6, including numeric and space-padded
alphanumeric carrier fields, an encoded carrier header, exact binary and opaque
ECI payloads, enhanced ECC, both append parts and the exact one-secondary-word
mutation. Separate `maxicode_negative_checks` and `maxicode_multi_checks` arrays
keep rings-only, invalid orientation, lookalike, uncorrectable data and multiple
body scenes outside the single-body positive array.
Named singletons include `qr-micro-m1-12345.gray`, `pdf417-compact-barry-417.gray`
and `databar-omnidirectional-standalone.gray`. Multi-body and negative family
scenes live in `qr_family_cases`, `pdf417_family_cases` and `databar_scene_checks`
rather than the positive `controls` array.

`controls.json` has `schema_version: 1` and an ordered `controls` array. Each entry
contains:

| Field | Contract |
|---|---|
| `file` | Raw grayscale filename relative to the output directory itself |
| `width`, `height`, `stride` | Pixels, pixels, bytes per row; generated planes are tight L8 |
| `symbology` | Current sparse C family ID, not a string or mask |
| `text` | Exact text, or JSON null when no text view exists |
| `payloadHex` | Exact counted bytes; linear/QR entries equal UTF-8 text bytes |
| `role` | Named fixture purpose (for example `clean`, `long-binary` or `append`) |
| `corners` | Flat eight finite x/y pixel-edge coordinates, independent full-body quad |
| `sha256` | SHA256 of the raw plane |

C families are CODE_128 (5), CODE_39 (6), CODE_93 (7), QR_CODE (10),
DATA_MATRIX (11), PDF417 (12), AZTEC (14), MAXICODE (15), GS1_DATABAR (16),
DOTCODE (17), EAN_UPC (18) and ITF (19). ID 13 is retired.
Raw final-row padding is not required: `(height-1)*stride + width` bytes
suffice. Text absence differs from empty text. `generation` carries
source/environment/writer contracts. QR control truth uses `qr_subtype`,
`qr_version`, `qr_error`, `qr_mask`; PDF417 truth carries `pdf417_subtype` and
physical `variant`. DataBar control truth keeps the intended printed `shape`
separate from the expected observed layout.
These are generated integration fixtures, not publisher signatures. The same
manifest and **output directory as input root** are used by the
[iOS](../tools/consumers/ios/README.md) and [Android](../tools/consumers/android/README.md)
consumers. Do not create another mobile preparation implementation.

## Explicit product smoke and retained failures

```sh
.venv/bin/python tools/generated_smoke.py \
  --build-proof rust=/absolute/current-release/rust/build.json \
  --build-proof java=/absolute/current-release/java/build.json \
  --build-proof wasm=/absolute/current-release/wasm/build.json \
  --build-proof wasm-threads=/absolute/current-release/wasm-threads/build.json \
  --output "$PWD/build/generated-functional-smoke"
```

`--symbology NAME [NAME ...]` selects canonical formats (`all` alone is the
default). `--special-only` skips ordinary control construction, not named-corpus
authentication or independent checking. For example, a fresh Rust-only
special run executes the one Data Matrix case in scan/supplied mode on
Rust, C-static, C-shared and ctypes: eight mandatory outcomes. Formats without
named cases retain authenticated 0/0 inventories, not skipped tests. Selecting a
known empty format is a valid empty special-only run; unknown/empty selections
fail before output.

The normal smoke runs the scheduled positive and negative controls separately
from the named journal. A decode mismatch exits 1; preflight, input, transport,
lifecycle or not-run failures exit 2. Passing ordinary controls cannot rescue a
named-case miss. Neither mode is a timing or quality qualification.

Assignments are repeatable but each target may occur only once; at least one is
required. Omit a target only for an explicitly narrower functional run. Paths are
not inferred from filenames or the newest directory. Every selected product and
its actual runtime is prepared/authenticated **before generation or scanning**.
A Rust proof also supplies the already compiled C-static and C-shared consumers
and the ctypes library, without another builder. Every maintained deployment,
including Java and both Wasm modes, is in scope for all thirteen supported families.
Default-all scans do not derive a mask from expected truth. Separate format
selection and geometry controls exercise explicit masks.

The current C-static, C-shared, Rust, Java and browser process consumers use
[raw protocol 11](../tools/raw_protocol.py) with options contract 6 and capability
`0xfee70`. Scan and Find Regions requests are 16 TAB-separated fields:
`width`, `height`, `stride`, `budget_ms`, `enabled_mask`, `ean_upc_subtypes`,
`supplement_policy`, `itf_subtypes`, `itf_min_length`, `itf_max_length`,
`qr_subtypes`, `pdf417_subtypes`, `databar_subtypes`, `databar_read_linked_component`,
`cap`, `path`. Supplied decode appends the JSON regions path as field 17.
Rust's binary stdin transport uses the same first 15 numeric fields, followed
by the existing pixel/region lengths and byte segments instead of paths.
Budget `0` is Unlimited; ITF maximum `-1` means unbounded. The linked-component
word must be `1` (read, the typed default) or `0` (skip) even with the DataBar
family disabled. Responses echo the submitted selection, including all three
child masks and the linked-component word, not an effective mask recomputed after
dropping empty children. Decoded records carry nullable `qr_info`,
`pdf417_info`, `data_bar_info` and `han_xin_info` arms for their corresponding
families. The Han Xin arm is non-null only for decoded Han Xin records. Prior
wire versions retain their own schemas, selections and schedules for historical replay.

Each consumer executes one image at a time with separate full-scan and
supplied-independent-geometry sessions. Finished outputs must contain exactly one
barcode of the expected type, exact text presence/value and exact counted bytes.
Completion and stop flags remain visible, including finished partials; exhaustive
search completion is not an additional functional or quality floor.
Full/Compact/Micro variants are additionally checked. Localization output is not
fed back as a supplied-region hint. Supplied calls must report zero localization
time. The binary-long/short pair uses the same session/output owner, and all prior
independent result dictionaries are compared unchanged across reuse/options and close.

Additional checks use the independent EAN with 17 extra bytes between rows but
**no final-row padding**, an explicit empty format set (valid, no results), and a
valid **1 ms** call (empty deadline, no participants). Session forwards the public
budget once and retains original entry-clock/deadline behavior; the script does
not reset clocks or turn an expired finite budget into unlimited execution.

Executable sessions retain caller-selected transport watchdogs, separate from
public API durations. The browser bridge adds no second fixed per-request timer
that would preempt a valid long/Unlimited call. Startup/shutdown remain bounded
and birth-guarded; transport expiry is a failure, not a fabricated API deadline.

`results.json` retains every attempted result and error with target, operation,
control and check. Failed functional images are preserved, not replaced by easier
controls; later attempts continue where the session permits. Initialization,
transport, authentication and close failures also make the run fail. A failed run
exits nonzero and remains available for diagnosis. Existing output directories
are refused. Timings are recorded as returned API facts, not promoted to
performance/quality claims. Real mobile runtime, cross-host SDK-free compilation,
and photographic-workflow acceptance require their separate observed
checks; shipping these scripts does not claim any such execution.
