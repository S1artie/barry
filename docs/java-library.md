# Barry Java library

Barry's source code and binaries are [MIT-licensed](../LICENSE). Runtime JARs
carry `META-INF/LICENSE` and separate notices for bundled components.

Start with the supplied desktop JARs and POMs or the local Android AAR.
Use [Maven Central](https://central.sonatype.com/artifact/de.firehead.barry/barry-all)
only if you have verified that the selected version and variant are published.
None of these routes needs a native build toolchain, model directory, or
companion JAR. For runnable applications, see the [Java file CLI](../examples/java/README.md),
[Android still-image picker](../examples/android/README.md), and
[CameraX analyzer](../examples/android/camerax/).

## Install from Maven Central

Use the version in the supplied runtime's `pom.xml`. Set `barry.version`
in your application's Maven properties to that exact value, then add this
dependency inside `<dependencies>`. For unpublished versions, first perform
the [local installation](#build-and-install) below.

```xml
<dependency>
  <groupId>de.firehead.barry</groupId>
  <artifactId>barry-all</artifactId>
  <version>${barry.version}</version>
</dependency>
```

`barry-all` includes the desktop runtimes for Windows, macOS, and glibc Linux.
To ship just one OS, replace the artifact ID with `barry-windows`, `barry-macos`,
or `barry-linux`. Use only one variant, then follow [Scan a desktop image](#scan-a-desktop-image).

Once an Android release is available in Maven Central, add `mavenCentral()` to
your Gradle repositories and use `implementation 'de.firehead.barry:barry-android:X.Y.Z'`
in the application module (replace `X.Y.Z` with the published version). The
coordinate resolves an AAR, not the standalone Android runtime JAR. Use the
[local AAR](#android-still-image-application) until that version is published.

## Build and install

### Desktop: local JAR → `BufferedImage` → result

From the delivered `dist/java/`, install the runtime and its matching POM
with the common source/Javadoc attachments. Use the same repository for your
application build. Offline Maven requires the install plugin already cached.

```sh
cd /absolute/path/to/dist/java
mvn -B -o org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file \
  -Dfile=all/barry-all.jar -DpomFile=all/pom.xml \
  -Dsources=common/barry-sources.jar -Djavadoc=common/barry-javadoc.jar
```

The shared Javadoc JAR works offline: extract it and open `index.html`.
It uses system fonts rather than bundling web fonts.
Some JDK versions still emit a harmless missing-font stylesheet warning
([JDK-8365394](https://bugs.openjdk.org/browse/JDK-8365394)).

Use the [same dependency declaration](#install-from-maven-central), with the
artifact ID and version from the installed POM.

### Scan a desktop image

For an existing, already-oriented `BufferedImage image`, on a worker thread:

```java
import de.firehead.barry.ScannerAWT;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.DecodingResult;

try (final ScannerAWT scanner = new ScannerAWT()) {
    final DecodingResult result = scanner.scan(image, ScanOptions.builder().budgetMs(500).build());
    ScanReport.show(result);
}
```

Here is `ScanReport.java` for both quickstarts. Consume the committed records
*before* considering why the call stopped. Printing hex is a display choice;
the byte array is the message, not its text rendering.

```java
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExactPayloadDetails;
import java.util.Optional;

final class ScanReport {
    static void show(final DecodingResult result) {
        for (final Barcode barcode : result.getBarcodes()) {
            final Optional<String> text = barcode.getText();
            System.out.println(barcode.getSymbology() + ": " + text.map(
                value -> "\"" + value.replace("\u001d", "<GS>") + "\"").orElse("<unavailable>"));
            if (barcode.getDetails() instanceof ExactPayloadDetails) {
                final byte[] bytes = ((ExactPayloadDetails) barcode.getDetails()).getPayloadBytes();
                System.out.print("message (" + bytes.length + " bytes):");
                for (final byte b : bytes) System.out.printf(" %02x", b & 255);
                System.out.println();
            }
        }
        System.out.println("Complete: " + result.isComplete() + "; stop: "
            + result.getStopReason().map(Enum::name).orElse("<unspecified>"));
    }
}
```

`Optional.empty()` is unavailable text; `Optional.of("")` is available empty
text. `<GS>` above is only a display escape for a literal U+001D. A binary
message `00 ff` remains two bytes even when no text is available.

| Returned records | Complete | Incomplete (`DEADLINE`, `REGION_LIMIT` or `WORK_LIMIT`) |
| --- | --- | --- |
| Empty | No read in this run | No read committed before the stop |
| Nonempty | Consume all reads | Consume all committed reads; work was cut short |

None of these facts proves image-wide absence. A partial result is not an
exception. Do not retry a frame automatically.

| Failure | Application action |
| --- | --- |
| `IOException` reading a file, unsupported ImageIO reader (`ImageIO.read` can return `null`), or malformed image metadata | Report an image/codec error; do not submit a substitute frame. |
| `IllegalArgumentException` at the API boundary | Fix the input or options; the owner remains reusable for the next valid request. Pass non-null option wrappers; builder null checks may throw `NullPointerException`. |
| `IllegalStateException` from an operation on a closed or failed owner | Retire the affected owner. Create a fresh one for future work if appropriate; do not replay the failed call. |
| `UnsatisfiedLinkError` initializing the library | Inspect the cause and running process OS/architecture, repair the deployment and restart the process. A cached load failure is not a per-image error. |

For a thin `app.jar`, local Maven installation is **not** a launch classpath.
From `dist/java/` with `app.jar` alongside `all/`, use
`java -cp "app.jar:all/barry-all.jar" your.Main` on Unix or
`java -cp "app.jar;all/barry-all.jar" your.Main` on Windows. Use `java -jar`
only with an executable manifest that also resolves Barry or a self-contained
app. On JDK 24+ insert `--enable-native-access=ALL-UNNAMED` before `-cp` or
`-jar`; Java 8 does not accept that flag. ImageIO/AWT needs `java.desktop`
on modular JDKs, not a display server for a file scan.

### Android still-image application

Use one AAR, either from the Maven dependency above once published or the
delivered `dist/android/barry-<version>.aar`. Configure the **application** module
for API 24+ and extracted, unmodified JNI libraries (Groovy, AGP 9.5.1; replace `X.Y.Z` with
the selected version). The `files(...)` dependency below is for a local AAR;
omit it when using Central:

```groovy
android {
    defaultConfig { minSdk 24; ndk { abiFilters 'arm64-v8a', 'x86_64' } }
    packaging {
        jniLibs { useLegacyPackaging = true; keepDebugSymbols += ['**/libbarry.so'] }
    }
}
androidComponents {
    onVariants(selector().all()) { variant ->
        variant.packaging.jniLibs.useLegacyPackagingFromBundle.set(true)
    }
}
dependencies { implementation files('/absolute/path/to/barry-X.Y.Z.aar') }
```

Before creating the first owner, authenticate the selected ABI's extracted
file from the app's own `nativeLibraryDir`. On a worker with an Android
`context` and caller-prepared unsigned luminance, handle/declare `IOException`
from `getCanonicalFile()`:

```java
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.Scanner; // Not java.util.Scanner.
import de.firehead.barry.output.DecodingResult;
import java.io.File;

NativeLibrary.loadPackaged(new File(context.getApplicationInfo().nativeLibraryDir,
    "libbarry.so").getCanonicalFile());
try (final Scanner scanner = new Scanner()) {
    final DecodingResult result = scanner.scanGray(gray, width, height, stride);
    ScanReport.show(result);
}
```

A still-image app does not need CameraX, Prefab, an NDK, or camera permission.
Do not strip the `.so`, load it by name or extract another copy from `classes.jar`.
Keep its consumer shrinker rules and third-party notices. The AAR contains
`jni/<abi>/libbarry.so`; JNI resources embedded in a runtime JAR are a
**different** deployment route.
Copy the AAR's `LICENSE` and `notices/` tree into accessible app assets,
then verify the grant, notices and matching library in actual APKs and
bundle-generated splits. Do not assume the AAR resources automatically survive.

### Choose one variant; recompile when migrating from 0.1.0

All five `de.firehead.barry` Maven runtimes use the same library release.
Choose for the **running process**, not just the host hardware. The supplied
basename `all/barry-all.jar` does not determine a Maven version; its POM does.

| Artifact ID | Bundled JNI platforms | Platform adapters |
| --- | --- | --- |
| `barry-all` | Windows, macOS and glibc Linux, two architectures each | AWT |
| `barry-linux` | glibc Linux x86_64 and arm64 | AWT |
| `barry-macos` | macOS x86_64 and arm64 | AWT |
| `barry-windows` | Windows x86_64 and arm64 | AWT |
| `barry-android` | Android arm64-v8a and x86_64 | CameraX |

Central bundles stage the four desktop variants as JARs and `barry-android` as
an AAR. The standalone Android runtime JAR and its `jar` POM are for local
installation. Do not use the desktop-only `barry-all` on Android.

Each eligible platform includes both scanner and region-decoder adapters.
The optional platform APIs are not embedded; plain desktop consumers need no
Android/CameraX dependencies. For an OS-specific JAR, change the variant
directory, JAR name and dependency artifact ID together. Runtime JARs carry
the project MIT grant and native runtime notices; the common attachments carry the
MIT grant, with runtime notices also in `common/notices/`. Build-tool-only notices
remain with the sealed native build, not in these JARs.

**Native compatibility:** upgrade the complete JAR or AAR, not just its native
library. This release requires C ABI 16, JNI 12, options contract 6 and
13 families (mask `0xfee70`). The sample consumer's raw process protocol 11
is separate from JNI. Rebuild FFI declarations and result buffers against
the matching C header; the extended record cannot use old buffer strides.
For migration from 0.2.0, note that 0.3.0 added the DataBar linked-component
option, preserving the behavior of existing default calls.
Update [OSGi import ranges](#optional-osgi-deployment) where applicable.

**Redistribution:** retain Barry's MIT license and all applicable native and
third-party notices. For `barry-all`, `barry-macos` and copies of those JARs,
redistribution of Apple-targeted binaries is blocked pending independent
clearance of the exact [Apple declaration inputs](licensing.md#external-components-and-unresolved-review).
Keep the review and input digests. A successful build, signature or notice
inventory is not that clearance. This hold does not apply to the Android AAR
or to variants that contain no Apple binaries.

For source clients still using 0.1.0, change
`import de.firehead.barry.Symbology;` to `import de.firehead.barry.symbologies.Symbology;`.
Replace `new ScanOptions(...)` with, for example,
`ScanOptions.builder().budgetMs(500).maxRegions(32).build()`. Move typed family
settings to `.input.symbologies` and recompile application and plugin code.
There are no old-package aliases.

**Producing** the JARs is different from installing them. Contributors use
[the native build instructions](native-build.md) and `tools/build.py --target java`
with JDK 17+ targeting Java 8. Consumers need neither the cross-build tools
nor `--target all`. See the [Java image CLI](../examples/java/README.md) and
the separate [protocol harness](java-samples.md#packaged-protocol-regression-consumer).

## Synchronous API and independent results

Use one long-lived owner per independent operation stream and close it
explicitly. Owner construction loads native code and initializes reusable state
outside operation budgets. Constructing options, details or result builders is
Java-only and does not load natives. The public package directions are:

- Root: `Scanner`, `RegionDecoder`, their AWT/Android adapters when supplied,
  `NativeLibrary` and shared `Region`.
- `de.firehead.barry.input`: `ExecutionOptions`, `ScanOptions`,
  `LocalizationOptions`, `DecodeOptions` and `SymbologySelection`.
- `de.firehead.barry.input.symbologies`: typed family options and `SubtypeSelection`.
- `de.firehead.barry.symbologies`: shared `Symbology` and physical subtype enums.
- `de.firehead.barry.output`: `Barcode`, `BarcodeDetails`, `LinearDetails`,
  `QRDetails`, `DataMatrixDetails`, `Pdf417Details`, results, `ExecutionInfo` and
  `LocalizationStop`. Implementation packages are not supported consumer APIs.

Grayscale input is row-major unsigned luminance (0 black, 255 white), each
axis `1..65535`, area at most 100,000,000 pixels. Arrays may start at index
zero or at `offset`: use `scanGray(data, offset, width, height, stride, options)`,
`findRegionsGray` with the same window, or `decodeRegionsGray` with the same
window followed by the regions and optional options. `stride >= width` and
the span **after the offset** must be at least `(height - 1) * stride + width`;
no final-row padding is required. For a crop starting at pixel `(x0,y0)` in
a padded parent, its byte offset is `parentOffset + y0 * stride + x0` (check
in widened arithmetic). Corners come back relative to the submitted window.
Add **pixel origin** `(x0,y0)` to map into the parent; never add the byte offset
to a coordinate. Apply orientation/view transforms only for presentation.

Direct grayscale overloads borrow `position()`/`remaining()`, including sliced or
read-only direct views, without changing position, limit or mark. Heap
`ByteBuffer`s are rejected by these core overloads rather than silently copied.
Byte-array JNI borrowing may pin or copy according to the VM. Do not mutate or
release borrowed storage until synchronous return. Nothing retains input pixels.

`Scanner.findRegionsGray` returns proposed locations, **not** reads. To
decode those proposals, pass `found.getRegions()` to a `RegionDecoder` on
the same frame. The two calls have **separate** entry clocks and budgets;
supplied-region decoding skips localization and reports zero localization time.
Unread proposals do not yield placeholder barcodes:
use each returned barcode's own geometry, not a positional zip with proposals.

For external geometry, `Region.fromCorners(corners, width, height)` takes
eight finite x/y values in convex perimeter order. Either winding is accepted;
bow-ties are not. Use the submitted dimensions, not the preview size. It
copies and canonicalizes the fitted corners without clipping them, and derives
clipped integer bounds (floor minima, ceil maxima, right/bottom exclusive).
A wholly external quad can have empty descriptive bounds. Do not manufacture
dummy bounds or clip the polygon before decoding. The existing `Region`
constructor remains available; supplied decoding validates its corners, not
the descriptive box. Caller-built `Barcode` values are not proof of a fitted
native quadrilateral.

All input DTOs offer `builder()` and `defaults()`. Output DTO builders require
their evidence seeds and have no `defaults()`. Optional setters accept either a
direct present value or the original wrapper; pass an empty wrapper to clear.
Scan and localization default to unlimited/32 regions; decode defaults to unlimited.
An absent operation selection uses all thirteen families and all their subtype defaults.
Calling `.symbologies()` explicitly enables none but still validates input.
`SymbologySelection.defaults()` likewise builds an explicit empty set, not omission.
The immutable selection contains options only for enabled families. Absent subtype
selection enables all subtypes of a family; explicit empty `.subtypes()` keeps the
family selected but enables no subtype work. For retail, set the physical subtypes
or an `EanUpcOptions.SupplementPolicy` other than `IGNORE` (the default).
Verified supplement digits are appended to text without a delimiter and are accessible via
`EanUpcDetails`; combined geometry excludes quiet zones and print.
`ItfOptions` selects physical `ItfSubtype` values and independently optional,
inclusive `OptionalInt` digit bounds. An omitted minimum is zero; an omitted
maximum is unbounded; an explicit zero maximum excludes all reads. Find Regions
validates but does not use the bounds. ITF barcodes expose `ItfDetails` with the
physical subtype and separated-line evidence.
`DataBarOptions` reads linked components by default. Use
`DataBarOptions.builder().readLinkedComponent(false).build()` to read only the
primary without restricting its physical subtypes. A valid linked primary is
returned as `DataBarDetails.Linkage.LINKED_UNREAD`, with primary-only text and
geometry, no secondary offset, and no extra packets. This setting does not
change Find Regions or standalone PDF417/MicroPDF417 selection.
`getSupportedSymbologies()` discovers owner capabilities. PDF417's `STANDARD`
subtype covers Full and Compact; its `MICROPDF417` subtype requests only Micro.
AZTEC includes ordinary Compact and Full-Range, not Runes.
Use `OptionalLong.empty()` for unlimited time
or a present budget in `1..Long.MAX_VALUE` milliseconds; zero is not valid.

To enable each discovered family with its defaults, then override *only*
retail supplements, build one option per family instead of a switch on IDs:

```java
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.symbologies.Symbology;
import java.util.EnumMap;

final EnumMap<Symbology, SymbologyOptions> enabled = new EnumMap<>(Symbology.class);
for (final Symbology family : scanner.getSupportedSymbologies()) {
    enabled.put(family, SymbologyOptions.defaultsFor(family));
}
if (enabled.containsKey(Symbology.EAN_UPC)) {
    enabled.put(Symbology.EAN_UPC, EanUpcOptions.builder()
        .supplement(EanUpcOptions.SupplementPolicy.READ_IF_FOUND).build());
}
final ScanOptions options = ScanOptions.builder().symbologies(
    enabled.values().toArray(new SymbologyOptions[enabled.size()])).build();
```

Remove a disabled family's entry; keep dormant UI preferences in the app,
not in the submitted selection. For only MicroPDF417 pass
`Pdf417Options.builder().subtypes(Pdf417Subtype.MICROPDF417).build()` as
the only family option. Selection governs work, not the observed layout
label; for example, an ambiguous DataBar layout remains ambiguous.

Operation `.symbologies(options...)` constructs and validates an immutable
selection **at the setter**; family `.subtypes(values...)` does likewise.
`SymbologySelection.builder().symbologies(set)` instead retains the set
until `build()`, where it checks the entries and snapshots them. That
selection builder's *varargs* overload copies the array at the setter but
checks family conflicts at `build()`. `SubtypeSelection`'s set builder
similarly snapshots at build. Mutating UI collections or reusing a builder
cannot change a previously built value.

`Barcode.getDetails()` returns `AztecDetails` for `AZTEC`: immutable exact
payload and optional append ID bytes, text availability, layout and independent
mode/data correction counts, ordered ECI offsets, GS1, reader initialization,
and optional structured-append index/count. Byte-array getters return copies.

`Barcode.getDetails()` returns `MaxiCodeDetails` for `MAXICODE`. It retains exact
message bytes independently of optional text, mode, primary and secondary
correction counts, ordered ECI offsets and the individual append part.
Modes 2 and 3 return secondary-message bytes and separate postal, country and
service strings, preserving spaces and leading zeros. Carrier fields are absent
in modes 4–6. Mode 6 identifies scanner-programming data and never executes it.

Values have private immutable state and JavaBean getters, not public fields or
compatibility aliases. Arrays returned by getters are copies; result lists and
format sets are immutable snapshots, not live views. Builders are call-confined,
reusable construction state; use built values across threads instead.

Optional properties use Java 8 `Optional`, `OptionalInt` or `OptionalLong`.
Use the direct setter for presence or pass an empty wrapper to clear the
corresponding option on a reused builder; never pass a null wrapper.

`Barcode.getSymbology()` and `getDetails()` form one matching pair. The
[family enum](../src/java/src/main/java/de/firehead/barry/symbologies/Symbology.java)
and [`Barcode` pairing rules](../src/java/src/main/java/de/firehead/barry/output/Barcode.java)
are the source contract:

| `Symbology` | `getDetails()` type | Evidence to preserve |
| --- | --- | --- |
| `CODE_128` | `LinearDetails` | Votes and scanlines |
| `CODE_39` | `LinearDetails` | Votes and scanlines |
| `CODE_93` | `LinearDetails` | Votes and scanlines |
| `EAN_UPC` | `EanUpcDetails` | Physical subtype, primary and optional verified supplement |
| `ITF` | `ItfDetails` | Physical subtype and separated-line evidence |
| `QR_CODE` | `QRDetails` | Observed QR subtype and text, not original segment bytes |
| `DATA_MATRIX` | `DataMatrixDetails` | Exact message bytes and matrix metadata |
| `PDF417` | `Pdf417Details` | Exact bytes and observed Full/Compact/Micro variant |
| `AZTEC` | `AztecDetails` | Exact bytes, variant and correction/append evidence |
| `MAXICODE` | `MaxiCodeDetails` | Exact message bytes, carrier fields separately |
| `GS1_DATABAR` | `DataBarDetails` | Observed layout/linkage and separate tagged extra packets |
| `DOTCODE` | `DotCodeDetails` | Exact bytes, mask and programming/macro metadata |
| `HAN_XIN` | `HanXinDetails` | Exact bytes, version, level, mask, GS1 and ordered ECI controls |

Only the six exact-message types implement `ExactPayloadDetails`. Its
`getPayloadBytes()` returns a defensive copy, including a valid zero-length
message, independently of text presence. Do not re-encode QR text or
concatenate DataBar transmissions to invent an original message. Keep
literal control characters in stored text, separately from any UI escape.
Fit error and geometry are properties of the `Barcode`, independent of family.

PDF details include dimensions,
an optional correction level (required for Full/Compact, absent for Micro),
parity and correction counts, the optional last charset assignment from ECI
control 927, ordered immutable `EciControl` values, reader initialization and
optional `getMacroDetails()`.
Macro file IDs preserve decimal triplets/leading zeros, and
`getOptionalFields()` copies raw words without reassembly. For example:

```java
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.symbologies.Symbology;
import java.util.Optional;

final byte[] payload = {0, (byte) 255, 65};
final DataMatrixDetails binary = DataMatrixDetails.builder(payload, 10, 10).build();
final Barcode snapshot = Barcode.builder(Symbology.DATA_MATRIX, binary)
    .text(Optional.empty()).bounds(0, 0, 10, 10)
    .corners(new double[] {0, 0, 10, 0, 10, 10, 0, 10}).build();
// snapshot owns bytes; no native loading or scanner is needed to construct it.
```

Construct `new Scanner(ExecutionOptions.builder().maxParticipants(2).build())`
(`ExecutionOptions` is from `.input`) or the corresponding decoder to bound
caller-inclusive computation participants. `OptionalInt.empty()` conservatively
selects `min(2, available CPUs)`; explicit positive counts through actual
available CPUs are honored, not silently shrunk. Larger allocations are
opt-in, not a speedup guarantee. Owners share a process pool; closing one does not
invalidate another. Owner `getExecutionInfo()` reports allocation without
scanning, and result `getExecution()` reports available CPUs, participant limit,
initialized helpers, used and peak participants. Waiting Java threads do not
count as computation participants.

Every finite operation includes public-entry validation, owner monitor wait,
conversion, native work and independent result construction on its original monotonic
clock; it is not a performance promise. Completion, stop reason and timings are
separate supplied facts, not inferred from empty lists. Native results always
have a stop reason, including `COMPLETE`; caller-built results may omit it
independently of completion. Results survive reuse and close. Close serializes
and drains active calls. Ordinary argument failures leave owners reusable;
fatal worker/result-conversion failures close and drain
the affected owner. Independent owners can operate concurrently.

## Desktop image adapter

`ScannerAWT` accepts `scan(image[, options])` and `findRegions(image[, options])`;
choose the operation you need, not both by default. For supplied regions use
`RegionDecoderAWT.decodeRegions(image, regions[, options])`. It owns just a
region decoder; no scanner is needed for platform conversion.
Both adapters offer default and `ExecutionOptions` constructors and drain on close.

The adapter scans existing pixel coordinates without file loading or EXIF
transformation. Standard single-bank byte-gray windows are borrowed directly,
including padded/translated subimages, treating stored samples as already
prepared unsigned luminance rather than gamma-converting through `getRGB`.
Verified nonpremultiplied INT_RGB/INT_ARGB/3BYTE_BGR/4BYTE_ABGR layouts convert
directly into reusable grayscale scratch; other models, indexed or premultiplied
storage use reusable row-wise `getRGB` default-sRGB conversion. Alpha composites
over white per channel as `(c*a + 255*(255-a) + 127)/255`; luma is
`(299*r + 587*g + 114*b + 500)/1000`. There is no full-frame RGB intermediate.
Do not mutate image storage until return. The scanner never retains the image;
close also releases conversion scratch.

## Supported process platforms and loading

| Resource key | Compatibility contract |
| --- | --- |
| `macos-x86_64`, `macos-arm64` | macOS 11+ |
| `linux-x86_64`, `linux-arm64` | glibc 2.17+; not musl |
| `windows-x86_64`, `windows-arm64` | Windows10+ UCRT |
| `android-arm64`, `android-x86_64` | Android API24+, arm64-v8a/x86_64, bionic |

Selection uses the **running process** OS/architecture, not the physical CPU.
Aliases include `amd64`/`x86_64`/`x64` and `aarch64`/`arm64`; Android VM/runtime
identification precedes Linux. Desktop Linux must expose recognizable glibc
mappings in `/proc/self/maps`; an unverifiable or musl libc is rejected rather
than guessed. No32-bit, other architecture, iOS JVM or BSD binary is provided.
These are release compatibility floors, not claims of runtime qualification on
every listed platform; consult the release's actual evidence.

On desktop, each defining classloader creates a fresh owner-private extraction
directory below `java.io.tmpdir`. Only its selected resource is streamed; exact
size/SHA-256 are checked, the closed file becomes read-only, an atomic rename
finalizes it, and `System.load` receives the absolute path. POSIX mode0700/0400
or owner-only Windows ACLs prevent shared cache races; existing files and symlinks
are never reused. Independent JVMs and classloaders use different paths. Shutdown
cleanup touches only the loader's exact created files/directory, never arbitrary
temp trees and never unloads active native code. Windows may retain a mapped file
past the shutdown hook; such cleanup is best effort, not a decoding failure.

An unsupported process, a mismatching JAR variant, or a missing selected
resource produces `UnsatisfiedLinkError` with the selected process and available
scope: `Unsupported operating system or architecture for this Barry distribution`.
It does not extract a library or search elsewhere. Corrupt bytes, malformed
metadata, incompatible ABI16/JNI12/options6, OS dependencies, noexec and security policy are
different loading failures. Replace the complete runtime, not individual native bytes.
Use an executable local temp filesystem (`-Djava.io.tmpdir=/canonical/local/tmp`)
when system temp is noexec. Unsupported platforms are errors, not empty results.
Failed native loading through `load()` or `loadPackaged()` is terminal in that
classloader; correct the deployment and restart/recreate the loader rather than
retrying a partially loaded binary. Pre-load `initialize(File)` directory
validation failures are not cached as terminal native-load failures.

On JDK24+ grant native access explicitly for classpath applications:

```sh
java --enable-native-access=ALL-UNNAMED -cp all/barry-all.jar:application.jar your.Main
```

Use `;` rather than `:` for the Windows classpath. Java8 has no native-access
flag. For named-module deployments grant access to the actual module containing
Barry (or use the classpath); do not blindly enable unrelated modules. The
library never changes global VM policy or hides a warmup load.

## Android compile APIs and raw-frame adapter

Library compilation uses pinned provided/optional CameraX, annotation and
Android API artifacts without requiring an installed Android SDK. They are
compile inputs, not shipped classes. Desktop core/AWT loading requires none of
them. On ART, native selection never tries a desktop Linux/glibc resource.

For a **live analyzer**, not a still-image picker, enable AndroidX and supply
CameraX in the app. Barry's optional compile API is `camera-core:1.3.4`.
The independent [CameraX application](../examples/android/camerax/) uses
CameraX 1.6.2 (core, camera2, lifecycle, view) and a preview/analysis
viewport. `ScannerAndroid` supports `scan` or geometry-only `findRegions`;
`RegionDecoderAndroid.decodeRegions` consumes proposals without constructing
a scanner. Each accepts an `ImageProxy` with optional operation options.

Create the analyzer owner **once** off the main thread, cache immutable
options and use one serial analyzer executor with `STRATEGY_KEEP_ONLY_LATEST`.
Inside `analyze`, handle each delivered proxy in `try { … } finally {
image.close(); }`, including invalid, stale and stopped paths. Scan a current
frame once. Do not try to close undelivered frames. Keep an independent
analyzed image, settings/frame generation and transform with each result.
Map its four raw corners by inverse sensor-to-buffer then sensor-to-view;
suppress overlays for missing, singular or stale transforms. Stop admission,
invalidate pending delivery and unbind on main, then drain and close off-main.
Never paste an old result onto a newer live preview.

Raw mode scans full `getWidth()` by `getHeight()` coordinates, deliberately
ignoring crop and rotation metadata; map results into the preview yourself. The
adapter never closes the proxy/underlying image, changes plane bytes or buffer
position/limit/mark, retains planes, rotates, normalizes Y range or converts YUV
to RGB. `YUV_420_888` requires three planes and Y pixel stride one; only Y is
inspected, including CameraX NV21 output still reporting that format. Direct Y
is borrowed; accessible heap Y borrows its backing array/window; inaccessible
or read-only heap Y copies visible rows to reusable scratch. `RGBA_8888` requires
one plane with pixel stride four and R,G,B,A in increasing byte order, not host
integer endianness; it uses the same white-alpha/luma arithmetic as AWT.

Unsupported reported formats (including JPEG or separately reported NV21),
malformed planes/strides and insufficient remaining storage fail explicitly.
Dimensions and widened row extents are validated before allocation, final-row
padding is unnecessary, and invalid images do not poison the owner. Conversion,
monitor wait and result assembly consume the original budget; close waits for
conversion/native work and clears scratch. Keep pixels stable until return.
The format contract follows [CameraX ImageAnalysis](https://developer.android.com/reference/androidx/camera/core/ImageAnalysis#OUTPUT_IMAGE_FORMAT_RGBA_8888).


### Android AAR and Prefab

Consumers start with the [Android AAR setup](#android-still-image-application).
For producers, `tools/build.py --target android` assembles
`dist/android/barry-<version>.aar` plus the per-ABI native artifacts without
installing a partial Java runtime into Maven.

The packager requires exact Android-scoped resources from that same authenticated
release. A full eight-library native release can supply the two-ABI projection;
arbitrary subsets cannot. The AAR contains Java 8 `classes.jar` with
`ScannerAndroid`/`RegionDecoderAndroid` but no AWT adapters, scope/hash
metadata but no native binary resource copies, `jni/arm64-v8a/libbarry.so` and
`jni/x86_64/libbarry.so`, minSdk24 metadata, notices and `consumer-rules.pro`.
Prefab schema 2 exposes `barry::barry`, the ABI 16 C header and shared libraries for
both ABIs, with API24/NDK27/stl-none metadata. **Only C/C++ consumers** enable
`buildFeatures.prefab=true` and link with `find_package(barry REQUIRED CONFIG)`
then `target_link_libraries(your_target PRIVATE barry::barry)`.

The AAR's selected ABI is checked by exact size/hash before `System.load`,
followed by ABI16/JNI12/options6 and capability checks. The other ABI's valid library
is not a replacement. Missing metadata, wrong ABI/hash or inaccessible canonical
path fails with no download, path search or extraction fallback. An AAR's
classes.jar deliberately cannot support private extraction; that route remains
available only with an Android-capable runtime JAR's embedded resources.

Raw ELF LOAD/RELRO alignment and final APK16KiB `zipalign`/runtime checks are
separate release gates. Packaging alone is not Android runtime qualification.

### Android-capable runtime JAR routes

The local `barry-android` JAR bundles `META-INF/proguard/barry.pro`; Android Gradle/R8 consumes these
rules to preserve native entrypoints and callbacks reached by JNI name lookup.
Other shrinker integrations must apply this embedded file explicitly. Keeping
only methods declared `native` is insufficient: result callbacks are Java methods.

**Prefer packaged JNI** (the AAR, or the JAR's APK packaging route below).
`loadPackaged` checks the installed library without writing a native copy or
opening the private cache. Choose private extraction only when your deployment
permits running code from internal app-writable storage.

For private extraction, the classloader must still see both original JAR
resources. AGP 9.5.1 filters `.so` Java resources. Use the Java SDK's
`examples/android` project with `-Proute=private`: its pinned Gradle transform
restores both entries to `MERGED_JAVA_RES` before packaging and signing.
This artifact is internal to AGP; recheck it on plugin upgrades. Inspect the
final APK for both `META-INF/barry/native/android-*/libbarry.so` entries with
the original digests. A plain JAR dependency alone is not sufficient.

Choose one deployment route before constructing any `Scanner`/`RegionDecoder`:

1. **Private extraction:** supply an existing application-owned mode0700,
   canonical directory on executable internal storage. For example, in Android
   application initialization, propagate `IOException` and `android.system.ErrnoException`:

   ```java
   final File directory = new File(context.getCodeCacheDir().getCanonicalFile(), "barry");
   try {
       android.system.Os.mkdir(directory.getPath(), 0700);
   } catch (final android.system.ErrnoException error) {
       if (error.errno != android.system.OsConstants.EEXIST) throw error;
   }
   if (!directory.equals(directory.getCanonicalFile())) {
       throw new IOException("Noncanonical Barry private directory");
   }
   final String path = directory.getPath();
   final android.system.StructStat before = android.system.Os.lstat(path);
   if (!android.system.OsConstants.S_ISDIR(before.st_mode) || before.st_uid != android.os.Process.myUid()) {
       throw new IOException("Not an app-owned directory");
   }
   android.system.Os.chmod(path, 0700);
   final android.system.StructStat after = android.system.Os.lstat(path);
   if (before.st_dev != after.st_dev || before.st_ino != after.st_ino
           || after.st_uid != android.os.Process.myUid() || (after.st_mode & 07777) != 0700) {
       throw new IOException("Unsafe Barry private directory");
   }
   NativeLibrary.initialize(directory);
   ```

   Android API24/25 use public `android.system.Os` methods through reflection for
   exclusive no-follow creation and permissions; no NIO26 dependency is loaded.
   The library creates its own fresh subdirectory, verifies the Android resource,
   closes and write-protects the file, then loads it. Shared/external storage,
   symlink/noncanonical paths and nonprivate directories are rejected. Android
   policy may prohibit executing app-writable storage; in that case use the APK
   route, not broader permissions or a desktop library.

   Reserve this directory for Barry. Each defining classloader extracts and
   authenticates a **fresh** copy under an exclusive process-lifetime lease.
   Closing scanners does not release it. After a crash or force-stop, the next
   private load can reclaim marked, abandoned partial and published copies;
   it never uses them as input. Live, ambiguous, linked, unmarked or replaced
   entries are left alone. PID reuse may postpone collection until a different
   process starts. A failed private load never switches to packaged loading.

   Older releases left unmarked `barry-…` directories that cannot safely be
   identified automatically. To recover space, **stop all app processes**
   (including services), then clear only the dedicated Barry subdirectory of
   your app's internal code cache and recreate it on next launch. Never delete
   or modify files there while an app process is running. Do not sweep the
   shared code cache, change permissions on unknown files or copy in a `.so`.

2. **APK native packaging from the JAR:** prefer the AAR above for new app
   integration, or copy both exact resources before building. Run from
   `dist/java/`, replacing `app` with the application module path:

   ```sh
   set -e
   app=/absolute/path/to/app
   mkdir -p "$app/src/main/jniLibs/arm64-v8a" "$app/src/main/jniLibs/x86_64"
   unzip -p android/barry-android.jar META-INF/barry/native/android-arm64/libbarry.so \
     > "$app/src/main/jniLibs/arm64-v8a/libbarry.so"
   unzip -p android/barry-android.jar META-INF/barry/native/android-x86_64/libbarry.so \
     > "$app/src/main/jniLibs/x86_64/libbarry.so"
   ```

   Use the [same packaging settings](#android-still-image-application) as
   for the AAR, but depend on the Android JAR instead of adding an AAR.

   Do not strip, rewrite, or substitute these bytes; retain the JAR's bundled
   notices and metadata in the application. Configure native packaging to leave
   an extracted filesystem native library (`android:extractNativeLibs="true"`
   and the equivalent Gradle legacy JNI packaging setting), with
   `jniLibs.keepDebugSymbols += ['**/libbarry.so']` to prevent AGP stripping.
   Before owner creation:

   ```java
   NativeLibrary.loadPackaged(new File(
       context.getApplicationInfo().nativeLibraryDir, "libbarry.so").getCanonicalFile());
   ```

   The explicit absolute regular file must not be group/world writable. It is
   SHA-256/size-checked against the same JAR manifest and passes the same native
   ABI16/JNI12/options6/capability `0xfee70` checks. The loader does not search `java.library.path`, call
   `System.loadLibrary`, auto-extract from an APK path, or fall back between routes.

Keep `de.firehead.barry.**` class/member names when shrinking/obfuscating: JNI
exports and native result conversion use this namespace. Android ART/emulator
execution must be recorded separately from desktop JNI tests; desktop testing
does not qualify the Android loader.

## Optional OSGi deployment

Each runtime is an optional OSGi bundle with symbolic name
`de.firehead.barry.<variant>` and the library release as its version, requiring
JavaSE 1.8 or newer.
Use only one bundle variant: these are alternatives, not split-package providers.
No activator, services or runtime OSGi dependency is added. Root, `.input`,
`.input.symbologies`, `.output` and `.symbologies` are exported with shared-type
`uses` constraints; `.internal` is not exported. Use the selected library
release in your package import range. Replace each `X.Y.Z` with that exact version:

```text
Import-Package: de.firehead.barry;version="[X.Y.Z,X.Y.Z]",
 de.firehead.barry.input;version="[X.Y.Z,X.Y.Z]",
 de.firehead.barry.input.symbologies;version="[X.Y.Z,X.Y.Z]",
 de.firehead.barry.output;version="[X.Y.Z,X.Y.Z]",
 de.firehead.barry.symbologies;version="[X.Y.Z,X.Y.Z]"
```

Import just the packages your code uses. An existing `[0.2,0.3)` consumer
cannot wire to a `1.0.0` or later export; update the import ranges and deploy the
matching runtime. AWT-capable variants optionally import `java.awt.image`;
Android-capable variants optionally import `androidx.camera.core`,
`android.graphics` and the reflected `android.system`.
Core/AWT desktop resolution needs no Android/CameraX exporter.
Only use a platform adapter when its platform APIs are available. Do not export
Barry from the launcher, use boot delegation or import implementation packages
to work around bundle identity. Native resources are looked up through Barry's
defining classloader, authenticated/extracted and loaded with absolute
`System.load` as in ordinary deployments.

Consumers must close scanners/decoders before bundle stop or update. Stop/start
does not unload native code or reset cached loading failures; complete native
upgrades require a process restart. Bundle lifecycle is not native hot-reload
support. After assembly the build runs Felix against the actual `barry-all` and
host-specific desktop JARs without Android/CameraX exporters; packaging alone
is not execution evidence.

## Maintainers: capture a new Java API generation

This is **not** an application install step. A normal build checks the
assembled desktop aggregate against the desktop projection of the version's signature baseline; it
must not regenerate it. If a public/protected signature changes, select a new
concrete Maven/OSGi identity (for example `0.3.0.rc1` for a distinct development
candidate), migrate consumers, and review the new contract before sharing it.
An unchanged JNI generation does not make Java classfiles interchangeable.

To capture the 0.3.0 baseline, compile the final exported API on JDK 17+ with
the provisioned Android compile dependencies. From the public repository root,
set `REPO` to that local Maven repository. This procedure does not need an
authenticated native release, build a runtime or run a scanner:

```sh
RUN=$(mktemp -d)
RUN=$(cd "$RUN" && pwd -P)
SRC=src/java/src/main/java
CLASSES="$RUN/api-classes"
mkdir "$CLASSES"
find "$SRC" -name '*.java' ! -name ScannerAndroid.java \
  ! -name RegionDecoderAndroid.java ! -name AndroidGrayInput.java > "$RUN/api.sources"
"$JAVA_HOME/bin/javac" --release 8 -proc:none -sourcepath '' \
  -classpath "$CLASSES" -d "$CLASSES" @"$RUN/api.sources"
python3 tools/compile_java_android.py --java-home "$JAVA_HOME" --repository "$REPO" \
  --classes "$CLASSES" --work "$RUN/api-android" --source-dir "$SRC/de/firehead/barry"
"$JAVA_HOME/bin/jar" cf "$RUN/java-api.jar" -C "$CLASSES" de/firehead/barry
python3 tools/java_api_baseline.py emit --jar "$RUN/java-api.jar" \
  --pom src/java/pom.xml --baseline src/java/api/0.3.0.txt --javap "$JAVA_HOME/bin/javap"
```

`emit` refuses to overwrite an existing baseline. Preserve earlier seals
(including `src/java/api/0.2.0.txt`). Capturing a new one is a release decision,
not a way to make a failing compatibility check pass.

## Separate iOS product

`dist/native/ios/Barry.xcframework` (and its standalone archive) contains ABI16
static libraries for iOS device arm64 and simulator arm64/x86_64 with the public
C header/module map and notices. Add the XCFramework to an iOS application's
linked frameworks/libraries as a **static, Do Not Embed** dependency; consume its
`barry.h` C API from C/Objective-C or `import Barry` from Swift and apply
the release's declared Apple system-link requirements. See the
[native iOS linking instructions](native-build.md) for device/x86_64 simulator
iOS13+, arm64 simulator iOS14+, system libraries and counted Swift text access.
Device and simulator libraries are not interchangeable. The framework contains no JNI or Java runtime.
Building/installing this Java artifact neither requires nor builds iOS SDKs,
slices, framework or archive. Cross-build inspection is not device/simulator
runtime evidence.
