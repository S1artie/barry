// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Original-pixel circular finder and staggered-lattice fitting. Neither
//! nomination nor geometry publication consults codewords or error correction.

use crate::clock::perf_counter;
use crate::execution::MatrixImage;
use crate::projective::quad_homography;
use crate::qr::numerics::barry_core__qr_sample_point;

use super::{GridDecoder, COLUMNS, MAX_BYTES, ROWS, UNKNOWN};

const CAPACITY: usize = 128;
const QUANTUM: usize = 16_384;
const SQRT3: f64 = 1.732_050_807_568_877_2;
const ROW_STEP: f64 = SQRT3 / 2.;
const HALF_HEIGHT: f64 = 16. * ROW_STEP + 1. / SQRT3;
const LEFT: f64 = -14.5;
const RIGHT: f64 = 15.5;
// ISO/IEC 16023 §4.11. The outer 9-pitch diameter contains three
// dark bands and intervening light bands of equal thickness outside the hole.
const INNER: f64 = 1. / SQRT3;
const BAND: f64 = (4.5 - INNER) / 5.;
const EDGE: f64 = INNER + 4. * BAND;
const RAYS: [[f64; 2]; 16] = [
    [1., 0.], [0.9238795325112867, 0.3826834323650898], [0.7071067811865476, 0.7071067811865476],
    [0.3826834323650898, 0.9238795325112867], [0., 1.], [-0.3826834323650898, 0.9238795325112867],
    [-0.7071067811865476, 0.7071067811865476], [-0.9238795325112867, 0.3826834323650898],
    [-1., 0.], [-0.9238795325112867, -0.3826834323650898], [-0.7071067811865476, -0.7071067811865476],
    [-0.3826834323650898, -0.9238795325112867], [0., -1.], [0.3826834323650898, -0.9238795325112867],
    [0.7071067811865476, -0.7071067811865476], [0.9238795325112867, -0.3826834323650898],
];
// Figure 4/5 asymmetric dark orientation clusters, and fixed light neighbors.
// The two upper-right filler cells are not orientation clusters.
const MARKS_DARK: [(usize, usize); 11] = [
    (9, 10), (9, 11), (10, 11), (15, 7), (16, 8), (16, 20), (17, 20),
    (22, 10), (23, 10), (22, 17), (23, 17),
];
const MARKS_LIGHT: [(usize, usize); 7] = [
    (9, 17), (10, 17), (10, 18), (16, 7), (16, 19), (22, 11), (23, 16),
];

#[derive(Clone, Copy, Debug)]
pub(crate) struct Candidate {
    pub(crate) corners: [f64; 8],
    pub(crate) fit_error: f64,
    pub(crate) contrast: f64,
    map: Map,
    levels: Levels,
}

#[derive(Clone, Copy, Debug)]
struct Map([f64; 9]);

impl Map {
    fn affine([x, y]: [f64; 2], [a, d]: [f64; 2], [b, e]: [f64; 2]) -> Self {
        Self([a, b, x, d, e, y, 0., 0., 1.])
    }

    fn from_quad(quad: &[f64; 8], deadline: f64) -> Option<Self> {
        let mut coefficients = [0.; 9];
        if !quad_homography(quad, RIGHT - LEFT, 2. * HALF_HEIGHT, &mut coefficients, deadline) {
            return None;
        }
        for row in coefficients.chunks_exact_mut(3) {
            row[2] += -LEFT * row[0] + HALF_HEIGHT * row[1];
        }
        Some(Self(coefficients))
    }

    #[inline]
    fn point(self, x: f64, y: f64) -> Option<[f64; 2]> {
        let [a, b, c, d, e, f, g, h, w] = self.0;
        let z = g * x + h * y + w;
        (z > 1e-9).then(|| [(a * x + b * y + c) / z, (d * x + e * y + f) / z])
    }

    fn quad(self) -> Option<[f64; 8]> {
        let [x0, y0] = self.point(LEFT, -HALF_HEIGHT)?;
        let [x1, y1] = self.point(RIGHT, -HALF_HEIGHT)?;
        let [x2, y2] = self.point(RIGHT, HALF_HEIGHT)?;
        let [x3, y3] = self.point(LEFT, HALF_HEIGHT)?;
        Some([x0, y0, x1, y1, x2, y2, x3, y3])
    }

    fn compose(self, local: Self) -> Self {
        Self(std::array::from_fn(|i| {
            let col = i % 3;
            let row = i - col;
            self.0[row] * local.0[col] + self.0[row + 1] * local.0[col + 3]
                + self.0[row + 2] * local.0[col + 6]
        }))
    }

    fn rotated(self, angle: f64) -> Self {
        let (s, c) = angle.sin_cos();
        self.compose(Self::affine([0.; 2], [c, s], [-s, c]))
    }

    #[inline]
    fn at(self, image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
        sample(image, self.point(x, y)?)
    }
}

#[inline]
fn sample(image: MatrixImage<'_>, [x, y]: [f64; 2]) -> Option<f64> {
    let (mut value, mut valid) = ([0.], [0]);
    barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
                                x, y, &mut value, &mut valid, 0);
    (valid[0] != 0).then_some(value[0])
}

#[inline]
fn cell(row: usize, column: usize) -> [f64; 2] {
    [column as f64 - 14. + 0.5 * (row & 1) as f64, (row as f64 - 16.) * ROW_STEP]
}

#[derive(Clone, Copy, Debug)]
struct Levels { threshold: f64, contrast: f64, dark_low: bool }

impl Levels {
    #[inline]
    fn dark(self, v: f64) -> bool { (v < self.threshold) == self.dark_low }

    #[inline]
    fn signed(self, v: f64) -> f64 {
        (self.threshold - v) * if self.dark_low { 1. } else { -1. }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Progress { Pending, Done, Deadline, WorkLimit }

pub(crate) struct Frontend {
    candidates: Box<[Option<Candidate>]>,
    count: usize,
    pass: usize,
    x: usize,
    y: usize,
    previous: u8,
    // Double-written ring, making the last ten crossing locations contiguous.
    edges: [f64; 20],
    next_edge: usize,
    edge_count: usize,
    thresholds: [f64; 6],
    recent: [[f64; 3]; 16],
    recent_next: usize,
    ready: bool,
    status: Progress,
}

impl Frontend {
    pub(crate) fn new() -> Self {
        Self { candidates: vec![None; CAPACITY].into_boxed_slice(), count: 0,
               pass: 0, x: 0, y: 0, previous: 0, edges: [0.; 20], next_edge: 0, edge_count: 0,
               thresholds: [0.; 6], recent: [[0.; 3]; 16], recent_next: 0,
               ready: false, status: Progress::Pending }
    }

    pub(crate) fn reset(&mut self) {
        self.count = 0;
        self.pass = 0;
        self.x = 0;
        self.y = 0;
        self.next_edge = 0;
        self.edge_count = 0;
        self.recent.fill([0.; 3]);
        self.recent_next = 0;
        self.ready = false;
        self.status = Progress::Pending;
    }

    pub(crate) fn count(&self) -> usize { self.count }

    pub(crate) fn candidate(&self, i: usize) -> Candidate {
        assert!(i < self.count);
        self.candidates[i].unwrap()
    }

    pub(crate) fn advance(&mut self, image: MatrixImage<'_>, deadline: f64, admit_until: f64) -> Progress {
        if self.status != Progress::Pending { return self.status; }
        if perf_counter() >= deadline { self.status = Progress::Deadline; return self.status; }
        if perf_counter() >= admit_until { return self.status; }
        if image.width < 15 || image.height < 15 { self.status = Progress::Done; return self.status; }
        if !self.ready {
            let Some(choices) = thresholds(image, deadline) else {
                self.status = Progress::Deadline;
                return self.status;
            };
            self.thresholds = choices;
            self.ready = true;
        }
        let width = image.width as usize;
        let height = image.height as usize;
        let stride = image.stride as usize;
        let row_step = (width.min(height) / 440).clamp(1, 4);
        let bytes = image.pixels.as_slice();
        let mut remaining = QUANTUM;
        while remaining != 0 {
            let now = perf_counter();
            if now >= deadline { self.status = Progress::Deadline; break; }
            if now >= admit_until { break; }
            if self.y >= height {
                self.pass += 1;
                if self.pass == self.thresholds.len() {
                    self.status = Progress::Done;
                    break;
                }
                self.y = self.pass % row_step;
                self.recent.fill([0.; 3]);
                continue;
            }
            let threshold = self.thresholds[self.pass];
            let line = &bytes[self.y * stride..self.y * stride + width];
            if self.x == 0 {
                self.previous = line[0];
                self.x = 1;
            }
            let end = (self.x + remaining.min(256)).min(width);
            remaining -= end - self.x;
            while self.x < end {
                let x = self.x;
                let value = line[x];
                let old = self.previous;
                self.previous = value;
                self.x += 1;
                let dark_low = f64::from(value) < threshold;
                if (f64::from(old) < threshold) == dark_low { continue; }
                let edge = x as f64 - 0.5 + (threshold - f64::from(old)) / (f64::from(value) - f64::from(old));
                self.edges[self.next_edge] = edge;
                self.edges[self.next_edge + 10] = edge;
                self.next_edge = (self.next_edge + 1) % 10;
                self.edge_count = (self.edge_count + 1).min(10);
                if self.edge_count != 10 { continue; }
                let edges = &self.edges[self.next_edge..self.next_edge + 10];
                let pitch = (edges[9] - edges[0]) / (2. * EDGE);
                if pitch < 1.4 || pitch > f64::from(image.width.min(image.height) as i32) / 10.
                    || edges.windows(2).enumerate().any(|(i, w)| {
                        let span = (w[1] - w[0]) / pitch;
                        if i == 4 { !(0.96..=1.64).contains(&span) }
                        else { !(0.42..=1.32).contains(&span) }
                    }) { continue; }
                let seed = [(edges[4] + edges[5]) * 0.5, self.y as f64 + 0.5];
                if self.candidates[..self.count].iter().flatten().any(|c| {
                    c.map.point(0., 0.).is_some_and(|p| distance(p, seed) < 2. * pitch)
                }) || self.recent.iter().any(|&[x, y, p]| p > 0. && distance([x, y], seed) < 0.48 * p) {
                    continue;
                }
                if perf_counter() >= deadline { self.status = Progress::Deadline; return self.status; }
                let mut bands = [0.; 2];
                for (i, w) in edges.windows(2).enumerate().skip(1).take(7) {
                    let x = ((w[0] + w[1]) * 0.5) as usize;
                    bands[i % 2] += f64::from(line[x]);
                }
                let local = (bands[0] / 3. + bands[1] / 4.) * 0.5;
                let Some((map, levels, error)) = finder_seed(image, seed, pitch, local, dark_low, deadline)
                    .or_else(|| {
                        if (local - threshold).abs() > 10. {
                            finder_seed(image, seed, pitch, threshold, dark_low, deadline)
                        } else { None }
                    }) else { continue; };
                let [cx, cy] = map.point(0., 0.).unwrap();
                if self.recent.iter().any(|&[x, y, p]| p > 0. && distance([x, y], [cx, cy]) < 0.85 * p) {
                    continue;
                }
                self.recent[self.recent_next] = [cx, cy, pitch];
                self.recent_next = (self.recent_next + 1) % self.recent.len();
                let Some(candidate) = orient(image, map, levels, error, deadline) else { continue; };
                if self.count == CAPACITY { self.status = Progress::WorkLimit; return self.status; }
                self.candidates[self.count] = Some(candidate);
                self.count += 1;
            }
            if self.x == width {
                self.y += row_step;
                self.x = 0;
                self.edge_count = 0;
                self.next_edge = 0;
            }
        }
        self.status
    }
}

fn distance(a: [f64; 2], b: [f64; 2]) -> f64 { (a[0] - b[0]).hypot(a[1] - b[1]) }

fn thresholds(image: MatrixImage<'_>, deadline: f64) -> Option<[f64; 6]> {
    let (width, height, stride) = (image.width as usize, image.height as usize, image.stride as usize);
    let mut histogram = [0u32; 256];
    let pixels = image.pixels.as_slice();
    for y in (0..height).step_by((height / 96).max(1)) {
        if perf_counter() >= deadline { return None; }
        for &v in pixels[y * stride..y * stride + width].iter().step_by((width / 96).max(1)) {
            histogram[v as usize] += 1;
        }
    }
    let total = f64::from(histogram.iter().sum::<u32>());
    let sum = histogram.iter().enumerate().map(|(v, &n)| v as f64 * f64::from(n)).sum::<f64>();
    let (mut count, mut partial, mut best, mut low, mut high) = (0., 0., 0., 0., 255.);
    for (i, &n) in histogram.iter().enumerate() {
        count += f64::from(n);
        partial += i as f64 * f64::from(n);
        if count == 0. || count == total { continue; }
        let a = partial / count;
        let b = (sum - partial) / (total - count);
        let separation = (a - b) * (a - b) * count * (total - count);
        if separation > best { (best, low, high) = (separation, a, b); }
    }
    // The Otsu dark cluster can include a large printed parcel. Keep two
    // fallback cuts tied to the observed intensity range, not that cluster.
    let first = histogram.iter().position(|&n| n > 0)? as f64;
    let last = histogram.iter().rposition(|&n| n > 0)? as f64;
    let range = last - first;
    Some([low + 0.5 * (high - low), low + 0.30 * (high - low), low + 0.70 * (high - low),
          low + 0.14 * (high - low), first + 0.37 * range, last - 0.37 * range])
}

/// Locate five signed crossings on each side of the light central hole.
fn trace(image: MatrixImage<'_>, center: [f64; 2], [dx, dy]: [f64; 2], pitch: f64,
         levels: Levels) -> Option<(f64, f64)> {
    let start = sample(image, center)?;
    if levels.dark(start) { return None; }
    let mut sides = [[0.; 5]; 2];
    let step = (pitch * 0.15).clamp(0.36, 2.75);
    for (edges, sign) in sides.iter_mut().zip([-1., 1.]) {
        let (mut count, mut t, mut previous) = (0, step, start);
        while t < pitch * 6.1 && count < edges.len() {
            let value = sample(image, [center[0] + sign * t * dx, center[1] + sign * t * dy])?;
            if levels.dark(value) != levels.dark(previous) {
                edges[count] = t - step + step * (levels.threshold - previous) / (value - previous);
                count += 1;
            }
            t += step;
            previous = value;
        }
        if count != edges.len() { return None; }
    }
    let measured = (sides[0][4] + sides[1][4]) / (2. * EDGE);
    if !(pitch * 0.54..=pitch * 1.62).contains(&measured) { return None; }
    let hole = (sides[0][0] + sides[1][0]) / measured;
    if !(0.90..=1.48).contains(&hole) { return None; }
    let middle = (0..5).map(|i| (sides[1][i] - sides[0][i]) * 0.10).sum::<f64>();
    if middle.abs() > measured * 1.08 || sides.iter().any(|edges| edges.windows(2)
        .any(|w| !(measured * 0.43..=measured * 1.25).contains(&(w[1] - w[0])))) {
        return None;
    }
    Some((middle, measured))
}

fn finder_seed(image: MatrixImage<'_>, mut center: [f64; 2], pitch: f64, threshold: f64,
               dark_low: bool, deadline: f64) -> Option<(Map, Levels, f64)> {
    let initial = Levels { threshold, contrast: 0., dark_low };
    let (dy, sy) = trace(image, center, RAYS[4], pitch, initial)?;
    center[1] += dy;
    let (dx, sx) = trace(image, center, RAYS[0], pitch, initial)?;
    center[0] += dx;
    let (dy, sy) = trace(image, center, RAYS[4], sy, initial)?;
    center[1] += dy;
    let diagonal = (sx * sy).sqrt();
    let (_, d1) = trace(image, center, RAYS[2], diagonal, initial)?;
    let (_, d2) = trace(image, center, RAYS[6], diagonal, initial)?;
    // Ellipse metric q = a*x*x + 2*b*x*y + c*y*y. Radius-one
    // projections on the two diagonals recover the cross term.
    let (a, b, c) = (1. / (sx * sx), (1. / (d1 * d1) - 1. / (d2 * d2)) * 0.5, 1. / (sy * sy));
    let det = c - b * b / a;
    if det <= c * 0.35 { return None; }
    let diag_expected = a + c;
    if ((1. / (d1 * d1) + 1. / (d2 * d2)) / diag_expected - 1.).abs() > 0.30 { return None; }
    let yy = det.sqrt().recip();
    let mut map = Map::affine(center, [sx, 0.], [-b * yy / a, yy]);
    let mut levels = ring_levels(image, map)?;
    if levels.dark_low != dark_low { return None; }
    let mut error = 0.;
    for _ in 0..3 {
        (map, error) = refine_rings(image, map, levels, deadline)?;
        levels = ring_levels(image, map)?;
    }
    let limit = 0.060 + 0.65 / sx.min(sy).max(3.);
    (error < limit && ring_agreement(image, map, levels)).then_some((map, levels, error))
}

fn ring_levels(image: MatrixImage<'_>, map: Map) -> Option<Levels> {
    let (mut dark, mut light) = (0., 0.);
    for [dx, dy] in RAYS.into_iter().step_by(2) {
        for ring in 0..5 {
            let r = INNER + (0.5 + ring as f64) * BAND;
            let v = map.at(image, dx * r, dy * r)?;
            if ring % 2 == 0 { dark += v; } else { light += v; }
        }
    }
    dark /= 24.;
    light = (light + 8. * map.at(image, 0., 0.)?) / 24.;
    let diff = light - dark;
    (diff.abs() >= 14.).then_some(Levels { threshold: (dark + light) * 0.5,
                                          contrast: diff.abs(), dark_low: diff > 0. })
}

fn ring_agreement(image: MatrixImage<'_>, map: Map, levels: Levels) -> bool {
    let mut agreement = [0; 6];
    for [dx, dy] in RAYS {
        for (i, count) in agreement.iter_mut().enumerate() {
            let r = if i == 0 { INNER * 0.55 } else { INNER + (i as f64 - 0.5) * BAND };
            if map.at(image, dx * r, dy * r).is_some_and(|v| {
                let sign = if i % 2 == 1 { 1. } else { -1. };
                levels.signed(v) * sign > levels.contrast * 0.11
            }) { *count += 1; }
        }
    }
    agreement[0] >= 15 && agreement[1..].iter().all(|&n| n >= 13)
}

fn crossing(at: impl Fn(f64) -> Option<f64>, levels: Levels, outward_dark: bool,
            radius: f64, window: f64) -> Option<f64> {
    let mut t = radius - window;
    let (step, mut old) = (window / 3., at(t)?);
    let mut best: Option<f64> = None;
    for _ in 0..6 {
        let next = at(t + step)?;
        if levels.dark(next) == outward_dark && levels.dark(old) != outward_dark {
            let offset = t + step * (levels.threshold - old) / (next - old) - radius;
            if best.is_none_or(|p| offset.abs() < p.abs()) { best = Some(offset); }
        }
        t += step;
        old = next;
    }
    best
}

fn refine_rings(image: MatrixImage<'_>, map: Map, levels: Levels, deadline: f64) -> Option<(Map, f64)> {
    let mut equation = [[0.; 8]; 7];
    let mut available = [0; 5];
    let mut error = 0.;
    for [dx, dy] in RAYS {
        if perf_counter() >= deadline { return None; }
        for (ring, count) in available.iter_mut().enumerate() {
            let r = INNER + ring as f64 * BAND;
            let at = |t| map.at(image, dx * t, dy * t);
            let (Some(a), Some(b)) = (at(r - 0.42 * BAND), at(r + 0.42 * BAND)) else { continue; };
            let outward_dark = ring % 2 == 0;
            let spread = (a - b) * if levels.dark_low == outward_dark { 1. } else { -1. };
            if spread < levels.contrast * 0.18 { continue; }
            let local = Levels { threshold: (a + b) * 0.5, ..levels };
            let Some(offset) = crossing(at, local, outward_dark, r, 0.38) else { continue; };
            *count += 1;
            error += offset * offset;
            let row = [dx, dy, r * dx * dx, 2. * r * dx * dy, r * dy * dy, -r * r * dx, -r * r * dy];
            normal(&mut equation, row, offset, 1.);
        }
    }
    if available.iter().any(|&n| n < 11) { return None; }
    let [x, y, a, b, d, g, h] = solve(equation)?;
    if a.abs().max(b.abs()).max(d.abs()) > 0.28 || g.abs().max(h.abs()) > 0.035
        || x.abs().max(y.abs()) > 0.78 { return None; }
    let refined = map.compose(Map([1. + a, b, x, b, 1. + d, y, g, h, 1.]));
    Some((refined, (error / f64::from(available.into_iter().sum::<i32>())).sqrt()))
}

fn normal<const N: usize, const M: usize>(matrix: &mut [[f64; M]; N], row: [f64; N], v: f64, weight: f64) {
    for i in 0..N {
        let a = weight * row[i];
        for j in 0..N { matrix[i][j] += a * row[j]; }
        matrix[i][N] += a * v;
    }
}

fn solve<const N: usize, const M: usize>(mut matrix: [[f64; M]; N]) -> Option<[f64; N]> {
    for col in 0..N {
        let mut pivot = col;
        for i in col + 1..N {
            if matrix[i][col].abs() > matrix[pivot][col].abs() { pivot = i; }
        }
        matrix.swap(col, pivot);
        let divisor = matrix[col][col];
        if divisor.abs() < 1e-8 { return None; }
        for j in col..M { matrix[col][j] /= divisor; }
        for i in 0..N {
            if i == col { continue; }
            let scale = matrix[i][col];
            for j in col..M { matrix[i][j] -= scale * matrix[col][j]; }
        }
    }
    Some(matrix.map(|row| row[N]))
}

fn marks(map: Map, image: MatrixImage<'_>, levels: Levels) -> (f64, usize, usize) {
    let mut score = 0.;
    let mut good = [0; 2];
    let half = levels.contrast * 0.5;
    for (i, positions) in [&MARKS_DARK[..], &MARKS_LIGHT[..]].into_iter().enumerate() {
        for &(row, col) in positions {
            let [x, y] = cell(row, col);
            let value = map.at(image, x, y).map_or(-half, |v| {
                levels.signed(v) * if i == 0 { 1. } else { -1. }
            });
            score += (value / half).clamp(-1.1, 1.1);
            good[i] += usize::from(value > half * 0.14);
        }
    }
    (score / 18., good[0], good[1])
}

fn orient(image: MatrixImage<'_>, map: Map, levels: Levels, error: f64, deadline: f64) -> Option<Candidate> {
    let coarse = std::f64::consts::TAU / 180.;
    let mut ranked = [(f64::NEG_INFINITY, 0.); 5];
    for i in 0..180 {
        if i % 12 == 0 && perf_counter() >= deadline { return None; }
        let angle = i as f64 * coarse;
        let (score, dark, light) = marks(map.rotated(angle), image, levels);
        if dark < 7 || light < 4 { continue; }
        if let Some(index) = ranked.iter().position(|entry| score > entry.0) {
            let end = ranked.len() - 1;
            ranked.copy_within(index..end, index + 1);
            ranked[index] = (score, angle);
        }
    }
    let mut best: Option<Candidate> = None;
    for (mark_score, angle) in ranked {
        if mark_score < 0.30 || perf_counter() >= deadline { break; }
        let mut local = (mark_score, angle);
        for delta in [-0.75, -0.5, -0.25, 0.25, 0.5, 0.75] {
            let a = angle + delta * coarse;
            let (score, _, _) = marks(map.rotated(a), image, levels);
            if score > local.0 { local = (score, a); }
        }
        if let Some(candidate) = finish(image, map.rotated(local.1), levels, error, true, deadline) {
            if best.is_none_or(|old| candidate.fit_error < old.fit_error) { best = Some(candidate); }
        }
        // Excellent measured support does not benefit from refining the same
        // angle again at an adjacent quantization step.
        if best.is_some_and(|candidate| candidate.fit_error < 0.10) { break; }
    }
    best
}

#[derive(Clone, Copy)]
struct Lattice { refine: Map, residual: f64, count: usize }

/// Fit displacements from symmetric pairs of observed dark-module edges.
/// Bright cells or dark neighbors can be ambiguous and add no equation.
fn lattice(image: MatrixImage<'_>, map: Map, levels: Levels, deadline: f64) -> Option<Lattice> {
    const SCALE: f64 = 16.;
    let mut fit = [[0.; 9]; 8];
    let mut count = [0; 2];
    let mut quadrants = [0; 4];
    let (mut dark, mut light, mut residual) = (0, 0, 0.);
    for row in (1..ROWS).step_by(2) {
        if perf_counter() >= deadline { return None; }
        for col in (1 + (row / 2) % 2..COLUMNS - 1).step_by(2) {
            let [x, y] = cell(row, col);
            if x * x + y * y < 5.4 * 5.4 { continue; }
            let Some(c) = map.at(image, x, y) else { continue; };
            let s = levels.signed(c);
            if s < -levels.contrast * 0.14 { light += 1; }
            if s < levels.contrast * 0.12 { continue; }
            dark += 1;
            let (u, v) = (x / SCALE, y / SCALE);
            for (axis, [dx, dy]) in [[1., 0.], [0., 1.]].into_iter().enumerate() {
                let at = |t| map.at(image, x + dx * t, y + dy * t);
                let (Some(l), Some(r)) = (at(-0.70), at(0.70)) else { continue; };
                let dim = if levels.dark_low { l.min(r) } else { l.max(r) };
                if (if levels.dark_low { dim - c } else { c - dim }) < (levels.contrast * 0.32).max(11.) {
                    continue;
                }
                let local = Levels { threshold: (dim + c) * 0.5, ..levels };
                let (Some(l), Some(r)) = (crossing(|t| at(-t), local, false, 0.41, 0.26),
                                         crossing(at, local, false, 0.41, 0.26)) else { continue; };
                if (l + r).abs() > 0.38 { continue; }
                let displacement = (r - l) * 0.5;
                let observed = displacement / SCALE;
                let eq = if axis == 0 { [u, v, 1., 0., 0., 0., -u * u, -u * v] }
                         else { [0., 0., 0., u, v, 1., -u * v, -v * v] };
                normal(&mut fit, eq, observed, 1.);
                residual += displacement * displacement;
                count[axis] += 1;
                quadrants[usize::from(x > 0.) + 2 * usize::from(y > 0.)] += 1;
            }
        }
    }
    if dark < 24 || light < 24 || count.into_iter().min()? < 11
        || quadrants.into_iter().filter(|&n| n >= 4).count() < 3 { return None; }
    // A weak center observation and a small ridge stabilize the extrapolation
    // without replacing the data measured outside the ring.
    fit[2][2] += 4.;
    fit[5][5] += 4.;
    for (i, row) in fit.iter_mut().enumerate() { row[i] += 0.1; }
    let [a, b, x, c, d, y, g, h] = solve(fit)?;
    let refine = if a.abs().max(b.abs()).max(c.abs()).max(d.abs()) < 0.10
        && x.abs().max(y.abs()).max(g.abs()).max(h.abs()) < 0.11 {
        map.compose(Map([1. + a, b, x * SCALE, c, 1. + d, y * SCALE, g / SCALE, h / SCALE, 1.]))
    } else { map };
    let count = count.into_iter().sum::<usize>();
    Some(Lattice { refine, residual: (residual / count as f64).sqrt(), count })
}

// A bounded local phase search when extrapolated finder geometry gives loose
// grid support. A genuine dark hexagon has a darker center than its opposite
// inter-cell gaps; no actual bit values, parity or decoded prefix are expected.
fn phase_score(image: MatrixImage<'_>, map: Map, levels: Levels) -> f64 {
    let mut score = 0.;
    let unit = levels.contrast.recip();
    for row in (2..ROWS).step_by(3) {
        for column in (row % 4..COLUMNS - (row & 1)).step_by(3) {
            let [x, y] = cell(row, column);
            if x * x + y * y < 5.4 * 5.4 { continue; }
            let Some(v) = map.at(image, x, y) else { continue; };
            if !levels.dark(v) { continue; }
            for [dx, dy] in [[0.50, 0.], [0.25, ROW_STEP / 2.], [-0.25, ROW_STEP / 2.]] {
                if let (Some(a), Some(b)) = (map.at(image, x - dx, y - dy), map.at(image, x + dx, y + dy)) {
                    let sign = if levels.dark_low { 1. } else { -1. };
                    score += ((0.5 * (a + b) - v) * sign * unit).clamp(-0.5, 1.);
                }
            }
        }
    }
    score / 320. + 0.22 * marks(map, image, levels).0
}

fn polish_phase(image: MatrixImage<'_>, mut map: Map, levels: Levels, deadline: f64) -> Option<Map> {
    let mut best = phase_score(image, map, levels);
    // Parameters are expressed in lattice coordinates or inverse pitches.
    // Coarse and fine sweeps only; finder verification still applies afterwards.
    for scale in [1., 0.5] {
        for (index, step) in [(2, 0.24), (5, 0.24), (0, 0.025), (4, 0.025),
                              (1, 0.022), (3, 0.022), (6, 0.0019), (7, 0.0019)] {
            if perf_counter() >= deadline { return None; }
            let base = map;
            for direction in [-1., 1.] {
                let mut adjustment = [1., 0., 0., 0., 1., 0., 0., 0., 1.];
                adjustment[index] += direction * step * scale;
                let alternative = base.compose(Map(adjustment));
                let score = phase_score(image, alternative, levels);
                if score > best {
                    best = score;
                    map = alternative;
                }
            }
        }
    }
    Some(map)
}

fn finish(image: MatrixImage<'_>, mut map: Map, levels: Levels, error: f64, polish: bool,
          deadline: f64) -> Option<Candidate> {
    let initial = lattice(image, map, levels, deadline);
    let mut observation = if polish && initial.is_none_or(|v| v.residual > 0.075) {
        let better = polish_phase(image, map, levels, deadline)?;
        let measured = lattice(image, better, levels, deadline);
        match (initial, measured) {
            (old, Some(new)) if old.is_none_or(|o| new.count * 4 >= o.count * 3)
                && ring_agreement(image, better, levels) => {
                map = better;
                new
            }
            (Some(old), _) => old,
            _ => return None,
        }
    } else { initial? };
    let mut mark = marks(map, image, levels);
    for _ in 0..3 {
        let next = observation.refine;
        let next_mark = marks(next, image, levels);
        if next_mark.0 + 0.045 < mark.0 { break; }
        let Some(refined) = lattice(image, next, levels, deadline) else { break; };
        if refined.residual > observation.residual + 0.01 || refined.count * 4 < observation.count * 3 { break; }
        map = next;
        observation = refined;
        mark = next_mark;
    }
    if mark.1 < 9 || mark.2 < 5 || mark.0 < 0.48 || perf_counter() >= deadline { return None; }
    let corners = map.quad()?;
    let map = Map::from_quad(&corners, deadline)?;
    // Canonicalization/clipped bounds are the shared pipeline's responsibility.
    Some(Candidate { corners, fit_error: observation.residual + error + (1.1 - mark.0) * 0.16,
                     contrast: levels.contrast, map, levels })
}

pub(crate) struct Decoder {
    pub(crate) grid: GridDecoder,
    pub(crate) text: String,
    samples: [[u16; COLUMNS]; ROWS],
    cells: [[u8; COLUMNS]; ROWS],
}

impl Decoder {
    pub(crate) fn new() -> Self {
        Self { grid: GridDecoder::new(), text: String::with_capacity(2 * MAX_BYTES),
               samples: [[256; COLUMNS]; ROWS], cells: [[UNKNOWN; COLUMNS]; ROWS] }
    }

    /// Fit within the input body's context. Test all four cyclic orders; the
    /// public minimum-(y,x) corner is a geometry convention, not orientation.
    pub(crate) fn supplied(&mut self, image: MatrixImage<'_>, corners: &[f64; 8],
                           deadline: f64) -> Option<Candidate> {
        let mut best: Option<Candidate> = None;
        for order in 0..4 {
            if perf_counter() >= deadline { return None; }
            let reordered = std::array::from_fn(|i| corners[(i + 2 * order) % 8]);
            let Some(map) = Map::from_quad(&reordered, deadline) else { continue; };
            let mut best_local: Option<(Map, Levels, f64)> = None;
            for step in [1., 0.94, 1.06, 0.86, 1.14] {
                for [x, y] in [[0., 0.], [-0.7, 0.], [0.7, 0.], [0., 0.7], [0., -0.7]] {
                    if perf_counter() >= deadline { return None; }
                    let map = map.compose(Map::affine([x, y], [step, 0.], [0., step]));
                    let Some(levels) = ring_levels(image, map) else { continue; };
                    let Some((map, error)) = refine_rings(image, map, levels, deadline) else { continue; };
                    let Some(levels) = ring_levels(image, map) else { continue; };
                    if best_local.is_none_or(|(_, _, old)| error < old) { best_local = Some((map, levels, error)); }
                    if error < 0.07 { break; }
                }
                if best_local.is_some_and(|(_, _, error)| error < 0.07) { break; }
            }
            let Some((map, levels, error)) = best_local else { continue; };
            if marks(map, image, levels).1 < 7 { continue; }
            if let Some(candidate) = finish(image, map, levels, error, false, deadline) {
                if best.is_none_or(|old| candidate.fit_error < old.fit_error) { best = Some(candidate); }
                if candidate.fit_error < 0.13 { break; }
            }
        }
        best
    }

    pub(crate) fn decode(&mut self, image: MatrixImage<'_>, candidate: Candidate,
                         deadline: f64) -> Option<()> {
        self.grid.result.clear();
        self.text.clear();
        let Levels { threshold, contrast, dark_low } = candidate.levels;
        for row in 0..ROWS {
            if perf_counter() >= deadline { return None; }
            for col in 0..COLUMNS - (row & 1) {
                let [x, y] = cell(row, col);
                self.samples[row][col] = candidate.map.at(image, x, y).map_or(256, |v| v.round() as u16);
            }
        }
        // Brightness can vary across a parcel label. Derive thresholds from
        // local original-pixel cell centers without using any decoded values.
        for top in (0..ROWS).step_by(5) {
            if perf_counter() >= deadline { return None; }
            for left in (0..COLUMNS).step_by(5) {
                let mut low = [256; 3];
                let mut high = [0; 3];
                let mut visible = 0;
                for row in top.saturating_sub(1)..(top + 6).min(ROWS) {
                    for col in left.saturating_sub(1)..(left + 6).min(COLUMNS - (row & 1)) {
                        let v = self.samples[row][col];
                        if v == 256 { continue; }
                        visible += 1;
                        if let Some(i) = low.iter().position(|&p| v < p) {
                            low.copy_within(i..2, i + 1);
                            low[i] = v;
                        }
                        if let Some(i) = high.iter().position(|&p| v > p) {
                            high.copy_within(i..2, i + 1);
                            high[i] = v;
                        }
                    }
                }
                let local = if visible >= 8 && f64::from(high[2].saturating_sub(low[2])) > (contrast * 0.32).max(14.) {
                    0.5 * f64::from(high[2] + low[2])
                } else { threshold };
                for row in top..(top + 5).min(ROWS) {
                    for col in left..(left + 5).min(COLUMNS - (row & 1)) {
                        let v = self.samples[row][col];
                        self.cells[row][col] = if v == 256 { UNKNOWN }
                            else { u8::from((f64::from(v) < local) == dark_low) };
                    }
                }
            }
        }
        let cells = &self.cells;
        self.grid.decode(|row, col| cells[row][col], deadline)?;
        self.grid.result.has_text = self.grid.result.payload.write_text(&mut self.text, deadline)?;
        Some(())
    }
}
