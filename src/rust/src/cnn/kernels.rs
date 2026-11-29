// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! CNN arithmetic, resampling and proposal extraction over retained scratch.
//! Arena offsets and lengths count f32 elements; feature maps use contiguous spatial
//! planes per channel. Explicit binary32 operations preserve reduction order and
//! non-fused rounding. SIMD paths must preserve scalar dependencies or decline.
//! Deadline returns can leave scratch partially written: callers must honor the
//! completion flag before publishing a graph or proposal set.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

#[cfg(test)]
#[path = "numerical_tests.rs"]
mod numerical_tests;

#[cfg(target_arch = "wasm32")]
#[path = "wasm_simd.rs"]
mod wasm_simd;

/// Element offset of the input bank in the retained binary32 arena; not a byte offset.
pub const CNN_INPUT: i64 = 0_i64;

/// Element offset of the work a bank in the retained binary32 arena; not a byte offset.
pub const CNN_WORK_A: i64 = 102400_i64;

/// Element offset of the work b bank in the retained binary32 arena; not a byte offset.
pub const CNN_WORK_B: i64 = 512000_i64;

/// Element offset of the saved c4 bank in the retained binary32 arena; not a byte offset.
pub const CNN_SAVED_C4: i64 = 921600_i64;

/// Element offset of the saved c8 bank in the retained binary32 arena; not a byte offset.
pub const CNN_SAVED_C8: i64 = 1075200_i64;

/// Element offset of the saved c16 bank in the retained binary32 arena; not a byte offset.
pub const CNN_SAVED_C16: i64 = 1126400_i64;

/// Element offset of the pyramid a bank in the retained binary32 arena; not a byte offset.
pub const CNN_PYRAMID_A: i64 = 1145600_i64;

/// Element offset of the pyramid b bank in the retained binary32 arena; not a byte offset.
pub const CNN_PYRAMID_B: i64 = 1299200_i64;

/// Element offset of the coarse heads bank in the retained binary32 arena; not a byte offset.
pub const CNN_COARSE_HEADS: i64 = 1452800_i64;

/// Element offset of the fine heads bank in the retained binary32 arena; not a byte offset.
pub const CNN_FINE_HEADS: i64 = 1555200_i64;

/// Element offset of the softmax bank in the retained binary32 arena; not a byte offset.
pub const CNN_SOFTMAX: i64 = 1632000_i64;

/// Clear count binary32 elements beginning at target; indices are arena element offsets.
pub fn cnn_clear_row(arena: &mut [f32], target: i64, count: i64) {
    let mut i: i64 = 0_i64;
    while i < count {
        { let __barry_value = f32((0.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index(target + i); arena[__barry_index] = __barry_value; };
        i += 1_i64;
    }
}

/// Copy forward one element at a time within the arena.
/// Overlapping ranges intentionally observe preceding stores; this is not memmove.
pub fn cnn_copy_block(arena: &mut [f32], source: i64, target: i64, count: i64) {
    let mut i: i64 = 0_i64;
    while i < count {
        { let __barry_value = arena[crate::numeric::checked_scratch_index(source + i)]; let __barry_index = crate::numeric::checked_scratch_index(target + i); arena[__barry_index] = __barry_value; };
        i += 1_i64;
    }
}

/// Add nearest-neighbor resampled source values into a target row using integer floor mapping.
pub fn cnn_upsample_row(arena: &mut [f32], source: i64, target: i64, source_size: i64, target_size: i64) {
    let mut column: i64 = 0_i64;
    while column < target_size {
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index(target + column)], arena[crate::numeric::checked_scratch_index(source + ({ let __barry_left: i64 = column * source_size; let __barry_right: i64 = target_size; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }))]); let __barry_index = crate::numeric::checked_scratch_index(target + column); arena[__barry_index] = __barry_value; };
        column += 1_i64;
    }
}

/// Accumulate eight independent pointwise outputs per spatial position.
/// SIMD may handle eligible disjoint spans; otherwise scalar channel order is retained.
pub fn cnn_pointwise_eight(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) {
    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
    if crate::execution::arm64::try_cnn_pointwise_eight(arena, source, target, incoming, area, weights, bias) {
        return;
    }
    #[cfg(target_arch = "wasm32")]
    if wasm_simd::try_cnn_pointwise_eight(arena, source, target, incoming, area, weights, bias) {
        return;
    }
    cnn_pointwise_eight_scalar(arena, source, target, incoming, area, weights, bias);
}

/// Scalar reference for pointwise eight.
/// Preserves element/channel iteration and explicit binary32 operation boundaries.
pub(crate) fn cnn_pointwise_eight_scalar(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) {
    let mut ic: i64 = 0_i64;
    let mut offset: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut total1: f32 = f32((0.0_f64) as f64);
    let mut total2: f32 = f32((0.0_f64) as f64);
    let mut total3: f32 = f32((0.0_f64) as f64);
    let mut total4: f32 = f32((0.0_f64) as f64);
    let mut total5: f32 = f32((0.0_f64) as f64);
    let mut total6: f32 = f32((0.0_f64) as f64);
    let mut total7: f32 = f32((0.0_f64) as f64);
    let mut coefficient: f32 = f32((0.0_f64) as f64);
    while ic < incoming {
        coefficient = asset_get_CNN_PARAMETERS(weights + ic);
        offset = source + (ic * area);
        total = f32_add(total, f32_mul(arena[crate::numeric::checked_scratch_index(offset)], coefficient));
        total1 = f32_add(total1, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 1_i64)], coefficient));
        total2 = f32_add(total2, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 2_i64)], coefficient));
        total3 = f32_add(total3, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 3_i64)], coefficient));
        total4 = f32_add(total4, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 4_i64)], coefficient));
        total5 = f32_add(total5, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 5_i64)], coefficient));
        total6 = f32_add(total6, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 6_i64)], coefficient));
        total7 = f32_add(total7, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 7_i64)], coefficient));
        ic += 1_i64;
    }
    if bias >= 0_i64 {
        coefficient = asset_get_CNN_PARAMETERS(bias);
        total = f32_add(total, coefficient);
        total1 = f32_add(total1, coefficient);
        total2 = f32_add(total2, coefficient);
        total3 = f32_add(total3, coefficient);
        total4 = f32_add(total4, coefficient);
        total5 = f32_add(total5, coefficient);
        total6 = f32_add(total6, coefficient);
        total7 = f32_add(total7, coefficient);
    }
    { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(target); arena[__barry_index] = __barry_value; };
    { let __barry_value = total1; let __barry_index = crate::numeric::checked_scratch_index(target + 1_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total2; let __barry_index = crate::numeric::checked_scratch_index(target + 2_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total3; let __barry_index = crate::numeric::checked_scratch_index(target + 3_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total4; let __barry_index = crate::numeric::checked_scratch_index(target + 4_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total5; let __barry_index = crate::numeric::checked_scratch_index(target + 5_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total6; let __barry_index = crate::numeric::checked_scratch_index(target + 6_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total7; let __barry_index = crate::numeric::checked_scratch_index(target + 7_i64); arena[__barry_index] = __barry_value; };
}

/// Accumulate a shifted, strided source row multiplied by one coefficient.
/// SIMD declines unsafe overlap/tails so scalar read-after-write order is preserved.
pub fn cnn_accumulate_row(arena: &mut [f32], source: i64, target: i64, input_size: i64, output_size: i64, stride: i64, shift: i64, coefficient: f32) {
    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
    if crate::execution::arm64::try_cnn_accumulate_row(arena, source, target, input_size, output_size, stride, shift, coefficient) {
        return;
    }
    #[cfg(all(target_arch = "wasm32", not(feature = "wasm-threads")))]
    if wasm_simd::try_cnn_accumulate_row(arena, source, target, input_size, output_size, stride, shift, coefficient) {
        return;
    }
    cnn_accumulate_row_scalar(arena, source, target, input_size, output_size, stride, shift, coefficient);
}

/// Scalar reference for accumulate row.
/// Preserves element/channel iteration and explicit binary32 operation boundaries.
pub(crate) fn cnn_accumulate_row_scalar(arena: &mut [f32], source: i64, target: i64, input_size: i64, output_size: i64, stride: i64, shift: i64, coefficient: f32) {
    let mut column: i64 = 0_i64;
    let mut end: i64 = output_size;
    let mut sx: i64 = 0_i64;
    if shift < 0_i64 {
        column = { let __barry_left: i64 = ((-shift) + stride) - 1_i64; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    }
    end = { let __barry_left: i64 = ((input_size - shift) + stride) - 1_i64; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    if end > output_size {
        end = output_size;
    }
    if column > end {
        column = end;
    }
    while (column + 3_i64) < end {
        sx = (column * stride) + shift;
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index(target + column)], f32_mul(arena[crate::numeric::checked_scratch_index(source + sx)], coefficient)); let __barry_index = crate::numeric::checked_scratch_index(target + column); arena[__barry_index] = __barry_value; };
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index((target + column) + 1_i64)], f32_mul(arena[crate::numeric::checked_scratch_index((source + sx) + stride)], coefficient)); let __barry_index = crate::numeric::checked_scratch_index((target + column) + 1_i64); arena[__barry_index] = __barry_value; };
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index((target + column) + 2_i64)], f32_mul(arena[crate::numeric::checked_scratch_index((source + sx) + (stride * 2_i64))], coefficient)); let __barry_index = crate::numeric::checked_scratch_index((target + column) + 2_i64); arena[__barry_index] = __barry_value; };
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index((target + column) + 3_i64)], f32_mul(arena[crate::numeric::checked_scratch_index((source + sx) + (stride * 3_i64))], coefficient)); let __barry_index = crate::numeric::checked_scratch_index((target + column) + 3_i64); arena[__barry_index] = __barry_value; };
        column += 4_i64;
    }
    while column < end {
        sx = (column * stride) + shift;
        { let __barry_value = f32_add(arena[crate::numeric::checked_scratch_index(target + column)], f32_mul(arena[crate::numeric::checked_scratch_index(source + sx)], coefficient)); let __barry_index = crate::numeric::checked_scratch_index(target + column); arena[__barry_index] = __barry_value; };
        column += 1_i64;
    }
}

/// Accumulate four independent pointwise outputs per spatial position with scalar-order rounding.
pub fn cnn_pointwise_four(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) {
    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
    if crate::execution::arm64::try_cnn_pointwise_four(arena, source, target, incoming, area, weights, bias) {
        return;
    }
    #[cfg(target_arch = "wasm32")]
    if wasm_simd::try_cnn_pointwise_four(arena, source, target, incoming, area, weights, bias) {
        return;
    }
    cnn_pointwise_four_scalar(arena, source, target, incoming, area, weights, bias);
}

/// Scalar reference for pointwise four.
/// Preserves element/channel iteration and explicit binary32 operation boundaries.
pub(crate) fn cnn_pointwise_four_scalar(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) {
    let mut ic: i64 = 0_i64;
    let mut offset: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut total1: f32 = f32((0.0_f64) as f64);
    let mut total2: f32 = f32((0.0_f64) as f64);
    let mut total3: f32 = f32((0.0_f64) as f64);
    let mut coefficient: f32 = f32((0.0_f64) as f64);
    while ic < incoming {
        coefficient = asset_get_CNN_PARAMETERS(weights + ic);
        offset = source + (ic * area);
        total = f32_add(total, f32_mul(arena[crate::numeric::checked_scratch_index(offset)], coefficient));
        total1 = f32_add(total1, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 1_i64)], coefficient));
        total2 = f32_add(total2, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 2_i64)], coefficient));
        total3 = f32_add(total3, f32_mul(arena[crate::numeric::checked_scratch_index(offset + 3_i64)], coefficient));
        ic += 1_i64;
    }
    if bias >= 0_i64 {
        coefficient = asset_get_CNN_PARAMETERS(bias);
        total = f32_add(total, coefficient);
        total1 = f32_add(total1, coefficient);
        total2 = f32_add(total2, coefficient);
        total3 = f32_add(total3, coefficient);
    }
    { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(target); arena[__barry_index] = __barry_value; };
    { let __barry_value = total1; let __barry_index = crate::numeric::checked_scratch_index(target + 1_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total2; let __barry_index = crate::numeric::checked_scratch_index(target + 2_i64); arena[__barry_index] = __barry_value; };
    { let __barry_value = total3; let __barry_index = crate::numeric::checked_scratch_index(target + 3_i64); arena[__barry_index] = __barry_value; };
}

/// Apply the fixed input stem to all output-channel spans before the original deadline.
pub fn cnn_stem(arena: &mut [f32], source: i64, target: i64, channels: i64, weights: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = channels; let __barry_arg_4 = weights; let __barry_arg_5 = deadline; let __barry_arg_6 = 0_i64; let __barry_arg_7 = channels; cnn_stem_span(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
}

/// Compute a half-open output-channel span of the fixed input stem into arena scratch.
pub fn cnn_stem_span(arena: &mut [f32], source: i64, target: i64, _channels: i64, weights: i64, deadline: f64, start: i64, end: i64) -> bool {
    let mut channel: i64 = start;
    let mut row: i64 = 0_i64;
    let mut ky: i64 = 0_i64;
    let mut kx: i64 = 0_i64;
    let mut sy: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    while channel < end {
        row = 0_i64;
        while row < 160_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            { let __barry_arg_1 = (target + (channel * 25600_i64)) + (row * 160_i64); let __barry_arg_2 = 160_i64; cnn_clear_row(&mut *arena, __barry_arg_1, __barry_arg_2) };
            ky = 0_i64;
            while ky < 3_i64 {
                sy = ((row * 2_i64) + ky) - 1_i64;
                if (sy >= 0_i64) && (sy < 320_i64) {
                    kx = 0_i64;
                    while kx < 3_i64 {
                        total = asset_get_CNN_PARAMETERS(((weights + (channel * 9_i64)) + (ky * 3_i64)) + kx);
                        { let __barry_arg_1 = source + (sy * 320_i64); let __barry_arg_2 = (target + (channel * 25600_i64)) + (row * 160_i64); let __barry_arg_3 = 320_i64; let __barry_arg_4 = 160_i64; let __barry_arg_5 = 2_i64; let __barry_arg_6 = kx - 1_i64; let __barry_arg_7 = total; cnn_accumulate_row(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
                        kx += 1_i64;
                    }
                }
                ky += 1_i64;
            }
            row += 1_i64;
        }
        channel += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Apply depthwise spatial convolution to all channels, optionally rectifying intermediate values.
pub fn cnn_depthwise(arena: &mut [f32], source: i64, target: i64, channels: i64, size: i64, stride: i64, kernel: i64, weights: i64, intermediate_relu: bool, deadline: f64) -> bool {
    return { let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = channels; let __barry_arg_4 = size; let __barry_arg_5 = stride; let __barry_arg_6 = kernel; let __barry_arg_7 = weights; let __barry_arg_8 = intermediate_relu; let __barry_arg_9 = deadline; let __barry_arg_10 = 0_i64; let __barry_arg_11 = channels; cnn_depthwise_span(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11) };
}

/// Compute depthwise convolution for channels [start,end), with kernel/stride in spatial elements.
pub fn cnn_depthwise_span(arena: &mut [f32], source: i64, target: i64, _channels: i64, size: i64, stride: i64, kernel: i64, weights: i64, intermediate_relu: bool, deadline: f64, start: i64, end: i64) -> bool {
    let output_size: i64 = { let __barry_left: i64 = size; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let padding: i64 = { let __barry_left: i64 = kernel; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let mut channel: i64 = start;
    let mut row: i64 = 0_i64;
    let mut column: i64 = 0_i64;
    let mut ky: i64 = 0_i64;
    let mut kx: i64 = 0_i64;
    let mut sy: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    while channel < end {
        row = 0_i64;
        while row < output_size {
            if perf_counter() >= deadline {
                return false;
            }
            { let __barry_arg_1 = (target + ((channel * output_size) * output_size)) + (row * output_size); let __barry_arg_2 = output_size; cnn_clear_row(&mut *arena, __barry_arg_1, __barry_arg_2) };
            ky = 0_i64;
            while ky < kernel {
                sy = ((row * stride) + ky) - padding;
                if (sy >= 0_i64) && (sy < size) {
                    kx = 0_i64;
                    while kx < kernel {
                        total = asset_get_CNN_PARAMETERS(((weights + ((channel * kernel) * kernel)) + (ky * kernel)) + kx);
                        { let __barry_arg_1 = (source + ((channel * size) * size)) + (sy * size); let __barry_arg_2 = (target + ((channel * output_size) * output_size)) + (row * output_size); let __barry_arg_3 = size; let __barry_arg_4 = output_size; let __barry_arg_5 = stride; let __barry_arg_6 = kx - padding; let __barry_arg_7 = total; cnn_accumulate_row(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
                        kx += 1_i64;
                    }
                }
                ky += 1_i64;
            }
            if intermediate_relu {
                column = 0_i64;
                while column < output_size {
                    if arena[crate::numeric::checked_scratch_index(((target + ((channel * output_size) * output_size)) + (row * output_size)) + column)] < f32((0.0_f64) as f64) {
                        { let __barry_value = f32((0.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index(((target + ((channel * output_size) * output_size)) + (row * output_size)) + column); arena[__barry_index] = __barry_value; };
                    }
                    column += 1_i64;
                }
            }
            row += 1_i64;
        }
        channel += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Mix incoming channel planes into outgoing planes using embedded weights and biases.
pub fn cnn_pointwise(arena: &mut [f32], source: i64, target: i64, incoming: i64, outgoing: i64, size: i64, weights: i64, bias: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = incoming; let __barry_arg_4 = outgoing; let __barry_arg_5 = size; let __barry_arg_6 = weights; let __barry_arg_7 = bias; let __barry_arg_8 = deadline; let __barry_arg_9 = 0_i64; let __barry_arg_10 = outgoing; cnn_pointwise_span(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10) };
}

/// Compute pointwise output channels [start,end), retaining incoming-channel accumulation order.
pub fn cnn_pointwise_span(arena: &mut [f32], source: i64, target: i64, incoming: i64, _outgoing: i64, size: i64, weights: i64, bias: i64, deadline: f64, start: i64, end: i64) -> bool {
    let mut channel: i64 = start;
    let mut row: i64 = 0_i64;
    let mut column: i64 = 0_i64;
    let mut ic: i64 = 0_i64;
    let area: i64 = size * size;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut coefficient: f32 = f32((0.0_f64) as f64);
    let mut input_row: i64 = 0_i64;
    let mut output_row: i64 = 0_i64;
    let mut weight_start: i64 = 0_i64;
    let mut bias_index: i64 = -1_i64;
    while channel < end {
        weight_start = weights + (channel * incoming);
        bias_index = -1_i64;
        if bias >= 0_i64 {
            bias_index = bias + channel;
        }
        row = 0_i64;
        while row < size {
            if perf_counter() >= deadline {
                return false;
            }
            input_row = source + (row * size);
            output_row = (target + (channel * area)) + (row * size);
            column = 0_i64;
            while (column + 7_i64) < size {
                { let __barry_arg_1 = input_row + column; let __barry_arg_2 = output_row + column; let __barry_arg_3 = incoming; let __barry_arg_4 = area; let __barry_arg_5 = weight_start; let __barry_arg_6 = bias_index; cnn_pointwise_eight(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
                column += 8_i64;
            }
            while (column + 3_i64) < size {
                { let __barry_arg_1 = input_row + column; let __barry_arg_2 = output_row + column; let __barry_arg_3 = incoming; let __barry_arg_4 = area; let __barry_arg_5 = weight_start; let __barry_arg_6 = bias_index; cnn_pointwise_four(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
                column += 4_i64;
            }
            while column < size {
                total = f32((0.0_f64) as f64);
                ic = 0_i64;
                while ic < incoming {
                    coefficient = asset_get_CNN_PARAMETERS(weight_start + ic);
                    total = f32_add(total, f32_mul(arena[crate::numeric::checked_scratch_index((input_row + (ic * area)) + column)], coefficient));
                    ic += 1_i64;
                }
                if bias >= 0_i64 {
                    total = f32_add(total, asset_get_CNN_PARAMETERS(bias + channel));
                }
                { let __barry_value = total; let __barry_index = crate::numeric::checked_scratch_index(output_row + column); arena[__barry_index] = __barry_value; };
                column += 1_i64;
            }
            row += 1_i64;
        }
        channel += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Return compensated binary32 sum in element order; deadline expiry returns a partial sum.
/// Callers must check the clock before using it as a complete normalization statistic.
pub fn cnn_group_sum(arena: &[f32], start: i64, count: i64, deadline: f64) -> f32 {
    let mut block_start: i64 = 0_i64;
    let mut block_end: i64 = 0_i64;
    let mut i: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut correction: f32 = f32((0.0_f64) as f64);
    let mut adjusted: f32 = f32((0.0_f64) as f64);
    let mut updated: f32 = f32((0.0_f64) as f64);
    while block_start < count {
        if perf_counter() >= deadline {
            return total;
        }
        block_end = block_start + 1024_i64;
        if block_end > count {
            block_end = count;
        }
        i = block_start;
        while i < block_end {
            adjusted = f32_sub(arena[crate::numeric::checked_scratch_index(start + i)], correction);
            updated = f32_add(total, adjusted);
            correction = f32_sub(f32_sub(updated, total), adjusted);
            total = updated;
            i += 1_i64;
        }
        block_start += 1024_i64;
    }
    return total;
}

/// Return compensated binary32 squared deviations from mean, in element order.
/// Expiry returns a partial sum and must be checked by the normalization caller.
pub fn cnn_group_squares(arena: &[f32], start: i64, count: i64, mean: f32, deadline: f64) -> f32 {
    let mut block_start: i64 = 0_i64;
    let mut block_end: i64 = 0_i64;
    let mut i: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut correction: f32 = f32((0.0_f64) as f64);
    let mut delta: f32 = f32((0.0_f64) as f64);
    let mut adjusted: f32 = f32((0.0_f64) as f64);
    let mut updated: f32 = f32((0.0_f64) as f64);
    while block_start < count {
        if perf_counter() >= deadline {
            return total;
        }
        block_end = block_start + 1024_i64;
        if block_end > count {
            block_end = count;
        }
        i = block_start;
        while i < block_end {
            delta = f32_sub(arena[crate::numeric::checked_scratch_index(start + i)], mean);
            adjusted = f32_sub(f32_mul(delta, delta), correction);
            updated = f32_add(total, adjusted);
            correction = f32_sub(f32_sub(updated, total), adjusted);
            total = updated;
            i += 1_i64;
        }
        block_start += 1024_i64;
    }
    return total;
}

/// Apply ((x-mean)*inverse)*scale+bias in place with separate binary32 rounding.
/// Only strictly negative values become zero, retaining negative zero and NaN.
/// False indicates expiry and may leave a partially transformed span.
pub fn cnn_affine_relu(arena: &mut [f32], start: i64, count: i64, mean: f32, inverse: f32, scale: f32, bias: f32, deadline: f64) -> bool {
    let mut block_start: i64 = 0_i64;
    let mut block_end: i64 = 0_i64;
    let mut i: i64 = 0_i64;
    let mut value: f32 = f32((0.0_f64) as f64);
    while block_start < count {
        if perf_counter() >= deadline {
            return false;
        }
        block_end = block_start + 1024_i64;
        if block_end > count {
            block_end = count;
        }
        i = block_start;
        while i < block_end {
            value = f32_add(f32_mul(f32_mul(f32_sub(arena[crate::numeric::checked_scratch_index(start + i)], mean), inverse), scale), bias);
            if value < f32((0.0_f64) as f64) {
                value = f32((0.0_f64) as f64);
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(start + i); arena[__barry_index] = __barry_value; };
            i += 1_i64;
        }
        block_start += 1024_i64;
    }
    return perf_counter() < deadline;
}

/// Normalize four channel groups, then apply learned per-channel affine/ReLU in place.
pub fn cnn_groupnorm_relu(arena: &mut [f32], base: i64, channels: i64, size: i64, weights: i64, biases: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = base; let __barry_arg_2 = channels; let __barry_arg_3 = size; let __barry_arg_4 = weights; let __barry_arg_5 = biases; let __barry_arg_6 = deadline; let __barry_arg_7 = 0_i64; let __barry_arg_8 = 4_i64; cnn_groupnorm_relu_span(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) };
}

/// Normalize groups [start,end) of the four-group layout, using SIMD only when supported.
pub fn cnn_groupnorm_relu_span(arena: &mut [f32], base: i64, channels: i64, size: i64, weights: i64, biases: i64, deadline: f64, start: i64, end: i64) -> bool {
    #[cfg(all(target_arch = "aarch64", not(target_family = "wasm")))]
    if let Some(finished) = crate::execution::arm64::try_cnn_groupnorm_relu_span(arena, base, channels, size, weights, biases, deadline, start, end) {
        return finished;
    }
    cnn_groupnorm_relu_span_scalar(arena, base, channels, size, weights, biases, deadline, start, end)
}

/// Scalar reference for groupnorm relu span.
/// Preserves element/channel iteration and explicit binary32 operation boundaries.
pub(crate) fn cnn_groupnorm_relu_span_scalar(arena: &mut [f32], base: i64, channels: i64, size: i64, weights: i64, biases: i64, deadline: f64, start: i64, end: i64) -> bool {
    let group_size: i64 = { let __barry_left: i64 = (channels * size) * size; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
    let area: i64 = size * size;
    let mut group: i64 = start;
    let mut offset: i64 = 0_i64;
    let mut channel: i64 = 0_i64;
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut mean: f32 = f32((0.0_f64) as f64);
    let mut variance: f32 = f32((0.0_f64) as f64);
    let mut inverse: f32 = f32((0.0_f64) as f64);
    let mut scale: f32 = f32((0.0_f64) as f64);
    let mut bias: f32 = f32((0.0_f64) as f64);
    while group < end {
        offset = base + (group * group_size);
        total = { let __barry_arg_1 = offset; let __barry_arg_2 = group_size; let __barry_arg_3 = deadline; cnn_group_sum(&*arena, __barry_arg_1, __barry_arg_2, __barry_arg_3) };
        if perf_counter() >= deadline {
            return false;
        }
        mean = f32_div(total, f32((group_size) as f64));
        total = { let __barry_arg_1 = offset; let __barry_arg_2 = group_size; let __barry_arg_3 = mean; let __barry_arg_4 = deadline; cnn_group_squares(&*arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
        if perf_counter() >= deadline {
            return false;
        }
        variance = f32_div(total, f32((group_size) as f64));
        inverse = f32_div(f32((1.0_f64) as f64), f32_sqrt(f32_add(variance, f32((1e-05_f64) as f64))));
        channel = group * ({ let __barry_left: i64 = channels; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
        while channel < ((group + 1_i64) * ({ let __barry_left: i64 = channels; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
            offset = base + (channel * area);
            scale = asset_get_CNN_PARAMETERS(weights + channel);
            bias = asset_get_CNN_PARAMETERS(biases + channel);
            if !{ let __barry_arg_1 = offset; let __barry_arg_2 = area; let __barry_arg_3 = mean; let __barry_arg_4 = inverse; let __barry_arg_5 = scale; let __barry_arg_6 = bias; let __barry_arg_7 = deadline; cnn_affine_relu(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7) } {
                return false;
            }
            channel += 1_i64;
        }
        group += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Run depthwise, pointwise and group-normalization stages through the supplied temporary bank.
/// Any unfinished stage stops the chain before its output is consumed by the next stage.
pub fn cnn_separable(arena: &mut [f32], source: i64, temporary: i64, target: i64, incoming: i64, outgoing: i64, size: i64, stride: i64, kernel: i64, depthwise_weights: i64, pointwise_weights: i64, norm_weights: i64, norm_biases: i64, intermediate_relu: bool, deadline: f64) -> bool {
    if !{ let __barry_arg_1 = source; let __barry_arg_2 = temporary; let __barry_arg_3 = incoming; let __barry_arg_4 = size; let __barry_arg_5 = stride; let __barry_arg_6 = kernel; let __barry_arg_7 = depthwise_weights; let __barry_arg_8 = intermediate_relu; let __barry_arg_9 = deadline; cnn_depthwise(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9) } {
        return false;
    }
    if !{ let __barry_arg_1 = temporary; let __barry_arg_2 = target; let __barry_arg_3 = incoming; let __barry_arg_4 = outgoing; let __barry_arg_5 = { let __barry_left: i64 = size; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_arg_6 = pointwise_weights; let __barry_arg_7 = -1_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
        return false;
    }
    return { let __barry_arg_1 = target; let __barry_arg_2 = outgoing; let __barry_arg_3 = { let __barry_left: i64 = size; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }; let __barry_arg_4 = norm_weights; let __barry_arg_5 = norm_biases; let __barry_arg_6 = deadline; cnn_groupnorm_relu(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
}

/// Project lateral pyramid channels and normalize the projected map in the retained arena.
pub fn cnn_lateral(arena: &mut [f32], source: i64, target: i64, incoming: i64, size: i64, weights: i64, norm_weights: i64, norm_biases: i64, deadline: f64) -> bool {
    if !{ let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = incoming; let __barry_arg_4 = 24_i64; let __barry_arg_5 = size; let __barry_arg_6 = weights; let __barry_arg_7 = -1_i64; let __barry_arg_8 = deadline; cnn_pointwise(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
        return false;
    }
    return { let __barry_arg_1 = target; let __barry_arg_2 = 24_i64; let __barry_arg_3 = size; let __barry_arg_4 = norm_weights; let __barry_arg_5 = norm_biases; let __barry_arg_6 = deadline; cnn_groupnorm_relu(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
}

/// Copy count elements in deadline-checked blocks; false may leave a written prefix.
pub fn cnn_copy(arena: &mut [f32], source: i64, target: i64, count: i64, deadline: f64) -> bool {
    let mut i: i64 = 0_i64;
    let mut copied: i64 = 0_i64;
    while i < count {
        if perf_counter() >= deadline {
            return false;
        }
        copied = count - i;
        if copied > 1024_i64 {
            copied = 1024_i64;
        }
        { let __barry_arg_1 = source + i; let __barry_arg_2 = target + i; let __barry_arg_3 = copied; cnn_copy_block(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3) };
        i += 1024_i64;
    }
    return perf_counter() < deadline;
}

/// Add nearest-neighbor upsampled channel maps into the existing target pyramid map.
pub fn cnn_upsample_add(arena: &mut [f32], source: i64, target: i64, source_size: i64, target_size: i64, deadline: f64) -> bool {
    let mut channel: i64 = 0_i64;
    let mut row: i64 = 0_i64;
    while channel < 24_i64 {
        row = 0_i64;
        while row < target_size {
            if perf_counter() >= deadline {
                return false;
            }
            { let __barry_arg_1 = (source + ((channel * source_size) * source_size)) + (({ let __barry_left: i64 = row * source_size; let __barry_right: i64 = target_size; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * source_size); let __barry_arg_2 = (target + ((channel * target_size) * target_size)) + (row * target_size); let __barry_arg_3 = source_size; let __barry_arg_4 = target_size; cnn_upsample_row(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
            row += 1_i64;
        }
        channel += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Evaluate the model's stabilized softplus variant with its small positive floor.
/// The large-value branch and rounded-exponential correction retain the trained graph expression.
pub fn cnn_softplus_value(mut value: f32) -> f32 {
    let mut exponential: f32 = f32((0.0_f64) as f64);
    let mut summed: f32 = f32((0.0_f64) as f64);
    if value <= f32((20.0_f64) as f64) {
        exponential = f32_exp(value);
        summed = f32_add(f32((1.0_f64) as f64), exponential);
        if summed == f32((1.0_f64) as f64) {
            value = exponential;
        } else {
            value = f32_mul(f32_log(summed), f32_div(exponential, f32_sub(summed, f32((1.0_f64) as f64))));
        }
    }
    return f32_add(value, f32((1e-06_f64) as f64));
}

/// Apply the model softplus variant to count arena elements before the original deadline.
pub fn cnn_softplus(arena: &mut [f32], base: i64, count: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = base; let __barry_arg_2 = count; let __barry_arg_3 = deadline; let __barry_arg_4 = 0_i64; let __barry_arg_5 = count; cnn_softplus_span(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
}

/// Apply softplus to the half-open element span [start,end), checking expiry periodically.
pub fn cnn_softplus_span(arena: &mut [f32], base: i64, _count: i64, deadline: f64, start: i64, end: i64) -> bool {
    let mut i: i64 = start;
    while i < end {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        { let __barry_value = cnn_softplus_value(arena[crate::numeric::checked_scratch_index(base + i)]); let __barry_index = crate::numeric::checked_scratch_index(base + i); arena[__barry_index] = __barry_value; };
        i += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Evaluate binary32 logistic activation with explicit exponential/add/divide rounding.
pub fn cnn_sigmoid(x: f32) -> f32 {
    let exponential: f32 = f32_exp(f32_sub(f32((0.0_f64) as f64), x));
    return f32_div(f32((1.0_f64) as f64), f32_add(f32((1.0_f64) as f64), exponential));
}

/// Normalize a nonempty contiguous score span using max-subtracted exponentials.
/// Logarithmic selects log probabilities; false on expiry can leave target scratch
/// partially written and never authorizes publication as a finished distribution.
pub fn cnn_normalize(arena: &mut [f32], source: i64, target: i64, count: i64, logarithmic: bool, deadline: f64) -> bool {
    let mut maximum: f32 = arena[crate::numeric::checked_scratch_index(source)];
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut normalizer: f32 = f32((0.0_f64) as f64);
    let mut exponential: f32 = f32((0.0_f64) as f64);
    let mut i: i64 = 0_i64;
    while i < count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        if arena[crate::numeric::checked_scratch_index(source + i)] > maximum {
            maximum = arena[crate::numeric::checked_scratch_index(source + i)];
        }
        i += 1_i64;
    }
    i = 0_i64;
    while i < count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        exponential = f32_exp(f32_sub(arena[crate::numeric::checked_scratch_index(source + i)], maximum));
        total = f32_add(total, exponential);
        if !logarithmic {
            { let __barry_value = exponential; let __barry_index = crate::numeric::checked_scratch_index(target + i); arena[__barry_index] = __barry_value; };
        }
        i += 1_i64;
    }
    if logarithmic {
        normalizer = f32_log(total);
    }
    i = 0_i64;
    while i < count {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        if logarithmic {
            { let __barry_value = f32_sub(f32_sub(arena[crate::numeric::checked_scratch_index(source + i)], maximum), normalizer); let __barry_index = crate::numeric::checked_scratch_index(target + i); arena[__barry_index] = __barry_value; };
        } else {
            { let __barry_value = f32_div(arena[crate::numeric::checked_scratch_index(target + i)], total); let __barry_index = crate::numeric::checked_scratch_index(target + i); arena[__barry_index] = __barry_value; };
        }
        i += 1_i64;
    }
    return perf_counter() < deadline;
}

/// Write ordinary probabilities for a nonempty score span; completion follows cnn_normalize.
pub fn cnn_softmax(arena: &mut [f32], source: i64, target: i64, count: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = count; let __barry_arg_4 = false; let __barry_arg_5 = deadline; cnn_normalize(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
}

/// Write log probabilities for a nonempty score span; completion follows cnn_normalize.
pub fn cnn_log_softmax(arena: &mut [f32], source: i64, target: i64, count: i64, deadline: f64) -> bool {
    return { let __barry_arg_1 = source; let __barry_arg_2 = target; let __barry_arg_3 = count; let __barry_arg_4 = true; let __barry_arg_5 = deadline; cnn_normalize(&mut *arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
}

/// Allocate count region slots retained by the supplied record pool.
pub fn barry_core__cnn_region_slots(records: &mut RecordPool, count: i64) -> RegionSlots { records.region_slots(count) }

/// Copy proposal geometry and metadata between distinct RefCell-backed region slots.
pub fn barry_core__cnn_copy(destination: &RefCell<CNNRegion>, source: &RefCell<CNNRegion>) {
    for i in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(source.borrow().corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); destination.borrow_mut().corners[__barry_index] = __barry_value; };
    }
    { let __barry_value = source.borrow().left.clone(); destination.borrow_mut().left = __barry_value; };
    { let __barry_value = source.borrow().top.clone(); destination.borrow_mut().top = __barry_value; };
    { let __barry_value = source.borrow().right.clone(); destination.borrow_mut().right = __barry_value; };
    { let __barry_value = source.borrow().bottom.clone(); destination.borrow_mut().bottom = __barry_value; };
    { let __barry_value = source.borrow().angle.clone(); destination.borrow_mut().angle = __barry_value; };
    { let __barry_value = source.borrow().support.clone(); destination.borrow_mut().support = __barry_value; };
    { let __barry_value = source.borrow().score.clone(); destination.borrow_mut().score = __barry_value; };
    { let __barry_value = source.borrow().specialist.clone(); destination.borrow_mut().specialist = __barry_value; };
    { let __barry_value = source.borrow().quality.clone(); destination.borrow_mut().quality = __barry_value; };
    { let __barry_value = source.borrow().matrix_family.clone(); destination.borrow_mut().matrix_family = __barry_value; };
    { let __barry_value = source.borrow().matrix_rows.clone(); destination.borrow_mut().matrix_rows = __barry_value; };
    { let __barry_value = source.borrow().matrix_columns.clone(); destination.borrow_mut().matrix_columns = __barry_value; };
    { let __barry_value = source.borrow().matrix_size.clone(); destination.borrow_mut().matrix_size = __barry_value; };
    let qr_subtypes = source.borrow().qr_subtypes;
    destination.borrow_mut().qr_subtypes = qr_subtypes;
    { let __barry_value = source.borrow().matrix_origin.clone(); destination.borrow_mut().matrix_origin = __barry_value; };
    { let __barry_value = source.borrow().matrix_polarity.clone(); destination.borrow_mut().matrix_polarity = __barry_value; };
    { let __barry_value = source.borrow().matrix_threshold.clone(); destination.borrow_mut().matrix_threshold = __barry_value; };
    { let __barry_value = source.borrow().matrix_contrast.clone(); destination.borrow_mut().matrix_contrast = __barry_value; };
    { let __barry_value = source.borrow().matrix_error.clone(); destination.borrow_mut().matrix_error = __barry_value; };
}

/// Reset matrix-specific proposal hints without replacing the geometric region.
pub fn barry_core__cnn_clear_matrix(region: &RefCell<CNNRegion>) {
    { let __barry_value = 0_i64; region.borrow_mut().matrix_family = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_rows = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_columns = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_size = __barry_value; };
    region.borrow_mut().qr_subtypes = crate::QrSubtypeSet::EMPTY;
    { let __barry_value = 0_i64; region.borrow_mut().matrix_origin = __barry_value; };
    { let __barry_value = 0_i64; region.borrow_mut().matrix_polarity = __barry_value; };
    { let __barry_value = 127.5_f64; region.borrow_mut().matrix_threshold = __barry_value; };
    { let __barry_value = 255.0_f64; region.borrow_mut().matrix_contrast = __barry_value; };
    { let __barry_value = 0.0_f64; region.borrow_mut().matrix_error = __barry_value; };
}

/// Round a finite coordinate to nearest integer with ties to even, using floor parity.
pub fn barry_core__cnn_round(value: f64) -> i64 {
    let mut low = to_i64(&(floor(value)));
    let fraction = value - to_f64(&(low));
    if (fraction > 0.5_f64) || ((fraction == 0.5_f64) && (({ let __barry_left: i64 = low; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64)) {
        low += 1_i64;
    }
    return low;
}

/// Resample a pixel-space window into the fixed 320-square normalized network input.
/// Scale, padding and quarter-turn mapping are applied before bilinear intensity sampling.
/// False on expiry leaves input scratch incomplete.
pub(crate) fn barry_core__cnn_sample(arena: &mut [f32], pixels: BarryGray, width: i64, height: i64, stride: i64, left: f64, top: f64, sx: f64, sy: f64, px: i64, py: i64, rw: i64, rh: i64, quarter_turns: i64, deadline: f64) -> bool {
    let mut wx: f32 = f32((0.0_f64) as f64);
    let mut wy: f32 = f32((0.0_f64) as f64);
    let mut upper: f32 = f32((0.0_f64) as f64);
    let mut lower: f32 = f32((0.0_f64) as f64);
    let mut value: f32 = f32((0.0_f64) as f64);
    let _x: i64;
    let _y: i64;
    for y in 0_i64..320_i64 {
        if perf_counter() >= deadline {
            return false;
        }
        for x in 0_i64..320_i64 {
            { let __barry_value = f32((1.0_f64) as f64); let __barry_index = crate::numeric::checked_scratch_index((y * 320_i64) + x); arena[__barry_index] = __barry_value; };
        }
    }
    for y in 0_i64..rh {
        if perf_counter() >= deadline {
            return false;
        }
        let source_y = maximum(0.0_f64, minimum(to_f64(&((height - 1_i64))), (top + (((to_f64(&(y)) + 0.5_f64) as f64) / (sy as f64))) - 0.5_f64));
        let y0 = to_i64(&(source_y));
        let y1 = minimum(y0 + 1_i64, height - 1_i64);
        wy = f32(((source_y - to_f64(&(y0)))) as f64);
        let mut target = ((y + py) * 320_i64) + px;
        let mut step = 1_i64;
        if quarter_turns == 1_i64 {
            target = ((((rw - 1_i64) + py) * 320_i64) + y) + px;
            step = -320_i64;
        } else if quarter_turns == 2_i64 {
            target = ((((((rh - 1_i64) - y) + py) * 320_i64) + rw) - 1_i64) + px;
            step = -1_i64;
        } else if quarter_turns == 3_i64 {
            target = ((((py * 320_i64) + rh) - 1_i64) - y) + px;
            step = 320_i64;
        }
        for x in 0_i64..rw {
            let source_x = maximum(0.0_f64, minimum(to_f64(&((width - 1_i64))), (left + (((to_f64(&(x)) + 0.5_f64) as f64) / (sx as f64))) - 0.5_f64));
            let x0 = to_i64(&(source_x));
            let x1 = minimum(x0 + 1_i64, width - 1_i64);
            wx = f32(((source_x - to_f64(&(x0)))) as f64);
            upper = f32_add(f32_mul(f32((to_f64(&(pixels.get((y0 * stride) + x0)))) as f64), f32_sub(f32((1.0_f64) as f64), wx)), f32_mul(f32((to_f64(&(pixels.get((y0 * stride) + x1)))) as f64), wx));
            lower = f32_add(f32_mul(f32((to_f64(&(pixels.get((y1 * stride) + x0)))) as f64), f32_sub(f32((1.0_f64) as f64), wx)), f32_mul(f32((to_f64(&(pixels.get((y1 * stride) + x1)))) as f64), wx));
            value = f32_add(f32_mul(upper, f32_sub(f32((1.0_f64) as f64), wy)), f32_mul(lower, wy));
            value = f32_mul(value, f32((((1.0_f64 as f64) / (255.0_f64 as f64))) as f64));
            if value < f32((0.0_f64) as f64) {
                value = f32((0.0_f64) as f64);
            }
            if value > f32((1.0_f64) as f64) {
                value = f32((1.0_f64) as f64);
            }
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(target); arena[__barry_index] = __barry_value; };
            target += step;
        }
    }
    return true;
}

/// Return absolute polygon area from count interleaved x/y vertices via the shoelace sum.
pub fn barry_core__cnn_area(points: &[f64], count: i64) -> f64 {
    let mut area = 0.0_f64;
    if count >= 3_i64 {
        for i in 1_i64..(count - 1_i64) {
            area += ((to_f64(&(points[crate::numeric::checked_scratch_index(i * 2_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(0_i64)]))) * (to_f64(&(points[crate::numeric::checked_scratch_index(((i + 1_i64) * 2_i64) + 1_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(1_i64)])))) - ((to_f64(&(points[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(1_i64)]))) * (to_f64(&(points[crate::numeric::checked_scratch_index((i + 1_i64) * 2_i64)])) - to_f64(&(points[crate::numeric::checked_scratch_index(0_i64)]))));
        }
    }
    if area < 0.0_f64 {
        area = -area;
    }
    return area * 0.5_f64;
}

/// Clip two four-corner polygons using two caller-provided scratch banks and return their overlap area.
pub fn barry_core__cnn_intersection_area(a: &[f64], b: &[f64], first: &mut [f64], second: &mut [f64]) -> f64 {
    let _i: i64;
    for i in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(a[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); first[__barry_index] = __barry_value; };
    }
    let mut count = 4_i64;
    for edge in 0_i64..4_i64 {
        if count == 0_i64 {
            return 0.0_f64;
        }
        let j = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let ax = to_f64(&(b[crate::numeric::checked_scratch_index(edge * 2_i64)]));
        let ay = to_f64(&(b[crate::numeric::checked_scratch_index((edge * 2_i64) + 1_i64)]));
        let dx = to_f64(&(b[crate::numeric::checked_scratch_index(j * 2_i64)])) - ax;
        let dy = to_f64(&(b[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - ay;
        let mut out = 0_i64;
        let mut px = to_f64(&(first[crate::numeric::checked_scratch_index((count - 1_i64) * 2_i64)]));
        let mut py = to_f64(&(first[crate::numeric::checked_scratch_index(((count - 1_i64) * 2_i64) + 1_i64)]));
        let mut pd = (dx * (py - ay)) - (dy * (px - ax));
        for i in 0_i64..count {
            let cx = to_f64(&(first[crate::numeric::checked_scratch_index(i * 2_i64)]));
            let cy = to_f64(&(first[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
            let cd = (dx * (cy - ay)) - (dy * (cx - ax));
            if ((pd < 0.0_f64) && (cd > 0.0_f64)) || ((cd < 0.0_f64) && (pd > 0.0_f64)) {
                let t = (pd as f64) / ((pd - cd) as f64);
                { let __barry_value = px + (t * (cx - px)); let __barry_index = crate::numeric::checked_scratch_index(out * 2_i64); second[__barry_index] = __barry_value; };
                { let __barry_value = py + (t * (cy - py)); let __barry_index = crate::numeric::checked_scratch_index((out * 2_i64) + 1_i64); second[__barry_index] = __barry_value; };
                out += 1_i64;
            }
            if cd >= 0.0_f64 {
                { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(out * 2_i64); second[__barry_index] = __barry_value; };
                { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((out * 2_i64) + 1_i64); second[__barry_index] = __barry_value; };
                out += 1_i64;
            }
            px = cx;
            py = cy;
            pd = cd;
        }
        count = out;
        for i in 0_i64..(count * 2_i64) {
            { let __barry_value = to_f64(&(second[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); first[__barry_index] = __barry_value; };
        }
    }
    return { let __barry_arg_1 = count; barry_core__cnn_area(&*first, __barry_arg_1) };
}

/// Compute proposal polygon intersection over union using retained clipping scratch.
pub fn barry_core__cnn_iou(a: &RefCell<CNNRegion>, b: &RefCell<CNNRegion>, first: &mut [f64], second: &mut [f64]) -> f64 {
    let mut intersection = { let __barry_guard_0 = a.borrow(); let __barry_owner_0 = &*__barry_guard_0; let __barry_guard_1 = b.borrow(); let __barry_owner_1 = &*__barry_guard_1; barry_core__cnn_intersection_area(&__barry_owner_0.corners, &__barry_owner_1.corners, &mut *first, &mut *second) };
    if intersection <= 0.0_f64 {
        return 0.0_f64;
    }
    let aa = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = a.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__cnn_area(&__barry_owner_0.corners, __barry_arg_1) };
    let ab = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = b.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__cnn_area(&__barry_owner_0.corners, __barry_arg_1) };
    intersection = minimum(intersection, minimum(aa, ab));
    let union = (aa + ab) - intersection;
    if union <= 0.0_f64 {
        return 0.0_f64;
    }
    return (intersection as f64) / (union as f64);
}

/// Map raw network corners back to image pixels, validate winding/geometry and set bounds.
/// Scale/offset convert network coordinates; bounds are clipped and right/bottom exclusive.
/// Returns false for rejected geometry; callers must not publish a rejected region.
pub fn barry_core__cnn_finalize(region: &RefCell<CNNRegion>, raw: &[f64], sx: f64, sy: f64, ox: f64, oy: f64, width: i64, height: i64, clockwise_only: bool) -> bool {
    barry_core__cnn_clear_matrix(region);
    let mut positive = true;
    let mut negative = true;
    let mut signed = 0.0_f64;
    let _i: i64;
    let mut j: i64;
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let k = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        for axis in 0_i64..2_i64 {
            if !f64_isfinite(to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + axis)]))) {
                return false;
            }
        }
        let cross = ((to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)]))) * (to_f64(&(raw[crate::numeric::checked_scratch_index((k * 2_i64) + 1_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])))) - ((to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]))) * (to_f64(&(raw[crate::numeric::checked_scratch_index(k * 2_i64)])) - to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)]))));
        positive = positive && (cross > 0.0_f64);
        negative = negative && (cross < 0.0_f64);
        signed += (to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)])) * to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)]))) - (to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)])) * to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])));
    }
    if (!positive) && (clockwise_only || (!negative)) {
        return false;
    }
    let mut first = 0_i64;
    for i in 1_i64..4_i64 {
        if (to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) < to_f64(&(raw[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))) || ((to_f64(&(raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])) == to_f64(&(raw[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))) && (to_f64(&(raw[crate::numeric::checked_scratch_index(i * 2_i64)])) < to_f64(&(raw[crate::numeric::checked_scratch_index(first * 2_i64)])))) {
            first = i;
        }
    }
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = first + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        if signed < 0.0_f64 {
            j = { let __barry_left: i64 = (first - i) + 4_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        }
        { let __barry_value = (((to_f64(&(raw[crate::numeric::checked_scratch_index(j * 2_i64)])) * 320.0_f64) - ox) as f64) / (sx as f64); let __barry_index = crate::numeric::checked_scratch_index(i * 2_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
        { let __barry_value = (((to_f64(&(raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) * 320.0_f64) - oy) as f64) / (sy as f64); let __barry_index = crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64); region.borrow_mut().corners[__barry_index] = __barry_value; };
    }
    if ({ let __barry_arg_1 = 4_i64; let __barry_guard_0 = region.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__cnn_area(&__barry_owner_0.corners, __barry_arg_1) } <= 1e-09_f64) {
        return false;
    }
    let mut xmin = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(0_i64)]));
    let mut xmax = xmin;
    let mut ymin = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(1_i64)]));
    let mut ymax = ymin;
    let mut longest = -1.0_f64;
    let mut angle = 0.0_f64;
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let x = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(i * 2_i64)]));
        let y = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]));
        xmin = minimum(xmin, x);
        xmax = maximum(xmax, x);
        ymin = minimum(ymin, y);
        ymax = maximum(ymax, y);
        let dx: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index(j * 2_i64)])) - x;
        let dy: f64 = to_f64(&(region.borrow().corners[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])) - y;
        let length = (dx * dx) + (dy * dy);
        if length > longest {
            longest = length;
            angle = f64_atan2(dy, dx) + ((3.141592653589793_f64 as f64) / (2.0_f64 as f64));
        }
    }
    { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(xmin))))); region.borrow_mut().left = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(xmax))))); region.borrow_mut().right = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(ymin))))); region.borrow_mut().top = __barry_value; };
    { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(ymax))))); region.borrow_mut().bottom = __barry_value; };
    { let __barry_value = { let __barry_left: f64 = (angle) as f64; let __barry_right: f64 = (3.141592653589793_f64) as f64; __barry_left - (__barry_left / __barry_right).floor() * __barry_right }; region.borrow_mut().angle = __barry_value; };
    return (region.borrow().left.clone() < region.borrow().right.clone()) && (region.borrow().top.clone() < region.borrow().bottom.clone());
}

/// Normalize the finite 80-by-80 score map into destination probabilities.
/// Rejects nonfinite inputs and deadline expiry before a finished distribution is available.
pub fn barry_core__cnn_distribution(arena: &mut [f32], source: i64, destination: i64, deadline: f64) -> bool {
    let mut maximum: f32 = f32((0.0_f64) as f64);
    let mut total: f32 = f32((0.0_f64) as f64);
    let mut value: f32 = f32((0.0_f64) as f64);
    maximum = arena[crate::numeric::checked_scratch_index(source)];
    let _i: i64;
    for i in 0_i64..6400_i64 {
        if !f64_isfinite(to_f64(&(arena[crate::numeric::checked_scratch_index(source + i)]))) {
            return false;
        }
        value = arena[crate::numeric::checked_scratch_index(source + i)];
        if value > maximum {
            maximum = value;
        }
    }
    total = f32((0.0_f64) as f64);
    for i in 0_i64..6400_i64 {
        if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        value = f32_exp(f32_sub(arena[crate::numeric::checked_scratch_index(source + i)], maximum));
        { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(destination + i); arena[__barry_index] = __barry_value; };
        total = f32_add(total, value);
    }
    for i in 0_i64..6400_i64 {
        { let __barry_value = f32_div(arena[crate::numeric::checked_scratch_index(destination + i)], total); let __barry_index = crate::numeric::checked_scratch_index(destination + i); arena[__barry_index] = __barry_value; };
    }
    return true;
}

/// Compute the binary32 cross product of successive raw quadrilateral edges for winding checks.
pub fn barry_core__cnn_cross(raw: &[f64], i: i64) -> f32 {
    let j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    let k = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
    return f32_sub(f32_mul(f32_sub(f32((raw[crate::numeric::checked_scratch_index(j * 2_i64)]) as f64), f32((raw[crate::numeric::checked_scratch_index(i * 2_i64)]) as f64)), f32_sub(f32((raw[crate::numeric::checked_scratch_index((k * 2_i64) + 1_i64)]) as f64), f32((raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)]) as f64))), f32_mul(f32_sub(f32((raw[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)]) as f64), f32((raw[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]) as f64)), f32_sub(f32((raw[crate::numeric::checked_scratch_index(k * 2_i64)]) as f64), f32((raw[crate::numeric::checked_scratch_index(j * 2_i64)]) as f64))));
}

/// Reusable CNN graph, proposal pool handles and view-traversal scratch.
#[derive(Debug)]
pub struct CNNLocalizer {
    /// Retained inference graph and its feature arena.
    pub graph: CNNGraph,
    /// Accepted region handles retained by the associated record pool.
    pub slots: RegionSlots,
    /// Candidate region handles retained by the associated record pool.
    pub proposals: RegionSlots,
    /// Active entry count; retained capacity beyond this prefix is not part of the result.
    pub count: i64,
    /// Whether the operation completed, independently of whether a symbol was accepted.
    pub complete: bool,
    /// Internal stop reason distinguishing completion from deadline/other termination.
    pub stop_code: i64,
    /// Active prefix length of candidate proposal slots.
    pub proposal_count: i64,
    /// Whether the candidate/region capacity prevented retaining all proposals.
    pub truncated: bool,
    /// Current incremental primary-view index.
    pub primary_view: i64,
    /// Number of primary views configured for the current frame.
    pub primary_views: i64,
    /// Whether incremental primary-view traversal has finished.
    pub primary_done: bool,
    /// Retained proposal-index ordering scratch.
    pub queue: Vec<i64>,
    /// Retained proposal ranking scratch.
    pub scores: Vec<f64>,
    /// Retained untransformed network geometry scratch.
    pub raw: Vec<f64>,
    /// Retained interleaved x/y polygon bank used as the active clipping input.
    pub clip_a: Vec<f64>,
    /// Retained interleaved x/y polygon bank used for clipping output.
    pub clip_b: Vec<f64>,
    /// Retained recovery-window coordinate scratch.
    pub windows: Vec<f64>,
    /// Retained proposal-removal index scratch.
    pub remove: Vec<i64>,
}

impl CNNLocalizer {
    /// Allocate retained graph, proposal slots and view/recovery scratch in the supplied pool.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_graph: CNNGraph;
        let __field_slots: RegionSlots;
        let __field_proposals: RegionSlots;
        let mut __field_count = 0;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_proposal_count = 0;
        let mut __field_truncated = false;
        let mut __field_primary_view = 0;
        let mut __field_primary_views = 0;
        let mut __field_primary_done = false;
        let mut __field_queue: Vec<i64> = Vec::<i64>::new();
        let mut __field_scores: Vec<f64> = Vec::<f64>::new();
        let mut __field_raw: Vec<f64> = Vec::<f64>::new();
        let mut __field_clip_a: Vec<f64> = Vec::<f64>::new();
        let mut __field_clip_b: Vec<f64> = Vec::<f64>::new();
        let mut __field_windows: Vec<f64> = Vec::<f64>::new();
        let mut __field_remove: Vec<i64> = Vec::<i64>::new();
        '__ctor_9: {
            __field_graph = CNNGraph::new();
            __field_slots = barry_core__cnn_region_slots(records, 128_i64);
            __field_proposals = barry_core__cnn_region_slots(records, 256_i64);
            __field_count = 0_i64;
            __field_complete = false;
            __field_stop_code = 0_i64;
            __field_proposal_count = 0_i64;
            __field_truncated = false;
            __field_primary_view = 0_i64;
            __field_primary_views = 0_i64;
            __field_primary_done = true;
            __field_queue = vec![0_i64; usize::try_from(256_i64).expect("negative capacity")];
            __field_scores = vec![0.0_f64; usize::try_from(256_i64).expect("negative capacity")];
            __field_raw = vec![0.0_f64; usize::try_from(8_i64).expect("negative capacity")];
            __field_clip_a = vec![0.0_f64; usize::try_from(32_i64).expect("negative capacity")];
            __field_clip_b = vec![0.0_f64; usize::try_from(32_i64).expect("negative capacity")];
            __field_windows = vec![0.0_f64; usize::try_from(16_i64).expect("negative capacity")];
            __field_remove = vec![0_i64; usize::try_from(128_i64).expect("negative capacity")];
        }
        CNNLocalizer {
            graph: __field_graph,
            slots: __field_slots,
            proposals: __field_proposals,
            count: __field_count,
            complete: __field_complete,
            stop_code: __field_stop_code,
            proposal_count: __field_proposal_count,
            truncated: __field_truncated,
            primary_view: __field_primary_view,
            primary_views: __field_primary_views,
            primary_done: __field_primary_done,
            queue: __field_queue,
            scores: __field_scores,
            raw: __field_raw,
            clip_a: __field_clip_a,
            clip_b: __field_clip_b,
            windows: __field_windows,
            remove: __field_remove,
        }
    }

    /// Decode coarse network heads into image-space proposals using scale and offset.
    pub fn _coarse(&mut self, records: &RecordPool, sx: f64, sy: f64, ox: f64, oy: f64, width: i64, height: i64, deadline: f64) -> bool {
        let mut i: i64 = 0_i64;
        let mut x: i64 = 0_i64;
        let mut y: i64 = 0_i64;
        let mut maximum: f32 = f32((0.0_f64) as f64);
        let mut total: f32 = f32((0.0_f64) as f64);
        let mut logtotal: f32 = f32((0.0_f64) as f64);
        let mut density: f32 = f32((0.0_f64) as f64);
        let mut ranked: f32 = f32((0.0_f64) as f64);
        let mut probability: f32 = f32((0.0_f64) as f64);
        let mut score: f32 = f32((0.0_f64) as f64);
        let mut cx: f32 = f32((0.0_f64) as f64);
        let mut cy: f32 = f32((0.0_f64) as f64);
        let mut left: f32 = f32((0.0_f64) as f64);
        let mut top: f32 = f32((0.0_f64) as f64);
        let mut right: f32 = f32((0.0_f64) as f64);
        let mut bottom: f32 = f32((0.0_f64) as f64);
        let mut value: f32 = f32((0.0_f64) as f64);
        let mut low: f32 = f32((0.0_f64) as f64);
        let mut high: f32 = f32((0.0_f64) as f64);
        let mut span: f32 = f32((0.0_f64) as f64);
        let mut origin: f32 = f32((0.0_f64) as f64);
        let mut extent: f32 = f32((0.0_f64) as f64);
        let mut unit: f32 = f32((0.0_f64) as f64);
        { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
        maximum = self.graph.arena[crate::numeric::checked_scratch_index(1548800_i64)];
        for i in 0_i64..6400_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            value = self.graph.arena[crate::numeric::checked_scratch_index(1548800_i64 + i)];
            if value > maximum {
                maximum = value;
            }
        }
        total = f32((0.0_f64) as f64);
        for i in 0_i64..6400_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            total = f32_add(total, f32_exp(f32_sub(self.graph.arena[crate::numeric::checked_scratch_index(1548800_i64 + i)], maximum)));
        }
        logtotal = f32_log(total);
        for i in 0_i64..6400_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            density = f32_sub(f32_sub(self.graph.arena[crate::numeric::checked_scratch_index(1548800_i64 + i)], maximum), logtotal);
            ranked = f32_add(self.graph.arena[crate::numeric::checked_scratch_index(1452800_i64 + i)], f32_mul(f32((0.5_f64) as f64), f32_add(density, f32((8.764053269347762_f64) as f64))));
            probability = cnn_sigmoid(ranked);
            { let __barry_value = probability; let __barry_index = crate::numeric::checked_scratch_index(1632000_i64 + i); self.graph.arena[__barry_index] = __barry_value; };
        }
        let mut queued = 0_i64;
        let mut eligible = 0_i64;
        for i in 0_i64..6400_i64 {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                return false;
            }
            score = self.graph.arena[crate::numeric::checked_scratch_index(1632000_i64 + i)];
            if (!f64_isfinite(to_f64(&(score)))) || (score < f32((0.15_f64) as f64)) {
                continue;
            }
            let mut peak = true;
            x = { let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            y = { let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            for yy in crate::numeric::maximum(0_i64, y - 1_i64)..minimum(80_i64, y + 2_i64) {
                for xx in crate::numeric::maximum(0_i64, x - 1_i64)..minimum(80_i64, x + 2_i64) {
                    if (self.graph.arena[crate::numeric::checked_scratch_index((1632000_i64 + (yy * 80_i64)) + xx)]) > score {
                        peak = false;
                    }
                }
            }
            if !peak {
                continue;
            }
            eligible += 1_i64;
            let mut position = queued;
            if position == 256_i64 {
                position = 255_i64;
                if to_f64(&(score)) <= to_f64(&(self.scores[crate::numeric::checked_scratch_index(position)])) {
                    continue;
                }
            } else {
                queued += 1_i64;
            }
            while (position > 0_i64) && (to_f64(&(score)) > to_f64(&(self.scores[crate::numeric::checked_scratch_index(position - 1_i64)]))) {
                { let __barry_value = to_f64(&(self.scores[crate::numeric::checked_scratch_index(position - 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index(position); self.scores[__barry_index] = __barry_value; };
                { let __barry_value = to_i64(&(self.queue[crate::numeric::checked_scratch_index(position - 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index(position); self.queue[__barry_index] = __barry_value; };
                position -= 1_i64;
            }
            { let __barry_value = to_f64(&(score)); let __barry_index = crate::numeric::checked_scratch_index(position); self.scores[__barry_index] = __barry_value; };
            { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(position); self.queue[__barry_index] = __barry_value; };
        }
        { let __barry_value = self.truncated || (eligible > 256_i64); self.truncated = __barry_value; };
        for q in 0_i64..queued {
            if perf_counter() >= deadline {
                return false;
            }
            i = to_i64(&(self.queue[crate::numeric::checked_scratch_index(q)]));
            cx = f32_div(f32_add(f32((to_f64(&(({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })))) as f64), self.graph.arena[crate::numeric::checked_scratch_index(1459200_i64 + i)]), f32((80.0_f64) as f64));
            cy = f32_div(f32_add(f32((to_f64(&(({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })))) as f64), self.graph.arena[crate::numeric::checked_scratch_index(1465600_i64 + i)]), f32((80.0_f64) as f64));
            left = f32_sub(cx, self.graph.arena[crate::numeric::checked_scratch_index(1472000_i64 + i)]);
            top = f32_sub(cy, self.graph.arena[crate::numeric::checked_scratch_index(1478400_i64 + i)]);
            right = f32_add(cx, self.graph.arena[crate::numeric::checked_scratch_index(1484800_i64 + i)]);
            bottom = f32_add(cy, self.graph.arena[crate::numeric::checked_scratch_index(1491200_i64 + i)]);
            let mut valid = true;
            let _c: i64;
            for c in 0_i64..4_i64 {
                value = self.graph.arena[crate::numeric::checked_scratch_index((1472000_i64 + (c * 6400_i64)) + i)];
                valid = valid && f64_isfinite(to_f64(&(value.clone()))) && (value > f32((0.0_f64) as f64));
            }
            for axis in 0_i64..2_i64 {
                low = self.graph.arena[crate::numeric::checked_scratch_index((1497600_i64 + (axis * 6400_i64)) + i)];
                high = low;
                for c in 0_i64..4_i64 {
                    value = self.graph.arena[crate::numeric::checked_scratch_index((1497600_i64 + (((c * 2_i64) + axis) * 6400_i64)) + i)];
                    valid = valid && f64_isfinite(to_f64(&(value.clone())));
                    if value < low {
                        low = value;
                    }
                    if value > high {
                        high = value;
                    }
                }
                span = f32_sub(high.clone(), low.clone());
                valid = valid && (span > f32((1e-06_f64) as f64));
                if span < f32((1e-06_f64) as f64) {
                    span = f32((1e-06_f64) as f64);
                }
                origin = left;
                extent = f32_sub(right, left);
                if axis == 1_i64 {
                    origin = top;
                    extent = f32_sub(bottom, top);
                }
                for c in 0_i64..4_i64 {
                    unit = f32_div(f32_sub(self.graph.arena[crate::numeric::checked_scratch_index((1497600_i64 + (((c * 2_i64) + axis) * 6400_i64)) + i)], low.clone()), span);
                    { let __barry_value = to_f64(&(f32_add(origin, f32_mul(unit, extent)))); let __barry_index = crate::numeric::checked_scratch_index((c * 2_i64) + axis); self.raw[__barry_index] = __barry_value; };
                }
            }
            let mut positive = true;
            let mut negative = true;
            for corner in 0_i64..4_i64 {
                positive = positive && ({ let __barry_arg_1 = corner; barry_core__cnn_cross(&self.raw, __barry_arg_1) } > f32((1e-10_f64) as f64));
                negative = negative && ({ let __barry_arg_1 = corner; barry_core__cnn_cross(&self.raw, __barry_arg_1) } < f32(((-1e-10_f64)) as f64));
            }
            valid = valid && (positive || negative);
            let candidate: &RefCell<CNNRegion> = self.proposals.get(records, self.proposal_count);
            if valid && { let __barry_arg_0 = candidate; let __barry_arg_2 = sx; let __barry_arg_3 = sy; let __barry_arg_4 = ox; let __barry_arg_5 = oy; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = false; barry_core__cnn_finalize(__barry_arg_0, &self.raw, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
                { let __barry_value = to_f64(&(self.scores[crate::numeric::checked_scratch_index(q)])); candidate.borrow_mut().score = __barry_value; };
                { let __barry_value = minimum(sx, sy); candidate.borrow_mut().quality = __barry_value; };
                { let __barry_value = 0_i64; candidate.borrow_mut().specialist = __barry_value; };
                self.proposal_count += 1_i64;
            }
        }
        return perf_counter() < deadline;
    }

    /// Decode fine heads, undoing the selected quarter-turn view before finalizing image-space proposals.
    pub fn _fine(&mut self, records: &RecordPool, sx: f64, sy: f64, ox: f64, oy: f64, width: i64, height: i64, quarter_turns: i64, deadline: f64) -> bool {
        let mut x: f32 = f32((0.0_f64) as f64);
        let mut y: f32 = f32((0.0_f64) as f64);
        let mut local_x: f32 = f32((0.0_f64) as f64);
        let mut local_y: f32 = f32((0.0_f64) as f64);
        let mut marginal_x: f32 = f32((0.0_f64) as f64);
        let mut marginal_y: f32 = f32((0.0_f64) as f64);
        let mut axis: f32 = f32((0.0_f64) as f64);
        let mut p: f32 = f32((0.0_f64) as f64);
        { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
        for c in 0_i64..4_i64 {
            let _i: i64;
            for i in 0_i64..12800_i64 {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                if !f64_isfinite(to_f64(&(self.graph.arena[crate::numeric::checked_scratch_index((1580800_i64 + (c * 12800_i64)) + i)]))) {
                    return true;
                }
            }
            if !{ let __barry_arg_1 = 1555200_i64 + (c * 6400_i64); let __barry_arg_2 = 1632000_i64; let __barry_arg_3 = deadline; let __barry_guard_0 = &mut self.graph; let __barry_owner_0 = &mut *__barry_guard_0; barry_core__cnn_distribution(&mut __barry_owner_0.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3) } {
                return perf_counter() < deadline;
            }
            x = f32((0.0_f64) as f64);
            y = f32((0.0_f64) as f64);
            local_x = f32((0.0_f64) as f64);
            local_y = f32((0.0_f64) as f64);
            for k in 0_i64..80_i64 {
                if perf_counter() >= deadline {
                    return false;
                }
                marginal_x = f32((0.0_f64) as f64);
                marginal_y = f32((0.0_f64) as f64);
                for j in 0_i64..80_i64 {
                    marginal_x = f32_add(marginal_x, self.graph.arena[crate::numeric::checked_scratch_index((1632000_i64 + (j * 80_i64)) + k)]);
                    marginal_y = f32_add(marginal_y, self.graph.arena[crate::numeric::checked_scratch_index((1632000_i64 + (k * 80_i64)) + j)]);
                }
                axis = f32_div(f32_add(f32((to_f64(&(k))) as f64), f32((0.5_f64) as f64)), f32((80.0_f64) as f64));
                x = f32_add(x, f32_mul(marginal_x, axis));
                y = f32_add(y, f32_mul(marginal_y, axis));
            }
            for i in 0_i64..6400_i64 {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 80_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
                    return false;
                }
                p = self.graph.arena[crate::numeric::checked_scratch_index(1632000_i64 + i)];
                local_x = f32_add(local_x, f32_mul(p, self.graph.arena[crate::numeric::checked_scratch_index((1580800_i64 + (c * 12800_i64)) + i)]));
                local_y = f32_add(local_y, f32_mul(p, self.graph.arena[crate::numeric::checked_scratch_index((1587200_i64 + (c * 12800_i64)) + i)]));
            }
            { let __barry_value = to_f64(&(f32_add(x, f32_div(local_x, f32((80.0_f64) as f64))))); let __barry_index = crate::numeric::checked_scratch_index(c * 2_i64); self.raw[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(f32_add(y, f32_div(local_y, f32((80.0_f64) as f64))))); let __barry_index = crate::numeric::checked_scratch_index((c * 2_i64) + 1_i64); self.raw[__barry_index] = __barry_value; };
        }
        let _corner: i64;
        for corner in 0_i64..4_i64 {
            if ({ let __barry_arg_1 = corner; barry_core__cnn_cross(&self.raw, __barry_arg_1) } <= f32((1e-10_f64) as f64)) {
                return true;
            }
        }
        for _turn in 0_i64..quarter_turns {
            for corner in 0_i64..4_i64 {
                let raw_x = to_f64(&(self.raw[crate::numeric::checked_scratch_index(corner * 2_i64)]));
                { let __barry_value = 1.0_f64 - to_f64(&(self.raw[crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index(corner * 2_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = raw_x; let __barry_index = crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64); self.raw[__barry_index] = __barry_value; };
            }
        }
        let candidate: &RefCell<CNNRegion> = self.proposals.get(records, 0_i64);
        if { let __barry_arg_0 = candidate; let __barry_arg_2 = sx; let __barry_arg_3 = sy; let __barry_arg_4 = ox; let __barry_arg_5 = oy; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = true; barry_core__cnn_finalize(__barry_arg_0, &self.raw, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            { let __barry_value = 1.0_f64; candidate.borrow_mut().score = __barry_value; };
            { let __barry_value = 1_i64; candidate.borrow_mut().specialist = __barry_value; };
            { let __barry_value = minimum(sx, sy); candidate.borrow_mut().quality = __barry_value; };
            { let __barry_value = 1_i64; self.proposal_count = __barry_value; };
        }
        return perf_counter() < deadline;
    }

    /// Select proposals under max_regions and the original deadline, recording truncation separately.
    pub fn _accept(&mut self, records: &RecordPool, max_regions: i64, deadline: f64) {
        for p in 0_i64..self.proposal_count {
            let candidate: &RefCell<CNNRegion> = self.proposals.get(records, p);
            let mut dominated = false;
            let mut removed = 0_i64;
            let _i: i64;
            for i in 0_i64..self.count {
                if perf_counter() >= deadline {
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                    return;
                }
                let other: &RefCell<CNNRegion> = self.slots.get(records, i);
                let candidate_angle: f64 = candidate.borrow().angle;
                let other_angle: f64 = other.borrow().angle;
                let mut difference: f64 = candidate_angle - other_angle;
                if difference < 0.0_f64 {
                    difference = -difference;
                }
                if (minimum(difference, 3.141592653589793_f64 - difference) <= ((3.141592653589793_f64 as f64) / (12.0_f64 as f64))) && ({ let __barry_arg_0 = candidate; let __barry_arg_1 = other; barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64) {
                    let better = (other.borrow().specialist > candidate.borrow().specialist) || ((other.borrow().specialist == candidate.borrow().specialist) && (other.borrow().quality > candidate.borrow().quality)) || ((other.borrow().specialist == candidate.borrow().specialist) && (other.borrow().quality == candidate.borrow().quality) && (other.borrow().score >= candidate.borrow().score));
                    if better {
                        dominated = true;
                        break;
                    }
                    { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(removed); self.remove[__barry_index] = __barry_value; };
                    removed += 1_i64;
                }
            }
            if perf_counter() >= deadline {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                return;
            }
            if dominated {
                continue;
            }
            if (removed == 0_i64) && (self.count == max_regions) {
                { let __barry_value = 2_i64; self.stop_code = __barry_value; };
                return;
            }
            let mut r: i64 = removed - 1_i64;
            while r > (-1_i64) {
                let index: i64 = to_i64(&(self.remove[crate::numeric::checked_scratch_index(r)]));
                for i in index..(self.count - 1_i64) {
                    let destination: &RefCell<CNNRegion> = self.slots.get(records, i);
                    let shifted: &RefCell<CNNRegion> = self.slots.get(records, i + 1_i64);
                    barry_core__cnn_copy(destination, shifted);
                }
                self.count -= 1_i64;
                r -= 1 as i64;
            }
            let appended: &RefCell<CNNRegion> = self.slots.get(records, self.count);
            barry_core__cnn_copy(appended, candidate);
            self.count += 1_i64;
        }
    }

    /// Reset incremental primary-view traversal before admitting a new source frame.
    pub fn begin_primary(&mut self) {
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = false; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
        { let __barry_value = false; self.truncated = __barry_value; };
        { let __barry_value = 0_i64; self.primary_view = __barry_value; };
        { let __barry_value = 0_i64; self.primary_views = __barry_value; };
        { let __barry_value = false; self.primary_done = __barry_value; };
    }

    /// Advance one primary inference view using retained graph/proposal banks and return its region count.
    pub(crate) fn primary_step(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        if self.primary_done {
            return self.count;
        }
        let view: i64 = self.primary_view;
        if (deadline - perf_counter()) < 0.018_f64 {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = true; self.primary_done = __barry_value; };
            return self.count;
        }
        let mut left: f64 = 0.0_f64;
        let mut top: f64 = 0.0_f64;
        let mut rw: i64 = 256_i64;
        let mut rh: i64 = 256_i64;
        let mut px: i64 = 32_i64;
        let mut py: i64 = 32_i64;
        let mut cw: f64 = to_f64(&(width));
        let mut ch: f64 = to_f64(&(height));
        if view == 0_i64 {
            let scale: f64 = minimum((320.0_f64 as f64) / (cw as f64), (320.0_f64 as f64) / (ch as f64));
            rw = maximum(1_i64, minimum(320_i64, barry_core__cnn_round(cw * scale)));
            rh = maximum(1_i64, minimum(320_i64, barry_core__cnn_round(ch * scale)));
            px = { let __barry_left: i64 = 320_i64 - rw; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            py = { let __barry_left: i64 = 320_i64 - rh; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        } else {
            left = to_f64(&(self.windows[crate::numeric::checked_scratch_index((view - 1_i64) * 4_i64)]));
            top = to_f64(&(self.windows[crate::numeric::checked_scratch_index(((view - 1_i64) * 4_i64) + 1_i64)]));
            let right: f64 = to_f64(&(self.windows[crate::numeric::checked_scratch_index(((view - 1_i64) * 4_i64) + 2_i64)]));
            let bottom: f64 = to_f64(&(self.windows[crate::numeric::checked_scratch_index(((view - 1_i64) * 4_i64) + 3_i64)]));
            cw = right - left;
            ch = bottom - top;
        }
        let sx: f64 = (to_f64(&(rw)) as f64) / (cw as f64);
        let sy: f64 = (to_f64(&(rh)) as f64) / (ch as f64);
        let ox: f64 = to_f64(&(px)) - (left * sx);
        let oy: f64 = to_f64(&(py)) - (top * sy);
        if (!{ let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_5 = left; let __barry_arg_6 = top; let __barry_arg_7 = sx; let __barry_arg_8 = sy; let __barry_arg_9 = px; let __barry_arg_10 = py; let __barry_arg_11 = rw; let __barry_arg_12 = rh; let __barry_arg_13 = 0_i64; let __barry_arg_14 = deadline; let __barry_guard_0 = &mut self.graph; let __barry_owner_0 = &mut *__barry_guard_0; barry_core__cnn_sample(&mut __barry_owner_0.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) }) || ((deadline - perf_counter()) < 0.018_f64) {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = true; self.primary_done = __barry_value; };
            return self.count;
        }
        let mut finished: bool = false;
        if view == 0_i64 {
            finished = self.graph.run_coarse(deadline);
            if finished {
                finished = self._coarse(records, sx, sy, ox, oy, width, height, deadline);
            }
        } else {
            finished = self.graph.run_fine(deadline);
            if finished {
                finished = self._fine(records, sx, sy, ox, oy, width, height, 0_i64, deadline);
            }
        }
        if (!finished) || (perf_counter() >= deadline) {
            { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = true; self.primary_done = __barry_value; };
            return self.count;
        }
        self._accept(records, max_regions, deadline);
        if (view == 0_i64) && (self.stop_code == 0_i64) {
            for i in 0_i64..self.count {
                if self.primary_views == 4_i64 {
                    break;
                }
                let region: &RefCell<CNNRegion> = self.slots.get(records, i);
                let region_left: i64 = region.borrow().left;
                let region_right: i64 = region.borrow().right;
                let region_top: i64 = region.borrow().top;
                let region_bottom: i64 = region.borrow().bottom;
                let cx: f64 = (to_f64(&((region_left + region_right))) as f64) / (2.0_f64 as f64);
                let cy: f64 = (to_f64(&((region_top + region_bottom))) as f64) / (2.0_f64 as f64);
                let rx: f64 = ((to_f64(&((region_right - region_left))) * 1.8_f64) as f64) / (2.0_f64 as f64);
                let ry: f64 = ((to_f64(&((region_bottom - region_top))) * 1.8_f64) as f64) / (2.0_f64 as f64);
                let l: f64 = maximum(0.0_f64, cx - rx);
                let t: f64 = maximum(0.0_f64, cy - ry);
                let r: f64 = minimum(to_f64(&(width)), cx + rx);
                let b: f64 = minimum(to_f64(&(height)), cy + ry);
                let mut duplicate: bool = false;
                for j in 0_i64..self.primary_views {
                    if (to_f64(&(self.windows[crate::numeric::checked_scratch_index(j * 4_i64)])) == l) && (to_f64(&(self.windows[crate::numeric::checked_scratch_index((j * 4_i64) + 1_i64)])) == t) && (to_f64(&(self.windows[crate::numeric::checked_scratch_index((j * 4_i64) + 2_i64)])) == r) && (to_f64(&(self.windows[crate::numeric::checked_scratch_index((j * 4_i64) + 3_i64)])) == b) {
                        duplicate = true;
                    }
                }
                if !duplicate {
                    { let __barry_value = l; let __barry_index = crate::numeric::checked_scratch_index(self.primary_views * 4_i64); self.windows[__barry_index] = __barry_value; };
                    { let __barry_value = t; let __barry_index = crate::numeric::checked_scratch_index((self.primary_views * 4_i64) + 1_i64); self.windows[__barry_index] = __barry_value; };
                    { let __barry_value = r; let __barry_index = crate::numeric::checked_scratch_index((self.primary_views * 4_i64) + 2_i64); self.windows[__barry_index] = __barry_value; };
                    { let __barry_value = b; let __barry_index = crate::numeric::checked_scratch_index((self.primary_views * 4_i64) + 3_i64); self.windows[__barry_index] = __barry_value; };
                    self.primary_views += 1_i64;
                }
            }
        }
        self.primary_view += 1_i64;
        { let __barry_value = (self.stop_code != 0_i64) || (self.primary_view > self.primary_views); self.primary_done = __barry_value; };
        if self.primary_done {
            if perf_counter() >= deadline {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            } else if (self.stop_code == 0_i64) && self.truncated {
                { let __barry_value = 3_i64; self.stop_code = __barry_value; };
            }
            self._sort(records);
            { let __barry_value = self.stop_code == 0_i64; self.complete = __barry_value; };
        }
        return self.count;
    }

    /// Run primary localization under the supplied region cap and original absolute deadline.
    pub(crate) fn locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        self.begin_primary();
        while !self.primary_done {
            self.primary_step(records, pixels.clone(), width, height, stride, deadline, max_regions);
        }
        return self.count;
    }

    /// Order retained proposal slots by their stored scores without changing geometric payloads.
    pub fn _sort(&self, records: &RecordPool) {
        let temporary: &RefCell<CNNRegion> = self.proposals.get(records, 0_i64);
        for i in 1_i64..self.count {
            let mut j = i;
            while j > 0_i64 {
                let previous: &RefCell<CNNRegion> = self.slots.get(records, j - 1_i64);
                let following: &RefCell<CNNRegion> = self.slots.get(records, j);
                let ordered = (previous.borrow().top < following.borrow().top) || ((previous.borrow().top == following.borrow().top) && (previous.borrow().left < following.borrow().left)) || ((previous.borrow().top == following.borrow().top) && (previous.borrow().left == following.borrow().left) && (previous.borrow().angle <= following.borrow().angle));
                if ordered {
                    break;
                }
                barry_core__cnn_copy(temporary, previous);
                barry_core__cnn_copy(previous, following);
                barry_core__cnn_copy(following, temporary);
                j -= 1_i64;
            }
        }
    }

    /// Return the configured count of alternate recovery views, not decoded results.
    pub fn recovery_view_count(&self) -> i64 {
        return 40_i64;
    }

    /// Run the indexed alternate window/view against the same original frame deadline.
    pub(crate) fn recovery_view(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, index: i64, deadline: f64, max_regions: i64) -> i64 {
        let window = { let __barry_left: i64 = index; let __barry_right: i64 = 4_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let quarter_turns = { let __barry_left: i64 = index; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let mut x = 0.0_f64;
        let mut y = 0.0_f64;
        let mut side = 0.5_f64;
        if window == 0_i64 {
            side = 1.0_f64;
        } else if window == 1_i64 {
            x = 0.25_f64;
            y = 0.25_f64;
        } else if window == 3_i64 {
            x = 0.5_f64;
        } else if window == 4_i64 {
            y = 0.5_f64;
        } else if window == 5_i64 {
            x = 0.5_f64;
            y = 0.5_f64;
        } else if window == 6_i64 {
            x = 0.25_f64;
        } else if window == 7_i64 {
            y = 0.25_f64;
        } else if window == 8_i64 {
            x = 0.5_f64;
            y = 0.25_f64;
        } else if window == 9_i64 {
            x = 0.25_f64;
            y = 0.5_f64;
        }
        let left = x * to_f64(&(width));
        let top = y * to_f64(&(height));
        let right = (x + side) * to_f64(&(width));
        let bottom = (y + side) * to_f64(&(height));
        return self._recovery_window(records, pixels.clone(), width, height, stride, left, top, right, bottom, quarter_turns, deadline, max_regions);
    }

    /// Build a square recovery view around context geometry with the selected quarter turn.
    pub(crate) fn square_recovery_view(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, context: &RefCell<CNNRegion>, quarter_turns: i64, deadline: f64, max_regions: i64) -> i64 {
        let mut left: f64 = context.borrow().corners[crate::numeric::checked_scratch_index(0_i64)];
        let mut top: f64 = context.borrow().corners[crate::numeric::checked_scratch_index(1_i64)];
        let right: f64 = context.borrow().corners[crate::numeric::checked_scratch_index(4_i64)];
        let bottom: f64 = context.borrow().corners[crate::numeric::checked_scratch_index(5_i64)];
        let side: f64 = minimum(minimum(to_f64(&(width)), to_f64(&(height))), maximum(right - left, bottom - top));
        left = maximum(0.0_f64, minimum(to_f64(&(width)) - side, ((left + right) - side) * 0.5_f64));
        top = maximum(0.0_f64, minimum(to_f64(&(height)) - side, ((top + bottom) - side) * 0.5_f64));
        return self._recovery_window(records, pixels.clone(), width, height, stride, left, top, left + side, top + side, quarter_turns, deadline, max_regions);
    }

    /// Resample and infer one explicit pixel-space recovery window, retaining only accepted proposals.
    pub(crate) fn _recovery_window(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, left: f64, top: f64, right: f64, bottom: f64, quarter_turns: i64, deadline: f64, max_regions: i64) -> i64 {
        { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = false; self.complete = __barry_value; };
        if (deadline - perf_counter()) < 0.018_f64 {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return 0_i64;
        }
        let sx = (256.0_f64 as f64) / ((right - left) as f64);
        let sy = (256.0_f64 as f64) / ((bottom - top) as f64);
        let ox = 32.0_f64 - (left * sx);
        let oy = 32.0_f64 - (top * sy);
        if (!{ let __barry_arg_1 = pixels.clone(); let __barry_arg_2 = width; let __barry_arg_3 = height; let __barry_arg_4 = stride; let __barry_arg_5 = left; let __barry_arg_6 = top; let __barry_arg_7 = sx; let __barry_arg_8 = sy; let __barry_arg_9 = 32_i64; let __barry_arg_10 = 32_i64; let __barry_arg_11 = 256_i64; let __barry_arg_12 = 256_i64; let __barry_arg_13 = quarter_turns; let __barry_arg_14 = deadline; let __barry_guard_0 = &mut self.graph; let __barry_owner_0 = &mut *__barry_guard_0; barry_core__cnn_sample(&mut __barry_owner_0.arena, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, __barry_arg_14) }) || ((deadline - perf_counter()) < 0.018_f64) {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return 0_i64;
        }
        let mut finished: bool = self.graph.run_fine(deadline);
        if finished {
            finished = self._fine(records, sx, sy, ox, oy, width, height, quarter_turns, deadline);
        }
        if (!finished) || (perf_counter() >= deadline) {
            { let __barry_value = 0_i64; self.proposal_count = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return 0_i64;
        }
        if self.proposal_count > max_regions {
            { let __barry_value = max_regions; self.proposal_count = __barry_value; };
            { let __barry_value = 2_i64; self.stop_code = __barry_value; };
        }
        { let __barry_value = self.stop_code == 0_i64; self.complete = __barry_value; };
        return self.proposal_count;
    }
}
