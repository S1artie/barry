// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Original-pixel DataBar row nomination. A seed describes observed geometry,
//! not a verified primary. The scan keeps only a sliding bank of transitions.

use super::super::{expanded, fixed, modules};
use super::super::metadata::DataBarLayout;
use crate::{DataBarSubtypeSet, clock::perf_counter, execution::MatrixImage};

#[derive(Clone, Copy)]
pub(super) struct Seed {
    pub(super) u: [f64; 2],
    pub(super) v: [f64; 2],
    pub(super) y: f64,
    pub(super) left: f64,
    pub(super) pitch: f64,
    pub(super) shape: Shape,
    pub(super) threshold: f64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Shape {
    Omni,
    Limited,
    OmniTop,
    OmniBottom,
    Expanded { width: u16, leading_light: bool, trailing_light: bool },
}

impl Shape {
    pub(super) const fn may_start(self, selected: DataBarSubtypeSet) -> bool {
        use DataBarLayout as Layout;
        match self {
            Self::Omni => Layout::OmnidirectionalOrTruncated.matches(selected),
            Self::Limited => Layout::Limited.matches(selected),
            Self::OmniTop | Self::OmniBottom => Layout::StackedUnspecified.matches(selected),
            Self::Expanded { .. } => self.leading_modules() == 1
                && (Layout::Expanded.matches(selected) || Layout::ExpandedStacked.matches(selected)),
        }
    }

    pub(super) const fn width(self) -> usize {
        match self {
            Self::Omni => 96,
            Self::Limited => 79,
            Self::OmniTop | Self::OmniBottom => 50,
            Self::Expanded { width, .. } => width as usize,
        }
    }

    pub(super) const fn leading_light(self) -> bool {
        match self {
            Self::Omni | Self::Limited | Self::OmniTop => true,
            Self::OmniBottom => false,
            Self::Expanded { leading_light, .. } => leading_light,
        }
    }

    pub(super) const fn trailing_light(self) -> bool {
        match self {
            Self::Limited | Self::OmniTop => true,
            Self::Omni | Self::OmniBottom => false,
            Self::Expanded { trailing_light, .. } => trailing_light,
        }
    }

    pub(super) const fn leading_modules(self) -> usize {
        match self {
            // A special even partial row has a two-module light guard. A
            // left-only terminal block omits seventeen modules from its row.
            Self::Expanded { width, leading_light: true, .. } if matches!(width % 49, 5 | 37) => 2,
            _ => self.leading_light() as usize,
        }
    }

    pub(super) const fn trailing_modules(self) -> usize {
        match self {
            Self::Limited => 5,
            _ => self.trailing_light() as usize,
        }
    }
}

/// Sample a lightly smoothed original-pixel neighbourhood. Fuse the separable
/// three-tap filter and bilinear interpolation to avoid a copy of the frame.
/// The small footprint suppresses pixel noise without joining adjacent bars.
#[inline]
pub(super) fn luminance(image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
    if !(x >= 0. && y >= 0. && x < image.width as f64 && y < image.height as f64) {
        return None;
    }
    let stencil = |p: f64, count: usize| {
        let p = (p - 0.5).clamp(0., (count - 1) as f64);
        let i = p as usize;
        let t = p - i as f64;
        let a = 0.225 * (1. - t);
        let b = 0.225 * t;
        ([i.saturating_sub(1), i, (i + 1).min(count - 1), (i + 2).min(count - 1)],
         [a, b + 0.55 * (1. - t), a + 0.55 * t, b])
    };
    let ([a, b, c, d], [wa, wb, wc, wd]) = stencil(x, image.width as usize);
    let (ys, wy) = stencil(y, image.height as usize);
    let pixels = image.pixels.as_slice();
    let stride = image.stride as usize;
    let mut value = 0.;
    for (y, weight) in ys.into_iter().zip(wy) {
        let offset = y * stride;
        let row = &pixels[offset..offset + image.width as usize];
        value += weight * (wa * f64::from(row[a]) + wb * f64::from(row[b])
            + wc * f64::from(row[c]) + wd * f64::from(row[d]));
    }
    Some(value)
}

#[derive(Clone, Copy)]
struct Ray<'a> {
    image: MatrixImage<'a>,
    u: [f64; 2],
    zero: [f64; 2],
}

impl<'a> Ray<'a> {
    fn new(image: MatrixImage<'a>, u: [f64; 2], y: f64) -> Self {
        Self { image, u, zero: [-u[1] * y, u[0] * y] }
    }

    fn clip(self, mut interval: [f64; 2]) -> Option<[f64; 2]> {
        let size = [self.image.width as f64, self.image.height as f64];
        for (i, &size) in size.iter().enumerate() {
            let high = size - 0.5;
            let origin = self.zero[i];
            let slope = self.u[i];
            if slope == 0.0 {
                if !(0.5..=high).contains(&origin) {
                    return None;
                }
            } else {
                let a = (0.5 - origin) / slope;
                let b = (high - origin) / slope;
                interval[0] = interval[0].max(a.min(b));
                interval[1] = interval[1].min(a.max(b));
            }
        }
        (interval[0].is_finite() && interval[1].is_finite() && interval[1] > interval[0]).then_some(interval)
    }

    #[inline]
    fn sample(self, x: f64) -> Option<Sample> {
        Some(Sample {
            x,
            value: luminance(self.image, self.zero[0] + self.u[0] * x, self.zero[1] + self.u[1] * x)?,
        })
    }
}

#[derive(Clone, Copy)]
struct Sample {
    x: f64,
    value: f64,
}

#[inline]
fn interpolate(a: Sample, b: Sample, level: f64) -> f64 {
    a.x + (b.x - a.x) * (level - a.value) / (b.value - a.value)
}

const STEP: f64 = 0.65;
const MIN_CONTRAST: f64 = 26.0;
const MIN_LEVEL_GAP: f64 = 12.0;
const MIN_PITCH: f64 = 0.95;
const MAX_RUNS: usize = expanded::MAX_BLOCKS * 21 + 4;
const EDGE_CAPACITY: usize = 256;
const _: () = assert!(EDGE_CAPACITY.is_power_of_two() && EDGE_CAPACITY >= MAX_RUNS + 3);

#[derive(Clone, Copy)]
struct Edge {
    x: f64,
    dark: f64,
    light: f64,
}

impl Edge {
    const EMPTY: Self = Self { x: 0.0, dark: 0.0, light: 0.0 };

    fn between(ray: Ray<'_>, mut a: Sample, mut b: Sample, deadline: f64) -> Option<Self> {
        let dark = a.value.min(b.value);
        let light = a.value.max(b.value);
        let level = (dark + light) * 0.5;
        let rising = b.value > a.value;
        // Extrema bracket the edge even if the previous run was much wider
        // than a module. Narrow that bracket before interpolating.
        let mut subdivisions = 0;
        while b.x - a.x > STEP {
            if subdivisions & 7 == 0 && perf_counter() >= deadline {
                return None;
            }
            subdivisions += 1;
            let mid = ray.sample((a.x + b.x) * 0.5)?;
            if (mid.value < level) == rising {
                a = mid;
            } else {
                b = mid;
            }
        }
        Some(Self { x: interpolate(a, b, level), dark, light })
    }
}

/// Hysteresis alternates actual light and dark observations. If paper and
/// background have distinct plateaus on the same luminance slope, use the
/// plateau nearest the ink, not the background-to-paper transition.
struct Excursion {
    from: Sample,
    extreme: Sample,
    progress: Sample,
    plateau: Option<Sample>,
    rising: bool,
}

impl Excursion {
    fn new(from: Sample, extreme: Sample, rising: bool) -> Self {
        Self { from, extreme, progress: extreme, plateau: None, rising }
    }

    /// False means the opposite transition is now sufficiently supported.
    fn extend(&mut self, sample: Sample) -> bool {
        let sign = if self.rising { 1.0 } else { -1.0 };
        let change = sign * (sample.value - self.extreme.value);
        if change > 0.0 {
            if sign * (sample.value - self.progress.value) >= 4.0 {
                if sample.x - self.progress.x >= 2.0
                    && sign * (self.extreme.value - self.from.value) >= MIN_CONTRAST
                    && (!self.rising || self.plateau.is_none())
                {
                    self.plateau = Some(self.extreme);
                }
                self.progress = sample;
            }
            if !self.rising && self.plateau.is_some_and(|paper| paper.value - sample.value >= MIN_CONTRAST) {
                self.from = self.plateau.take().unwrap();
            }
            self.extreme = sample;
        }
        change > -MIN_CONTRAST
    }

    fn edge(&self, ray: Ray<'_>, deadline: f64) -> Option<Edge> {
        let to = if self.rising { self.plateau.unwrap_or(self.extreme) } else { self.extreme };
        Edge::between(ray, self.from, to, deadline)
    }
}

struct History {
    edges: [Edge; EDGE_CAPACITY],
    count: usize,
}

impl History {
    fn push(&mut self, edge: Edge) {
        self.edges[self.count & (EDGE_CAPACITY - 1)] = edge;
        self.count += 1;
    }

    fn get(&self, i: usize) -> Edge {
        self.edges[i & (EDGE_CAPACITY - 1)]
    }
}

/// First and last transitions bracket actual dark ink; exterior light was
/// observed up to the neighboring transition or the sampled line endpoint.
struct Window<'a> {
    history: &'a History,
    first: usize,
    last: usize,
    reverse: bool,
}

impl Window<'_> {
    fn run(&self, i: usize) -> f64 {
        let i = if self.reverse { self.last - 1 - i } else { self.first + i };
        self.history.get(i + 1).x - self.history.get(i).x
    }

    fn threshold(&self) -> Option<f64> {
        let (mut dark, mut light) = (0.0_f64, 255.0_f64);
        for i in self.first..=self.last {
            let edge = self.history.get(i);
            dark = dark.max(edge.dark);
            light = light.min(edge.light);
        }
        // A single threshold must separate every measured bar and space.
        // Local edge midpoints cannot turn inconsistent shading into a row.
        (light - dark >= MIN_LEVEL_GAP).then_some((dark + light) * 0.5)
    }
}

#[derive(Clone, Copy)]
struct Expansion {
    blocks: usize,
    short: bool,
    interior: bool,
    may_reverse: bool,
}

impl Expansion {
    fn can_complete(self, selected: DataBarSubtypeSet) -> bool {
        self.blocks >= 2 && DataBarLayout::Expanded.matches(selected)
    }

    fn can_continue(self, selected: DataBarSubtypeSet) -> bool {
        !self.short && self.blocks < expanded::MAX_BLOCKS
            && DataBarLayout::ExpandedStacked.matches(selected)
    }

    fn starts(self, finders: &[u8], selected: DataBarSubtypeSet) -> bool {
        (self.can_complete(selected) && expanded::finder_sequence(self.blocks) == Some(finders))
            || (self.can_continue(selected) && (self.blocks + 1..=expanded::MAX_BLOCKS).any(|n| {
                expanded::finder_sequence(n).is_some_and(|sequence| sequence.starts_with(finders))
            }))
    }
}

#[derive(Clone, Copy)]
struct Spec {
    shape: Shape,
    runs: usize,
    expanded: Option<Expansion>,
}

const FIXED: [Spec; 4] = [
    Spec { shape: Shape::Omni, runs: 45, expanded: None },
    Spec { shape: Shape::Limited, runs: 45, expanded: None },
    Spec { shape: Shape::OmniTop, runs: 23, expanded: None },
    Spec { shape: Shape::OmniBottom, runs: 25, expanded: None },
];

impl Spec {
    const fn expanded(blocks: usize, short: bool, first_dark: bool, special: bool) -> Self {
        let trailing_light = first_dark != (blocks % 2 == 1);
        let width = 49 * blocks + 4 - 17 * short as usize + special as usize;
        Self {
            shape: Shape::Expanded { width: width as u16, leading_light: !first_dark, trailing_light },
            runs: 21 * blocks - 8 * short as usize + 2 + first_dark as usize + (!trailing_light) as usize,
            expanded: Some(Expansion { blocks, short, interior: first_dark || special, may_reverse: first_dark }),
        }
    }

    fn matches(self, window: &Window<'_>, pitch: f64, runs: &mut [f64], search: &Search) -> bool {
        // Every visible end guard is a unit bar. Reject arbitrary run windows
        // before reading any finder table or ranking whole characters.
        if !(0.54..=1.46).contains(&(window.run(0) / pitch))
            || !(0.54..=1.46).contains(&(window.run(self.runs - 1) / pitch))
        {
            return false;
        }
        if let Some(spec) = self.expanded {
            let before = if self.shape.leading_light() { 1 } else { 2 };
            let after = if self.shape.trailing_light() { 1 } else { 2 };
            let inner = self.runs - before - after;
            let mut finders = [0; expanded::MAX_BLOCKS];
            for rtl in [false, true].into_iter().take(if spec.may_reverse { 2 } else { 1 }) {
                let found = finders[..spec.blocks].iter_mut().enumerate().all(|(i, slot)| {
                    let start = i * 21 + 8;
                    let widths: [f64; 5] = core::array::from_fn(|j| {
                        let j = start + j;
                        window.run(before + if rtl { inner - 1 - j } else { j })
                    });
                    expanded::finder(&widths, pitch).is_some_and(|value| { *slot = value; true })
                });
                if !found {
                    continue;
                }
                let finders = &finders[..spec.blocks];
                let allowed = match search {
                    Search::Start(selected) => spec.starts(finders, *selected),
                    Search::Near { .. } => expanded::finder_segment(finders, spec.interior,
                        spec.short || self.shape.leading_modules() == 2),
                };
                if !allowed {
                    continue;
                }
                let left = [window.run(0), window.run(1)];
                let right = [window.run(self.runs - 1), window.run(self.runs - 2)];
                let guard = |edge: [f64; 2], len| {
                    if len == 1 {
                        modules::<1>(&edge[..1], 1, pitch).is_some()
                    } else {
                        modules::<2>(&edge, 2, pitch).is_some()
                    }
                };
                if !guard(left, before) || !guard(right, after) {
                    return false;
                }
                for (i, run) in runs[..inner].iter_mut().enumerate() {
                    *run = window.run(before + if rtl { inner - 1 - i } else { i });
                }
                if expanded::row_characters(&runs[..inner], pitch, spec.blocks, spec.short).is_some() {
                    return true;
                }
            }
            return false;
        }
        for (i, run) in runs[..self.runs].iter_mut().enumerate() {
            *run = window.run(i);
        }
        let runs = &runs[..self.runs];
        match self.shape {
            Shape::Omni => fixed::omni_structure(runs),
            Shape::Limited => fixed::limited_structure(runs).is_some(),
            Shape::OmniTop => fixed::omni_half(runs, true).is_some(),
            Shape::OmniBottom => fixed::omni_half(runs, false).is_some(),
            Shape::Expanded { .. } => unreachable!(),
        }
    }
}

#[derive(Clone, Copy)]
pub(super) enum NearShape {
    Exact(Shape),
    ExpandedRow,
}

enum Search {
    Start(DataBarSubtypeSet),
    // Search a specific physical grammar. A neighbour of an Expanded head
    // can resolve it as Expanded Stacked even in an Expanded-only request.
    Near { reference: Seed, expected: NearShape },
}

impl Search {
    fn accepts(&self, spec: Spec) -> bool {
        match self {
            Self::Start(selected) => spec.shape.may_start(*selected)
                && spec.expanded.is_none_or(|row| row.can_complete(*selected) || row.can_continue(*selected)),
            Self::Near { expected: NearShape::Exact(shape), .. } => spec.shape == *shape,
            Self::Near { expected: NearShape::ExpandedRow, .. } => spec.expanded.is_some(),
        }
    }
}

struct Line {
    u: [f64; 2],
    y: f64,
    left: f64,
    search: Search,
    deadline: f64,
}

pub(super) struct Scratch {
    history: History,
    runs: [f64; MAX_RUNS],
}

impl Scratch {
    pub(super) fn new() -> Self {
        Self {
            history: History { edges: [Edge::EMPTY; EDGE_CAPACITY], count: 0 },
            runs: [0.0; MAX_RUNS],
        }
    }

    pub(super) fn search_line(
        &mut self, image: MatrixImage<'_>, u: [f64; 2], y: f64, interval: [f64; 2],
        subtypes: DataBarSubtypeSet, deadline: f64, emit: impl FnMut(Seed) -> bool,
    ) -> bool {
        subtypes.is_empty() || self.search(image,
            Line { u, y, left: interval[0], search: Search::Start(subtypes), deadline }, interval, emit)
    }

    pub(super) fn measure_near(&mut self, image: MatrixImage<'_>, reference: Seed, y: f64,
        expected: NearShape, deadline: f64) -> Option<Seed> {
        let margin = 6.0 * reference.pitch;
        let right = reference.left + reference.pitch * reference.shape.width() as f64;
        let interval = [reference.left - margin, right + margin];
        let line = Line { u: reference.u, y, left: interval[0], search: Search::Near { reference, expected }, deadline };
        let mut best: Option<(Seed, f64)> = None;
        let complete = self.search(image, line, interval, |seed| {
            let position = (seed.left - reference.left).abs() / reference.pitch;
            let scale = (seed.pitch / reference.pitch - 1.0).abs();
            let width = seed.shape.width().abs_diff(reference.shape.width()) as f64;
            let score = position + 6.0 * scale + 0.001 * width;
            if best.is_none_or(|(_, old)| score < old) {
                best = Some((seed, score));
            }
            true
        });
        if complete { best.map(|(seed, _)| seed) } else { None }
    }

    fn search(
        &mut self, image: MatrixImage<'_>, mut line: Line, interval: [f64; 2], mut emit: impl FnMut(Seed) -> bool,
    ) -> bool {
        self.history.count = 0;
        if perf_counter() >= line.deadline {
            return false;
        }
        let ray = Ray::new(image, line.u, line.y);
        let Some([left, right]) = ray.clip(interval) else { return true };
        line.left = left;
        let Some(first) = ray.sample(left) else { return true };
        let mut low = first;
        let mut high = first;
        let mut direction: Option<Excursion> = None;
        let count = ((right - left) / STEP).ceil() as usize;
        let step = (right - left) / count as f64;
        for i in 1..=count {
            if i & 63 == 0 && perf_counter() >= line.deadline {
                return false;
            }
            let Some(sample) = ray.sample(left + i as f64 * step) else {
                return perf_counter() < line.deadline;
            };
            if let Some(active) = &mut direction {
                if active.extend(sample) {
                    continue;
                }
                let Some(edge) = active.edge(ray, line.deadline) else {
                    return perf_counter() < line.deadline;
                };
                if !active.rising && self.history.count > 0
                    && !self.inspect(&line, self.history.count - 1, edge.x, &mut emit)
                {
                    return false;
                }
                self.history.push(edge);
                *active = Excursion::new(active.extreme, sample, !active.rising);
            } else {
                if sample.value > high.value { high = sample; }
                if sample.value < low.value { low = sample; }
                if high.value - low.value >= MIN_CONTRAST {
                    direction = Some(if high.x > low.x {
                        Excursion::new(low, high, true)
                    } else {
                        Excursion::new(high, low, false)
                    });
                }
            }
        }
        if perf_counter() >= line.deadline {
            return false;
        }
        if let Some(active) = direction {
            let Some(edge) = active.edge(ray, line.deadline) else {
                return perf_counter() < line.deadline;
            };
            let light_right = if active.rising {
                self.history.push(edge);
                right
            } else {
                edge.x
            };
            if self.history.count > 0 && !self.inspect(&line, self.history.count - 1, light_right, &mut emit) {
                return false;
            }
        }
        perf_counter() < line.deadline
    }

    fn inspect(&mut self, line: &Line, last: usize, light_right: f64, emit: &mut impl FnMut(Seed) -> bool) -> bool {
        for spec in FIXED {
            if !self.evaluate(line, last, light_right, spec, emit) {
                return false;
            }
        }
        let expanded = match &line.search {
            Search::Start(selected) => DataBarLayout::Expanded.matches(*selected)
                || DataBarLayout::ExpandedStacked.matches(*selected),
            Search::Near { expected: NearShape::Exact(shape), .. } => matches!(shape, Shape::Expanded { .. }),
            Search::Near { expected: NearShape::ExpandedRow, .. } => true,
        };
        if !expanded { return true; }
        // A complete block contributes 21 runs, a left-only last block 13.
        // Only these sparse run counts, with the legal guards, are candidates.
        for blocks in 1..=expanded::MAX_BLOCKS.min((last + 6) / 21) {
            for short in [false, true] {
                if short && blocks == 1 { continue; }
                for first_dark in [false, true] {
                    let spec = Spec::expanded(blocks, short, first_dark, false);
                    if !self.evaluate(line, last, light_right, spec, emit) {
                        return false;
                    }
                }
                // An earlier even-width row must have more blocks than this
                // odd terminal row, within the symbol-wide eleven-block cap.
                if blocks % 2 == 1 && 2 * blocks < expanded::MAX_BLOCKS {
                    let spec = Spec::expanded(blocks, short, false, true);
                    if !self.evaluate(line, last, light_right, spec, emit) {
                        return false;
                    }
                }
            }
        }
        true
    }

    fn evaluate(
        &mut self, line: &Line, last: usize, light_right: f64, spec: Spec, emit: &mut impl FnMut(Seed) -> bool,
    ) -> bool {
        if !line.search.accepts(spec) { return true; }
        let Some(first) = last.checked_sub(spec.runs) else { return true };
        let dark_left = self.history.get(first).x;
        let dark_right = self.history.get(last).x;
        let light_left = if first == 0 { line.left } else { self.history.get(first - 1).x };
        let l = spec.shape.leading_modules() as f64;
        let r = spec.shape.trailing_modules() as f64;
        let pitch = (dark_right - dark_left) / (spec.shape.width() as f64 - l - r);
        if pitch < MIN_PITCH {
            return true;
        }
        let (mut u, mut y) = (line.u, line.y);
        let reference = match &line.search {
            Search::Start(_) => None,
            Search::Near { reference, .. } => Some(reference),
        };
        for reverse in [false, true].into_iter().take(if reference.is_some() { 1 } else { 2 }) {
            let (start, before, after) = if reverse {
                u = [-u[0], -u[1]];
                y = -y;
                (-dark_right, light_right - dark_right, dark_left - light_left)
            } else {
                (dark_left, dark_left - light_left, light_right - dark_right)
            };
            let left = start - l * pitch;
            if before < (l - 0.35).max(0.4) * pitch || after < (r - 0.35).max(0.4) * pitch {
                continue;
            }
            if reference.is_some_and(|seed| {
                (left - seed.left).abs() > 3.0 * seed.pitch || !(0.78..=1.28).contains(&(pitch / seed.pitch))
            }) {
                continue;
            }
            let window = Window { history: &self.history, first, last, reverse };
            if !spec.matches(&window, pitch, &mut self.runs, &line.search) {
                continue;
            }
            let Some(threshold) = window.threshold() else { continue };
            let seed = Seed { u, v: [-u[1], u[0]], y, left, pitch, shape: spec.shape, threshold };
            if perf_counter() >= line.deadline || !emit(seed) {
                return false;
            }
        }
        true
    }
}

/// Read one fresh profile around predicted dark endpoints. No candidate bits
/// or decoded characters enter this sampler; every output run is bracketed by
/// subpixel crossings in this physical line at the supplied local threshold.
pub(super) fn sample_runs(
    image: MatrixImage<'_>, u: [f64; 2], y: f64, dark: [f64; 2], pitch: f64,
    threshold: f64, deadline: f64, out: &mut [f64],
) -> Option<usize> {
    if !(pitch >= MIN_PITCH && pitch.is_finite() && dark[1] > dark[0]) || perf_counter() >= deadline {
        return None;
    }
    let ray = Ray::new(image, u, y);
    let margin = 0.8 * pitch;
    let [left, right] = ray.clip([dark[0] - margin, dark[1] + margin])?;
    let count = ((right - left) / STEP.min(pitch * 0.45)).ceil() as usize;
    let step = (right - left) / count as f64;
    let mut prev = ray.sample(left)?;
    if prev.value < threshold { return None; }
    let mut low = prev.value;
    let mut high = prev.value;
    let mut edge = None;
    let mut len = 0;
    for i in 1..=count {
        if i & 63 == 0 && perf_counter() >= deadline { return None; }
        let sample = ray.sample(left + i as f64 * step)?;
        low = low.min(sample.value);
        high = high.max(sample.value);
        if (prev.value < threshold) != (sample.value < threshold) {
            let x = interpolate(prev, sample, threshold);
            if let Some(before) = edge {
                *out.get_mut(len)? = x - before;
                len += 1;
            } else if (x - dark[0]).abs() > margin {
                return None;
            }
            edge = Some(x);
        }
        prev = sample;
    }
    (len % 2 == 1 && prev.value >= threshold && (edge? - dark[1]).abs() <= margin
        && high - low >= MIN_CONTRAST && perf_counter() < deadline).then_some(len)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::DataBarSubtype;
    use crate::image::BarryGray;

    // A writer-derived Omnidirectional row with a different legal finder
    // substituted for the left checksum fragment.
    const WRONG_CHECK: [u8; 45] = [
        1, 1, 1, 3, 1, 3, 1, 5, 1, 3, 5, 5, 1, 1, 3, 1, 3, 2, 3, 1, 1, 1, 1, 2, 2, 1, 3, 1,
        3, 2, 1, 1, 7, 3, 3, 3, 2, 1, 1, 2, 2, 2, 3, 1, 1,
    ];

    fn image(pixels: &[u8]) -> MatrixImage<'_> {
        MatrixImage { pixels: BarryGray::new(pixels), width: pixels.len() as i64, height: 1, stride: pixels.len() as i64 }
    }

    fn render(raster: &mut [u8], mut x: usize, widths: impl Iterator<Item = u8>, dark: u8, light: u8) {
        for (i, width) in widths.enumerate() {
            let end = x + usize::from(width) * 3;
            raster[x..end].fill(if i % 2 == 0 { dark } else { light });
            x = end;
        }
    }

    #[test]
    fn observes_two_labels_at_their_own_contrast_in_both_directions() {
        let mut raster = [245; 676];
        raster[12..321].fill(142);
        raster[338..647].fill(176);
        render(&mut raster, 24, WRONG_CHECK.into_iter(), 51, 142);
        render(&mut raster, 350, WRONG_CHECK.into_iter().rev(), 79, 176);
        let image = image(&raster);
        let mut scratch = Scratch::new();
        let mut seen = 0;
        let subtypes = DataBarSubtypeSet::EMPTY.with(DataBarSubtype::Truncated);
        assert!(scratch.search_line(image, [1.0, 0.0], 0.5, [0.0, 676.0], subtypes, f64::INFINITY, |seed| {
            if seed.shape == Shape::Omni {
                let expected = if seed.u[0] > 0.0 { 21.0 } else { -638.0 };
                assert!((seed.left - expected).abs() < 0.2);
                assert!((seed.pitch - 3.0).abs() < 0.01);
                let mut runs = [0.0; MAX_RUNS];
                let dark = [seed.left + seed.pitch, seed.left + 96.0 * seed.pitch];
                assert_eq!(sample_runs(image, seed.u, seed.y, dark, seed.pitch, seed.threshold,
                    f64::INFINITY, &mut runs), Some(45));
                assert!(fixed::omni(&runs[..45]).is_none());
                seen += 1;
            }
            true
        }));
        assert_eq!(seen, 2);
        let stacked_only = DataBarSubtypeSet::EMPTY.with(DataBarSubtype::Stacked);
        assert!(scratch.search_line(image, [1.0, 0.0], 0.5, [0.0, 676.0], stacked_only,
            f64::INFINITY, |seed| { assert_ne!(seed.shape, Shape::Omni); true }));
        assert!(!scratch.search_line(image, [1.0, 0.0], 0.5, [0.0, 676.0], subtypes, f64::INFINITY, |_| false));
        assert!(!scratch.search_line(image, [1.0, 0.0], 0.5, [0.0, 676.0], subtypes, 0.0, |_| panic!()));
    }

    #[test]
    fn fits_nearby_shorter_special_expanded_row() {
        let mut raster = [225; 352];
        // Even partial writer row, stored in its original 102-module column
        // bank. The nominal row is only 54 modules long with two light at left.
        let packed = 0x9ee147e14481a000000000000_u128;
        for x in 0..54 {
            if packed >> (101 - x) & 1 != 0 {
                raster[24 + 3 * x..27 + 3 * x].fill(30);
            }
        }
        let reference = Seed {
            u: [1.0, 0.0], v: [0.0, 1.0], y: -4.0, left: 24.0, pitch: 3.0,
            shape: Shape::Expanded { width: 102, leading_light: true, trailing_light: false },
            threshold: 127.5,
        };
        let seed = Scratch::new().measure_near(image(&raster), reference, 0.5,
            NearShape::ExpandedRow, f64::INFINITY).unwrap();
        assert_eq!(seed.shape, Shape::Expanded { width: 54, leading_light: true, trailing_light: true });
        assert_eq!(seed.v, reference.v);
        assert!((seed.left - reference.left).abs() < 0.2);
    }

    #[test]
    fn does_not_join_runs_that_require_inconsistent_thresholds() {
        let mut raster = [100; 334];
        render(&mut raster, 24, WRONG_CHECK.into_iter(), 30, 100);
        // The same geometry with light in the first half darker than ink in
        // the second half has no common measured ink/paper threshold.
        let split = 24 + 3 * WRONG_CHECK[..22].iter().map(|&n| usize::from(n)).sum::<usize>();
        for pixel in &mut raster[split..] {
            *pixel += 125;
        }
        assert!(Scratch::new().search_line(image(&raster), [1.0, 0.0], 0.5, [0.0, 334.0],
            DataBarSubtypeSet::ALL, f64::INFINITY, |seed| { assert_ne!(seed.shape, Shape::Omni); true }));
    }

    #[test]
    fn nominates_maximum_and_left_only_terminal_rows_after_ring_wrap() {
        const F1: [u8; 5] = [1, 8, 4, 1, 1];
        const F3: [u8; 5] = [3, 6, 4, 1, 1];
        const F4: [u8; 5] = [1, 1, 4, 6, 3];
        // The ISO finder order for eleven blocks.
        let eleven = [
            F1, [1, 1, 4, 8, 1], F3, F4, [3, 4, 6, 1, 1], [1, 1, 8, 2, 3],
            [3, 2, 8, 1, 1], [1, 1, 5, 6, 2], [2, 6, 5, 1, 1], [1, 1, 9, 2, 2],
            [2, 2, 9, 1, 1],
        ];
        let three = [F1, F4, F3];
        let mut scratch = Scratch::new();
        for (finders, short, nominal) in [(&eleven[..], false, 543_u16), (&three[..], true, 134)] {
            let mut raster = [225_u8; 2010];
            for (i, pixel) in raster[6..305].iter_mut().enumerate() {
                if i % 2 == 0 { *pixel = 30; }
            }
            let inner = finders.iter().enumerate().flat_map(|(i, finder)| {
                [2, 2, 3, 1, 6, 1, 1, 1].into_iter().chain(*finder).chain([1, 3, 1, 7, 1, 1, 2, 1])
                    .take(if short && i + 1 == finders.len() { 13 } else { 21 })
            });
            let widths = core::iter::once(1).chain(inner).chain(core::iter::once(1));
            render(&mut raster, 340, widths, 30, 225);
            let image = image(&raster);
            let shape = Shape::Expanded { width: nominal, leading_light: true, trailing_light: true };
            for (selected, expected) in [(DataBarSubtype::Expanded, true), (DataBarSubtype::ExpandedStacked, false)] {
                let mut found = false;
                let subtypes = DataBarSubtypeSet::EMPTY.with(selected);
                assert!(scratch.search_line(image, [1.0, 0.0], 0.5, [0.0, 2010.0], subtypes, f64::INFINITY, |seed| {
                    found |= seed.shape == shape && (seed.left - 337.0).abs() < 0.2;
                    true
                }));
                assert_eq!(found, expected);
            }
        }
    }
}
