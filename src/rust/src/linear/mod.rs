// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Linear-symbol recognition is split into run-width grammars, direct gray-profile retail
//! reading, stripe proposal generation, and source-backed height refinement. Run decoders
//! interpret one directed physical line; alternative thresholds or reverse readings are not
//! independent physical-line votes. Cross-line support is accumulated by the caller.
//! Run widths share the sampling axis unit (normally source pixels); gray coordinates are
//! profile sample indices until the caller maps them back into the source image.

pub(crate) mod code128;
pub(crate) mod code39;
pub(crate) mod code93;
pub(crate) mod ean;
pub(crate) mod gray;
pub(crate) mod height;
pub(crate) mod iata_motion;
pub(crate) mod iata_tips;
pub(crate) mod itf;
pub(crate) mod localizer;
pub(crate) mod seeds;
pub(crate) mod supplement;

#[cfg(test)]
mod regression_tests;
#[cfg(test)]
mod supplement_tests;
