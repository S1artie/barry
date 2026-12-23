<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->
# Scan a barcode with an iPhone or iPad

On a simulator this Swift/UIKit example scans the bundled Code 39 fixture
with unlimited time. On a device it shows the entire analyzed rear-camera
frame above its results, including the completion status, partial stop reason
and all committed reads. The **250 ms** live budget includes pending time;
an empty partial scan is inconclusive. Tap **Pause** to inspect a snapshot
or **Resume** to start a new session. Live rotation retires the old capture.
Leaving the active app clears the display and stops capture. No frames are
saved or sent anywhere.

## What you need

- A Mac with full Xcode selected and an authorized iOS SDK; Python 3.12+ for
  the build wrapper.
- Either the delivered `Barry.xcframework` with its native build receipts,
  link settings and notices (keep `dist/native/` together), or a verified
  iOS consumer SDK as described below. An Android `.aar` is not an iOS input.
- An already trusted iPhone or iPad and authorized Apple team and signing
  profile for running on-device. They are not needed for an unsigned link.

If you do not have the iOS delivery, follow the
[native build prerequisites](../../docs/native-build.md#build-prerequisites),
provision the iOS tools separately, then build only the iOS product from the
standalone Barry repository root:

```sh
.venv/bin/python tools/provision_native.py --scope ios
.venv/bin/python tools/build.py --target ios
```

## Use a detached iOS SDK instead

Follow `examples/README.md` in the extracted SDK to open a working copy
of `examples/ios/BarryExample.xcodeproj` directly in Xcode. Select an
installed simulator and **Run**; expect `Code 39: BARRY`. The SDK includes
local SwiftPM, Swift and Objective-C user-image examples and an offline
link script; no Python is required. Verify the archive before running code.

For the optional pinned wrapper, set `PIN` to the SHA-256 of `MANIFEST.json`
from a separate trusted copy or directly from the authenticated archive,
not the working extraction. From the unchanged extracted SDK root:

```sh
OUT="$(mktemp -d)/camera"
sh examples/ios/build-example.sh --consumer-sdk "$PWD" --manifest-sha256 "$PIN" \
  --sdk iphoneos --destination 'generic/platform=iOS' --output "$OUT"
```

Open `OUT/Camera/BarryExample.xcodeproj` and continue with step 2 below.
Use `--verify-only` in place of `--sdk`, `--destination` and `--output` to
check inputs without building. The detached mode checks the pinned SDK
inventory, not producer provenance. It cannot replace `--xcframework` for
a full native release. A standalone framework gzip alone is neither input;
see its own embedded guide for manual app integration.

## Compile and run on your device

1. From the standalone repository root, build the sample and generate its
   local link configuration. Choose a new absolute `OUT` for each build.

   ```sh
   OUT="$PWD/build/example-ios-device"
   PYTHON="$PWD/.venv/bin/python" examples/ios/build-example.sh \
     --xcframework "$PWD/dist/native/ios/Barry.xcframework" \
     --sdk iphoneos --destination 'generic/platform=iOS' --output "$OUT"
   ```

   The wrapper authenticates the prebuilt Barry product and compiles and
   links an unsigned app. It does not rebuild or download Barry, sign the app
   or install it. See `xcodebuild.log` and `example-build.json` in `OUT`.
2. Open the **generated** `OUT/Camera/BarryExample.xcodeproj` in Xcode.
   This copy already references the selected framework, generated
   `BarryNative.xcconfig` and bundled simulator fixture. Under
   **Signing & Capabilities**, select your authorized team and signing profile
   for `de.firehead.barry.example`. Choose your trusted device as the run
   destination and click **Run**.
3. If camera access is off, enable it for Barry Example in Settings and
   return to the app. Point the preview at a barcode.

An installed simulator can compile and launch the sample using
`--sdk iphonesimulator --destination 'platform=iOS Simulator,id=<UDID>'`
with a separate output directory. Run the generated project in Xcode to
exercise the fixture scan. A simulator does not exercise physical capture.

## Use the same input path in your app

Add the static framework as **Do Not Embed**, use the matching ordered link
settings and `import Barry`. [NativeScan.swift](NativeScan.swift) shows how to
borrow raw NV12 luma on one scanner thread and [copy results](Images.h)
before reusing storage. Display geometry only on the captured orientation,
not a later frame. See the [C header](../../bindings/c/barry.h) for input and result
contracts. The [iOS regression consumer](../../tools/consumers/ios/README.md)
is separate from this [MIT-licensed](../../LICENSE) example.
