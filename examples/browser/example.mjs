// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
const form = document.querySelector('form');
const file = document.querySelector('#file');
const scanButton = document.querySelector('#scan');
const status = document.querySelector('#status');
const output = document.querySelector('#result');
let scanner, pending;
let leaving = false;

async function grayscale(image) {
  const bitmap = await createImageBitmap(image, {imageOrientation: 'from-image'});
  try {
    const {width, height} = bitmap;
    if (width > 65535 || height > 65535 || width * height > 100_000_000) {
      throw new Error('Image exceeds Barry’s dimension limits.');
    }
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Could not create an image canvas.');
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0);
    const {data} = ctx.getImageData(0, 0, width, height);
    const pixels = new Uint8Array(width * height);
    for (let i = 0, j = 0; i < pixels.length; i++, j += 4) {
      pixels[i] = Math.floor((299 * data[j] + 587 * data[j + 1] + 114 * data[j + 2] + 500) / 1000);
    }
    return {pixels, width, height};
  } finally {
    bitmap.close();
  }
}

function describe(barcode) {
  const info = barcode.dataMatrixInfo ?? barcode.pdf417Info ?? barcode.aztecInfo
    ?? barcode.maxicodeInfo ?? barcode.dotcodeInfo ?? barcode.hanXinInfo;
  return {symbology: barcode.symbology, text: info?.hasText === false ? null : barcode.text,
    payloadBytes: info ? Array.from(info.payloadBytes) : null,
    extraPackets: barcode.dataBarInfo?.extraPackets ?? [], corners: barcode.corners,
    left: barcode.left, top: barcode.top, right: barcode.right, bottom: barcode.bottom};
}

async function scan(image) {
  let phase = 'Image';
  try {
    const {pixels, width, height} = await grayscale(image);
    if (leaving) return;
    if (!scanner) {
      phase = 'Startup';
      const {createWorkerScanner} = await import('./barry/index.mjs');
      scanner = await createWorkerScanner({execution: 'serial'});
    }
    if (leaving) return;
    phase = 'Scan';
    const result = await scanner.scanGray(pixels, width, height, width, {budgetMs: 5000});
    if (leaving) return;
    output.textContent = JSON.stringify({width, height, complete: result.complete,
      stopReason: result.stopReason, barcodes: result.barcodes.map(describe)}, null, 2);
    status.textContent = result.complete
      ? (result.barcodes.length ? 'Scan complete.' : 'No barcodes read.')
      : 'Scan stopped early; showing any reads found.';
  } catch (error) {
    if (leaving) return;
    if (scanner?.status === 'failed') {
      const failed = scanner;
      scanner = undefined;
      status.textContent = `Worker failed: ${error.message}. Click Scan to start a new worker.`;
      await failed.close().catch(console.error);
    } else {
      status.textContent = `${phase} failed: ${error.message}`;
    }
  }
}

file.addEventListener('change', () => {
  output.textContent = '';
  status.textContent = '';
});

form.addEventListener('submit', event => {
  event.preventDefault();
  if (pending || leaving || !file.files[0]) return;
  file.disabled = scanButton.disabled = true;
  output.textContent = '';
  status.textContent = 'Scanning…';
  pending = scan(file.files[0]).finally(() => {
    pending = undefined;
    file.disabled = scanButton.disabled = false;
  });
});

window.addEventListener('pagehide', async event => {
  if (event.persisted) return; // A cached page may be restored with the same worker.
  leaving = true;
  await pending;
  await scanner?.close().catch(console.error);
});
