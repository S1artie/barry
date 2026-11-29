// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Fit IATA bar tips with repeated, source-observed stripe sequences.

use crate::algorithm::{barry_core__qr_sample_point, perf_counter, MatrixImage};

const SAMPLES: usize = 640;
const BAND_COUNT: usize = 9;
const STEPS_PER_HEIGHT: usize = 64;
const MAX_TIP_STEPS: usize = 112;
const MIN_TIP_BANDS: usize = 5;

#[derive(Clone, Copy, Default)]
struct Band {
    start: usize,
    end: usize,
    sum: f64,
    norm: f64,
    offset: usize,
    first_loss: f64,
    loss: usize,
    tip: Option<f64>,
}

fn center(band: usize) -> f64 {
    0.12 + band as f64 * (0.76 / (BAND_COUNT - 1) as f64)
}

fn sample(image: &MatrixImage<'_>, quad: &[f64; 8], v: f64, row: &mut [f64], valid: &mut [i64]) {
    let a = [quad[0] + v * (quad[6] - quad[0]), quad[1] + v * (quad[7] - quad[1])];
    let b = [quad[2] + v * (quad[4] - quad[2]), quad[3] + v * (quad[5] - quad[3])];
    let du = 1.25 / (row.len() - 1) as f64;
    for i in 0..row.len() {
        let u = i as f64 * du - 0.125;
        barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
            a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1]), row, valid, i as i64);
    }
}

fn side(bands: &[Band; BAND_COUNT]) -> Option<[f64; 2]> {
    let mut slopes = [0.0; BAND_COUNT * (BAND_COUNT - 1) / 2];
    let mut intercepts = [0.0; BAND_COUNT];
    let mut k = 0;
    let mut n = 0;
    for (i, lhs) in bands.iter().enumerate() {
        let Some(a) = lhs.tip else { continue; };
        for (j, rhs) in bands[..i].iter().enumerate() {
            if let Some(b) = rhs.tip {
                slopes[k] = (a - b) / (center(i) - center(j));
                k += 1;
            }
        }
        n += 1;
    }
    if n < MIN_TIP_BANDS {
        return None;
    }
    let slope = *slopes[..k].select_nth_unstable_by(k / 2, f64::total_cmp).1;
    let mut span = [(0.0, 0.0); BAND_COUNT];
    for (value, (i, tip)) in span.iter_mut().zip(
        bands.iter().enumerate().filter_map(|(i, band)| Some((i, band.tip?))),
    ) {
        let x = center(i);
        *value = (x, tip - slope * x);
    }
    for (value, &(_, intercept)) in intercepts[..n].iter_mut().zip(&span) {
        *value = intercept;
    }
    let intercept = *intercepts[..n].select_nth_unstable_by(n / 2, f64::total_cmp).1;
    let mut supported = span[..n].iter().filter(|&&(_, y)| (y - intercept).abs() <= 0.10);
    let first = supported.next()?.0;
    let (mut count, mut last) = (1, first);
    for &(x, _) in supported {
        count += 1;
        last = x;
    }
    if count < MIN_TIP_BANDS || last - first < 0.35 {
        return None;
    }
    Some([intercept, intercept + slope])
}

/// Refit the tips using a template formed from the same body's observed stripes.
/// A segment must retain both stripe identity and local modulation; unrelated
/// label marks, blank paper, and unavailable samples cannot continue it.
pub(crate) fn fit(image: &MatrixImage<'_>, quad: [f64; 8], digits: usize, deadline: f64) -> Option<[f64; 8]> {
    if digits == 0 || perf_counter() >= deadline {
        return None;
    }
    let n = (3 * (9 + 14 * digits)).min(SAMPLES);
    let mut reference = [0.0; SAMPLES];
    let mut row = [0.0; SAMPLES];
    let mut valid = [0; SAMPLES];
    let (mut prefix, mut squares, mut missing) = ([0.0; SAMPLES + 1], [0.0; SAMPLES + 1], [0u16; SAMPLES + 1]);
    let mut original = [Band::default(); BAND_COUNT];
    sample(image, &quad, 0.5, &mut reference[..n], &mut valid[..n]);
    let half = (n * 9 / 100).max(10);
    let drift = n * 45 / 1000;
    for (i, band) in original.iter_mut().enumerate() {
        let mid = ((center(i) + 0.125) * 0.8 * (n - 1) as f64).round() as usize;
        let start = mid - half;
        let end = mid + half;
        if valid[start..end].contains(&0) { continue; }
        let count = (end - start) as f64;
        let sum: f64 = reference[start..end].iter().sum();
        let square: f64 = reference[start..end].iter().map(|v| v * v).sum();
        let norm = (square - sum * sum / count).sqrt();
        if norm >= 4.0 * count.sqrt() {
            *band = Band { start, end, sum, norm, offset: start, ..Band::default() };
        }
    }
    if original.iter().filter(|band| band.norm > 0.0).count() < MIN_TIP_BANDS {
        return None;
    }
    let mut tips = [[0.0; 2]; 2];
    for (side_index, sign) in [-1.0, 1.0].into_iter().enumerate() {
        let mut bands = original;
        for tick in 1..=MAX_TIP_STEPS {
            if perf_counter() >= deadline { return None; }
            if bands.iter().all(|band| band.norm == 0.0 || band.tip.is_some()) { break; }
            let v = 0.5 + sign * tick as f64 / STEPS_PER_HEIGHT as f64;
            sample(image, &quad, v, &mut row[..n], &mut valid[..n]);
            for i in 0..n {
                let value = row[i];
                prefix[i + 1] = prefix[i] + value;
                squares[i + 1] = squares[i] + value * value;
                missing[i + 1] = missing[i] + u16::from(valid[i] == 0);
            }
            for band in &mut bands {
                if band.norm == 0.0 || band.tip.is_some() { continue; }
                let count = band.end - band.start;
                let count_f = count as f64;
                let template = &reference[band.start..band.end];
                let mut observed = false;
                let mut coherent = false;
                let lower = band.start - drift;
                let upper = band.start + drift;
                let preferred = band.offset;
                for off in std::iter::once(preferred).chain((lower..=upper).filter(|&i| i != preferred)) {
                    if missing[off + count] != missing[off] { continue; }
                    observed = true;
                    let sum = prefix[off + count] - prefix[off];
                    let square = squares[off + count] - squares[off];
                    let dot: f64 = row[off..off + count].iter().zip(template).map(|(&p, &r)| p * r).sum();
                    let variance = (square - sum * sum / count_f).max(0.0);
                    let strength = dot - band.sum * sum / count_f;
                    let required = 0.53 * band.norm;
                    if strength > 0.0 && strength * strength >= required * required
                        * variance.max((0.65 * band.norm).powi(2))
                    {
                        coherent = true;
                        band.offset = off;
                        break;
                    }
                }
                if coherent {
                    band.loss = 0;
                } else if observed {
                    if band.loss == 0 { band.first_loss = v; }
                    band.loss += 1;
                    if band.loss == 3 {
                        band.tip = Some(band.first_loss - sign * 0.5 / STEPS_PER_HEIGHT as f64);
                    }
                } else {
                    // Missing pixels cannot be the observed end of a stripe.
                    band.norm = 0.0;
                }
            }
        }
        tips[side_index] = side(&bands)?;
    }
    if (tips[1][0] - tips[0][0]).min(tips[1][1] - tips[0][1]) <= 0.0 { return None; }
    let [a, b] = tips[0];
    let [d, c] = tips[1];
    Some([
        quad[0] + a * (quad[6] - quad[0]), quad[1] + a * (quad[7] - quad[1]),
        quad[2] + b * (quad[4] - quad[2]), quad[3] + b * (quad[5] - quad[3]),
        quad[2] + c * (quad[4] - quad[2]), quad[3] + c * (quad[5] - quad[3]),
        quad[0] + d * (quad[6] - quad[0]), quad[1] + d * (quad[7] - quad[1]),
    ])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::algorithm::BarryGray;

    #[test]
    fn itf_iata_tip_fit_extends_short_seed_without_following_label_stripes() {
        let (w, h) = (640, 192);
        let mut pixels = vec![222; w * h];
        for (y, row) in pixels.chunks_exact_mut(w).enumerate() {
            for (x, value) in row.iter_mut().enumerate().take(560).skip(80) {
                let bar = (x / 3 + x / 29 + x / 47) % 2 == 0;
                let body_or_mark = (36..151).contains(&y)
                    || (151..177).contains(&y) && (460..520).contains(&x);
                if bar && body_or_mark {
                    *value = 26;
                }
            }
        }
        fn image(bytes: &[u8], width: usize, height: usize) -> MatrixImage<'_> {
            MatrixImage { pixels: BarryGray::new(bytes), width: width as i64,
                height: height as i64, stride: width as i64 }
        }
        let seed = [80., 62., 560., 62., 560., 121., 80., 121.];
        let corners = fit(&image(&pixels, w, h), seed, 12, f64::INFINITY).expect("observed tips");
        for (y, expected) in corners[1..].iter().step_by(2).zip([36., 36., 151., 151.]) {
            assert!((y - expected).abs() < 4.0, "{corners:?}");
        }
        // If the ink continues to the source edge, no visible white end
        // exists on that side. Out-of-image rows must not manufacture it.
        for y in 0..36 {
            pixels.copy_within(36 * w..37 * w, y * w);
        }
        assert!(fit(&image(&pixels, w, h), seed, 12, f64::INFINITY).is_none());
    }
}
