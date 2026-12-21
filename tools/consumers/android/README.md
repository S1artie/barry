# Android AAR / Prefab regression consumer

MIT License - see LICENSE file in the project root for details.
SPDX-License-Identifier: MIT
Copyright (c) 2026 Barry contributors

Barry's regression consumer code is covered by the [MIT License](../../../LICENSE).
The AAR retains the separate notices for bundled components.

[Barry on GitHub](https://github.com/S1artie/barry)

This app consumes an **explicit built Barry AAR**, not a Maven download or source-library substitution. Java JNI12 and the independently Prefab-linked C ABI16/options6 probe the thirteen-family product (`0xfee70`) and exercise every staged single-body control. Owned Java QR, ITF, EAN/UPC (including attached digits), PDF417, Aztec, MaxiCode, GS1 DataBar, DotCode and Han Xin snapshots survive reuse and close. Owners use automatic participant allocation and unlimited original native call budgets.

This maintained protocol/regression harness lives under `tools/consumers/android`.
It is separate from the teaching image-picker example in
[`../../../examples/android/README.md`](../../../examples/android/README.md).

## Explicit prerequisites and acquisition

Use JDK17 (`JAVA_HOME`), an authorized Android SDK (`ANDROID_HOME`), platform35, Build-Tools35.0.0, NDK27.2.12479018 and CMake3.22.1. Install the SDK/platform/build/CMake prerequisites deliberately using your authorized procedure. Barry's Android-selected build/provision entrypoints alone may reuse or acquire the pinned official NDK and accept only its package-required agreement; this consumer does not install SDK packages or accept unrelated agreements. AGP is8.7.3, Gradle is8.9, compile/target SDK35, minimum SDK24. Both arm64-v8a and x86_64 are built. Use extracted native packaging (`useLegacyPackaging=true`), already configured here.

Also preserve the sealed `libbarry.so` bytes: `keepDebugSymbols += ['**/libbarry.so']` prevents AGP stripping from invalidating `loadPackaged`'s SHA-256 check. The configured Prefab helper uses both `-z,max-page-size=16384` and `-z,common-page-size=16384`; the latter also aligns the RELRO end. Inspect the packaged ELF segments as well as ZIP alignment.

Optional **explicit network acquisition** of Gradle only:

```sh
python3 provision-gradle.py --destination /absolute/fresh/gradle-tools
```

The official [Gradle8.9 binary checksum](https://services.gradle.org/distributions/gradle-8.9-bin.zip.sha256) is `d725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab`. The provisioner authenticates that archive before extraction. Gradle and Android tooling retain their upstream licenses; this app is MIT.

Populate the selected Gradle cache with the pinned AGP and actual tool archives as an explicit, authorized provisioning operation before an offline build. With the AAR and input directory already present, run the following **only during provisioning**, with network access explicitly authorized:
Use the selected library release from the delivery's `publication.json` in place of `X.Y.Z`.

```sh
/absolute/gradle-tools/gradle-8.9/bin/gradle --no-daemon \
  -PbarryAar=/absolute/barry-X.Y.Z.aar -PbarryControls=/absolute/generated-controls \
  :app:prepareSmokeDependencies
```

This task resolves raw debug/release classpaths, the Prefab CLI, host AAPT2 and release-lint archives without compiling, running lint, dexing, building native code or packaging an APK. Gradle's ordinary `dependencies` report alone does not acquire every archive needed by the later offline tasks. The preparation task can also verify an already prepared cache with `--offline`.

Normal builds below always use `--offline`; missing artifacts fail rather than downloading. They also preflight installed SDK/NDK/CMake files. No Gradle wrapper downloads anything implicitly.

## Generated raw inputs

Supply a fresh, explicitly selected public generated-control directory, not camera images, decoder-derived truth, archived qualification inputs or SDK data. Its `controls.json` contains an ordered `controls` array. Each element has:

```json
{"file":"itf-iata-00123.gray","width":640,"height":480,"stride":640,"symbology":19,"text":"00123","payloadHex":"3030313233","role":"itf-iata-00123","itfSubtype":"IATA_2_OF_5"}
```

The numbers above illustrate the schema, not a shipped fixture. Supply corresponding real generator output; `file` is relative within that directory. Pixels are unsigned row-major grayscale, exactly `(height-1)*stride+width` bytes, with dimensions 1..65535 and at most 100 million pixels. `payloadHex` is exact bytes for Data Matrix, PDF417, Aztec, MaxiCode and DotCode; for linear/GS1 DataBar it is UTF-8 text. QR `payloadHex` is authored in its declared `encoding`, and C/Java return decoded text only. Both paths require one expected barcode per image. Include the adjacent binary/short Data Matrix pair, Compact/Full and long/short binary Aztec witnesses, and the named MaxiCode controls. Staged GS1 DataBar controls compare layout, linkage, byte boundaries, ordered additional transmissions and valid primary votes independently; the report gives the observed GS1 DataBar count. MaxiCode mode 6 data is never executed.

DotCode uses ID 17 and exact `payloadHex` independently of optional `text`. Both owners compare ordered ECI changes, macro format, GS1 and programming flags, one-based append, rows, columns, mask and controlled corrections. C checks `0x2ee70` exclusion, `0x10000` selection and unknown-bit `0x100000` rejection; Java verifies omitted and DotCode-only selections.

QR uses ID 10 and requires `qr_subtype`, `qr_version`, `qr_error` and `qr_mask` on every control. PDF417 uses ID 12 and requires `variant`, derived `pdf417_subtype`, `rows` and `columns`; ID 13 is retired. Both C and Java verify physical metadata and use matching, nonmatching and empty subtype selections on unchanged Micro QR M1 `12345`, Compact PDF417 `BARRY-417`, and standalone Omnidirectional DataBar witnesses for scan, geometry-only localization and supplied decode. Supplied decode uses the independent manifest quads, not localization output.

On Java, the consumer passes raw-frame dimensions and the eight manifest coordinates
to `Region.fromCorners`. Its Compact PDF417 control also supplies an unread proposal
before the readable one: only the committed read is returned, with no localization
time. There is no dummy caller bound or positional join between reads and proposals.
The Java retail override starts from the scanner's discovered families using
`SymbologyOptions.defaultsFor`; exact matrix messages use `ExactPayloadDetails`,
while the QR comparison is explicitly UTF-8 presentation, not original QR segments.

ITF uses ID 19 and `itfSubtype` for independent fixture truth. C and Java check all three physical subtypes, exact digits and agreeing/tested scanline counts. On the named IATA `00123` fixture they exercise nondefault `[5,5]`, maximum 4 and 0, and restoration to no limit. The C ABI16 checks cover the ten-word selection, inverted bounds with ITF disabled, rejection of old IDs 8, 9 and 13, and geometry-only ITF localization with maximum 0.
Han Xin uses ID 20 and carries exact `payloadHex`, optional strict text, and `han_xin_info` with version, level, mask, GS1 and ordered ECI byte offsets.

Public `barry_testdata` generation and public numerical vectors provide independent input truth. The writer is authenticated zint-bindings 1.2.2 (Apache-2.0) with bundled libzint 2.15.0 (BSD-3-Clause), installed by the [public dev-extra wheel setup](../../../docs/native-build.md#setup-and-complete-build). The ITF baseline is count 60, seed 0 and indices 0/40/50. This app does not build Barry, install a writer, derive truth from decoded output or read private data.

To prepare controls before inference, follow the runnable generator instructions in [`../ios/README.md`](../ios/README.md), which also documents the manifest schema.

## Offline build and real runtime evidence

From this directory:

```sh
sh build-smoke.sh --aar /absolute/barry-X.Y.Z.aar \
  --controls /absolute/generated-controls \
  --gradle /absolute/gradle-tools/gradle-8.9/bin/gradle
```

The script validates referenced inputs before staging single-body controls and the two AAR libraries as negative-test assets. It refuses an existing staging destination, requires all twelve current family IDs and the named DotCode, ITF, QR, PDF417 and DataBar controls, and runs `:app:assembleDebug` offline. Absent/malformed Prefab metadata is a real compile/link failure. Both debug and release enable R8 with `app/consumer-rules.pro`; the minified debug smoke remains debuggable for `run-as` evidence retrieval and uses only a development certificate.

AGP disables optimization and obfuscation in a debuggable variant, even with
`minifyEnabled=true`; that debug APK exercises R8 shrinking and supports `run-as`
result retrieval. Also build `:app:assembleRelease --offline` with the same AAR,
controls and Gradle properties to inspect full R8 processing/keep rules. The
release APK is unsigned unless you explicitly configure signing; it is separate
from the debuggable runtime driver and is not a production signing claim.

APK verification is executed by the build driver, and can also be invoked explicitly:

```sh
"$ANDROID_HOME/build-tools/35.0.0/zipalign" -v -c -P 16 4 app/build/outputs/apk/debug/app-debug.apk
python3 run-smoke.py --adb "$ANDROID_HOME/platform-tools/adb" --serial DEVICE_SERIAL \
  --apk app/build/outputs/apk/debug/app-debug.apk --output /absolute/fresh/android-results
```

Run separately on arm64 and x86_64 devices/emulators; use a16KiB runtime where available. Alignment validation alone is not runtime proof. The driver first runs tampered-hash and wrong-ABI library rejection, then valid loading in **three fresh processes** because rejected library loading permanently poisons that classloader. Both negatives call `NativeLibrary.loadPackaged` on a canonical sealed private `libbarry.so` and require size/SHA rejection. The valid process calls it on `ApplicationInfo.nativeLibraryDir/libbarry.so` before loading the Prefab-linked probe; there is no search/download fallback.

Actual scan payload/type/multiplicity, localization counts, native stop/timing/participant facts, Java timing and passing named subtype checks are written as JSON. Binary-to-short reuse uses the same owners, retained Java snapshots are checked after reuse and close, and C records are copied into independent JSON before native scratch reuse. Owners close in finally/try-with-resources. There are no success fixtures: missing output, exceptions, missing formats, empty baseline localization or wrong bytes fail the driver. Evidence is saved as `hash.json`, `abi.json`, `valid.json`. Inspect manually with `adb -s DEVICE_SERIAL shell run-as org.barry.smoke cat files/result.json` or `adb logcat -s BarrySmoke AndroidRuntime`.

An exact finished barcode or valid finished localization region remains usable
when search ends with a work limit. The C result preserves its actual
`complete`/`stop` flags instead of requiring exhaustive configured search or
relabeling a partial as complete. Exact payload/type/multiplicity and retained
independent snapshots are still required; this introduces no quality or timing floor.
Numeric JSON uses locale-independent, allocation-free formatting without changing
the Java caller's process or thread locale.

The C++ owner allocates its fixed record/region buffers once, before inference, and borrows the same direct image buffer as the Java calls. Native transport neither makes a second frame copy nor reallocates scratch for each operation; only returned JSON/Java records own result copies.

No runtime/build acceptance is claimed merely by shipping this example. The parent release gates must exercise real products, both Android ABIs, R8 and the available16KiB runtime configurations.
