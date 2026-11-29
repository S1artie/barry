# Barry Workbench for Flutter

Barry's app code is [MIT-licensed](../../LICENSE). Bundled dependencies and the
[Barry logo](../barry-flutter-common/NOTICE-BarryLogo) retain their own terms.

[Barry on GitHub](https://github.com/S1artie/barry)

[Give this app a test drive immediately - no download required, just a modern browser!](https://s1artie.github.io/barry/workbench/)

Inspect still images and live camera frames with the public Barry Dart API.
The workbench runs on macOS, Linux, Windows and in browsers. It reads PNG and
JPEG, including EXIF orientation, and never uploads an image, frame or payload.
The **Offline licenses** button opens complete local notices by shipped
component, including a separate brand grant and Flutter's unmodified SDK
aggregate. Select a component to read or copy its complete text. The notice
bundle is not redistribution clearance.

## Build and run locally

Use Flutter **3.50.0 or later** and either assemble Barry on a supported producer
(`python tools/build.py --target flutter` from the public project root), or
obtain a complete, intact copy of its `dist/flutter` package. The apps consume
that package, not `src/flutter`. For an opt-in build from the project root:

```sh
python tools/flutter_apps.py --platform macos --flutter /path/to/flutter/bin/flutter
python tools/flutter_apps.py --platform web-wasm --base-href /lab/scanner/
```

Choose `macos`, `linux`, or `windows` on the matching desktop host; use `web`
for the JavaScript browser build or `web-wasm` for the Wasm build. Set
`BARRY_FLUTTER` or put the selected Flutter on `PATH` when omitting `--flutter`.
An intact package elsewhere can be passed as `--package DIR`. The tool resolves
locked dependencies offline, never builds Barry, and prints the fresh output path.
Keep the entire desktop bundle or browser site together.

For direct IDE development, keep the assembled package at `dist/flutter`.
Explicitly install the Flutter/platform toolchain and provision the SDK artifacts
and pub cache first (for example, `flutter doctor`, `flutter precache --macos`,
and an online `flutter pub get --enforce-lockfile` in the app on a setup host).
Then, in this app directory:

```sh
flutter pub get --offline --enforce-lockfile
cd ../..
python tools/flutter_app_notices.py --app-dir apps/barry-flutter-gui --package dist/flutter --platform macos
cd apps/barry-flutter-gui
flutter run -d macos --no-pub
```

The build wrapper supplies the packaged Barry version shown in the header.
For a direct `flutter run`, add `--dart-define=BARRY_LIBRARY_VERSION=<version>`
using the version from `dist/flutter/pubspec.yaml`.

Use the matching notice platform and Flutter device instead of `macos` where
appropriate. macOS targets 12+; allow camera access under Privacy & Security.
Linux needs glibc, Flutter's native build prerequisites, the GStreamer core and
base-plugin development libraries (including `app` and `video`), V4L2 runtime
plugins and access to the camera device. Windows needs the matching Visual
Studio C++ desktop toolchain, Media Foundation and camera privacy permission.

For a direct browser run, assemble notices for `web` (or `web-wasm`) and compile
the local still-image worker once from the app directory using the selected SDK:

```sh
/path/to/flutter/bin/dart compile js tool/still_worker.dart -o web/still_worker.js
flutter run -d chrome --no-pub
```

On Windows, invoke the SDK's `dart.bat`. The build wrapper prepares the worker
for both browser compilers. Serve a release site at its configured base URL
from HTTPS or loopback, preserving all paths and serving `.js`/`.mjs` as
JavaScript and `.wasm` as `application/wasm`. Do not rewrite missing assets to
`index.html`. Camera capture requires a secure context, permission and a browser
with video frame callbacks. File input works without a camera.

## Walk through a scan

The desktop app opens at a nominal 1160 × 780. On a wide window, **Scanner**
uses the main canvas for the analyzed frame and the right panel for the
unannotated source, scan statistics, and a read-only summary of each barcode's
symbology and text. Smaller windows and enlarged text stack these panels.
**Fit** and **100%** change only the analyzed view. **History** uses the full
content area for result details, without a preview. Both modes use the same header.

1. Choose **Open Images** and select a PNG or JPEG of a known barcode. You can
   select multiple files and use the previous and next arrows. The normalized source
   appears with no recognition results until you start an operation.
2. Choose **Detect** to see a short text summary. Switch to **History** and open
   the numbered result for full text, typed details, separately counted scanner
   bytes (when provided), and copy actions. Text unavailable and empty text
   are different; a binary-only result cannot be copied as text. Nothing interprets
   the barcode as an action or link.
3. Return to **Scanner** and choose **Find Regions**. Choose **Bounds** to see
   numbered candidate rectangles; their numbers match entries in **History**.
   In **Scanner**, choose **Decode found regions** to decode that exact list
   on the same source image.
4. To try live analysis, choose a device and **Start camera**. Detect starts
   automatically when a format is enabled; **Find Regions** can replace it.
   **Freeze** pins the next available
   camera pixels and switches to single-operation mode. Only the separate
   **Analyzed frame** carries overlays. It keeps the last rendered pixels and
   their results together while the next frame is processed. The image and
   result count use the same camera frame number; the live preview can already
   be showing a different scene. **Resume** returns to an unannotated live
   preview until you start another operation.
   In the browser, the selected track handles continuous autofocus if available.
   If only single-shot autofocus works, the Workbench requests it again three
   seconds after each successful request. A track with neither mode keeps
   its browser defaults. This does not guarantee focus at every distance.
5. **Formats and limits** trails the analysis actions (on its own line when the
   analysis column is narrow or text is enlarged). It applies typed families and
   subtypes. Uncheck **Read linked component** under GS1 DataBar to read only
   the primary of linked symbols. The **Camera deadline** defaults to 200 ms
   and the **Still image deadline** to 1000 ms, including frozen frames.
   Both sliders use 50–1000 ms in 50 ms steps. **Expert Configuration**
   exposes Detect and Find Regions caps and optional Find Regions and supplied
   decode budgets: blank inherits the source deadline; `0` is Unlimited.
   Supplied decode uses the exact Find Regions list without relocalizing.
   **Apply** updates the current session and clears analysis when settings change;
   choose an operation again to resume scanning. The **Cancel** analysis button
   immediately discards pending results without closing the camera; an already
   submitted call drains asynchronously. **Stop camera** releases the device.
   Choose **None** for clean pixels, **Bounds** for bounding rectangles, or
   **Decodes** for decoded polygons. These choices are mutually exclusive;
   selecting the active overlay again turns it off.
   Choose **100%** and drag to inspect original size.
   Both display modes keep overlays legible. The first 100% view of a still
   centers the first decoded barcode when possible; later scans of the same
   image preserve the inspection position.
6. **History** shows the current result even when **Keep history** is off.
   **Keep history** is checked by default. The Workbench retains decoded barcodes
   across scans and source changes, counting each typed payload once per scan.
   Uncheck to pause recording without deleting entries. Click **Clear history**
   (the trash button) once to remove retained entries without changing the
   current result or recording setting. History lasts only for the current
   Workbench session. Switching to **History** releases an active camera.
   Returning to **Scanner** restores the previously selected operation. Frozen
   pixels remain usable without a camera; **Resume** reconnects the live preview.

Partial results retain their data and report the actual deadline, region cap,
or work limit. Each result reports the API's time and execution statistics.

## Where to start in the source

- [`workbench.dart`](lib/workbench.dart) is the controller. It opens one
  `BarryScanner` lazily, admits at most one scan, calls `scanGray`,
  `findRegionsGray` or `decodeRegionsGray`, and drains before closing the owner.
  Each accepted result owns its association with the admitted `GrayFrame`.
- [`capture.dart`](lib/capture.dart) selects a native or browser adapter. It
  offers a synchronous read closure so idle or busy frames can be discarded
  even before conversion or browser canvas readback. The preview is not an
  analysis coordinate system.
- [`still.dart`](lib/still.dart) normalizes the first raster once, off the UI
  isolate on desktop and in a local worker on the web. Decoding out-of-bounds
  raster dimensions is rejected; alpha is composited over white before Gray8.
- [`workbench_screen.dart`](lib/workbench_screen.dart) connects the real
  multi-image picker and renders source, exact analyzed frame and results.

**Troubleshooting:** If selecting a valid image on a nested browser site says
the still worker cannot load, check that `still_worker.js` is present under
that base (for example `/lab/scanner/still_worker.js`) and returned as
JavaScript rather than an HTML fallback. If the file itself is corrupt, the
workbench clears old output and leaves **Open Images** available. For a denied
camera, grant permission in the browser or OS and use **Refresh cameras** and
**Start camera**; no permission prompt is required to open a file.
