// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import assert from 'node:assert/strict';
import test from 'node:test';
import {runInNewContext} from 'node:vm';
import {
  classifyBarryError, isBarcodeOf, LocalizationStop, supportedSymbologies, validateScanOptions,
} from '../src/wasm/js/index.mjs';
import {scanOptions} from '../src/wasm/js/symbology-selection.mjs';

const invalid = (operation, options) => assert.throws(
  () => validateScanOptions(operation, options), error => classifyBarryError(error) === 'INVALID_ARGUMENT');

test('strict validation accepts the operation-specific controls without opening an owner', () => {
  const operations = ['scanGray', 'findRegionsGray', 'decodeRegionsGray'];
  const none = {symbologies: {enabled: []}};
  const micro = JSON.parse('{"symbologies":{"enabled":["PDF417"],"pdf417":{"subtypes":["MICROPDF417"]}}}');
  const noChildren = {symbologies: {enabled: ['PDF417'], pdf417: {subtypes: []}}};
  const dormant = {symbologies: {enabled: [], pdf417: {subtypes: ['MICROPDF417']}}};
  for (const operation of operations) {
    for (const options of [undefined, {}, none, micro, noChildren, dormant, {budgetMs: 1}]) {
      validateScanOptions(operation, options);
    }
    invalid(operation, {symbologies: {enabled: [], pdf417: {subtypes: ['Micro']}}});
    invalid(operation, {budgetMs: 0.25});
    if (operation === 'decodeRegionsGray') invalid(operation, {maxRegions: 10});
    else validateScanOptions(operation, {maxRegions: 10});
  }
  assert.equal(scanOptions().symbologyMask, 0xfee70);
  assert.equal(scanOptions({symbologies: {enabled: ['HAN_XIN']}}).symbologyMask, 0x80000);
  assert.equal(scanOptions({symbologies: {enabled: supportedSymbologies.filter(name => name !== 'HAN_XIN')}}).symbologyMask, 0x7ee70);
  assert.equal(scanOptions(none).symbologyMask, 0);
  for (const [options, expected] of [[micro, [0x800, 2]], [noChildren, [0x800, 0]], [dormant, [0, 2]]]) {
    const words = scanOptions(options);
    assert.deepEqual([words.symbologyMask, words.pdf417SubtypeMask], expected);
  }
  // Strict checking is opt-in; unrecognized top-level controls do not change the raw resolver.
  assert.equal(scanOptions({budgetMS: 50}).budgetMs, 0);
});

test('DataBar linked reading is a Boolean independent of subtype and parent selection', () => {
  const words = (enabled, dataBar) => {
    const options = {symbologies: {enabled, dataBar}};
    for (const operation of ['scanGray', 'findRegionsGray', 'decodeRegionsGray']) {
      validateScanOptions(operation, options);
    }
    const resolved = scanOptions(options);
    return [resolved.symbologyMask, resolved.dataBarSubtypeMask, resolved.dataBarReadLinkedComponent];
  };
  assert.equal(scanOptions().dataBarReadLinkedComponent, 1);
  assert.deepEqual(words(['GS1_DATABAR'], {}), [0x8000, 127, 1]);
  assert.deepEqual(words(['GS1_DATABAR'], {readLinkedComponent: undefined}), [0x8000, 127, 1]);
  assert.deepEqual(words([], {readLinkedComponent: undefined}), [0, 127, 1]);
  assert.deepEqual(words(['GS1_DATABAR'], {readLinkedComponent: true}), [0x8000, 127, 1]);
  assert.deepEqual(words(['GS1_DATABAR'], {readLinkedComponent: false}), [0x8000, 127, 0]);
  assert.deepEqual(words(['GS1_DATABAR'], {subtypes: [], readLinkedComponent: false}), [0x8000, 0, 0]);
  assert.deepEqual(words([], {subtypes: ['LIMITED'], readLinkedComponent: false}), [0, 16, 0]);
  let reads = 0;
  assert.deepEqual(words([], {get readLinkedComponent() { reads++; return false; }}), [0, 127, 0]);
  assert.equal(reads, 4, 'each validation or normalization reads the setting once');
  for (const value of [null, 0, 1, 2, 'false', {}, [], new Boolean(false)]) {
    for (const operation of ['scanGray', 'findRegionsGray', 'decodeRegionsGray']) {
      invalid(operation, {symbologies: {enabled: [], dataBar: {readLinkedComponent: value}}});
    }
  }
  for (const family of ['eanUpc', 'itf', 'qr', 'pdf417']) {
    invalid('findRegionsGray', {symbologies: {enabled: [], [family]: {readLinkedComponent: false}}});
  }
});

test('strict validation checks the operation, plain record, and all own keys before reading controls', () => {
  invalid('decodeGray');
  invalid('toString');
  validateScanOptions('scanGray', runInNewContext('({budgetMs: 10})'));
  validateScanOptions('scanGray', Object.assign(Object.create(null), {budgetMs: 10}));
  validateScanOptions('scanGray', Object.defineProperty({}, 'budgetMs', {value: 10}));
  for (const options of [null, true, 1, 'a', [], new Date(), new (class Settings {})(),
    Object.create({budgetMs: 10}), Object.create(Object.create(null))]) invalid('scanGray', options);
  let reads = 0;
  for (const extra of ['budgetMS', Symbol('budgetMs')]) {
    const options = {get budgetMs() { ++reads; return 10; }};
    Object.defineProperty(options, extra, {get() { ++reads; return 10; }});
    invalid('scanGray', options);
  }
  assert.equal(reads, 0);
  invalid('findRegionsGray', {symbologies: Object.defineProperty({enabled: []}, Symbol(), {value: 1})});
  invalid('decodeRegionsGray', {symbologies: {enabled: [], itf: {minLength: 10, maxLength: 5}}});
});

test('family guard narrows using the matching detail arm, never payload text or unused metadata', () => {
  const arms = {
    QR_CODE: 'qrInfo', DATA_MATRIX: 'dataMatrixInfo', PDF417: 'pdf417Info', AZTEC: 'aztecInfo',
    MAXICODE: 'maxicodeInfo', GS1_DATABAR: 'dataBarInfo', DOTCODE: 'dotcodeInfo',
    EAN_UPC: 'eanUpcInfo', ITF: 'itfInfo', HAN_XIN: 'hanXinInfo',
  };
  for (const family of supportedSymbologies) {
    const key = arms[family];
    const record = {symbology: family, text: ''};
    if (key !== undefined) {
      const other = key === 'pdf417Info' ? 'aztecInfo' : 'pdf417Info';
      record[other] = {hasText: true};
      assert.equal(isBarcodeOf(record, family), false);
      for (const absent of [null, undefined, false, []]) {
        record[key] = absent;
        assert.equal(isBarcodeOf(record, family), false);
      }
      record[key] = {};
    }
    for (const requested of supportedSymbologies) {
      assert.equal(isBarcodeOf(record, requested), requested === family);
    }
  }
  assert.equal(isBarcodeOf({symbology: 'MICROPDF417'}, 'MICROPDF417'), false);
});

test('named stop states are frozen and preserve the numeric wire values', () => {
  assert.equal(Object.isFrozen(LocalizationStop), true);
  assert.deepEqual(LocalizationStop, {COMPLETE: 0, DEADLINE: 1, REGION_LIMIT: 2, WORK_LIMIT: 3});
});
