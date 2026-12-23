# Scan live barcodes with CameraX

This Android example scans a live camera stream with Barry. It draws barcode
outlines on the grayscale frame it actually scanned, not on a newer camera
preview. Frames stay on the device; the app neither uploads nor saves them.
For PNG or JPEG files, use the [still-image picker](../README.md).

## What you need

- An Android 7.0 (API 24) or newer device or emulator running `arm64-v8a` or
  `x86_64`. To try live scanning, use a device or emulator with an available
  camera. The [controlled test](#controlled-device-test-no-physical-camera)
  doesn't need one.
- JDK 17, [Gradle 9.6.0](https://services.gradle.org/distributions/), Android SDK
  platform 36, build-tools 36.0.0, and `adb` on macOS or Linux. This sample pins
  Android Gradle Plugin 9.5.1 and CameraX 1.6.2. Its tool versions differ from
  the still-image picker.
- The matching `barry-<version>.aar`. Use the version in the delivery's
  `dist/publication.json`. If you don't have an AAR, follow the
  [Android product build steps](../README.md#what-you-need) first. The sample
  uses that one AAR, not another Barry JAR, Prefab, or a local native rebuild.

## Prepare the example

From the standalone Barry repository root, set the paths to your tools and
AAR. `APP` can also point to a separate copy of this example.

```sh
export JAVA_HOME=/absolute/jdk17
export ANDROID_HOME=/absolute/android-sdk
export GRADLE_USER_HOME="$PWD/.tools/gradle-example-camerax"
GRADLE=/absolute/gradle-9.6.0/bin/gradle
APP="$PWD/examples/android/camerax"
BARRY_AAR=/absolute/path/to/barry-X.Y.Z.aar
ADB="$ANDROID_HOME/platform-tools/adb"
```

If the SDK packages or Gradle dependencies aren't already installed, prepare
those explicitly while online. Accept only SDK terms you're authorized to
accept. The Gradle task caches the app and instrumentation dependencies
without compiling either. Use the same SDK and Gradle cache for the offline
build.

```sh
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_HOME" \
  'platforms;android-36' 'build-tools;36.0.0' 'platform-tools'
"$GRADLE" --no-daemon -p "$APP" \
  "-PbarryAar=$BARRY_AAR" :app:prepareExampleDependencies
```

## Build, install and launch

1. Build the debug APK offline:

   ```sh
   "$GRADLE" --offline --no-daemon -p "$APP" \
     "-PbarryAar=$BARRY_AAR" :app:assembleDebug
   ```
2. Start a compatible emulator or connect a device with USB debugging enabled.
   Run `"$ADB" devices -l` and copy its serial. Install and launch the app:

   ```sh
   SERIAL='paste-the-device-serial-here'
   "$ADB" -s "$SERIAL" install -r "$APP/app/build/outputs/apk/debug/app-debug.apk"
   "$ADB" -s "$SERIAL" shell am start -n de.firehead.barry.camerax/.CameraActivity
   ```
3. In **Barry CameraX**, tap **Start**, grant camera permission, and point the
   selected lens at a barcode. Use **Lens: back** or **Lens: front** to change
   lenses. If a lens is unavailable, choose another; the app doesn't switch
   automatically. If you deny permission, retry or enable it in Android settings.
4. Tap **Stop** to end capture. Leaving the app also stops capture. Tap
   **Start** when you return to resume.

All families are enabled by default. Changing **Code 39 only** stops capture;
tap **Start** to use the new selection. The scrollable status shows the frame
timestamp, completion, stop reason, reads and exact payload bytes where available.
Quoted empty text is distinct from unavailable text. A partial scan can still
contain useful reads. An empty result doesn't prove there's no barcode in the frame.

## Follow one frame

1. **Keep the preview current.** [CameraActivity](app/src/main/java/de/firehead/barry/camerax/CameraActivity.java)
   binds preview and analysis to the same viewport and opens one `ScannerAndroid`
   on a background worker per capture session. CameraX keeps only the latest
   pending analysis frame; that's suitable for preview, not lossless batch work.
2. **Borrow the camera frame, then release it.** [CameraRun](app/src/main/java/de/firehead/barry/camerax/CameraRun.java)
   scans the full raw Y plane once per admitted frame, with a 250 ms cooperative
   budget. It copies the analyzed grayscale frame for display outside that
   budget. The analyzer closes every delivered `ImageProxy` in `finally`;
   Barry's adapter doesn't close, crop, rotate or mirror it.
3. **Draw on the analyzed frame.** [AnalyzedView](app/src/main/java/de/firehead/barry/camerax/AnalyzedView.java)
   uses the same transform for the grayscale still and the returned corners:
   `buffer → view = sensor → view × inverse(sensor → buffer)`. This already
   accounts for crop, rotation and front-camera mirroring. If the transform is
   missing or singular, show the still without outlines, not guessed geometry.
4. **Discard stale frames and drain on stop.** A new frame replaces a pending
   display update. Changing the lens or viewport invalidates work tied to the
   previous preview. Stop invalidates delivery, unbinds the camera and queues
   scanner close behind any active scan without blocking the UI.

For your own app, see the [Java Android adapter guide](../../../docs/java-library.md#android-compile-apis-and-raw-frame-adapter)
for buffer handling and the [performance guide](../../../docs/performance.md)
for resolution and latency tuning. Keep `libbarry.so` extracted and unmodified:
`NativeLibrary.loadPackaged` authenticates it before scanning. Fix a mismatched
AAR instead of stripping, repacking or substituting the library.

## Controlled device test (no physical camera)

On an unlocked device or emulator of a supported ABI, use the same local AAR,
SDK and offline Gradle cache. Select a single test device:

```sh
export ANDROID_SERIAL="$SERIAL"
"$GRADLE" --offline --no-daemon -p "$APP" "-PbarryAar=$BARRY_AAR" \
  :app:assembleDebug :app:connectedDebugAndroidTest
```

[CameraRecipeTest](app/src/androidTest/java/de/firehead/barry/camerax/CameraRecipeTest.java)
feeds a padded Y plane into the actual analyzer. It checks barcode output,
frame release, overlay alignment, stale deliveries and controlled permission
denial and retry. The public [barcode fixture](../../../src/java/src/test/resources/fixtures/ean_13-000000.gray.gz)
ships only in the instrumentation APK. For a detached copy, pass
`-PbarryTestFixture=/absolute/path/to/ean_13-000000.gray.gz` to the test command.
The test does not exercise a physical lens, change system permission, or
measure camera frame rate.

The sample is [MIT-licensed](../../../LICENSE). Keep Barry's and CameraX's
bundled notices.
