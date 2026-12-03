// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! Finite-field and BCH primitives for QR. Correction uses bounded codeword and polynomial scratch under the original deadline.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Largest per-block parity count, from Model 1 Annex M Table M.5.
pub(super) const MAX_PARITY: i64 = 68;

/// Finite-field correction service with explicit closed lifecycle; all numerical scratch is supplied by callers.
#[derive(Debug)]
pub struct QRAlgebra {
    /// Closed lifecycle flag; operations requiring an open backend panic once set.
    pub closed: bool,
}

impl QRAlgebra {
    /// Construct the owner and allocate its reusable scratch once; subsequent operations overwrite active prefixes.
    pub fn new() -> Self {
        let mut __field_closed = false;
        '__ctor_11: {
            __field_closed = false;
        }
        QRAlgebra {
            closed: __field_closed,
        }
    }

    /// Evaluate ec Reed–Solomon syndromes for length bytes in GF(256); write out in place, returning negative on deadline expiry.
    pub fn syndromes(&self, block: &[i64], length: i64, ec: i64, out: &mut [i64], deadline: f64) -> i64 {

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if !(0..=255).contains(&length) || !(0..=MAX_PARITY).contains(&ec) {
            panic!("{}", "invalid QR syndrome dimensions".to_string());
        }
        if ((block.len() as i64) < length) || ((out.len() as i64) < ec) {
            panic!("{}", "short QR syndrome buffers".to_string());
        }
        let mut i: i64 = 0_i64;
        while i < length {
            if (block[crate::numeric::checked_scratch_index(i)] < 0_i64) || (block[crate::numeric::checked_scratch_index(i)] > 255_i64) {
                panic!("{}", "invalid QR GF byte".to_string());
            }
            i += 1_i64;
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut nonzero: i64 = 0_i64;
        let mut j: i64 = 0_i64;
        while j < ec {
            if perf_counter() >= deadline {
                return -1_i64;
            }
            let mut value: i64 = 0_i64;
            i = 0_i64;
            while i < length {
                if value != 0_i64 {
                    value = qr_gf_exp({ let __barry_left: i64 = qr_gf_log(value) + j; let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                }
                value ^= to_i64(&(block[crate::numeric::checked_scratch_index(i)]));
                i += 1_i64;
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(j); out[__barry_index] = __barry_value; };
            if value != 0_i64 {
                nonzero = 1_i64;
            }
            j += 1_i64;
        }
        return if perf_counter() < deadline { nonzero } else { -1_i64 };
    }

    /// Search the locator polynomial over a length-codeword block, writing error positions into out; negative status means deadline expiry.
    pub fn roots(&self, locator: &[i64], degree: i64, length: i64, out: &mut [i64], deadline: f64) -> i64 {

        if self.closed {
            panic!("{}", "QR numerical backend is closed".to_string());
        }
        if !(0..=MAX_PARITY).contains(&degree) || !(0..=255).contains(&length) {
            panic!("{}", "invalid QR root dimensions".to_string());
        }
        if ((locator.len() as i64) < (degree + 1_i64)) || ((out.len() as i64) < degree) {
            panic!("{}", "short QR root buffers".to_string());
        }
        let mut j: i64 = 0_i64;
        while j <= degree {
            if (locator[crate::numeric::checked_scratch_index(j)] < 0_i64) || (locator[crate::numeric::checked_scratch_index(j)] > 255_i64) {
                panic!("{}", "invalid QR GF byte".to_string());
            }
            j += 1_i64;
        }
        if perf_counter() >= deadline {
            return -1_i64;
        }
        let mut count: i64 = 0_i64;
        let mut i: i64 = 0_i64;
        while i < length {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return -1_i64;
            }
            let exponent: i64 = { let __barry_left: i64 = 255_i64 - ((length - 1_i64) - i); let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let mut value: i64 = to_i64(&(locator[crate::numeric::checked_scratch_index(degree)]));
            j = degree - 1_i64;
            while j >= 0_i64 {
                if value != 0_i64 {
                    value = qr_gf_exp({ let __barry_left: i64 = qr_gf_log(value) + exponent; let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
                }
                value ^= to_i64(&(locator[crate::numeric::checked_scratch_index(j)]));
                j -= 1_i64;
            }
            if value == 0_i64 {
                if count >= degree {
                    return if perf_counter() < deadline { degree + 1_i64 } else { -1_i64 };
                }
                { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(count); out[__barry_index] = __barry_value; };
                count += 1_i64;
            }
            i += 1_i64;
        }
        return if perf_counter() < deadline { count } else { -1_i64 };
    }

    /// Apply magnitudes using the erasure/error locator and the syndrome polynomial.
    /// QR has first generator root α⁰. At z = X⁻¹, the magnitude is
    /// X·Ω(z)/Λ′(z), where Ω = (S·Λ) mod x^degree. This uses linear scratch
    /// even for the 68-parity Model 1 blocks.
    pub(super) fn magnitudes(
        &self,
        block: &mut [i64],
        length: i64,
        locator: &[i64],
        syndrome: &[i64],
        positions: &[i64],
        evaluator: &mut [i64],
        deadline: f64,
    ) -> Option<i64> {
        let degree = positions.len();
        for i in 0..degree {
            evaluator[i] = (0..=i).fold(0, |sum, j| {
                sum ^ barry_core_qr_mul(locator[j], syndrome[i - j])
            });
        }
        let mut changed = 0;
        for &position in positions {
            if perf_counter() >= deadline {
                return None;
            }
            let power = length - 1 - position;
            let inverse = qr_gf_exp((255 - power) % 255);
            let numerator = evaluator[..degree].iter().rev().fold(0, |value, &term| {
                barry_core_qr_mul(value, inverse) ^ term
            });
            let mut value = locator[degree];
            let mut derivative = 0;
            for &term in locator[..degree].iter().rev() {
                derivative = barry_core_qr_mul(derivative, inverse) ^ value;
                value = barry_core_qr_mul(value, inverse) ^ term;
            }
            if derivative == 0 {
                return None;
            }
            let error = barry_core_qr_mul(qr_gf_exp(power), barry_core_qr_div(numerator, derivative));
            block[position as usize] ^= error;
            changed += i64::from(error != 0);
        }
        Some(changed)
    }

    /// Close the backend and invalidate reusable output; this does not transfer any buffer to a caller.
    #[cfg(test)]
    pub fn close(&mut self) {
        { let __barry_value = true; self.closed = __barry_value; };
    }
}

/// Multiply byte-valued GF(256) elements through logarithm/exponent tables; zero is handled before logarithm lookup.
pub fn barry_core_qr_mul(a: i64, b: i64) -> i64 {
    if (a == 0_i64) || (b == 0_i64) {
        return 0_i64;
    }
    return qr_gf_exp({ let __barry_left: i64 = qr_gf_log(a) + qr_gf_log(b); let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
}

/// Divide GF(256) elements using logarithms; callers must supply a nonzero divisor, while zero numerator returns zero.
pub fn barry_core_qr_div(a: i64, b: i64) -> i64 {
    if a == 0_i64 {
        return 0_i64;
    }
    return qr_gf_exp({ let __barry_left: i64 = (qr_gf_log(a) - qr_gf_log(b)) + 255_i64; let __barry_right: i64 = 255_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } });
}

/// Append degree BCH parity bits to value using polynomial long division; this constructs candidates, not a nearest-word decoder.
pub fn barry_core_qr_bch(value: i64, degree: i64, polynomial: i64) -> i64 {
    let mut remainder: i64 = value << degree;
    let mut i: i64 = degree + 5_i64;
    while i >= degree {
        if ((remainder >> i) & 1) != 0 {
            remainder ^= polynomial << (i - degree);
        }
        i -= 1_i64;
    }
    return (value << degree) | remainder;
}

/// Evaluate QR mask 0–7 at module column x and row y; function modules are excluded by the caller.
pub fn barry_core_qr_mask(mask: i64, x: i64, y: i64) -> bool {
    if mask == 0_i64 {
        return ({ let __barry_left: i64 = x + y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    if mask == 1_i64 {
        return ({ let __barry_left: i64 = y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    if mask == 2_i64 {
        return ({ let __barry_left: i64 = x; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    if mask == 3_i64 {
        return ({ let __barry_left: i64 = x + y; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    if mask == 4_i64 {
        return ({ let __barry_left: i64 = ({ let __barry_left: i64 = y; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) + ({ let __barry_left: i64 = x; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }); let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    if mask == 5_i64 {
        return (({ let __barry_left: i64 = x * y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) + ({ let __barry_left: i64 = x * y; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })) == 0_i64;
    }
    if mask == 6_i64 {
        return ({ let __barry_left: i64 = ({ let __barry_left: i64 = x * y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) + ({ let __barry_left: i64 = x * y; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
    }
    return ({ let __barry_left: i64 = ({ let __barry_left: i64 = x + y; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) + ({ let __barry_left: i64 = x * y; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }); let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64;
}

/// Map a QR alphanumeric value to its ASCII code, including the punctuation tail of the 45-symbol alphabet.
pub fn barry_core_qr_alpha(value: i64) -> i64 {
    if value < 10_i64 {
        return 48_i64 + value;
    }
    if value < 36_i64 {
        return 55_i64 + value;
    }
    if value == 36_i64 {
        return 32_i64;
    }
    if value == 37_i64 {
        return 36_i64;
    }
    if value == 38_i64 {
        return 37_i64;
    }
    if value == 39_i64 {
        return 42_i64;
    }
    if value == 40_i64 {
        return 43_i64;
    }
    if value == 41_i64 {
        return 45_i64;
    }
    if value == 42_i64 {
        return 46_i64;
    }
    if value == 43_i64 {
        return 47_i64;
    }
    return 58_i64;
}
