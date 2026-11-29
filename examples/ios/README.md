<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->
# iOS image example

Barry's example code is [MIT-licensed](../../LICENSE). The XCFramework carries
Barry's grant and separate notices for bundled components.

[Barry on GitHub](https://github.com/S1artie/barry)

A standalone UIKit image picker, not a smoke/protocol harness or camera app. Choose
**Choose Image**, select a PNG/JPEG in Files, then **Scan**. The preview is the
original-resolution, EXIF-oriented grayscale frame actually scanned. The selectable,
scrollable JSON details include every returned record, escaped counted text (including
NUL), text availability, exact unsigned Data Matrix/PDF/Aztec/MaxiCode payload
bytes, all geometry, typed metadata and execution counters. QR text is not
claimed to be raw QR bytes. Non-applicable metadata/text is `null`; available
empty text is `""`. MaxiCode carrier fields preserve their encoded strings.
Unavailable MaxiCode text is shown as hex; mode 6 is data, never executed.
For GS1 DataBar, `data_bar_info` includes the primary layout and byte length, linkage,
the optional supplementary byte offset, and separate exact bytes for each extra packet.
`display_text` shows `<GS>` while `text` retains the counted separator in JSON.
For DotCode, `dotcode_info` includes exact unsigned bytes, matrix dimensions and mask,
corrections, GS1 and reader-programming flags, optional macro format, ordered byte-offset
ECI changes and optional one-based append index/count. Byte-only content keeps `text`
null and shows exact hex; programming data is never executed.
For EAN/UPC, `ean_upc_info` names the exact subtype and shows the supplement as
a digit string when present. Counted `text` contains the primary immediately
followed by the supplement, preserving leading zeroes.
For ITF, `itf_info` names the exact physical subtype and `text` preserves all
digits, including leading zeroes.
Han Xin Code (`HAN_XIN`) exposes exact bytes, strict text availability, physical
version/level/mask, correction count, GS1 framing and ordered ECI evidence in
`han_xin_info`. Byte-only results have a hex presentation; results are inert.
Metadata integer sentinels are preserved: `-1` means absent for ECI, append index/ID,
application indicator, QR level/mask, PDF correction level and Macro segment index;
QR version/append count and DM macro/append count `0` mean absent. QR reports the
observed Model 1, Model 2 or Micro QR subtype separately from its decoded text.
Micro sizes are M1–M4; M1 has detection only. PDF variant is 1=full, 2=Compact,
3=Micro; full and Compact share the Standard subtype. The C header documents all fields.

There is one ordinary Unlimited/default32/automatic-participant full scan per
button press. The scrollable format controls default to all thirteen families and all
subtypes. Turning a family off disables its nested controls without losing their
choices. Standard PDF417 admits both Full and Compact; MicroPDF417 is a subtype,
not a separate family. DataBar reports observed layout, which can remain ambiguous
even when only one compatible print shape is enabled. **Read linked component**
is on by default; turn it off to scan only the DataBar primary. EAN/UPC defaults
to **Ignore** for supplements. ITF starts with blank digit bounds. Leave the
maximum blank for no limit; a maximum of zero excludes all ITF data. Invalid
bounds disable Scan. Changing any format setting clears the previous result
and invalidates pending scan results.
`complete`/`stop_reason` truthfully describe configured-pass completion
or partial results, including zero records; completion does not promise exhaustive
coverage. A replacement selection immediately invalidates old work. Decode/native
errors clear the old result and appear in the status area; the main UI remains
responsive. No upload, camera permission, fixture, raw dimensions or expected payload
is required. Security-scoped file access is confined to frame-zero decoding.

## Explicit prerequisites

- macOS with full Xcode selected (`xcode-select` or `DEVELOPER_DIR`), the matching iOS
  SDK and an already installed simulator/device runtime; Python 3.12+.
- An explicitly built current ABI16/options6 native iOS release with its original
  `native-manifest.json`, `ios/build.json`, slices, notices and
  `ios/Barry.xcframework/link-settings.json`. The smallest product target is `ios`,
  not `all`; see [native provisioning/build instructions](../../docs/native-build.md).
  Provision the authorized pinned tool/dependency inputs separately, then run from
  the public repository root:

  ```sh
  .venv/bin/python tools/build.py --target ios
  ```

The example wrapper authenticates the supplied native receipt, exact bytes, current
source identity and compiler-recorded ordered static linkage read-only. It fails on
missing/stale/incompatible inputs; it never builds/downloads Barry or resolves package
dependencies. Keep the release directory intact; a detached XCFramework is insufficient.
The app has no third-party Swift dependency. It links that explicit **static**
XCFramework as **Do Not Embed** (there is no Embed Frameworks build phase).
Xcode's declared XCFramework link phase stages the selected slice's C module;
the wrapper does not add a second Swift module search path to the original headers.

## Offline simulator build, install and launch

All commands below run from the public repository root. Discover actual installed
simulator IDs (do not use the example variable name as an ID):

```sh
xcrun simctl list devices available
export IOS_SIMULATOR_UDID='paste-an-available-simulator-UUID-here'
export PYTHON="$PWD/.venv/bin/python"
examples/ios/build-example.sh \
  --xcframework "$PWD/dist/native/ios/Barry.xcframework" \
  --sdk iphonesimulator \
  --destination "platform=iOS Simulator,id=$IOS_SIMULATOR_UDID" \
  --output "$PWD/build/example-ios"
```

`--output` must be a fresh absolute directory. The wrapper writes only there:
`BarryNative.xcconfig`, `xcodebuild.log`, `DerivedData/`, and, on success,
`example-build.json`. It invokes `xcodebuild` only for the shared `BarryExample`
scheme, with `CODE_SIGNING_ALLOWED=NO`. The local xcconfig binds the supplied
XCFramework and preserves each architecture's exact recorded linker tokens, including
repetitions. It reads the selected SDK's
`SDKSettings.json` → `SupportedTargets` → selected SDK → `MinimumDeploymentTarget`
and resolves each app architecture's target to the maximum of that SDK minimum,
the source's iOS 13 minimum and the selected native slice's minimum.
`example-build.json` records `sdk_minimum_deployment_target` and the resolved
`app_deployment_targets` by architecture. Missing deployment metadata, Xcode, SDK
or destination inputs fail without native rebuilding.

```sh
# Boot only if the selected simulator is not already booted.
xcrun simctl boot "$IOS_SIMULATOR_UDID"
xcrun simctl bootstatus "$IOS_SIMULATOR_UDID" -b
open -a Simulator
xcrun simctl install "$IOS_SIMULATOR_UDID" \
  "$PWD/build/example-ios/DerivedData/Build/Products/Debug-iphonesimulator/BarryExample.app"
xcrun simctl launch "$IOS_SIMULATOR_UDID" de.firehead.barry.example
```

Make a local PNG/JPEG available through the simulator's Files app (for example via
Finder drag/drop to Safari, then Share → Save to Files). Open the app, pick that file,
and explicitly press Scan. Build/link success alone is **not** picker/UI/native runtime
execution evidence.

## Platform limits and device signing

The source/API minimum remains iOS 13; the selected Barry arm64 simulator slice
requires iOS 14. Device arm64 and x86_64 simulator native slices remain iOS 13.
The wrapper raises only this app build's deployment target when the selected SDK
requires a newer minimum; compatible older SDKs retain the original floors.
It does not change the native libraries or their supported minimum versions.
The app uses the iOS 13 scene lifecycle, with `SceneDelegate` retaining its window,
including on SDKs that require scene adoption at launch.
Images are limited to 1…65535 pixels per dimension
and 100,000,000 pixels total. Frame 0 only is decoded via ImageIO/CoreGraphics,
composited on white and converted using rounded integer luminance before all eight
EXIF orientation mappings. Geometry belongs to this normalized frame. Platform codec
and color-management behavior need not be byte-identical to other language examples.
A serial worker encloses scanner creation, the single synchronous call and draining
free within the **same block/thread**; no native handle crosses queue blocks.

For unsigned device compilation, choose an explicit destination reported by
`xcrun xctrace list devices` (or `xcodebuild -showdestinations -project
examples/ios/BarryExample.xcodeproj -scheme BarryExample`) and pass `--sdk iphoneos`
with a different fresh output directory. The resulting unsigned app cannot be
installed on a normal physical device. Signing/provisioning is explicit and outside
the wrapper: use your authorized team/profile and a trusted device, open the project
in Xcode, select the generated `BarryNative.xcconfig` as the target's configuration,
then select your team and device and Run. Do not embed the static XCFramework or
replace its linkage with guessed system libraries. This does not grant SDK,
redistribution, publication or device-execution authorization.

The independent protocol and three-slice Swift link/runtime checks remain under
[`tools/consumers/ios`](../../tools/consumers/ios/); they are not this teaching app.
