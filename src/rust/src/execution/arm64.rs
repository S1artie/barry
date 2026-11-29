// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! AArch64 numerical specializations that preserve scalar evaluation order.
//! NEON lanes carry independent projections, model correlations or CNN outputs.
//! Multiplication and addition remain separate to retain binary32/binary64 rounding;
//! span/alias guards return to scalar code when vector reads could change sequential
//! dependencies. Unsafe loads and stores rely on the checked span bounds.

// Native ARM64 numerical leaves. Shared callers retain scalar fallbacks.
// Keep multiply/add separate and the original accumulation and clock order.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Project two adjacent points without changing the scalar operation order.
///
/// The checked four-slot span is the only memory this leaf reads or writes.
/// Admission, deadlines and subsequent sampling remain with the caller.
/// Project two independent QR coordinates with the same homography using paired binary64 lanes.
/// Denominator validity remains lane-local; arithmetic order matches scalar projection.
#[inline(always)]
pub fn barry_core__qr_project_pair(
    h0: f64, h1: f64, h2: f64, h3: f64, h4: f64, h5: f64,
    h6: f64, h7: f64, points: &mut [f64], i: i64,
) {
    let start = usize::try_from(i).expect("negative QR point index")
        .checked_mul(2).expect("QR point index overflow");
    let end = start.checked_add(4).expect("QR point span overflow");
    let pair = points.get_mut(start..end).expect("short QR point pair");
    // ARM64 guarantees NEON. The module itself is excluded on JVM and Wasm.
    unsafe {
        use std::arch::aarch64::*;
        let coordinates = vld2q_f64(pair.as_ptr());
        let u = coordinates.0;
        let v = coordinates.1;
        let den_u = vmulq_f64(vdupq_n_f64(h6), u);
        let den_v = vmulq_f64(vdupq_n_f64(h7), v);
        let den_sum = vaddq_f64(den_u, den_v);
        let den = vaddq_f64(den_sum, vdupq_n_f64(1.0));
        let x_u = vmulq_f64(vdupq_n_f64(h0), u);
        let x_v = vmulq_f64(vdupq_n_f64(h1), v);
        let x_sum = vaddq_f64(x_u, x_v);
        let x_num = vaddq_f64(x_sum, vdupq_n_f64(h2));
        let y_u = vmulq_f64(vdupq_n_f64(h3), u);
        let y_v = vmulq_f64(vdupq_n_f64(h4), v);
        let y_sum = vaddq_f64(y_u, y_v);
        let y_num = vaddq_f64(y_sum, vdupq_n_f64(h5));
        // An unordered denominator must take the division path, not sentinel.
        let invalid = vcltq_f64(vabsq_f64(den), vdupq_n_f64(1e-10));
        let sentinel = vdupq_n_f64(-1e12);
        let x = vbslq_f64(invalid, sentinel, vdivq_f64(x_num, den));
        let y = vbslq_f64(invalid, sentinel, vdivq_f64(y_num, den));
        vst2q_f64(pair.as_mut_ptr(), float64x2x2_t(x, y));
    }
}

/// Correlate guard models in paired binary64 lanes without horizontal reassociation.
/// The caller must supply the model/sample extents required by the fixed N specialization.
#[cfg(target_arch = "aarch64")]
#[target_feature(enable = "neon")]
pub(crate) unsafe fn __barry_guard_model_pairs<const N: usize, F: Fn(i64) -> f64>(
    observed: &[f64], template: F,
) -> [f64; 12] {
    use std::arch::aarch64::*;
    let mut output = [0.0_f64; 12];
    for pair in 0_usize..6 {
        let first = pair * 2;
        let mut sum = vdupq_n_f64(0.0_f64);
        for j in 0_usize..N {
            let weights = vsetq_lane_f64::<1>(
                template(((first + 1) * N + j) as i64),
                vdupq_n_f64(template((first * N + j) as i64)),
            );
            let product = vmulq_f64(vdupq_n_f64(observed[j]), weights);
            sum = vaddq_f64(sum, product);
        }
        output[first] = vgetq_lane_f64::<0>(sum);
        output[first + 1] = vgetq_lane_f64::<1>(sum);
    }
    output
}

/// Compute phase dot products in independent binary32 lanes with separate multiply/add rounding.
#[cfg(target_arch = "aarch64")]
#[target_feature(enable = "neon")]
pub(crate) unsafe fn __barry_digit_phase_dots<F: Fn(i64) -> f32>(
    observed: &[f32], observation: i64, template: F, base: i64,
) -> [f32; 5] {
    use std::arch::aarch64::*;
    let mut sum = vdupq_n_f32(0.0_f32);
    let mut last = 0.0_f32;
    for j in 0_i64..28_i64 {
        let weights = vsetq_lane_f32::<3>(
            template(((base + 3_i64) * 28_i64) + j),
            vsetq_lane_f32::<2>(
                template(((base + 2_i64) * 28_i64) + j),
                vsetq_lane_f32::<1>(
                    template(((base + 1_i64) * 28_i64) + j),
                    vdupq_n_f32(template((base * 28_i64) + j)),
                ),
            ),
        );
        let value = observed[crate::numeric::checked_scratch_index((observation * 28_i64) + j)];
        let product = vmulq_f32(vdupq_n_f32(value), weights);
        sum = vaddq_f32(sum, product);
        last = f32_add(last, f32_mul(value, template(((base + 4_i64) * 28_i64) + j)));
    }
    [vgetq_lane_f32::<0>(sum), vgetq_lane_f32::<1>(sum),
     vgetq_lane_f32::<2>(sum), vgetq_lane_f32::<3>(sum), last]
}

/// Attempt the architecture-specific pointwise eight leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
pub(crate) fn try_cnn_pointwise_eight(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) -> bool {
if incoming >= 0 && area >= 0 && source >= 0 && target >= 0 && weights >= 0 {
unsafe {
use std::arch::aarch64::*;
let source = usize::try_from(source).expect("negative CNN source");
let target = usize::try_from(target).expect("negative CNN target");
let incoming = usize::try_from(incoming).expect("negative CNN incoming");
let area = usize::try_from(area).expect("negative CNN area");
let weights = usize::try_from(weights).expect("negative CNN weights");
let target_end = target.checked_add(8).expect("CNN target overflow");
assert!(target_end <= arena.len(), "short CNN target");
if incoming > 0 {
let last = (incoming - 1).checked_mul(area).and_then(|n| source.checked_add(n))
    .and_then(|n| n.checked_add(8)).expect("CNN source overflow");
assert!(last <= arena.len(), "short CNN source");
}
let weight_end = weights.checked_add(incoming).expect("CNN weight overflow");
if incoming > 0 { let _ = i64::try_from(weight_end - 1).expect("CNN weight index overflow"); }
let ptr = arena.as_mut_ptr();
let mut sum0 = vdupq_n_f32(0.0);
let mut sum1 = vdupq_n_f32(0.0);
for ic in 0..incoming {
let coefficient = vdupq_n_f32(asset_get_CNN_PARAMETERS((weights + ic) as i64));
let offset = source + ic * area;
let product0 = vmulq_f32(vld1q_f32(ptr.add(offset + 0)), coefficient);
sum0 = vaddq_f32(sum0, product0);
let product1 = vmulq_f32(vld1q_f32(ptr.add(offset + 4)), coefficient);
sum1 = vaddq_f32(sum1, product1);
}
if bias >= 0 {
let coefficient = vdupq_n_f32(asset_get_CNN_PARAMETERS(bias));
sum0 = vaddq_f32(sum0, coefficient);
sum1 = vaddq_f32(sum1, coefficient);
}
vst1q_f32(ptr.add(target + 0), sum0);
vst1q_f32(ptr.add(target + 4), sum1);
}
return true;
}

false
}

/// Attempt the architecture-specific accumulate row leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
pub(crate) fn try_cnn_accumulate_row(arena: &mut [f32], source: i64, target: i64, input_size: i64, output_size: i64, stride: i64, shift: i64, coefficient: f32) -> bool {
    // Conservative full-row disjointness also excludes every loop-carried alias.
    // i128 proves all original i64 span intermediates before any raw access.
    if source >= 0 && target >= 0 && input_size >= 0 && output_size >= 0
        && (stride == 1 || stride == 2) {
        let step = stride as i128;
        let low = -(shift as i128) + step - 1;
        let high = input_size as i128 - shift as i128 + step - 1;
        if low <= i64::MAX as i128 && high <= i64::MAX as i128
            && high >= 0 {
            let first = if shift < 0 { low / step } else { 0 };
            let end = (high / step).min(output_size as i128);
            if first <= end && end <= i64::MAX as i128 - 3
                && end * step <= i64::MAX as i128 {
                let source_end = (source as usize).checked_add(input_size as usize);
                let target_end = (target as usize).checked_add(output_size as usize);
                if let (Some(se), Some(te)) = (source_end, target_end) {
                    if se <= arena.len() && te <= arena.len()
                        && (se <= target as usize || te <= source as usize)
                        && se <= i64::MAX as usize && te <= i64::MAX as usize {
                        use std::arch::aarch64::*;
                        let mut column = first as usize;
                        let end = end as usize;
                        let step = stride as usize;
                        let ptr = arena.as_mut_ptr();
                        unsafe {
                            let scale = vdupq_n_f32(coefficient);
                            while end - column >= 4 {
                                let sx = (column as i128 * stride as i128 + shift as i128) as usize;
                                let input = ptr.add(source as usize + sx);
                                let output = ptr.add(target as usize + column);
                                // Deinterleave only when its eighth read is inside the
                                // active source row. Final seven-float groups gather.
                                let values = if step == 1 {
                                    vld1q_f32(input)
                                } else if input_size as usize - sx >= 8 {
                                    vld2q_f32(input).0
                                } else {
                                    let mut values = vdupq_n_f32(*input);
                                    values = vsetq_lane_f32::<1>(*input.add(2), values);
                                    values = vsetq_lane_f32::<2>(*input.add(4), values);
                                    vsetq_lane_f32::<3>(*input.add(6), values)
                                };
                                let product = vmulq_f32(values, scale);
                                let updated = vaddq_f32(vld1q_f32(output), product);
                                vst1q_f32(output, updated);
                                column += 4;
                            }
                            while column < end {
                                let sx = (column as i128 * stride as i128 + shift as i128) as usize;
                                let output = ptr.add(target as usize + column);
                                let product = *ptr.add(source as usize + sx) * coefficient;
                                *output = *output + product;
                                column += 1;
                            }
                        }
                        return true;
                    }
                }
            }
        }
    }

false
}

/// Attempt the architecture-specific pointwise four leaf.
/// Return false without mutation for unsupported ranges/aliasing so scalar semantics remain available.
pub(crate) fn try_cnn_pointwise_four(arena: &mut [f32], source: i64, target: i64, incoming: i64, area: i64, weights: i64, bias: i64) -> bool {
if incoming >= 0 && area >= 0 && source >= 0 && target >= 0 && weights >= 0 {
unsafe {
use std::arch::aarch64::*;
let source = usize::try_from(source).expect("negative CNN source");
let target = usize::try_from(target).expect("negative CNN target");
let incoming = usize::try_from(incoming).expect("negative CNN incoming");
let area = usize::try_from(area).expect("negative CNN area");
let weights = usize::try_from(weights).expect("negative CNN weights");
let target_end = target.checked_add(4).expect("CNN target overflow");
assert!(target_end <= arena.len(), "short CNN target");
if incoming > 0 {
let last = (incoming - 1).checked_mul(area).and_then(|n| source.checked_add(n))
    .and_then(|n| n.checked_add(4)).expect("CNN source overflow");
assert!(last <= arena.len(), "short CNN source");
}
let weight_end = weights.checked_add(incoming).expect("CNN weight overflow");
if incoming > 0 { let _ = i64::try_from(weight_end - 1).expect("CNN weight index overflow"); }
let ptr = arena.as_mut_ptr();
let mut sum0 = vdupq_n_f32(0.0);
for ic in 0..incoming {
let coefficient = vdupq_n_f32(asset_get_CNN_PARAMETERS((weights + ic) as i64));
let offset = source + ic * area;
let product0 = vmulq_f32(vld1q_f32(ptr.add(offset + 0)), coefficient);
sum0 = vaddq_f32(sum0, product0);
}
if bias >= 0 {
let coefficient = vdupq_n_f32(asset_get_CNN_PARAMETERS(bias));
sum0 = vaddq_f32(sum0, coefficient);
}
vst1q_f32(ptr.add(target + 0), sum0);
}
return true;
}

false
}

/// Attempt SIMD four-group normalization over [start,end).
/// None declines unsupported shapes; Some(false) reports deadline expiry, not a scalar retry.
pub(crate) fn try_cnn_groupnorm_relu_span(arena: &mut [f32], base: i64, channels: i64, size: i64, weights: i64, biases: i64, deadline: f64, start: i64, end: i64) -> Option<bool> {
if start == 0 && end == 4 && channels > 0 && channels % 4 == 0 && size > 0 && base >= 0 && weights >= 0 && biases >= 0 {
unsafe {

use std::arch::aarch64::*;
let base = usize::try_from(base).expect("negative CNN base");
let channels = usize::try_from(channels).expect("negative CNN channels");
let size = usize::try_from(size).expect("negative CNN size");
let weights = usize::try_from(weights).expect("negative CNN weights");
let biases = usize::try_from(biases).expect("negative CNN biases");
let area = size.checked_mul(size).expect("CNN area overflow");
let extent = channels.checked_mul(area).expect("CNN extent overflow");
let stop = base.checked_add(extent).expect("CNN arena overflow");
assert!(stop <= arena.len(), "short CNN arena");
let _ = i64::try_from(extent).expect("CNN extent index overflow");
let weight_stop = weights.checked_add(channels).expect("CNN weights overflow");
let bias_stop = biases.checked_add(channels).expect("CNN biases overflow");
let _ = i64::try_from(weight_stop - 1).expect("CNN weight index overflow");
let _ = i64::try_from(bias_stop - 1).expect("CNN bias index overflow");
let count = extent / 4;
let ptr = arena.as_mut_ptr();
let mut sums = vdupq_n_f32(0.0);
let mut correction = vdupq_n_f32(0.0);
for i in 0..count {
    if i % 256 == 0 && perf_counter() >= deadline { return Some(false); }
    let values = [*ptr.add(base+i), *ptr.add(base+count+i),
                  *ptr.add(base+2*count+i), *ptr.add(base+3*count+i)];
    let adjusted = vsubq_f32(vld1q_f32(values.as_ptr()), correction);
    let updated = vaddq_f32(sums, adjusted);
    correction = vsubq_f32(vsubq_f32(updated, sums), adjusted);
    sums = updated;
}
if perf_counter() >= deadline { return Some(false); }
let mut means = [0.0f32; 4];
vst1q_f32(means.as_mut_ptr(), sums);
for g in 0..4 { means[g] = f32_div(means[g], f32(count as f64)); }
let mean_vector = vld1q_f32(means.as_ptr());
sums = vdupq_n_f32(0.0);
correction = vdupq_n_f32(0.0);
for i in 0..count {
    if i % 256 == 0 && perf_counter() >= deadline { return Some(false); }
    let values = [*ptr.add(base+i), *ptr.add(base+count+i),
                  *ptr.add(base+2*count+i), *ptr.add(base+3*count+i)];
    let delta = vsubq_f32(vld1q_f32(values.as_ptr()), mean_vector);
    let square = vmulq_f32(delta, delta);
    let adjusted = vsubq_f32(square, correction);
    let updated = vaddq_f32(sums, adjusted);
    correction = vsubq_f32(vsubq_f32(updated, sums), adjusted);
    sums = updated;
}
if perf_counter() >= deadline { return Some(false); }
let mut inverses = [0.0f32; 4];
vst1q_f32(inverses.as_mut_ptr(), sums);
for g in 0..4 {
    let variance = f32_div(inverses[g], f32(count as f64));
    inverses[g] = f32_div(f32(1.0), f32_sqrt(f32_add(variance, f32(0.00001))));
}
let inverse_vector = vld1q_f32(inverses.as_ptr());
let per_group = channels / 4;
for c in 0..per_group {
    let mut scales = [0.0f32; 4];
    let mut biases_local = [0.0f32; 4];
    for g in 0..4 {
        scales[g] = asset_get_CNN_PARAMETERS((weights + g*per_group + c) as i64);
        biases_local[g] = asset_get_CNN_PARAMETERS((biases + g*per_group + c) as i64);
    }
    let scale_vector = vld1q_f32(scales.as_ptr());
    let bias_vector = vld1q_f32(biases_local.as_ptr());
    for p in 0..area {
        if p % 256 == 0 && perf_counter() >= deadline { return Some(false); }
        let i = c*area+p;
        let values = [*ptr.add(base+i), *ptr.add(base+count+i),
                      *ptr.add(base+2*count+i), *ptr.add(base+3*count+i)];
        let centered = vsubq_f32(vld1q_f32(values.as_ptr()), mean_vector);
        let normalized = vmulq_f32(centered, inverse_vector);
        let scaled = vmulq_f32(normalized, scale_vector);
        let affine = vaddq_f32(scaled, bias_vector);
        // Comparison/select is scalar ReLU, including -0 and unordered NaNs.
        let zero = vdupq_n_f32(0.0);
        let result = vbslq_f32(vcltq_f32(affine, zero), zero, affine);
        let mut values = [0.0f32; 4];
        vst1q_f32(values.as_mut_ptr(), result);
        for g in 0..4 { *ptr.add(base+g*count+i) = values[g]; }
    }
}
return Some(perf_counter() < deadline);

}
}

None
}

#[cfg(test)]
mod projection_pair_tests {
    use super::barry_core__qr_project_pair;

    // Independent scalar expression, not another call through the paired leaf.
    /// Compute the ordered scalar reference used to check the paired numerical specialization.
    fn scalar(h: [f64; 8], u: f64, v: f64) -> [f64; 2] {
        let den = ((h[6] * u) + (h[7] * v)) + 1.0;
        if den.abs() < 1e-10 {
            [-1e12, -1e12]
        } else {
            [
                (((h[0] * u) + (h[1] * v)) + h[2]) / den,
                (((h[3] * u) + (h[4] * v)) + h[5]) / den,
            ]
        }
    }

    /// Compare paired SIMD projection results with the scalar expected values at bit precision.
    fn assert_pair(h: [f64; 8], input: [f64; 4]) {
        let first = scalar(h, input[0], input[1]);
        let second = scalar(h, input[2], input[3]);
        // Nonzero index and immutable guards also check interleaved lane order.
        let mut points = [17.0, -23.0, input[0], input[1], input[2], input[3], 31.0];
        barry_core__qr_project_pair(
            h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], &mut points, 1,
        );
        let expected = [17.0, -23.0, first[0], first[1], second[0], second[1], 31.0];
        assert_eq!(points.map(f64::to_bits), expected.map(f64::to_bits));
    }

    /// Regression contract: paired projection matches ordered scalar bits.
    #[test]
    fn paired_projection_matches_ordered_scalar_bits() {
        assert_pair(
            [0.75, -0.125, 91.0, -0.375, 1.25, -13.0, 0.001, -0.002],
            [1.25, -3.5, 254.75, 101.125],
        );
        // Multiplication rounds to one before adding -1; fused evaluation
        // instead retains the negative 2^-54 residual.
        assert_pair(
            [1.0 + 2.0_f64.powi(-27), -1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
            [1.0 - 2.0_f64.powi(-27), 1.0, 1.0, -1.0],
        );
        assert_pair(
            [-0.0, -0.0, -0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            [1.0, 2.0, 3.0, 4.0],
        );
        assert_pair(
            [f64::MAX, 0.0, 0.0, f64::MIN_POSITIVE, 0.0, -0.0, 0.0, 0.0],
            [2.0, 1.0, f64::from_bits(1), 1.0],
        );
        let nan = f64::from_bits(0x7ff8_0000_0000_1234);
        assert_pair(
            [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0],
            [nan, 2.0, f64::INFINITY, 3.0],
        );
        assert_pair(
            [nan, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
            [1.0, 2.0, 3.0, 4.0],
        );
    }

    /// Regression contract: denominator guard is lane local and strict.
    #[test]
    fn denominator_guard_is_lane_local_and_strict() {
        let h = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0];
        assert_pair(h, [-1.0, 2.0, 0.0, 3.0]);
        // Adjacent representable inputs straddle each side of |den|=1e-10.
        let positive = -1.0 + 1e-10;
        let negative = -1.0 - 1e-10;
        assert_pair(h, [positive, 2.0, f64::from_bits(positive.to_bits() + 1), 3.0]);
        assert_pair(h, [negative, 2.0, f64::from_bits(negative.to_bits() - 1), 3.0]);
    }

    /// Regression contract: invalid point span panics before writing.
    #[test]
    fn invalid_point_span_panics_before_writing() {
        for index in [-1, 0, 1, i64::MAX] {
            let mut points = [1.0_f64, -0.0, 3.0];
            let before = points.map(f64::to_bits);
            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                barry_core__qr_project_pair(
                    1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, &mut points, index,
                );
            }));
            assert!(result.is_err());
            assert_eq!(points.map(f64::to_bits), before);
        }
    }
}
