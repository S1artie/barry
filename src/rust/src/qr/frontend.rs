// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Image-to-QR frontend: scan lines propose finder patterns, triples establish pose, projective controls and optional curvature refine sampling, then the matrix decoder validates payload. Source geometry is in pixels; lattice geometry is in modules. Scratch, caches and resumable scan state belong to this owner, not to parallel calls. Admission cutoffs do not replace the caller's absolute deadline.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::pipeline::records::QrSourceIdentity;
use crate::{QrSubtype, QrSubtypeSet};

#[path = "frontend_geometry.rs"]
mod geometry;
use geometry::{GridImage, valid_identity, valid_size};

/// Return whether a row offset was already covered by any positive earlier scan spacing; nonpositive spacings are disabled.
pub fn barry_core__source_row_skipped(offset: i64, previous_a: i64, previous_b: i64, previous_c: i64) -> bool {
    return ((previous_a > 0_i64) && (({ let __barry_left: i64 = offset; let __barry_right: i64 = previous_a; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64)) || ((previous_b > 0_i64) && (({ let __barry_left: i64 = offset; let __barry_right: i64 = previous_b; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64)) || ((previous_c > 0_i64) && (({ let __barry_left: i64 = offset; let __barry_right: i64 = previous_c; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64));
}

/// Compare candidate/body quadrilaterals with projected lattice evidence, then optionally test a surrounding frame under the same deadline.
pub(crate) fn barry_core__qr_source_matches_lattice(numerics: &mut QRNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], body: &[f64], rows: i64, columns: i64, warp: &[f64], warp_offset: i64, allow_frame: bool, require_axes: bool, homography: &mut [f64], points: &mut [f64], values: &mut [f64], valid: &mut [i64], meta: &mut [f64], deadline: f64) -> i64 {
    if (rows < 1_i64) || (rows > 177_i64) || (columns < 1_i64) || (columns > 177_i64) || ((corners.len() as i64) != 8_i64) || ((body.len() as i64) != 8_i64) {
        return 0_i64;
    }
    if perf_counter() >= deadline {
        return 0_i64;
    }
    let _i: i64 = 0_i64;
    for i in 0_i64..8_i64 {
        if (!f64_isfinite(to_f64(&(corners[crate::numeric::checked_scratch_index(i)])))) || (!f64_isfinite(to_f64(&(body[crate::numeric::checked_scratch_index(i)])))) {
            return 0_i64;
        }
    }
    let mut candidate_sign: f64 = 0.0_f64;
    let mut body_sign: f64 = 0.0_f64;
    for i in 0_i64..4_i64 {
        let j: i64 = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let k: i64 = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let cross: f64 = ((to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * j)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * i)]))) * (to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) - ((to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))) * (to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * k)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * j)]))));
        let body_cross: f64 = ((to_f64(&(body[crate::numeric::checked_scratch_index(2_i64 * j)])) - to_f64(&(body[crate::numeric::checked_scratch_index(2_i64 * i)]))) * (to_f64(&(body[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])) - to_f64(&(body[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) - ((to_f64(&(body[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])) - to_f64(&(body[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))) * (to_f64(&(body[crate::numeric::checked_scratch_index(2_i64 * k)])) - to_f64(&(body[crate::numeric::checked_scratch_index(2_i64 * j)]))));
        if ((cross).abs() < 1e-10_f64) || ((body_cross).abs() < 1e-10_f64) {
            return 0_i64;
        }
        if (i > 0_i64) && (((cross * candidate_sign) <= 0.0_f64) || ((body_cross * body_sign) <= 0.0_f64)) {
            return 0_i64;
        }
        candidate_sign = cross;
        body_sign = body_cross;
    }
    if !{ let __barry_arg_1 = to_f64(&(columns)); let __barry_arg_2 = to_f64(&(rows)); let __barry_arg_4 = deadline; quad_homography(&*body, __barry_arg_1, __barry_arg_2, &mut *homography, __barry_arg_4) } {
        return 0_i64;
    }
    if !{ let __barry_arg_3 = warp_offset; let __barry_arg_4 = rows; let __barry_arg_5 = columns; let __barry_arg_6 = require_axes; let __barry_arg_8 = deadline; numerics.association_points(&*homography, &*corners, &*warp, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut *points, __barry_arg_8) } {
        return 0_i64;
    }
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = if require_axes { 2304_i64 } else { 1280_i64 }; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*points, __barry_arg_5, &mut *values, &mut *valid, __barry_arg_8) } {
        return 0_i64;
    }
    if !{ let __barry_arg_1 = 1280_i64; let __barry_arg_3 = deadline; numerics.source_extrema(&*values, __barry_arg_1, &mut *meta, __barry_arg_3) } {
        return 0_i64;
    }
    let low: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(0_i64)]));
    let high: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(1_i64)]));
    if (high - low) < 24.0_f64 {
        return 0_i64;
    }
    let midpoint: f64 = (low + high) * 0.5_f64;
    let mut status: i64 = { let __barry_arg_0 = &mut *numerics; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_7 = midpoint; let __barry_arg_8 = false; let __barry_arg_9 = require_axes; let __barry_arg_10 = 0.0_f64; let __barry_arg_11 = 0.0_f64; let __barry_arg_12 = 0.0_f64; let __barry_arg_13 = 0.0_f64; let __barry_arg_14 = 1.0_f64; let __barry_arg_15 = 1.0_f64; let __barry_arg_16 = deadline; barry_core__qr_association_status(__barry_arg_0, &*points, &*values, &*valid, &mut *meta, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14, __barry_arg_15, __barry_arg_16) };
    if status != 2_i64 {
        return if status == 0_i64 { 1_i64 } else { 0_i64 };
    }
    if !allow_frame {
        return 0_i64;
    }
    status = { let __barry_arg_0 = &mut *numerics; let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_7 = to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)])); let __barry_arg_8 = to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)])); let __barry_arg_9 = to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)])); let __barry_arg_10 = to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)])); let __barry_arg_11 = to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)])); let __barry_arg_12 = to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)])); let __barry_arg_13 = to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])); let __barry_arg_14 = to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)])); let __barry_arg_15 = midpoint; let __barry_arg_17 = warp_offset; let __barry_arg_18 = require_axes; let __barry_arg_19 = 0_i64; let __barry_arg_25 = deadline; barry_core__qr_frame_matches(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14, __barry_arg_15, &*warp, __barry_arg_17, __barry_arg_18, __barry_arg_19, &*homography, &mut *points, &mut *values, &mut *valid, &mut *meta, __barry_arg_25) };
    if (status != 0_i64) || (!require_axes) {
        return status;
    }
    if perf_counter() >= deadline {
        return -1_i64;
    }
    return { let __barry_arg_0 = &mut *numerics; let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_7 = to_f64(&(homography[crate::numeric::checked_scratch_index(0_i64)])); let __barry_arg_8 = to_f64(&(homography[crate::numeric::checked_scratch_index(1_i64)])); let __barry_arg_9 = to_f64(&(homography[crate::numeric::checked_scratch_index(2_i64)])); let __barry_arg_10 = to_f64(&(homography[crate::numeric::checked_scratch_index(3_i64)])); let __barry_arg_11 = to_f64(&(homography[crate::numeric::checked_scratch_index(4_i64)])); let __barry_arg_12 = to_f64(&(homography[crate::numeric::checked_scratch_index(5_i64)])); let __barry_arg_13 = to_f64(&(homography[crate::numeric::checked_scratch_index(6_i64)])); let __barry_arg_14 = to_f64(&(homography[crate::numeric::checked_scratch_index(7_i64)])); let __barry_arg_15 = midpoint; let __barry_arg_17 = warp_offset; let __barry_arg_18 = true; let __barry_arg_19 = 1_i64; let __barry_arg_25 = deadline; barry_core__qr_frame_matches(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14, __barry_arg_15, &*warp, __barry_arg_17, __barry_arg_18, __barry_arg_19, &*homography, &mut *points, &mut *values, &mut *valid, &mut *meta, __barry_arg_25) };
}

/// Classify source-association metrics and optional frame/axis proof using module dimensions and source-pixel observations.
pub fn barry_core__qr_association_status(numerics: &QRNumerics, points: &[f64], values: &[f64], valid: &[i64], meta: &mut [f64], rows: i64, columns: i64, midpoint: f64, framed: bool, require_axes: bool, left: f64, right: f64, top: f64, bottom: f64, frame_band_x: f64, frame_band_y: f64, deadline: f64) -> i64 {
    let finished: i64 = { let __barry_arg_4 = rows; let __barry_arg_5 = columns; let __barry_arg_6 = midpoint; let __barry_arg_7 = framed; let __barry_arg_8 = require_axes; let __barry_arg_9 = left; let __barry_arg_10 = right; let __barry_arg_11 = top; let __barry_arg_12 = bottom; let __barry_arg_13 = 24.0_f64; let __barry_arg_14 = 0.25_f64; let __barry_arg_15 = frame_band_x; let __barry_arg_16 = frame_band_y; let __barry_arg_17 = deadline; numerics.association_metrics(&*points, &*values, &*valid, &mut *meta, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14, __barry_arg_15, __barry_arg_16, __barry_arg_17) };
    if finished != 0_i64 {
        return 1_i64;
    }
    let weight: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(0_i64)]));
    let unexplained: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(1_i64)]));
    let outside_weight: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(2_i64)]));
    if (perf_counter() >= deadline) || (weight < 72.0_f64) {
        return 1_i64;
    }
    let mut explained: bool = unexplained <= (weight * 0.2_f64);
    if require_axes {
        let x_weight: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(3_i64)]));
        let x_unexplained: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(4_i64)]));
        let y_weight: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(5_i64)]));
        let y_unexplained: f64 = to_f64(&(meta[crate::numeric::checked_scratch_index(6_i64)]));
        if (x_weight < 72.0_f64) || (y_weight < 72.0_f64) {
            return 1_i64;
        }
        explained = explained && (x_unexplained <= (x_weight * 0.2_f64)) && (y_unexplained <= (y_weight * 0.2_f64));
    }
    if explained {
        return 0_i64;
    }
    if (!framed) && (outside_weight > 0.0_f64) && ((unexplained - outside_weight) <= (weight * 0.2_f64)) {
        return 2_i64;
    }
    return 1_i64;
}

/// Track an inner/outer paper boundary across candidate observations with polarity and footprint checks; meta holds intermediate measurements.
pub fn barry_core__qr_paper_step_track(points: &[f64], values: &[f64], valid: &[i64], side: i64, position: i64, candidate: i64, polarity: i64, normal_size: f64, footprint: f64, meta: &mut [f64], deadline: f64) -> i64 {
    let selected: i64 = (candidate * 18_i64) + (position * 3_i64);
    let inner: i64 = selected + (if (side == 0_i64) || (side == 2_i64) { 2_i64 } else { 1_i64 });
    let outer: i64 = selected + (if (side == 0_i64) || (side == 2_i64) { 1_i64 } else { 2_i64 });
    if (valid[crate::numeric::checked_scratch_index(inner)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(outer)] == 0_i64) {
        return 0_i64;
    }
    let sign: f64 = to_f64(&(polarity));
    let mut inside: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(inner)])) * sign;
    let mut outside: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(outer)])) * sign;
    if (inside - outside) < 24.0_f64 {
        return 0_i64;
    }
    let distance: f64 = 1.0_f64 + ((((to_f64(&(candidate)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
    let mut threshold: f64 = (inside + outside) * 0.5_f64;
    let mut crossing: f64 = 0.0_f64;
    let mut uncertainty: f64 = 0.0_f64;
    let mut contrast: f64 = 0.0_f64;
    let mut lower: f64 = 0.0_f64;
    let mut upper: f64 = 0.0_f64;
    let mut lower_value: f64 = 0.0_f64;
    let mut upper_value: f64 = 0.0_f64;
    let mut lower_index: i64 = -1_i64;
    let mut upper_index: i64 = -1_i64;
    let _lane: i64 = 0_i64;
    let mut probe: i64 = 0_i64;
    let _sample: i64 = 0_i64;
    let _pass_index: i64 = 0_i64;
    let mut transition_lower: f64 = 0.0_f64;
    let mut transition_upper: f64 = 0.0_f64;
    let mut normal_footprint: f64 = 0.0_f64;
    for pass_index in 0_i64..2_i64 {
        lower = distance - 1.0_f64;
        upper = distance + 1.0_f64;
        lower_index = -1_i64;
        upper_index = -1_i64;
        let mut base: f64;
        let mut phase: f64;
        let mut shift: f64;
        let mut value: f64;
        for lane in 0_i64..64_i64 {
            if (({ let __barry_left: i64 = lane; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            base = 1.0_f64 + ((((to_f64(&(lane)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
            for sample in 0_i64..3_i64 {
                probe = ((lane * 18_i64) + (position * 3_i64)) + sample;
                if valid[crate::numeric::checked_scratch_index(probe)] == 0_i64 {
                    continue;
                }
                shift = if sample == 0_i64 { 0.0_f64 } else { if sample == 1_i64 { -1.0_f64 } else { 1.0_f64 } };
                phase = base + (if (side == 1_i64) || (side == 3_i64) { shift } else { -shift });
                if (phase < (distance - 1.0_f64)) || (phase > (distance + 1.0_f64)) {
                    continue;
                }
                value = to_f64(&(values[crate::numeric::checked_scratch_index(probe)])) * sign;
                if (value >= threshold) && ((lower_index < 0_i64) || (phase > lower)) {
                    lower = phase;
                    lower_value = value;
                    lower_index = probe;
                }
                if (value < threshold) && ((upper_index < 0_i64) || (phase < upper)) {
                    upper = phase;
                    upper_value = value;
                    upper_index = probe;
                }
            }
        }
        if (lower_index < 0_i64) || (upper_index < 0_i64) || (lower >= upper) || (lower_value <= upper_value) {
            return 0_i64;
        }
        crossing = lower + ((((upper - lower) * (lower_value - threshold)) as f64) / ((lower_value - upper_value) as f64));
        let dx: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(2_i64 * upper_index)])) - to_f64(&(points[crate::numeric::checked_scratch_index(2_i64 * lower_index)]));
        let dy: f64 = to_f64(&(points[crate::numeric::checked_scratch_index((2_i64 * upper_index) + 1_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index((2_i64 * lower_index) + 1_i64)]));
        let physical: f64 = sqrt((dx * dx) + (dy * dy));
        if (!f64_isfinite(physical)) || (physical <= 1e-10_f64) {
            return 0_i64;
        }
        normal_footprint = maximum(footprint, ((upper - lower) as f64) / (physical as f64));
        uncertainty = ((upper - lower) * 0.5_f64) + normal_footprint;
        if (!f64_isfinite(uncertainty)) || (uncertainty > 1.0_f64) {
            return 0_i64;
        }
        if pass_index == 0_i64 {
            let plateau_width: f64 = maximum(normal_footprint, (14.0_f64 as f64) / (64.0_f64 as f64));
            let mut inside_count: i64 = 0_i64;
            let mut inside_sum: f64 = 0.0_f64;
            let mut inside_distance: f64 = 0.0_f64;
            let mut inside_min: f64 = 1e+30_f64;
            let mut inside_max: f64 = -1e+30_f64;
            let mut inside_first: f64 = 1e+30_f64;
            let mut inside_last: f64 = -1e+30_f64;
            let mut plateau_found: bool = false;
            let _outside_shift: i64 = 0_i64;
            for outside_shift in 0_i64..64_i64 {
                let outside_start: f64 = (crossing + normal_footprint) + (((to_f64(&(outside_shift)) * 7.0_f64) as f64) / (64.0_f64 as f64));
                if (outside_shift > 0_i64) && ((((outside_start - inside_last) * 0.5_f64) + normal_footprint) > 1.0_f64) {
                    return 0_i64;
                }
                let mut outside_count: i64 = 0_i64;
                let mut outside_sum: f64 = 0.0_f64;
                let mut outside_distance: f64 = 0.0_f64;
                let mut outside_min: f64 = 1e+30_f64;
                let mut outside_max: f64 = -1e+30_f64;
                let mut outside_first: f64 = 1e+30_f64;
                let mut outside_last: f64 = -1e+30_f64;
                for lane in 0_i64..64_i64 {
                    if (({ let __barry_left: i64 = lane; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                        return -1_i64;
                    }
                    base = 1.0_f64 + ((((to_f64(&(lane)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
                    for sample in 0_i64..3_i64 {
                        probe = ((lane * 18_i64) + (position * 3_i64)) + sample;
                        if valid[crate::numeric::checked_scratch_index(probe)] == 0_i64 {
                            continue;
                        }
                        shift = if sample == 0_i64 { 0.0_f64 } else { if sample == 1_i64 { -1.0_f64 } else { 1.0_f64 } };
                        phase = base + (if (side == 1_i64) || (side == 3_i64) { shift } else { -shift });
                        value = to_f64(&(values[crate::numeric::checked_scratch_index(probe)])) * sign;
                        if (outside_shift == 0_i64) && ((((crossing - normal_footprint) - plateau_width) <= phase) && (phase <= (crossing - normal_footprint))) {
                            inside_count += 1_i64;
                            inside_sum += value;
                            inside_distance += phase;
                            inside_min = minimum(inside_min, value);
                            inside_max = maximum(inside_max, value);
                            inside_first = minimum(inside_first, phase);
                            inside_last = maximum(inside_last, phase);
                        }
                        if (outside_start <= phase) && (phase <= (outside_start + plateau_width)) {
                            outside_count += 1_i64;
                            outside_sum += value;
                            outside_distance += phase;
                            outside_min = minimum(outside_min, value);
                            outside_max = maximum(outside_max, value);
                            outside_first = minimum(outside_first, phase);
                            outside_last = maximum(outside_last, phase);
                        }
                    }
                }
                if (inside_count < 2_i64) || (inside_last <= inside_first) {
                    return 0_i64;
                }
                if (outside_count < 2_i64) || (outside_last <= outside_first) {
                    continue;
                }
                if (outside_max - outside_min) >= 24.0_f64 {
                    continue;
                }
                inside = (inside_sum as f64) / (to_f64(&(inside_count)) as f64);
                outside = (outside_sum as f64) / (to_f64(&(outside_count)) as f64);
                contrast = inside - outside;
                let inside_slope: f64 = ((inside_max - inside_min) as f64) / ((inside_last - inside_first) as f64);
                let outside_slope: f64 = ((outside_max - outside_min) as f64) / ((outside_last - outside_first) as f64);
                let separation: f64 = ((outside_distance as f64) / (to_f64(&(outside_count)) as f64)) - ((inside_distance as f64) / (to_f64(&(inside_count)) as f64));
                if (contrast < 24.0_f64) || ((contrast - (maximum(inside_slope, outside_slope) * separation)) < 24.0_f64) {
                    continue;
                }
                transition_lower = inside_last;
                transition_upper = outside_first;
                threshold = (inside + outside) * 0.5_f64;
                plateau_found = true;
                break;
            }
            if !plateau_found {
                return 0_i64;
            }
        }
    }
    if (crossing < transition_lower) || (crossing > transition_upper) {
        return 0_i64;
    }
    let envelope_center: f64 = (transition_lower + transition_upper) * 0.5_f64;
    uncertainty = ((transition_upper - transition_lower) * 0.5_f64) + normal_footprint;
    if (!f64_isfinite(uncertainty)) || (uncertainty > 1.0_f64) {
        return 0_i64;
    }
    let observed_phase: f64 = if (side == 0_i64) || (side == 2_i64) { -envelope_center } else { normal_size + envelope_center };
    { let __barry_value = observed_phase; let __barry_index = crate::numeric::checked_scratch_index(0_i64); meta[__barry_index] = __barry_value; };
    { let __barry_value = uncertainty; let __barry_index = crate::numeric::checked_scratch_index(1_i64); meta[__barry_index] = __barry_value; };
    { let __barry_value = contrast; let __barry_index = crate::numeric::checked_scratch_index(2_i64); meta[__barry_index] = __barry_value; };
    return 1_i64;
}

/// Test permitted paper-frame models around projected body edges; unsupported frame models and insufficient evidence reject association.
pub(crate) fn barry_core__qr_frame_matches(numerics: &mut QRNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, rows: i64, columns: i64, a: f64, b: f64, c: f64, d: f64, e: f64, f: f64, g: f64, h: f64, midpoint: f64, warp: &[f64], warp_offset: i64, require_axes: bool, frame_model: i64, homography: &[f64], points: &mut [f64], values: &mut [f64], valid: &mut [i64], meta: &mut [f64], deadline: f64) -> i64 {
    if (frame_model != 0_i64) && ((frame_model != 1_i64) || (!require_axes)) {
        return 0_i64;
    }
    let row_count: f64 = to_f64(&(rows));
    let column_count: f64 = to_f64(&(columns));
    let mut left: f64 = 0.0_f64;
    let mut right: f64 = column_count;
    let mut top: f64 = 0.0_f64;
    let mut bottom: f64 = row_count;
    let mut observed_x: f64 = 0.0_f64;
    let mut observed_y: f64 = 0.0_f64;
    let mut window_x: f64 = 0.0_f64;
    let mut window_y: f64 = 0.0_f64;
    let mut frame_band_x: f64 = 1.0_f64;
    let mut frame_band_y: f64 = 1.0_f64;
    let mut polarity: i64 = 0_i64;
    let _side: i64 = 0_i64;
    let _candidate: i64 = 0_i64;
    let _position: i64 = 0_i64;
    let _sample: i64 = 0_i64;
    let _corner: i64 = 0_i64;
    let mut probe: i64 = 0_i64;
    if require_axes {
        for probe in 0_i64..256_i64 {
            if (({ let __barry_left: i64 = probe; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return 0_i64;
            }
            window_x = maximum(window_x, to_f64(&(points[crate::numeric::checked_scratch_index(5120_i64 + (2_i64 * probe))])));
            window_y = maximum(window_y, to_f64(&(points[crate::numeric::checked_scratch_index(5121_i64 + (2_i64 * probe))])));
        }
    }
    let mut denominator: f64;
    let mut p: i64;
    let mut u: f64;
    let mut v: f64;
    for side in 0_i64..4_i64 {
        let normal_size: f64 = if side < 2_i64 { column_count } else { row_count };
        let tangent_size: f64 = if side < 2_i64 { row_count } else { column_count };
        let mut n: i64 = 0_i64;
        let mut distance: f64;
        let mut phase: f64;
        let mut shift: f64;
        for candidate in 0_i64..64_i64 {
            if perf_counter() >= deadline {
                return 0_i64;
            }
            distance = 1.0_f64 + ((((to_f64(&(candidate)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
            phase = if (side == 0_i64) || (side == 2_i64) { -distance } else { normal_size + distance };
            for position in 0_i64..6_i64 {
                let tangent: f64 = (((to_f64(&(position)) + 0.5_f64) * tangent_size) as f64) / (6.0_f64 as f64);
                for sample in 0_i64..3_i64 {
                    u = if side < 2_i64 { phase } else { tangent };
                    v = if side < 2_i64 { tangent } else { phase };
                    shift = if sample == 0_i64 { 0.0_f64 } else { if sample == 1_i64 { -1.0_f64 } else { 1.0_f64 } };
                    if side < 2_i64 {
                        u += shift;
                    } else {
                        v += shift;
                    }
                    denominator = ((g * u) + (h * v)) + 1.0_f64;
                    let mut sx: f64 = -1.0_f64;
                    let mut sy: f64 = -1.0_f64;
                    if f64_isfinite(denominator) && (denominator > 1e-10_f64) {
                        sx = ((((a * u) + (b * v)) + c) as f64) / (denominator as f64);
                        sy = ((((d * u) + (e * v)) + f) as f64) / (denominator as f64);
                    }
                    { let __barry_value = sx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); points[__barry_index] = __barry_value; };
                    { let __barry_value = sy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); points[__barry_index] = __barry_value; };
                    n += 1_i64;
                }
            }
        }
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = n; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*points, __barry_arg_5, &mut *values, &mut *valid, __barry_arg_8) } {
            return -1_i64;
        }
        let mut best: f64 = 0.0_f64;
        let mut best_phase: f64 = 0.0_f64;
        let mut best_polarity: i64 = 0_i64;
        let mut best_candidate: i64 = -1_i64;
        let mut paper_radius: f64 = 0.0_f64;
        for candidate in 0_i64..64_i64 {
            let mut dark_count: i64 = 0_i64;
            let mut light_count: i64 = 0_i64;
            let mut dark_score: f64 = 0.0_f64;
            let mut light_score: f64 = 0.0_f64;
            for position in 0_i64..6_i64 {
                p = (candidate * 18_i64) + (position * 3_i64);
                if (valid[crate::numeric::checked_scratch_index(p)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(p + 1_i64)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(p + 2_i64)] == 0_i64) {
                    continue;
                }
                let center: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(p)]));
                let mut dark: f64 = 0.0_f64;
                let mut light: f64 = 0.0_f64;
                if frame_model == 0_i64 {
                    dark = minimum(to_f64(&(values[crate::numeric::checked_scratch_index(p + 1_i64)])) - center, to_f64(&(values[crate::numeric::checked_scratch_index(p + 2_i64)])) - center);
                    light = minimum(center - to_f64(&(values[crate::numeric::checked_scratch_index(p + 1_i64)])), center - to_f64(&(values[crate::numeric::checked_scratch_index(p + 2_i64)])));
                } else {
                    let inner: i64 = p + (if (side == 0_i64) || (side == 2_i64) { 2_i64 } else { 1_i64 });
                    let outer: i64 = p + (if (side == 0_i64) || (side == 2_i64) { 1_i64 } else { 2_i64 });
                    dark = to_f64(&(values[crate::numeric::checked_scratch_index(inner)])) - to_f64(&(values[crate::numeric::checked_scratch_index(outer)]));
                    light = -dark;
                }
                if dark >= 24.0_f64 {
                    dark_count += 1_i64;
                    dark_score += dark;
                }
                if light >= 24.0_f64 {
                    light_count += 1_i64;
                    light_score += light;
                }
            }
            let mut chosen: i64 = 0_i64;
            let mut score: f64 = 0.0_f64;
            if (dark_count >= 5_i64) && (polarity != (-1_i64)) {
                chosen = 1_i64;
                score = dark_score;
            }
            if (light_count >= 5_i64) && (polarity != 1_i64) && (light_score > score) {
                chosen = -1_i64;
                score = light_score;
            }
            if (frame_model == 1_i64) && (chosen != 0_i64) {
                let mut track_count: i64 = 0_i64;
                let footprint: f64 = if side < 2_i64 { window_x } else { window_y };
                for position in 0_i64..6_i64 {
                    let step_status: i64 = { let __barry_arg_3 = side; let __barry_arg_4 = position; let __barry_arg_5 = candidate; let __barry_arg_6 = chosen; let __barry_arg_7 = normal_size; let __barry_arg_8 = footprint; let __barry_arg_10 = deadline; barry_core__qr_paper_step_track(&*points, &*values, &*valid, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut *meta, __barry_arg_10) };
                    if step_status < 0_i64 {
                        return -1_i64;
                    }
                    if step_status == 0_i64 {
                        continue;
                    }
                    { let __barry_value = to_f64(&(meta[crate::numeric::checked_scratch_index(0_i64)])); let __barry_index = crate::numeric::checked_scratch_index(2304_i64 + (2_i64 * track_count)); points[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(meta[crate::numeric::checked_scratch_index(1_i64)])); let __barry_index = crate::numeric::checked_scratch_index(2305_i64 + (2_i64 * track_count)); points[__barry_index] = __barry_value; };
                    track_count += 1_i64;
                }
                if track_count < 5_i64 {
                    continue;
                }
                let mut chosen_radius: f64 = 1e+30_f64;
                let mut chosen_phase: f64 = 0.0_f64;
                let _exclude: i64 = 0_i64;
                let _track: i64 = 0_i64;
                for exclude in (-1_i64)..track_count {
                    if (track_count - (if exclude < 0_i64 { 0_i64 } else { 1_i64 })) < 5_i64 {
                        continue;
                    }
                    let mut interval_low: f64 = 1e+30_f64;
                    let mut interval_high: f64 = -1e+30_f64;
                    for track in 0_i64..track_count {
                        if track == exclude {
                            continue;
                        }
                        let track_phase: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(2304_i64 + (2_i64 * track))]));
                        let track_radius: f64 = to_f64(&(points[crate::numeric::checked_scratch_index(2305_i64 + (2_i64 * track))]));
                        interval_low = minimum(interval_low, track_phase - track_radius);
                        interval_high = maximum(interval_high, track_phase + track_radius);
                    }
                    let radius: f64 = (interval_high - interval_low) * 0.5_f64;
                    if radius < chosen_radius {
                        chosen_radius = radius;
                        chosen_phase = (interval_high + interval_low) * 0.5_f64;
                    }
                }
                if chosen_radius > 1.0_f64 {
                    continue;
                }
                best_phase = chosen_phase;
                paper_radius = chosen_radius;
                best_polarity = chosen;
                best_candidate = candidate;
                break;
            }
            if score > best {
                best = score;
                distance = 1.0_f64 + ((((to_f64(&(candidate)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
                best_phase = if (side == 0_i64) || (side == 2_i64) { -distance } else { normal_size + distance };
                best_polarity = chosen;
                best_candidate = candidate;
            }
        }
        if best_polarity == 0_i64 {
            return 0_i64;
        }
        polarity = best_polarity;
        if frame_model == 1_i64 {
            if side < 2_i64 {
                observed_x = maximum(observed_x, paper_radius);
            } else {
                observed_y = maximum(observed_y, paper_radius);
            }
        } else if require_axes {
            let mut side_radius: f64 = 0.0_f64;
            for position in 0_i64..6_i64 {
                if perf_counter() >= deadline {
                    return 0_i64;
                }
                let selected: i64 = (best_candidate * 18_i64) + (position * 3_i64);
                if (valid[crate::numeric::checked_scratch_index(selected)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(selected + 1_i64)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(selected + 2_i64)] == 0_i64) {
                    continue;
                }
                let selected_center: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(selected)]));
                let mut reference: f64 = 0.0_f64;
                let mut quiet_limit: f64 = 0.0_f64;
                if polarity == 1_i64 {
                    reference = minimum(to_f64(&(values[crate::numeric::checked_scratch_index(selected + 1_i64)])), to_f64(&(values[crate::numeric::checked_scratch_index(selected + 2_i64)])));
                    if (reference - selected_center) < 24.0_f64 {
                        continue;
                    }
                    quiet_limit = reference - 24.0_f64;
                } else {
                    reference = maximum(to_f64(&(values[crate::numeric::checked_scratch_index(selected + 1_i64)])), to_f64(&(values[crate::numeric::checked_scratch_index(selected + 2_i64)])));
                    if (selected_center - reference) < 24.0_f64 {
                        continue;
                    }
                    quiet_limit = reference + 24.0_f64;
                }
                let mut lower: f64 = best_phase - 1.0_f64;
                let mut upper: f64 = best_phase + 1.0_f64;
                for candidate in 0_i64..64_i64 {
                    if (({ let __barry_left: i64 = candidate; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                        return 0_i64;
                    }
                    distance = 1.0_f64 + ((((to_f64(&(candidate)) + 0.5_f64) * 7.0_f64) as f64) / (64.0_f64 as f64));
                    phase = if (side == 0_i64) || (side == 2_i64) { -distance } else { normal_size + distance };
                    for sample in 0_i64..3_i64 {
                        probe = ((candidate * 18_i64) + (position * 3_i64)) + sample;
                        if valid[crate::numeric::checked_scratch_index(probe)] == 0_i64 {
                            continue;
                        }
                        let probe_value: f64 = to_f64(&(values[crate::numeric::checked_scratch_index(probe)]));
                        let quiet: bool = if polarity == 1_i64 { probe_value > quiet_limit } else { probe_value < quiet_limit };
                        if !quiet {
                            continue;
                        }
                        shift = if sample == 0_i64 { 0.0_f64 } else { if sample == 1_i64 { -1.0_f64 } else { 1.0_f64 } };
                        let probe_phase: f64 = phase + shift;
                        if (probe_phase < best_phase) && (probe_phase > lower) {
                            lower = probe_phase;
                        } else if (probe_phase > best_phase) && (probe_phase < upper) {
                            upper = probe_phase;
                        }
                    }
                }
                side_radius = { let __barry_extreme_0: f64 = side_radius; let __barry_extreme_1: f64 = best_phase - lower; let __barry_extreme_2: f64 = upper - best_phase; let mut __barry_extreme = __barry_extreme_0; if __barry_extreme_1 > __barry_extreme { __barry_extreme = __barry_extreme_1; } if __barry_extreme_2 > __barry_extreme { __barry_extreme = __barry_extreme_2; } __barry_extreme };
            }
            if side < 2_i64 {
                observed_x = maximum(observed_x, side_radius);
            } else {
                observed_y = maximum(observed_y, side_radius);
            }
        }
        if side == 0_i64 {
            left = best_phase;
        } else if side == 1_i64 {
            right = best_phase;
        } else if side == 2_i64 {
            top = best_phase;
        } else {
            bottom = best_phase;
        }
    }
    if require_axes {
        frame_band_x = minimum(1.0_f64, observed_x + (if frame_model == 0_i64 { window_x } else { 0.0_f64 }));
        frame_band_y = minimum(1.0_f64, observed_y + (if frame_model == 0_i64 { window_y } else { 0.0_f64 }));
    }
    let corner_samples: i64 = if frame_model == 0_i64 { 2_i64 } else { 4_i64 };
    for corner in 0_i64..4_i64 {
        for sample in 0_i64..corner_samples {
            u = if ({ let __barry_left: i64 = corner; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { left } else { right };
            v = if corner < 2_i64 { top } else { bottom };
            if frame_model == 0_i64 {
                if sample == 1_i64 {
                    u += if ({ let __barry_left: i64 = corner; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { 1.0_f64 } else { -1.0_f64 };
                    v += if corner < 2_i64 { 1.0_f64 } else { -1.0_f64 };
                }
            } else {
                u += (if sample < 2_i64 { frame_band_x } else { -frame_band_x }) * (if ({ let __barry_left: i64 = corner; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { 1.0_f64 } else { -1.0_f64 });
                v += (if ({ let __barry_left: i64 = sample; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { frame_band_y } else { -frame_band_y }) * (if corner < 2_i64 { 1.0_f64 } else { -1.0_f64 });
            }
            denominator = ((g * u) + (h * v)) + 1.0_f64;
            if (!f64_isfinite(denominator)) || (denominator <= 1e-10_f64) {
                return 0_i64;
            }
            p = (corner * corner_samples) + sample;
            { let __barry_value = ((((a * u) + (b * v)) + c) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); points[__barry_index] = __barry_value; };
            { let __barry_value = ((((d * u) + (e * v)) + f) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); points[__barry_index] = __barry_value; };
        }
    }
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 4_i64 * corner_samples; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*points, __barry_arg_5, &mut *values, &mut *valid, __barry_arg_8) } {
        return -1_i64;
    }
    for corner in 0_i64..4_i64 {
        p = corner * corner_samples;
        if frame_model == 0_i64 {
            if (valid[crate::numeric::checked_scratch_index(p)] == 0_i64) || (valid[crate::numeric::checked_scratch_index(p + 1_i64)] == 0_i64) {
                if require_axes {
                    return 0_i64;
                }
                continue;
            }
            if ((to_f64(&(values[crate::numeric::checked_scratch_index(p + 1_i64)])) - to_f64(&(values[crate::numeric::checked_scratch_index(p)]))) * to_f64(&(polarity))) < 24.0_f64 {
                return 0_i64;
            }
        } else {
            if valid[crate::numeric::checked_scratch_index(p)] == 0_i64 {
                return 0_i64;
            }
            for sample in 1_i64..4_i64 {
                if valid[crate::numeric::checked_scratch_index(p + sample)] == 0_i64 {
                    return 0_i64;
                }
                if ((to_f64(&(values[crate::numeric::checked_scratch_index(p)])) - to_f64(&(values[crate::numeric::checked_scratch_index(p + sample)]))) * to_f64(&(polarity))) < 24.0_f64 {
                    return 0_i64;
                }
            }
        }
    }
    if !{ let __barry_arg_2 = warp_offset; let __barry_arg_3 = rows; let __barry_arg_4 = columns; let __barry_arg_5 = require_axes; let __barry_arg_7 = deadline; numerics.association_samples(&*homography, &*warp, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut *points, __barry_arg_7) } {
        return 0_i64;
    }
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 1280_i64; let __barry_arg_8 = deadline; numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*points, __barry_arg_5, &mut *values, &mut *valid, __barry_arg_8) } {
        return -1_i64;
    }
    let status: i64 = { let __barry_arg_0 = &mut *numerics; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_7 = midpoint; let __barry_arg_8 = true; let __barry_arg_9 = require_axes; let __barry_arg_10 = left; let __barry_arg_11 = right; let __barry_arg_12 = top; let __barry_arg_13 = bottom; let __barry_arg_14 = frame_band_x; let __barry_arg_15 = frame_band_y; let __barry_arg_16 = deadline; barry_core__qr_association_status(__barry_arg_0, &*points, &*values, &*valid, &mut *meta, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14, __barry_arg_15, __barry_arg_16) };
    return if status == 0_i64 { 1_i64 } else { 0_i64 };
}

/// Packed known-source displacement models retained by the frontend.
#[derive(Debug)]
pub struct QRSourceModels {
    /// Retained packed displacement models; each 7-by-7 two-coordinate model occupies 98 f64 entries.
    pub warps: crate::buffers::F64Buffer,
    identities: [QrSourceIdentity; 128],
}

impl QRSourceModels {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new() -> Self {
        let mut __field_warps: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        '__ctor_14: {
            __field_warps = crate::buffers::filled_f64(0.0_f64, usize::try_from(12544_i64).expect("negative capacity"));
        }
        QRSourceModels {
            warps: __field_warps,
            identities: [QrSourceIdentity::default(); 128],
        }
    }
}

/// Single-owner image-space QR search, pose refinement and matrix-decoding state.
#[derive(Debug)]
pub struct QRFrontend {
    /// Private numerical observation backend; not shared across concurrent frontend calls.
    pub numerics: QRNumerics,
    /// Private matrix decoder whose output is replaced by each hypothesis.
    pub decoder: QrMatrixDecoder,
    /// Private local connected-border finder fitter.
    pub source_finder: QRSourceFinder,
    /// Region slots backed by records supplied during construction.
    pub regions: RegionSlots,
    /// Reusable interleaved coordinate scratch; image observations are x/y source pixels and unprojected observations are u/v modules.
    pub points: crate::buffers::F64Buffer,
    /// Reusable grayscale observation values paired with valid flags; invalid observations carry no image evidence.
    pub values: crate::buffers::F64Buffer,
    /// Reusable thresholds scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub thresholds: crate::buffers::F64Buffer,
    /// Reusable observation validity/status slots; interpret with the stage that populated them.
    pub valid: crate::buffers::I64Buffer,
    /// Reusable run ends scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub run_ends: crate::buffers::I64Buffer,
    /// Reusable line metadata scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub line_metadata: crate::buffers::F64Buffer,
    /// Reusable source descriptors scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub source_descriptors: crate::buffers::I64Buffer,
    /// Reusable source counts scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub source_counts: crate::buffers::I64Buffer,
    /// Reusable source levels scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub source_levels: crate::buffers::F64Buffer,
    /// Reusable source candidates scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub source_candidates: crate::buffers::F64Buffer,
    /// Reusable finders scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub finders: crate::buffers::F64Buffer,
    /// Module-to-source projective coefficients; denominator uses the final implicit unit coefficient.
    pub homography: crate::buffers::F64Buffer,
    /// Reusable best homography scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub best_homography: crate::buffers::F64Buffer,
    /// Reusable association homography scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub association_homography: crate::buffers::F64Buffer,
    /// Reusable floating-point normal-equation scratch for geometry fitting.
    pub normal: crate::buffers::F64Buffer,
    /// Reusable augmented-equation scratch; overwritten by elimination.
    pub equation: crate::buffers::F64Buffer,
    /// Reusable correspondences packed as module u/v and source-pixel x/y.
    pub controls: crate::buffers::F64Buffer,
    /// Four interleaved source-pixel corner pairs for the active geometry.
    pub corners: crate::buffers::F64Buffer,
    /// Reusable proposal scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub proposal: crate::buffers::F64Buffer,
    /// Reusable row-major module observations; -1 denotes unknown, 0 light and 1 dark.
    pub matrix: crate::buffers::I64Buffer,
    /// Reusable per-module grayscale means, not a second input image.
    pub gray: crate::buffers::F64Buffer,
    /// Reusable per-module observation counts supporting grayscale means.
    pub evidence: crate::buffers::I64Buffer,
    /// Current 7-by-7 two-coordinate displacement model (98 entries).
    pub warp: crate::buffers::F64Buffer,
    /// Retained displacement models associated with captured known sources.
    pub known_models: QRSourceModels,
    /// Reusable warp weight scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub warp_weight: crate::buffers::F64Buffer,
    /// Reusable neighbors scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub neighbors: crate::buffers::I64Buffer,
    /// Reusable neighbor keys scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub neighbor_keys: crate::buffers::F64Buffer,
    /// Reusable finder revisions scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub finder_revisions: crate::buffers::I64Buffer,
    /// Reusable finder source revisions scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub finder_source_revisions: crate::buffers::I64Buffer,
    /// Reusable finder source states scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub finder_source_states: crate::buffers::I64Buffer,
    /// Reusable association revisions scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub association_revisions: crate::buffers::I64Buffer,
    /// Reusable association counts scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub association_counts: crate::buffers::I64Buffer,
    /// Reusable failed hypotheses scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub failed_hypotheses: crate::buffers::I64Buffer,
    /// Reusable empty regions scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub empty_regions: crate::buffers::I64Buffer,
    /// Current empty region count scan/fit state; internal to the active candidate or resumable source pass.
    pub empty_region_count: i64,
    /// Current empty region scope state flag, reset or updated by the owning scan stage.
    pub empty_region_scope: bool,
    /// Reusable paired cross keys scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub paired_cross_keys: crate::buffers::I64Buffer,
    /// Reusable paired cross values scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub paired_cross_values: crate::buffers::F64Buffer,
    /// Current paired pitch a scan/fit state; internal to the active candidate or resumable source pass.
    pub paired_pitch_a: f64,
    /// Current paired pitch b scan/fit state; internal to the active candidate or resumable source pass.
    pub paired_pitch_b: f64,
    /// Active output-region count; backing capacity is retained between calls.
    pub count: i64,
    /// Number of active captured known sources.
    pub known_count: i64,
    // Direct grid decoding does not consume the known-source catalog. Generic
    // finder assembly does, even when the captured catalog was empty.
    /// Current known source dependency state flag, reset or updated by the owning scan stage.
    pub(crate) known_source_dependency: bool,
    /// Whether work completed without deadline interruption; this is not a decode-success flag.
    pub complete: bool,
    /// Stop reason: zero is normal completion and one denotes deadline exhaustion.
    pub stop_code: i64,
    /// Reusable decoded text; callers needing a snapshot must copy before frontend reuse.
    pub text: String,
    /// Current geometric fitting error used for candidate comparison, not a calibrated probability.
    pub fit_error: f64,
    /// Number of active finder records in the bounded finder scratch.
    pub finder_count: i64,
    /// Number of active (u,v,x,y) control tuples, at most 64.
    pub control_count: i64,
    /// Current square matrix side in modules, not pixels.
    pub size: i64,
    /// Observed hypotheses for the active geometry; independent of the request.
    geometry_subtypes: QrSubtypeSet,
    source_hint: QrSubtypeSet,
    subtypes: QrSubtypeSet,
    /// Size and physical subtype of the accepted payload, or zero when none.
    pub(crate) qr_size: i64,
    pub(crate) qr_subtype: i64,
    /// Single-anchor attempts cached by finder revision within this frame.
    micro_revisions: [i64; 256],
    /// Current grayscale decision threshold.
    pub threshold: f64,
    /// Current observed light/dark separation in grayscale levels.
    pub contrast: f64,
    /// Current light/dark interpretation used by observation kernels.
    pub polarity: i64,
    /// Current pattern center scan/fit state; internal to the active candidate or resumable source pass.
    pub pattern_center: f64,
    /// Current pattern pitch scan/fit state; internal to the active candidate or resumable source pass.
    pub pattern_pitch: f64,
    /// Current pattern error scan/fit state; internal to the active candidate or resumable source pass.
    pub pattern_error: f64,
    /// Current pattern contrast scan/fit state; internal to the active candidate or resumable source pass.
    pub pattern_contrast: f64,
    /// Last projected horizontal source-pixel coordinate; invalid projection uses the large negative sentinel.
    pub mapped_x: f64,
    /// Last projected vertical source-pixel coordinate; invalid projection uses the large negative sentinel.
    pub mapped_y: f64,
    /// Current source error scan/fit state; internal to the active candidate or resumable source pass.
    pub source_error: f64,
    /// Current structure error scan/fit state; internal to the active candidate or resumable source pass.
    pub structure_error: f64,
    /// Current structure count scan/fit state; internal to the active candidate or resumable source pass.
    pub structure_count: i64,
    /// Current projective g scan/fit state; internal to the active candidate or resumable source pass.
    pub projective_g: f64,
    /// Current projective h scan/fit state; internal to the active candidate or resumable source pass.
    pub projective_h: f64,
    /// Current truncated state flag, reset or updated by the owning scan stage.
    pub truncated: bool,
    /// Reusable used scratch; only the prefix selected by the current stage is meaningful, and reuse overwrites it.
    pub used: crate::buffers::I64Buffer,
    /// Current scan decode state flag, reset or updated by the owning scan stage.
    pub scan_decode: bool,
    /// Current scan limit scan/fit state; internal to the active candidate or resumable source pass.
    pub scan_limit: i64,
    /// Current decoded state flag, reset or updated by the owning scan stage.
    pub decoded: bool,
    /// Current processed finders scan/fit state; internal to the active candidate or resumable source pass.
    pub processed_finders: i64,
    /// Absolute perf-counter cutoff for admitting additional source work, separate from the final deadline.
    pub admit_until: f64,
    /// Current cut axis scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_axis: i64,
    /// Current cut outer scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_outer: i64,
    /// Current cut left scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_left: i64,
    /// Current cut top scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_top: i64,
    /// Current cut right scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_right: i64,
    /// Current cut bottom scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_bottom: i64,
    /// Current cut spacing scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_spacing: i64,
    /// Current cut previous a scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_previous_a: i64,
    /// Current cut previous b scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_previous_b: i64,
    /// Current cut previous c scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_previous_c: i64,
    /// Current cut lines scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_lines: i64,
    /// Current cut index scan/fit state; internal to the active candidate or resumable source pass.
    pub cut_index: i64,
    /// Current source done state flag, reset or updated by the owning scan stage.
    pub source_done: bool,
    /// Current source pass scan/fit state; internal to the active candidate or resumable source pass.
    pub source_pass: i64,
    /// Current borrowed image width in pixels.
    pub source_width: i64,
    /// Current borrowed image height in pixels.
    pub source_height: i64,
    /// Current borrowed image row stride in bytes.
    pub source_stride: i64,
    /// Closed lifecycle flag; operations requiring an open backend panic once set.
    pub closed: bool,
}

impl QRFrontend {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new(records: &mut RecordPool) -> Self {
        Self {
            numerics: QRNumerics::new(),
            decoder: QrMatrixDecoder::new(),
            source_finder: QRSourceFinder::new(),
            regions: barry_core__cnn_region_slots(records, 128_i64),
            points: crate::buffers::filled_f64(0.0_f64, usize::try_from(5632_i64).expect("negative capacity")),
            values: crate::buffers::filled_f64(0.0_f64, usize::try_from(2304_i64).expect("negative capacity")),
            thresholds: crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity")),
            valid: crate::buffers::filled_i64(0_i64, usize::try_from(2304_i64).expect("negative capacity")),
            run_ends: crate::buffers::filled_i64(0_i64, usize::try_from(2048_i64).expect("negative capacity")),
            line_metadata: crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity")),
            source_descriptors: crate::buffers::filled_i64(0_i64, usize::try_from(24_i64).expect("negative capacity")),
            source_counts: crate::buffers::filled_i64(0_i64, usize::try_from(8_i64).expect("negative capacity")),
            source_levels: crate::buffers::filled_f64(0.0_f64, usize::try_from(16_i64).expect("negative capacity")),
            source_candidates: crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity")),
            finders: crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity")),
            homography: crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity")),
            best_homography: crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity")),
            association_homography: crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity")),
            normal: crate::buffers::filled_f64(0.0_f64, usize::try_from(72_i64).expect("negative capacity")),
            equation: crate::buffers::filled_f64(0.0_f64, usize::try_from(9_i64).expect("negative capacity")),
            controls: crate::buffers::filled_f64(0.0_f64, usize::try_from(256_i64).expect("negative capacity")),
            corners: crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity")),
            proposal: crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity")),
            matrix: crate::buffers::filled_i64(0_i64, usize::try_from(31329_i64).expect("negative capacity")),
            gray: crate::buffers::filled_f64(0.0_f64, usize::try_from(31329_i64).expect("negative capacity")),
            evidence: crate::buffers::filled_i64(0_i64, usize::try_from(31329_i64).expect("negative capacity")),
            warp: crate::buffers::filled_f64(0.0_f64, usize::try_from(98_i64).expect("negative capacity")),
            known_models: QRSourceModels::new(),
            warp_weight: crate::buffers::filled_f64(0.0_f64, usize::try_from(49_i64).expect("negative capacity")),
            neighbors: crate::buffers::filled_i64(0_i64, usize::try_from(32_i64).expect("negative capacity")),
            neighbor_keys: crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity")),
            finder_revisions: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            finder_source_revisions: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            finder_source_states: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            association_revisions: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            association_counts: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            failed_hypotheses: crate::buffers::filled_i64(0_i64, usize::try_from(12288_i64).expect("negative capacity")),
            empty_regions: crate::buffers::filled_i64(0_i64, usize::try_from(896_i64).expect("negative capacity")),
            empty_region_count: 0_i64,
            empty_region_scope: false,
            paired_cross_keys: crate::buffers::filled_i64(0_i64, usize::try_from(18432_i64).expect("negative capacity")),
            paired_cross_values: crate::buffers::filled_f64(0.0_f64, usize::try_from(30720_i64).expect("negative capacity")),
            paired_pitch_a: 0.0_f64,
            paired_pitch_b: 0.0_f64,
            count: 0_i64,
            known_count: 0_i64,
            known_source_dependency: false,
            complete: true,
            stop_code: 0_i64,
            text: "".to_string(),
            fit_error: 0.0_f64,
            finder_count: 0_i64,
            control_count: 0_i64,
            size: 0_i64,
            geometry_subtypes: QrSubtypeSet::EMPTY,
            source_hint: QrSubtypeSet::EMPTY,
            subtypes: QrSubtypeSet::ALL,
            qr_size: 0,
            qr_subtype: 0,
            micro_revisions: [0; 256],
            threshold: 127.5_f64,
            contrast: 255.0_f64,
            polarity: 0_i64,
            pattern_center: 0.0_f64,
            pattern_pitch: 0.0_f64,
            pattern_error: 0.0_f64,
            pattern_contrast: 0.0_f64,
            mapped_x: 0.0_f64,
            mapped_y: 0.0_f64,
            source_error: 0.0_f64,
            structure_error: 1.0_f64,
            structure_count: 0_i64,
            projective_g: 0.0_f64,
            projective_h: 0.0_f64,
            truncated: false,
            used: crate::buffers::filled_i64(0_i64, usize::try_from(256_i64).expect("negative capacity")),
            scan_decode: false,
            scan_limit: 128_i64,
            decoded: false,
            processed_finders: 0_i64,
            admit_until: f64::INFINITY,
            cut_axis: 2_i64,
            cut_outer: 0_i64,
            cut_left: 0_i64,
            cut_top: 0_i64,
            cut_right: 0_i64,
            cut_bottom: 0_i64,
            cut_spacing: 0_i64,
            cut_previous_a: 0_i64,
            cut_previous_b: 0_i64,
            cut_previous_c: 0_i64,
            cut_lines: 0_i64,
            cut_index: 0_i64,
            source_done: true,
            source_pass: 0_i64,
            source_width: 0_i64,
            source_height: 0_i64,
            source_stride: 0_i64,
            closed: false,
        }
    }

    pub(crate) fn set_subtypes(&mut self, subtypes: QrSubtypeSet) {
        if subtypes != self.subtypes {
            self.empty_region_count = 0;
        }
        self.subtypes = subtypes;
        self.decoder.set_subtypes(subtypes);
    }

    /// Copy the current displacement model in canonical corner order into caller-provided destination scratch; closed owners panic.
    pub fn copy_canonical_warp(&self, destination: &mut [f64]) {
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        {  self.numerics.canonical_warp(&self.warp, &self.homography, &self.corners, &mut *destination) };
    }

    /// Capture known source bodies and their measured identities/displacements for attribution.
    pub(crate) fn prepare_known_sources(&mut self, records: &RecordPool, corners: &[f64], identities: &[QrSourceIdentity], warps: &[f64], count: i64) {
        self.clear_known_sources();
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        let models = &mut self.known_models;
        if count < 0 || count > 128 || corners.len() < count as usize * 8 || identities.len() < count as usize || warps.len() < count as usize * 98 {
            panic!("{}", "invalid known QR source catalog".to_string());
        }
    {
    let __barry_models = &mut *models;
    assert!(__barry_models.warps.len() >= 12544 && self.regions.len() as usize >= count as usize, "invalid QR catalog layout");
        for j in 0..count {
            let region = self.regions.get(records, j);
            let region = region.borrow();
            assert!(region.corners.len() == 8, "invalid QR catalog corners");
        }
    }

        let _i: i64;
        let _j: i64;
        for i in 0_i64..count {
            assert!(valid_identity(identities[i as usize]).is_some(), "invalid known QR source identity");
            for j in 0_i64..8_i64 {
                if !f64_isfinite(to_f64(&(corners[crate::numeric::checked_scratch_index((i * 8_i64) + j)]))) {
                    panic!("{}", "nonfinite known QR source geometry".to_string());
                }
            }
            for j in 0_i64..98_i64 {
                if !f64_isfinite(to_f64(&(warps[crate::numeric::checked_scratch_index((i * 98_i64) + j)]))) {
                    panic!("{}", "nonfinite known QR source warp".to_string());
                }
            }
        }
        for i in 0..count {
            let index = i as usize;
            let identity = identities[index];
            let subtype = valid_identity(identity).expect("validated known QR source identity");
            let mut region = self.regions.get(records, i).borrow_mut();
            region.corners.copy_from_slice(&corners[index * 8..][..8]);
            region.matrix_size = identity.size;
            region.qr_subtypes = QrSubtypeSet::EMPTY.with(subtype);
            models.identities[index] = identity;
            models.warps[index * 98..][..98].copy_from_slice(&warps[index * 98..][..98]);
        }
        { let __barry_value = count; self.known_count = __barry_value; };
    }

    /// Discard known-source catalog membership and invalidate its dependent count without freeing reusable storage.
    pub fn clear_known_sources(&mut self) {
        if self.known_count > 0_i64 {
            { let __barry_value = 0_i64; self.count = __barry_value; };
        }
        { let __barry_value = 0_i64; self.known_count = __barry_value; };
    }

    /// Start frame-local state on an open owner while keeping reusable allocations.
    pub fn begin_frame(&mut self) {
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        { let __barry_value = 0_i64; self.empty_region_count = __barry_value; };
        { let __barry_value = true; self.empty_region_scope = __barry_value; };
    }

    /// Reset candidate/search/output state on an open frontend; backing scratch is retained for reuse.
    pub fn _reset(&mut self) {
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        { let __barry_value = 0_i64; self.count = __barry_value; };
        self.known_source_dependency = false;
        { let __barry_value = true; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = "".to_string(); self.text = __barry_value; };
        { let __barry_value = 0.0_f64; self.fit_error = __barry_value; };
        { let __barry_value = 0_i64; self.finder_count = __barry_value; };
        { let __barry_value = 0_i64; self.control_count = __barry_value; };
        { let __barry_value = 0_i64; self.size = __barry_value; };
        self.geometry_subtypes = QrSubtypeSet::EMPTY;
        self.source_hint = QrSubtypeSet::EMPTY;
        self.qr_size = 0;
        self.qr_subtype = 0;
        self.micro_revisions.fill(0);
        { let __barry_value = false; self.truncated = __barry_value; };
        self.decoder._reset_output();
        { let __barry_value = true; self.decoder.complete = __barry_value; };
        { let __barry_value = 0_i64; self.decoder.stop_code = __barry_value; };
        { let __barry_value = 0_i64; self.decoder.error_code = __barry_value; };
        { let __barry_value = false; self.scan_decode = __barry_value; };
        { let __barry_value = 128_i64; self.scan_limit = __barry_value; };
        { let __barry_value = false; self.decoded = __barry_value; };
        { let __barry_value = 0_i64; self.processed_finders = __barry_value; };
        { let __barry_value = f64::INFINITY; self.admit_until = __barry_value; };
        { let __barry_value = 2_i64; self.cut_axis = __barry_value; };
        { let __barry_value = 0_i64; self.cut_outer = __barry_value; };
        { let __barry_value = 0_i64; self.cut_left = __barry_value; };
        { let __barry_value = 0_i64; self.cut_top = __barry_value; };
        { let __barry_value = 0_i64; self.cut_right = __barry_value; };
        { let __barry_value = 0_i64; self.cut_bottom = __barry_value; };
        { let __barry_value = 0_i64; self.cut_spacing = __barry_value; };
        { let __barry_value = 0_i64; self.cut_previous_a = __barry_value; };
        { let __barry_value = 0_i64; self.cut_previous_b = __barry_value; };
        { let __barry_value = 0_i64; self.cut_previous_c = __barry_value; };
        { let __barry_value = 0_i64; self.cut_lines = __barry_value; };
        { let __barry_value = 0_i64; self.cut_index = __barry_value; };
        { let __barry_value = true; self.source_done = __barry_value; };
        { let __barry_value = 0_i64; self.source_pass = __barry_value; };
        { let __barry_value = 0_i64; self.source_width = __barry_value; };
        { let __barry_value = 0_i64; self.source_height = __barry_value; };
        { let __barry_value = 0_i64; self.source_stride = __barry_value; };
        let _i: i64;
        for i in 0_i64..256_i64 {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.used[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.finder_revisions[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.finder_source_revisions[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.finder_source_states[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.association_revisions[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.association_counts[__barry_index] = __barry_value; };
        }
        for i in 0_i64..2048_i64 {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i * 6_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i * 9_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        }
        { let __barry_value = 0.0_f64; self.paired_pitch_a = __barry_value; };
        { let __barry_value = 0.0_f64; self.paired_pitch_b = __barry_value; };
        for i in 0_i64..8_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
        }
        for i in 0_i64..98_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.warp[__barry_index] = __barry_value; };
        }
        for i in 0_i64..49_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.warp_weight[__barry_index] = __barry_value; };
        }
    }

    /// Check the original absolute perf-counter deadline and record incomplete/deadline status, rather than granting a fresh budget.
    pub fn _expired(&mut self, deadline: f64) -> bool {
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return true;
        }
        return false;
    }

    /// Check both absolute deadline and source-admission cutoff; admission exhaustion must not grant another decoding budget.
    pub fn _source_admitted(&mut self, deadline: f64) -> bool {
        let now: f64 = perf_counter();
        if now >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        if now >= self.admit_until {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 3_i64; self.stop_code = __barry_value; };
            return false;
        }
        return true;
    }

    /// Sample the current point scratch from the image into shared values/valid arrays.
    pub(crate) fn _sample(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, count: i64, deadline: f64) -> bool {
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = count; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        return true;
    }

    /// Sample a directed source-image line into shared observation buffers.
    pub(crate) fn _line(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, x: f64, y: f64, dx: f64, dy: f64, count: i64, deadline: f64) -> bool {
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = x; let __barry_arg_5 = y; let __barry_arg_6 = dx; let __barry_arg_7 = dy; let __barry_arg_8 = count; let __barry_arg_11 = deadline; self.numerics.sample_line(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.values, &mut self.valid, __barry_arg_11) } {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        return true;
    }

    /// Cross-check a finder proposal on a source-image line with pixel pitch, threshold and polarity.
    pub(crate) fn _cross(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, x: f64, y: f64, dx: f64, dy: f64, pitch: f64, threshold: f64, polarity: i64, deadline: f64) -> bool {
        let step: f64 = maximum(0.35_f64, (pitch as f64) / (6.0_f64 as f64));
        if !self._line(pixels.clone(), width, height, stride, x - ((48.0_f64 * step) * dx), y - ((48.0_f64 * step) * dy), step * dx, step * dy, 97_i64, deadline) {
            return false;
        }
        let measured: i64 = { let __barry_arg_2 = threshold; let __barry_arg_3 = polarity; let __barry_arg_4 = 0.38_f64; let __barry_arg_5 = 24.0_f64; let __barry_arg_7 = deadline; self.numerics.measure_pattern(&self.values, &self.valid, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.line_metadata, __barry_arg_7) };
        if measured < 0_i64 {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        if measured == 0_i64 {
            return false;
        }
        { let __barry_value = to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(0_i64)])))) * step; self.pattern_center = __barry_value; };
        { let __barry_value = ((to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(1_i64)])))) * step) as f64) / (7.0_f64 as f64); self.pattern_pitch = __barry_value; };
        { let __barry_value = to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(2_i64)])))); self.pattern_error = __barry_value; };
        { let __barry_value = to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(3_i64)])))); self.pattern_contrast = __barry_value; };
        return true;
    }

    /// Cross-check two finder proposals, caching paired geometry measurements for reuse.
    pub(crate) fn _paired_cross(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, a: i64, b: i64, x_a: f64, y_a: f64, x_b: f64, y_b: f64, dx: f64, dy: f64, pitch_a: f64, pitch_b: f64, threshold: f64, polarity: i64, deadline: f64) {
        { let __barry_value = pitch_a; self.paired_pitch_a = __barry_value; };
        { let __barry_value = pitch_b; self.paired_pitch_b = __barry_value; };
        let revision_a: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(a)]))));
        let revision_b: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(b)]))));
        let mut pair_hash: i64 = { let __barry_left: i64 = (a * 131_i64) + b; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        pair_hash = { let __barry_left: i64 = (pair_hash * 131_i64) + ({ let __barry_left: i64 = revision_a; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        pair_hash = { let __barry_left: i64 = (pair_hash * 131_i64) + ({ let __barry_left: i64 = revision_b; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        pair_hash = { let __barry_left: i64 = (pair_hash * 3_i64) + polarity; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let mut vacant: i64 = -1_i64;
        let mut key: i64;
        let mut value: i64;
        for probe in 0_i64..16_i64 {
            let entry: i64 = { let __barry_left: i64 = pair_hash + probe; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            key = entry * 9_i64;
            value = entry * 15_i64;
            if to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key)])) == 0_i64 {
                vacant = entry;
                break;
            }
            if (self.stop_code == 0_i64) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key)])) == (a + 1_i64)) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 1_i64)])) == b) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 2_i64)])) == revision_a) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 3_i64)])) == revision_b) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 4_i64)])) == width) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 5_i64)])) == height) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 6_i64)])) == stride) && (to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 7_i64)])) == polarity) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value)])) == x_a) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 1_i64)])) == y_a) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 2_i64)])) == x_b) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 3_i64)])) == y_b) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 4_i64)])) == dx) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 5_i64)])) == dy) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 6_i64)])) == pitch_a) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 7_i64)])) == pitch_b) && (to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 8_i64)])) == threshold) {
                if self._expired(deadline) {
                    return;
                }
                { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 9_i64)])))); self.paired_pitch_a = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 10_i64)])))); self.paired_pitch_b = __barry_value; };
                if to_i64(&(self.paired_cross_keys[crate::numeric::checked_scratch_index(key + 8_i64)])) != 0_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 11_i64)])))); self.pattern_center = __barry_value; };
                    { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 12_i64)])))); self.pattern_pitch = __barry_value; };
                    { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 13_i64)])))); self.pattern_error = __barry_value; };
                    { let __barry_value = to_f64(&(to_f64(&(self.paired_cross_values[crate::numeric::checked_scratch_index(value + 14_i64)])))); self.pattern_contrast = __barry_value; };
                }
                return;
            }
        }
        let mut pattern_updated: i64 = 0_i64;
        if self._cross(pixels.clone(), width, height, stride, x_a, y_a, dx, dy, pitch_a, threshold, polarity, deadline) {
            { let __barry_value = self.pattern_pitch; self.paired_pitch_a = __barry_value; };
            pattern_updated = 1_i64;
        }
        if self._cross(pixels.clone(), width, height, stride, x_b, y_b, dx, dy, pitch_b, threshold, polarity, deadline) {
            { let __barry_value = self.pattern_pitch; self.paired_pitch_b = __barry_value; };
            pattern_updated = 1_i64;
        }
        if (vacant < 0_i64) || (self.stop_code != 0_i64) || (perf_counter() >= deadline) {
            return;
        }
        key = vacant * 9_i64;
        value = vacant * 15_i64;
        { let __barry_value = b; let __barry_index = crate::numeric::checked_scratch_index(key + 1_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = revision_a; let __barry_index = crate::numeric::checked_scratch_index(key + 2_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = revision_b; let __barry_index = crate::numeric::checked_scratch_index(key + 3_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(key + 4_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = height; let __barry_index = crate::numeric::checked_scratch_index(key + 5_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = stride; let __barry_index = crate::numeric::checked_scratch_index(key + 6_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = polarity; let __barry_index = crate::numeric::checked_scratch_index(key + 7_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = pattern_updated; let __barry_index = crate::numeric::checked_scratch_index(key + 8_i64); self.paired_cross_keys[__barry_index] = __barry_value; };
        { let __barry_value = x_a; let __barry_index = crate::numeric::checked_scratch_index(value); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = y_a; let __barry_index = crate::numeric::checked_scratch_index(value + 1_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = x_b; let __barry_index = crate::numeric::checked_scratch_index(value + 2_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = y_b; let __barry_index = crate::numeric::checked_scratch_index(value + 3_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = dx; let __barry_index = crate::numeric::checked_scratch_index(value + 4_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = dy; let __barry_index = crate::numeric::checked_scratch_index(value + 5_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = pitch_a; let __barry_index = crate::numeric::checked_scratch_index(value + 6_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = pitch_b; let __barry_index = crate::numeric::checked_scratch_index(value + 7_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = threshold; let __barry_index = crate::numeric::checked_scratch_index(value + 8_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.paired_pitch_a; let __barry_index = crate::numeric::checked_scratch_index(value + 9_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.paired_pitch_b; let __barry_index = crate::numeric::checked_scratch_index(value + 10_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.pattern_center; let __barry_index = crate::numeric::checked_scratch_index(value + 11_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.pattern_pitch; let __barry_index = crate::numeric::checked_scratch_index(value + 12_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.pattern_error; let __barry_index = crate::numeric::checked_scratch_index(value + 13_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = self.pattern_contrast; let __barry_index = crate::numeric::checked_scratch_index(value + 14_i64); self.paired_cross_values[__barry_index] = __barry_value; };
        { let __barry_value = a + 1_i64; let __barry_index = crate::numeric::checked_scratch_index(key); self.paired_cross_keys[__barry_index] = __barry_value; };
    }

    /// Refine a scan-line finder proposal and update bounded finder/revision state when supported by image evidence.
    pub(crate) fn _finder(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, mut x: f64, mut y: f64, mut pitch: f64, threshold: f64, polarity: i64, mut contrast: f64, deadline: f64) {
        if !self._source_admitted(deadline) {
            return;
        }
        if !self._cross(pixels.clone(), width, height, stride, x, y, 0.0_f64, 1.0_f64, pitch, threshold, polarity, deadline) {
            return;
        }
        y += self.pattern_center;
        let py: f64 = self.pattern_pitch;
        let mut error: f64 = self.pattern_error;
        contrast = minimum(contrast, self.pattern_contrast);
        if !self._cross(pixels.clone(), width, height, stride, x, y, 1.0_f64, 0.0_f64, py, threshold, polarity, deadline) {
            return;
        }
        x += self.pattern_center;
        let px: f64 = self.pattern_pitch;
        error = maximum(error, self.pattern_error);
        contrast = minimum(contrast, self.pattern_contrast);
        if maximum(px, py) > (3.5_f64 * minimum(px, py)) {
            return;
        }
        pitch = sqrt(px * py);
        let mut matched: i64 = -1_i64;
        let mut base: i64 = 0_i64;
        for i in 0_i64..self.finder_count {
            base = i * 8_i64;
            let dx: f64 = x - to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base)]))));
            let dy: f64 = y - to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 1_i64)]))));
            if (((dx * dx) + (dy * dy)) < ((4.0_f64 * pitch) * pitch)) && (to_i64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 5_i64)])))) == polarity) {
                matched = i;
                break;
            }
        }
        if (matched >= 0_i64) && (to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 3_i64)])))) >= 16.0_f64) && (to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 7_i64)])))) <= error) {
            return;
        }
        if !self._cross(pixels.clone(), width, height, stride, x, y, 0.7071067811865476_f64, 0.7071067811865476_f64, pitch, threshold, polarity, deadline) {
            if !self._cross(pixels.clone(), width, height, stride, x, y, 0.7071067811865476_f64, -0.7071067811865476_f64, pitch, threshold, polarity, deadline) {
                return;
            }
        }
        contrast = minimum(contrast, self.pattern_contrast);
        if matched >= 0_i64 {
            let weight: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 3_i64)]))));
            let observed_error: f64 = to_f64(&(maximum(error, self.pattern_error)));
            let previous_error: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 7_i64)]))));
            { let __barry_value = to_f64(&(minimum(previous_error, observed_error))); let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.finders[__barry_index] = __barry_value; };
            if (weight == 1.0_f64) || ((previous_error >= 0.3_f64) && (observed_error < 0.3_f64)) {
                { let __barry_value = 0_i64; self.processed_finders = __barry_value; };
            }
            if weight < 16.0_f64 {
                { let __barry_value = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base)])))) * weight) + x) as f64) / ((weight + 1.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index(base); self.finders[__barry_index] = __barry_value; };
                { let __barry_value = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 1_i64)])))) * weight) + y) as f64) / ((weight + 1.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.finders[__barry_index] = __barry_value; };
                { let __barry_value = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 2_i64)])))) * weight) + pitch) as f64) / ((weight + 1.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.finders[__barry_index] = __barry_value; };
                { let __barry_value = weight + 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.finders[__barry_index] = __barry_value; };
                { let __barry_value = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(matched)])))) + 1_i64; let __barry_index = crate::numeric::checked_scratch_index(matched); self.finder_revisions[__barry_index] = __barry_value; };
            }
            return;
        }
        if self.finder_count >= 256_i64 {
            { let __barry_value = true; self.truncated = __barry_value; };
            return;
        }
        base = self.finder_count * 8_i64;
        { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(base); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = pitch; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = threshold; let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(polarity)); let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = contrast; let __barry_index = crate::numeric::checked_scratch_index(base + 6_i64); self.finders[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(maximum(error, self.pattern_error))); let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.finders[__barry_index] = __barry_value; };
        self.finder_count += 1_i64;
    }

    /// Pack at most eight scan-line descriptors, omitting offsets covered by previous positive spacings.
    pub fn _plan_source_lines(&mut self, mut first: i64, mut outer: i64, inner_start: i64, inner_end: i64, outer_start: i64, outer_end: i64, spacing: i64, previous_a: i64, previous_b: i64, previous_c: i64) -> i64 {
        let mut lines: i64 = 0_i64;
        let mut max_count: i64 = 0_i64;
        while (outer < outer_end) && (lines < 8_i64) {
            let offset: i64 = outer - outer_start;
            if barry_core__source_row_skipped(offset, previous_a, previous_b, previous_c) {
                outer += spacing;
                first = inner_start;
                continue;
            }
            let count: i64 = minimum(2048_i64, inner_end - first);
            let next_max: i64 = maximum(max_count, count);
            let rounded: i64 = ({ let __barry_left: i64 = next_max + 63_i64; let __barry_right: i64 = 64_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * 64_i64;
            if ((lines + 1_i64) * rounded) > 8192_i64 {
                break;
            }
            { let __barry_value = first; let __barry_index = crate::numeric::checked_scratch_index(3_i64 * lines); self.source_descriptors[__barry_index] = __barry_value; };
            { let __barry_value = outer; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * lines) + 1_i64); self.source_descriptors[__barry_index] = __barry_value; };
            { let __barry_value = count; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * lines) + 2_i64); self.source_descriptors[__barry_index] = __barry_value; };
            lines += 1_i64;
            max_count = next_max;
            if (first + count) >= inner_end {
                first = inner_start;
                outer += spacing;
            } else {
                first += maximum(1_i64, count - 256_i64);
            }
        }
        return lines;
    }

    /// Initialize resumable scan bounds and spacings in source pixels; right/bottom delimit the scan extent.
    pub fn _start_scan(&mut self, left: i64, top: i64, right: i64, bottom: i64, spacing: i64, previous_a: i64, previous_b: i64, previous_c: i64) {
        { let __barry_value = 0_i64; self.cut_axis = __barry_value; };
        { let __barry_value = top; self.cut_outer = __barry_value; };
        { let __barry_value = left; self.cut_left = __barry_value; };
        { let __barry_value = top; self.cut_top = __barry_value; };
        { let __barry_value = right; self.cut_right = __barry_value; };
        { let __barry_value = bottom; self.cut_bottom = __barry_value; };
        { let __barry_value = spacing; self.cut_spacing = __barry_value; };
        { let __barry_value = previous_a; self.cut_previous_a = __barry_value; };
        { let __barry_value = previous_b; self.cut_previous_b = __barry_value; };
        { let __barry_value = previous_c; self.cut_previous_c = __barry_value; };
        { let __barry_value = 0_i64; self.cut_lines = __barry_value; };
        { let __barry_value = 0_i64; self.cut_index = __barry_value; };
    }

    /// Advance the stored scan state using reusable line batches and the original deadline.
    pub(crate) fn _scan_step(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> i64 {
        while self.cut_axis < 2_i64 {
            let axis: i64 = self.cut_axis;
            let mut outer_start: i64 = self.cut_top;
            let mut outer_end: i64 = self.cut_bottom;
            let mut inner_start: i64 = self.cut_left;
            let mut inner_end: i64 = self.cut_right;
            if axis != 0_i64 {
                outer_start = self.cut_left;
                outer_end = self.cut_right;
                inner_start = self.cut_top;
                inner_end = self.cut_bottom;
            }
            if self.cut_outer >= outer_end {
                self.cut_axis += 1_i64;
                { let __barry_value = self.cut_left; self.cut_outer = __barry_value; };
                { let __barry_value = 0_i64; self.cut_lines = __barry_value; };
                { let __barry_value = 0_i64; self.cut_index = __barry_value; };
                continue;
            }
            if self._expired(deadline) {
                return 2_i64;
            }
            let outer: i64 = self.cut_outer;
            let offset: i64 = outer - outer_start;
            if barry_core__source_row_skipped(offset, self.cut_previous_a, self.cut_previous_b, self.cut_previous_c) {
                self.cut_outer += self.cut_spacing;
                continue;
            }
            if !self._source_admitted(deadline) {
                return 2_i64;
            }
            let mut first: i64 = inner_start;
            while first < inner_end {
                if self._expired(deadline) {
                    return 2_i64;
                }
                let n: i64 = minimum(2048_i64, inner_end - first);
                if self.cut_index >= self.cut_lines {
                    { let __barry_value = self._plan_source_lines(first, outer, inner_start, inner_end, outer_start, outer_end, self.cut_spacing, self.cut_previous_a, self.cut_previous_b, self.cut_previous_c); self.cut_lines = __barry_value; };
                    { let __barry_value = 0_i64; self.cut_index = __barry_value; };
                    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = axis; let __barry_arg_5 = self.cut_lines; let __barry_arg_17 = 0.3_f64; let __barry_arg_18 = 24.0_f64; let __barry_arg_19 = deadline; self.numerics.source_lines_candidates(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &self.source_descriptors, &mut self.values, &mut self.valid, &mut self.thresholds, &mut self.run_ends, &mut self.line_metadata, &mut self.source_counts, &mut self.source_levels, &mut self.source_candidates, &self.gray, &self.evidence, __barry_arg_17, __barry_arg_18, __barry_arg_19) } {
                        { let __barry_value = false; self.complete = __barry_value; };
                        { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                        return 2_i64;
                    }
                }
                let mut found: i64 = to_i64(&(to_i64(&(self.source_counts[crate::numeric::checked_scratch_index(self.cut_index)]))));
                let candidate_offset: i64 = 256_i64 * self.cut_index;
                let low: f64 = to_f64(&(to_f64(&(self.source_levels[crate::numeric::checked_scratch_index(2_i64 * self.cut_index)]))));
                let high: f64 = to_f64(&(to_f64(&(self.source_levels[crate::numeric::checked_scratch_index((2_i64 * self.cut_index) + 1_i64)]))));
                self.cut_index += 1_i64;
                if found > 0_i64 {
                    if found > 64_i64 {
                        { let __barry_value = true; self.truncated = __barry_value; };
                        found = 64_i64;
                    }
                    for c in 0_i64..found {
                        let candidate: i64 = candidate_offset + (4_i64 * c);
                        let centre: f64 = to_f64(&(first)) + to_f64(&(to_f64(&(self.source_candidates[crate::numeric::checked_scratch_index(candidate)]))));
                        let pitch: f64 = to_f64(&(to_f64(&(self.source_candidates[crate::numeric::checked_scratch_index(candidate + 1_i64)]))));
                        let polarity: i64 = to_i64(&(to_f64(&(self.source_candidates[crate::numeric::checked_scratch_index(candidate + 2_i64)]))));
                        let threshold: f64 = to_f64(&(to_f64(&(self.source_candidates[crate::numeric::checked_scratch_index(candidate + 3_i64)]))));
                        if axis == 0_i64 {
                            self._finder(pixels.clone(), width, height, stride, centre, to_f64(&(outer)) + 0.5_f64, pitch, threshold, polarity, high - low, deadline);
                        } else {
                            self._finder(pixels.clone(), width, height, stride, to_f64(&(outer)) + 0.5_f64, centre, pitch, threshold, polarity, high - low, deadline);
                        }
                        if self.stop_code != 0_i64 {
                            return 2_i64;
                        }
                    }
                }
                if (first + n) >= inner_end {
                    break;
                }
                first += maximum(1_i64, n - 256_i64);
            }
            let minimum_finders = if self.requested_geometry().contains(QrSubtype::MicroQr) { 1 } else { 3 };
            if self.finder_count >= minimum_finders && self.finder_count > self.processed_finders {
                { let __barry_value = self.finder_count; self.processed_finders = __barry_value; };
                if self._bodies(records, pixels.clone(), width, height, stride, deadline, self.scan_limit, self.scan_decode, true) {
                    { let __barry_value = true; self.decoded = __barry_value; };
                    return 2_i64;
                }
                if self.stop_code != 0_i64 {
                    return 2_i64;
                }
            }
            self.cut_outer += self.cut_spacing;
            return 0_i64;
        }
        return 1_i64;
    }

    /// Scan a bounded source-image area using the requested spacing and previous-pass exclusions.
    pub(crate) fn _scan(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, left: i64, top: i64, right: i64, bottom: i64, spacing: i64, previous_a: i64, previous_b: i64, previous_c: i64, deadline: f64) -> bool {
        self._start_scan(left, top, right, bottom, spacing, previous_a, previous_b, previous_c);
        loop {
            let status: i64 = self._scan_step(records, pixels.clone(), width, height, stride, deadline);
            if status != 0_i64 {
                return status == 1_i64;
            }
        }
        panic!("unreachable after loop");
    }

    /// Map module coordinate (u,v) to mapped_x/y; a near-zero projective denominator writes the large negative invalid-coordinate sentinel.
    pub fn _map(&mut self, u: f64, v: f64) {
        let denominator: f64 = ((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(6_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(7_i64)])))) * v)) + 1.0_f64;
        if (denominator).abs() < 1e-10_f64 {
            { let __barry_value = -1000000000000.0_f64; self.mapped_x = __barry_value; };
            { let __barry_value = -1000000000000.0_f64; self.mapped_y = __barry_value; };
        } else {
            { let __barry_value = ((((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(0_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(1_i64)])))) * v)) + to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(2_i64)]))))) as f64) / (denominator as f64); self.mapped_x = __barry_value; };
            { let __barry_value = ((((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(3_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(4_i64)])))) * v)) + to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(5_i64)]))))) as f64) / (denominator as f64); self.mapped_y = __barry_value; };
        }
    }

    /// Initialize pose from three finder indices and matrix size while retaining the current projective denominator coefficients.
    pub fn _affine(&mut self, a: i64, b: i64, c: i64, size: i64) {
        let span: f64 = to_f64(&((size - 7_i64)));
        let g: f64 = self.projective_g;
        let h: f64 = self.projective_h;
        let denominator: f64 = 1.0_f64 - (((3.5_f64 * (g + h)) as f64) / (span as f64));
        for axis in 0_i64..2_i64 {
            let origin: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + axis)]))));
            let du: f64 = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + axis)])))) * (1.0_f64 + g)) - origin) as f64) / (span as f64);
            let dv: f64 = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + axis)])))) * (1.0_f64 + h)) - origin) as f64) / (span as f64);
            let offset: i64 = axis * 3_i64;
            { let __barry_value = (du as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset); self.homography[__barry_index] = __barry_value; };
            { let __barry_value = (dv as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + 1_i64); self.homography[__barry_index] = __barry_value; };
            { let __barry_value = ((origin - (3.5_f64 * (du + dv))) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(offset + 2_i64); self.homography[__barry_index] = __barry_value; };
        }
        { let __barry_value = (g as f64) / ((span * denominator) as f64); let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.homography[__barry_index] = __barry_value; };
        { let __barry_value = (h as f64) / ((span * denominator) as f64); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.homography[__barry_index] = __barry_value; };
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(8_i64); self.homography[__barry_index] = __barry_value; };
    }

    /// Append a (u,v,x,y) correspondence only while fewer than 64 controls are active.
    pub fn _control(&mut self, u: f64, v: f64, x: f64, y: f64) {
        if self.control_count < 64_i64 {
            let p: i64 = self.control_count * 4_i64;
            { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(p); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index(p + 1_i64); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(p + 2_i64); self.controls[__barry_index] = __barry_value; };
            { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index(p + 3_i64); self.controls[__barry_index] = __barry_value; };
            self.control_count += 1_i64;
        }
    }

    /// Fit the current module-to-source projective model from accumulated controls using shared normal/equation scratch.
    pub fn _solve(&mut self) -> bool {
        // The shared solver uses this only to normalize module coordinates.
        self.numerics.solve_projective(&self.controls, self.control_count, self.size.max(21),
            &mut self.normal, &mut self.equation, &mut self.homography)
    }

    /// Add an edge correspondence unless chosen equals the missing-edge sentinel 2.
    pub fn _edge(&mut self, u: f64, v: f64, du: f64, dv: f64, chosen: f64) {
        if chosen != 2.0_f64 {
            self._map(u + (du * chosen), v + (dv * chosen));
            self._control(u, v, self.mapped_x, self.mapped_y);
            self.source_error += chosen * chosen;
        }
    }

    /// Refine pose using observed finder boundaries and their source-pixel control correspondences.
    pub(crate) fn _fit_finders(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, a: i64, b: i64, c: i64, deadline: f64) -> bool {
        for _iteration in 0_i64..2_i64 {
            { let __barry_value = 0_i64; self.control_count = __barry_value; };
            { let __barry_value = 0.0_f64; self.source_error = __barry_value; };
            if !{ let __barry_arg_0 = self.size; let __barry_arg_2 = deadline; self.numerics.finder_points(__barry_arg_0, &mut self.points, __barry_arg_2) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if !{ let __barry_arg_2 = 1260_i64; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if !self._sample(pixels.clone(), width, height, stride, 1260_i64, deadline) {
                return false;
            }
            if !{ let __barry_arg_3 = self.threshold; let __barry_arg_4 = self.polarity; let __barry_arg_5 = 24.0_f64; let __barry_arg_6 = deadline; self.numerics.finder_levels(&self.values, &self.valid, &mut self.points, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if !{ let __barry_arg_3 = self.polarity; let __barry_arg_5 = maximum(3.0_f64, self.contrast * 0.015_f64); let __barry_arg_6 = deadline; self.numerics.finder_crossings(&self.values, &self.valid, &mut self.thresholds, __barry_arg_3, &self.points, __barry_arg_5, __barry_arg_6) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            let mut offset: i64 = 0_i64;
            for f in 0_i64..3_i64 {
                let index: i64 = if f == 0_i64 { a } else { if f == 1_i64 { b } else { c } };
                let ox: f64 = if f == 1_i64 { to_f64(&((self.size - 7_i64))) } else { 0.0_f64 };
                let oy: f64 = if f == 2_i64 { to_f64(&((self.size - 7_i64))) } else { 0.0_f64 };
                self._control(ox + 3.5_f64, oy + 3.5_f64, to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(index * 8_i64)])))), to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((index * 8_i64) + 1_i64)])))));
                for side in 0_i64..4_i64 {
                    for track in 0_i64..3_i64 {
                        if self._expired(deadline) {
                            return false;
                        }
                        let along: f64 = 2.0_f64 + (to_f64(&(track)) * 1.5_f64);
                        let chosen: f64 = to_f64(&(to_f64(&(self.thresholds[crate::numeric::checked_scratch_index(offset)]))));
                        if side == 0_i64 {
                            self._edge(ox, oy + along, -1.0_f64, 0.0_f64, chosen);
                        } else if side == 1_i64 {
                            self._edge(ox + 7.0_f64, oy + along, 1.0_f64, 0.0_f64, chosen);
                        } else if side == 2_i64 {
                            self._edge(ox + along, oy, 0.0_f64, -1.0_f64, chosen);
                        } else {
                            self._edge(ox + along, oy + 7.0_f64, 0.0_f64, 1.0_f64, chosen);
                        }
                        offset += 1_i64;
                    }
                }
            }
            if (self.control_count < 15_i64) || (!self._solve()) {
                return false;
            }
        }
        self.source_error /= to_f64(&(maximum(1_i64, self.control_count - 3_i64)));
        return true;
    }

    /// Compare known reserved cells with expected patterns; missing observations are not silently counted as matches.
    pub(crate) fn _structure(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        self.geometry_subtypes = QrSubtypeSet::EMPTY;
        let image = GridImage::new(pixels, width, height, stride);
        if self.size < 21 {
            return self.micro_structure(image, deadline);
        }
        let n: i64 = { let __barry_arg_0 = self.size; let __barry_arg_3 = deadline; self.numerics.structure_points(__barry_arg_0, &mut self.points, &mut self.matrix, __barry_arg_3) };
        if n < 0_i64 {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        if !{ let __barry_arg_2 = n; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        if !self._sample(pixels.clone(), width, height, stride, n, deadline) {
            return false;
        }
        if !{ let __barry_arg_3 = n; let __barry_arg_4 = self.threshold; let __barry_arg_5 = self.polarity; let __barry_arg_7 = deadline; self.numerics.structure_metrics(&self.values, &self.valid, &self.matrix, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.line_metadata, __barry_arg_7) } {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        { let __barry_value = to_i64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(1_i64)])))); self.structure_count = __barry_value; };
        { let __barry_value = (to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(0_i64)])))) as f64) / (to_f64(&(maximum(1_i64, self.structure_count))) as f64); self.structure_error = __barry_value; };
        if self.structure_count < 120 || self.structure_error >= 0.2 {
            return false;
        }
        self.geometry_subtypes = self.full_subtypes(image, deadline);
        !self._expired(deadline) && !self.geometry_subtypes.is_empty()
    }

    /// Normalize corner ordering and associated geometry, rejecting degenerate orientation/area.
    pub fn _canonical(&mut self) -> bool {
        let mut area: f64 = 0.0_f64;
        let _i: i64;
        let mut j: i64;
        for i in 0_i64..4_i64 {
            j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            if (!f64_isfinite(to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * i)])))))) || (!f64_isfinite(to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))))) {
                return false;
            }
            area += (to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * i)])))) * to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)]))))) - (to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))) * to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))));
        }
        if (area).abs() < 16.0_f64 {
            return false;
        }
        if area < 0.0_f64 {
            for axis in 0_i64..2_i64 {
                let value: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 + axis)]))));
                { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(6_i64 + axis)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 + axis); self.proposal[__barry_index] = __barry_value; };
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(6_i64 + axis); self.proposal[__barry_index] = __barry_value; };
            }
        }
        let mut first: i64 = 0_i64;
        for i in 1_i64..4_i64 {
            if (to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])) < to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * first) + 1_i64)]))) || ((to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])) == to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * first) + 1_i64)]))) && (to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * i)])) < to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * first)])))) {
                first = i;
            }
        }
        for _i in 0_i64..first {
            let x: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(0_i64)]))));
            let y: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(1_i64)]))));
            for j in 0_i64..6_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(j + 2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.proposal[__barry_index] = __barry_value; };
            }
            { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.proposal[__barry_index] = __barry_value; };
            { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.proposal[__barry_index] = __barry_value; };
        }
        for i in 0_i64..4_i64 {
            j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let k: i64 = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let cross: f64 = ((to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * i)]))))) * (to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))))) - ((to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))))) * (to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * k)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)]))))));
            if cross <= 0.0_f64 {
                return false;
            }
        }
        return true;
    }

    /// Project the four module-boundary corners at 0 and size into the source-image body quadrilateral.
    pub fn _body(&mut self) -> bool {
        for i in 0_i64..4_i64 {
            let u: f64 = if (i == 1_i64) || (i == 2_i64) { to_f64(&(self.size)) } else { 0.0_f64 };
            let v: f64 = if i >= 2_i64 { to_f64(&(self.size)) } else { 0.0_f64 };
            self._map(u, v);
            { let __barry_value = self.mapped_x; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.proposal[__barry_index] = __barry_value; };
            { let __barry_value = self.mapped_y; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.proposal[__barry_index] = __barry_value; };
        }
        return self._canonical();
    }

    /// Check a proposed body against image bounds, existing records and region capacity before adding it.
    pub fn _admit(&mut self, records: &RecordPool, width: i64, height: i64, max_regions: i64) -> bool {
        let mut distance: f64;
        let mut dx: f64;
        let mut dy: f64;
        let _i: i64;
        let mut region: &RefCell<CNNRegion>;
        for i in 0_i64..self.count {
            region = self.regions.get(records, i);
            if region.borrow().matrix_size != self.size
                || geometry::intersection(region.borrow().qr_subtypes, self.geometry_subtypes).is_empty() {
                continue;
            }
            distance = 0.0_f64;
            let mut scale: f64 = 0.0_f64;
            let _j: i64;
            for j in 0_i64..8_i64 {
                let difference: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(j)])) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(j)]))));
                distance += difference * difference;
            }
            for j in 0_i64..4_i64 {
                let k: i64 = { let __barry_left: i64 = j + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                dx = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * k)]))));
                dy = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)]))));
                scale += (dx * dx) + (dy * dy);
            }
            if distance < (scale * 0.04_f64) {
                return true;
            }
        }
        if self.count >= max_regions {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 2_i64; self.stop_code = __barry_value; };
            return false;
        }
        region = self.regions.get(records, self.count);
        let mut low_x: f64 = to_f64(&(width));
        let mut low_y: f64 = to_f64(&(height));
        let mut high_x: f64 = 0.0_f64;
        let mut high_y: f64 = 0.0_f64;
        for i in 0_i64..4_i64 {
            let x: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            let y: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); region.borrow_mut().corners[__barry_index] = __barry_value; };
            { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
            low_x = minimum(low_x, x);
            low_y = minimum(low_y, y);
            high_x = maximum(high_x, x);
            high_y = maximum(high_y, y);
        }
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(low_x))))); region.borrow_mut().left = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(low_y))))); region.borrow_mut().top = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(high_x))))); region.borrow_mut().right = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(high_y))))); region.borrow_mut().bottom = __barry_value; };
        { let __barry_value = f64_atan2(to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(3_i64)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(1_i64)])))), to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64)])))) - to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(0_i64)]))))); region.borrow_mut().angle = __barry_value; };
        { let __barry_value = 1_i64; region.borrow_mut().support = __barry_value; };
        { let __barry_value = 1.0_f64 - self.structure_error; region.borrow_mut().score = __barry_value; };
        { let __barry_value = self.source_error + self.structure_error; region.borrow_mut().quality = __barry_value; };
        { let __barry_value = 2_i64; region.borrow_mut().specialist = __barry_value; };
        { let __barry_value = self.size; region.borrow_mut().matrix_size = __barry_value; };
        region.borrow_mut().qr_subtypes = self.geometry_subtypes;
        { let __barry_value = 0_i64; region.borrow_mut().matrix_origin = __barry_value; };
        let mut nearest: f64 = 1e+30_f64;
        for i in 0_i64..4_i64 {
            dx = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(2_i64 * i)])) - to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(2_i64)]))));
            dy = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])) - to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(5_i64)]))));
            distance = (dx * dx) + (dy * dy);
            if distance < nearest {
                nearest = distance;
                { let __barry_value = to_i64(&(i)); region.borrow_mut().matrix_origin = __barry_value; };
            }
        }
        { let __barry_value = self.polarity; region.borrow_mut().matrix_polarity = __barry_value; };
        { let __barry_value = self.threshold; region.borrow_mut().matrix_threshold = __barry_value; };
        { let __barry_value = self.contrast; region.borrow_mut().matrix_contrast = __barry_value; };
        { let __barry_value = self.source_error; region.borrow_mut().matrix_error = __barry_value; };
        self.count += 1_i64;
        return true;
    }

    /// Return whether a finder has negative source evidence for its current revision rather than stale geometry.
    pub fn _cached_source_negative(&self, index: i64) -> bool {
        return (to_i64(&(self.finder_source_revisions[crate::numeric::checked_scratch_index(index)])) == (to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(index)])))) + 1_i64)) && (to_i64(&(self.finder_source_states[crate::numeric::checked_scratch_index(index)])) < 0_i64);
    }

    /// Populate bounded neighbor candidates around anchor a and return the selected count.
    pub fn _nearest(&mut self, a: i64) -> i64 {
        { let __barry_value = to_i64(&(self.truncated)); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.valid[__barry_index] = __barry_value; };
        let mut count: i64 = 0_i64;
        if self.finder_count >= 64_i64 {
            count = { let __barry_arg_1 = self.finder_count; let __barry_arg_2 = a; self.numerics._source_neighbors(&self.finders, __barry_arg_1, __barry_arg_2, &self.used, &self.finder_revisions, &self.finder_source_revisions, &self.finder_source_states, &mut self.neighbors, &mut self.neighbor_keys, &mut self.valid) };
        } else {
            count = { let __barry_arg_1 = self.finder_count; let __barry_arg_2 = a; barry_core__qr_source_neighbors(&self.finders, __barry_arg_1, __barry_arg_2, &self.used, &self.finder_revisions, &self.finder_source_revisions, &self.finder_source_states, &mut self.neighbors, &mut self.neighbor_keys, &mut self.valid) };
        }
        { let __barry_value = to_i64(&(self.valid[crate::numeric::checked_scratch_index(0_i64)])) != 0_i64; self.truncated = __barry_value; };
        return count;
    }

    /// Associate observed finders with known regions using source evidence, without accepting geometric proximity alone.
    pub(crate) fn _attribute_finders(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) {
        if self.count >= 128_i64 {
            return;
        }
        let probe: &RefCell<CNNRegion> = self.regions.get(records, self.count);
        for i in 0_i64..self.finder_count {
            if to_i64(&(self.used[crate::numeric::checked_scratch_index(i)])) != 0_i64 {
                continue;
            }
            let revision: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(i)]))));
            if (to_i64(&(self.association_counts[crate::numeric::checked_scratch_index(i)])) == self.count) && (to_i64(&(self.association_revisions[crate::numeric::checked_scratch_index(i)])) == revision) {
                continue;
            }
            let x: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(i * 8_i64)]))));
            let y: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((i * 8_i64) + 1_i64)]))));
            let radius: f64 = 3.5_f64 * to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((i * 8_i64) + 2_i64)]))));
            for j in 0_i64..self.count {
                if self._expired(deadline) {
                    return;
                }
                let region: &RefCell<CNNRegion> = self.regions.get(records, j);
                let mut inside: bool = true;
                for k in 0_i64..4_i64 {
                    let following: i64 = { let __barry_left: i64 = k + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                    let ax: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(2_i64 * k)]));
                    let ay: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)]));
                    let bx: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(2_i64 * following)]));
                    let by: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)]));
                    if (((bx - ax) * (y - ay)) - ((by - ay) * (x - ax))) < 0.0_f64 {
                        inside = false;
                    }
                }
                if !inside {
                    continue;
                }
                if !self._source_admitted(deadline) {
                    return;
                }
                { let __barry_value = x - radius; let __barry_index = crate::numeric::checked_scratch_index(0_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = y - radius; let __barry_index = crate::numeric::checked_scratch_index(1_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = x + radius; let __barry_index = crate::numeric::checked_scratch_index(2_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = y - radius; let __barry_index = crate::numeric::checked_scratch_index(3_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = x + radius; let __barry_index = crate::numeric::checked_scratch_index(4_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = y + radius; let __barry_index = crate::numeric::checked_scratch_index(5_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = x - radius; let __barry_index = crate::numeric::checked_scratch_index(6_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = y + radius; let __barry_index = crate::numeric::checked_scratch_index(7_i64); probe.borrow_mut().corners[__barry_index] = __barry_value; };
                let region = region.borrow();
                if geometry::intersection(self.subtypes, region.qr_subtypes).is_empty() {
                    continue;
                }
                let (size, warp_offset) = if j < self.known_count {
                    let identity = self.known_models.identities[j as usize];
                    (identity.size, identity.association_warp_offset(j * 98))
                } else {
                    (region.matrix_size, -1)
                };
                if self.closed {
                    panic!("{}", "QR frontend is closed".to_string());
                }
                self._validate(pixels, width, height, stride);
                let status = {
                    let probe = probe.borrow();
                    barry_core__qr_source_matches_lattice(
                        &mut self.numerics, pixels, width, height, stride,
                        &probe.corners, &region.corners, size, size,
                        &self.known_models.warps, warp_offset, true, false,
                        &mut self.association_homography, &mut self.points,
                        &mut self.values, &mut self.valid, &mut self.line_metadata, deadline,
                    )
                };
                if status < 0_i64 {
                    self.complete = false;
                    self.stop_code = 1_i64;
                }
                if status == 1_i64 {
                    { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.used[__barry_index] = __barry_value; };
                    break;
                }
                if self.stop_code != 0_i64 {
                    return;
                }
            }
            if (to_i64(&(self.used[crate::numeric::checked_scratch_index(i)])) == 0_i64) && (self.stop_code == 0_i64) && (perf_counter() < deadline) {
                { let __barry_value = self.count; let __barry_index = crate::numeric::checked_scratch_index(i); self.association_counts[__barry_index] = __barry_value; };
                { let __barry_value = revision; let __barry_index = crate::numeric::checked_scratch_index(i); self.association_revisions[__barry_index] = __barry_value; };
            }
        }
    }

    /// Evaluate and cache source-association status for finder index under its geometry revision.
    pub(crate) fn _finder_source_state(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, index: i64, deadline: f64) -> i64 {
        if self._expired(deadline) {
            return 0_i64;
        }
        let revision: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(index)])))) + 1_i64;
        if to_i64(&(self.finder_source_revisions[crate::numeric::checked_scratch_index(index)])) == revision {
            return to_i64(&(to_i64(&(self.finder_source_states[crate::numeric::checked_scratch_index(index)]))));
        }
        let finder = &mut self.source_finder;
        let base: i64 = index * 8_i64;
        let state: i64 = finder.fit(&mut self.numerics, pixels.clone(), width, height, stride, to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base)])))), to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 1_i64)])))), to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 2_i64)])))), to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 4_i64)])))), to_i64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(base + 5_i64)])))), deadline);
        if (!finder.complete) || self._expired(deadline) {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return 0_i64;
        }
        { let __barry_value = state; let __barry_index = crate::numeric::checked_scratch_index(index); self.finder_source_states[__barry_index] = __barry_value; };
        { let __barry_value = revision; let __barry_index = crate::numeric::checked_scratch_index(index); self.finder_source_revisions[__barry_index] = __barry_value; };
        return state;
    }

    /// Construct and validate a QR pose from a finder triple, trying dimension/pose evidence under the shared deadline.
    pub(crate) fn _hypothesis(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, a: i64, mut b: i64, mut c: i64, deadline: f64) -> bool {
        let ax: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(a * 8_i64)]))));
        let ay: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 1_i64)]))));
        let mut bx: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(b * 8_i64)])))) - ax;
        let mut by: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 1_i64)])))) - ay;
        let mut cx: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(c * 8_i64)])))) - ax;
        let mut cy: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 1_i64)])))) - ay;
        let mut db: f64 = sqrt((bx * bx) + (by * by));
        let mut dc: f64 = sqrt((cx * cx) + (cy * cy));
        if (minimum(db, dc) < 8.0_f64) || (maximum(db, dc) > (4.0_f64 * minimum(db, dc))) {
            return false;
        }
        if (((bx * cx) + (by * cy))).abs() > ((0.65_f64 * db) * dc) {
            return false;
        }
        if ((bx * cy) - (by * cx)) < 0.0_f64 {
            let temporary: i64 = b;
            b = c;
            c = temporary;
            let temporary_distance: f64 = db;
            db = dc;
            dc = temporary_distance;
        }
        let revision_a: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(a)]))));
        let revision_b: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(b)]))));
        let revision_c: i64 = to_i64(&(to_i64(&(self.finder_revisions[crate::numeric::checked_scratch_index(c)]))));
        let failure_hash: i64 = { let __barry_left: i64 = ((a * 131_i64) + (b * 17_i64)) + c; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let mut failure_slot: i64 = -1_i64;
        for probe in 0_i64..64_i64 {
            let slot: i64 = ({ let __barry_left: i64 = failure_hash + probe; let __barry_right: i64 = 2048_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 6_i64;
            if to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot)])) == 0_i64 {
                failure_slot = slot;
                break;
            }
            if (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot)])) == (a + 1_i64)) && (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot + 1_i64)])) == b) && (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot + 2_i64)])) == c) {
                if (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot + 3_i64)])) == revision_a) && (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot + 4_i64)])) == revision_b) && (to_i64(&(self.failed_hypotheses[crate::numeric::checked_scratch_index(slot + 5_i64)])) == revision_c) {
                    return false;
                }
                failure_slot = slot;
                break;
            }
        }
        if !self._source_admitted(deadline) {
            return false;
        }
        let mut source_failures: i64 = 0_i64;
        if self._finder_source_state(pixels.clone(), width, height, stride, a, deadline) < 0_i64 {
            source_failures += 1_i64;
        }
        if self.stop_code == 1_i64 {
            return false;
        }
        if self._finder_source_state(pixels.clone(), width, height, stride, b, deadline) < 0_i64 {
            source_failures += 1_i64;
        }
        if (self.stop_code == 1_i64) || (source_failures >= 2_i64) {
            return false;
        }
        if self._finder_source_state(pixels.clone(), width, height, stride, c, deadline) < 0_i64 {
            source_failures += 1_i64;
        }
        if (self.stop_code == 1_i64) || (source_failures >= 2_i64) {
            return false;
        }
        { let __barry_value = (((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 4_i64)])))) + to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 4_i64)]))))) + to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 4_i64)]))))) as f64) / (3.0_f64 as f64); self.threshold = __barry_value; };
        { let __barry_value = minimum(to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 6_i64)])))), minimum(to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 6_i64)])))), to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 6_i64)])))))); self.contrast = __barry_value; };
        { let __barry_value = to_i64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 5_i64)])))); self.polarity = __barry_value; };
        bx = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(b * 8_i64)])))) - ax;
        by = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 1_i64)])))) - ay;
        cx = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index(c * 8_i64)])))) - ax;
        cy = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 1_i64)])))) - ay;
        let mut pa_b: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 2_i64)]))));
        let mut pb: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 2_i64)]))));
        let mut pa_c: f64 = pa_b;
        let mut pc: f64 = to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 2_i64)]))));
        self._paired_cross(pixels.clone(), width, height, stride, a, b, ax, ay, ax + bx, ay + by, (bx as f64) / (db as f64), (by as f64) / (db as f64), pa_b, pb, self.threshold, self.polarity, deadline);
        pa_b = self.paired_pitch_a;
        pb = self.paired_pitch_b;
        self._paired_cross(pixels.clone(), width, height, stride, a, c, ax, ay, ax + cx, ay + cy, (cx as f64) / (dc as f64), (cy as f64) / (dc as f64), pa_c, pc, self.threshold, self.polarity, deadline);
        pa_c = self.paired_pitch_a;
        pc = self.paired_pitch_b;
        if self.stop_code == 1_i64 {
            return false;
        }
        let pitch_b: f64 = sqrt(pa_b * pb);
        let pitch_c: f64 = sqrt(pa_c * pc);
        let estimate: f64 = ((((db as f64) / (pitch_b as f64)) + ((dc as f64) / (pitch_c as f64))) * 0.5_f64) + 7.0_f64;
        let version: i64 = maximum(1_i64, minimum(40_i64, to_i64(&(floor((((estimate - 17.0_f64) as f64) / (4.0_f64 as f64)) + 0.5_f64)))));
        { let __barry_value = maximum(-0.65_f64, minimum(1.5_f64, sqrt(pa_b / pb) - 1.0_f64)); self.projective_g = __barry_value; };
        { let __barry_value = maximum(-0.65_f64, minimum(1.5_f64, sqrt(pa_c / pc) - 1.0_f64)); self.projective_h = __barry_value; };
        let mut best: f64 = 10000000000.0_f64;
        let mut best_size: i64 = 0_i64;
        let mut best_subtypes = QrSubtypeSet::EMPTY;
        let mut best_source: f64 = 0.0_f64;
        let mut best_structure: f64 = 1.0_f64;
        let _offset: i64 = 0_i64;
        let _i: i64;
        for offset in 0_i64..7_i64 {
            let mut delta: i64 = { let __barry_left: i64 = offset + 1_i64; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            if ({ let __barry_left: i64 = offset; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 {
                delta = -delta;
            }
            let candidate: i64 = version + delta;
            if (candidate < 1_i64) || (candidate > 40_i64) {
                continue;
            }
            if self._expired(deadline) {
                return false;
            }
            { let __barry_value = 17_i64 + (4_i64 * candidate); self.size = __barry_value; };
            self._affine(a, b, c, self.size);
            if !self._fit_finders(pixels.clone(), width, height, stride, a, b, c, deadline) {
                continue;
            }
            if !self._structure(pixels.clone(), width, height, stride, deadline) {
                continue;
            }
            let cost: f64 = self.structure_error + (minimum(self.source_error, 1.0_f64) * 0.15_f64);
            if cost < best {
                best = cost;
                best_size = self.size;
                best_subtypes = self.geometry_subtypes;
                best_source = self.source_error;
                best_structure = self.structure_error;
                for i in 0_i64..9_i64 {
                    { let __barry_value = to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.best_homography[__barry_index] = __barry_value; };
                }
                if (self.structure_error < 0.025_f64) && (self.source_error < 0.04_f64) {
                    break;
                }
            }
        }
        if best_size == 0 || geometry::intersection(self.requested_geometry(), best_subtypes).is_empty() {
            if (failure_slot >= 0_i64) && (self.stop_code == 0_i64) && (perf_counter() < deadline) {
                { let __barry_value = a + 1_i64; let __barry_index = crate::numeric::checked_scratch_index(failure_slot); self.failed_hypotheses[__barry_index] = __barry_value; };
                { let __barry_value = b; let __barry_index = crate::numeric::checked_scratch_index(failure_slot + 1_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
                { let __barry_value = c; let __barry_index = crate::numeric::checked_scratch_index(failure_slot + 2_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
                { let __barry_value = revision_a; let __barry_index = crate::numeric::checked_scratch_index(failure_slot + 3_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
                { let __barry_value = revision_b; let __barry_index = crate::numeric::checked_scratch_index(failure_slot + 4_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
                { let __barry_value = revision_c; let __barry_index = crate::numeric::checked_scratch_index(failure_slot + 5_i64); self.failed_hypotheses[__barry_index] = __barry_value; };
            }
            return false;
        }
        { let __barry_value = best_size; self.size = __barry_value; };
        self.geometry_subtypes = best_subtypes;
        { let __barry_value = best_source; self.source_error = __barry_value; };
        { let __barry_value = best_structure; self.structure_error = __barry_value; };
        for i in 0_i64..9_i64 {
            { let __barry_value = to_f64(&(self.best_homography[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
        }
        if best_subtypes == QrSubtypeSet::EMPTY.with(QrSubtype::Model1) {
            self.refine_model1(GridImage::new(pixels, width, height, stride), deadline);
        }
        !self._expired(deadline) && self._body()
    }

    /// Run one source-search spacing pass in the supplied image bounds, excluding already sampled rows.
    pub(crate) fn _source_pass(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, left: i64, top: i64, right: i64, bottom: i64, spacing: i64, previous_a: i64, previous_b: i64, previous_c: i64, deadline: f64) -> bool {
        if !self._scan(records, pixels.clone(), width, height, stride, left, top, right, bottom, spacing, previous_a, previous_b, previous_c, deadline) {
            return false;
        }
        if self.scan_decode {
            if self._bodies(records, pixels.clone(), width, height, stride, deadline, self.scan_limit, true, false) {
                { let __barry_value = true; self.decoded = __barry_value; };
            }
        } else {
            self._bodies(records, pixels.clone(), width, height, stride, deadline, self.scan_limit, false, false);
        }
        return self.stop_code == 0_i64;
    }

    /// Search bounded image space through source passes while respecting admission and final deadline constraints.
    pub(crate) fn _search_source(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, left: i64, top: i64, right: i64, bottom: i64, deadline: f64) -> bool {
        let short_side: i64 = minimum(right - left, bottom - top);
        let mut spacing: i64 = maximum(2_i64, { let __barry_left: i64 = short_side; let __barry_right: i64 = 96_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
        let mut previous_a: i64 = 0_i64;
        let mut previous_b: i64 = 0_i64;
        let mut previous_c: i64 = 0_i64;
        for _search_pass in 0_i64..4_i64 {
            if !self._source_pass(records, pixels.clone(), width, height, stride, left, top, right, bottom, spacing, previous_a, previous_b, previous_c, deadline) {
                return false;
            }
            if self.decoded {
                return true;
            }
            if spacing == 2_i64 {
                return true;
            }
            previous_c = previous_b;
            previous_b = previous_a;
            previous_a = spacing;
            spacing = maximum(2_i64, { let __barry_left: i64 = spacing; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
        }
        return true;
    }

    /// Locate QR body proposals under the supplied absolute deadline and maximum region count.
    pub(crate) fn locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        return self.locate_until(records, pixels.clone(), width, height, stride, deadline, max_regions, f64::INFINITY);
    }

    /// Locate with a separate source-admission cutoff; already admitted work still uses the original final deadline.
    pub(crate) fn locate_until(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64, admit_until: f64) -> i64 {
        self.start_locate(pixels.clone(), width, height, stride, deadline, max_regions, admit_until);
        while !self.advance_locate(records, pixels.clone(), width, height, stride, deadline, admit_until) {
            // pass
        }
        return self.count;
    }

    /// Validate the image and initialize resumable localization, retaining only internal scan state between advances.
    pub(crate) fn start_locate(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64, admit_until: f64) {
        self.clear_known_sources();
        { let __barry_value = 0_i64; self.empty_region_count = __barry_value; };
        { let __barry_value = false; self.empty_region_scope = __barry_value; };
        self._reset();
        self._validate(pixels.clone(), width, height, stride);
        if admit_until != admit_until {
            panic!("{}", "invalid QR source admission".to_string());
        }
        if (max_regions < 1_i64) || (max_regions > 128_i64) {
            panic!("{}", "invalid QR region limit".to_string());
        }
        { let __barry_value = admit_until; self.admit_until = __barry_value; };
        { let __barry_value = max_regions; self.scan_limit = __barry_value; };
        { let __barry_value = width; self.source_width = __barry_value; };
        { let __barry_value = height; self.source_height = __barry_value; };
        { let __barry_value = stride; self.source_stride = __barry_value; };
        if self._expired(deadline) {
            return;
        }
        if self.subtypes.is_empty() {
            return;
        }
        { let __barry_value = false; self.source_done = __barry_value; };
        let short_side: i64 = minimum(width, height);
        self._start_scan(0_i64, 0_i64, width, height, maximum(2_i64, { let __barry_left: i64 = short_side; let __barry_right: i64 = 96_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }), 0_i64, 0_i64, 0_i64);
    }

    /// Resume localization against the same image layout with the supplied final deadline/admission cutoff.
    pub(crate) fn advance_locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64) -> bool {
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        if self.source_done {
            return true;
        }
        self._validate(pixels.clone(), width, height, stride);
        if (width != self.source_width) || (height != self.source_height) || (stride != self.source_stride) {
            panic!("{}", "QR source frame changed while paused".to_string());
        }
        if admit_until != admit_until {
            panic!("{}", "invalid QR source admission".to_string());
        }
        { let __barry_value = admit_until; self.admit_until = __barry_value; };
        let previous_count: i64 = self.count;
        loop {
            let status: i64 = self._scan_step(records, pixels.clone(), width, height, stride, deadline);
            if status == 2_i64 {
                { let __barry_value = true; self.source_done = __barry_value; };
                self._finish_locate(deadline);
                return true;
            }
            if status == 0_i64 {
                if self.count > previous_count {
                    return false;
                }
                continue;
            }
            self._bodies(records, pixels.clone(), width, height, stride, deadline, self.scan_limit, false, false);
            if (self.stop_code != 0_i64) || (self.cut_spacing == 2_i64) || (self.source_pass == 3_i64) {
                { let __barry_value = true; self.source_done = __barry_value; };
                self._finish_locate(deadline);
                return true;
            }
            let previous_c: i64 = self.cut_previous_b;
            let previous_b: i64 = self.cut_previous_a;
            let previous_a: i64 = self.cut_spacing;
            let spacing: i64 = maximum(2_i64, { let __barry_left: i64 = previous_a; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
            self.source_pass += 1_i64;
            self._start_scan(0_i64, 0_i64, width, height, spacing, previous_a, previous_b, previous_c);
            return false;
        }
        panic!("unreachable after loop");
    }

    /// Finalize localization count and deadline status without restarting the time budget.
    pub fn _finish_locate(&mut self, deadline: f64) -> i64 {
        if self._expired(deadline) {
            return self.count;
        }
        if self.truncated && (self.stop_code == 0_i64) {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 3_i64; self.stop_code = __barry_value; };
        }
        return self.count;
    }

    /// Validate visible grayscale extent and dimensions before any scan reads; stride is bytes and final-row padding is not required.
    pub(crate) fn _validate(&self, pixels: BarryGray, width: i64, height: i64, stride: i64) {
        if (width < 1_i64) || (height < 1_i64) || (stride < width) || ((pixels.len() as i64) < (((height - 1_i64) * stride) + width)) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
    }

    /// Process admitted body proposals, optionally decoding them with streaming-priority admission behavior.
    pub(crate) fn _bodies(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64, decode: bool, streaming_priority: bool) -> bool {
        let requested = self.requested_geometry();
        if requested.is_empty() {
            return false;
        }
        let micro_requested = requested.contains(QrSubtype::MicroQr);
        if decode && (self.finder_count >= 3 || (self.finder_count > 0 && micro_requested)) {
            self.known_source_dependency = true;
        }
        if decode && (self.known_count > 0_i64) {
            let normal_count: i64 = self.count;
            { let __barry_value = self.known_count; self.count = __barry_value; };
            self._attribute_finders(records, pixels.clone(), width, height, stride, deadline);
            { let __barry_value = normal_count; self.count = __barry_value; };
            if self.stop_code != 0_i64 {
                return false;
            }
        }
        if (!decode) && (self.count > 0_i64) {
            self._attribute_finders(records, pixels.clone(), width, height, stride, deadline);
            if self.stop_code != 0_i64 {
                return false;
            }
        }
        let mut ordered: bool = false;
        if self.finder_count >= 32_i64 {
            ordered = { let __barry_arg_1 = self.finder_count; let __barry_arg_4 = deadline; self.numerics.source_order(&self.finders, __barry_arg_1, &mut self.run_ends, &mut self.values, __barry_arg_4) };
        } else {
            ordered = { let __barry_arg_1 = self.finder_count; let __barry_arg_4 = deadline; barry_core__qr_source_order(&self.finders, __barry_arg_1, &mut self.run_ends, &mut self.values, __barry_arg_4) };
        }
        if !ordered {
            self._expired(deadline);
            return false;
        }
        let image = GridImage::new(pixels, width, height, stride);
        let full_count = if requested.contains(QrSubtype::Model1) || requested.contains(QrSubtype::Model2) {
            self.finder_count
        } else {
            0
        };
        for order in 0..full_count {
            let a: i64 = to_i64(&(to_i64(&(self.run_ends[crate::numeric::checked_scratch_index(order)]))));
            if to_i64(&(self.used[crate::numeric::checked_scratch_index(a)])) != 0_i64 {
                continue;
            }
            if streaming_priority && ((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 7_i64)])))) >= 0.3_f64) || (to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((a * 8_i64) + 3_i64)])))) < 2.0_f64)) {
                continue;
            }
            let n: i64 = self._nearest(a);
            if n < 2_i64 {
                continue;
            }
            let mut anchor_negative: bool = self._cached_source_negative(a);
            let mut negative_neighbors: i64 = 0_i64;
            for i in 0_i64..n {
                if self._cached_source_negative(to_i64(&(to_i64(&(self.neighbors[crate::numeric::checked_scratch_index(i)]))))) {
                    negative_neighbors |= 1_i64 << i;
                }
            }
            for bi in 0_i64..n {
                if to_i64(&(self.used[crate::numeric::checked_scratch_index(a)])) != 0_i64 {
                    break;
                }
                let b: i64 = to_i64(&(to_i64(&(self.neighbors[crate::numeric::checked_scratch_index(bi)]))));
                if to_i64(&(self.used[crate::numeric::checked_scratch_index(b)])) != 0_i64 {
                    continue;
                }
                if streaming_priority && ((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 7_i64)])))) >= 0.3_f64) || (to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((b * 8_i64) + 3_i64)])))) < 2.0_f64)) {
                    continue;
                }
                for ci in (bi + 1_i64)..n {
                    if (to_i64(&(self.used[crate::numeric::checked_scratch_index(a)])) != 0_i64) || (to_i64(&(self.used[crate::numeric::checked_scratch_index(b)])) != 0_i64) {
                        break;
                    }
                    let c: i64 = to_i64(&(to_i64(&(self.neighbors[crate::numeric::checked_scratch_index(ci)]))));
                    if to_i64(&(self.used[crate::numeric::checked_scratch_index(c)])) != 0_i64 {
                        continue;
                    }
                    if streaming_priority && ((to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 7_i64)])))) >= 0.3_f64) || (to_f64(&(to_f64(&(self.finders[crate::numeric::checked_scratch_index((c * 8_i64) + 3_i64)])))) < 2.0_f64)) {
                        continue;
                    }
                    if self._expired(deadline) {
                        return false;
                    }
                    let mut source_failures: i64 = to_i64(&(anchor_negative));
                    if (negative_neighbors & (1_i64 << bi)) != 0_i64 {
                        source_failures += 1_i64;
                    }
                    if (negative_neighbors & (1_i64 << ci)) != 0_i64 {
                        source_failures += 1_i64;
                    }
                    if source_failures >= 2_i64 {
                        continue;
                    }
                    if self._hypothesis(pixels.clone(), width, height, stride, a, b, c, deadline) {
                        if decode {
                            if self._decode_grid(pixels.clone(), width, height, stride, deadline) {
                                return true;
                            }
                        } else if !self._admit(records, width, height, max_regions) {
                            return false;
                        }
                        if !decode {
                            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(a); self.used[__barry_index] = __barry_value; };
                            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(b); self.used[__barry_index] = __barry_value; };
                            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(c); self.used[__barry_index] = __barry_value; };
                            self._attribute_finders(records, pixels.clone(), width, height, stride, deadline);
                        }
                    }
                    if self.stop_code != 0_i64 {
                        return false;
                    }
                    anchor_negative = self._cached_source_negative(a);
                    if self._cached_source_negative(b) {
                        negative_neighbors |= 1_i64 << bi;
                    }
                    if self._cached_source_negative(c) {
                        negative_neighbors |= 1_i64 << ci;
                    }
                }
            }
        }
        if micro_requested {
            for order in 0..self.finder_count as usize {
                let anchor = self.run_ends[order] as usize;
                if self.used[anchor] != 0 || self._cached_source_negative(anchor as i64) {
                    continue;
                }
                if streaming_priority && self.finders[8 * anchor + 7] >= 0.24 {
                    continue;
                }
                let revision = self.finder_revisions[anchor] + 1;
                if self.micro_revisions[anchor] == revision {
                    continue;
                }
                if !self._source_admitted(deadline) {
                    return false;
                }
                if self.fit_micro_anchor(image, anchor, deadline) {
                    if decode {
                        if self._decode_grid(pixels, width, height, stride, deadline) {
                            return true;
                        }
                    } else {
                        if !self._admit(records, width, height, max_regions) {
                            return false;
                        }
                        self.used[anchor] = 1;
                        self._attribute_finders(records, pixels, width, height, stride, deadline);
                    }
                }
                if self.stop_code != 0 {
                    return false;
                }
                self.micro_revisions[anchor] = revision;
            }
        }
        return false;
    }

    /// Decode explicit candidate geometry and sampling metadata using reusable internal grid scratch; the caller retains input image and corners.
    pub(crate) fn decode_candidate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], matrix_size: i64, qr_subtypes: QrSubtypeSet, matrix_origin: i64, matrix_polarity: i64, matrix_threshold: f64, matrix_contrast: f64, matrix_error: f64, deadline: f64, admit_until: f64) -> bool {
        if matrix_size == 0_i64 {
            if qr_subtypes.is_empty() {
                return self.decode_region(records, pixels, width, height, stride, corners, deadline, admit_until);
            }
            return self.decode_region_with_hint(records, pixels, width, height, stride, corners,
                qr_subtypes, deadline, admit_until);
        }
        self._reset();
        { let __barry_value = admit_until; self.admit_until = __barry_value; };
        self._validate(pixels.clone(), width, height, stride);
        if admit_until != admit_until {
            panic!("{}", "invalid QR source admission".to_string());
        }
        if !valid_size(matrix_size) || !(0..=3).contains(&matrix_origin)
            || !(0..=1).contains(&matrix_polarity) || !(0.0..=255.0).contains(&matrix_threshold)
            || !(0.0..=255.0).contains(&matrix_contrast) || !matrix_error.is_finite() || matrix_error < 0.0 {
            panic!("{}", "invalid matrix model".to_string());
        }
        if self.subtypes.is_empty() || (!qr_subtypes.is_empty()
            && geometry::intersection(self.subtypes, qr_subtypes).is_empty()) {
            return false;
        }
        { let __barry_value = matrix_size; self.size = __barry_value; };
        { let __barry_value = matrix_polarity; self.polarity = __barry_value; };
        { let __barry_value = matrix_threshold; self.threshold = __barry_value; };
        { let __barry_value = matrix_contrast; self.contrast = __barry_value; };
        { let __barry_value = matrix_error; self.source_error = __barry_value; };
        if corners.len() != 8 || self._expired(deadline) {
            return false;
        }
        let oriented = geometry::rotated_quad(corners, matrix_origin as usize);
        if quad_homography(&oriented, matrix_size as f64, matrix_size as f64,
            &mut self.homography, deadline) {
            self.proposal.copy_from_slice(corners);
            if self._structure(pixels, width, height, stride, deadline) {
                let observed = self.geometry_subtypes;
                if !qr_subtypes.is_empty() {
                    self.geometry_subtypes = geometry::intersection(observed, qr_subtypes);
                    if self.geometry_subtypes.is_empty() {
                        return false;
                    }
                }
                if geometry::intersection(self.subtypes, self.geometry_subtypes).is_empty() {
                    return false;
                }
                if self._decode_grid(pixels, width, height, stride, deadline) {
                    return true;
                }
            }
            if !self.complete || self._expired(deadline) {
                return false;
            }
        }
        self.decode_region_with_hint(records, pixels, width, height, stride, corners, qr_subtypes, deadline, admit_until)
    }

    /// Decode a supplied source-pixel quadrilateral, trying geometry refinement under one deadline and admission cutoff.
    pub(crate) fn decode_region(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], deadline: f64, admit_until: f64) -> bool {
        self.decode_region_with_hint(records, pixels, width, height, stride, corners,
            QrSubtypeSet::EMPTY, deadline, admit_until)
    }

    fn decode_region_with_hint(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], source_hint: QrSubtypeSet, deadline: f64, admit_until: f64) -> bool {
        self._reset();
        self.source_hint = source_hint;
        { let __barry_value = admit_until; self.admit_until = __barry_value; };
        self._validate(pixels.clone(), width, height, stride);
        if admit_until != admit_until {
            panic!("{}", "invalid QR source admission".to_string());
        }
        if self.requested_geometry().is_empty() || corners.len() != 8 {
            return false;
        }
        { let __barry_value = true; self.scan_decode = __barry_value; };
        { let __barry_value = 1_i64; self.scan_limit = __barry_value; };
        let mut low_x: f64 = to_f64(&(width));
        let mut low_y: f64 = to_f64(&(height));
        let mut high_x: f64 = 0.0_f64;
        let mut high_y: f64 = 0.0_f64;
        let _i: i64;
        for i in 0_i64..4_i64 {
            let x: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64 * i)]));
            let y: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]));
            if (!f64_isfinite(x)) || (!f64_isfinite(y)) {
                return false;
            }
            low_x = minimum(low_x, x);
            low_y = minimum(low_y, y);
            high_x = maximum(high_x, x);
            high_y = maximum(high_y, y);
        }
        let margin: f64 = (maximum(high_x - low_x, high_y - low_y) * 0.15_f64) + 4.0_f64;
        let left: i64 = maximum(0_i64, to_i64(&(floor(low_x - margin))));
        let top: i64 = maximum(0_i64, to_i64(&(floor(low_y - margin))));
        let right: i64 = minimum(width, to_i64(&(ceil(high_x + margin))));
        let bottom: i64 = minimum(height, to_i64(&(ceil(high_y + margin))));
        if (right <= left) || (bottom <= top) || self._expired(deadline) {
            return false;
        }
        if self.requested_geometry().contains(QrSubtype::MicroQr) {
            let image = GridImage::new(pixels, width, height, stride);
            if self.fit_micro_quad(image, corners, deadline)
                && self._decode_grid(pixels, width, height, stride, deadline) {
                return true;
            }
            if !self.complete {
                return false;
            }
        }
        let mut base: i64 = 0_i64;
        if source_hint.is_empty() && self.empty_region_scope && self.known_count == 0 {
            for i in 0_i64..self.empty_region_count {
                base = 7_i64 * i;
                if (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base)])))) == left) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 1_i64)])))) == top) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 2_i64)])))) == right) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 3_i64)])))) == bottom) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 4_i64)])))) == width) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 5_i64)])))) == height) && (to_i64(&(to_i64(&(self.empty_regions[crate::numeric::checked_scratch_index(base + 6_i64)])))) == stride) {
                    return false;
                }
            }
        }
        if !self._search_source(records, pixels.clone(), width, height, stride, left, top, right, bottom, deadline) {
            if self._expired(deadline) {
                return false;
            }
            return self.decoded;
        }
        if self._expired(deadline) {
            return false;
        }
        let result: bool = self.decoded;
        if (!result) && self.truncated && (self.stop_code == 0_i64) {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 3_i64; self.stop_code = __barry_value; };
        }
        if !result && self.complete && self.stop_code == 0 && source_hint.is_empty() && self.empty_region_scope && self.known_count == 0 && self.empty_region_count < 128 && perf_counter() < deadline {
            base = 7_i64 * self.empty_region_count;
            { let __barry_value = left; let __barry_index = crate::numeric::checked_scratch_index(base); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = top; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = right; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = bottom; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = height; let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.empty_regions[__barry_index] = __barry_value; };
            { let __barry_value = stride; let __barry_index = crate::numeric::checked_scratch_index(base + 6_i64); self.empty_regions[__barry_index] = __barry_value; };
            self.empty_region_count += 1_i64;
        }
        return result;
    }

    /// Generate one projected grid row into shared point scratch at the requested submodule offset.
    pub fn _grid_points(&mut self, row: i64, size: i64, offset: f64, deadline: f64) -> i64 {
        if size < 21 {
            return self.micro_grid_points(row, offset, deadline);
        }
        return { let __barry_arg_2 = size; let __barry_arg_3 = row; let __barry_arg_4 = offset; let __barry_arg_6 = deadline; self.numerics.grid_points(&self.homography, &self.warp, __barry_arg_2, __barry_arg_3, __barry_arg_4, &mut self.points, __barry_arg_6) };
    }

    /// Search observed alignment patterns to add pose controls without replacing the original deadline.
    pub(crate) fn _refine_alignment(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        { let __barry_value = 0_i64; self.control_count = __barry_value; };
        let (centers, count) = crate::qr::matrix::physical::alignment_positions((self.size - 17) / 4);
        if count == 0 {
            return true;
        }
        let mut p: i64;
        for (iy, &cy) in centers[..count].iter().enumerate() {
            for (ix, &cx) in centers[..count].iter().enumerate() {
                if (ix == 0 && (iy == 0 || iy == count - 1)) || (iy == 0 && ix == count - 1) {
                    continue;
                }
                let u = cx as f64 + 0.5;
                let v = cy as f64 + 0.5;
                let mut best: f64 = 10000000000.0_f64;
                let mut best_dx: f64 = 0.0_f64;
                let mut best_dy: f64 = 0.0_f64;
                for batch in 0_i64..2_i64 {
                    let hypotheses: i64 = if batch == 0_i64 { 1_i64 } else { 48_i64 };
                    let mut n: i64 = 0_i64;
                    let mut dx: i64;
                    let mut dy: i64;
                    let mut location: i64;
                    let _px: i64;
                    let _py: i64;
                    let _trial: i64;
                    for trial in 0_i64..hypotheses {
                        location = if batch == 0_i64 { 24_i64 } else { trial };
                        if (batch != 0_i64) && (location >= 24_i64) {
                            location += 1_i64;
                        }
                        dx = ({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) - 3_i64;
                        dy = ({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 3_i64;
                        for py in (-2_i64)..3_i64 {
                            for px in (-2_i64)..3_i64 {
                                { let __barry_value = (u + to_f64(&(px))) + (to_f64(&(dx)) * 0.25_f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); self.points[__barry_index] = __barry_value; };
                                { let __barry_value = (v + to_f64(&(py))) + (to_f64(&(dy)) * 0.25_f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); self.points[__barry_index] = __barry_value; };
                                n += 1_i64;
                            }
                        }
                    }
                    if !{ let __barry_arg_2 = n; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                        { let __barry_value = false; self.complete = __barry_value; };
                        { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                        return false;
                    }
                    if !self._sample(pixels.clone(), width, height, stride, n, deadline) {
                        return false;
                    }
                    for trial in 0_i64..hypotheses {
                        if self._expired(deadline) {
                            return false;
                        }
                        location = if batch == 0_i64 { 24_i64 } else { trial };
                        if (batch != 0_i64) && (location >= 24_i64) {
                            location += 1_i64;
                        }
                        dx = ({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) - 3_i64;
                        dy = ({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 3_i64;
                        let mut error: f64 = 0.0_f64;
                        let mut observed: i64 = 0_i64;
                        for py in (-2_i64)..3_i64 {
                            for px in (-2_i64)..3_i64 {
                                p = (((trial * 25_i64) + ((py + 2_i64) * 5_i64)) + px) + 2_i64;
                                if to_i64(&(self.valid[crate::numeric::checked_scratch_index(p)])) != 0_i64 {
                                    let expected: i64 = to_i64(&((((px).checked_abs().expect("integer abs overflow") == 2_i64) || ((py).checked_abs().expect("integer abs overflow") == 2_i64) || ((px == 0_i64) && (py == 0_i64)))));
                                    let bit: i64 = to_i64(&((to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(p)])))) < self.threshold))) ^ self.polarity;
                                    error += to_f64(&((expected != bit)));
                                    observed += 1_i64;
                                }
                            }
                        }
                        let cost: f64 = ((error as f64) / (to_f64(&(maximum(1_i64, observed))) as f64)) + (to_f64(&(((dx * dx) + (dy * dy)))) * 0.0005_f64);
                        if (observed >= 22_i64) && (cost < best) {
                            best = cost;
                            best_dx = to_f64(&(dx)) * 0.25_f64;
                            best_dy = to_f64(&(dy)) * 0.25_f64;
                        }
                    }
                    if best == 0.0_f64 {
                        break;
                    }
                }
                if best < 0.12_f64 {
                    if self._alignment_crossings(pixels.clone(), width, height, stride, u, v, best_dx, best_dy, deadline) {
                        best_dx = to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(0_i64)]))));
                        best_dy = to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(1_i64)]))));
                    }
                    if !self.complete {
                        return false;
                    }
                }
                p = self.control_count * 5_i64;
                { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(p); self.controls[__barry_index] = __barry_value; };
                { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index(p + 1_i64); self.controls[__barry_index] = __barry_value; };
                { let __barry_value = best_dx; let __barry_index = crate::numeric::checked_scratch_index(p + 2_i64); self.controls[__barry_index] = __barry_value; };
                { let __barry_value = best_dy; let __barry_index = crate::numeric::checked_scratch_index(p + 3_i64); self.controls[__barry_index] = __barry_value; };
                { let __barry_value = best; let __barry_index = crate::numeric::checked_scratch_index(p + 4_i64); self.controls[__barry_index] = __barry_value; };
                self.control_count += 1_i64;
                if best < 0.12_f64 {
                    self._map(u, v);
                    let x: f64 = self.mapped_x;
                    let y: f64 = self.mapped_y;
                    self._map(u + best_dx, v + best_dy);
                    let shift_x: f64 = self.mapped_x - x;
                    let shift_y: f64 = self.mapped_y - y;
                    let gx: i64 = maximum(0_i64, minimum(6_i64, to_i64(&(((((u * 6.0_f64) as f64) / (to_f64(&(self.size)) as f64)) + 0.5_f64)))));
                    let gy: i64 = maximum(0_i64, minimum(6_i64, to_i64(&(((((v * 6.0_f64) as f64) / (to_f64(&(self.size)) as f64)) + 0.5_f64)))));
                    for my in 0_i64..7_i64 {
                        for mx in 0_i64..7_i64 {
                            let distance: f64 = to_f64(&((((mx - gx) * (mx - gx)) + ((my - gy) * (my - gy)))));
                            let weight: f64 = (1.0_f64 as f64) / ((1.0_f64 + (4.0_f64 * distance)) as f64);
                            p = (my * 7_i64) + mx;
                            { let __barry_value = to_f64(&(to_f64(&(self.warp[crate::numeric::checked_scratch_index(2_i64 * p)])))) + (shift_x * weight); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.warp[__barry_index] = __barry_value; };
                            { let __barry_value = to_f64(&(to_f64(&(self.warp[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)])))) + (shift_y * weight); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.warp[__barry_index] = __barry_value; };
                            { let __barry_value = to_f64(&(to_f64(&(self.warp_weight[crate::numeric::checked_scratch_index(p)])))) + weight; let __barry_index = crate::numeric::checked_scratch_index(p); self.warp_weight[__barry_index] = __barry_value; };
                        }
                    }
                }
            }
        }
        p = 0_i64;
        for p in 0_i64..49_i64 {
            if to_f64(&(self.warp_weight[crate::numeric::checked_scratch_index(p)])) > 0.0_f64 {
                { let __barry_value = (to_f64(&(to_f64(&(self.warp[crate::numeric::checked_scratch_index(2_i64 * p)])))) as f64) / (to_f64(&(to_f64(&(self.warp_weight[crate::numeric::checked_scratch_index(p)])))) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.warp[__barry_index] = __barry_value; };
                { let __barry_value = (to_f64(&(to_f64(&(self.warp[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)])))) as f64) / (to_f64(&(to_f64(&(self.warp_weight[crate::numeric::checked_scratch_index(p)])))) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.warp[__barry_index] = __barry_value; };
            }
        }
        for p in 0_i64..49_i64 {
            let grid_x: i64 = { let __barry_left: i64 = p; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let grid_y: i64 = { let __barry_left: i64 = p; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            if ((grid_x <= 1_i64) && (grid_y <= 1_i64)) || ((grid_x >= 5_i64) && (grid_y <= 1_i64)) || ((grid_x <= 1_i64) && (grid_y >= 5_i64)) {
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.warp[__barry_index] = __barry_value; };
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.warp[__barry_index] = __barry_value; };
            }
        }
        return true;
    }

    /// Measure alignment-edge crossings around a module-space center along the supplied direction.
    pub(crate) fn _alignment_crossings(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, u: f64, v: f64, mut dx: f64, mut dy: f64, deadline: f64) -> bool {
        for axis_pass in 0_i64..3_i64 {
            let axis: i64 = axis_pass & 1_i64;
            let _i: i64;
            for i in 0_i64..97_i64 {
                let phase: f64 = (to_f64(&((i - 48_i64))) as f64) / (16.0_f64 as f64);
                { let __barry_value = (u + dx) + (if axis == 0_i64 { phase } else { 0.0_f64 }); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.points[__barry_index] = __barry_value; };
                { let __barry_value = (v + dy) + (if axis == 1_i64 { phase } else { 0.0_f64 }); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.points[__barry_index] = __barry_value; };
            }
            if !{ let __barry_arg_2 = 97_i64; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if !self._sample(pixels.clone(), width, height, stride, 97_i64, deadline) {
                return false;
            }
            for i in 0_i64..97_i64 {
                if to_i64(&(self.valid[crate::numeric::checked_scratch_index(i)])) != 0_i64 {
                    { let __barry_value = to_i64(&((to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i)])))) < self.threshold))) ^ self.polarity; let __barry_index = crate::numeric::checked_scratch_index(i); self.valid[__barry_index] = __barry_value; };
                } else {
                    { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.valid[__barry_index] = __barry_value; };
                }
            }
            if to_i64(&(self.valid[crate::numeric::checked_scratch_index(48_i64)])) != 1_i64 {
                return false;
            }
            let mut left: i64 = 48_i64;
            let mut right: i64 = 48_i64;
            while (left >= 0_i64) && (to_i64(&(self.valid[crate::numeric::checked_scratch_index(left)])) == 1_i64) {
                left -= 1_i64;
            }
            while (right < 97_i64) && (to_i64(&(self.valid[crate::numeric::checked_scratch_index(right)])) == 1_i64) {
                right += 1_i64;
            }
            if (left < 0_i64) || (right >= 97_i64) || (to_i64(&(self.valid[crate::numeric::checked_scratch_index(left)])) != 0_i64) || (to_i64(&(self.valid[crate::numeric::checked_scratch_index(right)])) != 0_i64) {
                return false;
            }
            let mut outer_left: i64 = left;
            let mut outer_right: i64 = right;
            while (outer_left >= 0_i64) && (to_i64(&(self.valid[crate::numeric::checked_scratch_index(outer_left)])) == 0_i64) {
                outer_left -= 1_i64;
            }
            while (outer_right < 97_i64) && (to_i64(&(self.valid[crate::numeric::checked_scratch_index(outer_right)])) == 0_i64) {
                outer_right += 1_i64;
            }
            if (outer_left < 0_i64) || (outer_right >= 97_i64) || (to_i64(&(self.valid[crate::numeric::checked_scratch_index(outer_left)])) != 1_i64) || (to_i64(&(self.valid[crate::numeric::checked_scratch_index(outer_right)])) != 1_i64) {
                return false;
            }
            let a: i64 = left - outer_left;
            let b: i64 = (right - left) - 1_i64;
            let c: i64 = outer_right - right;
            let span: f64 = to_f64(&(((a + b) + c)));
            if (((((((to_f64(&(a)) * 3.0_f64) as f64) / (span as f64)) - 1.0_f64)).abs()) > 0.38_f64) || (((((((to_f64(&(b)) * 3.0_f64) as f64) / (span as f64)) - 1.0_f64)).abs()) > 0.38_f64) || (((((((to_f64(&(c)) * 3.0_f64) as f64) / (span as f64)) - 1.0_f64)).abs()) > 0.38_f64) || ((((((span as f64) / (48.0_f64 as f64)) - 1.0_f64)).abs()) > 0.38_f64) {
                return false;
            }
            let mut light: f64 = 0.0_f64;
            let mut dark: f64 = 0.0_f64;
            for i in (outer_left + 1_i64)..outer_right {
                if (i > left) && (i < right) {
                    dark += to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i)]))));
                } else {
                    light += to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i)]))));
                }
            }
            let mut contrast: f64 = ((light as f64) / (to_f64(&((a + c))) as f64)) - ((dark as f64) / (to_f64(&(b)) as f64));
            if self.polarity != 0_i64 {
                contrast = -contrast;
            }
            if contrast < 24.0_f64 {
                return false;
            }
            let mut low: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(left)]))));
            let mut high: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(left + 1_i64)]))));
            let left_edge: f64 = to_f64(&(left)) + (((self.threshold - low) as f64) / ((high - low) as f64));
            low = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(right - 1_i64)]))));
            high = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(right)]))));
            let right_edge: f64 = to_f64(&((right - 1_i64))) + (((self.threshold - low) as f64) / ((high - low) as f64));
            let shift: f64 = ((((left_edge + right_edge) * 0.5_f64) - 48.0_f64) as f64) / (16.0_f64 as f64);
            if axis == 0_i64 {
                dx += shift;
            } else {
                dy += shift;
            }
        }
        { let __barry_value = dx; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.line_metadata[__barry_index] = __barry_value; };
        { let __barry_value = dy; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.line_metadata[__barry_index] = __barry_value; };
        return true;
    }

    /// Gather alignment-derived controls and refine the displacement model when enough image evidence exists.
    pub(crate) fn _refine_curvature(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        let observations: i64 = self.control_count;
        { let __barry_value = 0_i64; self.control_count = __barry_value; };
        for i in 0_i64..observations {
            let mut p: i64 = i * 5_i64;
            let u: f64 = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(p)]))));
            let v: f64 = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(p + 1_i64)]))));
            let mut dx: f64 = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(p + 2_i64)]))));
            let mut dy: f64 = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(p + 3_i64)]))));
            let mut best: f64 = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(p + 4_i64)]))));
            if best >= 0.12_f64 {
                for stage in 0_i64..2_i64 {
                    let spacing: f64 = if stage == 0_i64 { 1.0_f64 } else { 0.25_f64 };
                    let base_x: f64 = if stage == 0_i64 { 0.0_f64 } else { dx };
                    let base_y: f64 = if stage == 0_i64 { 0.0_f64 } else { dy };
                    let mut n: i64 = 0_i64;
                    let mut location: i64;
                    let _px: i64;
                    let _py: i64;
                    let mut sx: f64;
                    let mut sy: f64;
                    let _trial: i64;
                    for trial in 0_i64..49_i64 {
                        location = if trial == 0_i64 { 24_i64 } else { trial - 1_i64 };
                        if (trial > 0_i64) && (location >= 24_i64) {
                            location += 1_i64;
                        }
                        sx = base_x + (to_f64(&((({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) - 3_i64))) * spacing);
                        sy = base_y + (to_f64(&((({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 3_i64))) * spacing);
                        for py in (-2_i64)..3_i64 {
                            for px in (-2_i64)..3_i64 {
                                { let __barry_value = (u + to_f64(&(px))) + sx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); self.points[__barry_index] = __barry_value; };
                                { let __barry_value = (v + to_f64(&(py))) + sy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); self.points[__barry_index] = __barry_value; };
                                n += 1_i64;
                            }
                        }
                    }
                    if !{ let __barry_arg_2 = n; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                        { let __barry_value = false; self.complete = __barry_value; };
                        { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                        return false;
                    }
                    if !self._sample(pixels.clone(), width, height, stride, n, deadline) {
                        return false;
                    }
                    for trial in 0_i64..49_i64 {
                        location = if trial == 0_i64 { 24_i64 } else { trial - 1_i64 };
                        if (trial > 0_i64) && (location >= 24_i64) {
                            location += 1_i64;
                        }
                        sx = base_x + (to_f64(&((({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) - 3_i64))) * spacing);
                        sy = base_y + (to_f64(&((({ let __barry_left: i64 = location; let __barry_right: i64 = 7_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - 3_i64))) * spacing);
                        let mut errors: i64 = 0_i64;
                        let mut observed: i64 = 0_i64;
                        for py in (-2_i64)..3_i64 {
                            for px in (-2_i64)..3_i64 {
                                p = (((trial * 25_i64) + ((py + 2_i64) * 5_i64)) + px) + 2_i64;
                                if to_i64(&(self.valid[crate::numeric::checked_scratch_index(p)])) != 0_i64 {
                                    let expected: i64 = to_i64(&((((px).checked_abs().expect("integer abs overflow") == 2_i64) || ((py).checked_abs().expect("integer abs overflow") == 2_i64) || ((px == 0_i64) && (py == 0_i64)))));
                                    let bit: i64 = to_i64(&((to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(p)])))) < self.threshold))) ^ self.polarity;
                                    errors += to_i64(&((expected != bit)));
                                    observed += 1_i64;
                                }
                            }
                        }
                        let cost: f64 = ((to_f64(&(errors)) as f64) / (to_f64(&(maximum(1_i64, observed))) as f64)) + (((sx * sx) + (sy * sy)) * 0.008_f64);
                        if (observed >= 22_i64) && (cost < best) {
                            best = cost;
                            dx = sx;
                            dy = sy;
                        }
                    }
                    if best == 0.0_f64 {
                        break;
                    }
                }
            }
            if (best < 0.12_f64) && self._alignment_crossings(pixels.clone(), width, height, stride, u, v, dx, dy, deadline) {
                self._map(u, v);
                let x: f64 = self.mapped_x;
                let y: f64 = self.mapped_y;
                self._map(u + to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(0_i64)])))), v + to_f64(&(to_f64(&(self.line_metadata[crate::numeric::checked_scratch_index(1_i64)])))));
                self._control(u, v, self.mapped_x - x, self.mapped_y - y);
            }
            if !self.complete {
                return false;
            }
        }
        if self.control_count == 0_i64 {
            return false;
        }
        self._control(3.5_f64, 3.5_f64, 0.0_f64, 0.0_f64);
        self._control(to_f64(&(self.size)) - 3.5_f64, 3.5_f64, 0.0_f64, 0.0_f64);
        self._control(3.5_f64, to_f64(&(self.size)) - 3.5_f64, 0.0_f64, 0.0_f64);
        return self._fit_curvature(deadline);
    }

    /// Fit the displacement model from current controls using bounded equation scratch and the original deadline.
    pub fn _fit_curvature(&mut self, deadline: f64) -> bool {
        let count: i64 = self.control_count;
        let dimension: i64 = count + 3_i64;
        let columns: i64 = dimension + 2_i64;
        let locations: i64 = 2_i64 * dimension;
        let _i: i64;
        for i in 0_i64..count {
            { let __barry_value = (to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index(4_i64 * i)])))) as f64) / (to_f64(&(self.size)) as f64); let __barry_index = crate::numeric::checked_scratch_index(locations + (2_i64 * i)); self.values[__barry_index] = __barry_value; };
            { let __barry_value = (to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((4_i64 * i) + 1_i64)])))) as f64) / (to_f64(&(self.size)) as f64); let __barry_index = crate::numeric::checked_scratch_index((locations + (2_i64 * i)) + 1_i64); self.values[__barry_index] = __barry_value; };
        }
        for i in 0_i64..(dimension * columns) {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.points[__barry_index] = __barry_value; };
        }
        let mut distance: f64;
        let mut du: f64;
        let mut dv: f64;
        let _j: i64;
        let mut u: f64;
        let mut v: f64;
        for i in 0_i64..count {
            if self._expired(deadline) {
                return false;
            }
            u = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(locations + (2_i64 * i))]))));
            v = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((locations + (2_i64 * i)) + 1_i64)]))));
            for j in 0_i64..count {
                du = u - to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(locations + (2_i64 * j))]))));
                dv = v - to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((locations + (2_i64 * j)) + 1_i64)]))));
                distance = (du * du) + (dv * dv);
                { let __barry_value = to_f64(&((if distance > 0.0_f64 { distance * log(distance) } else { 0.0_f64 }))); let __barry_index = crate::numeric::checked_scratch_index((i * columns) + j); self.points[__barry_index] = __barry_value; };
            }
            { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index((i * columns) + count); self.points[__barry_index] = __barry_value; };
            { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(((i * columns) + count) + 1_i64); self.points[__barry_index] = __barry_value; };
            { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index(((i * columns) + count) + 2_i64); self.points[__barry_index] = __barry_value; };
            { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index((count * columns) + i); self.points[__barry_index] = __barry_value; };
            { let __barry_value = u; let __barry_index = crate::numeric::checked_scratch_index(((count + 1_i64) * columns) + i); self.points[__barry_index] = __barry_value; };
            { let __barry_value = v; let __barry_index = crate::numeric::checked_scratch_index(((count + 2_i64) * columns) + i); self.points[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((4_i64 * i) + 2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((i * columns) + dimension); self.points[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.controls[crate::numeric::checked_scratch_index((4_i64 * i) + 3_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(((i * columns) + dimension) + 1_i64); self.points[__barry_index] = __barry_value; };
        }
        for column in 0_i64..dimension {
            if self._expired(deadline) {
                return false;
            }
            let mut pivot: i64 = column;
            let mut largest: f64 = to_f64(&((to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((column * columns) + column)]))))).abs()));
            let _row: i64;
            for row in (column + 1_i64)..dimension {
                let candidate: f64 = to_f64(&((to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((row * columns) + column)]))))).abs()));
                if candidate > largest {
                    largest = candidate;
                    pivot = row;
                }
            }
            if largest < 1e-12_f64 {
                return false;
            }
            if pivot != column {
                for j in column..columns {
                    let temporary: f64 = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((column * columns) + j)]))));
                    { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((pivot * columns) + j)])))); let __barry_index = crate::numeric::checked_scratch_index((column * columns) + j); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = temporary; let __barry_index = crate::numeric::checked_scratch_index((pivot * columns) + j); self.points[__barry_index] = __barry_value; };
                }
            }
            let divisor: f64 = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((column * columns) + column)]))));
            for j in column..columns {
                { let __barry_value = (to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((column * columns) + j)])))) as f64) / (divisor as f64); let __barry_index = crate::numeric::checked_scratch_index((column * columns) + j); self.points[__barry_index] = __barry_value; };
            }
            for row in 0_i64..dimension {
                if row != column {
                    let factor: f64 = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((row * columns) + column)]))));
                    if factor != 0.0_f64 {
                        for j in column..columns {
                            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((row * columns) + j)])))) - (factor * to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((column * columns) + j)]))))); let __barry_index = crate::numeric::checked_scratch_index((row * columns) + j); self.points[__barry_index] = __barry_value; };
                        }
                    }
                }
            }
        }
        for i in 0_i64..dimension {
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((i * columns) + dimension)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.values[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index(((i * columns) + dimension) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.values[__barry_index] = __barry_value; };
        }
        for y in 0_i64..7_i64 {
            if self._expired(deadline) {
                return false;
            }
            for x in 0_i64..7_i64 {
                u = (to_f64(&(x)) as f64) / (6.0_f64 as f64);
                v = (to_f64(&(y)) as f64) / (6.0_f64 as f64);
                let mut dx: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * count)])))) + (u * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * (count + 1_i64))])))))) + (v * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * (count + 2_i64))])))));
                let mut dy: f64 = (to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * count) + 1_i64)])))) + (u * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * (count + 1_i64)) + 1_i64)])))))) + (v * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * (count + 2_i64)) + 1_i64)])))));
                for j in 0_i64..count {
                    du = u - to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(locations + (2_i64 * j))]))));
                    dv = v - to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((locations + (2_i64 * j)) + 1_i64)]))));
                    distance = (du * du) + (dv * dv);
                    let kernel: f64 = if distance > 0.0_f64 { distance * log(distance) } else { 0.0_f64 };
                    dx += kernel * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * j)]))));
                    dy += kernel * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)]))));
                }
                if (!f64_isfinite(dx)) || (!f64_isfinite(dy)) {
                    return false;
                }
                { let __barry_value = dx; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * ((y * 7_i64) + x)); self.warp[__barry_index] = __barry_value; };
                { let __barry_value = dy; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * ((y * 7_i64) + x)) + 1_i64); self.warp[__barry_index] = __barry_value; };
            }
        }
        return true;
    }

    /// Decode the sampled module matrix and publish retained text/metadata only after matrix validation succeeds.
    pub(crate) fn _decode_grid(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        let _i: i64;
        for i in 0_i64..98_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.warp[__barry_index] = __barry_value; };
        }
        for i in 0_i64..49_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.warp_weight[__barry_index] = __barry_value; };
        }
        let allowed = geometry::intersection(self.requested_geometry(), self.geometry_subtypes);
        if allowed.is_empty() {
            return false;
        }
        self.decoder.set_subtypes(allowed);
        if !allowed.contains(QrSubtype::Model2) {
            return self._read_grid(pixels, width, height, stride, deadline);
        }
        if allowed.contains(QrSubtype::Model1)
            && self._read_grid(pixels, width, height, stride, deadline) {
            return true;
        }
        if !self.complete {
            return false;
        }
        if !self._refine_alignment(pixels.clone(), width, height, stride, deadline) {
            return false;
        }
        if self._read_grid(pixels.clone(), width, height, stride, deadline) {
            return true;
        }
        if (!self.complete) || (!self._source_admitted(deadline)) {
            return false;
        }
        if !self._refine_curvature(pixels.clone(), width, height, stride, deadline) {
            return false;
        }
        return self._read_grid(pixels.clone(), width, height, stride, deadline);
    }

    /// Sample projected cells, compute local thresholds and classify modules into the reusable matrix.
    pub(crate) fn _read_grid(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        for y in 0_i64..self.size {
            let n: i64 = self._grid_points(y, self.size, 0.2_f64, deadline);
            if n < 0_i64 {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if !self._sample(pixels.clone(), width, height, stride, n, deadline) {
                return false;
            }
            if !{ let __barry_arg_2 = self.size; let __barry_arg_5 = y * self.size; let __barry_arg_6 = deadline; self.numerics.sample_means(&self.values, &self.valid, __barry_arg_2, &mut self.gray, &mut self.evidence, __barry_arg_5, __barry_arg_6) } {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
        }
        if !{ let __barry_arg_2 = self.size; let __barry_arg_3 = self.size; let __barry_arg_5 = deadline; self.numerics.grid_thresholds(&self.gray, &self.evidence, __barry_arg_2, __barry_arg_3, &mut self.thresholds, __barry_arg_5) } {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        for attempt in 0_i64..3_i64 {
            let bias: f64 = to_f64(&((attempt - 1_i64))) * 0.08_f64;
            if ({ let __barry_arg_2 = self.size; let __barry_arg_3 = self.size; let __barry_arg_5 = bias; let __barry_arg_6 = self.threshold; let __barry_arg_7 = self.contrast; let __barry_arg_8 = false; let __barry_arg_10 = deadline; self.numerics.grid_bits(&self.gray, &self.evidence, __barry_arg_2, __barry_arg_3, &self.thresholds, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.matrix, __barry_arg_10) } < 0_i64) {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
            if self._expired(deadline) {
                return false;
            }
            if { let __barry_arg_1 = self.size; let __barry_arg_2 = deadline; self.decoder.decode_matrix(&self.matrix, __barry_arg_1, __barry_arg_2) } {
                if self._expired(deadline) {
                    return false;
                }
                let text: String = self.numerics.utf8_text(&self.decoder.utf8, self.decoder.utf8_length);
                if self._expired(deadline) {
                    return false;
                }
                let subtype = QrSubtype::from_id(self.decoder.subtype as u8)
                    .expect("accepted matrix without a QR subtype");
                if !self.geometry_subtypes.contains(subtype) || !self.subtypes.contains(subtype) {
                    return false;
                }
                self.qr_size = self.size;
                self.qr_subtype = self.decoder.subtype;
                { let __barry_value = text; self.text = __barry_value; };
                for i in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(self.proposal[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
                }
                { let __barry_value = maximum(0.0_f64, self.source_error); self.fit_error = __barry_value; };
                return true;
            }
            if !self.decoder.complete.clone() {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return false;
            }
        }
        return false;
    }

    /// Test a versioned QR body's source association with optional displacement, not just corner overlap.
    pub(crate) fn source_matches(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], body: &[f64], identity: QrSourceIdentity, warp: &[f64], warp_offset: i64, deadline: f64) -> bool {
        let Some(subtype) = valid_identity(identity) else { return false };
        if !self.subtypes.contains(subtype) {
            return false;
        }
        let size = identity.size;
        let warp_offset = identity.association_warp_offset(warp_offset);
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        self._validate(pixels.clone(), width, height, stride);
        let status: i64 = { let __barry_arg_0 = &mut self.numerics; let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_7 = size; let __barry_arg_8 = size; let __barry_arg_10 = warp_offset; let __barry_arg_11 = true; let __barry_arg_12 = false; let __barry_arg_18 = deadline; barry_core__qr_source_matches_lattice(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, &*corners, &*body, __barry_arg_7, __barry_arg_8, &*warp, __barry_arg_10, __barry_arg_11, __barry_arg_12, &mut self.association_homography, &mut self.points, &mut self.values, &mut self.valid, &mut self.line_metadata, __barry_arg_18) };
        if status < 0_i64 {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
        }
        return status == 1_i64;
    }

    /// Test source association for explicit rows/columns with optional axis evidence.
    pub(crate) fn source_matches_grid(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], body: &[f64], rows: i64, columns: i64, require_axes: bool, deadline: f64) -> bool {
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        if (rows < 1_i64) || (rows > 177_i64) || (columns < 1_i64) || (columns > 177_i64) {
            return false;
        }
        let mut orientations: i64 = 1_i64;
        if rows != columns {
            orientations = 2_i64;
        }
        let _orientation: i64 = 0_i64;
        for orientation in 0_i64..orientations {
            let mut grid_rows: i64 = rows;
            let mut grid_columns: i64 = columns;
            if orientation == 1_i64 {
                grid_rows = columns;
                grid_columns = rows;
            }
            self._validate(pixels.clone(), width, height, stride);
            let status: i64 = { let __barry_arg_0 = &mut self.numerics; let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_7 = grid_rows; let __barry_arg_8 = grid_columns; let __barry_arg_10 = -1_i64; let __barry_arg_11 = true; let __barry_arg_12 = require_axes; let __barry_arg_18 = deadline; barry_core__qr_source_matches_lattice(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, &*corners, &*body, __barry_arg_7, __barry_arg_8, &self.warp, __barry_arg_10, __barry_arg_11, __barry_arg_12, &mut self.association_homography, &mut self.points, &mut self.values, &mut self.valid, &mut self.line_metadata, __barry_arg_18) };
            if status < 0_i64 {
                { let __barry_value = false; self.complete = __barry_value; };
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            }
            if (status == 1_i64) && (perf_counter() < deadline) {
                return true;
            }
        }
        return false;
    }

    /// Classify supplied source-pixel region geometry from observed lattice/frame evidence under the original deadline.
    pub(crate) fn classify_region(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], deadline: f64) -> i64 {
        self._validate(pixels.clone(), width, height, stride);
        if self.closed {
            panic!("{}", "QR frontend is closed".to_string());
        }
        let mut xx: f64 = 0.0_f64;
        let mut xy: f64 = 0.0_f64;
        let mut yy: f64 = 0.0_f64;
        let mut observed: i64 = 0_i64;
        for row in 0_i64..16_i64 {
            if self._expired(deadline) {
                return 0_i64;
            }
            let v: f64 = ((to_f64(&(row)) + 0.5_f64) as f64) / (16.0_f64 as f64);
            let lx: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(0_i64)])) + (v * (to_f64(&(corners[crate::numeric::checked_scratch_index(6_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(0_i64)]))));
            let ly: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(1_i64)])) + (v * (to_f64(&(corners[crate::numeric::checked_scratch_index(7_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(1_i64)]))));
            let rx: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64)])) + (v * (to_f64(&(corners[crate::numeric::checked_scratch_index(4_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(2_i64)]))));
            let ry: f64 = to_f64(&(corners[crate::numeric::checked_scratch_index(3_i64)])) + (v * (to_f64(&(corners[crate::numeric::checked_scratch_index(5_i64)])) - to_f64(&(corners[crate::numeric::checked_scratch_index(3_i64)]))));
            for column in 0_i64..16_i64 {
                let u: f64 = ((to_f64(&(column)) + 0.5_f64) as f64) / (16.0_f64 as f64);
                let sx: f64 = lx + (u * (rx - lx));
                let sy: f64 = ly + (u * (ry - ly));
                if (!f64_isfinite(sx)) || (!f64_isfinite(sy)) || (sx < 1.0_f64) || (sy < 1.0_f64) || (sx >= to_f64(&((width - 1_i64)))) || (sy >= to_f64(&((height - 1_i64)))) {
                    continue;
                }
                let x: i64 = to_i64(&(sx));
                let y: i64 = to_i64(&(sy));
                let p: i64 = (y * stride) + x;
                let nw: f64 = to_f64(&(pixels.get((p - stride) - 1_i64)));
                let ne: f64 = to_f64(&(pixels.get((p - stride) + 1_i64)));
                let sw: f64 = to_f64(&(pixels.get((p + stride) - 1_i64)));
                let se: f64 = to_f64(&(pixels.get((p + stride) + 1_i64)));
                let gx: f64 = (((((ne + (2.0_f64 * to_f64(&(pixels.get(p + 1_i64))))) + se) - nw) - (2.0_f64 * to_f64(&(pixels.get(p - 1_i64))))) - sw) * 0.25_f64;
                let gy: f64 = (((((sw + (2.0_f64 * to_f64(&(pixels.get(p + stride))))) + se) - nw) - (2.0_f64 * to_f64(&(pixels.get(p - stride))))) - ne) * 0.25_f64;
                xx += gx * gx;
                xy += gx * gy;
                yy += gy * gy;
                observed += 1_i64;
            }
        }
        if self._expired(deadline) || (observed < 100_i64) || ((xx + yy) < 1000.0_f64) {
            return 0_i64;
        }
        let difference: f64 = xx - yy;
        let cross: f64 = 2.0_f64 * xy;
        let coherence: f64 = (sqrt((difference * difference) + (cross * cross)) as f64) / ((xx + yy) as f64);
        if coherence <= 0.5_f64 {
            return 2_i64;
        }
        if coherence >= 0.8_f64 {
            return 1_i64;
        }
        return 0_i64;
    }

    /// Close the backend and invalidate reusable output; this does not transfer any buffer to a caller.
    pub fn close(&mut self) {
        self.clear_known_sources();
        { let __barry_value = 0_i64; self.empty_region_count = __barry_value; };
        { let __barry_value = false; self.empty_region_scope = __barry_value; };
        self.numerics.close();
        self.decoder.close();
        for i in 0_i64..8_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
        }
        { let __barry_value = "".to_string(); self.text = __barry_value; };
        self.qr_size = 0;
        self.qr_subtype = 0;
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = 0_i64; self.finder_count = __barry_value; };
        { let __barry_value = 2_i64; self.cut_axis = __barry_value; };
        { let __barry_value = 0_i64; self.cut_lines = __barry_value; };
        { let __barry_value = 0_i64; self.cut_index = __barry_value; };
        { let __barry_value = true; self.source_done = __barry_value; };
        { let __barry_value = true; self.closed = __barry_value; };
    }
}
