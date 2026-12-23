// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Transport state-machine tests; actual Wasm behavior is exercised by the
// browser process consumer's serial/threaded public selftests, not these peers.
import test from 'node:test';
import assert from 'node:assert/strict';
import {setTimeout as delay} from 'node:timers/promises';
import {cp, mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {runInNewContext} from 'node:vm';
import {createWorkerRegionDecoder, createWorkerScanner, createProcessScanner,
  flutterInvocationNow, submitFlutterRequest} from '../src/wasm/js/worker-client.mjs';
import {classifyBarryError} from '../src/wasm/js/barry-error.mjs';
import {scanOptions} from '../src/wasm/js/symbology-selection.mjs';

const epoch = () => performance.timeOrigin + performance.now();
const hasCode = code => error => classifyBarryError(error) === code;
const allocation = {availableCpus: 8, participantLimit: 1, poolHelpers: 0, participantsUsed: 0, peakParticipants: 0};
const empty = () => ({barcodes: [], complete: true, stopReason: 0, elapsedMs: 0,
  localizationMs: 0, execution: {...allocation}});
const select = (enabled, eanUpc, itf, families = {}) =>
  ({symbologies: {enabled, ...(eanUpc === undefined ? {} : {eanUpc}), ...(itf === undefined ? {} : {itf}), ...families}});
const retail = (supplement = '05') => ({symbology: 'EAN_UPC', text: '4006381333931' + (supplement ?? ''),
  votes: 2, scanlines: 3, qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null,
  maxicodeInfo: null, dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: {subtype: 'EAN_13', supplement}, itfInfo: null, hanXinInfo: null});
const itf = (subtype = 'IATA_2_OF_5', text = '00123') => ({symbology: 'ITF', text, votes: 2, scanlines: 3,
  qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null,
  dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: null, itfInfo: {subtype}, hanXinInfo: null});
const databar = (linkage = 'CC_B') => ({symbology: 'GS1_DATABAR',
  text: linkage === 'LINKED_UNREAD' ? '10ABC' : '10ABC\x1d21123', votes: 2, scanlines: 3,
  qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null, dotcodeInfo: null,
  eanUpcInfo: null, itfInfo: null, hanXinInfo: null,
  dataBarInfo: {layout: 'EXPANDED', dataRows: 1, linkage, primaryLength: 5,
    secondaryOffset: linkage === 'LINKED_UNREAD' ? null : 6,
    extraPackets: linkage === 'CC_B' ? [{identifier: ']e1', bytes: [49, 48, 65]},
      {identifier: ']e2', bytes: [0, 29, 128, 255]}] : []}});
const dotcode = () => ({symbology: 'DOTCODE', text: '', votes: 1, scanlines: 0,
  qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null, dataBarInfo: null,
  eanUpcInfo: null, itfInfo: null, hanXinInfo: null,
  dotcodeInfo: {payloadBytes: new Uint8Array([0, 255, 65, 0]), hasText: false, rows: 20, columns: 17,
    mask: 3, correctedCodewords: 0, gs1: false, readerProgramming: false, macroFormat: null,
    eciControls: [{offset: 0, assignment: 899}, {offset: 4, assignment: 26}], sequenceIndex: null, sequenceCount: null}});
const qr = (subtype = 'MICRO_QR') => ({...dotcode(), symbology: 'QR_CODE', text: '12345', dotcodeInfo: null,
  qrInfo: {subtype, version: 1, errorCorrection: subtype === 'MICRO_QR' ? 'DETECTION_ONLY' : 'M',
    mask: 2, correctedCodewords: 0, fnc1: 0, applicationIndicator: -1,
    sequenceIndex: -1, sequenceCount: 0, sequenceParity: -1}});
const pdf = (variant = 'micro') => ({...dotcode(), symbology: 'PDF417', dotcodeInfo: null, pdf417Info: {
  variant, payloadBytes: new Uint8Array([0, 255]), hasText: false, rows: 11, columns: 1,
  errorCorrectionLevel: variant === 'micro' ? null : 0, errorCorrectionCodewords: variant === 'micro' ? 7 : 2,
  correctedCodewords: 0, eci: null, eciControls: [], readerInitialization: false, macroInfo: null,
}});
const fixedDataBar = (layout, dataRows) => ({...databar(), text: '0113112345678906',
  dataBarInfo: {layout, dataRows, linkage: 'STANDALONE', primaryLength: 16, secondaryOffset: null, extraPackets: []}});
const hanxin = () => ({...dotcode(), symbology: 'HAN_XIN', fitError: 0, dotcodeInfo: null,
  hanXinInfo: {payloadBytes: new Uint8Array([0, 29, 255]), hasText: false, version: 5, level: 2,
    mask: 3, correctedCodewords: 0, gs1: false,
    eciControls: [{offset: 0, assignment: 999999}, {offset: 0, assignment: 899}, {offset: 3, assignment: 26}]}});

function peer(t, readiness = {}) {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'Worker');
  const workers = [];
  class Peer extends EventTarget {
    messages = [];
    terminated = false;
    postMessage(message, transfer) {
      if (message.type === 'request' && message.operation !== 'close') {
        assert.deepEqual(transfer, [message.args[0].buffer]);
        assert.equal(transfer[0], message.args[0].buffer);
        message = structuredClone(message, {transfer});
      }
      this.messages.push(message);
      if (message.type === 'init') {
        this.init = message;
        queueMicrotask(() => this.emit({type: 'ready', session: message.session,
          requestId: 0, operation: 'init', ownerProfile: message.ownerProfile, protocolVersion: 13, optionsContractVersion: 6,
          supportedSymbologies: 0xfee70, execution: {...allocation}, resourceFetchMs: 0, ...readiness}));
      }
    }
    emit(data) { this.dispatchEvent(new MessageEvent('message', {data})); }
    answer(request, result = empty(), error) {
      const at = epoch();
      this.emit({type: 'result', protocolVersion: 13, optionsContractVersion: 6, ownerProfile: this.init.ownerProfile,
        session: this.init.session, requestId: request.requestId,
        operation: request.operation, result, error,
        timing: {receivedAt: at, startedAt: at, finishedAt: at}});
    }
    terminate() {
      this.terminated = true;
      this.init?.fatalPort.close();
      this.dispatchEvent(new Event('terminated'));
    }
    constructor() { super(); workers.push(this); }
  }
  Object.defineProperty(globalThis, 'Worker', {configurable: true, writable: true, value: Peer});
  t.after(() => {
    for (const worker of workers) worker.terminate();
    if (original) Object.defineProperty(globalThis, 'Worker', original);
    else delete globalThis.Worker;
  });
  return workers;
}

async function close(owner, worker) {
  const promise = owner.close();
  worker.answer(worker.messages.at(-1), undefined);
  await promise;
}

test('bounded accepted queue snapshots inputs and rejects overflow before reading options', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  assert.deepEqual(owner.execution, {availableCpus: 8, participantLimit: 1,
    poolHelpers: 0, participantsUsed: 0, peakParticipants: 0});
  assert.deepEqual(owner.supportedSymbologies, ['CODE_128', 'CODE_39', 'CODE_93', 'QR_CODE', 'DATA_MATRIX',
    'PDF417', 'AZTEC', 'MAXICODE', 'GS1_DATABAR', 'DOTCODE', 'EAN_UPC', 'ITF', 'HAN_XIN']);
  const worker = workers[0];
  assert.equal(worker.init.supportedSymbologies, 0xfee70);
  const pixels = new Uint8Array([42]);
  const first = owner.scanGray(pixels, 1, 1, 1, {budgetMs: 5000, ...select(['EAN_UPC'])});
  const firstPacket = worker.messages.at(-1);
  const enabled = ['EAN_UPC'], subtypes = ['EAN_13'];
  const eanUpc = {subtypes, supplement: 'READ_IF_FOUND'};
  const beforeSecond = epoch();
  const second = owner.scanGray(pixels, 1, 1, 1, {budgetMs: 1, ...select(enabled, eanUpc)});
  const afterSecond = epoch();
  let reads = 0;
  await assert.rejects(owner.scanGray(pixels, 1, 1, 1, {get budgetMs() { reads++; return 0; }}), hasCode('QUEUE_FULL'));
  assert.equal(reads, 0);
  pixels[0] = 99;
  enabled[0] = 'DOTCODE';
  subtypes[0] = 'UPC_E';
  eanUpc.supplement = 'REQUIRE_5';
  assert.equal(firstPacket.args[0][0], 42);
  assert.equal(pixels.byteLength, 1);
  assert.ok(firstPacket.originalEntry <= epoch());
  await delay(10);
  worker.answer(firstPacket);
  await first;
  const secondPacket = worker.messages.at(-1);
  assert.deepEqual(secondPacket.args[4], scanOptions({budgetMs: 1,
    ...select(['EAN_UPC'], {subtypes: ['EAN_13'], supplement: 'READ_IF_FOUND'})}));
  assert.equal(secondPacket.args[4].budgetMs, 1, 'expired finite budgets must not become Unlimited');
  assert.ok(secondPacket.originalEntry >= beforeSecond && secondPacket.originalEntry <= afterSecond);
  worker.answer(secondPacket, {...empty(), barcodes: [retail()]});
  const expired = await second;
  assert.equal(expired.stopReason, 1);
  assert.equal(expired.complete, false);
  assert.equal(expired.barcodes[0].eanUpcInfo.supplement, '05');
  assert.ok(expired.elapsedMs >= 10);
  await close(owner, worker);
});

test('Flutter preserves its pre-marshalling epoch and original finite budget on worker13', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const entry = flutterInvocationNow();
  await delay(10); // Deliberate marshalling delay before invoking the existing queue.
  const result = submitFlutterRequest(owner, entry, 'scanGray', new Uint8Array([42]), 1, 1, 1,
    {budgetMs: 1, ...select(['EAN_UPC'], {supplement: 'READ_IF_FOUND'})});
  const request = worker.messages.at(-1);
  assert.equal(request.protocolVersion, 13);
  assert.equal(request.originalEntry, entry);
  assert.equal(request.args[4].budgetMs, 1);
  worker.answer(request, {...empty(), barcodes: [retail()]});
  const partial = await result;
  assert.equal(partial.stopReason, 1);
  assert.equal(partial.barcodes[0].text, '400638133393105');
  await close(owner, worker);
});

test('selection words retain sparse family IDs, defaults, duplicates and explicit empty sets', () => {
  const words = (options, supplied = false) => {
    const {symbologyMask, subtypeMask, supplementPolicy, itfSubtypeMask, itfMinLength, itfMaxLength} =
      scanOptions(options, false, supplied);
    return [symbologyMask, subtypeMask, supplementPolicy, itfSubtypeMask, itfMinLength, itfMaxLength];
  };
  assert.deepEqual(words(), [0xfee70, 0xf, 0, 7, 0, -1]);
  assert.deepEqual(words(select(['HAN_XIN'])), [0x80000, 0xf, 0, 7, 0, -1]);
  assert.deepEqual(words(select(['CODE_128', 'GS1_DATABAR', 'DOTCODE', 'EAN_UPC'])), [0x38010, 0xf, 0, 7, 0, -1]);
  assert.deepEqual(words(select([])), [0, 0xf, 0, 7, 0, -1]);
  assert.deepEqual(words(select(['EAN_UPC'], {subtypes: []}), true), [0x20000, 0, 0, 7, 0, -1]);
  assert.deepEqual(words(select(['ITF'], undefined, {subtypes: [], maxLength: 0})), [0x40000, 15, 0, 0, 0, 0]);
  assert.deepEqual(words(select(['ITF'], undefined, {minLength: 2147483647})), [0x40000, 15, 0, 7, 2147483647, -1]);
  assert.deepEqual(words(select([], undefined, {maxLength: 5})), [0, 15, 0, 7, 0, 5]);
  for (const [subtype, bit] of [['STANDARD', 1], ['IATA_2_OF_5', 2], ['ITF_14', 4]]) {
    assert.deepEqual(words(select(['ITF'], undefined, {subtypes: [subtype], minLength: 5, maxLength: 5}), true),
      [0x40000, 15, 0, bit, 5, 5]);
  }
  for (const [policy, code] of [['IGNORE', 0], ['READ_IF_FOUND', 1], ['REQUIRE_2', 2],
    ['REQUIRE_5', 3], ['REQUIRE_2_OR_5', 4]]) {
    for (const [subtype, bit] of [['EAN_13', 1], ['EAN_8', 2], ['UPC_A', 4], ['UPC_E', 8]]) {
      assert.deepEqual(words(select(['EAN_UPC'], {subtypes: [subtype], supplement: policy})), [0x20000, bit, code, 7, 0, -1]);
    }
  }
  const masks = options => {
    const {qrSubtypeMask, pdf417SubtypeMask, dataBarSubtypeMask} = scanOptions(options);
    return [qrSubtypeMask, pdf417SubtypeMask, dataBarSubtypeMask];
  };
  assert.deepEqual(masks(), [7, 3, 127]);
  assert.deepEqual(masks(select([], undefined, undefined, {qr: {subtypes: []},
    pdf417: {subtypes: ['MICROPDF417', 'MICROPDF417']}, dataBar: {subtypes: ['OMNIDIRECTIONAL', 'EXPANDED_STACKED']}})),
    [0, 2, 65]);
});

test('all actions reject retired and invalid options before dispatch and remain reusable', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const invalid = [
    {symbologies: ['EAN_13']}, {symbologies: 0x1ffff}, select(0x1ffff),
    select(['EAN_13']), select(['EAN_8']), select(['UPC_A']), select(['UPC_E']), select(['UNKNOWN']), select(['MICROPDF417']),
    select([], {subtypes: ['EAN_UPC']}), select([], {subtypes: 0xf}),
    select(['DOTCODE'], {subtypes: new Array(1)}), select([], {subtypes: null}),
    select([], null), select([], []), select([], new Date(0)), select([], {policy: 'IGNORE'}),
    select(['DOTCODE'], {supplement: 0}), select(['DOTCODE'], {subtypes: [], supplement: 'Require5'}),
    select(['ITF_14']), select(['IATA_2_OF_5']), select(['STANDARD']),
    ...[null, [], new Date(0), {subtypes: null}, {subtypes: 7}, {subtypes: ['ITF']},
      {subtypes: new Array(1)}, {min_length: 0}, {minLength: 5, maxLength: 4},
      ...[-1, 0.5, Infinity, NaN, 2147483648, true, '5', null]
        .flatMap(value => [{minLength: value}, {maxLength: value}])]
      .map(settings => select(['DOTCODE'], undefined, settings)),
    ...['qr', 'pdf417', 'dataBar'].flatMap(family => [null, [], new Date(0), {subtypes: null},
      {subtypes: new Array(1)}, {subtypes: 1}, {subtypes: ['QR_CODE']}, {other: []}, {[Symbol()]: []}]
      .map(settings => select([], undefined, undefined, {[family]: settings}))),
    ...[null, 0, 1, 2, -1, 'false'].map(readLinkedComponent =>
      select([], undefined, undefined, {dataBar: {readLinkedComponent}})),
  ];
  for (const options of invalid) {
    const requests = [owner.scanGray(pixels, 1, 1, 1, options), owner.findRegionsGray(pixels, 1, 1, 1, options),
      owner.decodeRegionsGray(pixels, 1, 1, 1, [], options)];
    await Promise.all(requests.map(request => assert.rejects(request, RangeError)));
    assert.equal(worker.messages.length, 1, 'invalid options must not dispatch pixels');
  }
  const valid = owner.scanGray(pixels, 1, 1, 1, select(['EAN_UPC'], {subtypes: []}));
  worker.answer(worker.messages.at(-1));
  assert.deepEqual((await valid).barcodes, []);
  await close(owner, worker);
});

test('queued supplied decoding owns nested settings and corners through close', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const first = owner.scanGray(pixels, 1, 1, 1);
  const corners = [0, 0, 1, 0, 1, 1, 0, 1];
  const eanUpc = {subtypes: ['EAN_13'], supplement: 'REQUIRE_5'};
  const digits = {subtypes: ['IATA_2_OF_5'], minLength: 5, maxLength: 5};
  const supplied = owner.decodeRegionsGray(pixels, 1, 1, 1, [{corners}], select(['EAN_UPC', 'ITF'], eanUpc, digits));
  corners[4] = 5;
  eanUpc.subtypes.length = 0;
  eanUpc.supplement = 'IGNORE';
  digits.subtypes[0] = 'STANDARD';
  digits.minLength = digits.maxLength = 0;
  worker.answer(worker.messages.at(-1), {...empty(), barcodes: [retail(null)]});
  const [bare] = (await first).barcodes;
  assert.deepEqual(bare.eanUpcInfo, {subtype: 'EAN_13', supplement: null});
  const packet = worker.messages.at(-1);
  assert.deepEqual(packet.args[4], [{corners: [0, 0, 1, 0, 1, 1, 0, 1]}]);
  assert.deepEqual(packet.args[5], scanOptions(select(['EAN_UPC', 'ITF'],
    {subtypes: ['EAN_13'], supplement: 'REQUIRE_5'}, {subtypes: ['IATA_2_OF_5'], minLength: 5, maxLength: 5}), false, true));
  const part = retail('00003'), odd = itf();
  worker.answer(packet, structuredClone({...empty(), barcodes: [part, odd]}));
  const [held, heldItf] = (await supplied).barcodes;
  part.eanUpcInfo.supplement = '11111';
  odd.itfInfo.subtype = 'STANDARD';
  await close(owner, worker);
  assert.equal(held.text, '400638133393100003');
  assert.deepEqual(held.eanUpcInfo, {subtype: 'EAN_13', supplement: '00003'});
  assert.throws(() => { held.eanUpcInfo.supplement = null; }, TypeError);
  assert.throws(() => { held.eanUpcInfo = null; }, TypeError);
  assert.equal(held.itfInfo, null);
  assert.equal(heldItf.text, '00123');
  assert.deepEqual(heldItf.itfInfo, {subtype: 'IATA_2_OF_5'});
  assert.throws(() => { heldItf.itfInfo.subtype = 'STANDARD'; }, TypeError);
  assert.throws(() => { heldItf.itfInfo = null; }, TypeError);
});

test('retail ingress rejects malformed, foreign or unselected evidence before pumping queued work', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const read = select(['EAN_UPC'], {supplement: 'READ_IF_FOUND'});
  for (const [options, change] of [
    [read, bar => { delete bar.eanUpcInfo; }],
    [read, bar => { bar.eanUpcInfo = null; }],
    [read, bar => { bar.eanUpcInfo.subtype = 'EAN_UPC'; }],
    [read, bar => { bar.eanUpcInfo.supplement = 5; }],
    [read, bar => { bar.eanUpcInfo.supplement = '5'; }],
    [read, bar => { bar.eanUpcInfo.supplement = '50'; }],
    [read, bar => { bar.eanUpcInfo.supplement = null; }],
    [read, bar => { bar.eanUpcInfo.votes = 2; }],
    [read, bar => { bar.text = '4006381333931+05'; }],
    [read, bar => { bar.text = '400638133393105\n'; }],
    [read, bar => { bar.text = '４00638133393105'; }],
    [read, bar => { bar.text = '000638133393105'; }],
    [read, bar => { bar.dotcodeInfo = {}; }],
    [read, bar => { bar.votes = 1; }],
    [read, bar => { bar.votes = 4; }],
    [read, bar => { bar.scanlines = 22; }],
    [select(['EAN_UPC'], {subtypes: ['UPC_A'], supplement: 'READ_IF_FOUND'}), () => {}],
    [select(['EAN_UPC'], {subtypes: [], supplement: 'READ_IF_FOUND'}), () => {}],
    [select(['EAN_UPC'], {supplement: 'REQUIRE_5'}), () => {}],
    [undefined, () => {}],
    [select(['GS1_DATABAR']), () => {}],
    [select(['GS1_DATABAR']), bar => Object.assign(bar, databar(), {eanUpcInfo: bar.eanUpcInfo})],
  ]) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1);
    const active = owner.scanGray(pixels, 1, 1, 1, options);
    const queued = owner.scanGray(pixels, 1, 1, 1);
    const failures = Promise.all([active, queued].map(request =>
      assert.rejects(request, error => /EAN\/UPC|unselected symbology/u.test(error.message) && error.fatal === true)));
    const part = retail();
    change(part);
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [part]});
    await failures;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
    await owner.close();
  }
});

test('ITF worker ingress preserves physical encodings instead of assigning subtype by text', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const inputs = [itf('STANDARD', '00'), itf('STANDARD', '10'.repeat(64)),
    itf('STANDARD', '10012345000018'), itf('ITF_14', '10012345000017'),
    itf('IATA_2_OF_5', '10012345000017'), itf('IATA_2_OF_5', '0'), itf('IATA_2_OF_5', '0'.repeat(81))];
  const scan = owner.scanGray(pixels, 1, 1, 1, select(['ITF'], undefined, {minLength: 1, maxLength: 128}));
  worker.answer(worker.messages.at(-1), structuredClone({...empty(), barcodes: inputs}));
  const {barcodes} = await scan;
  await close(owner, worker);
  assert.deepEqual(barcodes.map(({text, itfInfo}) => [text, itfInfo.subtype]),
    inputs.map(({text, itfInfo}) => [text, itfInfo.subtype]));
});

test('ITF ingress rejects malformed or unrequested records before pumping queued pixels', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const family = select(['ITF']);
  const badRecords = [
    bar => { delete bar.itfInfo; },
    bar => { bar.itfInfo = null; },
    bar => { bar.itfInfo = {subtype: 'ITF'}; },
    bar => { bar.itfInfo = {subtype: 'IATA_2_OF_5', length: 5}; },
    bar => { bar.text += '\n'; },
    bar => { bar.text = '０0123'; },
    bar => { bar.text = ''; },
    bar => { bar.text = '0'.repeat(82); },
    bar => { bar.itfInfo.subtype = 'STANDARD'; },
    bar => Object.assign(bar, itf('STANDARD', '10'.repeat(65))),
    bar => Object.assign(bar, itf('STANDARD', '10012345000017')),
    bar => Object.assign(bar, itf('ITF_14', '10012345000018')),
    bar => { bar.itfInfo.subtype = 'ITF_14'; },
    bar => { bar.votes = 1; },
    bar => { bar.votes = 4; },
    bar => { bar.scanlines = 22; },
    bar => { bar.qrInfo = {}; },
    bar => { bar.eanUpcInfo = {subtype: 'EAN_13', supplement: null}; },
    bar => { bar.symbology = 'ITF_14'; },
  ].map(change => [family, change]);
  badRecords.push(
    ...[{subtypes: ['STANDARD']}, {subtypes: []}, {minLength: 6}, {maxLength: 4}, {maxLength: 0}]
      .map(settings => [select(['ITF'], undefined, settings), () => {}]),
    [select(['DOTCODE']), () => {}],
    [select(['EAN_UPC']), bar => Object.assign(bar, retail(null), {itfInfo: bar.itfInfo})],
    [select(['EAN_UPC']), bar => { Object.assign(bar, retail(null)); delete bar.itfInfo; }],
  );
  for (const [options, change] of badRecords) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1);
    const active = owner.scanGray(pixels, 1, 1, 1, options);
    const queued = owner.scanGray(pixels, 1, 1, 1);
    const failures = Promise.all([active, queued].map(request => assert.rejects(request,
      error => /ITF|result symbology|unselected symbology/u.test(error.message) && error.fatal === true)));
    const part = itf();
    change(part);
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [part]});
    await failures;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
    await owner.close();
  }
});

test('ordinary remote argument rejection preserves owner reuse and close drains pending work', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const invalid = owner.scanGray(new Uint8Array([255]), 1, 1, 1);
  const rejected = assert.rejects(invalid, error => hasCode('INVALID_ARGUMENT')(error) &&
    error.name === 'RangeError' && error.cause.message === 'underlying validation');
  worker.answer(worker.messages.at(-1), undefined, {name: 'RangeError', barryCode: 'INVALID_ARGUMENT',
    message: 'invalid image dimensions', cause: {name: 'Error', message: 'underlying validation'}});
  await rejected;
  const good = owner.scanGray(new Uint8Array([255]), 1, 1, 1, select([]));
  const pending = owner.decodeRegionsGray(new Uint8Array([255]), 1, 1, 1, [], {budgetMs: 5000, ...select([])});
  const closed = owner.close();
  assert.equal(owner.status, 'closing');
  await assert.rejects(owner.scanGray(new Uint8Array([255]), 1, 1, 1), hasCode('CLOSED'));
  worker.answer(worker.messages.at(-1));
  assert.equal((await good).complete, true);
  assert.equal(worker.messages.at(-1).operation, 'decodeRegionsGray');
  worker.answer(worker.messages.at(-1));
  await pending;
  assert.equal(worker.messages.at(-1).operation, 'close');
  assert.equal(worker.terminated, false);
  worker.answer(worker.messages.at(-1), undefined);
  await closed;
  assert.equal(owner.status, 'closed');
  assert.equal(worker.terminated, true);
  assert.equal(owner.close(), closed);
});

test('queued family options retain the submitted choices through mutation and close', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const active = owner.findRegionsGray(pixels, 1, 1, 1);
  const symbologies = {enabled: ['QR_CODE', 'PDF417', 'GS1_DATABAR'],
    qr: {subtypes: ['MICRO_QR']}, pdf417: {subtypes: ['MICROPDF417']},
    dataBar: {subtypes: ['TRUNCATED', 'STACKED_OMNIDIRECTIONAL'], readLinkedComponent: false}};
  const pending = owner.decodeRegionsGray(pixels, 1, 1, 1, [], {symbologies});
  symbologies.enabled.length = 0;
  symbologies.qr.subtypes[0] = 'MODEL_1';
  symbologies.pdf417.subtypes.splice(0, 1, 'STANDARD');
  symbologies.dataBar.subtypes.length = 0;
  symbologies.dataBar.readLinkedComponent = true;
  worker.answer(worker.messages.at(-1), {regions: [], complete: true, stopReason: 0, elapsedMs: 0, execution: {...allocation}});
  await active;
  const {symbologyMask, qrSubtypeMask, pdf417SubtypeMask, dataBarSubtypeMask, dataBarReadLinkedComponent} =
    worker.messages.at(-1).args[5];
  assert.deepEqual([symbologyMask, qrSubtypeMask, pdf417SubtypeMask, dataBarSubtypeMask, dataBarReadLinkedComponent],
    [0x8a00, 4, 2, 10, 0]);
  const micro = pdf();
  worker.answer(worker.messages.at(-1), structuredClone({...empty(), barcodes: [
    qr(), micro, fixedDataBar('OMNIDIRECTIONAL_OR_TRUNCATED', 1), fixedDataBar('STACKED_UNSPECIFIED', 2),
  ]}));
  const [readQr, readPdf, single, stacked] = (await pending).barcodes;
  await close(owner, worker);
  micro.pdf417Info.payloadBytes[1] = 43;
  assert.equal(readQr.qrInfo.subtype, 'MICRO_QR');
  assert.equal(readQr.qrInfo.errorCorrection, 'DETECTION_ONLY');
  assert.equal(readPdf.symbology, 'PDF417');
  assert.equal(readPdf.pdf417Info.variant, 'micro');
  assert.equal(readPdf.pdf417Info.subtype, 'MICROPDF417');
  assert.equal(Object.keys(readPdf.pdf417Info).includes('subtype'), false);
  assert.deepEqual(readPdf.pdf417Info.payloadBytes, new Uint8Array([0, 255]));
  assert.equal(single.dataBarInfo.layout, 'OMNIDIRECTIONAL_OR_TRUNCATED');
  assert.equal(stacked.dataBarInfo.layout, 'STACKED_UNSPECIFIED');
});

test('malformed or disabled QR, PDF and DataBar evidence aborts the entire worker response', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const option = (family, key, subtypes) => select([family], undefined, undefined, {[key]: {subtypes}});
  const microQr = option('QR_CODE', 'qr', ['MICRO_QR']);
  const standardPdf = option('PDF417', 'pdf417', ['STANDARD']);
  for (const [options, barcode] of [
    [microQr, qr('MODEL_1')],
    [microQr, {...qr(), qrInfo: {...qr().qrInfo, errorCorrection: 'L'}}],
    [microQr, {...qr(), qrInfo: {...qr().qrInfo, mask: 4}}],
    [microQr, {...qr(), qrInfo: {...qr().qrInfo, correctedCodewords: 1}}],
    [undefined, {...qr('MODEL_1'), qrInfo: {...qr('MODEL_1').qrInfo, version: 15}}],
    [standardPdf, pdf()],
    [option('PDF417', 'pdf417', ['MICROPDF417']), pdf('compact')],
    [undefined, {...pdf(), symbology: 'MICROPDF417'}],
    [undefined, {...pdf(), pdf417Info: {...pdf().pdf417Info, rows: 12}}],
    [undefined, {...pdf(), pdf417Info: {...pdf().pdf417Info, subtype: 'STANDARD'}}],
    [option('GS1_DATABAR', 'dataBar', ['STACKED_OMNIDIRECTIONAL']), fixedDataBar('STACKED', 2)],
    [option('GS1_DATABAR', 'dataBar', []), fixedDataBar('OMNIDIRECTIONAL_OR_TRUNCATED', 1)],
  ]) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1);
    const active = owner.scanGray(pixels, 1, 1, 1, options);
    const waiting = owner.scanGray(pixels, 1, 1, 1);
    const failure = Promise.all([active, waiting].map(request => assert.rejects(request,
      error => /QR|PDF417|DataBar|result symbology/u.test(error.message) && error.fatal)));
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [barcode]});
    await failure;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
  }
});

test('Han Xin retains independent bytes and ordered ECI through supplied decode and close', async t => {
  const workers = peer(t), owner = await createWorkerScanner();
  const worker = workers[0], pixels = new Uint8Array([255]);
  const input = hanxin();
  const pending = owner.decodeRegionsGray(pixels, 1, 1, 1, [], select(['HAN_XIN']));
  worker.answer(worker.messages.at(-1), structuredClone({...empty(), barcodes: [input]}));
  const [retained] = (await pending).barcodes;
  await close(owner, worker);
  input.hanXinInfo.payloadBytes[2] = 42;
  input.hanXinInfo.eciControls[0].assignment = 3;
  assert.equal(retained.text, '');
  assert.deepEqual(retained.hanXinInfo.payloadBytes, new Uint8Array([0, 29, 255]));
  assert.deepEqual(retained.hanXinInfo.eciControls,
    [{offset: 0, assignment: 999999}, {offset: 0, assignment: 899}, {offset: 3, assignment: 26}]);
});

test('worker13 rejects malformed Han Xin metadata before dispatching waiting pixels', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  for (const change of [
    b => { delete b.hanXinInfo; },
    b => { b.hanXinInfo.gs1 = true; },
    b => { b.hanXinInfo.eciControls[2].offset = 4; },
    b => { b.hanXinInfo.correctedCodewords = 21; }, // Version 5 level 2 has 20 parity words.
    b => { b.hanXinInfo.payloadBytes = new Uint8Array(8).subarray(1, 4); },
    b => { b.text = 'not a projection'; },
  ]) {
    const owner = await createWorkerScanner(), worker = workers.at(-1);
    const active = owner.scanGray(pixels, 1, 1, 1, select(['HAN_XIN']));
    const waiting = owner.scanGray(pixels, 1, 1, 1);
    const rejected = Promise.all([active, waiting].map(request => assert.rejects(request,
      error => /invalid Han Xin/u.test(error.message) && error.fatal)));
    const record = hanxin();
    change(record);
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [record]});
    await rejected;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
  }
});

for (const [contract, readiness] of [['options', {optionsContractVersion: 5}],
  ['old worker', {protocolVersion: 12}], ['future worker', {protocolVersion: 14}],
  ['missing owner profile', {ownerProfile: undefined}], ['wrong owner profile', {ownerProfile: 'regions'}],
  ['wrong init operation', {operation: 'scanGray'}],
  ['old capability', {supportedSymbologies: 0x7ee70}], ['unknown capability', {supportedSymbologies: 0xffe70}]])
test(`stale ${contract} contract fails closed before accepting pixels`, async t => {
  const workers = peer(t, readiness);
  await assert.rejects(createWorkerScanner(), hasCode('INITIALIZATION_FAILED'));
  assert.equal(workers[0].terminated, true);
  assert.equal(workers[0].messages.length, 1);
});

test('a mismatched reply generation fails the active request before pumping queued pixels', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0], pixels = new Uint8Array([255]);
  const active = owner.scanGray(pixels, 1, 1, 1, select(['MAXICODE']));
  const queued = owner.scanGray(pixels, 1, 1, 1);
  const rejected = Promise.all([active, queued].map(request =>
    assert.rejects(request, /incompatible Barry worker response protocol/u)));
  const {session, requestId, operation} = worker.messages.at(-1);
  worker.emit({type: 'result', protocolVersion: 12, optionsContractVersion: 6, session, requestId, operation});
  await rejected;
  assert.equal(worker.messages.length, 2);
  assert.equal(worker.terminated, true);
  await owner.close();
});

test('DataBar worker results own and freeze packet metadata after structured clone and close', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0], pixels = new Uint8Array([255]);
  const input = {...empty(), barcodes: [databar()]};
  const request = owner.decodeRegionsGray(pixels, 1, 1, 1, [], select(['GS1_DATABAR']));
  assert.equal(worker.messages.at(-1).args[5].symbologyMask, 0x8000);
  worker.answer(worker.messages.at(-1), structuredClone(input));
  const [read] = (await request).barcodes;
  input.barcodes[0].dataBarInfo.extraPackets[1].bytes[0] = 33;
  await close(owner, worker);
  assert.equal(read.text, '10ABC\x1d21123');
  assert.deepEqual(read.dataBarInfo.extraPackets[1].bytes, [0, 29, 128, 255]);
  assert.throws(() => { read.dataBarInfo.extraPackets[1].bytes[0] = 99; }, TypeError);
  assert.throws(() => { read.dataBarInfo.extraPackets[1].identifier = ']e1'; }, TypeError);
  assert.throws(() => { read.dataBarInfo.extraPackets.pop(); }, TypeError);
  assert.throws(() => { read.dataBarInfo.secondaryOffset = 5; }, TypeError);
  assert.throws(() => { read.dataBarInfo = null; }, TypeError);
});

for (const execution of ['serial', 'threads']) {
  test(`${execution} supplied-only worker snapshots default, disabled and re-enabled linked reading`, async t => {
    const isolated = Object.getOwnPropertyDescriptor(globalThis, 'crossOriginIsolated');
    Object.defineProperty(globalThis, 'crossOriginIsolated', {configurable: true, value: execution === 'threads'});
    t.after(() => {
      if (isolated) Object.defineProperty(globalThis, 'crossOriginIsolated', isolated);
      else delete globalThis.crossOriginIsolated;
    });
    const facts = execution === 'serial' ? allocation : {...allocation, participantLimit: 2, poolHelpers: 1};
    const workers = peer(t, {execution: facts});
    const owner = await createWorkerRegionDecoder({execution});
    const worker = workers[0], pixels = new Uint8Array([255]);
    assert.equal(worker.init.execution, execution);
    assert.equal(worker.init.ownerProfile, 'regions');
    const held = [];
    for (const [dataBar, word, linkage] of [[{}, 1, 'CC_B'], [{readLinkedComponent: undefined}, 1, 'CC_B'],
      [{readLinkedComponent: false}, 0, 'LINKED_UNREAD'], [{readLinkedComponent: true}, 1, 'CC_A']]) {
      const read = owner.decodeRegionsGray(pixels, 1, 1, 1, [], select(['GS1_DATABAR'], undefined, undefined, {dataBar}));
      const packet = worker.messages.at(-1);
      assert.equal(packet.args[5].dataBarReadLinkedComponent, word);
      worker.answer(packet, structuredClone({...empty(), execution: facts, barcodes: [databar(linkage)]}));
      held.push((await read).barcodes[0]);
    }
    await close(owner, worker);
    assert.deepEqual(held.map(bar => [bar.text, bar.dataBarInfo.linkage, bar.dataBarInfo.primaryLength,
      bar.dataBarInfo.secondaryOffset, bar.dataBarInfo.extraPackets.length]), [
      ['10ABC\x1d21123', 'CC_B', 5, 6, 2],
      ['10ABC\x1d21123', 'CC_B', 5, 6, 2],
      ['10ABC', 'LINKED_UNREAD', 5, null, 0],
      ['10ABC\x1d21123', 'CC_A', 5, 6, 0],
    ]);
  });
}

test('worker rejects CC-A and CC-B responses to primary-only requests', async t => {
  const workers = peer(t);
  const options = select(['GS1_DATABAR'], undefined, undefined, {dataBar: {readLinkedComponent: false}});
  const pixels = new Uint8Array([255]);
  for (const linkage of ['CC_A', 'CC_B']) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1);
    const read = owner.scanGray(pixels, 1, 1, 1, options);
    const queued = owner.scanGray(pixels, 1, 1, 1);
    const failures = Promise.all([read, queued].map(request =>
      assert.rejects(request, error => /GS1 DataBar/u.test(error.message) && error.fatal === true)));
    const packet = worker.messages.at(-1);
    assert.equal(packet.args[4].dataBarReadLinkedComponent, 0);
    worker.answer(packet, {...empty(), barcodes: [databar(linkage)]});
    await failures;
    assert.equal(worker.terminated, true);
    assert.equal(worker.messages.length, 2);
    await owner.close();
  }
});

test('worker ingress rejects malformed DataBar records before releasing queued work', async t => {
  const workers = peer(t);
  for (const invalidate of [
    bar => { delete bar.dataBarInfo; },
    bar => { bar.symbology = 'EAN_13'; },
    bar => { bar.symbology = 'RSS_14'; },
    bar => { bar.qrInfo = {}; },
    bar => { bar.dataBarInfo.layout = 'STACKED'; },
    bar => { bar.text = '10ABC\x1d21é'; },
    bar => { bar.votes = 1; },
    bar => { bar.dataBarInfo.secondaryOffset = 5; },
    bar => { bar.dataBarInfo.extraPackets = Array(55); },
    bar => { bar.dataBarInfo.extraPackets[1].bytes = Array(385).fill(255); },
    bar => { bar.dataBarInfo.extraPackets[1].bytes = new Uint8Array([1, 2]); },
    bar => { delete bar.dataBarInfo.extraPackets[1].bytes[0]; },
    bar => { bar.dataBarInfo.extraPackets[1].offset = 3; },
  ]) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1), pixels = new Uint8Array([255]);
    const active = owner.scanGray(pixels, 1, 1, 1, select(['GS1_DATABAR']));
    const queued = owner.scanGray(pixels, 1, 1, 1);
    const failures = Promise.all([active, queued].map(request =>
      assert.rejects(request, error => /GS1 DataBar|result symbology/u.test(error.message) && error.fatal === true)));
    const part = databar();
    invalidate(part);
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [part]});
    await failures;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
    await owner.close();
  }
});

test('DotCode worker retains exact byte and ECI snapshots independently of other results and close', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0], pixels = new Uint8Array([255]);
  const part = dotcode(), first = owner.scanGray(pixels, 1, 1, 1);
  worker.answer(worker.messages.at(-1), structuredClone({...empty(), barcodes: [part]}));
  const [retained] = (await first).barcodes;
  const second = owner.decodeRegionsGray(pixels, 1, 1, 1, [], select(['DOTCODE']));
  assert.equal(worker.messages.at(-1).args[5].symbologyMask, 0x10000);
  worker.answer(worker.messages.at(-1), structuredClone({...empty(), barcodes: [part]}));
  const [latest] = (await second).barcodes;
  assert.notEqual(retained.dotcodeInfo.payloadBytes.buffer, latest.dotcodeInfo.payloadBytes.buffer);
  part.dotcodeInfo.payloadBytes[0] = 42;
  part.dotcodeInfo.eciControls[0].assignment = 3;
  latest.dotcodeInfo.payloadBytes[1] = 42;
  await close(owner, worker);
  assert.deepEqual(retained.dotcodeInfo.payloadBytes, new Uint8Array([0, 255, 65, 0]));
  assert.deepEqual(retained.dotcodeInfo.eciControls, [{offset: 0, assignment: 899}, {offset: 4, assignment: 26}]);
  assert.equal(retained.dotcodeInfo.hasText, false);
  assert.equal(retained.text, '');
});

test('DotCode worker ingress rejects malformed or unselected metadata before dispatching the queue', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  for (const [selection, change] of [
    [undefined, bar => { delete bar.dotcodeInfo; }],
    [undefined, bar => { bar.symbology = 'EAN_13'; }],
    [undefined, bar => { bar.qrInfo = {}; }],
    [undefined, bar => { bar.dotcodeInfo.payloadBytes = [0, 255, 65, 0]; }],
    [undefined, bar => { bar.dotcodeInfo.payloadBytes = new Uint8Array(new SharedArrayBuffer(4)); }],
    [undefined, bar => { bar.dotcodeInfo.payloadBytes = new Uint8Array([0, 255, 65, 0, 0]).subarray(0, 4); }],
    [undefined, bar => { bar.dotcodeInfo.eciControls[1].offset = 5; }],
    [undefined, bar => { bar.dotcodeInfo.sequenceIndex = 1; }],
    [undefined, bar => { bar.dotcodeInfo.mask = 4; }],
    [undefined, bar => { bar.dotcodeInfo.hasText = true; }],
    [['GS1_DATABAR'], () => {}],
    [[], () => {}],
  ]) {
    const owner = await createWorkerScanner();
    const worker = workers.at(-1);
    const active = owner.scanGray(pixels, 1, 1, 1, selection === undefined ? undefined : select(selection));
    const queued = owner.scanGray(pixels, 1, 1, 1);
    const failures = Promise.all([active, queued].map(request =>
      assert.rejects(request, error => /DotCode|result symbology|unselected symbology/u.test(error.message) && error.fatal === true)));
    const part = dotcode();
    change(part);
    worker.answer(worker.messages.at(-1), {...empty(), barcodes: [part]});
    await failures;
    assert.equal(worker.messages.length, 2);
    assert.equal(worker.terminated, true);
    await owner.close();
  }
});

test('Find Regions admits only geometry, not even a null subtype arm', async t => {
  const workers = peer(t), pixels = new Uint8Array([255]);
  const region = {left: 0, right: 1, top: 0, bottom: 1, corners: [0, 0, 1, 0, 1, 1, 0, 1]};
  const result = {...empty(), regions: [region]};
  delete result.barcodes;
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const first = owner.findRegionsGray(pixels, 1, 1, 1,
    select(['EAN_UPC', 'ITF'], {supplement: 'REQUIRE_5'}, {maxLength: 0}));
  worker.answer(worker.messages.at(-1), structuredClone(result));
  assert.deepEqual((await first).regions, [region]);
  for (const field of ['eanUpcInfo', 'itfInfo']) {
    const scanner = await createWorkerScanner();
    const peerWorker = workers.at(-1);
    const next = scanner.findRegionsGray(pixels, 1, 1, 1, select(['EAN_UPC', 'ITF']));
    const rejected = assert.rejects(next, /invalid Barry worker localization response/u);
    peerWorker.answer(peerWorker.messages.at(-1), {...result, regions: [{...region, [field]: null}]});
    await rejected;
    assert.equal(peerWorker.terminated, true);
    await scanner.close();
  }
  await close(owner, worker);
});

test('readiness rejects a silently reduced explicit participant request', async t => {
  const workers = peer(t);
  await assert.rejects(createWorkerScanner({maxParticipants: 2}), /incompatible Barry worker/u);
  assert.equal(workers[0].terminated, true);
  assert.equal(workers[0].messages.length, 1);
});

test('readiness rejects unrequested helper capacity', async t => {
  const workers = peer(t, {execution: {...allocation, poolHelpers: 1}});
  await assert.rejects(createWorkerScanner({maxParticipants: 1}), /incompatible Barry worker/u);
  assert.equal(workers[0].terminated, true);
  assert.equal(workers[0].messages.length, 1);
});

test('missing per-call execution facts are fatal rather than replaced by configured counts', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const request = owner.scanGray(new Uint8Array([255]), 1, 1, 1);
  const rejected = assert.rejects(request, error => /invalid Barry worker result\/execution/u.test(error.message) && error.fatal === true);
  const result = empty();
  delete result.execution;
  worker.answer(worker.messages.at(-1), result);
  await rejected;
  assert.equal(worker.terminated, true);
  await owner.close();
});

test('per-call allocation cannot drift from acknowledged worker capacity', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const request = owner.scanGray(new Uint8Array([255]), 1, 1, 1);
  const rejected = assert.rejects(request, /invalid Barry worker result\/execution/u);
  const result = empty();
  result.execution.poolHelpers = 1;
  worker.answer(worker.messages.at(-1), result);
  await rejected;
  assert.equal(worker.terminated, true);
  await owner.close();
});

test('a direct helper fatal port rejects both accepted requests and terminates the owner', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const channels = [new MessageChannel(), new MessageChannel()];
  t.after(() => { for (const channel of channels) { channel.port1.close(); channel.port2.close(); } });
  for (const [index, channel] of channels.entries()) {
    worker.init.fatalPort.postMessage({type: 'barry-helper-port', protocolVersion: 13,
      index, port: channel.port1}, [channel.port1]);
  }
  await delay(10);
  const first = owner.scanGray(new Uint8Array([255]), 1, 1, 1);
  const second = owner.scanGray(new Uint8Array([255]), 1, 1, 1);
  const failures = Promise.all([assert.rejects(first, /second helper trap/u), assert.rejects(second, /second helper trap/u)]);
  channels[1].port2.postMessage({type: 'barry-helper-fatal', error: {message: 'second helper trap'}});
  await failures;
  assert.equal(worker.terminated, true);
  await owner.close();
});

test('process qualification is a separate direct synchronous clock domain', async t => {
  const workers = peer(t);
  const owner = await createProcessScanner();
  const worker = workers[0];
  const result = owner.scanGray(new Uint8Array([255]), 1, 1, 1, {budgetMs: 1,
    ...select([], undefined, undefined, {dataBar: {readLinkedComponent: false}})});
  const packet = worker.messages.at(-1);
  assert.equal(packet.clockDomain, 'direct');
  assert.equal(packet.originalEntry, undefined);
  assert.equal(packet.args[4].symbologyMask, 0);
  assert.equal(packet.args[4].dataBarReadLinkedComponent, 0);
  await delay(10);
  worker.answer(packet);
  assert.equal((await result).elapsedMs, 0, 'process transport does not replace the direct API clock');
  await close(owner, worker);
});

test('invocation clock keeps one realm origin across timer-origin jitter', async t => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'performance');
  let origin = 1000, relative = 10;
  Object.defineProperty(globalThis, 'performance', {configurable: true, value: {
    get timeOrigin() { return origin; },
    now: () => relative,
  }});
  t.after(() => Object.defineProperty(globalThis, 'performance', original));
  const workers = peer(t);
  const {createWorkerScanner: createOwner} = await import(
    `../src/wasm/js/worker-client.mjs?clock=${crypto.randomUUID()}`);
  const owner = await createOwner();
  const worker = workers[0];
  try {
    const timely = owner.scanGray(new Uint8Array([255]), 1, 1, 1, {budgetMs: 1, ...select([])});
    relative += .5;
    origin -= 100;
    worker.answer(worker.messages.at(-1));
    const first = await timely;
    assert.equal(first.elapsedMs, .5);
    assert.equal(first.complete, true);
    const expired = owner.scanGray(new Uint8Array([255]), 1, 1, 1, {budgetMs: 1, ...select([])});
    relative += 2;
    origin -= 100;
    worker.answer(worker.messages.at(-1));
    const second = await expired;
    assert.equal(second.elapsedMs, 2);
    assert.equal(second.stopReason, 1);
    assert.equal(second.complete, false);
  } finally {
    await close(owner, worker);
  }
});

async function helperManager(t, {badReady = false, staleReady = false, staleCapability = false, failConstruction = -1, failPost = -1} = {}) {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'Worker');
  const workers = [];
  class Helper extends EventTarget {
    terminated = false;
    constructor() {
      super();
      if (workers.length === failConstruction) throw new Error('helper construction failed');
      workers.push(this);
    }
    postMessage(message) {
      this.init = message;
      if (workers.indexOf(this) === failPost) throw new Error('helper transport failed');
      queueMicrotask(() => this.dispatchEvent(new MessageEvent('message', {data: {
        type: 'wasm_bindgen_worker_ready', protocolVersion: staleReady && workers[1] === this ? 12 : 13,
        optionsContractVersion: badReady && workers[1] === this ? 5 : 6,
        supportedSymbologies: staleCapability && workers[1] === this ? 0x7ee70 : 0xfee70, resourceFetchMs: 1}})));
    }
    terminate() { this.terminated = true; this.init?.fatalPort.close(); }
  }
  Object.defineProperty(globalThis, 'Worker', {configurable: true, writable: true, value: Helper});
  const root = new MessageChannel();
  const ports = [];
  root.port1.onmessage = ({data}) => { if (data.port) ports.push(data.port); };
  const pool = await import(`../src/wasm/js/thread-pool.mjs?test=${crypto.randomUUID()}`);
  pool.configureThreadPool({commonTimeOrigin: performance.timeOrigin, participants: 4, fatalPort: root.port2});
  t.after(() => {
    pool.closeThreadPool();
    root.port1.close(); root.port2.close();
    for (const port of ports) port.close();
    for (const worker of workers) worker.terminate();
    if (original) Object.defineProperty(globalThis, 'Worker', original);
    else delete globalThis.Worker;
  });
  let builds = 0;
  const builder = {numThreads: () => 3, receiver: () => 42, mainJS: () => '/threads/barry_wasm.js',
    build() { builds++; assert.equal(workers.length, 3); }};
  const module = new WebAssembly.Module(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]));
  const memory = new WebAssembly.Memory({initial: 1, maximum: 1, shared: true});
  return {pool, workers, ports, start: () => pool.startWorkers(module, memory, builder), builds: () => builds};
}

test('all requested helpers are ready before pool build and close terminates every helper', async t => {
  const state = await helperManager(t);
  assert.equal(state.pool.workerProtocolVersion, 13);
  await state.start();
  await delay(10);
  assert.equal(state.builds(), 1);
  assert.equal(state.pool.threadPoolHelperCount(), 3);
  assert.equal(state.ports.length, 3);
  assert.ok(state.workers.every(worker => worker.init.protocolVersion === 13 &&
    worker.init.optionsContractVersion === 6 && worker.init.supportedSymbologies === 0xfee70));
  assert.equal(state.pool.threadPoolResourceFetchMs(), 3);
  state.pool.closeThreadPool();
  assert.equal(state.workers.every(worker => worker.terminated), true);
});

test('a stale helper or partial construction failure transactionally terminates the complete group', async t => {
  for (const options of [{staleReady: true}, {badReady: true}, {staleCapability: true}, {failConstruction: 2}, {failPost: 1}]) {
    await t.test(JSON.stringify(options), async sub => {
      const state = await helperManager(sub, options);
      await assert.rejects(state.start(), options.failPost === 1 ? /helper transport failed/u :
        /incompatible Barry helper|helper construction failed/u);
      assert.equal(state.builds(), 0);
      assert.equal(state.pool.threadPoolHelperCount(), 0);
      assert.equal(state.workers.every(worker => worker.terminated), true);
    });
  }
});

test('an invalid originating clock fails before admitting an image reader', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'performance');
  let tick = 20;
  Object.defineProperty(globalThis, 'performance', {configurable: true, value: {
    timeOrigin: 1000, now: () => { const value = tick; tick -= 10; return value; }
  }});
  try {
    await assert.rejects(owner.scanGray(new Uint8Array([255]), 1, 1, 1,
      {budgetMs: 5000, ...select([])}), /invalid entry timestamp/u);
    assert.equal(workers[0].terminated, true);
    await assert.rejects(owner.scanGray(new Uint8Array([255]), 1, 1, 1), hasCode('OWNER_FAILED'));
    await owner.close();
  } finally {
    Object.defineProperty(globalThis, 'performance', descriptor);
  }
});

test('invocation results use the caller clock despite coarsened receiver time', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const worker = workers[0];
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'performance');
  let tick = 20;
  Object.defineProperty(globalThis, 'performance', {configurable: true, value: {
    timeOrigin: 1000, now: () => tick
  }});
  try {
    const finite = owner.scanGray(new Uint8Array([255]), 1, 1, 1,
      {budgetMs: 2, ...select([])});
    tick = 25;
    worker.answer(worker.messages.at(-1), {...empty(), elapsedMs: -0.25});
    const expired = await finite;
    assert.equal(expired.elapsedMs, 5);
    assert.equal(expired.stopReason, 1);
    assert.equal(expired.complete, false);
    const unlimited = owner.scanGray(new Uint8Array([255]), 1, 1, 1,
      {budgetMs: 0, ...select([])});
    tick = 26;
    worker.answer(worker.messages.at(-1), {...empty(), elapsedMs: -0.25});
    const completed = await unlimited;
    assert.equal(completed.elapsedMs, 1);
    assert.equal(completed.stopReason, 0);
    assert.equal(completed.complete, true);
    await close(owner, worker);
  } finally {
    Object.defineProperty(globalThis, 'performance', descriptor);
  }
});

test('direct process results still reject negative elapsed timing', async t => {
  const workers = peer(t);
  const owner = await createProcessScanner();
  const request = owner.scanGray(new Uint8Array([255]), 1, 1, 1, select([]));
  const rejected = assert.rejects(request, /invalid Barry worker result\/execution/u);
  workers[0].answer(workers[0].messages.at(-1), {...empty(), elapsedMs: -0.25});
  await rejected;
  assert.equal(workers[0].terminated, true);
});

test('non-finite invocation timing remains a fatal malformed result', async t => {
  const workers = peer(t);
  const owner = await createWorkerScanner();
  const request = owner.scanGray(new Uint8Array([255]), 1, 1, 1, select([]));
  const rejected = assert.rejects(request, /invalid Barry worker result\/execution/u);
  workers[0].answer(workers[0].messages.at(-1), {...empty(), elapsedMs: NaN});
  await rejected;
  assert.equal(workers[0].terminated, true);
});

test('regions-only facade transfers only the visible pitched span and eight canonical coordinates', async t => {
  const workers = peer(t);
  const owner = await createWorkerRegionDecoder();
  const worker = workers[0];
  assert.equal(worker.init.ownerProfile, 'regions');
  assert.equal('scanGray' in owner, false);
  assert.equal('findRegionsGray' in owner, false);
  assert.equal(owner.status, 'open');
  assert.throws(() => { owner.status = 'closed'; }, TypeError);

  // Cross-realm, shared, starts at nonzero byte offset with unused trailing storage.
  const pixels = runInNewContext('new Uint8Array(new SharedArrayBuffer(32), 5, 16)');
  pixels.set([1, 2, 99, 98, 3, 4]);
  const calls = [];
  const quad = [-1, 0, -1, 2, 3, 2, 3, 0];
  const corners = new Proxy(quad, {get(target, key) {
    calls.push(key);
    return Reflect.get(target, key);
  }});
  const region = {get corners() { calls.push('corners'); return corners; },
    get left() { throw new Error('ignored bound'); }, callback() {}};
  const response = owner.decodeRegionsGray(pixels, 2, 2, 4, [region]);
  pixels.fill(255);
  quad.fill(0);
  const packet = worker.messages.at(-1);
  assert.equal(packet.ownerProfile, 'regions');
  assert.deepEqual(calls, ['corners', 'length', '0', '1', '2', '3', '4', '5', '6', '7']);
  assert.deepEqual(packet.args[4], [{corners: [-1, 0, 3, 0, 3, 2, -1, 2]}]);
  assert.deepEqual(packet.args[0], new Uint8Array([1, 2, 99, 98, 3, 4]));
  assert.equal(packet.args[0].buffer.byteLength, 6);
  assert.equal(pixels.byteLength, 16);
  worker.answer(packet);
  await response;

  for (const bad of [new Uint8Array(5), new Uint8ClampedArray(6), new DataView(new ArrayBuffer(6)),
    Object.defineProperty(new Uint16Array(6), Symbol.toStringTag, {value: 'Uint8Array'})]) {
    await assert.rejects(owner.decodeRegionsGray(bad, 2, 2, 4, []), hasCode('INVALID_ARGUMENT'));
  }
  await assert.rejects(owner.decodeRegionsGray(pixels, 2, 2, 4, [{corners: [0, 0, 1, 1, 0, 1, 1, 0]}]),
    hasCode('INVALID_ARGUMENT'));
  assert.equal(worker.messages.length, 2);
  const reused = owner.decodeRegionsGray(pixels, 2, 2, 4, []);
  worker.answer(worker.messages.at(-1));
  await reused;
  await close(owner, worker);
});

for (const invalidOuter of [false, true]) {
  test(`reentrant snapshot (${invalidOuter ? 'rollback' : 'commit'}) preserves FIFO and drains close`, async t => {
    const workers = peer(t), owner = await createWorkerScanner(), worker = workers[0];
    const image = new Uint8Array([42]);
    let nested, overflow, closing, afterClose;
    let unexpectedReads = 0;
    const unread = {get budgetMs() { unexpectedReads++; return 0; }};
    const outer = owner.scanGray(image, 1, 1, 1, {get budgetMs() {
      nested = owner.decodeRegionsGray(image, 1, 1, 1, []);
      overflow = assert.rejects(owner.scanGray(image, 1, 1, 1, unread), hasCode('QUEUE_FULL'));
      closing = owner.close();
      afterClose = assert.rejects(owner.scanGray(image, 1, 1, 1, unread), hasCode('CLOSED'));
      assert.deepEqual(worker.messages.map(m => m.type), ['init']);
      return invalidOuter ? -1 : 0;
    }});
    if (invalidOuter) {
      await assert.rejects(outer, hasCode('INVALID_ARGUMENT'));
    } else {
      assert.equal(worker.messages.at(-1).operation, 'scanGray');
      worker.answer(worker.messages.at(-1));
      await outer;
    }
    assert.equal(worker.messages.at(-1).operation, 'decodeRegionsGray');
    worker.answer(worker.messages.at(-1));
    await nested;
    assert.equal(worker.messages.at(-1).operation, 'close');
    worker.answer(worker.messages.at(-1));
    await Promise.all([closing, overflow, afterClose]);
    assert.equal(unexpectedReads, 0);
    assert.equal(owner.status, 'closed');
    assert.equal(owner.close(), closing);
  });
}

test('idle helper death retains the first cause on future work, not a user close', {timeout: 10000}, async t => {
  const workers = peer(t), owner = await createWorkerRegionDecoder(), worker = workers[0];
  const channel = new MessageChannel();
  t.after(() => channel.port2.close());
  const stopped = new Promise(resolve => worker.addEventListener('terminated', resolve, {once: true}));
  worker.init.fatalPort.postMessage({type: 'barry-helper-port', protocolVersion: 13,
    index: 0, port: channel.port1}, [channel.port1]);
  channel.port2.postMessage({type: 'barry-helper-fatal', error: {name: 'RuntimeError', message: 'idle trap',
    cause: {name: 'Error', message: 'helper reported first', stack: 'helper-stack'}}});
  await stopped;
  worker.emit({type: 'fatal', session: worker.init.session, error: {message: 'later failure'}});
  assert.equal(owner.status, 'failed');
  let first;
  await assert.rejects(owner.decodeRegionsGray(null, 0, 0, 0, null), error => {
    first = error;
    return error.fatal && error.name === 'RuntimeError' && error.cause.stack === 'helper-stack' &&
      classifyBarryError(error) === 'OWNER_FAILED';
  });
  await owner.close();
  await assert.rejects(owner.decodeRegionsGray(null, 0, 0, 0, null), error => error === first);
  assert.equal(worker.messages.length, 1);
});

test('invalid factory input and unavailable deployment have different recovery codes', async t => {
  const workers = peer(t);
  await assert.rejects(createWorkerRegionDecoder({execution: 'auto'}), hasCode('INVALID_ARGUMENT'));
  await assert.rejects(createWorkerScanner({maxParticipants: -1}), hasCode('INVALID_ARGUMENT'));
  await assert.rejects(createWorkerScanner({execution: 'threads'}), hasCode('INITIALIZATION_FAILED'));
  assert.equal(workers.length, 0);
});

for (const change of [{ownerProfile: 'combined'}, {operation: 'findRegionsGray'}]) {
  test(`foreign replies ignored but wrong active ${Object.keys(change)[0]} is terminal`, async t => {
    const workers = peer(t), owner = await createWorkerRegionDecoder(), worker = workers[0];
    const active = owner.decodeRegionsGray(new Uint8Array(1), 1, 1, 1, []);
    const waiting = owner.decodeRegionsGray(new Uint8Array(1), 1, 1, 1, []);
    const ending = owner.close();
    const rejected = Promise.all([active, waiting, ending].map(p => assert.rejects(p, hasCode('OWNER_FAILED'))));
    const {session, requestId, operation, ownerProfile, protocolVersion, optionsContractVersion} = worker.messages.at(-1);
    const packet = {type: 'result', session, requestId, operation, ownerProfile, protocolVersion, optionsContractVersion};
    worker.emit({...packet, session: 'elsewhere', ...change});
    worker.emit({...packet, requestId: requestId - 1, ...change});
    assert.equal(worker.terminated, false);
    worker.emit({...packet, ...change});
    await rejected;
    assert.equal(worker.messages.length, 2, 'no queued pixels or close replay after containment');
    assert.equal(owner.status, 'failed');
  });
}

// Isolate the actual worker entry, direct owners and private modules. Only the
// generated Wasm boundary is instrumented: it records allocations/destructors,
// with no image operations. Packaged browser tests exercise the real artifact.
async function entryFixture(t, {entry = 'worker-entry.mjs', staleGlue = false} = {}) {
  const dir = await mkdtemp(join(tmpdir(), 'barry-worker-lifecycle-'));
  t.after(() => rm(dir, {recursive: true, force: true}));
  await cp(new URL('../src/wasm/js/', import.meta.url), dir, {recursive: true});
  await writeFile(join(dir, 'package.json'), '{"type":"module"}');
  await mkdir(join(dir, 'serial'));
  await writeFile(join(dir, 'serial', 'barry_wasm.js'), `
    export default function init() { self.trace.push('init'); }
    export const optionsContractVersion = () => 6;
    export const ${staleGlue ? 'ownerProfileProtocolVersion12' : 'ownerProfileProtocolVersion13'} = () => 13;
    export const supportedSymbologies = () => 0xfee70;
    export const initializeClock = () => self.trace.push('clock');
    export const wasmMemory = () => new WebAssembly.Memory({initial: 1});
    export class WasmScanner {
      constructor() { self.trace.push('scanner'); }
      free() { self.trace.push('close scanner'); }
    }
    export class WasmRegionDecoder {
      constructor() { self.trace.push('decoder'); }
      free() { self.trace.push('close decoder'); }
    }`);
  const scope = new EventTarget();
  scope.trace = [];
  scope.close = () => { scope.closed = true; };
  scope.postMessage = data => scope.dispatchEvent(new MessageEvent('outbound', {data}));
  for (const [key, value] of [['self', scope], ['navigator', {hardwareConcurrency: 4}]]) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, {value, configurable: true});
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original);
      else delete globalThis[key];
    });
  }
  await import(pathToFileURL(join(dir, entry)).href);
  const envelope = {session: crypto.randomUUID(), optionsContractVersion: 6, protocolVersion: 13,
    supportedSymbologies: 0xfee70, ownerProfile: 'regions'};
  return {scope, send: data => {
    const reply = new Promise(resolve => scope.addEventListener('outbound', event => resolve(event.data), {once: true}));
    scope.dispatchEvent(new MessageEvent('message', {data: {...envelope, ...data}}));
    return reply;
  }};
}

const serialInit = {type: 'init', requestId: 0, execution: 'serial', maxParticipants: 1, commonTimeOrigin: performance.timeOrigin};
for (const profile of ['regions', 'combined']) {
  test(`entry eagerly constructs exactly the ${profile} owners and releases them before ack`, {timeout: 10000}, async t => {
    const {scope, send} = await entryFixture(t);
    const ready = await send({...serialInit, ownerProfile: profile});
    assert.equal(ready.type, 'ready', ready.error?.message);
    assert.equal(ready.ownerProfile, profile);
    const owners = profile === 'combined' ? ['scanner', 'decoder'] : ['decoder'];
    assert.deepEqual(scope.trace, ['init', 'clock', ...owners]);
    const ack = await send({type: 'request', requestId: 1, operation: 'close', ownerProfile: profile, args: []});
    assert.equal(ack.type, 'result');
    assert.equal(ack.operation, 'close');
    assert.equal(ack.ownerProfile, profile);
    assert.deepEqual(scope.trace, ['init', 'clock', ...owners, ...owners.map(s => 'close ' + s)]);
    assert.equal(scope.closed, true);
  });
}

for (const override of [{protocolVersion: 12}, {optionsContractVersion: 5}, {ownerProfile: undefined}, {ownerProfile: 'auto'}]) {
  test(`entry rejects incompatible init ${JSON.stringify(override)} before owner construction`, {timeout: 10000}, async t => {
    const {scope, send} = await entryFixture(t);
    const response = await send({...serialInit, ...override});
    assert.equal(response.type, 'fatal');
    assert.deepEqual(scope.trace, []);
    assert.equal(scope.closed, true);
  });
}

test('mixed generated binding fails init before native allocations', {timeout: 10000}, async t => {
  // A wrapper using the old signature must not pass just by reading fresh binary versions.
  const {scope, send} = await entryFixture(t, {staleGlue: true});
  const response = await send(serialInit);
  assert.equal(response.type, 'fatal');
  assert.deepEqual(scope.trace, ['init']);
});

test('new helper reports fatal to both old pool and supervising parent', {timeout: 10000}, async t => {
  const {scope, send} = await entryFixture(t, {entry: 'rayon-helper.mjs'});
  const channel = new MessageChannel();
  t.after(() => { channel.port1.close(); channel.port2.close(); });
  const parent = new Promise(resolve => { channel.port1.onmessage = event => resolve(event.data); });
  const pool = await send({type: 'wasm_bindgen_worker_init', protocolVersion: 12, fatalPort: channel.port2});
  assert.equal(pool.type, 'barry-helper-fatal');
  assert.deepEqual(await parent, pool);
  assert.equal(scope.closed, true);
});

for (const override of [{operation: 'scanGray'}, {operation: 'findRegionsGray'}, {ownerProfile: 'combined'}, {protocolVersion: 12}]) {
  test(`negotiated regions entry contains incompatible request ${JSON.stringify(override)}`, {timeout: 10000}, async t => {
    const {scope, send} = await entryFixture(t);
    assert.equal((await send(serialInit)).type, 'ready');
    const response = await send({type: 'request', requestId: 1, operation: 'decodeRegionsGray', args: [], ...override});
    assert.equal(response.type, 'fatal');
    assert.equal(scope.closed, true);
    assert.deepEqual(scope.trace, ['init', 'clock', 'decoder']);
  });
}
