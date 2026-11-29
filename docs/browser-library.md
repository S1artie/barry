# Browser library: first scan from a web app

Use [Barry on npm](https://www.npmjs.com/package/@slartie/barry) or a local Wasm
package. Start with a **serial worker** for a responsive page: it needs no
cross-origin isolation and does not scan during initialization.
The browser needs ES modules, module workers, `crypto.randomUUID()` and standard
Wasm SIMD. Node 20+ and npm are tools for packing/building, not runtime dependencies.

## Install from npm

From your web app's root, install the package and copy it into a directory
your web server serves as static assets. This example uses `public/` as the
app's document root:

```sh
npm install --save-exact @slartie/barry@1.0.0
mkdir -p public/vendor/barry/1.0.0
cp -R node_modules/@slartie/barry/. public/vendor/barry/1.0.0/
```

In a browser module at the root of `public/`, use this import for the
[first scan](#scan-one-frame) below:

```js
import {createWorkerScanner, LocalizationStop} from './vendor/barry/1.0.0/index.mjs';
```

Serve the whole package unchanged over HTTPS or loopback. Copying only
`index.mjs` or bundling it into the app without its relative worker and Wasm
files will not work. If the app is bundled, keep this directory in the static
output and import the module URL relative to the app's deployment base.

## Scan one frame

Use the npm import above, or serve a complete local `wasm` product beside your
page as `./barry/` and use the import shown here.

```js
import {createWorkerScanner, LocalizationStop} from './barry/index.mjs';

const owner = await createWorkerScanner({execution: 'serial'});
try {
  // A real, blank 2×2 image. Replace with your luma bytes (0 black, 255 white).
  const gray = new Uint8Array([255, 255, 255, 255]);
  const result = await owner.scanGray(gray, 2, 2, 2, {budgetMs: 500});
  for (const barcode of result.barcodes) {
    const exact = barcode.dataMatrixInfo ?? barcode.pdf417Info ?? barcode.aztecInfo
      ?? barcode.maxicodeInfo ?? barcode.dotcodeInfo;
    console.log(barcode.symbology, exact?.hasText === false ? null : barcode.text,
      exact?.payloadBytes);
  }
  console.log('records:', result.barcodes.length, 'complete:', result.complete,
    'deadline:', result.stopReason === LocalizationStop.DEADLINE);
} finally {
  await owner.close();
}
```

Open once per session, not once per image. Always process committed records:
a completed empty scan reports no reads from that call; an incomplete empty
scan did not finish. Neither proves absence. A partial nonempty scan contains
valid reads. Binary-only `00 ff` is a read even with unavailable text;
available empty text is `""`, not `null`. Do not encode QR text to invent the
original segments. Results, including counted bytes, survive later calls and close.

## Install and deploy

For a static, no-bundler image picker, see the [picker instructions](../examples/browser/README.md).
For a bundled app, follow the [packed-package recipe](../examples/browser/README.md#production-build-at-a-subpath).
It installs the **local tarball** in a separate app, checks TypeScript against the
package declarations, bundles only the app, and copies the complete package under
`vendor/barry/<version>-<tarball-sha256>/`. This works under a non-root deployment
base such as `/lab/scanner/`; a bare package name in browser code without a resolver
does not. Import the real module URL and create the worker on client mount, never
during server rendering. On unmount, stop admission, invalidate deliveries, and
close even if initialization only resolves after unmount.

| Symptom | What to check |
| --- | --- |
| Module worker, helper, glue or `.wasm` missing | Check Network for the resolved URL under the deployment base. Serve **all** members, including notices and both modes; use real 404s before SPA rewrites. HTML with status 200 is not a module. |
| MIME or CSP refusal | Serve `.mjs`/`.js` as JavaScript and `.wasm` as `application/wasm`. Allow same-origin worker scripts (`worker-src 'self'`), module scripts and Wasm compilation (`script-src 'self' 'wasm-unsafe-eval'`), and same-origin fetches. Apply the relevant policy to worker responses too. |
| Mixed deployment | Revalidate HTML; cache content-addressed application and library directories as immutable, never replace files under an old URL. Deliver options **6**, worker/helper **13** and capability **1044080** (`0xfee70`) as one matching package. |
| Threads won't start | Use HTTPS/loopback, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Embedder-Policy: require-corp`, compatible same-origin or CORS/CORP resources, `crossOriginIsolated`, shared memory and Wasm atomics. Serial needs SIMD but not isolation. No silent downgrade. |

## Pixels and proposals

Pass a `Uint8Array` (not RGBA or `Uint8ClampedArray`), integer width and height
1..65535, at most 100 million pixels, and byte stride from width through `2^32−1`.
For an ROI at `(x,y)` in a padded parent, submit a view starting at
`y * parentStride + x` and keep `parentStride`. The readable span
`(height - 1) * stride + width` must fit wasm32 and the view; the final row needs
no padding. After admission the worker snapshots that span without detaching the
caller’s buffer. Map ROI corners back by adding `(x,y)`, not by adding the byte offset.

`scanGray` localizes and decodes in one call. Use `findRegionsGray` for geometry
alone, then `decodeRegionsGray` on **the same pixels** if a reviewer or external
detector chooses proposals. For example, inside the owner's lifetime:

```js
const found = await owner.findRegionsGray(gray, width, height, stride, {budgetMs: 250});
const reviewed = await owner.decodeRegionsGray(gray, width, height, stride,
  found.regions, {budgetMs: 500}); // a second budget, not the remainder of 250 ms
const external = [{corners: [-2, 10, 80, 10, 80, 36, -2, 36]}];
const supplied = await owner.decodeRegionsGray(gray, width, height, stride, external);
```

Submit 0..128 quadrilaterals in image pixels, finite and strictly convex in
perimeter order with absolute area > `1e-9` pixel²; either winding/start is valid.
Do not clip the corners or invent bounds. Output corners are canonicalized and
unclipped; the derived bounds are clipped and right/bottom exclusive. Supplied
decoding has zero `localizationMs`. Draw from returned records: an unread proposal
need not produce a record, so **do not zip** results with input proposals. If all
proposals come from your detector, use `await createWorkerRegionDecoder({execution:'serial'})`
instead of a combined scanner: it constructs just a decoder and has no scan/find methods.

## Choose families per call

The following options JSON selects only MicroPDF417:

```json
{"symbologies":{"enabled":["PDF417"],"pdf417":{"subtypes":["MICROPDF417"]}}}
```

Use `validateScanOptions('scanGray', options)` before opening an owner for settings
from JSON: it rejects unknown keys such as `budgetMS`. Use `findRegionsGray` or
`decodeRegionsGray` as the operation for those methods. The latter accepts only
`budgetMs` and `symbologies`, not `maxRegions`. Ordinary calls are not a strict
top-level configuration parser.

`budgetMs` is an exact safe integer from 0 through `Number.MAX_SAFE_INTEGER`;
0/default means Unlimited. There is no 1000 ms ceiling. Supplied decoding takes
a `DecodeOptions` object, not a positional budget. Scan/localization caps remain
1..128 (default 32). Canonical names are exported as `supportedSymbologies`:
CODE_128, CODE_39, CODE_93, QR_CODE, DATA_MATRIX, PDF417, AZTEC, MAXICODE,
GS1_DATABAR, DOTCODE, EAN_UPC, ITF and HAN_XIN. Omission requests all thirteen.
Use `symbologies: {enabled: []}` to validate without search. An enabled family
with `subtypes: []` does no work; a disabled family’s active child preferences
validate but do not enable its parent. `eanUpc` defaults
to all four subtypes and `IGNORE`; other policies are `READ_IF_FOUND`,
`REQUIRE_2`, `REQUIRE_5` and `REQUIRE_2_OR_5`. Unknown names/values reject
the entire call, even with the family disabled. Selection gates actual recognition.
`Barcode.eanUpcInfo` gives the physical subtype and exact supplement or `null`;
the main text appends verified supplement digits without a delimiter.

`symbologies.itf` independently selects `subtypes` (`STANDARD`, `IATA_2_OF_5`,
`ITF_14`) and inclusive `minLength`/`maxLength`. Omit bounds for zero/unbounded;
`maxLength: 0` excludes ITF reads. Exact integers through 2147483647 are accepted;
invalid settings reject even if ITF is disabled. Find Regions ignores digit
bounds after validation. `Barcode.itfInfo` is `{subtype}` only for ITF.

`symbologies.dataBar.readLinkedComponent` defaults to `true`. Set it to `false`
to decode only the primary of a linked GS1 DataBar symbol. The linked result
then has `LINKED_UNREAD`, with no secondary offset or packets. The option is
validated even when DataBar is disabled; it does not change subtype selection
or Find Regions geometry.

`Barcode.dataBarInfo` is null outside GS1 DataBar. It owns layout, data-row
count, linkage, primary byte length, optional ordinary-secondary byte offset
and separate packets as ordered identifier/frozen `number[]` pairs. Do not
concatenate packets into text. Ordinary text preserves literal GS; use a display
marker without changing the copied value. `LINKED_UNREAD` returns the verified
primary only. A subtype filter does not relabel an ambiguous observed layout.

`Barcode.dotcodeInfo` is null outside DotCode. It retains the original counted
bytes, independent text availability, rows, columns, mask and correction count,
GS1 and reader-programming flags, optional macro-format digits, ordered ECI
byte offsets and optional one-based append index/count. It does not assemble
separate parts or execute programming data.

`Barcode.pdf417Info` is null outside the PDF417 family. Otherwise it owns
`payloadBytes: Uint8Array`, `hasText`, `variant: 'full'|'compact'|'micro'`,
`rows`, `columns`, `errorCorrectionLevel` (null for Micro), parity/correction
counts, `eci` (null absent), ordered `eciControls` with payload-byte
offset/control/assignment, `readerInitialization` and nullable `macroInfo`.
Macro fields retain segment index, decimal-triplet/leading-zero file ID, last
flag and raw optional words; no sequence assembly occurs. Payload bytes and
nested arrays are independent of Wasm memory, subsequent calls, growth and
close. When `hasText` is false, text is empty but bytes remain authoritative.
Full/Compact have subtype `STANDARD`; Micro has subtype `MICROPDF417`. All
three report family `PDF417`. `isBarcodeOf(barcode, 'PDF417')` checks the tag
and metadata and narrows the type in TypeScript. The subtype is a non-enumerable
getter: include it explicitly in JSON, e.g. `{...info, subtype: info.subtype}`
where `info = barcode.pdf417Info` in that branch.

`Barcode.aztecInfo` is null outside AZTEC. It owns exact `payloadBytes` and
`sequenceIdBytes` (`Uint8Array`), `hasText`, `compact`, `layers`, `dataCodewords`,
separate payload/mode correction counts, ordered `{offset, assignment}` ECI
records, `gs1`, `readerInitialization`, and zero-based `sequenceIndex` and
`sequenceCount` (`-1/0/empty` when absent). No append reassembly occurs. Text is
available for undeclared ASCII or supported ECI 3/26 segments when decodable
within the public text bound; otherwise the text field is empty and the byte
payload remains authoritative. These arrays and records are independent of
Wasm memory, subsequent calls, growth and close.

`Barcode.maxicodeInfo` is null outside MAXICODE. It owns exact `payloadBytes`
(`Uint8Array`), `hasText`, mode, independent primary/secondary correction counts,
ordered `{offset, assignment}` ECI records, and the append part (`sequenceIndex`,
`sequenceCount`; `-1/0` when absent). Modes 2 and 3 retain secondary-message bytes
and separate `postalCode`, `countryCode` and `serviceClass` strings; carrier
fields are null in modes 4–6. Postal leading zeros and spaces are not trimmed.
Text uses Latin-1 by default and supports declared ECI 3 or strict UTF-8 ECI 26.
Unavailable text leaves the exact bytes and controls intact. Mode 6 is
scanner-programming data, never executed. The metadata is independent of Wasm
memory and survives reuse and close.

`Barcode.hanXinInfo` is null outside HAN_XIN. The Han Xin Code interoperability
profile exposes exact owned `payloadBytes`, `hasText`, `version`, `level`,
`mask`, `correctedCodewords`, `gs1`, and ordered `{offset, assignment}` ECI
controls (including equal or trailing byte offsets). Unavailable text leaves
`Barcode.text` empty without discarding the bytes. Adaptive Unicode and
compacted URI are not decoded; Find Regions may still locate their geometry.
This is not full ISO/IEC 20830:2021 support, and GS1 framing does not validate
application identifiers.

## Direct owners and threaded execution (advanced)

A synchronous call occupies its realm, including the UI if made on the main thread.
For explicit serial direct use, `await init({execution: 'serial'})`, then construct
`new Scanner()` for scan/find or `new RegionDecoder()` for supplied decode; close
each object in `finally`. After artifact/pool initialization begins, rejection is
cached for this module instance. Fix the deployment and use a fresh owner/realm,
not repeated matching retries. Preliminary validation failures aren't cached.

Serial capacity is exactly one. Threaded `init({execution: 'threads',
maxParticipants: N, fatalPort})` initializes N-1 persistent helpers. Zero/default
conservatively selects `min(2, navigator.hardwareConcurrency)`, retaining the
two-participant default when available; serial remains one. Explicit positive
limits may use all observed hardware CPUs and are never silently reduced.
Owner constructors default to `min(2, initialized capacity)`, even in a larger
pool, or may explicitly select any positive limit within that capacity.
The same worker factory defaults apply to combined and decoder-only profiles. The module's mode/capacity
is immutable; pools never grow during calls. Larger allocations are opt-in,
not a universal speedup claim.
There is one dedicated owner realm and one module-wide helper group, shared by
its direct Scanner/RegionDecoder objects. Closing an individual direct object
does not close that group; close all objects, then call `closeThreadPool()` when
the dedicated stack is finished. No frame-sized shared pixel copy or additional
pool is introduced by the JS helper adapter.

Direct threaded initialization requires a parent-serviced `MessagePort`. On that
port the parent must accept every `barry-helper-port` packet, attach a listener to
its transferred `port`, and retain those ports for cleanup. Any
`barry-helper-fatal` packet, either on an individual helper port or the original
port, requires terminating the dedicated owner and its entire helper subtree.
The parent remains serviceable while the owner is blocked in a Wasm barrier.
All helpers acknowledge real readiness before synchronous pool construction;
partial startup failure terminates the whole started group. Normal shutdown
terminates every helper and closes every parent-side fatal port.

Each independent result snapshot has `execution`: `availableCpus` (observed
`navigator.hardwareConcurrency`), `participantLimit`, `poolHelpers`,
`participantsUsed` and `peakParticipants`. Actual/peak values come from the core
call, not from an assumption that every provisioned helper worked.
`owner.execution` describes initialized allocation with zero call usage.
Hardware availability is distinct from capacity: on eight reported CPUs, serial
has limit 1/helpers 0; threaded init at 2 has capacity 2/helpers 1, not eight.

Separate `createWorkerScanner` owners have separate dedicated realms/helper
groups, not a browser-wide CPU allocator. Partition `maxParticipants` when
processing images concurrently across those groups or evaluation processes;
an automatic allocation per owner is not a global oversubscription guarantee.

## Public asynchronous owner

```js
import {createWorkerScanner, supportedSymbologies} from '@slartie/barry';
const owner = await createWorkerScanner({execution: 'threads', maxParticipants: 4});
try {
  const result = await owner.scanGray(gray, width, height, stride, {
    budgetMs: 5000, symbologies: {enabled: supportedSymbologies},
  });
} finally { await owner.close(); }
```

This facade installs all fatal-port containment automatically. It accepts at
most one active and one pending processing call. Overflow rejects before pixel
copying or reading rejected options. Accepted inputs, regions and options are
snapshotted; caller buffers are never detached. Invocation time is captured
before snapshots, validation and queueing in the parent's common monotonic clock
domain. The unchanged original entry and full budget pass through the worker
and core; client-side result copying is included. An expired queued request still
validates but cannot start new search. Exhausted finite budgets never become 0.
`lastTransport` reports queue/request/response diagnostics; these are already
inside public asynchronous `elapsedMs`, not extra search time. `close()` rejects
new submissions, drains accepted requests in order, releases the constructed owners and
all helpers, then acknowledges. It is idempotent. Fatal failures reject every
accepted submission and terminate the complete owner worker/helper stack.

Use `classifyBarryError(error)` in the catching realm, not `instanceof`, `fatal`
alone or English message parsing. `INVALID_ARGUMENT`: fix the input and reuse
the owner. `QUEUE_FULL`: drop/defer a preview before converting more pixels;
for a batch, wait for capacity instead of dropping a job. `INITIALIZATION_FAILED`:
repair the assets/environment. `CLOSED`: stop submitting. `OWNER_FAILED`: discard
stale deliveries, dispose the failed worker, and start a fresh session only if
requested. Never automatically replay pixels. `undefined` means not a classified
Barry error. Worker `status` distinguishes `open`, `closing`, `closed`, `failed`;
later submissions to a failed owner retain the terminal reason.

Synchronous API timing starts before validation/upload and ends after copying
independent results. Cooperative deadlines include draining every borrowed image reader;
overshoot remains visible, and neither mode promises hard real-time completion.
Each realm snapshots `performance.timeOrigin` once, matching the Rust clock
adapter, and advances it only with monotonic `performance.now()`. WebKit can
quantize repeated origin reads differently even within one worker; rereading
the origin could otherwise produce a negative interval or invalidate a valid
worker response. Timestamp validation remains strict: no elapsed clamp,
tolerance, deadline restart or invalid-message suppression is introduced.

Capture-to-dispatch ordering is validated in the originating realm. A receiver
does not compare that entry for ordering against its independently coarsened
timer; the unchanged common-origin timestamp still derives the one deadline.
The async caller finalizes public elapsed time using its own invocation clock.
An independently coarsened receiver can produce a negative intermediate
cross-realm difference; that is not the public elapsed value. Nonfinite
intermediate timing remains fatal, and direct process qualification still
requires a nonnegative same-realm interval. No entry is clamped or budget reset.
Returned text, byte arrays, geometry and execution snapshots survive reuse/close.

## Maintained process consumer and prepared checks

`node tools/browser_process_consumer.mjs --product ABSOLUTE_PACKAGE --execution
serial --ready\` reads **raw11**, not the JavaScript API. A scan or find row is
16 tab-separated fields, in this order:
\`width height stride budget_ms enabled_mask ean_upc_subtypes supplement_policy itf_subtypes itf_min_length itf_max_length qr_subtypes pdf417_subtypes databar_subtypes databar_read_linked_component cap absolute_raw_path\`.
This row requests the same PDF417/Micro profile as the JSON above, on a padded
2×2 image with stride 4. Run `printf 'abcdef' > tiny.gray` to write six byte
intensities; replace `RAW` below with the absolute path to `tiny.gray`.
The field separators are literal tabs:

```text
2	2	4	500	2048	15	0	7	0	-1	7	2	127	1	32	RAW
```

\`--decode-regions\` uses field 15 for the exact proposal count, not a search
cap. Keep field 16 as the raw path and append the absolute JSON-quads path as
field 17 (array of eight-number perimeters). Mask 1044080 (\`0xfee70\`) requests
all thirteen families. Mask `0x80000` selects only Han Xin Code; the older
explicit mask `0x7ee70` still excludes it. Zero searches none. Retail bits
0..3 select EAN-13/EAN-8/UPC-A/UPC-E;
supplement policy is 0..4. ITF bits 0..2 select Standard/IATA/ITF-14, maximum
`-1` means unbounded. QR bits 0..2 select Model 1/Model 2/Micro, PDF bits 0..1
select Standard/Micro, and DataBar has seven subtype bits. Its separate
\`databar_read_linked_component\` word is 1 to read or 0 to skip.
Readiness reports \`protocol_version:11\`, \`options_contract:6\`, capability and
initialized execution allocation. Results echo the submitted `request_options`
and expose execution facts in snake_case. Every decoded record includes
`han_xin_info`, null outside Han Xin Code. `--describe-runtime` reports
observed `hardware_concurrency` separately from that allocation.

On macOS, add `--observer-python /absolute/selected/.venv/bin/python` or set
`BARRY_PYTHON` to that interpreter. Explicitly installing the public dev extra
supplies psutil7.2.2; it observes actual PID/parent/birth identities, including
unreaped processes, without setuid utilities, copied OS binaries or a compiler.
The maintained Python command builder selects its own interpreter automatically.
Linux retains `/bin/ps`. Original lifecycle deadlines, PID-birth guards and
inherited-group containment are unchanged. Prepared runtime custody includes the
actual observer helper/interpreter/package/native-extension/BSD-notice files.
The bridge never installs these prerequisites or substitutes synthetic rows.

Qualification's process-only transport deliberately brackets the genuine direct
synchronous method inside the dedicated owner, excluding Node/file/page/setup
IPC from API and outer clocks. It does not reuse the public asynchronous
invocation clock or subtract transport from a public call after the fact.

Prepared (not evidence of execution): `node --test
tests/browser_process_consumer.test.mjs tests/browser_worker_contract.test.mjs`;
run the packaged consumer's `--self-test` and `--self-test-localization` in both
explicit modes, and `--diagnostic-worker-crash` for fatal subtree containment.
The selftests exercise real pixels, selected/empty/unsupported sets, >1000 ms and
safe-integer budgets, supplied decoding, reuse, async queue overflow/expiry,
independent snapshots and acknowledged close/drain. Independent Aztec fixtures
also cover byte-only Compact, Full-Range supplied decode, ECI, append IDs,
geometry despite uncorrectable data, Rune rejection and retained bytes across
serial Wasm memory growth. Node state-machine tests
add multi-helper startup/failure and parent-serviced fatal-channel coverage.

## Portable browser provisioning and authentication

Browser products are architecture-neutral wasm32 SIMD. Build producers are
`darwin-arm64`, `linux-x86_64` and `linux-arm64` (Linux `aarch64`/`arm64` are
canonicalized). `darwin-x86_64` remains supported by the browser runtime
selector for consumers; it is not a source build producer.
Install stable Node **20.0.0 or newer** and compatible npm explicitly on `PATH`.
A maintained LTS release is recommended; newer stable releases are accepted
without an upper cap. Optional `BARRY_NODE` overrides PATH; an invalid override
fails without fallback. No Homebrew path or Apple-host layout is assumed.
The shared admission floor is `node_minimum` in `tools/native-provision.json`,
not an exact Node release pin; npm/package/browser-engine pins remain unchanged.
Explicitly provision the selected Wasm/browser closure:

```sh
.venv/bin/python tools/provision_native.py --scope wasm --browser
```

This is an explicit network/acquisition action, separate from offline builds.
It runs `npm ci` against `tools/browser/package-lock.json`, using
`tools/browser/node_modules`, and installs Chromium, Firefox and WebKit only in
the project-local `.tools/playwright-browsers` cache. It does not install Node or
npm, accept agreements, or install privileged Linux system packages. npm is
resolved independently from PATH, then its JavaScript launcher runs under the
selected absolute Node, whose directory leads the child PATH. Already-provisioned
offline builds do not need npm; Node remains necessary for esbuild's resolver
plugin and browser/test execution, not as a scanner runtime dependency.
Linux browser shared
library prerequisites must be supplied by the administrator; use the pinned
Playwright CLI's `install-deps --dry-run` to inspect its host-specific list before
any separately authorized system installation. Acquisition/capture failure
preserves any previous receipt bytes and publishes no new trusted receipt.

On Linux ARM64, Node, npm's platform-native packages and all three engines must
be native ARM64; Android's QEMU runtime is not a browser fallback. The existing
npm lock already includes ARM64 platform packages. Do not regenerate the shared
recipe or locks merely to admit the host, copy another producer's receipt, or
substitute x86 desktop/browser binaries. Explicit provisioning captures a fresh
local receipt with the unchanged schema3 recipe / schema1 envelope / closure2.
Browser-only provisioning does not require Android compatibility prerequisites.

Playwright stays at **1.64.1**. The engine descriptors remain Chromium revision
**1248** / version **156.0.8078.4**, Firefox **1555** / **157.0**, and WebKit
**2370** / **27.2**. Executable paths come from that authenticated installation's
`executablePath()` metadata, not a table of guessed macOS/Linux filenames.
The bridge passes the full engine executable explicitly and retains stock launch
arguments, inherited owner process containment and loopback-only serving.

`tools/browser_runtime_pins.json` is the tracked **schema3 recipe**, containing
only the shared Playwright version and the three engine revisions/versions.
Python and the process bridge derive their choices from that recipe, not separate
literal tables. `node_minimum` remains in `tools/native-provision.json`; upstream
artifact checksums and npm/Cargo locks remain maintained acquisition inputs.
Preparation and the documented build/test sequence must not change maintained
contents, membership or executable modes.

Installed observations live only in the ignored, fixed
`.tools/browser-runtime/receipt.json`, a **schema1 envelope**:

- `host` identifies this one supported machine; another host's receipt is never
  a fallback. `recipe` records the exact portable recipe's SHA256 and byte size.
- `closure` contains `closure_version: 2`, `node`, `packages` and `engines`.
  Node records its actual observed version, executable SHA256/size, all observed
  loaded shared-library bytes and exact OS build. Protected Darwin dyld-cache
  images bind their names and OS build rather than inventing loose-file hashes.
- Packages bind the manifest, lockfile and complete recursive `node_modules`
  membership/bytes. Each engine binds registry revision/version, cache-relative
  directory/executable and complete recursive file bytes/internal symlink targets.
  Escaping symlinks are refused.

Only explicit `.venv/bin/python tools/provision_native.py --browser` may create
the missing receipt or replace a valid stale/wrong-host one, after successful
local acquisition and complete capture. Publication atomically replaces only the
local receipt, never the shared recipe. Malformed or unknown-schema receipts
fail before acquisition without overwrite: preserve and resolve the invalid
file before retrying explicit preparation. Historical checked-in machine
inventories are not imported or used to authorize launch.

Normal missing/stale/wrong-host custody fails offline before Node execution
with that same explicit preparation command as remediation; it never downloads
or regenerates a receipt. Recipe bytes are bound when the command loads them:
if they change during the process, restart the command before provisioning or
authentication. Byte changes, added/deleted package or engine members, Node
updates, library changes or OS updates require explicit re-preparation followed
by fresh prepared commands. Minimum-version admission never replaces exact
installed-byte authentication.

Receipts are locally writable consistency evidence, **not publisher signatures**;
they do not make an untrusted provisioning environment trustworthy. Source
exports and sdists include the portable recipe but exclude local receipts and
installations. Each machine prepares its own ignored receipt after checkout.

Normal `browser_recipe`, `browser_command`, runtime identity discovery and the
process bridge never install/download tools. Before launch they reauthenticate
Node, its library closure, packages and the selected complete engine closure.
Versions are additional constraints, not a substitute for hashes. Runtime
discovery launches the stock browser without importing Barry or warming up an
image, checks the observed version/arguments, and disposes its launched process
tree using PID-birth guards. The existing original-deadline, helper-fatal-port,
network-isolation and bounded-shutdown contracts are unchanged.

For build/proof integration, `browser_runtime.resolve_node(node_launcher=None)`
returns the selected absolute `Path` after requiring a stable `vMAJOR.MINOR.PATCH`
version at least20.0.0; malformed/prerelease and older versions fail actionably.
An explicit launcher must match `BARRY_NODE`/`PATH`. It installs nothing. Only the explicit
provisioner calls `provision_browser(*, node_launcher=None)`, which performs
locked npm/engine acquisition, atomically publishes the local receipt and returns
the captured closure. The bridge's `--runtime-metadata` is authenticated, read-only
installed-metadata discovery; `--record-runtime-metadata` is the provisioner's
read-only capture hook, never a browser launch or alternative authorization path.

Browser runtime identity includes `provisioning_files` for both the recipe and
local receipt. Prepared commands inventory them as runtime artifacts; only the
recipe is execution source. Deleting or replacing the receipt invalidates old
preparation even when browser binaries are unchanged. Nonbrowser preparation
does not require a browser receipt.

Publishing a browser prepared-command JSON exclusively creates the sibling
`<output-filename>.receipts/browser-runtime.json` as a byte-exact receipt snapshot.
The publisher checks the live receipt identity before and after copying and
verifies the copied bytes against the prepared document's identity. An existing
output or sidecar conflicts without overwrite; copy/authentication failure
does not publish a completed command document. Later local provisioning leaves
earlier snapshots unchanged, and a sidecar never substitutes for current local
authentication.

Test-run evidence retains these sidecars in `build/test-runs`; CI's per-release
evidence tarballs also retain `.tools/browser-runtime/receipt.json` beside the
native provisioning receipt, shared recipe, products and build/test evidence.
Neither receipt fixtures nor metadata-only checks establish full-platform
builds, photographic performance or actual browser/GUI/mobile qualification.

## Licensing and integration ownership

Barry ESM/types/worker policy is MIT, with the project-root `LICENSE`
included in browser products. The adapted Rayon helper retains its upstream
Google/Apache-2.0 attribution and accompanying notices; dependency licenses are
not relabeled MIT. Package assembly authenticates notices and the exact upstream
Rayon shim before applying the one Barry adapter resolution.

Prefer the asynchronous `createWorkerScanner` example above for threaded UI
integration: it owns fatal channels and acknowledges complete close. Direct
owners are realm-confined and must all close before `closeThreadPool()`.
`index.d.ts` documents each public field, units, sentinels and lifetime. Images
are grayscale `Uint8Array`s: `(height - 1) * stride + width` readable bytes are
sufficient, with no final-row padding requirement. Payload byte snapshots,
strings, geometry and prior results remain valid across reuse and close.
