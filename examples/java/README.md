# Java: scan one image

Barry's example code is [MIT-licensed](../../LICENSE). Runtime JARs include
`META-INF/LICENSE` and separate native dependency notices.

[Barry on GitHub](https://github.com/S1artie/barry)

This independent Java8-compatible Maven project reads the first frame of one PNG or
JPEG and calls the public native `Scanner.scanGray` API exactly once. It has no
protocol-tool or camera dependency. The full Barry build does **not** build this example.

## Install the supplied runtime

Start with a delivered `dist/java/`. This example uses exactly one runtime:
`de.firehead.barry:barry-all` at the same version as this example's POM. Use
the matching delivery. You need Maven with the example's
plugins available, a build JDK (17+), and that distribution; no Rust, NDK,
model download, registry publication or Barry build is required.

From this example directory (or a copy outside the checkout), set the
absolute product path and install the JAR **with its POM** and common
attachments. Use the same local repository when building the app. `-o`
requires the plugins already present in that repository.

```sh
export BARRY_MAVEN="${BARRY_MAVEN:-mvn}"
export BARRY_MAVEN_REPOSITORY="${BARRY_MAVEN_REPOSITORY:-$HOME/.m2/repository}"
export JAVA_HOME=/absolute/build-jdk17-or-newer
PRODUCT=/absolute/path/to/dist/java
"$BARRY_MAVEN" -B -o "-Dmaven.repo.local=$BARRY_MAVEN_REPOSITORY" \
  org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file \
  "-Dfile=$PRODUCT/all/barry-all.jar" "-DpomFile=$PRODUCT/all/pom.xml" \
  "-Dsources=$PRODUCT/common/barry-sources.jar" "-Djavadoc=$PRODUCT/common/barry-javadoc.jar"
```

The bundled JNI library must match the running JVM process. Do not combine
runtime variants or pass a native-path override. If you are **producing**
the runtime from source instead, follow [the native build guide](../../docs/native-build.md):
explicit provisioning precedes `tools/build.py --target java`. Installing
a supplied product does not require `--target java` or `--target all`.

## Build and run only this example

Set `BARRY_VERSION` to the direct `<version>` in the installed variant's
`pom.xml` (and in this example's POM). Either copy it or read it with Python 3:

```sh
BARRY_VERSION=$(python3 -c 'import sys, xml.etree.ElementTree as ET; print(ET.parse(sys.argv[1]).getroot().findtext("{*}version"))' "$PRODUCT/all/pom.xml")
"$BARRY_MAVEN" -B -o "-Dmaven.repo.local=$BARRY_MAVEN_REPOSITORY" clean package

# Java 8 or JDK 17; keep target/lib/ beside the executable JAR.
java -jar "target/barry-examples-$BARRY_VERSION.jar" \
  "/absolute/images with spaces/barcode.png"

# Alternatively, on JDK 24+:
java --enable-native-access=ALL-UNNAMED -jar "target/barry-examples-$BARRY_VERSION.jar" \
  "/absolute/images with spaces/barcode.png"
```

To try the shared SDK fixture, pass the absolute path to the extracted SDK's
`examples/barry.png` instead. Expect one `CODE_39` read with text `BARRY`.

To scan only MaxiCode, append `MAXICODE` after the image filename. Omitting the family
selects all supported families and subtypes, with EAN/UPC supplements ignored and
no ITF digit limits.
To read EAN-13 and UPC-A with optional supplements, append
`EAN_UPC EAN_13,UPC_A READ_IF_FOUND`. Use `ALL` as the family to apply those retail
settings while scanning every family. The subtype argument also accepts `ALL` or `NONE`;
policies are `IGNORE`, `READ_IF_FOUND`, `REQUIRE_2`, `REQUIRE_5` and `REQUIRE_2_OR_5`.

To read only IATA 2 of 5 with exactly five digits, append `ITF IATA_2_OF_5 5 5`.
The subtype argument also accepts `STANDARD`, `ITF_14`, comma-separated combinations,
`ALL`, or `NONE`. Use a quoted empty argument (`""`) to omit either bound. A maximum
of `0` excludes all ITF reads. Limits are inclusive and apply to the full digit string.

With no family argument the operation omits the family selection (all
supported families). Pass just the enabled family options for a narrower selection.
For example, the EAN/UPC command above corresponds to:

```java
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.symbologies.EanUpcSubtype;

// Inside the scan method:
final ScanOptions options = ScanOptions.builder()
        .symbologies(EanUpcOptions.builder()
                .subtypes(EanUpcSubtype.EAN_13, EanUpcSubtype.UPC_A)
                .supplement(EanUpcOptions.SupplementPolicy.READ_IF_FOUND)
                .build())
        .build();
```

Omitting `symbologies` uses all supported families with defaults. Calling
`.symbologies()` with no arguments explicitly enables none. For a family builder
with subtype options, `.subtypes()` with no arguments means `NONE`, not `ALL`.

For QR Code, PDF417 and GS1 DataBar, use comma-separated exact subtype names,
`ALL` (also the default), or `NONE` (no reads for that family). Micro variants
are not separate families.

| Family argument | Subtypes accepted |
| --- | --- |
| `QR_CODE` | `MODEL_1`, `MODEL_2`, `MICRO_QR` |
| `PDF417` | `STANDARD` (Full and Compact), `MICROPDF417` |
| `GS1_DATABAR` | `OMNIDIRECTIONAL`, `TRUNCATED`, `STACKED`, `STACKED_OMNIDIRECTIONAL`, `LIMITED`, `EXPANDED`, `EXPANDED_STACKED` |

For example, append `QR_CODE MICRO_QR`, `PDF417 MICROPDF417`, or
`GS1_DATABAR LIMITED,EXPANDED`. An `OMNIDIRECTIONAL_OR_TRUNCATED` result passes
with either `OMNIDIRECTIONAL` or `TRUNCATED` selected. A `STACKED_UNSPECIFIED`
result passes with either `STACKED` or `STACKED_OMNIDIRECTIONAL`. Both keep
their observed layout label regardless of which switch admitted them.

GS1 DataBar also accepts a final linked-component flag after the subtype
argument. It must be exactly `true` (the default) or `false`. Append
`GS1_DATABAR ALL false` to keep all seven subtypes but read only the primary.
A valid linked primary then reports `LINKED_UNREAD` instead of `CC_A` or `CC_B`.

The manifest main class is `de.firehead.barry.examples.ScanImage`. Maven `package`
copies its sole runtime dependency into sibling `target/lib/`; distribute that
directory together with `barry-examples-<version>.jar`. JDK24+ JNI native-access warnings
are addressed by `--enable-native-access=ALL-UNNAMED`; Java8 does not accept that
flag. JDKs before native-access control run the same `java -jar` command without it.
No display server is needed: ImageIO/BufferedImage are used only for image decoding,
never to allocate a window or display raster. The Java runtime must include ImageIO
and the `java.desktop` module on modular JDKs.

## Pixels, output and exit status

The loader checks header dimensions before raster allocation, then checks decoded
dimensions again: each axis must be 1..65535 and the widened pixel product at most
100,000,000. It reads bounded classic-TIFF EXIF orientation in JPEG APP1 or PNG eXIf;
absent orientation is 1, and malformed encountered metadata fails. It uses ImageIO's
default sRGB8 color conversion, rounds straight-alpha channels over white as
`(channel*alpha + 255*(255-alpha) + 127)/255`, then computes integer grayscale as
`(299*r + 587*g + 114*b + 500)/1000`. All eight EXIF mappings write directly into
the final grayscale plane; orientations5..8 swap dimensions. There is no resizing.
A large but valid file may still require a larger JVM heap (`java -Xmx...`). Codec
color management need not produce byte-identical pixels to another language's codec.

Normalization finishes before constructing the scanner. The ordinary defaults are
unlimited time, up to32 records, all supported symbologies and automatic participant
allocation. Output contains normalized dimensions, complete/stop facts, timings, all
five execution counters, and every record's symbology, escaped text/availability,
exclusive bounds, eight corner coordinates and fit error. It prints linear
votes/scanlines; the ITF physical subtype and exact digits; the EAN/UPC subtype,
exact optional suffix, and primary evidence alongside the combined text; the QR
subtype and header/FNC1/append fields; Data Matrix exact bytes,
dimensions/ECI/GS1/correction/macro/append/reader/FNC1 fields; PDF417 subtype,
Full/Compact/Micro variant, bytes, layout/correction/ECI controls/reader
initialization and optional Macro segment/file/last/raw codewords; Aztec hex with
variant, layers, data codewords, correction counts, ECI, GS1, reader initialization
and append; MaxiCode hex with mode, encoded carrier fields, correction counts, ECI
and append; DotCode message bytes and mask/correction evidence; and GS1 DataBar
observed layout, linkage status and separately identified extra packets if present.
Mode 6 is scanner-programming data, displayed only. QR original segment bytes
are not exposed by the API.

The CLI prints the byte count and hex from `ExactPayloadDetails` for Data
Matrix, PDF417, Aztec, MaxiCode and DotCode independently of text. `00 ff`
is two bytes. Never re-encode QR text or concatenate DataBar transmissions.
Display escapes for literal GS (`U+001D`) do not rewrite the original text.
Unavailable text is `<unavailable>`, distinct from available empty text `""`.
Absent PDF Macro metadata is `<absent>`. The report retains `-1` or `0` for
absent numeric metadata, even though the Java getters return Optional values.
Geometry is always in the normalized scanned frame.

The positional syntax is:

```text
IMAGE [FAMILY|ALL]
IMAGE EAN_UPC|ALL [RETAIL_SUBTYPES [SUPPLEMENT_POLICY]]
IMAGE ITF [ITF_SUBTYPES [MIN_DIGITS [MAX_DIGITS]]]
IMAGE QR_CODE|PDF417|GS1_DATABAR [SUBTYPES]
```

Invalid arguments print a diagnostic to stderr and exit 2. File, codec,
Java/native loading or scanning failures print a diagnostic and exit 1.
Completed or partial scans, including no records, exit 0: read every
committed record, then inspect `isComplete()` and `getStopReason()`.
A completed empty run found nothing; a deadline with no records did not
finish; a deadline with records still returned real reads. None proves
absence. There is no retry, stdin loop, self-test or expected payload.

In an application, distinguish I/O (choose a readable file/codec),
`IllegalArgumentException` (fix input; the owner can be reused),
`IllegalStateException` (retire the closed/failed owner), and
`UnsatisfiedLinkError` (fix the deployment and restart). Do not treat a
partial result as one of those errors. See the [Java integration
guide](../../docs/java-library.md) for the result handler, typed
discovered-family options, OSGi imports and migration from earlier versions.
The [Android document picker](../android/README.md) and independent
[CameraX analyzer](../android/camerax/) are separate applications.
