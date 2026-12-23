// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Package-level pure checks in Node, not a substitute for worker/browser execution.
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {classifyBarryError, LocalizationStop, validateScanOptions, workerProtocolVersion} from '@slartie/barry';

assert.equal(workerProtocolVersion, 13);
assert.equal(Object.isFrozen(LocalizationStop), true);
assert.deepEqual({...LocalizationStop}, {COMPLETE: 0, DEADLINE: 1, REGION_LIMIT: 2, WORK_LIMIT: 3});
const micro = JSON.parse('{"symbologies":{"enabled":["PDF417"],"pdf417":{"subtypes":["MICROPDF417"]}}}');
for (const op of ['scanGray', 'findRegionsGray', 'decodeRegionsGray']) {
  validateScanOptions(op);
  validateScanOptions(op, micro);
  validateScanOptions(op, {symbologies: {enabled: [], dataBar: {readLinkedComponent: false}}});
  validateScanOptions(op, {symbologies: {enabled: [], dataBar: {readLinkedComponent: undefined}}});
}
for (const [op, options] of [
  ['scanGray', {budgetMS: 50}], ['findRegionsGray', {[Symbol('unexpected')]: 1}],
  ['scanGray', Object.defineProperty({}, 'ignored', {value: true})], ['findRegionsGray', []],
  ['scanGray', {symbologies: {enabled: ['MICROPDF417']}}], ['decodeRegionsGray', {maxRegions: 2}],
  ['scanGray', {symbologies: {enabled: [], dataBar: {readLinkedComponent: 0}}}],
  ['scan', {}],
]) {
  assert.throws(() => validateScanOptions(op, options), e => classifyBarryError(e) === 'INVALID_ARGUMENT');
}
const foreign = runInNewContext('Object.assign(new Error("opaque"), {barryCode:"QUEUE_FULL"})');
assert.equal(classifyBarryError(foreign), 'QUEUE_FULL');
assert.equal(classifyBarryError(new Error('QUEUE_FULL')), undefined);
assert.equal(classifyBarryError({barryCode: 'NOT_BARRY'}), undefined);
console.log('Installed browser protocol, stop codes, cross-realm classifier and selection validator passed.');
