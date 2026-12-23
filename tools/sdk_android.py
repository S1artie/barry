# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Project a self-contained Android application from explicitly selected public sources."""
from pathlib import Path


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
FIRST = EXAMPLES / "android/first"
CAMERA = EXAMPLES / "android/camerax"


def application(product: str, *, jar: bool) -> dict[str, bytes]:
    """The Java kit has only the JAR routes. Neither app looks for a sibling SDK."""
    sources = {
        "settings.gradle.kts": FIRST / "settings.gradle.kts",
        "check_android.py": FIRST / "check_android.py",
        "app/build.gradle.kts": FIRST / "app.gradle.kts",
        "app/app.pro": FIRST / "app.pro",
        "app/src/main/AndroidManifest.xml": FIRST / "AndroidManifest.xml",
        "app/src/main/java/example/FirstActivity.java": FIRST / "FirstActivity.java",
        "app/src/main/java/example/Pixels.java": FIRST / "Pixels.java",
        "app/src/main/java/example/Picker.java": FIRST / "Picker.java",
        "app/src/main/java/example/ScanReport.java": EXAMPLES / "java/first/ScanReport.java",
        "app/src/packaged/java/example/Loader.java": FIRST / "packaged/Loader.java",
        "app/src/still/java/example/Scan.java": FIRST / "java/Scan.java",
        "app/src/androidTest/java/example/FixtureTest.java": FIRST / "FixtureTest.java",
    }
    if jar:
        sources["app/src/private/java/example/Loader.java"] = FIRST / "private/Loader.java"
    else:
        package = "java/de/firehead/barry/camerax"
        sources.update({
            "app/src/kotlin/kotlin/example/FirstKotlin.kt": FIRST / "FirstKotlin.kt",
            "app/src/prefab/java/example/Scan.java": FIRST / "prefab/Scan.java",
            "app/src/prefab/cpp/CMakeLists.txt": FIRST / "prefab/CMakeLists.txt",
            "app/src/prefab/cpp/scan.c": FIRST / "prefab/scan.c",
            "app/src/camera/AndroidManifest.xml": CAMERA / "app/src/main/AndroidManifest.xml",
            f"app/src/cameraTest/{package}/CameraFixtureTest.java": FIRST / "CameraFixtureTest.java",
            f"app/src/cameraTest/{package}/ControlledFrame.java": CAMERA / f"app/src/androidTest/{package}/ControlledFrame.java",
        })
        for name in ("CameraActivity.java", "CameraRun.java", "AnalyzedView.java"):
            sources[f"app/src/camera/{package}/{name}"] = CAMERA / f"app/src/main/{package}/{name}"
    route = "packaged" if jar else "aar"
    properties = (CAMERA / "gradle.properties").read_bytes() + f"\nbarryProduct=../../{product}\nroute={route}\n".encode()
    image = EXAMPLES / "android/app/src/main/java/de/firehead/barry/example/ImageInput.java"
    return {
        "examples/android/gradle.properties": properties,
        "examples/android/app/src/main/java/example/ImageInput.java": image.read_bytes().replace(
            b"package de.firehead.barry.example;", b"package example;"),
        **{f"examples/android/{name}": source.read_bytes() for name, source in sources.items()},
    }


_GRADLE_SHA256 = "bbaeb2fef8710818cf0e261201dab964c572f92b942812df0c3620d62a529a01"


def _setup(product: str, route: str) -> str:
    return rf"""### Android Studio or local Gradle

Use Windows, Linux or macOS with JDK 17 (`JAVA_HOME`), Python 3.10+ for staging,
an authorized Android SDK (`ANDROID_HOME`) with command-line tools, platform 36,
Build-Tools 36.0.0, current platform-tools and one API 24+ `arm64-v8a` or `x86_64`
device/emulator. The [project defaults](android/gradle.properties) select
`route={route}` and [this product](../{product}); no `-P` flags for Java.
Don't override the product, mix runtimes or enable SDK auto-downloads.

No wrapper redistribution is assumed. Use a verified **local Gradle 9.6.0**
installation. For fresh setup obtain [the binary ZIP](https://services.gradle.org/distributions/gradle-9.6.0-bin.zip)
in a clean tools directory **outside** the extraction; compare the pinned
[official SHA-256](https://downloads.gradle.org/distributions/gradle-9.6.0-bin.zip.sha256)
before extracting. Skip installation on an already prepared machine.

```sh
# Bash, in the clean tools directory
set -e
zip=gradle-9.6.0-bin.zip
if [ "$(uname -s)" = Darwin ]; then sum=$(shasum -a 256 "$zip"); else sum=$(sha256sum "$zip"); fi
[ "${{sum%% *}}" = "{_GRADLE_SHA256}" ] || {{ echo 'Wrong Gradle ZIP' >&2; exit 1; }}
mkdir local
unzip -q "$zip" -d local
export PATH="$PWD/local/gradle-9.6.0/bin:$ANDROID_HOME/platform-tools:$JAVA_HOME/bin:$PATH"
export BARRY_PYTHON="$(command -v python3)"
```

```powershell
# PowerShell 7.4+, in the clean tools directory
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$zip = 'gradle-9.6.0-bin.zip'
if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne '{_GRADLE_SHA256}') {{ throw 'Wrong Gradle ZIP' }}
New-Item -ItemType Directory -Path local | Out-Null
Expand-Archive -LiteralPath $zip -DestinationPath local
$env:Path = "$PWD\local\gradle-9.6.0\bin;$env:ANDROID_HOME\platform-tools;$env:JAVA_HOME\bin;$env:Path"
$env:BARRY_PYTHON = py -3 -c 'import sys; print(sys.executable)'
```

Keep these tools on PATH. `BARRY_PYTHON` is one executable path, not a command
with arguments. For Studio without shell environment inheritance set
`barryPython=C:/Program Files/Python312/python.exe` (or your POSIX absolute
path) in the selected Gradle user home's `gradle.properties`, no quotes.
It takes precedence over `BARRY_PYTHON`; otherwise the defaults are `python.exe`
on Windows and `python3` on POSIX. Use a dedicated `GRADLE_USER_HOME` with no
route overrides. Check `gradle --version` and the selected interpreter's `--version`.

### Explicit connected preparation

Start at the **extracted SDK root**. Use SDK Manager or the first command below
only for missing packages; review the agreements before accepting. Keep the same
host OS, local installations, Gradle cache and project for disconnected use.
AGP 9.5.1, its built-in Kotlin, AAPT2, R8, AndroidX Test runner 1.7.0,
ext:junit 1.3.0 and their transitive dependencies come from the configured
repositories; Barry comes only from this archive. Run the same preparation for
each optional selection you intend to use, adding its flag to every Gradle call.

```sh
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$ANDROID_HOME" 'platforms;android-36' 'build-tools;36.0.0' 'platform-tools'
cd examples/android
gradle :app:prepareExampleDependencies :app:assembleDebug :app:assembleDebugAndroidTest :app:assembleRelease :app:bundleRelease
```

```powershell
& "$env:ANDROID_HOME\cmdline-tools\latest\bin\sdkmanager.bat" "--sdk_root=$env:ANDROID_HOME" 'platforms;android-36' 'build-tools;36.0.0' 'platform-tools'
Set-Location examples/android
gradle.bat :app:prepareExampleDependencies :app:assembleDebug :app:assembleDebugAndroidTest :app:assembleRelease :app:bundleRelease
```

In Android Studio with AGP 9.5.1 support, open **examples/android** (not `app`).
Under Settings → Build, Execution, Deployment → Build Tools → Gradle choose
**Local installation** and the verified `gradle-9.6.0` directory, Gradle JDK 17
and the same Gradle user home. Select the prepared SDK in SDK Manager. Sync
and run the default `app` debug configuration once during preparation to cache
IDE-specific dependencies. Then enable Gradle **Offline Mode** in the Gradle tool
window and sync again disconnected. Never accept plugin/Gradle upgrades as a
substitute for a missing dependency. Repeat the connected preparation if the
selected cache is incomplete. A sync or `stageBarry` failure is not an empty scan.

### Offline install and first scan

Remain in `examples/android/` for the rest of these commands. Pick a serial from
`adb devices -l` and keep only that target connected for Gradle device tasks.
Use a fresh installation when changing variants. Debug signing is for development.

```sh
export ANDROID_SERIAL='emulator-5554'  # replace with your device
adb -s "$ANDROID_SERIAL" shell getprop ro.product.cpu.abi
adb -s "$ANDROID_SERIAL" shell getprop ro.build.version.sdk
gradle --offline :app:installDebug
adb -s "$ANDROID_SERIAL" shell am start -S -n org.example.barry/example.FirstActivity
```

```powershell
$env:ANDROID_SERIAL = 'emulator-5554'  # replace with your device
adb.exe -s $env:ANDROID_SERIAL shell getprop ro.product.cpu.abi
adb.exe -s $env:ANDROID_SERIAL shell getprop ro.build.version.sdk
gradle.bat --offline :app:installDebug
adb.exe -s $env:ANDROID_SERIAL shell am start -S -n org.example.barry/example.FirstActivity
```
"""


_LOADING = """`stageBarry` checks both JNI sizes and SHA-256 values against the selected product,
places the fixture and the complete grant and indexed notice tree under app assets,
and runs before packaging. The [packaged loader](android/app/src/packaged/java/example/Loader.java)
passes `ApplicationInfo.nativeLibraryDir/libbarry.so` to `NativeLibrary.loadPackaged`
**before** creating any scanner. Require an extracted regular file, canonical path,
no group/world writes to file or parent, and untouched bytes. No `java.library.path`,
stripping, `pickFirst`, alternate ABI, re-download or loader fallback. On failure
check the nested exception, repair the deployment and restart the process.

The fixture should show `CODE_39: BARRY` and `Fixture matched`. Check `adb logcat
-s BarryFirst AndroidRuntime` for errors.

### Choose your own images

Tap **Choose PNG or JPEG files**. Pick 1–8 local files; long-press for multiple
selection if the provider supports it. For a first batch, copy `../cases/other.png`,
`multiple.png`, `binary.png` and `blank.png` from the same directory to Downloads,
e.g. `adb push ../cases/other.png /sdcard/Download/`. Expect DM, both DM and BARRY,
unavailable text with bytes `00 ff`, and no read, respectively, on complete runs.
Turn on **Code 39 only** before selecting to restrict the next batch; unchecked
searches all families. This never changes the unlimited known-answer check.

The [picker](android/app/src/main/java/example/Picker.java) submits one frame
at a time on one worker, reuses the owner per batch and closes it after draining.
[Image input](android/app/src/main/java/example/ImageInput.java) takes the first
frame at original resolution, applies EXIF orientation, composites straight
ARGB over white and packs luma at stride = oriented width. Choose smaller files
if memory is limited. The preview shows only the final frame, scaled; match
each report by frame number and **full** oriented dimensions. Corners are
unclipped; bounds have clipped, exclusive right/bottom. Never associate them with
newer pixels. Setup and invalid-image errors are different from successful empty
scans. Each synchronous scan borrows stable pixels and starts one monotonic
2,000 ms budget at submission, after file decoding. No retry or budget reset.
Reports are detached before reuse. Keep all committed reads even on a partial
stop. Empty complete means no read this run, empty partial is inconclusive;
neither proves absence. `""` is available empty text, not `<unavailable>`.
Use the independent bytes when supplied; QR text cannot recreate segment bytes.

### ART checks

The [instrumentation tests](android/app/src/androidTest/java/example/FixtureTest.java)
check that the 64-bit process matches the device's preferred ABI (no translation;
see `BarryFirst` in logcat), compare PNG/raw and alpha conversion, then exercise
a batch, family filter, malformed frame and 1 ms stop. Run methods separately:
a rejected load poisons
its defining classloader. The last three must reject invalid deployment.

```sh
for method in firstScan userFrames noImplicitRoute missingFile alteredFile; do
  gradle --offline "-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#$method" :app:connectedDebugAndroidTest || exit 1
done
```

```powershell
foreach ($method in 'firstScan','userFrames','noImplicitRoute','missingFile','alteredFile') {
    gradle.bat --offline "-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#$method" :app:connectedDebugAndroidTest
}
```
"""


def _inspection(product: str, route: str) -> str:
    prefab = ("For Prefab add `--prefab` after `--abi both` or the selected ABI and put NDK\n"
              "`llvm-readelf` on PATH. Override its path with `--readelf` if needed.\n"
              if route == "aar" else "")
    return rf"""### Verify legal assets, APKs and App Bundle splits

Before release expose the complete grant and notice tree in your app's legal
information. The [inspector](android/check_android.py) resolves **both**
`documents[].path` and `origins[].document` from the unchanged logical index:
`META-INF/LICENSE` → `LICENSE`, `META-INF/barry/notices/` → `notices/` with
the identical suffix. Outputs are AAR member names or, for the JAR, staged
names. Prefix each with `assets/barry/` in the APK. `original_path` identifies
the receipt source, not a ZIP path. The `notices` command checks indexed sizes,
SHA-256 and origin references and prints the mapping, including shared documents.
Audit your app's other dependencies separately.

Use a trusted local bundletool all-dependencies JAR (`BUNDLETOOL`), with a local
development key (bundletool's debug default). These examples use the default
Java sample. Keep the same optional flags when rebuilding and inspecting.
{prefab}

```sh
product=../../{product}
route={route}
"$BARRY_PYTHON" check_android.py "$product" --route "$route" notices
gradle --offline -Proute="$route" :app:assembleRelease :app:bundleRelease
"$BARRY_PYTHON" check_android.py "$product" --route "$route" inspect --abi both app/build/outputs/apk/release/app-release-unsigned.apk
out=$(mktemp -d)
java -jar "$BUNDLETOOL" build-apks --bundle=app/build/outputs/bundle/release/app-release.aab --output="$out/app.apks"
java -jar "$BUNDLETOOL" get-device-spec --device-id="$ANDROID_SERIAL" --output="$out/device.json"
java -jar "$BUNDLETOOL" extract-apks --apks="$out/app.apks" --device-spec="$out/device.json" --output-dir="$out/splits"
abi=$(adb -s "$ANDROID_SERIAL" shell -T getprop ro.product.cpu.abi)
"$BARRY_PYTHON" check_android.py "$product" --route "$route" inspect --abi "$abi" "$out"/splits/*.apk
```

```powershell
$product = '../../{product}'
$route = '{route}'
& $env:BARRY_PYTHON check_android.py $product --route $route notices
gradle.bat --offline "-Proute=$route" :app:assembleRelease :app:bundleRelease
& $env:BARRY_PYTHON check_android.py $product --route $route inspect --abi both app/build/outputs/apk/release/app-release-unsigned.apk
$out = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
java.exe -jar $env:BUNDLETOOL build-apks --bundle=app/build/outputs/bundle/release/app-release.aab "--output=$out/app.apks"
java.exe -jar $env:BUNDLETOOL get-device-spec "--device-id=$env:ANDROID_SERIAL" "--output=$out/device.json"
java.exe -jar $env:BUNDLETOOL extract-apks "--apks=$out/app.apks" "--device-spec=$out/device.json" "--output-dir=$out/splits"
$abi = adb.exe -s $env:ANDROID_SERIAL shell -T getprop ro.product.cpu.abi
$splits = @(Get-ChildItem -LiteralPath "$out/splits" -Filter '*.apk' -File | ForEach-Object FullName)
& $env:BARRY_PYTHON check_android.py $product --route $route inspect --abi $abi @splits
```

Inspect **combined** base and selected splits, not the AAB or all alternative ABI
splits at once. Repeat on each ABI. Compare the legal assets, metadata and original
JNI bytes, ELF architecture, LOAD/RELRO alignment and optional Prefab imports.
The inspector uses Build-Tools `zipalign -c -P 16 4`, checks packaged-loader
`extractNativeLibs=true` with `aapt2` and checks actual DEX native and callback
names with `dexdump`. Diagnose R8 using `app/build/outputs/mapping/release/`.
Never strip or repack after inspection.

On a clean test device install the selected signed set
(`adb install-multiple -r "$out"/splits/*.apk` or `adb.exe install-multiple -r @splits`)
and launch as above. Check `adb shell getconf PAGE_SIZE`, ABI, installed version,
loader success and actual reads on each target, including 16384-byte pages.
Build/link, inspection and actual ART runs are separate evidence.
"""


def jar_guide() -> str:
    """Android section of the Java SDK's examples guide."""
    product = "java/android/barry-android.jar"
    return f"""## Android-only JAR: two exclusive alternatives

Prefer the Android AAR kit for new applications, CameraX and Prefab. These
examples use only the [Android JAR](../java/android/README.md) already in this
download. No AAR, desktop runtime, camera permission, NDK or extra JAR.

{_setup(product, 'packaged')}
### 1. Package JNI files in the APK (default)

[Staging](android/check_android.py) extracts both checked JAR resources.
Under `META-INF/barry/native/`, `android-arm64/libbarry.so` maps to
`jniLibs/arm64-v8a/libbarry.so` and `android-x86_64/libbarry.so` maps to
`jniLibs/x86_64/libbarry.so`. The app adds `build/barry/packaged/jniLibs` as
a JNI source directory and excludes those redundant resources from Java
packaging, not `native.properties`. Keep legacy extraction for APKs and
bundle splits, `keepDebugSymbols` and `META-INF/proguard/barry.pro`.

{_LOADING}
### 2. Private extraction, only where policy permits

Select `-Proute=private` **instead** on a clean installation, including during
connected preparation and release assembly. The JAR supports Java only;
`-Proute=aar` or `-Psample=prefab` must fail at configuration.

```sh
gradle --offline -Proute=private :app:installDebug
adb -s "$ANDROID_SERIAL" shell am start -S -n org.example.barry/example.FirstActivity
gradle --offline -Proute=private '-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#userFrames' :app:connectedDebugAndroidTest
```

```powershell
gradle.bat --offline -Proute=private :app:installDebug
adb.exe -s $env:ANDROID_SERIAL shell am start -S -n org.example.barry/example.FirstActivity
gradle.bat --offline -Proute=private '-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#userFrames' :app:connectedDebugAndroidTest
```

Repeat `firstScan` and `noImplicitRoute` with this flag too. `alteredFile`
requires a packaged library; don't use that test on the private route.
Set `route` to `private` in the inspection commands below for this build.
Keep both JNI resources in the classloader and no `jniLibs` copy. AGP 9.5.1
filters `.so` files from Java resources. The project restores the two exact
checked entries via the internal `MERGED_JAVA_RES` artifact before packaging
and signing. Pin the plugin; recheck resources and loading before upgrades.

The [private loader](android/app/src/private/java/example/Loader.java) requires
a canonical, app-owned code-cache subdirectory, rejects links and enforces 0700
before `NativeLibrary.initialize`. Each defining loader uses a fresh verified
copy under a process-lifetime exclusive lease. Later private loads reclaim only
recognized abandoned partial and published copies. Stop **all** app processes
before clearing legacy files via Android's app cache management; never sweep a
shared or active cache. No external storage, no fallback on execution-policy
failures. Change deployment and restart.

{_inspection(product, 'packaged')}"""


def files(version: str) -> dict[str, bytes]:
    product = f"android/barry-{version}.aar"
    guide = f"""# First scan on Android

Use [the local AAR](../{product}) for API 24+, `arm64-v8a` and `x86_64`.
The [Java worker](android/app/src/main/java/example/FirstActivity.java) and
[Kotlin worker](android/app/src/kotlin/kotlin/example/FirstKotlin.kt) need no camera,
permission, CameraX, NDK, CMake, second JAR or external image. Both use a shared
[Bitmap converter](android/app/src/main/java/example/Pixels.java): unscaled PNG,
straight ARGB via `getPixels`, alpha over white and row-wise integer luminance.
The [supplied PNG](barry.png) gives 405 × 100 bytes at stride 405. Orient other
inputs first and keep coordinates in the actual scanned image.

{_setup(product, 'aar')}
{_LOADING}
## Kotlin instead of Java

Repeat the preparation and ART checks with `-Psample=kotlin`. This selects
Kotlin 2.3.20 for AGP's built-in Kotlin, the Kotlin launcher and its scanner.
The Java, Kotlin and Prefab routes all use the same local picker. Never set
`-Proute=packaged` or `-Proute=private` here; both require the Android JAR
project and will fail at configuration.

```sh
gradle --offline -Psample=kotlin :app:installDebug
adb -s "$ANDROID_SERIAL" shell am start -S -n org.example.barry/example.FirstKotlin
```

```powershell
gradle.bat --offline -Psample=kotlin :app:installDebug
adb.exe -s $env:ANDROID_SERIAL shell am start -S -n org.example.barry/example.FirstKotlin
```

## Use an existing app

The supplied app uses Kotlin DSL. Equivalent Groovy essentials for an application
module at the sample's location (not a second dependency):

```groovy
android {{
    compileSdk 36
    defaultConfig {{ minSdk 24; ndk {{ abiFilters 'arm64-v8a', 'x86_64' }} }}
    packaging {{ jniLibs {{ useLegacyPackaging = true; keepDebugSymbols += ['**/libbarry.so'] }} }}
}}
androidComponents {{ onVariants(selector().all()) {{ variant ->
    variant.packaging.jniLibs.useLegacyPackagingFromBundle.set(true)
}} }}
dependencies {{ implementation files(rootProject.file('../../{product}')) }}
```

Keep the AAR's `proguard.txt` (`consumer-rules.pro` equivalent), including JNI
native declarations, class initialization and Java result callbacks. Copy the
AAR `LICENSE` and **all** `notices/` into `src/main/assets/barry/` in your own
app or use the staging task. Expose them in your app's legal information, preserve
relative paths, and audit your own dependencies too. Don't assume AAR root files
survive packaging. Keep the separate raw products and receipt notices under
[android/native](../android/native/) with any raw redistribution.

## Optional live preview

Use `-Psample=camera` for the [CameraX app](android/app/src/camera/java/de/firehead/barry/camerax/CameraActivity.java).
It adds `androidx.camera:camera-{{core,camera2,lifecycle,view}}:1.6.2` and
`androidx.activity:activity:1.9.3`. Start the app, tap Start and grant camera
permission. Choose all families or Code 39 only before starting. Changing the
filter retires the previous run. Stop drains the worker before closing.
A lens is needed only for live use.

```sh
gradle --offline -Psample=camera :app:installDebug
adb -s "$ANDROID_SERIAL" shell am start -S -n de.firehead.barry.camerax/.CameraActivity
gradle --offline -Psample=camera -Pandroid.testInstrumentationRunnerArguments.class=de.firehead.barry.camerax.CameraFixtureTest :app:connectedDebugAndroidTest
```

```powershell
gradle.bat --offline -Psample=camera :app:installDebug
adb.exe -s $env:ANDROID_SERIAL shell am start -S -n de.firehead.barry.camerax/.CameraActivity
gradle.bat --offline -Psample=camera '-Pandroid.testInstrumentationRunnerArguments.class=de.firehead.barry.camerax.CameraFixtureTest' :app:connectedDebugAndroidTest
```

The [analyzer](android/app/src/camera/java/de/firehead/barry/camerax/CameraRun.java)
keeps only the latest frame and synchronously scans `YUV_420_888` on a serial
worker with one 250 ms budget. Y is plane zero, pixel stride 1; honor buffer
position and row stride, including padding between rows but not necessarily
after the last. Do not normalize range or crop/rotate/mirror. Corners are in
full raw buffer coordinates; draw on the corresponding analyzed still via
sensor-to-view × inverse(sensor-to-buffer), not the next preview. Always close
the `ImageProxy` in `finally`, including invalid/stale frames. The controlled
ART test uses the same Code 39 pixels with a padded, offset frame, nontrivial
crop and rotation, and checks stale-frame rejection and a 1 ms stop.
It is not physical-camera evidence. Scroll the report for the current
frame's committed reads and exact bytes where available.

## Optional NDK scan

Provision NDK 27.2.12479018, CMake 3.22.1 and AGP's Prefab CLI cache. Select
`-Psample=prefab` **instead** of Java/Kotlin scanning. The app enables Prefab
and externalNativeBuild, loads the authenticated library first, then its JNI helper.
The [CMake project](android/app/src/prefab/cpp/CMakeLists.txt) uses
`find_package(barry REQUIRED CONFIG)` and `barry::barry` for both ABIs; the
[C consumer](android/app/src/prefab/cpp/scan.c) checks the selected contract,
uses the matching `barry.h`, heap records, counted UTF-8 and tagged payloads.
Rebuild FFI declarations and buffers with every header change. Before the
connected build add `ndk;27.2.12479018` and `cmake;3.22.1` as separate quoted
SDK Manager packages. Prepare the Gradle tasks above with `-Psample=prefab`.

```sh
gradle --offline -Psample=prefab :app:installDebug
adb -s "$ANDROID_SERIAL" shell am start -S -n org.example.barry/example.FirstActivity
gradle --offline -Psample=prefab '-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#userFrames' :app:connectedDebugAndroidTest
```

```powershell
gradle.bat --offline -Psample=prefab :app:installDebug
adb.exe -s $env:ANDROID_SERIAL shell am start -S -n org.example.barry/example.FirstActivity
gradle.bat --offline -Psample=prefab '-Pandroid.testInstrumentationRunnerArguments.class=example.FixtureTest#userFrames' :app:connectedDebugAndroidTest
```

For the independent API 24+ shell probes, select the device ABI:
[arm64-v8a](../android/native/android-arm64/README.md) or
[x86_64](../android/native/android-x86_64/README.md). Each guide builds both
static and shared executables with 16 KiB flags and stages them with `adb`
outside any installed application. These check linking and the runtime contract,
not image recognition.

{_inspection(product, 'aar')}"""
    return {"examples/README.md": guide.encode(), **application(product, jar=False)}
