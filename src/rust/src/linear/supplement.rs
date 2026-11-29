// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Associated EAN-2/EAN-5. An add-on is never an independent barcode candidate.

use super::ean::{L_WIDTHS, UPCE_PARITIES};
use crate::execution::MatrixImage;
use crate::options::EanUpcSubtype;
use crate::projective::quad_homography;
use crate::qr::numerics::barry_core__qr_sample_point;

/// Winning terminal point and signed, guard-derived pitch on the primary ray.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Terminal {
    pub end: [f64; 2],
    pub outward: [f64; 2],
}

pub(crate) struct Probe<'a> {
    pub image: MatrixImage<'a>,
    pub primary_corners: &'a [f64],
    pub subtype: EanUpcSubtype,
    pub primary: &'a str,
    pub support: &'a [Terminal],
    pub minimum_votes: usize,
}

pub(crate) struct Attachment {
    bytes: [u8; 5],
    length: u8,
    pub corners: [f64; 8],
}

impl Attachment {
    pub fn digits(&self) -> &str {
        std::str::from_utf8(&self.bytes[..usize::from(self.length)]).expect("decimal add-on")
    }
}

const ROWS: usize = 21;
const SUBSAMPLES: usize = 8;
const BEFORE: usize = 16 * SUBSAMPLES;
const HEAD: usize = BEFORE + 18 * SUBSAMPLES;
const CAPACITY: usize = BEFORE + 78 * SUBSAMPLES;
const QUIET: f64 = 4.5;

struct Plane {
    h: [f64; 9],
    modules: f64,
    pitch: f64,
}

impl Plane {
    fn new(corners: &[f64], support: &[Terminal], modules: f64) -> Option<Self> {
        let anchor = support.first()?;
        let length = norm(anchor.outward);
        if !length.is_finite() || length < 0.5 { return None; }
        let direction = [anchor.outward[0] / length, anchor.outward[1] / length];
        let points: [[f64; 2]; 4] = std::array::from_fn(|i| [corners[2*i], corners[2*i+1]]);
        // The start edge follows the already accepted logical direction, not
        // canonical corner order or a screen-space left/right assumption.
        let alignment = |i: usize| {
            let along = sub(points[(i+1)%4], points[i]);
            dot(along, direction) / norm(along).max(1e-10)
        };
        let first = (0..4).max_by(|&a, &b| alignment(a).total_cmp(&alignment(b)))?;
        if alignment(first) < 0.80 { return None; }
        let quad: [f64; 8] = std::array::from_fn(|i| points[(first+i/2)%4][i%2]);
        let mut h = [0.; 9];
        if !quad_homography(&quad, modules, 1., &mut h, f64::INFINITY) { return None; }
        let mut plane = Self { h, modules, pitch: 1. };
        let mut pitches = [0.; ROWS];
        let mut count = 0;
        for t in support {
            if dot(t.outward, direction) < 0.8 * norm(t.outward) { continue; }
            let Some(y) = plane.transverse(t.end) else { continue; };
            if !(-0.2..=1.2).contains(&y) { continue; }
            let a = plane.map(modules - 1., y)?;
            let b = plane.map(modules, y)?;
            let scale = norm(t.outward) / norm(sub(b,a));
            if (0.65..=1.45).contains(&scale) {
                pitches[count] = scale;
                count += 1;
            }
        }
        if count < 2 || count * 2 <= support.len() { return None; }
        pitches[..count].sort_unstable_by(f64::total_cmp);
        plane.pitch = pitches[count/2].clamp(0.82, 1.18);
        Some(plane)
    }

    #[inline]
    fn map(&self, x: f64, y: f64) -> Option<[f64; 2]> {
        let [a,b,c,d,e,f,g,h,_] = self.h;
        let w = g*x + h*y + 1.;
        (w > 1e-10).then(|| [(a*x+b*y+c)/w, (d*x+e*y+f)/w])
    }

    fn transverse(&self, point: [f64; 2]) -> Option<f64> {
        let [a,b,c,d,e,f,g,h,_] = self.h;
        let [x,y] = point;
        let ax = a - g*x;
        let bx = b - h*x;
        let ay = d - g*y;
        let by = e - h*y;
        let det = ax*by - ay*bx;
        (det.abs() > 1e-10).then(|| ((y-f)*ax - (x-c)*ay)/det)
    }

    fn pixel(&self, image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
        let [x,y] = self.map(self.modules + x, y)?;
        let (mut v, mut valid) = ([0.], [0]);
        barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
            x, y, &mut v, &mut valid, 0);
        (valid[0] == 1).then_some(v[0])
    }
}

fn sub(a: [f64; 2], b: [f64; 2]) -> [f64; 2] { [a[0]-b[0], a[1]-b[1]] }
fn dot(a: [f64; 2], b: [f64; 2]) -> f64 { a[0]*b[0] + a[1]*b[1] }
fn norm(a: [f64; 2]) -> f64 { a[0].hypot(a[1]) }
fn coordinate(index: usize) -> f64 { (index as f64 - BEFORE as f64) / SUBSAMPLES as f64 }

struct RowSamples {
    gray: [f32; CAPACITY],
    count: usize,
}

impl RowSamples {
    fn extend(&mut self, image: MatrixImage<'_>, plane: &Plane, y: f64, end: usize,
        live: &mut impl FnMut() -> bool) -> bool {
        while self.count < end {
            if self.count % 16 == 0 && !live() { return false; }
            let Some(value) = plane.pixel(image, coordinate(self.count), y) else { break; };
            self.gray[self.count] = value as f32;
            self.count += 1;
        }
        true
    }

    fn at(&self, x: f64) -> Option<f64> {
        let u = x * SUBSAMPLES as f64 + BEFORE as f64;
        if !(0. <= u && u < (self.count as f64 - 1.)) { return None; }
        let i = u as usize;
        let a = f64::from(self.gray[i]);
        let b = f64::from(self.gray[i+1]);
        Some(a + (u - i as f64) * (b-a))
    }

    fn edge(&self, i: usize, threshold: f64) -> f64 {
        let a = f64::from(self.gray[i-1]);
        let b = f64::from(self.gray[i]);
        coordinate(i-1) + (threshold-a)/(b-a)/SUBSAMPLES as f64
    }
}

#[derive(Clone, Copy)]
struct Levels { ink: f64, space: f64 }

impl Levels {
    fn threshold(self, shift: f64) -> f64 { self.ink + shift * (self.space - self.ink) }
    fn is_ink(self, value: f64, threshold: f64) -> bool {
        if self.ink < self.space { value < threshold } else { value > threshold }
    }
}

/// Estimate local original-pixel polarity and contrast from the alternating
/// terminal guard, reserving the near gap as continuing paper evidence.
fn guard_phase(row: &RowSamples, pitch: f64) -> Option<(f64, Levels)> {
    let mut best = None;
    let mut score = 0.;
    for shift in -10..=10 {
        let phase = f64::from(shift) * 0.25;
        let Some(last) = row.at(phase - 0.5*pitch) else { continue; };
        let Some(previous) = row.at(phase - 2.5*pitch) else { continue; };
        let Some(inner) = row.at(phase - 1.5*pitch) else { continue; };
        let Some(gap) = row.at(phase + 1.5*pitch) else { continue; };
        let ink = (last + previous) * 0.5;
        let space = (inner + gap) * 0.5;
        let contrast = (space-ink).abs();
        let beyond = if ink < space { gap.min(inner) - last.max(previous) }
            else { last.min(previous) - gap.max(inner) };
        if contrast < 16. || beyond < 10. { continue; }
        let quality = beyond - phase.abs()*1.5;
        if quality > score {
            score = quality;
            best = Some((phase, Levels { ink, space }));
        }
    }
    best
}

fn terminal_edges(row: &RowSamples, phase: f64, pitch: f64, threshold: f64,
    levels: Levels, subtype: EanUpcSubtype, widths: &[i64; 4]) -> Option<(f64, f64, usize)> {
    let is_ink = |i: usize| levels.is_ink(f64::from(row.gray[i]), threshold);
    let center = ((phase-pitch*0.5)*SUBSAMPLES as f64 + BEFORE as f64).round() as usize;
    if center >= row.count || !is_ink(center) { return None; }
    let exit = (center+1..row.count).find(|&i| !is_ink(i))?;
    let edge = row.edge(exit, threshold);
    if (edge-phase).abs() > 0.85*pitch { return None; }
    let guard = if subtype == EanUpcSubtype::UpcE { 6 } else { 3 };
    let mut previous = edge;
    let mut preceding = 0;
    let mut black = true;
    for i in (1..=center).rev() {
        if is_ink(i-1) == black { continue; }
        let current = row.edge(i, threshold);
        if !(0.35*pitch..=1.65*pitch).contains(&(previous-current)) { return None; }
        previous = current;
        black = !black;
        preceding += 1;
        if preceding == guard { break; }
    }
    if preceding != guard { return None; }
    let actual = (edge-previous)/f64::from(guard);
    if !(0.76*pitch..=1.27*pitch).contains(&actual) { return None; }
    // An additional row must reconfirm the same terminal and neighboring
    // data digit of the accepted primary, not merely some dark stripe.
    let mut ink = subtype != EanUpcSubtype::UpcE;
    let mut errors = 0;
    let mut module = 0;
    for width in widths {
        for _ in 0..*width {
            let x = previous + (f64::from(module)-6.5)*actual;
            errors += usize::from(levels.is_ink(row.at(x)?, threshold) != ink);
            module += 1;
        }
        ink = !ink;
    }
    if errors > 2 { return None; }
    Some((edge, actual, exit))
}

struct Edges {
    crossings: [f64; 32],
    count: usize,
    end: f64,
}

impl Edges {
    /// Starting in observed gap paper, retain every crossing without skipping ink.
    fn acquire(row: &RowSamples, first: usize, levels: Levels, threshold: f64,
        live: &mut impl FnMut() -> bool) -> Option<Self> {
        let mut result = Self { crossings: [0.; 32], count: 0, end: coordinate(row.count-1) };
        let mut black = false;
        for i in first+1..row.count {
            if i % 32 == 0 && !live() { return None; }
            let next = levels.is_ink(f64::from(row.gray[i]), threshold);
            if next != black {
                if result.count == result.crossings.len() { break; }
                result.crossings[result.count] = row.edge(i, threshold);
                result.count += 1;
                black = next;
            }
        }
        Some(result)
    }

    fn edge(&self, index: usize) -> Option<f64> {
        (index < self.count).then(|| self.crossings[index])
    }

    fn width(&self, index: usize) -> Option<f64> { Some(self.edge(index+1)? - self.edge(index)?) }

    fn quiet(&self, index: usize, pitch: f64) -> bool {
        self.edge(index).is_some_and(|start| self.edge(index+1).unwrap_or(self.end) - start >= QUIET*pitch)
    }
}

fn digit(edges: &Edges, start: usize, expected_pitch: f64) -> Option<(u8, u8, f64)> {
    let scale = (edges.edge(start+4)? - edges.edge(start)?)/7.;
    if !(0.77*expected_pitch..=1.26*expected_pitch).contains(&scale) { return None; }
    let observed = [edges.width(start)?/scale, edges.width(start+1)?/scale,
        edges.width(start+2)?/scale, edges.width(start+3)?/scale];
    let mut best = (f64::INFINITY, 0, 0);
    let mut second = f64::INFINITY;
    for (digit, model) in L_WIDTHS.chunks_exact(4).enumerate() {
        for family in 0..=1 {
            let mut cost = 0.;
            for j in 0..4 {
                let expected = model[if family == 0 { j } else { 3-j }] as f64;
                let error = observed[j]-expected;
                if error.abs() > 0.84 { cost = f64::INFINITY; break; }
                cost += error*error;
            }
            if cost < best.0 {
                second = best.0;
                best = (cost, digit as u8, family);
            } else { second = second.min(cost); }
        }
    }
    (best.0 <= 1.25 && second-best.0 > 0.17).then_some((best.1, best.2, scale))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Digits { bytes: [u8; 5], len: u8 }

#[derive(Clone, Copy)]
struct Observation {
    digits: Digits,
    y: f64,
    primary_end: f64,
    start: f64,
    end: f64,
    pitch: f64,
    levels: Levels,
    threshold: f64,
}

fn read_edges(edges: &Edges, primary_end: f64, pitch: f64, minimum_gap: f64) -> Option<(Digits, f64)> {
    let start = edges.edge(0)?;
    let gap = (start-primary_end)/pitch;
    if !(minimum_gap-0.5..=12.5).contains(&gap) { return None; }
    let mut scale = (edges.edge(3)?-start)/4.;
    if !(0.76*pitch..=1.28*pitch).contains(&scale) { return None; }
    let compatible = |width: f64, nominal: f64, pitch: f64| (width/pitch-nominal).abs() <= 0.65;
    for (i, width) in [1.,1.,2.].into_iter().enumerate() {
        if !compatible(edges.width(i)?, width, scale) { return None; }
    }
    let initial_scale = scale;
    let mut digits = Digits { bytes: [0;5], len: 0 };
    let mut parity = 0_u8;
    let mut index = 3;
    for number in 0..5 {
        let (value, family, local) = digit(edges, index, scale)?;
        scale = 0.5*(scale+local);
        digits.bytes[number] = b'0' + value;
        parity = (parity << 1) | family;
        let last_black_end = index + 4;
        if number == 1 && edges.quiet(last_black_end, scale) {
            let expected = ((digits.bytes[0]-b'0')*10+value)%4;
            let end = edges.edge(last_black_end)?;
            if expected != parity || ((end-start)/initial_scale - 20.).abs() > 2.2 { return None; }
            digits.len = 2;
            return Some((digits, end));
        }
        if number == 4 {
            if !edges.quiet(last_black_end, scale) { return None; }
            const PARITY: [u8;10] = [0b11000, 0b10100, 0b10010, 0b10001, 0b01100,
                0b00110, 0b00011, 0b01010, 0b01001, 0b00101];
            let [a,b,c,d,e] = digits.bytes.map(|v| v-b'0');
            let check = (3 * (a+c+e) + 9 * (b+d)) % 10;
            let end = edges.edge(last_black_end)?;
            if PARITY[usize::from(check)] != parity || ((end-start)/initial_scale - 47.).abs() > 4.0 { return None; }
            digits.len = 5;
            return Some((digits, end));
        }
        // Separators are observed white/black, never inferred from digit count.
        if !compatible(edges.width(last_black_end)?, 1., scale)
            || !compatible(edges.width(last_black_end+1)?, 1., scale) { return None; }
        index = last_black_end+2;
    }
    None
}

fn read_row(image: MatrixImage<'_>, plane: &Plane, y: f64, subtype: EanUpcSubtype,
    terminal_widths: &[i64; 4], row: &mut RowSamples, live: &mut impl FnMut() -> bool) -> Option<Observation> {
    row.count = 0;
    if !row.extend(image, plane, y, HEAD, live) { return None; }
    let (phase, levels) = guard_phase(row, plane.pitch)?;
    let minimum_gap = if subtype == EanUpcSubtype::UpcA { 9. } else { 7. };
    let mut reading: Option<Observation> = None;
    for fraction in [0.5, 0.43, 0.57] {
        if !live() { return None; }
        let threshold = levels.threshold(fraction);
        let Some((primary_end, pitch, exit)) = terminal_edges(row, phase, plane.pitch, threshold,
            levels, subtype, terminal_widths) else { continue; };
        // Do not sample an entire add-on span when the first observed mark
        // is outside the strictly bounded contiguous gap (the common bare case).
        let adjacent = (exit+1..row.count).take_while(|&i| coordinate(i-1) <= primary_end+12.5*pitch)
            .find(|&i| levels.is_ink(f64::from(row.gray[i]), threshold));
        let Some(adjacent) = adjacent else { continue; };
        if ((row.edge(adjacent, threshold)-primary_end)/pitch) < minimum_gap-0.5 { continue; }
        let stop = BEFORE + ((primary_end+66.*pitch)*SUBSAMPLES as f64).ceil() as usize;
        if !row.extend(image, plane, y, stop.min(CAPACITY), live) { return None; }
        let edges = Edges::acquire(row, exit, levels, threshold, live)?;
        let Some((digits, end)) = read_edges(&edges, primary_end, pitch, minimum_gap) else { continue; };
        let next = Observation { digits, y, primary_end, start: edges.crossings[0], end,
            pitch, levels, threshold };
        if let Some(previous) = reading {
            if previous.digits != next.digits || (previous.end-next.end).abs() > 1.25*pitch { return None; }
        } else { reading = Some(next); }
    }
    reading
}

fn agrees(a: Observation, b: Observation) -> bool {
    if a.digits != b.digits || (a.levels.ink < a.levels.space) != (b.levels.ink < b.levels.space) { return false; }
    let width = |o: Observation| o.end-o.primary_end;
    (width(a)-width(b)).abs() <= 2.2 * a.pitch.max(b.pitch)
}

/// Enclose the paired bars by intersecting the verified far edge with the
/// primary's longitudinal sides. Extend the transverse sides only if original
/// pixels show continuous add-on bars through and beyond those sides.
fn envelope(plane: &Plane, image: MatrixImage<'_>, readings: &[Option<Observation>],
    winner: Observation, live: &mut impl FnMut() -> bool) -> Option<[f64;8]> {
    let mut n = 0.;
    let (mut y, mut x, mut yy, mut xy) = (0.,0.,0.,0.);
    for p in readings.iter().flatten().copied().filter(|&p| agrees(p,winner)) {
        n += 1.; y += p.y; x += p.end; yy += p.y*p.y; xy += p.y*p.end;
    }
    let denominator = n*yy-y*y;
    if denominator <= 1e-8 || !live() { return None; }
    let slope = (n*xy-x*y)/denominator;
    let base = (x-slope*y)/n;
    if !slope.is_finite() || slope.abs() > 7.5 { return None; }
    let far = |v: f64| base+slope*v;
    if (far(0.)-winner.end).abs() > 6. || (far(1.)-winner.end).abs() > 6. { return None; }

    let bars_cross = |v: f64| -> bool {
        let pitch = winner.pitch;
        let adjust = far(v)-far(winner.y);
        let ink = |u: f64| plane.pixel(image, u+adjust, v)
            .map(|level| winner.levels.is_ink(level, winner.threshold));
        ink(winner.start+0.5*pitch) == Some(true)
            && ink(winner.start+1.5*pitch) == Some(false)
            && ink(winner.start+3.*pitch) == Some(true)
            && ink(winner.end-0.5*pitch) == Some(true)
            && ink(winner.end+0.75*pitch) == Some(false)
    };
    let mut extent = [0., 1.];
    for (i, sign) in [-1., 1.].into_iter().enumerate() {
        let bound = extent[i];
        let edge = readings.iter().flatten().copied().filter(|&p| agrees(p,winner))
            .min_by(|a,b| (-sign*a.y).total_cmp(&(-sign*b.y)))?.y;
        let mut last = edge;
        // Usually the add-on is strictly shorter. Its bars must be visible
        // across the primary boundary before any extension can be admitted.
        for step in 1..=48 {
            if step % 4 == 0 && !live() { return None; }
            let v = edge+sign*f64::from(step)/48.;
            if !bars_cross(v) { break; }
            last = v;
            if sign*(v-bound) > 0.33 { return None; }
        }
        if sign*(last-bound) > 1./48. { extent[i] = last; }
    }
    if !live() { return None; }
    let [top,bottom] = extent;
    let a = plane.map(0., top)?;
    let b = plane.map(plane.modules+far(top), top)?;
    let c = plane.map(plane.modules+far(bottom), bottom)?;
    let d = plane.map(0., bottom)?;
    Some([a[0],a[1],b[0],b[1],c[0],c[1],d[0],d[1]])
}

pub(crate) fn resolve(probe: Probe<'_>, mut live: impl FnMut() -> bool) -> Option<Attachment> {
    if !live() { return None; }
    let Probe { image, primary_corners, subtype, primary, support, minimum_votes } = probe;
    let (modules, digit_index) = match subtype {
        EanUpcSubtype::Ean13 | EanUpcSubtype::UpcA => (95., primary.len()-1),
        EanUpcSubtype::Ean8 => (67., 7),
        EanUpcSubtype::UpcE => (51., 6),
    };
    let digits = primary.as_bytes();
    let base = usize::from(digits[digit_index] - b'0') * 4;
    let mut terminal_widths = [0; 4];
    terminal_widths.copy_from_slice(&L_WIDTHS[base..base+4]);
    if subtype == EanUpcSubtype::UpcE {
        let check = usize::from(digits[7] - b'0');
        let parity = (UPCE_PARITIES[check] & 1) != 0;
        if parity ^ (digits[0] == b'1') { terminal_widths.reverse(); }
    }
    let plane = Plane::new(primary_corners, support, modules)?;
    let mut rays = [0.;ROWS];
    let mut count = 0;
    let mut readings = [None;ROWS];
    let mut row = RowSamples { gray: [0.;CAPACITY], count: 0 };
    // Start with actual primary consensus lines, supplement with spaced rows
    // across observed body height. The bank counts one observation per ray.
    let observed_rows = support.iter().filter_map(|t| plane.transverse(t.end));
    let spread = (0..ROWS).map(|i| (i as f64+0.5)/ROWS as f64);
    for y in observed_rows.chain(spread) {
        if count == ROWS { break; }
        if !live() { return None; }
        if !(0.0..=1.0).contains(&y) { continue; }
        let end = plane.map(modules, y)?;
        if rays[..count].iter().any(|&prior| plane.map(modules, prior)
            .is_some_and(|p| norm(sub(p,end)) < 2.)) { continue; }
        rays[count] = y;
        let mut expired = false;
        readings[count] = read_row(image, &plane, y, subtype, &terminal_widths, &mut row, &mut || {
            let active = live();
            expired |= !active;
            active
        });
        if expired { return None; }
        count += 1;
    }
    let readings = &readings[..count];
    let total = readings.iter().flatten().count();
    let mut best = None;
    for a in readings.iter().flatten().copied() {
        let votes = readings.iter().flatten().copied().filter(|&b| agrees(a,b)).count();
        if votes >= minimum_votes && votes*2 > total { best = Some(a); break; }
    }
    let best = best?;
    if readings.iter().flatten().copied().any(|a| !agrees(a,best)
        && readings.iter().flatten().copied().filter(|&b| !agrees(b,best) && agrees(a,b)).count() >= 2) {
        return None;
    }
    let corners = envelope(&plane, image, readings, best, &mut live)?;
    Some(Attachment { bytes: best.digits.bytes, length: best.digits.len, corners })
}
