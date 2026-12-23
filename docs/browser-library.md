# Browser library: first scan from a web app

Barry scans in the browser with WebAssembly. Start with a **serial worker**:
it keeps recognition off the UI thread and works without cross-origin
isolation. For a runnable page, try the [minimal image picker](../examples/browser/README.md).

## Install and serve the package

Use [Barry on npm](https://www.npmjs.com/package/@slartie/barry) or an existing
`dist/wasm` delivery. Put the **whole package** in a public static directory.
For example, from your web app's root:

```sh
npm install @slartie/barry
mkdir -p public/barry
cp -R node_modules/@slartie/barry/. public/barry/
```

Serve `public/` over HTTPS or loopback, not `file://`. The browser needs ES
modules, module workers, `crypto.randomUUID()` and Wasm SIMD. Node and npm are
setup tools, not browser runtime dependencies. Keep the module, worker scripts,
Wasm files and notices together; copying only `index.mjs` won't work.

## Scan one frame

In a browser module beside `barry/`, import the package's URL. This example scans
one blank frame; replace it with unsigned 8-bit grayscale pixels from your image.

```js
import {createWorkerScanner} from './barry/index.mjs';

const scanner = await createWorkerScanner({execution: 'serial'});
try {
  const gray = new Uint8Array([255, 255, 255, 255]);
  const result = await scanner.scanGray(gray, 2, 2, 2);
  for (const barcode of result.barcodes) {
    console.log(barcode.symbology, barcode.text);
  }
  console.log(result.complete, result.stopReason);
} finally {
  await scanner.close();
}
```

For successive frames, open the scanner once, reuse it and close it when the
page or component stops scanning. See [the picker code](../examples/browser/example.mjs)
for converting an image file to grayscale; see the [performance guide](performance.md)
for live frames.

## Choose families per call

Barry searches all families and subtypes by default. Select only what you need
in `scanGray`'s fifth argument. This request searches only for QR Code Model 2:

```js
const options = {
  budgetMs: 200,
  symbologies: {enabled: ['QR_CODE'], qr: {subtypes: ['MODEL_2']}},
};
const result = await scanner.scanGray(gray, width, height, stride, options);
```

- Use `supportedSymbologies` to list the supported family names. See the
  [format reference](barcode-formats.md) for variants and limits. Subtype
  options use `qr`, `pdf417`, `dataBar`, `eanUpc` and `itf`; for MicroPDF417,
  select parent `PDF417` with `pdf417: {subtypes: ['MICROPDF417']}`.
- Omit `symbologies` to search all families. Within an explicit selection,
  `enabled: []` searches nothing. Omit a child `subtypes` list for all its
  variants; `subtypes: []` skips that family. Child options don't enable a
  disabled parent, and invalid child options still reject the call.
- `budgetMs` is a nonnegative safe integer; omitted or zero means Unlimited.
  Scan and Find Regions default to `maxRegions: 32` (allowed range 1–128).
  For settings loaded from JSON, use `validateScanOptions('scanGray', options)`
  to catch unknown keys as well as invalid values; pass the actual method name.
- `eanUpc.supplement` defaults to `IGNORE`; use `READ_IF_FOUND` or one of the
  required policies to read an attached supplement. `itf.minLength` and
  `itf.maxLength` are inclusive digit bounds; omit the maximum for no limit.
  An explicit `maxLength: 0` excludes ITF reads. Neither option gates Find Regions
  geometry after validation. Omit `dataBar.readLinkedComponent` or pass
  `undefined` (including through a spread) to use the default `true`. Choose
  `false` for primary-only reads without changing Find Regions. `null`, numbers
  and strings are invalid even with `GS1_DATABAR` disabled.

A TypeScript settings form can spread an optional selection directly:

```ts
import type {ScanOptions} from '@slartie/barry';

function dataBarOptions(readLinkedComponent?: boolean): ScanOptions {
  const settings = {readLinkedComponent};
  return {symbologies: {enabled: ['GS1_DATABAR'], dataBar: {...settings}}};
}
```

## Pixels, results and two-stage decoding

`scanGray` takes a `Uint8Array` of grayscale bytes, not RGBA. Width and height
must be 1–65,535, with at most 100 million pixels. Byte stride is at least the
width; the readable span `(height - 1) * stride + width` must fit in wasm32 and
in the view. Final-row padding is not required. For a crop within a padded
image, start the view at `y * stride + x` and keep the original stride. Add
`(x, y)` to returned corners to map back to the full image.

Handle returned records even when `complete` is false. `stopReason` is one of
`LocalizationStop.COMPLETE`, `DEADLINE`, `REGION_LIMIT` or `WORK_LIMIT`. An empty
result says only that this call returned no reads. Results are independent of
Wasm memory and stay valid across reuse and close. For binary-capable formats,
use the matching details' `hasText` and `payloadBytes`: unavailable text is not
an available empty string. Do not recover supposed QR segment bytes by encoding
the decoded text. GS1 DataBar's extra packets stay separate from ordinary text.
[TypeScript declarations](../src/wasm/js/index.d.ts) document the result fields,
units and sentinel values. Use `isBarcodeOf` to narrow by family; when serializing
PDF417 JSON, include `pdf417Info.subtype` explicitly if needed (it's a getter).

For geometry only, call `findRegionsGray`. If you want to try decoding those or
external proposals, use `decodeRegionsGray` on the **same pixels**:

```js
const found = await scanner.findRegionsGray(gray, width, height, stride, {budgetMs: 250});
const decoded = await scanner.decodeRegionsGray(gray, width, height, stride,
  found.regions, {budgetMs: 500});
```

These are two independent calls and budgets. Supply up to 128 regions with four
finite, strictly convex perimeter corners in image pixels (either winding,
area greater than `1e-9` pixel²). Supplied decoding takes `budgetMs` and
`symbologies`, not `maxRegions`; its `localizationMs` is zero. Draw returned
corners (unclipped) or bounds (clipped, right/bottom exclusive). Do not pair
reads with proposals by index: a proposal may not decode. If you only decode
external proposals, use `createWorkerRegionDecoder` instead of a full scanner.

## Worker lifetime and errors

Submit one frame at a time for a preview. The worker accepts at most one active
and one pending call. Accepted input bytes, regions and options are snapshotted
without detaching caller buffers. The finite deadline starts at invocation and
includes copying, queueing, processing and result delivery; an expired queued
call still validates but does not start a search. Deadlines are cooperative,
not hard real-time guarantees. `lastTransport` breaks down costs already
included in worker `elapsedMs`.

On teardown, stop submitting and discard stale deliveries, then await `close()`.
It is idempotent and drains accepted calls before releasing the scanner and its
helpers. Backpressure batch work rather than silently dropping jobs.

Handle exceptions with `classifyBarryError(error)` rather than matching message
text:

| Code | What to do |
| --- | --- |
| `INVALID_ARGUMENT` | Correct the input and reuse the owner. |
| `QUEUE_FULL` | Drop a stale preview or wait for batch capacity before converting more pixels. |
| `INITIALIZATION_FAILED` | Fix the deployment or browser environment. |
| `CLOSED` | Stop submitting to this owner. |
| `OWNER_FAILED` | Discard stale deliveries and dispose of the failed owner. Start fresh only on request; don't automatically replay an image. |

Unclassified errors return `undefined`. `scanner.status` distinguishes open,
closing, closed and failed. In the extracted SDK demo, a failed worker stops
the camera, releases tracks and disables new submissions. **Restart scanner**
opens a fresh worker in the same mode without replaying anything. Choose
another image or explicitly start the camera. A bad image or denied camera
permission does not require restarting a healthy worker.

## Deploy a bundled or threaded app

Use the [bundled TypeScript example](../examples/browser/README.md#production-build-at-a-subpath)
for an app under a path such as `/lab/scanner/`. Keep Barry's files in a static
versioned directory and import the real module URL relative to your deployment
base, not a bare package name in the browser. Mount workers on the client,
not during server rendering. Close a worker even if initialization settles after
unmount.

| If you see… | Check… |
| --- | --- |
| Missing modules or Wasm | Serve real 404s before SPA rewrites, JavaScript MIME for `.mjs`/`.js`, and `application/wasm` for `.wasm`. Inspect the requested URLs: HTML with status 200 is not a module. |
| CSP refusal | Allow same-origin workers (`worker-src 'self'`), Wasm compilation (`script-src 'self' 'wasm-unsafe-eval'`) and same-origin fetches. Check policies on worker responses too. |
| Version mismatch | Ship one matching package; never update an individual worker, helper or Wasm file in place. Revalidate HTML and use immutable versioned or content-addressed asset URLs. |
| `threads` won't start | Use HTTPS/loopback, `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp`. Check `crossOriginIsolated`, shared memory and Wasm atomics, and that other resources comply with CORS/CORP. Explicit threaded mode never falls back to serial. |

To opt in, use `createWorkerScanner({execution: 'threads', maxParticipants: 2})`.
The limit includes the owner; Auto chooses at most two available CPUs. Serial
uses one. Separate worker owners have separate helper groups, not a browser-wide
scheduler. Measure on target devices before increasing participants. Compare
`scanner.execution` (initialized allocation) with `result.execution` (actual
use for a call).

### Direct owners (advanced)

If you own the execution realm, `await init({execution: 'serial'})`, then
construct `new Scanner()` or `new RegionDecoder()`. Their synchronous methods
block that realm; close each owner. Initialization fixes mode and capacity for
that module instance. Once artifact or pool initialization starts, failure is
cached there: fix the cause and use a fresh realm.

Prefer the worker factory for threads. Direct threaded use needs a dedicated
owner Worker and a parent-serviced `fatalPort`. The parent must listen on each
transferred `barry-helper-port` and terminate the owner/helper subtree on any
`barry-helper-fatal`. Close the parent's ports on teardown. Close all direct
owners before `closeThreadPool()`. This is terminal in either mode, even if
called before `init()`. During startup it rejects pending initialization with
`CLOSED` immediately; imports and Wasm compilation may finish later but cannot
publish an owner. Repeating shutdown is harmless. To restart, use a fresh realm.
See the [declarations](../src/wasm/js/index.d.ts) for the full contract.

## Portable browser provisioning and authentication

This is for **building or running Barry's automated checks**, not for using a
delivered package in an installed browser. From the standalone project root,
with stable Node 20+ and compatible npm:

```sh
.venv/bin/python tools/provision_native.py --scope wasm --browser
```

This explicit setup uses the locked Playwright dependencies and installs the
pinned engines into the checkout's ignored `.tools/playwright-browsers` cache.
It does not install Node, npm or administrator-managed OS libraries. Use the
native architecture, including on Linux ARM64. For an existing Wasm build,
`tools/provision_native.py --browser` alone refreshes browser tooling. See
[browser custody](native-build.md#browser-custody) for `BARRY_NODE`, host-specific
receipt checks, and recovery from stale or malformed receipts; prepare fresh
commands after changing the local receipt. The tracked
[engine recipe](../tools/browser_runtime_pins.json) and machine-local receipt
are not interchangeable.

For integration checks and the maintained raw process consumer (which does not
use this JavaScript calling convention), see the [test guide](testing.md#suite-runner)
and [consumer source](../tools/browser_process_consumer.mjs). No normal build or
test downloads browser tools implicitly.

Barry's browser API and example code are [MIT-licensed](../LICENSE). The
complete package carries the grant and separate notices for bundled dependencies,
including the adapted Rayon helper. Keep those notices with the delivery.
