// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! PDF417 and MicroPDF417 use roots 3¹ through 3^parity in GF(929).

pub(crate) use crate::prime_rs::{expired, CorrectionError};

pub(crate) type CorrectionScratch = crate::prime_rs::CorrectionScratch<MODULUS, 3, 928, 512, 513>;

/// Prime field size; valid received symbols are 0 through 928.
pub(crate) const MODULUS: u16 = 929;

#[cfg(test)]
pub(crate) const POWERS: [u16; 928] = CorrectionScratch::POWERS;

#[cfg(test)]
pub(crate) use test_field::{add, inverse, mul, sub};

#[cfg(test)]
mod test_field {
    use super::CorrectionScratch;

    pub(crate) const fn add(a: u16, b: u16) -> u16 {
        CorrectionScratch::add(a, b)
    }

    pub(crate) const fn sub(a: u16, b: u16) -> u16 {
        CorrectionScratch::sub(a, b)
    }

    pub(crate) const fn mul(a: u16, b: u16) -> u16 {
        CorrectionScratch::mul(a, b)
    }

    pub(crate) fn inverse(value: u16) -> Option<u16> {
        CorrectionScratch::inverse(value)
    }
}
