// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Protocol/DTO and bridge contracts. Real process observation runs separately.
// The integration owner runs actual browsers via --self-test and --self-test-localization.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import childProcess from 'node:child_process';
import {pathToFileURL} from 'node:url';
import {scanOptions, validateScanOptions} from '../src/wasm/js/symbology-selection.mjs';
import {readme as productGuide} from '../tools/package_browser.mjs';
import {parseRequest, protocolDTO, normalizeArguments, descendants,
  validateNodeVersion, validateHostReceipt, nodeFacts} from '../tools/browser_process_consumer.mjs';

const geometry = {left: 0, top: 1, right: 10, bottom: 11, corners: [0, 1, 10, 1, 10, 11, 0, 11]};
const base = () => ({result: {complete: true, stopReason: 0, elapsedMs: 499.5,
  localizationMs: 10, barcodes: [], execution: {availableCpus: 4, participantLimit: 2,
    poolHelpers: 1, participantsUsed: 2, peakParticipants: 2}}, outerElapsedMs: 500,
  transport: {queueMs: 0, requestMs: 1, responseMs: 2, totalMs: 3}, pixelSha256: 'a'.repeat(64),
  requestOptions: {protocol_version: 11, options_contract: 6, enabled_mask: 0xfee70, budget_ms: 0, max_regions: 32,
    ean_upc_subtypes: 15, supplement_policy: 1, itf_subtypes: 7, itf_min_length: 0, itf_max_length: -1,
    qr_subtypes: 7, pdf417_subtypes: 3, databar_subtypes: 127, databar_read_linked_component: 1}});
const linear = () => ({...structuredClone(geometry), text: '\u00000012\n é  ', symbology: 'CODE_128',
  votes: 2, scanlines: 3, fitError: 0.01, qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null,
  maxicodeInfo: null, dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null});
const dm = () => ({...structuredClone(geometry), text: '', symbology: 'DATA_MATRIX', votes: 1,
  scanlines: 0, fitError: 0, qrInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null, dataBarInfo: null,
  dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null, dataMatrixInfo: {payloadBytes: [0, 255, 0, 13, 10],
    hasText: false, rows: 10, columns: 10, eci: -1, gs1: false, correctedCodewords: 0,
    macroKind: 0, sequenceIndex: -1, sequenceCount: 0, sequenceFileId: -1,
    readerProgramming: false, fnc1Position: 0, applicationIndicator: -1}});
const qr = () => ({...structuredClone(geometry), text: '\u0000 QR\r\n é  ', symbology: 'QR_CODE',
  votes: 1, scanlines: 0, fitError: 0, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null, maxicodeInfo: null,
  dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null, qrInfo: {subtype: 'MODEL_2', version: 2,
    errorCorrection: 'M', mask: 7, correctedCodewords: 1, fnc1: 0, applicationIndicator: -1,
    sequenceIndex: -1, sequenceCount: 0, sequenceParity: -1}});
const pdf = (variant = 'micro') => ({...linear(), symbology: 'PDF417', text: '', votes: 1, scanlines: 0, pdf417Info: {
  variant, payloadBytes: [0, 255], hasText: false, rows: 11, columns: 1,
  errorCorrectionLevel: variant === 'micro' ? null : 0, errorCorrectionCodewords: variant === 'micro' ? 7 : 2,
  correctedCodewords: 0, eci: null, eciControls: [], readerInitialization: false, macroInfo: null,
}});
const aztec = () => ({...structuredClone(geometry), text: '', symbology: 'AZTEC', votes: 1,
  scanlines: 0, fitError: 0, qrInfo: null, dataMatrixInfo: null, pdf417Info: null, maxicodeInfo: null,
  dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null,
  aztecInfo: {payloadBytes: [0, 255, 65, 0], hasText: false, compact: true, layers: 4,
    dataCodewords: 31, correctedCodewords: 1, modeCorrectedCodewords: 2,
    eciControls: [{offset: 2, assignment: 999999}, {offset: 2, assignment: 3}, {offset: 4, assignment: 26}],
    gs1: true, readerInitialization: false, sequenceIndex: 1, sequenceCount: 4,
    sequenceIdBytes: [0, 128, 255]}});
const maxi = () => ({...structuredClone(geometry), text: '', symbology: 'MAXICODE', votes: 1,
  scanlines: 0, fitError: 0, qrInfo: null, dataMatrixInfo: null, pdf417Info: null, aztecInfo: null,
  dataBarInfo: null, dotcodeInfo: null, eanUpcInfo: null, itfInfo: null, hanXinInfo: null,
  maxicodeInfo: {payloadBytes: [65, 29, 0, 255], hasText: false, mode: 5,
    postalCode: null, countryCode: null, serviceClass: null,
    primaryCorrectedCodewords: 2, secondaryCorrectedCodewords: 56,
    eciControls: [{offset: 2, assignment: 900001}, {offset: 4, assignment: 3}, {offset: 4, assignment: 26}],
    sequenceIndex: 7, sequenceCount: 8}});
const databar = () => ({...linear(), symbology: 'GS1_DATABAR', text: '10ABC\x1d21123', pdf417Info: null,
  dataBarInfo: {layout: 'EXPANDED', dataRows: 1, linkage: 'CC_B', primaryLength: 5, secondaryOffset: 6,
    extraPackets: [{identifier: ']e1', bytes: [49, 48, 65]}, {identifier: ']e2', bytes: [0, 29, 128, 255]}]}});
const dotcode = () => ({...linear(), symbology: 'DOTCODE', text: '', votes: 1, scanlines: 0, pdf417Info: null,
  dotcodeInfo: {payloadBytes: [0, 255, 65, 0], hasText: false, rows: 20, columns: 17, mask: 3,
    correctedCodewords: 2, gs1: false, readerProgramming: false, macroFormat: null,
    eciControls: [{offset: 0, assignment: 899}, {offset: 4, assignment: 26}], sequenceIndex: 17, sequenceCount: 35}});
const hanxin = () => ({...linear(), symbology: 'HAN_XIN', text: '', votes: 1, scanlines: 0,
  hanXinInfo: {payloadBytes: [0, 255, 29], hasText: false, version: 3, level: 3, mask: 2,
    correctedCodewords: 0, gs1: false,
    eciControls: [{offset: 0, assignment: 999999}, {offset: 0, assignment: 899}, {offset: 3, assignment: 26}]}});

test('stable Node20 and newer releases are admitted without changing the recorded custody identity', () => {
  for (const version of ['v20.0.0', 'v22.11.0', 'v26.12.0', 'v30.1.2']) {
    assert.equal(validateNodeVersion(version), version);
  }
  for (const version of ['v19.9.0', 'v20.0.0-rc.1', 'v22.0.0+build', '20.0.0',
    'v20.0', 'v020.0.0', 'v20.0.0\n', '', null]) {
    assert.throws(() => validateNodeVersion(version), /Node 20\.0\.0 or newer required/u);
  }
});

const recipeBytes = await fs.readFile(new URL('../tools/browser_runtime_pins.json', import.meta.url));
const recipe = JSON.parse(recipeBytes);
const recipeIdentity = {sha256: crypto.createHash('sha256').update(recipeBytes).digest('hex'), size: recipeBytes.length};
const fileIdentity = () => ({sha256: 'a'.repeat(64), size: 7});
const currentHost = `${process.platform}-${process.arch === 'x64' ? 'x86_64' : process.arch}`;
const localReceipt = () => ({
  schema_version: 1, host: currentHost, recipe: {...recipeIdentity},
  closure: {
    closure_version: 2,
    node: {version: 'v22.11.0', binary: fileIdentity(), shared_objects: {'/local/libnode': fileIdentity()},
      host: {system: os.type(), machine: os.machine(), release: os.release(), version: os.version()}},
    packages: {manifest: fileIdentity(), lock: fileIdentity(), files: {'playwright/index.mjs': fileIdentity()}},
    engines: Object.fromEntries(Object.entries(recipe.engines).map(([name, entry]) =>
      [name, {...entry, directory: `${name}-${entry.revision}`, executable: 'bin/browser',
        files: {'bin/browser': fileIdentity(), 'browser-link': {symlink: 'bin/browser'}}}]))
  }
});

test('local receipt returns its exact closure without changing the observed Node release', () => {
  const receipt = localReceipt();
  const before = structuredClone(receipt);
  assert.equal(validateHostReceipt(receipt, recipeIdentity), receipt.closure);
  assert.equal(validateHostReceipt(receipt, recipeIdentity).node.version, 'v22.11.0');
  assert.deepEqual(receipt, before);
});

test('native Linux ARM receipts admit only their own host and unchanged recipe custody', () => {
  const moduleURL = new URL('../tools/browser_process_consumer.mjs', import.meta.url).href;
  const receipt = {...localReceipt(), host: 'linux-arm64'};
  const script = `
    import assert from 'node:assert/strict';
    import {validateHostReceipt} from ${JSON.stringify(moduleURL)};
    Object.defineProperty(process, 'platform', {value: 'linux'});
    Object.defineProperty(process, 'arch', {value: 'arm64'});
    const receipt = ${JSON.stringify(receipt)};
    const identity = ${JSON.stringify(recipeIdentity)};
    assert.equal(validateHostReceipt(receipt, identity), receipt.closure);
    for (const host of ['linux-x86_64', 'darwin-arm64']) {
      assert.throws(() => validateHostReceipt({...receipt, host}, identity));
    }
    assert.throws(() => validateHostReceipt(receipt, {...identity, sha256: 'b'.repeat(64)}));
    assert.throws(() => validateHostReceipt({...receipt, closure: {...receipt.closure,
      engines: {...receipt.closure.engines, webkit: undefined}}}, identity));
  `;
  const result = childProcess.spawnSync(process.execPath, ['--input-type=module', '-e', script], {encoding: 'utf8'});
  assert.equal(result.status, 0, result.stderr);
});

test('receipt schema, current host and exact recipe identity require explicit local preparation', () => {
  const invalid = [null, [], {}, {schema_version: 2, hosts: {[currentHost]: localReceipt().closure}}];
  for (const mutate of [
    value => { value.schema_version = 2; },
    value => { value.hosts = {}; },
    value => { value.host = 'windows-x86_64'; },
    value => { value.host = currentHost === 'linux-x86_64' ? 'darwin-arm64' : 'linux-x86_64'; },
    value => { delete value.recipe; },
    value => { value.recipe.sha256 = 'b'.repeat(64); },
    value => { value.recipe.size++; },
    value => { value.recipe.size = -1; },
    value => { value.recipe.sha256 = 'not-a-hash'; }
  ]) {
    const receipt = localReceipt();
    mutate(receipt);
    invalid.push(receipt);
  }
  for (const receipt of invalid) {
    assert.throws(() => validateHostReceipt(receipt, recipeIdentity), /tools\/provision_native\.py --browser/u);
  }
  for (const identity of [undefined, {}, {...recipeIdentity, size: recipeIdentity.size + 1}]) {
    assert.throws(() => validateHostReceipt(localReceipt(), identity), /tools\/provision_native\.py --browser/u);
  }
});

test('closure2 requires complete structured Node, npm and all engine observations', () => {
  const mutations = [
    value => { value.closure = null; },
    value => { value.closure.closure_version = 1; },
    value => { value.closure.extra = true; },
    value => { value.closure.node = {}; },
    value => { value.closure.node.version = null; },
    value => { value.closure.node.extra = true; },
    value => { value.closure.node.binary.size = '7'; },
    value => { value.closure.node.host.release = ''; },
    value => { value.closure.node.host.extra = true; },
    value => { value.closure.node.shared_objects = []; },
    value => { value.closure.node.shared_objects = {'relative-library': fileIdentity()}; },
    value => { value.closure.node.shared_objects['/local/libnode'] = {system_shared_cache_image: false}; },
    value => { value.closure.packages = {}; },
    value => { value.closure.packages.extra = true; },
    value => { value.closure.packages.manifest.sha256 = 'bad'; },
    value => { value.closure.packages.lock.size = -1; },
    value => { value.closure.packages.files = {}; },
    value => { value.closure.packages.files['../escape'] = fileIdentity(); },
    value => { value.closure.packages.files['playwright/index.mjs'] = {symlink: ''}; },
    value => { value.closure.engines = []; },
    value => { value.closure.engines.chromium.extra = true; },
    value => { delete value.closure.engines.firefox; },
    value => { value.closure.engines.extra = value.closure.engines.chromium; },
    value => { value.closure.engines.chromium.revision = '0'; },
    value => { value.closure.engines.chromium.version = 'wrong'; },
    value => { value.closure.engines.chromium.directory = '../escape'; },
    value => { value.closure.engines.chromium.executable = '/outside/browser'; },
    value => { value.closure.engines.chromium.executable = 'bin/../browser'; },
    value => { value.closure.engines.chromium.files = {}; }
  ];
  for (const mutate of mutations) {
    const receipt = localReceipt();
    mutate(receipt);
    assert.throws(() => validateHostReceipt(receipt, recipeIdentity), /tools\/provision_native\.py --browser/u);
  }
});

async function isolatedBridge(action, portableBytes = recipeBytes) {
  const root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(), 'barry-browser-receipt-')));
  try {
    const tools = path.join(root, 'tools');
    const receiptPath = path.join(root, '.tools/browser-runtime/receipt.json');
    const recipePath = path.join(tools, 'browser_runtime_pins.json');
    const modulePath = path.join(tools, 'browser_process_consumer.mjs');
    await fs.mkdir(tools);
    await fs.mkdir(path.dirname(receiptPath), {recursive: true});
    await fs.writeFile(modulePath, await fs.readFile(new URL('../tools/browser_process_consumer.mjs', import.meta.url)));
    const validators = path.join(root, 'src/wasm/js');
    await fs.mkdir(validators, {recursive: true});
    await Promise.all(['barry-error.mjs', 'frame-input.mjs', 'databar-result.mjs', 'dotcode-result.mjs', 'symbology-selection.mjs'].map(name =>
      fs.copyFile(new URL(`../src/wasm/js/${name}`, import.meta.url), path.join(validators, name))));
    await fs.writeFile(recipePath, portableBytes);
    await fs.writeFile(path.join(tools, 'native-provision.json'), JSON.stringify({node_minimum: '20.0.0'}));
    const bridge = await import(pathToFileURL(modulePath).href);
    await action({root, bridge, modulePath, recipePath, receiptPath});
  } finally { await fs.rm(root, {recursive: true, force: true}); }
}

test('the portable recipe rejects legacy schemas and malformed engine declarations at import', async () => {
  for (const mutate of [
    value => { value.schema_version = 2; },
    value => { value.hosts = {}; },
    value => { value.playwright = ''; },
    value => { delete value.engines.webkit; },
    value => { value.engines.extra = value.engines.chromium; },
    value => { value.engines.chromium.revision = 1248; },
    value => { value.engines.chromium.revision = 'not-decimal'; },
    value => { value.engines.chromium.version = ''; }
  ]) {
    const invalid = structuredClone(recipe);
    mutate(invalid);
    await assert.rejects(isolatedBridge(() => assert.fail('invalid recipe imported'),
      Buffer.from(JSON.stringify(invalid))), /invalid portable browser recipe schema/u);
  }
});

test('missing, malformed and stale local receipts fail before installed runtime discovery', async () => {
  await isolatedBridge(async ({bridge, receiptPath}) => {
    await assert.rejects(bridge.authenticateRuntimePins({engine: 'chromium'}), /tools\/provision_native\.py --browser/u);
    for (const bytes of ['{broken', JSON.stringify({...localReceipt(), schema_version: 99}),
      JSON.stringify({...localReceipt(), recipe: {...recipeIdentity, sha256: 'b'.repeat(64)}}),
      JSON.stringify({...localReceipt(), host: 'not-this-host'})]) {
      await fs.writeFile(receiptPath, bytes);
      await assert.rejects(bridge.authenticateRuntimePins({engine: 'chromium'}), /tools\/provision_native\.py --browser/u);
      assert.equal(await fs.readFile(receiptPath, 'utf8'), bytes);
    }
  });
});

test('recipe byte drift after import requires restarting before authentication', async () => {
  await isolatedBridge(async ({bridge, recipePath, receiptPath}) => {
    await fs.writeFile(receiptPath, JSON.stringify(localReceipt()));
    await fs.appendFile(recipePath, '\n');
    await assert.rejects(bridge.authenticateRuntimePins({engine: 'chromium'}), /recipe changed.*restart/u);
  });
});

test('recording metadata uses the portable recipe without authorizing or replacing a receipt', async () => {
  const portable = structuredClone(recipe);
  portable.playwright = '8.7.6';
  for (const [index, entry] of Object.values(portable.engines).entries()) {
    entry.revision = String(7000 + index);
    entry.version = `fixture-${index}`;
  }
  await isolatedBridge(async ({root, bridge, modulePath, receiptPath}) => {
    const modules = path.join(root, 'tools/browser/node_modules');
    const playwright = path.join(modules, 'playwright');
    const core = path.join(modules, 'playwright-core');
    await fs.mkdir(playwright, {recursive: true});
    await fs.mkdir(core);
    for (const directory of [playwright, core]) {
      await fs.writeFile(path.join(directory, 'package.json'), JSON.stringify({version: portable.playwright}));
    }
    const engines = {};
    for (const [name, entry] of Object.entries(portable.engines)) {
      const directory = path.join(root, '.tools/playwright-browsers', `${name}-${entry.revision}`);
      await fs.mkdir(directory, {recursive: true});
      const executable = path.join(directory, 'browser');
      await fs.writeFile(executable, `fixture ${name}`);
      engines[name] = {...entry, executable};
    }
    await fs.writeFile(path.join(core, 'browsers.json'), JSON.stringify({
      browsers: Object.entries(portable.engines).map(([name, entry]) =>
        ({name, revision: entry.revision, browserVersion: entry.version}))
    }));
    await fs.writeFile(path.join(playwright, 'index.mjs'), Object.entries(engines).map(([name, entry]) =>
      `export const ${name} = {executablePath: () => ${JSON.stringify(entry.executable)}};`).join('\n'));
    const bytes = '{not an authorizing receipt';
    await fs.writeFile(receiptPath, bytes);
    const stdout = await new Promise((resolve, reject) => {
      childProcess.execFile(process.execPath, [modulePath, '--record-runtime-metadata'],
        {env: {...process.env, BARRY_NODE: process.execPath, NODE_OPTIONS: '', NODE_PATH: ''}},
        (error, output) => error ? reject(error) : resolve(output));
    });
    const metadata = JSON.parse(stdout);
    assert.equal(metadata.playwright, portable.playwright);
    assert.deepEqual(metadata.engines, engines);
    assert.equal(await fs.readFile(receiptPath, 'utf8'), bytes);
    await assert.rejects(bridge.authenticateRuntimePins({engine: 'chromium'}), /tools\/provision_native\.py --browser/u);
  }, Buffer.from(JSON.stringify(portable)));
});

test('Node custody facts record the observed release and actual executable bytes', async () => {
  const facts = await nodeFacts();
  assert.equal(facts.version, process.version);
  const bytes = await fs.readFile(process.execPath);
  assert.deepEqual(facts.binary, {sha256: crypto.createHash('sha256').update(bytes).digest('hex'), size: bytes.length});
  assert.equal(facts.host.release, os.release());
  assert.deepEqual(Object.keys(facts.shared_objects),
    [...new Set(process.report.getReport().sharedObjects.filter(name => path.isAbsolute(name)))].sort());
});

async function fixture(action) {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'barry-browser-protocol-'));
  try {
    const raw = path.join(directory, 'raw.gray');
    const quads = path.join(directory, 'quads.json');
    const pixels = Buffer.from([0, 255, 77, 66, 1, 254]);
    await fs.writeFile(raw, pixels);
    await fs.writeFile(quads, JSON.stringify([geometry.corners]));
    await action({directory, raw, quads, pixels});
  } finally { await fs.rm(directory, {recursive: true, force: true}); }
}

test('source and delivered guide examples submit the same Micro-only profile through the selector and raw11 parser', async () => {
  const metadata = JSON.parse(await fs.readFile(new URL('../src/wasm/package.json', import.meta.url), 'utf8'));
  const guides = [await fs.readFile(new URL('../docs/browser-library.md', import.meta.url), 'utf8'),
    productGuide(metadata, metadata.files).toString('utf8')];
  await fixture(async ({raw, quads, pixels}) => {
    for (const guide of guides) {
      const options = JSON.parse(/^```json\n([^`]+?)\n```$/mu.exec(guide)[1]);
      validateScanOptions('scanGray', options);
      const selection = scanOptions(options, false);
      assert.equal(selection.symbologyMask, 2048);
      assert.equal(selection.pdf417SubtypeMask, 2);
      const fields = /^```text\n([^\n]+)\n```$/mu.exec(guide)[1].split('\t');
      assert.equal(fields.pop(), 'RAW');
      const request = await parseRequest([...fields, raw].join('\t'), 'scan');
      assert.deepEqual(Buffer.from(request.pixels, 'base64'), pixels);
      assert.deepEqual([request.width, request.height, request.stride, request.budgetMs, request.maxRegions], [2, 2, 4, 500, 32]);
      assert.deepEqual(scanOptions({symbologies: request.symbologies}, false), selection);
      assert.equal(request.requestOptions.protocol_version, 11);
      assert.equal(request.requestOptions.options_contract, metadata.barry.optionsContractVersion);
      fields[14] = '1'; // supplied field 15 is the proposal count, not a search cap
      const supplied = await parseRequest([...fields, raw, quads].join('\t'), 'decode_regions');
      assert.deepEqual(supplied.regions, [{corners: geometry.corners}]);
    }
  });
});

test('scan/localize transmit only raw minimal final-row bytes and options, not paths', async () => {
  await fixture(async ({raw, pixels}) => {
    for (const operation of ['scan', 'find_regions']) {
      const request = await parseRequest(`2\t2\t4\t500\t131072\t7\t1\t2\t5\t-1\t6\t2\t25\t0\t32\t${raw}`, operation);
      assert.deepEqual(Buffer.from(request.pixels, 'base64'), pixels);
      assert.equal(request.pixelSha256, crypto.createHash('sha256').update(pixels).digest('hex'));
      assert.equal(JSON.stringify(request).includes(raw), false);
      assert.equal(request.regions, undefined);
      assert.deepEqual(request.requestOptions, {
        protocol_version: 11, options_contract: 6, budget_ms: 500, enabled_mask: 131072,
        ean_upc_subtypes: 7, supplement_policy: 1, itf_subtypes: 2, itf_min_length: 5,
        itf_max_length: -1, qr_subtypes: 6, pdf417_subtypes: 2, databar_subtypes: 25, max_regions: 32,
        databar_read_linked_component: 0,
      });
    }
  });
});

test('protocol11 preserves sparse family IDs and ten independent selection words', async () => {
  await fixture(async ({raw}) => {
    const parse = (mask, subtypes = 15, policy = 0, itf = 7, lower = 0, upper = -1, q = 7, p = 3, d = 127, linked = 1) =>
      parseRequest([2, 2, 4, 0, mask, subtypes, policy, itf, lower, upper, q, p, d, linked, 32, raw].join('\t'), 'scan');
    const expected = new Map([[2048, ['PDF417']], [8192, ['AZTEC']],
      [16384, ['MAXICODE']], [32768, ['GS1_DATABAR']], [65536, ['DOTCODE']], [131072, ['EAN_UPC']],
      [196608, ['DOTCODE', 'EAN_UPC']], [262144, ['ITF']], [524288, ['HAN_XIN']]]);
    for (const [mask, names] of expected) assert.deepEqual((await parse(mask)).symbologies.enabled, names);
    assert.deepEqual((await parse(0x7ee70)).symbologies.enabled, ['CODE_128', 'CODE_39', 'CODE_93',
      'QR_CODE', 'DATA_MATRIX', 'PDF417', 'AZTEC', 'MAXICODE', 'GS1_DATABAR',
      'DOTCODE', 'EAN_UPC', 'ITF']);
    assert.deepEqual((await parse(0xfee70)).symbologies.enabled,
      [...(await parse(0x7ee70)).symbologies.enabled, 'HAN_XIN']);
    const dormant = await parse(196608, 10, 3, 3, 5, 9, 6, 2, 18, 0);
    assert.equal(dormant.requestOptions.databar_read_linked_component, 0);
    assert.equal(scanOptions({symbologies: dormant.symbologies}).dataBarReadLinkedComponent, 0);
    assert.deepEqual(dormant.symbologies, {
      enabled: ['DOTCODE', 'EAN_UPC'], eanUpc: {subtypes: ['EAN_8', 'UPC_E'], supplement: 'REQUIRE_5'},
      itf: {subtypes: ['STANDARD', 'IATA_2_OF_5'], minLength: 5, maxLength: 9},
      qr: {subtypes: ['MODEL_2', 'MICRO_QR']}, pdf417: {subtypes: ['MICROPDF417']},
      dataBar: {subtypes: ['TRUNCATED', 'LIMITED'], readLinkedComponent: false},
    });
    assert.deepEqual((await parse(0, 0, 4, 0, 0, 0, 0, 0, 0)).symbologies, {enabled: [],
      eanUpc: {subtypes: [], supplement: 'REQUIRE_2_OR_5'}, itf: {subtypes: [], maxLength: 0},
      qr: {subtypes: []}, pdf417: {subtypes: []}, dataBar: {subtypes: [], readLinkedComponent: true}});
    assert.deepEqual((await parse(262144, 15, 0, 4, 2147483647)).symbologies.itf,
      {subtypes: ['ITF_14'], minLength: 2147483647});
    for (const mask of [1, 15, 128, 256, 2047, 4096, 65535, 131071, 131089, 0x3fff0, 0x7fe70, 0x100000]) {
      await assert.rejects(parse(mask), /invalid symbology selection/u);
    }
    await assert.rejects(parse(0, 16, 0), /invalid symbology selection/u);
    await assert.rejects(parse(0, 15, 5), /invalid symbology selection/u);
    for (const masks of [[8, 3, 127], [7, 4, 127], [7, 3, 128]]) {
      await assert.rejects(parse(0, 15, 0, 7, 0, -1, ...masks), /invalid symbology selection/u);
    }
    for (const value of [2, -1, true, '00']) {
      await assert.rejects(parse(0, 15, 0, 7, 0, -1, 7, 3, 127, value), /linked-component|invalid integer/u);
    }
    for (const bounds of [[8, 0, -1], [7, -1, -1], [7, 0, -2], [7, 6, 5],
      [7, 2147483648, -1], [7, 0, 2147483648], [7, '+0', -1], [7, '-0', -1],
      [7, '00', -1], [7, 0, '-01'], [7, 0, '1\n'], [7, 0, ' 1'], [7, 0, 1.5]]) {
      await assert.rejects(parse(0, 15, 0, ...bounds), /invalid ITF selection|invalid integer protocol field/u);
    }
  });
});

test('supplied requests count actual quads including zero and preserve control pixels', async () => {
  await fixture(async ({raw, quads}) => {
    const request = await parseRequest(`2\t2\t4\t0\t131072\t15\t1\t2\t5\t5\t1\t0\t4\t0\t1\t${raw}\t${quads}`, 'decode_regions');
    assert.deepEqual(request.regions, [{corners: geometry.corners}]);
    assert.equal(JSON.stringify(request).includes(quads), false);
    assert.equal(request.requestOptions.qr_subtypes, 1);
    assert.equal(request.requestOptions.pdf417_subtypes, 0);
    assert.equal(request.requestOptions.databar_subtypes, 4);
    assert.equal(request.requestOptions.databar_read_linked_component, 0);
    assert.equal(request.symbologies.dataBar.readLinkedComponent, false);
    await fs.writeFile(quads, '[]');
    assert.deepEqual((await parseRequest(`2\t2\t4\t5000\t0\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t0\t${raw}\t${quads}`, 'decode_regions')).regions, []);
    await assert.rejects(parseRequest(`2\t2\t4\t0\t131072\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t1\t${raw}\t${quads}`, 'decode_regions'), /invalid decoding region/u);
    await fs.writeFile(quads, '[[true,0,1,0,1,1,0,1]]');
    await assert.rejects(parseRequest(`2\t2\t4\t0\t131072\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t1\t${raw}\t${quads}`, 'decode_regions'), /invalid decoding region/u);
  });
});

test('raw protocol rejects malformed numeric/options/path/buffer fields before inference', async () => {
  await fixture(async ({raw}) => {
    for (const fields of [
      ['true', 2, 4, 0, 16, 15, 0, 32, raw], ['2.0', 2, 4, 0, 16, 15, 0, 32, raw],
      [0, 2, 4, 0, 16, 15, 0, 32, raw], [2, 65536, 4, 0, 16, 15, 0, 32, raw],
      [2, 2, 1, 0, 16, 15, 0, 32, raw], [2, 2, 4294967296, 0, 16, 15, 0, 32, raw],
      [2, 2, 4, '9007199254740992', 16, 15, 0, 32, raw], [2, 2, 4, -1, 16, 15, 0, 32, raw],
      [2, 2, 4, 0, 16, 15, 0, 0, raw], [2, 2, 4, 0, 16, 15, 0, 129, raw],
      [2, 2, 4, 0, 16, 15, 0, 32, 'relative.gray'], [2, 2, 4, 0, 16, 15, 0, 32, raw + '\r']]) {
      fields.splice(7, 0, 7, 0, -1, 7, 3, 127, 1);
      await assert.rejects(parseRequest(fields.join('\t'), 'scan'));
    }
    await assert.rejects(parseRequest(`2\t2\t4\t0\t131072\t15\t0\t7\t0\t-1\t32\t${raw}`, 'scan'), /raw protocol11 field count/u);
    await assert.rejects(parseRequest(`2\t2\t4\t0\t16\t15\t0\t7\t0\t-1\t7\t3\t127\t32\t${raw}`, 'scan'), /raw protocol11 field count/u);
    await assert.rejects(parseRequest(`2\t2\t4\t0\t16\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t32\t${raw}\textra`, 'scan'), /field count/u);
    await fs.writeFile(raw, new Uint8Array(5));
    await assert.rejects(parseRequest(`2\t2\t4\t0\t16\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t32\t${raw}`, 'scan'), /buffer too small/u);
  });
});

test('raw DTO owns retail subtype and exact counted suffix and rejects malformed arms', () => {
  const record = base();
  const code = {...linear(), symbology: 'EAN_UPC', text: '400638133393100003',
    eanUpcInfo: {subtype: 'EAN_13', supplement: '00003'}};
  record.result.barcodes = [code];
  const [owned] = protocolDTO(record, 'scan').barcodes;
  assert.deepEqual(owned.ean_upc_info, {subtype: 'EAN_13', supplement: '00003'});
  const original = code.eanUpcInfo;
  for (const info of [null, undefined, {subtype: 'EAN_UPC', supplement: '00003'},
    {subtype: 'EAN_13', supplement: '003'}, {subtype: 'EAN_13', supplement: '00004'},
    {subtype: 'EAN_13', supplement: '000０3'}, {subtype: 'EAN_13', supplement: null}]) {
    code.eanUpcInfo = info;
    assert.throws(() => protocolDTO(record, 'scan'), /retail metadata|counted digits/u);
  }
  code.eanUpcInfo = original;
  code.symbology = 'CODE_128';
  assert.throws(() => protocolDTO(record, 'scan'), /retail metadata/u);
  assert.equal(owned.ean_upc_info.supplement, '00003');
});

test('raw DTO owns ITF metadata and rejects noncanonical or out-of-request records', () => {
  const code = {...linear(), symbology: 'ITF', text: '00123', itfInfo: {subtype: 'IATA_2_OF_5'}};
  const record = base();
  Object.assign(record.requestOptions, {enabled_mask: 0x40000, itf_subtypes: 2, itf_min_length: 5, itf_max_length: 5});
  record.result.barcodes = [code];
  const read = () => protocolDTO(record, 'scan');
  const output = read();
  assert.equal(output.barcodes[0].text, '00123');
  assert.deepEqual(output.barcodes[0].itf_info, {subtype: 'IATA_2_OF_5'});
  assert.deepEqual(output.request_options, record.requestOptions);
  for (const changes of [{enabled_mask: 0}, {itf_subtypes: 1}, {itf_min_length: 6, itf_max_length: -1},
    {itf_min_length: 0, itf_max_length: 0}, {protocol_version: 8}, {options_contract: 4},
    {protocol_version: 9, options_contract: 5}, {protocol_version: 10}, {itf_max_length: false}]) {
    const bad = {...record, requestOptions: {...record.requestOptions, ...changes}};
    assert.throws(() => protocolDTO(bad, 'scan'), /ITF|original selection|raw options echo/u);
  }
  for (const changes of [{itfInfo: undefined}, {itfInfo: null}, {itfInfo: {subtype: 'IATA_2_OF_5', extra: 1}},
    {itfInfo: {subtype: 'ITF'}}, {text: '000０3'}, {text: '0123\n'}, {votes: 1}, {scanlines: 22},
    {symbology: 'CODE_128'}, {qrInfo: {}}]) {
    record.result.barcodes = [{...code, ...changes}];
    assert.throws(read, /ITF|QR|original selection|linear evidence|barcode output/u);
  }
  Object.assign(record.requestOptions, {itf_subtypes: 7, itf_min_length: 0, itf_max_length: -1});
  for (const [subtype, text, valid] of [
    ['STANDARD', '10012345000018', true], ['STANDARD', '10012345000017', false], ['STANDARD', '0', false],
    ['STANDARD', '0'.repeat(128), true], ['ITF_14', '10012345000017', true], ['ITF_14', '10012345000018', false],
    ['IATA_2_OF_5', '10012345000017', true], ['IATA_2_OF_5', '0', true],
    ['IATA_2_OF_5', '0'.repeat(81), true], ['IATA_2_OF_5', '0'.repeat(82), false],
  ]) {
    record.result.barcodes = [{...code, text, itfInfo: {subtype}}];
    if (valid) assert.equal(read().barcodes[0].itf_info.subtype, subtype);
    else assert.throws(read, /ITF metadata/u);
  }
  Object.assign(code.itfInfo, {subtype: 'STANDARD'});
  assert.deepEqual(output.barcodes[0].itf_info, {subtype: 'IATA_2_OF_5'});
  assert.equal(output.request_options.itf_subtypes, 2);
  Object.assign(record.requestOptions, {enabled_mask: 16});
  record.result.barcodes = [{...linear(), itfInfo: code.itfInfo}];
  assert.throws(read, /inappropriate ITF metadata/u);
});

test('DTO preserves exact text, control characters and all independent browser clocks', () => {
  const record = base();
  record.result.barcodes = [linear(), qr()];
  const value = protocolDTO(record, 'scan');
  assert.equal(value.barcodes[0].text, '\u00000012\n é  ');
  assert.equal(value.barcodes[1].text, '\u0000 QR\r\n é  ');
  assert.equal(value.barcodes[1].qr_info.subtype, 'MODEL_2');
  assert.equal(value.barcodes[1].qr_info.error_correction, 'M');
  assert.equal(value.barcodes[1].qr_info.application_indicator, -1);
  assert.equal(value.barcodes[0].aztec_info, null);
  assert.equal(value.barcodes[1].aztec_info, null);
  assert.equal(value.barcodes[0].maxicode_info, null);
  assert.equal(value.barcodes[1].maxicode_info, null);
  assert.equal(value.barcodes[0].data_bar_info, null);
  assert.equal(value.barcodes[1].data_bar_info, null);
  assert.equal(value.barcodes[0].dotcode_info, null);
  assert.equal(value.barcodes[0].itf_info, null);
  assert.equal(value.barcodes[1].itf_info, null);
  assert.equal(value.barcodes[1].dotcode_info, null);
  assert.equal(value.barcodes[1].qr_info.sequence_parity, -1);
  assert.equal(value.elapsed_ms, 499.5);
  assert.equal(value.outer_elapsed_ms, 500);
  assert.equal(value.localization_ms, 10);
  assert.deepEqual(value.browser_transport, record.transport);
  assert.equal(value.stop_reason, 'complete');
  assert.deepEqual(JSON.parse(JSON.stringify(value)).barcodes, value.barcodes);
  assert.deepEqual(value.execution, {available_cpus: 4, participant_limit: 2,
    pool_helpers: 1, participants_used: 2, peak_participants: 2});
});

test('raw11 admits exact QR, PDF417 and ambiguous DataBar evidence only under the submitted selection', () => {
  const record = base();
  const emit = (barcode, requestOptions = {}) => protocolDTO({...record,
    requestOptions: {...record.requestOptions, ...requestOptions},
    result: {...record.result, barcodes: [barcode]}}, 'scan').barcodes[0];

  const m1 = qr(), model1 = qr();
  Object.assign(m1.qrInfo, {subtype: 'MICRO_QR', version: 1, errorCorrection: 'DETECTION_ONLY', mask: 3, correctedCodewords: 0});
  Object.assign(model1.qrInfo, {subtype: 'MODEL_1', version: 14});
  assert.equal(emit(m1, {qr_subtypes: 4}).qr_info.error_correction, 'DETECTION_ONLY');
  assert.equal(emit(model1, {qr_subtypes: 1}).qr_info.subtype, 'MODEL_1');
  assert.throws(() => emit(m1, {qr_subtypes: 0}), /QR/u);
  assert.throws(() => emit(m1, {qr_subtypes: 1}), /QR/u);
  for (const change of [{subtype: undefined}, {subtype: 'MODEL_2'}, {sequenceIndex: 0},
    {errorCorrection: 'M'}, {version: 2}, {mask: 4}, {fnc1: 1}, {correctedCodewords: 1}]) {
    assert.throws(() => emit({...m1, qrInfo: {...m1.qrInfo, ...change}}), /QR/u);
  }
  model1.qrInfo.version = 15;
  assert.throws(() => emit(model1), /QR/u);

  const micro = pdf();
  const microWire = emit(micro, {pdf417_subtypes: 2});
  assert.equal(microWire.symbology, 'PDF417');
  assert.deepEqual(microWire.pdf417_info, {payload_bytes: [0, 255], has_text: false, variant: 'micro',
    rows: 11, columns: 1, error_correction_level: null, error_correction_codewords: 7,
    corrected_codewords: 0, eci: null, eci_controls: [], reader_initialization: false, macro_info: null});
  for (const variant of ['full', 'compact']) {
    assert.equal(emit(pdf(variant), {pdf417_subtypes: 1}).pdf417_info.variant, variant);
    assert.throws(() => emit(pdf(variant), {pdf417_subtypes: 2}), /PDF417/u);
  }
  assert.throws(() => emit(micro, {pdf417_subtypes: 1}), /PDF417/u);
  assert.throws(() => emit({...micro, symbology: 'MICROPDF417'}), /original selection/u);
  for (const change of [{variant: 'MICROPDF417'}, {rows: 12}, {errorCorrectionLevel: 0},
    {errorCorrectionCodewords: 8}, {subtype: 'MICROPDF417'}]) {
    assert.throws(() => emit({...micro, pdf417Info: {...micro.pdf417Info, ...change}}), /PDF417/u);
  }

  const full = pdf('full');
  Object.assign(full.pdf417Info, {readerInitialization: true, eci: 3,
    eciControls: [{offset: 0, control: 927, assignment: 3}, {offset: 2, control: 925, assignment: 810900}],
    macroInfo: {segmentIndex: 0, fileId: '001', lastSegment: true, optionalFields: [923, 0, 1]}});
  const fullWire = JSON.parse(JSON.stringify(emit(full, {pdf417_subtypes: 1}))).pdf417_info;
  assert.deepEqual(fullWire, {payload_bytes: [0, 255], has_text: false, variant: 'full',
    rows: 11, columns: 1, error_correction_level: 0, error_correction_codewords: 2,
    corrected_codewords: 0, eci: 3, eci_controls: [[0, 927, 3], [2, 925, 810900]],
    reader_initialization: true,
    macro_info: {segment_index: 0, file_id: '001', last_segment: true, optional_fields: [923, 0, 1]}});

  const fixed = {...databar(), text: '0113112345678906'};
  for (const [layout, dataRows, accepted, rejected] of [
    ['OMNIDIRECTIONAL_OR_TRUNCATED', 1, [1, 2], [0, 4, 8, 16, 32, 64]],
    ['STACKED_UNSPECIFIED', 2, [4, 8], [0, 1, 2, 16, 32, 64]],
    ['STACKED', 2, [4], [0, 8]], ['STACKED_OMNIDIRECTIONAL', 2, [8], [0, 4]],
  ]) {
    fixed.dataBarInfo = {layout, dataRows, linkage: 'STANDALONE', primaryLength: 16, secondaryOffset: null, extraPackets: []};
    for (const mask of accepted) assert.equal(emit(fixed, {databar_subtypes: mask}).data_bar_info.layout, layout);
    for (const mask of rejected) assert.throws(() => emit(fixed, {databar_subtypes: mask}), /DataBar/u);
  }
});

test('raw11 rejects composite results when the request selects DataBar primary only', () => {
  const record = base();
  const decode = () => protocolDTO(record, 'scan');
  for (const linkage of ['CC_A', 'CC_B']) {
    const code = databar();
    code.dataBarInfo.linkage = linkage;
    if (linkage === 'CC_A') code.dataBarInfo.extraPackets.pop();
    record.result.barcodes = [code];
    record.requestOptions.databar_read_linked_component = 1;
    assert.equal(decode().barcodes[0].data_bar_info.linkage, linkage);
    record.requestOptions.databar_read_linked_component = 0;
    assert.throws(decode, /DataBar/u);
  }
  const [code] = record.result.barcodes;
  Object.assign(code.dataBarInfo, {linkage: 'LINKED_UNREAD', secondaryOffset: null, extraPackets: []});
  code.text = code.text.slice(0, code.dataBarInfo.primaryLength);
  assert.equal(decode().barcodes[0].data_bar_info.linkage, 'LINKED_UNREAD');
  for (const word of [2, -1, false, '0']) {
    record.requestOptions.databar_read_linked_component = word;
    assert.throws(decode, /linked-component/u);
  }
  delete record.requestOptions.databar_read_linked_component;
  assert.throws(decode, /raw options echo/u);
});

test('Data Matrix exact binary bytes, hasText and every metadata field survive conversion', () => {
  const record = base();
  record.result.barcodes = [dm()];
  const result = protocolDTO(record, 'scan');
  assert.deepEqual(result.barcodes[0].data_matrix_info, {payload_bytes: [0, 255, 0, 13, 10],
    has_text: false, rows: 10, columns: 10, eci: -1, gs1: false, corrected_codewords: 0,
    macro: 0, sequence_index: -1, sequence_count: 0, sequence_file_id: -1,
    reader_programming: false, fnc1_position: 0, application_indicator: -1});
  record.result.barcodes[0].dataMatrixInfo.payloadBytes[0] = 99;
  record.result.barcodes[0].corners[0] = 99;
  assert.equal(result.barcodes[0].data_matrix_info.payload_bytes[0], 0);
  assert.equal(result.barcodes[0].corners[0], 0);
});

test('Aztec counted binary payload, ordered ECI and independent append ID are lossless', () => {
  const record = base();
  const part = aztec();
  record.result.barcodes = [part];
  const {aztec_info} = protocolDTO(record, 'scan').barcodes[0];
  part.aztecInfo.payloadBytes[0] = 99;
  part.aztecInfo.sequenceIdBytes[2] = 99;
  part.aztecInfo.eciControls[0].offset = 99;
  assert.deepEqual(aztec_info, {payload_bytes: [0, 255, 65, 0], has_text: false, compact: true,
    layers: 4, data_codewords: 31, corrected_codewords: 1, mode_corrected_codewords: 2,
    eci_controls: [[2, 999999], [2, 3], [4, 26]], gs1: true, reader_initialization: false,
    sequence_index: 1, sequence_count: 4, sequence_id_bytes: [0, 128, 255]});
});

test('Aztec text projection is strict per segment and preserves Latin-1 controls and UTF-8 BOM', () => {
  const record = base();
  const part = aztec();
  record.result.barcodes = [part];
  part.text = 'A\u0080\ufeffé';
  Object.assign(part.aztecInfo, {hasText: true, payloadBytes: [65, 128, 239, 187, 191, 195, 169],
    eciControls: [{offset: 1, assignment: 3}, {offset: 2, assignment: 26}]});
  assert.equal(protocolDTO(record, 'scan').barcodes[0].text, part.text);
  part.aztecInfo.payloadBytes[6] = 255;
  assert.throws(() => protocolDTO(record, 'scan'), /invalid Aztec UTF-8/u);
  Object.assign(part.aztecInfo, {payloadBytes: [], eciControls: []});
  part.text = '';
  assert.equal(protocolDTO(record, 'scan').barcodes[0].aztec_info.has_text, true);
});

test('Aztec DTO rejects wrong tags, invalid layout, byte spans, controls and append sentinels', () => {
  const emit = part => {
    const record = base();
    record.result.barcodes = [part];
    return protocolDTO(record, 'scan');
  };
  const other = linear();
  delete other.aztecInfo;
  assert.throws(() => emit(other), /Aztec metadata/u);
  other.aztecInfo = aztec().aztecInfo;
  assert.throws(() => emit(other), /Aztec metadata/u);
  for (const change of [
    bar => { bar.aztecInfo = null; },
    bar => { bar.text = 'invented'; },
    bar => { bar.votes = 2; },
    bar => { bar.aztecInfo.layers = 5; },
    bar => { bar.aztecInfo.dataCodewords = 65; },
    bar => { bar.aztecInfo.correctedCodewords = 60; },
    bar => { bar.aztecInfo.modeCorrectedCodewords = 6; },
    bar => { bar.aztecInfo.readerInitialization = true; },
    bar => { bar.aztecInfo.sequenceIndex = 4; },
    bar => { bar.aztecInfo.sequenceCount = 1; },
    bar => { bar.aztecInfo.sequenceCount = 0; bar.aztecInfo.sequenceIndex = -1; },
    bar => { bar.aztecInfo.sequenceIdBytes[0] = -1; },
    bar => { bar.aztecInfo.payloadBytes = new Array(8190).fill(0); },
    bar => { bar.aztecInfo.payloadBytes = new Array(4); },
    bar => { bar.aztecInfo.eciControls[1].offset = 1; },
    bar => { bar.aztecInfo.eciControls[1].assignment = 1000000; },
  ]) {
    const part = aztec();
    change(part);
    assert.throws(() => emit(part), /Aztec|matrix\/stacked evidence/u);
  }
});

test('MaxiCode DTO owns bytes and ordered controls including opaque ECI and append', () => {
  const record = base();
  const part = maxi();
  record.result.barcodes = [part, maxi()];
  const {barcodes} = protocolDTO(record, 'scan');
  assert.equal(barcodes.length, 2);
  part.maxicodeInfo.payloadBytes[3] = 99;
  part.maxicodeInfo.eciControls[0].offset = 99;
  assert.deepEqual(barcodes[0].maxicode_info, {payload_bytes: [65, 29, 0, 255],
    has_text: false, mode: 5, postal_code: null, country_code: null, service_class: null,
    primary_corrected_codewords: 2, secondary_corrected_codewords: 56,
    eci_controls: [[2, 900001], [4, 3], [4, 26]], sequence_index: 7, sequence_count: 8});
  assert.deepEqual(barcodes[1], barcodes[0]);
});

test('MaxiCode DTO preserves exact carrier fields and segment text availability', () => {
  const record = base(), part = maxi();
  const m = part.maxicodeInfo;
  record.result.barcodes = [part];
  const emit = () => protocolDTO(record, 'scan').barcodes[0];
  Object.assign(m, {mode: 2, postalCode: '001234567', countryCode: '840', serviceClass: '007',
    secondaryCorrectedCodewords: 0, sequenceIndex: -1, sequenceCount: 0,
    hasText: true, payloadBytes: [65, 29, 66], eciControls: []});
  part.text = 'A\x1dB';
  const carrier = emit();
  assert.equal(carrier.text, 'A\x1dB');
  assert.deepEqual(carrier.maxicode_info.payload_bytes, [65, 29, 66]);
  assert.equal(carrier.maxicode_info.postal_code, '001234567');
  assert.equal(carrier.maxicode_info.country_code, '840');
  assert.equal(carrier.maxicode_info.service_class, '007');
  Object.assign(m, {mode: 3, postalCode: 'ABC:  ', payloadBytes: [128, 0, 239, 187, 191, 195, 169, 255],
    eciControls: [{offset: 2, assignment: 26}, {offset: 7, assignment: 3}]});
  part.text = '\u0080\0\ufefféÿ';
  assert.equal(emit().maxicode_info.postal_code, 'ABC:  ');
  m.payloadBytes[6] = 255;
  assert.throws(emit, /MaxiCode text projection/u);
  part.text = '';
  m.hasText = false;
  assert.equal(emit().maxicode_info.has_text, false);
  Object.assign(m, {mode: 6, postalCode: null, countryCode: null, serviceClass: null,
    payloadBytes: [], eciControls: [], hasText: true});
  assert.equal(emit().maxicode_info.mode, 6);
  assert.equal(emit().maxicode_info.has_text, true);
  m.hasText = false;
  assert.throws(emit, /MaxiCode text projection/u);
  m.eciControls = [{offset: 0, assignment: 900001}];
  assert.equal(emit().maxicode_info.has_text, false);
});

test('MaxiCode DTO refuses wrong tags, invalid modes, carrier fields, bounds and controls', () => {
  const record = base();
  const emit = part => {
    record.result.barcodes = [part];
    return protocolDTO(record, 'scan');
  };
  const other = linear();
  delete other.maxicodeInfo;
  assert.throws(() => emit(other), /MaxiCode metadata/u);
  other.maxicodeInfo = maxi().maxicodeInfo;
  assert.throws(() => emit(other), /MaxiCode metadata/u);
  for (const change of [
    bar => { bar.maxicodeInfo = null; },
    bar => { bar.text = 'invented'; },
    bar => { bar.votes = 2; },
    bar => { bar.scanlines = 1; },
  ]) {
    const part = maxi();
    change(part);
    assert.throws(() => emit(part), /MaxiCode|matrix\/stacked evidence/u);
  }
  for (const change of [
    m => { m.mode = 1; },
    m => { m.mode = 7; },
    m => { m.countryCode = '840'; },
    m => { m.mode = 2; m.countryCode = '84\n'; m.serviceClass = '007'; m.postalCode = '001'; },
    m => { m.mode = 2; m.countryCode = '840'; m.serviceClass = '007'; m.postalCode = 'A01'; },
    m => { m.mode = 3; m.countryCode = '840'; m.serviceClass = '007'; m.postalCode = 'ABCDE!'; },
    m => { m.mode = 3; m.countryCode = '840'; m.serviceClass = '007'; m.postalCode = 'abc   '; },
    m => { m.mode = 4; m.secondaryCorrectedCodewords = 41; },
    m => { m.primaryCorrectedCodewords = 11; },
    m => { m.secondaryCorrectedCodewords = 57; },
    m => { m.payloadBytes = new Array(145).fill(0); },
    m => { m.payloadBytes = new Array(4); },
    m => { m.payloadBytes[0] = 256; },
    m => { m.eciControls = new Array(145).fill({offset: 0, assignment: 3}); },
    m => { m.eciControls[1].offset = 1; },
    m => { m.eciControls[1].offset = 5; },
    m => { m.eciControls[1].assignment = 1000000; },
    m => { m.sequenceCount = 9; },
    m => { m.sequenceIndex = 8; },
    m => { m.sequenceCount = 0; },
  ]) {
    const part = maxi();
    change(part.maxicodeInfo);
    assert.throws(() => emit(part), /MaxiCode/u);
  }
});

test('DataBar DTO preserves exact join GS, detached packets and linked primary-only status', () => {
  const record = base(), part = databar();
  record.result.barcodes = [part, databar()];
  const {barcodes} = protocolDTO(record, 'scan');
  part.dataBarInfo.extraPackets[1].bytes[0] = 42;
  assert.equal(barcodes[0].text, '10ABC\x1d21123');
  assert.equal(barcodes[0].scanlines, 3);
  assert.deepEqual(barcodes[0].data_bar_info, {layout: 'EXPANDED', data_rows: 1, linkage: 'CC_B',
    primary_length: 5, secondary_offset: 6,
    extra_packets: [{identifier: ']e1', bytes: [49, 48, 65]}, {identifier: ']e2', bytes: [0, 29, 128, 255]}]});
  assert.deepEqual(barcodes[1], barcodes[0]);
  record.result.barcodes = [part];
  const emit = () => protocolDTO(record, 'decode_regions').barcodes[0].data_bar_info;
  part.text = '10ABC';
  part.dataBarInfo.secondaryOffset = 5;
  assert.equal(emit().secondary_offset, part.text.length);
  for (const linkage of ['STANDALONE', 'LINKED_UNREAD']) {
    Object.assign(part.dataBarInfo, {linkage, secondaryOffset: null, extraPackets: []});
    assert.deepEqual(emit(), {layout: 'EXPANDED', data_rows: 1, linkage,
      primary_length: 5, secondary_offset: null, extra_packets: []});
  }
  part.text = '01131123456789061701061510A123456';
  Object.assign(part.dataBarInfo, {layout: 'LIMITED', linkage: 'CC_A', primaryLength: 16, secondaryOffset: 16});
  assert.equal(emit().secondary_offset, 16);
  part.text = '0113112345678906(21)2D-data';
  assert.equal(protocolDTO(record, 'scan').barcodes[0].text, part.text);
  part.text = '0101311234567894' + [91, 92, 93, 94, 95].map(ai => ai + '1234567890'.repeat(6)).join('\x1d');
  Object.assign(part.dataBarInfo, {layout: 'OMNIDIRECTIONAL_OR_TRUNCATED', linkage: 'CC_B'});
  assert.equal(protocolDTO(record, 'scan').barcodes[0].text, part.text);
  // A full wire packet table plus the exact packed-byte boundary.
  part.dataBarInfo.extraPackets = [
    ...Array(53).fill({identifier: ']e1', bytes: [49, 48, 65]}),
    {identifier: ']e2', bytes: Array(225).fill(255)},
  ];
  assert.equal(emit().extra_packets.length, 54);
  assert.equal(emit().extra_packets.at(-1).bytes.length, 225);
});

test('DataBar DTO rejects missing or foreign details, impossible layout, bad text and packet spans', () => {
  const record = base();
  for (const mutate of [
    bar => { delete bar.dataBarInfo; },
    bar => { bar.dataBarInfo = null; },
    bar => { bar.symbology = 'CODE_128'; },
    bar => { bar.symbology = 'RSS_14'; },
    bar => { bar.dataMatrixInfo = {}; },
    bar => { bar.votes = 1; },
    bar => { bar.scanlines = 22; },
    bar => { bar.text = '10ABé\x1d21123'; },
    bar => { bar.text = '10ABC\x1d\x1d1123'; },
    bar => { bar.text += '7'.repeat(512); },
    bar => { bar.text = '0113112345678907'; Object.assign(bar.dataBarInfo,
      {layout: 'LIMITED', primaryLength: 16, secondaryOffset: 16}); },
    bar => { bar.dataBarInfo.layout = 'EXPANDED_STACKED'; },
    bar => { bar.dataBarInfo.dataRows = 12; },
    bar => { bar.dataBarInfo.linkage = 'CC-B'; },
    bar => { bar.dataBarInfo.linkage = 'LINKED_UNREAD'; },
    bar => { bar.dataBarInfo.primaryLength = 0; },
    bar => { bar.dataBarInfo.secondaryOffset = null; },
    bar => { bar.dataBarInfo.secondaryOffset = 5; },
    bar => { bar.dataBarInfo.secondaryOffset = 7; },
    bar => { bar.dataBarInfo.extraPackets = Array(55).fill({identifier: ']e1', bytes: [49, 48, 65]}); },
    bar => { bar.dataBarInfo.extraPackets = Array(2); },
    bar => { bar.dataBarInfo.extraPackets[0].bytes = [49, 48, 65, 29]; },
    bar => { bar.dataBarInfo.extraPackets[1].bytes = Array(382).fill(0); },
    bar => { bar.dataBarInfo.extraPackets[1].bytes = Array(4); },
    bar => { bar.dataBarInfo.extraPackets[1].bytes[0] = 256; },
    bar => { bar.dataBarInfo.extraPackets[1].offset = 3; },
    bar => { bar.dataBarInfo.extraPackets[0].identifier = ']e2'; },
    bar => { bar.dataBarInfo.extraPackets[1].identifier = ']e0'; },
    bar => { bar.dataBarInfo.linkage = 'CC_A'; },
  ]) {
    const part = databar();
    mutate(part);
    record.result.barcodes = [part];
    assert.throws(() => protocolDTO(record, 'scan'), /DataBar|invalid barcode output|original selection/u);
  }
  for (const value of [undefined, databar().dataBarInfo]) {
    record.result.barcodes = [{...linear(), dataBarInfo: value}];
    assert.throws(() => protocolDTO(record, 'scan'), /DataBar/u);
  }
});

test('DotCode DTO preserves exact binary bytes, ECI order and one-based append independently', () => {
  const record = base(), part = dotcode();
  record.result.barcodes = [part, dotcode()];
  const {barcodes} = protocolDTO(record, 'scan');
  part.dotcodeInfo.payloadBytes[1] = 42;
  part.dotcodeInfo.eciControls[0].assignment = 3;
  assert.equal(barcodes.length, 2);
  assert.deepEqual(barcodes[0], barcodes[1]);
  assert.deepEqual(barcodes[0].dotcode_info, {payload_bytes: [0, 255, 65, 0], has_text: false,
    rows: 20, columns: 17, mask: 3, corrected_codewords: 2, gs1: false, reader_programming: false,
    macro_format: null, eci_controls: [[0, 899], [4, 26]], sequence_index: 17, sequence_count: 35});
});

test('Han Xin raw11 preserves binary multiplicity and ordered ECI pairs', () => {
  const record = base(), part = hanxin();
  record.result.barcodes = [linear(), part, hanxin()];
  const {barcodes} = protocolDTO(record, 'scan');
  part.hanXinInfo.payloadBytes[1] = 42;
  part.hanXinInfo.eciControls[0].assignment = 3;
  assert.equal(barcodes[0].han_xin_info, null);
  assert.deepEqual(barcodes[1], barcodes[2]);
  assert.deepEqual(barcodes[1].han_xin_info, {payload_bytes: [0, 255, 29], has_text: false,
    version: 3, level: 3, mask: 2, corrected_codewords: 0, gs1: false,
    eci_controls: [[0, 999999], [0, 899], [3, 26]]});
  record.requestOptions.enabled_mask = 0x7ee70;
  assert.throws(() => protocolDTO(record, 'scan'), /outside the original selection/u);
});

test('Han Xin raw11 validates counted UTF-8 bytes, GS1 framing and active arm', () => {
  const record = base();
  const emit = part => {
    record.result.barcodes = [part];
    return protocolDTO(record, 'decode_regions').barcodes[0];
  };
  const framed = hanxin();
  Object.assign(framed.hanXinInfo, {gs1: true, payloadBytes: [], hasText: true, eciControls: []});
  assert.equal(emit(framed).han_xin_info.has_text, true);
  const extended = {...framed, text: '\u{1f600}'.repeat(3264), hanXinInfo: {...framed.hanXinInfo,
    version: 84, level: 1, gs1: false, payloadBytes: [0x94, 0x39, 0xfc, 0x36]}};
  assert.equal(emit(extended).text, extended.text);
  assert.throws(() => emit({...extended, text: extended.text + '\0'}), /invalid Han Xin/u);
  assert.throws(() => emit({...extended, text: '\ud800'}), /invalid Han Xin/u);
  for (const change of [
    b => { delete b.hanXinInfo; },
    b => { b.hanXinInfo = null; },
    b => { b.symbology = 'CODE_128'; },
    b => { b.hanXinInfo.gs1 = true; },
    b => { b.hanXinInfo.payloadBytes[1] = -1; },
    b => { b.hanXinInfo.eciControls[1].offset = 2; b.hanXinInfo.eciControls[2].offset = 1; },
    b => { b.hanXinInfo.eciControls[0].assignment = 1000000; },
    b => { b.hanXinInfo.correctedCodewords = 25; }, // Version 3 level 3 has 24 parity words.
  ]) {
    const invalid = hanxin();
    change(invalid);
    assert.throws(() => emit(invalid), /invalid Han Xin/u);
  }
});

test('DotCode text is strict ASCII, Latin-1 or UTF-8 by counted segment, without BOM loss', () => {
  const record = base(), part = dotcode(), info = part.dotcodeInfo;
  record.result.barcodes = [part];
  const emit = () => protocolDTO(record, 'decode_regions').barcodes[0];
  part.text = 'A\u0080\ufeffé\0';
  Object.assign(info, {hasText: true, payloadBytes: [65, 128, 239, 187, 191, 195, 169, 0],
    eciControls: [{offset: 1, assignment: 811799}, {offset: 1, assignment: 3}, {offset: 2, assignment: 26},
      {offset: 8, assignment: 899}]});
  assert.equal(emit().text, part.text);
  info.gs1 = true;
  assert.equal(emit().dotcode_info.gs1, true); // Text, controls and append are still independent.
  info.gs1 = false;
  info.eciControls[2].offset = 3; // UTF-8 starts with a continuation byte.
  assert.throws(emit, /DotCode/u);
  part.text = '';
  info.hasText = false;
  assert.equal(emit().dotcode_info.has_text, false);
  Object.assign(info, {eciControls: [], payloadBytes: [128]});
  assert.equal(emit().dotcode_info.has_text, false); // Default is not Latin-1.
  Object.assign(info, {eciControls: [{offset: 0, assignment: 899}], payloadBytes: [], hasText: true});
  assert.equal(emit().dotcode_info.has_text, true);

  part.text = '[)>\x1e01A\x04';
  Object.assign(info, {macroFormat: '01', eciControls: [], payloadBytes: [...Buffer.from(part.text)]});
  assert.equal(emit().dotcode_info.macro_format, '01');
  for (const text of ['[)>\x1e05A\x04', '[)>\x1e05\x1dA\x1e\x04']) {
    part.text = text;
    Object.assign(info, {macroFormat: '05', payloadBytes: [...Buffer.from(text)]});
    assert.equal(emit().dotcode_info.macro_format, '05');
  }
  Object.assign(info, {macroFormat: null, sequenceIndex: null, sequenceCount: null, rows: 200, columns: 199,
    correctedCodewords: 738, payloadBytes: Array(3685).fill(233),
    eciControls: Array(735).fill({offset: 0, assignment: 3})});
  part.text = 'é'.repeat(3685);
  assert.equal(emit().dotcode_info.eci_controls.length, 735);
});

test('DotCode DTO refuses foreign or absent metadata and malformed counted evidence', () => {
  const record = base();
  for (const change of [
    bar => { delete bar.dotcodeInfo; },
    bar => { bar.dotcodeInfo = null; },
    bar => { bar.symbology = 'CODE_128'; },
    bar => { bar.qrInfo = {}; },
    bar => { bar.votes = 2; },
    bar => { bar.scanlines = 1; },
    bar => { bar.text = 'invented'; },
    bar => { bar.dotcodeInfo.hasText = true; },
    bar => { bar.dotcodeInfo.rows = true; },
    bar => { bar.dotcodeInfo.rows = 201; },
    bar => { bar.dotcodeInfo.rows = 21; },
    bar => { Object.assign(bar.dotcodeInfo, {rows: 5, columns: 6}); },
    bar => { bar.dotcodeInfo.correctedCodewords = 100; },
    bar => { bar.dotcodeInfo.mask = 4; },
    bar => { bar.dotcodeInfo.payloadBytes = Array(3686).fill(0); },
    bar => { bar.dotcodeInfo.payloadBytes = Array(4); },
    bar => { bar.dotcodeInfo.payloadBytes[2] = 256; },
    bar => { bar.dotcodeInfo.eciControls = Array(736).fill({offset: 0, assignment: 3}); },
    bar => { bar.dotcodeInfo.eciControls[1].offset = 5; },
    bar => { bar.dotcodeInfo.eciControls[0].offset = 3; bar.dotcodeInfo.eciControls[1].offset = 2; },
    bar => { bar.dotcodeInfo.eciControls[1].assignment = 811800; },
    bar => { bar.dotcodeInfo.eciControls[1].offset = 1.5; },
    bar => { bar.dotcodeInfo.eciControls[0].control = 0; },
    bar => { bar.dotcodeInfo.readerProgramming = 1; },
    bar => { bar.dotcodeInfo.gs1 = bar.dotcodeInfo.readerProgramming = true; },
    bar => { bar.dotcodeInfo.macroFormat = 5; },
    bar => { bar.dotcodeInfo.macroFormat = '05'; },
    bar => { bar.dotcodeInfo.sequenceIndex = 0; },
    bar => { bar.dotcodeInfo.sequenceCount = 36; },
    bar => { bar.dotcodeInfo.sequenceCount = null; },
    bar => { bar.dotcodeInfo.sequenceIndex = null; },
  ]) {
    const part = dotcode();
    change(part);
    record.result.barcodes = [part];
    assert.throws(() => protocolDTO(record, 'scan'), /DotCode|matrix metadata/u);
  }
  const foreign = linear();
  delete foreign.dotcodeInfo;
  record.result.barcodes = [foreign];
  assert.throws(() => protocolDTO(record, 'scan'), /DotCode/u);
  delete record.result.barcodes;
  record.result.regions = [{...geometry, dotcodeInfo: null}];
  assert.throws(() => protocolDTO(record, 'find_regions'), /invalid localization region evidence/u);
  record.result.regions = [{...geometry, itfInfo: null}];
  assert.throws(() => protocolDTO(record, 'find_regions'), /invalid localization region evidence/u);
});

test('all completion reasons, localization-only and supplied-zero localization remain explicit', () => {
  for (let reason = 0; reason < 4; reason++) {
    const record = base();
    record.result.complete = reason === 0;
    record.result.stopReason = reason;
    delete record.result.barcodes;
    record.result.regions = [geometry];
    const output = protocolDTO(record, 'find_regions');
    assert.equal(output.stop_reason, ['complete', 'deadline', 'region_limit', 'work_limit'][reason]);
    assert.equal(output.barcodes, undefined);
    assert.deepEqual(output.regions, [geometry]);
  }
  const record = base();
  record.result.localizationMs = 0;
  assert.equal(protocolDTO(record, 'decode_regions').localization_ms, 0);
});

test('invalid DTO clocks, geometry, bytes or metadata fail rather than fabricate empty success', () => {
  const changes = [record => { record.outerElapsedMs = NaN; },
    record => { record.result.elapsedMs = Infinity; }, record => { record.result.complete = 1; },
    record => { record.result.stopReason = 1; }, record => { record.result.localizationMs = -1; },
    record => { record.result.execution.participantsUsed = 3; },
    record => { record.result.execution.peakParticipants = 3; },
    record => { record.result.execution.poolHelpers = 0; },
    record => { delete record.result.execution; },
    record => { record.result.barcodes[0].corners[0] = Infinity; },
    record => { record.result.barcodes[0].dataMatrixInfo.payloadBytes = [0, 256]; },
    record => { record.result.barcodes[0].dataMatrixInfo.hasText = 1; },
    record => { record.result.barcodes[0].dataMatrixInfo.sequenceFileId = 1; },
    record => { record.result.barcodes[0].dataMatrixInfo.gs1 = true; },
    record => { record.result.barcodes[0].dataMatrixInfo = null; }];
  for (const change of changes) {
    const record = base(); record.result.barcodes = [dm()]; change(record);
    assert.throws(() => protocolDTO(record, 'scan'));
  }
  const record = base(); record.result.barcodes = [qr()];
  record.result.barcodes[0].qrInfo.sequenceCount = 1;
  assert.throws(() => protocolDTO(record, 'scan'), /QR metadata/u);
});

test('declared sets are independent from input identity and safe long budgets stay exact', async () => {
  await fixture(async ({raw}) => {
    for (const [mask, expected] of [[0, []], [131072, ['EAN_UPC']], [1536, ['QR_CODE', 'DATA_MATRIX']]]) {
      const value = await parseRequest(`2\t2\t4\t9007199254740991\t${mask}\t15\t0\t7\t0\t-1\t7\t3\t127\t1\t32\t${raw}`, 'scan');
      assert.equal(value.budgetMs, Number.MAX_SAFE_INTEGER);
      assert.deepEqual(value.symbologies.enabled, expected);
    }
  });
});

test('only per-process profile names are normalized, never meaningful flags or binaries', () => {
  const args = ['--headless', '--user-data-dir=/tmp/playwright_chromiumdev_profile-aBc123',
    '--remote-debugging-pipe', '--disable-features=One,Two', '/real/browser'];
  assert.deepEqual(normalizeArguments(args), ['--headless',
    '--user-data-dir=/tmp/playwright_chromiumdev_profile-<temporary>',
    '--remote-debugging-pipe', '--disable-features=One,Two', '/real/browser']);
});

test('descendant closure is order-independent, excludes unrelated cycles and requires a live root', () => {
  const rows = [
    {pid: 44, parent: 30, started: 'Thu Nov  5 01:02:03 2026'},
    {pid: 90, parent: 1, started: 'Thu Nov  5 01:02:04 2026'},
    {pid: 30, parent: 20, started: 'Thu Nov  5 01:02:03 2026'},
    {pid: 71, parent: 70, started: 'Thu Nov  5 01:02:04 2026'},
    {pid: 20, parent: 10, started: 'Thu Nov  5 01:02:02 2026'},
    {pid: 10, parent: 1, started: 'Thu Nov  5 01:02:01 2026'},
    {pid: 70, parent: 71, started: 'Thu Nov  5 01:02:04 2026'},
  ];
  const snapshot = structuredClone(rows);
  const birth = 'Thu Nov  5 01:02:01 2026';
  assert.deepEqual(new Set(descendants(10, rows, birth)), new Set([10, 20, 30, 44]));
  assert.deepEqual(new Set(descendants(10, rows.toReversed(), birth)), new Set([10, 20, 30, 44]));
  assert.deepEqual(descendants(1, rows, birth), []);
  assert.deepEqual(descendants(10, rows.filter(row => row.pid !== 10), birth), []);
  assert.deepEqual(descendants(10, [], birth), []);
  assert.deepEqual(rows, snapshot);
});

test('a reused root PID cannot authorize its new subtree while a known orphan retains its own identity', () => {
  const rows = [
    {pid: 10, parent: 1, started: 'new browser-unrelated birth'},
    {pid: 20, parent: 10, started: 'new browser-unrelated child'},
    {pid: 30, parent: 1, started: 'original known renderer'},
    {pid: 40, parent: 30, started: 'original renderer child'},
  ];
  assert.deepEqual(descendants(10, rows, 'original browser birth'), []);
  assert.deepEqual(new Set(descendants(30, rows, 'original known renderer')), new Set([30, 40]));
});
