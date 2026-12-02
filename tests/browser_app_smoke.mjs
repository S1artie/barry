// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Driven by tools/verify_browser_app.py with a detached, built app and authenticated engine.
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import {createRequire} from 'node:module';

const cfg = JSON.parse(process.argv[2]);
const require = createRequire(new URL('../tools/browser/package.json', import.meta.url));
const playwright = require('playwright');
const base = '/lab/scanner/';
const vendor = base + cfg.vendor + '/';
const text = '4006381333931';
const js = 'text/javascript';
const types = {'.mjs': js, '.js': js, '.wasm': 'application/wasm', '.html': 'text/html', '.css': 'text/css',
  '.json': 'application/json', '.png': 'image/png'};

// Observe successful wasm-bindgen native construction (the registration follows the
// constructor call). The combined owner is a positive control for BOTH registrations.
// A separate fixture worker entry imports this observer first, then the unchanged
// shipped entry. It is used only for the allocation experiment, not deployment tests.
function observeNativeOwners() {
  const register = FinalizationRegistry.prototype.register;
  FinalizationRegistry.prototype.register = function(target, ...args) {
    const ret = register.call(this, target, ...args);
    if (typeof target.scanGray === 'function' || typeof target.decodeRegionsGray === 'function') {
      self.postMessage({allocationObservation: typeof target.scanGray === 'function' ? 'scanner' : 'decoder'});
    }
    return ret;
  };
}

async function serve(isolated) {
  const requests = [];
  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, 'http://127.0.0.1');
      const pathname = decodeURIComponent(url.pathname);
      if (!pathname.startsWith(base)) { res.writeHead(404).end(); return; }
      let body;
      if (pathname === base + 'test-allocation-worker.mjs') {
        body = `import './test-allocation-observer.mjs'; import ${JSON.stringify(vendor + 'worker-entry.mjs')};`;
      } else if (pathname === base + 'test-allocation-observer.mjs') {
        body = `(${observeNativeOwners.toString()})();`;
      } else {
        const file = path.resolve(cfg.dist, pathname.slice(base.length) || 'index.html');
        if (!file.startsWith(cfg.dist + path.sep)) { res.writeHead(404).end(); return; }
        body = await fs.readFile(file);
      }
      const mime = types[path.extname(pathname)] ?? (pathname === base ? 'text/html' : 'application/octet-stream');
      requests.push({pathname, mime});
      res.writeHead(200, {'Content-Type': mime, 'X-Content-Type-Options': 'nosniff',
        'Cache-Control': pathname.startsWith(vendor) ? 'public, max-age=31536000, immutable' : 'no-cache',
        'Content-Security-Policy': "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'",
        ...(isolated && {'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Embedder-Policy': 'require-corp'})}).end(body);
    } catch (error) {
      res.writeHead(['ENOENT', 'ENOTDIR', 'EISDIR'].includes(error.code) ? 404 : 500).end();
    }
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  return {origin: `http://127.0.0.1:${server.address().port}`, requests,
    close: () => new Promise(resolve => { server.close(resolve); server.closeAllConnections(); })};
}

// Pass-through observation of actual wire messages; never invent a ready/result/ack.
// A camera stress case delays delivery of one real response to its existing listener.
function observePage() {
  const obs = window.smoke = {wire: [], readbacks: 0, holds: false, release: null, allocationProbe: false};
  const capture = new WeakSet();
  const ctx = CanvasRenderingContext2D.prototype;
  const draw = ctx.drawImage, read = ctx.getImageData;
  ctx.drawImage = function(image, ...rest) {
    if (image instanceof HTMLVideoElement) capture.add(this.canvas);
    return draw.call(this, image, ...rest);
  };
  ctx.getImageData = function(...args) {
    if (capture.has(this.canvas)) ++obs.readbacks;
    return read.apply(this, args);
  };
  const NativeWorker = window.Worker;
  window.Worker = class extends NativeWorker {
    constructor(url, options) {
      const observe = obs.allocationProbe && new URL(url, document.baseURI).pathname.endsWith('/worker-entry.mjs');
      super(observe ? new URL('test-allocation-worker.mjs', document.baseURI) : url, options);
      super.addEventListener('message', ({data}) => {
        if (data.allocationObservation || data.type === 'ready' || data.operation === 'close') {
          obs.wire.push({dir: 'in', type: data.type, operation: data.operation, session: data.session,
            profile: data.ownerProfile, version: data.protocolVersion, allocation: data.allocationObservation});
        }
      });
    }
    postMessage(message, ...rest) {
      obs.wire.push({dir: 'out', type: message.type, session: message.session, operation: message.operation,
        bytes: message.args?.[0]?.byteLength, storage: rest[0]?.[0]?.byteLength,
        budget: message.operation === 'scanGray' ? message.args.at(-1).budgetMs : undefined});
      return super.postMessage(message, ...rest);
    }
    addEventListener(name, fn, ...rest) {
      if (name !== 'message' || typeof fn !== 'function') return super.addEventListener(name, fn, ...rest);
      return super.addEventListener(name, event => {
        if (obs.holds && event.data.type === 'result' && event.data.operation === 'scanGray') {
          obs.holds = false;
          obs.release = () => { obs.release = null; fn.call(this, event); };
        } else fn.call(this, event);
      }, ...rest);
    }
  };
}

async function openPage(browser, site, permission) {
  const context = await browser.newContext({viewport: {width: 1100, height: 1050}, serviceWorkers: 'block'});
  const external = [];
  try {
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === site.origin || !['http:', 'https:'].includes(url.protocol)) return route.continue();
      external.push(url.href);
      return route.abort('blockedbyclient');
    });
    if (permission !== undefined) {
      assert.equal(cfg.engine, 'chromium'); // This launch is always synthetic-device-only.
      await context.grantPermissions(permission ? ['camera'] : [], {origin: site.origin});
    }
    await context.addInitScript(observePage);
    const page = await context.newPage();
    page.setDefaultTimeout(45000);
    await page.goto(site.origin + base);
    await status(page, 'open');
    return {page, close: async () => { await context.close(); assert.deepEqual(external, []); }};
  } catch (error) { await context.close(); throw error; }
}

const status = (page, value) => page.waitForFunction(value => document.querySelector('#owner-status')?.textContent.trim() === value, value);
const cameraStatus = (page, value) => page.waitForFunction(value => document.querySelector('#camera-status')?.textContent.trim() === value, value);
const value = (page, selector) => page.locator(selector).evaluate(el => JSON.parse(el.textContent));
async function operation(page, op) {
  await page.locator('#' + op).click();
  await page.waitForFunction(op => JSON.parse(document.querySelector('#result').textContent || 'null')?.operation === op, op);
  const result = await value(page, '#result');
  assert.equal(result.complete, result.stopReason === 0);
  return result;
}
const containsEan = rows => rows.some(row => row.text === text && row.symbology === 'EAN_UPC');
async function closeUi(page) {
  await page.locator('#close').click();
  await status(page, 'closed');
  const wire = await page.evaluate(() => smoke.wire);
  const lastReady = wire.findLast(m => m.type === 'ready');
  assert(lastReady);
  assert(wire.some(m => m.dir === 'in' && m.type === 'result' && m.operation === 'close' && m.session === lastReady.session),
    'closing must receive the actual owner acknowledgement');
}

async function fileApp(page, mode) {
  if (mode === 'threads') {
    await page.locator('#mode').selectOption(mode);
    await page.waitForFunction(() => smoke.wire.filter(m => m.type === 'ready').length === 2);
    await status(page, 'open');
  }
  await page.locator('#formats').selectOption('retail');
  await page.locator('#file').setInputFiles(cfg.png);
  const scan = await operation(page, 'scan');
  assert(containsEan(scan.barcodes));
  const found = await operation(page, 'find');
  assert.equal(found.frameId, scan.frameId);
  assert(found.regions.length > 0 && !('barcodes' in found));
  for (const r of found.regions) {
    assert(!('text' in r) && !('symbology' in r) && Array.isArray(r.corners) && r.corners.length === 8);
  }
  const decoded = await operation(page, 'decode');
  assert(containsEan(decoded.barcodes));
  assert.equal(decoded.localizationMs, 0);
  assert.equal(decoded.frameId, scan.frameId);
  // Clear the previous result via Find before requesting a different decode.
  await operation(page, 'find');
  await page.locator('#corners').fill(JSON.stringify(cfg.corners));
  const external = await operation(page, 'decode');
  assert(containsEan(external.barcodes));
  assert.equal(external.localizationMs, 0);
  await page.locator('#formats').selectOption({label: 'Han Xin Code'});
  await page.locator('#file').setInputFiles(cfg.hanxin);
  const hanXin = await operation(page, 'scan');
  assert.notEqual(hanXin.frameId, scan.frameId);
  assert.equal(hanXin.barcodes.length, 1);
  const [binary] = hanXin.barcodes;
  assert.equal(binary.formatLabel, 'Han Xin Code');
  assert.equal(binary.text, null);
  assert.deepEqual(binary.payloadBytes, [0, 255, 29]);
  const geometry = await operation(page, 'find');
  assert.equal(geometry.frameId, hanXin.frameId);
  assert.equal(geometry.regions.length, 1);
  assert(!('barcodes' in geometry) && !('hanXinInfo' in geometry.regions[0]));
  await page.evaluate(() => { smoke.holds = true; });
  await page.locator('#scan').click();
  await page.waitForFunction(() => !!smoke.release);
  await page.locator('#formats').selectOption('retail');
  assert.equal((await page.locator('#result').innerText()).trim(), '');
  await page.evaluate(() => smoke.release());
  await page.waitForFunction(() => !document.querySelector('#scan').disabled);
  assert.equal((await page.locator('#result').innerText()).trim(), '', 'stale Han Xin reply restored the previous selection');
  await closeUi(page);
  return {scan: scan.barcodes.map(b => b.text), regions: found.regions.length,
    supplied: decoded.barcodes.map(b => b.text), frame: scan.frameId,
    hanXin: {frame: hanXin.frameId, payloadBytes: binary.payloadBytes, regions: geometry.regions.length}};
}

// Run the installed public API in the page's realm (in particular, classify
// errors there, never after Playwright has serialized its own exception).
async function decoderCases({entry, mode, encoded, corners}) {
  const api = await import(entry);
  const check = (value, what) => { if (!value) throw new Error(what); };
  async function rejected(code, fn) {
    try { await fn(); } catch (e) {
      check(api.classifyBarryError(e) === code, `expected ${code}, got ${api.classifyBarryError(e)}: ${e.message}`);
      return;
    }
    throw new Error(`missing ${code} rejection`);
  }
  const execution = {execution: mode, maxParticipants: mode === 'threads' ? 2 : 1};
  const foreign = document.createElement('iframe');
  document.body.append(foreign);
  const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
  const w = 640, h = 480, stride = w + 13, span = (h - 1) * stride + w;
  const memory = mode === 'threads' ? new SharedArrayBuffer(span + 301) : new ArrayBuffer(span + 301);
  const pixels = new foreign.contentWindow.Uint8Array(memory, 31);
  const reload = () => { for (let y = 0; y < h; y++) pixels.set(bytes.subarray(y * w, (y + 1) * w), y * stride); };
  reload();
  const unread = {corners: [-5, 0, 8, 0, 8, 8, -5, 8]};
  const reverse = [6, 7, 4, 5, 2, 3, 0, 1].map(i => corners[i]);
  const readable = {corners: reverse.slice(), ignored: () => {}, get left() { throw new Error('read unused bounds'); }};
  const options = {symbologies: {enabled: ['EAN_UPC']}};
  // Direct serial construction runs on the page; threaded direct setup is worker-only.
  let packedCorners;
  if (mode === 'serial') {
    const mod = await api.default({execution: 'serial'});
    const direct = new mod.RegionDecoder();
    try {
      const packed = direct.decodeRegionsGray(bytes, w, h, w, [readable], options);
      const strided = direct.decodeRegionsGray(pixels, w, h, stride, [unread, readable], options);
      packedCorners = packed.barcodes.find(b => b.text === '4006381333931')?.corners;
      check(packedCorners && JSON.stringify(packedCorners) === JSON.stringify(strided.barcodes.find(b =>
        b.text === '4006381333931')?.corners), 'packed/strided direct geometry parity');
      await rejected('INVALID_ARGUMENT', () => direct.decodeRegionsGray(pixels, w, h, stride,
        [{corners: [0, 0, 4, 3, 0, 3, 4, 0]}]));
    } finally { direct.close(); }
  }
  const start = smoke.wire.length;
  smoke.allocationProbe = true;
  try {
    const both = await api.createWorkerScanner(execution);
    await both.close();
    const control = smoke.wire.slice(start);
    const counts = events => events.filter(e => e.allocation).map(e => e.allocation).sort().join(',');
    check(counts(control) === 'decoder,scanner', 'positive allocation counter control');
    check(control.some(e => e.type === 'ready' && e.profile === 'combined' && e.version === 13), 'combined ready');
    const before = smoke.wire.length;
    const owner = await api.createWorkerRegionDecoder(execution);
    try {
      const boot = smoke.wire.slice(before);
      check(counts(boot) === 'decoder' && boot.at(-1).profile === 'regions', 'regions-only native allocation before ready');
      check(owner.status === 'open' && !('scanGray' in owner) && !('findRegionsGray' in owner), 'regions-only surface');
      check(owner.execution.participantLimit === execution.maxParticipants, 'requested participant allocation');
      const decode = (data, regions) => owner.decodeRegionsGray(data, w, h, stride, regions, options);
      for (const bad of [new Uint8Array(span - 1), new Uint8ClampedArray(span), new DataView(new ArrayBuffer(span))]) {
        await rejected('INVALID_ARGUMENT', () => decode(bad, [readable]));
      }
      await rejected('INVALID_ARGUMENT', () => decode(pixels, [{corners: [0, 0, 4, 3, 0, 3, 4, 0]}]));
      check(owner.status === 'open', 'bad input poisoned owner');
      const guard = {get corners() { throw new Error('read refused proposal'); }};
      const first = decode(pixels, [unread, readable]);
      const pending = decode(pixels.subarray(0, span), [readable]);
      pixels.fill(255); readable.corners.fill(0);
      check(pixels.byteLength === span + 270, 'caller backing store changed');
      await rejected('QUEUE_FULL', () => decode(pixels, [guard]));
      const closing = owner.close();
      check(owner.status === 'closing', 'closing before drain');
      await rejected('CLOSED', () => decode(pixels, [guard]));
      const [one, two] = await Promise.all([first, pending]);
      await closing;
      for (const result of [one, two]) {
        check(result.complete && result.localizationMs === 0 && result.barcodes.some(b =>
          b.text === '4006381333931' && b.eanUpcInfo?.subtype === 'EAN_13'), 'detached EAN decode');
      }
      if (packedCorners) check(JSON.stringify(one.barcodes.find(b => b.text === '4006381333931')?.corners)
        === JSON.stringify(packedCorners), 'worker/direct fitted geometry parity');
      const wire = smoke.wire.slice(before);
      const sends = wire.filter(e => e.dir === 'out' && e.operation === 'decodeRegionsGray');
      check(sends.length === 2 && sends.every(e => e.bytes === span && e.storage === span), 'exact transferred storage');
      check(counts(wire) === 'decoder' && owner.status === 'closed', 'no late full scanner construction');
      check(wire.some(e => e.dir === 'in' && e.operation === 'close' && e.session === boot.at(-1).session), 'decoder close ACK');
      return {profile: 'regions', allocations: counts(wire), span, payload: one.barcodes.map(b => b.text),
        participants: owner.execution.participantLimit, closed: owner.status};
    } finally { await owner.close(); }
  } finally { foreign.remove(); smoke.allocationProbe = false; }
}

async function idleFailure(page, mode) {
  const previous = new Set(page.workers());
  await page.evaluate(async ({entry, mode}) => {
    const api = await import(entry);
    smoke.probe = await api.createWorkerRegionDecoder({execution: mode, maxParticipants: mode === 'threads' ? 2 : 1});
  }, {entry: vendor + 'index.mjs', mode});
  const worker = page.workers().find(w => !previous.has(w) && w.url().endsWith('/worker-entry.mjs'));
  assert(worker, 'expected a new dedicated decoder worker');
  // No synthetic protocol message: fail a real, idle worker after readiness.
  await worker.evaluate(() => { setTimeout(() => { throw new Error('controlled idle worker failure'); }, 0); });
  await page.waitForFunction(() => smoke.probe.status === 'failed');
  const codes = await page.evaluate(async entry => {
    const {classifyBarryError} = await import(entry);
    const result = [];
    for (let i = 0; i < 2; ++i) {
      try { await smoke.probe.decodeRegionsGray(new Uint8Array([255]), 1, 1, 1, []); }
      catch (error) { result.push(classifyBarryError(error)); }
    }
    await smoke.probe.close();
    return result;
  }, vendor + 'index.mjs');
  assert.deepEqual(codes, ['OWNER_FAILED', 'OWNER_FAILED']);
  return codes;
}

async function camera(browser, site) {
  // Separate context, explicitly denied synthetic camera. No host permission prompt.
  const denied = await openPage(browser, site, false);
  try {
    assert.equal(await denied.page.evaluate(async () => (await navigator.permissions.query({name: 'camera'})).state), 'denied');
    await denied.page.locator('#start-camera').click();
    await cameraStatus(denied.page, 'failed');
    assert(await denied.page.locator('#start-camera').isEnabled());
    await denied.page.locator('#file').setInputFiles(cfg.png);
    assert(containsEan((await operation(denied.page, 'scan')).barcodes));
    await closeUi(denied.page);
  } finally { await denied.close(); }

  const session = await openPage(browser, site, true);
  const {page} = session;
  try {
    await page.locator('#formats').selectOption('retail');
    await page.locator('#start-camera').click();
    await cameraStatus(page, 'running');
    // Observe one presentation atomically; the next frame may validly time out.
    const snapshot = await page.waitForFunction(text => {
      const record = JSON.parse(document.querySelector('#result').textContent || 'null')?.barcodes?.find(b => b.text === text);
      if (!record) return null;
      const ctx = document.querySelector('#preview').getContext('2d');
      // This monochrome input has no chromatic pixels. Inspect the actual
      // polygon paint at each projected edge midpoint, not only the readout.
      const edges = Array.from({length: 4}, (_, i) => {
        const a = i * 2, b = (a + 2) % 8, c = record.corners;
        const x = 800 - 1.25 * (c[a] + c[b]) / 2, y = 100 + 1.25 * (c[a + 1] + c[b + 1]) / 2;
        const {data} = ctx.getImageData(Math.round(x) - 2, Math.round(y) - 2, 5, 5);
        for (let p = 0; p < data.length; p += 4) {
          if (data[p + 3] && Math.max(...data.subarray(p, p + 3)) - Math.min(...data.subarray(p, p + 3)) > 50) return true;
        }
        return false;
      });
      const projection = JSON.parse(document.querySelector('#transform').textContent);
      const result = JSON.parse(document.querySelector('#result').textContent);
      window.smoke.tracks = document.querySelector('#camera-source').srcObject.getTracks();
      return {projection, result, edges, tracks: smoke.tracks.map(t => ({kind: t.kind, state: t.readyState,
        width: t.getSettings().width, height: t.getSettings().height})),
        budgets: smoke.wire.filter(m => m.dir === 'out' && m.operation === 'scanGray').map(m => m.budget)};
    }, text);
    const initial = await snapshot.jsonValue();
    await snapshot.dispose();
    assert(initial.edges.every(Boolean), 'returned polygon not painted on the mirrored analyzed still');
    assert.deepEqual(initial.tracks, [{kind: 'video', state: 'live', width: 640, height: 480}]);
    assert.equal(initial.result.frameId, initial.projection.frameId);
    assert.deepEqual(initial.projection.matrix.map(n => n || 0), [-1.25, 0, 0, 1.25, 800, 100]);
    assert(initial.budgets.length && initial.budgets.every(b => b === 100));
    // Sample known interior bar/quiet pixels on the displayed still, not a newer video frame.
    const sampled = await page.locator('#preview').evaluate((canvas, corners) => {
      const ctx = canvas.getContext('2d');
      const sample = x => ctx.getImageData(Math.floor(800 - 1.25 * x), Math.floor(100 + 1.25 * (corners[1] + 30)), 1, 1).data[0];
      return [sample(corners[0] + 1.5), sample(corners[0] - 12)];
    }, cfg.corners);
    assert(sampled[0] < 80 && sampled[1] > 180, `mirrored still did not place bars at submitted coordinates: ${sampled}`);
    await page.locator('#crop').selectOption('center');
    await page.locator('#rotation').selectOption('90');
    await page.waitForFunction(() => {
      const t = JSON.parse(document.querySelector('#transform').textContent || 'null');
      return t?.crop.x === 160 && Math.abs(t.matrix[1] - 2.5) < 1e-6;
    });
    const transformed = await value(page, '#transform');
    // For (160,120,320,240) rotated clockwise, mirrored horizontally, then
    // centered contain in 800 square: x'=100+2.5*(y-120), y'=2.5*(x-160).
    transformed.matrix.forEach((n, i) => assert(Math.abs(n - [0, 2.5, 2.5, 0, -200, -400][i]) < 1e-6));
    const canvas = page.locator('#preview');
    await canvas.scrollIntoViewIfNeeded();
    const point = await canvas.evaluate(el => {
      const box = el.getBoundingClientRect();
      return {x: box.left + box.width * 300 / 800, y: box.top + box.height * 250 / 800};
    });
    await page.mouse.click(point.x, point.y);
    const pointer = await value(page, '#pointer');
    assert(Math.abs(pointer.x - 260) < 2 && Math.abs(pointer.y - 200) < 2, 'inverse pointer mapping');
    await page.evaluate(() => { smoke.holds = true; });
    await page.waitForFunction(() => !!smoke.release);
    const before = await page.evaluate(() => ({reads: smoke.readbacks, stats: JSON.parse(document.querySelector('#camera-stats').textContent)}));
    assert(before.reads > 0 && before.stats.inFlight, 'must hold one genuine admitted camera call');
    await page.waitForFunction(n => JSON.parse(document.querySelector('#camera-stats').textContent).dropped > n, before.stats.dropped);
    assert.equal(await page.evaluate(() => smoke.readbacks), before.reads, 'busy callback read pixels');
    assert.equal((await value(page, '#camera-stats')).converted, before.stats.converted);
    await page.locator('#stop-camera').click();
    await cameraStatus(page, 'stopped');
    assert(await page.evaluate(() => document.querySelector('#camera-source').srcObject === null && smoke.tracks.every(t => t.readyState === 'ended')));
    await page.evaluate(() => smoke.release()); // deliver the real late result
    await status(page, 'closed');
    assert.equal((await page.locator('#result').innerText()).trim(), '');
    assert.equal((await page.locator('#transform').innerText()).trim(), '');
    return {device: 'Chromium Y4M (synthetic)', tracks: initial.tracks, frameId: initial.result.frameId,
      mirroredPixelSamples: sampled, rotatedMatrix: transformed.matrix, inverse: pointer, droppedWhileBusy: true};
  } finally { await session.close(); }
}

async function main() {
  const ordinary = await serve(false);
  try {
    const isolated = await serve(true);
    try {
      const browser = await playwright[cfg.engine].launch({executablePath: cfg.executable, headless: true,
        args: cfg.engine === 'chromium' ? ['--use-fake-device-for-media-stream', `--use-file-for-fake-video-capture=${cfg.y4m}`] : []});
      try {
        const observed = {engine: cfg.engine, version: browser.version(), pinnedRevision: cfg.revision, modes: {}};
        assert.equal(observed.version, cfg.version);
        const encoded = (await fs.readFile(cfg.gray)).toString('base64');
        for (const [site, mode] of [[ordinary, 'serial'], [isolated, 'threads']]) {
          const session = await openPage(browser, site);
          const {page} = session;
          try {
            assert.equal(await page.evaluate(() => crossOriginIsolated), mode === 'threads');
            const file = await fileApp(page, mode);
            // Inspect actual browser GETs before performing any diagnostic fetches.
            const served = site.requests.map(m => m.pathname);
            for (const member of ['index.mjs', 'worker-entry.mjs', `${mode}/barry_wasm.js`, `${mode}/barry_wasm_bg.wasm`]) {
              assert(served.includes(vendor + member), `missing browser resource request ${member}`);
            }
            assert.equal(served.includes(vendor + 'rayon-helper.mjs'), mode === 'threads');
            const assets = await page.evaluate(async vendor => {
              const responses = await Promise.all([vendor + 'worker-entry.mjs', vendor + 'serial/barry_wasm_bg.wasm', vendor + 'missing-chunk.mjs']
                .map(url => fetch(url, {method: 'HEAD'})));
              return responses.map(r => [r.status, r.headers.get('Content-Type')]);
            }, vendor);
            assert.deepEqual(assets, [[200, js], [200, 'application/wasm'], [404, null]]);
            const decoder = await page.evaluate(decoderCases, {entry: vendor + 'index.mjs', mode, encoded, corners: cfg.corners});
            if (mode === 'serial') {
              const code = await page.evaluate(async entry => {
                const api = await import(entry);
                try { const owner = await api.createWorkerScanner({execution: 'threads'}); await owner.close(); }
                catch (e) { return api.classifyBarryError(e); }
              }, vendor + 'index.mjs');
              assert.equal(code, 'INITIALIZATION_FAILED', 'threads on an ordinary origin must not downgrade');
            }
            const terminal = await idleFailure(page, mode);
            observed.modes[mode] = {file, decoder, terminal, requests: [...new Set(served.filter(url => url.startsWith(vendor)))]};
          } finally { await session.close(); }
        }
        if (cfg.engine === 'chromium') observed.camera = await camera(browser, ordinary);
        console.log(JSON.stringify(observed));
      } finally { await browser.close(); }
    } finally { await isolated.close(); }
  } finally { await ordinary.close(); }
}
await main();
