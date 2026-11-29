// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Bounded whole-image and supplied-quad discovery. Source fits and decoder
//! results are separate: a structural fit never asserts an accepted message.

mod fit;
mod measure;

use super::association::{self, Anchor, Resolution};
use super::component;
use super::metadata::{DataBarLinkage, Header, Record, MAX_TEXT_BYTES};
use crate::clock::perf_counter;
use crate::execution::MatrixImage;
use crate::DataBarSubtypeSet;
use measure::Seed;

const CAPACITY: usize = 128;
const SEEDS_PER_LINE: usize = 128;
const AXES: usize = 36;
const LEVELS: u32 = 6;
const LINES_PER_QUANTUM: usize = 8;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Progress { Pending, Done, Deadline, WorkLimit }

#[derive(Clone, Copy, Default)]
pub(crate) struct Constituents {
    pub(crate) primary: [f64; 8],
    pub(crate) upper: Option<[f64; 8]>,
    pub(crate) separator: Option<[f64; 8]>,
    pub(crate) associated_upper: bool,
    pub(crate) threshold: f64,
    pub(crate) contrast: f64,
}

pub(crate) struct Candidate {
    fit: fit::Fit,
    constituents: Constituents,
    pub(crate) corners: [f64; 8],
}

impl Candidate {
    pub(crate) fn fit_error(&self) -> f64 { self.fit.error }
    pub(crate) fn contrast(&self) -> f64 { self.fit.contrast }
    pub(crate) fn constituents(&self) -> Constituents { self.constituents }

    fn anchor(&self) -> Anchor<'_> {
        Anchor { map: &self.fit.map, first_row: &self.fit.first_row[..self.fit.width],
            layout: self.fit.layout, threshold: self.fit.threshold }
    }
}

#[derive(Clone, Copy)]
struct Line {
    u: [f64; 2],
    y: f64,
    x: [f64; 2],
}

fn dot(v: [f64; 2], x: f64, y: f64) -> f64 { v[0] * x + v[1] * y }

fn project_rect(map: &[f64; 9], [left, top, right, bottom]: [f64; 4]) -> Option<[f64; 8]> {
    if !(left < right && top < bottom) { return None; }
    let mut out = [0.; 8];
    for (i, (x, y)) in [(left, top), (right, top), (right, bottom), (left, bottom)].into_iter().enumerate() {
        let denominator = map[6] * x + map[7] * y + map[8];
        if !(denominator > 0. && denominator.is_finite()) { return None; }
        out[2 * i] = (map[0] * x + map[1] * y + map[2]) / denominator;
        out[2 * i + 1] = (map[3] * x + map[4] * y + map[5]) / denominator;
    }
    out.iter().all(|x| x.is_finite()).then_some(out)
}

fn envelope([l, t, r, b]: [f64; 4], [ul, ut, ur, ub]: [f64; 4]) -> [f64; 4] {
    [l.min(ul), t.min(ut), r.max(ur), b.max(ub)]
}

fn interval(quad: &[f64; 8], axis: [f64; 2]) -> [f64; 2] {
    let mut limits = [f64::INFINITY, f64::NEG_INFINITY];
    for pt in quad.chunks_exact(2) {
        let t = dot(axis, pt[0], pt[1]);
        limits[0] = limits[0].min(t);
        limits[1] = limits[1].max(t);
    }
    limits
}

fn line(quad: &[f64; 8], u: [f64; 2], fraction: f64, local: bool) -> Option<Line> {
    let v = [-u[1], u[0]];
    let [lo, hi] = interval(quad, v);
    let y = lo + fraction * (hi - lo);
    let mut limits = [f64::INFINITY, f64::NEG_INFINITY];
    for i in 0..4 {
        let j = (i + 1) % 4;
        let y1 = dot(v, quad[2 * i], quad[2 * i + 1]);
        let y2 = dot(v, quad[2 * j], quad[2 * j + 1]);
        if y1 == y2 || !((y1.min(y2)..=y1.max(y2)).contains(&y)) { continue; }
        let x1 = dot(u, quad[2 * i], quad[2 * i + 1]);
        let x2 = dot(u, quad[2 * j], quad[2 * j + 1]);
        let x = x1 + (y - y1) / (y2 - y1) * (x2 - x1);
        limits[0] = limits[0].min(x);
        limits[1] = limits[1].max(x);
    }
    let span = limits[1] - limits[0];
    // Include only the guards and neighbouring source light needed to close
    // real runs. A nominal DataBar row has at least 48 observed modules.
    let pad = if local { (span / 8.).max(4.) } else { 0. };
    (span >= 12.).then_some(Line { u, y, x: [limits[0] - pad, limits[1] + pad] })
}

fn area(quad: &[f64; 8]) -> f64 {
    (0..4).map(|i| {
        let j = (i + 1) % 4;
        quad[2 * i] * quad[2 * j + 1] - quad[2 * i + 1] * quad[2 * j]
    }).sum::<f64>() * 0.5
}

/// Convex containment with a physical-distance allowance; the direction of
/// the supplied perimeter does not affect the result.
fn contains(quad: &[f64; 8], point: [f64; 2], margin: f64) -> bool {
    let sense = area(quad).signum();
    (0..4).all(|i| {
        let j = (i + 1) % 4;
        let dx = quad[2 * j] - quad[2 * i];
        let dy = quad[2 * j + 1] - quad[2 * i + 1];
        let cross = dx * (point[1] - quad[2 * i + 1]) - dy * (point[0] - quad[2 * i]);
        sense * cross >= -margin * dx.hypot(dy)
    })
}

fn center(quad: &[f64; 8]) -> [f64; 2] {
    [(quad[0] + quad[2] + quad[4] + quad[6]) * 0.25,
     (quad[1] + quad[3] + quad[5] + quad[7]) * 0.25]
}

fn same_body(a: &[f64; 8], b: &[f64; 8]) -> bool {
    let aa = area(a).abs();
    let ba = area(b).abs();
    let close = aa.min(ba) >= 0.68 * aa.max(ba);
    let allowance = 0.08 * aa.min(ba).sqrt();
    close && contains(a, center(b), 0.) && contains(b, center(a), 0.)
        && a.chunks_exact(2).filter(|p| contains(b, [p[0], p[1]], allowance)).count() >= 3
        && b.chunks_exact(2).filter(|p| contains(a, [p[0], p[1]], allowance)).count() >= 3
}

fn rotation(angle: f64) -> [f64; 2] {
    let (sin, cos) = angle.sin_cos();
    [cos, sin]
}

fn frame_axis(slot: usize) -> [f64; 2] {
    // Cardinal, diagonal and their bisectors precede intermediate orientations.
    let index = if slot < 12 { [0, 18, 9, 27, 3, 33, 15, 21, 6, 30, 12, 24][slot] }
        else { let i = slot - 12; (i / 2) * 3 + i % 2 + 1 };
    rotation(index as f64 * std::f64::consts::PI / AXES as f64)
}

struct Discovery {
    measure: measure::Scratch,
    fit: fit::Scratch,
    seeds: [Option<Seed>; SEEDS_PER_LINE],
    subtypes: DataBarSubtypeSet,
    count: usize,
    cursor: usize,
}

impl Discovery {
    fn new() -> Self {
        Self { measure: measure::Scratch::new(), fit: fit::Scratch::new(), seeds: [None; SEEDS_PER_LINE],
            subtypes: DataBarSubtypeSet::ALL, count: 0, cursor: 0 }
    }

    fn reset(&mut self) { self.count = 0; self.cursor = 0; }

    fn collect(&mut self, image: MatrixImage<'_>, line: Line, deadline: f64) -> bool {
        self.reset();
        self.measure.search_line(image, line.u, line.y, line.x, self.subtypes, deadline, |seed| {
            let Some(slot) = self.seeds.get_mut(self.count) else { return false; };
            *slot = Some(seed);
            self.count += 1;
            true
        })
    }

    fn candidate(&mut self, image: MatrixImage<'_>, seed: Seed, deadline: f64, find_upper: bool,
        retain_unpaired: bool, incomplete: Option<&mut Option<Constituents>>) -> Option<Candidate> {
        let fit = self.fit.fit(&mut self.measure, image, seed, self.subtypes, deadline, incomplete)?;
        let primary = project_rect(&fit.map, fit.bounds)?;
        let constituents = Constituents { primary, threshold: fit.threshold, contrast: fit.contrast,
            ..Constituents::default() };
        let mut candidate = Candidate { fit, constituents, corners: primary };
        if find_upper {
            let primary_anchor = candidate.anchor();
            let (upper, associated) = match association::resolve(image, &primary_anchor, None, deadline) {
                Resolution::Located { upper, .. } => (Some(upper), true),
                Resolution::Absent | Resolution::Ambiguous if retain_unpaired =>
                    (association::unpaired_cc_a(image, &primary_anchor, deadline), false),
                _ => (None, false),
            };
            if let Some(upper) = upper {
                let map = &candidate.fit.map;
                candidate.constituents.upper = project_rect(map, upper.bounds);
                if candidate.constituents.upper.is_some() {
                    if associated {
                        candidate.corners = project_rect(map, envelope(candidate.fit.bounds, upper.bounds))?;
                        candidate.constituents.associated_upper = true;
                    }
                    let [left, top, right, _] = candidate.fit.bounds;
                    candidate.constituents.separator = project_rect(map, [left, upper.bounds[3], right, top]);
                }
            }
        }
        (perf_counter() < deadline).then_some(candidate)
    }
}

/// Whole-image progress is line/seed resumable. An opportunity cutoff only
/// gates new work, while admitted sampling uses the caller's original clock.
pub(crate) struct Frontend {
    discovery: Box<Discovery>,
    candidates: Box<[Option<Candidate>]>,
    axes: [[f64; 2]; AXES],
    count: usize,
    level: u32,
    axis: usize,
    band: usize,
    overflow: bool,
    // Only standalone Find Regions with both DataBar and legacy linear enabled
    // uses negative ownership evidence; the scan actor never fills this bank.
    incomplete: Option<Box<[Constituents; 32]>>,
    collect_incomplete: bool,
    incomplete_count: usize,
}

impl Frontend {
    pub(crate) fn new() -> Self {
        Self { discovery: Box::new(Discovery::new()),
            candidates: std::iter::repeat_with(|| None).take(CAPACITY).collect(), count: 0,
            axes: std::array::from_fn(frame_axis),
            level: 1, axis: 0, band: 0, overflow: false,
            incomplete: None, collect_incomplete: false, incomplete_count: 0 }
    }

    pub(crate) fn reset(&mut self) {
        self.discovery.reset();
        self.count = 0;
        self.level = 1;
        self.axis = 0;
        self.band = 0;
        self.overflow = false;
        self.incomplete_count = 0;
    }

    pub(crate) fn set_subtypes(&mut self, subtypes: DataBarSubtypeSet) {
        if self.discovery.subtypes != subtypes {
            self.discovery.subtypes = subtypes;
            self.reset();
        }
    }

    pub(crate) fn count(&self) -> usize { self.count }

    pub(crate) fn retain_unpaired_evidence(&mut self, retain: bool) {
        self.collect_incomplete = retain;
        if retain && self.incomplete.is_none() {
            self.incomplete = Some(Box::new([Constituents::default(); 32]));
        }
    }

    pub(crate) fn incomplete_rows(&self) -> &[Constituents] {
        self.incomplete.as_ref().map_or(&[], |rows| &rows[..self.incomplete_count])
    }

    pub(crate) fn candidate(&self, i: usize) -> &Candidate {
        assert!(i < self.count);
        self.candidates[i].as_ref().expect("published DataBar source prefix")
    }

    pub(crate) fn advance(&mut self, image: MatrixImage<'_>, deadline: f64, admit_until: f64) -> Progress {
        if self.discovery.subtypes.is_empty() { return Progress::Done; }
        let quad = [0.5, 0.5, image.width as f64 - 0.5, 0.5,
            image.width as f64 - 0.5, image.height as f64 - 0.5, 0.5, image.height as f64 - 0.5];
        let mut loaded = 0;
        let mut fitted = 0;
        loop {
            let now = perf_counter();
            if now >= deadline { return Progress::Deadline; }
            if now >= admit_until || loaded == LINES_PER_QUANTUM || fitted == 8 { return Progress::Pending; }
            if self.discovery.cursor < self.discovery.count {
                let seed = self.discovery.seeds[self.discovery.cursor].expect("live DataBar seed");
                self.discovery.cursor += 1;
                let x = seed.left + seed.pitch * seed.shape.width() as f64 * 0.5;
                let point = [dot([seed.u[0], seed.v[0]], x, seed.y), dot([seed.u[1], seed.v[1]], x, seed.y)];
                // An already published row at almost this width is enough to
                // skip another seed of that same physical body, not its neighbour.
                if self.candidates[..self.count].iter().flatten().any(|old| {
                    old.fit.width == seed.shape.width() && contains(&old.corners, point, -seed.pitch)
                }) { continue; }
                fitted += 1;
                let mut incomplete = None;
                let find_fragment = self.collect_incomplete && self.incomplete.as_ref().is_some_and(|rows| {
                    self.incomplete_count < rows.len() && !rows[..self.incomplete_count].iter()
                        .any(|row| contains(&row.primary, point, -seed.pitch))
                });
                let candidate = self.discovery.candidate(image, seed, deadline, true,
                    self.collect_incomplete, find_fragment.then_some(&mut incomplete));
                if let Some(row) = incomplete {
                    self.incomplete.as_mut().expect("enabled fragment bank")[self.incomplete_count] = row;
                    self.incomplete_count += 1;
                }
                let Some(candidate) = candidate else { continue; };
                if self.candidates[..self.count].iter().flatten().any(|old| same_body(&old.corners, &candidate.corners)) {
                    continue;
                }
                if self.count == self.candidates.len() { return Progress::WorkLimit; }
                self.candidates[self.count] = Some(candidate);
                self.count += 1;
                return Progress::Pending;
            }
            if self.level > LEVELS {
                return if self.overflow { Progress::WorkLimit } else { Progress::Done };
            }
            let fraction = (2 * self.band + 1) as f64 / f64::from(1_u32 << self.level);
            let next = line(&quad, self.axes[self.axis], fraction, false);
            self.axis += 1;
            if self.axis == AXES {
                self.axis = 0;
                self.band += 1;
                if self.band == 1 << (self.level - 1) {
                    self.band = 0;
                    self.level += 1;
                }
            }
            if let Some(next) = next {
                loaded += 1;
                if !self.discovery.collect(image, next, deadline) { self.overflow = true; }
            }
        }
    }
}

/// Independent actor mailbox result; owned entirely by the reusable decoder.
pub(crate) struct Decoded {
    pub(crate) corners: [f64; 8],
    pub(crate) fit_error: f64,
    pub(crate) info: Record,
    pub(crate) votes: u8,
    pub(crate) scanlines: u8,
    text: [u8; MAX_TEXT_BYTES],
    len: usize,
}

impl Decoded {
    fn new() -> Self {
        Self { corners: [0.; 8], fit_error: 0., info: Record::new(), votes: 0, scanlines: 0,
            text: [0; MAX_TEXT_BYTES], len: 0 }
    }

    pub(crate) fn text(&self) -> &str {
        std::str::from_utf8(&self.text[..self.len]).expect("DataBar ASCII element data")
    }
}

pub(crate) struct Decoder {
    discovery: Box<Discovery>,
    component: Box<component::Decoder>,
    read_linked_component: bool,
    result: Decoded,
}

impl Decoder {
    pub(crate) fn new() -> Self {
        Self { discovery: Box::new(Discovery::new()), component: Box::new(component::Decoder::new()),
            read_linked_component: true, result: Decoded::new() }
    }

    pub(crate) fn reset(&mut self) {
        self.discovery.reset();
        self.result.info.clear();
        self.result.len = 0;
    }

    pub(crate) fn set_options(&mut self, subtypes: DataBarSubtypeSet, read_linked_component: bool) {
        if self.discovery.subtypes != subtypes || self.read_linked_component != read_linked_component {
            self.discovery.subtypes = subtypes;
            self.read_linked_component = read_linked_component;
            self.reset();
        }
    }

    pub(crate) fn result(&self) -> Option<&Decoded> {
        (self.result.info.header.layout != 0).then_some(&self.result)
    }

    /// Commit an independently verified primary to this mailbox before upper
    /// work. Original-clock expiry/ambiguity never publishes a provisional upper.
    pub(crate) fn decode(&mut self, image: MatrixImage<'_>, candidate: &Candidate, deadline: f64) -> bool {
        self.result.info.clear();
        let Some(assembly) = self.discovery.fit.decode(image, &candidate.fit, self.discovery.subtypes, deadline)
            else { return false; };
        let Some(primary_corners) = project_rect(&candidate.fit.map, candidate.fit.bounds) else { return false; };
        let primary = assembly.message.text();
        let linked = assembly.message.linked();
        self.result.corners = primary_corners;
        self.result.fit_error = candidate.fit.error;
        self.result.votes = assembly.votes;
        self.result.scanlines = assembly.scanlines;
        self.result.text[..primary.len()].copy_from_slice(primary);
        self.result.len = primary.len();
        self.result.info.header = Header {
            layout: assembly.layout as u8, data_rows: assembly.rows,
            linkage: if linked { DataBarLinkage::LinkedUnread } else { DataBarLinkage::Standalone } as u8,
            primary_length: primary.len() as u16, secondary_offset: 0,
        };
        if !linked || !self.read_linked_component { return true; }
        let mut anchor = candidate.anchor();
        anchor.layout = assembly.layout;
        let resolution = association::resolve(image, &anchor, Some(&mut self.component), deadline);
        let Resolution::Located { upper, secondary: Some(secondary) } = resolution else { return true; };
        let Some(corners) = project_rect(&candidate.fit.map, envelope(candidate.fit.bounds, upper.bounds)) else { return true; };
        let secondary_bytes = secondary.bytes();
        let Some(join) = association::join_with_gs(primary) else { return true; };
        let insert_gs = join && !secondary_bytes.is_empty();
        let offset = primary.len() + usize::from(insert_gs);
        let end = offset + secondary_bytes.len();
        if end > self.result.text.len() || perf_counter() >= deadline { return true; }
        for (identifier, bytes) in secondary.extra_packets() {
            if self.result.info.push(identifier, bytes).is_none() {
                self.result.info.count = 0;
                self.result.info.bytes_len = 0;
                return true;
            }
        }
        if perf_counter() >= deadline {
            self.result.info.count = 0;
            self.result.info.bytes_len = 0;
            return true;
        }
        if insert_gs { self.result.text[primary.len()] = 0x1d; }
        self.result.text[offset..end].copy_from_slice(secondary_bytes);
        self.result.info.header.linkage = match upper.mode {
            component::Mode::A => DataBarLinkage::CcA, component::Mode::B => DataBarLinkage::CcB,
        } as u8;
        self.result.info.header.secondary_offset = offset as u16;
        self.result.corners = corners;
        self.result.len = end;
        true
    }

    /// Probe only lines through the supplied perimeter, plus bounded guard
    /// support. A fitted primary must belong to that quad.
    pub(crate) fn supplied(&mut self, image: MatrixImage<'_>, quad: &[f64; 8], deadline: f64) -> bool {
        self.reset();
        if self.discovery.subtypes.is_empty() { return false; }
        let edges: [[f64; 2]; 4] = std::array::from_fn(|i| {
            let j = (i + 1) % 4;
            [quad[2 * j] - quad[2 * i], quad[2 * j + 1] - quad[2 * i + 1]]
        });
        let axes = [
            [edges[0][0] - edges[2][0], edges[0][1] - edges[2][1]],
            [edges[1][0] - edges[3][0], edges[1][1] - edges[3][1]],
            edges[0], edges[1], edges[2], edges[3],
        ].map(|[x, y]| {
            let length = x.hypot(y);
            [x / length, y / length]
        });
        for shift in [0_f64, -0.04, 0.04, -0.085, 0.085] {
            let [cos, sin] = rotation(shift);
            for (i, axis) in axes.into_iter().enumerate() {
                if !axis[0].is_finite() || (i >= 2 && shift != 0.) { continue; }
                if i >= 2 && axes[..2].iter().any(|a| (a[0] * axis[0] + a[1] * axis[1]).abs() > 0.99995) {
                    continue;
                }
                let u = [cos * axis[0] - sin * axis[1], sin * axis[0] + cos * axis[1]];
                for numerator in [8, 12, 4, 14, 10, 6, 2, 15, 13, 11, 9, 7, 5, 3, 1] {
                    if perf_counter() >= deadline { return false; }
                    let Some(line) = line(quad, u, f64::from(numerator) / 16., true) else { continue; };
                    self.discovery.collect(image, line, deadline);
                    for i in 0..self.discovery.count {
                        if perf_counter() >= deadline { return false; }
                        let seed = self.discovery.seeds[i].expect("live local DataBar seed");
                        let Some(candidate) = self.discovery.candidate(image, seed, deadline, false, false, None) else { continue; };
                        let margin = seed.pitch * 3.;
                        if contains(quad, center(&candidate.corners), 0.)
                            && candidate.corners.chunks_exact(2).filter(|p| contains(quad, [p[0], p[1]], margin)).count() >= 3
                            && self.decode(image, &candidate, deadline)
                        {
                            return true;
                        }
                    }
                }
            }
        }
        false
    }
}
