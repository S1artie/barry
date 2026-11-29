// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! ECC200 localization, sampling, correction and high-level decoding.
//! The source frontend proposes geometry; matrix decoding separately validates region
//! borders, placement, Reed–Solomon syndromes and high-level syntax before publication.
pub(crate) mod frontend;
pub(crate) mod matrix;
pub(crate) mod numerics;
pub(crate) mod refinement;
pub(crate) mod tables;

#[cfg(test)]
mod regression_tests;
