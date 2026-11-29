// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Reusable oriented-rectangle geometry and convex polygon clipping.
//! Coordinates and half-extents are image pixels; axes are normalized by public
//! rectangle operations. Two retained polygon banks alternate during clipping.
//! Fitted corners remain geometric coordinates even when integer bounds are clipped
//! to the image; right and bottom bounds are exclusive.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Reusable oriented geometry with retained fixed-capacity clipping banks.
#[derive(Debug)]
pub struct Geometry {
    /// Retained interleaved x/y polygon bank used as the active clipping input.
    pub clip_a: crate::buffers::F64Buffer,
    /// Retained interleaved x/y polygon bank used for clipping output.
    pub clip_b: crate::buffers::F64Buffer,
    /// Number of active polygon vertices, not coordinate elements.
    pub clip_count: i64,
    /// Four fitted image-pixel (x,y) pairs; geometry is not clipped to integer bounds.
    pub corners: crate::buffers::F64Buffer,
    /// Inclusive clipped left pixel bound.
    pub left: i64,
    /// Inclusive clipped top pixel bound.
    pub top: i64,
    /// Exclusive clipped right pixel bound.
    pub right: i64,
    /// Exclusive clipped bottom pixel bound.
    pub bottom: i64,
}

impl Geometry {
    /// Allocate two 32-coordinate clipping banks and eight fitted corner coordinates; initialize empty bounds.
    pub fn new() -> Self {
        let mut __field_clip_a: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_clip_b: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_clip_count = 0;
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_left = 0;
        let mut __field_top = 0;
        let mut __field_right = 0;
        let mut __field_bottom = 0;
        '__ctor_1: {
            __field_clip_a = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_clip_b = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_clip_count = 0_i64;
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_left = 0_i64;
            __field_top = 0_i64;
            __field_right = 0_i64;
            __field_bottom = 0_i64;
        }
        Geometry {
            clip_a: __field_clip_a,
            clip_b: __field_clip_b,
            clip_count: __field_clip_count,
            corners: __field_corners,
            left: __field_left,
            top: __field_top,
            right: __field_right,
            bottom: __field_bottom,
        }
    }

    /// Seed the clipping polygon from a center, unit axis and pixel half-extents.
    /// Writes four interleaved x/y vertices into the retained first clipping bank.
    pub fn _rectangle(&mut self, cx: f64, cy: f64, ux: f64, uy: f64, hw: f64, hh: f64) {
        let hx: f64 = ux * hw;
        let hy: f64 = uy * hw;
        let vx: f64 = (-uy) * hh;
        let vy: f64 = ux * hh;
        { let __barry_value = (cx - hx) - vx; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cy - hy) - vy; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cx + hx) - vx; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cy + hy) - vy; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cx + hx) + vx; let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cy + hy) + vy; let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cx - hx) + vx; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = (cy - hy) + vy; let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.clip_a[__barry_index] = __barry_value; };
        { let __barry_value = 4_i64; self.clip_count = __barry_value; };
    }

    /// Clip the current polygon against dot(point-center, normal) <= extent.
    /// Intersections are written to the second bank then copied back; no result borrow
    /// escapes, and an empty polygon remains empty.
    pub fn _clip(&mut self, cx: f64, cy: f64, nx: f64, ny: f64, extent: f64) {
        let count: i64 = self.clip_count;
        if count == 0_i64 {
            return;
        }
        let mut output_count: i64 = 0_i64;
        let mut previous_x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((count - 1_i64) * 2_i64)]));
        let mut previous_y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(((count - 1_i64) * 2_i64) + 1_i64)]));
        let mut previous_distance: f64 = extent - (((previous_x - cx) * nx) + ((previous_y - cy) * ny));
        let mut i: i64 = 0_i64;
        while i < count {
            let current_x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(i * 2_i64)]));
            let current_y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
            let current_distance: f64 = extent - (((current_x - cx) * nx) + ((current_y - cy) * ny));
            let mut crossing: bool = false;
            if (previous_distance < 0.0_f64) && (current_distance > 0.0_f64) {
                crossing = true;
            }
            if (previous_distance > 0.0_f64) && (current_distance < 0.0_f64) {
                crossing = true;
            }
            if crossing {
                let t: f64 = (previous_distance as f64) / ((previous_distance - current_distance) as f64);
                { let __barry_value = previous_x + ((current_x - previous_x) * t); let __barry_index = crate::numeric::checked_scratch_index(output_count * 2_i64); self.clip_b[__barry_index] = __barry_value; };
                { let __barry_value = previous_y + ((current_y - previous_y) * t); let __barry_index = crate::numeric::checked_scratch_index((output_count * 2_i64) + 1_i64); self.clip_b[__barry_index] = __barry_value; };
                output_count += 1_i64;
            }
            if current_distance >= 0.0_f64 {
                { let __barry_value = current_x; let __barry_index = crate::numeric::checked_scratch_index(output_count * 2_i64); self.clip_b[__barry_index] = __barry_value; };
                { let __barry_value = current_y; let __barry_index = crate::numeric::checked_scratch_index((output_count * 2_i64) + 1_i64); self.clip_b[__barry_index] = __barry_value; };
                output_count += 1_i64;
            }
            previous_x = current_x;
            previous_y = current_y;
            previous_distance = current_distance;
            i += 1_i64;
        }
        i = 0_i64;
        while i < (output_count * 2_i64) {
            { let __barry_value = to_f64(&(self.clip_b[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.clip_a[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        { let __barry_value = output_count; self.clip_count = __barry_value; };
    }

    /// Return convex intersection area divided by union area for two oriented rectangles.
    /// Centers and half-extents are pixels; nonpositive extents or zero axes return zero.
    /// Normalizes both axes and reuses this object's clipping scratch.
    pub fn oriented_iou(&mut self, acx: f64, acy: f64, mut aux: f64, mut auy: f64, ahw: f64, ahh: f64, bcx: f64, bcy: f64, mut bux: f64, mut buy: f64, bhw: f64, bhh: f64) -> f64 {
        if (ahw <= 0.0_f64) || (ahh <= 0.0_f64) || (bhw <= 0.0_f64) || (bhh <= 0.0_f64) {
            return 0.0_f64;
        }
        let anorm: f64 = sqrt((aux * aux) + (auy * auy));
        let bnorm: f64 = sqrt((bux * bux) + (buy * buy));
        if (anorm <= 0.0_f64) || (bnorm <= 0.0_f64) {
            return 0.0_f64;
        }
        aux = (aux as f64) / (anorm as f64);
        auy = (auy as f64) / (anorm as f64);
        bux = (bux as f64) / (bnorm as f64);
        buy = (buy as f64) / (bnorm as f64);
        self._rectangle(acx, acy, aux, auy, ahw, ahh);
        self._clip(bcx, bcy, bux, buy, bhw);
        self._clip(bcx, bcy, -bux, -buy, bhw);
        self._clip(bcx, bcy, -buy, bux, bhh);
        self._clip(bcx, bcy, buy, -bux, bhh);
        if self.clip_count < 3_i64 {
            return 0.0_f64;
        }
        // Translate to the first vertex before the triangle-area sum to avoid
        // subtracting large absolute pixel-coordinate products.
        let origin_x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(0_i64)]));
        let origin_y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(1_i64)]));
        let mut twice_area: f64 = 0.0_f64;
        let mut i: i64 = 1_i64;
        while (i + 1_i64) < self.clip_count {
            let mut px: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(i * 2_i64)]));
            let mut py: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
            let mut qx: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((i + 1_i64) * 2_i64)]));
            let mut qy: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(((i + 1_i64) * 2_i64) + 1_i64)]));
            px -= origin_x;
            py -= origin_y;
            qx -= origin_x;
            qy -= origin_y;
            twice_area += (px * qy) - (py * qx);
            i += 1_i64;
        }
        if twice_area < 0.0_f64 {
            twice_area = -twice_area;
        }
        let mut intersection: f64 = twice_area * 0.5_f64;
        let area_a: f64 = (4.0_f64 * ahw) * ahh;
        let area_b: f64 = (4.0_f64 * bhw) * bhh;
        if intersection > area_a {
            intersection = area_a;
        }
        if intersection > area_b {
            intersection = area_b;
        }
        let union: f64 = (area_a + area_b) - intersection;
        if (intersection <= 0.0_f64) || (union <= 0.0_f64) {
            return 0.0_f64;
        }
        // Quantize the overlap score to 1e-9 before downstream comparisons;
        // the order and rounding here are part of candidate tie behavior.
        let mut score: f64 = (floor((((intersection as f64) / (union as f64)) * 1000000000.0_f64) + 0.5_f64) as f64) / (1000000000.0_f64 as f64);
        if score > 1.0_f64 {
            score = 1.0_f64;
        }
        return score;
    }

    /// Set fitted pixel corners and image-clipped integer bounds for an oriented rectangle.
    /// Clears old geometry first; degenerate input therefore cannot retain stale bounds.
    /// Corners are not clipped, while right/bottom are exclusive within width/height.
    pub fn set_rectangle(&mut self, cx: f64, cy: f64, mut ux: f64, mut uy: f64, hw: f64, hh: f64, width: i64, height: i64) {
        { let __barry_value = 0_i64; self.left = __barry_value; };
        { let __barry_value = 0_i64; self.top = __barry_value; };
        { let __barry_value = 0_i64; self.right = __barry_value; };
        { let __barry_value = 0_i64; self.bottom = __barry_value; };
        let mut i: i64 = 0_i64;
        while i < 8_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        let norm: f64 = sqrt((ux * ux) + (uy * uy));
        if (hw <= 0.0_f64) || (hh <= 0.0_f64) || (norm <= 0.0_f64) {
            return;
        }
        ux = (ux as f64) / (norm as f64);
        uy = (uy as f64) / (norm as f64);
        self._rectangle(cx, cy, ux, uy, hw, hh);
        let mut first: i64 = 0_i64;
        let mut min_x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(0_i64)]));
        let mut max_x: f64 = min_x;
        let mut min_y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(1_i64)]));
        let mut max_y: f64 = min_y;
        i = 1_i64;
        while i < 4_i64 {
            let x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(i * 2_i64)]));
            let y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
            let first_x: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(first * 2_i64)]));
            let first_y: f64 = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]));
            if (y < first_y) || ((y == first_y) && (x < first_x)) {
                first = i;
            }
            if x < min_x {
                min_x = x;
            }
            if x > max_x {
                max_x = x;
            }
            if y < min_y {
                min_y = y;
            }
            if y > max_y {
                max_y = y;
            }
            i += 1_i64;
        }
        i = 0_i64;
        while i < 4_i64 {
            let mut source: i64 = first + i;
            if source >= 4_i64 {
                source -= 4_i64;
            }
            { let __barry_value = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index(source * 2_i64)])); let __barry_index = crate::numeric::checked_scratch_index(i * 2_i64); self.corners[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(self.clip_a[crate::numeric::checked_scratch_index((source * 2_i64) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64); self.corners[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        let mut left: i64 = to_i64(&(floor(min_x)));
        let mut top: i64 = to_i64(&(floor(min_y)));
        let mut right: i64 = to_i64(&(ceil(max_x)));
        let mut bottom: i64 = to_i64(&(ceil(max_y)));
        if left < 0_i64 {
            left = 0_i64;
        }
        if left > width {
            left = width;
        }
        if top < 0_i64 {
            top = 0_i64;
        }
        if top > height {
            top = height;
        }
        if right < 0_i64 {
            right = 0_i64;
        }
        if right > width {
            right = width;
        }
        if bottom < 0_i64 {
            bottom = 0_i64;
        }
        if bottom > height {
            bottom = height;
        }
        { let __barry_value = left; self.left = __barry_value; };
        { let __barry_value = top; self.top = __barry_value; };
        { let __barry_value = right; self.right = __barry_value; };
        { let __barry_value = bottom; self.bottom = __barry_value; };
    }
}
