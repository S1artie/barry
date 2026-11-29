// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Wasm SIMD specializations with scalar-order compatibility guards.
//! Lanes represent independent outputs, not a reordered horizontal reduction.
//! Input-channel accumulation retains separate multiply and add instructions.
//! Range and overlap checks decline unsupported spans before mutation so the scalar
//! path can retain its sequential read-after-write semantics.

//! Standard Wasm SIMD pointwise leaves; no relaxed SIMD or global target flags.
//!
//! Both serial and threaded artifacts containing this module require standard
//! WebAssembly SIMD (simd128). Record that requirement with actual browser and
//! product fingerprints in build/proof metadata. Unsupported argument shapes,
//! not unsupported engines, use the unchanged scalar path.
use crate::algorithm::asset_get_CNN_PARAMETERS;
use core::arch::wasm32::*;

/// Attempt the architecture-specific pointwise four leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
pub(super) fn try_cnn_pointwise_four(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) -> bool {
    // SAFETY: this artifact explicitly requires standard Wasm SIMD support.
    unsafe { pointwise::<false>(arena, source, target, incoming, area, weights, bias) }
}

/// Attempt the architecture-specific pointwise eight leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
pub(super) fn try_cnn_pointwise_eight(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) -> bool {
    // SAFETY: this artifact explicitly requires standard Wasm SIMD support.
    unsafe { pointwise::<true>(arena, source, target, incoming, area, weights, bias) }
}

/// Vector pointwise leaf after proving full source/target/weight spans and nonaliasing.
/// Requires simd128; unsupported shapes return false before stores.
#[target_feature(enable = "simd128")]
unsafe fn pointwise<const EIGHT: bool>(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) -> bool {
    // Decline invalid/unrepresentable spans rather than changing the original
    // scalar panic position, including partial stores on a short destination.
    // Negative counts/areas and nonstandard indices also keep scalar semantics.
    let (Ok(source), Ok(target), Ok(incoming), Ok(area), Ok(weights)) = (
        usize::try_from(source), usize::try_from(target), usize::try_from(incoming),
        usize::try_from(area), usize::try_from(weights),
    ) else { return false; };
    let width = if EIGHT { 8 } else { 4 };
    let Some(target_end) = target.checked_add(width) else { return false; };
    if target_end > arena.len() { return false; }
    if incoming > 0 {
        let Some(source_end) = (incoming - 1).checked_mul(area)
            .and_then(|n| source.checked_add(n))
            .and_then(|n| n.checked_add(width)) else { return false; };
        if source_end > arena.len() { return false; }
        let Some(weight_end) = weights.checked_add(incoming) else { return false; };
        if i64::try_from(weight_end - 1).is_err() { return false; }
    }
    let ptr = arena.as_mut_ptr();
    let mut sum0 = f32x4_splat(0.0);
    let mut sum1 = f32x4_splat(0.0);
    for ic in 0..incoming {
        let coefficient = f32x4_splat(asset_get_CNN_PARAMETERS((weights + ic) as i64));
        let offset = source + ic * area;
        // SAFETY: checked final span bounds every nonnegative channel offset.
        // All source reads precede every destination write, including aliases.
        let product0 = f32x4_mul(unsafe { v128_load(ptr.add(offset).cast()) }, coefficient);
        sum0 = f32x4_add(sum0, product0);
        if EIGHT {
            let product1 = f32x4_mul(unsafe { v128_load(ptr.add(offset + 4).cast()) }, coefficient);
            sum1 = f32x4_add(sum1, product1);
        }
    }
    if bias >= 0 {
        let coefficient = f32x4_splat(asset_get_CNN_PARAMETERS(bias));
        sum0 = f32x4_add(sum0, coefficient);
        if EIGHT { sum1 = f32x4_add(sum1, coefficient); }
    }
    // Standard SIMD arithmetic may choose NaN payloads differently from scalar
    // Wasm. Replay the original scalar recurrence only for a NaN result, BEFORE
    // any stores. No input scan, payload normalization or tolerance is involved.
    // A NaN in this multiply/add-only recurrence cannot subsequently disappear.
    if v128_any_true(f32x4_ne(sum0, sum0))
        || (EIGHT && v128_any_true(f32x4_ne(sum1, sum1))) {
        return false;
    }
    // SAFETY: destination span is checked; every source read has finished.
    unsafe { v128_store(ptr.add(target).cast(), sum0); }
    if EIGHT { unsafe { v128_store(ptr.add(target + 4).cast(), sum1); } }
    true
}


/// Attempt the architecture-specific accumulate row leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
#[cfg(not(feature = "wasm-threads"))]
pub(super) fn try_cnn_accumulate_row(arena: &mut [f32], source: i64, target: i64, input_size: i64, output_size: i64, stride: i64, shift: i64, coefficient: f32) -> bool {
    // SAFETY: this serial artifact explicitly requires standard simd128.
    unsafe { accumulate_row(arena, source, target, input_size, output_size, stride, shift, coefficient) }
}

// Deliberately outside the simd128 target-feature function and never inlined.
// One lane has no loop/vectorizable recurrence; retain scalar Wasm NaN payload
// selection and the original separately rounded multiply then add.
/// Perform one scalar multiply then add outside the vector feature function to preserve NaN selection.
#[cfg(not(feature = "wasm-threads"))]
#[inline(never)]
fn accumulate_row_scalar_lane(output: f32, input: f32, coefficient: f32) -> f32 {
    let product = crate::numeric::f32_mul(input, coefficient);
    crate::numeric::f32_add(output, product)
}

/// Vector row leaf after checked stride, span and scalar-intermediate validation.
/// Requires simd128 and disjoint ranges; scalar tails preserve original load/store order.
#[cfg(not(feature = "wasm-threads"))]
#[target_feature(enable = "simd128")]
unsafe fn accumulate_row(arena: &mut [f32], source: i64, target: i64, input_size: i64, output_size: i64, stride: i64, shift: i64, coefficient: f32) -> bool {
    if stride != 1 && stride != 2 { return false; }
    let (Ok(src), Ok(dst), Ok(inputs), Ok(outputs)) = (
        usize::try_from(source), usize::try_from(target),
        usize::try_from(input_size), usize::try_from(output_size),
    ) else { return false; };
    let Some(src_end) = src.checked_add(inputs) else { return false; };
    let Some(dst_end) = dst.checked_add(outputs) else { return false; };
    if src_end > arena.len() || dst_end > arena.len()
        || !(src_end <= dst || dst_end <= src) { return false; }
    // Prove the ORIGINAL scalar expression intermediates, not an algebraically
    // equivalent ceiling division. In particular MIN negation and MAX + stride
    // must decline, even if their eventual clipped interval would be empty.
    let first = if shift < 0 {
        let Some(n) = shift.checked_neg().and_then(|n| n.checked_add(stride))
            .and_then(|n| n.checked_sub(1)) else { return false; };
        n / stride
    } else { 0 };
    let Some(n) = input_size.checked_sub(shift).and_then(|n| n.checked_add(stride))
        .and_then(|n| n.checked_sub(1)) else { return false; };
    let quotient = n / stride;
    let remainder = n % stride;
    let end = if remainder < 0 { quotient - 1 } else { quotient }.min(output_size);
    let first = first.min(end);
    // Even an empty scalar interval evaluates column + 3. Decline negative
    // intervals rather than interpreting them as unsigned or skipping failures.
    if first < 0 || first.checked_add(3).is_none() || end.checked_add(3).is_none() { return false; }
    let first = first as usize;
    let end = end as usize;
    let step = stride as usize;
    if first < end {
        let Some(last_x) = ((end - 1) as i64).checked_mul(stride)
            .and_then(|n| n.checked_add(shift)) else { return false; };
        let Some(first_x) = (first as i64).checked_mul(stride)
            .and_then(|n| n.checked_add(shift)) else { return false; };
        if first_x < 0 || last_x < first_x || last_x >= input_size { return false; }
        if source.checked_add(last_x).is_none() || target.checked_add((end - 1) as i64).is_none() { return false; }
    }
    let ptr = arena.as_mut_ptr();
    let coefficient_vector = f32x4_splat(coefficient);
    let mut column = first;
    while column + 3 < end {
        let sx = ((column as i64) * stride + shift) as usize;
        let input = if step == 1 {
            unsafe { v128_load(ptr.add(src + sx).cast()) }
        } else {
            // Exactly offsets 0/2/4/6: seven readable elements suffice.
            f32x4(arena[src + sx], arena[src + sx + 2], arena[src + sx + 4], arena[src + sx + 6])
        };
        let output = unsafe { v128_load(ptr.add(dst + column).cast()) };
        let product = f32x4_mul(input, coefficient_vector);
        let sum = f32x4_add(output, product);
        // SIMD may select a different NaN payload. No group store has happened
        // yet: use its original loaded operands in the scalar leaf, committing
        // lanes in original order. Never return false/replay earlier groups.
        if v128_any_true(f32x4_ne(sum, sum)) {
            arena[dst + column] = accumulate_row_scalar_lane(
                f32x4_extract_lane::<0>(output), f32x4_extract_lane::<0>(input), coefficient);
            arena[dst + column + 1] = accumulate_row_scalar_lane(
                f32x4_extract_lane::<1>(output), f32x4_extract_lane::<1>(input), coefficient);
            arena[dst + column + 2] = accumulate_row_scalar_lane(
                f32x4_extract_lane::<2>(output), f32x4_extract_lane::<2>(input), coefficient);
            arena[dst + column + 3] = accumulate_row_scalar_lane(
                f32x4_extract_lane::<3>(output), f32x4_extract_lane::<3>(input), coefficient);
        } else {
            unsafe { v128_store(ptr.add(dst + column).cast(), sum); }
        }
        column += 4;
    }
    while column < end {
        let sx = ((column as i64) * stride + shift) as usize;
        arena[dst + column] = accumulate_row_scalar_lane(
            arena[dst + column], arena[src + sx], coefficient);
        column += 1;
    }
    true
}
