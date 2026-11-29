// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use std::sync::LazyLock;

use crate::clock::perf_counter;

use super::{FINDER_CENTER, Point, View, add, classify, cross, dot, mul, norm2, sub};

// hx_place_finder_top_left emits two nested one-module dark Ls and a
// three-module dark core. The dark Ls are symmetric under transposition.
// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L872-L886
fn cell(col: usize, row: usize) -> u8 {
    let depth = row.min(col);
    u8::from(depth == 0 || depth == 2 || depth >= 4)
}

/// Zint's hx_place_finder_top_left, hx_place_finder and hx_place_finder_bottom_right:
/// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L872-L921
/// hx_setup_grid uses the top-right form at (0,n-7) as well as (n-7,0):
/// https://github.com/zint/zint/blob/4896136bdbebb1a0908a5cc419513efa5bf4bf70/backend/hanxin.c#L968-L977
pub(super) fn corner_point(corner: usize, n: f64, x: f64, y: f64) -> Point {
    match corner {
        0 => [x, y],
        1 => [n - y, x],
        2 => [n - x, n - y],
        _ => [7. - y, n - 7. + x],
    }
}

#[derive(Clone, Copy)]
pub(super) struct Seed {
    pub(super) core: Point,
    pub(super) dir: Point,
    pub(super) pitch: f64,
    pub(super) dark_low: bool,
}

#[derive(Clone, Copy)]
pub(super) struct Finder {
    pub(super) center: Point,
    pub(super) u: Point,
    pub(super) v: Point,
    pub(super) midpoint: f64,
    pub(super) dark_low: bool,
}

impl Finder {
    pub(super) fn pitch2(self) -> f64 { cross(self.u, self.v).abs() }

    pub(super) fn near_seed(self, seed: Seed) -> bool {
        if self.dark_low != seed.dark_low { return false; }
        let facing = add(self.u, self.v);
        let core = add(self.center, mul(facing, 2.));
        if norm2(sub(core, seed.core)) >= 3.2 * self.pitch2() { return false; }
        // A data-side L can share the real finder core but have a different
        // elbow. Suppress only sweeps consistent with this observed facing.
        let projected = dot(facing, seed.dir);
        projected > 0. && projected * projected > 0.44 * norm2(facing)
    }

    pub(super) fn same_as(self, other: Self) -> bool {
        self.dark_low == other.dark_low && norm2(sub(self.center, other.center)) < 3.5 * self.pitch2().min(other.pitch2())
    }
}

#[derive(Clone, Copy)]
struct Affine {
    center: Point,
    u: Point,
    v: Point,
}

impl Affine {
    #[inline]
    fn point(self, x: f64, y: f64) -> Point {
        add(self.center, add(mul(self.u, x - FINDER_CENTER), mul(self.v, y - FINDER_CENTER)))
    }

    #[inline]
    fn sample(self, view: View<'_>, x: f64, y: f64) -> Option<f64> {
        view.sample(self.point(x, y))
    }

    fn step(mut self, parameter: usize, amount: f64) -> Self {
        match parameter {
            0 => self.center = add(self.center, mul(self.u, amount)),
            1 => self.center = add(self.center, mul(self.v, amount)),
            2 => self.u = mul(self.u, 1. + amount),
            3 => self.v = mul(self.v, 1. + amount),
            4 => self.u = add(self.u, mul(self.v, amount)),
            _ => self.v = add(self.v, mul(self.u, amount)),
        }
        self
    }
}

#[derive(Clone, Copy)]
pub(super) struct Appearance {
    pub(super) midpoint: f64,
    pub(super) contrast: f64,
    pub(super) wrong: usize,
    score: f64,
}

pub(super) fn appearance(mut sample: impl FnMut(f64, f64) -> Option<f64>, dark_low: bool) -> Option<Appearance> {
    let (mut values, mut sum, mut count) = ([None; 49], [0.; 2], [0; 2]);
    for y in 0..7 {
        for x in 0..7 {
            let index = usize::from(cell(x, y));
            if let Some(gray) = sample(x as f64 + 0.5, y as f64 + 0.5) {
                values[y * 7 + x] = Some(gray);
                sum[index] += gray;
                count[index] += 1;
            }
        }
    }
    if count[0] < 13 || count[1] < 24 || count[0] + count[1] < 45 { return None; }
    let means = [sum[0] / f64::from(count[0]), sum[1] / f64::from(count[1])];
    let contrast = if dark_low { means[0] - means[1] } else { means[1] - means[0] };
    if contrast <= 0. { return None; }
    let midpoint = (means[0] + means[1]) * 0.5;
    let mut wrong = 0;
    let mut deviation = 0.;
    for (i, value) in values.into_iter().enumerate() {
        let Some(value) = value else { wrong += 1; continue; };
        let expected = cell(i % 7, i / 7);
        wrong += usize::from(classify(value, midpoint, dark_low) != expected);
        deviation += (value - means[usize::from(expected)]).powi(2);
    }
    let score = contrast - 1.15 * (deviation / f64::from(count[0] + count[1])).sqrt() - 0.95 * wrong as f64;
    Some(Appearance { midpoint, contrast, wrong, score })
}

/// A fast orthogonal check before evaluating or fitting the whole 7×7 pattern.
fn probe(view: View<'_>, map: Affine, dark_low: bool) -> Option<f64> {
    let mut signed = 0.;
    let mut weakest = f64::INFINITY;
    let facing = if dark_low { 1. } else { -1. };
    let center = map.sample(view, 5.5, 5.5)?;
    for transpose in [false, true] {
        let mut previous = center;
        for i in [3, 2, 1, 0] {
            let x = f64::from(i) + 0.5;
            let now = if transpose { map.sample(view, 5.5, x)? } else { map.sample(view, x, 5.5)? };
            let difference = (now - previous) * facing * if i % 2 == 0 { -1. } else { 1. };
            if difference < -27. { return None; }
            weakest = weakest.min(difference);
            signed += difference;
            previous = now;
        }
    }
    let result = signed * 0.125 + 0.30 * weakest;
    (result > 8.).then_some(result)
}

pub(super) fn fit_seed(view: View<'_>, seed: Seed, deadline: f64) -> Option<Finder> {
    static ROTATIONS: LazyLock<[(f64, f64); 11]> = LazyLock::new(|| {
        [0., -9., 9., -18., 18., -27., 27., -36., 36., -45., 45.]
            .map(|deg| (deg * (std::f64::consts::PI / 180.)).sin_cos())
    });
    // One of four acquisition axes is within 22.5 degrees of the elbow
    // diagonal before perspective. Explore both axis assignments via symmetry.
    let perpendicular = [-seed.dir[1], seed.dir[0]];
    let diagonal = std::f64::consts::FRAC_1_SQRT_2;
    let mut first: Option<(Affine, Appearance)> = None;
    for &(s, c) in ROTATIONS.iter() {
        if perf_counter() >= deadline { return None; }
        let [x, y] = add(mul(seed.dir, c), mul(perpendicular, s));
        let u = [diagonal * (x + y), diagonal * (y - x)];
        let v = [diagonal * (x - y), diagonal * (y + x)];
        let pitch = seed.pitch * dot(u, seed.dir).abs().max(dot(v, seed.dir).abs());
        let (u, v) = (mul(u, pitch), mul(v, pitch));
        let core_to_center = mul(add(u, v), -2.);
        // A ray may clip the 3×3 core without traversing its center.
        for across in [0., -0.63, 0.63, -1.12, 1.12] {
            let starting = add(seed.core, mul(perpendicular, pitch * across));
            for along in [0., -0.47, 0.47] {
                let core = add(starting, mul(seed.dir, pitch * along));
                let map = Affine { center: add(core, core_to_center), u, v };
                if probe(view, map, seed.dark_low).is_none() { continue; }
                let Some(a) = appearance(|x, y| map.sample(view, x, y), seed.dark_low) else { continue; };
                if a.wrong > 11 || a.contrast < 14. || a.score < 1. { continue; }
                if first.is_none_or(|(_, best)| a.score > best.score) { first = Some((map, a)); }
            }
        }
        if first.is_some_and(|(_, a)| a.score > 45. && a.wrong <= 3) { break; }
    }
    let (mut map, mut best) = first?;
    for scale in [0.26, 0.13, 0.06] {
        if perf_counter() >= deadline { return None; }
        for parameter in 0..6 {
            let distance = if parameter < 2 { scale } else { scale * 0.35 };
            let base = map;
            for direction in [-1., 1.] {
                let trial = base.step(parameter, distance * direction);
                if let Some(a) = appearance(|x, y| trial.sample(view, x, y), seed.dark_low) {
                    if a.score > best.score { map = trial; best = a; }
                }
            }
        }
    }
    if best.wrong > 8 || best.score < 3. || best.contrast < 14. { return None; }
    // Center luminance alone is flat on clean modules and can bias localization by
    // half a cell. Fit measured transitions to obtain submodule anchor positions.
    for _ in 0..2 {
        if perf_counter() >= deadline { return None; }
        let Some(trial) = edge_fit(view, map, best, seed.dark_low) else { break; };
        let Some(a) = appearance(|x, y| trial.sample(view, x, y), seed.dark_low) else { break; };
        if a.wrong > best.wrong + 2 || a.score < best.score * 0.86 - 2. { break; }
        (map, best) = (trial, a);
    }
    Some(Finder { center: map.center, u: map.u, v: map.v, midpoint: best.midpoint, dark_low: seed.dark_low })
}

fn edge_fit(view: View<'_>, map: Affine, a: Appearance, dark_low: bool) -> Option<Affine> {
    let mut corrections = [[0.; 3]; 2];
    for (axis, correction) in corrections.iter_mut().enumerate() {
        let mut normal = [[0.; 4]; 3];
        let mut count = 0;
        for y in 0..7 {
            for x in 1..7 {
                let indices = |left| if axis == 0 { cell(x - usize::from(left), y) } else { cell(y, x - usize::from(left)) };
                let from = indices(true);
                if from == indices(false) { continue; }
                let point = |shift| {
                    if axis == 0 { map.sample(view, x as f64 + shift, y as f64 + 0.5) }
                    else { map.sample(view, y as f64 + 0.5, x as f64 + shift) }
                };
                let (Some(lo), Some(hi)) = (point(-0.49), point(0.49)) else { continue; };
                if (hi - lo).abs() < a.contrast * 0.34 || classify(lo, a.midpoint, dark_low) != from
                    || classify(hi, a.midpoint, dark_low) == from { continue; }
                let midpoint = 0.65 * a.midpoint + 0.35 * (lo + hi) * 0.5;
                let (mut start, mut end) = (-0.49, 0.49);
                for _ in 0..5 {
                    let t = (start + end) * 0.5;
                    let Some(v) = point(t) else { break; };
                    if classify(v, midpoint, dark_low) == from { start = t; }
                    else { end = t; }
                }
                let shift = (start + end) * 0.5;
                let (x, y) = (x as f64 - FINDER_CENTER, y as f64 + 0.5 - FINDER_CENTER);
                let terms = if axis == 0 { [1., x, y] } else { [1., y, x] };
                let weight = ((hi - lo).abs() / a.contrast).min(1.);
                for i in 0..3 {
                    for j in 0..3 { normal[i][j] += weight * terms[i] * terms[j]; }
                    normal[i][3] += weight * terms[i] * shift;
                }
                count += 1;
            }
        }
        if count < 10 { return None; }
        *correction = solve(normal)?;
        if correction[0].abs() > 0.56 || correction[1].abs() > 0.17 || correction[2].abs() > 0.17 { return None; }
    }
    let [[tx, xx, xy], [ty, yx, yy]] = corrections;
    Some(Affine { center: add(map.center, add(mul(map.u, tx), mul(map.v, ty))),
                  u: add(mul(map.u, 1. + xx), mul(map.v, yx)),
                  v: add(mul(map.u, xy), mul(map.v, 1. + yy)) })
}

fn solve(mut matrix: [[f64; 4]; 3]) -> Option<[f64; 3]> {
    for i in 0..3 {
        let pivot = (i..3).max_by(|&a, &b| matrix[a][i].abs().total_cmp(&matrix[b][i].abs()))?;
        matrix.swap(i, pivot);
        let scale = matrix[i][i];
        if scale.abs() < 1e-8 { return None; }
        for v in &mut matrix[i][i..] { *v /= scale; }
        for j in 0..3 {
            if i == j { continue; }
            let scale = matrix[j][i];
            for k in i..4 { matrix[j][k] -= scale * matrix[i][k]; }
        }
    }
    Some(matrix.map(|row| row[3]))
}
