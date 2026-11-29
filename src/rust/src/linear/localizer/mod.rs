// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Signed scan tracks publish ordinary-linear geometry. Tensor hints only nominate
//! local scans; they cannot publish geometry without independent measured support.

use crate::clock::perf_counter;

pub(super) mod hybrid;
pub(super) mod scan_tracks;
pub(super) mod tensor;

#[derive(Clone, Copy)]
pub(crate) struct Image<'a> {
    pub pixels: &'a [u8],
    pub width: usize,
    pub height: usize,
    pub stride: usize,
}

impl Image<'_> {
    #[inline]
    pub(crate) fn at(&self, x: usize, y: usize) -> u8 {
        self.pixels[y * self.stride + x]
    }
}

#[derive(Clone, Copy)]
pub(crate) struct Candidate {
    pub corners: [[f64; 2]; 4],
    pub score: f64,
}

type Point = [f64; 2];
pub(crate) type Quad = [Point; 4];
pub(crate) const DUPLICATE_IOU: f64 = 0.70;

pub(crate) struct Outcome {
    pub count: usize,
    pub timed_out: bool,
    pub limited: bool,
}

/// The image layout is already validated. The absolute deadline is in the shared
/// clock domain. Finalization keeps completed proposals even after time expires.
pub(crate) fn locate(image: Image<'_>, deadline: f64, output: &mut [Quad]) -> Outcome {
    if perf_counter() >= deadline {
        return Outcome { count: 0, timed_out: true, limited: false };
    }
    let (mut tracks, primary_count) = hybrid::detect::<true>(image, deadline);
    let (primary, recovered) = tracks.split_at_mut(primary_count);
    let (count, limited) = finish([primary, recovered], image, output);
    Outcome { count, timed_out: perf_counter() >= deadline, limited }
}

pub(crate) fn side(a: Point, b: Point, p: Point) -> f64 {
    (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
}

fn area(p: &[Point]) -> f64 {
    p.get(1..).map_or(0.0, |tail| {
        tail.windows(2).map(|w| side(p[0], w[0], w[1])).sum::<f64>() * 0.5
    })
}

fn point_order(a: &Point, b: &Point) -> std::cmp::Ordering {
    a[1].total_cmp(&b[1]).then_with(|| a[0].total_cmp(&b[0]))
}

pub(crate) fn canonical(mut p: Quad) -> Option<Quad> {
    if p.iter().flatten().any(|v| !v.is_finite()) {
        return None;
    }
    if area(&p) < 0.0 {
        p.reverse();
    }
    if (0..4).any(|i| side(p[i], p[(i + 1) % 4], p[(i + 2) % 4]) <= 1e-8) {
        return None;
    }
    let first = (0..4).min_by(|&a, &b| point_order(&p[a], &p[b])).unwrap();
    p.rotate_left(first);
    Some(p)
}

fn bounds(p: &Quad) -> [f64; 4] {
    p[1..].iter().fold([p[0][0], p[0][1], p[0][0], p[0][1]], |b, p| {
        [b[0].min(p[0]), b[1].min(p[1]), b[2].max(p[0]), b[3].max(p[1])]
    })
}

fn visible(p: &Quad, width: usize, height: usize) -> bool {
    let [l, t, r, b] = bounds(p);
    l < width as f64 && t < height as f64 && r > 0.0 && b > 0.0
}

pub(crate) fn iou(a: &Quad, b: &Quad) -> f64 {
    let [x0, y0, x1, y1] = bounds(a);
    let [u0, v0, u1, v1] = bounds(b);
    if x0 >= u1 || x1 <= u0 || y0 >= v1 || y1 <= v0 {
        return 0.0;
    }
    // A convex quad clipped by a convex quad has at most eight vertices.
    let mut input = [[0.0; 2]; 12];
    let mut output = input;
    input[..4].copy_from_slice(a);
    let mut n = 4;
    for i in 0..4 {
        let (p, q) = (b[i], b[(i + 1) % 4]);
        let mut last = input[n - 1];
        let mut previous = side(p, q, last);
        let mut used = 0;
        for &current in &input[..n] {
            let distance = side(p, q, current);
            if (previous >= 0.0) != (distance >= 0.0) {
                let t = previous / (previous - distance);
                output[used] = [last[0] + t * (current[0] - last[0]), last[1] + t * (current[1] - last[1])];
                used += 1;
            }
            if distance >= 0.0 {
                output[used] = current;
                used += 1;
            }
            last = current;
            previous = distance;
        }
        if used < 3 {
            return 0.0;
        }
        (input, output) = (output, input);
        n = used;
    }
    let (a_area, b_area) = (area(a), area(b));
    let intersection = area(&input[..n]).clamp(0.0, a_area.min(b_area));
    intersection / (a_area + b_area - intersection)
}

pub(crate) fn finish<const N: usize>(mut tiers: [&mut [Candidate]; N], image: Image<'_>, output: &mut [Quad]) -> (usize, bool) {
    let order = |a: &Candidate, b: &Candidate| b.score.total_cmp(&a.score)
        .then_with(|| a.corners.iter().zip(&b.corners).map(|(x, y)| point_order(x, y))
            .find(|order| !order.is_eq()).unwrap_or(std::cmp::Ordering::Equal));
    for tier in &mut tiers {
        tier.sort_unstable_by(order);
    }
    let mut count = 0;
    let mut limited = false;
    for r in tiers.into_iter().flatten().filter(|p| p.score.is_finite()) {
        let Some(q) = canonical(r.corners) else { continue };
        if !visible(&q, image.width, image.height) || output[..count].iter().any(|p| iou(p, &q) >= DUPLICATE_IOU) {
            continue;
        }
        if count == output.len() {
            limited = true;
            break;
        }
        output[count] = q;
        count += 1;
    }
    output[..count].sort_unstable_by(|a, b| point_order(&a[0], &b[0]));
    (count, limited)
}

#[cfg(test)]
mod tests;
