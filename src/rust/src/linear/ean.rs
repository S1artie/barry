// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Retail run decoding uses guard-derived module scale and alternating ink bias,
//! interpolated across the digits. Each width pattern and family must stand on
//! its own; legality and checksum validate the reading, not select alternatives.
//! Quiet evidence is verified before the body is admitted.

//! A 95-module all-L left half belongs only to UPC-A, not to EAN-13
//! with a leading zero. Subtype selection is applied before publication.
use crate::algorithm::*;
use crate::options::{EanUpcSubtype, EanUpcSubtypeSet};

/// Nominal L-family run widths. Reversal gives the G family.
pub(crate) const L_WIDTHS: [i64; 40] = [
    3,2,1,1, 2,2,2,1, 2,1,2,2, 1,4,1,1, 1,1,3,2,
    1,2,3,1, 1,1,1,4, 1,3,1,2, 1,2,1,3, 3,1,1,2,
];

/// EAN-13 left digit families, with UPC-A represented by the all-L row.
pub(crate) const EAN13_PARITIES: [usize; 10] = [0, 11, 13, 14, 19, 25, 28, 21, 22, 26];

/// UPC-E number-system-zero L/G masks (first digit in the high bit).
pub(crate) const UPCE_PARITIES: [i64; 10] = [56, 52, 50, 49, 44, 38, 35, 42, 41, 37];

/// Return the expanded UPC-A weighted checksum remainder (0 means valid) of the eight-digit numeric UPC-E value, including number system and check digit.
pub fn upce_checksum(payload: i64) -> i64 {
    let check: i64 = { let __barry_left: i64 = payload; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    let mut rest: i64 = { let __barry_left: i64 = payload; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let f: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    rest = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let e: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    rest = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let d: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    rest = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let c: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    rest = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let b: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    rest = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let a: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    let ns: i64 = { let __barry_left: i64 = rest; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let mut value: i64 = (((3_i64 * ns) + a) + (3_i64 * b)) + check;
    if f <= 2_i64 {
        value += ((f + (3_i64 * c)) + d) + (3_i64 * e);
    } else if f == 3_i64 {
        value += (c + d) + (3_i64 * e);
    } else if f == 4_i64 {
        value += (c + (3_i64 * d)) + (3_i64 * e);
    } else {
        value += ((c + (3_i64 * d)) + e) + (3_i64 * f);
    }
    return { let __barry_left: i64 = value; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
}

#[derive(Clone, Copy, Debug, Default)]
struct Digit {
    value: i64,
    is_g: bool,
    error: f64,
}

/// Reusable EANDecoder state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct EANDecoder {
    subtypes: EanUpcSubtypeSet,
    /// Reusable accepted payload text; empty after reset or failed recognition.
    pub text: String,
    /// Canonical format label for the accepted result; interpret only after successful recognition.
    pub symbology: String,
    /// Inclusive first black run index of the accepted body; -1 after reset/no result.
    pub start_run: i64,
    /// Inclusive last black run index of the accepted body; -1 after reset/no result.
    pub end_run: i64,
    /// Dimensionless accepted fit cost; run decoders reset to 1e30 before searching.
    pub error: f64,
    digits: [Digit; 12],
    /// Most recent successful guard module width in input run units.
    pub _guard_scale: f64,
    /// Most recent successful guard dimensionless alternating ink bias.
    pub _guard_bias: f64,
    /// Most recent successful guard mean squared normalized residual.
    pub _guard_error: f64,
    /// Numeric accepted payload accumulator; formatting later restores leading zeros.
    pub _payload: i64,
    /// Number of decimal digits to render from the payload accumulator.
    pub _length: i64,
    /// Internal retail subtype selector used when publishing the canonical format label.
    pub _kind: i64,
    /// First run index of the candidate span.
    pub _span_start: i64,
    /// Last run index of the candidate span.
    pub _span_end: i64,
    /// Dimensionless candidate guard/geometry contribution to reading cost.
    pub _geometry_cost: f64,
    /// Current maximum dimensionless mean digit cost, tightened for missing quiet evidence.
    pub _mean_limit: f64,
    /// Adaptive edges require observed quiet and tighter width residuals.
    measured_edges: bool,
}

impl EANDecoder {
    /// Set the admitted canonical subtypes for subsequent recognition; shared physical evidence remains available.
    pub(crate) fn set_subtypes(&mut self, subtypes: EanUpcSubtypeSet) {
        self.subtypes = subtypes;
    }

    /// Construct reusable state without retaining any input.
    pub fn new() -> Self {
        Self {
            subtypes: EanUpcSubtypeSet::ALL,
            text: String::new(),
            symbology: String::new(),
            start_run: -1,
            end_run: -1,
            error: 1e30,
            digits: [Digit::default(); 12],
            _guard_scale: 0.,
            _guard_bias: 0.,
            _guard_error: 0.,
            _payload: 0,
            _length: 0,
            _kind: 0,
            _span_start: 0,
            _span_end: 0,
            _geometry_cost: 0.,
            _mean_limit: 0.,
            measured_edges: false,
        }
    }

    /// Fit alternating one-module guard runs, estimating width in run units and dimensionless ink bias; reject outlying bias/residuals.
    pub fn _guard(&mut self, runs: &[f64], start: i64, length: i64, mut black: bool) -> bool {
        let first_black: bool = black;
        let mut black_sum: f64 = 0.0_f64;
        let mut white_sum: f64 = 0.0_f64;
        let mut black_count: i64 = 0_i64;
        let mut white_count: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < length {
            if black {
                black_sum += to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)]));
                black_count += 1_i64;
            } else {
                white_sum += to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)]));
                white_count += 1_i64;
            }
            black = !black;
            i += 1_i64;
        }
        let black_mean: f64 = (black_sum as f64) / (to_f64(&(black_count)) as f64);
        let white_mean: f64 = (white_sum as f64) / (to_f64(&(white_count)) as f64);
        let scale: f64 = (black_mean + white_mean) * 0.5_f64;
        let bias: f64 = (((black_mean - white_mean) * 0.5_f64) as f64) / (scale as f64);
        let bias_limit = if self.measured_edges { 0.55 } else { 0.75 };
        if bias.abs() > bias_limit {
            return false;
        }
        let mut error: f64 = 0.0_f64;
        i = 0_i64;
        black = first_black;
        while i < length {
            let mut expected: f64 = white_mean;
            if black {
                expected = black_mean;
            }
            let residual: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) - expected) as f64) / (scale as f64);
            if (residual < (-0.8_f64)) || (residual > 0.8_f64) {
                return false;
            }
            error += residual * residual;
            black = !black;
            i += 1_i64;
        }
        error /= to_f64(&(length));
        let guard_limit = if self.measured_edges { 0.085 } else { 0.13 };
        if error > guard_limit {
            return false;
        }
        { let __barry_value = scale; self._guard_scale = __barry_value; };
        { let __barry_value = bias; self._guard_bias = __barry_value; };
        { let __barry_value = error; self._guard_error = __barry_value; };
        return true;
    }

    /// Select a unique four-run, seven-module digit and (where used) its family.
    fn _digit(&mut self, runs: &[f64], start: i64, slot: i64, black: bool, scale: f64, bias: f64, both_families: bool) -> bool {
        let mut a: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start)]));
        let mut b: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)]));
        let mut c: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)]));
        let mut d: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)]));
        let module: f64 = ((((a + b) + c) + d) as f64) / (7.0_f64 as f64);
        if (module < (scale * 0.52_f64)) || (module > (scale * 1.85_f64)) {
            return false;
        }
        a /= module;
        b /= module;
        c /= module;
        d /= module;
        let mut sign: f64 = 1.0_f64;
        if !black {
            sign = -1.0_f64;
        }
        a -= sign * bias;
        b += sign * bias;
        c -= sign * bias;
        d += sign * bias;
        let mut family: i64 = 0_i64;
        let mut family_count: i64 = 1_i64;
        if both_families {
            family_count = 2_i64;
        }
        let mut candidates = [(Digit::default(), 0.); 2];
        while family < family_count {
            if family == 1_i64 {
                let mut swap: f64 = a;
                a = d;
                d = swap;
                swap = b;
                b = c;
                c = swap;
            }
            let mut best: f64 = 1e+30_f64;
            let mut second: f64 = 1e+30_f64;
            let mut best_digit: i64 = 0_i64;
            let mut digit: i64 = 0_i64;
            while digit < 10_i64 {
                let offset: i64 = digit * 4_i64;
                let mut e0 = a - L_WIDTHS[crate::numeric::checked_scratch_index(offset)] as f64;
                let mut e1 = b - L_WIDTHS[crate::numeric::checked_scratch_index(offset + 1)] as f64;
                let mut e2 = c - L_WIDTHS[crate::numeric::checked_scratch_index(offset + 2)] as f64;
                let mut e3 = d - L_WIDTHS[crate::numeric::checked_scratch_index(offset + 3)] as f64;
                let mut adjustment: f64 = ((((e0 - e1) + e2) - e3) as f64) / (12.0_f64 as f64);
                if adjustment < (-0.18_f64) {
                    adjustment = -0.18_f64;
                }
                if adjustment > 0.18_f64 {
                    adjustment = 0.18_f64;
                }
                e0 -= adjustment;
                e1 += adjustment;
                e2 -= adjustment;
                e3 += adjustment;
                let mut cost: f64 = (((((e0 * e0) + (e1 * e1)) + (e2 * e2)) + (e3 * e3)) + ((8.0_f64 * adjustment) * adjustment)) * 0.25_f64;
                if (e0 < (-1.05_f64)) || (e0 > 1.05_f64) || (e1 < (-1.05_f64)) || (e1 > 1.05_f64) || (e2 < (-1.05_f64)) || (e2 > 1.05_f64) || (e3 < (-1.05_f64)) || (e3 > 1.05_f64) {
                    cost = 1e+30_f64;
                }
                if cost < best {
                    second = best;
                    best = cost;
                    best_digit = digit;
                } else if cost < second {
                    second = cost;
                }
                digit += 1_i64;
            }
            candidates[family as usize] = (
                Digit { value: best_digit, is_g: family == 1, error: best },
                second - best,
            );
            family += 1_i64;
        }
        let family = if both_families {
            let l = candidates[0].0.error;
            let g = candidates[1].0.error;
            if (l - g).abs() <= 0.025 { return false; }
            usize::from(g < l)
        } else {
            0
        };
        let (digit, margin) = candidates[family];
        let limit = if self.measured_edges { 0.17 } else { 0.3 };
        if digit.error > limit || margin < 0.045 { return false; }
        self.digits[slot as usize] = digit;
        return true;
    }

    fn _accept(&mut self, payload: i64, length: i64, kind: i64, cost: f64) {
        if cost < self.error {
            self.error = cost;
            self._payload = payload;
            self._length = length;
            self._kind = kind;
            self.start_run = self._span_start;
            self.end_run = self._span_end;
        }
    }

    fn left_parity(&self) -> usize {
        self.digits[..6].iter().fold(0, |mask, digit| (mask << 1) | usize::from(digit.is_g))
    }

    fn standard_payload(&mut self, count: usize, prefix: i64, kind: i64, length: i64) {
        let mut payload = prefix;
        let mut checksum = prefix;
        let mut cost = 0.;
        for (i, digit) in self.digits[..count].iter().enumerate() {
            payload = payload * 10 + digit.value;
            checksum += digit.value * if i % 2 == 0 { 3 } else { 1 };
            cost += digit.error;
        }
        let mean = cost / count as f64;
        if checksum % 10 == 0 && mean <= self._mean_limit {
            self._accept(payload, length, kind, mean + self._geometry_cost);
        }
    }

    /// Check outer white widths in local module units. Missing slice-edge evidence tightens guard/mean limits rather than inventing observed white.
    pub fn _quiet(&mut self, runs: &[f64], count: i64, start: i64, end: i64, left_scale: f64, right_scale: f64, guard_cost: f64) -> bool {
        let mut left: f64 = 100.0_f64;
        let mut right: f64 = 100.0_f64;
        let mut missing: i64 = 0_i64;
        if start > 0_i64 {
            left = (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) as f64) / (left_scale as f64);
        } else {
            missing += 1_i64;
        }
        if (end + 1_i64) < count {
            right = (to_f64(&(runs[crate::numeric::checked_scratch_index(end + 1_i64)])) as f64) / (right_scale as f64);
        } else {
            missing += 1_i64;
        }
        if self.measured_edges {
            // No cropped quiet exception: both terminal transitions and
            // quiet runs must actually have been sampled.
            self._mean_limit = 0.075;
            return missing == 0 && left >= 3.75 && right >= 3.75;
        }
        if (left < 2.5_f64) || (right < 2.5_f64) {
            return false;
        }
        if (missing == 0_i64) && (left < 4.0_f64) && (right < 4.0_f64) {
            return false;
        }
        { let __barry_value = 0.12_f64; self._mean_limit = __barry_value; };
        if missing > 0_i64 {
            if guard_cost > 0.06_f64 {
                return false;
            }
            { let __barry_value = 0.075_f64; self._mean_limit = __barry_value; };
        }
        if missing == 2_i64 {
            if guard_cost > 0.025_f64 {
                return false;
            }
            { let __barry_value = 0.04_f64; self._mean_limit = __barry_value; };
        }
        return true;
    }

    /// Fit middle/right guards for four- or six-digit halves, interpolate digit scales/biases, then enumerate only enabled canonical prefixes.
    pub fn _standard(&mut self, runs: &[f64], count: i64, start: i64, half: i64, left_scale: f64, left_bias: f64, left_error: f64) {
        if (half == 4 && !self.subtypes.contains(EanUpcSubtype::Ean8))
            || (half == 6 && !self.subtypes.contains(EanUpcSubtype::Ean13)
                && !self.subtypes.contains(EanUpcSubtype::UpcA)) { return; }
        let center: i64 = (start + 3_i64) + (half * 4_i64);
        let end: i64 = (center + 5_i64) + (half * 4_i64);
        if (end + 2_i64) >= count {
            return;
        }
        if !{ let __barry_arg_1 = center; let __barry_arg_2 = 5_i64; let __barry_arg_3 = false; self._guard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
            return;
        }
        let center_scale: f64 = self._guard_scale;
        let center_bias: f64 = self._guard_bias;
        let center_error: f64 = self._guard_error;
        if !{ let __barry_arg_1 = end; let __barry_arg_2 = 3_i64; let __barry_arg_3 = true; self._guard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
            return;
        }
        let right_scale: f64 = self._guard_scale;
        let right_bias: f64 = self._guard_bias;
        let right_error: f64 = self._guard_error;
        if (left_scale < (center_scale * 0.4_f64)) || (left_scale > (center_scale * 2.5_f64)) || (right_scale < (center_scale * 0.4_f64)) || (right_scale > (center_scale * 2.5_f64)) {
            return;
        }
        let guard_cost: f64 = (((left_error + center_error) + right_error) as f64) / (3.0_f64 as f64);
        if !{ let __barry_arg_1 = count; let __barry_arg_2 = start; let __barry_arg_3 = end + 2_i64; let __barry_arg_4 = left_scale; let __barry_arg_5 = right_scale; let __barry_arg_6 = guard_cost; self._quiet(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
            return;
        }
        if half == 4_i64 {
            let left_module: f64 = ((((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 4_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 5_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 6_i64)]))) as f64) / (7.0_f64 as f64);
            let right_module: f64 = ((((to_f64(&(runs[crate::numeric::checked_scratch_index(end - 4_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 3_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 2_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 1_i64)]))) as f64) / (7.0_f64 as f64);
            if (start == 0_i64) || ((end + 3_i64) >= count) || (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) < (5.0_f64 * left_module)) || (to_f64(&(runs[crate::numeric::checked_scratch_index(end + 3_i64)])) < (5.0_f64 * right_module)) {
                return;
            }
        }
        { let __barry_value = start; self._span_start = __barry_value; };
        { let __barry_value = end + 2_i64; self._span_end = __barry_value; };
        { let __barry_value = guard_cost * 0.25_f64; self._geometry_cost = __barry_value; };
        let mut i: i64 = 0_i64;
        while i < half {
            let fraction: f64 = ((to_f64(&(i)) + 0.5_f64) as f64) / (to_f64(&(half)) as f64);
            let mut scale: f64 = left_scale + ((center_scale - left_scale) * fraction);
            let mut bias: f64 = left_bias + ((center_bias - left_bias) * fraction);
            if !self._digit(runs, start + 3 + i * 4, i, false, scale, bias, half == 6) {
                return;
            }
            scale = center_scale + ((right_scale - center_scale) * fraction);
            bias = center_bias + ((right_bias - center_bias) * fraction);
            if !self._digit(runs, center + 5 + i * 4, half + i, true, scale, bias, false) {
                return;
            }
            i += 1_i64;
        }
        if half == 4 {
            self.standard_payload(8, 0, 2, 8);
            return;
        }
        let parity = self.left_parity();
        let Some(prefix) = EAN13_PARITIES.iter().position(|&mask| mask == parity) else { return; };
        if prefix == 0 {
            if self.subtypes.contains(EanUpcSubtype::UpcA) { self.standard_payload(12, 0, 1, 12); }
        } else if self.subtypes.contains(EanUpcSubtype::Ean13) {
            self.standard_payload(12, prefix as i64, 0, 13);
        }
    }

    /// Fit the six-run terminal guard, then read the number system and check digit from parity.
    pub fn _upce(&mut self, runs: &[f64], count: i64, start: i64, left_scale: f64, left_bias: f64, left_error: f64) {
        if !self.subtypes.contains(EanUpcSubtype::UpcE) { return; }
        let end: i64 = start + 27_i64;
        if ((end + 5_i64) >= count) || (!{ let __barry_arg_1 = end; let __barry_arg_2 = 6_i64; let __barry_arg_3 = false; self._guard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) }) {
            return;
        }
        let right_scale: f64 = self._guard_scale;
        let right_bias: f64 = self._guard_bias;
        let guard_cost: f64 = (left_error + self._guard_error) * 0.5_f64;
        if (right_scale < (left_scale * 0.4_f64)) || (right_scale > (left_scale * 2.5_f64)) {
            return;
        }
        if !{ let __barry_arg_1 = count; let __barry_arg_2 = start; let __barry_arg_3 = end + 5_i64; let __barry_arg_4 = left_scale; let __barry_arg_5 = right_scale; let __barry_arg_6 = guard_cost; self._quiet(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
            return;
        }
        let left_module: f64 = ((((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 4_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 5_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 6_i64)]))) as f64) / (7.0_f64 as f64);
        let right_module: f64 = ((((to_f64(&(runs[crate::numeric::checked_scratch_index(end - 4_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 3_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 2_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(end - 1_i64)]))) as f64) / (7.0_f64 as f64);
        if (start == 0_i64) || ((end + 6_i64) >= count) || (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) < (5.0_f64 * left_module)) || (to_f64(&(runs[crate::numeric::checked_scratch_index(end + 6_i64)])) < (5.0_f64 * right_module)) {
            return;
        }
        { let __barry_value = start; self._span_start = __barry_value; };
        { let __barry_value = end + 5_i64; self._span_end = __barry_value; };
        { let __barry_value = guard_cost * 0.25_f64; self._geometry_cost = __barry_value; };
        for i in 0_i64..6_i64 {
            let fraction: f64 = ((to_f64(&(i)) + 0.5_f64) as f64) / (6.0_f64 as f64);
            let scale: f64 = left_scale + ((right_scale - left_scale) * fraction);
            let bias: f64 = left_bias + ((right_bias - left_bias) * fraction);
            if !self._digit(runs, start + 3 + i * 4, i, false, scale, bias, true) {
                return;
            }
        }
        let parity = self.left_parity() as i64;
        let Some((check, ns)) = UPCE_PARITIES.iter().enumerate().find_map(|(check, &mask)| {
            if parity == mask { Some((check as i64, 0)) }
            else if parity == (63 ^ mask) { Some((check as i64, 1)) }
            else { None }
        }) else { return; };
        let mut payload = ns;
        let mut cost = 0.;
        for digit in &self.digits[..6] {
            payload = payload * 10 + digit.value;
            cost += digit.error;
        }
        payload = payload * 10 + check;
        let mean = cost / 6.;
        if mean <= self._mean_limit && upce_checksum(payload) == 0 {
            self._accept(payload, 8, 3, mean + self._geometry_cost);
        }
    }

    /// Test the framing pattern and preceding white quiet run; successful fits leave scale/bias scratch for the body walk.
    pub fn _try_start(&mut self, runs: &[f64], start: i64) -> bool {
        let guard_sum: f64 = (to_f64(&(runs[crate::numeric::checked_scratch_index(start)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)]))) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)]));
        if (start != 0_i64) && (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) < (guard_sum * 0.65_f64)) {
            return false;
        }
        if !{ let __barry_arg_1 = start; let __barry_arg_2 = 3_i64; let __barry_arg_3 = true; self._guard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
            return false;
        }
        return (start == 0_i64) || (((to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) as f64) / (self._guard_scale as f64)) >= 2.5_f64);
    }

    /// Search black-run positions in steps of two; return the run index, or -1 when no complete start window remains.
    fn _next_start(&mut self, runs: &[f64], count: i64, mut start: i64, deadline: f64) -> i64 {
        while (start + 32) < count {
            if deadline.is_finite() && start % 32 < 2 && perf_counter() >= deadline {
                break;
            }
            if self._try_start(runs, start) {
                return start;
            }
            start += 2_i64;
        }
        return -1_i64;
    }

    /// Validate the counted prefix before recognition: reject nonpositive or nonfinite widths and any format-specific magnitude limit.
    pub fn _valid_runs(&self, runs: &[f64], count: i64) -> bool {
        let mut i: i64 = 0_i64;
        while i < count {
            let width: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(i)]));
            if (width <= 0.0_f64) || (width > 1000000000000.0_f64) || (width != width) {
                return false;
            }
            i += 1_i64;
        }
        return true;
    }

    /// Decode the counted prefix of alternating widths without modifying it. `first_black` gives run-zero polarity.
    /// Reset result sentinels before searching; true means an admitted complete body. Published run endpoints are inclusive;
    /// -1 means no accepted body. Text belongs to this decoder and may be replaced on its next call.
    pub fn decode_runs(&mut self, runs: &[f64], count: i64, first_black: bool) -> bool {
        self.decode_run_widths(runs, count, first_black, false, f64::INFINITY)
    }

    pub(crate) fn decode_measured_edges(&mut self, runs: &[f64], first_black: bool, deadline: f64) -> bool {
        self.decode_run_widths(runs, runs.len() as i64, first_black, true, deadline)
    }

    fn decode_run_widths(&mut self, runs: &[f64], count: i64, first_black: bool,
        measured_edges: bool, deadline: f64,
    ) -> bool {
        use std::fmt::Write as _;

        self.measured_edges = measured_edges;
        self.text.clear();
        self.symbology.clear();
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 0_i64; self._payload = __barry_value; };
        { let __barry_value = 0_i64; self._length = __barry_value; };
        { let __barry_value = 0_i64; self._kind = __barry_value; };
        if (count < 33_i64) || (count > (runs.len() as i64)) {
            return false;
        }
        if !{ let __barry_arg_1 = count; self._valid_runs(&*runs, __barry_arg_1) } {
            return false;
        }
        let mut start: i64 = 0_i64;
        if !first_black {
            start = 1_i64;
        }
        while (start + 32_i64) < count {
            start = self._next_start(runs, count, start, deadline);
            if start < 0_i64 {
                break;
            }
            let scale: f64 = self._guard_scale;
            let bias: f64 = self._guard_bias;
            let error: f64 = self._guard_error;
            { let __barry_arg_1 = count; let __barry_arg_2 = start; let __barry_arg_3 = 6_i64; let __barry_arg_4 = scale; let __barry_arg_5 = bias; let __barry_arg_6 = error; self._standard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
            { let __barry_arg_1 = count; let __barry_arg_2 = start; let __barry_arg_3 = 4_i64; let __barry_arg_4 = scale; let __barry_arg_5 = bias; let __barry_arg_6 = error; self._standard(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
            { let __barry_arg_1 = count; let __barry_arg_2 = start; let __barry_arg_3 = scale; let __barry_arg_4 = bias; let __barry_arg_5 = error; self._upce(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
            start += 2_i64;
        }
        if self.start_run < 0 || (deadline.is_finite() && perf_counter() >= deadline) {
            return false;
        }
        write!(&mut self.text, "{:0>width$}", self._payload, width = self._length as usize)
            .expect("format into String");
        self.symbology.push_str(match self._kind {
            1 => "UPC_A",
            2 => "EAN_8",
            3 => "UPC_E",
            _ => "EAN_13",
        });
        return true;
    }
}
