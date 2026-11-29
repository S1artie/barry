// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Numerical boundary regressions for CNN scalar/SIMD dispatch.
//! These cases target expiry publication, strided row tails, overlapping storage,
//! negative zero/NaN activation behavior and empty-input indexing.

use super::*;

/// Capture binary32 bit patterns so tests detect signed-zero and rounding differences.
fn bits(values: &[f32]) -> Vec<u32> {
    values.iter().map(|value| value.to_bits()).collect()
}

/// Regression contract: expired normalization does not publish or fall back.
#[test]
fn expired_normalization_does_not_publish_or_fall_back() {
    let mut arena = crate::buffers::filled_f32(0.0, 136);
    for (i, value) in arena.iter_mut().enumerate() { *value = (i as f32 - 68.0) / 32.0; }
    let before = bits(&arena);
    assert!(!cnn_groupnorm_relu_span(&mut arena, 4, 8, 4, 108, 120, f64::NEG_INFINITY, 0, 4));
    assert_eq!(bits(&arena), before);
    assert!(cnn_groupnorm_relu_span(&mut arena, 4, 8, 4, 108, 120, f64::INFINITY, 0, 4));
    assert_eq!(bits(&arena[..4]), before[..4]);
    assert_eq!(bits(&arena[132..]), before[132..]);
}

/// Regression contract: stride two row ends at seventh sample without overread.
#[test]
fn stride_two_row_ends_at_seventh_sample_without_overread() {
    // The final SIMD gather needs seven samples, not an eight-element load.
    let mut arena = crate::buffers::filled_f32(-1.0, 11);
    arena[4..].copy_from_slice(&[1.0, 100.0, 2.0, 100.0, 3.0, 100.0, 4.0]);
    cnn_accumulate_row(&mut arena, 4, 0, 7, 4, 2, 0, 2.0);
    assert_eq!(&arena[..4], &[1.0, 3.0, 5.0, 7.0]);
    assert_eq!(&arena[4..], &[1.0, 100.0, 2.0, 100.0, 3.0, 100.0, 4.0]);
}

/// Regression contract: overlapping row reads observe previous stores.
#[test]
fn overlapping_row_reads_observe_previous_stores() {
    let mut arena = crate::buffers::filled_f32(0.0, 6);
    arena.copy_from_slice(&[1.0, 2.0, 3.0, 4.0, 5.0, 6.0]);
    cnn_accumulate_row(&mut arena, 0, 1, 5, 5, 1, 0, 1.0);
    assert_eq!(&arena[..], &[1.0, 3.0, 6.0, 10.0, 15.0, 21.0]);
}

/// Regression contract: affine relu preserves negative zero and unordered nan.
#[test]
fn affine_relu_preserves_negative_zero_and_unordered_nan() {
    let mut arena = crate::buffers::filled_f32(0.0, 4);
    arena.copy_from_slice(&[-0.0_f32, f32::from_bits(0x7fc12345), -2.0, 2.0]);
    assert!(cnn_affine_relu(&mut arena, 0, 4, 0.0, 1.0, 1.0, -0.0, f64::INFINITY));
    assert_eq!(arena[0].to_bits(), 0x80000000);
    assert!(arena[1].is_nan());
    assert_eq!(arena[2].to_bits(), 0);
    assert_eq!(arena[3], 2.0);
}

/// Regression contract: pointwise empty inputs do not read unused negative indices.
#[test]
fn pointwise_empty_inputs_do_not_read_unused_negative_indices() {
    let mut arena = crate::buffers::filled_f32(9.0, 16);
    cnn_pointwise_eight(&mut arena, -37, 0, 0, -11, -19, -1);
    cnn_pointwise_four(&mut arena, -37, 8, 0, -11, -19, -1);
    assert_eq!(bits(&arena[..12]), vec![0; 12]);
    assert_eq!(&arena[12..], &[9.0; 4]);
}
