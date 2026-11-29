// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Grid-to-image projective fitting without temporary heap storage.
//! Corners are four ordered image-space (x,y) pairs. The output is a row-major
//! 3-by-3 homography; divide the first two homogeneous coordinates by the third.
//! Finite-value, determinant and positive-denominator checks reject singular maps.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Fit grid corners (0,0), (columns,0), (columns,rows), (0,rows) to four pixel corners.
/// Requires at least eight corner and nine output elements; invalid positive grid
/// dimensions or NaN deadlines panic. Returns false for expiry/nonfinite/singular
/// geometry. Validation precedes stores, but the final clock check can return false
/// after all nine coefficients have been written; false is not an output commit.
pub fn quad_homography(corners: &[f64], mut columns: f64, mut rows: f64, out: &mut [f64], deadline: f64) -> bool {
assert!(corners.len() >= 8 && out.len() >= 9, "short projective buffers");

    if (!f64_isfinite(columns)) || (columns <= 0.0_f64) || (!f64_isfinite(rows)) || (rows <= 0.0_f64) {
        panic!("{}", "invalid projective grid dimensions".to_string());
    }
    if deadline != deadline {
        panic!("{}", "invalid projective deadline".to_string());
    }
    columns = to_f64(&(columns));
    rows = to_f64(&(rows));
    if perf_counter() >= deadline {
        return false;
    }
    let x0: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(0_i64)]));
    let y0: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(1_i64)]));
    let x1: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64)]));
    let y1: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(3_i64)]));
    let x2: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(4_i64)]));
    let y2: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(5_i64)]));
    let x3: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(6_i64)]));
    let y3: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(7_i64)]));
    if (!f64_isfinite(x0)) || (!f64_isfinite(y0)) || (!f64_isfinite(x1)) || (!f64_isfinite(y1)) || (!f64_isfinite(x2)) || (!f64_isfinite(y2)) || (!f64_isfinite(x3)) || (!f64_isfinite(y3)) {
        return false;
    }
    let dx1: f64 = x1 - x2;
    let dx2: f64 = x3 - x2;
    let dx3: f64 = ((x0 - x1) + x2) - x3;
    let dy1: f64 = y1 - y2;
    let dy2: f64 = y3 - y2;
    let dy3: f64 = ((y0 - y1) + y2) - y3;
    if (!f64_isfinite(dx1)) || (!f64_isfinite(dx2)) || (!f64_isfinite(dx3)) || (!f64_isfinite(dy1)) || (!f64_isfinite(dy2)) || (!f64_isfinite(dy3)) {
        return false;
    }
    let determinant: f64 = (dx1 * dy2) - (dx2 * dy1);
    if (!f64_isfinite(determinant)) || ((determinant).abs() < 1e-10_f64) {
        return false;
    }
    let mut g: f64 = (((dx3 * dy2) - (dx2 * dy3)) as f64) / (determinant as f64);
    let mut h: f64 = (((dx1 * dy3) - (dx3 * dy1)) as f64) / (determinant as f64);
    if (!f64_isfinite(g)) || (!f64_isfinite(h)) {
        return false;
    }
    let w1: f64 = 1.0_f64 + g;
    let w3: f64 = 1.0_f64 + h;
    let w2: f64 = w1 + h;
    if (!f64_isfinite(w1)) || (!f64_isfinite(w3)) || (!f64_isfinite(w2)) || ({ let __barry_extreme_0: f64 = w1; let __barry_extreme_1: f64 = w3; let __barry_extreme_2: f64 = w2; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 < __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 < __barry_extreme { __barry_extreme = __barry_extreme_2; } __barry_extreme } <= 1e-10_f64) {
        return false;
    }
    let a: f64 = (((x1 - x0) + (g * x1)) as f64) / (columns as f64);
    let b: f64 = (((x3 - x0) + (h * x3)) as f64) / (rows as f64);
    let c: f64 = x0;
    let d: f64 = (((y1 - y0) + (g * y1)) as f64) / (columns as f64);
    let e: f64 = (((y3 - y0) + (h * y3)) as f64) / (rows as f64);
    let f: f64 = y0;
    g /= columns;
    h /= rows;
    if (!f64_isfinite(a)) || (!f64_isfinite(b)) || (!f64_isfinite(d)) || (!f64_isfinite(e)) || (!f64_isfinite(g)) || (!f64_isfinite(h)) {
        return false;
    }
    if perf_counter() >= deadline {
        return false;
    }
    { let __barry_value = a; let __barry_index = crate::numeric::checked_scratch_index(0_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = b; let __barry_index = crate::numeric::checked_scratch_index(1_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = c; let __barry_index = crate::numeric::checked_scratch_index(2_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = d; let __barry_index = crate::numeric::checked_scratch_index(3_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = e; let __barry_index = crate::numeric::checked_scratch_index(4_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = f; let __barry_index = crate::numeric::checked_scratch_index(5_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = g; let __barry_index = crate::numeric::checked_scratch_index(6_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = h; let __barry_index = crate::numeric::checked_scratch_index(7_i64); out[__barry_index] = __barry_value; };
    { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(8_i64); out[__barry_index] = __barry_value; };
    return perf_counter() < deadline;
}
