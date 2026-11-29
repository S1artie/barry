// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.

use super::*;

#[test]
fn rotated_bodies_remain_separate_with_padded_stride_and_output_cap() {
    let (width, height) = (185, 140);
    let (dy, dx) = 0.39_f64.sin_cos();
    let (cx, cy) = (width as f64 * 0.5, height as f64 * 0.5);
    let boxes = [(-74.0, -20.0), (20.0, 74.0)];
    let stripes = [3., 2., 4., 5., 3., 3., 2., 4., 5., 3., 2., 4., 3., 2., 3., 3., 3.];
    let mut packed = vec![225; width * height];
    for (i, pixel) in packed.iter_mut().enumerate() {
        let x = (i % width) as f64 + 0.5 - cx;
        let y = (i / width) as f64 + 0.5 - cy;
        let (t, s) = (x * dx + y * dy, -x * dy + y * dx);
        if t >= 0.0 {
            *pixel = 28;
        }
        if (-24.0..24.0).contains(&s) {
            for (id, (lo, hi)) in boxes.into_iter().enumerate() {
                if (lo..hi).contains(&t) {
                    let mut local = t - lo;
                    for (stripe, run) in stripes.into_iter().enumerate() {
                        if local < run {
                            *pixel = if (stripe + id) % 2 == 0 { 28 } else { 225 };
                            break;
                        }
                        local -= run;
                    }
                }
            }
        }
    }
    let image = Image { pixels: &packed, width, height, stride: width };
    let mut out = [[[0.0; 2]; 4]; 32];
    let result = locate(image, perf_counter() + 5.0, &mut out);
    assert!(!result.limited && !result.timed_out);
    for (lo, hi) in boxes {
        let expected = [[lo, -24.0], [hi, -24.0], [hi, 24.0], [lo, 24.0]].map(|[t, s]| {
            [cx + t * dx - s * dy, cy + t * dy + s * dx]
        });
        assert!(out[..result.count].iter().any(|q| expected.iter().all(|&[x, y]| {
            q.iter().any(|&[u, v]| (x - u).hypot(y - v) < 8.0)
        })), "missing body {expected:?}");
    }

    let stride = width + 13;
    let mut padded = vec![0; (height - 1) * stride + width];
    for (src, dst) in packed.chunks_exact(width).zip(padded.chunks_mut(stride)) {
        dst[..width].copy_from_slice(src);
    }
    let image = Image { pixels: &padded, stride, ..image };
    let mut padded_out = [[[0.0; 2]; 4]; 32];
    let padded_result = locate(image, perf_counter() + 5.0, &mut padded_out);
    assert!(!padded_result.limited && !padded_result.timed_out);
    assert_eq!(padded_out[..padded_result.count], out[..result.count]);

    let capped = locate(image, perf_counter() + 5.0, &mut padded_out[..1]);
    assert!(!capped.timed_out && capped.limited);
    assert_eq!(capped.count, 1);
    assert!(out[..result.count].contains(&padded_out[0]));

    let expired = locate(image, perf_counter(), &mut padded_out[..1]);
    assert!(expired.timed_out && !expired.limited);
    assert_eq!(expired.count, 0);
}

#[test]
fn duplicate_recovery_does_not_consume_capacity_or_replace_primary() {
    let quad = |x| [[x, 4.0], [x + 10.0, 4.0], [x + 10.0, 14.0], [x, 14.0]];
    let primary = Candidate { corners: quad(4.0), score: 1.0 };
    let mut recovered = [
        Candidate { corners: quad(4.5), score: 3.0 },
        Candidate { corners: quad(18.0), score: 2.0 },
    ];
    let image = Image { pixels: &[0; 32 * 20], width: 32, height: 20, stride: 32 };
    let mut out = [[[0.0; 2]; 4]; 1];
    assert_eq!(finish([&mut [primary], &mut recovered[..1]], image, &mut out), (1, false));
    assert_eq!(out[0], primary.corners);
    assert_eq!(finish([&mut [primary], &mut recovered], image, &mut out), (1, true));
    assert_eq!(out[0], primary.corners);
}
