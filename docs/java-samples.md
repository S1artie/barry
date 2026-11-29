# Standalone Java samples

For a first scan, start with the [one-image Java CLI](../examples/java/README.md)
or the [Android still-image picker](../examples/android/README.md). The
[CameraX example](../examples/android/camerax/) is a separate live analyzer;
the picker needs neither CameraX nor a camera permission.

Swing and the protocol regression consumer below both depend on
`de.firehead.barry:barry-all` at their own Maven project version. Install the
supplied runtime for that release with its matching POM and common source/Javadoc
JARs as shown in the [Java library guide](java-library.md#build-and-install);
no Rust, JNI build, checkout library or native-path override is needed. Use a repository with
the sample's Maven plugins already available for offline builds. Each sample
carries the MIT license; the runtime retains its native notices. The samples
target Java 8; Swing needs a desktop JRE. JDK 17+ is used to build them.

Run the following from the project root, selecting the same local repository
used to install Barry (default `~/.m2/repository`). If you only have a delivered
JAR/POM pair and the matching sample sources, set `BARRY_VERSION` to the direct
`<version>` from the supplied POM instead of invoking the source version tool.

```sh
export BARRY_MAVEN_REPOSITORY="${BARRY_MAVEN_REPOSITORY:-$HOME/.m2/repository}"
BARRY_VERSION=$(.venv/bin/python tools/release_version.py check)
```

## Swing GUI

```sh
mvn -o -Dmaven.repo.local="$BARRY_MAVEN_REPOSITORY" -f apps/barry-java-gui/pom.xml clean package
java -jar "apps/barry-java-gui/target/barry-java-gui-$BARRY_VERSION.jar" /absolute/path/image.png
```

The optional positional image is opened, **not analyzed**. Open/normalize runs outside the event thread. Select **Detect** for decoding or **Find Regions** for geometry only. Each action has independent Unlimited (default) / finite positive `long` millisecond controls and a 1..128 cap (default 32). The spinner's `Long.MAX_VALUE` ceiling is a GUI representation bound, not a 1000 ms library limit. Finite calls can overrun their budget and return partial records; neither complete nor an empty result proves image-wide recall.

The header shows the packaged Barry library version. **Scanner** displays the
image with fitted overlays and a read-only summary of decoded symbology and
text, distinguishing empty text from unavailable text. **Results** shows the
current formatted records and **Copy exact text** choices without the image.
Switching views does not create a history.

The GUI offers all twelve supported families, with all selected by default, and uses the conservative automatic
caller-inclusive allocation `min(2, available CPUs)`. Applications needing an
explicit allocation can construct `new Scanner(ExecutionOptions.builder().maxParticipants(N).build())`
(`ExecutionOptions` is in `de.firehead.barry.input`) for any positive `N` through
the actual available CPU count; larger allocations are
opt-in, not a speedup guarantee.

**Read linked component** is checked by default in GS1 DataBar settings. Clear
it to detect valid linked primaries only; the seven subtype choices and
Find Regions behavior do not change.

Copy the sample JAR and its sibling `target/lib/` directory together to any
directory, then run `java -jar "barry-java-gui-$BARRY_VERSION.jar"`. The
manifest classpath selects `lib/barry-all-$BARRY_VERSION.jar`; that library
extracts and verifies the one process-compatible JNI library. No checkout is
needed. On JDKs requiring native-access authorization, add
`--enable-native-access=ALL-UNNAMED` before
`-jar` (not a Java8 flag).

The GUI main class is `de.firehead.barry.gui.BarryGui`. The integrated offline
entrypoint is `.venv/bin/python tools/build.py --target java-gui`; it installs
the current complete library before building the sample (and reuses it in `all`).
Run the published output with
`java -jar dist/java-gui/barry-java-gui.jar [IMAGE]`, keeping the exact
`lib/barry-all-<version>.jar` named by its manifest beside it.

This is a separate sample, not another required runtime JAR or a replacement
for the Python/Qt application under `dist/desktop/`.

### Image boundary

Only the first frame/page is read using an installed JRE ImageIO reader. PNG, JPEG, GIF, BMP and other support depend on the actual JRE/plugins; unsupported decoding produces an explicit error, not a resized substitute. TIFF is available only with an appropriate reader. This sample does not claim parity with Python/Pillow for high-depth, palette or CMYK conversion: `BufferedImage.getRGB` explicitly defines the ImageIO color model's default-sRGB 8-bit conversion.

The orientation selector defaults to EXIF IFD0 orientation from JPEG APP1, classic TIFF or PNG eXIf; absent orientation is 1. Values 1..8 explicitly override it, including mirror/transposed cases. Malformed or unsupported EXIF fails actionably rather than silently guessing. Alpha is composed over white per channel as `(channel*alpha + 255*(255-alpha) + 127)/255`, then grayscale is `(299*R + 587*G + 114*B + 500)/1000`, all integer arithmetic. No `TYPE_BYTE_GRAY` color conversion, scaling or thumbnailing enters inference. The displayed RGB pixels replicate those exact grayscale bytes. Fit/100% affect display only.

Fitted native quadrilaterals are painted with the very same transform as their analyzed normalized image; bounding boxes are descriptive, not replacement geometry. In Results, text is selectable in literal and control-escaped forms. The presenter uses `Barcode.getSymbology()` enum identity and dispatches on its
nonnull `getDetails()`. `Barcode.getText()` distinguishes unavailable text
(`Optional.empty()`) from available empty text (`Optional.of("")`), in agreement
with `BarcodeDetails.isTextAvailable()`. Code 128/39/93 use `LinearDetails`;
EAN/UPC and ITF have their own typed evidence. Fit error is common to every
family. `ExactPayloadDetails` supplies independent message bytes for Data
Matrix, PDF417 (including Micro), Aztec, MaxiCode, DotCode and Han Xin. DataBar extra
packets retain their own identifiers and bytes. Do not re-encode QR text, or
replace literal GS characters with their display escape in stored data.
Geometry-only results contain no decoded text. API elapsed, localization
elapsed, worker-call elapsed, completion and stop reason are distinct;
worker-call timing excludes initialization, normalization and queue wait.

### Ownership and cancellation

One persistent background thread lazily constructs one public `Scanner` on the first explicit action, reuses it, serializes calls and finally closes it. There is one active request and at most the newest pending request. Source changes, orientation/options changes, Cancel and close immediately clear old output and invalidate delivery, including replies already queued on the event thread. Cancelling does not interrupt JNI, release an active owner or convert one operation into another. Closing drains asynchronously before release; an Unlimited operation may keep the closing window/process alive until it finishes. Initialization/native failures remain visible while image browsing stays usable; there is no fallback decoder.

Entering Results also retires pending replies, without clearing output that
was already accepted. Returning to Scanner restarts an image read or explicit
operation only if it was outstanding when you switched. It does not rerun
completed work.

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
CLI JAR, just as for Swing. `--ready` advertises ABI16/JNI12/options6/protocol11
and the complete thirteen-family Java capability. Renaming the consumer JAR
does not change its manifest-relative dependency filename.

Use `;` rather than `:` as the classpath separator on Windows. This is a separate regression artifact, not an extra runtime library dependency. The same current-JDK native-access note applies.

The LF-delimited UTF-8 transport is protocol10. Default mode scans, `--localize`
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
For example, an existing `BufferedImage image` can be scanned without the GUI's
file/EXIF normalization:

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
color. The Swing sample intentionally retains its explicit ImageIO/EXIF
normalization pipeline so its displayed grayscale and result coordinates agree.
Both use one reusable scanner owner, not a second platform lifecycle.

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

No build or execution outcome is claimed by this document. Run the two Maven package commands above after library installation. GUI unit sources cover all eight orientation goldens, alpha/integer luma, ImageIO pixels/unsupported formats, linear-only evidence, available-empty QR, binary/control-text and PDF ECI/Macro presentation and deterministic scheduling (lazy/reused owner, lossless `Long.MAX_VALUE` queued budget, latest-pending replacement, already-queued stale reply rejection and drain-before-close). The scheduling and presentation controls are not substitutes for native acceptance; run all three CLI selftests against the real packaged JAR.

For the Swing smoke, launch from an isolated directory with only the sample JAR
and `lib/`. Verify the persistent version, then open a known linear control and
a binary Data Matrix or PDF417 control. Check that opening does not initialize
the scanner or start inference. In **Scanner**, exercise **Detect** and **Find
Regions** independently and inspect fitted polygons and the decoded text
summary. In **Results**, verify that linear votes/scanlines, binary bytes and
ECI/Macro metadata appear only for matching records, and inspect the selectable
output and available **Copy exact text** choices. Switch to Results during work
and verify it does not receive a late reply; return to Scanner to resume the
outstanding action. Change the image or settings, cancel, and close during
Unlimited work to check that no stale geometry appears and the UI does not
synchronously wait for the native thread. Exercise a missing or unsupported
image separately from a packaged-native initialization error.
