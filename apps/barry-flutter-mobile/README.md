# Barry Barcode Scanner for Flutter

Barry's app code is [MIT-licensed](../../LICENSE). Bundled dependencies and the
[Barry logo](../barry-flutter-common/NOTICE-BarryLogo) retain their own terms.

[Barry on GitHub](https://github.com/S1artie/barry)

An offline rear-camera scanner for Android and iOS. All recognition runs
locally through the assembled Barry Dart package.

## Build and run locally

Use Flutter **3.50.0 or later**. From the public project root, prepare `dist/flutter`
with `python tools/build.py --target flutter` on a supported producer, or obtain
an intact copy of that assembled package. For example:

```sh
python tools/flutter_apps.py --platform android-apk --flutter /path/to/flutter/bin/flutter
python tools/flutter_apps.py --platform ios-simulator --flutter /path/to/flutter/bin/flutter
```

The opt-in tool consumes the package and resolves locked dependencies offline.
Use `--package DIR` for an intact package elsewhere, or set `BARRY_FLUTTER`
instead of passing `--flutter`. It prints the fresh product path. The debug APK
is for local installation; `android-aab` and `ios-device` produce unsigned
release outputs. The app has its own application ID and does not replace the
native Barry scanner. Installation on a physical iOS device needs your own
authorized signing setup.

Android needs SDK platform and build tools 36, CMake 3.22.1, the runner's NDK and Gradle,
and an arm64-v8a device or emulator running API 24+. App bundles also need the
Android SDK Command-line Tools (`apkanalyzer`). iOS requires Xcode on
macOS, iOS 15+, and arm64 for both simulator and device builds. Check
`flutter doctor -v`, install the selected platform toolchain/SDKs explicitly,
and provision Flutter artifacts with `flutter precache --android` or
`flutter precache --ios`. For a cold pub or platform dependency cache, run
`flutter pub get --enforce-lockfile` and the corresponding `flutter build`
once in an environment where dependency downloads are permitted. This step
provisions dependency caches, not store signing or a Barry producer.

With the package at `dist/flutter`, direct IDE/terminal development can use
the app folder itself. For example, for an Android device:

```sh
cd apps/barry-flutter-mobile
flutter pub get --offline --enforce-lockfile
cd ../..
python tools/flutter_app_notices.py --app-dir apps/barry-flutter-mobile --package dist/flutter --platform android-apk
cd apps/barry-flutter-mobile
flutter devices
flutter run --no-pub -d DEVICE_ID
```

On iOS use `ios-simulator` or `ios-device` for the notice preparation and
choose the matching device ID. The opt-in build also collects notices from the
resolved APK/AAB runtime dependencies. **Settings → About Barry → Licenses and
notices** opens the staged components and Flutter's unmodified SDK aggregate.
Select a component to read or copy the complete notice. Packing notices is not
redistribution clearance.

## Walk through a scan

1. Allow camera access if asked. Point the live preview at a known printed
   EAN-13 barcode, such as `4006381333931`. Tap an unobscured part of the live
   preview to request focus where supported. Tap the torch only if needed.
2. A positive scan briefly shows its own analyzed image and orange outlines,
   not a polygon drawn over a different live texture. A banner groups new
   detections; scanning continues during the hold.
3. Open **History** and choose the entry. Multiple bodies with the same
   identity in one frame produce one count. On a wider window the list and
   details are side by side. Look at the exact scanner bytes where available,
   localization stop reason, and execution details. **Copy Text** copies the
   original string and is disabled if text is unavailable; an empty string
   remains copyable. **Copy Hex** identifies either scanner bytes or the UTF-8
   representation of available text. Nothing interprets a payload as an action.
4. In **Settings → Recognition**, the **Camera deadline** slider runs from
   50 to 1000 ms in 50 ms steps (default 200 ms). The region cap and participant
   count are separate. **Feedback** controls haptics, and **Formats** selects
   families and subtypes. GS1 DataBar's **Read linked component** checkbox is
   checked by default; turn it off to read the primary alone. Tap **Done** to
   apply and save settings. Deselecting every family pauses scanning but leaves
   the camera and navigation available. **Reset defaults** does not erase
   history; **Clear history** asks for confirmation.

**Camera access denied?** History and Settings still work. Enable camera
access in the OS app settings, return to the scanner, and tap **Retry camera**
if it did not reopen. The app does not automatically repeat an Android
permission prompt after a denial. A simulator or emulator may not expose a
rear camera; use a supported device or a configured virtual camera. If the
preview is visible but scanning is paused, check that a format is enabled.
Camera errors and Barry recognition errors are shown separately.

## Follow the code

[`scanner_app.dart`](lib/scanner_app.dart) keeps `MobileSession` above the
routes and reports route visibility and app lifecycle. Leaving the scanner or
backgrounding first invalidates pending display work, then stops the stream,
releases the camera and turns off the torch. Settings persist locally;
camera images are not saved, and history lives only in the current app session.

[`mobile_camera.dart`](lib/mobile_camera.dart) requests standard CameraX
YUV420 on Android (the whole pitched Y plane) or AVFoundation BGRA on iOS
(converted to Gray8). Only admitted callbacks copy pixels, preserving view
offsets and actual row/pixel stride. Focus maps the visible aspect-fill crop
into normalized preview coordinates and restores auto focus five seconds
after the latest tap. It does not crop recognition input. The camera plugin
does not expose an advance flash check or virtual-lens switching. A reported
no-flash failure hides the torch button; focus or torch failures do not stop
recognition. CameraX currently forwards only its first asynchronous camera
error through `CameraController`; later unreported failures cannot be inferred.

[`mobile_session.dart`](lib/mobile_session.dart) shows the full public API
lifecycle: `await BarryScanner.open(...)`, use a checked `GrayFrame` and
`scanGray(..., options: ScanOptions(...))`, then `await close()` when the
owner is replaced or released. It drops excess frames before conversion,
generation-checks late results, and uses the same pixels, rotation, and
geometry for each short hold. A partial result still contributes its returned
barcodes and records the actual stop reason.

On a supported host with the assembled package and cached dependencies run
`flutter analyze --no-pub` and `flutter test --no-pub` in the app. The tests
include independently encoded in-memory EAN-13 and binary DotCode controls
through the actual Barry owner, camera admission and late-release regressions,
feedback timing, persisted formats, and phone/tablet history interactions. These do
not establish physical camera capture, optical focus, or device signing.
