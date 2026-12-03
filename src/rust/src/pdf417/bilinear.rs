// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Pixel centres lie at half-integers. Validity is independent of polarity; source padding is never image support. Scalar and AArch64 paths preserve separate multiply/add rounding and do not allocate intermediate images.
//! Borrowed source-centred bilinear sampling with independently rounded f64 operations.
use crate::execution::MatrixImage;

/// Bit i describes sample first+i; an invalid sample never contributes a black bit.
#[inline]
pub(super) fn bilinear_masks(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    first: usize,
    phase: f64,
    step: f64,
    count: usize,
    threshold: f64,
    inverted: bool,
) -> (u64, u64) {
    debug_assert!((1..=64).contains(&count));
    #[cfg(target_arch = "aarch64")]
    {
        // f64 NEON is part of the AArch64 baseline.
        unsafe {
            masks_neon(
                image, origin, direction, first, phase, step, count, threshold, inverted,
            )
        }
    }
    #[cfg(not(target_arch = "aarch64"))]
    {
        let mut black = 0;
        let mut valid = 0;
        for i in 0..count {
            let t = ((first + i) as f64 + phase) * step;
            let x = origin[0] + direction[0] * t;
            let y = origin[1] + direction[1] * t;
            if let Some(value) = sample_scalar(image, x, y) {
                valid |= 1u64 << i;
                if (value < threshold) != inverted {
                    black |= 1u64 << i;
                }
            }
        }
        (black, valid)
    }
}

/// Evaluate source samples with explicit scalar coordinate arithmetic; no intermediate image or resampling allocation is created.
#[inline]
fn sample_scalar(image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
    let mut value = [0.];
    let mut valid = [0];
    crate::algorithm::barry_core_qr_sample_point(
        image.pixels,
        image.width,
        image.height,
        image.stride,
        x,
        y,
        &mut value,
        &mut valid,
        0,
    );
    (valid[0] != 0).then_some(value[0])
}

/// Exact reduction of the original bilinear expression at an integer pixel row.
/// The caller supplies a valid fixed row; only the varying coordinate can be unknown.
#[inline]
pub(super) fn sample_row(image: MatrixImage<'_>, x: f64, row: usize) -> Option<f64> {
    if !(x >= 0. && x < image.width as f64) {
        return None;
    }
    let x = (x - 0.5).min((image.width - 1) as f64).max(0.);
    let ix = x.floor() as usize;
    let jx = (ix + 1).min(image.width as usize - 1);
    let fx = x - ix as f64;
    let pixels = image.pixels.as_slice();
    let offset = row * image.stride as usize;
    Some(pixels[offset + ix] as f64 * (1. - fx) + pixels[offset + jx] as f64 * fx)
}

/// Reduce bilinear sampling at a valid fixed pixel column; out-of-range varying y returns `None` and edge neighbours clamp.
#[inline]
pub(super) fn sample_column(image: MatrixImage<'_>, y: f64, column: usize) -> Option<f64> {
    if !(y >= 0. && y < image.height as f64) {
        return None;
    }
    let y = (y - 0.5).min((image.height - 1) as f64).max(0.);
    let iy = y.floor() as usize;
    let jy = (iy + 1).min(image.height as usize - 1);
    let fy = y - iy as f64;
    let pixels = image.pixels.as_slice();
    let stride = image.stride as usize;
    Some(pixels[iy * stride + column] as f64 * (1. - fy) + pixels[jy * stride + column] as f64 * fy)
}

/// Read four bilinear neighbours with right/bottom clamping from the borrowed stride-aware source.
#[cfg(target_arch = "aarch64")]
#[inline(always)]
fn gather(image: MatrixImage<'_>, ix: usize, iy: usize) -> (f64, f64, f64, f64) {
    let jx = (ix + 1).min(image.width as usize - 1);
    let jy = (iy + 1).min(image.height as usize - 1);
    let stride = image.stride as usize;
    let pixels = image.pixels.as_slice();
    (
        pixels[iy * stride + ix] as f64,
        pixels[iy * stride + jx] as f64,
        pixels[jy * stride + ix] as f64,
        pixels[jy * stride + jx] as f64,
    )
}

/// Vectorize mask construction with complete in-slice lane groups and a scalar tail; no vector load may cross the input slice.
#[cfg(target_arch = "aarch64")]
#[inline]
unsafe fn masks_neon(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    first: usize,
    phase: f64,
    step: f64,
    count: usize,
    threshold: f64,
    inverted: bool,
) -> (u64, u64) {
    use std::arch::aarch64::*;
    unsafe {
        // No pixel is addressable for an empty image, including sanitized lanes.
        if image.width <= 0 || image.height <= 0 {
            return (0, 0);
        }
        let zero = vdupq_n_f64(0.0);
        let one = vdupq_n_f64(1.0);
        let half = vdupq_n_f64(0.5);
        let phase = vdupq_n_f64(phase);
        let step = vdupq_n_f64(step);
        let ox = vdupq_n_f64(origin[0]);
        let oy = vdupq_n_f64(origin[1]);
        let dx = vdupq_n_f64(direction[0]);
        let dy = vdupq_n_f64(direction[1]);
        let width = vdupq_n_f64(image.width as f64);
        let height = vdupq_n_f64(image.height as f64);
        let xmax = vdupq_n_f64((image.width - 1) as f64);
        let ymax = vdupq_n_f64((image.height - 1) as f64);
        let cutoff = vdupq_n_f64(threshold);
        let mut black = 0;
        let mut valid = 0;
        let mut i = 0;
        while i + 2 <= count {
            let indices =
                vsetq_lane_f64::<1>((first + i + 1) as f64, vdupq_n_f64((first + i) as f64));
            let t = vmulq_f64(vaddq_f64(indices, phase), step);
            // Explicit multiply/add intrinsics deliberately do not use fused operations.
            let x = vaddq_f64(ox, vmulq_f64(dx, t));
            let y = vaddq_f64(oy, vmulq_f64(dy, t));
            let known = vandq_u64(
                vandq_u64(vcgeq_f64(x, zero), vcltq_f64(x, width)),
                vandq_u64(vcgeq_f64(y, zero), vcltq_f64(y, height)),
            );
            // Replace invalid coordinates before conversion or gathering: NaNs and
            // infinities must never become source indices. These dummy pixels are
            // masked out below, and all gathers remain slice-bounds checked.
            let x = vmaxq_f64(
                zero,
                vminq_f64(xmax, vsubq_f64(vbslq_f64(known, x, zero), half)),
            );
            let y = vmaxq_f64(
                zero,
                vminq_f64(ymax, vsubq_f64(vbslq_f64(known, y, zero), half)),
            );
            let xf = vrndmq_f64(x);
            let yf = vrndmq_f64(y);
            let ix = vcvtq_u64_f64(xf);
            let iy = vcvtq_u64_f64(yf);
            let fx = vsubq_f64(x, xf);
            let fy = vsubq_f64(y, yf);
            let p = gather(
                image,
                vgetq_lane_u64::<0>(ix) as usize,
                vgetq_lane_u64::<0>(iy) as usize,
            );
            let q = gather(
                image,
                vgetq_lane_u64::<1>(ix) as usize,
                vgetq_lane_u64::<1>(iy) as usize,
            );
            let p00 = vsetq_lane_f64::<1>(q.0, vdupq_n_f64(p.0));
            let p01 = vsetq_lane_f64::<1>(q.1, vdupq_n_f64(p.1));
            let p10 = vsetq_lane_f64::<1>(q.2, vdupq_n_f64(p.2));
            let p11 = vsetq_lane_f64::<1>(q.3, vdupq_n_f64(p.3));
            let wx = vsubq_f64(one, fx);
            let a = vaddq_f64(vmulq_f64(p00, wx), vmulq_f64(p01, fx));
            let b = vaddq_f64(vmulq_f64(p10, wx), vmulq_f64(p11, fx));
            let value = vaddq_f64(vmulq_f64(a, vsubq_f64(one, fy)), vmulq_f64(b, fy));
            let mut dark = vcltq_f64(value, cutoff);
            if inverted {
                dark = veorq_u64(dark, vdupq_n_u64(u64::MAX));
            }
            dark = vandq_u64(dark, known);
            valid |=
                ((vgetq_lane_u64::<0>(known) & 1) | ((vgetq_lane_u64::<1>(known) & 1) << 1)) << i;
            black |=
                ((vgetq_lane_u64::<0>(dark) & 1) | ((vgetq_lane_u64::<1>(dark) & 1) << 1)) << i;
            i += 2;
        }
        if i < count {
            let t = ((first + i) as f64 + vgetq_lane_f64::<0>(phase)) * vgetq_lane_f64::<0>(step);
            let x = origin[0] + direction[0] * t;
            let y = origin[1] + direction[1] * t;
            if let Some(value) = sample_scalar(image, x, y) {
                valid |= 1u64 << i;
                if (value < threshold) != inverted {
                    black |= 1u64 << i;
                }
            }
        }
        (black, valid)
    }
}
