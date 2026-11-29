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
