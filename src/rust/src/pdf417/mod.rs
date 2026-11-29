// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
//! PDF417 / Compact PDF417 / MicroPDF417 symbol and source frontends.
//!
//! Admission is per call, before physical layout work: generic byte profiles,
//! bar tracking, thresholds and geometry may be shared, but Standard admits
//! the 17-module start and Full/Compact layouts, while MicroPDF417 admits
//! side RAP guards and Micro layouts. Both return the PDF417 family. Pixel
//! scratch retains selection across progress and result resets.
//! Both the private source frontend and decoder parsing scratch receive the
//! selection independently. Disabled candidates never reach sampling, source
//! coverage proofs, publication or conflict handling; scalar validators,
//! correction and body arithmetic are unchanged.

pub(crate) mod algebra;
mod bilinear;
#[cfg(test)]
mod bilinear_tests;
mod closed_tracks;
pub(crate) mod decoder;
pub(crate) mod frontend;
mod orientation;
mod sampling;
mod search;
mod source_regions;
pub(crate) mod tables;
pub(crate) use decoder::{Pdf417Decoder, Pdf417Record};
pub(crate) use frontend::Pdf417Frontend;

/// Geometry and layout evidence passed from source sampling to codeword validation.
/// Full and Compact share data arithmetic; Micro uses its own enumerated RAP layout.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Pdf417Candidate {
    /// Reported quadrilateral as four interleaved image-pixel x/y pairs.
    pub corners: [f64; 8],
    /// Quadrilateral used for sampling, separately retained from reported geometry.
    pub sampling_corners: [f64; 8],
    /// Full, Compact (truncated right framing), or Micro symbol family.
    pub variant: crate::Pdf417Variant,
    /// Number of data-bearing rows, excluding quiet zones.
    pub rows: u16,
    /// Data codewords per row, excluding row indicators and RAP guards.
    pub columns: u16,
    /// Full/Compact level 0–8; absent for Micro's table-selected parity.
    pub error_correction_level: Option<u8>,
    /// Number of GF(929) parity codewords in the row-major stream.
    pub error_correction_codewords: u16,
    /// Zero-based Micro layout-table index; absent for Full/Compact.
    pub micro_layout: Option<u8>,
    /// Whether sampling interpreted light marks on a dark background.
    pub inverted: bool,
    /// Frontend fit residual, retained with the candidate rather than payload confidence.
    pub fit_error: f64,
}
/// Internal outcome; only Accepted permits publication of decoded metadata.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Pdf417Status {
    /// Validated correction and compaction completed before the deadline.
    Accepted,
    /// Candidate failed layout, correction, or stream validation.
    NotFound,
    /// The original absolute call deadline was reached.
    Deadline,
    /// Bounded frontend work was exhausted, independently of elapsed time.
    WorkLimit,
}

#[cfg(test)]
mod engine_tests;
#[cfg(test)]
mod frontend_tests;
#[cfg(all(test, not(target_arch = "wasm32")))]
mod public_tests;
#[cfg(test)]
pub(crate) mod test_images;
