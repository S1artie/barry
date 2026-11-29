// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! The caller supplies in-bounds source profiles and short mutable output slices. Cardinal leaves avoid interpolation; general leaves preserve scalar f64 coordinate order. Signed samples reserve negative values for unknown mask support.
//! Exact source-profile leaves; coordinates stay in the original f64 image space.
use crate::execution::MatrixImage;

/// The caller proves that every sampled point is inside the source image.
#[inline]
pub(super) fn sample_source_interval(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    extent: f64,
    at: usize,
    out: &mut [i16],
) -> (i16, i16) {
    debug_assert!((1..=64).contains(&out.len()));
    // These original cardinal profiles have exact half-integer along
    // coordinates: floor(0 + 1 * (at+i+.5)) == at+i throughout image bounds.
    // Read the same source bytes without floating-point coordinate work.
    if extent == 0. {
        let axis = if origin[0] == 0.
            && direction == [1., 0.]
            && origin[1] >= 0.
            && origin[1] < image.height as f64
        {
            Some(0)
        } else if origin[1] == 0.
            && direction == [0., 1.]
            && origin[0] >= 0.
            && origin[0] < image.width as f64
        {
            Some(1)
        } else {
            None
        };
        if let Some(axis) = axis {
            let length = if axis == 0 { image.width } else { image.height } as usize;
            if at.checked_add(out.len()).is_some_and(|end| end <= length) {
                let pixels = image.pixels.as_slice();
                let stride = image.stride as usize;
                let mut low = 255;
                let mut high = 0;
                if axis == 0 {
                    let start = origin[1] as usize * stride + at;
                    let end = start + out.len();
                    for (slot, &pixel) in out.iter_mut().zip(&pixels[start..end]) {
                        let value = i16::from(pixel);
                        *slot = value;
                        low = low.min(value);
                        high = high.max(value);
                    }
                } else {
                    let column = origin[0] as usize;
                    for (i, slot) in out.iter_mut().enumerate() {
                        let value = i16::from(pixels[(at + i) * stride + column]);
                        *slot = value;
                        low = low.min(value);
                        high = high.max(value);
                    }
                }
                return (low, high);
            }
        }
    }
    #[cfg(target_arch = "aarch64")]
    {
        // AArch64 provides NEON, including f64 lanes, as a baseline feature.
        unsafe { sample_neon(image, origin, direction, extent, at, out) }
    }
    #[cfg(not(target_arch = "aarch64"))]
    {
        sample_scalar(image, origin, direction, extent, at, out)
    }
}

/// Evaluate source samples with explicit scalar coordinate arithmetic; no intermediate image or resampling allocation is created.
#[cfg(any(test, not(target_arch = "aarch64")))]
#[inline]
fn sample_scalar(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    extent: f64,
    at: usize,
    out: &mut [i16],
) -> (i16, i16) {
    let pixels = image.pixels.as_slice();
    let stride = image.stride as usize;
    let mut low = 255;
    let mut high = 0;
    for (i, slot) in out.iter_mut().enumerate() {
        let t = -extent + (at + i) as f64 + 0.5;
        let x = origin[0] + direction[0] * t;
        let y = origin[1] + direction[1] * t;
        let value = pixels[y as usize * stride + x as usize] as i16;
        *slot = value;
        low = low.min(value);
        high = high.max(value);
    }
    (low, high)
}

/// Evaluate two source positions per baseline AArch64 vector with separate multiply/add rounding. Caller proves all coordinates in bounds; gathers remain checked.
#[cfg(target_arch = "aarch64")]
#[inline]
unsafe fn sample_neon(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    extent: f64,
    at: usize,
    out: &mut [i16],
) -> (i16, i16) {
    use std::arch::aarch64::*;
    unsafe {
        let pixels = image.pixels.as_slice();
        let stride = image.stride as usize;
        let start = vdupq_n_f64(-extent);
        let half = vdupq_n_f64(0.5);
        let ox = vdupq_n_f64(origin[0]);
        let oy = vdupq_n_f64(origin[1]);
        let dx = vdupq_n_f64(direction[0]);
        let dy = vdupq_n_f64(direction[1]);
        let mut low = 255;
        let mut high = 0;
        let mut i = 0;
        while i + 2 <= out.len() {
            // Convert each integer independently: neither t nor coordinates may drift.
            let indices = vsetq_lane_f64::<1>((at + i + 1) as f64, vdupq_n_f64((at + i) as f64));
            let t = vaddq_f64(vaddq_f64(start, indices), half);
            // Separate multiply and add preserve the scalar rounding, not FMA rounding.
            let x = vcvtq_u64_f64(vaddq_f64(ox, vmulq_f64(dx, t)));
            let y = vcvtq_u64_f64(vaddq_f64(oy, vmulq_f64(dy, t)));
            // NEON has no u64 lane multiply or pixel gather. Keep these scalar and
            // bounds checked, including a padded image's minimally sized final row.
            let a = pixels
                [vgetq_lane_u64::<0>(y) as usize * stride + vgetq_lane_u64::<0>(x) as usize]
                as i16;
            let b = pixels
                [vgetq_lane_u64::<1>(y) as usize * stride + vgetq_lane_u64::<1>(x) as usize]
                as i16;
            out[i] = a;
            out[i + 1] = b;
            low = low.min(a).min(b);
            high = high.max(a).max(b);
            i += 2;
        }
        if i < out.len() {
            let t = -extent + (at + i) as f64 + 0.5;
            let x = origin[0] + direction[0] * t;
            let y = origin[1] + direction[1] * t;
            let value = pixels[y as usize * stride + x as usize] as i16;
            out[i] = value;
            low = low.min(value);
            high = high.max(value);
        }
        (low, high)
    }
}

/// Bit i is valid for a known sample and black for a strictly sub-cutoff sample.
#[inline]
pub(super) fn profile_masks(samples: &[i16], cutoff: i16) -> (u64, u64) {
    debug_assert!(samples.len() <= 64);
    #[cfg(target_arch = "aarch64")]
    {
        unsafe { masks_neon(samples, cutoff) }
    }
    #[cfg(not(target_arch = "aarch64"))]
    {
        masks_scalar(samples, cutoff)
    }
}

/// Encode known signed samples into valid/black masks using doubled strict thresholds; negative samples are unknown.
#[cfg(any(test, not(target_arch = "aarch64")))]
#[inline]
fn masks_scalar(samples: &[i16], cutoff: i16) -> (u64, u64) {
    let mut black = 0;
    let mut valid = 0;
    for (i, &sample) in samples.iter().enumerate() {
        if sample >= 0 {
            valid |= 1u64 << i;
            if sample * 2 < cutoff {
                black |= 1u64 << i;
            }
        }
    }
    (black, valid)
}

/// Vectorize mask construction with complete in-slice lane groups and a scalar tail; no vector load may cross the input slice.
#[cfg(target_arch = "aarch64")]
#[inline]
unsafe fn masks_neon(samples: &[i16], cutoff: i16) -> (u64, u64) {
    use std::arch::aarch64::*;
    unsafe {
        let weights = [1u16, 2, 4, 8, 16, 32, 64, 128];
        let weights = vld1q_u16(weights.as_ptr());
        let zero = vdupq_n_s16(0);
        let threshold = vdupq_n_s16(cutoff);
        let mut black = 0;
        let mut valid = 0;
        let mut i = 0;
        while i + 8 <= samples.len() {
            // The full eight-lane input is inside the borrowed slice.
            let values = vld1q_s16(samples.as_ptr().add(i));
            let known = vcgeq_s16(values, zero);
            let dark = vandq_u16(known, vcltq_s16(vshlq_n_s16::<1>(values), threshold));
            valid |= u64::from(vaddvq_u16(vandq_u16(known, weights))) << i;
            black |= u64::from(vaddvq_u16(vandq_u16(dark, weights))) << i;
            i += 8;
        }
        while i < samples.len() {
            let value = samples[i];
            if value >= 0 {
                valid |= 1u64 << i;
                if value * 2 < cutoff {
                    black |= 1u64 << i;
                }
            }
            i += 1;
        }
        (black, valid)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::image::BarryGray;

    /// Borrow test pixels with explicit width, height and byte stride; no copy or padding synthesis is performed.
    fn image(pixels: &[u8], width: usize, height: usize, stride: usize) -> MatrixImage<'_> {
        MatrixImage {
            pixels: BarryGray::new(pixels),
            width: width as i64,
            height: height as i64,
            stride: stride as i64,
        }
    }

    // Intentionally independent of either implementation, including extrema.
    /// Evaluate original scalar source sampling independently to detect vector coordinate/rounding drift.
    fn oracle(
        image: MatrixImage<'_>,
        origin: [f64; 2],
        direction: [f64; 2],
        extent: f64,
        at: usize,
        out: &mut [i16],
    ) -> (i16, i16) {
        for i in 0..out.len() {
            let t = (-extent + (at + i) as f64) + 0.5;
            let px = direction[0] * t;
            let py = direction[1] * t;
            let x = origin[0] + px;
            let y = origin[1] + py;
            assert!(x >= 0. && x < image.width as f64);
            assert!(y >= 0. && y < image.height as f64);
            out[i] =
                image.pixels.as_slice()[y as usize * image.stride as usize + x as usize] as i16;
        }
        (*out.iter().min().unwrap(), *out.iter().max().unwrap())
    }

    /// Compare production samples/masks against the independent scalar oracle, including exact value bits where asserted.
    fn compare(
        image: MatrixImage<'_>,
        origin: [f64; 2],
        direction: [f64; 2],
        extent: f64,
        at: usize,
        len: usize,
    ) {
        let mut expected = [-2; 64];
        let mut actual = [-2; 64];
        let mut scalar = [-2; 64];
        let extrema = oracle(image, origin, direction, extent, at, &mut expected[..len]);
        assert_eq!(
            sample_source_interval(image, origin, direction, extent, at, &mut actual[..len]),
            extrema
        );
        assert_eq!(actual, expected);
        assert_eq!(
            sample_scalar(image, origin, direction, extent, at, &mut scalar[..len]),
            extrema
        );
        assert_eq!(scalar, expected);
    }

    /// Regression: all orientations tails and integer boundaries.
    #[test]
    fn all_orientations_tails_and_integer_boundaries() {
        let pixels: Vec<u8> = (0..(256 * 271 + 257))
            .map(|i| ((i * 37 + i / 271 * 19) % 256) as u8)
            .collect();
        let source = image(&pixels, 257, 257, 271);
        for orientation in 0..32 {
            let angle = orientation as f64 * std::f64::consts::PI / 16.;
            let direction = [angle.cos(), angle.sin()];
            for len in 1..=64 {
                for at in [0, 31, 113] {
                    compare(source, [128., 128.], direction, 96., at, len);
                }
                let t = -96. + 31. + 0.5;
                for boundary in [128f64.next_down(), 128., 128f64.next_up()] {
                    let origin = [boundary - direction[0] * t, boundary - direction[1] * t];
                    compare(source, origin, direction, 96., 31, len);
                }
            }
        }
    }

    /// Regression: minimal final row and separate rounding.
    #[test]
    fn minimal_final_row_and_separate_rounding() {
        let pixels: Vec<u8> = (0..(3 * 79 + 67)).map(|i| (i % 251) as u8).collect();
        let source = image(&pixels, 67, 4, 79);
        for len in 1..=64 {
            compare(source, [2.5, 3.], [1., 0.], 0., 0, len);
            compare(source, [66.5, 3.], [-1., 0.], 0., 0, len);
        }

        // The separately rounded product lands at x=2, whereas FMA lands below 2.
        let direction = [-1. - 2f64.powi(-27), 0.];
        let origin = [-134_217_726., 1.];
        let extent = 134_217_727.5;
        let t = -extent + 0.5;
        assert_eq!((origin[0] + direction[0] * t) as usize, 2);
        assert_eq!(direction[0].mul_add(t, origin[0]) as usize, 1);
        compare(source, origin, direction, extent, 0, 2);

        // Index conversion and the two additions are separately rounded too.
        if let Ok(at) = usize::try_from(9_007_199_254_740_993u64) {
            compare(source, [0.5, 1.], [1., 0.], 9_007_199_254_740_992., at, 64);
        }
    }

    /// Regression: cardinal profiles preserve every byte across tiles and minimal padding.
    #[test]
    fn cardinal_profiles_preserve_every_byte_across_tiles_and_minimal_padding() {
        let (width, height, stride) = (5003, 69, 5021);
        let pixels: Vec<u8> = (0..((height - 1) * stride + width))
            .map(|i| ((i * 37 + i / stride * 19) % 256) as u8)
            .collect();
        let source = image(&pixels, width, height, stride);
        for count in 1..=64 {
            for row in [0., 17.5, 68.5] {
                for at in [0, 31, 4033, 4096, width - 64] {
                    compare(source, [0., row], [1., 0.], 0., at, count);
                }
            }
            for column in [0., 17.5, 5002.5] {
                for at in [0, 5] {
                    compare(source, [column, 0.], [0., 1.], 0., at, count);
                }
            }
        }
    }

    /// Construct validity and strict-threshold bits independently for exhaustive signed-sample comparisons.
    fn mask_oracle(samples: &[i16], cutoff: i16) -> (u64, u64) {
        let mut result = (0, 0);
        for i in 0..samples.len() {
            if samples[i] != -1 {
                result.1 += 1u64 << i;
                if i32::from(samples[i]) * 2 < i32::from(cutoff) {
                    result.0 += 1u64 << i;
                }
            }
        }
        result
    }

    /// Regression: every threshold pixel and unknown boundary.
    #[test]
    fn every_threshold_pixel_and_unknown_boundary() {
        // Five differently aligned batches cover every input value, including -1.
        for batch in 0..5 {
            let samples: [i16; 64] = std::array::from_fn(|i| ((batch * 64 + i) % 257) as i16 - 1);
            for cutoff in 0..=510 {
                let expected = mask_oracle(&samples, cutoff);
                assert_eq!(profile_masks(&samples, cutoff), expected);
                assert_eq!(masks_scalar(&samples, cutoff), expected);
            }
        }
        for unknown in 0..64 {
            let mut samples = [127; 64];
            samples[unknown] = -1;
            for len in 0..=64 {
                for cutoff in [0, 253, 254, 255, 510] {
                    assert_eq!(
                        profile_masks(&samples[..len], cutoff),
                        mask_oracle(&samples[..len], cutoff)
                    );
                }
            }
        }
    }
}
