# Build an application with Barry

Barry's example code is [MIT-licensed](../LICENSE). Third-party components keep
their own licenses and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

Choose the input you have: an image file, grayscale pixels, or a live camera
frame. The programs below use local Barry artifacts or a Cargo path dependency.
They build independently; none needs a preceding `tools/build.py --target all`,
and none is compiled as part of a product build.

| Application | Acquire for the application | First use |
| --- | --- | --- |
| [Java CLI](java/README.md) / [Swing](../docs/java-samples.md#swing-gui) | Choose one desktop-capable Java runtime and matching POM; install locally with the shared sources and Javadoc. | Open a reusable scanner in try-with-resources. For a `BufferedImage`, use `ScannerAWT.scan`. |
| [Android picker](android/README.md) / [CameraX analyzer](android/camerax/) | Add the selected local `barry-<version>.aar` to Gradle. Only the analyzer needs CameraX; neither Java app needs Prefab to scan. | The picker scans a still. The analyzer uses a serial `ScannerAndroid`, releases each delivered image, and draws on the analyzed frame. |
| [Rust file CLI and frame loop](rust/README.md) | Point Cargo at the [library source](../src/rust/) or an unpacked `.crate`. Do not link a prebuilt `.rlib` as a portable SDK. | Construct `Scanner` on its owner thread. Submit a borrowed gray frame; return owned results and join the worker on shutdown. |
| [Python CLI and live frames](python/README.md) / [Qt](../apps/barry-python-gui/README.md) | Install the `barry-scanner` platform wheel for the Python process. The native scanner is bundled. Only the image adapter needs `[images]`; only Qt needs the GUI distribution. | Open one `NativeScanner` in a context manager. Submit a `GrayFrame`; the live example shows how an `asyncio` client can use a dedicated owner thread. |
| [Browser picker](browser/README.md) / [production app](browser/production/) | Deploy the complete browser package, including both modes, workers, Wasm and notices. Do not bundle just `index.mjs`. | Start with `await createWorkerScanner({execution: 'serial'})`. Await `scanGray`, then `close` at teardown. The production example adds a non-root deployment and opt-in camera. |
| [C](c/README.md) / [C++](cpp/README.md) | Matching host `barry.h`, static archive and ordered link settings from the `rust` product. | Borrow grayscale for a synchronous scan, consume the returned records, then free the owner. |
| [iOS camera scanner](ios/README.md) | The selected static `Barry.xcframework` with its link settings. | Allow camera access on an iPhone or iPad and point the rear camera at a barcode to display its text. |

## Shared scanning conventions

**Submit a checked frame.** Raw calls take unsigned 8-bit grayscale in row
order. Width and height must each be 1–65,535, with at most 100,000,000 pixels.
Byte stride must be at least the width; the required span from the first
submitted pixel is `(height - 1) * stride + width`. The last row needs no
trailing padding. Rust borrows the frame; JNI may copy heap arrays, Python
snapshots mutable inputs, and browser workers snapshot accepted input. Keep
the producer stable for the binding's documented input lifetime. Results own
their geometry, payload bytes and metadata across scanner reuse and close.

**Set the search scope.** Scan and Find Regions default to Unlimited, a region
cap of 32 and all supported families and subtypes. Linked DataBar reading is
on by default. A finite request uses one original monotonic deadline through
validation, waits and independent result construction. Explicit native
participant limits include the caller; Auto uses `min(2, available CPUs)`.
Native handles in the same loaded library share one recognition owner, which
occupies the parked caller's participant slot. Helpers measure pixels and
geometry without decoding. Concurrent requests wait under their original
deadlines and may expire before recognition starts. Each Wasm module uses
its own owner.

**Keep the coordinate system.** Fitted polygons are unclipped in the
submitted raster's coordinates; integer bounds are clipped with exclusive
right and bottom edges. For a crop, add its pixel origin, not its byte offset.
Find Regions returns geometry, not payloads. Pass its quads or external corners
to supplied decoding on the **same pixels** and coordinate system, with a
separate budget. Only successful reads are returned, not one answer per proposal.

**Read the records before checking completion.** A deadline or limit can
leave useful reads. A completed empty result means the requested work finished
without a read; an incomplete empty result means it stopped early. Neither
proves barcode absence. Keep counted payload bytes apart from optional text:
unavailable text is not empty text, and encoding QR text does not recover the
original segment bytes. Keep separate DataBar transmissions separate from text.

**Reuse the owner and bound live work.** Submit one frame per call and draw
only on the analyzed frame with its matching transform and settings. Drop a
stale preview or defer a batch job when admission is full; do not silently lose
batch work. Fix invalid inputs and reuse a healthy owner. Fix deployment
mismatches before opening another owner; do not automatically replay a terminal
failure. Stop admitting work and drain before closing.

The desktop file CLIs normalize and scan one PNG/JPEG. Usage errors exit 2,
input/library errors exit 1, and a returned result (even partial or empty) exits 0.

[Shared C/C++ support](common/README.md) is sample-only. Regression/protocol/
self-test consumers instead live in [tools/consumers](../tools/consumers/README.md)
and remain authenticated build tooling, not teaching examples. Full build
prerequisites, offline provisioning and platform/legal limits are in
[native-build](../docs/native-build.md).
