// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Internal recognition vocabulary shared by the adapted algorithm modules.
//! This module only re-exports implementation symbols; storage, execution ownership
//! and format admission remain with their defining modules.

// Flat internal namespace for the authenticated emitted symbol names.
pub(crate) use std::cell::RefCell;
pub(crate) use crate::numeric::*;
pub(crate) use crate::pipeline::pool::*;
pub(crate) use crate::image::*;
pub(crate) use crate::projective::*;
pub(crate) use crate::assets::*;
pub(crate) use crate::clock::*;
pub(crate) use crate::linear::code128::*;
pub(crate) use crate::linear::code39::*;
pub(crate) use crate::linear::code93::*;
pub(crate) use crate::linear::ean::*;
pub(crate) use crate::linear::gray::*;
pub(crate) use crate::linear::height::*;
pub(crate) use crate::linear::itf::*;
pub(crate) use crate::linear::seeds::*;
pub(crate) use crate::cnn::*;
pub(crate) use crate::cnn::graph::*;
pub(crate) use crate::cnn::kernels::*;
pub(crate) use crate::qr::algebra::*;
pub(crate) use crate::qr::finder::*;
pub(crate) use crate::qr::frontend::*;
pub(crate) use crate::qr::matrix::*;
pub(crate) use crate::qr::numerics::*;
pub(crate) use crate::qr::tables::*;
pub(crate) use crate::datamatrix::frontend::*;
pub(crate) use crate::datamatrix::matrix::*;
pub(crate) use crate::datamatrix::numerics::*;
pub(crate) use crate::datamatrix::refinement::*;
pub(crate) use crate::datamatrix::tables::*;
pub(crate) use crate::pipeline::decoding::*;
pub(crate) use crate::pipeline::localization::*;
pub(crate) use crate::pipeline::records::*;
pub(crate) use crate::pipeline::scan::*;
pub(crate) use crate::execution::*;
#[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
pub(crate) use crate::execution::arm64::*;
