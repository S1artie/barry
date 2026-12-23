// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {cp, mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import init, {Scanner, classifyBarryError} from '../src/wasm/js/index.mjs';
import {tagError, errorRecord, remoteError} from '../src/wasm/js/barry-error.mjs';
import {imageSpan, snapshotImage, canonicalRegions} from '../src/wasm/js/frame-input.mjs';

const hasCode = code => error => classifyBarryError(error) === code;

test('borrow and snapshot exactly the foreign view window, without invoking caller hooks', () => {
  const view = vm.runInNewContext('new Uint8Array([77, 10, 20, 99, 98, 30, 40, 66]).subarray(1)');
  const trap = () => { throw new Error('inspected caller decoration'); };
  for (const key of [Symbol.toStringTag, Symbol.iterator, 'byteLength', 'byteOffset', 'buffer', 'subarray', 'constructor']) {
    Object.defineProperty(view, key, {get: trap});
  }
  const span = imageSpan(view, 2, 2, 4);
  const copy = snapshotImage(view, 2, 2, 4);
  assert.equal(span.byteOffset, 1);
  assert.deepEqual([...span], [10, 20, 99, 98, 30, 40]);
  assert.deepEqual(copy, span);
  assert.equal(copy.buffer.byteLength, 6);
  view[0] = 42;
  assert.equal(span[0], 42);
  assert.equal(copy[0], 10);
  structuredClone(copy, {transfer: [copy.buffer]});
  assert.equal(view[6], 66);
});

test('shared input becomes an ordinary private buffer; other views and short windows reject', () => {
  const shared = new Uint8Array(new SharedArrayBuffer(9), 2, 6);
  shared.fill(88);
  const copy = snapshotImage(shared, 2, 2, 4);
  assert.ok(copy.buffer instanceof ArrayBuffer);
  shared.fill(0);
  assert.deepEqual([...copy], [88, 88, 88, 88, 88, 88]);
  for (const bad of [new Uint8ClampedArray(8), new Int8Array(8), new DataView(new ArrayBuffer(8)), {}]) {
    Object.defineProperty(bad, Symbol.toStringTag, {value: 'Uint8Array'});
    assert.throws(() => imageSpan(bad, 2, 2, 4), e => e instanceof TypeError && hasCode('INVALID_ARGUMENT')(e));
  }
  for (const args of [[new Uint8Array(5), 2, 2, 4], [shared, 65535, 65535, 65535],
    [shared, 2, 2, 0xffffffff], [shared, 2, 2, 1], [shared, 0, 1, 1]]) {
    assert.throws(() => imageSpan(...args), hasCode('INVALID_ARGUMENT'));
  }
});

test('canonical rings read eight numbers once and no bounds, callback, iterator or toJSON', () => {
  const original = [-1, -2, 3, -2, 3, 4, -1, 4];
  const reverse = [3, 4, 3, -2, -1, -2, -1, 4];
  const reads = Array(8).fill(0);
  const corners = reverse.map(() => 0);
  for (let i = 0; i < 8; i++) Object.defineProperty(corners, i, {get() { reads[i]++; return reverse[i]; }});
  const trap = () => { throw new Error('foreign hook'); };
  const list = [{corners, get left() { return trap(); }, get toJSON() { return trap(); }, callback: trap}];
  Object.defineProperty(list, Symbol.iterator, {get: trap});
  Object.defineProperty(corners, Symbol.iterator, {get: trap});
  const result = canonicalRegions(list);
  assert.deepEqual(result, [{corners: original}]);
  assert.deepEqual(reads, Array(8).fill(1));
  reverse.fill(11);
  assert.deepEqual(result[0].corners, original);
  const rejected = hasCode('INVALID_ARGUMENT');
  for (const bad of [[0, 0, 4, 4, 0, 4, 4, 0], [0, 0, 0, 1, 0, 2, 0, 4],
    [0, 0, 1, 0, 1, 1e-10, 0, 1e-10], [0, 0, 1e308, 0, 1e308, 1e308, 0, 1e308],
    [0, 0, 4, 0, 4, NaN, 0, 4], [0, 0]]) {
    assert.throws(() => canonicalRegions([{corners: bad}]), rejected);
  }
  assert.throws(() => canonicalRegions(new Array(129)), rejected);
  assert.throws(() => canonicalRegions([{get corners() { throw new RangeError('source unavailable'); }}]), rejected);
});

test('bounded cloneable diagnostics classify structurally and carry one cause across realms', () => {
  const error = vm.runInNewContext(`Object.assign(new TypeError('outer', {cause: new RangeError('inner')}),
    {fatal: true, extra: () => {}, barryCode: 'OWNER_FAILED'})`);
  error.cause.cause = error;
  error.cause.stack = 'x'.repeat(65536);
  const wire = structuredClone(errorRecord(error));
  assert.equal(wire.cause.stack.length, 8192);
  assert.equal(wire.cause.cause, undefined);
  assert.equal(wire.extra, undefined);
  const received = remoteError(wire);
  assert.equal(classifyBarryError(received), 'OWNER_FAILED');
  assert.equal(received.name, 'TypeError');
  assert.equal(received.message, 'outer');
  assert.equal(received.fatal, true);
  assert.equal(received.cause.name, 'RangeError');
  assert.equal(received.cause.message, 'inner');
  assert.equal(received.cause.stack, wire.cause.stack);
  assert.equal(tagError(error, 'INVALID_ARGUMENT'), error);
  assert.equal(classifyBarryError(error), 'INVALID_ARGUMENT');
  for (const unknown of [null, 'closed', new Error('queue is full'), {barryCode: 'NOT_A_CODE'},
    {get barryCode() { throw new Error(); }}]) assert.equal(classifyBarryError(unknown), undefined);
  const frozen = Object.freeze(new RangeError('immutable'));
  const wrapped = tagError(frozen, 'INVALID_ARGUMENT');
  assert.equal(wrapped.cause, frozen);
  assert.equal(wrapped.name, 'RangeError');
  assert.equal(wrapped.message, 'immutable');
  assert.equal(classifyBarryError(wrapped), 'INVALID_ARGUMENT');
});

test('direct initialization distinguishes deployment from rejected options without allocating an owner', async () => {
  assert.throws(() => new Scanner(), hasCode('INITIALIZATION_FAILED'));
  await assert.rejects(init({execution: 'guess'}), hasCode('INVALID_ARGUMENT'));
  await assert.rejects(init({get execution() { throw new Error('option read failed'); }}), hasCode('INVALID_ARGUMENT'));
  await assert.rejects(init({execution: 'threads'}), hasCode('INITIALIZATION_FAILED'));
});

async function directModule(t) {
  const dir = await mkdtemp(join(tmpdir(), 'barry-direct-contract-'));
  t.after(() => rm(dir, {recursive: true, force: true}));
  const navigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {hardwareConcurrency: 4}});
  t.after(() => {
    if (navigator) Object.defineProperty(globalThis, 'navigator', navigator);
    else delete globalThis.navigator;
  });
  await cp(new URL('../src/wasm/js/', import.meta.url), dir, {recursive: true});
  await writeFile(join(dir, 'package.json'), '{"type":"module"}');
  const api = await import(pathToFileURL(join(dir, 'index.mjs')).href);
  return {dir, api};
}

test('direct shutdown is terminal before init, including from option getters', async t => {
  for (const before of [true, false]) await t.test(before ? 'before' : 'getter', async sub => {
    const {api} = await directModule(sub);
    if (before) api.closeThreadPool();
    await assert.rejects(api.default({get maxParticipants() { api.closeThreadPool(); return 1; }}), hasCode('CLOSED'));
    api.closeThreadPool();
    await assert.rejects(api.default(), hasCode('CLOSED'));
    assert.throws(() => new api.Scanner(), hasCode('CLOSED'));
    assert.throws(() => new api.RegionDecoder(), hasCode('CLOSED'));
  });
});

// Control the await boundaries of the generated binding. The facade, helper
// transport, message channels and helper readiness protocol are the real ones.
async function threadedModule(t) {
  const {dir, api} = await directModule(t);
  const helpers = [];
  class Helper extends EventTarget {
    terminations = 0;
    postMessage({fatalPort}) { this.port = fatalPort; helpers.push(this); }
    terminate() { ++this.terminations; this.port.close(); }
    ready() {
      this.dispatchEvent(new MessageEvent('message', {data: {type: 'wasm_bindgen_worker_ready',
        protocolVersion: 13, optionsContractVersion: 6, supportedSymbologies: 0xfee70, resourceFetchMs: 1}}));
    }
  }
  for (const [name, value] of Object.entries({crossOriginIsolated: true, DedicatedWorkerGlobalScope: Object, Worker: Helper})) {
    const original = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, {configurable: true, value});
    t.after(() => {
      if (original) Object.defineProperty(globalThis, name, original);
      else delete globalThis[name];
    });
  }
  const {port1, port2} = new MessageChannel();
  const helperPort = new Promise(resolve => {
    port1.onmessage = ({data}) => {
      if (data.port) { data.port.close(); resolve(); }
    };
  });
  const portClosed = new Promise(resolve => port1.addEventListener('close', resolve, {once: true}));
  t.after(() => { api.closeThreadPool(); port1.close(); port2.close(); });
  const open = () => api.default({execution: 'threads', maxParticipants: 2, fatalPort: port2});
  await mkdir(join(dir, 'threads'));
  const generated = join(dir, 'threads', 'barry_wasm.js');
  await writeFile(generated, `
    import {startWorkers} from '../thread-pool.mjs';
    let enter, finish, dispose;
    export const entered = new Promise(resolve => enter = resolve);
    const gate = new Promise(resolve => finish = resolve);
    export const closed = new Promise(resolve => dispose = resolve);
    export const calls = {builds: 0, closes: 0, clocks: 0};
    export function resume() { finish(); }
    export default function init() { enter(); return gate; }
    export const optionsContractVersion = () => 6;
    export const ownerProfileProtocolVersion13 = () => 13;
    export const supportedSymbologies = () => 0xfee70;
    export const initializeClock = () => { ++calls.clocks; };
    const memory = new WebAssembly.Memory({initial: 1, maximum: 1, shared: true});
    export const wasmMemory = () => memory;
    export function initializeThreadPool() {
      const module = new WebAssembly.Module(new Uint8Array([0,97,115,109,1,0,0,0]));
      return startWorkers(module, memory, {numThreads: () => 1, receiver: () => 1,
        mainJS: () => import.meta.url, build() { ++calls.builds; }});
    }
    export function closeThreadPool() {
      ++calls.closes; dispose();
      if (calls.failClose) throw new Error('cleanup failed');
    }`);
  return {api, open, helpers, helperPort, portClosed,
    transport: () => import(pathToFileURL(join(dir, 'thread-pool.mjs')).href),
    artifact: () => import(pathToFileURL(generated).href)};
}

for (const stage of ['import', 'Wasm', 'helper', 'ready']) {
  test(`direct pool close at ${stage} retires startup and refuses reopening`, {timeout: 5000}, async t => {
    const {api, open, helpers, helperPort, portClosed, transport, artifact} = await threadedModule(t);
    const first = open(), second = open();
    if (stage === 'import') {
      api.closeThreadPool();
      await Promise.all([assert.rejects(first, hasCode('CLOSED')), assert.rejects(second, hasCode('CLOSED')), portClosed]);
      const pool = await transport();
      assert.throws(() => pool.configureThreadPool({commonTimeOrigin: 1, participants: 2}), /closed/);
    } else {
      const glue = await artifact();
      await glue.entered;
      if (stage !== 'Wasm') { glue.resume(); await helperPort; }
      if (stage === 'ready') {
        helpers[0].ready();
        assert.equal(await first, await second);
        assert.equal(glue.calls.builds, 1);
      }
      api.closeThreadPool();
      if (stage !== 'ready') {
        await Promise.all([assert.rejects(first, hasCode('CLOSED')), assert.rejects(second, hasCode('CLOSED'))]);
      }
      if (stage === 'Wasm') glue.resume(); // Must not be needed to reject init.
      if (stage === 'helper') helpers[0].ready(); // Late acknowledgements cannot build a pool.
      await Promise.all([portClosed, glue.closed]);
      assert.equal(glue.calls.clocks, stage === 'Wasm' ? 0 : 1);
      assert.equal(glue.calls.builds, stage === 'ready' ? 1 : 0);
      assert.equal(glue.calls.closes, 1);
      assert.deepEqual(helpers.map(helper => helper.terminations), stage === 'Wasm' ? [] : [1]);
      assert.equal((await transport()).threadPoolHelperCount(), 0);
    }
    api.closeThreadPool();
    await assert.rejects(open(), hasCode('CLOSED'));
    assert.throws(() => new api.Scanner(), hasCode('CLOSED'));
    assert.throws(() => new api.RegionDecoder(), hasCode('CLOSED'));
  });
}

test('direct helper failure survives cleanup failure and is cached without reopening', {timeout: 5000}, async t => {
  const {api, open, helpers, helperPort, portClosed, artifact} = await threadedModule(t);
  const glue = await artifact();
  glue.calls.failClose = true;
  glue.resume();
  const pending = open();
  await helperPort;
  const cause = new Error('helper bootstrap failed');
  helpers[0].dispatchEvent(Object.assign(new Event('error'), {error: cause}));
  await assert.rejects(pending, error => error === cause && hasCode('INITIALIZATION_FAILED')(error));
  await assert.rejects(open(), error => error === cause);
  await portClosed;
  api.closeThreadPool();
  assert.equal(helpers[0].terminations, 1);
  assert.equal(glue.calls.closes, 1);
});

test('direct owners forward the tenth selection word and reject linked output on a primary-only call', async t => {
  const {dir, api} = await directModule(t);
  await mkdir(join(dir, 'serial'));
  const generated = join(dir, 'serial', 'barry_wasm.js');
  await writeFile(generated, `
    const memory = new WebAssembly.Memory({initial: 1});
    export const calls = [];
    export const barcodes = [];
    export default function init() {}
    export const optionsContractVersion = () => 6;
    export const ownerProfileProtocolVersion13 = () => 13;
    export const supportedSymbologies = () => 0xfee70;
    export const initializeClock = () => {};
    export const wasmMemory = () => memory;
    class Owner {
      reserveInput(length) { this.inputCapacity = length; return 0; }
      free() {}
      __destroy_into_raw() {}
      result(operation, args) {
        calls.push([operation, ...args.slice(0, -1)]);
        return {complete: true, stopReason: 0, elapsedMs: 0,
          execution: {availableCpus: 4, participantLimit: 1, poolHelpers: 0, participantsUsed: 0, peakParticipants: 0},
          ...(operation === 'find' ? {regions: []} : {barcodes: structuredClone(barcodes), localizationMs: 0})};
      }
    }
    export class WasmScanner extends Owner {
      scanGray(...args) { return this.result('scan', args); }
      findRegionsGray(...args) { return this.result('find', args); }
    }
    export class WasmRegionDecoder extends Owner {
      decodeRegionsGray(...args) { return this.result('decode', args); }
    }`);
  const {calls, barcodes} = await import(pathToFileURL(generated).href);
  const {Scanner, RegionDecoder} = await api.default();
  const scanner = new Scanner(), decoder = new RegionDecoder();
  t.after(() => { scanner.close(); decoder.close(); api.closeThreadPool(); });
  const image = [new Uint8Array([255]), 1, 1, 1];
  const options = readLinkedComponent => ({symbologies: {enabled: ['GS1_DATABAR'],
    dataBar: {subtypes: ['LIMITED'], readLinkedComponent}}});
  for (const [settings, word] of [[{symbologies: {enabled: ['GS1_DATABAR'], dataBar: {subtypes: ['LIMITED']}}}, 1],
    [options(undefined), 1], [options(false), 0], [options(true), 1]]) {
    scanner.scanGray(...image, settings);
    scanner.findRegionsGray(...image, settings);
    decoder.decodeRegionsGray(...image, [], settings);
    const prefix = [1, 1, 1, 0, 0x8000, 15, 0, 7, 0, -1, 7, 3, 16, word];
    assert.deepEqual(calls.splice(0), [['scan', ...prefix, 32], ['find', ...prefix, 32], ['decode', ...prefix, []]]);
  }
  for (const value of [null, 0, 1, 'false']) {
    const settings = options(value);
    assert.throws(() => scanner.scanGray(...image, settings), hasCode('INVALID_ARGUMENT'));
    settings.symbologies.enabled = [];
    assert.throws(() => scanner.findRegionsGray(...image, settings), hasCode('INVALID_ARGUMENT'));
    assert.throws(() => decoder.decodeRegionsGray(...image, [], settings), hasCode('INVALID_ARGUMENT'));
  }
  assert.deepEqual(calls, []);
  barcodes.push({symbology: 'GS1_DATABAR', text: '011311234567890621123', votes: 2, scanlines: 3,
    left: 0, top: 0, right: 1, bottom: 1, corners: [0, 0, 1, 0, 1, 1, 0, 1],
    qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null,
    dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null,
    dataBarInfo: {layout: 'LIMITED', dataRows: 1, linkage: 'CC_A', primaryLength: 16,
      secondaryOffset: 16, extraPackets: []}});
  assert.equal(decoder.decodeRegionsGray(...image, [], options(true)).barcodes[0].dataBarInfo.linkage, 'CC_A');
  assert.throws(() => decoder.decodeRegionsGray(...image, [], options(false)),
    error => error.fatal === true && /GS1 DataBar/u.test(error.message));
  assert.equal(decoder.poisoned, true);
});
