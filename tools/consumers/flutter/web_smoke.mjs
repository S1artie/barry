// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import {createRequire} from 'node:module';

const [product, wasm, missingProduct] = process.argv.slice(2);
if (!product || !['js', 'wasm'].includes(wasm) || !missingProduct) {
  throw new Error('Usage: node web_smoke.mjs ABSOLUTE_WEB_BUILD js|wasm FRESH_DISPOSABLE_WEB_BUILD');
}
assert(path.isAbsolute(product) && path.isAbsolute(missingProduct));
const playwright = createRequire(new URL('../../browser/package.json', import.meta.url))('playwright');
const base = '/lab/scanner/';
const packageAssets = 'assets/packages/barry/assets/barry/';
const types = {'.mjs': 'text/javascript', '.js': 'text/javascript', '.wasm': 'application/wasm',
  '.html': 'text/html', '.json': 'application/json', '.css': 'text/css', '.png': 'image/png',
  '.ttf': 'font/ttf', '.otf': 'font/otf'};

async function serve(directory, isolated) {
  const requests = [];
  const server = http.createServer(async (req, res) => {
    let pathname;
    try {
      pathname = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname);
      const name = pathname.slice(base.length) || 'index.html';
      const file = path.resolve(directory, name);
      if (!pathname.startsWith(base) || !file.startsWith(directory + path.sep)) {
        res.writeHead(404).end();
        return;
      }
      const body = await fs.readFile(file);
      const mime = types[path.extname(file)] ?? 'application/octet-stream';
      requests.push({pathname, status: 200, mime});
      res.writeHead(200, {'Content-Type': mime, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-cache',
        ...(isolated && {'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Embedder-Policy': 'require-corp'})}).end(body);
    } catch (error) {
      const status = ['ENOENT', 'ENOTDIR', 'EISDIR'].includes(error.code) ? 404 : 500;
      requests.push({pathname, status});
      res.writeHead(status).end(); // No SPA rewrite; absent worker modules are real 404s.
    }
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  return {origin: `http://127.0.0.1:${server.address().port}`, requests,
    close: () => new Promise(resolve => { server.close(resolve); server.closeAllConnections(); })};
}

async function exercise(browser, directory, isolated, threads, failure, missing) {
  const site = await serve(directory, isolated);
  const context = await browser.newContext({serviceWorkers: 'block'});
  const workers = [], external = [], output = [], errors = [];
  try {
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === site.origin || !['http:', 'https:'].includes(url.protocol)) return route.continue();
      external.push(url.href);
      return route.abort('blockedbyclient');
    });
    const page = await context.newPage();
    page.on('worker', worker => workers.push(new URL(worker.url()).pathname));
    page.on('console', msg => output.push(msg.text()));
    page.on('pageerror', error => errors.push(String(error)));
    const marker = page.waitForEvent('console', {predicate: msg => /^BARRY_FLUTTER_(PASS|FAIL) /.test(msg.text()), timeout: 60000});
    await page.goto(`${site.origin}${base}?threads=${+threads}&failure=${+failure}`);
    const message = (await marker).text();
    assert(message.startsWith('BARRY_FLUTTER_PASS '), message + '\n' + errors.join('\n'));
    const actual = JSON.parse(message.slice('BARRY_FLUTTER_PASS '.length));
    assert.deepEqual(actual, {abi: 'web', dart2wasm: wasm === 'wasm', threads, initializationFailure: failure,
      ...(!failure && {ean: '4006381333931', dotcode: '00ff4100', dataBarLinkage: ['ccA', 'linkedUnread', 'ccA'],
        hanXinPayloads: ['00ff1d', 'e6b189c3a9', '4142431d3132333435363738', '']})});
    assert.equal(await page.evaluate(() => crossOriginIsolated), isolated);
    const requests = site.requests.filter(r => r.pathname?.includes(packageAssets));
    const selected = requests.filter(r => r.pathname.endsWith('barry_wasm_bg.wasm'));
    if (!failure) {
      assert(workers.some(name => name.startsWith(base) && name.endsWith('/worker-entry.mjs')));
      assert(selected.some(r => r.status === 200 && r.mime === 'application/wasm' &&
        r.pathname.endsWith(`/${threads ? 'threads' : 'serial'}/barry_wasm_bg.wasm`)));
      assert.equal(selected.some(r => !r.pathname.includes(`/${threads ? 'threads' : 'serial'}/`)), false);
      assert(requests.some(r => r.mime === 'text/javascript' && r.pathname.endsWith('/index.mjs')));
      if (threads) assert(requests.some(r => r.status === 200 && r.pathname.endsWith('/rayon-helper.mjs')));
    } else if (missing) {
      assert(requests.some(r => r.status === 404 && r.pathname.endsWith('/serial/barry_wasm.js')));
    } else {
      assert.equal(selected.length, 0, 'unisolated threads fell back to an engine');
      assert.equal(workers.filter(name => name.endsWith('/worker-entry.mjs')).length, 0);
    }
    assert.deepEqual(external, []);
    assert.deepEqual(errors, []);
    return {isolated, threads, missing, actual, workers, requests};
  } catch (error) {
    console.error(JSON.stringify({isolated, threads, missing, output, errors, requests: site.requests}));
    throw error;
  } finally {
    await context.close();
    await site.close();
  }
}

async function members(root) {
  const names = [];
  for (const entry of await fs.readdir(root, {withFileTypes: true})) {
    const file = path.join(root, entry.name);
    if (entry.isDirectory()) names.push(...await members(file));
    else if (entry.isFile()) names.push(file);
    else throw new Error(`unexpected web asset ${file}`);
  }
  return names;
}

const files = await members(product);
assert(!files.some(name => /\.(?:dll|dylib|so|a)$/u.test(name)), 'native Barry asset in web application');
const glue = files.filter(name => name.includes(packageAssets) && name.endsWith('/serial/barry_wasm.js'));
assert.equal(glue.length, 1);
await fs.mkdir(missingProduct);
await fs.cp(product, missingProduct, {recursive: true});
await fs.unlink(path.join(missingProduct, path.relative(product, glue[0])));
const browser = await playwright.chromium.launch({headless: true});
try {
  const lanes = [
    await exercise(browser, product, false, false, false, false),
    await exercise(browser, product, true, true, false, false),
    await exercise(browser, product, false, true, true, false),
    await exercise(browser, missingProduct, false, false, true, true),
  ];
  console.log(JSON.stringify({browser: browser.version(), compiler: wasm, lanes}));
} finally {
  await browser.close();
}
