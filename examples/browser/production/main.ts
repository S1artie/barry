// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import type {Barcode, BarryErrorCode, Corners, DecodingResult, Execution, LocalizationResult,
  Region, RegionInput, ScanOptions, WorkerScanner} from '@slartie/barry';
import type * as BarryExports from '@slartie/barry';
import {startCamera, type CameraStop} from './camera.js';
import {drawPreview, previewMatrix, submittedPoint, type Crop, type Rotation} from './preview.js';

type Barry = typeof BarryExports;
type Operation = 'scan' | 'find' | 'decode';
interface Still { id: number; pixels: Uint8Array; width: number; height: number; still: HTMLCanvasElement }
interface Layout { crop: Crop; matrix: DOMMatrix }

async function readFileFrame(file: File, id: number): Promise<Still> {
  const bitmap = await createImageBitmap(file, {imageOrientation: 'from-image'});
  try {
    const {width, height} = bitmap;
    if (!width || !height || width > 65535 || height > 65535 || width * height > 100_000_000)
      throw new RangeError('Image exceeds the scanner dimensions');
    const still = document.createElement('canvas');
    still.width = width; still.height = height;
    const ctx = still.getContext('2d', {willReadFrequently: true});
    if (!ctx) throw new Error('Cannot allocate a canvas for this image');
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0);
    const image = ctx.getImageData(0, 0, width, height);
    const rgba = image.data, pixels = new Uint8Array(width * height);
    for (let i = 0, p = 0; i < pixels.length; ++i, p += 4) {
      const y = Math.floor((299 * rgba[p] + 587 * rgba[p + 1] + 114 * rgba[p + 2] + 500) / 1000);
      rgba[p] = rgba[p + 1] = rgba[p + 2] = pixels[i] = y;
    }
    ctx.putImageData(image, 0, 0);
    return {id, width, height, pixels, still};
  } finally { bitmap.close(); }
}

function externalProposal(json: string): RegionInput {
  function corners(value: unknown): value is Corners {
    return Array.isArray(value) && value.length === 8 && value.every(Number.isFinite);
  }
  let value: unknown;
  try { value = JSON.parse(json); } catch { /* Report a local input error below. */ }
  if (!corners(value)) throw Object.assign(new TypeError('Expected a JSON array of eight finite coordinates'),
    {barryCode: 'INVALID_ARGUMENT'});
  return {corners: value}; // The decoder checks convexity and normalizes winding, not the display.
}

function barcodeView(api: Barry, b: Barcode) {
  const hanXin = api.isBarcodeOf(b, 'HAN_XIN') ? b.hanXinInfo : null;
  const exact = api.isBarcodeOf(b, 'PDF417') ? b.pdf417Info
    : api.isBarcodeOf(b, 'DATA_MATRIX') ? b.dataMatrixInfo : api.isBarcodeOf(b, 'AZTEC') ? b.aztecInfo
    : api.isBarcodeOf(b, 'MAXICODE') ? b.maxicodeInfo : api.isBarcodeOf(b, 'DOTCODE') ? b.dotcodeInfo : hanXin;
  return {...b, text: exact && !exact.hasText ? null : b.text, payloadBytes: exact?.payloadBytes ?? null,
    ...(hanXin === null ? {} : {formatLabel: 'Han Xin Code'}),
    // subtype is a derived, non-enumerable getter. DataBar's extraPackets remain separate.
    pdf417Info: api.isBarcodeOf(b, 'PDF417') ? {...b.pdf417Info, subtype: b.pdf417Info.subtype} : null};
}

const advice: Record<BarryErrorCode, string> = {
  INVALID_ARGUMENT: 'Correct the input; this worker is reusable.', QUEUE_FULL: 'Busy; defer the next submission.',
  CLOSED: 'Open a worker to scan again.', INITIALIZATION_FAILED: 'Check deployment, asset versions and isolation before opening again.',
  OWNER_FAILED: 'The worker failed; dispose and explicitly open a replacement.'
};

/** No runtime Barry import, worker, camera or DOM access during server-side module evaluation. */
export function mount(root: HTMLElement): () => Promise<void> {
  const events = new AbortController();
  function element<K extends keyof HTMLElementTagNameMap>(id: string, tag: K): HTMLElementTagNameMap[K] {
    const el = root.querySelector(`${tag}#${id}`);
    if (!el) throw new Error(`Missing ${id}`);
    return el as HTMLElementTagNameMap[K];
  }
  const mode = element('mode', 'select'), ownerStatus = element('owner-status', 'output');
  const open = element('open', 'button'), close = element('close', 'button');
  const file = element('file', 'input'), formats = element('formats', 'select'), corners = element('corners', 'textarea');
  const budget = element('budget', 'input');
  const scan = element('scan', 'button'), find = element('find', 'button'), decode = element('decode', 'button');
  const cameraStart = element('start-camera', 'button'), cameraEnd = element('stop-camera', 'button');
  const video = element('camera-source', 'video'), cameraStatus = element('camera-status', 'output');
  const statistics = element('camera-stats', 'output'), preview = element('preview', 'canvas');
  const ctx = preview.getContext('2d');
  if (!ctx) throw new Error('A 2D canvas is required');
  const canvas = ctx;
  const cropMode = element('crop', 'select'), rotation = element('rotation', 'select');
  const mirror = element('mirror', 'input'), fit = element('fit', 'select');
  const transform = element('transform', 'pre'), pointer = element('pointer', 'output');
  const result = element('result', 'pre'), summary = element('summary', 'p'), error = element('error', 'pre');
  const listener = {signal: events.signal};
  const entry = new URL(root.dataset.barry!, document.baseURI).href;
  let api: Barry | undefined, owner: WorkerScanner | undefined;
  let transition = Promise.resolve(), lifecycle = 0, revision = 0, fileSelection = 0, nextFrame = 0;
  let selected: Still | undefined, proposals: Region[] | undefined, shownMatrix: DOMMatrix | undefined;
  let camera: AbortController | undefined, capture: CameraStop | undefined;
  let converted = 0, dropped = 0, inCameraCall = false, ticker = 0, busy = false;

  function updateControls() {
    const active = !!owner && ownerStatus.value === 'open';
    const canSubmit = active && !busy && !camera && !!selected;
    scan.disabled = find.disabled = !canSubmit;
    decode.disabled = !canSubmit || (!proposals && !corners.value.trim());
    open.disabled = !['closed', 'failed'].includes(ownerStatus.value);
    close.disabled = ['closed', 'closing'].includes(ownerStatus.value);
    cameraStart.disabled = !active || busy || !!camera;
    cameraEnd.disabled = !camera;
  }
  function setStatus(value: string) { ownerStatus.value = value; updateControls(); }
  function stats() {
    const value = JSON.stringify({converted, dropped: capture?.dropped ?? dropped, inFlight: inCameraCall});
    if (statistics.value !== value) statistics.value = value;
  }
  function tick() { stats(); if (camera) ticker = requestAnimationFrame(tick); }
  function clearError() { error.textContent = ''; delete error.dataset.code; }
  function report(cause: unknown, fallback: string) {
    const code = api?.classifyBarryError(cause) ?? (fallback === 'INITIALIZATION_FAILED' ? fallback : undefined);
    error.dataset.code = code ?? fallback;
    error.textContent = `${code ?? fallback}: ${String(cause)}${code ? ` ${advice[code]}` : ''}`;
    return code;
  }
  function invalidate(clearProposals = true) {
    ++revision;
    if (clearProposals) proposals = undefined;
    shownMatrix = undefined;
    canvas.resetTransform(); canvas.clearRect(0, 0, preview.width, preview.height);
    result.textContent = summary.textContent = transform.textContent = pointer.value = '';
  }
  function view(width: number, height: number, live: boolean): Layout {
    const crop = cropMode.value === 'center' ? {x: width / 4, y: height / 4, width: width / 2, height: height / 2}
      : {x: 0, y: 0, width, height};
    return {crop, matrix: previewMatrix(crop, Number(rotation.value) as Rotation, live && mirror.checked,
      preview, fit.value === 'cover' ? 'cover' : 'contain')};
  }
  function paint(frame: Pick<Still, 'still' | 'width' | 'height' | 'id'>, layout: Layout, regions: Region[]) {
    drawPreview(canvas, frame.still, layout.crop, layout.matrix, regions);
    shownMatrix = layout.matrix;
    const {a,b,c,d,e,f} = layout.matrix;
    transform.textContent = JSON.stringify({frameId: frame.id, matrix: [a,b,c,d,e,f], crop: layout.crop,
      width: frame.width, height: frame.height});
  }
  function show(api: Barry, operation: Operation, frame: Pick<Still, 'still' | 'width' | 'height' | 'id'>,
    layout: Layout, value: LocalizationResult | DecodingResult) {
    const records = 'barcodes' in value ? value.barcodes : value.regions;
    paint(frame, layout, records);
    const body = 'barcodes' in value ? {...value, barcodes: value.barcodes.map(b => barcodeView(api, b))} : value;
    result.textContent = JSON.stringify({operation, frameId: frame.id, ...body},
      (_key, v: unknown) => v instanceof Uint8Array ? Array.from(v) : v, 2);
    const stop = Object.entries(api.LocalizationStop).find(([, code]) => code === value.stopReason)?.[0];
    summary.textContent = `${records.length} ${operation === 'find' ? 'proposals' : 'reads'} returned. ` +
      (value.complete ? 'Completed.' : `Partial (${stop}); later reads may be missing.`);
  }
  function options(budgetMs: number): ScanOptions {
    switch (formats.value) {
      case 'none': return {budgetMs, symbologies: {enabled: []}};
      case 'micro': return {budgetMs, symbologies: {enabled: ['PDF417'], pdf417: {subtypes: ['MICROPDF417']}}};
      case 'retail': return {budgetMs, symbologies: {enabled: ['EAN_UPC']}};
      case 'hanxin': return {budgetMs, symbologies: {enabled: ['HAN_XIN']}};
      default: return {budgetMs}; // Omitted selection is not the empty selection.
    }
  }
  function stopCapture() {
    const stop = capture;
    camera?.abort(); camera = undefined; capture = undefined;
    stop?.(); dropped = stop?.dropped ?? dropped;
    cancelAnimationFrame(ticker); stats(); cameraStatus.value = 'stopped'; updateControls();
    return stop?.drained;
  }
  function switchOwner(wanted: Execution | null, terminal = false): Promise<void> {
    const request = ++lifecycle, previous = owner;
    owner = undefined; invalidate();
    const drained = stopCapture();
    if (!terminal) clearError();
    setStatus(previous || !wanted ? 'closing' : 'opening');
    transition = transition.then(async () => {
      // Never allocate a replacement while an earlier startup, admitted call or acknowledged close is pending.
      await Promise.all([drained, previous?.close()]);
      if (request !== lifecycle) return;
      if (!wanted) { setStatus(terminal ? 'failed' : 'closed'); return; }
      setStatus('opening');
      // The emitted HTML selects the installed asset tree by tarball hash; Barry is never bundled.
      const module: Barry = api ?? await import(entry);
      api = module;
      if (request !== lifecycle) return;
      const opened = await module.createWorkerScanner({execution: wanted});
      if (request !== lifecycle) { await opened.close(); return; }
      owner = opened; setStatus('open');
    }).catch((cause: unknown) => {
      if (request !== lifecycle) return;
      report(cause, 'INITIALIZATION_FAILED'); setStatus('failed');
    });
    return transition;
  }
  function callError(cause: unknown, worker: WorkerScanner, token: number) {
    if (owner !== worker) return; // Never let an obsolete worker tear down its replacement.
    const code = api?.classifyBarryError(cause);
    if (code === 'OWNER_FAILED' || code === 'CLOSED') {
      report(cause, 'APPLICATION_ERROR'); void switchOwner(null, true);
    } else if (revision === token) report(cause, 'APPLICATION_ERROR');
  }
  async function fileCall(operation: Operation) {
    const worker = owner, module = api, frame = selected, token = revision;
    if (!worker || !module || !frame || camera || busy) return;
    busy = true; clearError(); updateControls();
    const {width, height, pixels} = frame;
    const layout = view(width, height, false);
    try {
      if (!budget.validity.valid || !Number.isSafeInteger(budget.valueAsNumber))
        throw Object.assign(new RangeError('Expected a non-negative whole millisecond budget'), {barryCode: 'INVALID_ARGUMENT'});
      const settings = options(budget.valueAsNumber);
      let value: LocalizationResult | DecodingResult;
      if (operation === 'find') value = await worker.findRegionsGray(pixels, width, height, width, settings);
      else if (operation === 'scan') value = await worker.scanGray(pixels, width, height, width, settings);
      else {
        const json = corners.value.trim();
        const supplied = json ? [externalProposal(json)] : proposals;
        if (!supplied) return;
        value = await worker.decodeRegionsGray(pixels, width, height, width, supplied, settings);
      }
      if (revision !== token) return;
      if ('regions' in value) proposals = value.regions;
      show(module, operation, frame, layout, value);
    } catch (cause) { callError(cause, worker, token); }
    finally { busy = false; updateControls(); }
  }
  async function beginCapture() {
    const worker = owner, module = api;
    if (!worker || !module || busy || camera) return;
    invalidate(); ++fileSelection; clearError();
    const controller = new AbortController(); camera = controller;
    converted = dropped = 0; cameraStatus.value = 'starting'; tick(); updateControls();
    try {
      const stop = await startCamera(video, async frame => {
        const token = revision;
        if (controller.signal.aborted || worker !== owner || !frame.isCurrent()) return;
        const id = ++nextFrame, layout = view(frame.width, frame.height, true);
        ++converted; busy = inCameraCall = true; stats(); updateControls();
        try {
          const value = await worker.scanGray(frame.pixels, frame.width, frame.height, frame.width, options(frame.budgetMs));
          if (revision === token && frame.isCurrent() && !controller.signal.aborted)
            show(module, 'scan', {id, width: frame.width, height: frame.height, still: frame.still}, layout, value);
        } catch (cause) { callError(cause, worker, token); }
        finally { busy = inCameraCall = false; stats(); updateControls(); }
      }, controller.signal);
      if (controller.signal.aborted || camera !== controller) { stop(); await stop.drained; return; }
      capture = stop; cameraStatus.value = 'running';
    } catch (cause) { if (camera === controller) cameraFailure(cause); }
  }
  function cameraFailure(cause: unknown) {
    invalidate(); stopCapture(); cameraStatus.value = 'failed';
    report(cause, 'CAMERA_ERROR'); // File selection and an explicit camera retry remain available.
  }
  video.addEventListener('cameraerror', event => { if (camera) cameraFailure((event as CustomEvent<unknown>).detail); }, listener);
  file.addEventListener('change', async () => {
    stopCapture(); invalidate(); clearError(); selected = undefined; corners.value = ''; updateControls();
    const ticket = ++fileSelection, chosen = file.files?.[0];
    if (!chosen) return;
    try {
      const still = await readFileFrame(chosen, ++nextFrame);
      if (ticket !== fileSelection) return;
      selected = still; paint(still, view(still.width, still.height, false), []); updateControls();
    } catch (cause) { if (ticket === fileSelection) report(cause, 'IMAGE_INPUT'); }
  }, listener);
  for (const control of [formats, budget, cropMode, rotation, mirror, fit, corners]) {
    control.addEventListener(control === corners || control === budget ? 'input' : 'change', () => {
      invalidate(control === formats); clearError();
      if (!camera && selected) paint(selected, view(selected.width, selected.height, false), []);
      updateControls();
    }, listener);
  }
  preview.addEventListener('click', event => {
    if (!shownMatrix) return;
    const rect = preview.getBoundingClientRect();
    const {x,y} = submittedPoint(shownMatrix, (event.clientX - rect.left) * preview.width / rect.width,
      (event.clientY - rect.top) * preview.height / rect.height);
    pointer.value = JSON.stringify({x,y});
  }, listener);
  scan.addEventListener('click', () => void fileCall('scan'), listener);
  find.addEventListener('click', () => void fileCall('find'), listener);
  decode.addEventListener('click', () => void fileCall('decode'), listener);
  const selectedMode = (): Execution => mode.value === 'threads' ? 'threads' : 'serial';
  mode.addEventListener('change', () => void switchOwner(selectedMode()), listener);
  open.addEventListener('click', () => void switchOwner(selectedMode()), listener);
  close.addEventListener('click', () => void switchOwner(null), listener);
  cameraStart.addEventListener('click', () => void beginCapture(), listener);
  cameraEnd.addEventListener('click', () => void switchOwner(null), listener);
  void switchOwner(selectedMode());
  return () => { events.abort(); ++fileSelection; selected = undefined; return switchOwner(null); };
}

if (typeof document !== 'undefined') {
  let dispose: (() => Promise<void>) | undefined, draining: Promise<void> | undefined;
  let visible = true;
  async function start() {
    await draining;
    const root = document.getElementById('scanner-app');
    if (visible && root && !dispose) dispose = mount(root);
  }
  void start();
  window.addEventListener('pagehide', () => { visible = false; draining = dispose?.() ?? draining; dispose = undefined; });
  window.addEventListener('pageshow', () => { visible = true; void start(); });
}
