<!-- MIT License - see the LICENSE file in the package for details. -->
<!-- SPDX-License-Identifier: MIT -->
<!-- Copyright (c) 2026 Barry contributors -->
# Barry barcode scanner for browsers

`@slartie/barry` runs Barry's Rust barcode engine in WebAssembly. Scan local
images, live camera frames, or grayscale pixels from your own pipeline. The
package runs in the browser: no image upload, decoding server, API key, or
runtime dependencies from npm. [Try the browser demo](https://s1artie.github.io/barry/).

- Read multiple barcodes, of the same or different families, in one image.
- Read rotated and tilted symbols and tolerate some blur, noise, and distortion.
  Results and latency depend on the input, browser, device, and search settings.
- Get decoded text, exact bytes where supported, format metadata, and the
  quadrilateral of each read. You can also find candidate regions without decoding.
- Keep recognition off the UI thread with the default serial worker. Opt into
  a threaded deployment when measurements on your target devices justify it.

## Supported symbologies

Use the family names in `symbologies.enabled` and in result handling.
`supportedSymbologies` lists the families available in the installed package.

| Family name | Supported formats |
| --- | --- |
| `EAN_UPC` | EAN-13, EAN-8, UPC-A, UPC-E; optional 2- and 5-digit supplements |
| `CODE_128` | Code 128 |
| `CODE_39` | Code 39 |
| `CODE_93` | Code 93 |
| `ITF` | Interleaved 2 of 5, IATA 2 of 5, ITF-14 |
| `GS1_DATABAR` | Omnidirectional, Truncated, Stacked, Stacked Omnidirectional, Limited, Expanded, Expanded Stacked; linked CC-A and CC-B Basic Channel |
| `QR_CODE` | Model 1 (versions 1–14), Model 2 (versions 1–40), Micro QR (M1–M4) |
| `DATA_MATRIX` | ECC200, standard square and rectangular sizes |
| `PDF417` | Full, Compact, MicroPDF417 |
| `AZTEC` | Compact and Full-Range, not Aztec Runes |
| `MAXICODE` | Modes 2–6 |
| `DOTCODE` | AIM DotCode |
| `HAN_XIN` | Han Xin Code interoperability profile; excludes adaptive Unicode and compacted URI |

See the [format reference](https://github.com/S1artie/barry/blob/main/docs/barcode-formats.md)
for coverage limits and format-specific behavior. Support does not guarantee a
read from every image or imply conformance with every mode of a specification.

## Install and serve

A modern browser needs ES modules, module workers, `crypto.randomUUID()`, and
WebAssembly SIMD (`simd128`). Use HTTPS or loopback HTTP, not `file://`. The
camera example also needs `getUserMedia`, a camera, and user permission. Node
and npm are installation tools, not the browser runtime.

**Extracted SDK:** start with the supplied `examples/README.md` beside the
`wasm/` directory. It serves the included image, camera and TypeScript examples
without downloading a package. Its **Restart scanner** button replaces a
failed worker in the same mode. It never replays the failed frame or resumes
camera access automatically. To run the snippets below instead, create
`public/barry/` and copy **the contents of `wasm/`** into it, then use the
same Python server command below.

**npm installation** (when not using the extracted SDK):

```sh
npm install @slartie/barry
mkdir -p public/barry
cp -R node_modules/@slartie/barry/. public/barry/
python3 -m http.server 8000 --bind 127.0.0.1 --directory public
```

Serve the **whole package** with relative paths intact. `index.mjs` loads
other JavaScript modules, a worker, and the Wasm files by URL. Copying or
bundling just the entry module is not enough. For the examples below, save
the indicated files in `public/` alongside `barry/`.

## Scan an image file

Barry takes grayscale pixels, not a `File`, `ImageBitmap`, or RGBA array. In
`pixels.mjs`, convert a canvas to one unsigned byte per pixel. The camera
example reuses this helper and its grayscale buffer.

```js
// pixels.mjs
export function grayPixels(ctx, width, height, gray = new Uint8Array(width * height)) {
  const {data} = ctx.getImageData(0, 0, width, height);
  for (let i = 0, j = 0; i < gray.length; i++, j += 4) {
    gray[i] = Math.floor((299 * data[j] + 587 * data[j + 1] + 114 * data[j + 2] + 500) / 1000);
  }
  return gray;
}
```

Save this as `image.html` and save `results.mjs` from [Interpret the results](#interpret-the-results).
Open <http://127.0.0.1:8000/image.html>, select a browser-supported image such
as PNG or JPEG, and click **Scan**. The bitmap uses image orientation, and the
canvas composites transparent pixels over white before conversion.

```html
<!doctype html>
<meta charset="utf-8">
<title>Scan an image with Barry</title>
<form>
  <label>Image <input type="file" accept="image/*" required></label>
  <button>Scan</button>
</form>
<p id="status" role="status"></p>
<pre id="reads"></pre>
<script type="module">
import {createWorkerScanner} from './barry/index.mjs';
import {grayPixels} from './pixels.mjs';
import {renderResult} from './results.mjs';

const form = document.querySelector('form');
const file = form.querySelector('input');
const button = form.querySelector('button');
const status = document.querySelector('#status');
const reads = document.querySelector('#reads');

async function readImage(file) {
  const bitmap = await createImageBitmap(file, {imageOrientation: 'from-image'});
  try {
    const {width, height} = bitmap;
    if (width > 65535 || height > 65535 || width * height > 100_000_000) {
      throw new Error('Image exceeds Barry’s dimension limits.');
    }
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas 2D is unavailable.');
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0);
    return {gray: grayPixels(ctx, width, height), width, height};
  } finally {
    bitmap.close();
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (button.disabled || !file.files[0]) return;
  file.disabled = button.disabled = true;
  status.textContent = 'Scanning…';
  reads.textContent = '';
  let scanner;
  try {
    const {gray, width, height} = await readImage(file.files[0]);
    scanner = await createWorkerScanner({execution: 'serial'});
    const result = await scanner.scanGray(gray, width, height, width);
    renderResult(result, status, reads);
  } catch (error) {
    status.textContent = `Scan failed: ${error.message}`;
  } finally {
    await scanner?.close().catch(console.error);
    file.disabled = button.disabled = false;
  }
});
</script>
```

For many images, open the worker once, scan sequentially, and close it when
finished. If loading an image from a remote URL instead of a local file, the
image server must permit CORS for canvas pixel reads.

## Scan a live camera

Save this as `camera.html` beside `pixels.mjs` and `results.mjs`. Open
<http://127.0.0.1:8000/camera.html> and click **Start camera**. The browser asks
for permission; `facingMode: {ideal: 'environment'}` prefers a rear camera
without requiring one. The example scans at most one frame at a time, skips
repeated frames, and scales its analysis image to at most 1280 pixels on the
long side. Every result replaces the previous frame, even when empty.

```html
<!doctype html>
<meta charset="utf-8">
<title>Scan a camera with Barry</title>
<button id="start">Start camera</button>
<button id="stop" disabled>Stop camera</button>
<p id="status"></p>
<video autoplay muted playsinline width="480"></video>
<pre id="reads"></pre>
<script type="module">
import {createWorkerScanner} from './barry/index.mjs';
import {grayPixels} from './pixels.mjs';
import {renderResult} from './results.mjs';

const startButton = document.querySelector('#start');
const stopButton = document.querySelector('#stop');
const video = document.querySelector('video');
const status = document.querySelector('#status');
const reads = document.querySelector('#reads');
const canvas = document.createElement('canvas');
const ctx = canvas.getContext('2d', {alpha: false, willReadFrequently: true});
let session;

function stopTracks(stream) {
  stream?.getTracks().forEach(track => track.stop());
}

function stop(message = 'Camera stopped.') {
  const old = session;
  if (!old) return;
  session = undefined; // Invalidate in-flight work before releasing resources.
  if (old.ticket !== undefined) cancelAnimationFrame(old.ticket);
  stopTracks(old.stream);
  video.srcObject = null;
  void old.scanner?.close().catch(console.error);
  startButton.disabled = false;
  stopButton.disabled = true;
  reads.textContent = '';
  status.textContent = message;
}

async function start() {
  if (session) return;
  const current = {};
  session = current;
  startButton.disabled = true;
  stopButton.disabled = false;
  status.textContent = 'Starting camera…';
  try {
    if (!ctx || !navigator.mediaDevices?.getUserMedia) {
      throw new Error('Camera scanning requires Canvas 2D and a secure camera context.');
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: {facingMode: {ideal: 'environment'}},
    });
    if (session !== current) { stopTracks(stream); return; }
    current.stream = stream;
    stream.getVideoTracks()[0]?.addEventListener('ended', () => {
      if (session === current) stop('Camera disconnected.');
    }, {once: true});
    video.srcObject = stream;
    await video.play();
    if (session !== current) return;
    const scanner = await createWorkerScanner({execution: 'serial'});
    if (session !== current) { await scanner.close(); return; }
    current.scanner = scanner;
    let lastTime = -1;
    let gray;

    async function tick() {
      if (session !== current) return;
      try {
        if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA && video.currentTime !== lastTime) {
          lastTime = video.currentTime;
          const scale = Math.min(1, 1280 / Math.max(video.videoWidth, video.videoHeight));
          const width = Math.max(1, Math.round(video.videoWidth * scale));
          const height = Math.max(1, Math.round(video.videoHeight * scale));
          if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
          }
          if (gray?.length !== width * height) gray = new Uint8Array(width * height);
          ctx.drawImage(video, 0, 0, width, height);
          grayPixels(ctx, width, height, gray);
          const result = await scanner.scanGray(gray, width, height, width, {budgetMs: 200});
          if (session !== current) return;
          renderResult(result, status, reads);
        }
        current.ticket = requestAnimationFrame(tick);
      } catch (error) {
        if (session === current) stop(`Scan failed: ${error.message}`);
      }
    }

    current.ticket = requestAnimationFrame(tick);
  } catch (error) {
    if (session === current) stop(`Could not start camera: ${error.message}`);
  }
}

startButton.addEventListener('click', start);
stopButton.addEventListener('click', () => stop());
window.addEventListener('pagehide', () => stop());
</script>
```

If access is denied, check site permissions. In an iframe, the embedding page
must also allow camera use. In an app component, stop the session on unmount;
release camera tracks and close the worker even if either becomes ready late.
Restrict the formats, adjust the analysis resolution so small symbols remain
legible, and measure on your devices. The preview can keep playing while a
scan runs. Draw overlays only on its **analyzed frame**, not on whatever frame
the live `<video>` happens to display when the result arrives.

## Interpret the results

Save this helper as `results.mjs` for both examples. It uses `textContent`,
not HTML: barcode content is untrusted data and may contain control characters,
embedded NULs, or URLs. Do not execute it or navigate to it automatically.

```js
// results.mjs
import {LocalizationStop} from './barry/index.mjs';

const stopNames = {
  [LocalizationStop.COMPLETE]: 'complete',
  [LocalizationStop.DEADLINE]: 'deadline',
  [LocalizationStop.REGION_LIMIT]: 'region limit',
  [LocalizationStop.WORK_LIMIT]: 'work limit',
};

export function renderResult(result, status, reads) {
  const lines = result.barcodes.map(barcode => {
    const exact = barcode.dataMatrixInfo ?? barcode.pdf417Info ?? barcode.aztecInfo ??
      barcode.maxicodeInfo ?? barcode.dotcodeInfo ?? barcode.hanXinInfo;
    return JSON.stringify({symbology: barcode.symbology,
      text: exact?.hasText === false ? null : barcode.text,
      payloadBytes: exact ? Array.from(exact.payloadBytes) : null,
      extraPackets: barcode.dataBarInfo?.extraPackets ?? [], corners: barcode.corners,
      left: barcode.left, right: barcode.right, top: barcode.top, bottom: barcode.bottom});
  });
  reads.textContent = lines.join('\n');
  status.textContent = `${result.barcodes.length} read(s) — ${stopNames[result.stopReason]}`;
}
```

| Result field | How to use it |
| --- | --- |
| `barcodes` | One record per returned read. Distinct symbols may have identical text; don't deduplicate by payload unless your application wants that. |
| `complete`, `stopReason` | Process committed reads even when `complete` is false. Use `LocalizationStop` to distinguish a deadline, region limit, or work limit. An empty complete result is not proof of absence. |
| `elapsedMs`, `localizationMs` | Public call time, and time spent in active localization. Worker `elapsedMs` already includes transport and waits; `lastTransport` breaks out those costs. Supplied-region decoding has zero localization time. |
| `execution` | Per-call participation and allocation, not a speed or quality score. Compare with the owner's `execution` allocation. |
| `symbology`, `text` | Family and displayed text. Preserve leading zeros and whitespace. For formats with independent exact bytes, check their `hasText` flag before using `text`. |
| `corners`, `left`, `top`, `right`, `bottom` | Four `(x, y)` pairs in a flat array, clockwise from the topmost/leftmost point, relative to the submitted image. Corners are not clipped; integer bounds are clipped with exclusive right/bottom edges. |
| `votes`, `scanlines`, `fitError` | Recognition and fit diagnostics, not calibrated confidence values. |

Each record owns its result data independently of the scanner and Wasm memory.
For Data Matrix, PDF417, Aztec, MaxiCode, DotCode and Han Xin, the matching
`*Info` holds exact `payloadBytes` (`Uint8Array`) whether or not strict text is
available. `hasText: false` is different from available empty text. To store bytes
in JSON, convert them to a numeric array with `Array.from(info.payloadBytes)`
or encode them explicitly. Do not infer original QR segment bytes by encoding
`barcode.text`.

| Details field | What to look for |
| --- | --- |
| `eanUpcInfo`, `itfInfo` | Observed subtype. EAN/UPC `supplement` is `null` or the exact suffix, also appended to `text` without a separator. |
| `qrInfo` | Observed subtype, version, mask, error-correction class, FNC1 and structured-append metadata. Micro QR M1 is detection-only. |
| `dataMatrixInfo` | Grid size, ECI, GS1/FNC1, Macro and structured-append metadata. |
| `pdf417Info` | Physical `variant` (`full`, `compact`, or `micro`), correction, ECI and Macro metadata. Copy the `subtype` getter explicitly if needed in JSON. |
| `aztecInfo`, `maxicodeInfo` | Aztec layers, or MaxiCode mode and separate carrier fields for modes 2/3. Metadata includes ECI and append information. |
| `dataBarInfo` | Observed layout and linkage. `LINKED_UNREAD` is a verified primary, not a complete composite. `primaryLength` and `secondaryOffset` are byte counts/offsets, not JavaScript string indices. Extra `]e1`/`]e2` packets contain separate numeric byte arrays, not part of `text`. |
| `dotcodeInfo`, `hanXinInfo` | Grid dimensions or version/level, mask, corrections, GS1 flags and ordered ECI controls. DotCode also exposes programming, Macro and append metadata. |

Details are `null` outside their family. Use `isBarcodeOf(barcode, 'QR_CODE')`
to narrow a result to its family and details in TypeScript. Structured-append
and Macro parts are not assembled, and reader-programming data is not executed.
The package's `index.d.ts` documents every field, including units and absent
values. Import types from `@slartie/barry` in TypeScript; runtime imports in
these examples use the actual deployed module URL.

## Configure a scan

`scanGray(gray, width, height, stride, options?)` and `findRegionsGray(...)`
accept these optional fields:

| Option | Default and behavior |
| --- | --- |
| `budgetMs` | `0` (Unlimited), or a nonnegative safe integer in milliseconds. One cooperative deadline spans validation, worker copying, queueing, processing and result delivery. It is not a hard time limit. |
| `maxRegions` | `32`; integer from 1 to 128. Caps candidate regions, not a promised barcode count. |
| `symbologies` | All families and subtypes when omitted. `enabled: []` searches nothing. Disabled families are not enabled by child options. |

Use the child property `eanUpc`, `itf`, `qr`, `pdf417`, or `dataBar` to restrict
subtypes. Omission selects all children; `subtypes: []` excludes that family.
The exact selectors are in `index.d.ts`. For example, pass this JSON object as
the fifth argument to `scanGray` to search only MicroPDF417:

```json
{"symbologies":{"enabled":["PDF417"],"pdf417":{"subtypes":["MICROPDF417"]}}}
```

`pdf417.subtypes: ['STANDARD']` selects Full and Compact. EAN/UPC
`eanUpc.supplement` defaults to `IGNORE`; use `READ_IF_FOUND`, `REQUIRE_2`,
`REQUIRE_5`, or `REQUIRE_2_OR_5` for attached supplements. `itf.minLength`
and `itf.maxLength` are inclusive digit bounds (default unrestricted;
`maxLength: 0` excludes ITF reads). `dataBar.readLinkedComponent` defaults
to `true` when omitted or `undefined`; set it to `false` for primary-only reads.
`null`, numbers and strings are invalid even when the family is disabled.
Supplement policy, ITF digit
bounds, and linked-component reading do not restrict geometry-only results. For external settings, call
`validateScanOptions('scanGray', options)` with the actual method name to catch
unknown keys as well as invalid values; invalid child options are rejected even
when their parent is disabled.

## Raw pixels and supplied regions

The pixel input is a `Uint8Array` (0 black, 255 white). Width and height must
be integers from 1 to 65,535, with at most 100 million pixels. Byte stride is
at least width. `(height - 1) * stride + width` must fit in wasm32 and in the
view; trailing padding on the last row is not required. For a crop in an
existing raster, start the view at `y * stride + x`, keep the original stride,
and add the crop origin to result coordinates. Barry itself does not rotate,
resize, or normalize the image.

Use `findRegionsGray` to get candidate geometry without reading payloads. To
try those or external proposals, pass the **same pixels and coordinate system**
to `decodeRegionsGray`. Each call has a separate budget:

```js
const found = await scanner.findRegionsGray(gray, width, height, stride, {budgetMs: 250});
const decoded = await scanner.decodeRegionsGray(gray, width, height, stride,
  found.regions, {budgetMs: 500});
```

Supply up to 128 regions with four finite, strictly convex perimeter corners
(either winding; area greater than `1e-9` pixel²). Do not pair reads with
proposals by index; some regions do not decode. Supplied decode accepts
`budgetMs` and `symbologies`, not `maxRegions`. For only external proposals,
use `createWorkerRegionDecoder()` instead of a full scanner.

## Worker lifetime and errors

A worker has room for one active and one pending call. Accepted pixels, options,
and regions are snapshotted without detaching caller buffers. Excess calls
reject before copying input. Preview apps should skip frames rather than build
up work; batch apps should wait for capacity instead of dropping images.
`await scanner.close()` is idempotent and drains accepted calls. Stop admission
and disregard any result that is no longer current before closing.

Use `classifyBarryError(error)` rather than matching exception text:

| Code | Recovery |
| --- | --- |
| `INVALID_ARGUMENT` | Fix the input and reuse the owner. |
| `QUEUE_FULL` | Skip a stale preview frame or wait before submitting the next batch item. |
| `INITIALIZATION_FAILED` | Fix the deployment or unsupported browser environment before trying again. |
| `CLOSED` | Stop submitting to this owner. |
| `OWNER_FAILED` | Discard stale deliveries, close the failed owner, and start a fresh owner only on request. Do not automatically replay the failed frame. |

Unclassified errors return `undefined`. `scanner.status` describes the owner
(`open`, `closing`, `closed`, or `failed`), not whether a scan completed.
`initializationTransport` describes startup; `lastTransport` describes the
last settled request. Neither is an extra duration to add to `elapsedMs`.

## Production deployment and threaded mode

| Concern | What to do |
| --- | --- |
| Bundling and subpaths | Bundle your app, not Barry. Copy the whole installed package to a versioned static directory and import `index.mjs` by URL relative to your real deployment base. Initialize on the client, not during server rendering. |
| MIME and routing | Serve `.mjs`/`.js` as JavaScript and `.wasm` as `application/wasm`. Return real 404s for missing assets before any SPA fallback; a 200 response containing HTML is not a module. |
| Cache and upgrades | Revalidate HTML and deploy the entry module, worker, helpers, and both Wasm modes together at a new versioned URL. Do not mix package generations. |
| Content Security Policy | Allow same-origin module workers (`worker-src 'self'`), Wasm compilation (`script-src 'self' 'wasm-unsafe-eval'`), and same-origin fetches in applicable page and worker policies. Move the examples' inline modules to external files for that policy. |

Serial workers do not require cross-origin isolation. To use threads, set
`Cross-Origin-Opener-Policy: same-origin` and
`Cross-Origin-Embedder-Policy: require-corp`, use HTTPS or loopback, and
check `crossOriginIsolated`, shared memory and Wasm atomics. Cross-origin
resources must comply with CORS/CORP. Select threads explicitly:

```js
const scanner = await createWorkerScanner({execution: 'threads', maxParticipants: 2});
```

The limit includes the owner. Auto (`0` or omitted) selects up to two available
CPUs; serial uses one. Use an explicit limit supported by the device. Threaded
execution never falls back to serial. Measure before increasing participants.

For an execution realm you already own, use the direct synchronous API:

```js
import init, {Scanner, closeThreadPool} from './barry/index.mjs';

await init({execution: 'serial'});
const scanner = new Scanner();
try {
  const result = scanner.scanGray(gray, width, height, stride);
  console.log(result.barcodes);
} finally {
  scanner.close();
  closeThreadPool(); // Only when finished with every direct owner in this realm.
}
```

Direct methods block their realm; avoid them on the UI thread. Direct `Scanner`
provides `scanGray` and `findRegionsGray`; use `new RegionDecoder()` for
supplied regions. Initialization fixes mode and capacity for that module
instance. Failed artifact or pool initialization is cached there; fix the
cause and use a fresh realm. Prefer the async worker factory for threads.
Direct threaded initialization needs a dedicated owner Worker and a
parent-serviced `fatalPort`: listen on each transferred `barry-helper-port`,
terminate the owner/helper subtree on `barry-helper-fatal`, and close all ports.
Close all direct owners before `closeThreadPool()`. Shutdown is idempotent and
permanent for that direct module, even before `init()` and in serial mode.
Calling it while initialization is pending rejects `init()` with `CLOSED`
without waiting for imports, Wasm compilation or helpers. Late completion
cannot reopen the module. Use a fresh realm to start over. This does not close
workers created by the async factories; await their own `close()` instead.
See `index.d.ts` for the advanced initialization contract.

## More examples and license

- [Bundled TypeScript app with camera and threaded deployment](https://github.com/S1artie/barry/tree/main/examples/browser/production)
- [Performance guide](https://github.com/S1artie/barry/blob/main/docs/performance.md)
- [Build Barry from source](https://github.com/S1artie/barry/blob/main/docs/native-build.md)

Barry is [MIT-licensed](https://github.com/S1artie/barry/blob/main/LICENSE).
Keep the package's `LICENSE`, `THIRD-PARTY-NOTICES.md`, `LICENSE-ASSETS.json`,
`NOTICE-MANIFEST.json`, and `notices/` directory when redistributing it.
