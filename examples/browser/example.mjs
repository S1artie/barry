// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/** Image decoding stays independent of the serialized worker owner. Revisions
 * reject stale display updates; they do not pretend to cancel native work. */
const $ = id => document.getElementById(id);
const familyFieldsets = {
  EAN_UPC: 'ean-upc-options',
  ITF: 'itf-options',
  QR_CODE: 'qr-options',
  PDF417: 'pdf417-options',
  GS1_DATABAR: 'databar-options',
};
const subtypeCheckbox = 'input[type="checkbox"][name$="-subtype"]';
const enabledSubtypes = family => Array.from(
  $(familyFieldsets[family]).querySelectorAll(`${subtypeCheckbox}:checked`), input => input.value);
let revision = 0, api = null, scanner = null, frame = null, busy = false, disposed = false;
let queue = Promise.resolve();
const status = text => { $('status').textContent = text; };
const formatLabels = {
  CODE_128: 'CODE_128', CODE_39: 'CODE_39', CODE_93: 'CODE_93',
  QR_CODE: 'QR Code', DATA_MATRIX: 'DATA_MATRIX', PDF417: 'PDF417',
  AZTEC: 'AZTEC', MAXICODE: 'MaxiCode', GS1_DATABAR: 'GS1 DataBar',
  DOTCODE: 'DotCode', EAN_UPC: 'EAN/UPC', ITF: 'ITF',
  HAN_XIN: 'Han Xin Code',
};
const qrSubtypeLabels = {MODEL_1: 'Model 1', MODEL_2: 'Model 2', MICRO_QR: 'Micro QR'};
const pdf417VariantLabels = {full: 'Full', compact: 'Compact', micro: 'MicroPDF417'};
const itfSubtypeLabels = {STANDARD: 'Standard ITF', IATA_2_OF_5: 'IATA 2 of 5', ITF_14: 'ITF-14'};
const dataBarLinkageLabel = {
  STANDALONE: 'Standalone',
  LINKED_UNREAD: 'Linked component unread — primary only',
  CC_A: 'CC-A',
  CC_B: 'CC-B',
};
const current = requested => !disposed && requested === revision;
function itfDigitBounds() {
  const itf = {};
  for (const [id, key] of [['itf-min-length', 'minLength'], ['itf-max-length', 'maxLength']]) {
    const text = $(id).value;
    if (text === '') continue;
    const value = Number(text);
    if (/[^0-9]/u.test(text) || !Number.isInteger(value) || value > 0x7fffffff) {
      throw new RangeError('ITF digit bounds must be blank or whole numbers from 0 to 2147483647.');
    }
    itf[key] = value;
  }
  if ((itf.maxLength ?? Infinity) < (itf.minLength ?? 0)) {
    throw new RangeError('Maximum ITF digits must be at least the minimum.');
  }
  return itf;
}

function controls() {
  $('file').disabled = $('format').disabled = $('reset-formats').disabled = disposed || !api;
  const selected = $('format').value;
  for (const [family, id] of Object.entries(familyFieldsets)) {
    $(id).disabled = disposed || !api || (selected !== '' && selected !== family);
  }
  const error = $('itf-bounds-error');
  let itf = null;
  try {
    itf = itfDigitBounds();
    error.textContent = '';
  } catch (cause) {
    error.textContent = cause.message;
  }
  error.hidden = itf !== null;
  $('scan').disabled = $('find').disabled = disposed || busy || !frame || !api || itf === null;
  $('cancel').disabled = disposed || !frame;
  return itf;
}
const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');

function clearResult() {
  $('payloads').replaceChildren();
  $('outlines').replaceChildren();
  $('result').textContent = '';
}

/** The summary is for reading; the clipboard gets the original scanner text. */
function copyButton(text) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = 'Copy exact text';
  button.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(text);
      if (button.isConnected) status('Copied exact decoded text.');
    } catch (error) {
      if (button.isConnected) status(`Cannot copy decoded text: ${error?.message ?? error}`);
    }
  });
  return button;
}

function showResult(width, height, result) {
  const outlines = $('outlines');
  outlines.setAttribute('viewBox', `0 0 ${width} ${height}`);
  for (const barcode of result.barcodes ?? []) {
    const item = document.createElement('li');
    if (api.isBarcodeOf(barcode, 'EAN_UPC')) {
      const retail = barcode.eanUpcInfo;
      const supplement = retail.supplement === null ? '' : ` · supplement ${retail.supplement}`;
      item.textContent = `${retail.subtype.replace('_', '-')}${supplement}: ${JSON.stringify(barcode.text)}`;
      item.append(copyButton(barcode.text));
      $('payloads').append(item);
      continue;
    }
    if (api.isBarcodeOf(barcode, 'ITF')) {
      const itf = barcode.itfInfo;
      item.textContent = `ITF (${itfSubtypeLabels[itf.subtype]}): ${JSON.stringify(barcode.text)}`;
      item.append(copyButton(barcode.text));
      $('payloads').append(item);
      continue;
    }
    if (api.isBarcodeOf(barcode, 'GS1_DATABAR')) {
      const dataBar = barcode.dataBarInfo;
      item.textContent = `GS1 DataBar (${dataBar.layout} · ${dataBarLinkageLabel[dataBar.linkage]}): ` +
        JSON.stringify(barcode.text.replaceAll('\x1d', '<GS>'));
      for (const packet of dataBar.extraPackets) {
        const extra = document.createElement('div');
        extra.textContent = `${packet.identifier}: 0x${hex(packet.bytes)}`;
        item.append(extra);
      }
      item.append(copyButton(barcode.text));
      $('payloads').append(item);
      continue;
    }
    if (api.isBarcodeOf(barcode, 'DOTCODE')) {
      const dotcode = barcode.dotcodeInfo;
      const payload = dotcode.hasText ? JSON.stringify(barcode.text.replaceAll('\x1d', '<GS>'))
        : `bytes 0x${hex(dotcode.payloadBytes)} (text unavailable)`;
      item.textContent = `DotCode (${dotcode.columns}×${dotcode.rows}${dotcode.gs1 ? ' · GS1' : ''}` +
        `${dotcode.readerProgramming ? ' · scanner programming data' : ''}): ${payload}`;
      if (dotcode.hasText) item.append(copyButton(barcode.text));
      $('payloads').append(item);
      continue;
    }
    let label = barcode.symbology, details = null, carrier = '';
    if (api.isBarcodeOf(barcode, 'MAXICODE')) {
      details = barcode.maxicodeInfo;
      label = `MaxiCode (mode ${details.mode}${details.mode === 6 ? ' — scanner programming data' : ''})`;
      if (details.postalCode !== null) carrier =
        `; postal code ${JSON.stringify(details.postalCode)}, country ${details.countryCode}, service class ${details.serviceClass}`;
    } else if (api.isBarcodeOf(barcode, 'AZTEC')) {
      details = barcode.aztecInfo;
      label += ` (${details.compact ? 'Compact' : 'Full-Range'})`;
    } else if (api.isBarcodeOf(barcode, 'QR_CODE')) {
      label = `QR Code (${qrSubtypeLabels[barcode.qrInfo.subtype]})`;
    } else if (api.isBarcodeOf(barcode, 'PDF417')) {
      details = barcode.pdf417Info;
      label += ` (${pdf417VariantLabels[details.variant]})`;
    } else if (api.isBarcodeOf(barcode, 'DATA_MATRIX')) {
      details = barcode.dataMatrixInfo;
    } else if (api.isBarcodeOf(barcode, 'HAN_XIN')) {
      details = barcode.hanXinInfo;
      label = `Han Xin Code (version ${details.version} · level ${details.level}${details.gs1 ? ' · GS1' : ''})`;
    }
    const payload = details?.hasText === false ? `bytes 0x${hex(details.payloadBytes)} (text unavailable)`
      : JSON.stringify(barcode.text);
    item.textContent = `${label}: ${payload}${carrier}`;
    if (details?.hasText !== false) item.append(copyButton(barcode.text));
    $('payloads').append(item);
  }

  for (const region of result.barcodes ?? result.regions) {
    const polygon = document.createElementNS(outlines.namespaceURI, 'polygon');
    const points = region.corners;
    polygon.setAttribute('points', `${points[0]},${points[1]} ${points[2]},${points[3]} ` +
      `${points[4]},${points[5]} ${points[6]},${points[7]}`);
    outlines.append(polygon);
  }
  $('result').textContent = JSON.stringify({ width, height, stride: width, result }, json, 2);
}

/** Preserve original counted bytes, never manufacture them from decoded text. */
function json(key, value) {
  // The PDF subtype is derived via a non-enumerable getter on the public record.
  if (key === 'pdf417Info' && value !== null) return {...value, subtype: value.subtype};
  if (value instanceof Uint8Array)
    return { bytes: Array.from(value), hex: hex(value) };
  return value;
}
const errorActions = {
  INVALID_ARGUMENT: 'Fix the input or settings; the worker can be reused',
  QUEUE_FULL: 'Worker busy; submit again when ready',
  INITIALIZATION_FAILED: 'Cannot initialize; check the complete SIMD-Wasm deployment',
  CLOSED: 'Worker closed; a new scan requires a new worker',
  OWNER_FAILED: 'Worker failed; discard it and explicitly start a new scan',
};
function showError(error, code) {
  clearResult();
  status(`${errorActions[code] ?? 'Error'}: ${error?.message ?? error}`);
}
/** A rejected operation must not prevent the trailing owner close from running. */
function enqueue(work) {
  queue = queue.then(work).catch(error => console.error('Barry owner operation failed:', error));
}

$('file').addEventListener('change', async () => {
  const requested = ++revision;
  frame = null;
  clearResult();
  const oldPreview = $('frame');
  oldPreview.width = oldPreview.height = 1;
  $('preview').hidden = true;
  controls();
  const file = $('file').files[0];
  if (!file) { status('Select a PNG or JPEG image, then click Scan or Find Regions.'); return; }
  status('Decoding image locally; no scan has started…');
  let bitmap = null, canvas = null;
  try {
    if (typeof createImageBitmap !== 'function')
      throw new Error('This browser needs createImageBitmap with EXIF orientation support.');
    // Decode frame 0 with the browser codec, applying EXIF before obtaining dimensions.
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
    if (!current(requested)) return;
    const { width, height } = bitmap;
    if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1 ||
        width > 65535 || height > 65535 || width * height > 100000000)
      throw new Error('Image dimensions must be 1..65535 with at most 100,000,000 pixels.');
    // Bound the canvas and final grayscale allocation before creating either.
    canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) throw new Error('The browser could not allocate a 2D image canvas. Try a smaller image.');
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0);
    const image = context.getImageData(0, 0, width, height);
    const rgba = image.data, pixels = new Uint8Array(width * height);
    // Yield between bounded conversion chunks so selection can invalidate a large image.
    for (let start = 0; start < pixels.length; start += 262144) {
      if (start !== 0) await new Promise(resolve => setTimeout(resolve, 0));
      if (!current(requested)) return;
      const end = Math.min(start + 262144, pixels.length);
      for (let i = start; i < end; i++) {
        const offset = i * 4;
        const gray = Math.floor((299 * rgba[offset] + 587 * rgba[offset + 1] + 114 * rgba[offset + 2] + 500) / 1000);
        pixels[i] = gray;
        rgba[offset] = rgba[offset + 1] = rgba[offset + 2] = gray;
        rgba[offset + 3] = 255;
      }
    }
    context.putImageData(image, 0, 0);
    if (!current(requested)) return;
    canvas.id = 'frame';
    canvas.setAttribute('aria-label', 'Normalized grayscale image submitted to the scanner');
    $('frame').replaceWith(canvas);
    $('preview').hidden = false;
    canvas = null; // The displayed preview now owns this canvas.
    frame = { pixels, width, height };
    status(`Ready: ${width} × ${height} normalized pixels. Click Scan or Find Regions.`);
  } catch (error) {
    if (current(requested)) showError(new Error(`Cannot decode this image: ${error?.message ?? error}. Select a valid PNG/JPEG within browser canvas limits.`));
  } finally {
    bitmap?.close();
    if (canvas) canvas.width = canvas.height = 1;
    controls();
  }
});

function changeFormats() {
  // Invalidate a pending recognition, but do not cancel a still-loading image
  // or touch its normalized preview.
  if (frame) {
    revision++;
    status('Format changed. Click Scan or Find Regions.');
  }
  clearResult();
  controls();
}
$('format').addEventListener('change', changeFormats);
for (const [family, id] of Object.entries(familyFieldsets)) {
  $(id).addEventListener(family === 'ITF' ? 'input' : 'change', changeFormats);
}
$('reset-formats').addEventListener('click', () => {
  $('format').value = '';
  for (const id of Object.values(familyFieldsets)) {
    for (const checkbox of $(id).querySelectorAll(subtypeCheckbox)) checkbox.checked = true;
  }
  $('databar-read-linked-component').checked = true;
  $('ean-upc-supplement').value = 'IGNORE';
  $('itf-min-length').value = $('itf-max-length').value = '';
  changeFormats();
});

async function loadPackage() {
  try {
    const response = await fetch('/barry/package.json');
    if (!response.ok) throw new Error(`Cannot read the Wasm package manifest (HTTP ${response.status}).`);
    const {barry: manifest} = await response.json();
    const incompatible = 'This example requires the matching worker13/options6 thirteen-family package.';
    if (manifest?.optionsContractVersion !== 6 || manifest.workerProtocolVersion !== 13 ||
        manifest.supportedSymbologies !== 0xfee70) {
      throw new Error(incompatible);
    }
    const imported = await import('/barry/index.mjs');
    const formats = Object.keys(formatLabels);
    if (imported.optionsContractVersion !== manifest.optionsContractVersion ||
        imported.workerProtocolVersion !== manifest.workerProtocolVersion ||
        !Array.isArray(imported.supportedSymbologies) || imported.supportedSymbologies.length !== formats.length ||
        formats.some((name, index) => name !== imported.supportedSymbologies[index])) {
      throw new Error(incompatible);
    }
    if (disposed) return;
    api = imported;
    for (const name of formats) {
      $('format').append(new Option(formatLabels[name], name));
    }
  } catch (error) {
    if (!disposed) showError(new Error(`Cannot load Barry: ${error?.message ?? error}. Serve the complete built Wasm package with serve.py.`));
  } finally { controls(); }
}
void loadPackage();

function submit(localize) {
  if (disposed || busy || !frame || !api) return;
  const bounds = controls();
  if (bounds === null) {
    clearResult();
    return;
  }
  const requested = revision, submitted = frame, format = $('format').value;
  const options = {symbologies: {
    enabled: format ? [format] : [...api.supportedSymbologies],
    eanUpc: {
      subtypes: enabledSubtypes('EAN_UPC'),
      supplement: $('ean-upc-supplement').value,
    },
    itf: {
      subtypes: enabledSubtypes('ITF'),
      ...bounds,
    },
    qr: {subtypes: enabledSubtypes('QR_CODE')},
    pdf417: {subtypes: enabledSubtypes('PDF417')},
    dataBar: {
      subtypes: enabledSubtypes('GS1_DATABAR'),
      readLinkedComponent: $('databar-read-linked-component').checked,
    },
  }};
  busy = true;
  controls();
  clearResult();
  status(localize ? 'Find Regions queued…' : 'Scan queued…');
  enqueue(async () => {
    try {
      if (!current(requested)) return;
      if (!scanner) {
        status('Initializing serial Wasm worker…');
        scanner = await api.createWorkerScanner({execution: 'serial'});
      }
      if (!current(requested)) return;
      status(localize ? 'Finding regions in the worker…' : 'Scanning normalized image in the worker…');
      const { pixels, width, height } = submitted;
      const result = localize
        ? await scanner.findRegionsGray(pixels, width, height, width, options)
        : await scanner.scanGray(pixels, width, height, width, options);
      if (!current(requested)) return;
      showResult(width, height, result);
      const count = localize ? `${result.regions.length} region(s)` : `${result.barcodes.length} decoded record(s)`;
      const stop = Object.entries(api.LocalizationStop).find(([, value]) => value === result.stopReason)[0];
      status(`Call settled: complete=${result.complete}, stopReason=${stop}; ${count}. Completion is not a quality guarantee.`);
    } catch (error) {
      const code = api.classifyBarryError(error);
      if ((code === 'CLOSED' || code === 'OWNER_FAILED') && scanner) {
        const poisoned = scanner; scanner = null;
        try { await poisoned.close(); }
        catch (closeError) { console.error('Barry failed owner shutdown:', closeError); }
      }
      if (current(requested)) showError(error, code);
    } finally {
      busy = false;
      controls();
    }
  });
}
$('scan').addEventListener('click', () => submit(false));
$('find').addEventListener('click', () => submit(true));
$('cancel').addEventListener('click', () => {
  if (!frame || disposed) return;
  revision++;
  clearResult();
  status('Cleared. Any active worker call drains without reporting a result.');
});

// Teardown is ordered after accepted work. Navigation cannot await its acknowledgement.
window.addEventListener('pagehide', () => {
  disposed = true;
  revision++;
  frame = null;
  clearResult();
  controls();
  enqueue(async () => {
    const owner = scanner; scanner = null;
    if (owner) await owner.close();
  });
});
window.addEventListener('pageshow', event => {
  if (event.persisted && disposed) status('This page was closed. Reload to create a new scanner.');
});
