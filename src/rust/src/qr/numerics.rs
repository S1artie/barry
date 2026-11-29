// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! QR geometry and observation kernels. Homographies map module coordinates to source-image coordinates (x right/y down). Sampling uses pixel centers: subtract half a pixel, clamp interpolation at the final valid pixel, and mark off-image samples invalid. Grayscale spans use byte stride and need only the visible final row. Caller-provided slices are overwritten in place; closed backends panic and deadlines leave partially written scratch, not completed observations.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::buffers::{F64Buffer, filled_f64};



/// Score five run lengths against the 1:1:3:1:1 finder ratio; pitch below 0.65 pixels yields the rejection score 100.
pub fn qr_finder_ratio(a: f64, b: f64, c: f64, d: f64, e: f64) -> f64 {
    let pitch: f64 = (((((a + b) + c) + d) + e) as f64) / (7.0_f64 as f64);
    if pitch < 0.65_f64 {
        return 100.0_f64;
    }
    let error: f64 = (((((((a - pitch)).abs() + ((b - pitch)).abs()) + ((c - (3.0_f64 * pitch))).abs()) + ((d - pitch)).abs()) + ((e - pitch)).abs()) as f64) / ((7.0_f64 * pitch) as f64);
    if ({ let __barry_extreme_0: f64 = a; let __barry_extreme_1: f64 = b; let __barry_extreme_2: f64 = d; let __barry_extreme_3: f64 = e; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 < __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 < __barry_extreme { __barry_extreme = __barry_extreme_2; } if __barry_extreme_3 < __barry_extreme { __barry_extreme = __barry_extreme_3; } __barry_extreme } < (0.25_f64 * pitch)) || ({ let __barry_extreme_0: f64 = a; let __barry_extreme_1: f64 = b; let __barry_extreme_2: f64 = d; let __barry_extreme_3: f64 = e; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 > __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 > __barry_extreme { __barry_extreme = __barry_extreme_2; } if __barry_extreme_3 > __barry_extreme { __barry_extreme = __barry_extreme_3; } __barry_extreme } > (2.0_f64 * pitch)) {
        return 100.0_f64;
    }
    if (c < (1.5_f64 * pitch)) || (c > (4.5_f64 * pitch)) {
        return 100.0_f64;
    }
    return error;
}

/// Return the expected finder/timing module at (x,y), or -1 when the position supplies no fixed structural evidence.
pub fn qr_source_expected(x: i64, y: i64, size: i64) -> i64 {
    let mut fx: i64 = -1_i64;
    let mut fy: i64 = -1_i64;
    if (x < 7_i64) && (y < 7_i64) {
        fx = x;
        fy = y;
    } else if (x >= (size - 7_i64)) && (y < 7_i64) {
        fx = (x - size) + 7_i64;
        fy = y;
    } else if (x < 7_i64) && (y >= (size - 7_i64)) {
        fx = x;
        fy = (y - size) + 7_i64;
    }
    if fx >= 0_i64 {
        if (fx == 0_i64) || (fx == 6_i64) || (fy == 0_i64) || (fy == 6_i64) || ((fx >= 2_i64) && (fx <= 4_i64) && (fy >= 2_i64) && (fy <= 4_i64)) {
            return 1_i64;
        }
        return 0_i64;
    }
    if ((x == 7_i64) && ((y < 8_i64) || (y >= (size - 8_i64)))) || ((y == 7_i64) && ((x < 8_i64) || (x >= (size - 8_i64)))) || ((x == (size - 8_i64)) && (y < 8_i64)) || ((y == (size - 8_i64)) && (x < 8_i64)) {
        return 0_i64;
    }
    if (y == 6_i64) && (x >= 8_i64) && (x < (size - 8_i64)) {
        return 1_i64 - ({ let __barry_left: i64 = x; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
    }
    if (x == 6_i64) && (y >= 8_i64) && (y < (size - 8_i64)) {
        return 1_i64 - ({ let __barry_left: i64 = y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
    }
    return -1_i64;
}

/// Project an interleaved (u,v) pair in place with eight homography coefficients and implicit final coefficient one.
#[inline(always)]
fn project_point_coefficients(
    h0: f64, h1: f64, h2: f64, h3: f64, h4: f64, h5: f64, h6: f64, h7: f64,
    points: &mut [f64], i: i64,
) {
    let u = points[crate::numeric::checked_scratch_index(2 * i)];
    let v = points[crate::numeric::checked_scratch_index(2 * i + 1)];
    let denominator = ((h6 * u) + (h7 * v)) + 1.0;
    let mut px = -1000000000000.0;
    let mut py = -1000000000000.0;
    if !(denominator.abs() < 1e-10) {
        px = (((h0 * u) + (h1 * v)) + h2) / denominator;
        py = (((h3 * u) + (h4 * v)) + h5) / denominator;
    }
    points[crate::numeric::checked_scratch_index(2 * i)] = px;
    points[crate::numeric::checked_scratch_index(2 * i + 1)] = py;
}

/// Project point i in place using homography coefficients beginning at homography_offset.
#[inline(always)]
pub fn barry_core__qr_project_point(homography: &[f64], homography_offset: i64, points: &mut [f64], i: i64) {
    project_point_coefficients(
        homography[crate::numeric::checked_scratch_index(homography_offset)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 1)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 2)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 3)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 4)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 5)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 6)],
        homography[crate::numeric::checked_scratch_index(homography_offset + 7)],
        points, i,
    );
}

/// Bilinearly sample a source point into `values[i]` and `valid[i]`; points outside the image are invalid, not dark evidence.
#[inline(always)]
pub(crate) fn barry_core__qr_sample_point(pixels: BarryGray, width: i64, height: i64, stride: i64, mut x: f64, mut y: f64, values: &mut [f64], valid: &mut [i64], i: i64) {
    if (x >= 0.0_f64) && (y >= 0.0_f64) && (x < to_f64(&(width))) && (y < to_f64(&(height))) {
        x = maximum(0.0_f64, minimum(to_f64(&((width - 1_i64))), x - 0.5_f64));
        y = maximum(0.0_f64, minimum(to_f64(&((height - 1_i64))), y - 0.5_f64));
        let ix: i64 = to_i64(&(floor(x)));
        let iy: i64 = to_i64(&(floor(y)));
        let jx: i64 = minimum(ix + 1_i64, width - 1_i64);
        let jy: i64 = minimum(iy + 1_i64, height - 1_i64);
        let fx: f64 = x - to_f64(&(ix));
        let fy: f64 = y - to_f64(&(iy));
        let a: f64 = (to_f64(&(pixels.get((iy * stride) + ix))) * (1.0_f64 - fx)) + (to_f64(&(pixels.get((iy * stride) + jx))) * fx);
        let b: f64 = (to_f64(&(pixels.get((jy * stride) + ix))) * (1.0_f64 - fx)) + (to_f64(&(pixels.get((jy * stride) + jx))) * fx);
        { let __barry_value = (a * (1.0_f64 - fy)) + (b * fy); let __barry_index = crate::numeric::checked_scratch_index(i); values[__barry_index] = __barry_value; };
        { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); valid[__barry_index] = __barry_value; };
    } else {
        valid[crate::numeric::checked_scratch_index(i)] = 0;
        values[crate::numeric::checked_scratch_index(i)] = 0.0;
    }
}

/// Project count interleaved points starting at first; false means the absolute deadline interrupted the span.
pub fn barry_core__qr_project_span(homography: &[f64], homography_offset: i64, points: &mut [f64], first: i64, count: i64, deadline: f64) -> bool {
    let _i: i64 = 0_i64;
    for i in first..(first + count) {
        if (({ let __barry_left: i64 = i - first; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        { let __barry_arg_1 = homography_offset; let __barry_arg_3 = i; barry_core__qr_project_point(&*homography, __barry_arg_1, &mut *points, __barry_arg_3) };
    }
    return perf_counter() < deadline;
}

/// Sort finder indices with associated keys for source assembly, stopping on the original deadline.
pub fn barry_core__qr_source_order(finders: &[f64], finder_count: i64, indices: &mut [i64], keys: &mut [f64], deadline: f64) -> bool {
    for i in 0_i64..finder_count {
        if perf_counter() >= deadline {
            return false;
        }
        let quality: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index((i * 8_i64) + 7_i64)]));
        let mut position: i64 = i;
        while (position > 0_i64) && (quality < to_f64(&(keys[crate::numeric::checked_scratch_index(position - 1_i64)]))) {
            { let __barry_value = indices[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); indices[__barry_index] = __barry_value; };
            { let __barry_value = keys[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
            position -= 1_i64;
        }
        { let __barry_value = to_i64(&(i)); let __barry_index = crate::numeric::checked_scratch_index(position); indices[__barry_index] = __barry_value; };
        { let __barry_value = quality; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
    }
    return true;
}

/// Select nearby unused finder candidates while honoring revision-matched negative source evidence; write indices/keys to bounded scratch.
pub fn barry_core__qr_source_neighbors(finders: &[f64], finder_count: i64, anchor: i64, used: &[i64], revisions: &[i64], source_revisions: &[i64], source_states: &[i64], neighbors: &mut [i64], keys: &mut [f64], meta: &mut [i64]) -> i64 {
    let mut count: i64 = 0_i64;
    if finder_count == 0_i64 {
        return 0_i64;
    }
    let offset: i64 = anchor * 8_i64;
    let anchor_x: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index(offset)]));
    let anchor_y: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index(offset + 1_i64)]));
    let anchor_pitch: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index(offset + 2_i64)]));
    let polarity: i64 = to_i64(&(finders[crate::numeric::checked_scratch_index(offset + 5_i64)]));
    let anchor_negative: bool = (to_i64(&(revisions[crate::numeric::checked_scratch_index(anchor)])) != 9223372036854775807_i64) && (source_revisions[crate::numeric::checked_scratch_index(anchor)] == (to_i64(&(revisions[crate::numeric::checked_scratch_index(anchor)])) + 1_i64)) && (source_states[crate::numeric::checked_scratch_index(anchor)] < 0_i64);
    let mut position: i64;
    for b in 0_i64..finder_count {
        let other: i64 = b * 8_i64;
        if (b != anchor) && (used[crate::numeric::checked_scratch_index(b)] == 0_i64) && (to_i64(&(finders[crate::numeric::checked_scratch_index(other + 5_i64)])) == polarity) {
            if anchor_negative && (to_i64(&(revisions[crate::numeric::checked_scratch_index(b)])) != 9223372036854775807_i64) && (source_revisions[crate::numeric::checked_scratch_index(b)] == (to_i64(&(revisions[crate::numeric::checked_scratch_index(b)])) + 1_i64)) && (source_states[crate::numeric::checked_scratch_index(b)] < 0_i64) {
                continue;
            }
            let dx: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index(other)])) - anchor_x;
            let dy: f64 = to_f64(&(finders[crate::numeric::checked_scratch_index(other + 1_i64)])) - anchor_y;
            let distance: f64 = (dx * dx) + (dy * dy);
            let pitch: f64 = (to_f64(&(finders[crate::numeric::checked_scratch_index(other + 2_i64)])) + anchor_pitch) * 0.5_f64;
            let modules: f64 = (sqrt(distance) as f64) / (pitch as f64);
            if (modules < 9.0_f64) || (modules > 250.0_f64) {
                continue;
            }
            position = count;
            while (position > 0_i64) && (distance < to_f64(&(keys[crate::numeric::checked_scratch_index(position - 1_i64)]))) {
                if position < 32_i64 {
                    { let __barry_value = keys[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
                    { let __barry_value = neighbors[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); neighbors[__barry_index] = __barry_value; };
                }
                position -= 1_i64;
            }
            if position < 32_i64 {
                { let __barry_value = distance; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
                { let __barry_value = to_i64(&(b)); let __barry_index = crate::numeric::checked_scratch_index(position); neighbors[__barry_index] = __barry_value; };
                count = minimum(32_i64, count + 1_i64);
            } else {
                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
            }
        }
    }
    let _i: i64;
    if !anchor_negative {
        let mut eligible: bool = false;
        for i in 0_i64..count {
            let index: i64 = to_i64(&(neighbors[crate::numeric::checked_scratch_index(i)]));
            if !((to_i64(&(revisions[crate::numeric::checked_scratch_index(index)])) != 9223372036854775807_i64) && (source_revisions[crate::numeric::checked_scratch_index(index)] == (to_i64(&(revisions[crate::numeric::checked_scratch_index(index)])) + 1_i64)) && (source_states[crate::numeric::checked_scratch_index(index)] < 0_i64)) {
                eligible = true;
                break;
            }
        }
        if !eligible {
            return 0_i64;
        }
    }
    for i in 0_i64..count {
        { let __barry_value = to_f64(&(finders[crate::numeric::checked_scratch_index((to_i64(&(neighbors[crate::numeric::checked_scratch_index(i)])) * 8_i64) + 7_i64)])); let __barry_index = crate::numeric::checked_scratch_index(i); keys[__barry_index] = __barry_value; };
    }
    for i in 1_i64..count {
        let candidate: i64 = to_i64(&(neighbors[crate::numeric::checked_scratch_index(i)]));
        let quality: f64 = to_f64(&(keys[crate::numeric::checked_scratch_index(i)]));
        position = i;
        while (position > 0_i64) && (quality < to_f64(&(keys[crate::numeric::checked_scratch_index(position - 1_i64)]))) {
            { let __barry_value = neighbors[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); neighbors[__barry_index] = __barry_value; };
            { let __barry_value = keys[crate::numeric::checked_scratch_index(position - 1_i64)]; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
            position -= 1_i64;
        }
        { let __barry_value = candidate; let __barry_index = crate::numeric::checked_scratch_index(position); neighbors[__barry_index] = __barry_value; };
        { let __barry_value = quality; let __barry_index = crate::numeric::checked_scratch_index(position); keys[__barry_index] = __barry_value; };
    }
    return count;
}

/// Single-owner QR observation backend with fixed line scratch and explicit closure.
#[derive(Debug)]
pub struct QRNumerics {
    /// Closed lifecycle flag; operations requiring an open backend panic once set.
    pub closed: bool,
    /// Fixed 2048-entry interleaved coordinate scratch for line sampling.
    pub line_points: F64Buffer,
    /// Most recently interpolated horizontal displacement from the warp lattice.
    pub warp_x: f64,
    /// Most recently interpolated vertical displacement from the warp lattice.
    pub warp_y: f64,
}

impl QRNumerics {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new() -> Self {
        let mut __field_closed = false;
        let __field_line_points = filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
        let mut __field_warp_x = 0.0;
        let mut __field_warp_y = 0.0;
        '__ctor_10: {
            __field_closed = false;
            __field_warp_x = 0.0_f64;
            __field_warp_y = 0.0_f64;
        }
        QRNumerics {
            closed: __field_closed,
            line_points: __field_line_points,
            warp_x: __field_warp_x,
            warp_y: __field_warp_y,
        }
    }

    /// Generate the fixed local finder observation grid around a source-pixel center and pixel pitch.
    pub fn local_finder_points(&self, center_x: f64, center_y: f64, pitch: f64, points: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(true, "invalid QR observation layout");
    assert!(points.len() >= (2048) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (!f64_isfinite(center_x)) || (!f64_isfinite(center_y)) || (!f64_isfinite(pitch)) || (pitch <= 0.0_f64) {
            panic!("{}", "invalid QR local finder geometry".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for row in 0_i64..32_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            let y: f64 = center_y + (((to_f64(&(row)) - 16.0_f64) * 0.25_f64) * pitch);
            for column in 0_i64..32_i64 {
                let offset: i64 = ((row * 32_i64) + column) * 2_i64;
                { let __barry_value = center_x + (((to_f64(&(column)) - 16.0_f64) * 0.25_f64) * pitch); let __barry_index = crate::numeric::checked_scratch_index(offset); points[__barry_index] = __barry_value; };
                { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index(offset + 1_i64); points[__barry_index] = __barry_value; };
            }
        }
        return perf_counter() < deadline;
    }

    /// Threshold valid local samples into finder cells under the requested polarity; return status rather than treating missing samples as black.
    pub fn local_finder_bits(&self, values: &[f64], valid: &[i64], threshold: f64, polarity: i64, cells: &mut [i64], deadline: f64) -> i64 {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(true, "invalid QR observation layout");
    assert!(values.len() >= (1024) as usize && valid.len() >= (1024) as usize && cells.len() >= (1024) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (!f64_isfinite(threshold)) || ((polarity != 0_i64) && (polarity != 1_i64)) {
            panic!("{}", "invalid QR local finder levels".to_string());
        }
        let _i: i64;
        for i in 0_i64..1024_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            if (to_i64(&(valid[crate::numeric::checked_scratch_index(i)])) == 0_i64) || (!f64_isfinite(to_f64(&(values[crate::numeric::checked_scratch_index(i)])))) {
                return 0_i64;
            }
        }
        for i in 0_i64..1024_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 32_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            { let __barry_value = to_i64(&((to_f64(&(values[crate::numeric::checked_scratch_index(i)])) < threshold))) ^ polarity; let __barry_index = crate::numeric::checked_scratch_index(i); cells[__barry_index] = __barry_value; };
        }
        return if perf_counter() < deadline { 1024_i64 } else { -1_i64 };
    }

    /// Generate module-space observations and expected bits for fixed QR structure at the requested matrix side.
    pub fn structure_points(&self, size: i64, points: &mut [f64], expected: &mut [i64], deadline: f64) -> i64 {

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (size < 21_i64) || (size > 177_i64) || (({ let __barry_left: i64 = size - 21_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64) {
            panic!("{}", "invalid QR structure size".to_string());
        }
        let capacity: i64 = (2_i64 * size) + 160_i64;
        if ((points.len() as i64) < (2_i64 * capacity)) || ((expected.len() as i64) < capacity) {
            panic!("{}", "invalid QR structure layout".to_string());
        }
        let mut n: i64 = 0_i64;
        for y in 0_i64..size {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            let mut first_x: i64 = 0_i64;
            let mut end_x: i64 = size;
            if y >= 8_i64 {
                end_x = 8_i64;
                if y < (size - 8_i64) {
                    first_x = 6_i64;
                    end_x = 7_i64;
                }
            }
            for x in first_x..end_x {
                let bit: i64 = qr_source_expected(x, y, size);
                if bit >= 0_i64 {
                    { let __barry_value = to_f64(&(x)) + 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); points[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(y)) + 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); points[__barry_index] = __barry_value; };
                    { let __barry_value = bit; let __barry_index = crate::numeric::checked_scratch_index(n); expected[__barry_index] = __barry_value; };
                    n += 1_i64;
                }
            }
        }
        return if perf_counter() < deadline { n } else { -1_i64 };
    }

    /// Measure mismatch and contrast from valid fixed-pattern observations into meta, under the shared deadline.
    pub fn structure_metrics(&self, values: &[f64], valid: &[i64], expected: &[i64], count: i64, threshold: f64, polarity: i64, meta: &mut [f64], deadline: f64) -> bool {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 514_i64) || ((values.len() as i64) < count) || ((valid.len() as i64) < count) || ((expected.len() as i64) < count) || ((meta.len() as i64) < 2_i64) || (!f64_isfinite(threshold)) || ((polarity != 0_i64) && (polarity != 1_i64)) {
            panic!("{}", "invalid QR structure measurements".to_string());
        }
        let mut errors: i64 = 0_i64;
        let mut observed: i64 = 0_i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            if valid[crate::numeric::checked_scratch_index(i)] != 0_i64 {
                let bit: i64 = to_i64(&((to_f64(&(values[crate::numeric::checked_scratch_index(i)])) < threshold))) ^ polarity;
                if bit != to_i64(&(expected[crate::numeric::checked_scratch_index(i)])) {
                    errors += 1_i64;
                }
                observed += 1_i64;
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        { let __barry_value = to_f64(&(errors)); let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(observed)); let __barry_index = crate::numeric::checked_scratch_index(1_i64); meta[__barry_index] = __barry_value; };
        return true;
    }

    /// Fit eight homography coefficients from count (u,v,x,y) controls via normal equations; reject singular systems and reuse supplied equation scratch.
    pub fn solve_projective(&self, controls: &[f64], count: i64, size: i64, normal: &mut [f64], equation: &mut [f64], homography: &mut [f64]) -> bool {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 64_i64) || ((count > 0_i64) && ((size < 21_i64) || (size > 177_i64))) {
            panic!("{}", "invalid QR projective dimensions".to_string());
        }
        if ((controls.len() as i64) < (count * 4_i64)) || ((normal.len() as i64) < 72_i64) || ((equation.len() as i64) < 9_i64) || ((homography.len() as i64) < 9_i64) {
            panic!("{}", "invalid QR projective layout".to_string());
        }
        let scale: f64 = to_f64(&(size));
        let _i: i64;
        for i in 0_i64..72_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); normal[__barry_index] = __barry_value; };
        }
        let _j: i64;
        let mut value: f64;
        for p in 0_i64..count {
            let u: f64 = (to_f64(&(controls[crate::numeric::checked_scratch_index(4_i64 * p)])) as f64) / (scale as f64);
            let v: f64 = (to_f64(&(controls[crate::numeric::checked_scratch_index((4_i64 * p) + 1_i64)])) as f64) / (scale as f64);
            let x: f64 = to_f64(&(controls[crate::numeric::checked_scratch_index((4_i64 * p) + 2_i64)]));
            let y: f64 = to_f64(&(controls[crate::numeric::checked_scratch_index((4_i64 * p) + 3_i64)]));
            for axis in 0_i64..2_i64 {
                for i in 0_i64..9_i64 {
                    { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); equation[__barry_index] = __barry_value; };
                }
                let offset: i64 = axis * 3_i64;
                { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(offset); equation[__barry_index] = __barry_value; };
                { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index(offset + 1_i64); equation[__barry_index] = __barry_value; };
                { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(offset + 2_i64); equation[__barry_index] = __barry_value; };
                value = if axis == 0_i64 { x } else { y };
                { let __barry_value = (-value) * u; let __barry_index = crate::numeric::checked_scratch_index(6_i64); equation[__barry_index] = __barry_value; };
                { let __barry_value = (-value) * v; let __barry_index = crate::numeric::checked_scratch_index(7_i64); equation[__barry_index] = __barry_value; };
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(8_i64); equation[__barry_index] = __barry_value; };
                for i in 0_i64..8_i64 {
                    let coefficient: f64 = to_f64(&(equation[crate::numeric::checked_scratch_index(i)]));
                    if coefficient != 0.0_f64 {
                        for j in i..9_i64 {
                            let other: f64 = to_f64(&(equation[crate::numeric::checked_scratch_index(j)]));
                            if other != 0.0_f64 {
                                { let __barry_value = to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])) + (coefficient * other); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); normal[__barry_index] = __barry_value; };
                            }
                        }
                    }
                }
            }
        }
        for i in 0_i64..8_i64 {
            for j in (i + 1_i64)..8_i64 {
                { let __barry_value = normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)]; let __barry_index = crate::numeric::checked_scratch_index((j * 9_i64) + i); normal[__barry_index] = __barry_value; };
            }
        }
        for i in 0_i64..8_i64 {
            let mut pivot: i64 = i;
            for j in (i + 1_i64)..8_i64 {
                if (to_f64(&(normal[crate::numeric::checked_scratch_index((j * 9_i64) + i)]))).abs() > (to_f64(&(normal[crate::numeric::checked_scratch_index((pivot * 9_i64) + i)]))).abs() {
                    pivot = j;
                }
            }
            if (to_f64(&(normal[crate::numeric::checked_scratch_index((pivot * 9_i64) + i)]))).abs() < 1e-09_f64 {
                return false;
            }
            for j in i..9_i64 {
                let temporary: f64 = to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)]));
                { let __barry_value = normal[crate::numeric::checked_scratch_index((pivot * 9_i64) + j)]; let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); normal[__barry_index] = __barry_value; };
                { let __barry_value = temporary; let __barry_index = crate::numeric::checked_scratch_index((pivot * 9_i64) + j); normal[__barry_index] = __barry_value; };
            }
            let denominator: f64 = to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + i)]));
            for j in i..9_i64 {
                { let __barry_value = (to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)])) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index((i * 9_i64) + j); normal[__barry_index] = __barry_value; };
            }
            for k in 0_i64..8_i64 {
                if k != i {
                    let factor: f64 = to_f64(&(normal[crate::numeric::checked_scratch_index((k * 9_i64) + i)]));
                    for j in i..9_i64 {
                        { let __barry_value = to_f64(&(normal[crate::numeric::checked_scratch_index((k * 9_i64) + j)])) - (factor * to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + j)]))); let __barry_index = crate::numeric::checked_scratch_index((k * 9_i64) + j); normal[__barry_index] = __barry_value; };
                    }
                }
            }
        }
        for i in 0_i64..8_i64 {
            value = to_f64(&(normal[crate::numeric::checked_scratch_index((i * 9_i64) + 8_i64)]));
            if (i == 0_i64) || (i == 1_i64) || (i == 3_i64) || (i == 4_i64) || (i == 6_i64) || (i == 7_i64) {
                value /= scale;
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(i); homography[__barry_index] = __barry_value; };
        }
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(8_i64); homography[__barry_index] = __barry_value; };
        return true;
    }

    /// Reexpress the 7-by-7 displacement model relative to the canonical corner ordering; destination needs 98 floating-point entries.
    pub fn canonical_warp(&self, source: &[f64], homography: &[f64], corners: &[f64], destination: &mut [f64]) {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(source.len() >= 98 && homography.len() >= 9 && corners.len() == 8 && destination.len() >= 98, "invalid QR model buffers");

    
    
    assert!(source[..98].iter().all(|value| value.is_finite()), "nonfinite QR warp geometry");
    assert!(homography[..9].iter().all(|value| value.is_finite()), "nonfinite QR warp geometry");
    assert!(corners[..8].iter().all(|value| value.is_finite()), "nonfinite QR warp geometry");

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        let mut origin: i64 = 0_i64;
        let mut nearest: f64 = 1e+300_f64;
        for i in 0_i64..4_i64 {
            let dx: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * i)])) - to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)]));
            let dy: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])) - to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)]));
            let distance: f64 = (dx * dx) + (dy * dy);
            if (i == 0_i64) || (distance < nearest) {
                nearest = distance;
                origin = i;
            }
        }
        let _p: i64 = 0_i64;
        for p in 0_i64..49_i64 {
            let x: i64 = { let __barry_left: i64 = p; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let y: i64 = { let __barry_left: i64 = p; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let mut sx: i64 = x;
            let mut sy: i64 = y;
            if origin == 1_i64 {
                sx = y;
                sy = 6_i64 - x;
            } else if origin == 2_i64 {
                sx = 6_i64 - x;
                sy = 6_i64 - y;
            } else if origin == 3_i64 {
                sx = 6_i64 - y;
                sy = x;
            }
            let index: i64 = 2_i64 * ((sy * 7_i64) + sx);
            { let __barry_value = to_f64(&(source[crate::numeric::checked_scratch_index(index)])); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); destination[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(source[crate::numeric::checked_scratch_index(index + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); destination[__barry_index] = __barry_value; };
        }
    }

    /// Bilinearly interpolate the 7-by-7 displacement lattice at module coordinate (u,v), storing warp_x/warp_y.
    pub fn _warp_at(&mut self, warp: &[f64], warp_offset: i64, size: i64, u: f64, v: f64) {
        let gx: f64 = maximum(0.0_f64, minimum(6.0_f64, ((u * 6.0_f64) as f64) / (to_f64(&(size)) as f64)));
        let gy: f64 = maximum(0.0_f64, minimum(6.0_f64, ((v * 6.0_f64) as f64) / (to_f64(&(size)) as f64)));
        let ix: i64 = minimum(5_i64, to_i64(&(gx)));
        let iy: i64 = minimum(5_i64, to_i64(&(gy)));
        let fx: f64 = gx - to_f64(&(ix));
        let fy: f64 = gy - to_f64(&(iy));
        let mut dx: f64 = 0.0_f64;
        let mut dy: f64 = 0.0_f64;
        for yy in 0_i64..2_i64 {
            let mut wy: f64 = 1.0_f64 - fy;
            if yy == 1_i64 {
                wy = fy;
            }
            for xx in 0_i64..2_i64 {
                let mut wx: f64 = 1.0_f64 - fx;
                if xx == 1_i64 {
                    wx = fx;
                }
                let weight: f64 = wx * wy;
                let index: i64 = warp_offset + (2_i64 * ((((iy + yy) * 7_i64) + ix) + xx));
                dx += weight * to_f64(&(warp[crate::numeric::checked_scratch_index(index)]));
                dy += weight * to_f64(&(warp[crate::numeric::checked_scratch_index(index + 1_i64)]));
            }
        }
        { let __barry_value = dx; self.warp_x = __barry_value; };
        { let __barry_value = dy; self.warp_y = __barry_value; };
    }

    /// Generate projected body/border association observations; dimensions are 1–177 modules and warp_offset -1 disables displacement.
    pub fn association_points(&mut self, homography: &[f64], corners: &[f64], warp: &[f64], warp_offset: i64, rows: i64, columns: i64, data_matrix: bool, points: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(homography.len() >= 9 && corners.len() == 8 && points.len() >= 4096, "invalid QR model buffers");
    assert!(rows >= 1 && rows <= 177 && columns >= 1 && columns <= 177 && warp_offset >= -1 &&
        (warp_offset == -1 || (rows == columns && rows >= 21 && (rows - 21) % 4 == 0 && warp.len() >= 98 &&
         usize::try_from(warp_offset).is_ok_and(|offset| offset <= warp.len() - 98))), "invalid QR warp layout");
    assert!(!data_matrix || points.len() >= 5632, "invalid Data Matrix association buffers");

    
    
    if warp_offset >= 0 {
        let offset = warp_offset as usize;
        assert!(warp[offset..offset+98].iter().all(|value| value.is_finite()), "nonfinite QR warp");
    }

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (corners.len() as i64) != 8_i64 {
            panic!("{}", "invalid QR association layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let a: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)]));
        let b: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)]));
        let c: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)]));
        let d: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)]));
        let e: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)]));
        let f: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)]));
        let g: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)]));
        let h: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)]));
        let ia: f64 = e - (f * h);
        let ib: f64 = (c * h) - b;
        let ic: f64 = (b * f) - (c * e);
        let id_: f64 = (f * g) - d;
        let ie: f64 = a - (c * g);
        let iff: f64 = (c * d) - (a * f);
        let ig: f64 = (d * h) - (e * g);
        let ih: f64 = (b * g) - (a * h);
        let ii: f64 = (a * e) - (b * d);
        let determinant: f64 = ((a * ia) + (b * id_)) + (c * ig);
        let coordinate_base: i64 = if data_matrix { 4608_i64 } else { 2560_i64 };
        let window_base: i64 = if data_matrix { 5120_i64 } else { 3072_i64 };
        if (!f64_isfinite(determinant)) || ((determinant).abs() < 1e-10_f64) {
            return false;
        }
        for y in 0_i64..16_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            let fy: f64 = ((to_f64(&(y)) + 0.5_f64) as f64) / (16.0_f64 as f64);
            for x in 0_i64..16_i64 {
                let fx: f64 = ((to_f64(&(x)) + 0.5_f64) as f64) / (16.0_f64 as f64);
                let px: f64 = (((to_f64(&(corners[crate::numeric::checked_scratch_index(0_i64)])) * (1.0_f64 - fx)) + (to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64)])) * fx)) * (1.0_f64 - fy)) + (((to_f64(&(corners[crate::numeric::checked_scratch_index(6_i64)])) * (1.0_f64 - fx)) + (to_f64(&(corners[crate::numeric::checked_scratch_index(4_i64)])) * fx)) * fy);
                let py: f64 = (((to_f64(&(corners[crate::numeric::checked_scratch_index(1_i64)])) * (1.0_f64 - fx)) + (to_f64(&(corners[crate::numeric::checked_scratch_index(3_i64)])) * fx)) * (1.0_f64 - fy)) + (((to_f64(&(corners[crate::numeric::checked_scratch_index(7_i64)])) * (1.0_f64 - fx)) + (to_f64(&(corners[crate::numeric::checked_scratch_index(5_i64)])) * fx)) * fy);
                let mut denominator: f64 = ((ig * px) + (ih * py)) + ii;
                if (!f64_isfinite(denominator)) || ((denominator).abs() < 1e-10_f64) {
                    return false;
                }
                let mut u: f64 = ((((ia * px) + (ib * py)) + ic) as f64) / (denominator as f64);
                let mut v: f64 = ((((id_ * px) + (ie * py)) + iff) as f64) / (denominator as f64);
                let p: i64 = (y * 16_i64) + x;
                { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(coordinate_base + (2_i64 * p)); points[__barry_index] = __barry_value; };
                { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index((coordinate_base + (2_i64 * p)) + 1_i64); points[__barry_index] = __barry_value; };
                denominator = ((g * u) + (h * v)) + 1.0_f64;
                if (!f64_isfinite(denominator)) || (denominator <= 1e-10_f64) {
                    return false;
                }
                let ux: f64 = ((a - (g * px)) as f64) / (denominator as f64);
                let uy: f64 = ((d - (g * py)) as f64) / (denominator as f64);
                let vx: f64 = ((b - (h * px)) as f64) / (denominator as f64);
                let vy: f64 = ((e - (h * py)) as f64) / (denominator as f64);
                let window_u: f64 = maximum(0.12_f64, minimum(0.25_f64, (1.0_f64 as f64) / (maximum(1e-10_f64, sqrt((ux * ux) + (uy * uy))) as f64)));
                let window_v: f64 = maximum(0.12_f64, minimum(0.25_f64, (1.0_f64 as f64) / (maximum(1e-10_f64, sqrt((vx * vx) + (vy * vy))) as f64)));
                { let __barry_value = window_u; let __barry_index = crate::numeric::checked_scratch_index(window_base + (2_i64 * p)); points[__barry_index] = __barry_value; };
                { let __barry_value = window_v; let __barry_index = crate::numeric::checked_scratch_index((window_base + (2_i64 * p)) + 1_i64); points[__barry_index] = __barry_value; };
                if warp_offset >= 0_i64 {
                    for _iteration in 0_i64..12_i64 {
                        if perf_counter() >= deadline {
                            return false;
                        }
                        if (!f64_isfinite(u)) || (!f64_isfinite(v)) {
                            return false;
                        }
                        { let __barry_arg_1 = warp_offset; let __barry_arg_2 = rows; let __barry_arg_3 = u; let __barry_arg_4 = v; self._warp_at(&*warp, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
                        let tx: f64 = px - self.warp_x;
                        let ty: f64 = py - self.warp_y;
                        denominator = ((ig * tx) + (ih * ty)) + ii;
                        if (!f64_isfinite(denominator)) || ((denominator).abs() < 1e-10_f64) {
                            return false;
                        }
                        u = ((((ia * tx) + (ib * ty)) + ic) as f64) / (denominator as f64);
                        v = ((((id_ * tx) + (ie * ty)) + iff) as f64) / (denominator as f64);
                    }
                    if (!f64_isfinite(u)) || (!f64_isfinite(v)) {
                        return false;
                    }
                    { let __barry_arg_1 = warp_offset; let __barry_arg_2 = rows; let __barry_arg_3 = u; let __barry_arg_4 = v; self._warp_at(&*warp, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
                    denominator = ((g * u) + (h * v)) + 1.0_f64;
                    if (!f64_isfinite(denominator)) || (denominator <= 1e-10_f64) {
                        return false;
                    }
                    let rx: f64 = (((((a * u) + (b * v)) + c) as f64) / (denominator as f64)) + self.warp_x;
                    let ry: f64 = (((((d * u) + (e * v)) + f) as f64) / (denominator as f64)) + self.warp_y;
                    if (!f64_isfinite(rx)) || (!f64_isfinite(ry)) || (((rx - px)).abs() > 1e-08_f64) || (((ry - py)).abs() > 1e-08_f64) {
                        return false;
                    }
                    { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(coordinate_base + (2_i64 * p)); points[__barry_index] = __barry_value; };
                    { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index((coordinate_base + (2_i64 * p)) + 1_i64); points[__barry_index] = __barry_value; };
                }
            }
        }
        return { let __barry_arg_2 = warp_offset; let __barry_arg_3 = rows; let __barry_arg_4 = columns; let __barry_arg_5 = data_matrix; let __barry_arg_7 = deadline; self.association_samples(&*homography, &*warp, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut *points, __barry_arg_7) };
    }

    /// Generate association sample sets from the homography and optional displacement model in caller-provided point scratch.
    pub fn association_samples(&mut self, homography: &[f64], warp: &[f64], warp_offset: i64, rows: i64, columns: i64, data_matrix: bool, points: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(homography.len() >= 9 && points.len() >= 4096, "invalid QR model buffers");
    assert!(rows >= 1 && rows <= 177 && columns >= 1 && columns <= 177 && warp_offset >= -1 &&
        (warp_offset == -1 || (rows == columns && rows >= 21 && (rows - 21) % 4 == 0 && warp.len() >= 98 &&
         usize::try_from(warp_offset).is_ok_and(|offset| offset <= warp.len() - 98))), "invalid QR warp layout");
    assert!(!data_matrix || points.len() >= 5632, "invalid Data Matrix association buffers");

    
    
    if warp_offset >= 0 {
        let offset = warp_offset as usize;
        assert!(warp[offset..offset+98].iter().all(|value| value.is_finite()), "nonfinite QR warp");
    }

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let a: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)]));
        let b: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)]));
        let c: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)]));
        let d: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)]));
        let e: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)]));
        let f: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)]));
        let g: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)]));
        let h: f64 = to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)]));
        let coordinate_base: i64 = if data_matrix { 4608_i64 } else { 2560_i64 };
        let window_base: i64 = if data_matrix { 5120_i64 } else { 3072_i64 };
        let sample_count: i64 = if data_matrix { 9_i64 } else { 5_i64 };
        let _sample: i64 = 0_i64;
        for p in 0_i64..256_i64 {
            if (({ let __barry_left: i64 = p; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let u: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(coordinate_base + (2_i64 * p))]));
            let v: f64 = to_f64(&(points[crate::numeric::checked_scratch_index((coordinate_base + (2_i64 * p)) + 1_i64)]));
            let window_u: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(window_base + (2_i64 * p))]));
            let window_v: f64 = to_f64(&(points[crate::numeric::checked_scratch_index((window_base + (2_i64 * p)) + 1_i64)]));
            for sample in 0_i64..sample_count {
                let mut su: f64 = u;
                let mut sv: f64 = v;
                if sample == 1_i64 {
                    su -= window_u;
                } else if sample == 2_i64 {
                    su += window_u;
                } else if sample == 3_i64 {
                    sv -= window_v;
                } else if sample == 4_i64 {
                    sv += window_v;
                } else if sample >= 5_i64 {
                    su = to_f64(&(floor(u + 0.5_f64))) + (if ({ let __barry_left: i64 = sample - 5_i64; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { -0.5_f64 } else { 0.5_f64 });
                    sv = to_f64(&(floor(v + 0.5_f64))) + (if sample < 7_i64 { -0.5_f64 } else { 0.5_f64 });
                }
                let output: i64 = if sample < 5_i64 { (5_i64 * p) + sample } else { ((1280_i64 + (4_i64 * p)) + sample) - 5_i64 };
                let denominator: f64 = ((g * su) + (h * sv)) + 1.0_f64;
                if (!f64_isfinite(denominator)) || (denominator <= 1e-10_f64) {
                    if sample < 5_i64 {
                        return false;
                    }
                    { let __barry_value = -1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * output); points[__barry_index] = __barry_value; };
                    { let __barry_value = -1.0_f64; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * output) + 1_i64); points[__barry_index] = __barry_value; };
                    continue;
                }
                let mut sx: f64 = ((((a * su) + (b * sv)) + c) as f64) / (denominator as f64);
                let mut sy: f64 = ((((d * su) + (e * sv)) + f) as f64) / (denominator as f64);
                if warp_offset >= 0_i64 {
                    { let __barry_arg_1 = warp_offset; let __barry_arg_2 = rows; let __barry_arg_3 = su; let __barry_arg_4 = sv; self._warp_at(&*warp, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
                    sx += self.warp_x;
                    sy += self.warp_y;
                }
                if (!f64_isfinite(sx)) || (!f64_isfinite(sy)) {
                    if sample < 5_i64 {
                        return false;
                    }
                    { let __barry_value = -1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * output); points[__barry_index] = __barry_value; };
                    { let __barry_value = -1.0_f64; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * output) + 1_i64); points[__barry_index] = __barry_value; };
                    continue;
                }
                { let __barry_value = sx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * output); points[__barry_index] = __barry_value; };
                { let __barry_value = sy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * output) + 1_i64); points[__barry_index] = __barry_value; };
            }
        }
        return perf_counter() < deadline;
    }

    /// Evaluate contrast, phase and optional frame/axis interval evidence into meta; invalid observations cannot prove source association.
    pub fn association_metrics(&self, points: &[f64], values: &[f64], valid: &[i64], meta: &mut [f64], rows: i64, columns: i64, midpoint: f64, framed: bool, interval_proof: bool, left: f64, right: f64, top: f64, bottom: f64, min_contrast: f64, phase_tolerance: f64, frame_band_x: f64, frame_band_y: f64, deadline: f64) -> i64 {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(rows >= 1 && rows <= 177 && columns >= 1 && columns <= 177 &&
        points.len() >= (if interval_proof {5632} else {3584}) &&
        values.len() >= (if interval_proof {2304} else {1280}) &&
        valid.len() >= (if interval_proof {2304} else {1280}) && meta.len() >= 7,
        "invalid lattice association buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        let mut weight: f64 = 0.0_f64;
        let mut unexplained: f64 = 0.0_f64;
        let mut outside_weight: f64 = 0.0_f64;
        let mut x_weight: f64 = 0.0_f64;
        let mut x_unexplained: f64 = 0.0_f64;
        let mut y_weight: f64 = 0.0_f64;
        let mut y_unexplained: f64 = 0.0_f64;
        let coordinate_base: i64 = if interval_proof { 4608_i64 } else { 2560_i64 };
        let window_base: i64 = if interval_proof { 5120_i64 } else { 3072_i64 };
        for p in 0_i64..256_i64 {
            if (({ let __barry_left: i64 = p; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            for sample in 0_i64..5_i64 {
                if valid[crate::numeric::checked_scratch_index((5_i64 * p) + sample)] == 0_i64 {
                    return 1_i64;
                }
            }
            let u: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(coordinate_base + (2_i64 * p))]));
            let v: f64 = to_f64(&(points[crate::numeric::checked_scratch_index((coordinate_base + (2_i64 * p)) + 1_i64)]));
            let center: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(5_i64 * p)]));
            for axis in 0_i64..2_i64 {
                let frame_band: f64 = if axis == 0_i64 { frame_band_x } else { frame_band_y };
                let tangent_band: f64 = if axis == 0_i64 { frame_band_y } else { frame_band_x };
                let first: i64 = ((5_i64 * p) + 1_i64) + (2_i64 * axis);
                let span: f64 = to_f64(&((((to_f64(&(values[crate::numeric::checked_scratch_index(first)])) - center)).abs() + ((to_f64(&(values[crate::numeric::checked_scratch_index(first + 1_i64)])) - center)).abs())));
                if span < min_contrast {
                    continue;
                }
                let mut direction: bool = false;
                let quad: i64 = 1280_i64 + (4_i64 * p);
                if interval_proof && (valid[crate::numeric::checked_scratch_index(quad)] != 0_i64) && (valid[crate::numeric::checked_scratch_index(quad + 1_i64)] != 0_i64) && (valid[crate::numeric::checked_scratch_index(quad + 2_i64)] != 0_i64) && (valid[crate::numeric::checked_scratch_index(quad + 3_i64)] != 0_i64) {
                    let qa: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(quad)]));
                    let qb: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(quad + 1_i64)]));
                    let qc: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(quad + 2_i64)]));
                    let qd: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(quad + 3_i64)]));
                    let first_delta: f64 = to_f64(&((if axis == 0_i64 { ((qb - qa)).abs() } else { ((qc - qa)).abs() })));
                    let second_delta: f64 = to_f64(&((if axis == 0_i64 { ((qd - qc)).abs() } else { ((qd - qb)).abs() })));
                    let directed: f64 = maximum(first_delta, second_delta);
                    direction = (directed > 0.0_f64) && (directed >= min_contrast);
                }
                for side in 0_i64..2_i64 {
                    let difference: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(first + side)])) - center;
                    let contrast: f64 = to_f64(&((difference).abs()));
                    if difference == 0.0_f64 {
                        continue;
                    }
                    let mut fraction: f64 = 0.5_f64;
                    if !interval_proof {
                        fraction = ((midpoint - center) as f64) / (difference as f64);
                        if (fraction < 0.0_f64) || (fraction > 1.0_f64) {
                            continue;
                        }
                    }
                    let window: f64 = to_f64(&(points[crate::numeric::checked_scratch_index((window_base + (2_i64 * p)) + axis)]));
                    let shift: f64 = (if side == 0_i64 { -window } else { window }) * fraction;
                    let edge_u: f64 = if axis == 0_i64 { u + shift } else { u };
                    let edge_v: f64 = if axis == 1_i64 { v + shift } else { v };
                    let phase: f64 = if axis == 0_i64 { edge_u } else { edge_v };
                    weight += contrast;
                    let radius: f64 = if interval_proof { (window).abs() * 0.5_f64 } else { 0.0_f64 };
                    let mut outside: bool = false;
                    let mut on_grid: bool = false;
                    let mut transverse: bool = false;
                    if interval_proof {
                        if axis == 0_i64 {
                            outside = ((edge_u - radius) < (-phase_tolerance)) || ((edge_u + radius) > (to_f64(&(columns)) + phase_tolerance)) || (edge_v < (-phase_tolerance)) || (edge_v > (to_f64(&(rows)) + phase_tolerance));
                        } else {
                            outside = ((edge_v - radius) < (-phase_tolerance)) || ((edge_v + radius) > (to_f64(&(rows)) + phase_tolerance)) || (edge_u < (-phase_tolerance)) || (edge_u > (to_f64(&(columns)) + phase_tolerance));
                        }
                        on_grid = (!outside) && ((((phase - to_f64(&(floor(phase + 0.5_f64))))).abs() + radius) <= phase_tolerance);
                        let tangent: f64 = if axis == 0_i64 { edge_v } else { edge_u };
                        transverse = (!outside) && (((tangent - to_f64(&(floor(tangent + 0.5_f64))))).abs() <= phase_tolerance);
                    } else {
                        outside = (edge_u < (-phase_tolerance)) || (edge_v < (-phase_tolerance)) || (edge_u > (to_f64(&(columns)) + phase_tolerance)) || (edge_v > (to_f64(&(rows)) + phase_tolerance));
                        on_grid = (!outside) && (((phase - to_f64(&(floor(phase + 0.5_f64))))).abs() <= phase_tolerance);
                    }
                    let mut on_frame: bool = false;
                    if framed {
                        if (axis == 0_i64) && (edge_v >= (top - tangent_band)) && (edge_v <= (bottom + tangent_band)) {
                            if interval_proof {
                                on_frame = ((((edge_u - left)).abs() + radius) <= frame_band) || ((((edge_u - right)).abs() + radius) <= frame_band);
                            } else {
                                on_frame = (((edge_u - left)).abs() <= frame_band) || (((edge_u - right)).abs() <= frame_band);
                            }
                        } else if (axis == 1_i64) && (edge_u >= (left - tangent_band)) && (edge_u <= (right + tangent_band)) {
                            if interval_proof {
                                on_frame = ((((edge_v - top)).abs() + radius) <= frame_band) || ((((edge_v - bottom)).abs() + radius) <= frame_band);
                            } else {
                                on_frame = (((edge_v - top)).abs() <= frame_band) || (((edge_v - bottom)).abs() <= frame_band);
                            }
                        }
                        if interval_proof {
                            if (axis == 0_i64) && ((edge_u - radius) >= (left - frame_band_x)) && ((edge_u + radius) <= (right + frame_band_x)) {
                                transverse = transverse || (((edge_v - top)).abs() <= frame_band_y) || (((edge_v - bottom)).abs() <= frame_band_y);
                            } else if (axis == 1_i64) && ((edge_v - radius) >= (top - frame_band_y)) && ((edge_v + radius) <= (bottom + frame_band_y)) {
                                transverse = transverse || (((edge_u - left)).abs() <= frame_band_x) || (((edge_u - right)).abs() <= frame_band_x);
                            }
                        }
                    }
                    if (!transverse) || on_frame || (on_grid && direction) {
                        if axis == 0_i64 {
                            x_weight += contrast;
                        } else {
                            y_weight += contrast;
                        }
                    }
                    if (!on_grid) && (!on_frame) && (!transverse) {
                        unexplained += contrast;
                        if axis == 0_i64 {
                            x_unexplained += contrast;
                        } else {
                            y_unexplained += contrast;
                        }
                    }
                    if outside {
                        outside_weight += contrast;
                    }
                }
            }
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        { let __barry_value = weight; let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = unexplained; let __barry_index = crate::numeric::checked_scratch_index(1_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = outside_weight; let __barry_index = crate::numeric::checked_scratch_index(2_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = x_weight; let __barry_index = crate::numeric::checked_scratch_index(3_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = x_unexplained; let __barry_index = crate::numeric::checked_scratch_index(4_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = y_weight; let __barry_index = crate::numeric::checked_scratch_index(5_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = y_unexplained; let __barry_index = crate::numeric::checked_scratch_index(6_i64); meta[__barry_index] = __barry_value; };
        return 0_i64;
    }

    /// Generate finder-edge observation coordinates for the requested QR module side.
    pub fn finder_points(&self, size: i64, points: &mut [f64], deadline: f64) -> bool {
        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (points.len() as i64) < 2520_i64 {
            panic!("{}", "invalid QR finder point layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for f in 0_i64..3_i64 {
            let ox: f64 = if f == 1_i64 { to_f64(&((size - 7_i64))) } else { 0.0_f64 };
            let oy: f64 = if f == 2_i64 { to_f64(&((size - 7_i64))) } else { 0.0_f64 };
            for side in 0_i64..4_i64 {
                for track in 0_i64..3_i64 {
                    if perf_counter() >= deadline {
                        return false;
                    }
                    let along: f64 = 2.0_f64 + (to_f64(&(track)) * 1.5_f64);
                    let u: f64 = if side == 0_i64 { ox } else { if side == 1_i64 { ox + 7.0_f64 } else { ox + along } };
                    let v: f64 = if side == 2_i64 { oy } else { if side == 3_i64 { oy + 7.0_f64 } else { oy + along } };
                    let du: f64 = if side == 0_i64 { -1.0_f64 } else { if side == 1_i64 { 1.0_f64 } else { 0.0_f64 } };
                    let dv: f64 = if side == 2_i64 { -1.0_f64 } else { if side == 3_i64 { 1.0_f64 } else { 0.0_f64 } };
                    let offset: i64 = ((((f * 4_i64) + side) * 3_i64) + track) * 35_i64;
                    for i in 0_i64..35_i64 {
                        let t: f64 = (to_f64(&(i)) - 17.0_f64) * 0.05_f64;
                        { let __barry_value = u + (du * t); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * (offset + i)); points[__barry_index] = __barry_value; };
                        { let __barry_value = v + (dv * t); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * (offset + i)) + 1_i64); points[__barry_index] = __barry_value; };
                    }
                }
            }
        }
        return perf_counter() < deadline;
    }

    /// Estimate local finder black/white levels using valid observations, polarity and minimum contrast.
    pub fn finder_levels(&self, values: &[f64], valid: &[i64], levels: &mut [f64], threshold: f64, polarity: i64, min_contrast: f64, deadline: f64) -> bool {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (polarity != 0_i64) && (polarity != 1_i64) {
            panic!("{}", "invalid QR finder polarity".to_string());
        }
        if (!f64_isfinite(threshold)) || (!f64_isfinite(min_contrast)) || (min_contrast < 0.0_f64) {
            panic!("{}", "invalid QR finder levels".to_string());
        }
        if ((values.len() as i64) < 1260_i64) || ((valid.len() as i64) < 1260_i64) || ((levels.len() as i64) < 36_i64) {
            panic!("{}", "invalid QR finder level layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for track in 0_i64..36_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            let base: i64 = track * 35_i64;
            let mut inside: f64 = 0.0_f64;
            let mut outside: f64 = 0.0_f64;
            let mut inside_count: i64 = 0_i64;
            let mut outside_count: i64 = 0_i64;
            for i in 0_i64..5_i64 {
                if valid[crate::numeric::checked_scratch_index(base + i)] != 0_i64 {
                    inside = inside + to_f64(&(values[crate::numeric::checked_scratch_index(base + i)]));
                    inside_count = inside_count + 1_i64;
                }
                if valid[crate::numeric::checked_scratch_index((base + 30_i64) + i)] != 0_i64 {
                    outside = outside + to_f64(&(values[crate::numeric::checked_scratch_index((base + 30_i64) + i)]));
                    outside_count = outside_count + 1_i64;
                }
            }
            let mut level: f64 = threshold;
            if (inside_count >= 3_i64) && (outside_count >= 3_i64) {
                inside = (inside as f64) / (to_f64(&(inside_count)) as f64);
                outside = (outside as f64) / (to_f64(&(outside_count)) as f64);
                let contrast: f64 = if polarity == 0_i64 { outside - inside } else { inside - outside };
                if f64_isfinite(inside) && f64_isfinite(outside) && f64_isfinite(contrast) && (contrast >= min_contrast) {
                    let midpoint: f64 = (inside + outside) * 0.5_f64;
                    if f64_isfinite(midpoint) {
                        level = midpoint;
                    }
                }
            }
            { let __barry_value = level; let __barry_index = crate::numeric::checked_scratch_index(track); levels[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Locate finder-edge crossings from observed gradients and estimated levels, writing offsets into scratch.
    pub fn finder_crossings(&self, values: &[f64], valid: &[i64], offsets: &mut [f64], polarity: i64, levels: &[f64], min_gradient: f64, deadline: f64) -> bool {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if ((values.len() as i64) < 1260_i64) || ((valid.len() as i64) < 1260_i64) || ((offsets.len() as i64) < 36_i64) || ((levels.len() as i64) < 36_i64) {
            panic!("{}", "invalid QR finder crossing layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for track in 0_i64..36_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            let level: f64 = if polarity == 0_i64 { to_f64(&(levels[crate::numeric::checked_scratch_index(track)])) } else { 255.0_f64 - to_f64(&(levels[crate::numeric::checked_scratch_index(track)])) };
            let mut best: f64 = 10000000000.0_f64;
            let mut chosen: f64 = 2.0_f64;
            for i in 0_i64..34_i64 {
                let p: i64 = (track * 35_i64) + i;
                if (valid[crate::numeric::checked_scratch_index(p)] != 0_i64) && (valid[crate::numeric::checked_scratch_index(p + 1_i64)] != 0_i64) {
                    let mut a: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                    let mut b: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p + 1_i64)]));
                    if polarity != 0_i64 {
                        a = 255.0_f64 - a;
                        b = 255.0_f64 - b;
                    }
                    if (a <= level) && (b > level) && ((b - a) >= min_gradient) {
                        let t: f64 = ((to_f64(&(i)) - 17.0_f64) + (((level - a) as f64) / ((b - a) as f64))) * 0.05_f64;
                        if (t).abs() < best {
                            best = (t).abs();
                            chosen = t;
                        }
                    }
                }
            }
            { let __barry_value = chosen; let __barry_index = crate::numeric::checked_scratch_index(track); offsets[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Project count module-space observations in place, returning false when the original deadline expires.
    pub fn project_points(&mut self, homography: &[f64], points: &mut [f64], count: i64, deadline: f64) -> bool {

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 2048_i64) || ((homography.len() as i64) < 9_i64) || ((points.len() as i64) < (2_i64 * count)) {
            panic!("{}", "invalid QR projection layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        return { let __barry_arg_1 = 0_i64; let __barry_arg_3 = 0_i64; let __barry_arg_4 = count; let __barry_arg_5 = deadline; barry_core__qr_project_span(&*homography, __barry_arg_1, &mut *points, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
    }

    /// Project packed point sets with their respective homographies; offsets delimit sets and homography_stride is in f64 entries.
    pub fn project_sets(&mut self, homographies: &[f64], homography_stride: i64, offsets: &[i64], sets: i64, points: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");

    
    

    assert!((homography_stride == 0 || homography_stride == 9) && (1..=30).contains(&sets),
            "invalid QR projection sets layout");
    let __barry_h_count = if homography_stride == 0 {9usize} else {
        (sets as usize).checked_mul(9).expect("QR homography extent overflow")
    };
    assert!(offsets.len() >= sets as usize + 1 && homographies.len() >= __barry_h_count,
            "short QR projection buffers");
    assert!(offsets[0] == 0, "invalid QR projection offsets");
    let mut __barry_previous = 0i64;
    for i in 1..=sets as usize {
        let next = offsets[i];
        assert!(next >= __barry_previous && next <= 17376, "invalid QR projection offsets");
        __barry_previous = next;
    }
    let __barry_points = usize::try_from(__barry_previous).ok().and_then(|n| n.checked_mul(2))
        .expect("QR projection extent overflow");
    assert!(points.len() >= __barry_points, "short QR projection points");

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let _index: i64 = 0_i64;
        for index in 0_i64..sets {
            let first: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(index)]));
            let count: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(index + 1_i64)])) - first;
            let homography_offset: i64 = index * homography_stride;
            if !{ let __barry_arg_1 = homography_offset; let __barry_arg_3 = first; let __barry_arg_4 = count; let __barry_arg_5 = deadline; barry_core__qr_project_span(&*homographies, __barry_arg_1, &mut *points, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
                return false;
            }
        }
        return perf_counter() < deadline;
    }

    /// Project and sample packed sets through the scalar observation kernel; callers retain output and validity buffers.
    #[inline]
    pub fn sample_projected_sets(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, homographies: &[f64], homography_stride: i64, offsets: &[i64], sets: i64, points: &mut [f64], values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
        self.sample_projected_sets_scalar(pixels, width, height, stride, homographies,
            homography_stride, offsets, sets, points, values, valid, deadline)
    }

    /// Project packed sets and bilinearly sample grayscale with explicit visible-span validation; no final-row padding is required.
    pub(crate) fn sample_projected_sets_scalar(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, homographies: &[f64], homography_stride: i64, offsets: &[i64], sets: i64, points: &mut [f64], values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(width > 0 && height > 0 && stride >= width, "invalid grayscale image span");
    let needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width)).expect("image extent overflow");
    let length = pixels.len();
    assert!(usize::try_from(needed).is_ok_and(|n| n <= length), "short grayscale image span");

    assert!(!self.closed, "QR numerical backend is closed");

    
    

    assert!((homography_stride == 0 || homography_stride == 9) && (1..=30).contains(&sets),
            "invalid QR projection sets layout");
    let __barry_h_count = if homography_stride == 0 {9usize} else {
        (sets as usize).checked_mul(9).expect("QR homography extent overflow")
    };
    assert!(offsets.len() >= sets as usize + 1 && homographies.len() >= __barry_h_count,
            "short QR projection buffers");
    assert!(offsets[0] == 0, "invalid QR projection offsets");
    let mut __barry_previous = 0i64;
    for i in 1..=sets as usize {
        let next = offsets[i];
        assert!(next >= __barry_previous && next <= 17376, "invalid QR projection offsets");
        __barry_previous = next;
    }
    let __barry_points = usize::try_from(__barry_previous).ok().and_then(|n| n.checked_mul(2))
        .expect("QR projection extent overflow");
    assert!(points.len() >= __barry_points, "short QR projection points");

    
    

    let __barry_count = __barry_previous as usize;
    assert!(values.len() >= __barry_count && valid.len() >= __barry_count, "short QR fused sample buffers");

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let _index: i64 = 0_i64;
        for index in 0_i64..sets {
            let first: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(index)]));
            let stop: i64 = to_i64(&(offsets[crate::numeric::checked_scratch_index(index + 1_i64)]));
            let homography_offset: i64 = index * homography_stride;
            if first < stop {
                if perf_counter() >= deadline {
                    return false;
                }
                // These immutable coefficients belong to this admitted set.
                // Retain scalar values across clock calls instead of reloading
                // and rechecking the same eight slice locations per point.
                let h = homography_offset as usize;
                let h0 = homographies[h];
                let h1 = homographies[h + 1];
                let h2 = homographies[h + 2];
                let h3 = homographies[h + 3];
                let h4 = homographies[h + 4];
                let h5 = homographies[h + 5];
                let h6 = homographies[h + 6];
                let h7 = homographies[h + 7];
                let mut i = first;
                while i < stop {
                    if i != first && (i - first) % 128 == 0 && perf_counter() >= deadline {
                        return false;
                    }
                    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
                    if i + 1 < stop {
                        crate::algorithm::barry_core__qr_project_pair(
                            h0, h1, h2, h3, h4, h5, h6, h7, points, i);
                        barry_core__qr_sample_point(pixels, width, height, stride,
                            points[(2 * i) as usize], points[(2 * i + 1) as usize], values, valid, i);
                        barry_core__qr_sample_point(pixels, width, height, stride,
                            points[(2 * i + 2) as usize], points[(2 * i + 3) as usize], values, valid, i + 1);
                        i += 2;
                        continue;
                    }
                    project_point_coefficients(h0, h1, h2, h3, h4, h5, h6, h7, points, i);
                    barry_core__qr_sample_point(pixels, width, height, stride,
                        points[(2 * i) as usize], points[(2 * i + 1) as usize], values, valid, i);
                    i += 1;
                }
            }
            if perf_counter() >= deadline {
                return false;
            }
        }
        return perf_counter() < deadline;
    }

    /// Generate projected sampling positions for one row of the size-module grid, including the requested submodule offset.
    pub fn grid_points(&self, homography: &[f64], warp: &[f64], size: i64, row: i64, offset: f64, points: &mut [f64], deadline: f64) -> i64 {

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (size < 21_i64) || (size > 177_i64) || (row < 0_i64) || (row >= size) {
            panic!("{}", "invalid QR grid dimensions".to_string());
        }
        if !((offset >= (-1.7976931348623157e+308_f64)) && (offset <= 1.7976931348623157e+308_f64)) {
            panic!("{}", "invalid QR grid offset".to_string());
        }
        if ((homography.len() as i64) < 9_i64) || ((warp.len() as i64) < 98_i64) || ((points.len() as i64) < (size * 10_i64)) {
            panic!("{}", "invalid QR grid layout".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut n: i64 = 0_i64;
        for x in 0_i64..size {
            if (({ let __barry_left: i64 = x; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            for sample in 0_i64..5_i64 {
                let mut du: f64 = 0.0_f64;
                let mut dv: f64 = 0.0_f64;
                if sample == 1_i64 {
                    du = -offset;
                } else if sample == 2_i64 {
                    du = offset;
                } else if sample == 3_i64 {
                    dv = -offset;
                } else if sample == 4_i64 {
                    dv = offset;
                }
                let u: f64 = (to_f64(&(x)) + 0.5_f64) + du;
                let v: f64 = (to_f64(&(row)) + 0.5_f64) + dv;
                let denominator: f64 = ((to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])) * u) + (to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)])) * v)) + 1.0_f64;
                let mut px: f64 = -1000000000000.0_f64;
                let mut py: f64 = -1000000000000.0_f64;
                if !((denominator).abs() < 1e-10_f64) {
                    px = ((((to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)])) * u) + (to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)])) * v)) + to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)]))) as f64) / (denominator as f64);
                    py = ((((to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)])) * u) + (to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)])) * v)) + to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)]))) as f64) / (denominator as f64);
                }
                let gx: f64 = maximum(0.0_f64, minimum(6.0_f64, ((u * 6.0_f64) as f64) / (to_f64(&(size)) as f64)));
                let gy: f64 = maximum(0.0_f64, minimum(6.0_f64, ((v * 6.0_f64) as f64) / (to_f64(&(size)) as f64)));
                let ix: i64 = minimum(5_i64, to_i64(&(gx)));
                let iy: i64 = minimum(5_i64, to_i64(&(gy)));
                let fx: f64 = gx - to_f64(&(ix));
                let fy: f64 = gy - to_f64(&(iy));
                let mut dx: f64 = 0.0_f64;
                let mut dy: f64 = 0.0_f64;
                for i in 0_i64..4_i64 {
                    let ox: i64 = { let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                    let mut oy: i64 = 0_i64;
                    if i >= 2_i64 {
                        oy = 1_i64;
                    }
                    let weight: f64 = (if ox == 1_i64 { fx } else { 1.0_f64 - fx }) * (if oy == 1_i64 { fy } else { 1.0_f64 - fy });
                    let p: i64 = (((iy + oy) * 7_i64) + ix) + ox;
                    dx = dx + (weight * to_f64(&(warp[crate::numeric::checked_scratch_index(2_i64 * p)])));
                    dy = dy + (weight * to_f64(&(warp[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)])));
                }
                { let __barry_value = px + dx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); points[__barry_index] = __barry_value; };
                { let __barry_value = py + dy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); points[__barry_index] = __barry_value; };
                n += 1_i64;
            }
        }
        return if perf_counter() < deadline { n } else { -1_i64 };
    }

    /// Combine five samples per cell into grayscale means and evidence counts at the requested output offset.
    pub fn sample_means(&self, values: &[f64], valid: &[i64], cells: i64, gray: &mut [f64], evidence: &mut [i64], offset: i64, deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(cells >= 0 && cells <= 177 && offset >= 0 && offset <= 31329 - cells, "invalid QR observation layout");
    assert!(values.len() >= (5 * cells) as usize && valid.len() >= (5 * cells) as usize && gray.len() >= (offset + cells) as usize && evidence.len() >= (offset + cells) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (cells < 0_i64) || (cells > 177_i64) || (offset < 0_i64) || ((offset + cells) > 31329_i64) {
            panic!("{}", "invalid QR sample mean layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        for x in 0_i64..cells {
            let mut total: f64 = 0.0_f64;
            let mut observed: i64 = 0_i64;
            for s in 0_i64..5_i64 {
                let p: i64 = (x * 5_i64) + s;
                if valid[crate::numeric::checked_scratch_index(p)] != 0_i64 {
                    total += to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                    observed += 1_i64;
                }
            }
            { let __barry_value = (total as f64) / (to_f64(&(maximum(1_i64, observed))) as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + x); gray[__barry_index] = __barry_value; };
            { let __barry_value = observed; let __barry_index = crate::numeric::checked_scratch_index(offset + x); evidence[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Compute local threshold statistics over 8-module tiles from valid grayscale evidence.
    pub fn grid_thresholds(&self, gray: &[f64], evidence: &[i64], rows: i64, columns: i64, thresholds: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(rows >= 1 && rows <= 177 && columns >= 1 && columns <= 177, "invalid QR observation layout");
    assert!(gray.len() >= (rows * columns) as usize && evidence.len() >= (rows * columns) as usize && thresholds.len() >= (2 * ((rows + 7) / 8) * ((columns + 7) / 8)) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (rows < 1_i64) || (rows > 177_i64) || (columns < 1_i64) || (columns > 177_i64) {
            panic!("{}", "invalid matrix grid dimensions".to_string());
        }
        let blocks: i64 = { let __barry_left: i64 = columns + 7_i64; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let _block_rows: i64 = { let __barry_left: i64 = rows + 7_i64; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let _by: i64 = 0_i64;
        let _bx: i64 = 0_i64;
        for by in (0_i64..rows).step_by(8) {
            if perf_counter() >= deadline {
                return false;
            }
            for bx in (0_i64..columns).step_by(8) {
                let mut low: f64 = 255.0_f64;
                let mut high: f64 = 0.0_f64;
                for y in maximum(0_i64, by - 4_i64)..minimum(rows, by + 12_i64) {
                    for x in maximum(0_i64, bx - 4_i64)..minimum(columns, bx + 12_i64) {
                        let p: i64 = (y * columns) + x;
                        if evidence[crate::numeric::checked_scratch_index(p)] >= 3_i64 {
                            let value: f64 = to_f64(&(gray[crate::numeric::checked_scratch_index(p)]));
                            if value < low {
                                low = value;
                            }
                            if value > high {
                                high = value;
                            }
                        }
                    }
                }
                let block: i64 = 2_i64 * ((({ let __barry_left: i64 = by; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * blocks) + ({ let __barry_left: i64 = bx; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }));
                { let __barry_value = low; let __barry_index = crate::numeric::checked_scratch_index(block); thresholds[__barry_index] = __barry_value; };
                { let __barry_value = high; let __barry_index = crate::numeric::checked_scratch_index(block + 1_i64); thresholds[__barry_index] = __barry_value; };
            }
        }
        return perf_counter() < deadline;
    }

    /// Convert observed grayscale cells to 0/1 or unknown modules using local thresholds, fallback threshold and polarity; return status/count.
    pub fn grid_bits(&self, gray: &[f64], evidence: &[i64], rows: i64, columns: i64, thresholds: &[f64], bias: f64, fallback_threshold: f64, contrast: f64, inverted: bool, matrix: &mut [i64], deadline: f64) -> i64 {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(rows >= 1 && rows <= 177 && columns >= 1 && columns <= 177, "invalid QR observation layout");
    assert!(gray.len() >= (rows * columns) as usize && evidence.len() >= (rows * columns) as usize && thresholds.len() >= (2 * ((rows + 7) / 8) * ((columns + 7) / 8)) as usize && matrix.len() >= (rows * columns) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (rows < 1_i64) || (rows > 177_i64) || (columns < 1_i64) || (columns > 177_i64) {
            panic!("{}", "invalid matrix grid dimensions".to_string());
        }
        let blocks: i64 = { let __barry_left: i64 = columns + 7_i64; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let _block_rows: i64 = { let __barry_left: i64 = rows + 7_i64; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let mut changed: i64 = 0_i64;
        let _by: i64 = 0_i64;
        let _bx: i64 = 0_i64;
        for by in (0_i64..rows).step_by(8) {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            for bx in (0_i64..columns).step_by(8) {
                let block: i64 = 2_i64 * ((({ let __barry_left: i64 = by; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * blocks) + ({ let __barry_left: i64 = bx; let __barry_right: i64 = 8_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }));
                let low: f64 = to_f64(&(thresholds[crate::numeric::checked_scratch_index(block)]));
                let high: f64 = to_f64(&(thresholds[crate::numeric::checked_scratch_index(block + 1_i64)]));
                let mut threshold: f64 = ((low + high) * 0.5_f64) + (bias * (high - low));
                if (high - low) < 24.0_f64 {
                    threshold = fallback_threshold + (bias * contrast);
                }
                let mut uncertainty: f64 = 2.0_f64;
                let observed_uncertainty: f64 = (high - low) * 0.035_f64;
                if observed_uncertainty > uncertainty {
                    uncertainty = observed_uncertainty;
                }
                for y in by..minimum(rows, by + 8_i64) {
                    for x in bx..minimum(columns, bx + 8_i64) {
                        let p: i64 = (y * columns) + x;
                        let mut bit: i64 = -1_i64;
                        if evidence[crate::numeric::checked_scratch_index(p)] >= 3_i64 {
                            let value: f64 = to_f64(&(gray[crate::numeric::checked_scratch_index(p)]));
                            if ((value - threshold)).abs() >= uncertainty {
                                bit = to_i64(&((value < threshold)));
                                if inverted {
                                    bit = 1_i64 - bit;
                                }
                            }
                        }
                        if matrix[crate::numeric::checked_scratch_index(p)] != bit {
                            changed += 1_i64;
                        }
                        { let __barry_value = bit; let __barry_index = crate::numeric::checked_scratch_index(p); matrix[__barry_index] = __barry_value; };
                    }
                }
            }
        }
        return if perf_counter() < deadline { changed } else { -1_i64 };
    }

    /// Validate fixed finder/order scratch and order up to 256 anchors under the original deadline.
    pub fn source_order(&mut self, finders: &[f64], finder_count: i64, indices: &mut [i64], keys: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(finders.len() >= 2048 && indices.len() >= 256 && keys.len() >= 256, "invalid QR anchor order buffers");
    assert!(finder_count >= 0 && finder_count <= 256, "invalid QR anchor order layout");

    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        return { let __barry_arg_1 = finder_count; let __barry_arg_4 = deadline; barry_core__qr_source_order(&*finders, __barry_arg_1, &mut *indices, &mut *keys, __barry_arg_4) };
    }

    /// Validate bounded neighbor scratch and select nearby anchors while consulting revision-based rejection state.
    pub fn source_neighbors(&mut self, finders: &[f64], finder_count: i64, anchor: i64, used: &[i64], revisions: &[i64], source_revisions: &[i64], source_states: &[i64], neighbors: &mut [i64], keys: &mut [f64], meta: &mut [i64]) -> i64 {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(finders.len() >= 2048 && used.len() >= 256 && revisions.len() >= 256 && source_revisions.len() >= 256 && source_states.len() >= 256 && neighbors.len() >= 32 && keys.len() >= 32 && meta.len() >= 1, "invalid QR neighbor buffers");
    assert!(finder_count >= 0 && finder_count <= 256 && anchor >= 0 && anchor < std::cmp::max(1, finder_count) && (meta[0] == 0 || meta[0] == 1), "invalid QR neighbor layout");

    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        return { let __barry_arg_1 = finder_count; let __barry_arg_2 = anchor; self._source_neighbors(&*finders, __barry_arg_1, __barry_arg_2, &*used, &*revisions, &*source_revisions, &*source_states, &mut *neighbors, &mut *keys, &mut *meta) };
    }

    /// Forward source-neighbor selection after checking that this numerical owner remains open.
    pub fn _source_neighbors(&mut self, finders: &[f64], finder_count: i64, anchor: i64, used: &[i64], revisions: &[i64], source_revisions: &[i64], source_states: &[i64], neighbors: &mut [i64], keys: &mut [f64], meta: &mut [i64]) -> i64 {
        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        return { let __barry_arg_1 = finder_count; let __barry_arg_2 = anchor; barry_core__qr_source_neighbors(&*finders, __barry_arg_1, __barry_arg_2, &*used, &*revisions, &*source_revisions, &*source_states, &mut *neighbors, &mut *keys, &mut *meta) };
    }

    /// Estimate low/high source levels from up to 4096 observations, writing meta[0..2].
    pub fn source_extrema(&self, values: &[f64], count: i64, meta: &mut [f64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(count >= 0 && count <= 4096, "invalid QR observation layout");
    assert!(values.len() >= (count) as usize && meta.len() >= (2) as usize, "short QR observation buffers");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 4096_i64) {
            panic!("{}", "invalid QR source extrema layout".to_string());
        }
        if perf_counter() >= deadline {
            return false;
        }
        let mut low: f64 = 255.0_f64;
        let mut high: f64 = 0.0_f64;
        for p in 0_i64..count {
            if (({ let __barry_left: i64 = p; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            let value: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
            if value < low {
                low = value;
            }
            if value > high {
                high = value;
            }
        }
        if perf_counter() >= deadline {
            return false;
        }
        { let __barry_value = low; let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = high; let __barry_index = crate::numeric::checked_scratch_index(1_i64); meta[__barry_index] = __barry_value; };
        return true;
    }

    /// Sample count source-pixel points into caller-provided grayscale/validity arrays; reject invalid image spans before reading pixels.
    pub(crate) fn sample_points(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, points: &[f64], count: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(width > 0 && height > 0 && stride >= width, "invalid grayscale image span");
    let needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width)).expect("image extent overflow");
    let length = pixels.len();
    assert!(usize::try_from(needed).is_ok_and(|n| n <= length), "short grayscale image span");

    
    

    assert!((0..=17376).contains(&count), "invalid QR sample count");
    let n = count as usize;
    assert!(points.len() >= 2*n && values.len() >= n && valid.len() >= n, "short QR sample buffers");

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = to_f64(&(points[crate::numeric::checked_scratch_index(2_i64 * i)])); let __barry_arg_5 = to_f64(&(points[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])); let __barry_arg_8 = i; barry_core__qr_sample_point(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut *values, &mut *valid, __barry_arg_8) };
        }
        return perf_counter() < deadline;
    }

    /// Generate count source-pixel points along (dx,dy) and sample them with shared line scratch.
    pub(crate) fn sample_line(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, x: f64, y: f64, dx: f64, dy: f64, count: i64, values: &mut [f64], valid: &mut [i64], deadline: f64) -> bool {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!(width > 0 && height > 0 && stride >= width, "invalid grayscale image span");
    let needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width)).expect("image extent overflow");
    let length = pixels.len();
    assert!(usize::try_from(needed).is_ok_and(|n| n <= length), "short grayscale image span");

    
    

    assert!((0..=2048).contains(&count), "invalid QR sample count");
    assert!(values.len() >= count as usize && valid.len() >= count as usize, "short QR sample buffers");
    for i in 0..count {
        if i % 128 == 0 && crate::clock::perf_counter() >= deadline { return false; }
        barry_core__qr_sample_point(pixels, width, height, stride,
            x + i as f64 * dx, y + i as f64 * dy, values, valid, i);
    }
    crate::clock::perf_counter() < deadline
}

    /// Extract finder candidates from one image scan line into the bounded candidate segment at candidate_offset.
    pub(crate) fn source_line_candidates(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, first: i64, outer: i64, axis: i64, count: i64, values: &mut [f64], valid: &mut [i64], thresholds: &mut [f64], ends: &mut [i64], meta: &mut [f64], candidates: &mut [f64], candidate_offset: i64, max_error: f64, min_contrast: f64, deadline: f64) -> i64 {
    assert!(candidate_offset >= 0 && candidates.len() >= 256 &&
        usize::try_from(candidate_offset).is_ok_and(|n| n <= candidates.len()-256),
        "invalid QR candidate offset or capacity");

    assert!(!self.closed, "QR numerical backend is closed");
    assert!(width > 0 && height > 0 && stride >= width, "invalid grayscale image span");
    let __barry_needed = (height - 1).checked_mul(stride).and_then(|n| n.checked_add(width)).expect("image extent overflow");
    let __barry_length = pixels.len();
    assert!(usize::try_from(__barry_needed).is_ok_and(|n| n <= __barry_length), "short grayscale image span");
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (width < 1_i64) || (height < 1_i64) || (stride < width) || ((pixels.len() as i64) < width) || ((height - 1_i64) > ({ let __barry_left: i64 = pixels.len() as i64 - width; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
        if (count < 1_i64) || (count > 2048_i64) || ((axis != 0_i64) && (axis != 1_i64)) {
            panic!("{}", "invalid QR source cut".to_string());
        }
        let extent: i64 = if axis == 0_i64 { width } else { height };
        let outer_extent: i64 = if axis == 0_i64 { height } else { width };
        if (first < 0_i64) || (first > (extent - count)) || (outer < 0_i64) || (outer >= outer_extent) {
            panic!("{}", "invalid QR source cut".to_string());
        }
        if (candidate_offset < 0_i64) || (candidate_offset > (candidates.len() as i64 - 256_i64)) {
            panic!("{}", "invalid QR source candidate offset".to_string());
        }
        if ((values.len() as i64) < count) || ((valid.len() as i64) < count) || ((thresholds.len() as i64) < count) || ((ends.len() as i64) < count) || ((meta.len() as i64) < 4_i64) {
            panic!("{}", "invalid QR source buffers".to_string());
        }
        let start: i64 = if axis == 0_i64 { (outer * stride) + first } else { (first * stride) + outer };
        let step: i64 = if axis == 0_i64 { 1_i64 } else { stride };
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            { let __barry_value = to_f64(&(pixels.get(start + (i * step)))); let __barry_index = crate::numeric::checked_scratch_index(i); values[__barry_index] = __barry_value; };
            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); valid[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let runs: i64 = { let __barry_arg_1 = count; let __barry_arg_5 = deadline; self.line_features(&*values, __barry_arg_1, &mut *thresholds, &mut *ends, &mut *meta, __barry_arg_5) };
        if runs < 0_i64 {
            return -1_i64;
        }
        if runs == 0_i64 {
            return if perf_counter() < deadline { 0_i64 } else { -1_i64 };
        }
        return { let __barry_arg_1 = runs; let __barry_arg_4 = to_i64(&(meta[crate::numeric::checked_scratch_index(2_i64)])); let __barry_arg_5 = max_error; let __barry_arg_6 = min_contrast; let __barry_arg_8 = candidate_offset; let __barry_arg_9 = deadline; self.finder_candidates(&*ends, __barry_arg_1, &*thresholds, &*values, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut *candidates, __barry_arg_8, __barry_arg_9) };
    }

    /// Batch scan-line observations using descriptors and shared sample buffers; write per-line levels, counts and candidates.
    pub(crate) fn source_lines_candidates(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, axis: i64, lines: i64, descriptors: &[i64], values: &mut [f64], valid: &mut [i64], thresholds: &mut [f64], ends: &mut [i64], meta: &mut [f64], counts: &mut [i64], levels: &mut [f64], candidates: &mut [f64], gray: &[f64], evidence: &[i64], max_error: f64, min_contrast: f64, deadline: f64) -> bool {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (width < 1_i64) || (height < 1_i64) || (stride < width) || ((pixels.len() as i64) < width) || ((height - 1_i64) > ({ let __barry_left: i64 = pixels.len() as i64 - width; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
        if ((axis != 0_i64) && (axis != 1_i64)) || (lines < 1_i64) || (lines > 8_i64) || ((descriptors.len() as i64) < (3_i64 * lines)) {
            panic!("{}", "invalid QR source batch".to_string());
        }
        let extent: i64 = if axis == 0_i64 { width } else { height };
        let outer_extent: i64 = if axis == 0_i64 { height } else { width };
        let mut max_count: i64 = 0_i64;
        let _row: i64 = 0_i64;
        let mut count: i64;
        let mut first: i64;
        let mut outer: i64;
        for row in 0_i64..lines {
            first = to_i64(&(descriptors[crate::numeric::checked_scratch_index(3_i64 * row)]));
            outer = to_i64(&(descriptors[crate::numeric::checked_scratch_index((3_i64 * row) + 1_i64)]));
            count = to_i64(&(descriptors[crate::numeric::checked_scratch_index((3_i64 * row) + 2_i64)]));
            if (count < 1_i64) || (count > 2048_i64) || (first < 0_i64) || (first > (extent - count)) || (outer < 0_i64) || (outer >= outer_extent) {
                panic!("{}", "invalid QR source cut".to_string());
            }
            max_count = maximum(max_count, count);
        }
        let rounded: i64 = ({ let __barry_left: i64 = max_count + 63_i64; let __barry_right: i64 = 64_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * 64_i64;
        if (lines * rounded) > 8192_i64 {
            panic!("{}", "invalid QR source batch sample budget".to_string());
        }
        if ((values.len() as i64) < max_count) || ((valid.len() as i64) < max_count) || ((thresholds.len() as i64) < max_count) || ((ends.len() as i64) < max_count) || ((meta.len() as i64) < 4_i64) || ((counts.len() as i64) < lines) || ((levels.len() as i64) < (2_i64 * lines)) || ((candidates.len() as i64) < (256_i64 * lines)) || ((gray.len() as i64) < 31329_i64) || ((evidence.len() as i64) < 31329_i64) {
            panic!("{}", "invalid QR source batch buffers".to_string());
        }
        for row in 0_i64..lines {
            first = to_i64(&(descriptors[crate::numeric::checked_scratch_index(3_i64 * row)]));
            outer = to_i64(&(descriptors[crate::numeric::checked_scratch_index((3_i64 * row) + 1_i64)]));
            count = to_i64(&(descriptors[crate::numeric::checked_scratch_index((3_i64 * row) + 2_i64)]));
            let found: i64 = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = first; let __barry_arg_5 = outer; let __barry_arg_6 = axis; let __barry_arg_7 = count; let __barry_arg_14 = 256_i64 * row; let __barry_arg_15 = max_error; let __barry_arg_16 = min_contrast; let __barry_arg_17 = deadline; self.source_line_candidates(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut *values, &mut *valid, &mut *thresholds, &mut *ends, &mut *meta, &mut *candidates, __barry_arg_14, __barry_arg_15, __barry_arg_16, __barry_arg_17) };
            if found < 0_i64 {
                return false;
            }
            { let __barry_value = found; let __barry_index = crate::numeric::checked_scratch_index(row); counts[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(meta[crate::numeric::checked_scratch_index(0_i64)])); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * row); levels[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(meta[crate::numeric::checked_scratch_index(1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * row) + 1_i64); levels[__barry_index] = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Measure finder run pattern, pitch and contrast against caller thresholds, rejecting unsupported observations.
    pub fn measure_pattern(&self, values: &[f64], valid: &[i64], threshold: f64, polarity: i64, max_error: f64, min_contrast: f64, measurements: &mut [f64], deadline: f64) -> i64 {
    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if ((values.len() as i64) < 97_i64) || ((valid.len() as i64) < 97_i64) || ((measurements.len() as i64) < 4_i64) {
            panic!("{}", "invalid QR pattern layout".to_string());
        }
        if (polarity != 0_i64) && (polarity != 1_i64) {
            panic!("{}", "invalid QR polarity".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        if (valid[crate::numeric::checked_scratch_index(48_i64)] == 0_i64) || ((to_i64(&((values[crate::numeric::checked_scratch_index(48_i64)] < threshold))) ^ polarity) != 1_i64) {
            return if perf_counter() < deadline { 0_i64 } else { -1_i64 };
        }
        let mut left: i64 = 48_i64;
        let mut right: i64 = 48_i64;
        while (left > 0_i64) && (valid[crate::numeric::checked_scratch_index(left - 1_i64)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(left - 1_i64)] < threshold))) ^ polarity) == 1_i64) {
            left -= 1_i64;
        }
        while (right < 96_i64) && (valid[crate::numeric::checked_scratch_index(right + 1_i64)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(right + 1_i64)] < threshold))) ^ polarity) == 1_i64) {
            right += 1_i64;
        }
        let mut lwhite: i64 = left - 1_i64;
        let mut rwhite: i64 = right + 1_i64;
        while (lwhite >= 0_i64) && (valid[crate::numeric::checked_scratch_index(lwhite)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(lwhite)] < threshold))) ^ polarity) == 0_i64) {
            lwhite -= 1_i64;
        }
        while (rwhite < 97_i64) && (valid[crate::numeric::checked_scratch_index(rwhite)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(rwhite)] < threshold))) ^ polarity) == 0_i64) {
            rwhite += 1_i64;
        }
        let mut lblack: i64 = lwhite;
        let mut rblack: i64 = rwhite;
        while (lblack >= 0_i64) && (valid[crate::numeric::checked_scratch_index(lblack)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(lblack)] < threshold))) ^ polarity) == 1_i64) {
            lblack -= 1_i64;
        }
        while (rblack < 97_i64) && (valid[crate::numeric::checked_scratch_index(rblack)] != 0_i64) && ((to_i64(&((values[crate::numeric::checked_scratch_index(rblack)] < threshold))) ^ polarity) == 1_i64) {
            rblack += 1_i64;
        }
        if (lblack < 0_i64) || (rblack >= 97_i64) {
            return if perf_counter() < deadline { 0_i64 } else { -1_i64 };
        }
        let error: f64 = qr_finder_ratio(to_f64(&((lwhite - lblack))), to_f64(&(((left - lwhite) - 1_i64))), to_f64(&(((right - left) + 1_i64))), to_f64(&(((rwhite - right) - 1_i64))), to_f64(&((rblack - rwhite))));
        if error > max_error {
            return if perf_counter() < deadline { 0_i64 } else { -1_i64 };
        }
        let mut black_sum: f64 = 0.0_f64;
        let mut white_sum: f64 = 0.0_f64;
        let mut black_count: i64 = 0_i64;
        let mut white_count: i64 = 0_i64;
        for sample in (lblack + 1_i64)..rblack {
            if (to_i64(&((values[crate::numeric::checked_scratch_index(sample)] < threshold))) ^ polarity) == 1_i64 {
                black_sum += to_f64(&(values[crate::numeric::checked_scratch_index(sample)]));
                black_count += 1_i64;
            } else {
                white_sum += to_f64(&(values[crate::numeric::checked_scratch_index(sample)]));
                white_count += 1_i64;
            }
        }
        if (black_count == 0_i64) || (white_count == 0_i64) {
            return if perf_counter() < deadline { 0_i64 } else { -1_i64 };
        }
        let mut observed: f64 = ((white_sum as f64) / (to_f64(&(white_count)) as f64)) - ((black_sum as f64) / (to_f64(&(black_count)) as f64));
        if polarity != 0_i64 {
            observed = -observed;
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        if observed < min_contrast {
            return 0_i64;
        }
        { let __barry_value = (0.5_f64 * to_f64(&((left + right)))) - 48.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); measurements[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(((rblack - lblack) - 1_i64))); let __barry_index = crate::numeric::checked_scratch_index(1_i64); measurements[__barry_index] = __barry_value; };
        { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(2_i64); measurements[__barry_index] = __barry_value; };
        { let __barry_value = observed; let __barry_index = crate::numeric::checked_scratch_index(3_i64); measurements[__barry_index] = __barry_value; };
        return 1_i64;
    }

    /// Extract threshold crossings and run ends from count grayscale values for subsequent finder-ratio testing.
    pub fn line_features(&self, values: &[f64], count: i64, thresholds: &mut [f64], ends: &mut [i64], meta: &mut [f64], deadline: f64) -> i64 {
        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (count < 0_i64) || (count > 2048_i64) || ((values.len() as i64) < count) || ((thresholds.len() as i64) < count) || ((ends.len() as i64) < count) || ((meta.len() as i64) < 4_i64) {
            panic!("{}", "invalid QR line layout".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        if count == 0_i64 {
            return 0_i64;
        }
        let mut low: f64 = 255.0_f64;
        let mut high: f64 = 0.0_f64;
        let _i: i64;
        for i in 0_i64..count {
            low = minimum(low, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
            high = maximum(high, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
        }
        { let __barry_value = low; let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
        { let __barry_value = high; let __barry_index = crate::numeric::checked_scratch_index(1_i64); meta[__barry_index] = __barry_value; };
        if (high - low) < 24.0_f64 {
            return 0_i64;
        }
        let global_threshold: f64 = (low + high) * 0.5_f64;
        { let __barry_value = global_threshold; let __barry_index = crate::numeric::checked_scratch_index(3_i64); meta[__barry_index] = __barry_value; };
        let mut previous_low: f64 = 255.0_f64;
        let mut previous_high: f64 = 0.0_f64;
        let mut current_low: f64 = 255.0_f64;
        let mut current_high: f64 = 0.0_f64;
        for i in 0_i64..minimum(count, 64_i64) {
            current_low = minimum(current_low, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
            current_high = maximum(current_high, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
        }
        for block in (0_i64..count).step_by(64) {
            let mut next_low: f64 = 255.0_f64;
            let mut next_high: f64 = 0.0_f64;
            for i in (block + 64_i64)..minimum(count, block + 128_i64) {
                next_low = minimum(next_low, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
                next_high = maximum(next_high, to_f64(&(values[crate::numeric::checked_scratch_index(i)])));
            }
            let local_low: f64 = { let __barry_extreme_0: f64 = previous_low; let __barry_extreme_1: f64 = current_low; let __barry_extreme_2: f64 = next_low; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 < __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 < __barry_extreme { __barry_extreme = __barry_extreme_2; } __barry_extreme };
            let local_high: f64 = { let __barry_extreme_0: f64 = previous_high; let __barry_extreme_1: f64 = current_high; let __barry_extreme_2: f64 = next_high; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 > __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 > __barry_extreme { __barry_extreme = __barry_extreme_2; } __barry_extreme };
            let mut threshold: f64 = global_threshold;
            if (local_high - local_low) >= 24.0_f64 {
                threshold = (local_low + local_high) * 0.5_f64;
            }
            for i in block..minimum(count, block + 64_i64) {
                { let __barry_value = threshold; let __barry_index = crate::numeric::checked_scratch_index(i); thresholds[__barry_index] = __barry_value; };
            }
            previous_low = current_low;
            previous_high = current_high;
            current_low = next_low;
            current_high = next_high;
        }
        let mut color: i64 = to_i64(&((to_f64(&(values[crate::numeric::checked_scratch_index(0_i64)])) < to_f64(&(thresholds[crate::numeric::checked_scratch_index(0_i64)])))));
        { let __barry_value = to_f64(&(color)); let __barry_index = crate::numeric::checked_scratch_index(2_i64); meta[__barry_index] = __barry_value; };
        let mut runs: i64 = 0_i64;
        for i in 1_i64..count {
            let next_color: i64 = to_i64(&((to_f64(&(values[crate::numeric::checked_scratch_index(i)])) < to_f64(&(thresholds[crate::numeric::checked_scratch_index(i)])))));
            if next_color != color {
                { let __barry_value = to_i64(&(i)); let __barry_index = crate::numeric::checked_scratch_index(runs); ends[__barry_index] = __barry_value; };
                runs += 1_i64;
                color = next_color;
            }
        }
        { let __barry_value = count; let __barry_index = crate::numeric::checked_scratch_index(runs); ends[__barry_index] = __barry_value; };
        return if perf_counter() < deadline { runs + 1_i64 } else { -1_i64 };
    }

    /// Test consecutive runs for finder ratio and contrast, storing bounded candidates at candidate_offset.
    pub fn finder_candidates(&mut self, ends: &[i64], count: i64, thresholds: &[f64], values: &[f64], initial_color: i64, max_error: f64, min_contrast: f64, candidates: &mut [f64], candidate_offset: i64, deadline: f64) -> i64 {
    assert!(candidate_offset >= 0 && candidates.len() >= 256 &&
        usize::try_from(candidate_offset).is_ok_and(|n| n <= candidates.len()-256),
        "invalid QR candidate offset or capacity");

    
    

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if (candidate_offset < 0_i64) || (candidate_offset > (candidates.len() as i64 - 256_i64)) {
            panic!("{}", "invalid QR finder candidate offset".to_string());
        }
        if (count < 0_i64) || (count > 2048_i64) || ((ends.len() as i64) < count) {
            panic!("{}", "invalid QR finder layout".to_string());
        }
        if (initial_color != 0_i64) && (initial_color != 1_i64) {
            panic!("{}", "invalid QR initial color".to_string());
        }
        let length: i64 = if count > 0_i64 { to_i64(&(ends[crate::numeric::checked_scratch_index(count - 1_i64)])) } else { 0_i64 };
        if (length < 0_i64) || (length > 2048_i64) || ((values.len() as i64) < length) || ((thresholds.len() as i64) < length) {
            panic!("{}", "invalid QR finder source span".to_string());
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut previous: i64 = 0_i64;
        let _i: i64;
        for i in 0_i64..count {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            let end: i64 = to_i64(&(ends[crate::numeric::checked_scratch_index(i)]));
            if (end <= previous) || (end > length) {
                panic!("{}", "invalid QR finder run ends".to_string());
            }
            previous = end;
        }
        let mut prefix_ready: bool = false;
        let mut found: i64 = 0_i64;
        let mut a = 0.0_f64;
        let mut b = 0.0_f64;
        let mut c = 0.0_f64;
        let mut d = 0.0_f64;
        let mut e = 0.0_f64;
        for j in 0_i64..(count - 4_i64) {
            if (({ let __barry_left: i64 = j; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            let start: i64 = if j > 0_i64 { to_i64(&(ends[crate::numeric::checked_scratch_index(j - 1_i64)])) } else { 0_i64 };
            if j == 0 {
                a = to_f64(&(ends[0] - start));
                b = to_f64(&(ends[1] - ends[0]));
                c = to_f64(&(ends[2] - ends[1]));
                d = to_f64(&(ends[3] - ends[2]));
                e = to_f64(&(ends[4] - ends[3]));
            } else {
                a = b;
                b = c;
                c = d;
                d = e;
                e = to_f64(&(ends[(j + 4) as usize] - ends[(j + 3) as usize]));
            }
            let error: f64 = qr_finder_ratio(a, b, c, d, e);
            if (error == 100.0_f64) || (!(error < max_error)) {
                continue;
            }
            if !prefix_ready {
                let mut total: f64 = 0.0_f64;
                for i in 0_i64..length {
                    if (({ let __barry_left: i64 = i; let __barry_right: i64 = 128_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                        return -1_i64;
                    }
                    total = total + to_f64(&(values[crate::numeric::checked_scratch_index(i)]));
                    { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(i); self.line_points[__barry_index] = __barry_value; };
                }
                prefix_ready = true;
            }
            let mut black: f64 = 0.0_f64;
            let mut white: f64 = 0.0_f64;
            for k in 0_i64..5_i64 {
                let lo: i64 = if (j + k) > 0_i64 { to_i64(&(ends[crate::numeric::checked_scratch_index((j + k) - 1_i64)])) } else { 0_i64 };
                let hi: i64 = to_i64(&(ends[crate::numeric::checked_scratch_index(j + k)]));
                let mut run_sum: f64 = to_f64(&(to_f64(&(self.line_points[crate::numeric::checked_scratch_index(hi - 1_i64)]))));
                if lo > 0_i64 {
                    run_sum = run_sum - to_f64(&(to_f64(&(self.line_points[crate::numeric::checked_scratch_index(lo - 1_i64)]))));
                }
                if ({ let __barry_left: i64 = k; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    black = black + run_sum;
                } else {
                    white = white + run_sum;
                }
            }
            let polarity: i64 = 1_i64 - ({ let __barry_left: i64 = initial_color + j; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
            let mut contrast: f64 = ((white as f64) / ((b + d) as f64)) - ((black as f64) / (((a + c) + e) as f64));
            if polarity == 1_i64 {
                contrast = -contrast;
            }
            if !(contrast >= min_contrast) {
                continue;
            }
            if found == 64_i64 {
                return if perf_counter() < deadline { 65_i64 } else { -1_i64 };
            }
            let center: f64 = ((to_f64(&(ends[crate::numeric::checked_scratch_index(j + 4_i64)])) - e) - d) - (0.5_f64 * c);
            let index: i64 = maximum(0_i64, minimum(length - 1_i64, to_i64(&(center))));
            let offset: i64 = candidate_offset + (4_i64 * found);
            { let __barry_value = center; let __barry_index = crate::numeric::checked_scratch_index(offset); candidates[__barry_index] = __barry_value; };
            { let __barry_value = (((((a + b) + c) + d) + e) as f64) / (7.0_f64 as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + 1_i64); candidates[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(polarity)); let __barry_index = crate::numeric::checked_scratch_index(offset + 2_i64); candidates[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(thresholds[crate::numeric::checked_scratch_index(index)])); let __barry_index = crate::numeric::checked_scratch_index(offset + 3_i64); candidates[__barry_index] = __barry_value; };
            found += 1_i64;
        }
        return if perf_counter() < deadline { found } else { -1_i64 };
    }

    /// Copy at most 8192 integer byte entries into a new String using lossy UTF-8 conversion; malformed spans panic.
    pub fn utf8_text(&self, values: &[i64], count: i64) -> String {
    assert!(!self.closed, "QR numerical backend is closed");
    assert!((0..=8192).contains(&count) && values.len() >= count as usize, "invalid QR UTF8 count");
    let mut bytes=[0u8;8192];
    for i in 0..count as usize { bytes[i]=u8::try_from(values[i]).expect("invalid QR UTF8 byte"); }
    std::str::from_utf8(&bytes[..count as usize]).expect("invalid QR UTF8").to_owned()
}

    /// Close the backend and invalidate reusable output; this does not transfer any buffer to a caller.
    pub fn close(&mut self) {
        { let __barry_value = true; self.closed = __barry_value; };
    }
}
