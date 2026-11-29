// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
use super::{Candidate, Image, Quad};
use crate::clock::perf_counter;

const SAMPLE_BUDGET: f64 = 480_000.0;
const BLOCK_SAMPLES: usize = 6;
const SCALES: [(usize, usize); 5] = [(1, 20), (2, 18), (4, 14), (8, 10), (16, 8)];
const MAX_ROWS: usize = 80;
const MAX_COLUMNS: usize = 1024;
const ENVELOPE_BINS: usize = 32;
const MIN_EDGES: usize = 6;

type Point = [f64; 2];
type Moment = [i64; 5]; // xx, yy, xy, strong samples, samples

fn dot(a: Point, b: Point) -> f64 {
    a[0] * b[0] + a[1] * b[1]
}

fn point(normal: Point, u: f64, v: f64) -> Point {
    [normal[0] * u - normal[1] * v, normal[1] * u + normal[0] * v]
}

fn axis(cos2: f64, sin2: f64) -> Point {
    let x = cos2.clamp(-1.0, 1.0);
    [(0.5 * (1.0 + x)).sqrt(), (0.5 * (1.0 - x)).sqrt().copysign(sin2)]
}

fn gradient(image: Image<'_>, x: usize, y: usize, d: usize) -> [i64; 2] {
    // Stagger both derivatives on the same square, so the one-pixel aperture
    // does not cancel stripes whose period is two pixels.
    let a = i64::from(image.at(x, y));
    let b = i64::from(image.at(x + d, y));
    let c = i64::from(image.at(x, y + d));
    let e = i64::from(image.at(x + d, y + d));
    [b + e - a - c, c + e - a - b]
}

struct Grid {
    moments: Vec<Moment>,
    cols: usize,
    rows: usize,
    block: usize,
    step: usize,
}

impl Grid {
    fn new(image: Image<'_>, deadline: f64) -> Option<Self> {
        let step = ((image.width as f64 * image.height as f64 / SAMPLE_BUDGET).sqrt().ceil() as usize)
            .max(image.width.max(image.height).div_ceil(3072))
            .max(1);
        let block = BLOCK_SAMPLES * step;
        let cols = image.width.div_ceil(block);
        let rows = image.height.div_ceil(block);
        let pitch = cols + 1;
        let mut moments = vec![[0; 5]; pitch * (rows + 1)];
        let d = step.div_ceil(2).min(image.width.min(image.height) - 1);
        for by in 0..rows {
            if perf_counter() >= deadline {
                return None;
            }
            let mut row = [0; 5];
            let y0 = by * block;
            let y1 = (y0 + block).min(image.height - d);
            for bx in 0..cols {
                let x0 = bx * block;
                let x1 = (x0 + block).min(image.width - d);
                for y in (y0..y1).step_by(step) {
                    for x in (x0..x1).step_by(step) {
                        // Stagger a sparse lattice in both directions rather than
                        // repeatedly probing the same phase of a fine pattern.
                        let (sx, sy) = if step == 1 {
                            (x, y)
                        } else {
                            let i = x / step;
                            let j = y / step;
                            let hash = i.wrapping_mul(0x9E3779B1) ^ j.wrapping_mul(0x85EBCA77);
                            (x + (hash ^ (hash >> 11)) % step, y + (hash ^ (hash >> 19)) % step)
                        };
                        if sx >= x1 || sy >= y1 {
                            continue;
                        }
                        let [gx, gy] = gradient(image, sx, sy, d);
                        row[0] += gx * gx;
                        row[1] += gy * gy;
                        row[2] += gx * gy;
                        row[3] += (gx.abs().max(gy.abs()) >= 16) as i64;
                        row[4] += 1;
                    }
                }
                let above = by * pitch + bx + 1;
                moments[above + pitch] = std::array::from_fn(|k| moments[above][k] + row[k]);
            }
        }
        Some(Self { moments, cols, rows, block, step })
    }

    fn window(&self, x0: usize, y0: usize, x1: usize, y1: usize) -> Moment {
        let pitch = self.cols + 1;
        let a = self.moments[y0 * pitch + x0];
        let b = self.moments[y0 * pitch + x1];
        let c = self.moments[y1 * pitch + x0];
        let d = self.moments[y1 * pitch + x1];
        std::array::from_fn(|k| d[k] + a[k] - c[k] - b[k])
    }
}

#[derive(Clone, Copy, Default)]
struct Cell {
    center: Point,
    normal: Point,
    coherence: f64,
    used: bool,
}

fn alternating(image: Image<'_>, center: Point, n: Point, half: f64, step: f64, needed: usize) -> bool {
    let samples = (2.0 * half / step).ceil() as usize;
    let mut previous = None;
    let mut last_sign = 0;
    let mut changes = 0;
    for i in 0..=samples {
        let d = -half + 2.0 * half * i as f64 / samples as f64;
        let x = center[0] + d * n[0];
        let y = center[1] + d * n[1];
        if x < 0.0 || x >= image.width as f64 || y < 0.0 || y >= image.height as f64 {
            previous = None;
            continue;
        }
        let val = i16::from(image.at(x as usize, y as usize));
        if let Some(last) = previous {
            let diff: i16 = val - last;
            if diff.abs() >= 9 && diff.signum() != last_sign {
                last_sign = diff.signum();
                changes += 1;
                if changes == needed {
                    return true;
                }
            }
        }
        previous = Some(val);
    }
    false
}

fn cell(image: Image<'_>, grid: &Grid, x: usize, y: usize, side: usize) -> Cell {
    let x1 = (x + side).min(grid.cols);
    let y1 = (y + side).min(grid.rows);
    let [xx, yy, xy, strong, samples] = grid.window(x, y, x1, y1);
    let trace = xx + yy;
    if strong < 3.max(samples / 42) || trace < 16 * 16 * samples {
        return Cell::default();
    }
    let cos2 = (xx - yy) as f64;
    let sin2 = (2 * xy) as f64;
    let anisotropy = cos2.hypot(sin2);
    let coherence = anisotropy / trace as f64;
    if coherence < 0.66 {
        return Cell::default();
    }
    let normal = axis(cos2 / anisotropy, sin2);
    let min = [(x * grid.block) as f64, (y * grid.block) as f64];
    let max = [(x1 * grid.block).min(image.width) as f64, (y1 * grid.block).min(image.height) as f64];
    let center = [(min[0] + max[0]) * 0.5, (min[1] + max[1]) * 0.5];
    let extent = (max[0] - min[0]).min(max[1] - min[1]);
    let (needed, reach) = match side {
        1 => (2, 0.82),
        2 => (2, 0.74),
        _ => (3, 0.61),
    };
    let mut votes = 0;
    for offset in [0.0, -0.22, 0.22] {
        let p = [center[0] - offset * extent * normal[1], center[1] + offset * extent * normal[0]];
        if alternating(image, p, normal, reach * extent, grid.step as f64, needed) {
            votes += 1;
            if votes == 2 {
                return Cell { center, normal, coherence, used: false };
            }
        }
    }
    Cell::default()
}

struct Seed {
    normal: Point,
    u: [f64; 2],
    v: [f64; 2],
    coherence: f64,
    rank: f64,
}

fn seeds(image: Image<'_>, grid: &Grid, side: usize, retail: bool, deadline: f64) -> Option<Vec<Seed>> {
    let hop = (side / 2).max(1);
    let x_cells = (grid.cols.saturating_sub(side)).div_ceil(hop) + 1;
    let y_cells = (grid.rows.saturating_sub(side)).div_ceil(hop) + 1;
    let mut cells = Vec::with_capacity(x_cells * y_cells);
    for y in 0..y_cells {
        if perf_counter() >= deadline {
            return None;
        }
        let y = (y * hop).min(grid.rows.saturating_sub(side));
        for x in 0..x_cells {
            let x = (x * hop).min(grid.cols.saturating_sub(side));
            cells.push(cell(image, grid, x, y, side));
        }
    }
    let mut queue = Vec::new();
    let mut seeds = Vec::new();
    for root in 0..cells.len() {
        if root % 256 == 0 && perf_counter() >= deadline {
            return None;
        }
        let first = cells[root];
        if first.used || first.coherence == 0.0 {
            continue;
        }
        queue.clear();
        queue.push(root);
        cells[root].used = true;
        let mut i = 0;
        let (mut cos2, mut sin2, mut weight) = (0.0, 0.0, 0.0);
        while i < queue.len() {
            if i % 256 == 0 && perf_counter() >= deadline {
                return None;
            }
            let index = queue[i];
            i += 1;
            let c = cells[index];
            let [nx, ny] = c.normal;
            cos2 += (nx * nx - ny * ny) * c.coherence;
            sin2 += 2.0 * nx * ny * c.coherence;
            weight += c.coherence;
            let (x, y) = (index % x_cells, index / x_cells);
            for j in y.saturating_sub(1)..=(y + 1).min(y_cells - 1) {
                for k in x.saturating_sub(1)..=(x + 1).min(x_cells - 1) {
                    let neighbor = &mut cells[j * x_cells + k];
                    if !neighbor.used
                        && neighbor.coherence != 0.0
                        && dot(neighbor.normal, c.normal).abs() >= 0.93
                        && dot(neighbor.normal, first.normal).abs() >= 0.85
                    {
                        neighbor.used = true;
                        queue.push(j * x_cells + k);
                    }
                }
            }
        }
        // Two adjacent fine cells can be all that a small body contributes.
        if queue.len() < if side <= 2 && !retail { 3 } else { 2 } {
            continue;
        }
        let length = cos2.hypot(sin2);
        if length < weight * 0.76 {
            continue;
        }
        let normal = axis(cos2 / length, sin2);
        let tangent = [-normal[1], normal[0]];
        let mut u = [f64::INFINITY, f64::NEG_INFINITY];
        let mut v = u;
        for &index in &queue {
            let p = cells[index].center;
            let a = dot(p, normal);
            let b = dot(p, tangent);
            u = [u[0].min(a), u[1].max(a)];
            v = [v[0].min(b), v[1].max(b)];
        }
        let coherence = length / queue.len() as f64;
        let rank = coherence * (1.0 + (queue.len() as f64).ln());
        seeds.push(Seed { normal, u, v, coherence, rank });
    }
    seeds.sort_unstable_by(|a, b| b.rank.total_cmp(&a.rank));
    Some(seeds)
}

fn intensity(image: Image<'_>, p: Point) -> Option<f64> {
    let x = p[0] - 0.5;
    let y = p[1] - 0.5;
    if x < 0.0 || y < 0.0 || x > (image.width - 1) as f64 || y > (image.height - 1) as f64 {
        return None;
    }
    let i = (x as usize).min(image.width - 2);
    let j = (y as usize).min(image.height - 2);
    let dx = x - i as f64;
    let dy = y - j as f64;
    let a = f64::from(image.at(i, j));
    let b = f64::from(image.at(i + 1, j));
    let c = f64::from(image.at(i, j + 1));
    let d = f64::from(image.at(i + 1, j + 1));
    Some((a + (b - a) * dx) * (1.0 - dy) + (c + (d - c) * dx) * dy)
}

#[derive(Clone, Copy, Default)]
struct Lobe {
    sum: f64,
    peak: f64,
    u: f64,
}

#[derive(Clone, Copy)]
struct Edge {
    u: f64,
    sign: f64,
}

struct Scan<'a> {
    image: Image<'a>,
    normal: Point,
    u0: f64,
    du: f64,
    samples: usize,
    aperture: usize,
}

impl Scan<'_> {
    fn finish_lobe(&self, lobe: Lobe, v: f64, edges: &mut Vec<Edge>) {
        if lobe.sum.abs() < 12.0 || lobe.peak < 4.0 {
            return;
        }
        let d = self.aperture;
        let pad = d as f64 * 0.5;
        let sign = lobe.sum.signum();
        for offset in [0.0, -0.37, 0.37] {
            let p = point(self.normal, lobe.u + offset * self.du, v);
            let x = ((p[0] - 0.5 - pad).round() as usize).min(self.image.width - 1 - d);
            let y = ((p[1] - 0.5 - pad).round() as usize).min(self.image.height - 1 - d);
            let [gx, gy] = gradient(self.image, x, y, d);
            let norm = (gx * gx + gy * gy) as f64;
            let along = self.normal[0] * gx as f64 + self.normal[1] * gy as f64;
            if norm >= 100.0 && along * sign > 0.0 && along * along >= 0.67 * norm {
                edges.push(Edge { u: lobe.u, sign });
                break;
            }
        }
    }

    fn edges(&self, v: f64, edges: &mut Vec<Edge>) {
        edges.clear();
        let mut previous = None;
        let mut lobe = Lobe::default();
        for i in 0..=self.samples {
            let u = self.u0 + i as f64 * self.du;
            let value = intensity(self.image, point(self.normal, u, v));
            if let (Some(a), Some(b)) = (previous, value) {
                let diff: f64 = b - a;
                if diff.abs() >= 1.25 {
                    if lobe.sum != 0.0 && diff.signum() != lobe.sum.signum() {
                        self.finish_lobe(lobe, v, edges);
                        lobe = Lobe::default();
                    }
                    lobe.sum += diff;
                    if diff.abs() > lobe.peak {
                        lobe.peak = diff.abs();
                        lobe.u = u - self.du * 0.5;
                    }
                } else if lobe.sum != 0.0 {
                    self.finish_lobe(lobe, v, edges);
                    lobe = Lobe::default();
                }
            } else if lobe.sum != 0.0 {
                self.finish_lobe(lobe, v, edges);
                lobe = Lobe::default();
            }
            previous = value;
        }
        self.finish_lobe(lobe, v, edges);
    }
}

fn quantile(values: &mut [f64], fraction: f64) -> f64 {
    let i = ((values.len() - 1) as f64 * fraction).round() as usize;
    *values.select_nth_unstable_by(i, f64::total_cmp).1
}

fn edge_group(edges: &[Edge], seed_u: [f64; 2], step: f64, gaps: &mut Vec<f64>) -> Option<(usize, usize, usize)> {
    if edges.len() < MIN_EDGES {
        return None;
    }
    gaps.clear();
    for pair in edges.windows(2) {
        if pair[0].sign != pair[1].sign {
            gaps.push(pair[1].u - pair[0].u);
        }
    }
    if gaps.len() < MIN_EDGES - 1 {
        return None;
    }
    let gap_limit = (quantile(gaps, 0.5) * 5.5).max(5.0 * step);
    let mut start = 0;
    let mut count = 1;
    let mut best = None;
    let mut best_score = 0.0;
    for end in 1..=edges.len() {
        if end == edges.len() || edges[end].u - edges[end - 1].u > gap_limit {
            let left = edges[start].u;
            let right = edges[end - 1].u;
            let width = right - left;
            let overlap = right.min(seed_u[1]) - left.max(seed_u[0]);
            if count >= MIN_EDGES && width >= 10.0 && overlap >= 0.0 {
                let score = count as f64 * (1.0 + overlap / width);
                if score > best_score {
                    best_score = score;
                    best = Some((start, end, count));
                }
            }
            start = end;
            count = 1;
        } else if edges[end].sign != edges[end - 1].sign {
            count += 1;
        }
    }
    best
}

struct Span {
    row: usize,
    u: [f64; 2],
    edges: usize,
}

fn band(rows: &[Span]) -> &[Span] {
    if rows.is_empty() {
        return rows;
    }
    let mut best = 0..0;
    let mut best_score = 0;
    let mut start = 0;
    let mut score = rows[0].edges.min(30);
    for i in 1..=rows.len() {
        let joined = if let Some(b) = rows.get(i) {
            let a = &rows[i - 1];
            let overlap = a.u[1].min(b.u[1]) - a.u[0].max(b.u[0]);
            let width = (a.u[1] - a.u[0]).max(b.u[1] - b.u[0]);
            b.row - a.row <= 3 && overlap >= 0.45 * width
        } else {
            false
        };
        if !joined {
            if score > best_score {
                best_score = score;
                best = start..i;
            }
            start = i;
            score = 0;
        }
        if let Some(row) = rows.get(i) {
            score += row.edges.min(30);
        }
    }
    &rows[best]
}

#[derive(Clone, Copy)]
struct Line {
    slope: f64,
    intercept: f64,
}

impl Line {
    fn at(self, x: f64) -> f64 {
        self.intercept + self.slope * x
    }
}

fn fit(points: &[Point], outer: f64, work: &mut Vec<f64>) -> Line {
    let n = points.len();
    let third = (n / 3).max(1);
    work.clear();
    work.extend(points[..third].iter().map(|p| p[1]));
    let a = quantile(work, 0.5);
    work.clear();
    work.extend(points[n - third..].iter().map(|p| p[1]));
    let b = quantile(work, 0.5);
    let dx = points[n - third + third / 2][0] - points[third / 2][0];
    let slope = ((b - a) / dx).clamp(-0.56, 0.56);
    work.clear();
    work.extend(points.iter().map(|p| p[1] - slope * p[0]));
    Line { slope, intercept: quantile(work, outer) }
}

fn intersect(u: Line, v: Line, n: Point) -> Point {
    let a = (u.intercept + u.slope * v.intercept) / (1.0 - u.slope * v.slope);
    point(n, a, v.at(a))
}

#[derive(Clone, Copy)]
struct Support {
    normal: Point,
    center: Point,
    half: Point,
}

impl Support {
    fn new(seed: &Seed, window: f64) -> Self {
        // Cell centers carry support, not the much larger fine search window.
        let [u0, u1] = seed.u;
        let [v0, v1] = seed.v;
        Self {
            normal: seed.normal,
            center: point(seed.normal, (u0 + u1) * 0.5, (v0 + v1) * 0.5),
            half: [(u1 - u0) * 0.5 + 0.25 * window, (v1 - v0) * 0.5 + 0.25 * window],
        }
    }

    fn radius(self, axis: Point) -> f64 {
        let along = dot(self.normal, axis);
        let across = self.normal[0] * axis[1] - self.normal[1] * axis[0];
        along.abs() * self.half[0] + across.abs() * self.half[1]
    }

    fn repeats(self, other: Self) -> bool {
        if dot(self.normal, other.normal).abs() < 0.99 {
            return false;
        }
        let offset = [other.center[0] - self.center[0], other.center[1] - self.center[1]];
        let [x, y] = self.normal;
        [self.normal, [-y, x]].into_iter().zip(self.half).all(|(axis, a)| {
            let b = other.radius(axis);
            let d = dot(offset, axis);
            // Symmetric extent agreement preserves short or adjacent bodies,
            // even when a broader seed also happens to see some of their bars.
            a.min(d + b) - (-a).max(d - b) >= 1.48 * a.max(b)
        })
    }
}

struct Footprint {
    normal: Point,
    planes: [(Point, f64); 4],
}

impl Footprint {
    fn new(corners: &Quad) -> Self {
        let [a, b, c, d] = *corners;
        let x = (b[0] - a[0]) + (c[0] - d[0]);
        let y = (b[1] - a[1]) + (c[1] - d[1]);
        let width = x.hypot(y);
        let planes = std::array::from_fn(|i| {
            let [p, q] = [corners[i], corners[(i + 1) % 4]];
            let inward = [p[1] - q[1], q[0] - p[0]];
            (inward, dot(inward, p))
        });
        Self { normal: [x / width, y / width], planes }
    }

    fn covers(&self, seed: Support) -> bool {
        dot(self.normal, seed.normal).abs() >= 0.96
            && self.planes.iter().all(|&(axis, boundary)| {
                dot(axis, seed.center) - boundary >= 0.8 * seed.radius(axis)
            })
    }
}

struct Attempt {
    support: Support,
    window: f64,
    fit: Option<Footprint>,
}

impl Attempt {
    fn repeats(&self, seed: Support, window: f64) -> bool {
        self.support.repeats(seed)
            && (self.fit.as_ref().is_some_and(|fit| fit.covers(seed))
                || (window <= self.window && dot(self.support.normal, seed.normal).abs() >= 0.997))
    }
}

fn short_hint(image: Image<'_>, seed: &Seed, spans: &[Span], v0: f64, dv: f64) -> Option<Candidate> {
    if spans.len() < 3 || spans.last()?.row - spans[0].row + 1 != spans.len() {
        return None;
    }
    let first = v0 + spans[0].row as f64 * dv;
    let last = v0 + spans.last()?.row as f64 * dv;
    let height = last - first + dv;
    if height > 12.0 || last < seed.v[0] || first > seed.v[1] {
        return None;
    }
    let [left, right] = spans[spans.len() / 2].u;
    let width = right - left;
    if spans.iter().any(|r| (r.u[0] - left).abs().max((r.u[1] - right).abs()) > 0.12 * width) {
        return None;
    }
    let pad = (dv * 0.5).max((6.0 - (last - first)) * 0.5);
    let corners = [[left, first - pad], [right, first - pad], [right, last + pad], [left, last + pad]]
        .map(|[u, v]| point(seed.normal, u, v));
    if corners.iter().any(|&[x, y]| x <= 1.0 || y <= 1.0
        || x >= image.width as f64 - 1.0 || y >= image.height as f64 - 1.0)
    {
        return None;
    }
    // Incomplete envelopes only nominate signed recovery; never return them
    // as detector geometry, and prefer complete fits at the recovery cap.
    Some(Candidate { corners, score: 0.2 * seed.coherence })
}

fn refine(image: Image<'_>, seed: &Seed, window: f64, budget: Option<&mut usize>, deadline: f64) -> Option<Candidate> {
    let retail = budget.is_some();
    let u0 = seed.u[0] - 0.95 * window;
    let u1 = seed.u[1] + 0.95 * window;
    let v0 = seed.v[0] - 0.72 * window;
    let v1 = seed.v[1] + 0.72 * window;
    let columns = ((u1 - u0) / 0.8).ceil().min(MAX_COLUMNS as f64) as usize;
    let rows = (v1 - v0).ceil().min(MAX_ROWS as f64) as usize;
    let dv = (v1 - v0) / rows as f64;
    let du = (u1 - u0) / columns as f64;
    let aperture = (du.round() as usize).clamp(1, image.width.min(image.height) - 1);
    let scan = Scan { image, normal: seed.normal, u0, du, samples: columns, aperture };
    let bin_width = (u1 - u0) / ENVELOPE_BINS as f64;
    let mut masks = [0_u128; ENVELOPE_BINS];
    let mut edges = Vec::new();
    let mut work = Vec::new();
    let core = [seed.u[0] - 0.33 * window, seed.u[1] + 0.33 * window];
    let mut measure = |row| {
        let v = v0 + row as f64 * dv;
        scan.edges(v, &mut edges);
        if let Some((a, b, count)) = edge_group(&edges, core, scan.du, &mut work) {
            let span = Span { row, u: [edges[a].u, edges[b - 1].u], edges: count };
            for edge in &edges[a..b] {
                let bin = (((edge.u - u0) / bin_width) as usize).min(ENVELOPE_BINS - 1);
                masks[bin] |= 1_u128 << row;
            }
            Some(span)
        } else {
            None
        }
    };

    let (middle, through, mut crossing) = if let Some(budget) = budget {
        let middle = (((seed.v[0] + seed.v[1]) * 0.5 - v0) / dv).round() as usize;
        if perf_counter() >= deadline {
            return None;
        }
        let mut crossing = measure(middle);
        let mut through = None;
        if crossing.is_none() {
            // A band that misses every other row cannot meet the fill test
            // or provide three consecutive rows for a short nomination.
            for row in (0..=rows).step_by(2).filter(|&row| row != middle) {
                if perf_counter() >= deadline {
                    return None;
                }
                if let Some(span) = measure(row) {
                    crossing = Some(span);
                    through = Some(row);
                    break;
                }
            }
            if crossing.is_none() {
                *budget -= 1;
                return None;
            }
        }
        *budget = (*budget).saturating_sub(2);
        (Some(middle), through, crossing)
    } else {
        (None, None, None)
    };
    let mut spans = Vec::with_capacity(rows + 1);
    for row in 0..=rows {
        if perf_counter() >= deadline {
            return None;
        }
        let span = if crossing.as_ref().is_some_and(|span| span.row == row) {
            crossing.take()
        } else if middle == Some(row) || (row % 2 == 0 && through.is_some_and(|last| row <= last)) {
            None
        } else {
            measure(row)
        };
        spans.extend(span);
    }
    let spans = band(&spans);
    if spans.len() < 5 {
        return if retail { short_hint(image, seed, spans, v0, dv) } else { None };
    }
    let first = spans[0].row;
    let last = spans[spans.len() - 1].row;
    let height = (last - first + 1) as f64 * dv;
    let fill = spans.len() as f64 / (last - first + 1) as f64;
    if height < 5.0 || fill < 0.72 {
        return if retail { short_hint(image, seed, spans, v0, dv) } else { None };
    }
    let ymin = v0 + first as f64 * dv;
    let ymax = v0 + last as f64 * dv;
    let mid = 0.5 * (ymin + ymax);
    if ymax < seed.v[0] - 0.35 * window || ymin > seed.v[1] + 0.35 * window {
        return None;
    }
    let mut points = Vec::with_capacity(spans.len().max(ENVELOPE_BINS));
    points.extend(spans.iter().map(|r| [v0 + r.row as f64 * dv, r.u[0]]));
    let mut left = fit(&points, 0.25, &mut work);
    points.clear();
    points.extend(spans.iter().map(|r| [v0 + r.row as f64 * dv, r.u[1]]));
    let mut right = fit(&points, 0.75, &mut work);
    let xmin = left.at(mid);
    let xmax = right.at(mid);
    let width = xmax - xmin;
    if width < 11.0 || (right.at(ymin) - left.at(ymin)).min(right.at(ymax) - left.at(ymax)) < 0.45 * width {
        return None;
    }
    let tolerance = (0.17 * width).max(2.0 * scan.du);
    let good = spans.iter().filter(|r| {
        let v = v0 + r.row as f64 * dv;
        (r.u[0] - left.at(v)).abs().max((r.u[1] - right.at(v)).abs()) <= tolerance
    }).count();
    if good * 4 < spans.len() * 3 {
        return None;
    }

    // Independent along-bar extents from observed edge support, not cell margins.
    // Interior bins need sustained support; one speckle cannot set an end line.
    let valid = ((1_u128 << (last - first + 1)) - 1) << first;
    points.clear();
    let mut bottoms = Vec::new();
    for (i, mask) in masks.into_iter().enumerate() {
        let u = u0 + (i as f64 + 0.5) * bin_width;
        let support = mask & valid;
        if u < xmin + 0.09 * width || u > xmax - 0.09 * width
            || support.count_ones() as usize * 5 < spans.len() * 2
        {
            continue;
        }
        let starts = support & ((support >> 1) | (support >> 2));
        let ends = support & ((support << 1) | (support << 2));
        if starts != 0 && ends != 0 {
            points.push([u, v0 + f64::from(starts.trailing_zeros()) * dv]);
            bottoms.push([u, v0 + f64::from(127 - ends.leading_zeros()) * dv]);
        }
    }
    let enough_bins = points.len() >= 5 && points[points.len() - 1][0] - points[0][0] > 0.46 * width;
    let (mut top, mut bottom) = if enough_bins {
        (fit(&points, 0.2, &mut work), fit(&bottoms, 0.8, &mut work))
    } else {
        (Line { slope: 0.0, intercept: ymin }, Line { slope: 0.0, intercept: ymax })
    };
    let center = 0.5 * (xmin + xmax);
    if (bottom.at(xmin) - top.at(xmin)).min(bottom.at(xmax) - top.at(xmax)) < 0.35 * height
        || bottom.at(center) - top.at(center) < 0.56 * height
    {
        top = Line { slope: 0.0, intercept: ymin };
        bottom = Line { slope: 0.0, intercept: ymax };
    }
    let pad_u = (scan.du * 0.5).max(0.65);
    let pad_v = (dv * 0.5).max(0.65);
    left.intercept -= pad_u;
    right.intercept += pad_u;
    top.intercept -= pad_v;
    bottom.intercept += pad_v;
    let corners = [
        intersect(left, top, seed.normal), intersect(right, top, seed.normal),
        intersect(right, bottom, seed.normal), intersect(left, bottom, seed.normal),
    ];
    for i in 0..4 {
        let [a, b, c] = [corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4]];
        if (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) <= 0.0 {
            return None;
        }
    }
    let mean_edges = spans.iter().map(|r| r.edges).sum::<usize>() as f64 / spans.len() as f64;
    let score = seed.coherence * fill * (good as f64 / spans.len() as f64)
        * (1.0 - 0.65 * (-mean_edges / 12.0).exp());
    Some(Candidate { corners, score })
}

// `None` retains the standalone tensor strategy for the private adapter.
pub(crate) fn detect_hints(image: Image<'_>, primary: Option<&[Candidate]>, deadline: f64) -> Vec<Candidate> {
    let mut candidates = Vec::new();
    if image.width.min(image.height) < 7 || perf_counter() >= deadline {
        return candidates;
    }
    let Some(grid) = Grid::new(image, deadline) else {
        return candidates;
    };
    if grid.moments.last().is_some_and(|moment| moment[3] < 3) {
        return candidates;
    }
    let retail = primary.is_some();
    let primary: Vec<_> = primary.into_iter().flatten().map(|track| Footprint::new(&track.corners)).collect();
    let mut attempted: Vec<Attempt> = Vec::new();
    for (side, limit) in SCALES {
        if side > grid.cols.min(grid.rows) * 2 {
            break;
        }
        let Some(seeds) = seeds(image, &grid, side, retail, deadline) else {
            break;
        };
        let window = (side * grid.block) as f64;
        // A sparse crossing check costs one unit and a full fit costs two.
        let mut budget = limit;
        let lookahead = if retail { limit * 2 } else { limit };
        for seed in seeds.iter().take(lookahead) {
            if perf_counter() >= deadline {
                return candidates;
            }
            if budget == 0 {
                break;
            }
            let support = if retail {
                let support = Support::new(seed, window);
                if primary.iter().any(|p| p.covers(support))
                    || attempted.iter().any(|a| a.repeats(support, window))
                {
                    continue;
                }
                Some(support)
            } else {
                None
            };
            let candidate = refine(image, seed, window, retail.then_some(&mut budget), deadline);
            if let Some(support) = support {
                attempted.push(Attempt { support, window, fit: candidate.as_ref().map(|c| Footprint::new(&c.corners)) });
            }
            if let Some(candidate) = candidate {
                candidates.push(candidate);
            }
        }
    }
    candidates
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn seed_admission_preserves_nearby_bodies() {
        let track = Footprint::new(&[[0.0, 0.0], [100.0, 2.0], [96.0, 20.0], [0.0, 18.0]]);
        let interior = Support { normal: [1.0, 0.0], center: [48.0, 10.0], half: [14.0, 4.0] };
        assert!(track.covers(interior));

        let adjacent = Support { center: [48.0, 21.0], ..interior };
        assert!(!track.covers(adjacent));
        assert!(!interior.repeats(adjacent));

        let broad = Support { half: [38.0, 8.0], ..interior };
        assert!(!broad.repeats(interior));

        let crossing = Support { normal: [0.0, 1.0], ..interior };
        assert!(!track.covers(crossing));
        assert!(!interior.repeats(crossing));

        let repeated = Support { center: [50.0, 11.0], ..interior };
        assert!(interior.repeats(repeated));
    }

    #[test]
    fn blank_and_isolated_step_have_no_alternating_body() {
        let (width, height) = (160, 96);
        let mut pixels = vec![180; width * height];
        for is_step in [false, true] {
            if is_step {
                for row in pixels.chunks_exact_mut(width) {
                    row[width / 2..].fill(32);
                }
            }
            let image = Image { pixels: &pixels, width, height, stride: width };
            assert!(detect_hints(image, Some(&[]), perf_counter() + 5.0).is_empty());
        }
    }
}
