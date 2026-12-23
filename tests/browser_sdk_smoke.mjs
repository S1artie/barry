// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// node tests/browser_sdk_smoke.mjs EXTRACTED_WASM_SDK [CHROMIUM_EXECUTABLE]
// BARRY_BROWSER_TOOLS may point at a detached prepared tools directory.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import path from 'node:path';
import {createInterface} from 'node:readline';

const require = createRequire(process.env.BARRY_BROWSER_TOOLS
  ? path.resolve(process.env.BARRY_BROWSER_TOOLS, 'package.json') : new URL('../tools/browser/package.json', import.meta.url));
const {chromium} = require('playwright');
const cwd = path.resolve(process.argv[2]);
const examples = path.join(cwd, 'examples');
const cases = JSON.parse(await readFile(path.join(examples, 'cases.json')));
const {version} = JSON.parse(await readFile(path.join(cwd, 'wasm/package.json')));
const tsc = path.join(path.dirname(require.resolve('typescript/package.json')), 'bin/tsc');
execFileSync(process.execPath, [tsc, '-p', 'examples'], {cwd, stdio: 'inherit'});
const browser = await chromium.launch({executablePath: process.argv[3], headless: true,
  args: ['--use-fake-device-for-media-stream']});

// Observe the application's real sessions. Delay a genuine request or response
// at the transport boundary; never manufacture a result, failure or close ack.
function observe() {
  const probe = window.probe = {owners: [], hold: null, release: null};
  const NativeWorker = window.Worker;
  window.Worker = class extends NativeWorker {
    postMessage(data, ...args) {
      if (data.type === 'init') {
        this.owner = {mode: data.execution, session: data.session, scans: 0, released: false};
        probe.owners.push(this.owner);
      }
      if (data.operation === 'scanGray') {
        ++this.owner.scans;
        if (probe.hold === 'request') {
          probe.hold = null;
          probe.release = () => { probe.release = null; super.postMessage(data, ...args); };
          return;
        }
      }
      super.postMessage(data, ...args);
    }
    addEventListener(name, fn, ...args) {
      if (name !== 'message') return super.addEventListener(name, fn, ...args);
      super.addEventListener(name, event => {
        if (event.data.operation === 'close' && event.data.type === 'result') this.owner.acknowledged = true;
        if (probe.hold === 'reply' && event.data.operation === 'scanGray') {
          probe.hold = null;
          probe.release = () => { probe.release = null; fn.call(this, event); };
        } else fn.call(this, event);
      }, ...args);
    }
    terminate() {
      if (this.owner) this.owner.released = true;
      super.terminate();
    }
  };
}

// Run the actual direct module in its own dedicated realm, with a separate
// parent servicing every fatal port even while the owner is blocked in Wasm.
async function direct(page, vendor, mode) {
  const url = vendor + 'index.mjs';
  const created = page.waitForEvent('worker', {predicate: worker => worker.url() === url});
  const parent = await page.evaluateHandle(url => new Worker(url, {type: 'module'}), url);
  const worker = await created;
  try {
    await worker.evaluate(() => {
      self.onmessage = async ({data: {execution, port, pixels, width, height}}) => {
        try {
          const api = await import(self.location.href);
          const threaded = execution === 'threads';
          const options = {execution, maxParticipants: threaded ? 2 : 1, ...(threaded && {fatalPort: port})};
          const initialized = await api.default(options);
          const owner = new initialized.Scanner();
          const decoder = new initialized.RegionDecoder();
          const image = [pixels, width, height, width];
          const invalid = [];
          let read, supplied;
          try {
            for (const readLinkedComponent of [null, 0, 'true']) {
              const bad = {symbologies: {enabled: [], dataBar: {readLinkedComponent}}};
              for (const call of [() => api.validateScanOptions('scanGray', bad), () => owner.scanGray(...image, bad)]) {
                try { call(); } catch (error) { invalid.push(api.classifyBarryError(error)); }
              }
            }
            const linked = {readLinkedComponent: undefined};
            const settings = {symbologies: {enabled: api.supportedSymbologies, dataBar: {...linked}}};
            api.validateScanOptions('scanGray', settings);
            read = owner.scanGray(...image, settings);
            const found = owner.findRegionsGray(...image);
            supplied = decoder.decodeRegionsGray(...image, found.regions);
          } finally {
            decoder.close(); owner.close(); api.closeThreadPool(); api.closeThreadPool();
          }
          const closed = [];
          for (const call of [() => api.default(options), () => new initialized.Scanner(), () => new initialized.RegionDecoder()]) {
            try { await call(); } catch (error) { closed.push(api.classifyBarryError(error)); }
          }
          self.postMessage({mode: initialized.execution, helpers: read.execution.poolHelpers, invalid, closed,
            reads: [read, supplied].map(result => result.barcodes.map(b => [b.symbology, b.text]))});
        } catch (error) { self.postMessage({error: String(error)}); }
      };
    });
    const result = await parent.evaluate(async (owner, execution) => {
      const image = document.querySelector('img');
      const width = image.naturalWidth, height = image.naturalHeight;
      const canvas = document.createElement('canvas');
      canvas.width = width; canvas.height = height;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(image, 0, 0);
      const rgba = ctx.getImageData(0, 0, width, height).data;
      const pixels = Uint8Array.from({length: width * height}, (_, i) => rgba[i * 4]);
      const {port1, port2} = new MessageChannel();
      const ports = [port1];
      let timer;
      try {
        return await new Promise((resolve, reject) => {
          timer = setTimeout(() => reject(new Error('Direct owner did not settle')), 15000);
          function watch(port) {
            port.onmessage = ({data}) => {
              if (data.type === 'barry-helper-port') { ports.push(data.port); watch(data.port); }
              if (data.type === 'barry-helper-fatal') { owner.terminate(); reject(new Error(data.error.message)); }
            };
          }
          watch(port1);
          owner.onerror = event => reject(new Error(event.message));
          owner.onmessage = ({data}) => resolve(data);
          owner.postMessage({execution, port: port2, pixels, width, height}, [port2, pixels.buffer]);
        });
      } finally {
        clearTimeout(timer);
        for (const port of ports) port.close();
      }
    }, mode);
    assert.deepEqual(result, {mode, helpers: Number(mode === 'threads'), invalid: Array(6).fill('INVALID_ARGUMENT'),
      closed: Array(3).fill('CLOSED'), reads: [[['CODE_39', 'BARRY']], [['CODE_39', 'BARRY']]]});
  } finally { await parent.evaluate(owner => owner.terminate()); await parent.dispose(); }
}

const owners = page => page.evaluate(() => probe.owners);
const choose = (page, name) => page.locator('input').setInputFiles(path.join(examples, 'cases', `${name}.png`));
const hold = (page, where) => page.evaluate(where => { probe.hold = where; }, where);
const held = page => page.waitForFunction(() => !!probe.release);
const release = page => page.evaluate(() => probe.release());

async function output(page, name, {partial = false, family} = {}) {
  await page.waitForFunction(() => document.querySelector('#result').textContent.startsWith('{'));
  const value = JSON.parse(await page.locator('#result').textContent());
  const sample = cases[name];
  assert.deepEqual([value.width, value.height], [sample.width, sample.height]);
  assert.equal(value.complete, !partial);
  assert.equal(value.stopReason, partial ? 1 : 0);
  const expected = sample.reads.filter(r => !family || r.family === family);
  assert.equal(value.barcodes.length, expected.length);
  const actual = value.barcodes.map(b => {
    assert.equal(b.corners.length, 8);
    assert(b.corners.every(Number.isFinite));
    assert(0 <= b.left && b.left < b.right && b.right <= value.width);
    assert(0 <= b.top && b.top < b.bottom && b.bottom <= value.height);
    return [b.symbology, b.text, b.payloadBytes];
  });
  assert.deepEqual(actual.sort(), expected.map(r => [r.family, r.text,
    r.hex === null ? null : [...Buffer.from(r.hex, 'hex')]]).sort());
  return value.frameId;
}

async function images(page) {
  const input = page.locator('input');
  await input.setInputFiles({name: 'bad.png', mimeType: 'image/png', buffer: Buffer.from('not PNG')});
  await page.getByText(/Image failed:/).waitFor();
  let frame = 0;
  for (const name of ['other', 'multiple', 'binary', 'blank']) {
    await choose(page, name);
    const next = await output(page, name);
    assert(next > frame);
    frame = next;
  }
  await page.locator('#family').selectOption('CODE_39');
  await choose(page, 'multiple');
  await output(page, 'multiple', {family: 'CODE_39'});
  await page.locator('#family').selectOption('');
  assert.equal((await owners(page)).length, 1);

  // Expire once before work and once AFTER committing a read. Both preserve
  // the public invocation clock and render a partial, never a complete empty.
  for (const [where, name, budget] of [['request', 'blank', '1'], ['reply', 'other', '200']]) {
    await page.locator('#budget').selectOption(budget);
    await hold(page, where);
    await choose(page, name);
    await held(page);
    await page.evaluate(ms => new Promise(resolve => setTimeout(resolve, ms)), Number(budget) + 1);
    await release(page);
    await output(page, name, {partial: true});
  }
  await page.locator('#budget').selectOption('5000');
}

async function camera(page) {
  await hold(page, 'reply');
  await page.locator('#start').click();
  await held(page);
  return page.evaluateHandle(() => document.querySelector('video').srcObject.getVideoTracks()[0]);
}

async function recovery(page, vendor, mode) {
  const origin = new URL(vendor).origin;
  await page.context().grantPermissions([], {origin});
  await page.locator('#start').click();
  await page.getByText(/Camera failed:/).waitFor();
  assert(await page.locator('input').isEnabled());
  assert.equal((await owners(page)).length, 1);
  await page.context().grantPermissions(['camera'], {origin});
  const stopped = await camera(page);
  await page.locator('#stop').click();
  assert.equal(await stopped.evaluate(track => track.readyState), 'ended');
  await release(page);
  await page.locator('input:enabled').waitFor();
  assert.equal(await page.locator('#result').textContent(), 'Camera stopped');

  const isOwner = worker => worker.url() === vendor + 'worker-entry.mjs';
  let worker = page.workers().find(isOwner);
  for (const live of [false, true]) {
    let track;
    if (live) track = await camera(page);
    else { await hold(page, 'reply'); await choose(page, 'multiple'); await held(page); }
    const before = await owners(page);
    await worker.evaluate(() => { setTimeout(() => { throw new Error('test worker failure'); }, 0); });
    await page.getByText(/Scanner failed:/).waitFor();
    if (live) assert.equal(await track.evaluate(value => value.readyState), 'ended');
    assert(await page.locator('input').isDisabled());
    assert(await page.locator('#start').isDisabled());
    const failed = await owners(page);
    assert.equal(failed.length, before.length);
    assert(failed.at(-1).released);
    // Chromium can still report the retired threaded worker while its helpers
    // are shutting down. Target the actual new worker, not a URL-matched peer.
    const replacement = page.waitForEvent('worker', {predicate: isOwner});
    await page.locator('#restart').click();
    worker = await replacement;
    await page.getByText('Ready', {exact: true}).waitFor();
    await release(page); // A genuine late response from the failed session.
    assert.equal(await page.locator('#result').textContent(), 'Ready');
    assert.equal(await page.evaluate(() => document.querySelector('video').srcObject), null);
    const after = await owners(page);
    assert.equal(after.length, before.length + 1);
    assert.notEqual(after.at(-1).session, before.at(-1).session);
    assert.equal(after.at(-1).mode, mode);
    assert.equal(after.at(-1).scans, 0, 'restart must not replay even the fixture');
    await choose(page, 'binary');
    await output(page, 'binary');
  }

  // Healthy shutdown must drain the outstanding frame, not kill the worker.
  await hold(page, 'reply');
  await choose(page, 'multiple');
  await held(page);
  await page.locator('#close').click();
  assert(await page.locator('#restart').isDisabled());
  await release(page);
  await page.locator('#restart:enabled').waitFor();
  const last = (await owners(page)).at(-1);
  assert(last.acknowledged && last.released);
  assert.equal(await page.locator('#result').textContent(), 'Scanner closed');
}

async function check(isolated, typescript) {
  const server = spawn(process.env.PYTHON || 'python3', ['examples/serve.py', '--port', '0',
    ...(isolated ? ['--isolated'] : []), ...(typescript ? ['--typescript'] : [])], {cwd, stdio: ['ignore', 'pipe', 'inherit']});
  const exit = once(server, 'exit');
  try {
    const lines = createInterface({input: server.stdout});
    const [url] = await Promise.race([once(lines, 'line'), exit.then(() => { throw Error('Server failed'); })]);
    const base = new URL('.', url).href;
    assert.equal(new URL(base).pathname, '/demo/');
    const vendor = `${base}barry-${version}/`;
    const page = await browser.newPage({serviceWorkers: 'block'});
    const requests = new Set();
    page.on('request', request => requests.add(request.url()));
    await page.context().route('**/*', route => route.request().url().startsWith(base) ? route.continue() : route.abort());
    await page.addInitScript(observe);
    page.setDefaultTimeout(15000);
    const mode = isolated ? 'threads' : 'serial';
    const module = `${vendor}${mode}/barry_wasm_bg.wasm`;
    for (const [asset, mime] of [[url, 'text/html'], [vendor + 'worker-entry.mjs', 'text/javascript'],
      [vendor + mode + '/barry_wasm.js', 'text/javascript'], [module, 'application/wasm']]) {
      const response = await page.request.get(asset);
      assert.equal(response.status(), 200);
      const headers = response.headers();
      assert.equal(headers['content-type'].split(';')[0], mime);
      assert.equal(headers['cache-control'], 'no-store');
      assert.equal(headers['cross-origin-opener-policy'], isolated ? 'same-origin' : undefined);
      assert.equal(headers['cross-origin-embedder-policy'], isolated ? 'require-corp' : undefined);
    }
    assert.equal((await page.request.get(vendor + 'absent.mjs')).status(), 404);
    await page.goto(url);
    const read = page.getByText('CODE_39: BARRY', {exact: true});
    await read.waitFor();
    assert.equal(await page.evaluate(() => crossOriginIsolated), isolated);
    assert(requests.has(module));
    await images(page);
    await recovery(page, vendor, mode);
    await direct(page, vendor, mode);
    assert(!requests.has(`${vendor}${isolated ? 'serial' : 'threads'}/barry_wasm_bg.wasm`));
    if (!isolated) {
      await page.goto(base + 'threads.html');
      await page.getByText(/Threads require cross-origin isolation/).waitFor();
      await page.locator('#restart').click();
      await page.getByText(/Threads require cross-origin isolation/).waitFor();
      assert.deepEqual(await owners(page), []);
      for (const [asset, change] of [
        [vendor + 'index.mjs', {status: 404, body: 'Missing module'}],
        [vendor + 'index.mjs', {contentType: 'text/html'}],
        [url, {headers: {'content-type': 'text/html', 'content-security-policy': "worker-src 'none'"}}],
      ]) {
        await page.route(asset, async route => route.fulfill({response: await route.fetch(), ...change}));
        await page.goto(url);
        await page.getByText(/Startup failed:/).waitFor();
        await page.unroute(asset);
      }
      // Reproduce a cached app entry referencing a retired deployment.
      const entry = base + 'app.js';
      await page.route(entry, async route => {
        const response = await route.fetch();
        const body = (await response.text()).replace(`barry-${version}/`, 'barry-retired/');
        await route.fulfill({response, body});
      });
      const stale = page.waitForResponse(base + 'barry-retired/index.mjs');
      await page.goto(url);
      assert.equal((await stale).status(), 404);
      await page.getByText(/Startup failed:/).waitFor();
      await page.unroute(entry);
      await page.reload();
      await read.waitFor();
    }
    for (const request of requests) assert(request.startsWith(base), `Non-local request: ${request}`);
    await page.close();
    console.log(JSON.stringify({version, chromium: browser.version(), application: typescript ? 'TypeScript' : 'JS', mode,
      direct: true, worker: true, input: 'other/multiple/binary/blank/invalid/partial', camera: 'synthetic', recovery: true}));
  } finally {
    server.kill();
    await exit;
  }
}

try {
  for (const typescript of [false, true]) {
    for (const isolated of [false, true]) await check(isolated, typescript);
  }
} finally {
  await browser.close();
}
