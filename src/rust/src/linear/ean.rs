// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Retail run decoding uses guard-derived module scale and alternating ink bias,
//! interpolated across the digits. L/G parity determines legal leading-digit hypotheses;
//! weighted checksums admit only bounded local runner-up corrections. Quiet evidence and
//! same-span runner separation prevent a checksum alone from establishing a reading.
//! All digit alternatives and correction workspaces belong to the decoder and are reused.

//! Canonical retail subtype admission precedes parity/checksum hypotheses and
//! ambiguity accumulation. EAN13 excludes leading zero; that physical 95-module
//! interpretation belongs only to UPC-A. Guard/digit arithmetic stays shared.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::options::{EanUpcSubtype, EanUpcSubtypeSet};

/// Nominal L-family run widths. Reversal gives the G family.
pub(crate) const L_WIDTHS: [i64; 40] = [
    3,2,1,1, 2,2,2,1, 2,1,2,2, 1,4,1,1, 1,1,3,2,
    1,2,3,1, 1,1,1,4, 1,3,1,2, 1,2,1,3, 3,1,1,2,
];

/// EAN-13 left digit families, with UPC-A represented by the all-L row.
pub(crate) const EAN13_PARITIES: [usize; 10] = [0, 11, 13, 14, 19, 25, 28, 21, 22, 26];

/// Check physical family evidence before checksum selection when only one
/// 95-module subtype is admitted. No disabled digit sequence is decoded.
pub(crate) fn opposite_parity_is_stronger(
    selected: usize, margin: f64, cost: impl Fn(usize, usize) -> f64,
) -> bool {
    let parity_cost = |mask: usize| -> f64 {
        (0..6).map(|i| cost(i, (mask >> (5 - i)) & 1)).sum()
    };
    let selected_cost = parity_cost(selected);
    if selected == 0 {
        EAN13_PARITIES[1..].iter().any(|&mask| parity_cost(mask) + margin < selected_cost)
    } else {
        parity_cost(0) + margin < selected_cost
    }
}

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
    /// Reusable best digit indices by slot/family.
    pub best_digit: crate::buffers::I64Buffer,
    /// Reusable runner-up digit indices by slot/family.
    pub next_digit: crate::buffers::I64Buffer,
    /// Dimensionless best digit costs by slot/family.
    pub best_cost: crate::buffers::F64Buffer,
    /// Dimensionless runner-up digit costs by slot/family.
    pub next_cost: crate::buffers::F64Buffer,
    /// Current parity-selected digit-slot indices.
    pub slots: crate::buffers::I64Buffer,
    /// Current checksum multipliers (alternating decimal weights).
    pub weights: crate::buffers::I64Buffer,
    /// Decimal place multipliers for bounded payload substitutions.
    pub powers: crate::buffers::I64Buffer,
    /// Runner-minus-winner digit differences for current correction slots.
    pub changes: crate::buffers::I64Buffer,
    /// Dimensionless runner cost increments for bounded substitutions.
    pub extra_cost: crate::buffers::F64Buffer,
    /// Integer correction-admission flags; zero excludes the slot.
    pub allowed: crate::buffers::I64Buffer,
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
    /// Best distinct same-span rival cost; 1e30 means none retained.
    pub _runner_error: f64,
    /// Candidate first run index used for same-span ambiguity comparison.
    pub _span_start: i64,
    /// Candidate final run index used for same-span ambiguity comparison.
    pub _span_end: i64,
    /// Dimensionless candidate guard/geometry contribution to reading cost.
    pub _geometry_cost: f64,
    /// Current maximum dimensionless mean digit cost, tightened for missing quiet evidence.
    pub _mean_limit: f64,
}

impl EANDecoder {
    /// Set the admitted canonical subtypes for subsequent recognition; shared physical evidence remains available.
    pub(crate) fn set_subtypes(&mut self, subtypes: EanUpcSubtypeSet) {
        self.subtypes = subtypes;
    }

    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new() -> Self {
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_start_run = 0;
        let mut __field_end_run = 0;
        let mut __field_error = 0.0;
        let mut __field_best_digit: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_next_digit: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_best_cost: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_next_cost: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_slots: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_weights: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_powers: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_changes: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_extra_cost: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_allowed: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field__guard_scale = 0.0;
        let mut __field__guard_bias = 0.0;
        let mut __field__guard_error = 0.0;
        let mut __field__payload = 0;
        let mut __field__length = 0;
        let mut __field__kind = 0;
        let mut __field__runner_error = 0.0;
        let mut __field__span_start = 0;
        let mut __field__span_end = 0;
        let mut __field__geometry_cost = 0.0;
        let mut __field__mean_limit = 0.0;
        '__ctor_2: {
            __field_text = "".to_string();
            __field_symbology = "".to_string();
            __field_start_run = -1_i64;
            __field_end_run = -1_i64;
            __field_error = 1e+30_f64;
            __field_best_digit = crate::buffers::filled_i64(0_i64, usize::try_from(24_i64).expect("negative capacity"));
            __field_next_digit = crate::buffers::filled_i64(0_i64, usize::try_from(24_i64).expect("negative capacity"));
            __field_best_cost = crate::buffers::filled_f64(0.0_f64, usize::try_from(24_i64).expect("negative capacity"));
            __field_next_cost = crate::buffers::filled_f64(0.0_f64, usize::try_from(24_i64).expect("negative capacity"));
            __field_slots = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_weights = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_powers = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_changes = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_extra_cost = crate::buffers::filled_f64(0.0_f64, usize::try_from(12_i64).expect("negative capacity"));
            __field_allowed = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field__guard_scale = 0.0_f64;
            __field__guard_bias = 0.0_f64;
            __field__guard_error = 0.0_f64;
            __field__payload = 0_i64;
            __field__length = 0_i64;
            __field__kind = 0_i64;
            __field__runner_error = 1e+30_f64;
            __field__span_start = 0_i64;
            __field__span_end = 0_i64;
            __field__geometry_cost = 0.0_f64;
            __field__mean_limit = 0.0_f64;
        }
        EANDecoder {
            subtypes: EanUpcSubtypeSet::ALL,
            text: __field_text,
            symbology: __field_symbology,
            start_run: __field_start_run,
            end_run: __field_end_run,
            error: __field_error,
            best_digit: __field_best_digit,
            next_digit: __field_next_digit,
            best_cost: __field_best_cost,
            next_cost: __field_next_cost,
            slots: __field_slots,
            weights: __field_weights,
            powers: __field_powers,
            changes: __field_changes,
            extra_cost: __field_extra_cost,
            allowed: __field_allowed,
            _guard_scale: __field__guard_scale,
            _guard_bias: __field__guard_bias,
            _guard_error: __field__guard_error,
            _payload: __field__payload,
            _length: __field__length,
            _kind: __field__kind,
            _runner_error: __field__runner_error,
            _span_start: __field__span_start,
            _span_end: __field__span_end,
            _geometry_cost: __field__geometry_cost,
            _mean_limit: __field__mean_limit,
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
        if (bias < (-0.75_f64)) || (bias > 0.75_f64) {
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
        if error > 0.13_f64 {
            return false;
        }
        { let __barry_value = scale; self._guard_scale = __barry_value; };
        { let __barry_value = bias; self._guard_bias = __barry_value; };
        { let __barry_value = error; self._guard_error = __barry_value; };
        return true;
    }

    /// Score a four-run seven-module digit into its scratch slot, optionally both parity families; retain the best and second digit/cost.
    pub fn _digit(&mut self, runs: &[f64], start: i64, slot: i64, black: bool, scale: f64, bias: f64, both_families: bool) -> bool {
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
            let mut second_digit: i64 = 0_i64;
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
                    second_digit = best_digit;
                    best = cost;
                    best_digit = digit;
                } else if cost < second {
                    second = cost;
                    second_digit = digit;
                }
                digit += 1_i64;
            }
            { let __barry_value = best_digit; let __barry_index = crate::numeric::checked_scratch_index(slot + family); self.best_digit[__barry_index] = __barry_value; };
            { let __barry_value = second_digit; let __barry_index = crate::numeric::checked_scratch_index(slot + family); self.next_digit[__barry_index] = __barry_value; };
            { let __barry_value = best; let __barry_index = crate::numeric::checked_scratch_index(slot + family); self.best_cost[__barry_index] = __barry_value; };
            { let __barry_value = second; let __barry_index = crate::numeric::checked_scratch_index(slot + family); self.next_cost[__barry_index] = __barry_value; };
            family += 1_i64;
        }
        return true;
    }

    /// Accumulate this admissible reading against the current winner and distinct runner; do not count repeated interpretations as independent evidence.
    pub fn _accept(&mut self, payload: i64, length: i64, kind: i64, cost: f64) {
        if cost < self.error {
            let mut previous: f64 = 1e+30_f64;
            if (self.start_run == self._span_start) && (self.end_run == self._span_end) && ((self._payload != payload) || (self._kind != kind)) {
                previous = self.error;
            } else if (self.start_run == self._span_start) && (self.end_run == self._span_end) && (self._payload == payload) && (self._kind == kind) {
                previous = self._runner_error;
            }
            { let __barry_value = previous; self._runner_error = __barry_value; };
            { let __barry_value = cost; self.error = __barry_value; };
            { let __barry_value = payload; self._payload = __barry_value; };
            { let __barry_value = length; self._length = __barry_value; };
            { let __barry_value = kind; self._kind = __barry_value; };
            { let __barry_value = self._span_start; self.start_run = __barry_value; };
            { let __barry_value = self._span_end; self.end_run = __barry_value; };
        } else if (self.start_run == self._span_start) && (self.end_run == self._span_end) && ((self._payload != payload) || (self._kind != kind)) && (cost < self._runner_error) {
            { let __barry_value = cost; self._runner_error = __barry_value; };
        }
    }

    /// Combine parity-selected digit slots with decimal weights; admit the best checksum reading or bounded one/two local runner substitutions.
    pub fn _choose(&mut self, count: i64, prefix: i64, kind: i64, length: i64) {
        let mut base_cost: f64 = 0.0_f64;
        let mut checksum: i64 = prefix;
        let mut payload: i64 = prefix;
        let mut power: i64 = 1_i64;
        let mut i: i64 = count - 1_i64;
        while i >= 0_i64 {
            { let __barry_value = power; let __barry_index = crate::numeric::checked_scratch_index(i); self.powers[__barry_index] = __barry_value; };
            power *= 10_i64;
            i -= 1_i64;
        }
        i = 0_i64;
        while i < count {
            let slot: i64 = to_i64(&(self.slots[crate::numeric::checked_scratch_index(i)]));
            let best: f64 = to_f64(&(self.best_cost[crate::numeric::checked_scratch_index(slot)]));
            if best > 0.3_f64 {
                return;
            }
            let digit: i64 = to_i64(&(self.best_digit[crate::numeric::checked_scratch_index(slot)]));
            base_cost += best;
            let weight: i64 = to_i64(&(self.weights[crate::numeric::checked_scratch_index(i)]));
            let next_digit: i64 = to_i64(&(self.next_digit[crate::numeric::checked_scratch_index(slot)]));
            let next_cost: f64 = to_f64(&(self.next_cost[crate::numeric::checked_scratch_index(slot)]));
            checksum += digit * weight;
            payload = (payload * 10_i64) + digit;
            let change: i64 = next_digit - digit;
            let extra: f64 = next_cost - best;
            { let __barry_value = change; let __barry_index = crate::numeric::checked_scratch_index(i); self.changes[__barry_index] = __barry_value; };
            { let __barry_value = extra; let __barry_index = crate::numeric::checked_scratch_index(i); self.extra_cost[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.allowed[__barry_index] = __barry_value; };
            if (next_cost <= 0.3_f64) && (extra <= 0.1_f64) {
                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.allowed[__barry_index] = __barry_value; };
            }
            i += 1_i64;
        }
        if ((base_cost as f64) / (to_f64(&(count)) as f64)) > self._mean_limit {
            return;
        }
        if ({ let __barry_left: i64 = checksum; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
            self._accept(payload, length, kind, ((base_cost as f64) / (to_f64(&(count)) as f64)) + self._geometry_cost);
        }
        i = 0_i64;
        // Correction is limited to pre-scored local runners. Enumerating one or
        // two admitted changes cannot authorize an otherwise poor digit fit.
        while i < count {
            if to_i64(&(self.allowed[crate::numeric::checked_scratch_index(i)])) != 0_i64 {
                let delta_i: i64 = to_i64(&(self.changes[crate::numeric::checked_scratch_index(i)]));
                let weight_i: i64 = to_i64(&(self.weights[crate::numeric::checked_scratch_index(i)]));
                let power_i: i64 = to_i64(&(self.powers[crate::numeric::checked_scratch_index(i)]));
                let extra_i: f64 = to_f64(&(self.extra_cost[crate::numeric::checked_scratch_index(i)]));
                let changed_sum: i64 = checksum + (delta_i * weight_i);
                let changed_payload: i64 = payload + (delta_i * power_i);
                let changed_cost: f64 = base_cost + extra_i;
                if (({ let __barry_left: i64 = changed_sum; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (((changed_cost as f64) / (to_f64(&(count)) as f64)) <= self._mean_limit) {
                    self._accept(changed_payload, length, kind, ((changed_cost as f64) / (to_f64(&(count)) as f64)) + self._geometry_cost);
                }
                let mut j: i64 = i + 1_i64;
                while j < count {
                    let delta_j: i64 = to_i64(&(self.changes[crate::numeric::checked_scratch_index(j)]));
                    let weight_j: i64 = to_i64(&(self.weights[crate::numeric::checked_scratch_index(j)]));
                    let power_j: i64 = to_i64(&(self.powers[crate::numeric::checked_scratch_index(j)]));
                    let extra_j: f64 = to_f64(&(self.extra_cost[crate::numeric::checked_scratch_index(j)]));
                    if (to_i64(&(self.allowed[crate::numeric::checked_scratch_index(j)])) != 0_i64) && ((extra_i + extra_j) <= 0.14_f64) {
                        if ({ let __barry_left: i64 = changed_sum + (delta_j * weight_j); let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                            let pair_cost: f64 = changed_cost + extra_j;
                            if ((pair_cost as f64) / (to_f64(&(count)) as f64)) <= self._mean_limit {
                                self._accept(changed_payload + (delta_j * power_j), length, kind, ((pair_cost as f64) / (to_f64(&(count)) as f64)) + self._geometry_cost);
                            }
                        }
                    }
                    j += 1_i64;
                }
            }
            i += 1_i64;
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
            if !{ let __barry_arg_1 = (start + 3_i64) + (i * 4_i64); let __barry_arg_2 = i * 2_i64; let __barry_arg_3 = false; let __barry_arg_4 = scale; let __barry_arg_5 = bias; let __barry_arg_6 = half == 6_i64; self._digit(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
                return;
            }
            scale = center_scale + ((right_scale - center_scale) * fraction);
            bias = center_bias + ((right_bias - center_bias) * fraction);
            if !{ let __barry_arg_1 = (center + 5_i64) + (i * 4_i64); let __barry_arg_2 = (half + i) * 2_i64; let __barry_arg_3 = true; let __barry_arg_4 = scale; let __barry_arg_5 = bias; let __barry_arg_6 = false; self._digit(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
                return;
            }
            i += 1_i64;
        }
        i = 0_i64;
        while i < (half * 2_i64) {
            { let __barry_value = i * 2_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.slots[__barry_index] = __barry_value; };
            { let __barry_value = 3_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.weights[__barry_index] = __barry_value; };
            if ({ let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 {
                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.weights[__barry_index] = __barry_value; };
            }
            i += 1_i64;
        }
        if half == 4_i64 {
            self._choose(8_i64, 0_i64, 2_i64, 8_i64);
            return;
        }
        let restricted = self.subtypes.contains(EanUpcSubtype::UpcA)
            != self.subtypes.contains(EanUpcSubtype::Ean13);
        let mut leading: i64 = 0_i64;
        while leading < 10_i64 {
            if !self.subtypes.contains(if leading == 0 { EanUpcSubtype::UpcA } else { EanUpcSubtype::Ean13 }) {
                leading += 1;
                continue;
            }
            let parity = EAN13_PARITIES[leading as usize];
            if restricted && opposite_parity_is_stronger(parity, 0.24,
                |digit, family| self.best_cost[2 * digit + family])
            {
                leading += 1;
                continue;
            }
            for digit in 0..6 {
                self.slots[digit] = (2 * digit + ((parity >> (5 - digit)) & 1)) as i64;
            }
            let mut kind: i64 = 0_i64;
            let mut length: i64 = 13_i64;
            if leading == 0_i64 {
                kind = 1_i64;
                length = 12_i64;
            }
            self._choose(12_i64, leading, kind, length);
            leading += 1_i64;
        }
    }

    /// Evaluate six parity-selected digits for the supplied number system/check digit, with bounded runner substitutions and expanded checksum validation.
    pub fn _choose_upce(&mut self, ns: i64, check: i64) {
        let mut cost: f64 = 0.0_f64;
        let mut payload: i64 = ns;
        let mut i: i64 = 0_i64;
        let mut power: i64 = 1000000_i64;
        for i in 0_i64..6_i64 {
            let slot: i64 = to_i64(&(self.slots[crate::numeric::checked_scratch_index(i)]));
            let best: f64 = to_f64(&(self.best_cost[crate::numeric::checked_scratch_index(slot)]));
            if best > 0.3_f64 {
                return;
            }
            cost += best;
            let digit: i64 = to_i64(&(self.best_digit[crate::numeric::checked_scratch_index(slot)]));
            let next_digit: i64 = to_i64(&(self.next_digit[crate::numeric::checked_scratch_index(slot)]));
            let next_cost: f64 = to_f64(&(self.next_cost[crate::numeric::checked_scratch_index(slot)]));
            payload = (payload * 10_i64) + digit;
            { let __barry_value = power; let __barry_index = crate::numeric::checked_scratch_index(i); self.powers[__barry_index] = __barry_value; };
            power = { let __barry_left: i64 = power; let __barry_right: i64 = 10_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let change: i64 = next_digit - digit;
            let extra: f64 = next_cost - best;
            { let __barry_value = change; let __barry_index = crate::numeric::checked_scratch_index(i); self.changes[__barry_index] = __barry_value; };
            { let __barry_value = extra; let __barry_index = crate::numeric::checked_scratch_index(i); self.extra_cost[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.allowed[__barry_index] = __barry_value; };
            if (next_cost <= 0.3_f64) && (extra <= 0.1_f64) {
                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.allowed[__barry_index] = __barry_value; };
            }
        }
        payload = (payload * 10_i64) + check;
        if ((cost as f64) / (6.0_f64 as f64)) > self._mean_limit {
            return;
        }
        if upce_checksum(payload) == 0_i64 {
            self._accept(payload, 8_i64, 3_i64, ((cost as f64) / (6.0_f64 as f64)) + self._geometry_cost);
        }
        i = 0_i64;
        for i in 0_i64..6_i64 {
            if to_i64(&(self.allowed[crate::numeric::checked_scratch_index(i)])) != 0_i64 {
                let delta_i: i64 = to_i64(&(self.changes[crate::numeric::checked_scratch_index(i)]));
                let power_i: i64 = to_i64(&(self.powers[crate::numeric::checked_scratch_index(i)]));
                let extra_i: f64 = to_f64(&(self.extra_cost[crate::numeric::checked_scratch_index(i)]));
                let changed: i64 = payload + (delta_i * power_i);
                let changed_cost: f64 = cost + extra_i;
                if (upce_checksum(changed) == 0_i64) && (((changed_cost as f64) / (6.0_f64 as f64)) <= self._mean_limit) {
                    self._accept(changed, 8_i64, 3_i64, ((changed_cost as f64) / (6.0_f64 as f64)) + self._geometry_cost);
                }
                let mut j: i64 = i + 1_i64;
                while j < 6_i64 {
                    let delta_j: i64 = to_i64(&(self.changes[crate::numeric::checked_scratch_index(j)]));
                    let power_j: i64 = to_i64(&(self.powers[crate::numeric::checked_scratch_index(j)]));
                    let extra_j: f64 = to_f64(&(self.extra_cost[crate::numeric::checked_scratch_index(j)]));
                    if (to_i64(&(self.allowed[crate::numeric::checked_scratch_index(j)])) != 0_i64) && ((extra_i + extra_j) <= 0.14_f64) {
                        let pair: i64 = changed + (delta_j * power_j);
                        let pair_cost: f64 = changed_cost + extra_j;
                        if (upce_checksum(pair) == 0_i64) && (((pair_cost as f64) / (6.0_f64 as f64)) <= self._mean_limit) {
                            self._accept(pair, 8_i64, 3_i64, ((pair_cost as f64) / (6.0_f64 as f64)) + self._geometry_cost);
                        }
                    }
                    j += 1_i64;
                }
            }
        }
    }

    /// Fit the six-run terminal guard and six data digits, then enumerate number-system/check-digit parity hypotheses.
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
        let mut i: i64 = 0_i64;
        for i in 0_i64..6_i64 {
            let fraction: f64 = ((to_f64(&(i)) + 0.5_f64) as f64) / (6.0_f64 as f64);
            let scale: f64 = left_scale + ((right_scale - left_scale) * fraction);
            let bias: f64 = left_bias + ((right_bias - left_bias) * fraction);
            if !{ let __barry_arg_1 = (start + 3_i64) + (i * 4_i64); let __barry_arg_2 = i * 2_i64; let __barry_arg_3 = false; let __barry_arg_4 = scale; let __barry_arg_5 = bias; let __barry_arg_6 = true; self._digit(&*runs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
                return;
            }
        }
        let mut ns: i64 = 0_i64;
        while ns < 2_i64 {
            let mut check: i64 = 0_i64;
            while check < 10_i64 {
                let mut parity = UPCE_PARITIES[check as usize];
                if ns == 1_i64 {
                    parity = 63_i64 - parity;
                }
                let mut bit: i64 = 32_i64;
                i = 0_i64;
                for i in 0_i64..6_i64 {
                    { let __barry_value = i * 2_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.slots[__barry_index] = __barry_value; };
                    if ({ let __barry_left: i64 = { let __barry_left: i64 = parity; let __barry_right: i64 = bit; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 {
                        let parity_slot: i64 = to_i64(&(self.slots[crate::numeric::checked_scratch_index(i)]));
                        { let __barry_value = parity_slot + 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.slots[__barry_index] = __barry_value; };
                    }
                    bit = { let __barry_left: i64 = bit; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                }
                self._choose_upce(ns, check);
                check += 1_i64;
            }
            ns += 1_i64;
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
    pub fn _next_start(&mut self, runs: &[f64], count: i64, mut start: i64) -> i64 {
        while (start + 32_i64) < count {
            if { let __barry_arg_1 = start; self._try_start(&*runs, __barry_arg_1) } {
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
        { let __barry_value = "".to_string(); self.text = __barry_value; };
        { let __barry_value = "".to_string(); self.symbology = __barry_value; };
        { let __barry_value = -1_i64; self.start_run = __barry_value; };
        { let __barry_value = -1_i64; self.end_run = __barry_value; };
        { let __barry_value = 1e+30_f64; self.error = __barry_value; };
        { let __barry_value = 1e+30_f64; self._runner_error = __barry_value; };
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
            start = { let __barry_arg_1 = count; let __barry_arg_2 = start; self._next_start(&*runs, __barry_arg_1, __barry_arg_2) };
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
        if self.start_run < 0_i64 {
            return false;
        }
        if (self._runner_error - self.error) < 0.008_f64 {
            { let __barry_value = -1_i64; self.start_run = __barry_value; };
            { let __barry_value = -1_i64; self.end_run = __barry_value; };
            { let __barry_value = 1e+30_f64; self.error = __barry_value; };
            return false;
        }
        let text = format!("{:0>width$}", self._payload, width = self._length.max(0) as usize);
        { let __barry_value = text; self.text = __barry_value; };
        { let __barry_value = "EAN_13".to_string(); self.symbology = __barry_value; };
        if self._kind == 1_i64 {
            { let __barry_value = "UPC_A".to_string(); self.symbology = __barry_value; };
        } else if self._kind == 2_i64 {
            { let __barry_value = "EAN_8".to_string(); self.symbology = __barry_value; };
        } else if self._kind == 3_i64 {
            { let __barry_value = "UPC_E".to_string(); self.symbology = __barry_value; };
        }
        return true;
    }
}
