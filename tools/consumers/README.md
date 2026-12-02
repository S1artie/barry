<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->

# Functional regression consumers

Barry's regression consumer code is [MIT-licensed](../../LICENSE).
Built products retain separate notices for third-party components.

[Barry on GitHub](https://github.com/S1artie/barry)

For a first application, use the [independent examples](../../examples/README.md):
choose the delivered JAR/POM, AAR, Cargo path crate, platform wheel, or
complete browser package. They do not require a full product build.
The consumers below are regression tools, not applications to embed. They use
fixed operation and transport contracts to compare the same inputs across products.

- `rust/`: the `barry-consumer` workspace package, including independent PDF417
  self-test controls. The root Cargo lockfile is authoritative; root default
  members build the library only.
- `c/barry_consumer.c`: persistent raw-grayscale C ABI consumer, built with exact
  static and shared target products. The shared control takes
  `--library ABSOLUTE_PATH` before its normal flags; use the authenticated
  same-generation library under `dist/native/<platform>/`.
- `cpp/barry_smoke.cpp`: independent C ABI16 layout, ownership and selection
  checks. In addition to the EAN/UPC, DataBar CC-A, DotCode and IATA controls,
  pass `--qr-micro`, `--pdf417-compact`, or `--databar-omnidirectional` with
  `WIDTH HEIGHT STRIDE PATH` for `qr-micro-m1-12345.gray`,
  `pdf417-compact-barry-417.gray`, or `databar-omnidirectional-standalone.gray`,
  respectively, to exercise subtype selection in scan, localization and supplied decode.
  For counted Han Xin text, bytes, and ECI, pass `--han-xin-utf8` with `hanxin-utf8-eci.gray`.
- `java/`: Java8-compatible `barry-consumers-<version>.jar`, with main class
  `de.firehead.barry.tools.consumers.BarryConsumer`. Maven copies the installed
  `de.firehead.barry:barry-all` runtime of the same version to sibling `target/lib/`;
  the `java` product includes `dist/java/barry-consumers.jar` with the
  manifest-selected `lib/barry-all-<version>.jar` beside it.
- [`android/`](android/README.md): AAR/JNI, Prefab and negative-loading smoke app
  and explicit Gradle provisioning/build/runtime drivers.
- [`ios/`](ios/README.md): Swift C ABI smoke and exact-slice XCFramework
  compile/link/runtime driver.
- [`../browser_process_consumer.mjs`](../browser_process_consumer.mjs): raw11
  process driver over the delivered browser worker API. The worker/helper
  handshake is **13**, distinct from the process protocol; do not mix these
  peers, glue or Wasm across product trees.

From the public repository root, explicitly provision the required tool scopes,
then use `tools/build.py --target rust` or `--target java` to produce the desktop
harnesses together with their matching library products. `--target all` includes
these functional tools, but never compiles the teaching examples. See
[`../../docs/native-build.md`](../../docs/native-build.md) for prerequisites and
offline build commands; use the mobile READMEs for their separate smoke drivers.
No consumer implicitly builds Barry or downloads dependencies.
Rust and C/C++ binaries live under `dist/rust/<platform>/`, with `.exe` on
Windows. Select by the running process's platform, not the producer.

`tools/prepare_consumers.py` authenticates the complete selected publication
for Rust and binds its process key, executable and native sibling identities.
It does not compile or search PATH for a replacement consumer.
The current consumers require options6/raw11 and support thirteen families
(`0xfee70`; ID 13 is retired). After dimensions, stride and budget, requests
carry the family mask, retail subtype mask and supplement policy, the ITF
subtype mask and inclusive minimum/maximum, then the QR, PDF417 and DataBar
subtype masks and the DataBar linked-component word. The ITF maximum is `-1`
for unbounded; `0` is exact. In a tab-separated request, field 14 is the DataBar
linked-component word (`1` reads, the high-level default; `0` returns only the
primary). Field 15 is the region cap and field 16 is the absolute raw image path.
In supplied mode, field 15 is the proposal count and field 17 is the quad JSON
path. In Rust `--raw-stdin` mode, the first fifteen fields are followed by the
quad JSON and pixel lengths, then the two byte segments. Results contain
successful records, not an entry for each supplied proposal. Preserve all ten
selection words (even for disabled parents) and the completion/stop fields
separately from the records. Readiness and result echoes authenticate the
matched contract.
See [`../../docs/testing.md`](../../docs/testing.md) for preparation and
execution; a successful smoke or compile/link check is not quality qualification
or physical-device/UI execution evidence.

## Detached Flutter app

This is a Dart application check, not a raw11 protocol consumer. Use an explicitly
provisioned Flutter SDK (3.50.0 or later, bundled Dart `>=3.14.0 <4.0.0`) and platform app tools.
From the public root, set `FLUTTER=/absolute/flutter/bin/flutter`,
`WORK` to an existing temporary directory outside the workspace, and
`TOOLS="$PWD/tools/consumers/flutter"`.

On the same scanner, the packet-bearing CC-A fixture must report `ccA`,
`linkedUnread`, and `ccA` for default, off, and explicitly on. The off request
keeps the primary text but clears the secondary offset and the packet list.

```sh
.venv/bin/python "$TOOLS/verify_registry.py" --flutter "$FLUTTER" --work "$WORK/registry"
.venv/bin/python "$TOOLS/prepare.py" --flutter "$FLUTTER" --package "$WORK/registry/pub-set" \
  --app "$WORK/app" --platforms android,ios,macos,web \
  --android-ndk /absolute/installed/android-ndk
cd "$WORK/app"
```

Repeat with a separate app pointed at the staged `dist/flutter/`. The registry
check measures actual pub dry-run membership and archive sizes; it uploads
nothing. A validator warning blocks registry readiness but not local execution.
See the [licensing guide](../../docs/licensing.md) for redistribution limits.

| Target | App build | Execution |
| --- | --- | --- |
| Android arm64/API24+ | `flutter build apk --release --target-platform android-arm64` and `flutter build appbundle --release --target-platform android-arm64` | Install and launch the APK on an identified arm64 device or emulator. Capture `BARRY_FLUTTER_PASS` and `getconf PAGE_SIZE` separately from bundle inspection. |
| iOS arm64 device | `flutter build ios --release --no-codesign` for link evidence | Separately sign with an existing authorized profile and use `flutter run -d DEVICE --release` or `xcrun devicectl`. |
| iOS arm64 simulator | `flutter build ios --simulator --debug` | `run_mobile.py ios-simulator APP --device SIMULATOR` reads the launched process's Flutter unified log and mapped frameworks. |
| macOS universal | `flutter build macos --release` | Run `run_desktop.py APP/Contents/MacOS/barry_consumer --abi macos_arm64` (or `macos_x64` on Intel). Use `--rosetta` only for a translated x64 process. |
| Linux glibc | `flutter build linux --release` on each native architecture | `LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a python3 run_desktop.py BUNDLE/barry_consumer --abi linux_arm64` (or `linux_x64`). |
| Windows | `flutter build windows --release` on native x64 and ARM64 SDK hosts | `python3 run_desktop.py RELEASE/barry_consumer.exe --abi windows_arm64` (or `windows_x64`). |

Use `audit_bundle.py PLATFORM ABSOLUTE_BUNDLE` before executing (`--arch
arm64|x86_64` on Linux/Windows, `--signed` for Apple signatures). The optional
`flutter-consumers.yml` workflow runs the desktop matrix on self-hosted runners
labeled `barry-flutter-ready` with `BARRY_FLUTTER`, `BARRY_FLUTTER_PACKAGE`,
Python 3.12+/Pillow, software Mesa and Xvfb on Linux, and the matching Flutter SDK/host
tools. The runner must already have the trusted package; this workflow uploads
nothing.

For browsers, from the detached app:

```sh
"$FLUTTER" build web --release --base-href /lab/scanner/ --no-web-resources-cdn
mv build/web "$WORK/web-js"
"$FLUTTER" build web --release --base-href /lab/scanner/ --no-web-resources-cdn --wasm
mv build/web "$WORK/web-wasm"
```

From the public root use the [provisioned browser runtime](../../docs/browser-library.md#portable-browser-provisioning-and-authentication):

```sh
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.tools/playwright-browsers"
node "$TOOLS/web_smoke.mjs" "$WORK/web-js" js "$WORK/without-js-glue"
node "$TOOLS/web_smoke.mjs" "$WORK/web-wasm" wasm "$WORK/without-wasm-glue"
```

Each test uses a real browser at `/lab/scanner/`: confirm its Dart compiler, serial
Wasm MIME/worker, explicit threaded isolation, refusal without isolation, and one
genuine missing-module 404 in a disposable copy. Build, package and execution
statuses are separate; none is a quality or redistribution claim.
