// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Typed indexed access to embedded immutable recognition tables and parameters.
//! Each include remains a bracket-only primitive array with its own provenance.
//! Indices are element offsets, not bytes; negative, unrepresentable and out-of-range
//! indices panic. Access returns a scalar copy and never allocates a table per call.

//! Immutable model and decoding tables, imported as exact primitive words.
#![allow(non_snake_case)]

/// Return one scalar from the embedded QR_SJIS_PACKED table.
/// Index is an element offset in 0..2961; negative or out-of-range indices panic.
pub fn asset_get_QR_SJIS_PACKED(index: i64) -> i64 { static DATA: [i64; 2961] = include!("QR_SJIS_PACKED.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded QR_GB2312_PACKED table.
/// Index is an element offset in 0..2726; negative or out-of-range indices panic.
pub fn asset_get_QR_GB2312_PACKED(index: i64) -> i64 { static DATA: [i64; 2726] = include!("QR_GB2312_PACKED.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_LAYOUT table.
/// Index is an element offset in 0..210; negative or out-of-range indices panic.
pub fn asset_get_DM_LAYOUT(index: i64) -> i64 { static DATA: [i64; 210] = include!("DM_LAYOUT.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_GF_EXP table.
/// Index is an element offset in 0..255; negative or out-of-range indices panic.
pub fn asset_get_DM_GF_EXP(index: i64) -> i64 { static DATA: [i64; 255] = include!("DM_GF_EXP.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_GF_LOG table.
/// Index is an element offset in 0..256; negative or out-of-range indices panic.
pub fn asset_get_DM_GF_LOG(index: i64) -> i64 { static DATA: [i64; 256] = include!("DM_GF_LOG.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_SINGLE_PACKED table.
/// Index is an element offset in 0..1707; negative or out-of-range indices panic.
pub fn asset_get_DM_SINGLE_PACKED(index: i64) -> i64 { static DATA: [i64; 1707] = include!("DM_SINGLE_PACKED.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_PAIR_PACKED table.
/// Index is an element offset in 0..32088; negative or out-of-range indices panic.
pub fn asset_get_DM_PAIR_PACKED(index: i64) -> i64 { static DATA: [i64; 32088] = include!("DM_PAIR_PACKED.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded DM_GB_RANGES table.
/// Index is an element offset in 0..621; negative or out-of-range indices panic.
pub fn asset_get_DM_GB_RANGES(index: i64) -> i64 { static DATA: [i64; 621] = include!("DM_GB_RANGES.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded CNN_PARAMETERS table.
/// Index is an element offset in 0..50656; negative or out-of-range indices panic.
pub fn asset_get_CNN_PARAMETERS(index: i64) -> f32 { static DATA: [f32; 50656] = include!("CNN_PARAMETERS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_DIGITS table.
/// Index is an element offset in 0..67200; negative or out-of-range indices panic.
pub fn asset_get_GRAY_DIGITS(index: i64) -> f32 { static DATA: [f32; 67200] = include!("GRAY_DIGITS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_DIGIT_AXIS table.
/// Index is an element offset in 0..28; negative or out-of-range indices panic.
pub fn asset_get_GRAY_DIGIT_AXIS(index: i64) -> f64 { static DATA: [f64; 28] = include!("GRAY_DIGIT_AXIS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_DIGIT_NORM table.
/// Index is an element offset in 0..2400; negative or out-of-range indices panic.
pub fn asset_get_GRAY_DIGIT_NORM(index: i64) -> f32 { static DATA: [f32; 2400] = include!("GRAY_DIGIT_NORM.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_DIGIT_X table.
/// Index is an element offset in 0..28; negative or out-of-range indices panic.
pub fn asset_get_GRAY_DIGIT_X(index: i64) -> f64 { static DATA: [f64; 28] = include!("GRAY_DIGIT_X.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_0_AXIS table.
/// Index is an element offset in 0..14; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_0_AXIS(index: i64) -> f64 { static DATA: [f64; 14] = include!("GRAY_GUARD_0_AXIS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_0_NORM table.
/// Index is an element offset in 0..12; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_0_NORM(index: i64) -> f64 { static DATA: [f64; 12] = include!("GRAY_GUARD_0_NORM.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_0_TABLE table.
/// Index is an element offset in 0..168; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_0_TABLE(index: i64) -> f64 { static DATA: [f64; 168] = include!("GRAY_GUARD_0_TABLE.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_0_X table.
/// Index is an element offset in 0..14; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_0_X(index: i64) -> f64 { static DATA: [f64; 14] = include!("GRAY_GUARD_0_X.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_1_AXIS table.
/// Index is an element offset in 0..10; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_1_AXIS(index: i64) -> f64 { static DATA: [f64; 10] = include!("GRAY_GUARD_1_AXIS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_1_NORM table.
/// Index is an element offset in 0..12; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_1_NORM(index: i64) -> f64 { static DATA: [f64; 12] = include!("GRAY_GUARD_1_NORM.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_1_TABLE table.
/// Index is an element offset in 0..120; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_1_TABLE(index: i64) -> f64 { static DATA: [f64; 120] = include!("GRAY_GUARD_1_TABLE.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_1_X table.
/// Index is an element offset in 0..10; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_1_X(index: i64) -> f64 { static DATA: [f64; 10] = include!("GRAY_GUARD_1_X.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_2_AXIS table.
/// Index is an element offset in 0..14; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_2_AXIS(index: i64) -> f64 { static DATA: [f64; 14] = include!("GRAY_GUARD_2_AXIS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_2_NORM table.
/// Index is an element offset in 0..12; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_2_NORM(index: i64) -> f64 { static DATA: [f64; 12] = include!("GRAY_GUARD_2_NORM.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_2_TABLE table.
/// Index is an element offset in 0..168; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_2_TABLE(index: i64) -> f64 { static DATA: [f64; 168] = include!("GRAY_GUARD_2_TABLE.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_GUARD_2_X table.
/// Index is an element offset in 0..14; negative or out-of-range indices panic.
pub fn asset_get_GRAY_GUARD_2_X(index: i64) -> f64 { static DATA: [f64; 14] = include!("GRAY_GUARD_2_X.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_MODELS table.
/// Index is an element offset in 0..24; negative or out-of-range indices panic.
pub fn asset_get_GRAY_MODELS(index: i64) -> f64 { static DATA: [f64; 24] = include!("GRAY_MODELS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_PARITY table.
/// Index is an element offset in 0..60; negative or out-of-range indices panic.
pub fn asset_get_GRAY_PARITY(index: i64) -> i64 { static DATA: [i64; 60] = include!("GRAY_PARITY.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_PHASES table.
/// Index is an element offset in 0..5; negative or out-of-range indices panic.
pub fn asset_get_GRAY_PHASES(index: i64) -> f64 { static DATA: [f64; 5] = include!("GRAY_PHASES.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_PHASE_PENALTY table.
/// Index is an element offset in 0..5; negative or out-of-range indices panic.
pub fn asset_get_GRAY_PHASE_PENALTY(index: i64) -> f32 { static DATA: [f32; 5] = include!("GRAY_PHASE_PENALTY.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_POSITIONS table.
/// Index is an element offset in 0..1024; negative or out-of-range indices panic.
pub fn asset_get_GRAY_POSITIONS(index: i64) -> f64 { static DATA: [f64; 1024] = include!("GRAY_POSITIONS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_UNIT_DIGITS table.
/// Index is an element offset in 0..67200; negative or out-of-range indices panic.
pub fn asset_get_GRAY_UNIT_DIGITS(index: i64) -> f32 { static DATA: [f32; 67200] = include!("GRAY_UNIT_DIGITS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_WARPS table.
/// Index is an element offset in 0..39; negative or out-of-range indices panic.
pub fn asset_get_GRAY_WARPS(index: i64) -> f64 { static DATA: [f64; 39] = include!("GRAY_WARPS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_WARP_PENALTY table.
/// Index is an element offset in 0..13; negative or out-of-range indices panic.
pub fn asset_get_GRAY_WARP_PENALTY(index: i64) -> f32 { static DATA: [f32; 13] = include!("GRAY_WARP_PENALTY.rs"); DATA[usize::try_from(index).expect("negative asset index")] }

/// Return one scalar from the embedded GRAY_WIDTH_FACTORS table.
/// Index is an element offset in 0..36; negative or out-of-range indices panic.
pub fn asset_get_GRAY_WIDTH_FACTORS(index: i64) -> f64 { static DATA: [f64; 36] = include!("GRAY_WIDTH_FACTORS.rs"); DATA[usize::try_from(index).expect("negative asset index")] }
