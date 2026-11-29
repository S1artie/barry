// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Bounded original-pixel Han Xin geometry, independent of payload correction.

use crate::clock::perf_counter;
use crate::execution::MatrixImage;
use crate::projective::quad_homography;

use super::{Symbol, UNKNOWN, grid::GridDecoder};

mod finder;
use finder::{Finder, Seed, appearance, corner_point, fit_seed};

#[cfg(test)]
mod tests;

// Side = 2 * version + 21, as in pinned Zint:
// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1624
const MIN_SIDE: usize = 23;
const MAX_SIDE: usize = 189;
// hx_setup_grid puts a 7-module finder at each body corner:
// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L968-L977
const FINDER_CENTER: f64 = 3.5;
const MAX_CANDIDATES: usize = 128;
const MAX_FINDERS: usize = 384;
const PIXEL_QUANTUM: usize = 32_768;
const MAX_PIXELS: usize = 64_000_000;
const MAX_SEEDS: usize = 48_000;
const MAX_POSES: usize = 2_048;

pub(super) type Point = [f64; 2];

#[inline]
fn add(a: Point, b: Point) -> Point { [a[0] + b[0], a[1] + b[1]] }
#[inline]
fn sub(a: Point, b: Point) -> Point { [a[0] - b[0], a[1] - b[1]] }
#[inline]
fn mul(a: Point, k: f64) -> Point { [a[0] * k, a[1] * k] }
#[inline]
fn dot(a: Point, b: Point) -> f64 { a[0] * b[0] + a[1] * b[1] }
#[inline]
fn cross(a: Point, b: Point) -> f64 { a[0] * b[1] - a[1] * b[0] }
#[inline]
fn norm2(a: Point) -> f64 { dot(a, a) }
fn length(a: Point) -> f64 { norm2(a).sqrt() }
fn side(symbol: Symbol) -> usize { 21 + 2 * usize::from(symbol.version) }

#[derive(Clone, Copy, Debug)]
struct Map([f64; 9]);

impl Map {
    fn new(points: [Point; 4], deadline: f64) -> Option<Self> {
        let mut matrix = [0.; 9];
        quad_homography(points.as_flattened(), 1., 1., &mut matrix, deadline).then_some(Self(matrix))
    }

    #[inline]
    fn point(self, x: f64, y: f64) -> Option<Point> {
        let [a, b, c, d, e, f, g, h, k] = self.0;
        let z = g * x + h * y + k;
        if z <= 1e-8 { return None; }
        Some([(a * x + b * y + c) / z, (d * x + e * y + f) / z])
    }

    /// The fitted unit-square anchors are observed finder centers, not body corners.
    fn body(self, n: usize) -> Self {
        let mut matrix = self.0;
        let factor = 1. / (n as f64 - 2. * FINDER_CENTER);
        for row in matrix.chunks_exact_mut(3) {
            row[0] *= factor;
            row[1] *= factor;
            row[2] -= FINDER_CENTER * (row[0] + row[1]);
        }
        Self(matrix)
    }
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct Candidate {
    pub(crate) corners: [f64; 8],
    pub(crate) symbol: Symbol,
    pub(crate) contrast: f64,
    pub(crate) fit_error: f64,
    map: Map,
    midpoint: [f64; 4],
    dark_low: bool,
    halo: Option<Halo>,
}

impl Candidate {
    pub(crate) fn inverted(&self) -> bool { !self.dark_low }
    pub(crate) fn size(&self) -> usize { side(self.symbol) }

    fn threshold(&self, n: usize, row: usize, col: usize) -> f64 {
        threshold(self.midpoint, n, row, col)
    }
}

fn threshold([tl, tr, br, bl]: [f64; 4], n: usize, row: usize, col: usize) -> f64 {
    let x = col as f64 / (n - 1) as f64;
    let y = row as f64 / (n - 1) as f64;
    (tl + (tr - tl) * x) * (1. - y) + (bl + (br - bl) * x) * y
}

#[inline]
fn classify(value: f64, midpoint: f64, dark_low: bool) -> u8 {
    u8::from((value < midpoint) == dark_low)
}

/// Shared original-pixel measurement for structural information and the data grid.
#[inline]
fn module_gray(view: View<'_>, map: Map, row: usize, col: usize) -> Option<f64> {
    view.sample(map.point(col as f64 + 0.5, row as f64 + 0.5)?)
}

/// Reuses a module-sized bank. The source image and its halo are never copied.
pub(crate) struct Sampler {
    gray: Box<[u16]>,
    cells: Box<[u8]>,
}

impl Sampler {
    pub(crate) fn new() -> Self {
        Self { gray: vec![0; MAX_SIDE * MAX_SIDE].into_boxed_slice(),
               cells: vec![UNKNOWN; MAX_SIDE * MAX_SIDE].into_boxed_slice() }
    }

    pub(crate) fn prepare(&mut self, image: MatrixImage<'_>, candidate: Candidate,
                          deadline: f64) -> Option<&[u8]> {
        const MISSING: u16 = u16::MAX;
        let n = candidate.size();
        let view = View::new(image, candidate.halo.as_ref());
        for row in 0..n {
            if perf_counter() >= deadline { return None; }
            for col in 0..n {
                self.gray[row * n + col] = module_gray(view, candidate.map, row, col)
                    .map_or(MISSING, |v| (v * 256.).round() as u16);
            }
        }
        // Both light and dark must be present in a tile before it can override
        // the interpolated finder levels. Overlap reduces dependence on local data.
        for top in (0..n).step_by(8) {
            if perf_counter() >= deadline { return None; }
            let bottom = (top + 8).min(n);
            for left in (0..n).step_by(8) {
                let right = (left + 8).min(n);
                let (mut low, mut high) = ([u16::MAX; 4], [0; 4]);
                for row in top.saturating_sub(2)..(bottom + 2).min(n) {
                    for &value in &self.gray[row * n + left.saturating_sub(2)..row * n + (right + 2).min(n)] {
                        if value == MISSING { continue; }
                        if value < low[3] {
                            let i = low.partition_point(|&old| old < value);
                            low[i..].rotate_right(1);
                            low[i] = value;
                        }
                        if value > high[3] {
                            let i = high.partition_point(|&old| old > value);
                            high[i..].rotate_right(1);
                            high[i] = value;
                        }
                    }
                }
                let lo = low.iter().copied().map(f64::from).sum::<f64>() / 1024.;
                let hi = high.iter().copied().map(f64::from).sum::<f64>() / 1024.;
                let mid = (lo + hi) * 0.5;
                let local = hi - lo > (candidate.contrast * 0.28).max(15.);
                // Keep the finder-level decision for the function-information
                // footprint at offset 8 from each corner (Zint hx_set_function_info):
                // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L1200-L1217
                for row in top..bottom {
                    for col in left..right {
                        let i = row * n + col;
                        let value = self.gray[i];
                        let corner = (row < 9 || row + 9 >= n) && (col < 9 || col + 9 >= n);
                        let decision = if local && !corner { mid } else { candidate.threshold(n, row, col) };
                        self.cells[i] = if value == MISSING { UNKNOWN } else {
                            classify(f64::from(value) / 256., decision, candidate.dark_low)
                        };
                    }
                }
            }
        }
        (perf_counter() < deadline).then_some(&self.cells[..n * n])
    }
}

#[derive(Clone, Copy, Debug)]
struct Halo {
    border: [Point; 4],
    normal: [Point; 4],
    minimum: [f64; 4],
}

impl Halo {
    fn new(quad: [Point; 4]) -> Option<Self> {
        let edges: [Point; 4] = std::array::from_fn(|i| sub(quad[(i + 1) % 4], quad[i]));
        let margin = (edges.iter().copied().map(length).sum::<f64>() * 0.035).clamp(4., 96.);
        let normal = edges.map(|edge| mul([-edge[1], edge[0]], 1. / length(edge)));
        let minimum = std::array::from_fn(|i| dot(normal[i], quad[i]) - margin);
        let border: [Point; 4] = std::array::from_fn(|i| {
            let j = (i + 3) % 4;
            let a = normal[j];
            let b = normal[i];
            let d = cross(a, b);
            [(minimum[j] * b[1] - minimum[i] * a[1]) / d,
             (minimum[i] * a[0] - minimum[j] * b[0]) / d]
        });
        border.as_flattened().iter().all(|v| v.is_finite()).then_some(Self { border, normal, minimum })
    }

    #[inline]
    fn contains(&self, p: Point) -> bool {
        (0..4).all(|i| dot(self.normal[i], p) >= self.minimum[i])
    }

    fn clip_line(&self, p: Point, d: Point, n: usize) -> Option<(usize, usize)> {
        let mut start = 0.0_f64;
        let mut end = (n - 1) as f64;
        for i in 0..4 {
            let dist = self.minimum[i] + 1e-8 - dot(self.normal[i], p);
            let gradient = dot(self.normal[i], d);
            if gradient > 1e-10 { start = start.max(dist / gradient); }
            else if gradient < -1e-10 { end = end.min(dist / gradient); }
            else if dist > 0. { return None; }
        }
        let start = start.ceil();
        let end = end.floor();
        (end >= start).then(|| (start as usize, end as usize + 1))
    }
}

#[derive(Clone, Copy)]
struct View<'a> {
    bytes: &'a [u8],
    w: usize,
    h: usize,
    stride: usize,
    halo: Option<&'a Halo>,
}

impl<'a> View<'a> {
    fn new(image: MatrixImage<'a>, halo: Option<&'a Halo>) -> Self {
        Self { bytes: image.pixels.as_slice(), w: image.width as usize, h: image.height as usize,
               stride: image.stride as usize, halo }
    }

    #[inline]
    fn sample(&self, [x, y]: Point) -> Option<f64> {
        // Most finder probes are wholly inside an unrestricted image.
        // Keep the four original pixels and interpolation order, without
        // clamping or admitting pixels outside a supplied halo.
        let (sx, sy) = (x - 0.5, y - 0.5);
        if self.halo.is_none() && sx >= 0. && sy >= 0.
            && sx < (self.w - 1) as f64 && sy < (self.h - 1) as f64 {
            let (ix, iy) = (sx as usize, sy as usize);
            let offset = iy * self.stride + ix;
            let top = &self.bytes[offset..offset + 2];
            let bottom = offset + self.stride;
            let bottom = &self.bytes[bottom..bottom + 2];
            return Some(bilinear([top[0], top[1], bottom[0], bottom[1]],
                                 sx - ix as f64, sy - iy as f64));
        }
        self.sample_boundary([x, y], [sx, sy])
    }

    #[inline(never)]
    fn sample_boundary(&self, [x, y]: Point, [sx, sy]: Point) -> Option<f64> {
        if !(x >= 0. && y >= 0. && x < self.w as f64 && y < self.h as f64) { return None; }
        let x = sx.clamp(0., (self.w - 1) as f64);
        let y = sy.clamp(0., (self.h - 1) as f64);
        let (ix, iy) = (x as usize, y as usize);
        let (jx, jy) = ((ix + 1).min(self.w - 1), (iy + 1).min(self.h - 1));
        if let Some(halo) = &self.halo {
            // Every pixel contributing to the bilinear footprint must also be in the halo.
            for xx in [ix, jx] {
                for yy in [iy, jy] {
                    if !halo.contains([xx as f64 + 0.5, yy as f64 + 0.5]) { return None; }
                }
            }
        }
        let top = iy * self.stride;
        let bottom = jy * self.stride;
        Some(bilinear([self.bytes[top + ix], self.bytes[top + jx],
                       self.bytes[bottom + ix], self.bytes[bottom + jx]],
                      x - ix as f64, y - iy as f64))
    }

    fn bounds(&self) -> Bounds {
        if let Some(halo) = &self.halo {
            let [w, h] = [self.w as f64, self.h as f64];
            let clamp = |p: Point| [p[0].clamp(0., w), p[1].clamp(0., h)];
            let min = clamp(halo.border.iter().copied().fold([w, h], |a, b| [a[0].min(b[0]), a[1].min(b[1])]));
            let max = clamp(halo.border.iter().copied().fold([0., 0.], |a, b| [a[0].max(b[0]), a[1].max(b[1])]));
            Bounds { x: min[0].floor() as usize, y: min[1].floor() as usize,
                     w: max[0].ceil() as usize - min[0].floor() as usize,
                     h: max[1].ceil() as usize - min[1].floor() as usize }
        } else { Bounds { x: 0, y: 0, w: self.w, h: self.h } }
    }
}

#[inline]
fn bilinear(pixels: [u8; 4], fx: f64, fy: f64) -> f64 {
    let [a, b, c, d] = pixels.map(f64::from);
    let top = a + (b - a) * fx;
    top + (c + (d - c) * fx - top) * fy
}

fn flatten([[a, b], [c, d], [e, f], [g, h]]: [Point; 4]) -> [f64; 8] {
    [a, b, c, d, e, f, g, h]
}

fn points(corners: [f64; 8]) -> [Point; 4] {
    std::array::from_fn(|i| [corners[2 * i], corners[2 * i + 1]])
}

#[derive(Clone, Copy)]
struct Bounds { x: usize, y: usize, w: usize, h: usize }

impl Bounds {
    fn line(self, view: View<'_>, axis: usize, line: usize) -> Option<Line> {
        let (x, y, dx, dy, n) = match axis {
            0 => (0, line, 1, 0, self.w),
            1 => (line, 0, 0, 1, self.h),
            2 => {
                let x = (self.w - 1).saturating_sub(line);
                let y = line.saturating_sub(self.w - 1);
                (x, y, 1, 1, (self.w - x).min(self.h - y))
            }
            _ => {
                let y = line.min(self.h - 1);
                let x = line - y;
                (x, y, 1, -1, (self.w - x).min(y + 1))
            }
        };
        if n < 8 { return None; }
        let (x, y) = (x + self.x, y + self.y);
        let origin = [x as f64 + 0.5, y as f64 + 0.5];
        let dir = [f64::from(dx), f64::from(dy)];
        let (start, end) = if let Some(halo) = &view.halo {
            halo.clip_line(origin, dir, n)?
        } else { (0, n) };
        if end - start < 8 { return None; }
        let step = dx as isize + dy as isize * view.stride as isize;
        let base = (y * view.stride + x) as isize;
        Some(Line { origin, dir, step, base, at: start + 1, end,
                    pixel_length: if axis < 2 { 1. } else { std::f64::consts::SQRT_2 },
                    previous: view.bytes[(base + start as isize * step) as usize], edges: [0.; 6], count: 0 })
    }
}

struct Line {
    origin: Point,
    dir: Point,
    pixel_length: f64,
    step: isize,
    base: isize,
    at: usize,
    end: usize,
    previous: u8,
    edges: [f64; 6],
    count: usize,
}

impl Line {
    fn transition(&mut self, pixels: &[u8], value: u8, previous: u8, threshold: f64) -> [Option<Seed>; 2] {
        self.edges.rotate_left(1);
        self.edges[5] = (self.at - 2) as f64 + (threshold - f64::from(previous)) / (f64::from(value) - f64::from(previous));
        self.count = (self.count + 1).min(6);
        if self.count < 6 { return [None; 2]; }
        let [a, b, c, d, e, f] = self.edges;
        let runs = [b - a, c - b, d - c, e - d, f - e];
        // Nested one-module Ls followed by a three-module core, in either
        // direction; tolerance for camera/pixel distortion is a Barry policy.
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L872-L886
        std::array::from_fn(|i| {
            let (start, core, end, sign, short) = if i == 0 {
                (a, e, f, 1., &runs[..4])
            } else { (f, b, a, -1., &runs[1..]) };
            let p = (core - start).abs() * 0.25;
            let long = (end - core).abs();
            if p * self.pixel_length < 1.35 || long < 1.58 * p || long > 3.9 * p
                || short.iter().any(|&r| r < 0.52 * p || r > 1.56 * p) { return None; }
            // Random sensor crossings can have the right lengths but do not
            // carry finder contrast between the centers of the five runs.
            let gray = |a: f64, b: f64| {
                let i = ((a + b) * 0.5).round() as isize;
                i32::from(pixels[(self.base + i * self.step) as usize])
            };
            let fg = gray(a, b) + gray(c, d) + gray(e, f);
            let bg = gray(b, c) + gray(d, e);
            if (3 * bg - 2 * fg).abs() < 72 { return None; }
            Some(Seed { core: add(self.origin, mul(self.dir, (core + end) * 0.5)),
                        dir: mul(self.dir, sign / self.pixel_length), pitch: p * self.pixel_length,
                        dark_low: f64::from(value) >= threshold })
        })
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Progress { Pending, Done, Deadline, WorkLimit }

pub(crate) struct Frontend {
    grid: GridDecoder,
    halo: Option<Halo>,
    candidates: Vec<Candidate>,
    finders: Vec<Finder>,
    thresholds: [f64; 3],
    ready: bool,
    pass: usize,
    line_index: usize,
    line: Option<Line>,
    pixels: usize,
    seeds: usize,
    poses: usize,
    status: Progress,
}

impl Frontend {
    pub(crate) fn new() -> Self {
        Self { grid: GridDecoder::new(), halo: None, candidates: Vec::with_capacity(MAX_CANDIDATES),
               finders: Vec::with_capacity(MAX_FINDERS), thresholds: [0.; 3], ready: false,
               pass: 0, line_index: 0, line: None, pixels: 0, seeds: 0, poses: 0, status: Progress::Pending }
    }

    pub(crate) fn reset(&mut self) {
        self.halo = None;
        self.candidates.clear();
        self.finders.clear();
        self.ready = false;
        self.pass = 0;
        self.line_index = 0;
        self.line = None;
        self.pixels = 0;
        self.seeds = 0;
        self.poses = 0;
        self.status = Progress::Pending;
    }

    pub(crate) fn count(&self) -> usize { self.candidates.len() }
    pub(crate) fn candidate(&self, i: usize) -> Candidate { self.candidates[i] }

    pub(crate) fn advance(&mut self, image: MatrixImage<'_>, deadline: f64, admit_until: f64) -> Progress {
        if self.status != Progress::Pending { return self.status; }
        let now = perf_counter();
        if now >= deadline { self.status = Progress::Deadline; return self.status; }
        if now >= admit_until { return self.status; }
        let halo = self.halo;
        let view = View::new(image, halo.as_ref());
        let bounds = view.bounds();
        if bounds.w < 8 || bounds.h < 8 { self.status = Progress::Done; return self.status; }
        if !self.ready {
            let Some(levels) = thresholds(view, bounds, deadline) else {
                self.status = Progress::Deadline;
                return self.status;
            };
            self.thresholds = levels;
            self.ready = true;
        }
        let line_step = (bounds.w.min(bounds.h) / 420).clamp(1, 3);
        let mut remaining = PIXEL_QUANTUM;
        while remaining != 0 {
            let now = perf_counter();
            if now >= deadline { self.status = Progress::Deadline; break; }
            if now >= admit_until { break; }
            if self.pixels >= MAX_PIXELS || self.seeds >= MAX_SEEDS || self.poses >= MAX_POSES {
                self.status = Progress::WorkLimit;
                break;
            }
            let axis = self.pass % 4;
            if self.line.is_none() {
                let limit = match axis { 0 => bounds.h, 1 => bounds.w, _ => bounds.w + bounds.h - 1 };
                if self.line_index >= limit {
                    self.pass += 1;
                    if self.pass == 12 { self.status = Progress::Done; break; }
                    self.line_index = (self.pass / 4) % line_step;
                    continue;
                }
                self.line = bounds.line(view, axis, self.line_index);
                self.line_index += line_step;
                if self.line.is_none() { remaining -= 1; continue; }
            }
            let level = self.thresholds[self.pass / 4];
            let binary = level.ceil() as u8;
            let mut line = self.line.take().unwrap();
            let end = (line.at + remaining.min(256)).min(line.end);
            let begin = line.at;
            while line.at < end {
                let pixel = view.bytes[(line.base + line.at as isize * line.step) as usize];
                let old = line.previous;
                line.previous = pixel;
                line.at += 1;
                if (old < binary) == (pixel < binary) { continue; }
                // The first sample is at pixel center `origin`; interpolate between centers.
                let seeds = line.transition(view.bytes, pixel, old, level);
                let mut yielded = false;
                for seed in seeds.into_iter().flatten() {
                    if self.finders.iter().any(|f| f.near_seed(seed)) { continue; }
                    let now = perf_counter();
                    if now >= deadline { self.status = Progress::Deadline; return self.status; }
                    // Finish the two interpretations of this transition together, then yield.
                    yielded |= now >= admit_until;
                    self.seeds += 1;
                    if let Some(finder) = fit_seed(view, seed, deadline) {
                        if self.finders.iter().any(|f| f.same_as(finder)) { continue; }
                        if self.finders.len() == MAX_FINDERS { self.status = Progress::WorkLimit; return self.status; }
                        self.associate(view, finder, deadline);
                        if self.status != Progress::Pending { return self.status; }
                        self.finders.push(finder);
                    }
                }
                if yielded { break; }
            }
            let consumed = line.at - begin;
            remaining -= consumed;
            self.pixels += consumed;
            if line.at < line.end { self.line = Some(line); }
        }
        self.status
    }

    /// Fit from pixels in a quadrilateral halo only; neither failed fits nor
    /// unavailable samples can initiate a fallback to whole-image acquisition.
    pub(crate) fn supplied(&mut self, image: MatrixImage<'_>, corners: &[f64; 8], deadline: f64) -> Option<Candidate> {
        self.reset();
        let expected = points(crate::canonical_corners(corners).ok()?);
        self.halo = Some(Halo::new(expected)?);
        let scale = norm2(sub(expected[2], expected[0])) + norm2(sub(expected[3], expected[1]));
        loop {
            let progress = self.advance(image, deadline, deadline);
            if let Some((candidate, distance)) = self.candidates.iter().copied()
                .map(|c| (c, quad_distance(expected, points(c.corners))))
                .min_by(|a, b| a.1.total_cmp(&b.1)) {
                // Stop early on a close fit, not merely on the first candidate in scan order.
                if distance < 0.004 * scale || progress != Progress::Pending { return Some(candidate); }
            }
            if progress != Progress::Pending { return None; }
        }
    }

    fn associate(&mut self, view: View<'_>, first: Finder, deadline: f64) {
        for i in 0..self.finders.len() {
            if perf_counter() >= deadline { self.status = Progress::Deadline; return; }
            let opposite = self.finders[i];
            let Some([a, b]) = predict_adjacent(first, opposite) else { continue; };
            let span = norm2(sub(first.center, opposite.center));
            let mut a_best = [(f64::INFINITY, 0); 3];
            let mut b_best = a_best;
            for (j, f) in self.finders.iter().enumerate() {
                if j == i || f.dark_low != first.dark_low { continue; }
                let p = f.pitch2();
                if p < first.pitch2().min(opposite.pitch2()) * 0.3 || p > first.pitch2().max(opposite.pitch2()) * 3.3 { continue; }
                insert_near(&mut a_best, norm2(sub(f.center, a)), span * 0.055, j);
                insert_near(&mut b_best, norm2(sub(f.center, b)), span * 0.055, j);
            }
            for (da, j) in a_best {
                if !da.is_finite() { break; }
                for (db, k) in b_best {
                    if !db.is_finite() { break; }
                    if j == k { continue; }
                    let Some(group) = order([first, self.finders[j], opposite, self.finders[k]]) else { continue; };
                    let anchors = group.map(|f| f.center);
                    if self.candidates.iter().any(|c| quad_distance(points(c.corners), anchors) < 280. * first.pitch2()) {
                        continue;
                    }
                    if self.poses == MAX_POSES { self.status = Progress::WorkLimit; return; }
                    self.poses += 1;
                    let Some(candidate) = fit_body(&mut self.grid, view, group, deadline) else { continue; };
                    if self.candidates.len() == MAX_CANDIDATES { self.status = Progress::WorkLimit; return; }
                    self.candidates.push(candidate);
                    return;
                }
            }
        }
    }
}

fn thresholds(view: View<'_>, bounds: Bounds, deadline: f64) -> Option<[f64; 3]> {
    let mut histogram = [0usize; 256];
    for y in (bounds.y..bounds.y + bounds.h).step_by((bounds.h / 128).max(1)) {
        if perf_counter() >= deadline { return None; }
        for x in (bounds.x..bounds.x + bounds.w).step_by((bounds.w / 128).max(1)) {
            if view.halo.is_some_and(|h| !h.contains([x as f64 + 0.5, y as f64 + 0.5])) { continue; }
            histogram[view.bytes[y * view.stride + x] as usize] += 1;
        }
    }
    let count = histogram.iter().sum::<usize>() as f64;
    let sum = histogram.iter().enumerate().map(|(i, &v)| (i * v) as f64).sum::<f64>();
    let (mut left_count, mut left_sum) = (0., 0.);
    let (mut best, mut levels) = (0., [0., 255.]);
    for (i, &v) in histogram.iter().enumerate() {
        left_count += v as f64;
        left_sum += (i * v) as f64;
        if left_count == 0. || left_count == count { continue; }
        let lo = left_sum / left_count;
        let hi = (sum - left_sum) / (count - left_count);
        let score = left_count * (count - left_count) * (hi - lo).powi(2);
        if score > best { best = score; levels = [lo, hi]; }
    }
    Some([0.5, 0.28, 0.75].map(|f| levels[0] + (levels[1] - levels[0]) * f))
}

fn insert_near(best: &mut [(f64, usize); 3], distance: f64, limit: f64, key: usize) {
    if distance >= limit || distance >= best[2].0 { return; }
    let pos = best.partition_point(|&(old, _)| old <= distance);
    best[pos..].rotate_right(1);
    best[pos] = (distance, key);
}

fn quad_distance(a: [Point; 4], b: [Point; 4]) -> f64 {
    (0..4).map(|phase| (0..4).map(|i| norm2(sub(a[i], b[(i + phase) % 4]))).sum::<f64>())
        .fold(f64::INFINITY, f64::min)
}

fn intersect(a: Point, u: Point, b: Point, v: Point) -> Option<Point> {
    let d = cross(u, v);
    (d * d > 0.16 * norm2(u) * norm2(v)).then(|| add(a, mul(u, cross(sub(b, a), v) / d)))
}

fn predict_adjacent(a: Finder, b: Finder) -> Option<[Point; 2]> {
    if a.dark_low != b.dark_low { return None; }
    let delta = sub(b.center, a.center);
    let span = norm2(delta);
    let min_pitch = a.pitch2().min(b.pitch2());
    let max_pitch = a.pitch2().max(b.pitch2());
    if span < 148. * max_pitch || span > 110_000. * min_pitch || max_pitch > 6. * min_pitch { return None; }
    for f in [a, b] {
        let du = cross(delta, f.u);
        let dv = cross(delta, f.v);
        if du * du < 0.065 * span * norm2(f.u) || dv * dv < 0.065 * span * norm2(f.v) { return None; }
    }
    let swap = cross(a.u, b.u).powi(2) * norm2(b.v) > cross(a.u, b.v).powi(2) * norm2(b.u);
    let (u, v) = if swap { (b.v, b.u) } else { (b.u, b.v) };
    Some([intersect(a.center, a.u, b.center, v)?, intersect(a.center, a.v, b.center, u)?])
}

fn order(mut group: [Finder; 4]) -> Option<[Finder; 4]> {
    if cross(sub(group[1].center, group[0].center), sub(group[2].center, group[1].center)) < 0. {
        group.swap(1, 3);
    }
    let center = mul(group.iter().map(|f| f.center).fold([0.; 2], add), 0.25);
    let mut inward = None;
    for i in 0..4 {
        let f = group[i];
        let prev = sub(group[(i + 3) % 4].center, f.center);
        let next = sub(group[(i + 1) % 4].center, f.center);
        let p2 = norm2(prev);
        let n2 = norm2(next);
        let corner_cross = cross(next, prev);
        if p2 > 5. * n2 || n2 > 5. * p2 || corner_cross < 0. || corner_cross.powi(2) < 0.25 * p2 * n2 { return None; }
        let dev = |axis, edge| cross(axis, edge).powi(2) / (norm2(axis) * norm2(edge));
        if (dev(f.u, next).max(dev(f.v, prev))).min(dev(f.v, next).max(dev(f.u, prev))) > 0.20 { return None; }
        let bisector = add(mul(f.u, 1. / length(f.u)), mul(f.v, 1. / length(f.v)));
        let toward = sub(center, f.center);
        let direction = dot(bisector, toward);
        if direction.powi(2) < 0.32 * norm2(bisector) * norm2(toward) { return None; }
        if direction < 0. && inward.replace(i).is_some() { return None; }
    }
    // hx_setup_grid places the unlike (inward-facing) finder at (x=0,y=size-7).
    // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L968-L977
    group.rotate_left((inward? + 1) % 4);
    Some(group)
}

fn fit_body(grid: &mut GridDecoder, view: View<'_>, group: [Finder; 4], deadline: f64) -> Option<Candidate> {
    let anchor = Map::new(group.map(|f| f.center), deadline)?;
    let unit = [[0., 0.], [1., 0.], [1., 1.], [0., 1.]];
    let mut spans = [0.; 4];
    for (i, [x, y]) in unit.into_iter().enumerate() {
        let p = group[i].center;
        let dx = sub(anchor.point(x + 0.01 * if x == 0. { 1. } else { -1. }, y)?, p);
        let dy = sub(anchor.point(x, y + 0.01 * if y == 0. { 1. } else { -1. })?, p);
        let area = cross(dx, dy).abs();
        spans[i] = 100. * (area / cross(group[i].u, group[i].v).abs()).sqrt();
    }
    spans.sort_by(f64::total_cmp);
    let estimated = (spans[1] + spans[2]) * 0.5 + 2. * FINDER_CENTER;
    if !(MIN_SIDE as f64 - 3. ..=MAX_SIDE as f64 + 24.).contains(&estimated) { return None; }
    let variation = (estimated * 0.13).clamp(4., 22.);
    let middle = (((estimated - MIN_SIDE as f64) * 0.5).round() as i32).clamp(0, 83);
    for j in 0..=variation.ceil() as i32 + 1 {
        if perf_counter() >= deadline { return None; }
        let index = middle + if j % 2 == 0 { -(j / 2) } else { (j + 1) / 2 };
        if !(0..84).contains(&index) { continue; }
        let n = MIN_SIDE + 2 * index as usize;
        if (n as f64 - estimated).abs() > variation { continue; }
        let map = anchor.body(n);
        let k = n as f64;
        let quad = [map.point(0., 0.)?, map.point(k, 0.)?, map.point(k, k)?, map.point(0., k)?];
        if view.halo.is_some_and(|h| quad.iter().any(|&p| !h.contains(p))) { continue; }
        let dark_low = group[0].dark_low;
        if (n as f64 - estimated).abs() > 5. {
            let rough_levels = group.map(|f| f.midpoint);
            if grid.metadata(n, |row, col| module_gray(view, map, row, col)
                .map_or(UNKNOWN, |v| classify(v, threshold(rough_levels, n, row, col), dark_low)), deadline).is_none() {
                continue;
            }
        }
        let Some((midpoint, contrast, fit_error)) = body_appearance(view, map, n, dark_low) else { continue; };
        // Authenticate the protected field using the same final fit and levels
        // that are exposed to the decoder; neither payload ECC nor modes are consulted.
        let symbol = grid.metadata(n, |row, col| module_gray(view, map, row, col)
            .map_or(UNKNOWN, |v| classify(v, threshold(midpoint, n, row, col), dark_low)), deadline);
        if let Some(symbol) = symbol {
            let corners = crate::canonical_corners(&flatten(quad)).ok()?;
            return Some(Candidate { corners, symbol, contrast, fit_error, map, midpoint, dark_low, halo: view.halo.copied() });
        }
    }
    None
}

fn body_appearance(view: View<'_>, map: Map, n: usize, dark_low: bool) -> Option<([f64; 4], f64, f64)> {
    let mut midpoint = [0.; 4];
    let mut contrast = 0.;
    let mut error = 0.;
    for (i, mid) in midpoint.iter_mut().enumerate() {
        let sample = |x, y| {
            let [col, row] = corner_point(i, n as f64, x, y);
            view.sample(map.point(col, row)?)
        };
        let a = appearance(sample, dark_low)?;
        if a.contrast < 14. || a.wrong > 9 { return None; }
        // hx_setup_grid reserves a one-module white L on the two interior faces
        // of each 7-by-7 finder (also for the inward-facing bottom-left).
        // https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L979-L996
        let mut white = 0;
        for j in 0..15 {
            let (x, y) = if j < 8 { (7, j) } else { (j - 8, 7) };
            let (x, y) = if i == 3 { (6 - y, 6 - x) } else { (x, y) };
            let Some(v) = sample(f64::from(x) + 0.5, f64::from(y) + 0.5) else { continue; };
            white += usize::from(classify(v, a.midpoint, dark_low) == 0);
        }
        if white < 10 { return None; }
        *mid = a.midpoint;
        contrast += a.contrast;
        error += (a.wrong as f64 + (15 - white) as f64 * 0.35) / 64.;
    }
    Some((midpoint, contrast * 0.25, error * 0.25))
}
