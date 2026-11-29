// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

export interface Viewport { readonly width: number; readonly height: number }
export interface Crop extends Viewport { readonly x: number; readonly y: number }
export type Rotation = 0 | 90 | 180 | 270;
export type Fit = 'contain' | 'cover';

/** Submitted frame pixels -> preview backing pixels. Coordinates are pixel edges. */
export function previewMatrix(crop: Crop, rotation: Rotation, mirrored: boolean,
                              viewport: Viewport, fit: Fit): DOMMatrix {
  const { x, y, width, height } = crop;
  if (![x, y, width, height, viewport.width, viewport.height].every(Number.isFinite) ||
      Math.min(width, height, viewport.width, viewport.height) <= 0) {
    throw new RangeError('A finite crop and positive crop/viewport dimensions are required.');
  }
  // Shift the clockwise quarter-turn back into the positive quadrant.
  let turn: DOMMatrix;
  switch (rotation) {
    case 0:   turn = new DOMMatrix(); break;
    case 90:  turn = new DOMMatrix([0, 1, -1, 0, height, 0]); break;
    case 180: turn = new DOMMatrix([-1, 0, 0, -1, width, height]); break;
    case 270: turn = new DOMMatrix([0, -1, 1, 0, 0, width]); break;
    default: throw new RangeError('Rotation must be 0, 90, 180 or 270 degrees.');
  }
  const swapped = rotation === 90 || rotation === 270;
  const w = swapped ? height : width, h = swapped ? width : height;
  const sx = viewport.width / w, sy = viewport.height / h;
  if (fit !== 'contain' && fit !== 'cover') throw new RangeError('Unknown preview fit.');
  const scale = fit === 'cover' ? Math.max(sx, sy) : Math.min(sx, sy);
  const matrix = new DOMMatrix().translate((viewport.width - w * scale) / 2,
                                           (viewport.height - h * scale) / 2).scale(scale);
  if (mirrored) matrix.translateSelf(w, 0).scaleSelf(-1, 1);
  return matrix.multiplySelf(turn).translateSelf(-x, -y);
}

/** Convert a pointer already expressed in preview backing pixels, not CSS pixels. */
export function submittedPoint(matrix: DOMMatrixReadOnly, x: number, y: number): DOMPoint {
  return matrix.inverse().transformPoint({ x, y });
}

/** Paint a still snapshot and its polygons, never the current live video. */
export function drawPreview(ctx: CanvasRenderingContext2D, still: HTMLCanvasElement,
                            crop: Crop, matrix: DOMMatrixReadOnly,
                            regions: readonly { readonly corners: readonly number[] }[]): void {
  ctx.save();
  try {
    ctx.resetTransform();
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    ctx.setTransform(matrix);
    ctx.beginPath();
    ctx.rect(crop.x, crop.y, crop.width, crop.height);
    ctx.clip();
    ctx.drawImage(still, 0, 0);
    ctx.strokeStyle = '#00bd76';
    ctx.lineWidth = 2 / Math.hypot(matrix.a, matrix.b);
    for (const { corners } of regions) {
      ctx.beginPath();
      ctx.moveTo(corners[0]!, corners[1]!);
      for (let i = 2; i < 8; i += 2) ctx.lineTo(corners[i]!, corners[i + 1]!);
      ctx.closePath();
      ctx.stroke();
    }
  } finally {
    ctx.restore();
  }
}
