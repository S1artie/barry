// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! QR recognition stages: image-space finder assembly feeds projective sampling, then matrix decoding, finite-field correction and segment interpretation. Internal public visibility supports the algorithm facade; it is not a separate stable ABI.

/// GF(256) correction kernels and BCH/mask construction.
pub(crate) mod algebra;
/// Connected finder-border tracing and quadrilateral control extraction.
pub(crate) mod finder;
/// Image-space search, source attribution, pose refinement and decode orchestration.
pub(crate) mod frontend;
/// Module-space structure, metadata, codeword correction and segment parsing.
pub(crate) mod matrix;
/// Projection, grayscale observation and bounded numerical fitting kernels.
pub(crate) mod numerics;
/// Preserved block, field and character-set lookup facts.
pub(crate) mod tables;

#[cfg(test)]
mod regression_tests;
