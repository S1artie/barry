// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Real process observation runs apart from the protocol and DTO contracts.
import test from 'node:test';
import assert from 'node:assert/strict';
import childProcess from 'node:child_process';
import {setTimeout as delay} from 'node:timers/promises';
import {processTable, descendants} from '../tools/browser_process_consumer.mjs';

const realExecFile = childProcess.execFile;

function delayedProcessProbe(t, milliseconds) {
  const probes = [];
  // Delay an actual process, then collect the actual host process table. No fabricated
  // table/callback can hide event-loop blocking or a missed absolute deadline.
  const source = `
    const {spawn} = require('node:child_process');
    setTimeout(() => {
      const probe = spawn(process.argv[1], process.argv.slice(2),
        {stdio: ['ignore', 'inherit', 'inherit']});
      probe.once('error', error => { console.error(error); process.exitCode = 1; });
      probe.once('exit', code => { process.exitCode = code ?? 1; });
    }, ${milliseconds});
  `;
  t.mock.method(childProcess, 'execFile', (file, args, options, callback) => {
    const child = realExecFile(process.execPath,
      ['--input-type=commonjs', '-e', source, '--', file, ...args], options, callback);
    probes.push(child);
    return child;
  });
  t.after(() => {
    for (const probe of probes) {
      if (probe.exitCode === null && probe.signalCode === null) probe.kill('SIGKILL');
    }
  });
  return probes;
}

test('a delayed real process-table probe stays asynchronous past the former 300ms limit', {timeout: 8000}, async t => {
  const probes = delayedProcessProbe(t, 450);
  const events = [];
  const timer = setTimeout(() => { events.push('timer'); }, 25);
  t.after(() => { clearTimeout(timer); });
  const started = performance.now();
  const rows = await processTable(started + 3000);
  events.push('probe');
  assert.deepEqual(events, ['timer', 'probe']);
  assert.ok(performance.now() - started >= 400, 'the real child must delay the table beyond 300ms');
  const probePid = probes[0].pid;
  assert.equal(rows.find(row => row.pid === process.pid)?.parent, process.ppid);
  assert.equal(rows.find(row => row.pid === probePid)?.parent, process.pid);
  const owned = new Set(descendants(process.pid, rows, rows.find(row => row.pid === process.pid).started));
  assert.ok(owned.has(probePid));
  assert.ok(rows.some(row => row.parent === probePid && owned.has(row.pid)),
    'the real observer child is a transitive descendant of this owner');
});

test('process-table expiry rejects instead of returning an earlier successful table', {timeout: 8000}, async t => {
  const rows = await processTable(performance.now() + 3000);
  assert.ok(rows.some(row => row.pid === process.pid));
  await assert.rejects(processTable(performance.now() - 1));
  delayedProcessProbe(t, 500);
  await assert.rejects(processTable(performance.now() + 100));
});

test('process-table probes spend the remaining absolute window rather than starting a new one', {timeout: 8000}, async t => {
  const deadline = performance.now() + 800;
  await delay(550);
  delayedProcessProbe(t, 450);
  await assert.rejects(processTable(deadline));
});

test('real process-table rows retain exact PID birth identity and valid parent fields', {timeout: 8000}, async () => {
  const rows = await processTable(performance.now() + 3000);
  const self = rows.find(row => row.pid === process.pid);
  assert.ok(self, 'the live owner must appear in its process table');
  assert.equal(self.parent, process.ppid);
  const second = await processTable(performance.now() + 3000);
  assert.equal(second.find(row => row.pid === process.pid)?.started, self.started,
    'a still-live owner retains the same birth identity across snapshots');
  const identities = new Set();
  for (const row of rows) {
    assert.ok(Number.isSafeInteger(row.pid) && row.pid > 0);
    assert.ok(Number.isSafeInteger(row.parent) && row.parent >= 0);
    assert.ok(typeof row.started === 'string' && row.started.trim().length > 0);
    assert.equal(identities.has(row.pid), false, 'a snapshot contains one birth identity per PID');
    identities.add(row.pid);
  }
});
