// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Resumable grayscale run acquisition, observed finder fitting and body sampling.

use crate::binary_rs;
use crate::clock::perf_counter;
use crate::execution::MatrixImage;
use crate::projective::quad_homography;
use crate::qr::numerics::barry_core__qr_sample_point;

use super::{GridDecoder, Mode, ModeReader, MAX_SIDE, UNKNOWN};

const CAPACITY: usize = 128;
const ROW_QUANTUM: usize = 16_384;
const RING_TRANSITIONS: usize = 4;

#[derive(Clone, Copy, Debug)]
pub(crate) struct Candidate {
    pub(crate) corners: [f64; 8],
    pub(crate) mode: Mode,
    pub(crate) fit_error: f64,
    pub(crate) contrast: f64,
    map: Map,
    threshold: f64,
    dark_low: bool,
}

impl Candidate {
    fn same_center(self, point: [f64; 2], pitch: f64) -> bool {
        let center = self.map.point(0., 0.).unwrap();
        length([point[0] - center[0], point[1] - center[1]]) <= 2.3 * pitch
    }
}

#[derive(Clone, Copy, Debug)]
struct Map([f64; 9]);

impl Map {
    fn affine(center: [f64; 2], u: [f64; 2], v: [f64; 2]) -> Self {
        Self([u[0], v[0], center[0], u[1], v[1], center[1], 0., 0., 1.])
    }

    fn from_quad(corners: &[f64; 8], radius: f64, deadline: f64) -> Option<Self> {
        let mut matrix = [0.; 9];
        if !quad_homography(corners, 2. * radius, 2. * radius, &mut matrix, deadline) {
            return None;
        }
        for row in matrix.chunks_exact_mut(3) {
            row[2] += radius * (row[0] + row[1]);
        }
        Some(Self(matrix))
    }

    fn point(self, x: f64, y: f64) -> Option<[f64; 2]> {
        let [a, b, c, d, e, f, g, h, k] = self.0;
        let z = g * x + h * y + k;
        (z > 1e-9).then(|| [(a * x + b * y + c) / z, (d * x + e * y + f) / z])
    }

    fn quad(self, radius: f64) -> Option<[f64; 8]> {
        let [a, b] = self.point(-radius, -radius)?;
        let [c, d] = self.point(radius, -radius)?;
        let [e, f] = self.point(radius, radius)?;
        let [g, h] = self.point(-radius, radius)?;
        Some([a, b, c, d, e, f, g, h])
    }

    fn sample(self, image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
        let point = self.point(x, y)?;
        sample(image, point)
    }

    fn compose(self, local: Self) -> Self {
        Self(std::array::from_fn(|i| {
            let column = i % 3;
            let row = i - column;
            self.0[row] * local.0[column] + self.0[row + 1] * local.0[column + 3]
                + self.0[row + 2] * local.0[column + 6]
        }))
    }
}

fn sample(image: MatrixImage<'_>, [x, y]: [f64; 2]) -> Option<f64> {
    let (mut value, mut valid) = ([0.], [0]);
    barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
                                x, y, &mut value, &mut valid, 0);
    (valid[0] != 0).then_some(value[0])
}

fn length(v: [f64; 2]) -> f64 {
    v[0].hypot(v[1])
}

fn class(gray: f64, threshold: f64, dark_low: bool) -> u8 {
    u8::from((gray < threshold) == dark_low)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Progress {
    Pending,
    Done,
    Deadline,
    WorkLimit,
}

pub(crate) struct Frontend {
    mode: binary_rs::Scratch,
    candidates: Box<[Option<Candidate>]>,
    count: usize,
    pass: usize,
    y: usize,
    x: usize,
    previous: f64,
    edges: [f64; 8],
    edge_count: usize,
    thresholds: [f64; 3],
    ready: bool,
    status: Progress,
}

impl Frontend {
    pub(crate) fn new() -> Self {
        Self { mode: binary_rs::Scratch::new(10), candidates: vec![None; CAPACITY].into_boxed_slice(),
               count: 0, pass: 0, y: 0, x: 0, previous: 0., edges: [0.; 8], edge_count: 0,
               thresholds: [0.; 3], ready: false, status: Progress::Pending }
    }

    pub(crate) fn reset(&mut self) {
        self.count = 0;
        self.pass = 0;
        self.y = 0;
        self.x = 0;
        self.edge_count = 0;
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
        if perf_counter() >= deadline {
            self.status = Progress::Deadline;
            return self.status;
        }
        if perf_counter() >= admit_until { return Progress::Pending; }
        if !self.ready {
            let Some(thresholds) = thresholds(image, deadline) else {
                self.status = Progress::Deadline;
                return self.status;
            };
            self.thresholds = thresholds;
            self.ready = true;
        }
        let (width, height, stride) = (image.width as usize, image.height as usize, image.stride as usize);
        let bytes = image.pixels.as_slice();
        let step = (height.min(width) / 320).clamp(1, 5);
        let mut remaining = ROW_QUANTUM;
        while remaining != 0 {
            let now = perf_counter();
            if now >= deadline {
                self.status = Progress::Deadline;
                break;
            }
            if now >= admit_until { break; }
            if self.y >= height {
                self.pass += 1;
                if self.pass == 3 {
                    self.status = Progress::Done;
                    break;
                }
                self.y = self.pass % (step + 1);
                continue;
            }
            let scanline = &bytes[self.y * stride..self.y * stride + width];
            let threshold = self.thresholds[self.pass];
            if self.x == 0 {
                self.previous = f64::from(scanline[0]);
                self.x = 1;
            }
            let end = (self.x + remaining.min(256)).min(width);
            remaining -= end - self.x;
            while self.x < end {
                let x = self.x;
                let value = f64::from(scanline[x]);
                let old = self.previous;
                self.previous = value;
                self.x += 1;
                if (old < threshold) == (value < threshold) { continue; }
                self.edges.rotate_left(1);
                self.edges[7] = x as f64 - 0.5 + (threshold - old) / (value - old);
                self.edge_count = (self.edge_count + 1).min(8);
                if self.edge_count < 8 { continue; }
                let pitch = (self.edges[7] - self.edges[0]) / 7.;
                if pitch < 1.25 || self.edges.windows(2).any(|run| {
                    let length = run[1] - run[0];
                    length < 0.53 * pitch || length > 1.55 * pitch
                }) { continue; }
                let center = [(self.edges[3] + self.edges[4]) * 0.5, self.y as f64 + 0.5];
                if self.candidates[..self.count].iter().flatten().any(|c| c.same_center(center, pitch)) {
                    continue;
                }
                let now = perf_counter();
                if now >= deadline {
                    self.status = Progress::Deadline;
                    return self.status;
                }
                let Some(candidate) = fit_seed(&mut self.mode, image, center, pitch, threshold,
                                              value < threshold, deadline) else { continue; };
                if self.count == CAPACITY {
                    self.status = Progress::WorkLimit;
                    return self.status;
                }
                self.candidates[self.count] = Some(candidate);
                self.count += 1;
            }
            if self.x == width {
                self.y += if self.pass == 0 { step } else { step + 1 };
                self.x = 0;
                self.edge_count = 0;
                remaining = remaining.saturating_sub(1);
            }
        }
        self.status
    }
}

fn thresholds(image: MatrixImage<'_>, deadline: f64) -> Option<[f64; 3]> {
    let mut histogram = [0u32; 256];
    let (width, height) = (image.width as usize, image.height as usize);
    let (dx, dy) = ((width / 96).max(1), (height / 96).max(1));
    let bytes = image.pixels.as_slice();
    for y in (0..height).step_by(dy) {
        if perf_counter() >= deadline { return None; }
        let row = &bytes[y * image.stride as usize..y * image.stride as usize + width];
        for &v in row.iter().step_by(dx) { histogram[v as usize] += 1; }
    }
    let total = histogram.iter().sum::<u32>() as f64;
    let sum = histogram.iter().enumerate().map(|(i, &n)| (i as f64) * f64::from(n)).sum::<f64>();
    let (mut left_sum, mut left_n) = (0., 0.);
    let mut best = (0., (0., 255.));
    for (i, &n) in histogram.iter().enumerate() {
        left_n += f64::from(n);
        left_sum += i as f64 * f64::from(n);
        if left_n == 0. || left_n == total { continue; }
        let low = left_sum / left_n;
        let high = (sum - left_sum) / (total - left_n);
        let score = left_n * (total - left_n) * (high - low).powi(2);
        if score > best.0 { best = (score, (low, high)); }
    }
    let (low, high) = best.1;
    Some([0.50, 0.25, 0.75].map(|fraction| low + (high - low) * fraction))
}

#[derive(Clone, Copy)]
struct Trace {
    center: f64,
    pitch: f64,
}

/// Measure a central run and three neighbors per facing, rejecting off-frame instead of closing it white.
fn trace(image: MatrixImage<'_>, base: [f64; 2], dir: [f64; 2], pitch: f64,
         threshold: f64, dark_low: bool) -> Option<Trace> {
    let at = |t| sample(image, [base[0] + dir[0] * t, base[1] + dir[1] * t]);
    let initial = at(0.)?;
    if class(initial, threshold, dark_low) != 1 { return None; }
    let step = (pitch * 0.17).clamp(0.30, 2.0);
    let mut peaks = [[0.; RING_TRANSITIONS]; 2];
    for (i, facing) in [-1., 1.].into_iter().enumerate() {
        let mut count = 0;
        let mut previous = initial;
        let mut d = step;
        while d <= 6.4 * pitch && count < RING_TRANSITIONS {
            let value = at(d * facing)?;
            if (value < threshold) != (previous < threshold) {
                peaks[i][count] = d - step + step * (threshold - previous) / (value - previous);
                count += 1;
                if count == 1 && peaks[i][0] > 1.3 * pitch { return None; }
            }
            previous = value;
            d += step;
        }
        if count != RING_TRANSITIONS { return None; }
    }
    let [near, far] = peaks;
    let measured = (near[3] + far[3]) / 7.;
    if !(pitch * 0.55..=pitch * 1.65).contains(&measured)
        || !(measured * 0.5..=measured * 1.55).contains(&(near[0] + far[0]))
        || peaks.iter().any(|side| side.windows(2).any(|p| {
            !(measured * 0.45..=measured * 1.7).contains(&(p[1] - p[0]))
        }))
    { return None; }
    Some(Trace { center: (far[0] - near[0]) * 0.5, pitch: measured })
}

fn fit_seed(decoder: &mut binary_rs::Scratch, image: MatrixImage<'_>, mut center: [f64; 2], pitch: f64,
            threshold: f64, dark_low: bool, deadline: f64) -> Option<Candidate> {
    let vertical = trace(image, center, [0., 1.], pitch, threshold, dark_low)?;
    center[1] += vertical.center;
    let horizontal = trace(image, center, [1., 0.], pitch, threshold, dark_low)?;
    center[0] += horizontal.center;
    let vertical = trace(image, center, [0., 1.], vertical.pitch, threshold, dark_low)?;
    center[1] += vertical.center;
    let diagonal_pitch = (horizontal.pitch * vertical.pitch).sqrt() * 0.92;
    let diagonal1 = trace(image, center, [0.7071067811865476, 0.7071067811865476],
                          diagonal_pitch, threshold, dark_low);
    let diagonal2 = trace(image, center, [0.7071067811865476, -0.7071067811865476],
                          diagonal_pitch, threshold, dark_low);
    if diagonal1.is_none() || diagonal2.is_none() { return None; }
    let mut best = [(f64::NEG_INFINITY, Map([0.; 9])); 3];
    // One quadrant covers all physical square axes; orientation marks and the
    // corrected mode, not the fit angle, establish sampling handedness.
    for turn in 0..18 {
        let (sin, cos) = (f64::from(turn) * std::f64::consts::PI / 36.).sin_cos();
        let factor = sin.max(cos);
        let px = horizontal.pitch * factor;
        let py = vertical.pitch * factor;
        let map = Map::affine(center, [px * cos, py * sin], [-px * sin, py * cos]);
        let score = ring_score(map, image, threshold, dark_low);
        for slot in 0..best.len() {
            if score > best[slot].0 {
                best[slot..].rotate_right(1);
                best[slot] = (score, map);
                break;
            }
        }
    }
    for (score, map) in best {
        if score < 7. || perf_counter() >= deadline { break; }
        if let Some(candidate) = fit_map(decoder, image, map, threshold, dark_low, deadline) {
            return Some(candidate);
        }
    }
    None
}

fn ring_score(map: Map, image: MatrixImage<'_>, threshold: f64, dark_low: bool) -> f64 {
    let mut score = 0.;
    for r in 2..=4 {
        let d = f64::from(r);
        let expected_low = (r % 2 == 0) == dark_low;
        for offset in [-0.82 * d, 0., 0.82 * d] {
            for (x, y) in [(offset, -d), (d, offset), (-offset, d), (-d, -offset)] {
                let Some(value) = map.sample(image, x, y) else { return f64::NEG_INFINITY; };
                score += (if expected_low { threshold - value } else { value - threshold }).clamp(-72., 48.);
            }
        }
    }
    score / 36.
}

/// Fit the four actual threshold crossings from a light ring into a dark ring.
fn fit_ring(image: MatrixImage<'_>, map: Map, radius: f64, threshold: f64,
            dark_low: bool, deadline: f64) -> Option<(Map, f64)> {
    let mut lines = [(0., 0.); 4];
    let mut error = 0.;
    let n_visible = if radius > 5. { 10 } else { 6 };
    for (side, line) in lines.iter_mut().enumerate() {
        let (mut count, mut st, mut stt, mut sd, mut std, mut sdd) = (0., 0., 0., 0., 0., 0.);
        for i in -n_visible..=n_visible {
            let tangent = f64::from(i) * 0.45;
            let at = |offset: f64| {
                let z = radius + offset;
                match side {
                    0 => map.sample(image, tangent, -z),
                    1 => map.sample(image, z, tangent),
                    2 => map.sample(image, tangent, z),
                    _ => map.sample(image, -z, tangent),
                }
            };
            let Some(offset) = crossing(at, threshold, dark_low, 0.78) else { continue; };
            count += 1.;
            st += tangent;
            stt += tangent * tangent;
            sd += offset;
            sdd += offset * offset;
            std += tangent * offset;
        }
        let determinant = count * stt - st * st;
        if count < 5. || determinant < 10. { return None; }
        let a = (count * std - st * sd) / determinant;
        let b = (sd - a * st) / count;
        let sign = if side == 0 || side == 3 { -1. } else { 1. };
        *line = (sign * a, sign * (radius + b));
        error += ((sdd - a * std - b * sd) / count).max(0.);
    }
    let mut corners = [0.; 8];
    for (i, (horizontal, vertical)) in [(0, 3), (0, 1), (2, 1), (2, 3)].into_iter().enumerate() {
        let (a, b) = lines[horizontal];
        let (c, d) = lines[vertical];
        if (1. - a * c).abs() < 0.5 { return None; }
        let y = (a * d + b) / (1. - a * c);
        let x = c * y + d;
        corners[2 * i..2 * i + 2].copy_from_slice(&map.point(x, y)?);
    }
    Some((Map::from_quad(&corners, radius, deadline)?, (error * 0.25).sqrt()))
}

fn crossing(at: impl Fn(f64) -> Option<f64>, threshold: f64, dark_low: bool, width: f64) -> Option<f64> {
    let mut left = -width;
    let mut old = at(left)?;
    let mut best = None;
    for i in 1..=6 {
        let right = -width + (2. * width / 6.) * f64::from(i);
        let next = at(right)?;
        if class(old, threshold, dark_low) == 0 && class(next, threshold, dark_low) == 1 {
            let cross = left + (right - left) * (threshold - old) / (next - old);
            if best.is_none_or(|b: f64| cross.abs() < b.abs()) { best = Some(cross); }
        }
        old = next;
        left = right;
    }
    best
}

fn fit_map(decoder: &mut binary_rs::Scratch, image: MatrixImage<'_>, initial: Map, threshold: f64,
           dark_low: bool, deadline: f64) -> Option<Candidate> {
    let (map, error) = fit_ring(image, initial, 3.5, threshold, dark_low, deadline)?;
    if error > 0.32 { return None; }
    let (threshold, contrast) = local_levels(map, image, dark_low)?;
    let observe = |map: Map, decoder: &mut binary_rs::Scratch| ModeReader(decoder).identify(
        |x, y| map.sample(image, f64::from(x), f64::from(y))
            .map_or(UNKNOWN, |v| class(v, threshold, dark_low)), None, deadline);
    let (mut map, mut fit_error) = fit_ring(image, map, 3.5, threshold, dark_low, deadline).unwrap_or((map, error));
    let (mut mode, mut full_refined) = (observe(map, decoder), false);
    if mode.is_none_or(|m| !m.compact) {
        if let Some((full, error)) = fit_ring(image, map, 5.5, threshold, dark_low, deadline) {
            if let Some(found) = observe(full, decoder).filter(|m| !m.compact) {
                mode = Some(found);
                map = full;
                fit_error = error;
                full_refined = true;
            }
        }
    }
    let mode = mode?;
    if !mode.compact {
        if !full_refined { return None; }
        if let Some(refined) = refine_reference(image, map, mode.side(), dark_low, contrast, deadline) {
            if observe(refined, decoder).is_some_and(|candidate| candidate == mode) {
                map = refined;
            }
        }
    }
    let body = map.quad(mode.side() as f64 * 0.5)?;
    let corners = crate::canonical_corners(&body).ok()?;
    if perf_counter() >= deadline { return None; }
    Some(Candidate { corners, mode, fit_error, contrast, map, threshold, dark_low })
}

fn local_levels(map: Map, image: MatrixImage<'_>, dark_low: bool) -> Option<(f64, f64)> {
    let (mut dark, mut light) = (0., 0.);
    for (x, y) in [(1_i32, 0_i32), (0, 1), (-1, 0), (0, -1), (3, 0), (0, 3), (-3, 0), (0, -3)] {
        dark += map.sample(image, f64::from(x + x.signum()), f64::from(y + y.signum()))?;
        light += map.sample(image, f64::from(x), f64::from(y))?;
    }
    dark *= 0.125;
    light *= 0.125;
    let contrast = if dark_low { light - dark } else { dark - light };
    (contrast >= 18.).then_some(((dark + light) * 0.5, contrast))
}

// Full symbols carry observed alignment stripes through the finder axes. Fit
// an independent 1D projectivity on each axis; accepted observations lock to
// alternating transitions, not unknown payload bits or a generated pattern.
fn refine_reference(image: MatrixImage<'_>, map: Map, side: usize, dark_low: bool,
                    contrast: f64, deadline: f64) -> Option<Map> {
    if side <= 27 { return None; }
    let half = side as i32 / 2;
    let range = f64::from(half);
    let mut coefficients = [[0.; 3]; 2];
    for (axis, result) in coefficients.iter_mut().enumerate() {
        let mut normal = [[0.; 4]; 3];
        let mut support = 0;
        for facing in [-1., 1.] {
            let mut shift = 0.;
            let mut missing = 0;
            for i in 8..half {
                if perf_counter() >= deadline { return None; }
                let t = (f64::from(i) + 0.5) * facing;
                let at = |d| if axis == 0 { map.sample(image, t + d, 0.) } else { map.sample(image, 0., t + d) };
                let a = at(shift - 0.40 * facing)?;
                let b = at(shift + 0.40 * facing)?;
                if (a < b) != ((i % 2 == 0) == dark_low) || (b - a).abs() < (contrast * 0.2).max(10.) {
                    missing += 1;
                    if missing > 4 { break; }
                    continue;
                }
                missing = 0;
                let local = (a + b) * 0.5;
                let Some(d) = crossing(|d| at(shift + facing * d), local, (i % 2 != 0) == dark_low, 0.49) else { continue; };
                shift += facing * d;
                if shift.abs() > 3. { break; }
                let x = t / range;
                let y = (t + shift) / range;
                add_normal(&mut normal, [1., x, -x * y], y, 1.);
                support += 1;
            }
        }
        if support < ((half - 8) / 2).max(6) { return None; }
        add_normal(&mut normal, [1., 0., 0.], 0., 9.);
        for x in [-5. / range, 5. / range] {
            add_normal(&mut normal, [1., x, -x * x], x, 4.);
        }
        let [d, s, g] = solve(normal)?;
        if (s - 1.).abs() > 0.12 || g.abs() > 0.1 || (d * range).abs() > 0.26 { return None; }
        *result = [d * range, s, g / range];
    }
    let [[x, sx, gx], [y, sy, gy]] = coefficients;
    Some(map.compose(Map([sx, 0., x, 0., sy, y, gx, gy, 1.])))
}

fn add_normal(normal: &mut [[f64; 4]; 3], a: [f64; 3], b: f64, weight: f64) {
    for i in 0..3 {
        for j in 0..3 { normal[i][j] += weight * a[i] * a[j]; }
        normal[i][3] += weight * a[i] * b;
    }
}

fn solve(mut matrix: [[f64; 4]; 3]) -> Option<[f64; 3]> {
    for i in 0..3 {
        let mut pivot = i;
        for j in i + 1..3 {
            if matrix[j][i].abs() > matrix[pivot][i].abs() { pivot = j; }
        }
        matrix.swap(pivot, i);
        let divisor = matrix[i][i];
        if divisor.abs() < 1e-9 { return None; }
        for v in &mut matrix[i][i..] { *v /= divisor; }
        for row in 0..3 {
            if row == i { continue; }
            let scale = matrix[row][i];
            for col in i..4 { matrix[row][col] -= scale * matrix[i][col]; }
        }
    }
    Some(matrix.map(|row| row[3]))
}

pub(crate) struct Decoder {
    pub(crate) grid: GridDecoder,
    samples: Box<[u16]>,
    cells: Box<[u8]>,
}

impl Decoder {
    pub(crate) fn new() -> Self {
        Self { grid: GridDecoder::new(), samples: vec![0; MAX_SIDE * MAX_SIDE].into_boxed_slice(),
               cells: vec![0; MAX_SIDE * MAX_SIDE].into_boxed_slice() }
    }

    /// Try layout scales through the supplied center only. No image row search or CNN.
    pub(crate) fn supplied(&mut self, image: MatrixImage<'_>, corners: &[f64; 8],
                           deadline: f64) -> Option<Candidate> {
        for compact in [true, false] {
            for layers in 1..=if compact { 4 } else { 32 } {
                if perf_counter() >= deadline { return None; }
                let base = 4 * layers + if compact { 11 } else { 14 };
                let side = if compact { base } else { base + 1 + 2 * ((base / 2 - 1) / 15) };
                let initial = Map::from_quad(corners, f64::from(side) * 0.5, deadline)?;
                for dark_low in [true, false] {
                    let Some((threshold, _)) = local_levels(initial, image, dark_low) else { continue; };
                    if ring_score(initial, image, threshold, dark_low) < 7. { continue; }
                    let Some(candidate) = fit_map(&mut self.grid.rs, image, initial, threshold, dark_low, deadline) else { continue; };
                    if (candidate.mode.side() as i32 - side).abs() <= 4 { return Some(candidate); }
                }
            }
        }
        None
    }

    pub(crate) fn decode(&mut self, image: MatrixImage<'_>, candidate: Candidate, deadline: f64) -> Option<usize> {
        let n = candidate.mode.side();
        let half = n as i32 / 2;
        for y in 0..n {
            if perf_counter() >= deadline { return None; }
            for x in 0..n {
                let gray = candidate.map.sample(image, (x as i32 - half) as f64, (y as i32 - half) as f64);
                self.samples[y * n + x] = gray.map_or(256, |v| v.round() as u16);
            }
        }
        // Keep local black/white observations in overlapping module tiles,
        // independent of any decoded values and without allocating source-sized data.
        for top in (0..n).step_by(8) {
            if perf_counter() >= deadline { return None; }
            let bottom = (top + 8).min(n);
            for left in (0..n).step_by(8) {
                let right = (left + 8).min(n);
                let (mut lows, mut highs) = ([255u16; 4], [0u16; 4]);
                for y in top.saturating_sub(2)..(bottom + 2).min(n) {
                    for &v in &self.samples[y * n + left.saturating_sub(2)..y * n + (right + 2).min(n)] {
                        if v == 256 { continue; }
                        if v < lows[3] {
                            let i = lows.partition_point(|&old| old < v);
                            lows[i..].rotate_right(1);
                            lows[i] = v;
                        }
                        if v > highs[3] {
                            let i = highs.partition_point(|&old| old > v);
                            highs[i..].rotate_right(1);
                            highs[i] = v;
                        }
                    }
                }
                let low = f64::from(lows.iter().sum::<u16>()) * 0.25;
                let high = f64::from(highs.iter().sum::<u16>()) * 0.25;
                let threshold = if high - low > (candidate.contrast * 0.24).max(14.) {
                    (low + high) * 0.5
                } else { candidate.threshold };
                for y in top..bottom {
                    for x in left..right {
                        let i = y * n + x;
                        let v = self.samples[i];
                        self.cells[i] = if v == 256 { UNKNOWN } else {
                            class(f64::from(v), threshold, candidate.dark_low)
                        };
                    }
                }
            }
        }
        let cells = &self.cells;
        self.grid.decode(candidate.mode, |x, y| cells[(y + half) as usize * n + (x + half) as usize], deadline)
    }
}
