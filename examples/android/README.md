# Android image picker

Barry's example code is [MIT-licensed](../../LICENSE). Android dependencies and
bundled components keep their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

A standalone Java8-compatible application, `de.firehead.barry.example`, for Android
7.0/API24 or newer, arm64-v8a or x86_64. Choose a local PNG/JPEG using the system
**Choose image** document picker, then tap **Scan**. There is no camera permission,
CameraX, server/upload, test asset, Prefab build or protocol UI. A document provider
may itself retrieve a selected cloud document; this app neither uploads nor requests
network access.

## Use the local AAR

Supply the authenticated `barry-<version>.aar` from a local Barry Android
product; use the release in its `dist/publication.json` to select the AAR.
This example takes an **absolute existing** `-PbarryAar` path. It does not build
Barry, resolve a Maven coordinate, or require a Barry JAR, CameraX, Prefab or an
NDK. The AAR includes Java classes and ABI15/JNI11/options6 libraries for the
supported device ABIs. The library release is separate from those contracts.
Recompile clients for this generation (e.g. use `.symbologies.Symbology` instead
of the old root enum, and `ScanOptions.builder().budgetMs(500).maxRegions(32).build()`
instead of the old option constructor).

In an app's Gradle module, use the local AAR as the sole Barry dependency
(replace `X.Y.Z` with the selected release):

```groovy
dependencies { implementation files('/absolute/path/to/barry-X.Y.Z.aar') }
android {
    packaging {
        jniLibs {
            useLegacyPackaging true
            keepDebugSymbols += ['**/libbarry.so']
        }
    }
}
```

The picker opens one scanner on a worker and reuses it. A one-shot equivalent,
for already normalized luminance with no row padding:

```java
import android.content.Context;
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.Scanner;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExactPayloadDetails;
import java.io.File;
import java.io.IOException;

// Invoke off the UI thread.
static void scan(final Context app, final byte[] gray, final int width, final int height)
        throws IOException {
    final File library = new File(app.getApplicationInfo().nativeLibraryDir, "libbarry.so");
    NativeLibrary.loadPackaged(library.getCanonicalFile());
    try (final Scanner scanner = new Scanner()) {
        final DecodingResult result = scanner.scanGray(gray, width, height, width);
        for (final Barcode record : result.getBarcodes()) {
            System.out.println(record.getText().orElse("(text unavailable)"));
            if (record.getDetails() instanceof ExactPayloadDetails) {
                final byte[] bytes = ((ExactPayloadDetails) record.getDetails()).getPayloadBytes();
                System.out.println("Exact message length: " + bytes.length);
            }
        }
        System.out.println(result.isComplete() ? "Configured passes complete"
                : "Partial scan: " + result.getStopReason());
    }
}
```

## Explicit prerequisites and provisioning

Commands below run from the public repository root. Use JDK17 for AGP8.7.3,
Gradle8.9, an authorized Android SDK35 with build-tools35.0.0, and `adb`.
If you already have the AAR, skip this producer step. Otherwise, the smallest
Barry product is `--target android`, not `all`; follow the
[public native-build instructions](../../docs/native-build.md):

```sh
export JAVA_HOME=/absolute/jdk17
# Use the repository's Python3.12+ environment.
# Android setup reuses a suitable NDK r27c or verifies/acquires its official archive,
# accepting only the required NDK package agreement automatically.
.venv/bin/python tools/provision_native.py --scope android
.venv/bin/python tools/build.py --target android
```

This creates `dist/android/barry-<version>.aar`. The public full build does not
compile the picker.
The picker has a JVM-only presenter test using JUnit (a test dependency, not
shipped in the APK). After provisioning the Gradle cache below, run
`"$GRADLE" --offline -p examples/android "-PbarryAar=$BARRY_AAR" :app:testDebugUnitTest`
to exercise complete and partial results, empty text, binary bytes and DataBar
packets without a device. Those cases use seeded results, not a native scan.

Acquire Gradle separately (or use an already authenticated Gradle8.9 installation).
For example, explicitly download the official `gradle-8.9-bin.zip` and its `.sha256`
from <https://services.gradle.org/distributions/>, authenticate its SHA256, and
extract it outside the source tree. No Gradle wrapper downloads are hidden in the
example. Install the Android command-line tools under your authorized SDK and set:

```sh
export ANDROID_HOME=/absolute/authorized/android-sdk
export GRADLE=/absolute/gradle-8.9/bin/gradle
export GRADLE_USER_HOME="$PWD/.tools/gradle-example"
export BARRY_AAR=/absolute/path/to/barry-X.Y.Z.aar  # Substitute the selected release.
# Explicit online SDK acquisition; inspect/accept only licenses you are authorized to accept.
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --licenses
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" \
  'platforms;android-35' 'build-tools;35.0.0' 'platform-tools'
# Explicit online acquisition of the pinned AGP/plugin/tool dependency closure.
# This resolves artifacts but does not compile the application or Barry.
"$GRADLE" --no-daemon -p examples/android \
  "-PbarryAar=$BARRY_AAR" :app:prepareExampleDependencies
```

Keep the same SDK, Gradle user home, JDK and provisioned repository caches for the
offline build. No NDK/CMake/CameraX installation is needed to consume the AAR here.
SDK/NDK licensing, trust and platform authorization are separate from build success.

## Build, install and launch independently

```sh
"$GRADLE" --offline --no-daemon -p examples/android \
  "-PbarryAar=$BARRY_AAR" :app:assembleDebug
"$ANDROID_HOME/platform-tools/adb" devices -l
# Set to an actual connected supported device/emulator ID printed above.
export ANDROID_SERIAL=emulator-5554
"$ANDROID_HOME/platform-tools/adb" -s "$ANDROID_SERIAL" install -r \
  examples/android/app/build/outputs/apk/debug/app-debug.apk
"$ANDROID_HOME/platform-tools/adb" -s "$ANDROID_SERIAL" shell am start \
  -n de.firehead.barry.example/.MainActivity
```

Replace `emulator-5554` with your actual device ID. To place a local image in the
emulator's Downloads folder for the picker:

```sh
"$ANDROID_HOME/platform-tools/adb" -s "$ANDROID_SERIAL" push \
  '/absolute/controls with spaces/ean.png' /sdcard/Download/ean.png
```

The debug APK is signed by the local debug identity, not a release/distribution
identity. Configure your own authorized signing separately before distribution.
No physical-device, shown-UI or recognition-quality claim follows from compilation.

## Image, output and lifecycle behavior

Only PNG and JPEG frame zero are accepted, despite the picker's broad `image/*`
filter. The loader checks encoded dimensions before allocating pixels and rechecks
the decoded frame: 1..65535 per axis and at most 100 million pixels. Device memory
can impose a much smaller practical limit; an allocation failure is visible rather
than silently downsampling the scan. The preview alone is limited to 1024 pixels
on its longest edge.

Bounded JPEG APP1/PNG eXIf classic-TIFF IFD0 parsing validates orientation metadata;
missing orientation is 1 and malformed encountered metadata fails. The inline
orientation entry is projected into a tiny EXIF envelope for the platform
`android.media.ExifInterface`, including on API24 without PNG EXIF support. All eight
EXIF transforms are applied exactly once to the original-size grayscale plane;
5..8 swap dimensions. Straight-alpha channels are composited over white with
`(channel*alpha + 255*(255-alpha) + 127)/255`, then converted with
`(299*r + 587*g + 114*b + 500)/1000`. Android codec/color conversion can differ from
other languages; result geometry always refers to this normalized scanned frame.

Each explicit **Scan** makes one ordinary public `Scanner.scanGray` call with
Unlimited budget, default32 records and automatic participants. The format selector
defaults to all supported families; choose a single family to restrict the scan.
When **All formats** or **EAN/UPC** is selected, choose the four retail subtypes
independently and a decode-only supplement policy. Defaults are all subtypes and
**Ignore**. **Read if found** attaches a valid two- or five-digit supplement;
the three **Require** choices reject reads without a supplement of the chosen length.
Retail output shows the subtype and exact suffix separately from the combined text.
When **All formats** or **ITF** is selected, choose Standard ITF, IATA 2 of 5
and ITF-14 independently. Optional inclusive digit limits are decode-only:
blank minimum means 0, blank maximum means no limit, and an explicit maximum
of 0 excludes all ITF. Invalid limits disable Scan and clear obsolete results.
The ITF subtype is shown alongside the exact digits, including leading zeros.
Under the format selector, scroll to the independent QR Model 1, Model 2 and
Micro QR switches; Standard PDF417 (Full and Compact) and MicroPDF417 switches;
or seven GS1 DataBar subtype switches. The separate **Read linked component**
switch is on by default; turn it off to scan only the DataBar primary.
Choosing a different family disables its unrelated controls without resetting
them, including retail policy and ITF limits.
The app builds typed family options only for enabled families when you tap **Scan**:
`SymbologyOptions.defaultsFor(family)` supplies defaults for families without UI
overrides. An explicitly enabled parent with no selected children does no work.
Either Omnidirectional or Truncated permits
their indistinguishable single-row layout. Either Stacked switch permits genuinely
unresolved two-row separators; recognized layouts are displayed as observed.
Changing a switch clears prior results and takes effect on the next explicit Scan.
There are no hidden recognition retries. The scrollable selectable
output includes dimensions, completion/stop/timings, all execution counters, every
record's escaped text and availability, symbology, exclusive bounds, eight corner
coordinates, fit error, and every applicable typed detail. Data Matrix, PDF417,
Aztec, MaxiCode and DotCode expose counted message bytes via `ExactPayloadDetails`.
MaxiCode displays mode, encoded carrier fields, correction counts, ECI and append;
mode 6 is scanner-programming data and never applies settings.
GS1 DataBar shows the primary layout, CC-A/CC-B or the primary-only warning, byte
boundaries and separately tagged hex packets. `<GS>` marks a group separator in the
display; the native result still exposes its exact ordinary scan data.
DotCode exposes exact unsigned bytes with optional text, and reports rows, columns,
mask, corrections, GS1, reader programming, macro format, ordered ECI changes and
one-based append parts without interpreting programming data or reassembling parts.
Original QR segment bytes are not exposed by the public API and are never guessed
by encoding text.
Empty available text is `""`; unavailable text and absent Macro metadata are
explicit. The report preserves `-1` for absent ECI/application indicator/append
index or file/parity where defined, and `0` for absent append count or FNC1/Macro.
PDF Micro's absent EC level appears as `-1` (its parity count is retained).
The Java API represents these absences with Optional values.
A completed empty list means no read in the configured passes. An empty partial
means the search stopped without a committed read; neither proves absence. A
nonempty partial contains real records, and the picker keeps them alongside
the stop reason. No scan is repeated to hide an incomplete result.

Loading, native construction, scans and draining close run on one serial executor;
UI callbacks apply only to the current image generation and selection revision.
Selecting another image or changing options clears stale results; errors also clear results.
The UI remains responsive during decoding/scanning. Closing the activity invalidates
queued updates; native work drains and the scanner closes on its owner thread,
never by interrupting or freeing a live native call. Rotation/recreation starts a
fresh picker surface rather than restoring grants or a stale scan. Document URI
access is transient and no persistent storage permission is requested.

The sealed AAR's native library remains byte-exact: JNI stripping is disabled for
`libbarry.so`, legacy extracted packaging is retained, and the app calls the public
manifest-authenticated `NativeLibrary.loadPackaged` before constructing its scanner.
Unreadable images are I/O/input failures. Correct an invalid request after an
`IllegalArgumentException` and reuse the owner; an `IllegalStateException` retires
the scanner. The picker opens a fresh owner only on a new **Scan**. For an
`UnsatisfiedLinkError`, fix the deployment and restart the app, not the frame.
The independent regression harness remains in
[tools/consumers/android](../../tools/consumers/android/README.md); for a live
camera rather than a still image, see the separate [CameraX example](camerax/).
