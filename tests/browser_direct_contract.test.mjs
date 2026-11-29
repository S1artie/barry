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

test('direct owners forward the tenth selection word and reject linked output on a primary-only call', async t => {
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
  const {default: initialize} = await import(pathToFileURL(join(dir, 'index.mjs')).href);
  const {Scanner, RegionDecoder} = await initialize();
  const scanner = new Scanner(), decoder = new RegionDecoder();
  t.after(() => { scanner.close(); decoder.close(); });
  const image = [new Uint8Array([255]), 1, 1, 1];
  const options = value => ({symbologies: {enabled: ['GS1_DATABAR'],
    dataBar: {subtypes: ['LIMITED'], ...(value === undefined ? {} : {readLinkedComponent: value})}}});
  for (const [setting, word] of [[undefined, 1], [false, 0], [true, 1]]) {
    scanner.scanGray(...image, options(setting));
    scanner.findRegionsGray(...image, options(setting));
    decoder.decodeRegionsGray(...image, [], options(setting));
    const prefix = [1, 1, 1, 0, 0x8000, 15, 0, 7, 0, -1, 7, 3, 16, word];
    assert.deepEqual(calls.splice(0), [['scan', ...prefix, 32], ['find', ...prefix, 32], ['decode', ...prefix, []]]);
  }
  assert.throws(() => scanner.scanGray(...image, options(0)), hasCode('INVALID_ARGUMENT'));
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
