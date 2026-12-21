<!-- MIT License - see LICENSE file in the project root for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->
# Scan a barcode with an iPhone or iPad

Run this Swift/UIKit example on a device with a rear camera. Allow camera
access, then point the camera at a barcode. The label shows the last nonempty
text Barry decoded, even after the barcode leaves the frame. Leaving the
active app clears the label and stops capture. No frames are saved or sent
anywhere.

## What you need

- A Mac with full Xcode selected and an authorized iOS SDK; Python 3.12+ for
  the build wrapper.
- The delivered `Barry.xcframework` with its native build receipts, link
  settings and notices. Keep `dist/native/` together. An Android `.aar` is
  not an iOS input.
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
2. Open `BarryExample.xcodeproj` in Xcode. Add the generated
   `OUT/BarryNative.xcconfig` as a reference and select it as the base
   configuration for the `BarryExample` target's Debug configuration. Under
   **Signing & Capabilities**, select your authorized team and signing profile
   for `de.firehead.barry.example`. Choose your trusted device as the run
   destination and click **Run**.
3. If camera access is off, enable it for Barry Example in Settings and
   return to the app. Point the preview at a barcode with text.

An installed simulator can compile and launch the sample using
`--sdk iphonesimulator --destination 'platform=iOS Simulator,id=<UDID>'`
with a separate output directory. A camera-less simulator shows **No rear
camera available.** It does not exercise live capture.

## Use the same input path in your app

Add the static framework as **Do Not Embed**, use the matching ordered link
settings and `import Barry`. [NativeScan.swift](NativeScan.swift) shows how to
borrow raw NV12 luma on one scanner thread and copy only the counted UTF-8
string. See the [C header](../../bindings/c/barry.h) for input and result
contracts. The [iOS regression consumer](../../tools/consumers/ios/README.md)
is separate from this [MIT-licensed](../../LICENSE) example.
