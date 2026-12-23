# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Detached browser application and package-local notice links."""
import hashlib
import json
from pathlib import Path
import re


def compact(dist: Path, members: dict[str, str]) -> dict[str, bytes]:
    """Relink only the SDK copy of the source summary. Keep all original grants."""
    summary = 'THIRD-PARTY-NOTICES.md'
    manifest = 'wasm/NOTICE-MANIFEST.json'
    index = json.loads((dist / members[manifest]).read_bytes())
    rows = {row['destination']: row for row in index['files']}
    expected = {name.removeprefix('wasm/') for name, source in members.items()
                if name.startswith('wasm/notices/') and (dist / source).is_file()}
    expected.update(('LICENSE', 'LICENSE-ASSETS.json', summary))
    if index['schemaVersion'] != 1 or len(rows) != len(index['files']) or rows.keys() != expected:
        raise ValueError('Browser notice inventory mismatch')
    original = (dist / members['wasm/' + summary]).read_bytes()
    if hashlib.sha256(original).hexdigest() != rows[summary]['sha256']:
        raise ValueError('Changed browser notice summary')

    def link(match: re.Match) -> str:
        label, target = match.groups()
        if target.startswith('src/rust/'):
            target = 'notices/barry/' + target.removeprefix('src/rust/')
            if target not in rows:
                raise ValueError(f'Missing browser notice: {target}')
            return f'[{label}]({target})'
        if target in rows or target.startswith(('https://', 'http://', '#')):
            return match.group()
        # The summary also discusses other products. Cite, but don't link to,
        # those checkout-only paths. LICENSE-ASSETS remains a source index.
        return f'{label} (source tree: `{target}`)'

    text = re.sub(r'\[([^\]\n]+)\]\(([^)\n]+)\)', link, original.decode()).encode()
    rows[summary]['sha256'] = hashlib.sha256(text).hexdigest()
    result = {'wasm/' + summary: text, manifest: (json.dumps(index, indent=2) + '\n').encode()}
    for name in result:
        del members[name]
    return result


def files(version: str) -> dict[str, bytes]:
    """Share the canvas and camera code between JS and the strict TypeScript app."""
    examples = {
        'README.md': _GUIDE,
        'index.html': _HTML.replace('@MODE@', 'serial'),
        'threads.html': _HTML.replace('@MODE@', 'threads'),
        'app.js': _JS,
        'app.ts': _TS,
        'camera.js': _CAMERA,
        'serve.py': _SERVER,
        'tsconfig.json': _CONFIG,
    }
    return {'examples/' + name: content.replace('@VERSION@', version).encode()
            for name, content in examples.items()}


_GUIDE = """# First scan: Barry @VERSION@ for browsers

From the extracted SDK root, with Python 3.10+ and a modern browser supporting
ES modules, module workers, crypto.randomUUID and WebAssembly SIMD:

```sh
python3 examples/serve.py
```

Open <http://127.0.0.1:8000/demo/>. The serial worker should read `CODE_39: BARRY`
from the supplied PNG. [Choose your own image or start the camera](#your-images-and-camera).
Images stay in the browser. Leaving the page closes the worker. Use loopback
or HTTPS, not file URLs. Click **Close scanner** to drain and release it
without leaving the page. No npm, bundler, registry, CDN or upload is involved.
Use `py -3` in place of `python3` on Windows with the Python launcher.

Stop the server with Ctrl+C. For an explicit two-participant pool, use a browser
reporting at least two CPUs, shared memory and Wasm atomics:

```sh
python3 examples/serve.py --isolated --port 8001
```

Open <http://127.0.0.1:8001/demo/threads.html>. Expect the same read. Without
isolation the threads page fails; it never switches to serial. Check
`crossOriginIsolated`, `SharedArrayBuffer` and the COOP/COEP headers below.

## Your images and camera

Choose a local PNG or JPEG, then another one. Try `examples/cases/other.png`,
`multiple.png`, `binary.png` and `blank.png` from the same directory. The page
reuses one worker and scans one image at a time. Select **All families** or
one supported family for the next submission. The initial check alone uses
the known answer and an unlimited call. Your images default to 5,000 ms; try
1 ms to exercise a deadline. **Start camera** requires hardware and permission.
Live frames use 200 ms each, skip frames while busy and scale the long side
to at most 1,280 pixels. **Stop camera** releases tracks immediately; controls
wait for any submitted work to drain. The budget starts at `scanGray`, not
when the browser opens a file. It includes snapshot, queue, scan and delivery;
it is cooperative, not a hard timeout. Never submit the same frame to refresh it.

Each JSON result labels the submitted frame and its analyzed dimensions. Files
use browser image orientation and a white background under transparency. Read
`corners` as four unclipped (x,y) pairs; bounds are clipped with exclusive
right and bottom edges. Don't draw them over a later live video frame. Keep
the independent result if you need it after reusing pixels. Count all `barcodes`
including duplicates, even on a partial stop: 0 complete, 1 deadline, 2 region
limit, 3 work limit. A complete empty result means no returned reads, not proof
of absence. An incomplete empty result may have missed work. `text: null`
means unavailable, not `""`. `payloadBytes` is an exact numeric array when
provided (even with text), otherwise null; never infer original bytes from
text. DataBar extra packets stay separate. See [field details](../wasm/README.md#interpret-the-results).

Bad image, camera permission and `INVALID_ARGUMENT` errors don't poison
the worker. Correct the input and try again. A failed scanner is retired:
the page stops capture and submissions, discards late replies, and enables
**Restart scanner**. Restart creates a new worker in the same mode, without
replaying the failed image or starting the camera. Choose an image or click
**Start camera** again. For startup failures fix the deployment first.

For a direct API integration use [the synchronous example](../wasm/README.md#production-deployment-and-threaded-mode).
Close every direct owner before `closeThreadPool()`. Calling it even before or
during `init()` permanently closes that module; pending initialization rejects
with `CLOSED`. Start again in a fresh realm. For a worker use `await scanner.close()`
instead; it drains accepted work and releases its own helpers.

## Local TypeScript application

Install TypeScript 5.2+ before disconnecting if you want to compile the typed
entry point. No dependency resolution is needed in the kit. From the SDK root:

```sh
tsc -p examples
python3 examples/serve.py --typescript
```

Use the same URLs and switches. `app.ts` imports types only: tsconfig resolves
`@slartie/barry` to the extracted `wasm/index.d.ts` and checks the shared camera
code too. Only the emitted app and camera JS replace their plain JS equivalents.
For a separate npm project, install the extracted package locally in a clean
project with `npm install --offline --ignore-scripts --no-audit --no-fund /absolute/path/to/wasm`.
Use its declarations via package exports instead of the example's paths mapping.
This optional install does not deploy the runtime.

## Copy and deploy

`serve.py` copies the entire sibling `wasm/` (not just index.mjs) into a fresh
`demo/barry-@VERSION@/` alongside the HTML, JS and PNG. Do the same under your
application base. Keep all relative names intact: the entry URL is relative to
app.js, the owner and helper worker URLs to their modules, **all same-origin**.
Keep LICENSE, THIRD-PARTY-NOTICES.md, LICENSE-ASSETS.json (source provenance),
NOTICE-MANIFEST.json and notices/ together. See [runtime details](../wasm/README.md).

- Return real HTTP 404s before SPA routing. Check the Network panel for missing
  modules, worker-entry.mjs, rayon-helper.mjs and serial/ or threads/ assets.
  Serve .js and .mjs as text/javascript and .wasm as application/wasm, not HTML.
- Revalidate HTML and app scripts. Never overwrite a cached release: change the
  whole versioned URL on upgrades and invalidate stale service worker entries.
  A worker protocol error can mean mixed versions. The demo uses no-store.
- Apply `worker-src 'self'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'`
  on documents and workers. Check console CSP violations if startup fails.
- For threads send `Cross-Origin-Opener-Policy: same-origin` and
  `Cross-Origin-Embedder-Policy: require-corp` on the page and worker responses
  (the isolated server sends both on every response). External resources must
  comply with CORS/CORP. For camera failures check site and iframe permissions.
"""

_HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<title>Barry @VERSION@ — @MODE@</title>
<h1>Barry @MODE@ worker</h1>
<img src="./barry.png" alt="Code 39: BARRY">
<p><label>Search <select id="family"><option value="">All families</option></select></label>
<label>Image budget <select id="budget"><option value="5000">5000 ms</option>
<option value="200">200 ms</option><option value="1">1 ms</option></select></label></p>
<p><label>Scan image <input type="file" accept="image/*" disabled></label></p>
<button id="start" disabled>Start camera</button>
<button id="stop" disabled>Stop camera</button>
<button id="close" disabled>Close scanner</button>
<button id="restart" disabled>Restart scanner</button>
<p id="summary"></p>
<pre id="result" role="status">Starting…</pre>
<video autoplay muted playsinline width="405"></video>
<script type="module" src="./app.js" data-execution="@MODE@"></script>
</html>
"""

_JS = """import {run} from './camera.js';

const execution = document.querySelector('script').dataset.execution;
const url = new URL('./barry-@VERSION@/index.mjs', import.meta.url);
run(execution, () => import(url.href));
"""

_TS = """import type {Execution} from '@slartie/barry';
import {run} from './camera.js';

const execution: Execution = document.querySelector('script')!.dataset.execution === 'threads'
  ? 'threads' : 'serial';
const url = new URL('./barry-@VERSION@/index.mjs', import.meta.url);
run(execution, (): Promise<typeof import('@slartie/barry')> => import(url.href));
"""

_CONFIG = """{
  "compilerOptions": {
    "target": "ES2022", "module": "ESNext", "moduleResolution": "bundler",
    "strict": true, "exactOptionalPropertyTypes": true,
    "allowJs": true, "checkJs": true, "noEmitOnError": true,
    "types": [], "outDir": "build",
    "paths": {"@slartie/barry": ["../wasm/index.d.ts"]}
  },
  "files": ["app.ts", "camera.js"]
}
"""

_CAMERA = r"""/** @typedef {import('@slartie/barry').WorkerScanner} Scanner */

/** @param {import('@slartie/barry').Barcode} b */
function record(b) {
  const info = b.dataMatrixInfo ?? b.pdf417Info ?? b.aztecInfo ?? b.maxicodeInfo ?? b.dotcodeInfo ?? b.hanXinInfo;
  return {symbology: b.symbology, text: info?.hasText === false ? null : b.text,
    payloadBytes: info ? Array.from(info.payloadBytes) : null,
    extraPackets: b.dataBarInfo?.extraPackets ?? [], corners: b.corners,
    left: b.left, top: b.top, right: b.right, bottom: b.bottom};
}

/** @param {import('@slartie/barry').Execution} execution
 * @param {() => Promise<typeof import('@slartie/barry')>} load */
export function run(execution, load) {
  const result = /** @type {HTMLElement} */ (document.querySelector('#result'));
  const summary = /** @type {HTMLElement} */ (document.querySelector('#summary'));
  const file = /** @type {HTMLInputElement} */ (document.querySelector('input'));
  const family = /** @type {HTMLSelectElement} */ (document.querySelector('#family'));
  const budget = /** @type {HTMLSelectElement} */ (document.querySelector('#budget'));
  const start = /** @type {HTMLButtonElement} */ (document.querySelector('#start'));
  const stop = /** @type {HTMLButtonElement} */ (document.querySelector('#stop'));
  const close = /** @type {HTMLButtonElement} */ (document.querySelector('#close'));
  const restart = /** @type {HTMLButtonElement} */ (document.querySelector('#restart'));
  const video = /** @type {HTMLVideoElement} */ (document.querySelector('video'));
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  let gray = new Uint8Array();
  let generation = 0, ticket = 0, frameId = 0;
  let busy = false;
  /** @type {Scanner | undefined} */
  let scanner;
  /** @type {typeof import('@slartie/barry').classifyBarryError} */
  let classify;

  function controls() {
    close.disabled = !scanner;
    start.disabled = file.disabled = !scanner || busy || !stop.disabled;
  }

  /** @param {string} message */
  function finish(message) {
    ++generation;
    cancelAnimationFrame(ticket);
    const stream = video.srcObject;
    if (stream instanceof MediaStream) stream.getTracks().forEach(track => track.stop());
    video.srcObject = null;
    video.onerror = null;
    stop.disabled = true;
    controls();
    summary.textContent = '';
    result.textContent = message;
  }

  /** @param {string} message */
  async function retire(message) {
    const old = scanner;
    scanner = undefined;
    finish(message);
    const id = generation;
    try { await old?.close(); }
    catch (error) { if (id === generation) result.textContent = `Scanner failed: ${error}`; }
    if (id === generation) restart.disabled = false;
  }

  /** @param {Scanner} owner @param {CanvasImageSource} source
   * @param {number} width @param {number} height @param {number} budgetMs @param {boolean} [fixture] */
  async function scan(owner, source, width, height, budgetMs, fixture = false) {
    if (owner.status !== 'open') { await retire('Scanner failed: worker stopped'); return; }
    if (!ctx) throw new Error('Canvas unavailable');
    if (!width || !height || width > 65535 || height > 65535 || width * height > 100_000_000)
      throw new Error('Invalid image dimensions');
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(source, 0, 0, width, height);
    const {data} = ctx.getImageData(0, 0, width, height);
    if (gray.length !== width * height) gray = new Uint8Array(width * height);
    for (let i = 0, j = 0; i < gray.length; i++, j += 4)
      gray[i] = Math.floor((299 * data[j] + 587 * data[j+1] + 114 * data[j+2] + 500) / 1000);

    const id = generation, frame = ++frameId;
    const selected = owner.supportedSymbologies.find(name => name === family.value);
    const options = selected && !fixture ? {budgetMs, symbologies: {enabled: [selected]}} : {budgetMs};
    busy = true;
    try {
      const {barcodes, complete, stopReason} = await owner.scanGray(gray, width, height, width, options);
      if (id !== generation || owner !== scanner) return;
      if (fixture) {
        // Only the startup fixture is a known-answer check.
        const first = barcodes[0];
        if (!complete || barcodes.length !== 1 || first.symbology !== 'CODE_39' || first.text !== 'BARRY')
          throw new Error('First scan did not return the expected Code 39');
        result.textContent = `${first.symbology}: ${first.text}`;
        return;
      }
      const state = complete ? 'Complete' : `Partial (stop ${stopReason})`;
      summary.textContent = `${state}: ${barcodes.length} read(s) returned`;
      result.textContent = JSON.stringify({frameId: frame, width, height, complete, stopReason,
        barcodes: barcodes.map(record)}, null, 2);
    } catch (error) {
      const code = classify(error);
      if (scanner === owner && (owner.status !== 'open' || code === 'OWNER_FAILED' || code === 'CLOSED')) {
        await retire(`Scanner failed: ${error}`);
      } else throw error;
    } finally {
      busy = false;
      controls();
    }
  }

  /** @param {Blob | HTMLImageElement} image */
  async function still(image) {
    const owner = scanner;
    if (!owner || busy || !stop.disabled) return;
    const id = ++generation;
    file.disabled = start.disabled = true;
    summary.textContent = '';
    result.textContent = 'Scanning…';
    try {
      const fixture = image instanceof HTMLImageElement;
      if (fixture) await image.decode();
      const bitmap = await createImageBitmap(image, {imageOrientation: 'from-image'});
      try {
        if (id === generation) await scan(owner, bitmap, bitmap.width, bitmap.height, fixture ? 0 : Number(budget.value), fixture);
      } finally { bitmap.close(); }
    } catch (error) {
      if (id === generation) finish(`Image failed: ${error}`);
    } finally {
      if (id === generation) controls();
    }
  }

  file.onchange = () => {
    const image = file.files?.[0];
    if (image) void still(image);
    file.value = '';
  };
  stop.onclick = () => finish('Camera stopped');
  start.onclick = async () => {
    const owner = scanner;
    if (!owner || start.disabled) return;
    const id = ++generation;
    stop.disabled = false;
    controls();
    summary.textContent = '';
    result.textContent = 'Starting camera…';
    try {
      const stream = await navigator.mediaDevices.getUserMedia({video: true, audio: false});
      if (id !== generation) { stream.getTracks().forEach(track => track.stop()); return; }
      video.srcObject = stream;
      const disconnected = () => { if (id === generation) finish('Camera disconnected'); };
      video.onerror = disconnected;
      for (const track of stream.getVideoTracks()) {
        if (track.readyState === 'ended') { disconnected(); return; }
        track.onended = disconnected;
      }
      await video.play();
      let last = -1;
      const tick = async () => {
        if (id !== generation) return;
        try {
          if (owner.status !== 'open') { await retire('Scanner failed: camera worker stopped'); return; }
          if (video.readyState >= 2 && video.currentTime !== last) {
            last = video.currentTime;
            const scale = Math.min(1, 1280 / Math.max(video.videoWidth, video.videoHeight));
            await scan(owner, video, Math.max(1, Math.round(video.videoWidth * scale)),
              Math.max(1, Math.round(video.videoHeight * scale)), 200);
            if (id !== generation) return;
          }
          ticket = requestAnimationFrame(tick);
        } catch (error) { if (id === generation) finish(`Scan failed: ${error}`); }
      };
      await tick();
    } catch (error) { if (id === generation) finish(`Camera failed: ${error}`); }
  };

  /** @param {boolean} first */
  async function open(first) {
    restart.disabled = true;
    const id = ++generation;
    result.textContent = 'Starting…';
    try {
      if (execution === 'threads' && !crossOriginIsolated)
        throw new Error('Threads require cross-origin isolation (COOP/COEP)');
      const api = await load();
      if (id !== generation) return;
      classify = api.classifyBarryError;
      const owner = await api.createWorkerScanner({execution, maxParticipants: execution === 'threads' ? 2 : 1});
      if (id !== generation) { await owner.close(); return; }
      scanner = owner;
      if (family.length === 1) for (const name of owner.supportedSymbologies) family.add(new Option(name, name));
      if (first) await still(/** @type {HTMLImageElement} */ (document.querySelector('img')));
      else { result.textContent = 'Ready'; controls(); }
    } catch (error) {
      if (id === generation) await retire(`Startup failed: ${error}`);
    }
  }

  close.onclick = () => retire('Scanner closed');
  restart.onclick = () => open(false);
  window.addEventListener('pagehide', () => void retire('Page suspended'));
  void open(true);
}
"""

_SERVER = '''"""Local development only. Copy the exact package into a clean web root."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--isolated', action='store_true')
parser.add_argument('--typescript', action='store_true')
parser.add_argument('--port', type=int, default=8000)
args = parser.parse_args()


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm'}

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; worker-src 'self'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'")
        if args.isolated:
            self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
            self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        super().end_headers()


examples = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as root:
    app = Path(root) / 'demo'
    shutil.copytree(examples.parent / 'wasm', app / 'barry-@VERSION@')
    for name in ('index.html', 'threads.html', 'barry.png'):
        shutil.copyfile(examples / name, app / name)
    scripts = examples / 'build' if args.typescript else examples
    for name in ('app.js', 'camera.js'):
        shutil.copyfile(scripts / name, app / name)
    from functools import partial
    with ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, directory=root)) as server:
        page = 'threads.html' if args.isolated else ''
        print(f'http://127.0.0.1:{server.server_port}/demo/{page}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
'''
