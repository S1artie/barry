// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
// One dedicated realm owns initialization, synchronous fixture execution and
// shutdown. Thread helpers exercise production transport/clock setup only: these
// numerical leaves are not bound to the production parallel execution owner.
// Proof-only dedicated owner. Neither this file nor its Rust export is shipped.
// Track live helpers separately from cumulative creations: both must match the
// requested participant count, and successful close must leave none alive.
const helpers = new Set();
const NativeWorker = globalThis.Worker;
let helpersCreated = 0;
globalThis.Worker = class extends NativeWorker {
  constructor(...args) { super(...args); helpers.add(this); helpersCreated++; }
  terminate() { helpers.delete(this); return super.terminate(); }
};
// module is the initialized wasm-bindgen namespace; mode fixes package/isolation.
// sequence is the last accepted request ID; any protocol error closes this realm.
// poolTransport owns JS helper ports. commonTimeOrigin is the page epoch in ms,
// shared with owner/helpers so original fixture deadlines use one clock domain.
let module;
let mode;
let closed = false;
let sequence = 0;
let poolTransport;
let commonTimeOrigin;
let participants;

/** Idempotently close Rust pool state, transport ports and remaining JS helpers. */
async function close() {
  if (closed) return;
  closed = true;
  try { if (mode === 'threads' && module) module.closeThreadPool(); }
  finally {
    poolTransport?.closeThreadPool();
    for (const helper of [...helpers]) helper.terminate();
  }
}

/**
 * Accept initialize -> run -> close requests with strictly increasing IDs.
 * Initialization returns runtime facts, not numerical acceptance. Run persists
 * three raw observation streams; network/bridge/protocol errors are terminal and
 * include cleanup failure separately rather than replacing the original error.
 */
self.onmessage = async ({data}) => {
  const {id, operation} = data;
  try {
    if (id !== ++sequence) throw new Error('nonsequential numerical proof request');
    if (closed) throw new Error('numerical proof owner is closed');
    if (operation === 'initialize') {
      if (module) throw new Error('numerical proof already initialized');
      mode = data.mode;
      if (!['serial', 'threads'].includes(mode)) throw new Error('invalid numerical proof execution mode');
      if (crossOriginIsolated !== (mode === 'threads')) throw new Error('numerical proof isolation mismatch');
      commonTimeOrigin = data.commonTimeOrigin;
      participants = data.participants;
      const hardware = navigator.hardwareConcurrency;
      if (!Number.isFinite(commonTimeOrigin) || commonTimeOrigin < 0 ||
          !Number.isSafeInteger(participants) || participants < 1 ||
          participants > (mode === 'serial' ? 1 : hardware)) throw new Error('invalid numerical proof execution options');
      if (mode === 'threads') {
        poolTransport = await import('/pkg/thread-pool.mjs');
        if (poolTransport.workerProtocolVersion !== 13) throw new Error('incompatible numerical proof pool protocol');
        poolTransport.configureThreadPool({commonTimeOrigin, participants, fatalPort: data.fatalPort});
      } else data.fatalPort?.close();
      module = await import(mode === 'threads' ? '/pkg/threads/barry_wasm.js' : '/pkg/barry_wasm.js');
      await module.default();
      // Refuse a reduced or mismatched package before collecting observations.
      if (module.optionsContractVersion?.() !== 6 || module.ownerProfileProtocolVersion13?.() !== 13 ||
          module.supportedSymbologies?.() !== 0xfee70) {
        throw new Error('numerical proof requires complete options6/worker13/thirteen-family Wasm package');
      }
      // Initialize the shared clock before pool handshake or fixture deadlines;
      // performance.timeOrigin differs between realms and is only diagnostic.
      module.initializeClock(commonTimeOrigin);
      if (mode === 'threads') await module.initializeThreadPool(commonTimeOrigin, participants);
      const sharedMemory = typeof SharedArrayBuffer === 'function' &&
        module.wasmMemory().buffer instanceof SharedArrayBuffer;
      if (sharedMemory !== (mode === 'threads')) throw new Error('numerical proof shared-memory mismatch');
      if (helpersCreated !== participants - 1 || helpers.size !== participants - 1) throw new Error('numerical proof helper count mismatch');
      self.postMessage({id, ok: true, result: {
        execution: mode, crossOriginIsolated, sharedMemory, helpersCreated,
        optionsContractVersion: module.optionsContractVersion(), workerProtocolVersion: module.ownerProfileProtocolVersion13(),
        supportedSymbologies: module.supportedSymbologies(), participants, hardwareConcurrency: hardware, commonTimeOrigin,
        activeHelpers: helpers.size, ownerRealm: 'DedicatedWorkerGlobalScope',
        userAgent: navigator.userAgent, timeOrigin: performance.timeOrigin,
        fixtureUsesBoundExecutionOwner: false,
        helperScope: mode === 'threads' ? 'production pool initialization and helper clock handshake; fixture leaves are unbound' : 'no helper',
      }});
    } else if (operation === 'run') {
      if (!module) throw new Error('numerical proof not initialized');
      // Inputs contain descriptors/arenas only. State/graph sections generate
      // their own inputs inside Rust, and each returned Uint8Array owns its bytes.
      const response = await fetch('/kernels.input');
      if (!response.ok) throw new Error('numerical proof input fetch failed');
      const input = new Uint8Array(await response.arrayBuffer());
      for (const [section, name] of ['kernels', 'states', 'graphs'].entries()) {
        // Exactly the shared fixture computation, including its original deadlines.
        const output = module.runNumericalProof(section, section === 0 ? input : new Uint8Array());
        const saved = await fetch(`/results/${name}.bin`, {method: 'POST', body: output});
        if (!saved.ok) throw new Error(`numerical proof ${name} persistence failed: ${saved.status}`);
      }
      self.postMessage({id, ok: true, result: {sections: ['kernels', 'states', 'graphs']}});
    } else if (operation === 'close') {
      await close();
      self.postMessage({id, ok: true, result: {closed: true, activeHelpers: helpers.size, helpersCreated}});
      self.close();
    } else throw new Error('unknown numerical proof operation');
    // Every failure poisons the proof owner; there is no retry against stale state.
  } catch (error) {
    let cleanupError;
    try { await close(); } catch (failure) { cleanupError = String(failure); }
    self.postMessage({id, ok: false, error: String(error?.stack ?? error), cleanupError});
    self.close();
  }
};
