// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Internal localization proposals and geometry shared with decoders.

use std::cell::RefCell;
use crate::numeric::{ceil, f64_atan2, f64_isfinite, floor, maximum, minimum, to_f64, to_i64};

/// Pool-retained localization proposal with fitted geometry and decoder admission hints.
#[derive(Debug)]
pub struct ProposalRegion {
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
    /// Proposal orientation in radians modulo pi.
    pub angle: f64,
    /// Proposal ranking score; not a calibrated probability contract.
    pub score: f64,
    /// Proposal quality statistic used by later selection.
    pub quality: f64,
    /// Internal matrix-family hint, interpreted by matrix admission.
    pub matrix_family: i64,
    /// Hinted matrix row count in modules.
    pub matrix_rows: i64,
    /// Hinted matrix column count in modules.
    pub matrix_columns: i64,
    /// Matrix size hint retained for frontend admission.
    pub matrix_size: i64,
    /// Possible QR physical models supported by source evidence; empty on generic proposals.
    pub(crate) qr_subtypes: crate::QrSubtypeSet,
    /// Internal source-origin tag for matrix recovery.
    pub matrix_origin: i64,
    /// Internal matrix intensity-polarity hint.
    pub matrix_polarity: i64,
    /// Matrix binarization threshold in grayscale intensity units.
    pub matrix_threshold: f64,
    /// Matrix contrast estimate in grayscale intensity units.
    pub matrix_contrast: f64,
    /// Matrix geometric/error hint retained for admission.
    pub matrix_error: f64,
}

impl ProposalRegion {
    /// Allocate eight corner coordinates and initialize proposal/matrix hints to their constructor sentinels.
    pub fn new() -> Self {
        Self {
            corners: crate::buffers::filled_f64(0., 8),
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
            angle: 0.,
            score: 0.,
            quality: 0.,
            matrix_family: 0,
            matrix_rows: 0,
            matrix_columns: 0,
            matrix_size: 0,
            qr_subtypes: crate::QrSubtypeSet::EMPTY,
            matrix_origin: 0,
            matrix_polarity: 0,
            matrix_threshold: 127.5,
            matrix_contrast: 255.,
            matrix_error: 0.,
        }
    }
}

/// Copy proposal geometry and metadata between distinct RefCell-backed region slots.
pub fn proposal_copy(destination: &RefCell<ProposalRegion>, source: &RefCell<ProposalRegion>) {
    for i in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(source.borrow().corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); destination.borrow_mut().corners[__barry_index] = __barry_value; };
    }
    { let __barry_value = source.borrow().left.clone(); destination.borrow_mut().left = __barry_value; };
    { let __barry_value = source.borrow().top.clone(); destination.borrow_mut().top = __barry_value; };
    { let __barry_value = source.borrow().right.clone(); destination.borrow_mut().right = __barry_value; };
    { let __barry_value = source.borrow().bottom.clone(); destination.borrow_mut().bottom = __barry_value; };
    { let __barry_value = source.borrow().angle.clone(); destination.borrow_mut().angle = __barry_value; };
    { let __barry_value = source.borrow().score.clone(); destination.borrow_mut().score = __barry_value; };
    { let __barry_value = source.borrow().quality.clone(); destination.borrow_mut().quality = __barry_value; };
    { let __barry_value = source.borrow().matrix_family.clone(); destination.borrow_mut().matrix_family = __barry_value; };
    { let __barry_value = source.borrow().matrix_rows.clone(); destination.borrow_mut().matrix_rows = __barry_value; };
    { let __barry_value = source.borrow().matrix_columns.clone(); destination.borrow_mut().matrix_columns = __barry_value; };
    { let __barry_value = source.borrow().matrix_size.clone(); destination.borrow_mut().matrix_size = __barry_value; };
    let qr_subtypes = source.borrow().qr_subtypes;
    destination.borrow_mut().qr_subtypes = qr_subtypes;
    { let __barry_value = source.borrow().matrix_origin.clone(); destination.borrow_mut().matrix_origin = __barry_value; };
    { let __barry_value = source.borrow().matrix_polarity.clone(); destination.borrow_mut().matrix_polarity = __barry_value; };
    { let __barry_value = source.borrow().matrix_threshold.clone(); destination.borrow_mut().matrix_threshold = __barry_value; };
    { let __barry_value = source.borrow().matrix_contrast.clone(); destination.borrow_mut().matrix_contrast = __barry_value; };
    { let __barry_value = source.borrow().matrix_error.clone(); destination.borrow_mut().matrix_error = __barry_value; };
}

/// Reset matrix-specific proposal hints without replacing the geometric region.
pub fn proposal_clear_matrix(region: &RefCell<ProposalRegion>) {
    { let __barry_value = 0_i64; region.borrow_mut().matrix_family = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_rows = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_columns = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_size = __barry_value; };
    region.borrow_mut().qr_subtypes = crate::QrSubtypeSet::EMPTY;
    { let __barry_value = 0_i64; region.borrow_mut().matrix_origin = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_polarity = __barry_value; };
    { let __barry_value = 127.5_f64; region.borrow_mut().matrix_threshold = __barry_value; };
    { let __barry_value = 255.0_f64; region.borrow_mut().matrix_contrast = __barry_value; };
    { let __barry_value = 0.0_f64; region.borrow_mut().matrix_error = __barry_value; };
}

/// Round a finite coordinate to nearest integer with ties to even, using floor parity.
pub fn proposal_round(value: f64) -> i64 {
    let mut low = to_i64(&(floor(value)));
    let fraction = value - to_f64(&(low));
    if (fraction > 0.5_f64) || ((fraction == 0.5_f64) && (({ let __barry_left: i64 = low; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64)) {
        low += 1_i64;
    }
    return low;
}

/// Return absolute polygon area from count interleaved x/y vertices via the shoelace sum.
pub fn proposal_area(points: &[f64], count: i64) -> f64 {
    let mut area = 0.0_f64;
    if count >= 3_i64 {
        for i in 1_i64..(count - 1_i64) {
            area += ((to_f64(&(points[crate::numeric::checked_scratch_index(i * 2_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(0_i64)]))) * (to_f64(&(points[crate::numeric::checked_scratch_index(((i + 1_i64) * 2_i64) + 1_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(1_i64)])))) - ((to_f64(&(points[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(1_i64)]))) * (to_f64(&(points[crate::numeric::checked_scratch_index((i + 1_i64) * 2_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(0_i64)]))));
        }
    }
    if area < 0.0_f64 {
        area = -area;
    }
    return area * 0.5_f64;
}

/// Clip two four-corner polygons using two caller-provided scratch banks and return their overlap area.
pub fn proposal_intersection_area(a: &[f64], b: &[f64], first: &mut [f64], second: &mut [f64]) -> f64 {
    let _i: i64;
    for i in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(a[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); first[__barry_index] = __barry_value; };
    }
    let mut count = 4_i64;
    for edge in 0_i64..4_i64 {
        if count == 0_i64 {
            return 0.0_f64;
        }
        let j = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let ax = to_f64(&(b[crate::numeric::checked_scratch_index(edge * 2_i64)]));
        let ay = to_f64(&(b[crate::numeric::checked_scratch_index((edge * 2_i64) + 1_i64)]));
        let dx = to_f64(&(b[crate::numeric::checked_scratch_index(j * 2_i64)])) - ax;
        let dy = to_f64(&(b[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - ay;
        let mut out = 0_i64;
        let mut px = to_f64(&(first[crate::numeric::checked_scratch_index((count - 1_i64) * 2_i64)]));
        let mut py = to_f64(&(first[crate::numeric::checked_scratch_index(((count - 1_i64) * 2_i64) + 1_i64)]));
        let mut pd = (dx * (py - ay)) - (dy * (px - ax));
        for i in 0_i64..count {
            let cx = to_f64(&(first[crate::numeric::checked_scratch_index(i * 2_i64)]));
            let cy = to_f64(&(first[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
            let cd = (dx * (cy - ay)) - (dy * (cx - ax));
            if ((pd < 0.0_f64) && (cd > 0.0_f64)) || ((cd < 0.0_f64) && (pd > 0.0_f64)) {
                let t = (pd as f64) / ((pd - cd) as f64);
                { let __barry_value = px + (t * (cx - px)); let __barry_index = crate::numeric::checked_scratch_index(out * 2_i64); second[__barry_index] = __barry_value; };
                { let __barry_value = py + (t * (cy - py)); let __barry_index = crate::numeric::checked_scratch_index((out * 2_i64) + 1_i64); second[__barry_index] = __barry_value; };
                out += 1_i64;
            }
            if cd >= 0.0_f64 {
                { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(out * 2_i64); second[__barry_index] = __barry_value; };
                { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((out * 2_i64) + 1_i64); second[__barry_index] = __barry_value; };
                out += 1_i64;
            }
            px = cx;
            py = cy;
            pd = cd;
        }
        count = out;
        for i in 0_i64..(count * 2_i64) {
            { let __barry_value = to_f64(&(second[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); first[__barry_index] = __barry_value; };
        }
    }
    return { let __barry_arg_1 = count; proposal_area(&*first, __barry_arg_1) };
}

/// Compute proposal polygon intersection over union using retained clipping scratch.
pub fn proposal_iou(a: &RefCell<ProposalRegion>, b: &RefCell<ProposalRegion>, first: &mut [f64], second: &mut [f64]) -> f64 {
    let mut intersection = { let __barry_guard_0 = a.borrow(); let __barry_owner_0 = &*__barry_guard_0; let __barry_guard_1 = b.borrow(); let __barry_owner_1 = &*__barry_guard_1; proposal_intersection_area(&__barry_owner_0.corners, &__barry_owner_1.corners, &mut *first, &mut *second) };
    if intersection <= 0.0_f64 {
        return 0.0_f64;
    }
    let aa = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = a.borrow(); let __barry_owner_0 = &*__barry_guard_0; proposal_area(&__barry_owner_0.corners, __barry_arg_1) };
    let ab = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = b.borrow(); let __barry_owner_0 = &*__barry_guard_0; proposal_area(&__barry_owner_0.corners, __barry_arg_1) };
    intersection = minimum(intersection, minimum(aa, ab));
    let union = (aa + ab) - intersection;
    if union <= 0.0_f64 {
        return 0.0_f64;
    }
    return (intersection as f64) / (union as f64);
}

/// Validate the winding of an image-pixel quadrilateral and clip its integer bounds.
/// Returns false for rejected geometry; callers must not publish a rejected region.
pub fn proposal_finalize(region: &RefCell<ProposalRegion>, raw: &[f64], width: i64, height: i64, clockwise_only: bool) -> bool {
    proposal_clear_matrix(region);
    let mut positive = true;
    let mut negative = true;
    let mut signed = 0.0_f64;
    let _i: i64;
    let mut j: i64;
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let k = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        for axis in 0_i64..2_i64 {
            if !f64_isfinite(to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + axis)]))) {
                return false;
            }
        }
        let cross = ((to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)]))) * (to_f64(&(raw[crate::numeric::checked_scratch_index((k * 2_i64) + 1_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])))) - ((to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]))) * (to_f64(&(raw[crate::numeric::checked_scratch_index(k * 2_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)]))));
        positive = positive && (cross > 0.0_f64);
        negative = negative && (cross < 0.0_f64);
        signed += (to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)])) * to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)]))) - (to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)])) * to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])));
    }
    if (!positive) && (clockwise_only || (!negative)) {
        return false;
    }
    let mut first = 0_i64;
    for i in 1_i64..4_i64 {
        if (to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) < to_f64(&(raw[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))) || ((to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) == to_f64(&(raw[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))) && (to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)])) < to_f64(&(raw[crate::numeric::checked_scratch_index(first * 2_i64)])))) {
            first = i;
        }
    }
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = first + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        if signed < 0.0_f64 {
            j = { let __barry_left: i64 = (first - i) + 4_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        }
        let source = crate::numeric::checked_scratch_index(j * 2);
        let target = crate::numeric::checked_scratch_index(i * 2);
        region.borrow_mut().corners[target..target + 2].copy_from_slice(&raw[source..source + 2]);
    }
    if ({ let __barry_arg_1 = 4_i64; let __barry_guard_0 = region.borrow(); let __barry_owner_0 = &*__barry_guard_0; proposal_area(&__barry_owner_0.corners, __barry_arg_1) } <= 1e-09_f64) {
        return false;
    }
    let mut xmin = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(0_i64)]));
    let mut xmax = xmin;
    let mut ymin = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(1_i64)]));
    let mut ymax = ymin;
    let mut longest = -1.0_f64;
    let mut angle = 0.0_f64;
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let x = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(i * 2_i64)]));
        let y = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
        xmin = minimum(xmin, x);
        xmax = maximum(xmax, x);
        ymin = minimum(ymin, y);
        ymax = maximum(ymax, y);
        let dx: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(j * 2_i64)])) - x;
        let dy: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - y;
        let length = (dx * dx) + (dy * dy);
        if length > longest {
            longest = length;
            angle = f64_atan2(dy, dx) + ((3.141592653589793_f64 as f64) / (2.0_f64 as f64));
        }
    }
    { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(xmin))))); region.borrow_mut().left = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(xmax))))); region.borrow_mut().right = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(ymin))))); region.borrow_mut().top = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(ymax))))); region.borrow_mut().bottom = __barry_value; };
    { let __barry_value = { let __barry_left: f64 = (angle) as f64; let __barry_right: f64 = (3.141592653589793_f64) as f64; __barry_left - (__barry_left / __barry_right).floor() * __barry_right }; region.borrow_mut().angle = __barry_value; };
    return (region.borrow().left.clone() < region.borrow().right.clone()) && (region.borrow().top.clone() < region.borrow().bottom.clone());
}
