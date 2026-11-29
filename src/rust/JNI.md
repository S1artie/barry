# JNI bridge v12 / C ABI16

Build the existing `barry` crate with `--features c-abi,jni`. The same shared
library exports `barry_abi_version()` and
`Java_de_firehead_barry_internal_NativeBridge_*`. JNI uses only the VM-supplied
function table through `jni-sys = 0.3.1`; there is no invocation API or linked
`libjvm`. C and Python can load these exact shared-library bytes without Java.
Wasm does not compile the JNI dependency/module. iOS uses only `c-abi` static
archives and is distributed separately from the Java JAR.

Every maintained Java owner supports thirteen families (mask `0xfee70`).
Each operation accepts an optional typed Java selection. Absence uses all families
and their defaults; an explicit empty set requests no search. An enabled family
with an explicitly empty subtype set keeps its bit and requests no subtype work.
DataBar reads a linked component by default. Primary-only requests still return
valid linked primaries as `LINKED_UNREAD`; they do not change structural localization.

## PDF result transport

`de.firehead.barry.output.Pdf417Details` owns exact bytes, strict text availability, full/Compact/Micro
variant, rows/columns, correction level/parity/count, ordered ECI controls,
reader initialization and optional Macro metadata. `Barcode.getSymbology()` returns
`de.firehead.barry.symbologies.Symbology.PDF417` for all three variants. Binary-only
text is absent but available empty text is present. Macro file IDs retain decimal
triplets/leading zeros; optional fields remain raw codewords, not reassembly.

The callback contains nullable PDF integers and a nullable Macro file-ID string.
The JNI payload byte array is specific to the decoded family.
The13-integer PDF prefix is:

|Index|Value|
|---|---|
|0|has_text (0/1)|
|1|variant (1 full,2 Compact,3 Micro)|
|2,3|logical rows/data-codeword columns|
|4|correction level; -1 for Micro|
|5,6|parity/corrected codewords|
|7|last charset927 assignment; -1 absent|
|8|reader initialization (0/1)|
|9,10|Macro segment index (-1 absent)/last flag|
|11,12|ECI count/optional-word count|

Ordered `(byte offset, control, assignment)` triples follow, then raw optional
Macro words. The Java-managed array has exactly13+3*ECI_count+optional_count
integers, filled directly with bounded96-integer conversion scratch. No packet
is allocated for non-PDF records. Macro strings are null when absent. Java's
public builders snapshot caller arrays on each build; the package-private JNI
adapter consumes exclusive callback storage. All conversion remains within the
original public-call deadline. ABI16/JNI12/options6 must match before use.

## Han Xin result transport

The nullable Han Xin integer packet is present only for `HAN_XIN`. Its six
integers are text availability, version, level, mask, changed payload codewords
and GS1 flag; ordered `(byte offset, assignment)` pairs follow. The separate
callback byte array contains the exact message. `HanXinDetails` keeps repeated
and trailing ECI offsets and cannot alias JNI callback storage.

## Owners and threading

`Scanner` and `RegionDecoder` are separate root-package `AutoCloseable` owners.
Operation options live in `.input`, family options in `.input.symbologies`, and
result snapshots, stop reasons and details in `.output`. Family and subtype enums
live in `.symbologies`; shared `Region` stays in the root package.
`RegionDecoder` constructs only the standalone Rust decoder, not CNN state.
Construction and native extraction are outside operation budgets. Use explicit close:

```java
import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.DecodingResult;

try (final Scanner scanner = new Scanner()) {
    final ScanOptions options = ScanOptions.builder().budgetMs(5000L).build();
    final DecodingResult result = scanner.scanGray(grayBytes, width, height, stride, options);
}
```

Each Java owner serializes validation, calls, output finalization and idempotent
close on its monitor. Different owners can execute independently. JNI keeps an
opaque monotonically allocated handle registry, not a public native pointer;
closed/stale handles are rejected before access. There is no GC finalizer or
unload scheme that can race active work. `ScannerAWT` and `ScannerAndroid` are
final subclasses sharing this same scanner monitor/handle, not additional native
owners. AWT uses existing image coordinates; Android scans full raw
`ImageProxy` dimensions, ignores crop/rotation, never closes the proxy and
preserves plane buffer state. Adapter conversion consumes the original entry
clock. Core classes have no Android/CameraX runtime requirement.

The existing native core deliberately enforces creator-thread ownership. Each
JNI owner therefore owns one persistent **transport coordinator thread**, with
one bounded request slot. That thread creates, operates and destroys the core.
The coordinator is the algorithm's owner/calling participant; the blocked Java
thread does not do algorithm work. Automatic allocation uses
`min(2, available CPUs)`; an explicit positive limit can use all available CPUs.
Owners share the native process pool, with private mutable scratch and a bounded
per-image allocation. The transport coordinator has its own OS stack and bounded
channel state, not another CNN or explicit image copy. Close drains/unregisters
that owner; the last registration joins the shared helpers. No Java callback,
`JNIEnv` or Java reference crosses into native workers. Only the JNI calling
thread builds Java objects.

An operation reply occurs after native borrowed work has drained. Close stops
admission, drains admitted work and joins the coordinator before returning. Rust
panics are caught, the failed owner is drained/dropped, and subsequent operations
reject the poisoned owner. JNI allocation or Java result-conversion failure also
poisons/drains that owner while preserving a pending Java exception. Independent
owners remain usable. This is panic containment, not recovery from arbitrary
native process corruption, invalid foreign pointers or process-level OOM.

## Image windows

All operations retain the `byte[]` API and provide direct `ByteBuffer` overloads.
Buffers use the current `position()`/`remaining()` window, including sliced and
read-only direct views. Position, limit and input bytes remain unchanged.
The public core grayscale overloads reject non-direct buffers, never silently
copying them. Internal offset-aware byte-array calls let platform adapters borrow
validated nonzero array windows without changing JNI descriptors. Android YUV Y
can borrow direct or accessible heap windows; inaccessible heap Y copies visible
rows, while RGBA converts R,G,B,A into reusable grayscale scratch. Callers must not mutate
or release the input or change its buffer window until the synchronous call
returns. The library retains no pixels after return.

`GetByteArrayElements` acquires arrays once, with guaranteed `JNI_ABORT` release
on successful return, validation/conversion error or unwind. The VM may pin or
copy: the byte-array API does **not** promise zero-copy. There is no long JNI
critical region and no explicit second native frame copy. Direct buffers borrow
`GetDirectBufferAddress` with checked offset/capacity arithmetic. Native workers
drain before release; release precedes Java result allocation where possible.

Dimensions must be positive, at most 65535 per axis and 100 million pixels;
stride must cover width. The required extent is `(height - 1) * stride + width`,
so final-row padding is unnecessary. Supplied geometry accepts zero to128finite
nondegenerate convex quadrilaterals, canonicalizes either winding, and ignores
bounds as inference hints. Localization time is always zero for supplied decode.

## Clocks and snapshots

Every public entry captures `System.nanoTime()` **before** validation and monitor
acquisition. JNI samples native monotonic time followed by Java elapsed time,
then conservatively subtracts that elapsed duration to correlate into the native
clock domain. Unrelated epochs are never compared. The unchanged correlated
entry reaches the original-entry Rust methods; queue wait, acquisition and native
work cannot restart or round up a remaining budget. Native result snapshot conversion and
final Java immutable-list construction stay inside the original call window.
Defaults remain unlimited/32 regions/all twelve supported families. Explicit Java
budgets are positive `long` milliseconds, without a 1000 ms production ceiling;
region limits remain 1–128. Per-call selection rejects unsupported requests
before family-specific work. Valid1ms calls validate every input before returning
an empty deadline partial. Actual overruns remain visible; localization reports
active-work wall-time union, not queue time or summed parallel CPU durations.

JNI converts counted Rust UTF-8 strings into counted UTF-16 with `NewString`,
never `NewStringUTF`. Interior NUL, non-BMP characters, linear Latin1/control
text, exact binary Data Matrix payloads and independent `isTextAvailable()` survive.
Metadata, geometry, evidence and stop reasons pass through shared Java value
validation. Each `Barcode` carries one matching typed details value.
Linear, retail, ITF and DataBar details retain relevant physical scanline
evidence. Matrix-family callback sentinels (1/0) are validated before being
discarded; protocol11 serialization reconstructs them where required.
QR text does not promise exact original QR byte segments. Arrays are defensively copied and lists
are immutable; retained results survive later calls and close. Local JNI frames
bound conversion references per record. Partial conversions never become empty
successful results.

Package-private `output.NativeOutput` implements the matching JNI12
`NativeBridge.ResultSink` callback through `internal.NativeResultAssembly`.
`DecodingResult` registers its classloader-local supplier without loading native
resources; owners initialize it before creating handles, outside operation budgets.
The input selection registers access to its immutable cached ten-word JNI12
projection through `internal.SelectionWords`. Raw11 retains all ten original
validated words, including the dormant DataBar linked-component word (0 or 1);
the public set contains only enabled family options. Each operation dispatches
those same words to JNI and its result sink. The sink invokes package-private
`Builder.fromNative` adapters without allocating builders, reflecting on fields
or exposing wire constructors.
Result list copying precedes the final clock sample. Public result builders
retain caller-supplied facts, and DTO construction remains Java-only.

## Integration checks (run by the integration owner)

```sh
cargo test -p barry --features c-abi,jni
cargo build -p barry --release --features c-abi,jni
mvn -f src/java/pom.xml clean verify install \
  -Dbarry.native.release=/absolute/path/to/sealed/eight-platform-release
```

`ImageBoundaryTest`, `LifecycleBoundaryTest` and `BridgeBoundaryTest` exercise
real JNI borrowing, direct decode/localization/supplied calls, original-entry
monitor wait, close/reuse, native-window validation and pending conversion
exceptions/poison. `OwnedMetadataBoundaryTest` exercises the four independent
long/NUL/byte-only/non-BMP controls through both array and direct JNI supplied
decoding and retained snapshots. `SupportedFormatsTest` is the integration-maintained
retained eleven-format fixture suite, supplemented by all13 generated controls and PDF metadata boundary tests. The Rust JNI tests cover contained native unwind, drain, poison,
independent ownership and cross-thread transport. These commands are instructions,
not claims that checks have run. Foreign binary audits and compatible runtime
acceptance remain separate from a successful host test.
