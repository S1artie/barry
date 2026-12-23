# Standalone Java samples

For a first scan, start with the [one-image Java CLI](../examples/java/README.md)
or the [Android still-image picker](../examples/android/README.md). The
[CameraX example](../examples/android/camerax/) is a separate live analyzer;
the picker needs neither CameraX nor a camera permission.

The protocol regression consumer below depends on
`de.firehead.barry:barry-all` at its own Maven project version. Install the
supplied runtime for that release with its matching POM and common source/Javadoc
JARs as shown in the [Java library guide](java-library.md#build-and-install);
no Rust, JNI build, checkout library or native-path override is needed. Use a repository with
the consumer's Maven plugins already available for offline builds. The consumer
carries the MIT license; the runtime retains its native notices. Use JDK 17+
to build the Java 8-compatible consumer.

Run the following from the project root, selecting the same local repository
used to install Barry (default `~/.m2/repository`). If you only have a delivered
JAR/POM pair and the matching sample sources, set `BARRY_VERSION` to the direct
`<version>` from the supplied POM instead of invoking the source version tool.

```sh
export BARRY_MAVEN_REPOSITORY="${BARRY_MAVEN_REPOSITORY:-$HOME/.m2/repository}"
BARRY_VERSION=$(.venv/bin/python tools/release_version.py check)
```

## Packaged protocol regression consumer

```sh
mvn -o -Dmaven.repo.local="$BARRY_MAVEN_REPOSITORY" -f tools/consumers/java/pom.xml clean package
java -jar "tools/consumers/java/target/barry-consumers-$BARRY_VERSION.jar" --self-test
java -jar "tools/consumers/java/target/barry-consumers-$BARRY_VERSION.jar" --self-test-localization
java -jar "tools/consumers/java/target/barry-consumers-$BARRY_VERSION.jar" --self-test-decode-regions
```

The regression harness lives under `tools/consumers`, separate from teaching examples. Its executable main is `de.firehead.barry.tools.consumers.BarryConsumer`. Copy its JAR and sibling `lib/` directory together for isolated execution. For an explicitly managed classpath, use:

```sh
java -cp "/path/barry-consumers-$BARRY_VERSION.jar:/path/lib/barry-all-$BARRY_VERSION.jar" de.firehead.barry.tools.consumers.BarryConsumer --ready
```

The orchestrator also publishes `dist/java/barry-consumers.jar` with the same manifest
dependency at `dist/java/lib/barry-all-<version>.jar`; keep that directory beside the renamed
CLI JAR. `--ready` advertises ABI16/JNI12/options6/protocol11
and the complete thirteen-family Java capability. Renaming the consumer JAR
does not change its manifest-relative dependency filename.

Use `;` rather than `:` as the classpath separator on Windows. This is a separate
regression artifact, not an extra runtime library dependency. On JDK 24+ add
`--enable-native-access=ALL-UNNAMED` before `-jar` or `-cp`; omit it on Java 8.

The LF-delimited UTF-8 transport is protocol 11. Default mode scans, `--localize`
finds geometry and `--decode-regions` uses the independent `RegionDecoder`.
`--participants N` configures the persistent owner: 0 (default) selects
`min(2, available CPUs)`; explicit positive counts include the caller and must
fit available CPUs. Construction/readiness performs no inference. Ordinary input
has sixteen TAB-separated fields:

```text
width<TAB>height<TAB>stride<TAB>budget_ms<TAB>enabled_mask<TAB>ean_upc_subtypes<TAB>supplement_policy<TAB>itf_subtypes<TAB>itf_min_length<TAB>itf_max_length<TAB>qr_subtypes<TAB>pdf417_subtypes<TAB>databar_subtypes<TAB>databar_read_linked_component<TAB>cap<TAB>absolute_raw_gray_path<LF>
```

Budget 0 means unlimited; otherwise any positive Java `long` millisecond value is
accepted. Mask 1044080 (`0xfee70`) selects all thirteen families; zero requests no
search. Unknown or retired bits reject. Child masks use stable subtype IDs minus one,
and the retail policy uses `EanUpcOptions.SupplementPolicy` IDs 0–4. ITF bounds
are inclusive; the minimum is nonnegative and maximum −1 means unbounded.
The DataBar word is 1 to read linked components or 0 for primary only.
All ten words are validated and echoed in `request_options`, even for disabled
families. Scan/localization cap is 1–128. Supplied mode adds a seventeenth field:
the absolute path to a UTF-8 JSON array of convex quadrilaterals; cap equals
that count (0–128). Image bytes are grayscale with explicit stride. Paths must
be absolute without control characters.

## Public API used by consumers

Import owners and `Region` from `de.firehead.barry`, operation options from
`.input`, family options from `.input.symbologies`, shared enums from
`.symbologies`, and results/details from `.output`. Build DTOs with builders;
only input DTOs also provide `defaults()`.
For example, scan an existing `BufferedImage image` directly:

```java
import de.firehead.barry.ScannerAWT;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;

try (final ScannerAWT scanner = new ScannerAWT()) {
    final ScanOptions options = ScanOptions.builder().budgetMs(5000).build();
    final DecodingResult bounded = scanner.scan(image, options);
    for (final Barcode barcode : bounded.getBarcodes()) {
        System.out.println(barcode.getSymbology().name() + ": "
            + barcode.getText().orElse("<unavailable>"));
    }
    System.out.println("Complete: " + bounded.isComplete() + "; stop: " + bounded.getStopReason());
}
```

`ScannerAWT` works in the existing image coordinate system; it borrows raw
byte-gray samples and uses the documented sRGB/white-alpha/luma conversion for
color. It reuses one scanner owner, not a second platform lifecycle. For a
file, the [image CLI](../examples/java/README.md#pixels-output-and-exit-status)
applies EXIF orientation before scanning.

The default caller-inclusive allocation is `min(2, available CPUs)`. To request
a positive count through the actual available CPU count, use
`new Scanner(ExecutionOptions.builder().maxParticipants(N).build())` with
`ExecutionOptions` from `de.firehead.barry.input`. A larger allocation is not
a speedup guarantee.

Use `Barcode.getSymbology()` and the nonnull `getDetails()` for typed evidence.
`Barcode.getText()` distinguishes unavailable text (`Optional.empty()`) from
available empty text (`Optional.of("")`), in agreement with
`BarcodeDetails.isTextAvailable()`. Code 128/39/93 use `LinearDetails`;
EAN/UPC and ITF have their own typed evidence. Fit error is common to every
family. `ExactPayloadDetails` supplies independent message bytes for Data
Matrix, PDF417 (including Micro), Aztec, MaxiCode, DotCode and Han Xin. DataBar
extra packets retain their own identifiers and bytes. Do not re-encode QR text
or replace literal GS characters with their display escape in stored data.
Geometry-only results contain no decoded text.

Use the [picker](../examples/android/README.md) for still images without
CameraX. If the input really is a live `ImageProxy`, the
[CameraX analyzer](../examples/android/camerax/) supplies CameraX 1.6.2.
Barry's optional `camera-core` compile API is 1.3.4, not an embedded runtime.
The analyzer reuses `ScannerAndroid`, scans a current frame just once,
and closes each delivered proxy in `finally`. Raw coordinates ignore crop,
rotation and mirroring; the app maps the four corners with that analyzed
frame's transform, not the newest preview transform. See the
[library guide](java-library.md) for the gray, AWT and CameraX APIs.

The chosen runtime JAR is optionally an OSGi bundle; do not install multiple
variants. Import the public packages actually used, not `.internal`, and use
the same builders/getters. Close owners before bundle stop/update;
stop/start neither unloads native code nor resets cached loading failures.
Complete native upgrades need a process restart. The
library guide gives versioned `Import-Package` examples. No OSGi or Android
runtime JAR is needed for these plain desktop samples.

## Behavioral checks for the integrated verifier

After library installation, run the Maven package command and all three CLI
self-tests above against the real packaged JAR. Run the independent
[image CLI](../examples/java/README.md#build-and-run-only-this-example)
separately. These instructions do not claim a build or execution outcome.
