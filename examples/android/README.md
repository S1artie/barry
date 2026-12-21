# Scan a barcode on Android

This Java example opens a PNG or JPEG with Android's document picker and scans
it on the device. It uses a local Barry AAR and needs no camera or Internet
permission. For live scanning, use the separate [CameraX example](camerax/README.md).

## What you need

- An Android 7.0 (API 24) or newer device or emulator running `arm64-v8a` or
  `x86_64`.
- JDK 17, [Gradle 8.9](https://services.gradle.org/distributions/) and the
  Android SDK with platform 35, build-tools 35.0.0 and `adb` on macOS or Linux.
  The sample pins Android Gradle Plugin 8.7.3. If you download Gradle, verify
  the archive against the official SHA-256 before extracting it.
- The matching `barry-<version>.aar` from a Barry delivery. Use the version in
  its `dist/publication.json`. The sample takes an absolute path to the AAR;
  it doesn't download Barry or need a second JAR, CameraX, Prefab or an NDK.

Already have the AAR? Skip to [prepare the example](#prepare-the-example).
Otherwise, follow the [native build prerequisites](../../docs/native-build.md#build-prerequisites)
(including the producer-side Android NDK setup). From the standalone Barry
repository root, provision and build only the Android product:

```sh
.venv/bin/python tools/provision_native.py --scope android
.venv/bin/python tools/build.py --target android
```

This produces `dist/android/barry-<version>.aar`. Building Barry does not
compile the picker.

## Prepare the example

From the standalone Barry repository root, set these paths to your own tools
and AAR:

```sh
export JAVA_HOME=/absolute/jdk17
export ANDROID_HOME=/absolute/android-sdk
export GRADLE_USER_HOME="$PWD/.tools/gradle-example"
GRADLE=/absolute/gradle-8.9/bin/gradle
BARRY_AAR=/absolute/path/to/barry-X.Y.Z.aar
ADB="$ANDROID_HOME/platform-tools/adb"
```

If the SDK packages or Gradle dependencies aren't already installed, prepare
them explicitly while online. Review the SDK terms and accept only agreements
you're authorized to accept. Keep the same SDK and Gradle cache for the offline
build.

```sh
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_HOME" \
  'platforms;android-35' 'build-tools;35.0.0' 'platform-tools'
"$GRADLE" --no-daemon -p examples/android \
  "-PbarryAar=$BARRY_AAR" :app:prepareExampleDependencies
```

The Gradle preparation task caches the required dependencies without compiling
Barry or the application.

## Build, install and launch

1. Build the debug APK offline:

   ```sh
   "$GRADLE" --offline --no-daemon -p examples/android \
     "-PbarryAar=$BARRY_AAR" :app:assembleDebug
   ```
2. Start a compatible emulator or connect a device with USB debugging enabled.
   Run `"$ADB" devices -l` and copy its serial. Install and launch the app:

   ```sh
   SERIAL='paste-the-device-serial-here'
   "$ADB" -s "$SERIAL" install -r examples/android/app/build/outputs/apk/debug/app-debug.apk
   "$ADB" -s "$SERIAL" shell am start -n de.firehead.barry.example/.MainActivity
   ```
3. If you need a sample image on the device, copy a PNG or JPEG to Downloads:

   ```sh
   "$ADB" -s "$SERIAL" push /absolute/path/to/barcode.png /sdcard/Download/barcode.png
   ```

   In Barry, tap **Choose image**, select the file, then tap **Scan**. Choosing
   an image doesn't start a scan. The app doesn't upload images; a document
   provider may fetch a cloud file you select.

This APK uses a local debug signature, not a distribution identity.

## Read the results

Barry scans the full-size image after applying EXIF orientation and converting
it to grayscale over white. The smaller preview shows the same image, but
result coordinates use the full-size scanned pixels. If a large image doesn't
fit in device memory, try a smaller one.

The picker searches all formats by default. Choose a family to narrow the
search, or use the subtype controls for finer selection. See the
[format reference](../../docs/barcode-formats.md) for what the controls and
observed variants mean. Changing the image or options clears the old result;
a scan that finishes afterward won't overwrite it.

The selectable report includes decoded text or exact bytes where available,
geometry, and the stop reason. An available empty string is distinct from
unavailable text. Keep reads from a partial response. An empty report never
proves there's no barcode.

## Use Barry in your own Android app

Follow the [Android AAR integration guide](../../docs/java-library.md#android-still-image-application)
for Gradle settings and a first Java call. Keep `libbarry.so` extracted and
unmodified so `NativeLibrary.loadPackaged` can authenticate it. If loading fails,
fix the packaged AAR and restart the app rather than trying another library.

In the sample, [ImageInput.java](app/src/main/java/de/firehead/barry/example/ImageInput.java)
prepares pixels, [MainActivity.java](app/src/main/java/de/firehead/barry/example/MainActivity.java)
reuses one scanner on a background worker, and
[ResultPresentation.java](app/src/main/java/de/firehead/barry/example/ResultPresentation.java)
formats the reads. The worker drains active work before closing the scanner;
the UI thread never has to wait for it.

To check the report formatting on the JVM without a device or a native scan,
run the sample's presenter tests after provisioning:

```sh
"$GRADLE" --offline -p examples/android "-PbarryAar=$BARRY_AAR" :app:testDebugUnitTest
```

The sample is [MIT-licensed](../../LICENSE). Keep the AAR's bundled notices.
The [Android regression consumer](../../tools/consumers/android/README.md) is
separate from this example.
