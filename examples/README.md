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
| [iOS picker](ios/README.md) | The selected static `Barry.xcframework` with its link settings. | Scan the selected local still image; no camera access is required. |

The desktop **file CLIs** take one PNG/JPEG `IMAGE`, normalize it and scan
once. Usage errors exit 2, input/library errors exit 1, and a returned result
(even partial or empty) exits 0. Find is a different operation: it returns
geometry without payloads. Pass those quads to a decoder on the **same frame**
for a separate budget; the returned list contains successful reads, not one
answer per proposal. Coordinates are local to the submitted raster, which can
differ across codecs. Camera overlays also need the captured frame's transform.

Keep returned records even if the call stopped at a deadline or limit. A
completed empty result and an incomplete empty result convey different facts;
neither proves barcode absence. Handle binary-only reads without fabricating
text, preserve available empty text, and retain any DataBar transmissions
separately. When stopping a live application, reject new work and drain before
freeing the owner. Closing is not permission to redraw an old result on a new frame.

[Shared C/C++ support](common/README.md) is sample-only. Regression/protocol/
self-test consumers instead live in [tools/consumers](../tools/consumers/README.md)
and remain authenticated build tooling, not teaching examples. Full build
prerequisites, offline provisioning and platform/legal limits are in
[native-build](../docs/native-build.md).
