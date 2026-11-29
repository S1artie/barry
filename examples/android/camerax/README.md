# A CameraX analyzer that owns the frame it shows

Barry's analyzer example is [MIT-licensed](../../../LICENSE). CameraX and other
dependencies retain their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

This is a standalone Java 8 Android app. Supply the selected Barry **AAR**, not a Barry JAR, native build, or a Prefab dependency. CameraX core, camera2, lifecycle and view are pinned to **1.6.2** by this app. Barry's optional CameraX compile API is 1.3.4; a [still-image picker](../README.md) does not need CameraX at all. The app requires Android API 24+ and `arm64-v8a` or `x86_64`.

Open the app and press **Start**. Only this action requests camera permission. Back and front lenses are explicit selections: an unavailable lens does not silently switch cameras. **Stop**, switching away from the app, or a failed camera stops admission. A denied request leaves the screen usable; retry explicitly or change permission in system settings. There is no image upload, persistent capture, or Internet permission in the app manifest.

## Build from the delivered AAR

From the public source root, with a provisioned JDK 17, Gradle 9.6.0 executable, Android SDK 36/build-tools 36.0.0 and AGP 9.5.1 dependencies:

```sh
export JAVA_HOME=/absolute/path/to/jdk17
export ANDROID_HOME=/absolute/path/to/Android/sdk
GRADLE96=/absolute/path/to/gradle-9.6.0/bin/gradle
APP="$PWD/examples/android/camerax"
AAR=/absolute/path/to/barry-X.Y.Z.aar  # Substitute the release from the delivery's publication.json.
"$GRADLE96" --offline --no-daemon -p "$APP" "-PbarryAar=$AAR" :app:assembleDebug
"$ANDROID_HOME/platform-tools/adb" -s "$SERIAL" install -r "$APP/app/build/outputs/apk/debug/app-debug.apk"
```

No repository checkout is needed to build the app itself: `APP` can point to a separate copy of this directory. If producing the AAR rather than consuming it, see the [native build guide](../../../docs/native-build.md). The application extracts JNI libraries (`useLegacyPackaging`) and preserves their bytes (`keepDebugSymbols`). Before opening the owner it calls `NativeLibrary.loadPackaged` with the canonical `nativeLibraryDir/libbarry.so`; do not repack, strip, load another library or substitute a JAR on failure. The AGP project has no Barry source-project dependency, dynamic versions or automatic SDK/toolchain download.

**Explicit first-time provisioning only:** on an authorized macOS/Linux host, prepare Gradle and the JDK first. If your Android SDK is not already prepared, review the SDK licenses and use its command-line tools explicitly. The separate Gradle task below resolves the plugin and caches app, instrumentation, host build and UTP runner artifacts from their configured repositories. It requires the same local AAR. Do not combine provisioning and assembly; ordinary invocations, including IDE sync, stay offline.

```sh
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_HOME" \
    'platform-tools' 'platforms;android-36' 'build-tools;36.0.0'
"$GRADLE96" --no-daemon -p "$APP" "-PbarryAar=$AAR" :app:prepareExampleDependencies
```

## Follow one frame

1. [`CameraActivity`](app/src/main/java/de/firehead/barry/camerax/CameraActivity.java) creates one worker lane. On Start, a generation opens its one `ScannerAndroid` on this lane. Only a still-current ready callback may bind a `Preview` and YUV `ImageAnalysis` together under the same `PreviewView` viewport and rotation. `STRATEGY_KEEP_ONLY_LATEST` is appropriate for preview, **not** lossless batch processing. A fresh preview for each binding avoids borrowing the previous lens's transform.
2. [`CameraRun.analyze`](app/src/main/java/de/firehead/barry/camerax/CameraRun.java) borrows the **full raw** Y plane and captures the proxy timestamp and the current transform identity. It calls `scanner.scan(image, options)` exactly once per admitted frame with cached options (250 ms cooperative recognition budget). It consumes committed barcodes regardless of completion; a deadline with no records is not evidence of absence. Before returning the proxy it copies the analyzed luminance to an owned bitmap. Results and still do not depend on the camera buffer. This visualization costs a copy; it is not part of Barry's scan budget.
3. The analyzer closes **each delivered proxy exactly once** in `finally`, even if it has been invalidated or is malformed. The adapter does not rotate, mirror, crop or close it. Frames CameraX dropped without delivering are not ours to close. Invalid arguments are fixable; a terminal owner is retired, not reused. No automatic scan replay occurs.
4. On main, we snapshot `PreviewView.getSensorToViewTransform()` for this binding only. For the admitted proxy the worker derives **buffer → view = sensor → view × inverse(sensor → buffer)**. In [`AnalyzedView`](app/src/main/java/de/firehead/barry/camerax/AnalyzedView.java) the bitmap and all four raw corner pairs use this same matrix. Rotation, the shared viewport crop and front-camera mirroring are already encoded; do not apply them twice or draw axis-aligned boxes in preview coordinates. Missing/singular transforms show only the analyzed still, with no geometry. A changed or re-created transform invalidates old deliveries, even if it later has the same numbers. The green polygon is never painted over a newer live image.
5. One pending detached UI delivery is replaceable; the UI does not accumulate a bitmap per camera frame. Stop invalidates admission and clears the screen **before** clearing the analyzer and unbinding on main. Close is queued on the same serial lane behind already admitted calls, not joined on the UI thread. The same generation checks exclude late provider/owner startup, inactive-lens results and obsolete viewport scores. On restart the new owner opens after the old one drains.

## Controlled device test (no physical camera)

On an unlocked, visible API 24+ emulator/device of a supported ABI, select a single instrumented device (for example via `ANDROID_SERIAL`). Run on the same provisioned offline SDK/Gradle cache and exact AAR:

```sh
export ANDROID_SERIAL="$SERIAL"
"$GRADLE96" --offline --no-daemon -p "$APP" "-PbarryAar=$AAR" \
    :app:assembleDebug :app:connectedDebugAndroidTest
```

Only the instrumentation APK receives the maintained [`ean_13-000000.gray.gz`](../../../src/java/src/test/resources/fixtures/ean_13-000000.gray.gz) fixture (1024×768, `4004282542797`). The staging task decompresses it into `assets/ean_13-000000.gray`; the device reads the raw pixels and checks their length and normalized SHA-256 before scanning. For a detached example copy, pass `-PbarryTestFixture=/absolute/path/to/ean_13-000000.gray.gz` to the instrumentation build. Do not use production pictures or private controls.

[`CameraRecipeTest`](app/src/androidTest/java/de/firehead/barry/camerax/CameraRecipeTest.java) sends a controlled padded, offset Y plane through the actual analyzer and packaged native scanner. It checks reuse after a short window, exact release counts on success/invalid/stale/in-flight stop, and an actual activity-window screenshot after release poisons the input. The screenshot compares independently projected barcode corners and off-center bar/space pixels under sensor translation, unequal scales, a quarter turn and a mirror. A singular or missing transform must produce no green geometry. Latches hold a call while the UI changes transform or stops and restarts; late delivery must not replace the new screen. A controlled permission decision exercises denial/retry **without** granting or revoking system permission. These are ART/controlled-ingress observations when run, not evidence about physical lens availability, real camera permissions, frame rate, or a universal deadline.
