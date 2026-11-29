#!/usr/bin/env node
// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/** Persistent raw_protocol.ProcessConsumer over the shipped public WorkerScanner.
 *
 * node tools/browser_process_consumer.mjs --product /absolute/products/wasm
 *   --execution serial|threads [--engine chromium|firefox|webkit] [--ready]
 * Operations: default scan, --localize, or --decode-regions. Input is the existing
 * sixteen-field protocol11 (supplied decoding adds the absolute quads JSON path).
 * --describe-runtime launches the real browser without importing/scanning Barry.
 * --self-test / --self-test-localization execute public APIs, not protocol mocks.
 * All diagnostics/lifecycle facts go to stderr; stdout is only the raw protocol.
 */
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import childProcess from 'node:child_process';
import os from 'node:os';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {once} from 'node:events';
import {validateDataBarInfo, validateHanXinInfo, validateQrInfo, validatePdf417Info, isGeometryOnly} from '../src/wasm/js/databar-result.mjs';
import {validateDotCodeInfo} from '../src/wasm/js/dotcode-result.mjs';
import {familySubtypeNames, symbologyBit, supportedSymbologies as SYMBOLOGIES,
  supportedSymbologyMask as ALL_SYMBOLOGIES} from '../src/wasm/js/symbology-selection.mjs';

const RAW_PROTOCOL_VERSION = 11;
const OPTIONS_CONTRACT_VERSION = 6;
const WORKER_PROTOCOL_VERSION = 13;

const HASH = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const fail = message => { throw new Error(message); };
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PLAYWRIGHT = path.join(ROOT, 'tools/browser/node_modules/playwright');
const CACHE = path.join(ROOT, '.tools/playwright-browsers');
const RECIPE_PATH = path.join(ROOT, 'tools/browser_runtime_pins.json');
const RECEIPT_PATH = path.join(ROOT, '.tools/browser-runtime/receipt.json');
const RECIPE_BYTES = fs.readFileSync(RECIPE_PATH);
const RECIPE = readRecipe(RECIPE_BYTES);
const RECIPE_IDENTITY = Object.freeze({sha256: HASH(RECIPE_BYTES), size: RECIPE_BYTES.length});
const NODE_MINIMUM = JSON.parse(fs.readFileSync(path.join(ROOT, 'tools/native-provision.json'), 'utf8')).node_minimum;
const PLAYWRIGHT_VERSION = RECIPE.playwright;
const PINNED = Object.freeze(Object.fromEntries(Object.entries(RECIPE.engines)
  .map(([name, entry]) => [name, Object.freeze([entry.revision, entry.version])])));
const STOP = ['complete', 'deadline', 'region_limit', 'work_limit'];
const RETAIL_SUBTYPES = Object.freeze(['EAN_13', 'EAN_8', 'UPC_A', 'UPC_E']);
const RETAIL_WIDTHS = new Map(RETAIL_SUBTYPES.map((name, index) => [name, [13, 8, 12, 8][index]]));
const SUPPLEMENT_POLICIES = Object.freeze(['IGNORE', 'READ_IF_FOUND', 'REQUIRE_2', 'REQUIRE_5', 'REQUIRE_2_OR_5']);
const ITF_SUBTYPES = Object.freeze(['STANDARD', 'IATA_2_OF_5', 'ITF_14']);
const MAX_ITF_BOUND = 0x7fffffff;
const finite = value => typeof value === 'number' && Number.isFinite(value);
const integer = (value, lo, hi) => Number.isSafeInteger(value) && value >= lo && value <= hi;

/** Stable version admission is separate from exact host-closure authentication. */
function validateNodeVersion(version) {
  const match = typeof version === 'string' && /^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/u.exec(version);
  const minimum = NODE_MINIMUM.split('.').map(Number);
  const parts = match && match.slice(1).map(Number);
  if (!parts || match[0] !== version || !parts.every(Number.isSafeInteger) ||
      !(parts[0] > minimum[0] || (parts[0] === minimum[0] &&
        (parts[1] > minimum[1] || (parts[1] === minimum[1] && parts[2] >= minimum[2]))))) {
    fail(`Node ${NODE_MINIMUM} or newer required; install node on PATH or set BARRY_NODE`);
  }
  return version;
}
/** Bound one lifecycle promise without changing the original operation's budget. */
async function bounded(promise, milliseconds, message) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error(message)), milliseconds);
    })]);
  } finally { clearTimeout(timer); }
}

/** Host key selects producer-observed bytes; no other host's hashes authorize it. */
function hostKey() {
  const arch = process.arch === 'x64' ? 'x86_64' : process.arch;
  const key = `${process.platform}-${arch}`;
  if (!['darwin-arm64', 'darwin-x86_64', 'linux-x86_64', 'linux-arm64'].includes(key)) {
    fail('unsupported browser host; run tools/provision_native.py --browser on a supported host');
  }
  return key;
}

/** Portable choices are read from the same bytes as their import-time identity. */
function readRecipe(bytes) {
  const recipe = JSON.parse(bytes.toString('utf8'));
  if (!fields(recipe, 'engines,playwright,schema_version') || recipe.schema_version !== 3 || !text(recipe.playwright) ||
      !object(recipe.engines) || Object.keys(recipe.engines).sort().join(',') !== 'chromium,firefox,webkit' ||
      !Object.values(recipe.engines).every(entry => fields(entry, 'revision,version') &&
        typeof entry.revision === 'string' && /^[0-9]+$/u.test(entry.revision) && text(entry.version))) {
    fail('invalid portable browser recipe schema');
  }
  return recipe;
}

function currentRecipe() {
  if (!fs.readFileSync(RECIPE_PATH).equals(RECIPE_BYTES)) {
    fail('browser recipe changed during command; restart the command');
  }
}

function object(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function fields(value, names) {
  return object(value) && Object.keys(value).sort().join(',') === names;
}

function text(value) {
  return typeof value === 'string' && value.length > 0;
}

function facts(value) {
  return fields(value, 'sha256,size') &&
    typeof value.sha256 === 'string' && /^[0-9a-f]{64}$/u.test(value.sha256) &&
    Number.isSafeInteger(value.size) && value.size >= 0;
}

function relativeMember(value) {
  return text(value) && !value.includes('\0') && !path.isAbsolute(value) &&
    value.split('/').every(part => part && part !== '.' && part !== '..');
}

function tree(value) {
  return object(value) && Object.keys(value).length > 0 &&
    Object.entries(value).every(([name, entry]) => relativeMember(name) &&
      (facts(entry) || (object(entry) && Object.keys(entry).join(',') === 'symlink' && text(entry.symlink))));
}

/** Validate local custody before inspecting or importing any installed runtime. */
function validateHostReceipt(receipt, recipeIdentity) {
  const invalid = () => fail('invalid or stale browser runtime receipt; run tools/provision_native.py --browser explicitly');
  if (!fields(receipt, 'closure,host,recipe,schema_version') || receipt.schema_version !== 1 || receipt.host !== hostKey() ||
      !facts(receipt.recipe) || !facts(recipeIdentity) ||
      canonical(receipt.recipe) !== canonical(recipeIdentity)) invalid();
  const closure = receipt.closure;
  if (!fields(closure, 'closure_version,engines,node,packages') || closure.closure_version !== 2) invalid();
  const {node, packages, engines} = closure;
  if (!fields(node, 'binary,host,shared_objects,version') || !text(node.version) || !facts(node.binary) ||
      !object(node.shared_objects) || !Object.entries(node.shared_objects).every(([name, entry]) =>
        path.isAbsolute(name) && !name.includes('\0') && (facts(entry) || (process.platform === 'darwin' &&
          (name.startsWith('/usr/lib/') || name.startsWith('/System/Library/')) &&
          fields(entry, 'system_shared_cache_image') && entry.system_shared_cache_image === true))) ||
      !fields(node.host, 'machine,release,system,version') ||
      !['system', 'machine', 'release', 'version'].every(key => text(node.host[key])) ||
      !fields(packages, 'files,lock,manifest') || !facts(packages.manifest) || !facts(packages.lock) || !tree(packages.files) ||
      !object(engines) || canonical(Object.keys(engines).sort()) !== canonical(Object.keys(PINNED).sort()) ||
      !Object.entries(engines).every(([name, entry]) => fields(entry, 'directory,executable,files,revision,version') &&
        entry.revision === PINNED[name][0] && entry.version === PINNED[name][1] &&
        relativeMember(entry.directory) && !entry.directory.includes('/') && !entry.directory.startsWith('.') &&
        relativeMember(entry.executable) && tree(entry.files))) invalid();
  return closure;
}

/** Never consult historical or another machine's observations as authorization. */
function hostReceipt() {
  try {
    currentRecipe();
    return validateHostReceipt(JSON.parse(fs.readFileSync(RECEIPT_PATH, 'utf8')), RECIPE_IDENTITY);
  } catch (error) {
    fail(`browser runtime receipt unavailable or invalid: ${error.message}; run tools/provision_native.py --browser explicitly`);
  }
}

/** Stable object comparison makes member order irrelevant, never membership. */
function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value !== null && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Hash actual regular-file bytes without loading browser binaries into memory. */
async function fileFacts(file) {
  if (!(await fsp.stat(file)).isFile()) fail(`required runtime file missing: ${file}`);
  const digest = crypto.createHash('sha256');
  for await (const chunk of fs.createReadStream(file)) digest.update(chunk);
  return {sha256: digest.digest('hex'), size: (await fsp.stat(file)).size};
}

/** Bind exact recursive membership and internal symlink targets like Python's seal. */
async function treeFacts(directory) {
  const root = await fsp.realpath(directory);
  const result = {};
  async function visit(current) {
    for (const entry of await fsp.readdir(current, {withFileTypes: true})) {
      const file = path.join(current, entry.name);
      const relative = path.relative(root, file).split(path.sep).join('/');
      if (entry.isSymbolicLink()) {
        const real = await fsp.realpath(file);
        if (real !== root && !real.startsWith(root + path.sep)) fail(`external runtime symlink: ${file}`);
        result[relative] = {symlink: await fsp.readlink(file)};
      } else if (entry.isDirectory()) await visit(file);
      else if (entry.isFile()) result[relative] = await fileFacts(file);
      else fail(`unsupported runtime member: ${file}`);
    }
  }
  await visit(root);
  if (!Object.keys(result).length) fail('empty browser runtime closure');
  return result;
}

/** Node's loaded system-library identity is part of the host-specific seal. */
async function nodeFacts() {
  const files = {};
  for (const file of process.report.getReport().sharedObjects.filter(name => path.isAbsolute(name)).sort()) {
    if (fs.existsSync(file)) files[file] = await fileFacts(file);
    else if (process.platform === 'darwin' && (file.startsWith('/usr/lib/') || file.startsWith('/System/Library/'))) {
      files[file] = {system_shared_cache_image: true};
    } else fail(`missing Node shared library: ${file}`);
  }
  return {version: process.version, binary: await fileFacts(fs.realpathSync(process.execPath)), shared_objects: files,
    host: {system: os.type(), machine: os.machine(), release: os.release(), version: os.version()}};
}

/** Honor an explicit override; otherwise the caller already selected Node via
 * PATH/resolve_node. Supervisors intentionally sanitize PATH after resolving argv,
 * so their authenticated absolute interpreter must not be rediscovered there.
 */
function selectedNode() {
  let selected = process.env.BARRY_NODE;
  if (selected !== undefined && !selected) fail('invalid BARRY_NODE selection');
  if (selected?.startsWith('~/')) selected = path.join(os.homedir(), selected.slice(2));
  if (selected !== undefined && fs.realpathSync(selected) !== fs.realpathSync(process.execPath)) {
    fail('running Node differs from BARRY_NODE selection');
  }
}

/** Reject startup injection and changed npm bytes before importing Playwright. */
async function authenticateNodePackages() {
  const closure = hostReceipt();
  validateNodeVersion(process.version);
  if (process.execArgv.length || process.env.NODE_OPTIONS || process.env.NODE_PATH) fail('Node startup overrides are not permitted');
  selectedNode();
  const packages = {manifest: await fileFacts(path.join(ROOT, 'tools/browser/package.json')),
    lock: await fileFacts(path.join(ROOT, 'tools/browser/package-lock.json')),
    files: await treeFacts(path.join(ROOT, 'tools/browser/node_modules'))};
  if (canonical(packages) !== canonical(closure.packages) || canonical(await nodeFacts()) !== canonical(closure.node)) {
    fail('pinned Node/npm/system-library closure changed; run tools/provision_native.py --browser explicitly');
  }
  return closure;
}

/** Resolve host layouts through Playwright's installed public registry.
 * This reads installed metadata only: no CLI installation or browser launch.
 * Recording mode is provisioning's non-authorizing identity-capture hook.
 */
async function runtimeMetadata(recording = false) {
  if (recording) {
    currentRecipe();
    selectedNode();
  } else await authenticateNodePackages();
  validateNodeVersion(process.version);
  if (process.execArgv.length || process.env.NODE_OPTIONS || process.env.NODE_PATH) {
    fail('invalid pinned Node startup');
  }
  process.env.PLAYWRIGHT_BROWSERS_PATH = CACHE;
  const installed = JSON.parse(await fsp.readFile(path.join(PLAYWRIGHT, 'package.json'), 'utf8'));
  if (installed.version !== PLAYWRIGHT_VERSION) fail('pinned Playwright version changed');
  const core = path.join(ROOT, 'tools/browser/node_modules/playwright-core');
  if (JSON.parse(await fsp.readFile(path.join(core, 'package.json'), 'utf8')).version !== PLAYWRIGHT_VERSION) {
    fail('pinned Playwright core version changed');
  }
  const descriptor = JSON.parse(await fsp.readFile(path.join(core, 'browsers.json'), 'utf8'));
  const api = await import(pathToFileURL(path.join(PLAYWRIGHT, 'index.mjs')).href);
  const engines = {};
  for (const [name, [revision, version]] of Object.entries(PINNED)) {
    const matches = descriptor.browsers.filter(item => item.name === name);
    if (matches.length !== 1 || matches[0].revision !== revision || matches[0].browserVersion !== version) {
      fail(`pinned engine descriptor changed: ${name}`);
    }
    const executable = await fsp.realpath(api[name].executablePath());
    if (!executable.startsWith(fs.realpathSync(CACHE) + path.sep)) fail('engine escapes project browser cache');
    engines[name] = {revision, version, executable};
  }
  return {playwright: PLAYWRIGHT_VERSION, engines,
    node: {version: process.version, shared_objects: process.report.getReport().sharedObjects.filter(name => path.isAbsolute(name)).sort()}};
}

/** Reauthenticate the chosen complete engine before stock launchServer. */
async function authenticateRuntimePins(config) {
  const closure = await authenticateNodePackages();
  const expected = closure.engines[config.engine];
  if (!expected || canonical(await treeFacts(config.browserRoot)) !== canonical(expected.files)) {
    fail('pinned engine closure changed; run tools/provision_native.py --browser explicitly');
  }
  const metadata = await runtimeMetadata();
  if (metadata.engines[config.engine].executable !== config.executable) fail('installed engine path changed');
}

/** Validate CLI product/mode selection; path choice alone never authenticates bytes. */
function options(argv) {
  const result = {engine: 'chromium', operation: 'scan', ready: false, describe: false, selftest: false,
    participants: 0, observerPython: process.env.BARRY_PYTHON};
  const valued = new Map([['--product', 'product'], ['--execution', 'execution'], ['--engine', 'engine'],
    ['--browser-executable', 'executable'], ['--participants', 'participants'], ['--observer-python', 'observerPython']]);
  const seen = new Set();
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (seen.has(arg)) fail(`duplicate option: ${arg}`);
    seen.add(arg);
    if (valued.has(arg)) {
      const value = argv[++i];
      if (!value || value.startsWith('--')) fail(`missing value: ${arg}`);
      result[valued.get(arg)] = value;
    } else if (arg === '--ready') result.ready = true;
    else if (arg === '--describe-runtime') result.describe = true;
    else if (arg === '--localize') result.operation = 'find_regions';
    else if (arg === '--decode-regions') result.operation = 'decode_regions';
    else if (arg === '--diagnostic-worker-crash') result.crashWorker = true;
    else if (arg === '--self-test' || arg === '--self-test-localization' || arg === '--self-test-small') {
      if (result.selftest) fail('select one browser selftest');
      result.selftest = arg === '--self-test-small' ? 'small' : 'full';
      if (arg === '--self-test-localization') result.operation = 'find_regions';
    } else if (arg === '--help') {
      console.log('Usage: node tools/browser_process_consumer.mjs --product ABSOLUTE_WASM_PACKAGE --execution serial|threads [--participants N (0 Auto)] [--engine chromium|firefox|webkit] [--browser-executable PINNED_EXECUTABLE] [--observer-python ABSOLUTE_PYTHON (required on macOS; or BARRY_PYTHON)] [--ready] [--localize|--decode-regions|--self-test|--self-test-localization|--self-test-small|--describe-runtime|--diagnostic-worker-crash]');
      process.exit(0);
    } else fail(`unknown option: ${arg}`);
  }
  if (seen.has('--localize') && seen.has('--decode-regions')) fail('consumer operation mismatch');
  result.participants = numberField(String(result.participants));
  if (result.execution === 'serial' && result.participants > 1) fail('serial execution capacity is one participant');
  if (!PINNED[result.engine] || !['serial', 'threads'].includes(result.execution)) fail('invalid browser engine or execution mode');
  if (!result.product || !path.isAbsolute(result.product)) fail('product must be an absolute packaged Wasm directory');
  result.product = fs.realpathSync(result.product);
  const closure = hostReceipt();
  const entry = closure.engines[result.engine];
  if (!entry || entry.revision !== PINNED[result.engine][0] || entry.version !== PINNED[result.engine][1] ||
      typeof entry.directory !== 'string' || entry.directory.includes('/') || entry.directory.startsWith('.') ||
      typeof entry.executable !== 'string' || path.isAbsolute(entry.executable) ||
      entry.executable.split('/').some(part => !part || part === '.' || part === '..')) fail('invalid host engine recipe');
  result.browserRoot = fs.realpathSync(path.join(CACHE, entry.directory));
  if (!result.browserRoot.startsWith(fs.realpathSync(CACHE) + path.sep)) fail('browser root escapes project cache');
  const executable = fs.realpathSync(path.join(result.browserRoot, entry.executable));
  if (!executable.startsWith(result.browserRoot + path.sep)) fail('browser executable escapes pinned product');
  if (result.executable && (!path.isAbsolute(result.executable) || fs.realpathSync(result.executable) !== executable)) fail('browser executable is not the pinned engine product');
  result.executable = executable;
  validateNodeVersion(process.version);
  if (process.execArgv.length || process.env.NODE_OPTIONS || process.env.NODE_PATH) fail('Node startup overrides are not permitted');
  const installed = JSON.parse(fs.readFileSync(path.join(PLAYWRIGHT, 'package.json'), 'utf8'));
  if (installed.version !== PLAYWRIGHT_VERSION) fail('pinned Playwright version changed');
  for (const name of ['package.json', 'index.mjs', 'worker-client.mjs', 'worker-entry.mjs', 'databar-result.mjs',
    'frame-input.mjs', 'barry-error.mjs', 'dotcode-result.mjs', 'symbology-selection.mjs', 'thread-pool.mjs', 'rayon-helper.mjs',
    `${result.execution}/barry_wasm.js`, `${result.execution}/barry_wasm_bg.wasm`]) {
    if (!fs.lstatSync(path.join(result.product, name)).isFile()) fail(`missing regular public browser product: ${name}`);
  }
  const {barry: manifest} = JSON.parse(fs.readFileSync(path.join(result.product, 'package.json'), 'utf8'));
  if (manifest?.optionsContractVersion !== OPTIONS_CONTRACT_VERSION ||
      manifest.workerProtocolVersion !== WORKER_PROTOCOL_VERSION ||
      manifest.supportedSymbologies !== ALL_SYMBOLOGIES) {
    fail(`incompatible Barry browser package manifest; raw protocol${RAW_PROTOCOL_VERSION} requires worker${WORKER_PROTOCOL_VERSION}/options${OPTIONS_CONTRACT_VERSION}`);
  }
  return result;
}

/** Raw protocol filenames must be explicit absolute paths without control bytes. */
function protocolPath(value) {
  if (!path.isAbsolute(value) || /[\x00-\x1f\x7f]/u.test(value)) fail('path must be absolute without protocol/control characters');
  return value;
}
/** Reject rounding, signs, leading zeros and unsafe integer wire representations. */
function numberField(value) {
  if (!value || /[^0-9]/u.test(value) || value.length > 1 && value[0] === '0') fail('invalid integer protocol field');
  const number = Number(value);
  if (!Number.isSafeInteger(number)) fail('invalid integer protocol field');
  return number;
}

function itfBound(value) {
  return value === '-1' ? -1 : numberField(value);
}

function validateRequestOptions(options, operation) {
  if (!fields(options, 'budget_ms,databar_read_linked_component,databar_subtypes,ean_upc_subtypes,enabled_mask,itf_max_length,itf_min_length,itf_subtypes,max_regions,options_contract,pdf417_subtypes,protocol_version,qr_subtypes,supplement_policy') ||
      options.protocol_version !== RAW_PROTOCOL_VERSION || options.options_contract !== OPTIONS_CONTRACT_VERSION) {
    fail('invalid raw options echo');
  }
  const {budget_ms, enabled_mask, ean_upc_subtypes, supplement_policy, itf_subtypes,
    itf_min_length, itf_max_length, qr_subtypes, pdf417_subtypes, databar_subtypes,
    databar_read_linked_component, max_regions} = options;
  if (!integer(budget_ms, 0, Number.MAX_SAFE_INTEGER) ||
      !integer(max_regions, operation === 'decode_regions' ? 0 : 1, 128)) {
    fail(operation === 'find_regions' ? 'invalid localization options' : 'invalid decoding options');
  }
  if (!integer(enabled_mask, 0, ALL_SYMBOLOGIES) || (enabled_mask & ~ALL_SYMBOLOGIES) ||
      !integer(ean_upc_subtypes, 0, 15) || !integer(supplement_policy, 0, 4) ||
      !integer(qr_subtypes, 0, 7) || !integer(pdf417_subtypes, 0, 3) || !integer(databar_subtypes, 0, 127)) fail('invalid symbology selection');
  if (!integer(databar_read_linked_component, 0, 1)) fail('invalid DataBar linked-component selection');
  if (!integer(itf_subtypes, 0, 7) || !integer(itf_min_length, 0, MAX_ITF_BOUND) ||
      !integer(itf_max_length, -1, MAX_ITF_BOUND) ||
      itf_max_length !== -1 && itf_min_length > itf_max_length) fail('invalid ITF selection');
}
/**
 * Parse one raw protocol11 request and copy only the readable image span.
 * @param {string} line The fifteen numeric tab fields followed by the absolute
 * pixel path. Supplied decoding adds an absolute JSON-quads path.
 * @param {string} operation scan, find_regions or decode_regions.
 * @returns {Promise<object>} Private base64 pixels/hash and numeric API arguments;
 * no input filename, expected text, sidecar or reference is sent to the browser.
 * @throws Invalid dimensions/stride, unsafe budget, unsupported mask or bad paths.
 */
async function request(line, operation) {
  const fields = line.split('\t');
  if (fields.length !== (operation === 'decode_regions' ? 17 : 16)) fail('invalid raw protocol11 field count');
  const [width, height, stride, budgetMs, enabledMask, eanUpcSubtypes, supplementPolicy, itfSubtypes] =
    fields.slice(0, 8).map(numberField);
  const itfMinLength = itfBound(fields[8]), itfMaxLength = itfBound(fields[9]);
  const [qrSubtypes, pdf417Subtypes, databarSubtypes, readLinked, maxRegions] = fields.slice(10, 15).map(numberField);
  if (!integer(width, 1, 65535) || !integer(height, 1, 65535) || width * height > 100000000) fail('invalid image dimensions');
  if (!integer(stride, width, 0xffffffff)) fail('invalid stride');
  const required = (height - 1) * stride + width;
  if (!Number.isSafeInteger(required) || required > 0xffffffff) fail('image buffer too small');
  const requestOptions = {protocol_version: RAW_PROTOCOL_VERSION, options_contract: OPTIONS_CONTRACT_VERSION,
    budget_ms: budgetMs, enabled_mask: enabledMask, ean_upc_subtypes: eanUpcSubtypes,
    supplement_policy: supplementPolicy, itf_subtypes: itfSubtypes, itf_min_length: itfMinLength,
    itf_max_length: itfMaxLength, qr_subtypes: qrSubtypes, pdf417_subtypes: pdf417Subtypes,
    databar_subtypes: databarSubtypes, databar_read_linked_component: readLinked, max_regions: maxRegions};
  validateRequestOptions(requestOptions, operation);
  const symbologies = {
    enabled: SYMBOLOGIES.filter(name => enabledMask & symbologyBit(name)),
    eanUpc: {subtypes: RETAIL_SUBTYPES.filter((_, index) => eanUpcSubtypes & (1 << index)),
      supplement: SUPPLEMENT_POLICIES[supplementPolicy]},
    itf: {subtypes: ITF_SUBTYPES.filter((_, index) => itfSubtypes & (1 << index)),
      ...(itfMinLength === 0 ? {} : {minLength: itfMinLength}),
      ...(itfMaxLength === -1 ? {} : {maxLength: itfMaxLength})},
    qr: {subtypes: familySubtypeNames('qr', qrSubtypes)},
    pdf417: {subtypes: familySubtypeNames('pdf417', pdf417Subtypes)},
    dataBar: {subtypes: familySubtypeNames('dataBar', databarSubtypes), readLinkedComponent: readLinked === 1},
  };
  const pixels = await fsp.readFile(protocolPath(fields[15]));
  if (pixels.byteLength < required) fail('image buffer too small');
  let regions;
  if (operation === 'decode_regions') {
    const quads = JSON.parse(await fsp.readFile(protocolPath(fields[16]), 'utf8'));
    if (!Array.isArray(quads) || quads.length !== maxRegions || quads.some(quad => !Array.isArray(quad) || quad.length !== 8 || !quad.every(finite))) fail('invalid decoding region');
    // Only actual corners enter the browser. Public API canonicalizes and validates.
    regions = quads.map(corners => ({corners}));
  }
  // No filename, expected text, sidecar or reference data is transmitted.
  const bytes = pixels.subarray(0, required);
  return {operation, width, height, stride, budgetMs, requestOptions, symbologies, maxRegions, regions,
    pixels: bytes.toString('base64'), pixelSha256: HASH(bytes)};
}

/** Validate and own output geometry before translating camelCase to protocol DTOs. */
function region(value) {
  if (!value || !['left', 'top', 'right', 'bottom'].every(key => integer(value[key], 0, 65535)) ||
      value.right < value.left || value.bottom < value.top || !Array.isArray(value.corners) || value.corners.length !== 8 || !value.corners.every(finite)) fail('invalid output geometry');
  return {left: value.left, top: value.top, right: value.right, bottom: value.bottom, corners: [...value.corners]};
}
/** Preserve the native PDF contract, including ordered controls and raw Macro fields. */
function pdfInfo(value, pdf417SubtypeMask) {
  const p = validatePdf417Info(value, pdf417SubtypeMask, true);
  if (p === null) return null;
  const m = p.macroInfo;
  return {payload_bytes: [...p.payloadBytes], has_text: p.hasText, variant: p.variant,
    rows: p.rows, columns: p.columns, error_correction_level: p.errorCorrectionLevel,
    error_correction_codewords: p.errorCorrectionCodewords, corrected_codewords: p.correctedCodewords,
    eci: p.eci, eci_controls: p.eciControls.map(({offset, control, assignment}) => [offset, control, assignment]),
    reader_initialization: p.readerInitialization,
    macro_info: m == null ? null : {segment_index: m.segmentIndex, file_id: m.fileId,
      last_segment: m.lastSegment, optional_fields: [...m.optionalFields]}};
}
/** Validate exact Aztec bytes, independent mode/payload corrections and append sentinels. */
function aztecInfo(value) {
  const a = value.aztecInfo;
  if (value.symbology !== 'AZTEC') {
    if (a !== null) fail('missing null or inappropriate Aztec metadata');
    return null;
  }
  if (!a || typeof a !== 'object' ||
      !['hasText', 'compact', 'gs1', 'readerInitialization'].every(key => typeof a[key] === 'boolean') ||
      !integer(a.layers, 1, a.compact ? 4 : 32) ||
      !Array.isArray(a.payloadBytes) || !Array.isArray(a.sequenceIdBytes) ||
      a.payloadBytes.length + a.sequenceIdBytes.length > 8192 ||
      a.payloadBytes.includes(undefined) || a.sequenceIdBytes.includes(undefined) ||
      !a.payloadBytes.every(byte => integer(byte, 0, 255)) ||
      !a.sequenceIdBytes.every(byte => integer(byte, 0, 255)) ||
      !integer(a.modeCorrectedCodewords, 0, a.compact ? 5 : 6) ||
      (!a.hasText && value.text !== '')) fail('invalid Aztec metadata');
  const width = a.layers <= 2 ? 6 : a.layers <= 8 ? 8 : a.layers <= 22 ? 10 : 12;
  const capacity = Math.floor(((a.compact ? 88 : 112) + 16 * a.layers) * a.layers / width);
  // Reader initialization uses the high mode-count bit only if the raw count
  // would exceed the symbol's capacity, and only for the legal layer subset.
  if (!integer(a.dataCodewords, 1, Math.min(a.compact ? 64 : 2048, capacity - 3)) ||
      !integer(a.correctedCodewords, 0, capacity - a.dataCodewords) ||
      a.readerInitialization && (a.layers > (a.compact ? 1 : 22) ||
        a.dataCodewords + (a.compact ? 32 : 1024) <= capacity)) fail('invalid Aztec layout');
  if (a.sequenceCount === 0
    ? a.sequenceIndex !== -1 || a.sequenceIdBytes.length !== 0
    : !integer(a.sequenceCount, 2, 26) || !integer(a.sequenceIndex, 0, a.sequenceCount - 1)) {
    fail('invalid Aztec structured append');
  }
  if (!Array.isArray(a.eciControls) || a.eciControls.length > 1664) fail('invalid Aztec ECI count');
  let offset = 0;
  const controls = Array.from(a.eciControls, control => {
    if (!control || !integer(control.offset, offset, a.payloadBytes.length) ||
        !integer(control.assignment, 0, 999999)) fail('invalid Aztec ECI control');
    offset = control.offset;
    return [control.offset, control.assignment];
  });
  if (a.hasText) {
    const bytes = Uint8Array.from(a.payloadBytes);
    const utf8 = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
    let start = 0, codec = null, text = '';
    for (const [end, assignment] of [...controls, [bytes.length, null]]) {
      const part = bytes.subarray(start, end);
      if (codec === 3 || codec === null && !part.some(byte => byte > 127)) {
        // TextDecoder's alias for ISO-8859-1 is Windows-1252, not Latin-1.
        text += String.fromCharCode(...part);
      } else if (codec === 26) {
        try { text += utf8.decode(part); } catch { fail('invalid Aztec UTF-8 text'); }
      } else fail('invalid Aztec text charset');
      start = end;
      codec = assignment;
    }
    if (text !== value.text || Buffer.byteLength(text) > 8192) fail('invalid Aztec text projection');
  }
  return {payload_bytes: [...a.payloadBytes], has_text: a.hasText, compact: a.compact,
    layers: a.layers, data_codewords: a.dataCodewords, corrected_codewords: a.correctedCodewords,
    mode_corrected_codewords: a.modeCorrectedCodewords, eci_controls: controls, gs1: a.gs1,
    reader_initialization: a.readerInitialization, sequence_index: a.sequenceIndex,
    sequence_count: a.sequenceCount, sequence_id_bytes: [...a.sequenceIdBytes]};
}
/** Validate exactly one MaxiCode record, including the authoritative bytes/text projection. */
function maxicodeInfo(value) {
  const m = value.maxicodeInfo;
  if (value.symbology !== 'MAXICODE') {
    if (m !== null) fail('missing null or inappropriate MaxiCode metadata');
    return null;
  }
  if (!fields(m, 'countryCode,eciControls,hasText,mode,payloadBytes,postalCode,primaryCorrectedCodewords,secondaryCorrectedCodewords,sequenceCount,sequenceIndex,serviceClass') ||
      !integer(m.mode, 2, 6) || typeof m.hasText !== 'boolean' ||
      !Array.isArray(m.payloadBytes) || m.payloadBytes.length > 144 || m.payloadBytes.includes(undefined) ||
      !m.payloadBytes.every(byte => integer(byte, 0, 255)) ||
      !integer(m.primaryCorrectedCodewords, 0, 10) ||
      !integer(m.secondaryCorrectedCodewords, 0, m.mode === 5 ? 56 : 40)) fail('invalid MaxiCode metadata');
  if (m.mode <= 3) {
    const digits = (part, min, max) =>
      typeof part === 'string' && integer(part.length, min, max) && !/[^0-9]/u.test(part);
    if (!digits(m.countryCode, 3, 3) || !digits(m.serviceClass, 3, 3) ||
        (m.mode === 2 ? !digits(m.postalCode, 1, 9)
          : typeof m.postalCode !== 'string' || m.postalCode.length !== 6 || /[^ A-Z\x22-\x3a]/u.test(m.postalCode))) {
      fail('invalid MaxiCode carrier fields');
    }
  } else if (m.postalCode !== null || m.countryCode !== null || m.serviceClass !== null) {
    fail('unexpected MaxiCode carrier fields');
  }
  if (m.sequenceCount === 0 ? m.sequenceIndex !== -1
    : !integer(m.sequenceCount, 2, 8) || !integer(m.sequenceIndex, 0, m.sequenceCount - 1)) {
    fail('invalid MaxiCode structured append');
  }
  if (!Array.isArray(m.eciControls) || m.eciControls.length > 144) fail('invalid MaxiCode ECI count');
  let offset = 0;
  const controls = Array.from(m.eciControls, control => {
    if (!fields(control, 'assignment,offset') || !integer(control.offset, offset, m.payloadBytes.length) ||
        !integer(control.assignment, 0, 999999)) fail('invalid MaxiCode ECI control');
    offset = control.offset;
    return [control.offset, control.assignment];
  });
  const bytes = Uint8Array.from(m.payloadBytes);
  const utf8 = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  let start = 0, codec = 3, projected = '';
  for (const [end, assignment] of [...controls, [bytes.length, null]]) {
    const part = bytes.subarray(start, end);
    if (codec === 3) {
      // TextDecoder's ISO-8859-1 alias maps C1 bytes to Windows-1252 instead.
      projected += String.fromCharCode(...part);
    } else if (codec === 26) {
      try { projected += utf8.decode(part); } catch { projected = null; break; }
    } else {
      projected = null;
      break;
    }
    start = end;
    codec = assignment;
  }
  if (m.hasText !== (projected !== null) || value.text !== (projected ?? '')) {
    fail('invalid MaxiCode text projection');
  }
  return {payload_bytes: [...m.payloadBytes], has_text: m.hasText, mode: m.mode,
    postal_code: m.postalCode, country_code: m.countryCode, service_class: m.serviceClass,
    primary_corrected_codewords: m.primaryCorrectedCodewords, secondary_corrected_codewords: m.secondaryCorrectedCodewords,
    eci_controls: controls, sequence_index: m.sequenceIndex, sequence_count: m.sequenceCount};
}
/** Preserve payload multiplicity/bytes and matrix sentinels; never filter results. */
function barcode(value, selection) {
  if (typeof value.text !== 'string' || typeof value.symbology !== 'string' || !integer(value.votes, 1, 21) ||
      !integer(value.scanlines, 0, 21) || !finite(value.fitError) || value.fitError < 0) fail('invalid barcode output');
  if (!(selection.enabled_mask & symbologyBit(value.symbology))) fail('barcode is outside the original selection');
  const databar = validateDataBarInfo(value, selection.databar_subtypes, selection.databar_read_linked_component);
  const dotcode = validateDotCodeInfo(value, true);
  const hanXin = validateHanXinInfo(value, true);
  const qr = validateQrInfo(value, selection.qr_subtypes);
  const pdf = pdfInfo(value, selection.pdf417_subtypes);
  const dm = value.dataMatrixInfo;
  const aztec = aztecInfo(value);
  const maxi = maxicodeInfo(value);
  const retail = value.eanUpcInfo;
  if (!Object.hasOwn(value, 'itfInfo')) fail('missing ITF result arm');
  const itf = value.itfInfo;
  if (value.symbology === 'ITF') {
    const subtype = itf?.subtype;
    const length = value.text.length;
    const digitText = length > 0 && !/[^0-9]/u.test(value.text);
    let checksum = 0;
    if (digitText && length === 14) {
      for (let i = 0; i < length; i++) checksum += (value.text.charCodeAt(i) - 48) * (i % 2 === 0 ? 3 : 1);
    }
    const gtin14 = length === 14 && checksum % 10 === 0;
    const validPayload = digitText && (subtype === 'STANDARD' ? length <= 128 && length % 2 === 0 && !gtin14
      : subtype === 'IATA_2_OF_5' ? length <= 81 : subtype === 'ITF_14' && gtin14);
    const bit = ITF_SUBTYPES.indexOf(subtype);
    if (!fields(itf, 'subtype') || !validPayload || qr || dm || pdf || aztec || maxi || databar || dotcode || retail ||
        bit < 0 || !(selection.itf_subtypes & (1 << bit)) || length < selection.itf_min_length ||
        selection.itf_max_length !== -1 && length > selection.itf_max_length) fail('invalid ITF metadata or request bounds');
  } else if (itf !== null) fail('missing ITF result arm or inappropriate ITF metadata');
  if (value.symbology === 'EAN_UPC') {
    const width = RETAIL_WIDTHS.get(retail?.subtype);
    const suffix = retail?.supplement;
    const length = suffix?.length ?? 0;
    const policy = selection.supplement_policy;
    if (!object(retail) || !fields(retail, 'subtype,supplement') || width === undefined ||
        suffix !== null && (typeof suffix !== 'string' || ![2, 5].includes(length) || /[^0-9]/u.test(suffix)) ||
        /[^0-9]/u.test(value.text) || value.text.length !== width + length ||
        suffix !== null && !value.text.endsWith(suffix) ||
        retail.subtype === 'EAN_13' && value.text.startsWith('0') ||
        retail.subtype === 'UPC_E' && !/^[01]/u.test(value.text) ||
        !(selection.ean_upc_subtypes & (1 << RETAIL_SUBTYPES.indexOf(retail.subtype))) ||
        policy === 0 && length || policy === 2 && length !== 2 ||
        policy === 3 && length !== 5 || policy === 4 && !length ||
        qr || dm || pdf || aztec || maxi || databar || dotcode) fail('invalid retail metadata or counted digits');
  } else if (retail !== null) fail('missing retail result arm or inappropriate retail metadata');
  if ((value.symbology === 'DATA_MATRIX') !== (dm != null)) fail('missing or inappropriate matrix metadata');
  const matrix = qr || dm || pdf || aztec || maxi || dotcode || hanXin;
  if (matrix && (value.votes !== 1 || value.scanlines !== 0)) fail('invalid matrix/stacked evidence');
  if (!matrix && (value.votes < 2 || value.votes > value.scanlines)) fail('invalid linear evidence');
  if (dm) {
    const squares = [10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40, 44, 48, 52, 64, 72, 80, 88, 96, 104, 120, 132, 144];
    const rectangles = ['8,18', '8,32', '12,26', '12,36', '16,36', '16,48'];
    if (!Array.isArray(dm.payloadBytes) || dm.payloadBytes.length > 4096 || !dm.payloadBytes.every(byte => integer(byte, 0, 255)) ||
        !['hasText', 'gs1', 'readerProgramming'].every(key => typeof dm[key] === 'boolean') ||
        (!dm.hasText && value.text !== '') ||
        !(dm.rows === dm.columns && squares.includes(dm.rows)) && !rectangles.includes(`${dm.rows},${dm.columns}`) ||
        !integer(dm.eci, -1, 999999) || !integer(dm.correctedCodewords, 0, 2178) ||
        ![0, 5, 6].includes(dm.macroKind) || !integer(dm.sequenceIndex, -1, 15) ||
        !integer(dm.sequenceCount, 0, 16) || !integer(dm.sequenceFileId, -1, 64516) ||
        !integer(dm.fnc1Position, 0, 2) || !integer(dm.applicationIndicator, -1, 255) ||
        dm.gs1 !== (dm.fnc1Position === 1) ||
        (dm.sequenceCount === 0 ? dm.sequenceIndex !== -1 || dm.sequenceFileId !== -1
          : dm.sequenceIndex < 0 || dm.sequenceIndex >= dm.sequenceCount || dm.sequenceFileId < 1) ||
        (dm.fnc1Position === 2 ? !(integer(dm.applicationIndicator, 66, 91) || integer(dm.applicationIndicator, 98, 123) ||
          integer(dm.applicationIndicator, 130, 229)) : dm.applicationIndicator !== -1)) fail('invalid Data Matrix metadata');
  }
  return {...region(value), text: value.text, symbology: value.symbology, votes: value.votes,
    scanlines: value.scanlines, fit_error: value.fitError,
    qr_info: qr === null ? null : {subtype: qr.subtype, version: qr.version, error_correction: qr.errorCorrection, mask: qr.mask,
      corrected_codewords: qr.correctedCodewords, fnc1: qr.fnc1, application_indicator: qr.applicationIndicator,
      sequence_index: qr.sequenceIndex, sequence_count: qr.sequenceCount, sequence_parity: qr.sequenceParity},
    data_matrix_info: dm == null ? null : {payload_bytes: [...dm.payloadBytes], has_text: dm.hasText, rows: dm.rows,
      columns: dm.columns, eci: dm.eci, gs1: dm.gs1, corrected_codewords: dm.correctedCodewords,
      macro: dm.macroKind, sequence_index: dm.sequenceIndex, sequence_count: dm.sequenceCount,
      sequence_file_id: dm.sequenceFileId, reader_programming: dm.readerProgramming,
      fnc1_position: dm.fnc1Position, application_indicator: dm.applicationIndicator},
    pdf417_info: pdf, aztec_info: aztec, maxicode_info: maxi,
    data_bar_info: databar === null ? null : {layout: databar.layout, data_rows: databar.dataRows,
      linkage: databar.linkage, primary_length: databar.primaryLength, secondary_offset: databar.secondaryOffset,
      extra_packets: databar.extraPackets.map(({identifier, bytes}) => ({identifier, bytes: [...bytes]}))},
    dotcode_info: dotcode === null ? null : {payload_bytes: [...dotcode.payloadBytes], has_text: dotcode.hasText,
      rows: dotcode.rows, columns: dotcode.columns, mask: dotcode.mask, corrected_codewords: dotcode.correctedCodewords,
      gs1: dotcode.gs1, reader_programming: dotcode.readerProgramming, macro_format: dotcode.macroFormat,
      eci_controls: dotcode.eciControls.map(({offset, assignment}) => [offset, assignment]),
      sequence_index: dotcode.sequenceIndex, sequence_count: dotcode.sequenceCount},
    han_xin_info: hanXin === null ? null : {payload_bytes: [...hanXin.payloadBytes], has_text: hanXin.hasText,
      version: hanXin.version, level: hanXin.level, mask: hanXin.mask, corrected_codewords: hanXin.correctedCodewords,
      gs1: hanXin.gs1, eci_controls: hanXin.eciControls.map(({offset, assignment}) => [offset, assignment])},
    ean_upc_info: retail === null ? null : {subtype: retail.subtype, supplement: retail.supplement},
    itf_info: itf === null ? null : {subtype: itf.subtype}};
}
/** Validate actual observed allocation/participation rather than assuming pool use. */
function executionInfo(value) {
  if (!value || !['availableCpus', 'participantLimit', 'poolHelpers', 'participantsUsed', 'peakParticipants']
    .every(key => integer(value[key], 0, 0xffffffff)) || value.availableCpus < 1 ||
    value.participantLimit < 1 || value.participantLimit > value.availableCpus ||
    value.poolHelpers >= value.availableCpus || value.participantLimit > value.poolHelpers + 1 ||
    value.participantsUsed > value.participantLimit ||
    value.peakParticipants > value.participantsUsed ||
    (value.participantsUsed === 0) !== (value.peakParticipants === 0)) fail('invalid execution facts');
  return {available_cpus: value.availableCpus, participant_limit: value.participantLimit,
    pool_helpers: value.poolHelpers, participants_used: value.participantsUsed, peak_participants: value.peakParticipants};
}
/**
 * Validate a genuine direct-browser result and expose the existing neutral wire DTO.
 * @param {object} record Independent result, same-realm wrapper timing and transport hash.
 * @param {string} operation scan/find_regions/decode_regions.
 * @returns {object} Snake-case records with distinct API/outer/transport clocks.
 * @throws Malformed geometry, metadata, payload, stop code or clock facts.
 */
function dto(record, operation) {
  const value = record.result;
  const selection = record.requestOptions;
  validateRequestOptions(selection, operation);
  if (!value || typeof value.complete !== 'boolean' || !integer(value.stopReason, 0, 3) ||
      value.complete !== (value.stopReason === 0) || !finite(value.elapsedMs) || value.elapsedMs < 0 ||
      !finite(record.outerElapsedMs) || record.outerElapsedMs < 0) fail('invalid public browser result or clocks');
  const result = {complete: value.complete, stop_reason: STOP[value.stopReason], elapsed_ms: value.elapsedMs,
    outer_elapsed_ms: record.outerElapsedMs, execution: executionInfo(value.execution)};
  if (operation === 'find_regions') {
    if ('barcodes' in value || !Array.isArray(value.regions)) fail('invalid localization regions');
    result.regions = Array.from(value.regions, candidate => {
      if (!isGeometryOnly(candidate)) fail('invalid localization region evidence');
      return region(candidate);
    });
  } else {
    if (!Array.isArray(value.barcodes) || !finite(value.localizationMs) || value.localizationMs < 0) fail('missing decoding results');
    result.barcodes = Array.from(value.barcodes, candidate => barcode(candidate, selection));
    result.localization_ms = value.localizationMs;
  }
  result.browser_transport = record.transport;
  result.browser_pixel_sha256 = record.pixelSha256;
  result.request_options = {...selection};
  return result;
}

/** Frame on LF exactly; CR remains part of an invalid field instead of ending a row. */
async function* requestLines(input) {
  input.setEncoding('utf8');
  let pending = '';
  for await (const chunk of input) {
    const rows = chunk.split('\n');
    if (rows.length === 1) {
      pending += rows[0];
      continue;
    }
    yield pending + rows[0];
    for (let index = 1; index < rows.length - 1; index++) yield rows[index];
    pending = rows[rows.length - 1];
  }
  if (pending) yield pending;
}

/**
 * Snapshot PID, parent and birth identity within an absolute lifecycle deadline.
 * @param {number} deadline performance.now()-domain milliseconds, never a fresh budget.
 * @returns {Promise<Array<{pid:number,parent:number,started:string}>>} Process birth observations.
 */
function processTable(deadline, observerPython = process.env.BARRY_PYTHON) {
  const remaining = Math.ceil(deadline - performance.now());
  if (!finite(deadline) || remaining <= 0) return Promise.reject(new Error('process ownership deadline expired'));
  const darwin = process.platform === 'darwin';
  if (darwin && (typeof observerPython !== 'string' || !path.isAbsolute(observerPython))) {
    return Promise.reject(new Error('macOS process ownership requires an absolute selected Python via --observer-python or BARRY_PYTHON'));
  }
  const executable = darwin ? observerPython : '/bin/ps';
  const args = darwin ? [fileURLToPath(new URL('./macos_process_table.py', import.meta.url))]
    : ['-axo', 'pid=,ppid=,lstart='];
  return new Promise((resolve, reject) => {
    childProcess.execFile(executable, args,
      {encoding: 'utf8', timeout: remaining, killSignal: 'SIGKILL'}, (error, output) => {
        if (error) { reject(error); return; }
        try {
          const rows = darwin ? JSON.parse(output) : output.trim().split('\n').map(row => {
            const [, pid, parent, started] = row.match(/^\s*(\d+)\s+(\d+)\s+(.+)$/u) || [];
            return {pid: Number(pid), parent: Number(parent), started: started?.trim()};
          }).filter(row => row.pid > 0 && row.started);
          if (!Array.isArray(rows) || rows.some(row => !Number.isSafeInteger(row.pid) || row.pid <= 0 ||
            !Number.isSafeInteger(row.parent) || row.parent < 0 || typeof row.started !== 'string' || !row.started.trim())) {
            throw new Error('invalid public process birth snapshot');
          }
          if (performance.now() >= deadline) throw new Error('process ownership deadline expired');
          resolve(rows);
        } catch (failure) { reject(failure); }
      });
  });
}
/**
 * Enumerate only a still-matching root's descendants.
 * @param {number} root Launched browser PID.
 * @param {Array} rows Current processTable snapshot.
 * @param {string} started Recorded root birth identity; reused PIDs grant no ownership.
 * @returns {number[]} Birth-verified subtree PIDs, empty for a foreign/reused root.
 */
function descendants(root, rows, started) {
  // A reused root PID cannot authorize an unrelated subtree.
  const owned = new Set(rows.some(row => row.pid === root && row.started === started) ? [root] : []);
  for (let changed = true; changed;) {
    changed = false;
    for (const row of rows) if (owned.has(row.parent) && !owned.has(row.pid)) { owned.add(row.pid); changed = true; }
  }
  return [...owned];
}
/**
 * Normalize only Playwright's random temporary profile suffixes for evidence.
 * @param {string[]} args Actual observed spawn arguments, not a reconstructed recipe.
 * @returns {string[]} Arguments retaining every non-temporary launch choice.
 */
function normalizeArguments(args) {
  return args.map(arg => arg.replace(/((?:--user-data-dir=)?[^\s]*playwright[_-](?:chromiumdev_profile|firefoxdev_profile|webkitdev_profile|artifacts)[_-])[^/\s]+/gu, '$1<temporary>'));
}

/** Own stock browser launch, loopback serving, network isolation and bounded teardown.
 * Authenticated tools launch before pixels; readiness is emitted only after the
 * actual dedicated scanner stack exists. Birth-checked cleanup never kills an
 * unrelated process group, even after browser children reparent during failure.
 */
async function main(config) {
  let browserServer, browser, context, page, server, ownedProcess, shuttingDown = false, disposed = false;
  let origin, runtime, startupWatchdog, active = false, workerClosed = false;
  const startupDeadline = performance.now() + 55000;
  let observedPids = new Set();
  const ownedIdentities = new Map();
  /** Retain PID births while ancestry is still observable, including reparented children. */
  function rememberOwned(table) {
    if (!ownedProcess?.pid) return [];
    const root = table.find(row => row.pid === ownedProcess.pid);
    if (root && !ownedIdentities.has(root.pid) && ownedProcess.exitCode === null && ownedProcess.signalCode === null) {
      ownedIdentities.set(root.pid, root.started);
    }
    const pids = new Set();
    for (const row of table) if (ownedIdentities.get(row.pid) === row.started) {
      for (const pid of descendants(row.pid, table, row.started)) pids.add(pid);
    }
    for (const row of table) if (pids.has(row.pid)) ownedIdentities.set(row.pid, row.started);
    observedPids = new Set([...observedPids, ...pids]);
    return [...pids];
  }
  /** Kill only recorded still-matching births; PID reuse grants no authority. */
  function killOwned(table) {
    rememberOwned(table);
    for (const row of [...table].reverse()) {
      if (ownedIdentities.get(row.pid) === row.started) {
        try { process.kill(row.pid, 'SIGKILL'); } catch (error) {
          if (error.code !== 'ESRCH') throw error;
        }
      }
    }
  }
  for (const name of Object.keys(process.env)) {
    if (name === 'PWDEBUG' || name.startsWith('PW_') || name.startsWith('PWTEST_') || name.startsWith('PLAYWRIGHT_')) delete process.env[name];
  }
  const launchEnvironment = {...process.env, PLAYWRIGHT_BROWSERS_PATH: CACHE};
  for (const name of ['NODE_OPTIONS', 'NODE_PATH', 'LD_PRELOAD', 'LD_LIBRARY_PATH', 'DYLD_INSERT_LIBRARIES',
    'DYLD_LIBRARY_PATH', 'DYLD_FALLBACK_LIBRARY_PATH', 'PWDEBUG', 'PW_TEST_CONNECT_WS_ENDPOINT',
    'PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD', 'PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH', 'MOZ_HEADLESS']) delete launchEnvironment[name];
  const launchOptions = {executablePath: config.executable, host: '127.0.0.1', headless: true, args: [], env: launchEnvironment,
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false, timeout: 45000};
  // Playwright normally detaches its browser. Keep the complete launched stack in
  // ProcessConsumer/IsolatedWorker's group so even SIGKILL of Node is contained.
  const spawn = childProcess.spawn;
  childProcess.spawn = function(executable, args, opts) {
    const isBrowser = path.resolve(executable) === config.executable;
    const child = spawn.call(this, executable, args, isBrowser ? {...opts, detached: false} : opts);
    if (isBrowser) {
      ownedProcess = child;
    }
    return child;
  };
  const lifecycle = event => {
    const facts = {event, node_pid: process.pid, browser_pid: ownedProcess?.pid,
      owned_pids: [...observedPids].sort((a, b) => a - b), origin, engine: config.engine, execution: config.execution,
      launch_arguments: ownedProcess?.spawnargs.slice(1)};
    process.stderr.write(`${JSON.stringify({browser_lifecycle: facts})}\n`);
    return facts;
  };
  /** Drain healthy owners or contain fatal ones within one unchanged shutdown bound. */
  async function dispose(fatal = false) {
    if (disposed) return;
    disposed = true;
    shuttingDown = true;
    clearTimeout(startupWatchdog);
    // One bounded stack shutdown, leaving the enclosing five-second owner
    // window room for its acknowledgement and process finalization.
    const shutdownDeadline = performance.now() + 3500;
    const remaining = () => Math.max(0, shutdownDeadline - performance.now());
    let closeError;
    if (ownedProcess?.pid) {
      try { rememberOwned(await processTable(shutdownDeadline, config.observerPython)); }
      catch (error) { closeError = error; }
    }
    try {
      if (page && !page.isClosed() && !fatal) {
        await bounded(page.evaluate(async () => { await globalThis.__barryOwner?.close(); }),
          remaining(), 'browser worker drain timed out');
        workerClosed = true;
      }
    } catch (error) { closeError = error; }
    try {
      // On macOS let Chromium own window/profile teardown in Browser.close:
      // Target.disposeBrowserContext can acknowledge before profile destruction.
      if (context && !fatal && (config.engine !== 'chromium' || process.platform !== 'darwin')) {
        await bounded(context.close(), remaining(), 'browser context shutdown timed out');
      }
    } catch (error) { closeError ??= error; }
    try {
      if (browserServer) {
        try {
          await bounded(browserServer.close(), remaining(), 'browser shutdown timed out');
        } catch (error) {
          const status = ownedProcess.signalCode ?? ownedProcess.exitCode;
          throw new Error(`${error.message} (${status === null ? 'browser still running' : `browser exited ${status}`})`);
        }
      }
    } catch (error) { closeError ??= error; }
    if (ownedProcess && ownedProcess.exitCode === null && ownedProcess.signalCode === null) {
      try { killOwned(await processTable(shutdownDeadline, config.observerPython)); }
      catch (error) { closeError ??= error; ownedProcess.kill('SIGKILL'); }
      try { await bounded(once(ownedProcess, 'exit'), Math.min(450, remaining()), 'launched browser did not reap'); }
      catch (error) { closeError ??= error; }
      if (ownedProcess.exitCode === null && ownedProcess.signalCode === null) closeError ??= new Error('launched browser did not reap');
    }
    if (!fatal && ownedProcess && (ownedProcess.exitCode !== 0 || ownedProcess.signalCode !== null)) {
      closeError ??= new Error(`launched browser did not exit normally: ${ownedProcess.signalCode ?? ownedProcess.exitCode}`);
    }
    // Fresh lifecycle-only discovery retains the PID-birth checked sweep.
    let survivors = [];
    try {
      let table = await processTable(shutdownDeadline, config.observerPython);
      killOwned(table);
      survivors = table.filter(row => ownedIdentities.get(row.pid) === row.started);
      const reapDeadline = Math.min(shutdownDeadline, performance.now() + 150);
      while (survivors.length && performance.now() < reapDeadline) {
        await new Promise(resolve => setTimeout(resolve, 10));
        table = await processTable(shutdownDeadline, config.observerPython);
        survivors = table.filter(row => ownedIdentities.get(row.pid) === row.started);
      }
    } catch (error) {
      closeError ??= error;
    }
    if (survivors.length && !fatal) closeError ??= new Error('birth-verified browser descendants survived shutdown');
    if (server) {
      server.closeAllConnections();
      await bounded(new Promise(resolve => server.close(resolve)), remaining(), 'browser HTTP shutdown timed out');
    }
    lifecycle(fatal ? 'failed-disposed' : closeError ? 'close-failed' : 'closed');
    if (closeError && !fatal) throw closeError;
  }
  /** Report failure once, dispose the complete stack, then exit without retry/relaunch. */
  async function fatal(error, code = 1) {
    if (shuttingDown) return;
    shuttingDown = true;
    process.stderr.write(`${error?.stack || error}\n`);
    const watchdog = setTimeout(() => {
      if (ownedProcess?.exitCode === null && ownedProcess.signalCode === null) ownedProcess.kill('SIGKILL');
      process.exit(code);
    }, 1200);
    try { await dispose(true); } finally { clearTimeout(watchdog); process.exit(code); }
  }
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
    process.on(signal, () => { void fatal(new Error(`browser bridge received ${signal}`), signal === 'SIGINT' ? 130 : 143); });
  }
  process.on('uncaughtException', error => { void fatal(error); });
  process.on('unhandledRejection', error => { void fatal(error); });
  startupWatchdog = setTimeout(() => { void fatal(new Error('browser initialization watchdog expired')); },
    Math.max(0, startupDeadline - performance.now()));
  try {
    await authenticateRuntimePins(config);
    const {chromium, firefox, webkit} = await import(pathToFileURL(path.join(PLAYWRIGHT, 'index.mjs')).href);
    const engine = {chromium, firefox, webkit}[config.engine];
    browserServer = await engine.launchServer(launchOptions);
    ownedProcess = browserServer.process();
    ownedProcess.once('exit', (code, signal) => {
      if (!shuttingDown) void fatal(new Error(`launched browser exited: ${code ?? signal}`));
    });
    rememberOwned(await processTable(startupDeadline, config.observerPython));
    browser = await engine.connect(browserServer.wsEndpoint());
    const version = browser.version();
    if (version !== PINNED[config.engine][1]) fail(`pinned browser version changed: ${version}`);
    context = await browser.newContext({serviceWorkers: 'block'});
    page = await context.newPage();
    const hardwareConcurrency = await page.evaluate(() => navigator.hardwareConcurrency);
    if (!Number.isSafeInteger(hardwareConcurrency) || hardwareConcurrency < 1) fail('invalid observed browser hardware concurrency');
    runtime = {profile: 'rust-browser-playwright-stock-v1', engine: config.engine,
      executable: config.executable, version, revision: PINNED[config.engine][0], headless: true,
      launch_options: {headless: true, args: [], ignoreDefaultArgs: false,
        process_group: 'inherited-owner', server_host: '127.0.0.1'},
      launch_arguments: normalizeArguments(ownedProcess.spawnargs.slice(1)),
      node: {executable: fs.realpathSync(process.execPath), version: process.version,
        shared_objects: process.report.getReport().sharedObjects.filter(name => path.isAbsolute(name)).sort()},
      playwright: {version: PLAYWRIGHT_VERSION}, warmup: false, external_network: false};
    runtime.hardware_concurrency = hardwareConcurrency;
    lifecycle('launched');
    if (config.describe) {
      await dispose();
      process.stdout.write(`${JSON.stringify(runtime)}\n`);
      return;
    }
    browser.on('disconnected', () => { if (!shuttingDown) void fatal(new Error('launched browser disconnected')); });
    // Only exact regular files under the selected authenticated package are exposed.
    const contentTypes = {'.mjs': 'text/javascript', '.js': 'text/javascript', '.wasm': 'application/wasm', '.json': 'application/json'};
    server = http.createServer(async (req, res) => {
      try {
        if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405).end(); return; }
        const url = new URL(req.url, origin || 'http://127.0.0.1');
        if (url.pathname === '/') {
          if (config.execution === 'threads') {
            res.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
            res.setHeader('Cross-Origin-Embedder-Policy', 'require-corp');
          }
          res.setHeader('Content-Type', 'text/html');
          res.end('<!doctype html><meta charset="utf-8"><title>Barry raw consumer</title>');
          return;
        }
        const relative = decodeURIComponent(url.pathname).slice(1);
        if (!relative || relative.split('/').some(part => part === '..' || part.startsWith('.')) ||
            relative.split('/')[0] === (config.execution === 'threads' ? 'serial' : 'threads')) { res.writeHead(404).end(); return; }
        const file = path.join(config.product, relative);
        const real = await fsp.realpath(file);
        if (real !== file || !real.startsWith(config.product + path.sep) || !(await fsp.stat(real)).isFile()) { res.writeHead(404).end(); return; }
        if (config.execution === 'threads') {
          res.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
          res.setHeader('Cross-Origin-Embedder-Policy', 'require-corp');
          res.setHeader('Cross-Origin-Resource-Policy', 'same-origin');
        }
        res.setHeader('Cache-Control', 'no-store');
        res.setHeader('Content-Type', contentTypes[path.extname(real)] || 'application/octet-stream');
        res.end(req.method === 'HEAD' ? undefined : await fsp.readFile(real));
      } catch { res.writeHead(404).end(); }
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    origin = `http://127.0.0.1:${server.address().port}`;
    await page.close();
    page = null;
    await context.route('**/*', async route => {
      if (new URL(route.request().url()).origin !== origin) await route.abort('blockedbyclient');
      else await route.continue();
    });
    page = await context.newPage();
    page.on('crash', () => { void fatal(new Error('launched browser page crashed')); });
    page.on('pageerror', error => { void fatal(error); });
    page.on('close', () => { if (!shuttingDown) void fatal(new Error('launched browser page closed')); });
    await page.addInitScript(() => {
      // Observe the genuine shipped worker's outer clock without modifying its
      // source or including IPC. It brackets the real synchronous public API.
      const OriginalWorker = globalThis.Worker;
      globalThis.__barryTimings = [];
      globalThis.__barryWorkers = [];
      globalThis.Worker = class extends OriginalWorker {
        constructor(...args) {
          super(...args);
          globalThis.__barryWorkers.push(this);
          this.addEventListener('message', ({data}) => {
            if (data?.type === 'ready') this.__barryReady = {profile: data.ownerProfile, version: data.protocolVersion};
            const expected = this.__barryExpected;
            if (data?.type === 'result' && expected && data.session === expected.session &&
                data.requestId === expected.requestId && data.operation === expected.operation &&
                data.ownerProfile === expected.profile) {
              if (data.operation !== 'close') globalThis.__barryTimings.push({
                operation: data.operation, requestId: data.requestId, timing: data.timing,
                selection: expected.selection, optionsVersion: expected.optionsVersion, maxRegions: expected.maxRegions});
              else this.__barryCloseAck = !data.error && data.protocolVersion === this.__barryReady?.version;
              this.__barryExpected = null;
            }
          });
        }
        postMessage(message, ...transfer) {
          if (message?.type === 'request') this.__barryExpected = {
            session: message.session, requestId: message.requestId, operation: message.operation, profile: message.ownerProfile,
            selection: message.args.at(-1), optionsVersion: message.optionsContractVersion,
            maxRegions: message.operation === 'decodeRegionsGray' ? message.args[4].length : message.args.at(-1)?.maxRegions};
          return super.postMessage(message, ...transfer);
        }
      };
    });
    await page.goto(origin, {waitUntil: 'load', timeout: 45000});
    const allocation = await page.evaluate(async ({execution, maxParticipants, symbologies, optionsVersion, workerVersion, rawVersion}) => {
      const api = await import('/index.mjs');
      const matches = names => Array.isArray(names) && names.length === symbologies.length &&
        symbologies.every((name, index) => names[index] === name);
      if (api.optionsContractVersion !== optionsVersion || api.workerProtocolVersion !== workerVersion || !matches(api.supportedSymbologies)) {
        throw new Error(`incompatible Barry browser package; raw protocol${rawVersion} requires worker${workerVersion}/options${optionsVersion}`);
      }
      const transport = await import('/worker-client.mjs');
      globalThis.__barryOwner = await transport.createProcessScanner({execution, maxParticipants});
      const ready = globalThis.__barryWorkers[0].__barryReady;
      if (ready?.profile !== 'combined' || ready.version !== workerVersion) throw new Error('incompatible process owner profile');
      if (!matches(globalThis.__barryOwner.supportedSymbologies)) {
        throw new Error('incompatible Barry browser worker capability');
      }
      if ((execution === 'threads') !== globalThis.crossOriginIsolated) throw new Error('browser isolation/mode mismatch');
      globalThis.__barryRawProtocolVersion = rawVersion;
      return globalThis.__barryOwner.execution;
    }, {execution: config.execution, maxParticipants: config.participants, symbologies: SYMBOLOGIES,
      optionsVersion: OPTIONS_CONTRACT_VERSION, workerVersion: WORKER_PROTOCOL_VERSION, rawVersion: RAW_PROTOCOL_VERSION});
    rememberOwned(await processTable(startupDeadline, config.observerPython));
    clearTimeout(startupWatchdog);
    lifecycle('ready');
    if (config.crashWorker) {
      const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
      if (!worker) fail('scanner worker is not observable');
      await page.evaluate(() => {
        globalThis.__barryCrashObserved = new Promise(resolve => {
          globalThis.__barryWorkers[0].addEventListener('message', ({data}) => {
            if (data?.type === 'fatal') resolve();
          });
        });
      });
      await worker.evaluate(() => { setTimeout(() => { throw new Error('intentional Barry bridge worker-crash diagnostic'); }, 0); });
      await bounded(page.evaluate(() => globalThis.__barryCrashObserved),
        4900, 'real worker fatal packet was not observed');
      // Classify the *public* next submission in the page, before Playwright
      // serializes an exception. A watchdog or a generic closed error cannot pass.
      const failure = await bounded(page.evaluate(async () => {
        const {classifyBarryError} = await import('/index.mjs');
        const owner = globalThis.__barryOwner;
        try {
          await owner.scanGray(new Uint8Array(35).fill(255), 7, 5, 7);
          return null;
        } catch (error) {
          return {barryCode: classifyBarryError(error), status: owner.status, fatal: error.fatal === true, error: error.message};
        }
      }), 4900, 'worker-crash diagnostic did not reject its public call');
      if (failure?.barryCode !== 'OWNER_FAILED' || failure.status !== 'failed' || !failure.fatal) {
        fail('crashed worker did not retain its terminal reason');
      }
      process.stdout.write(`${JSON.stringify({...failure, diagnostic: 'worker-crash'})}\n`);
      throw new Error(failure.error);
    }
    // Run binding-specific diagnostics only on explicit self-test, never on
    // a process consumer's ordinary startup or first measured request.
    if (config.selftest) {
      if (config.operation === 'scan') {
        const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
        if (!worker) fail('initialized worker is not observable for direct-owner selftest');
        const {directOwnerContract} = await import('../tests/browser_direct_product.mjs');
        await bounded(worker.evaluate(directOwnerContract, {execution: config.execution, maxParticipants: allocation.participantLimit}),
          60000, 'direct-owner browser selftest watchdog expired');
      }
      const small = config.selftest === 'small';
      if (!small && config.operation === 'scan') {
        await bounded(familySubtypeSelfTest(page, config.execution, allocation.participantLimit),
          60000, 'QR/PDF417 browser subtype selftest watchdog expired');
        await bounded(maxicodeSelfTest(page, config.execution, allocation.participantLimit),
          60000, 'MaxiCode browser selftest watchdog expired');
        await bounded(dataBarSelfTest(page, config.execution, allocation.participantLimit),
          60000, 'GS1 DataBar browser selftest watchdog expired');
        await bounded(dotCodeSelfTest(page, config.execution, allocation.participantLimit),
          60000, 'DotCode browser selftest watchdog expired');
        await hanXinSelfTest(page, config.execution);
        await eanUpcSelfTest(page, config.execution, allocation.participantLimit);
        await bounded(itfSelfTest(page, config.execution, allocation.participantLimit),
          60000, 'ITF browser selftest watchdog expired');
      }
      await bounded(selfTest(page, config.operation, config.execution, small), 60000, 'browser selftest watchdog expired');
      await dispose();
      process.stdout.write(`${JSON.stringify({self_test: true, operation: config.operation, engine: config.engine,
        execution: config.execution, ...(small ? {profile: 'small'} : {})})}\n`);
      return;
    }
    if (config.ready) process.stdout.write(`${JSON.stringify({ready: true, operation: config.operation,
      protocol_version: RAW_PROTOCOL_VERSION, options_contract: OPTIONS_CONTRACT_VERSION,
      supported_symbologies: ALL_SYMBOLOGIES, execution: executionInfo(allocation)})}\n`);
    for await (const line of requestLines(process.stdin)) {
      if (shuttingDown) break;
      active = true;
      const started = performance.now();
      let admitted = false;
      try {
        const args = await request(line, config.operation);
        const inputMs = performance.now() - started;
        admitted = true;
        // The caller's ProcessConsumer/IsolatedWorker owns the transport window.
        // A second fixed cap preempts valid long/Unlimited public requests.
        // Startup and shutdown remain independently bounded and birth-guarded.
        const record = await page.evaluate(runRequest, args);
        if (record.error) {
          admitted = record.error.fatal === true;
          throw new Error(record.error.message);
        }
        if (record.pixelSha256 !== args.pixelSha256) fail('browser pixels changed in transport');
        if (canonical(record.requestOptions) !== canonical(args.requestOptions)) fail('browser request options changed in transport');
        const result = dto(record, config.operation);
        result.browser_transport.node_input_ms = inputMs;
        result.browser_transport.node_request_ms = performance.now() - started;
        // PID discovery belongs to admitted lifecycle boundaries, not the
        // successful scan path or its transport watchdog.
        result.browser_lifecycle = {node_pid: process.pid, browser_pid: ownedProcess.pid,
          owned_pids: [...observedPids].sort((a, b) => a - b), engine: config.engine, execution: config.execution};
        process.stdout.write(`${JSON.stringify(result)}\n`);
      } catch (error) {
        process.stdout.write(`${JSON.stringify({error: error?.message || String(error), fatal: admitted})}\n`);
        if (admitted) throw error;
      } finally { active = false; }
    }
    await dispose();
    if (!workerClosed || active) fail('unacknowledged browser worker drain');
  } catch (error) {
    await dispose(true);
    throw error;
  } finally {
    childProcess.spawn = spawn;
  }
}

/** Runs in the page realm: reconstruct independent pixels, verify transport bytes, and
 * invoke the shipped dedicated owner. Direct method timing and public async
 * transport remain distinct; neither is subtracted from a public result.
 */
async function runRequest(args) {
  const transferStarted = performance.now();
  const binary = atob(args.pixels);
  const pixels = Uint8Array.from(binary, value => value.charCodeAt(0));
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', pixels)), value => value.toString(16).padStart(2, '0')).join('');
  const owner = globalThis.__barryOwner;
  const timings = globalThis.__barryTimings;
  if (timings.length !== 0) throw new Error('stale browser worker reply');
  const transportStarted = performance.now();
  const method = {scan: 'scanGray', find_regions: 'findRegionsGray', decode_regions: 'decodeRegionsGray'}[args.operation];
  let result;
  try {
    result = args.operation === 'decode_regions'
      ? await owner.decodeRegionsGray(pixels, args.width, args.height, args.stride, args.regions,
        {budgetMs: args.budgetMs, symbologies: args.symbologies})
      : await owner[method](pixels, args.width, args.height, args.stride,
        {budgetMs: args.budgetMs, maxRegions: args.maxRegions, symbologies: args.symbologies});
  } catch (error) {
    timings.length = 0;
    const {classifyBarryError} = await import('/index.mjs');
    const code = classifyBarryError(error);
    // This sequential process caller cannot submit to a full queue. Only
    // caller argument errors justify keeping its already-admitted owner.
    return {error: {message: error?.message || String(error), fatal: code !== 'INVALID_ARGUMENT'}};
  }
  const receivedAt = performance.now();
  const observation = timings.shift();
  if (!observation || timings.length || observation.operation !== method ||
      ![observation.timing?.startedAt, observation.timing?.finishedAt].every(Number.isFinite) ||
      observation.timing.finishedAt < observation.timing.startedAt) throw new Error('missing public browser wrapper clock');
  // Clone counted bytes explicitly before Playwright serialization; Uint8Array
  // otherwise becomes an object with numeric keys, not a protocol byte array.
  if (result.barcodes) for (let i = 0; i < result.barcodes.length; i++) {
    const barcode = result.barcodes[i];
    if (barcode.dataMatrixInfo) barcode.dataMatrixInfo.payloadBytes = Array.from(barcode.dataMatrixInfo.payloadBytes);
    if (barcode.pdf417Info) barcode.pdf417Info.payloadBytes = Array.from(barcode.pdf417Info.payloadBytes);
    if (barcode.aztecInfo) {
      const {payloadBytes, sequenceIdBytes} = barcode.aztecInfo;
      if (!(payloadBytes instanceof Uint8Array) || !(sequenceIdBytes instanceof Uint8Array)) {
        throw new Error('invalid Aztec byte arrays');
      }
      barcode.aztecInfo.payloadBytes = Array.from(payloadBytes);
      barcode.aztecInfo.sequenceIdBytes = Array.from(sequenceIdBytes);
    }
    if (barcode.maxicodeInfo) {
      const {payloadBytes} = barcode.maxicodeInfo;
      if (!(payloadBytes instanceof Uint8Array)) throw new Error('invalid MaxiCode byte array');
      barcode.maxicodeInfo.payloadBytes = Array.from(payloadBytes);
    }
    if (barcode.dotcodeInfo) {
      const {payloadBytes} = barcode.dotcodeInfo;
      if (!(payloadBytes instanceof Uint8Array)) throw new Error('invalid DotCode byte array');
      barcode.dotcodeInfo.payloadBytes = Array.from(payloadBytes);
    }
    if (barcode.hanXinInfo) {
      const {payloadBytes} = barcode.hanXinInfo;
      if (!(payloadBytes instanceof Uint8Array)) throw new Error('invalid Han Xin byte array');
      result.barcodes[i] = {...barcode, hanXinInfo: {...barcode.hanXinInfo, payloadBytes: Array.from(payloadBytes)}};
    }
  }
  return {result, outerElapsedMs: observation.timing.finishedAt - observation.timing.startedAt,
    pixelSha256: digest,
    requestOptions: {protocol_version: globalThis.__barryRawProtocolVersion, options_contract: observation.optionsVersion,
      budget_ms: observation.selection.budgetMs, enabled_mask: observation.selection.symbologyMask,
      ean_upc_subtypes: observation.selection.subtypeMask, supplement_policy: observation.selection.supplementPolicy,
      itf_subtypes: observation.selection.itfSubtypeMask, itf_min_length: observation.selection.itfMinLength,
      itf_max_length: observation.selection.itfMaxLength, qr_subtypes: observation.selection.qrSubtypeMask,
      pdf417_subtypes: observation.selection.pdf417SubtypeMask, databar_subtypes: observation.selection.dataBarSubtypeMask,
      databar_read_linked_component: observation.selection.dataBarReadLinkedComponent,
      max_regions: observation.maxRegions},
    transport: {...owner.lastTransport, page_input_ms: transportStarted - transferStarted,
      page_round_trip_ms: receivedAt - transportStarted}};
}

/** Literal Zint 2.15.0 grid_vectors.rs witnesses rendered as staggered vector cells
 * and the writer's measured finder strokes. No extraction table or Barry scan
 * was used to construct these pixels or the expected records.
 */
function maxicodeWitness(rows, text, details) {
  const width = 320, height = 300, stride = width + 5, left = 40, top = 32, scale = 4;
  const envelope = 57.7333984375, centerY = envelope / 2, step = (envelope - 4 / Math.sqrt(3)) / 32;
  const quad = {corners: [left, top, left + 60 * scale, top,
    left + 60 * scale, top + envelope * scale, left, top + envelope * scale]};
  const pixels = new Uint8Array((height - 1) * stride + width).fill(255);
  for (let row = 0; row < rows.length; row++) {
    const y = top + scale * (centerY + (row - 16) * step);
    for (let col = 0; col < 30 - (row & 1); col++) {
      if (!(rows[row] & (1 << col))) continue;
      const x = left + scale * (1 + (row & 1) + 2 * col);
      for (let py = Math.ceil(y - scale - .5); py < y + scale; py++) {
        const dy = Math.abs(py + .5 - y) / scale;
        if (dy > 1) continue;
        const halfWidth = Math.sqrt(3) * scale / 2 * Math.min(1, 2 * (1 - dy));
        pixels.fill(0, py * stride + Math.ceil(x - halfWidth - .5), py * stride + 1 + Math.floor(x + halfWidth - .5));
      }
    }
  }
  const finderY = top + centerY * scale, finderX = left + 29 * scale;
  const rings = [16.4309406, 10.1546993, 3.8784604], stroke = 1.56905997, finderRadius = 9 * scale;
  for (let y = Math.floor(finderY - finderRadius); y <= finderY + finderRadius; y++) {
    for (let x = finderX - finderRadius; x <= finderX + finderRadius; x++) {
      const radius = Math.hypot(x + .5 - finderX, y + .5 - finderY) / scale;
      if (radius > 9) continue;
      pixels[y * stride + x] = rings.some(diameter => Math.abs(2 * radius - diameter) <= stroke) ? 0 : 255;
    }
  }
  return {pixels: Buffer.from(pixels).toString('base64'), width, height, stride, quad, text, details};
}

async function maxicodeSelfTest(page, execution, maxParticipants) {
  const carrier = maxicodeWitness([
    0x3aaaaa84, 0x1000000c, 0x15555565, 0x1aaaaaaa, 0x10000000, 0x15555555, 0x3aaaaaaa,
    0x00000000, 0x05555555, 0x1a981eaa, 0x20001d00, 0x055a0355, 0x3a9404aa, 0x00140000,
    0x25780055, 0x1ab800aa, 0x20100140, 0x155801d5, 0x3ab0016a, 0x10100080, 0x25680055,
    0x1aa401aa, 0x30372700, 0x15420655, 0x0bcaaaaa, 0x12600000, 0x23455555, 0x0eeccedb,
    0x0c3b5608, 0x145f5fd3, 0x1ac37f7e, 0x0c1f6a11, 0x1664b955,
  ], 'A\x1dB', {mode: 2, payloadBytes: [65, 29, 66], postalCode: '001234567',
    countryCode: '840', serviceClass: '007', eciControls: []});
  const opaque = maxicodeWitness([
    0x3aaaaaaa, 0x00000000, 0x15555555, 0x1aaaaaaa, 0x20000000, 0x05555555, 0x1aaaaaaa,
    0x10000000, 0x25555555, 0x0aa0fcaa, 0x0039ea00, 0x15700655, 0x1a8c042a, 0x00340000,
    0x05780095, 0x1aa001ea, 0x10100140, 0x057000d5, 0x3a8803ea, 0x100c03c0, 0x35400495,
    0x0a8a02aa, 0x30275600, 0x1542a755, 0x3afaaaaa, 0x1af00000, 0x10055555, 0x00a0f0ff,
    0x0aaf0f5a, 0x15faa055, 0x15af05af, 0x0f55af5a, 0x0a55a00a,
  ], null, {mode: 4, payloadBytes: [255, 0], postalCode: null,
    countryCode: null, serviceClass: null, eciControls: [[0, 900001]]});

  const raw = await page.evaluate(runRequest, {
    operation: 'scan', pixels: opaque.pixels, width: opaque.width, height: opaque.height,
    stride: opaque.stride, budgetMs: 0, maxRegions: 32, symbologies: {enabled: ['MAXICODE']},
  });
  const {barcodes, complete} = dto(raw, 'scan');
  if (!complete || barcodes.length !== 1 || barcodes[0].symbology !== 'MAXICODE' || barcodes[0].text !== '' ||
      canonical(barcodes[0].maxicode_info) !== canonical({mode: 4, payload_bytes: [255, 0], has_text: false,
        postal_code: null, country_code: null, service_class: null, eci_controls: [[0, 900001]],
        primary_corrected_codewords: 0, secondary_corrected_codewords: 0, sequence_index: -1, sequence_count: 0})) {
    fail('MaxiCode raw browser record differs from independent truth');
  }
  process.stderr.write('MaxiCode selftest: raw scan and counted opaque metadata passed\n');

  // A threaded direct owner must be in a dedicated worker. Its process owner's
  // realm already has the real artifact and its exact helper allocation loaded.
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for the direct MaxiCode selftest');
  const args = {carrier, opaque, execution, maxParticipants};
  await worker.evaluate(exerciseMaxiCode, {...args, direct: true});
  process.stderr.write('MaxiCode selftest: direct scan, localization, supplied decode and memory ownership passed\n');
  await page.evaluate(exerciseMaxiCode, {...args, direct: false});
  process.stderr.write('MaxiCode selftest: worker scan, localization, supplied decode and result ownership passed\n');
}

/** Evaluated in a real browser realm against the direct or invocation-domain API. */
async function exerciseMaxiCode({carrier, opaque, execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  const ownerOptions = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(ownerOptions) : await api.createWorkerScanner(ownerOptions);
  const decoder = direct ? new api.RegionDecoder(ownerOptions) : owner;
  const selected = {symbologies: {enabled: ['MAXICODE']}};
  const pixels = input => [Uint8Array.from(atob(input.pixels), byte => byte.charCodeAt(0)),
    input.width, input.height, input.stride];
  const carrierArgs = pixels(carrier), opaqueArgs = pixels(opaque);
  const sameBody = (actual, expected) => actual.length === 8 && [0, 2, 4, 6].every(i =>
    [0, 2, 4, 6].some(j => Math.hypot(actual[i] - expected[j], actual[i + 1] - expected[j + 1]) <= 6));
  function detailsMatch(info, expected) {
    return info?.payloadBytes instanceof Uint8Array && info.payloadBytes.length === expected.payloadBytes.length &&
      expected.payloadBytes.every((byte, index) => info.payloadBytes[index] === byte) &&
      ['mode', 'postalCode', 'countryCode', 'serviceClass'].every(key => info[key] === expected[key]) &&
      info.primaryCorrectedCodewords === 0 && info.secondaryCorrectedCodewords === 0 &&
      info.sequenceIndex === -1 && info.sequenceCount === 0 &&
      info.eciControls.length === expected.eciControls.length &&
      expected.eciControls.every(([offset, assignment], index) =>
        info.eciControls[index].offset === offset && info.eciControls[index].assignment === assignment);
  }
  function read(result, input) {
    const barcode = result.barcodes[0];
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'MAXICODE' ||
        barcode.text !== (input.text ?? '') || barcode.votes !== 1 || barcode.scanlines !== 0 ||
        [barcode.qrInfo, barcode.dataMatrixInfo, barcode.pdf417Info, barcode.aztecInfo, barcode.dataBarInfo, barcode.dotcodeInfo]
          .some(info => info !== null) ||
        !sameBody(barcode.corners, input.quad.corners) || !detailsMatch(barcode.maxicodeInfo, input.details) ||
        barcode.maxicodeInfo.hasText !== (input.text !== null)) {
      throw new Error('MaxiCode public result differs from independent truth');
    }
    return barcode.maxicodeInfo;
  }
  let retained, carrierInfo;
  try {
    carrierInfo = read(await owner.scanGray(...carrierArgs, selected), carrier);
    retained = read(await owner.scanGray(...opaqueArgs, selected), opaque);
    if (direct) {
      const binding = await import(`/${execution}/barry_wasm.js`);
      const memory = binding.wasmMemory();
      if (retained.payloadBytes.buffer === memory.buffer) throw new Error('MaxiCode result borrowed Wasm memory');
      memory.grow(1);
    }
    const supplied = await decoder.decodeRegionsGray(...opaqueArgs, [opaque.quad], selected);
    const second = read(supplied, opaque);
    if (supplied.localizationMs !== 0 || second.payloadBytes.buffer === retained.payloadBytes.buffer ||
        second.eciControls === retained.eciControls || second.eciControls[0] === retained.eciControls[0]) {
      throw new Error('MaxiCode supplied records do not have independent ownership');
    }
    const geometry = await owner.findRegionsGray(...carrierArgs, selected);
    if (!geometry.complete || 'barcodes' in geometry ||
        !geometry.regions.some(region => sameBody(region.corners, carrier.quad.corners)) ||
        geometry.regions.some(region => 'maxicodeInfo' in region || 'text' in region)) {
      throw new Error('MaxiCode localization did not return independent full-body geometry only');
    }
    for (const enabled of [owner.supportedSymbologies.filter(name => name !== 'MAXICODE'), []]) {
      const excluded = await decoder.decodeRegionsGray(...carrierArgs, [carrier.quad], {symbologies: {enabled}});
      if (!excluded.complete || excluded.barcodes.length) throw new Error('excluded MaxiCode was decoded');
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (!detailsMatch(retained, opaque.details) || !detailsMatch(carrierInfo, carrier.details)) {
    throw new Error('MaxiCode result changed after reuse, growth or close');
  }
}

/** Named writer module banks from _qr_named.py and _pdf417_named.py. These
 * diagnostics use independent forward encodings, not Barry-derived geometry. */
function familySubtypeWitnesses() {
  const qr = [
    ['MODEL_1', 1, 21, 'M', 2, 'fefbfc16906e9ebb7575dba42ec11507faafe01c00465a5ce385e7b0b4c98a05e4d500685bf9ca9051a0ba0d05d287ae9cb9051a8fe0d08'],
    ['MODEL_2', 2, 21, 'M', 2, 'fe5bfc10106ea4bb7535dbaaaec17907faafe01800be13e44af3f0eada533c306c91004493f8d2d05436bad4a5d7f22ea2c1043cafe8920'],
    ['MICRO_QR', 4, 11, 'DETECTION_ONLY', 0, 'feb05ae85d5ba504bf8007c46f66e50'],
  ];
  const pdf = [
    ['full', 'STANDARD', 1, 6, 3, 120, 3, 'ff547abc35061af7cb9d07d5f3fa29ff547a8438ce51790eb867eae3fa29ff5454f031f258f92c7c9543c3fa29ff54579e218c9471cc4586bcfbfa29ff546b823f7498ba0eb8c75cc3fa29ff547d7b2f7bd7206fcb17afb3fa29'],
    ['compact', 'STANDARD', 1, 6, 5, 120, 4, 'ff547abc35de1af7cb9d06f79a2331ff547a843ae197eb0bf585fac2fd61ff54753f31f258f92c7c963e4b1f25ff54579e218c90c6486324319218c9ff546b822fd617eb0f28845e12c2fdff547d79bf4358f58bccc6fa237439'],
    ['micro', 'MICROPDF417', 2, 8, 2, 55, 2, 'c8a18c9af7cc8bd1627238ce5d17b2848f75f43b2e650c648632665dca2fb1e5b0dcbbd4f10a7ee9bd73af64e798bb3af754f10f236775'],
  ];
  function render(modules, rows, pitch, rowPitch, hex) {
    const width = Math.max(320, (modules + 8) * pitch), height = 256, stride = width + 5;
    const left = Math.floor((width - modules * pitch) / 2), top = Math.floor((height - rows * rowPitch) / 2);
    const right = left + modules * pitch, bottom = top + rows * rowPitch;
    const pixels = new Uint8Array((height - 1) * stride + width).fill(255);
    for (let i = 0; i < modules * rows; i++) {
      if (!(parseInt(hex[i >> 2], 16) & (8 >> (i & 3)))) continue;
      const x = left + (i % modules) * pitch, y = top + Math.floor(i / modules) * rowPitch;
      for (let dy = 0; dy < rowPitch; dy++) pixels.fill(0, (y + dy) * stride + x, (y + dy) * stride + x + pitch);
    }
    return {pixels: Buffer.from(pixels).toString('base64'), width, height, stride,
      quad: {corners: [left, top, right, top, right, bottom, left, bottom]}};
  }
  return [
    ...qr.map(([subtype, bit, side, level, mask, hex]) => ({...render(side, side, 8, 8, hex),
      family: 'QR_CODE', text: '12345', subtype, bit, level, mask})),
    ...pdf.map(([variant, subtype, bit, rows, columns, modules, rowHeight, hex]) => ({
      ...render(modules, rows, 3, 3 * rowHeight, hex), family: 'PDF417',
      text: 'BARRY-417', variant, subtype, bit, rows, columns, level: variant === 'micro' ? null : 2,
    })),
  ];
}

async function familySubtypeSelfTest(page, execution, maxParticipants) {
  const witnesses = familySubtypeWitnesses();
  for (const {family, text, subtype, bit, level, variant, mask, rows, columns, pixels, width, height, stride} of witnesses) {
    const qr = family === 'QR_CODE';
    const raw = await page.evaluate(runRequest, {operation: 'scan', pixels, width, height, stride, budgetMs: 0,
      symbologies: {enabled: [family], qr: {subtypes: qr ? [subtype] : []},
        pdf417: {subtypes: qr ? [] : [subtype]}, dataBar: {subtypes: ['LIMITED']}}});
    const result = dto(raw, 'scan'), [barcode] = result.barcodes;
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== family || barcode.text !== text ||
        result.request_options.qr_subtypes !== (qr ? bit : 0) ||
        result.request_options.pdf417_subtypes !== (qr ? 0 : bit) || result.request_options.databar_subtypes !== 16 ||
        (qr ? barcode.qr_info.subtype !== subtype || barcode.qr_info.version !== 1 || barcode.qr_info.mask !== mask ||
          barcode.qr_info.error_correction !== level : barcode.pdf417_info.variant !== variant ||
          barcode.pdf417_info.rows !== rows || barcode.pdf417_info.columns !== columns ||
          barcode.pdf417_info.error_correction_level !== level || barcode.pdf417_info.error_correction_codewords !== 8 ||
          barcode.pdf417_info.reader_initialization !== false ||
          !Buffer.from(barcode.pdf417_info.payload_bytes).equals(Buffer.from(text)))) {
      fail(`raw browser ${variant ?? subtype} differs from independent truth or request words`);
    }
  }
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for direct QR/PDF417 subtype selftest');
  const args = {witnesses, execution, maxParticipants};
  await worker.evaluate(exerciseFamilySubtypes, {...args, direct: true});
  await page.evaluate(exerciseFamilySubtypes, {...args, direct: false});
  process.stderr.write('QR/PDF417 subtype selftest: raw11, direct and worker selection/evidence passed\n');
}

async function exerciseFamilySubtypes({witnesses, execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  const options = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(options) : await api.createWorkerScanner(options);
  const decoder = direct ? new api.RegionDecoder(options) : owner;
  const held = [];
  try {
    for (const w of witnesses) {
      const isQr = w.family === 'QR_CODE', key = isQr ? 'qr' : 'pdf417';
      const selection = subtypes => ({symbologies: {enabled: [w.family], [key]: {subtypes}}});
      const selected = selection([w.subtype]);
      const sibling = selection([isQr ? (w.subtype === 'MODEL_1' ? 'MODEL_2' : 'MODEL_1')
        : (w.subtype === 'STANDARD' ? 'MICROPDF417' : 'STANDARD')]);
      const args = [Uint8Array.from(atob(w.pixels), byte => byte.charCodeAt(0)), w.width, w.height, w.stride];
      const verify = result => {
        const [barcode] = result.barcodes;
        if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== w.family ||
            barcode.text !== w.text || (isQr ? barcode.qrInfo?.subtype !== w.subtype ||
              barcode.qrInfo.version !== 1 || barcode.qrInfo.mask !== w.mask || barcode.qrInfo.errorCorrection !== w.level
              : barcode.pdf417Info?.variant !== w.variant || barcode.pdf417Info.subtype !== w.subtype ||
              barcode.pdf417Info.rows !== w.rows ||
              barcode.pdf417Info.columns !== w.columns || barcode.pdf417Info.errorCorrectionLevel !== w.level ||
              barcode.pdf417Info.errorCorrectionCodewords !== 8 ||
              !(barcode.pdf417Info.payloadBytes instanceof Uint8Array) ||
              String.fromCharCode(...barcode.pdf417Info.payloadBytes) !== w.text)) {
          throw new Error(`bad public ${w.variant ?? w.subtype} evidence`);
        }
        return barcode;
      };
      const barcode = verify(await owner.scanGray(...args, selected));
      held.push([barcode, JSON.stringify(barcode)]);
      const supplied = await decoder.decodeRegionsGray(...args, [w.quad], selected);
      if (supplied.localizationMs !== 0) throw new Error('supplied subtype decode performed localization');
      verify(supplied);
      const found = await owner.findRegionsGray(...args, selected);
      if (!found.complete || 'barcodes' in found || !found.regions.length) {
        throw new Error(`missing geometry-only ${w.variant ?? w.subtype} localization`);
      }
      for (const excluded of [await owner.scanGray(...args, sibling),
        await decoder.decodeRegionsGray(...args, [w.quad], sibling)]) {
        if (!excluded.complete || excluded.barcodes.length) throw new Error('disabled sibling was decoded');
      }
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (held.some(([barcode, snapshot]) => JSON.stringify(barcode) !== snapshot)) {
    throw new Error('QR/PDF417 subtype evidence changed after reuse or close');
  }
}

/** Independent Zint 2.15.0 bank for the ISO/IEC 24723 Limited example.
 * Writer row heights are preserved, and withholding the upper and separator
 * pixels does not modify the linked primary's checksum or linkage bit.
 */
function limitedDataBarWitness(kind) {
  const rows = [
    '3c5b14c7d33ba79dd340', '27c695c7bd7a7b9dd740', '26681587237bde51d640',
    '3c541485dbf399c9d440', '0182a6756a6578b34e00', '2e7d598a959a874cb0a0',
  ];
  // Independent ISO 24723 CC-A literal words for an empty first segment
  // followed by ]e1=2112 (special_cases.py:_DATABAR_SEPARATOR_MODULES).
  const separatorWords = [
    [0xf5dc, 0xf9a2, 0xc0b9], [0x9c0b, 0x8e2c, 0x9ea0],
    [0xb9f7, 0xd38f, 0xa050], [0xe273, 0xbede, 0xfddb],
  ];
  const starts = [1, 28, 45];
  const cropped = kind === 'cropped', separate = kind === 'separate';
  const heights = [2, 2, 2, 2, 1, 10], pitch = 4, margin = 12, columns = 79;
  const width = (columns + 2 * margin) * pitch, height = (19 + 2 * margin) * pitch, stride = width + 5;
  const pixels = new Uint8Array((height - 1) * stride + width).fill(252);
  let y = margin * pitch;
  for (let row = 0; row < rows.length; row++) {
    const end = y + heights[row] * pitch;
    if (!cropped || row === rows.length - 1) {
      for (let x = 0; x < columns; x++) {
        // One high padding bit precedes the writer's 79 columns in each word.
        const bit = x + 1, digit = parseInt(rows[row][bit >> 2], 16);
        let dark = digit & (8 >> (bit & 3));
        if (separate && row < separatorWords.length) {
          // The tight upper starts at column 1. The three CC-A codewords
          // start at offsets 0, 27, 44 and each has a final light module.
          for (let i = 0; i < starts.length; i++) {
            const within = x - starts[i];
            if (within >= 0 && within <= 16) dark = (separatorWords[row][i] << 1) & (1 << (16 - within));
          }
        }
        if (!dark) continue;
        const left = (margin + x) * pitch;
        for (let at = y; at < end; at++) pixels.fill(17, at * stride + left, at * stride + left + pitch);
      }
    }
    y = end;
  }
  const top = cropped ? 84 : 48;
  return {kind, width, height, stride, pixels: Buffer.from(pixels).toString('base64'),
    quad: {corners: [52, top, 344, top, 344, 124, 52, 124]},
    text: cropped || separate ? '0113112345678906' : '01131123456789061701061510A123456',
    linkage: cropped ? 'LINKED_UNREAD' : 'CC_A', secondaryOffset: cropped ? null : 16,
    extraPackets: separate ? [{identifier: ']e1', bytes: [50, 49, 49, 50]}] : []};
}

async function dataBarSelfTest(page, execution, maxParticipants) {
  const complete = limitedDataBarWitness('complete'), cropped = limitedDataBarWitness('cropped');
  const separate = limitedDataBarWitness('separate');
  const primaryOnly = {...separate, kind: 'separate-primary-only', text: cropped.text,
    linkage: cropped.linkage, secondaryOffset: null, extraPackets: [], readLinkedComponent: false};
  for (const input of [complete, cropped, separate, primaryOnly]) {
    const raw = await page.evaluate(runRequest, {
      operation: 'scan', pixels: input.pixels, width: input.width, height: input.height,
      stride: input.stride, budgetMs: 0, maxRegions: 32,
      symbologies: {enabled: ['GS1_DATABAR'], dataBar: {subtypes: ['LIMITED'],
        ...(input.readLinkedComponent === false ? {readLinkedComponent: false} : {})}},
    });
    const result = dto(raw, 'scan'), [barcode] = result.barcodes;
    if (!result.complete || result.request_options.databar_subtypes !== 16 ||
        result.request_options.databar_read_linked_component !== (input.readLinkedComponent === false ? 0 : 1) ||
        result.barcodes.length !== 1 || barcode.symbology !== 'GS1_DATABAR' ||
        barcode.text !== input.text || canonical(barcode.data_bar_info) !== canonical({
          layout: 'LIMITED', data_rows: 1, linkage: input.linkage, primary_length: 16,
          secondary_offset: input.secondaryOffset, extra_packets: input.extraPackets,
        })) fail(`GS1 DataBar raw browser ${input.kind} record differs from independent truth`);
  }
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for the direct DataBar selftest');
  const args = {complete, cropped, separate, execution, maxParticipants};
  await worker.evaluate(exerciseDataBar, {...args, direct: true});
  await page.evaluate(exerciseDataBar, {...args, direct: false});
  process.stderr.write('GS1 DataBar selftest: raw, direct and worker reads, unread linkage and memory ownership passed\n');
}

/** Execute in the genuine artifact's dedicated realm, or through its public worker. */
async function exerciseDataBar({complete, cropped, separate, execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  const options = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(options) : await api.createWorkerScanner(options);
  const decoder = direct ? new api.RegionDecoder(options) : owner;
  const selected = {symbologies: {enabled: ['GS1_DATABAR'], dataBar: {subtypes: ['LIMITED']}}};
  const primaryOnly = {symbologies: {enabled: ['GS1_DATABAR'],
    dataBar: {subtypes: ['LIMITED'], readLinkedComponent: false}}};
  const pixels = input => [Uint8Array.from(atob(input.pixels), byte => byte.charCodeAt(0)),
    input.width, input.height, input.stride];
  const sameBody = (actual, expected) => actual.length === 8 && [0, 2, 4, 6].every(i =>
    [0, 2, 4, 6].some(j => Math.hypot(actual[i] - expected[j], actual[i + 1] - expected[j + 1]) <= 8));
  function read(result, input) {
    const [barcode] = result.barcodes;
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'GS1_DATABAR' ||
        barcode.text !== input.text || barcode.votes < 2 || barcode.scanlines < barcode.votes || barcode.scanlines > 21 ||
        !sameBody(barcode.corners, input.quad.corners)) throw new Error('GS1 DataBar public result differs from independent truth');
    const info = barcode.dataBarInfo;
    if (!info || info.layout !== 'LIMITED' || info.dataRows !== 1 || info.linkage !== input.linkage ||
        info.primaryLength !== 16 || info.secondaryOffset !== input.secondaryOffset ||
        info.extraPackets.length !== input.extraPackets.length ||
        !info.extraPackets.every((packet, i) => packet.identifier === input.extraPackets[i].identifier &&
          packet.bytes.length === input.extraPackets[i].bytes.length &&
          packet.bytes.every((byte, offset) => byte === input.extraPackets[i].bytes[offset]) &&
          Object.isFrozen(packet) && Object.isFrozen(packet.bytes)) ||
        !Object.isFrozen(info) || !Object.isFrozen(info.extraPackets)) throw new Error('GS1 DataBar details are invalid or mutable');
    return info;
  }
  const body = pixels(complete), primary = pixels(cropped), packetBody = pixels(separate);
  let retained, snapshot;
  try {
    read(await owner.scanGray(...body, selected), complete);
    retained = read(await owner.scanGray(...packetBody, selected), separate);
    snapshot = JSON.stringify(retained);
    read(await owner.scanGray(...packetBody, primaryOnly), cropped);
    read(await owner.scanGray(...packetBody, {symbologies: {enabled: ['GS1_DATABAR'],
      dataBar: {subtypes: ['LIMITED'], readLinkedComponent: true}}}), separate);
    read(await owner.scanGray(...primary, selected), cropped);
    if (direct) {
      const {wasmMemory} = await import(`/${execution}/barry_wasm.js`);
      wasmMemory().grow(1);
    }
    const supplied = await decoder.decodeRegionsGray(...packetBody, [separate.quad]);
    const second = read(supplied, separate);
    if (supplied.localizationMs !== 0 || second === retained || second.extraPackets === retained.extraPackets ||
        second.extraPackets[0].bytes === retained.extraPackets[0].bytes) {
      throw new Error('GS1 DataBar supplied records did not have independent ownership');
    }
    read(await decoder.decodeRegionsGray(...packetBody, [separate.quad], primaryOnly), cropped);
    read(await decoder.decodeRegionsGray(...packetBody, [cropped.quad], primaryOnly), cropped);
    const localized = await owner.findRegionsGray(...body, selected);
    if (!localized.complete || 'barcodes' in localized ||
        !localized.regions.some(region => sameBody(region.corners, complete.quad.corners)) ||
        localized.regions.some(region => 'text' in region || 'dataBarInfo' in region)) {
      throw new Error('GS1 DataBar localization did not return whole-body geometry only');
    }
    const localizedPrimaryOnly = await owner.findRegionsGray(...body, primaryOnly);
    if (!localizedPrimaryOnly.complete ||
        JSON.stringify(localizedPrimaryOnly.regions) !== JSON.stringify(localized.regions)) {
      throw new Error('disabling DataBar linked payload reading changed localization');
    }
    const disabled = {symbologies: {enabled: ['GS1_DATABAR'], dataBar: {subtypes: ['EXPANDED']}}};
    const wrongSubtype = await decoder.decodeRegionsGray(...body, [complete.quad], disabled);
    if (!wrongSubtype.complete || wrongSubtype.barcodes.length) throw new Error('disabled Limited was decoded');
    for (const enabled of [owner.supportedSymbologies.filter(name => name !== 'GS1_DATABAR'), []]) {
      const excluded = await decoder.decodeRegionsGray(...body, [complete.quad], {symbologies: {enabled}});
      if (!excluded.complete || excluded.barcodes.some(barcode => barcode.symbology === 'GS1_DATABAR')) {
        throw new Error('explicit historical or empty set enabled GS1 DataBar');
      }
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (JSON.stringify(retained) !== snapshot) throw new Error('GS1 DataBar details changed after reuse, growth or close');
}

/** Round-dot pixel witnesses from the authenticated libzint 2.15.0 producer14
 * named controls dotcode-barry42 and dotcode-binary-opaque (widths 13/17,
 * mask indices 1/3). Banks were read at the independent module centers. */
function dotCodeWitness(bank, text, mask, payloadBytes, eciControls) {
  const rows = bank.length, columns = bank[0].length, pitch = 6, quiet = 4 * pitch;
  const width = columns * pitch + 2 * quiet, height = rows * pitch + 2 * quiet;
  const stride = width + 4, pixels = Buffer.alloc((height - 1) * stride + width, 0xff);
  for (let row = 0; row < rows; row++) for (let column = 0; column < columns; column++) {
    if (bank[row][column] !== '1') continue;
    const left = quiet + column * pitch, top = quiet + row * pitch;
    for (let y = 0; y < pitch; y++) for (let x = 0; x < pitch; x++) {
      const distance = Math.hypot(x + 0.5 - pitch / 2, y + 0.5 - pitch / 2);
      const coverage = Math.max(0, Math.min(1, 0.4 * pitch + 0.5 - distance));
      pixels[(top + y) * stride + left + x] = Math.round(255 * (1 - coverage));
    }
  }
  const right = width - quiet, bottom = height - quiet;
  // A quarter-turn aliases the fold stream. Public recognition reports the
  // odd-row orientation; the raster and its body corners stay in image space.
  const [decodedRows, decodedColumns] = rows % 2 === 1 ? [rows, columns] : [columns, rows];
  return {pixels: pixels.toString('base64'), width, height, stride, text,
    quad: {corners: [quiet, quiet, right, quiet, right, bottom, quiet, bottom]},
    details: {payload_bytes: payloadBytes, has_text: text !== null, rows: decodedRows, columns: decodedColumns, mask,
      corrected_codewords: 0, gs1: false, reader_programming: false, macro_format: null,
      eci_controls: eciControls, sequence_index: null, sequence_count: null}};
}

async function dotCodeSelfTest(page, execution, maxParticipants) {
  const ordinary = dotCodeWitness([
    '1010000010101', '0001010000010', '0000101010100', '0000010000010', '1010000010001',
    '0001000001000', '1010101000001', '0101000100010', '0000001000001', '0000000001000',
    '0000000010100', '0101010101000', '1010000000000', '0100000100000', '1000101010001',
    '0000010101010', '1010100010100', '0001010100010', '1010101010101', '0101010000010',
    '1010001000101', '0101000101010',
  ], 'BARRY42', 1, [66, 65, 82, 82, 89, 52, 50], []);
  const opaque = dotCodeWitness([
    '10100000101000001', '01010000010101000', '10001010001010101', '01010100000000000',
    '10001010000000001', '00010000000101010', '10000010101010000', '01000101000101000',
    '10101010101010100', '01010001010100010', '00100000000010001', '00000001000100010',
    '00000000001000100', '01010101000001010', '00101010101010100', '00010101010100010',
    '10001000100000101', '01000101010001010', '10000010100000001', '01010000000001010',
  ], null, 3, [0, 255, 65, 0], [[0, 899]]);
  for (const input of [ordinary, opaque]) {
    const {pixels, width, height, stride, details, text} = input;
    const raw = await page.evaluate(runRequest, {operation: 'scan', pixels, width, height, stride,
      budgetMs: 0, maxRegions: 32, symbologies: {enabled: ['DOTCODE']}});
    const result = dto(raw, 'scan'), [barcode] = result.barcodes;
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'DOTCODE' ||
        barcode.text !== (text ?? '') || canonical(barcode.dotcode_info) !== canonical(details)) {
      fail('DotCode raw browser record differs from independent truth');
    }
  }
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for the direct DotCode selftest');
  const args = {ordinary, opaque, execution, maxParticipants};
  await worker.evaluate(exerciseDotCode, {...args, direct: true});
  await page.evaluate(exerciseDotCode, {...args, direct: false});
  process.stderr.write('DotCode selftest: raw, direct and worker text and binary reads, geometry and memory ownership passed\n');
}

/** Evaluate against the real packaged API in its dedicated or invoking realm. */
async function exerciseDotCode({ordinary, opaque, execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  const options = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(options) : await api.createWorkerScanner(options);
  const decoder = direct ? new api.RegionDecoder(options) : owner;
  const selected = {symbologies: {enabled: ['DOTCODE']}};
  const pixels = input => [Uint8Array.from(atob(input.pixels), byte => byte.charCodeAt(0)),
    input.width, input.height, input.stride];
  const ordinaryArgs = pixels(ordinary), opaqueArgs = pixels(opaque);
  const sameBody = (actual, expected) => actual.length === 8 && [0, 2, 4, 6].every(i =>
    [0, 2, 4, 6].some(j => Math.hypot(actual[i] - expected[j], actual[i + 1] - expected[j + 1]) <= 5));
  function detailsMatch(info, expected) {
    return info?.payloadBytes instanceof Uint8Array && Object.entries({
      hasText: expected.has_text, rows: expected.rows, columns: expected.columns, mask: expected.mask,
      correctedCodewords: 0, gs1: false, readerProgramming: false, macroFormat: null,
      sequenceIndex: null, sequenceCount: null,
    }).every(([key, value]) => info[key] === value) &&
      info.payloadBytes.length === expected.payload_bytes.length &&
      expected.payload_bytes.every((byte, i) => info.payloadBytes[i] === byte) &&
      info.eciControls.length === expected.eci_controls.length &&
      expected.eci_controls.every(([offset, assignment], i) =>
        info.eciControls[i].offset === offset && info.eciControls[i].assignment === assignment);
  }
  function read(result, input) {
    const [barcode] = result.barcodes;
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'DOTCODE' ||
        barcode.text !== (input.text ?? '') || barcode.votes !== 1 || barcode.scanlines !== 0 ||
        ![barcode.qrInfo, barcode.dataMatrixInfo, barcode.pdf417Info, barcode.aztecInfo,
          barcode.maxicodeInfo, barcode.dataBarInfo].every(info => info === null) ||
        !sameBody(barcode.corners, input.quad.corners) || !detailsMatch(barcode.dotcodeInfo, input.details)) {
      throw new Error('DotCode public result differs from independent truth');
    }
    return barcode.dotcodeInfo;
  }
  let retained, ordinaryInfo;
  try {
    ordinaryInfo = read(await owner.scanGray(...ordinaryArgs), ordinary);
    retained = read(await owner.scanGray(...opaqueArgs, selected), opaque);
    if (direct) {
      const {wasmMemory} = await import(`/${execution}/barry_wasm.js`);
      const memory = wasmMemory();
      if (retained.payloadBytes.buffer === memory.buffer) throw new Error('DotCode result borrowed Wasm memory');
      memory.grow(1);
    }
    const supplied = await decoder.decodeRegionsGray(...opaqueArgs, [opaque.quad], selected);
    const second = read(supplied, opaque);
    if (supplied.localizationMs !== 0 || second.payloadBytes.buffer === retained.payloadBytes.buffer ||
        second.eciControls === retained.eciControls || second.eciControls[0] === retained.eciControls[0]) {
      throw new Error('DotCode supplied records do not own independent bytes and controls');
    }
    const geometry = await owner.findRegionsGray(...ordinaryArgs, selected);
    if (!geometry.complete || 'barcodes' in geometry || geometry.regions.length !== 1 ||
        !sameBody(geometry.regions[0].corners, ordinary.quad.corners) ||
        Object.keys(geometry.regions[0]).sort().join(',') !== 'bottom,corners,left,right,top') {
      throw new Error('DotCode localization did not return the independent body geometry only');
    }
    for (const enabled of [owner.supportedSymbologies.filter(name => name !== 'DOTCODE'), []]) {
      const excluded = await decoder.decodeRegionsGray(...ordinaryArgs, [ordinary.quad], {symbologies: {enabled}});
      if (!excluded.complete || excluded.barcodes.some(barcode => barcode.symbology === 'DOTCODE')) {
        throw new Error('explicit previous-all or empty selection enabled DotCode');
      }
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (!detailsMatch(retained, opaque.details) || !detailsMatch(ordinaryInfo, ordinary.details)) {
    throw new Error('DotCode result changed after reuse, growth or close');
  }
}

/** Drive the real worker and raw11 conversion with the pinned writer matrices. */
async function hanXinSelfTest(page, execution) {
  const selftestStarted = performance.now();
  const {witnesses} = JSON.parse(await fsp.readFile(path.join(ROOT, 'tests/fixtures/hanxin_app_witnesses.json'), 'utf8'));
  const {rows} = JSON.parse(await fsp.readFile(path.join(ROOT, 'tests/barry_testdata/hanxin-bwipp.json'), 'utf8'));
  for (const row of rows.filter(r => ['gs1-bwipp-04', 'gs1-bwipp-14'].includes(r.id))) {
    witnesses.push({...row, case_id: row.id, dimension: 2 * row.version + 21, inverted: false,
      text: Buffer.from(row.payload_hex, 'hex').toString('ascii'), gs1: true, eci_controls: []});
  }
  const symbologies = {enabled: ['HAN_XIN']};
  const previousAllSelection = {enabled: SYMBOLOGIES.filter(name => name !== 'HAN_XIN')};
  for (const {case_id, dimension, inverted, matrix_hex, modules_sha256, matrix, matrix_sha256, text, payload_hex,
    version, level, mask, gs1, eci_controls} of witnesses) {
    let modules;
    if (matrix !== undefined) {
      if (matrix.length !== dimension ** 2 || HASH(matrix) !== matrix_sha256) fail(`changed BWIPP matrix: ${case_id}`);
      modules = Uint8Array.from(matrix, Number);
    } else {
      const packed = Buffer.from(matrix_hex, 'hex');
      modules = Uint8Array.from({length: dimension ** 2}, (_, i) => (packed[i >> 3] >> (7 - (i & 7))) & 1);
      if (HASH(modules) !== modules_sha256) fail(`changed Zint matrix: ${case_id}`);
    }
    const pitch = 6, near = 3 * pitch, far = near + dimension * pitch;
    const width = far + near, stride = width + 5;
    const raster = Buffer.alloc((width - 1) * stride + width, inverted ? 0 : 255);
    for (let y = 0; y < dimension; y++) for (let x = 0; x < dimension; x++) {
      if (!modules[y * dimension + x]) continue;
      for (let dy = 0; dy < pitch; dy++) {
        const start = (near + y * pitch + dy) * stride + near + x * pitch;
        raster.fill(inverted ? 255 : 0, start, start + pitch);
      }
    }
    const args = {pixels: raster.toString('base64'), width, height: width, stride, budgetMs: 0, maxRegions: 32};
    const corners = [near, near, far, near, far, far, near, far];
    const sameBody = actual => [0, 2, 4, 6].every(i => [0, 2, 4, 6].some(j =>
      Math.hypot(actual[i] - corners[j], actual[i + 1] - corners[j + 1]) <= 5));
    const call = async (operation, selection = symbologies, regions) => {
      const timing = {execution, case_id, operation, selection: selection === symbologies ? 'han-xin-only' : 'previous-all'};
      const log = (event, now, clocks) => process.stderr.write(`${JSON.stringify({browser_selftest_timing: {
        ...timing, event, selftest_elapsed_ms: now - selftestStarted, ...clocks,
      }})}\n`);
      // Emit admission before awaiting Playwright so a watchdog leaves the in-flight call visible.
      const started = performance.now();
      log('start', started);
      // Bound each Unlimited request, not the combined cost of four different fixtures.
      const record = await bounded(page.evaluate(runRequest, {...args, operation, symbologies: selection, regions}),
        60000, `Han Xin browser selftest watchdog expired: ${case_id} ${operation} (${timing.selection})`);
      const result = dto(record, operation);
      const finished = performance.now();
      log('finish', finished, {wall_ms: finished - started, api_ms: result.elapsed_ms,
        browser_outer_ms: result.outer_elapsed_ms});
      return result;
    };
    const localized = await call('find_regions');
    if (!localized.complete || localized.regions.length !== 1 || !sameBody(localized.regions[0].corners)) {
      fail(`Han Xin localization differs from body truth: ${case_id}`);
    }
    const expected = {payload_bytes: [...Buffer.from(payload_hex, 'hex')], has_text: text !== null,
      version, level, mask, corrected_codewords: 0, gs1, eci_controls};
    const scan = await call('scan');
    const decoded = await call('decode_regions', symbologies, [{corners}]);
    for (const result of [scan, decoded]) {
      const [barcode] = result.barcodes;
      if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'HAN_XIN' ||
          barcode.text !== (text ?? '') || !sameBody(barcode.corners) ||
          canonical(barcode.han_xin_info) !== canonical(expected)) fail(`Han Xin result differs from writer truth: ${case_id}`);
    }
    if (decoded.localization_ms !== 0) fail('Han Xin supplied decoding performed localization');
    const previousAll = await call('scan', previousAllSelection);
    if (!previousAll.complete || previousAll.barcodes.some(b => b.symbology === 'HAN_XIN')) {
      fail('explicit previous-all selection enabled Han Xin');
    }
  }
  process.stderr.write('Han Xin selftest: raw11 scan, supplied decode and independent geometry passed\n');
}

/** Independent EAN-13 and extension modules, using the native consumer's 9X-gap control geometry. */
function eanUpcWitness(suffix, extra) {
  const primary = '10100011010100111010111101111010001001011001101010100001010000101000010111010010000101100110101';
  const pitch = 3, left = 320 - Math.floor(primary.length * pitch / 2), top = 180, bottom = 300, height = 480;
  const terminal = left + primary.length * pitch, addon = terminal + 9 * pitch;
  const right = addon + extra.length * pitch;
  const width = Math.max(640, right + 30), stride = width + 3;
  const pixels = Buffer.alloc((height - 1) * stride + width, 255);
  const paint = (bits, start, y0, y1) => {
    for (let y = y0; y < y1; y++) for (let i = 0; i < bits.length; i++) {
      if (bits[i] === '1') pixels.fill(0, y * stride + start + i * pitch, y * stride + start + (i + 1) * pitch);
    }
  };
  paint(primary, left, top, bottom);
  paint(extra, addon, top + 18, bottom - 12);
  const quad = x => [left, top, x, top, x, bottom, left, bottom];
  return {pixels: pixels.toString('base64'), width, height, stride, suffix,
    primary: quad(terminal), combined: quad(right)};
}

async function eanUpcSelfTest(page, execution, maxParticipants) {
  const fixtures = [eanUpcWitness('05', '10110001101010111001'),
    eanUpcWitness('00003', '10110001101010001101010100111010001101010100001')];
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for direct EAN/UPC exercise');
  const args = {fixtures, execution, maxParticipants};
  await bounded(worker.evaluate(exerciseEanUpc, {...args, direct: true}),
    60000, 'EAN/UPC direct browser selftest watchdog expired');
  await bounded(page.evaluate(exerciseEanUpc, {...args, direct: false}),
    60000, 'EAN/UPC worker browser selftest watchdog expired');
  process.stderr.write('EAN/UPC selftest: all five policies, primary-only supplied and geometry-only direct/worker calls passed\n');
}

async function exerciseEanUpc({fixtures, execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  const options = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(options) : await api.createWorkerScanner(options);
  const decoder = direct ? new api.RegionDecoder(options) : owner;
  const selected = supplement => ({symbologies: {enabled: ['EAN_UPC'], eanUpc: {subtypes: ['EAN_13'], supplement}}});
  const near = (actual, expected) => actual.length === 8 && [0, 2, 4, 6].every(i =>
    [0, 2, 4, 6].some(j => Math.hypot(actual[i] - expected[j], actual[i + 1] - expected[j + 1]) <= 7));
  let retained;
  try {
    for (const input of fixtures) {
      const args = [Uint8Array.from(atob(input.pixels), byte => byte.charCodeAt(0)), input.width, input.height, input.stride];
      const policies = ['IGNORE', 'READ_IF_FOUND', 'REQUIRE_2', 'REQUIRE_5', 'REQUIRE_2_OR_5'];
      for (const policy of policies) {
        const suffix = policy === 'IGNORE' ? null : input.suffix;
        const miss = policy === 'REQUIRE_2' && suffix.length !== 2 || policy === 'REQUIRE_5' && suffix.length !== 5;
        for (const operation of ['scan', 'decode_regions']) {
          const result = operation === 'scan' ? await owner.scanGray(...args, selected(policy))
            : await decoder.decodeRegionsGray(...args, [{corners: input.primary}], selected(policy));
          // A negative policy match can exhaust bounded fallback even with supplied
          // geometry. A positive match still has to complete with exact subtype evidence.
          const boundedMiss = miss && !result.complete && result.stopReason === 3;
          if (!(result.complete && result.stopReason === 0 || boundedMiss) ||
              result.barcodes.length !== (miss ? 0 : 1)) {
            throw new Error(`EAN-13+${input.suffix} ${policy} ${operation}: ` +
              `expected ${miss ? 0 : 1} barcodes, got ${result.barcodes.length} (stop ${result.stopReason})`);
          }
          if (miss) continue;
          const [barcode] = result.barcodes;
          if (barcode.symbology !== 'EAN_UPC' || barcode.text !== `4006381333931${suffix ?? ''}` ||
              barcode.eanUpcInfo?.subtype !== 'EAN_13' || barcode.eanUpcInfo.supplement !== suffix ||
              !near(barcode.corners, suffix === null ? input.primary : input.combined)) {
            throw new Error(`EAN-13+${input.suffix} ${policy} ${operation}: wrong exact text, metadata or geometry`);
          }
          if (suffix === '05') retained = barcode;
        }
      }
      const ignore = await owner.findRegionsGray(...args, selected('IGNORE'));
      const required = await owner.findRegionsGray(...args, selected('REQUIRE_5'));
      const visible = required.regions.some(({corners}) => {
        const x = (corners[0] + corners[2] + corners[4] + corners[6]) / 4;
        const y = (corners[1] + corners[3] + corners[5] + corners[7]) / 4;
        return x > input.primary[0] && x < input.primary[2] && y > input.primary[1] && y < input.primary[5];
      });
      if (!ignore.complete || !required.complete || 'barcodes' in required || !visible ||
          JSON.stringify(ignore.regions) !== JSON.stringify(required.regions)) {
        throw new Error(`EAN-13+${input.suffix}: policy changed geometry-only candidates or hid the primary`);
      }
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (retained?.eanUpcInfo.supplement !== '05' || retained.text !== '400638133393105') {
    throw new Error('retail record changed after later policy calls or closure');
  }
}

async function itfSelfTest(page, execution, maxParticipants) {
  const worker = page.workers().find(candidate => new URL(candidate.url()).pathname === '/worker-entry.mjs');
  if (!worker) fail('scanner worker is not observable for direct ITF exercise');
  await worker.evaluate(exerciseItf, {execution, maxParticipants, direct: true});
  await page.evaluate(exerciseItf, {execution, maxParticipants, direct: false});
}

async function exerciseItf({execution, maxParticipants, direct}) {
  const api = await import('/index.mjs');
  // Zint 2.15.0 backend/2of5.c: IATA framing and five bars/five narrow spaces per digit.
  const runs = '1111' + '1111313111'.repeat(2) + '3111111131' + '1131111131' + '3131111111' + '311';
  const pixels = new Uint8Array(640 * 480).fill(255);
  let right = 160;
  for (let index = 0; index < runs.length; index++) {
    const end = right + Number(runs[index]) * 4;
    if (index % 2 === 0) for (let y = 180; y < 300; y++) pixels.fill(0, y * 640 + right, y * 640 + end);
    right = end;
  }
  const args = [pixels, 640, 480, 640];
  const regions = [{corners: [160, 180, right, 180, right, 300, 160, 300]}];
  const selected = (subtypes = ['IATA_2_OF_5'], minLength = 5, maxLength = 5) =>
    ({symbologies: {enabled: ['ITF'], itf: {subtypes, minLength, maxLength}}});
  const picked = result => {
    const [barcode] = result.barcodes;
    if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'ITF' || barcode.text !== '00123' ||
        barcode.itfInfo?.subtype !== 'IATA_2_OF_5' || barcode.votes < 2 ||
        barcode.votes > barcode.scanlines || barcode.scanlines > 21) throw new Error('invalid counted IATA read');
    return barcode;
  };
  const options = {execution, maxParticipants};
  const owner = direct ? new api.Scanner(options) : await api.createWorkerScanner(options);
  const decoder = direct ? new api.RegionDecoder(options) : owner;
  let retained;
  try {
    retained = picked(await owner.scanGray(...args, selected()));
    picked(await decoder.decodeRegionsGray(...args, regions, selected()));
    const excluded = selected(['IATA_2_OF_5'], 0, 4);
    const blank = await owner.scanGray(...args, excluded);
    if (!blank.complete || blank.barcodes.length ||
        (await decoder.decodeRegionsGray(...args, regions, excluded)).barcodes.length) {
      throw new Error('ITF length bound did not exclude complete body');
    }
    const found = await owner.findRegionsGray(...args, selected());
    const stillFound = await owner.findRegionsGray(...args, excluded);
    if (!found.complete || !stillFound.complete || !found.regions.length || 'barcodes' in stillFound ||
        JSON.stringify(found.regions) !== JSON.stringify(stillFound.regions)) {
      throw new Error('ITF digit bounds changed localization geometry');
    }
    let rejected;
    try { await owner.scanGray(...args, {symbologies: {enabled: [], itf: {minLength: 5, maxLength: 4}}}); }
    catch (error) { rejected = api.classifyBarryError(error) === 'INVALID_ARGUMENT'; }
    if (!rejected) throw new Error('ITF inverted bounds accepted with family disabled');
    if (direct) picked(await owner.scanGray(...args, selected()));
    else {
      const hold = owner.scanGray(...args, {symbologies: {enabled: []}});
      const snapshot = selected();
      const read = owner.scanGray(...args, snapshot);
      snapshot.symbologies.itf.subtypes[0] = 'STANDARD';
      snapshot.symbologies.itf.minLength = 0;
      snapshot.symbologies.itf.maxLength = 4;
      await hold;
      picked(await read);
    }
  } finally {
    if (direct) decoder.close();
    await owner.close();
    if (globalThis.__barryTimings) globalThis.__barryTimings.length = 0;
  }
  if (retained.text !== '00123' || retained.itfInfo.subtype !== 'IATA_2_OF_5') {
    throw new Error('ITF snapshot changed after invalid options, reuse or closure');
  }
}

/** Explicit diagnostic path exercising real APIs/pixels, never ordinary startup.
 * It checks empty/positive/binary ownership, validation and close behavior without
 * passing any expected payload or filename hint into the decoder.
 */
async function selfTest(page, operation, execution, small) {
  await page.evaluate(async ({operation, execution, small}) => {
    const {classifyBarryError, createWorkerScanner, createWorkerRegionDecoder, workerProtocolVersion} = await import('/index.mjs');
    const owner = globalThis.__barryOwner;
    const pixels = new Uint8Array(35).fill(255);
    // Real public validation failures are recoverable; no fabricated result.
    const method = operation === 'find_regions' ? 'findRegionsGray' : 'scanGray';
    for (const bad of [-1, Number.MAX_SAFE_INTEGER + 1, true, NaN, 1.5]) {
      let rejected = false;
      try { await owner[method](pixels, 7, 5, 7, {budgetMs: bad}); }
      catch (error) { rejected = classifyBarryError(error) === 'INVALID_ARGUMENT'; }
      globalThis.__barryTimings.length = 0;
      if (!rejected) throw new Error('public options validation failed');
    }
    for (const symbologies of [{enabled: ['EAN_13']}, {enabled: [true]}, {enabled: ['PDF_417']}, {enabled: ['MICROPDF417']},
      {enabled: ['DOTCODE', 'DotCode']}, {enabled: [], eanUpc: {subtypes: ['EAN_UPC']}},
      {enabled: [], eanUpc: {supplement: 2}}, {enabled: [], qr: {subtypes: ['QR_CODE']}},
      {enabled: [], pdf417: {subtypes: ['COMPACT']}}, {enabled: [], dataBar: {subtypes: ['STACKED_UNSPECIFIED']}},
      ['EAN_UPC']]) {
      let rejected = false;
      try { await owner[method](pixels, 7, 5, 7, {symbologies}); }
      catch (error) { rejected = classifyBarryError(error) === 'INVALID_ARGUMENT'; }
      globalThis.__barryTimings.length = 0;
      if (!rejected) throw new Error('whole-call supported-set validation failed');
    }
    for (const dimensions of [[true, 5, 7], [7.5, 5, 7], [7, NaN, 7], [7, 5, false], [7, 5, 6]]) {
      let rejected = false;
      try { await owner[method](pixels, ...dimensions); }
      catch (error) { rejected = classifyBarryError(error) === 'INVALID_ARGUMENT'; }
      globalThis.__barryTimings.length = 0;
      if (!rejected) throw new Error('public image validation failed');
    }
    // Independent public-consumer EAN fixture: no decoder tables or expected
    // values are supplied to the scanner, only these rendered raw pixels.
    const bits = ['101', '0001101', '0100111', '0101111', '0111101', '0001001', '0110011',
      '01010', '1000010', '1000010', '1000010', '1110100', '1000010', '1100110', '101'].join('');
    const body = new Uint8Array(640 * 480).fill(255);
    const left = 320 - Math.floor(bits.length * 3 / 2), right = left + bits.length * 3;
    for (let y = 180; y < 300; y++) for (let i = 0; i < bits.length; i++) {
      if (bits[i] === '1') body.fill(0, y * 640 + left + i * 3, y * 640 + left + i * 3 + 3);
    }
    const deadline = await owner[method](body, 640, 480, 640, {budgetMs: 1});
    globalThis.__barryTimings.length = 0;
    if (deadline.complete || deadline.stopReason !== 1) throw new Error('deadline selftest failed');
    const positive = await owner[method](body, 640, 480, 640, {budgetMs: 0});
    globalThis.__barryTimings.length = 0;
    if (!positive.complete || (operation === 'find_regions' ? positive.regions.length === 0
      : !positive.barcodes.some(barcode => barcode.symbology === 'EAN_UPC' &&
          barcode.eanUpcInfo.subtype === 'EAN_13' && barcode.text === '4006381333931'))) {
      throw new Error('positive public browser selftest failed');
    }
    for (const budgetMs of [5000, Number.MAX_SAFE_INTEGER]) {
      const none = await owner[method](body, 640, 480, 640, {budgetMs, symbologies: {enabled: []}});
      globalThis.__barryTimings.length = 0;
      if (!none.complete || (none.regions ?? none.barcodes).length ||
          none.execution.participantsUsed !== 0 || none.execution.peakParticipants !== 0) {
        throw new Error('empty selection must validate without search or a finite budget ceiling');
      }
    }
    const selected = await owner.scanGray(body, 640, 480, 640,
      {budgetMs: 5000, symbologies: {enabled: ['EAN_UPC'], eanUpc: {subtypes: ['EAN_13', 'EAN_13']}}});
    globalThis.__barryTimings.length = 0;
    if (!selected.complete || selected.barcodes.length !== 1 ||
        selected.barcodes[0].symbology !== 'EAN_UPC' || selected.barcodes[0].text !== '4006381333931' ||
        selected.execution.participantsUsed > selected.execution.participantLimit ||
        selected.execution.peakParticipants > selected.execution.participantsUsed) {
      throw new Error('selected finite >1000ms scan or actual execution facts failed');
    }
    const excluded = await owner.scanGray(body, 640, 480, 640, {symbologies: {enabled: ['QR_CODE']}});
    globalThis.__barryTimings.length = 0;
    if (!excluded.complete || excluded.barcodes.length) throw new Error('disabled linear family was searched');
    const supplied = await owner.decodeRegionsGray(body, 640, 480, 640,
      [{corners: [left, 180, right, 180, right, 300, left, 300]}], {budgetMs: 0});
    globalThis.__barryTimings.length = 0;
    if (!supplied.complete || supplied.localizationMs !== 0 ||
        !supplied.barcodes.some(barcode => barcode.text === '4006381333931')) throw new Error('positive supplied selftest failed');
    for (const bad of [0, 5000]) {
      let rejected = false;
      try { await owner.decodeRegionsGray(body, 640, 480, 640, [], bad); }
      catch (error) { rejected = classifyBarryError(error) === 'INVALID_ARGUMENT'; }
      globalThis.__barryTimings.length = 0;
      if (!rejected) throw new Error('obsolete positional decode budget was accepted');
    }
    let invalidEmptyRejected = false;
    try {
      await owner.decodeRegionsGray(pixels, 7, 5, 7, [{corners: [0, 0, 0, 0, 0, 0, 0, 0]}],
        {budgetMs: 5000, symbologies: {enabled: []}});
    } catch (error) { invalidEmptyRejected = classifyBarryError(error) === 'INVALID_ARGUMENT'; }
    globalThis.__barryTimings.length = 0;
    if (!invalidEmptyRejected) throw new Error('empty selection skipped geometry validation');
    const positiveSnapshot = JSON.stringify(positive);
    // Minimal last-row padding, both geometry-only and zero supplied decoding.
    const padded = new Uint8Array(9 * 4 + 7).fill(255);
    const localized = await owner.findRegionsGray(padded, 7, 5, 9);
    globalThis.__barryTimings.length = 0;
    if (!localized.complete || localized.regions.length) throw new Error('blank localization selftest failed');
    const empty = await owner.decodeRegionsGray(padded, 7, 5, 9, [], {budgetMs: 0});
    globalThis.__barryTimings.length = 0;
    if (!empty.complete || empty.barcodes.length || empty.localizationMs !== 0) throw new Error('empty supplied selftest failed');
    const retained = JSON.stringify(empty);
    const closeAndCheck = async () => {
      await owner.close();
      await owner.close();
      let rejected = false;
      try { await owner.scanGray(pixels, 7, 5, 7); } catch (error) { rejected = classifyBarryError(error) === 'CLOSED'; }
      if (!rejected || JSON.stringify(empty) !== retained || JSON.stringify(positive) !== positiveSnapshot) {
        throw new Error('closed public owner selftest failed');
      }
    };
    if (small) {
      await closeAndCheck();
      return;
    }
    const stale = {type: 'result', session: 'foreign-stale-session', requestId: -1, operation: 'scanGray'};
    const pending = owner.scanGray(padded, 7, 5, 9, {budgetMs: 0, maxRegions: 32});
    globalThis.__barryWorkers[0].dispatchEvent(new MessageEvent('message', {data: stale}));
    const active = globalThis.__barryWorkers[0].__barryExpected;
    globalThis.__barryWorkers[0].dispatchEvent(new MessageEvent('message',
      {data: {...stale, session: active.session, requestId: active.requestId - 1}}));
    const scanned = await pending;
    globalThis.__barryTimings.length = 0;
    if (!scanned.complete || scanned.barcodes.length || JSON.stringify(empty) !== retained) throw new Error('blank scan/owned reuse selftest failed');

    // Literal independent Zint 2.15.0 grids, in the Rust corpus's hex format.
    // Render a padded-stride image with no trailing row padding, then pass only
    // pixels/options (and geometric corners for supplied decode) to the owners.
    const fixture = (side, hex) => {
      const pitch = 8, left = 24, top = 32, right = left + side * pitch, bottom = top + side * pitch;
      const width = right + 24, height = bottom + 24, stride = width + 5;
      const gray = new Uint8Array((height - 1) * stride + width).fill(255);
      for (let i = 0; i < side * side; i++) {
        if (!(parseInt(hex[i >> 2], 16) & (8 >> (i & 3)))) continue;
        const x = left + (i % side) * pitch, y = top + Math.floor(i / side) * pitch;
        for (let dy = 0; dy < pitch; dy++) gray.fill(0, (y + dy) * stride + x, (y + dy) * stride + x + pitch);
      }
      return {args: [gray, width, height, stride], quad: {corners: [left, top, right, top, right, bottom, left, bottom]}};
    };
    const compact = fixture(15, '042da353c22dffe1012afac5161aaf345cefac407effec525bc0f1910');
    const full = fixture(19, '083624b8a1c002dfffc100136ffaed0143afadf5158aaaa854546afabf4050affa5c0066fffd8d38558c493c788');
    // Full-Range layer 4 encodes the four-byte binary witness repeated 12 times.
    const longBinary = fixture(31, 'f80463c1f406f7a2c04a3c00405f7a0938024803b322d44fcc35c91f3cc2640cc60217a5fffdcf9d0019f626ffbeecc5016101aafaeed0351579aaaaaaaa45d4563f93afaabf434057601affa3e7340074164ffffa0c429a6818f59010072a02202f7a0f005e310e89a02fbd27200f188f7a217bde3200f18');
    const utf8 = fixture(15, '1c1c4e50c23bffd10162fa1517baad34596fa94060ffe4527b3d71238');
    const segmented = fixture(27, '350f0a2403622017c92d2f85901016198e7a6e78151bd5026deb9769f3201afffef34901f054afab531517e0a0aa83f4145a2db2fb9687c07ee9cffcd010ea7e8b7733612cc17458ba54ca96fbdbbff2bf968a919189507cbb38010');
    const gs1 = fixture(27, '2c8ca587a1bf8008b964b84183c2cf25ae0cf4644687b68f72cdf6e9f2ab839ffd195901b249efbb270d1436d4aad6f4d454c1e2faa8db40634a2ffe46601c6900484c57d08ececa0f65d218ce116a6f251f4865e4c7cdd01a613e8');
    const reader = fixture(19, '083624b8a1c082dfffc100132ffae50143afadd5158aaaa854547afafd4050effa540066fffd8092558c493c788');
    const append = fixture(27, 'fb09551082982b3d4a747f5c312756944c32647c0f852c5537e88891f2a0553ffc282501dcdf6fbfce4d1569d8aadfe2d455ea42fa369640632bcffd3c301c381bea1fd54990c7b226f26d62e3914437676a56100d0df55a16b34f0');
    const damaged = fixture(15, '21593e81c1b5ffc90116fbed166aaed45e2fb5c056ffd4f63abebe720');
    const rune = fixture(11, 'e03fff012fad14aab45afbc06ffc2e0');
    const selectedAztec = {symbologies: {enabled: ['AZTEC']}};
    const call = async (name, ...args) => {
      const result = await owner[name](...args);
      globalThis.__barryTimings.length = 0;
      if (!result.complete) throw new Error(`Aztec ${name} unexpectedly stopped (${result.stopReason})`);
      return result;
    };
    const sameBytes = (actual, expected) => actual instanceof Uint8Array && actual.length === expected.length &&
      expected.every((byte, i) => actual[i] === byte);
    const hasBody = (actual, expected) => actual.length === 8 && [0, 2, 4, 6].every(i =>
      [0, 2, 4, 6].some(j => Math.hypot(actual[i] - expected[j], actual[i + 1] - expected[j + 1]) <= 5));
    const readAztec = (result, input, isCompact, layers, bytes, text,
      {eci = [], sequence = [-1, 0, []], gs1 = false, readerInitialization = false} = {}) => {
      const barcode = result.barcodes[0], info = barcode?.aztecInfo;
      if (!result.complete || result.barcodes.length !== 1 || barcode.symbology !== 'AZTEC' ||
          barcode.text !== (text ?? '') || barcode.votes !== 1 || barcode.scanlines !== 0 ||
          barcode.qrInfo !== null || barcode.dataMatrixInfo !== null || barcode.pdf417Info !== null ||
          !hasBody(barcode.corners, input.quad.corners) ||
          !info || info.hasText !== (text !== null) || info.compact !== isCompact || info.layers !== layers ||
          !sameBytes(info.payloadBytes, bytes) || info.dataCodewords < 1 || info.correctedCodewords ||
          info.modeCorrectedCodewords || info.gs1 !== gs1 || info.readerInitialization !== readerInitialization ||
          info.eciControls.length !== eci.length || !eci.every(([offset, assignment], i) =>
            info.eciControls[i].offset === offset && info.eciControls[i].assignment === assignment) ||
          info.sequenceIndex !== sequence[0] || info.sequenceCount !== sequence[1] ||
          !sameBytes(info.sequenceIdBytes, sequence[2])) throw new Error('Aztec public result differs from independent truth');
      return info;
    };
    const binaryBytes = [0, 255, 65, 0], textBytes = [...new TextEncoder().encode('BARRY42')];
    const binaryResult = readAztec(await call('scanGray', ...compact.args), compact, true, 1, binaryBytes, null);
    const longBytes = Array.from({length: 48}, (_, i) => binaryBytes[i % 4]);
    const longResult = readAztec(await call('scanGray', ...longBinary.args, selectedAztec),
      longBinary, false, 4, longBytes, null);
    readAztec(await call('scanGray', ...full.args, selectedAztec), full, false, 1, textBytes, 'BARRY42');
    const fullResult = await call('decodeRegionsGray', ...full.args, [full.quad], selectedAztec);
    readAztec(fullResult, full, false, 1, textBytes, 'BARRY42');
    if (fullResult.localizationMs !== 0) throw new Error('supplied Aztec decode performed localization');
    readAztec(await call('scanGray', ...utf8.args, selectedAztec), utf8, true, 1, [195, 169], 'é', {eci: [[0, 26]]});
    readAztec(await call('scanGray', ...segmented.args, selectedAztec), segmented, true, 4, [233, 195, 177, 88],
      'éñX', {eci: [[0, 3], [1, 26], [3, 3]]});
    const gs1Text = '10LOT\x1d21SER';
    readAztec(await call('scanGray', ...gs1.args, selectedAztec), gs1, true, 4,
      [...new TextEncoder().encode(gs1Text)], gs1Text, {gs1: true});
    readAztec(await call('scanGray', ...reader.args, selectedAztec), reader, false, 1, textBytes,
      'BARRY42', {readerInitialization: true});
    const appendResult = readAztec(await call('scanGray', ...append.args, selectedAztec),
      append, true, 4, textBytes, 'BARRY42', {sequence: [1, 4, [73, 68, 52, 50]]});
    if ((await call('scanGray', ...compact.args, {
      symbologies: {enabled: owner.supportedSymbologies.filter(name => name !== 'AZTEC')}
    })).barcodes.length) throw new Error('explicit pre-Aztec subset searched for Aztec');
    for (const input of [compact, full, damaged]) {
      const found = await call('findRegionsGray', ...input.args, selectedAztec);
      if (!found.regions.some(region => hasBody(region.corners, input.quad.corners))) {
        throw new Error('Aztec mode/finder did not localize the whole symbol body');
      }
    }
    for (const input of [damaged, rune]) {
      if ((await call('scanGray', ...input.args, selectedAztec)).barcodes.length ||
          (await call('decodeRegionsGray', ...input.args, [input.quad], selectedAztec)).barcodes.length) {
        throw new Error('uncorrectable Aztec payload or Rune decoded');
      }
    }
    if (!(await call('scanGray', body, 640, 480, 640, {symbologies: {enabled: ['EAN_UPC']}}))
      .barcodes.some(barcode => barcode.symbology === 'EAN_UPC' && barcode.aztecInfo === null)) {
      throw new Error('Aztec reuse leaked details into another format');
    }
    const mixed = new Uint8Array(body);
    const [compactPixels, compactWidth, compactHeight, compactStride] = compact.args;
    for (let y = 0; y < compactHeight; y++) {
      mixed.set(compactPixels.subarray(y * compactStride, y * compactStride + compactWidth), y * 640);
    }
    const mixedResult = await call('scanGray', mixed, 640, 480, 640);
    if (mixedResult.barcodes.length !== 2 ||
        !mixedResult.barcodes.some(barcode => barcode.symbology === 'EAN_UPC' && barcode.text === '4006381333931')) {
      throw new Error('Aztec and linear detection did not coexist');
    }
    readAztec({...mixedResult, barcodes: mixedResult.barcodes.filter(barcode => barcode.symbology === 'AZTEC')},
      compact, true, 1, binaryBytes, null);

    if (execution === 'serial') {
      const api = await import('/index.mjs');
      await api.default({execution});
      const direct = new api.Scanner();
      try {
        const bytes = readAztec(direct.scanGray(...longBinary.args, selectedAztec),
          longBinary, false, 4, longBytes, null).payloadBytes;
        const {wasmMemory} = await import('/serial/barry_wasm.js');
        const memory = wasmMemory();
        if (bytes.buffer === memory.buffer) throw new Error('Aztec result used a borrowed Wasm view');
        memory.grow(1);
        readAztec(direct.scanGray(...utf8.args, selectedAztec), utf8, true, 1, [195, 169], 'é', {eci: [[0, 26]]});
        if (!sameBytes(bytes, longBytes)) throw new Error('Aztec result did not survive Wasm memory growth');
      } finally { direct.close(); }
    }
    // A separate public async owner exercises the invocation-domain contract;
    // the process qualification owner above deliberately measures direct calls.
    const decoder = await createWorkerRegionDecoder({execution, maxParticipants: owner.execution.participantLimit});
    const decoderPeer = globalThis.__barryWorkers.at(-1);
    let retainedBytes;
    try {
      const ready = decoderPeer.__barryReady;
      if (ready?.profile !== 'regions' || ready.version !== workerProtocolVersion || decoder.status !== 'open' ||
          'scanGray' in decoder || 'findRegionsGray' in decoder ||
          decoder.execution.participantLimit !== owner.execution.participantLimit || !decoder.supportedSymbologies.includes('AZTEC')) {
        throw new Error('unexpected supplied-only worker readiness or surface');
      }
      const invalid = await decoder.decodeRegionsGray(...compact.args, [{corners: [0, 0, 1, 1, 0, 1, 1, 0]}])
        .then(() => null, error => classifyBarryError(error));
      if (invalid !== 'INVALID_ARGUMENT' || decoder.status !== 'open') throw new Error('supplied-only validation poisoned owner');
      const result = await decoder.decodeRegionsGray(...compact.args, [
        {corners: [-4, 0, 2, 0, 2, 2, -4, 2]}, {corners: compact.quad.corners},
      ], selectedAztec);
      retainedBytes = readAztec(result, compact, true, 1, binaryBytes, null).payloadBytes;
      if (result.localizationMs !== 0 || !decoder.lastTransport || !decoder.initializationTransport) {
        throw new Error('supplied-only decode performed localization or lost transport facts');
      }
    } finally {
      await decoder.close();
      globalThis.__barryTimings.length = 0;
    }
    if (!decoderPeer.__barryCloseAck || decoder.status !== 'closed' || !sameBytes(retainedBytes, binaryBytes)) {
      throw new Error('supplied-only close acknowledgement or byte retention failed');
    }
    const asyncOwner = await createWorkerScanner({execution, maxParticipants: owner.execution.participantLimit});
    try {
      const asyncBinary = await asyncOwner.scanGray(...compact.args, selectedAztec);
      readAztec(asyncBinary, compact, true, 1, binaryBytes, null);
      globalThis.__barryTimings.length = 0;
      const first = asyncOwner.scanGray(padded, 7, 5, 9, {symbologies: {enabled: []}});
      const queued = asyncOwner.scanGray(body, 640, 480, 640, {budgetMs: 1, symbologies: {enabled: ['EAN_UPC']}});
      let touched = false;
      let overflow = false;
      try {
        await asyncOwner.scanGray(pixels, 7, 5, 7, {get budgetMs() { touched = true; return 0; }});
      } catch (error) { overflow = classifyBarryError(error) === 'QUEUE_FULL'; }
      if (!overflow || touched) throw new Error('async overflow did not reject before snapshot');
      const waitUntil = performance.now() + 5;
      while (performance.now() < waitUntil) { /* Consume the original queued duration in the parent. */ }
      await first;
      const expired = await queued;
      if (expired.stopReason !== 1 || expired.complete || expired.barcodes.length ||
          expired.elapsedMs < 1 || expired.execution.participantsUsed !== 0) {
        throw new Error('queued expiry restarted its deadline or admitted search');
      }
      const validationHold = asyncOwner.scanGray(padded, 7, 5, 9, {symbologies: {enabled: []}});
      const invalidQueued = asyncOwner.scanGray(pixels, 0, 5, 7, {budgetMs: 1, symbologies: {enabled: []}})
        .then(() => false, error => classifyBarryError(error) === 'INVALID_ARGUMENT');
      const invalidUntil = performance.now() + 5;
      while (performance.now() < invalidUntil) { /* Expiry must not bypass argument validation. */ }
      await validationHold;
      if (!await invalidQueued) throw new Error('expired queued call skipped validation');
      const held = asyncOwner.scanGray(padded, 7, 5, 9, {symbologies: {enabled: []}});
      const snapshot = new Uint8Array(body);
      const selection = {enabled: ['EAN_UPC'], eanUpc: {subtypes: ['EAN_13'], supplement: 'READ_IF_FOUND'}};
      const accepted = asyncOwner.scanGray(snapshot, 640, 480, 640, {budgetMs: 5000, symbologies: selection});
      snapshot.fill(255);
      selection.enabled[0] = 'QR_CODE';
      selection.eanUpc.subtypes[0] = 'UPC_E';
      selection.eanUpc.supplement = 'REQUIRE_2';
      const draining = asyncOwner.close();
      await held;
      const owned = await accepted;
      await draining;
      if (!owned.complete || owned.barcodes.length !== 1 || owned.barcodes[0].text !== '4006381333931') {
        throw new Error('async snapshot/owned close-drain contract failed');
      }
    } finally {
      await asyncOwner.close();
      globalThis.__barryTimings.length = 0;
    }
    await closeAndCheck();
    if (!sameBytes(binaryResult.payloadBytes, binaryBytes) ||
        !sameBytes(longResult.payloadBytes, longBytes) ||
        !sameBytes(appendResult.sequenceIdBytes, [73, 68, 52, 50])) {
      throw new Error('Aztec counted bytes or append ID changed after reuse and close');
    }
  }, {operation, execution, small});
}

export {request as parseRequest, dto as protocolDTO, normalizeArguments, processTable, descendants,
  validateNodeVersion, validateHostReceipt, nodeFacts, authenticateRuntimePins};

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  try {
    const argv = process.argv.slice(2);
    if (argv.length === 1 && ['--runtime-metadata', '--record-runtime-metadata'].includes(argv[0])) {
      process.stdout.write(`${JSON.stringify(await runtimeMetadata(argv[0] === '--record-runtime-metadata'))}\n`);
    } else await main(options(argv));
  }
  catch (error) { process.stderr.write(`${error?.stack || error}\n`); process.exit(1); }
}
