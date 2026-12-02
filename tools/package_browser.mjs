#!/usr/bin/env node
// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/**
 * Offline build-time assembly, not a second compilation graph. Authenticate
 * generated glue, the exact upstream Rayon shim and dependency notices before
 * reserving a fresh output. Only that one shim is redirected to Barry's
 * lifecycle adapter; Wasm bytes and recognition code remain unchanged. The
 * shipped ESM closure has no Node/esbuild dependency and keeps both modes
 * explicitly addressable, never falling back between artifacts.
 */
import {createHash} from 'node:crypto';
import {lstat, readFile, readdir, mkdir, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const upstreamHash = '9801503f464f848c6c7405462fca9a5c721556904c5fee5ee0afcb0887ea1b7f';
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const help = 'Usage: node tools/package_browser.mjs --serial-dir DIR --threads-dir DIR --output DIR --notices-manifest FILE';
const interfaceMembers = ['index.mjs', 'index.d.ts', 'worker-client.mjs', 'worker-entry.mjs',
  'frame-input.mjs', 'barry-error.mjs', 'databar-result.mjs', 'dotcode-result.mjs',
  'symbology-selection.mjs', 'thread-pool.mjs', 'rayon-helper.mjs'];

/** Parse exactly four explicit inputs; refuse implicit output/search destinations. */
function argumentsFor(argv) {
  const options = {};
  for (let index = 0; index < argv.length; index += 2) {
    const key = argv[index];
    if (!['--serial-dir', '--threads-dir', '--output', '--notices-manifest'].includes(key) ||
        options[key] || !argv[index + 1] || argv[index + 1].startsWith('--')) throw new Error(help);
    options[key] = path.resolve(argv[index + 1]);
  }
  if (Object.keys(options).length !== 4) throw new Error(help);
  return options;
}

/** Reject symlinks in every path component before trusting build/notice inputs. */
async function noSymlinks(location) {
  const absolute = path.resolve(location);
  const parsed = path.parse(absolute);
  let current = parsed.root;
  for (const part of absolute.slice(parsed.root.length).split(path.sep).filter(Boolean)) {
    current = path.join(current, part);
    const info = await lstat(current);
    if (info.isSymbolicLink()) throw new Error(`symlink is not permitted: ${current}`);
  }
  return lstat(absolute);
}

/** Read authenticated regular-file candidates; callers bind their expected hashes. */
async function bytes(location) {
  if (!(await noSymlinks(location)).isFile()) throw new Error(`expected regular file: ${location}`);
  return readFile(location);
}

/** Notice members are portable relative names and cannot escape the package. */
function destinationPath(value) {
  if (typeof value !== 'string' || !value || value.includes('\\') || value.includes('\0') ||
      value.startsWith('/') || value.split('/').some(part => !part || part === '.' || part === '..') ||
      /^[A-Za-z]:/.test(value)) throw new Error(`invalid notice destination: ${value}`);
  return value;
}

/** Enumerate the complete source closure, rejecting links/devices/unclassified files. */
async function inventory(directory) {
  if (!(await noSymlinks(directory)).isDirectory()) throw new Error(`expected directory: ${directory}`);
  const result = [];
  for (const entry of await readdir(directory, {withFileTypes: true})) {
    const location = path.join(directory, entry.name);
    if (entry.isSymbolicLink()) throw new Error(`symlink is not permitted: ${location}`);
    if (entry.isDirectory()) result.push(...await inventory(location));
    else if (entry.isFile()) result.push(location);
    else throw new Error(`unsupported build input: ${location}`);
  }
  return result;
}

/** Authenticate upstream notice bytes and prevent collisions with runnable members. */
async function notices(manifestPath) {
  const manifest = JSON.parse(await bytes(manifestPath));
  if (!manifest || !Array.isArray(manifest.files) || manifest.files.length === 0) {
    throw new Error('notice manifest must contain a nonempty files array');
  }
  const files = new Map();
  const sourceHashes = new Set();
  for (const entry of manifest.files) {
    if (!entry || typeof entry.source !== 'string' || !/^[a-f0-9]{64}$/.test(entry.sha256)) {
      throw new Error('invalid notice manifest entry');
    }
    const destination = destinationPath(entry.destination);
    if (['serial', 'threads'].includes(destination.split('/')[0]) ||
        [...interfaceMembers, 'package.json', 'NOTICE-MANIFEST.json',
          'THIRD-PARTY-NOTICES.md', 'LICENSE-ASSETS.json', 'README.md'].some(
          reserved => destination === reserved || destination.startsWith(`${reserved}/`))) {
      throw new Error(`notice destination conflicts with package artifact: ${destination}`);
    }
    if (files.has(destination) || [...files.keys()].some(existing =>
      existing.startsWith(`${destination}/`) || destination.startsWith(`${existing}/`))) {
      throw new Error(`duplicate/conflicting notice destination: ${destination}`);
    }
    const source = path.resolve(path.dirname(manifestPath), entry.source);
    const content = await bytes(source);
    if (sha256(content) !== entry.sha256) throw new Error(`notice hash mismatch: ${source}`);
    files.set(destination, content);
    sourceHashes.add(entry.sha256);
  }
  for (const name of ['LICENSE-Code128', 'NOTICE-Code128', 'NOTICE-LinearFormats',
    'NOTICE-MaxiCode', 'NOTICE-PDF417', 'NOTICE-DotCode', 'NOTICE-HanXin']) {
    if (!sourceHashes.has(sha256(await bytes(path.join(root, 'src/rust', name))))) {
      throw new Error(`notice manifest omits Barry core ${name}`);
    }
  }
  const registry = path.join(process.env.CARGO_HOME || path.join(root, '.tools/cargo'), 'registry/src');
  let pluginLicense;
  for (const directory of await readdir(registry)) {
    const candidate = path.join(registry, directory, 'wasm-bindgen-rayon-1.3.0/LICENSE');
    try { pluginLicense = await bytes(candidate); break; }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  if (!pluginLicense || !sourceHashes.has(sha256(pluginLicense))) {
    throw new Error('notice manifest omits wasm-bindgen-rayon 1.3.0 LICENSE');
  }
  const license = await bytes(path.join(root, 'LICENSE'));
  if (files.has('LICENSE') && !files.get('LICENSE').equals(license)) {
    throw new Error('notice manifest conflicts with project MIT LICENSE');
  }
  files.set('LICENSE', license);
  // The root summary/index describe license boundaries, not additional grants.
  // Actual linked dependency texts remain authenticated by the input manifest.
  for (const name of ['THIRD-PARTY-NOTICES.md', 'LICENSE-ASSETS.json']) {
    files.set(name, await bytes(path.join(root, name)));
  }
  return files;
}

/**
 * Bundle generated glue while retaining Wasm byte identity. The sole permitted
 * resolver rewrite is the authenticated no-bundler Rayon worker shim.
 * @param {string} directory Prepared serial/threaded wasm-bindgen output.
 * @param {boolean} threaded Whether exactly one known Rayon shim is required.
 * @param {object} esbuild Pinned build-time esbuild module, never shipped.
 * @returns {Promise<object>} Complete generated members plus upstream notice source.
 */
async function bundle(directory, threaded, esbuild) {
  const members = await inventory(directory);
  const entry = path.join(directory, 'barry_wasm.js');
  const glue = (await bytes(entry)).toString('utf8');
  const wasm = await bytes(path.join(directory, 'barry_wasm_bg.wasm'));
  if (!wasm.subarray(0, 8).equals(Buffer.from([0, 97, 115, 109, 1, 0, 0, 0]))) {
    throw new Error(`invalid WebAssembly module: ${directory}`);
  }
  if (/export\s+(?:async\s+)?function\s+\w*(?:test_trap|force_trap|probe)\w*/i.test(glue)) {
    throw new Error('test/probe exports are not permitted in browser products');
  }
  // The private handshake name ties the generated glue to the binary's export
  // as well as the facade. Stale glue must not call changed positional methods.
  if (!/export\s+function\s+ownerProfileProtocolVersion13\s*\(/u.test(glue)) {
    throw new Error(`missing worker13 owner-profile handshake in generated glue: ${directory}`);
  }
  const helpers = members.filter(member => /[/\\]workerHelpers[^/\\]*\.js$/.test(member));
  const imports = [...glue.matchAll(/import\s*\{\s*startWorkers\s*\}\s*from\s*['"]([^'"]+)['"]/g)];
  let helperPath = null;
  if (threaded) {
    if (helpers.length !== 1 || imports.length !== 1 ||
        !/^\.\/snippets\/wasm-bindgen-rayon-[a-f0-9]+\/src\/workerHelpers\.no-bundler\.js$/.test(imports[0][1])) {
      throw new Error('unexpected wasm-bindgen-rayon 1.3.0 no-bundler shim shape');
    }
    helperPath = path.resolve(directory, imports[0][1]);
    if (helpers[0] !== helperPath || sha256(await bytes(helperPath)) !== upstreamHash) {
      throw new Error('unexpected wasm-bindgen-rayon 1.3.0 shim hash');
    }
    for (const name of ['initializeClock', 'wbg_rayon_start_worker']) {
      if (!new RegExp(`export\\s+(?:async\\s+)?function\\s+${name}\\s*\\(`).test(glue)) {
        throw new Error(`threaded adapter is missing ${name}`);
      }
    }
  } else if (helpers.length || imports.length) {
    throw new Error('serial artifact unexpectedly depends on Rayon workers');
  }
  let aliases = 0;
  const built = await esbuild.build({
    absWorkingDir: root, entryPoints: [entry], outfile: path.join(directory, 'barry_wasm.js'),
    bundle: true, write: false, format: 'esm', platform: 'browser', target: 'es2022',
    legalComments: 'inline', metafile: true, logLevel: 'silent',
    plugins: [{name: 'owned-barry-rayon', setup(build) {
      build.onResolve({filter: /workerHelpers/}, args => {
        if (!threaded || path.resolve(args.resolveDir, args.path) !== helperPath ||
            path.resolve(args.importer) !== entry) throw new Error('unexpected Rayon helper import');
        aliases++;
        return {path: '../thread-pool.mjs', external: true};
      });
    }}]
  });
  if (aliases !== (threaded ? 1 : 0)) throw new Error('Rayon helper resolver did not match exactly once');
  if (built.outputFiles.length !== 1) throw new Error('unexpected esbuild artifact count');
  for (const member of Object.keys(built.metafile.inputs)) {
    if (path.relative(directory, path.resolve(root, member)).startsWith('..')) {
      throw new Error(`generated glue escapes prepared artifact directory: ${member}`);
    }
  }
  const result = new Map([
    ['barry_wasm.js', built.outputFiles[0].contents], ['barry_wasm_bg.wasm', wasm]
  ]);
  for (const name of ['barry_wasm.d.ts', 'barry_wasm_bg.wasm.d.ts']) {
    result.set(name, await bytes(path.join(directory, name)));
  }
  return {files: result, helperSource: helperPath ? await bytes(helperPath) : null};
}

/** Document this exact runnable closure, including when packed without the meta-build. */
export function readme(metadata, runnable) {
  return Buffer.from(`# ${metadata.name} ${metadata.version} — Barry for browsers

Serve this entire ESM package over HTTPS or loopback HTTP. The browser needs
ES modules, module workers and standard WebAssembly SIMD (\`simd128\`). Node 20+
and npm are packaging tools, not scanner runtime dependencies.

## Open one worker, scan a frame, close

On a page served next to this package's \`index.mjs\`, use a serial worker to
keep recognition off the UI thread without cross-origin isolation:

\`\`\`js
import {createWorkerScanner, LocalizationStop} from './index.mjs';
const owner = await createWorkerScanner({execution: 'serial'});
try {
  const gray = new Uint8Array([255, 255, 255, 255]); // a blank 2×2 frame
  const result = await owner.scanGray(gray, 2, 2, 2, {budgetMs: 500});
  for (const barcode of result.barcodes) {
    const exact = barcode.dataMatrixInfo ?? barcode.pdf417Info ?? barcode.aztecInfo ??
      barcode.maxicodeInfo ?? barcode.dotcodeInfo;
    console.log(barcode.symbology, exact?.hasText === false ? null : barcode.text, exact?.payloadBytes);
  }
  console.log('records:', result.barcodes.length, 'complete:', result.complete,
    'deadline:', result.stopReason === LocalizationStop.DEADLINE);
} finally { await owner.close(); }
\`\`\`

Reuse the owner across frames. A completed empty call is not proof of absence;
a partial call may contain committed reads. Available text can be the empty
string. Unavailable text does not discard counted bytes. QR text is not
original QR segment bytes. For external detections,
\`await createWorkerRegionDecoder({execution: 'serial'})\` constructs only a
supplied-region decoder. Pass four perimeter corners in submitted-frame pixels
per proposal, not dummy bounds. Separate Find and Decode calls have separate
budgets; returned reads are not positional matches to the proposals.

This product uses options ${metadata.barry.optionsContractVersion}, worker/helper
protocol ${metadata.barry.workerProtocolVersion} and capability mask ${metadata.barry.supportedSymbologies}.
Upgrade the whole tree together. Omit \`symbologies\` for all thirteen families:
CODE_128, CODE_39, CODE_93, QR_CODE, DATA_MATRIX, PDF417, AZTEC, MAXICODE,
GS1_DATABAR, DOTCODE, EAN_UPC, ITF, HAN_XIN. Explicit \`enabled: []\` searches none.
For only the Micro subtype of PDF417 use:

\`\`\`json
{"symbologies":{"enabled":["PDF417"],"pdf417":{"subtypes":["MICROPDF417"]}}}
\`\`\`

Call \`validateScanOptions('scanGray', options)\` for external configuration
before opening an owner. Switch on \`classifyBarryError(error)\`: INVALID_ARGUMENT
means fix the input and reuse the owner; QUEUE_FULL means defer or drop a
preview; INITIALIZATION_FAILED means repair the deployment; CLOSED or
OWNER_FAILED means stop submitting to this owner. Do not replay automatically.

## Delivered runtime files

${runnable.map(name => `- [\`${name}\`](${name})`).join('\n')}

Serve the entire directory with its relative layout intact. Use HTTPS or loopback
HTTP, not \`file:\`. Serve modules and workers as JavaScript and Wasm as
\`application/wasm\`; don't turn missing files into HTML redirects. The owner
\`worker-entry.mjs\`, \`rayon-helper.mjs\`, glue and Wasm resolve relative to the
modules. Deploy them as real HTTP URLs; copying only \`index.mjs\` or bundling it
without making those URLs available is insufficient.

## Install locally or deploy under an application base URL

In this directory run \`pack_dir=$(mktemp -d); npm pack --offline --pack-destination "$pack_dir"\`.
In a separate app, install that exact file with
\`npm install --offline --ignore-scripts --no-audit --no-fund --no-save /absolute/path/to/package.tgz\`.
No registry publication is assumed. For a static page, serve the package tree
unchanged and import its \`index.mjs\` by URL.

For a bundled app, the source distribution's \`examples/browser/production\`
contains the strict TypeScript and esbuild recipe: use
\`node build.mjs --tarball /absolute/path/to/package.tgz\` with its provisioned tools.
Bundle the app, **not Barry**. At build time resolve \`${metadata.name}/package.json\`;
copy the complete package (notices and both modes) under
\`vendor/barry/<version>-<tarball-sha256>/\`. Use \`typeof import('${metadata.name}')\`
for types, and import the real URL against the deployment base on client mount,
not during SSR. Stop admission on unmount; close even a late-ready worker.

For example, serve under \`/lab/scanner/\` with fresh/revalidated HTML,
immutable versioned assets and real 404s before SPA fallback. Inspect failed
worker, private-module, glue and Wasm requests. Allow same-origin module workers
with \`worker-src 'self'\` and Wasm compilation with
\`script-src 'self' 'wasm-unsafe-eval'\` in applicable page and worker policies.

## GS1 DataBar results

Select \`'GS1_DATABAR'\` for DataBar-only scans. Set
\`symbologies.dataBar.readLinkedComponent\` to \`false\` to
decode only the primary of a linked symbol. The default is \`true\`; subtype
selection and Find Regions geometry are unchanged.

Each DataBar barcode includes immutable \`dataBarInfo\` with
the primary layout, data-row count, and linkage state. \`LINKED_UNREAD\` is a
verified primary with no verified upper, not a complete composite. Use the
byte lengths/offsets to separate the components of the exact scanner text
(including any group separators). Additional \`]e1\` and \`]e2\` packets are
separate identifier/frozen numeric-array pairs, not Uint8Arrays or part of the text. Details survive owner close
and Wasm memory growth.

## DotCode results

\`'DOTCODE'\` selects DotCode. Each DotCode barcode includes \`dotcodeInfo\` with
exact bytes, lattice dimensions, arithmetic mask, corrected word count, flags,
and optional macro, ECI and append metadata. Display the exact bytes when no
strict text is available. Reader programming and append parts are not executed
or assembled.

## Han Xin Code results

\`'HAN_XIN'\` selects Han Xin Code. The checked \`hanXinInfo\` arm owns exact
bytes, text availability, version, level, mask, changed codeword count, GS1
flag and ECI assignments in encounter order with byte offsets. Show the
bytes when strict text is unavailable. This is an interoperability profile,
not full ISO/IEC 20830:2021 support: adaptive Unicode and compacted URI
are not decoded, and GS1 framing does not imply AI validation. Find Regions
can return geometry even for symbols with unsupported modes.

All PDF417 variants, including Micro, report PDF417. When serializing full public
metadata explicitly copy \`pdf417Info.subtype\`: it is a derived non-enumerable getter.

## Explicit threaded mode

Configure the server's response headers for cross-origin isolation:
\`Cross-Origin-Opener-Policy: same-origin\` and
\`Cross-Origin-Embedder-Policy: require-corp\`. Use same-origin assets or provide
the appropriate CORS/CORP headers. Verify \`crossOriginIsolated\` and browser
support for shared memory and Wasm atomics. Select threaded execution explicitly:

\`\`\`js
import {createWorkerScanner} from './index.mjs';
const owner = await createWorkerScanner({execution: 'threads'});
try {
  const result = await owner.scanGray(gray, width, height, stride, {budgetMs: 5000});
  // Consume the independent result here.
} finally {
  await owner.close();
}
\`\`\`

The async facade starts a dedicated module Worker and manages its helper pool.
Close it to drain accepted calls and release the owner and helpers. Direct
threaded init is for a dedicated Worker with a parent-serviced fatal message
port; close direct scanner/decoder owners before \`closeThreadPool()\`. Missing
SIMD/isolation, failed initialization and incompatible assets are errors;
threaded mode never falls back to serial. Failed artifact initialization is
cached in that realm; fix the deployment and use a new owner/realm.

For synchronous serial work in your own realm, call
\`await init({execution:'serial'})\` before constructing \`Scanner\` or
\`RegionDecoder\`. Closing a direct owner does not close a shared threaded pool.

## Process protocol reference (not JavaScript call syntax)

The source project's process bridge uses raw11, 16 tab-separated fields: width,
height, stride, budget, enabled mask, retail subtypes, supplement policy, ITF
subtypes, ITF minimum, ITF maximum, QR subtypes, PDF417 subtypes, DataBar
subtypes, DataBar linked reading (1 to read, 0 to skip), region cap, absolute
raw path. Replace RAW below with the absolute path of a six-byte grayscale
file (the final row needs no trailing padding):

\`\`\`text
2\t2\t4\t500\t2048\t15\t0\t7\t0\t-1\t7\t2\t127\t1\t32\tRAW
\`\`\`

Supplied mode uses the exact number of proposals in field 15 instead of a cap
and appends the absolute JSON quadrilaterals path as field 17.
The all-enabled mask is \`0xfee70\`; \`0x80000\` selects Han Xin Code alone.
Decoded records have \`han_xin_info\`, null outside Han Xin Code.

[MIT license](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md) ·
[Packaged notice inventory](NOTICE-MANIFEST.json).
`);
}

/** Seal both modes and public source/notices before the first output write. */
async function main() {
  const options = argumentsFor(process.argv.slice(2));
  const output = options['--output'];
  try {
    await lstat(output);
    throw new Error(`output already exists (refusing overwrite): ${output}`);
  } catch (error) { if (error.code !== 'ENOENT') throw error; }
  const esbuildModule = await import(pathToFileURL(path.join(root, 'tools/browser/node_modules/esbuild/lib/main.js')).href);
  const esbuild = esbuildModule.default ?? esbuildModule;
  if (esbuild.version !== '0.28.2') throw new Error(`expected esbuild 0.28.2, found ${esbuild.version}`);
  const noticeFiles = await notices(options['--notices-manifest']);
  const serial = await bundle(options['--serial-dir'], false, esbuild);
  const threads = await bundle(options['--threads-dir'], true, esbuild);
  const files = new Map(noticeFiles);
  const shimDestination = 'notices/wasm-bindgen-rayon/workerHelpers.no-bundler.js';
  if (files.has(shimDestination)) {
    if (sha256(files.get(shimDestination)) !== upstreamHash) throw new Error('conflicting upstream shim notice source');
  } else files.set(shimDestination, threads.helperSource);
  const runnable = [...interfaceMembers];
  for (const name of interfaceMembers) {
    files.set(name, await bytes(path.join(root, 'src/wasm/js', name)));
  }
  const metadata = JSON.parse(await bytes(path.join(root, 'src/wasm/package.json')));
  if (metadata.license !== 'MIT') throw new Error('browser source package must declare license MIT');
  if (metadata.barry?.optionsContractVersion !== 6 || metadata.barry.workerProtocolVersion !== 13 ||
      metadata.barry.supportedSymbologies !== 0xfee70) throw new Error('browser package requires options6/worker13');
  files.set('package.json', Buffer.from(JSON.stringify(metadata, null, 2) + '\n'));
  for (const [mode, artifact] of [['serial', serial], ['threads', threads]]) {
    for (const [name, content] of artifact.files) {
      const member = `${mode}/${name}`;
      files.set(member, content);
      runnable.push(member);
    }
  }
  files.set('NOTICE-MANIFEST.json', Buffer.from(JSON.stringify({schemaVersion: 1,
    files: [...files].filter(([name]) => noticeFiles.has(name) || name === shimDestination)
      .map(([destination, content]) => ({destination, sha256: sha256(content)}))}, null, 2) + '\n'));
  files.set('README.md', readme(metadata, runnable));
  // All authentication and bundling complete before reserving the fresh output.
  await mkdir(path.dirname(output), {recursive: true});
  await noSymlinks(path.dirname(output));
  await mkdir(output);
  for (const [name, content] of files) {
    const location = path.join(output, name);
    await mkdir(path.dirname(location), {recursive: true});
    await writeFile(location, content, {flag: 'wx'});
  }
  process.stdout.write(JSON.stringify({output, esbuild: esbuild.version,
    barry: metadata.barry, rayonShimSha256: upstreamHash, files: [...files].map(([name, content]) =>
      ({path: name, sha256: sha256(content)}))}, null, 2) + '\n');
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}
