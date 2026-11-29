// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Shortened prime-field Reed–Solomon codes with roots α¹ through α^parity.
//! Received coefficients descend; locator and evaluator coefficients ascend.

/// Distinguishes invalid caller data, failed correction, and original-deadline expiry.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum CorrectionError {
    /// Dimensions, field symbols, or erasure indices are invalid.
    Invalid,
    /// Locator, magnitude, capacity, or final syndrome validation failed.
    Uncorrectable,
    /// Correction stopped at the caller's unchanged absolute deadline.
    Deadline,
}

/// Test an absolute perf-counter deadline; NaN is treated as already expired.
pub(crate) fn expired(deadline: f64) -> bool {
    deadline.is_nan() || crate::clock::perf_counter() >= deadline
}

struct Storage<const ORDER: usize, const CHECKS: usize, const COEFFICIENTS: usize> {
    syndromes: [u16; CHECKS],
    reduced: [u16; CHECKS],
    locator: [u16; COEFFICIENTS],
    previous: [u16; COEFFICIENTS],
    saved: [u16; COEFFICIENTS],
    gamma: [u16; COEFFICIENTS],
    combined: [u16; COEFFICIENTS],
    omega: [u16; CHECKS],
    seen: [bool; ORDER],
    positions: [u16; CHECKS],
}

/// Field and storage sizes are independent: a decoder need only keep banks as
/// large as its greatest legal parity count, not the entire field.
pub(crate) struct CorrectionScratch<
    const MODULUS: u16,
    const GENERATOR: u16,
    const ORDER: usize,
    const CHECKS: usize,
    const COEFFICIENTS: usize,
> {
    work: Box<Storage<ORDER, CHECKS, COEFFICIENTS>>,
}

impl<
        const MODULUS: u16,
        const GENERATOR: u16,
        const ORDER: usize,
        const CHECKS: usize,
        const COEFFICIENTS: usize,
    > CorrectionScratch<MODULUS, GENERATOR, ORDER, CHECKS, COEFFICIENTS>
{
    const CONFIG: () = {
        assert!(MODULUS >= 3 && ORDER == MODULUS as usize - 1);
        assert!(GENERATOR > 1 && GENERATOR < MODULUS);
        assert!(CHECKS > 0 && CHECKS < ORDER && COEFFICIENTS == CHECKS + 1);
    };

    pub(crate) const fn add(a: u16, b: u16) -> u16 {
        ((a as u32 + b as u32) % MODULUS as u32) as u16
    }

    pub(crate) const fn sub(a: u16, b: u16) -> u16 {
        ((a as u32 + MODULUS as u32 - b as u32) % MODULUS as u32) as u16
    }

    pub(crate) const fn mul(a: u16, b: u16) -> u16 {
        ((a as u32 * b as u32) % MODULUS as u32) as u16
    }

    /// The generator must visit each nonzero element before returning to one.
    pub(crate) const POWERS: [u16; ORDER] = {
        let () = Self::CONFIG;
        let mut out = [0; ORDER];
        let mut value = 1;
        let mut i = 0;
        while i < ORDER {
            assert!(value != 0 && (i == 0 || value != 1));
            out[i] = value;
            value = Self::mul(value, GENERATOR);
            i += 1;
        }
        assert!(value == 1);
        out
    };

    const LOG: [u16; ORDER] = {
        let mut out = [0; ORDER];
        let mut i = 0;
        while i < ORDER {
            out[(Self::POWERS[i] - 1) as usize] = i as u16;
            i += 1;
        }
        out
    };

    /// Return the multiplicative inverse, or None for zero/out-of-field input.
    pub(crate) fn inverse(value: u16) -> Option<u16> {
        if value == 0 || value >= MODULUS {
            None
        } else {
            Some(Self::POWERS[(ORDER - Self::LOG[(value - 1) as usize] as usize) % ORDER])
        }
    }

    /// Allocate bounded reusable polynomial and position workspaces once per owner.
    pub(crate) fn new() -> Self {
        let () = Self::CONFIG;
        Self {
            work: Box::new(Storage {
                syndromes: [0; CHECKS],
                reduced: [0; CHECKS],
                locator: [0; COEFFICIENTS],
                previous: [0; COEFFICIENTS],
                saved: [0; COEFFICIENTS],
                gamma: [0; COEFFICIENTS],
                combined: [0; COEFFICIENTS],
                omega: [0; CHECKS],
                seen: [false; ORDER],
                positions: [0; CHECKS],
            }),
        }
    }

    /// Horner evaluation of ascending polynomial coefficients.
    fn evaluate(poly: &[u16], x: u16) -> u16 {
        let mut value = 0;
        for &coefficient in poly.iter().rev() {
            value = Self::add(Self::mul(value, x), coefficient);
        }
        value
    }

    /// Horner evaluation of descending received coefficients at each required root.
    fn syndromes(words: &[u16], syndromes: &mut [u16], deadline: f64) -> Result<bool, CorrectionError> {
        let mut zero = true;
        for (k, syndrome) in syndromes.iter_mut().enumerate() {
            if expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            let x = Self::POWERS[k + 1];
            let mut value = 0;
            for &word in words {
                value = Self::add(Self::mul(value, x), word);
            }
            *syndrome = value;
            zero &= value == 0;
        }
        Ok(zero)
    }

    /// Correct received words in place, returning the number of nonzero changes.
    ///
    /// Requires 1..=ORDER words, 1..=CHECKS parity words smaller than the
    /// stream, canonical field values, and unique in-range erasure positions.
    /// Erasures are eliminated before Berlekamp–Massey, then reintroduced into
    /// the locator. The bound is 2*unknown_errors + erasures <= parity. Chien
    /// roots and independently recomputed syndromes must agree before success.
    /// On failure the caller must discard the stream, which may be modified.
    pub(crate) fn correct(
        &mut self,
        words: &mut [u16],
        erasures: &[u16],
        parity: usize,
        deadline: f64,
    ) -> Result<u16, CorrectionError> {
        if expired(deadline) {
            return Err(CorrectionError::Deadline);
        }
        let n = words.len();
        if n == 0
            || n > ORDER
            || parity == 0
            || parity > CHECKS
            || parity >= n
            || erasures.len() > parity
            || words.iter().any(|&v| v >= MODULUS)
        {
            return Err(CorrectionError::Invalid);
        }
        let work = &mut *self.work;
        work.seen[..n].fill(false);
        for &position in erasures {
            let position = position as usize;
            if position >= n || work.seen[position] {
                return Err(CorrectionError::Invalid);
            }
            work.seen[position] = true;
        }
        if Self::syndromes(words, &mut work.syndromes[..parity], deadline)? {
            return Ok(0);
        }
        work.reduced[..parity].copy_from_slice(&work.syndromes[..parity]);
        work.gamma[..=parity].fill(0);
        work.gamma[0] = 1;
        let mut reduced_len = parity;
        let mut gamma_degree = 0;
        for &position in erasures {
            if expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            let x = Self::POWERS[n - 1 - position as usize];
            for j in 0..reduced_len - 1 {
                work.reduced[j] = Self::sub(work.reduced[j + 1], Self::mul(x, work.reduced[j]));
            }
            reduced_len -= 1;
            for j in (1..=gamma_degree + 1).rev() {
                work.gamma[j] = Self::sub(work.gamma[j], Self::mul(x, work.gamma[j - 1]));
            }
            gamma_degree += 1;
        }
        // Berlekamp–Massey on the erasure-eliminated syndrome sequence.
        work.locator[..=parity].fill(0);
        work.locator[0] = 1;
        work.previous[..=parity].fill(0);
        work.previous[0] = 1;
        let mut degree = 0;
        let mut shift = 1;
        let mut last_discrepancy = 1;
        for index in 0..reduced_len {
            if expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            let mut discrepancy = work.reduced[index];
            for j in 1..=degree {
                discrepancy = Self::add(discrepancy, Self::mul(work.locator[j], work.reduced[index - j]));
            }
            if discrepancy == 0 {
                shift += 1;
                continue;
            }
            work.saved[..=parity].copy_from_slice(&work.locator[..=parity]);
            let scale = Self::mul(
                discrepancy,
                Self::inverse(last_discrepancy).ok_or(CorrectionError::Uncorrectable)?,
            );
            for j in 0..=parity - shift {
                work.locator[j + shift] =
                    Self::sub(work.locator[j + shift], Self::mul(scale, work.previous[j]));
            }
            if 2 * degree <= index {
                degree = index + 1 - degree;
                work.previous[..=parity].copy_from_slice(&work.saved[..=parity]);
                last_discrepancy = discrepancy;
                shift = 1;
            } else {
                shift += 1;
            }
        }
        if 2 * degree + erasures.len() > parity {
            return Err(CorrectionError::Uncorrectable);
        }
        let total_degree = degree + gamma_degree;
        if total_degree == 0 || total_degree > parity {
            return Err(CorrectionError::Uncorrectable);
        }
        work.combined[..=parity].fill(0);
        for i in 0..=degree {
            for j in 0..=gamma_degree {
                work.combined[i + j] =
                    Self::add(work.combined[i + j], Self::mul(work.locator[i], work.gamma[j]));
            }
        }
        if work.combined[total_degree] == 0 {
            return Err(CorrectionError::Uncorrectable);
        }
        // Chien search covers actual received positions only, including known erasures.
        let mut roots = 0;
        for position in 0..n {
            if position % 16 == 0 && expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            let z = Self::POWERS[(ORDER - (n - 1 - position)) % ORDER];
            if Self::evaluate(&work.combined[..=total_degree], z) == 0 {
                if roots >= total_degree {
                    return Err(CorrectionError::Uncorrectable);
                }
                work.positions[roots] = position as u16;
                roots += 1;
            }
        }
        if roots != total_degree {
            return Err(CorrectionError::Uncorrectable);
        }
        for &position in erasures {
            if !work.positions[..roots].contains(&position) {
                return Err(CorrectionError::Uncorrectable);
            }
        }
        // Forney uses the ordinary derivative over this prime field.
        work.omega[..parity].fill(0);
        for k in 0..parity {
            if expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            for j in 0..=k.min(total_degree) {
                work.omega[k] = Self::add(work.omega[k], Self::mul(work.combined[j], work.syndromes[k - j]));
            }
        }
        let mut corrected = 0;
        for i in 0..roots {
            if expired(deadline) {
                return Err(CorrectionError::Deadline);
            }
            let position = work.positions[i] as usize;
            let z = Self::POWERS[(ORDER - (n - 1 - position)) % ORDER];
            let mut derivative = 0;
            for k in (1..=total_degree).rev() {
                derivative = Self::add(Self::mul(derivative, z), Self::mul(k as u16, work.combined[k]));
            }
            let denominator = Self::inverse(derivative).ok_or(CorrectionError::Uncorrectable)?;
            // For roots starting at α¹, E = −Ω(z) / Λ′(z).
            let magnitude = Self::sub(0, Self::mul(Self::evaluate(&work.omega[..parity], z), denominator));
            if magnitude != 0 {
                words[position] = Self::sub(words[position], magnitude);
                corrected += 1;
            }
        }
        if !Self::syndromes(words, &mut work.syndromes[..parity], deadline)? {
            return Err(CorrectionError::Uncorrectable);
        }
        Ok(corrected)
    }
}
