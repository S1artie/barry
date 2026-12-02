# Browser examples: scan locally in a worker

Barry's example code is [MIT-licensed](../../LICENSE). The complete browser
product also carries separate notices for its bundled dependencies.

[Barry on GitHub](https://github.com/S1artie/barry)

Start with `await createWorkerScanner({execution: 'serial'})`: open one reusable
worker for the page, submit a `Uint8Array` of grayscale pixels, consume the
returned records even on a deadline, then `await owner.close()` on controlled
teardown. No page `init()`, registry install or cross-origin isolation is needed.
See the [first scan](../../docs/browser-library.md#browser-library-first-scan-from-a-web-app)
for a complete call. Choose one runnable example:

- **[No-bundler picker](#no-bundler-picker):** serve the built package in place,
  select a local file, then click **Scan** or **Find Regions**.
- **[Production build at a subpath](#production-build-at-a-subpath):** install a
  packed local artifact in a separate TypeScript app. Bundle the app with esbuild
  and deploy the complete Barry tree beside it. Includes explicit execution-mode
  selection, supplied-region decoding and an opt-in camera preview.

## No-bundler picker

A local image picker, normalized preview and explicit **Scan** and **Find Regions** operations.
PNG and JPEG are supported through browser codecs; the picker also exposes other
browser-supported images, whose availability is browser-dependent. Nothing is
uploaded, and selecting a file never starts recognition. There are no UI packages
or example-specific dependency downloads.

With an existing product, no Node, Rust, browser automation or rebuild is needed
to **run the picker**. From the public project root:

```sh
python3 examples/browser/serve.py --package /absolute/path/to/wasm --port 8000
```

If building the product from source instead, the smallest target is **wasm**, not
`all`. Follow [native-build.md](../../docs/native-build.md) for Python 3.12+, the
supported build host, pinned Rust/Wasm tools, stable Node 20+ and compatible npm,
and notices. Acquisition is explicit and separate from the offline build:

```sh
# One-time explicit dependency provisioning (network access).
.venv/bin/python tools/provision_native.py --scope wasm
# Offline product build; this does not build or run the example.
.venv/bin/python tools/build.py --target wasm
# Serve this example and exactly the selected built package.
.venv/bin/python examples/browser/serve.py --package "$PWD/dist/wasm" --port 8000
```

Open <http://127.0.0.1:8000/>, select a local PNG/JPEG, wait for **Ready**, then
choose a format (for example, **EAN/UPC**) or leave **All supported formats**.
With EAN/UPC enabled, choose its physical subtypes and supplement policy.
With ITF enabled, choose Standard ITF, IATA 2 of 5 and/or ITF-14, and optionally
set inclusive minimum and maximum digit counts.
With QR Code enabled, choose Model 1, Model 2 and/or Micro QR.
With PDF417 enabled, choose **Standard PDF417 (Full and Compact)** and/or
**MicroPDF417**. Both report the PDF417 family.
With GS1 DataBar enabled, choose among seven physical subtypes.
**Read linked component** defaults to checked; clearing it skips CC-A/CC-B
payload reading while retaining the verified primary and its geometry.
An Omnidirectional-or-Truncated result matches either corresponding switch;
a Stacked-unspecified result matches Stacked or Stacked Omnidirectional.
The displayed layout stays ambiguous even when only one matching switch is on.
Click **Scan** to decode or **Find Regions** for geometry only. Paths with
spaces work through the picker. Stop the server with Ctrl-C. A compatible
package can be served directly without a new build. The server does not acquire
dependencies, discover libraries or build anything. Browser automation engines
can be provisioned with `tools/provision_native.py --browser`; they are not
needed to open this page in an installed browser.

`/barry/package.json`, `/barry/index.mjs`, its relative workers and Wasm resources
come only from the explicit package directory. Use the matching Wasm package with
worker/helper protocol **13**, options contract **6** and capability `0xfee70`.
The thirteen names are CODE_128, CODE_39, CODE_93, QR_CODE, DATA_MATRIX, PDF417,
AZTEC, MAXICODE, GS1_DATABAR, DOTCODE, EAN_UPC, ITF and HAN_XIN.
The loopback server retains Wasm MIME and
COOP/COEP/CORP isolation headers and rejects escaping paths and symlinks. Use a
trusted local package; this is a development server, not production hosting.
Production hosting must preserve those resource paths, MIME types and headers.
Do not open the page through `file://`.

## Production build at a subpath

Use the separate [production app](production/) when your app is bundled or
server-rendered. The source example is private to your build; it does not
publish or fetch Barry from a registry. Start at the public project root with
a delivered `dist/wasm` (or set `PRODUCT` to another complete product).
Prepare stable Node 20+, npm, host `tar`, and the project's locked TypeScript
7.0.2 and esbuild 0.28.2 tools first. No dependencies are downloaded by this recipe.

```sh
ROOT=$PWD
PRODUCT="$ROOT/dist/wasm"
work=$(mktemp -d)
mkdir "$work/pkg"
archive=$(cd "$PRODUCT" && npm pack --offline --pack-destination "$work/pkg")
tgz="$work/pkg/$archive"
cp -R "$ROOT/examples/browser/production" "$work/app"
cd "$work/app"
npm install --offline --ignore-scripts --no-audit --no-fund --no-save "$tgz"
PATH="$ROOT/tools/browser/node_modules/.bin:$PATH" node build.mjs --tarball "$tgz"

# Mount dist/ unchanged at /lab/scanner/; this plain loopback server is for serial mode.
mkdir -p "$work/site/lab"
cp -R dist "$work/site/lab/scanner"
python3 -m http.server 8001 --bind 127.0.0.1 --directory "$work/site"
```

Open <http://127.0.0.1:8001/lab/scanner/> (including the trailing slash).
The build checks the app with `tsc --noEmit` and emits a hashed ESM app entry.
Barry's declarations come from type-only imports from `@slartie/barry`.
At runtime the client imports the **URL** of `index.mjs` under
`vendor/barry/<package-version>-<tarball-sha256>/`, relative to the deployment
base, not `/` or a server-rendering process. All package files, including private
modules, both glue/Wasm pairs, workers and notices, travel together. Unmount must
close even a worker whose initialization settles late.

Use **Scan** for reads, **Find** for geometry, then **Decode** for proposals on
those same pixels. Find and supplied decode have separate budgets; an unread
proposal need not yield a record. For live capture, opt in to camera permission.
Do not submit until the video is ready; when a scan is in flight skip the next
preview frame before readback. Overlays belong to the analyzed still and its
captured crop/rotation/mirroring transform, not to newer video or settings.
Permission denial or a stopped track leaves the file path available. Stopping
capture releases media tracks and invalidates delivery, not native work already
accepted. Changing execution mode requires draining/closing the old worker.

**Production server checklist**

- Use same-origin HTTPS (or loopback). Allow same-origin modules and workers
  including helper workers: `worker-src 'self'`; allow Wasm compilation via
  `script-src 'self' 'wasm-unsafe-eval'` and same-origin network fetches. Apply
  compatible policies to the document **and worker responses**.
- Serve `.mjs`/`.js` with JavaScript MIME and `.wasm` as `application/wasm`.
  Return a real 404 for missing assets **before** rewriting SPA routes. Check
  actual worker/module/Wasm responses; HTML with status 200 often means the
  worker URL was rebased or the package was not fully copied.
- Publish immutable content-addressed assets first, revalidate HTML on each
  visit, and retain the old directories for active sessions. Never copy a new
  helper or Wasm binary over an old URL, even at an unchanged package version.
- For **threads**, send `Cross-Origin-Opener-Policy: same-origin` and
  `Cross-Origin-Embedder-Policy: require-corp`. Check `crossOriginIsolated`,
  shared memory, Wasm atomics and CORS/CORP for other origins. A non-isolated
  deployment must reject an explicit threaded request, not fall back to serial.

To exercise a built product under non-root ordinary and isolated origins, use
the explicitly provisioned browser tooling from the project root:

```sh
.venv/bin/python tools/verify_browser_app.py --product "$PWD/dist/wasm" --engines chromium,firefox,webkit
```

That gate uses controlled synthetic camera input where supported, not a
physical-device test. For direct synchronous owners or custom worker
containment see the [library guide](../../docs/browser-library.md).

## Picker normalization, output and errors

`createImageBitmap` applies EXIF orientation to the decoded first frame. Before
allocating the canvas/grayscale plane, the page rejects dimensions outside
1..65535 or more than 100,000,000 pixels. It draws at original oriented size over
a white canvas and computes each grayscale byte as
`floor((299*r + 587*g + 114*b + 500)/1000)`. The preview is that exact grayscale
frame, without resizing the submitted pixels. Browser decoding/color management
and alpha compositing may differ from other language codecs; coordinates always
refer to the normalized frame, not the source's unrotated dimensions.

The worker scanner uses **serial** execution, automatic participants,
Unlimited budget and region cap32. Selection defaults to all thirteen families,
all subtypes, **Ignore** for supplements, and no ITF digit restriction.
**Reset formats** restores these choices. Selecting another family disables the
other families' subtype controls without erasing them. Unchecking every
subtype of an enabled family excludes that family from both operations.
A blank ITF minimum means zero; a blank maximum means no limit, whereas an
explicit zero maximum admits no ITF reads. Invalid bounds prevent submission
even with ITF off. Supplement and
length requirements only apply to decoding, never to geometry-only results.
Each click invokes one public operation without retries or expected payloads.
The payload summary shows available text (including `""`) or byte-only hex.
EAN/UPC results show the physical subtype, exact supplement when present, and
combined scanner text. **Copy exact text** copies the combined digits as-is.
ITF results show the physical subtype and exact digits, including leading zeros.
QR Code results label Model 1, Model 2 or Micro QR; PDF417 results label
the observed Full, Compact or MicroPDF417 variant. **Copy exact text** on
these results copies the decoded text when available, not its display label.
Aztec results label Compact or Full-Range. MaxiCode shows mode, encoded carrier
fields when present and a label for scanner programming data (mode 6), which is
never acted upon. GS1 DataBar shows the physical layout and CC-A/CC-B status,
or **Linked component unread — primary only** when only the verified primary
decoded. `<GS>` marks a group separator in the DataBar summary; **Copy exact
text** copies the original decoded text, including any group separators.
Additional packets remain separate in display and JSON; each packet's `bytes`
is a frozen array of numbers, not a `Uint8Array`. DotCode displays lattice dimensions and exact hexadecimal bytes
when no text projection is available. With available text, `<GS>` is a display
marker only; the copy button preserves the actual text. Reader programming is
shown as data, never acted upon. Both operations outline returned polygons,
but **Find Regions** clears previous payloads and displays geometry only.
Han Xin Code shows version, correction level and exact bytes when text is
unavailable. The interoperability profile does not decode adaptive Unicode or
compacted URI; Find Regions can still show their geometry without a reading.
Complete pretty-printed JSON includes dimensions, stride, every returned field,
text availability, completion/stop reason, timing and execution counters. The
picker explicitly serializes the derived (non-enumerable) `pdf417Info.subtype`
as well as the authoritative variant; it doesn't modify the returned barcode.
Original counted bytes (including Han Xin and DotCode payloads and Aztec append identifiers)
are printed as numeric unsigned bytes and hex; QR text is not presented as
original payload bytes.
Nulls and API absence sentinels remain intact. JSON escapes control characters,
and the display uses `textContent`, not HTML interpretation.

Zero records and partial results are normal settled calls, not recognition
errors. `complete=true` is not a quality guarantee. Named stop reasons distinguish
`COMPLETE`, `DEADLINE`, `REGION_LIMIT` and `WORK_LIMIT` independently of record
count. `classifyBarryError` distinguishes bad input (fix it), a full queue
(defer), a deployment problem (repair it) and a closed/failed owner (dispose
it). Failures appear in the status and clear old results. Changing the image
or any format setting, or pressing **Cancel / clear**, immediately clears stale output without starting a scan.
Decoding and native work carry revision checks so an older selection cannot
overwrite the current preview, error or result.
Grayscale conversion yields between chunks; native scans run in the worker.
All scanner operations and shutdown are serialized. A new selection can load
while a scan drains, but another scan waits for the accepted call to settle.

## Runtime limits and shutdown

Use a current browser with ES modules, module workers, SIMD WebAssembly,
`createImageBitmap` EXIF support and a 2D canvas. There is no alternate recognition
backend or threaded-mode switch. Browser canvas/memory limits may reject images
below the stated ceiling. Bitmap decoding itself happens before its dimensions
can be checked; this is not a resource-isolation tool for hostile image files.
All decoded ImageBitmaps are closed, including stale/error paths. Leaving the
page queues scanner close after accepted work, but navigation cannot await its
acknowledgement and the browser may terminate the page first. A page restored
from the back/forward cache must be reloaded before scanning again. A closed
or failed worker is never reused: a subsequent explicit scan can create a new
worker; failed frames are not automatically replayed. Serving or opening this
page is not evidence of successful scan or orderly worker shutdown.
