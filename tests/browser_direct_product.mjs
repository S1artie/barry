// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

// Playwright evaluates this function in the existing initialized owner worker.
// Use only deployed ESM/Wasm; this fixture is not a runtime package dependency.
export async function directOwnerContract({execution, maxParticipants}) {
  const api = await import('/index.mjs');
  const {scanOptions} = await import('/symbology-selection.mjs');
  const check = (condition, detail) => { if (!condition) throw new Error(`direct contract: ${detail}`); };
  const expect = (code, fn) => {
    try { fn(); } catch (error) {
      check(api.classifyBarryError(error) === code, `expected ${code}, got ${error}`);
      return error;
    }
    throw new Error(`direct contract: missing ${code}`);
  };
  const glue = await import(`/${execution}/barry_wasm.js`);
  const binary = await glue.default();
  for (const peer of [glue, binary]) {
    check(typeof peer.ownerProfileProtocolVersion12 === 'undefined' &&
      peer.ownerProfileProtocolVersion13() === api.workerProtocolVersion,
    'generation-specific glue and Wasm exports (no v12 alias)');
  }
  const opts = {execution, maxParticipants};
  const scanner = new api.Scanner(opts), decoder = new api.RegionDecoder(opts);
  const width = 640, height = 480, stride = width + 7, offset = 13;
  const required = (height - 1) * stride + width;
  const parent = new Uint8Array(offset + required).fill(255);
  const roi = parent.subarray(offset);
  // Same independent EAN-13 4006381333931 control as the public process proof.
  const bits = ['101', '0001101', '0100111', '0101111', '0111101', '0001001', '0110011',
    '01010', '1000010', '1000010', '1000010', '1110100', '1000010', '1100110', '101'].join('');
  const left = 320 - Math.floor(bits.length * 3 / 2), right = left + 3 * bits.length;
  for (let y = 180; y < 300; y++) for (let i = 0; i < bits.length; i++) {
    if (bits[i] === '1') roi.fill(0, y * stride + left + 3 * i, y * stride + left + 3 * i + 3);
  }
  const packed = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) packed.set(roi.subarray(y * stride, y * stride + width), y * width);
  const selected = {symbologies: {enabled: ['EAN_UPC']}};
  const stable = result => {
    check(result.complete && result.barcodes.length === 1, 'one complete EAN result');
    const b = result.barcodes[0];
    check(b.text === '4006381333931' && b.eanUpcInfo.subtype === 'EAN_13', 'expected EAN text/subtype');
    return JSON.stringify([b.text, b.left, b.top, b.right, b.bottom, b.corners]);
  };
  try {
    const expected = stable(scanner.scanGray(packed, width, height, width, selected));
    check(stable(scanner.scanGray(roi, width, height, stride, selected)) === expected, 'padded window parity');
    expect('INVALID_ARGUMENT', () => scanner.scanGray(roi.subarray(1), width, height, stride));
    expect('INVALID_ARGUMENT', () => decoder.decodeRegionsGray(roi, width, height, stride,
      [{corners: [0, 0, 4, 4, 0, 4, 4, 0]}]));
    const proposals = scanner.findRegionsGray(roi, width, height, stride, selected);
    check(proposals.complete && proposals.regions.length && !('barcodes' in proposals), 'find is geometry only');
    const decoded = decoder.decodeRegionsGray(roi, width, height, stride, proposals.regions, selected);
    stable(decoded);
    check(decoded.localizationMs === 0, 'supplied proposals perform no localization');
    const readable = {corners: [right, 300, right, 180, left, 180, left, 300],
      get left() { throw new Error('supplied bounds read'); }, callback() {}};
    const unread = {corners: [-10, -10, 4, -10, 4, 4, -10, 4]};
    const supplied = decoder.decodeRegionsGray(roi, width, height, stride, [unread, readable], selected);
    const retained = stable(supplied);
    check(supplied.localizationMs === 0, 'external supplied decode');

    // The internal transport bypasses JS normalization only for private packets.
    // Deliberately present an invalid perimeter there to observe a genuine Rust
    // ScanError and a subsequent healthy call, not an English diagnostic match.
    const words = scanOptions(selected, false, true);
    expect('INVALID_ARGUMENT', () => api.invokeWorkerRequest(decoder, 'decodeRegionsGray',
      [roi, width, height, stride, [{corners: [0, 0, 0, 0, 0, 0, 0, 0]}], words]));
    expect('INVALID_ARGUMENT', () => api.invokeWorkerRequest(decoder, 'decodeRegionsGray',
      [new Uint8Array(1), 2, 2, 2, [], words]));
    check(!decoder.poisoned && stable(decoder.decodeRegionsGray(roi, width, height, stride, [readable], selected)) === retained,
      'typed native request failure is reusable');
    const submitted = performance.timeOrigin + performance.now();
    const limited = scanOptions({...selected, budgetMs: 10}, false, true);
    await new Promise(resolve => setTimeout(resolve, 40));
    const canonical = [{corners: [left, 180, right, 180, right, 300, left, 300]}];
    const expired = api.invokeWorkerRequest(decoder, 'decodeRegionsGray', [roi, width, height, stride, canonical, limited], submitted);
    check(!expired.complete && expired.stopReason === api.LocalizationStop.DEADLINE && expired.elapsedMs >= 10,
      'worker retained original entry, including waiting before dispatch');
    decoder.close();
    const trap = {get budgetMs() { throw new Error('closed call inspected options'); }};
    expect('CLOSED', () => decoder.decodeRegionsGray(roi, width, height, stride, [readable], trap));
    check(stable(supplied) === retained, 'independent result after reuse and close');
  } finally {
    decoder.close();
    scanner.close();
  }

  if (execution === 'serial') {
    // One disposable realm for a terminal response-corruption control. Exercise a
    // real native operation first; never reuse a poisoned owner or re-enter a
    // destructor/barrier to recover a potentially interrupted stack.
    async function corruptResponse(entry) {
      const api = await import(entry);
      await api.default({execution: 'serial'});
      const {WasmRegionDecoder} = await import(new URL('./serial/barry_wasm.js', entry).href);
      const nativeMethod = WasmRegionDecoder.prototype.decodeRegionsGray;
      WasmRegionDecoder.prototype.decodeRegionsGray = function (...args) {
        const result = nativeMethod.apply(this, args);
        result.stopReason = 7;
        return result;
      };
      const owner = new api.RegionDecoder();
      const codes = [];
      for (let i = 0; i < 2; i++) {
        try { owner.decodeRegionsGray(new Uint8Array(1), 1, 1, 1, []); }
        catch (error) { codes.push([api.classifyBarryError(error), error.fatal]); }
      }
      return {codes, poisoned: owner.poisoned};
    }
    const entry = new URL('/index.mjs', self.location.href).href;
    const source = `(${corruptResponse.toString()})(${JSON.stringify(entry)}).then(result => self.postMessage({result}), error => self.postMessage({failure: String(error)}));`;
    const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}));
    let worker;
    try {
      worker = new Worker(url, {type: 'module'});
      const received = await new Promise((resolve, reject) => {
        worker.onmessage = event => resolve(event.data);
        worker.onerror = event => reject(new Error(event.message));
      });
      check(!received.failure && received.result.poisoned &&
        JSON.stringify(received.result.codes) === JSON.stringify([['OWNER_FAILED', true], ['OWNER_FAILED', true]]),
      received.failure ?? 'corrupt response and terminal reuse');
    } finally {
      worker?.terminate();
      URL.revokeObjectURL(url);
    }
  }
}
