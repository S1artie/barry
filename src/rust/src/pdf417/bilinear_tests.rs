// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Independent scalar point sampling is the numerical oracle. Threshold neighbours, invalid coordinates, minimal stride storage and unfused rounding distinguish exact implementation parity from approximate image similarity.
use super::bilinear::bilinear_masks;
use crate::execution::MatrixImage;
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

/// Build the scalar sampling oracle using the original point sampler rather than production vector masks.
fn reference(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    first: usize,
    phase: f64,
    step: f64,
    count: usize,
) -> ([f64; 64], u64) {
    let mut samples = [0.; 64];
    let mut valid = [0; 64];
    for i in 0..count {
        let index = (first + i) as f64;
        let shifted = index + phase;
        let t = shifted * step;
        let dx = direction[0] * t;
        let dy = direction[1] * t;
        let x = origin[0] + dx;
        let y = origin[1] + dy;
        crate::algorithm::barry_core__qr_sample_point(
            image.pixels,
            image.width,
            image.height,
            image.stride,
            x,
            y,
            &mut samples,
            &mut valid,
            i as i64,
        );
    }
    let mask = valid
        .iter()
        .enumerate()
        .fold(0, |mask, (i, &v)| mask | if v != 0 { 1u64 << i } else { 0 });
    (samples, mask)
}

/// Compare production samples/masks against the independent scalar oracle, including exact value bits where asserted.
fn compare(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    first: usize,
    phase: f64,
    step: f64,
    count: usize,
    threshold: f64,
) {
    let (samples, valid) = reference(image, origin, direction, first, phase, step, count);
    for inverted in [false, true] {
        let mut black = 0;
        for i in 0..count {
            if valid & (1u64 << i) != 0 && ((samples[i] < threshold) != inverted) {
                black |= 1u64 << i;
            }
        }
        let actual = bilinear_masks(
            image, origin, direction, first, phase, step, count, threshold, inverted,
        );
        assert_eq!(actual, (black, valid),
            "origin={origin:?} direction={direction:?} first={first} phase={phase} step={step} count={count} threshold={threshold:?} inverted={inverted}");
        // Unknown support must never become logical white (or black).
        assert_eq!(actual.0 & !actual.1, 0);
        assert_eq!((actual.1 & !actual.0) & !valid, 0);
        if count < 64 {
            assert_eq!((actual.0 | actual.1) >> count, 0);
        }
    }
}

/// Probe threshold-adjacent floating-point values so rounding changes cannot hide behind coarse intensity comparisons.
fn compare_neighbors(
    image: MatrixImage<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    first: usize,
    phase: f64,
    step: f64,
    count: usize,
) {
    let (samples, valid) = reference(image, origin, direction, first, phase, step, count);
    for i in 0..count {
        if valid & (1u64 << i) != 0 {
            for threshold in [samples[i].next_down(), samples[i], samples[i].next_up()] {
                compare(
                    image, origin, direction, first, phase, step, count, threshold,
                );
            }
        }
    }
}

/// Regression: all directions counts and profile index boundaries.
#[test]
fn all_directions_counts_and_profile_index_boundaries() {
    let pixels: Vec<u8> = (0..(64 * 79 + 67))
        .map(|i| ((i * 37 + i / 79 * 19) % 256) as u8)
        .collect();
    let source = image(&pixels, 67, 65, 79);
    for orientation in 0..32 {
        let angle = orientation as f64 * std::f64::consts::PI / 16.;
        let direction = [angle.cos(), angle.sin()];
        for count in 1..=64 {
            for first in [0, 63, 64, 4095, 4096] {
                for (phase, step) in [(1., 0.25), (0.5, 1.371_093_75)] {
                    let t = (first as f64 + phase) * step;
                    let origin = [32.5 - direction[0] * t, 31.5 - direction[1] * t];
                    compare(
                        source, origin, direction, first, phase, step, count, 127.375,
                    );
                }
            }
        }
        compare_neighbors(
            source,
            [31.125, 32.875],
            direction,
            0,
            0.5,
            0.731_234_567_89,
            7,
        );
    }
}

/// Regression: near cardinal integer half pixel and clamp threshold neighbors.
#[test]
fn near_cardinal_integer_half_pixel_and_clamp_threshold_neighbors() {
    let pixels: Vec<u8> = (0..(4 * 13 + 9))
        .map(|i| ((i * 73 + 11) % 256) as u8)
        .collect();
    let source = image(&pixels, 9, 5, 13);
    for base in [0f64, 0.5, 1., 1.5, 4., 4.5, 8.5, 9.] {
        for x in [base.next_down(), base, base.next_up()] {
            for y in [
                0.,
                0.5f64.next_down(),
                0.5,
                0.5f64.next_up(),
                2.125,
                4.5,
                5.,
            ] {
                for direction in [
                    [1., 0.],
                    [-1., 0.],
                    [0., 1.],
                    [0., -1.],
                    [1., 2f64.powi(-40)],
                    [2f64.powi(-40), -1.],
                ] {
                    compare_neighbors(source, [x, y], direction, 0, 0.5, 0.312_345_678_9, 3);
                    compare(source, [x, y], direction, 0, 1., 0.25, 5, 123.625);
                }
            }
        }
    }
}

/// Regression: minimal final row and single pixel dimensions.
#[test]
fn minimal_final_row_and_single_pixel_dimensions() {
    for (width, height, stride) in [(1, 1, 7), (1, 7, 5), (9, 1, 13), (9, 7, 13)] {
        let pixels: Vec<u8> = (0..((height - 1) * stride + width))
            .map(|i| ((i * 47 + 3) % 256) as u8)
            .collect();
        let source = image(&pixels, width, height, stride);
        for count in 1..=64 {
            for origin in [
                [0., 0.],
                [0.5, 0.5],
                [width as f64 - 0.125, height as f64 - 0.125],
            ] {
                for direction in [[0., 0.], [0.25, 0.], [0., -0.25], [-0.25, -0.25]] {
                    compare(source, origin, direction, 0, 0.5, 0.375, count, 128.125);
                }
            }
        }
        compare_neighbors(
            source,
            [width as f64 - 0.125, height as f64 - 0.125],
            [0., 0.],
            4095,
            1.,
            0.25,
            3,
        );
    }
}

/// Regression: nonfinite outside and signed zero support.
#[test]
fn nonfinite_outside_and_signed_zero_support() {
    let pixels = [0, 255, 193, 71];
    let source = image(&pixels, 2, 2, 2);
    for coordinate in [
        f64::NEG_INFINITY,
        -1.,
        -f64::MIN_POSITIVE,
        -0.,
        0.,
        0.5,
        2f64.next_down(),
        2.,
        f64::INFINITY,
        f64::NAN,
    ] {
        for origin in [[coordinate, 0.5], [0.5, coordinate]] {
            for count in [1, 2, 3, 63, 64] {
                for threshold in [
                    -0.,
                    0.,
                    0f64.next_down(),
                    0f64.next_up(),
                    127.5,
                    255.25,
                    f64::NAN,
                ] {
                    compare(source, origin, [0., 0.], 0, 0.5, 0.75, count, threshold);
                }
            }
        }
    }
    for direction in [[f64::NAN, 0.], [0., f64::INFINITY], [f64::NEG_INFINITY, 1.]] {
        compare(source, [0.5, 0.5], direction, 0, 1., 0.25, 64, 128.);
    }
}

/// Regression: separately rounded coordinates not fused multiply add.
#[test]
fn separately_rounded_coordinates_not_fused_multiply_add() {
    let pixels = [
        0, 64, 128, 192, 0, 64, 128, 192, 0, 64, 128, 192, 0, 64, 128, 192,
    ];
    let source = image(&pixels, 4, 4, 4);
    let d = 1. + 2f64.powi(-27);
    let t = 134_217_727.;
    let o = -134_217_726.;
    let product = d * t;
    assert_eq!(o + product, 2.);
    assert!(d.mul_add(t, o) < 2.);
    compare_neighbors(source, [o, 1.5], [d, 0.], 1, 0., t, 2);
    let vertical = [
        0, 0, 0, 0, 64, 64, 64, 64, 128, 128, 128, 128, 192, 192, 192, 192,
    ];
    compare_neighbors(image(&vertical, 4, 4, 4), [1.5, o], [0., d], 1, 0., t, 2);
}

/// Regression: every pixel value and exact fractional thresholds.
#[test]
fn every_pixel_value_and_exact_fractional_thresholds() {
    let pixels: Vec<u8> = (0..=255).collect();
    let source = image(&pixels, 256, 1, 256);
    for first in [0, 64, 128, 192] {
        compare_neighbors(source, [0., 0.5], [1., 0.], first, 0.5, 1., 64);
        compare_neighbors(source, [0., 0.5], [1., 0.], first, 0.5, 0.913_579_246_8, 7);
    }
}

/// Regression: pixel row and column reductions preserve original value bits.
#[test]
fn pixel_row_and_column_reductions_preserve_original_value_bits() {
    /// Read original bilinear sample bits through the scalar point sampler for exact reduction comparisons.
    fn original(source: MatrixImage<'_>, x: f64, y: f64) -> Option<u64> {
        let mut value = [0.];
        let mut valid = [0];
        crate::algorithm::barry_core__qr_sample_point(
            source.pixels,
            source.width,
            source.height,
            source.stride,
            x,
            y,
            &mut value,
            &mut valid,
            0,
        );
        (valid[0] != 0).then_some(value[0].to_bits())
    }
    for (width, height) in [(1usize, 1usize), (37, 19), (19, 37)] {
        let stride = width + 7;
        for seed in (0..=255).step_by(17) {
            let pixels: Vec<_> = (0..stride * (height - 1) + width)
                .map(|i| ((i * 73 + seed) % 256) as u8)
                .collect();
            let source = image(&pixels, width, height, stride);
            for row in [0, height / 2, height - 1] {
                for x in [
                    -1.,
                    -0.,
                    0.,
                    0.125,
                    0.5f64.next_down(),
                    0.5,
                    0.5f64.next_up(),
                    1.,
                    1.625,
                    width as f64 - 0.125,
                    width as f64,
                    f64::NAN,
                    f64::INFINITY,
                ] {
                    assert_eq!(
                        super::bilinear::sample_row(source, x, row).map(f64::to_bits),
                        original(source, x, row as f64 + 0.5)
                    );
                }
            }
            for column in [0, width / 2, width - 1] {
                for y in [
                    -1.,
                    -0.,
                    0.,
                    0.125,
                    0.5f64.next_down(),
                    0.5,
                    0.5f64.next_up(),
                    1.,
                    1.625,
                    height as f64 - 0.125,
                    height as f64,
                    f64::NAN,
                    f64::INFINITY,
                ] {
                    assert_eq!(
                        super::bilinear::sample_column(source, y, column).map(f64::to_bits),
                        original(source, column as f64 + 0.5, y)
                    );
                }
            }
        }
    }
}
