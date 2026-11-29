// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! AArch64 numerical specializations that preserve scalar evaluation order.
//! NEON lanes carry independent projections; multiplication and addition remain
//! separate to retain scalar binary64 rounding.

/// Project two adjacent points without changing the scalar operation order.
///
/// The checked four-slot span is the only memory this leaf reads or writes.
/// Admission, deadlines and subsequent sampling remain with the caller.
/// Project two independent QR coordinates with the same homography using paired binary64 lanes.
/// Denominator validity remains lane-local; arithmetic order matches scalar projection.
#[inline(always)]
pub fn barry_core_qr_project_pair(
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
#[cfg(test)]
mod projection_pair_tests {
    use super::barry_core_qr_project_pair;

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
        barry_core_qr_project_pair(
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
                barry_core_qr_project_pair(
                    1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, &mut points, index,
                );
            }));
            assert!(result.is_err());
            assert_eq!(points.map(f64::to_bits), before);
        }
    }
}
