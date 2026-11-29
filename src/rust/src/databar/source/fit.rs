// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Physical primary geometry and independently sampled primary profiles.
use super::measure::{self, luminance, NearShape, Seed, Shape};
use crate::clock::perf_counter;
use crate::databar::{expanded, fixed, rows::{self, Assembly, DataBarLayout, Gap, PrimaryMessage, Profile, Row}};
use crate::execution::MatrixImage;
use crate::projective::quad_homography;
use crate::DataBarSubtypeSet;

const WIDTH: usize = 543;
const ROWS: usize = expanded::MAX_BLOCKS;
const RUNS: usize = ROWS * 21 + 4;
const SCANS: usize = 5;
const TIPS: usize = 11;

#[derive(Clone, Copy)]
pub(super) struct Fit {
    pub(super) map: [f64; 9],
    pub(super) bounds: [f64; 4],
    pub(super) first_row: [u8; WIDTH],
    pub(super) width: usize,
    pub(super) layout: DataBarLayout,
    pub(super) contrast: f64,
    pub(super) error: f64,
    pub(super) threshold: f64,
    rows: [RowFit; ROWS],
    gaps: [u8; ROWS - 1],
    count: usize,
}

#[derive(Clone, Copy, Default)]
struct RowFit {
    map: [f64; 9], // Each observed row uses its own perspective, with vertical range 0..1.
    width: usize,
    dark: [f64; 2],
    top: f64,
    bottom: f64,
    left: f64,
    pitch: f64,
    slope: f64,
    threshold: f64,
}

struct Separator<'a> {
    above: &'a RowFit,
    below: &'a RowFit,
    edge: f64,
    a_end: [f64; 2],
    b_end: [f64; 2],
}

impl<'a> Separator<'a> {
    fn new(above: &'a RowFit, below: &'a RowFit) -> Self {
        let edge = below.width as f64;
        Self { above, below, edge, a_end: project(&above.map, edge, 1.),
            b_end: project(&below.map, edge, 0.) }
    }

    fn edges(&self, x: f64) -> ([f64; 2], [f64; 2]) {
        let a = project(&self.above.map, x, 1.);
        let b = if x <= self.edge {
            project(&self.below.map, x, 0.)
        } else {
            // A short terminal has no x coordinates beyond its end bars.
            // Continue the adjacent full row here, only in the separator.
            [self.b_end[0] + a[0] - self.a_end[0], self.b_end[1] + a[1] - self.a_end[1]]
        };
        (a, b)
    }
}

impl Fit {
    pub(super) fn footprints(&self) -> impl Iterator<Item = [f64; 8]> + '_ {
        let rows = &self.rows[..self.count];
        rows.iter().enumerate().flat_map(|(i, row)| {
            let [l, r] = row.dark;
            let body = [project(&row.map, l, 0.), project(&row.map, r, 0.),
                project(&row.map, r, 1.), project(&row.map, l, 1.)];
            let separator = rows.get(i + 1).map(|next| {
                let join = Separator::new(row, next);
                let (a, d) = join.edges(0.);
                let (b, c) = join.edges(self.width as f64);
                [a[0], a[1], b[0], b[1], c[0], c[1], d[0], d[1]]
            });
            let body = std::array::from_fn(|axis| body[axis / 2][axis % 2]);
            [Some(body), separator].into_iter().flatten()
        })
    }
}

#[derive(Clone, Copy, Default)]
struct Line {
    x: f64,
    y: f64,
    slope: f64,
}

impl Line {
    fn at(self, x: f64) -> f64 { self.y + (x - self.x) * self.slope }
}

#[derive(Clone, Copy)]
struct Outline {
    top: Line, // y(x) in the seed's orthonormal coordinate system
    bottom: Line,
    left: Line, // x(y); left and right bound the visible dark extent
    right: Line,
    error: f64,
    contrast: f64,
    seed: Seed,
}

impl Outline {
    fn nominal(&self, module: f64, at: f64) -> f64 {
        let left = self.left.at(at);
        let dark = dark_modules(self.seed.shape);
        left + (module - dark[0]) * (self.right.at(at) - left) / (dark[1] - dark[0])
    }

    fn side(&self, module: f64) -> Line {
        let y = self.seed.y;
        let x = self.nominal(module, y);
        Line { x: y, y: x, slope: self.nominal(module, y + 1.) - x }
    }

    fn center(&self) -> f64 {
        self.nominal(self.seed.shape.width() as f64 * 0.5, self.seed.y)
    }

    fn grid(&self, deadline: f64) -> Option<RowFit> {
        let width = self.seed.shape.width();
        let (map, _) = grid(self.seed, self.side(0.), self.side(width as f64), self.top, self.bottom, deadline)?;
        let nominal_left = self.nominal(0., self.seed.y);
        Some(RowFit {
            map, width, dark: dark_modules(self.seed.shape),
            top: self.top.at(nominal_left), bottom: self.bottom.at(nominal_left),
            left: nominal_left, pitch: self.seed.pitch,
            slope: (self.top.slope + self.bottom.slope) * 0.5,
            threshold: self.seed.threshold,
        })
    }
}

#[derive(Clone, Copy)]
struct RunProfile {
    values: [f64; RUNS],
    y: f64,
    count: usize,
}

impl RunProfile {
    const EMPTY: Self = Self { values: [0.; RUNS], y: 0., count: 0 };
}

pub(super) struct Scratch {
    marks: [[u8; WIDTH]; ROWS],
    strips: [[[u8; WIDTH]; 3]; ROWS - 1],
    profiles: Box<[[RunProfile; SCANS]]>,
    runs: [f64; RUNS],
}

impl Scratch {
    pub(super) fn new() -> Self {
        let mut profiles = Vec::with_capacity(ROWS);
        profiles.resize(ROWS, [RunProfile::EMPTY; SCANS]);
        Self { marks: [[2; WIDTH]; ROWS], strips: [[[2; WIDTH]; 3]; ROWS - 1],
            profiles: profiles.into_boxed_slice(), runs: [0.; RUNS] }
    }

    pub(super) fn fit(
        &mut self, measure: &mut measure::Scratch, image: MatrixImage<'_>, seed: Seed,
        subtypes: DataBarSubtypeSet, deadline: f64,
    ) -> Option<Fit> {
        if !seed.shape.may_start(subtypes) { return None; }
        let mut first = trace(image, seed, &mut self.runs, deadline)?;
        // A supported row can have a nonzero slope even when the initial ray
        // sees all the finders. Use its bar tips to align subsequent acquisition.
        let slope = (first.top.slope + first.bottom.slope) * 0.5;
        if !matches!(seed.shape, Shape::Omni | Shape::Limited)
            && slope.abs() * first.seed.shape.width() as f64 > 0.6
        {
            let scale = 1. / (1. + slope * slope).sqrt();
            let u = [scale * (seed.u[0] + slope * seed.v[0]), scale * (seed.u[1] + slope * seed.v[1])];
            let v = [-u[1], u[0]];
            let x = first.center();
            let mid = Line { x, y: (first.top.at(x) + first.bottom.at(x)) * 0.5, slope };
            let center = point(seed, x, mid.y);
            let y = dot(center, v);
            let [lx, ly] = intersection(first.side(0.), mid);
            let left = dot(point(seed, lx, ly), u);
            let predicted = Seed { u, v, y, left, ..seed };
            if perf_counter() >= deadline { return None; }
            if let Some(aligned) = measure.measure_near(image, predicted, y, NearShape::Exact(seed.shape), deadline) {
                if let Some(refined) = trace(image, aligned, &mut self.runs, deadline) {
                    first = refined;
                }
            }
        }

        let mut outlines = [first; ROWS];
        let mut count = 1;
        let mut layout = match first.seed.shape {
            Shape::Omni => DataBarLayout::OmnidirectionalOrTruncated,
            Shape::Limited => DataBarLayout::Limited,
            Shape::OmniTop | Shape::OmniBottom => {
                let below = first.seed.shape == Shape::OmniTop;
                let expected = if below { Shape::OmniBottom } else { Shape::OmniTop };
                let next = neighbour(measure, image, first, below, Some(expected), &mut self.runs, deadline)?;
                if below { outlines[1] = next; }
                else { outlines[0] = next; outlines[1] = first; }
                count = 2;
                DataBarLayout::StackedUnspecified
            }
            Shape::Expanded { .. } => {
                count = self.expanded_rows(measure, image, &mut outlines, deadline)?;
                if count == 1 { DataBarLayout::Expanded } else { DataBarLayout::ExpandedStacked }
            }
        };
        if !layout.matches(subtypes) { return None; }

        let mut data = [RowFit::default(); ROWS];
        let mut gaps = [0; ROWS - 1];
        let first = outlines[0];
        let last = outlines[count - 1];
        let width = first.seed.shape.width();
        let contrast = outlines[..count].iter().map(|row| row.contrast).fold(first.contrast, f64::min);
        let reference_side = first.side(0.);
        for (r, &outline) in data[..count].iter_mut().zip(&outlines[..count]) {
            *r = outline.grid(deadline)?;
            // Rows have different seed heights. Compare their observed side
            // positions relative to the same sloped reference, not absolute
            // x coordinates measured on different cross-sections.
            r.left -= reference_side.at(outline.seed.y);
        }
        for i in 0..count - 1 {
            let above = outlines[i];
            let below = outlines[i + 1];
            let mid = above.nominal(width.min(below.seed.shape.width()) as f64 * 0.5, below.seed.y);
            let gap = (below.top.at(mid) - above.bottom.at(mid)) / data[i].pitch;
            gaps[i] = if layout != DataBarLayout::StackedUnspecified || gap >= 1.9 { 3 } else { 1 };
        }
        self.observe(image, &data[..count], &gaps[..count - 1], contrast, deadline)?;
        if count > 1 {
            let (bank, contact) = separator_views(&self.strips, &gaps, width);
            let rows = row_views(&data, &self.marks, &[], 0);
            // Geometry must survive a bad checksum, but not a missing or
            // incompatible physical separator/row progression.
            layout = rows::structural_layout(&rows[..count], &gap_views(&bank, &contact, &gaps)[..count - 1])?;
            if !layout.matches(subtypes) { return None; }
        }

        let (left, right) = envelope_sides(&outlines[..count], width as f64)?;
        let mut bottom = last.bottom;
        if last.seed.shape.width() * 2 < width {
            // A narrow terminal row provides its own height, but its noisy
            // orientation must not be magnified into a wide far corner.
            let prior = outlines[count - 2].bottom;
            let x = last.center();
            bottom = Line { x, y: bottom.at(x), slope: prior.slope };
        }
        let (mut map, physical) = grid(first.seed, left, right, first.top, bottom, deadline)?;
        let pitch = physical / width as f64;
        let dy = (map[1] - map[2] * map[7]).hypot(map[4] - map[5] * map[7]);
        let height = dy / pitch;
        if !(height.is_finite() && height >= 0.65) { return None; }
        for i in [1, 4, 7] { map[i] /= height; }
        let min_x = data[..count].iter().map(|r| r.dark[0]).fold(f64::INFINITY, f64::min);
        let max_x = data[..count].iter().map(|r| r.dark[1]).fold(0., f64::max);
        let error = outlines[..count].iter().map(|r| r.error).sum::<f64>() / count as f64;
        if perf_counter() >= deadline { return None; }
        self.marks[0][width..].fill(2);
        Some(Fit { map, bounds: [min_x, 0., max_x, height], first_row: self.marks[0], width,
            layout, contrast, error, threshold: first.seed.threshold, rows: data, gaps, count })
    }

    fn expanded_rows(
        &mut self, measure: &mut measure::Scratch, image: MatrixImage<'_>, outlines: &mut [Outline; ROWS],
        deadline: f64,
    ) -> Option<usize> {
        let first = outlines[0];
        let spec = expanded_spec(first.seed.shape)?;
        let columns = spec.blocks;
        let mut blocks = [expanded::Block::EMPTY; ROWS];
        let mut used = spec.blocks;
        let mut count = 1;
        measure_blocks(image, first, spec, false, &mut self.runs, &mut blocks[..used], deadline)?;
        let declared = 3 + usize::from(blocks[0].left.value) / 211;
        let announced = (declared + 2) / 2;
        let mut short = spec.short;
        loop {
            if perf_counter() >= deadline || !finder_prefix(&blocks[..used]) { return None; }
            let complete = expanded::finder_sequence(used).is_some_and(|sequence| {
                sequence.iter().zip(&blocks[..used]).all(|(&f, block)| f == block.finder)
            });
            let expects_more = announced > used && expanded::finder_sequence(announced).is_some_and(|sequence| {
                sequence.iter().zip(&blocks[..used]).all(|(&f, block)| f == block.finder)
            });
            if short || used == ROWS || (complete && !expects_more && announced == used) {
                return complete.then_some(count);
            }
            let Some(next) = neighbour(measure, image, outlines[count - 1], true, None, &mut self.runs, deadline) else {
                return (complete && !expects_more).then_some(count);
            };
            let terminal = expanded_spec(next.seed.shape)?;
            if terminal.blocks > columns || used + terminal.blocks > ROWS { return None; }
            let even = count & 1 == 1;
            let special = even && terminal.blocks < columns && columns % 2 == 0 && terminal.blocks % 2 == 1;
            if terminal.special != special
                || (next.seed.shape.leading_modules() == 0) != (even && !special)
            { return None; }
            let rtl = even && columns % 2 == 0 && !special;
            measure_blocks(image, next, terminal, rtl, &mut self.runs, &mut blocks[used..used + terminal.blocks], deadline)?;
            outlines[count] = next;
            used += terminal.blocks;
            count += 1;
            short = terminal.short || terminal.blocks < columns;
        }
    }

    fn observe(
        &mut self, image: MatrixImage<'_>, data: &[RowFit], gaps: &[u8], contrast: f64, deadline: f64,
    ) -> Option<()> {
        for (row, dst) in data.iter().zip(&mut self.marks) {
            for (x, bit) in dst[..row.width].iter_mut().enumerate() {
                if x % 32 == 0 && perf_counter() >= deadline { return None; }
                *bit = mark(image, project(&row.map, x as f64 + 0.5, 0.5), row.threshold, contrast);
            }
        }
        for (i, &n) in gaps.iter().enumerate() {
            let (above, below) = (&data[i], &data[i + 1]);
            let threshold = (above.threshold + below.threshold) * 0.5;
            let join = Separator::new(above, below);
            let phase = if n == 1 { &[0.5][..] } else { &[1. / 6., 0.5, 5. / 6.][..] };
            for x in 0..data[0].width {
                if x % 16 == 0 && perf_counter() >= deadline { return None; }
                let (a, b) = join.edges(x as f64 + 0.5);
                for (strip, &t) in self.strips[i].iter_mut().zip(phase) {
                    strip[x] = mark(image, [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])], threshold, contrast);
                }
            }
        }
        Some(())
    }

    pub(super) fn decode(&mut self, image: MatrixImage<'_>, fit: &Fit,
        subtypes: DataBarSubtypeSet, deadline: f64) -> Option<Assembly> {
        if !fit.layout.matches(subtypes) || perf_counter() >= deadline { return None; }
        let data = &fit.rows[..fit.count];
        let count = data.iter().map(scan_count).min()?;
        if count < 2 { return None; }
        for (row, bank) in data.iter().zip(self.profiles.iter_mut()) {
            let margin = scan_margin(row);
            for (i, dst) in bank[..count].iter_mut().enumerate() {
                if perf_counter() >= deadline { return None; }
                let frac = margin + (1. - 2. * margin) * i as f64 / (count - 1) as f64;
                dst.y = row.top + (row.bottom - row.top) * frac;
                dst.count = sample_profile(image, row, frac, deadline, &mut dst.values).unwrap_or(0);
            }
        }
        if fit.count == 1 {
            return rows::consensus(fit.layout, 1, count, deadline, |i| {
                let profile = &self.profiles[0][i];
                let runs = &profile.values[..profile.count];
                match fit.layout {
                    DataBarLayout::OmnidirectionalOrTruncated => fixed::omni(runs).map(PrimaryMessage::Fixed),
                    DataBarLayout::Limited => fixed::limited(runs).map(PrimaryMessage::Fixed),
                    DataBarLayout::Expanded => expanded::single_row(runs).map(PrimaryMessage::Expanded),
                    _ => None,
                }
            });
        }
        self.observe(image, data, &fit.gaps[..fit.count - 1], fit.contrast, deadline)?;
        let profiles: [[Profile<'_>; SCANS]; ROWS] = std::array::from_fn(|r| std::array::from_fn(|i| {
            let profile = &self.profiles[r][i];
            Profile { y: profile.y, runs: &profile.values[..profile.count], reverse: false }
        }));
        let rows = row_views(&fit.rows, &self.marks, &profiles, count);
        let (bank, contact) = separator_views(&self.strips, &fit.gaps, fit.width);
        let gaps = gap_views(&bank, &contact, &fit.gaps);
        rows::assemble(&rows[..fit.count], &gaps[..fit.count - 1], deadline)
            .filter(|assembly| assembly.layout.matches(subtypes))
    }
}

fn dark_modules(shape: Shape) -> [f64; 2] {
    [shape.leading_modules() as f64, (shape.width() - shape.trailing_modules()) as f64]
}

fn point(seed: Seed, x: f64, y: f64) -> [f64; 2] {
    [seed.u[0] * x + seed.v[0] * y, seed.u[1] * x + seed.v[1] * y]
}

fn dot(a: [f64; 2], b: [f64; 2]) -> f64 { a[0] * b[0] + a[1] * b[1] }

fn gray(image: MatrixImage<'_>, seed: Seed, x: f64, y: f64) -> Option<f64> {
    let [x, y] = point(seed, x, y);
    luminance(image, x, y)
}

fn crossing(a: [f64; 2], b: [f64; 2], threshold: f64) -> f64 {
    a[0] + (b[0] - a[0]) * ((threshold - a[1]) / (b[1] - a[1])).clamp(0., 1.)
}

fn edge_x(image: MatrixImage<'_>, seed: Seed, y: f64, predicted: f64, radius: f64, entering: bool) -> Option<f64> {
    let samples = (radius * 2. / (seed.pitch * 0.35).clamp(0.22, 0.75)).ceil() as usize;
    let mut last: Option<[f64; 2]> = None;
    let mut best: Option<f64> = None;
    for i in 0..=samples {
        let x = predicted + radius * (2. * i as f64 / samples as f64 - 1.);
        let next = gray(image, seed, x, y).map(|v| [x, v]);
        if let (Some(a), Some(b)) = (last, next) {
            if (a[1] < seed.threshold) != entering && (b[1] < seed.threshold) == entering {
                let edge = crossing(a, b, seed.threshold);
                if best.is_none_or(|previous| (edge - predicted).abs() < (previous - predicted).abs()) {
                    best = Some(edge);
                }
            }
        }
        last = next;
    }
    best
}

#[derive(Clone, Copy)]
struct Bar { center: f64, width: f64 }

/// Follow a real dark bar towards paper. Small sideways adjustments are
/// allowed only when both of its edges still bound the same local dark run.
fn tip(image: MatrixImage<'_>, seed: Seed, bar: Bar, sign: f64, deadline: f64) -> Option<[f64; 2]> {
    let mut x = bar.center;
    let mut y = seed.y;
    let mut previous = gray(image, seed, x, y)?;
    if previous >= seed.threshold { return None; }
    let step = (seed.pitch * 0.64).clamp(0.48, 5.);
    let half = 0.5 * bar.width;
    let imbalance = (seed.threshold - previous).max(10.) * 0.30;
    let radius = (step * 0.45 + 0.32).min(seed.pitch * 0.7);
    let max = (image.width as f64).hypot(image.height as f64);
    let mut shear: f64 = 0.;
    for i in 0..(max / step).ceil() as usize {
        if i % 16 == 0 && perf_counter() >= deadline { return None; }
        let next_y = y + sign * step;
        let predicted = x + (next_y - y) * shear;
        let value = gray(image, seed, predicted, next_y)?;
        let l = gray(image, seed, predicted - half, next_y)?;
        let r = gray(image, seed, predicted + half, next_y)?;
        let mut next_x = predicted;
        let mut current = value;
        if (l - r).abs() > imbalance {
            let left = edge_x(image, seed, next_y, predicted - half, radius, true);
            let right = edge_x(image, seed, next_y, predicted + half, radius, false);
            if let (Some(left), Some(right)) = (left, right) {
                if (0.65 * bar.width..=1.45 * bar.width).contains(&(right - left)) {
                    next_x = (left + right) * 0.5;
                    current = gray(image, seed, next_x, next_y)?;
                    shear = (0.67 * shear + 0.33 * (next_x - x) / (next_y - y)).clamp(-0.4, 0.4);
                }
            }
        }
        if current >= seed.threshold {
            let mut inside = [0., previous];
            let mut outside = [1., current];
            for _ in 0..3 {
                let t = (inside[0] + outside[0]) * 0.5;
                let value = gray(image, seed, x + (next_x - x) * t, y + (next_y - y) * t)?;
                if value < seed.threshold { inside = [t, value]; } else { outside = [t, value]; }
            }
            let frac = crossing(inside, outside, seed.threshold);
            return Some([x + (next_x - x) * frac, y + (next_y - y) * frac]);
        }
        (x, y, previous) = (next_x, next_y, current);
    }
    None
}

/// Robust endpoint line: a bar that happens to continue into the separator
/// is still useful for side tracking, but does not define the body boundary.
fn tip_line(points: &[[f64; 2]], pitch: f64, span: f64) -> Option<(Line, f64)> {
    let tolerance = (pitch * 0.32).max(0.60);
    let mut best: Option<(Line, usize, f64)> = None;
    for (i, &a) in points.iter().enumerate() {
        for &b in &points[i + 1..] {
            if (b[0] - a[0]).abs() < span * 0.25 { continue; }
            let slope = (b[1] - a[1]) / (b[0] - a[0]);
            if slope.abs() > 0.30 { continue; }
            let line = Line { x: a[0], y: a[1], slope };
            let (mut n, mut e) = (0, 0.);
            for &[x, y] in points {
                let distance = (y - line.at(x)).abs();
                if distance <= tolerance { n += 1; e += distance; }
            }
            if best.is_none_or(|(_, count, err)| n > count || (n == count && e < err)) {
                best = Some((line, n, e));
            }
        }
    }
    let (reference, n, e) = best?;
    if n < 4 || n * 2 < points.len() { return None; }
    let mut fit = Regression::default();
    let (mut left, mut right) = (f64::INFINITY, f64::NEG_INFINITY);
    for &[x, y] in points {
        if (y - reference.at(x)).abs() <= tolerance {
            left = left.min(x);
            right = right.max(x);
            fit.push(x, y);
        }
    }
    if right - left < 0.50 * span { return None; }
    Some((fit.line()?, e / n as f64 / pitch))
}

#[derive(Default)]
struct Regression { n: f64, mean: [f64; 2], xx: f64, xy: f64 }

impl Regression {
    fn push(&mut self, x: f64, y: f64) {
        self.n += 1.;
        let dx = x - self.mean[0];
        self.mean[0] += dx / self.n;
        self.mean[1] += (y - self.mean[1]) / self.n;
        self.xx += dx * (x - self.mean[0]);
        self.xy += dx * (y - self.mean[1]);
    }

    fn line(&self) -> Option<Line> {
        (self.xx > 0.01).then_some(Line { x: self.mean[0], y: self.mean[1], slope: self.xy / self.xx })
    }
}

fn side_line(
    image: MatrixImage<'_>, seed: Seed, x: f64, shear: f64, top: Line, bottom: Line, entering: bool, deadline: f64,
) -> Option<Line> {
    let limit = |line: Line| intersection(Line { x: seed.y, y: x, slope: shear }, line)[1];
    let (a, b) = (limit(top), limit(bottom));
    let mut fit = Regression::default();
    for frac in [0.18, 0.34, 0.5, 0.66, 0.82] {
        if perf_counter() >= deadline { return None; }
        let y = a + (b - a) * frac;
        let predicted = x + (y - seed.y) * shear;
        if let Some(edge) = edge_x(image, seed, y, predicted, (seed.pitch * 0.63).max(0.6), entering) {
            fit.push(y, edge);
        }
    }
    let line = fit.line()?;
    (fit.n >= 3. && line.slope.abs() <= 0.45).then_some(line)
}

fn spread(shears: &[[f64; 2]], at: f64) -> f64 {
    let mut nearest = [f64::INFINITY; 3];
    let mut values = [0.; 3];
    for &[x, slope] in shears {
        let distance = (x - at).abs();
        if let Some(i) = nearest.iter().position(|&old| distance < old) {
            for j in (i + 1..3).rev() { nearest[j] = nearest[j - 1]; values[j] = values[j - 1]; }
            nearest[i] = distance;
            values[i] = slope;
        }
    }
    values.sort_by(f64::total_cmp);
    values[1]
}

fn trace(image: MatrixImage<'_>, seed: Seed, runs: &mut [f64], deadline: f64) -> Option<Outline> {
    if perf_counter() >= deadline { return None; }
    let [start, end] = dark_modules(seed.shape);
    let start = seed.left + start * seed.pitch;
    let end = seed.left + end * seed.pitch;
    let radius = (seed.pitch * 0.75).max(0.55);
    let start = edge_x(image, seed, seed.y, start, radius, true)?;
    if perf_counter() >= deadline { return None; }
    let end = edge_x(image, seed, seed.y, end, radius, false)?;
    let span = end - start;
    if !(span >= 36. * seed.pitch) { return None; }
    let n = measure::sample_runs(image, seed.u, seed.y, [start, end], seed.pitch, seed.threshold, deadline, runs)?;
    let mut bars = [Bar { center: 0., width: 0. }; TIPS];
    let mut x = start;
    let (mut dark, mut light) = (255.0_f64, 0.0_f64);
    for (i, &width) in runs[..n].iter().enumerate() {
        if i % 32 == 0 && perf_counter() >= deadline { return None; }
        let center = x + width * 0.5;
        if let Some(g) = gray(image, seed, center, seed.y) {
            if i & 1 == 0 {
                dark = dark.min(g);
                let bin = (((center - start) * TIPS as f64 / span) as usize).min(TIPS - 1);
                if width > bars[bin].width { bars[bin] = Bar { center, width }; }
            } else { light = light.max(g); }
        }
        x += width;
    }
    if light - dark < 12. { return None; }
    let (mut top, mut bottom, mut shears) = ([[0.; 2]; TIPS], [[0.; 2]; TIPS], [[0.; 2]; TIPS]);
    let (mut t, mut b, mut s) = (0, 0, 0);
    for bar in bars.into_iter().filter(|bar| bar.width >= seed.pitch * 0.58) {
        if perf_counter() >= deadline { return None; }
        let a = tip(image, seed, bar, -1., deadline);
        if perf_counter() >= deadline { return None; }
        let z = tip(image, seed, bar, 1., deadline);
        if let Some(p) = a { top[t] = p; t += 1; }
        if let Some(p) = z { bottom[b] = p; b += 1; }
        if let (Some(a), Some(z)) = (a, z) {
            let slope = (z[0] - a[0]) / (z[1] - a[1]);
            if slope.abs() <= 0.45 { shears[s] = [bar.center, slope]; s += 1; }
        }
    }
    let (top, te) = tip_line(&top[..t], seed.pitch, span)?;
    let (bottom, be) = tip_line(&bottom[..b], seed.pitch, span)?;
    if (top.slope - bottom.slope).abs() > 0.13
        || [start, end].into_iter().any(|x| bottom.at(x) - top.at(x) < seed.pitch * 0.9)
    { return None; }
    let left = side_line(image, seed, start, spread(&shears[..s], start), top, bottom, true, deadline)?;
    let right = side_line(image, seed, end, spread(&shears[..s], end), top, bottom, false, deadline)?;
    let edge_error = ((left.at(seed.y) - start).abs() + (right.at(seed.y) - end).abs()) / seed.pitch;
    Some(Outline { top, bottom, left, right, error: te + be + edge_error * 0.5, contrast: light - dark, seed })
}

fn neighbour(
    measure: &mut measure::Scratch, image: MatrixImage<'_>, previous: Outline, below: bool,
    fixed: Option<Shape>, runs: &mut [f64], deadline: f64,
) -> Option<Outline> {
    let direction = if below { 1. } else { -1. };
    let edge = if below { previous.bottom } else { previous.top };
    let offsets = if fixed.is_some() { [3.4, 4.4, 2.2, 5.4, 1.6, 6.6] }
        else { [4.5, 5.5, 3.7, 6.5, 2.8, 7.5] };
    let seed = previous.seed;
    let expected_shape = fixed.map_or(NearShape::ExpandedRow, NearShape::Exact);
    for offset in offsets {
        if perf_counter() >= deadline { return None; }
        let y = edge.at(previous.center()) + direction * offset * seed.pitch;
        let expected = Seed { left: previous.nominal(0., y), y, ..seed };
        let Some(found) = measure.measure_near(image, expected, y, expected_shape, deadline) else { continue };
        if (found.left - expected.left).abs() > 2. * seed.pitch
            || !(0.76..=1.30).contains(&(found.pitch / seed.pitch))
        { continue; }
        let Some(next) = trace(image, found, runs, deadline) else { continue };
        let facing = if below { next.top } else { next.bottom };
        if (facing.slope - edge.slope).abs() > 0.115 { continue; }
        let x0 = next.nominal(0., y);
        let span = found.shape.width().min(seed.shape.width()) as f64 * seed.pitch;
        if [0.12, 0.5, 0.88].into_iter().all(|f| {
            let x = x0 + f * span;
            (0.20..=5.0).contains(&(direction * (facing.at(x) - edge.at(x)) / seed.pitch))
        }) { return Some(next); }
    }
    None
}

#[derive(Clone, Copy)]
struct ExpandedSpec { blocks: usize, short: bool, special: bool }

fn expanded_spec(shape: Shape) -> Option<ExpandedSpec> {
    if !matches!(shape, Shape::Expanded { .. }) { return None; }
    let width = shape.width();
    let (short, special) = match width % 49 {
        4 => (false, false), 5 => (false, true), 36 => (true, false), 37 => (true, true), _ => return None,
    };
    let blocks = (width + 17 * usize::from(short) - 4 - usize::from(special)) / 49;
    ((1..=ROWS).contains(&blocks)).then_some(ExpandedSpec { blocks, short, special })
}

fn measure_blocks(
    image: MatrixImage<'_>, row: Outline, spec: ExpandedSpec, rtl: bool, runs: &mut [f64],
    out: &mut [expanded::Block], deadline: f64,
) -> Option<()> {
    let geo = row.grid(deadline)?;
    let count = sample_profile(image, &geo, 0.5, deadline, runs)?;
    let start = 1 + usize::from(geo.dark[0] == 0.);
    let end = count.checked_sub(1 + usize::from(geo.dark[1] == geo.width as f64))?;
    let inner = runs.get_mut(start..end)?;
    if inner.len() != 21 * spec.blocks - 8 * usize::from(spec.short) { return None; }
    if rtl { inner.reverse(); }
    expanded::measure_blocks(inner, geo.pitch, out)
}

fn finder_prefix(blocks: &[expanded::Block]) -> bool {
    (blocks.len().max(2)..=ROWS).any(|n| expanded::finder_sequence(n).is_some_and(|sequence| {
        sequence.iter().zip(blocks).all(|(&f, block)| f == block.finder)
    }))
}

fn intersection(side: Line, tip: Line) -> [f64; 2] {
    let x = (side.y + (tip.y - side.x - tip.slope * tip.x) * side.slope) / (1. - side.slope * tip.slope);
    [x, tip.at(x)]
}

fn grid(seed: Seed, left: Line, right: Line, top: Line, bottom: Line, deadline: f64) -> Option<([f64; 9], f64)> {
    let a = intersection(left, top);
    let b = intersection(right, top);
    let c = intersection(right, bottom);
    let d = intersection(left, bottom);
    if !(a[0] < b[0] && d[0] < c[0] && a[1] < d[1] && b[1] < c[1]) { return None; }
    let mut quad = [0.; 8];
    for (dst, [x, y]) in quad.chunks_exact_mut(2).zip([a, b, c, d]) {
        dst.copy_from_slice(&point(seed, x, y));
    }
    let width = (b[0] - a[0]).hypot(b[1] - a[1]);
    let mut map = [0.; 9];
    // The caller's row/frame width is applied to the first map column.
    let columns = seed.shape.width() as f64;
    quad_homography(&quad, columns, 1., &mut map, deadline).then_some((map, width))
}

fn envelope_sides(rows: &[Outline], width: f64) -> Option<(Line, Line)> {
    if rows.len() == 1 { return Some((rows[0].side(0.), rows[0].side(width))); }
    let (mut l, mut r) = (Regression::default(), Regression::default());
    for row in rows {
        let x = row.center();
        let (top, bottom) = (row.top.at(x), row.bottom.at(x));
        for frac in [0.24, 0.76] {
            let y = top + (bottom - top) * frac;
            l.push(y, row.nominal(0., y));
            if row.seed.shape.width() as f64 == width { r.push(y, row.nominal(width, y)); }
        }
    }
    let mut left = l.line()?;
    let mut right = r.line()?;
    // Keep the extrapolated shared sides attached to the observed first
    // row top: it also anchors the separator of a possible upper component.
    let first = &rows[0];
    for (side, module) in [(&mut left, 0.), (&mut right, width)] {
        let [x, y] = intersection(first.side(module), first.top);
        *side = Line { x: y, y: x, slope: side.slope };
    }
    Some((left, right))
}

fn project(map: &[f64; 9], x: f64, y: f64) -> [f64; 2] {
    let w = map[6] * x + map[7] * y + map[8];
    [(map[0] * x + map[1] * y + map[2]) / w, (map[3] * x + map[4] * y + map[5]) / w]
}

fn mark(image: MatrixImage<'_>, [x, y]: [f64; 2], threshold: f64, contrast: f64) -> u8 {
    match luminance(image, x, y) {
        Some(v) if (v - threshold).abs() > contrast * 0.06 => u8::from(v < threshold),
        _ => 2,
    }
}

fn scan_margin(row: &RowFit) -> f64 {
    (0.65 / (row.bottom - row.top)).clamp(0.15, 0.35)
}

fn scan_count(row: &RowFit) -> usize {
    let inside = (row.bottom - row.top) * (1. - 2. * scan_margin(row));
    ((inside / (row.pitch * 0.60).max(1.05)) as usize + 1).min(SCANS)
}

fn sample_profile(
    image: MatrixImage<'_>, row: &RowFit, frac: f64, deadline: f64, out: &mut [f64],
) -> Option<usize> {
    if perf_counter() >= deadline { return None; }
    let [lo, hi] = row.dark;
    let a = project(&row.map, lo, frac);
    let b = project(&row.map, hi, frac);
    let length = (b[0] - a[0]).hypot(b[1] - a[1]);
    if !(length > 0. && length.is_finite()) { return None; }
    let u = [(b[0] - a[0]) / length, (b[1] - a[1]) / length];
    let start = dot(a, u);
    let n = measure::sample_runs(image, u, dot(a, [-u[1], u[0]]), [start, start + length],
        length / (hi - lo), row.threshold, deadline, out)?;
    // Undo 1-D projective foreshortening using the measured transition
    // distances, not the thresholded module-centre bits or inferred widths.
    let wa = row.map[6] * lo + row.map[7] * frac + row.map[8];
    let wb = row.map[6] * hi + row.map[7] * frac + row.map[8];
    let total = out[..n].iter().sum::<f64>();
    let (mut distance, mut previous) = (0., 0.);
    for width in &mut out[..n] {
        distance += *width / total;
        let at = distance * wa / (wb + (wa - wb) * distance);
        *width = (at - previous) * (hi - lo) * row.pitch;
        previous = at;
    }
    (perf_counter() < deadline).then_some(n)
}

fn row_views<'a>(
    rows: &[RowFit; ROWS], marks: &'a [[u8; WIDTH]; ROWS], profiles: &'a [[Profile<'a>; SCANS]], count: usize,
) -> [Row<'a>; ROWS] {
    std::array::from_fn(|i| {
        let r = rows[i];
        Row { left: r.left, top: r.top, bottom: r.bottom, pitch: r.pitch, slope: r.slope,
            bits: &marks[i][..r.width], profiles: profiles.get(i).map_or(&[], |bank| &bank[..count]) }
    })
}

fn separator_views<'a>(
    strips: &'a [[[u8; WIDTH]; 3]; ROWS - 1], shape: &[u8; ROWS - 1], width: usize,
) -> ([[&'a [u8]; 3]; ROWS - 1], [bool; ROWS - 1]) {
    let bank = std::array::from_fn(|i| std::array::from_fn(|j| &strips[i][j][..width]));
    let contact = std::array::from_fn(|i| {
        bank[i][..shape[i] as usize].iter().any(|strip| {
            strip.chunks(width.div_ceil(4)).filter(|part| part.iter().filter(|&&v| v == 1).count() >= 2).count() >= 3
        })
    });
    (bank, contact)
}

fn gap_views<'a>(
    bank: &'a [[&'a [u8]; 3]; ROWS - 1], contact: &[bool; ROWS - 1], shape: &[u8; ROWS - 1],
) -> [Gap<'a>; ROWS - 1] {
    std::array::from_fn(|i| Gap { strips: &bank[i][..shape[i] as usize], contact: contact[i] })
}

#[cfg(test)]
mod tests {
    use super::*;
    use super::super::{Decoder, Frontend, Progress};
    use crate::DataBarSubtype;
    use crate::algorithm::BarryGray;

    // Actual writer runs for 01234567890128, excluding the leading guard.
    const OMNI: [u8; 45] = [
        1, 1, 1, 3, 1, 3, 1, 5, 1, 1, 3, 9, 1, 1, 3, 1, 3, 2, 3, 1, 1, 1, 1, 2, 2, 1, 3, 1,
        3, 2, 1, 1, 7, 3, 3, 3, 2, 1, 1, 2, 2, 2, 3, 1, 1,
    ];
    const STACKED: [u128; 3] = [0x144417005dcea, 0x2aae8aeaa650, 0x29bb97f1c699d];
    const OFFSET: f64 = 16.;
    const PITCH: f64 = 3.;

    fn packed(runs: &[u8]) -> u128 {
        let mut bits = 0;
        for (i, &width) in runs.iter().enumerate() {
            bits <<= width;
            if i % 2 == 0 { bits |= (1 << width) - 1; }
        }
        bits
    }

    struct Scene {
        pixels: Vec<u8>,
        width: i64,
        height: i64,
    }

    impl Scene {
        fn draw(modules: usize, rows: &[(u128, f64)], shear: [f64; 2]) -> Self {
            let total = rows.iter().map(|&(_, h)| h).sum::<f64>();
            let width = (2. * OFFSET + modules as f64 * PITCH + total * shear[0].abs()).ceil() as i64;
            let height = (2. * OFFSET + total + modules as f64 * PITCH * shear[1].abs()).ceil() as i64;
            let mut pixels = vec![236; (width * height) as usize];
            for y in 0..height {
                for x in 0..width {
                    let dx = x as f64 + 0.5 - OFFSET;
                    let dy = y as f64 + 0.5 - OFFSET;
                    let d = 1. - shear[0] * shear[1];
                    let u = (dx - shear[0] * dy) / d / PITCH;
                    let mut v = (dy - shear[1] * dx) / d;
                    if !(0.0..modules as f64).contains(&u) || v < 0. { continue; }
                    for &(bits, h) in rows {
                        if v < h {
                            if (bits >> (modules - 1 - u as usize)) & 1 != 0 {
                                pixels[(y * width + x) as usize] = 20;
                            }
                            break;
                        }
                        v -= h;
                    }
                }
            }
            Self { pixels, width, height }
        }

        fn image(&self) -> MatrixImage<'_> {
            MatrixImage { pixels: BarryGray::new(&self.pixels), width: self.width,
                height: self.height, stride: self.width }
        }
    }

    fn seed(shape: Shape, left: f64, y: f64) -> Seed {
        Seed { u: [1., 0.], v: [0., 1.], y, left, pitch: PITCH, shape, threshold: 128. }
    }

    fn only(subtype: DataBarSubtype) -> DataBarSubtypeSet { DataBarSubtypeSet::EMPTY.with(subtype) }

    #[test]
    fn databar_fit_tracks_observed_height_without_checksum_admission() {
        let mut measure = measure::Scratch::new();
        let mut scratch = Scratch::new();
        let mut invalid = OMNI;
        invalid[9..14].copy_from_slice(&[3, 5, 5, 1, 1]);
        for (runs, height, should_decode) in [(OMNI, 39., true), (OMNI, 99., true), (invalid, 99., false)] {
            let scene = Scene::draw(96, &[(packed(&runs), height)], [0., 0.]);
            let image = scene.image();
            for selected in [only(DataBarSubtype::Omnidirectional), only(DataBarSubtype::Truncated)] {
                let fit = scratch.fit(&mut measure, image, seed(Shape::Omni, OFFSET, OFFSET + height / 2.),
                    selected, f64::INFINITY).unwrap();
                assert_eq!(fit.layout, DataBarLayout::OmnidirectionalOrTruncated);
                assert_eq!(fit.bounds[0], 1.);
                assert!((fit.bounds[3] * PITCH - height).abs() < 0.5);
                let result = scratch.decode(image, &fit, selected, f64::INFINITY);
                assert_eq!(result.is_some(), should_decode);
                if let Some(result) = result {
                    assert_eq!(result.layout, DataBarLayout::OmnidirectionalOrTruncated);
                    assert_eq!(result.message.text(), b"0101234567890128");
                    assert!((2..=result.scanlines).contains(&result.votes));
                }
            }
        }
        let scene = Scene::draw(96, &[(packed(&OMNI), 39.)], [0.09, 0.025]);
        let fit = scratch.fit(&mut measure, scene.image(), seed(Shape::Omni, OFFSET + 2., OFFSET + 23.),
            DataBarSubtypeSet::ALL, f64::INFINITY).unwrap();
        let top = project(&fit.map, 1., 0.);
        let far = project(&fit.map, 96., 0.);
        assert!((top[1] - OFFSET).abs() < 1.2);
        assert!((far[1] - OFFSET - 96. * PITCH * 0.025).abs() < 1.2);
    }

    #[test]
    fn databar_fit_requires_the_observed_stacked_join() {
        let mut measure = measure::Scratch::new();
        let mut scratch = Scratch::new();
        let seed = seed(Shape::OmniTop, OFFSET, OFFSET + 7.);
        let stacked = only(DataBarSubtype::Stacked);
        let stacked_omni = only(DataBarSubtype::StackedOmnidirectional);
        for (separator, bottom, accepted) in [(STACKED[1], STACKED[2], true), (0, STACKED[2], false), (0, 0, false)] {
            let scene = Scene::draw(50, &[(STACKED[0], 15.), (separator, 3.), (bottom, 21.)], [0., 0.]);
            let image = scene.image();
            let found = scratch.fit(&mut measure, image, seed, stacked, f64::INFINITY);
            assert_eq!(found.is_some(), accepted);
            if let Some(found) = found {
                assert!(scratch.decode(image, &found, stacked_omni, f64::INFINITY).is_none());
                let result = scratch.decode(image, &found, stacked, f64::INFINITY).unwrap();
                assert_eq!(result.layout, DataBarLayout::Stacked);
                assert_eq!(result.rows, 2);
                assert_eq!(result.message.text(), b"0101234567890128");
            }
            assert!(scratch.fit(&mut measure, image, seed, stacked_omni, f64::INFINITY).is_none());
        }
    }

    #[test]
    fn databar_decode_registers_sheared_stacked_rows_to_one_side() {
        // Independent Zint Stacked Omnidirectional bank, with 33X data rows
        // and three 1X separator strips. The initial ray crosses high in the
        // top row; the next row's ray is more than 2.5X farther right.
        let scene = Scene::draw(50, &[(STACKED[0], 99.), (0x3bbe8aaa2310, 3.),
            (0x155555555550, 3.), (0x244680a39660, 3.), (STACKED[2], 99.)], [0.125, 0.]);
        let image = scene.image();
        let mut measure = measure::Scratch::new();
        let mut scratch = Scratch::new();
        let start = seed(Shape::OmniTop, OFFSET + 1.5, OFFSET + 12.);
        let selected = only(DataBarSubtype::StackedOmnidirectional);
        assert!(scratch.fit(&mut measure, image, start, only(DataBarSubtype::Stacked), f64::INFINITY).is_none());
        let fit = scratch.fit(&mut measure, image, start, selected, f64::INFINITY).unwrap();
        let result = scratch.decode(image, &fit, selected, f64::INFINITY).unwrap();
        assert_eq!(result.layout, DataBarLayout::StackedOmnidirectional);
        assert_eq!(result.rows, 2);
        assert_eq!(result.message.text(), b"0101234567890128");
    }

    #[test]
    fn databar_expanded_requires_its_observed_row_count() {
        // Independent two-block Expanded row decoding as "10ABC".
        let runs = [
            1, 2, 2, 3, 1, 6, 1, 1, 1, 1, 8, 4, 1, 1, 1, 3, 1, 7, 1, 1, 2, 1, 1,
            1, 6, 2, 4, 1, 1, 1, 1, 1, 4, 8, 1, 3, 3, 1, 5, 2, 1, 1, 1, 1, 1,
        ];
        let single = [(packed(&runs), 102.)];
        // Two-column Expanded Stacked, with an even short terminal row.
        let stacked = EXPANDED_STACKED;
        let mut measure = measure::Scratch::new();
        let mut scratch = Scratch::new();
        let start = seed(Shape::Expanded { width: 102, leading_light: true, trailing_light: false },
            OFFSET, OFFSET + 50.);
        for (rows, enabled, excluded, layout, expected) in [
            (&single[..], DataBarSubtype::Expanded, DataBarSubtype::ExpandedStacked,
                DataBarLayout::Expanded, &b"10ABC"[..]),
            (&stacked[..], DataBarSubtype::ExpandedStacked, DataBarSubtype::Expanded,
                DataBarLayout::ExpandedStacked, &b"01913112345678973103000123"[..]),
        ] {
            let scene = Scene::draw(102, rows, [0., 0.]);
            let image = scene.image();
            assert!(scratch.fit(&mut measure, image, start, only(excluded), f64::INFINITY).is_none());
            let fit = scratch.fit(&mut measure, image, start, only(enabled), f64::INFINITY).unwrap();
            assert_eq!(fit.layout, layout);
            let result = scratch.decode(image, &fit, only(enabled), f64::INFINITY).unwrap();
            assert_eq!(result.layout, layout);
            assert_eq!(result.message.text(), expected);
        }
    }

    const EXPANDED_STACKED: [(u128, f64); 5] = [
        (0x162c1bfc2f1115b1c2f039c115, 102.), (0x1d3e40290eeea4e3d0a863ee0, 3.),
        (0x1555555555555555555555550, 3.), (0x11ea814bb7e0000000000000, 3.),
        (0x9ee147e14481a000000000000, 102.),
    ];

    #[test]
    fn databar_fragment_merge_leaves_generic_body_beside_short_terminal() {
        use crate::{LocalizationOptions, Scanner, Symbology, SymbologySet};

        let mut scene = Scene::draw(102, &EXPANDED_STACKED, [0., 0.]);
        let width = scene.width as usize;
        // A separate, lower-contrast ordinary body fits alongside the short
        // terminal row, entirely inside the public DataBar envelope.
        let mut left = 205;
        for (i, run) in [3, 2, 4, 5, 3, 3, 2, 4, 5, 3, 2, 4, 3, 2, 3, 3, 3].into_iter().enumerate() {
            let end = left + 2 * run;
            if i % 2 == 0 {
                for y in 152..208 {
                    scene.pixels[y * width + left..y * width + end].fill(104);
                }
            }
            left = end;
        }
        let mut scanner = Scanner::new();
        let options = |symbologies: SymbologySet| LocalizationOptions {
            symbologies: Some(symbologies.into()), ..LocalizationOptions::default()
        };
        let ordinary = SymbologySet::EMPTY.with(Symbology::Code39);
        let localize = |scanner: &mut Scanner, enabled| scanner.find_regions_gray(
            &scene.pixels, width as u32, scene.height as u32, width, options(enabled)).unwrap();
        let independent = localize(&mut scanner, ordinary);
        let neighbor = |region: &&crate::Region| region.left >= 195 && region.top >= 140 && region.right >= 300;
        let observed = independent.regions.iter().find(neighbor).expect("missing measured ordinary neighbor");
        let merged = localize(&mut scanner, ordinary.with(Symbology::Gs1DataBar));
        assert!(merged.regions.iter().any(|region| region.corners == observed.corners));
        assert!(merged.regions.iter().any(|region| region.left < 25 && region.top < 25
            && region.right >= 315 && region.bottom >= 225));
        assert!(!merged.regions.iter().any(|region| region.top < 25 && region.bottom < 125
            && region.left < 195), "claimed top-row fragments leaked into the public list");
    }

    #[test]
    fn databar_subtypes_gate_source_slots_and_decoder_mailbox_on_reuse() {
        let height = 39.;
        let scene = Scene::draw(96, &[(packed(&OMNI), height)], [0., 0.]);
        let image = scene.image();
        let quad = [OFFSET + PITCH, OFFSET, OFFSET + 96. * PITCH, OFFSET,
            OFFSET + 96. * PITCH, OFFSET + height, OFFSET + PITCH, OFFSET + height];
        let mut frontend = Frontend::new();
        let mut decoder = Decoder::new();
        let single_row = only(DataBarSubtype::Truncated);
        let excluded = only(DataBarSubtype::Limited);

        frontend.set_subtypes(excluded);
        // A single bounded quantum includes the horizontal line through the body.
        frontend.advance(image, f64::INFINITY, f64::INFINITY);
        assert_eq!(frontend.count(), 0);
        frontend.set_subtypes(single_row);
        frontend.advance(image, f64::INFINITY, f64::INFINITY);
        assert_eq!(frontend.count(), 1);
        let candidate = frontend.candidate(0);
        decoder.set_options(single_row, true);
        assert!(decoder.decode(image, candidate, f64::INFINITY));
        assert_eq!(decoder.result().unwrap().info.header.layout, DataBarLayout::OmnidirectionalOrTruncated as u8);
        decoder.set_options(excluded, true);
        assert!(!decoder.decode(image, candidate, f64::INFINITY));
        assert!(decoder.result().is_none());
        assert!(!decoder.supplied(image, &quad, f64::INFINITY));
        decoder.set_options(single_row, false);
        assert!(decoder.supplied(image, &quad, f64::INFINITY));
        assert_eq!(decoder.result().unwrap().text(), "0101234567890128");
        frontend.set_subtypes(DataBarSubtypeSet::EMPTY);
        assert_eq!(frontend.advance(image, f64::INFINITY, f64::INFINITY), Progress::Done);
        assert_eq!(frontend.count(), 0);
    }

    #[test]
    fn excluded_databar_neighbor_cannot_consume_the_only_public_slot() {
        use crate::{LocalizationOptions, ScanOptions, Scanner, Symbology, SymbologySelection, SymbologySet};

        let omni = Scene::draw(96, &[(packed(&OMNI), 39.)], [0., 0.]);
        let stack = Scene::draw(50, &[(STACKED[0], 15.), (STACKED[1], 3.), (STACKED[2], 21.)], [0., 0.]);
        let width = (omni.width + 40 + stack.width) as usize;
        let height = omni.height.max(stack.height) as usize;
        let stack_left = omni.width as usize + 40;
        let mut pixels = vec![236; width * height];
        for (scene, left) in [(&omni, 0), (&stack, stack_left)] {
            let columns = scene.width as usize;
            for (target, source) in pixels.chunks_exact_mut(width).zip(scene.pixels.chunks_exact(columns)) {
                target[left..left + columns].copy_from_slice(source);
            }
        }

        let mut scanner = Scanner::new();
        let enabled = SymbologySet::EMPTY.with(Symbology::Gs1DataBar);
        for (subtype, expected, right) in [
            (DataBarSubtype::Stacked, DataBarLayout::Stacked, true),
            (DataBarSubtype::Truncated, DataBarLayout::OmnidirectionalOrTruncated, false),
        ] {
            let symbologies = Some(SymbologySelection { databar_subtypes: only(subtype), ..enabled.into() });
            let result = scanner.scan_gray(&pixels, width as u32, height as u32, width,
                ScanOptions { max_regions: 1, symbologies, ..ScanOptions::default() }).unwrap();
            let [record] = result.barcodes.as_slice() else { panic!("{result:?}") };
            assert_eq!(record.text, "0101234567890128");
            assert_eq!(record.data_bar_info.as_ref().unwrap().layout, expected);
            assert_eq!(record.left as usize >= stack_left, right);
            let localized = scanner.find_regions_gray(&pixels, width as u32, height as u32, width,
                LocalizationOptions { max_regions: 1, symbologies, ..LocalizationOptions::default() }).unwrap();
            let [region] = localized.regions.as_slice() else { panic!("{localized:?}") };
            assert_eq!(region.left as usize >= stack_left, right);
        }
    }
}
