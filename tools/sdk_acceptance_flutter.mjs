// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Run by sdk_acceptance.py from the extracted examples/ directory.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import path from 'node:path';

const require = createRequire(path.join(process.env.BARRY_BROWSER_TOOLS, 'package.json'));
const {chromium} = require('playwright');
const threaded = process.argv[3] === 'threads';
const dart = process.argv[4];
const browser = await chromium.launch({executablePath: process.argv[2]});
const address = 'http://127.0.0.1:8080/';
const terms = ['LICENSE', 'THIRD-PARTY-NOTICES.txt'];
const documents = new Map();
for (const name of terms) {
  const expected = await readFile(`../flutter/${name}`, 'utf8');
  assert.equal(await readFile(`build/web/assets/packages/barry/${name}`, 'utf8'), expected);
  documents.set(name, expected);
}
const aggregate = await readFile('build/web/assets/NOTICES', 'utf8');
const separator = /\n-{80}\n/.exec(aggregate);
assert(separator, 'Missing Flutter license sections');
documents.set('Flutter and packages', aggregate.slice(0, separator.index + separator[0].length));

async function check(mode) {
  const isolated = threaded && mode !== 'no-isolation';
  const server = spawn(process.env.PYTHON, ['-u', 'serve.py', 'build/web', ...(isolated ? ['--isolated'] : [])],
    {stdio: ['ignore', 'pipe', 'inherit']});
  const exit = once(server, 'exit');
  const page = await browser.newPage({viewport: {width: 1200, height: 900}});
  page.setDefaultTimeout(45000);
  const requests = [];
  page.on('request', request => requests.push(request.url()));
  const messages = [];
  page.on('console', message => {
    messages.push(message.text());
    if (mode === 'run') console.log(message.text());
  });
  try {
    await Promise.race([once(server.stdout, 'data'), exit.then(() => { throw Error('SDK server exited'); })]);
    if (mode === 'missing-terms') {
      await page.route('**/assets/packages/barry/LICENSE', route => route.fulfill({status: 404}));
    }
    const result = page.waitForEvent('console', message => /BARRY_CHECK_(DONE|FAILED)/.test(message.text()));
    const response = await page.goto(address);
    assert.equal(response.headers()['cache-control'], 'no-store');
    assert.equal(await page.evaluate(() => crossOriginIsolated), isolated);
    const marker = (await result).text();
    if (mode !== 'run') {
      assert.match(marker, /BARRY_CHECK_FAILED/);
      if (mode === 'missing-terms') {
        assert.match(messages.join('\n'), /Notice preparation failed/);
        assert.doesNotMatch(messages.join('\n'), /Offline notices ready/);
      } else {
        assert.match(messages.join('\n'), /Scanner setup or scan failed/);
        assert.doesNotMatch(messages.join('\n'), /Code 39: BARRY/);
      }
      // Only the main run emits app verdicts into the consumer transcript.
      console.log('Expected refusal:', mode);
      return;
    }
    assert.match(marker, /BARRY_CHECK_DONE/);
    assert(requests.some(url => url.endsWith(`main.dart.${dart}`)), `Wrong Dart runtime: ${dart}`);
    assert(requests.some(url => url.endsWith(`/${threaded ? 'threads' : 'serial'}/barry_wasm_bg.wasm`)));
    assert(requests.every(url => /^(blob:|data:)/.test(url) || url.startsWith(address)), 'external request');
    // Expose the actual Flutter accessibility tree, then cut the server before first opening any view.
    // Flutter's screen-reader activation button is deliberately off-screen.
    await page.locator('flt-semantics-placeholder').dispatchEvent('click');
    await page.getByRole('button', {name: 'LICENSE', exact: true}).waitFor();
    server.kill();
    await exit;
    const before = requests.length;
    for (const [name, text] of documents) {
      await page.getByRole('button', {name, exact: true}).click();
      await page.waitForFunction(expected => {
        function contains(root) {
          return Array.from(root.querySelectorAll('*')).some(element =>
            element.getAttribute('aria-label') === expected || element.value === expected ||
            element.textContent === expected || (element.shadowRoot && contains(element.shadowRoot)));
        }
        return contains(document);
      }, text);
      await page.getByRole('button', {name: 'Back'}).click();
      console.log('Read while disconnected:', name);
    }
    assert.deepEqual(requests.slice(before).filter(url => url.startsWith(address)), []);
  } finally {
    await page.close();
    if (server.exitCode === null && server.signalCode === null) server.kill();
    await exit;
  }
}

try {
  await check('run');
  await check('missing-terms');
  if (threaded) await check('no-isolation');
} finally {
  await browser.close();
}
