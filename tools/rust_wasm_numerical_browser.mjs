// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
// The explicit JSON configuration selects package/input/output paths and the
// authenticated browser installation. This driver records runtime observations
// and lifecycle evidence; numerical expectations are compared outside the browser.
// Explicit proof driver. Node hosts files/control only; Wasm executes in a real browser.
import {createRequire} from 'node:module';
import {createServer} from 'node:http';
import {readFile, writeFile, realpath, stat} from 'node:fs/promises';
import {createReadStream, createWriteStream} from 'node:fs';
import {pipeline} from 'node:stream/promises';
import {resolve, sep, extname} from 'node:path';
import {createHash} from 'node:crypto';
import childProcess, {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {setTimeout as delay} from 'node:timers/promises';

const config = JSON.parse(await readFile(process.argv[2], 'utf8'));
const require = createRequire(resolve(config.playwrightRoot, 'package.json'));
// Retain the exact launched child rather than killing by executable name; other
// browser sessions on the host are never cleanup targets.
let child;
const spawn = childProcess.spawn;
childProcess.spawn = function(executable, args, options) {
  const ownedBrowser = resolve(executable) === resolve(config.executable);
  const process = spawn.call(this, executable, args, ownedBrowser ? {...options, detached: false} : options);
  if (ownedBrowser) child = process;
  return process;
};
const playwright = require('playwright');
const packageInfo = require('playwright/package.json');
if (packageInfo.version !== '1.64.1') throw new Error('numerical proof requires installed Playwright 1.64.1');
if (!['chromium', 'firefox', 'webkit'].includes(config.engine)) throw new Error('invalid browser engine');
if (!['serial', 'threads'].includes(config.mode)) throw new Error('invalid execution mode');
// A passed report requires outputs AND teardown, not merely a completed Wasm call.
// requests/console/errors retain transport diagnostics; lifecycle records distinguish
// worker acknowledgement, process reaping and HTTP closure.
const report = {schema_version: 1, status: 'incomplete', engine: config.engine, execution: config.mode,
  playwrightVersion: packageInfo.version, node: {path: process.execPath, version: process.version},
  lifecycle: {closeAcknowledged: false, browserReaped: false, httpClosed: false},
  errors: [], requests: [], console: []};
const output = resolve(config.output);
const resultPath = resolve(output, 'runtime.json');
/** Persist current evidence, including incomplete/failed states on interruption. */
const save = () => writeFile(resultPath, JSON.stringify(report, null, 2) + '\n');
let browserServer, browser, context, page;
let closing;
let aborted = false;
// sockets and inflight cover server teardown; uploads admits each section once.
// root is canonical so served package symlinks cannot escape the selected snapshot.
const sockets = new Set();
const uploads = new Set();
const inflight = new Set();
const root = await realpath(config.package);
const types = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm'};
// Serve only the local fixture/package closure. COOP/COEP are enabled exclusively
// for threaded mode so isolation itself is an observed precondition.
const server = createServer((request, response) => {
  const task = (async () => {
    if (config.mode === 'threads') {
      response.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
      response.setHeader('Cross-Origin-Embedder-Policy', 'require-corp');
    }
    response.setHeader('Cache-Control', 'no-store');
    const pathname = new URL(request.url, 'http://127.0.0.1').pathname;
    report.requests.push({method: request.method, path: pathname});
    // Exclusive creation prevents overwriting earlier observations; stream bounds
    // constrain fixture uploads without changing or interpreting numerical bytes.
    if (request.method === 'POST' && /^\/results\/(kernels|states|graphs)\.bin$/.test(pathname)) {
      const name = pathname.slice('/results/'.length);
      if (uploads.has(name)) throw new Error('duplicate numerical output upload');
      uploads.add(name);
      let received = 0;
      request.on('data', chunk => {
        received += chunk.length;
        if (received > 64 * 1024 * 1024) request.destroy(new Error('numerical output exceeds fixture bound'));
      });
      await pipeline(request, createWriteStream(resolve(output, name), {flags: 'wx'}));
      response.end('saved');
      return;
    }
    if (request.method !== 'GET') { response.writeHead(405).end(); return; }
    if (pathname === '/') {
      response.setHeader('Content-Type', 'text/html');
      response.end('<!doctype html><title>Barry numerical proof</title>');
      return;
    }
    let path;
    if (pathname === '/driver.mjs') path = config.worker;
    else if (pathname === '/kernels.input') path = config.input;
    // Decode before traversal checks, then canonicalize before the containment test.
    else if (pathname.startsWith('/pkg/')) {
      const relative = decodeURIComponent(pathname.slice('/pkg/'.length));
      if (relative.includes('\\') || relative.split('/').includes('..')) throw new Error('invalid package URL');
      path = await realpath(resolve(root, relative));
      if (!path.startsWith(root + sep)) throw new Error('package URL outside proof package');
    } else { response.writeHead(404).end(); return; }
    response.setHeader('Content-Type', types[extname(path)] ?? 'application/octet-stream');
    response.setHeader('Content-Length', (await stat(path)).size);
    await pipeline(createReadStream(path), response);
  })();
  inflight.add(task);
  task.catch(error => {
    report.errors.push(String(error.stack ?? error));
    if (!response.headersSent) response.writeHead(500);
    response.end();
  }).finally(() => inflight.delete(task));
});
server.on('connection', socket => { sockets.add(socket); socket.on('close', () => sockets.delete(socket)); });
/** Snapshot pid/parent/start identity so reused process IDs do not imply survival. */
async function processTable() {
  const {stdout} = await promisify(execFile)('/bin/ps', ['-axo', 'pid=,ppid=,lstart='], {timeout: 5000});
  return stdout.split('\n').flatMap(line => {
    const match = line.match(/^\s*(\d+)\s+(\d+)\s+(.+)$/);
    return match ? [{pid: Number(match[1]), ppid: Number(match[2]), started: match[3].trim()}] : [];
  });
}

/** Collect only descendants of our launched browser by parent closure. */
async function ownedProcesses() {
  if (!child) return [];
  const table = await processTable();
  const owned = new Set([child.pid]);
  let previous = 0;
  while (previous !== owned.size) {
    previous = owned.size;
    for (const row of table) if (owned.has(row.ppid)) owned.add(row.pid);
  }
  return table.filter(row => owned.has(row.pid));
}
/** Bound cleanup transport waits, independently of numerical algorithm deadlines. */
async function bounded(promise, label, milliseconds = 5000) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(label + ' cleanup watchdog')), milliseconds);
    })]);
  } finally { clearTimeout(timer); }
}

/**
 * Share one teardown promise across normal completion, failure and signal paths.
 * Ask a completed owner to drain first, then terminate/close the browser, verify
 * descendant disappearance and drain HTTP tasks. Errors remain evidence even if
 * later cleanup succeeds; no cleanup success can turn failed computation green.
 */
async function cleanup() {
  if (closing) return closing;
  closing = (async () => {
    try { report.lifecycle.ownedProcessesBeforeClose = await ownedProcesses(); }
    catch (error) { report.errors.push('process inventory: ' + String(error)); }
    if (page && !page.isClosed() && report.lifecycle.fixtureCompleted && !aborted) {
      try {
        report.close = await bounded(page.evaluate(() => window.numericalRequest('close')), 'owner close');
        report.lifecycle.closeAcknowledged = report.close.closed === true && report.close.activeHelpers === 0;
      } catch (error) { report.errors.push('owner close: ' + String(error)); }
    }
    if (page && !page.isClosed()) {
      try { await bounded(page.evaluate(() => window.numericalOwner?.terminate()), 'owner termination'); }
      catch (error) { report.errors.push('owner termination: ' + String(error)); }
    }
    try { if (browserServer) await bounded(browserServer.close(), 'browser close'); }
    catch (error) {
      report.errors.push(String(error));
      try { await bounded(browserServer.kill(), 'launched browser kill'); }
      catch (failure) { report.errors.push(String(failure)); }
    }
    if (child) {
      if (child.exitCode === null && child.signalCode === null) {
        await new Promise((accept, reject) => {
          const timer = setTimeout(() => reject(new Error('launched browser did not reap')), 10000);
          child.once('exit', () => { clearTimeout(timer); accept(); });
        }).catch(error => report.errors.push(String(error)));
      }
      report.lifecycle.browserReaped = child.exitCode !== null || child.signalCode !== null;
      report.lifecycle.browserExitCode = child.exitCode;
      report.lifecycle.browserExitSignal = child.signalCode;
    }
    try {
    // Match both pid and recorded start identity before classifying a survivor.
    if (report.lifecycle.ownedProcessesBeforeClose) {
      let survivors = [];
      const deadline = Date.now() + 5000;
      do {
        const current = await processTable();
        survivors = report.lifecycle.ownedProcessesBeforeClose.filter(old =>
          current.some(now => old.pid === now.pid && old.started === now.started));
        if (survivors.length) await delay(100);
      } while (survivors.length && Date.now() < deadline);
      report.lifecycle.survivingOwnedProcesses = survivors;
      report.lifecycle.fullChildCleanup = survivors.length === 0;
      if (survivors.length) report.errors.push('launched browser descendants survived normal close');
    }
    } catch (error) { report.errors.push('child cleanup inventory: ' + String(error)); }
    for (const socket of sockets) socket.destroy();
    if (server.listening) await new Promise(accept => server.close(accept));
    await Promise.allSettled([...inflight]);
    report.lifecycle.httpClosed = !server.listening;
  })();
  return closing;
}
// Signals use the same teardown and preserve a failed report before exiting.
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => {
  aborted = true;
  report.status = 'failed';
  report.errors.push('received ' + signal);
  cleanup().catch(error => report.errors.push(String(error))).finally(async () => {
    await save(); process.exit(1);
  });
});

try {
  await new Promise((accept, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', accept);
  });
  const url = `http://127.0.0.1:${server.address().port}`;
  browserServer = await playwright[config.engine].launchServer({
    executablePath: config.executable, headless: true, timeout: 60000,
  });
  child = browserServer.process();
  report.browser = {executable: await realpath(config.executable), pid: child.pid, argv: child.spawnargs,
    executableSha256: createHash('sha256').update(await readFile(config.executable)).digest('hex')};
  await save();
  browser = await playwright[config.engine].connect(browserServer.wsEndpoint());
  report.browser.version = browser.version();
  // Disable service workers and external origins: every executable/input byte
  // must come from this selected local package, not a cache or network fallback.
  context = await browser.newContext({serviceWorkers: 'block'});
  await context.route('**/*', route => {
    if (new URL(route.request().url()).origin === url) return route.continue();
    report.errors.push('refused external request: ' + route.request().url());
    return route.abort('blockedbyclient');
  });
  page = await context.newPage();
  page.on('console', message => report.console.push({type: message.type(), text: message.text()}));
  page.on('pageerror', error => report.errors.push('page error: ' + String(error)));
  page.on('crash', () => report.errors.push('browser page crashed'));
  page.setDefaultTimeout(60000);
  await page.goto(url, {waitUntil: 'load'});
  report.page = await page.evaluate(() => ({userAgent: navigator.userAgent, crossOriginIsolated}));
  if (report.page.crossOriginIsolated !== (config.mode === 'threads')) throw new Error('page isolation mismatch');
  await page.evaluate(() => {
    // Page owns request promises and fatal ports; the worker owns Wasm and helpers.
    // IDs map replies to their original waiter, including asynchronous failures.
    const pending = new Map();
    let sequence = 0;
    const helperPorts = new Set();
    const fatalChannel = new MessageChannel();
    window.numericalOwner = new Worker('/driver.mjs', {type: 'module', name: 'barry-numerical-proof-owner'});
    /** Reject all outstanding requests and revoke helper/owner transport on fatality. */
    const fail = error => {
      for (const {reject, timer} of pending.values()) { clearTimeout(timer); reject(error); }
      pending.clear();
      for (const port of helperPorts) port.close();
      helperPorts.clear();
      fatalChannel.port1.close();
      window.numericalOwner.terminate();
    };
    /** Forward current helper failures without treating them as normal replies. */
    const fatalReport = ({data}) => {
      if (data?.type === 'barry-helper-fatal') fail(new Error('numerical helper fatal: ' + data.error?.message));
    };
    fatalChannel.port1.onmessage = event => {
      const {data} = event;
      if (data?.type === 'barry-helper-port') {
        if (data.protocolVersion !== 11 || !(data.port instanceof MessagePort)) { fail(new Error('invalid numerical helper port')); return; }
        helperPorts.add(data.port);
        data.port.onmessage = fatalReport;
        data.port.onmessageerror = () => fail(new Error('numerical helper fatal-port message error'));
      } else fatalReport(event);
    };
    fatalChannel.port1.onmessageerror = () => fail(new Error('numerical fatal-port message error'));
    window.numericalOwner.onerror = event => fail(new Error('numerical worker error: ' + event.message));
    window.numericalOwner.onmessageerror = () => fail(new Error('numerical worker message error'));
    // A close acknowledgement releases ports only after the worker reports drain.
    window.numericalOwner.onmessage = ({data}) => {
      const request = pending.get(data.id);
      if (!request) { fail(new Error('unexpected numerical worker response ID')); return; }
      pending.delete(data.id); clearTimeout(request.timer);
      if (data.ok) {
        if (data.result?.closed) {
          for (const port of helperPorts) port.close();
          helperPorts.clear();
          fatalChannel.port1.close();
        }
        request.resolve(data.result);
      } else request.reject(new Error(data.error + (data.cleanupError ? '\ncleanup: ' + data.cleanupError : '')));
    };
    // Requests carry no numerical expectations. Initialization transfers the fatal
    // port once and uses the page time origin as the common deadline epoch.
    window.numericalRequest = (operation, extra = {}) => new Promise((resolve, reject) => {
      const id = ++sequence;
      // A diagnostic watchdog, not an algorithm deadline or timing gate.
      const timer = setTimeout(() => { pending.delete(id); reject(new Error('numerical proof transport watchdog: ' + operation)); }, 600000);
      pending.set(id, {resolve, reject, timer});
      const message = {id, operation, ...extra};
      const transfer = [];
      if (operation === 'initialize') {
        message.commonTimeOrigin = performance.timeOrigin;
        message.fatalPort = fatalChannel.port2;
        transfer.push(fatalChannel.port2);
      }
      window.numericalOwner.postMessage(message, transfer);
    });
  });
  // Record initialization separately: fixture leaves remain unbound even when a
  // production helper pool was successfully started for the threaded package.
  report.initialization = await page.evaluate(({mode, participants}) =>
    window.numericalRequest('initialize', {mode, participants}),
    {mode: config.mode, participants: config.participants ?? (config.mode === 'threads' ? 2 : 1)});
  if (report.initialization.workerProtocolVersion !== 12 || report.initialization.optionsContractVersion !== 6 ||
      report.initialization.supportedSymbologies !== 0x7ee70) throw new Error('incompatible numerical proof owner readiness');
  report.lifecycle.ready = true;
  report.result = await page.evaluate(() => window.numericalRequest('run'));
  if (uploads.size !== 3) throw new Error('incomplete numerical proof output');
  report.lifecycle.fixtureCompleted = true;
  await cleanup();
  // Computation alone is insufficient: leaked workers/processes fail this proof.
  if (!report.lifecycle.closeAcknowledged || !report.lifecycle.browserReaped || !report.lifecycle.fullChildCleanup ||
      !report.lifecycle.httpClosed || report.errors.length) {
    throw new Error('numerical proof lifecycle/browser error; see runtime.json');
  }
  report.status = 'passed';
} catch (error) {
  report.status = 'failed';
  report.errors.push(String(error.stack ?? error));
  try { await cleanup(); } catch (failure) { report.errors.push('cleanup: ' + String(failure)); }
  process.exitCode = 1;
} finally {
  report.completedAt = new Date().toISOString();
  await save();
}
