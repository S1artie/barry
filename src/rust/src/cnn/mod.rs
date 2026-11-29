// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! CNN proposal records shared by graph inference and matrix/linear decoding.
//! The network produces candidate geometry, not decoded payloads. Records retain
//! pixel-space corners, clipped bounds and matrix hints; later frontends validate
//! the symbol structure and payload independently.

pub(crate) mod graph;
pub(crate) mod kernels;
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.

/// Pool-retained localization proposal with fitted geometry and decoder admission hints.
#[derive(Debug)]
pub struct CNNRegion {
    /// Four fitted image-pixel (x,y) pairs; geometry is not clipped to integer bounds.
    pub corners: crate::buffers::F64Buffer,
    /// Inclusive clipped left pixel bound.
    pub left: i64,
    /// Inclusive clipped top pixel bound.
    pub top: i64,
    /// Exclusive clipped right pixel bound.
    pub right: i64,
    /// Exclusive clipped bottom pixel bound.
    pub bottom: i64,
    /// Proposal orientation in radians modulo pi.
    pub angle: f64,
    /// Accumulated proposal support count.
    pub support: i64,
    /// Proposal ranking score; not a calibrated probability contract.
    pub score: f64,
    /// Internal specialist/category hint carried with the proposal.
    pub specialist: i64,
    /// Proposal quality statistic used by later selection.
    pub quality: f64,
    /// Internal matrix-family hint, interpreted by matrix admission.
    pub matrix_family: i64,
    /// Hinted matrix row count in modules.
    pub matrix_rows: i64,
    /// Hinted matrix column count in modules.
    pub matrix_columns: i64,
    /// Matrix size hint retained for frontend admission.
    pub matrix_size: i64,
    /// Possible QR physical models supported by source evidence; empty on generic proposals.
    pub(crate) qr_subtypes: crate::QrSubtypeSet,
    /// Internal source-origin tag for matrix recovery.
    pub matrix_origin: i64,
    /// Internal matrix intensity-polarity hint.
    pub matrix_polarity: i64,
    /// Matrix binarization threshold in grayscale intensity units.
    pub matrix_threshold: f64,
    /// Matrix contrast estimate in grayscale intensity units.
    pub matrix_contrast: f64,
    /// Matrix geometric/error hint retained for admission.
    pub matrix_error: f64,
}

impl CNNRegion {
    /// Allocate eight corner coordinates and initialize proposal/matrix hints to their constructor sentinels.
    pub fn new() -> Self {
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_left = 0;
        let mut __field_top = 0;
        let mut __field_right = 0;
        let mut __field_bottom = 0;
        let mut __field_angle = 0.0;
        let mut __field_support = 0;
        let mut __field_score = 0.0;
        let mut __field_specialist = 0;
        let mut __field_quality = 0.0;
        let mut __field_matrix_family = 0;
        let mut __field_matrix_rows = 0;
        let mut __field_matrix_columns = 0;
        let mut __field_matrix_size = 0;
        let mut __field_matrix_origin = 0;
        let mut __field_matrix_polarity = 0;
        let mut __field_matrix_threshold = 0.0;
        let mut __field_matrix_contrast = 0.0;
        let mut __field_matrix_error = 0.0;
        '__ctor_8: {
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_left = 0_i64;
            __field_top = 0_i64;
            __field_right = 0_i64;
            __field_bottom = 0_i64;
            __field_angle = 0.0_f64;
            __field_support = 1_i64;
            __field_score = 0.0_f64;
            __field_specialist = 0_i64;
            __field_quality = 0.0_f64;
            __field_matrix_family = 0_i64;
            __field_matrix_rows = 0_i64;
            __field_matrix_columns = 0_i64;
            __field_matrix_size = 0_i64;
            __field_matrix_origin = 0_i64;
            __field_matrix_polarity = 0_i64;
            __field_matrix_threshold = 127.5_f64;
            __field_matrix_contrast = 255.0_f64;
            __field_matrix_error = 0.0_f64;
        }
        CNNRegion {
            corners: __field_corners,
            left: __field_left,
            top: __field_top,
            right: __field_right,
            bottom: __field_bottom,
            angle: __field_angle,
            support: __field_support,
            score: __field_score,
            specialist: __field_specialist,
            quality: __field_quality,
            matrix_family: __field_matrix_family,
            matrix_rows: __field_matrix_rows,
            matrix_columns: __field_matrix_columns,
            matrix_size: __field_matrix_size,
            qr_subtypes: crate::QrSubtypeSet::EMPTY,
            matrix_origin: __field_matrix_origin,
            matrix_polarity: __field_matrix_polarity,
            matrix_threshold: __field_matrix_threshold,
            matrix_contrast: __field_matrix_contrast,
            matrix_error: __field_matrix_error,
        }
    }
}
