// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
use super::{Candidate, Image};
use crate::clock::perf_counter;

const MIN_EDGES: usize = 8;
const MIN_ROWS: usize = 3;
const MAX_REFINEMENTS: usize = 24;
const MAX_PROBES: usize = 29;
const REVERSAL: f32 = 14.0;

// t runs across the stripes, s along them, in original-image pixels.
#[derive(Clone, Copy)]
struct Frame {
    dx: f64,
    dy: f64,
    rx: f64,
    ry: f64,
}

impl Frame {
    fn index(self, t: f64, s: f64) -> [f64; 2] {
        [self.rx + t * self.dx - s * self.dy, self.ry + t * self.dy + s * self.dx]
    }

    fn interval(self, s: f64) -> Option<(f64, f64)> {
        let mut lo = f64::NEG_INFINITY;
        let mut hi = f64::INFINITY;
        for (rate, offset, radius) in [(self.dx, -s * self.dy, self.rx), (self.dy, s * self.dx, self.ry)] {
            if rate.abs() < 1e-12 {
                if offset.abs() > radius {
                    return None;
                }
            } else {
                let a = (-radius - offset) / rate;
                let b = (radius - offset) / rate;
                lo = lo.max(a.min(b));
                hi = hi.min(a.max(b));
            }
        }
        (lo <= hi).then_some((lo, hi))
    }
}

fn sample(image: Image<'_>, x: f64, y: f64) -> f32 {
    let x = x.clamp(0.0, (image.width - 1) as f64);
    let y = y.clamp(0.0, (image.height - 1) as f64);
    let ix = x as usize;
    let iy = y as usize;
    let jx = (ix + 1).min(image.width - 1);
    let jy = (iy + 1).min(image.height - 1);
    let fx = (x - ix as f64) as f32;
    let fy = (y - iy as f64) as f32;
    let a = image.at(ix, iy) as f32;
    let b = image.at(ix, jy) as f32;
    let top = a + fx * (image.at(jx, iy) as f32 - a);
    let bottom = b + fx * (image.at(jx, jy) as f32 - b);
    top + fy * (bottom - top)
}

#[derive(Clone, Copy)]
struct Edge {
    t: f64,
    sign: i8,
    contrast: f32,
}

fn emit_edge(samples: &[f32], from: usize, to: usize, sign: i8, start: f64, step: f64, min_peak: f32, out: &mut Vec<Edge>) {
    let gradient = |i: usize| (samples[i + 1] - samples[i]) * sign as f32;
    let mut peak = 0.0;
    let mut crest = from;
    for i in from..to {
        let g = gradient(i);
        if g > peak {
            peak = g;
            crest = i;
        }
    }
    // Do not turn gradual illumination ramps into stripe boundaries.
    if peak < min_peak {
        return;
    }
    let mut weight = 0.0;
    let mut position = 0.0;
    for i in from.max(crest.saturating_sub(2))..to.min(crest + 3) {
        let w = gradient(i);
        if w >= peak * 0.55 {
            weight += w;
            position += ((i as f64 - crest as f64) as f32) * w;
        }
    }
    out.push(Edge {
        t: start + (crest as f64 + 0.5 + (position / weight) as f64) * step,
        sign,
        contrast: (samples[to] - samples[from]).abs(),
    });
}

fn transitions(samples: &[f32], start: f64, step: f64, retail: bool) -> Vec<Edge> {
    // Finer sampling measures smaller changes per sample. Keep the peak test
    // but admit smaller signed reversals so one weak run cannot hide its neighbor.
    let (reversal, min_peak) = if retail { (6.0, 2.75) } else { (REVERSAL, 4.5) };
    let mut out = Vec::new();
    let (mut low, mut high) = (0, 0);
    let (mut from, mut extreme, mut sign) = (0, 0, 0i8);
    for (i, &v) in samples.iter().enumerate().skip(1) {
        if sign == 0 {
            if v < samples[low] {
                low = i;
            }
            if v > samples[high] {
                high = i;
            }
            if samples[high] - samples[low] >= reversal {
                if low < high {
                    (from, extreme, sign) = (low, high, 1);
                } else {
                    (from, extreme, sign) = (high, low, -1);
                }
            }
        } else {
            let delta = (v - samples[extreme]) * sign as f32;
            if delta > 0.0 {
                extreme = i;
            } else if delta <= -reversal {
                emit_edge(samples, from, extreme, sign, start, step, min_peak, &mut out);
                (from, extreme, sign) = (extreme, i, -sign);
            }
        }
    }
    if sign != 0 {
        emit_edge(samples, from, extreme, sign, start, step, min_peak, &mut out);
    }
    out
}

struct Group {
    start: usize,
    end: usize,
    track: usize,
}

struct Row {
    s: f64,
    edges: Vec<Edge>,
    groups: Vec<Group>,
}

impl Row {
    fn sequence(&self, group: usize) -> &[Edge] {
        let g = &self.groups[group];
        &self.edges[g.start..g.end]
    }
}

fn nearby_gap(edges: &[Edge], from: usize, to: usize) -> Option<f64> {
    let n = to - from;
    if n < 2 {
        return None;
    }
    let mut gaps = [0.0; 4];
    for i in 0..n - 1 {
        gaps[i] = edges[from + i + 1].t - edges[from + i].t;
    }
    let gaps = &mut gaps[..n - 1];
    gaps.sort_unstable_by(f64::total_cmp);
    Some(gaps[(gaps.len() - 1) / 2])
}

fn groups(edges: &[Edge], step: f64) -> Vec<Group> {
    let mut out = Vec::new();
    let mut start = 0;
    for i in 1..edges.len() {
        let gap = edges[i].t - edges[i - 1].t;
        let quiet = if gap > 4.5 * step {
            let left = nearby_gap(edges, i.saturating_sub(5).max(start), i);
            let right = nearby_gap(edges, i, (i + 5).min(edges.len()));
            match (left, right) {
                (Some(a), Some(b)) => gap > (4.8 * a.min(b)).max(2.8 * a.max(b)),
                (Some(a), None) | (None, Some(a)) => gap > 4.8 * a,
                (None, None) => true,
            }
        } else {
            false
        };
        if quiet || edges[i].sign == edges[i - 1].sign {
            if i - start >= MIN_EDGES {
                out.push(Group { start, end: i, track: usize::MAX });
            }
            start = i;
        }
    }
    if edges.len() - start >= MIN_EDGES {
        out.push(Group { start, end: edges.len(), track: usize::MAX });
    }
    out
}

fn scan(image: Image<'_>, frame: Frame, s: f64, step: f64, samples: &mut Vec<f32>) -> Row {
    let Some(interval) = frame.interval(s) else {
        return Row { s, edges: Vec::new(), groups: Vec::new() };
    };
    scan_interval(image, frame, s, step, interval, samples, false)
}

fn scan_interval(image: Image<'_>, frame: Frame, s: f64, step: f64, (lo, hi): (f64, f64), samples: &mut Vec<f32>, retail: bool) -> Row {
    let start = (lo / step).ceil() * step;
    if hi - start >= (MIN_EDGES - 1) as f64 * step {
        let n = ((hi - start) / step) as usize + 1;
        samples.clear();
        for i in 0..n {
            let [x, y] = frame.index(start + i as f64 * step, s);
            samples.push(sample(image, x, y));
        }
        let edges = transitions(samples, start, step, retail);
        let groups = groups(&edges, step);
        if !groups.is_empty() {
            return Row { s, edges, groups };
        }
    }
    Row { s, edges: Vec::new(), groups: Vec::new() }
}

fn edge_span(edges: &[Edge]) -> (f64, f64) {
    (edges[0].t, edges[edges.len() - 1].t)
}

fn match_edges(a: &[Edge], b: &[Edge], shift: f64, scale: f64, tolerance: f64) -> f64 {
    let mut j = 0;
    let mut count = 0;
    let mut agreement = 0.0;
    let (mut first, mut last) = (0.0, 0.0);
    for e in a {
        let prediction = e.t * scale + shift;
        while j < b.len() && b[j].t < prediction - tolerance {
            j += 1;
        }
        let mut winner = None;
        let mut error = tolerance;
        for (offset, candidate) in b[j..].iter().enumerate() {
            if candidate.t > prediction + tolerance {
                break;
            }
            let residual = (candidate.t - prediction).abs();
            if candidate.sign == e.sign && residual <= error {
                winner = Some(j + offset);
                error = residual;
            }
        }
        if let Some(index) = winner {
            j = index + 1;
            if count == 0 {
                first = e.t;
            }
            last = e.t;
            count += 1;
            agreement += 1.0 - 0.25 * error / tolerance;
        }
    }
    let (lo, hi) = edge_span(a);
    let n = a.len().max(b.len());
    if count < 6 || count * 5 < n * 3 || last - first < (hi - lo) * 0.52 {
        0.0
    } else {
        agreement / n as f64
    }
}

fn affinity(a: &[Edge], b: &[Edge], ds: f64, step: f64) -> f64 {
    let (a0, a1) = edge_span(a);
    let (b0, b1) = edge_span(b);
    if a1.min(b1) - a0.max(b0) < 0.52 * (a1 - a0).max(b1 - b0) {
        return 0.0;
    }
    let motion = 0.65 * ds + 1.4 * step;
    let tolerance = 0.85 * step + 0.09 * ds;
    let (left, right) = (b0 - a0, b1 - a1);
    let mut score = match_edges(a, b, 0.0, 1.0, tolerance + 0.16 * ds);
    if score > 0.94 {
        return score;
    }
    if left.abs() <= motion && right.abs() <= motion {
        let scale = (b1 - b0) / (a1 - a0);
        score = score.max(match_edges(a, b, b0 - a0 * scale, scale, tolerance));
    } else {
        // A line grazing one end can lose outer transitions on only one side.
        for shift in [left, right] {
            if shift.abs() <= motion {
                score = score.max(match_edges(a, b, shift, 1.0, tolerance));
            }
        }
    }
    score
}

#[derive(Clone, Copy)]
struct Observation {
    row: usize,
    group: usize,
}

struct Track {
    first: Observation,
    rest: Vec<Observation>,
    agreement: f64,
}

impl Track {
    fn len(&self) -> usize {
        1 + self.rest.len()
    }

    fn at(&self, index: usize) -> Observation {
        if index == 0 { self.first } else { self.rest[index - 1] }
    }

    fn last(&self) -> Observation {
        self.rest.last().copied().unwrap_or(self.first)
    }
}

fn link(rows: &[Row], row: &mut Row, tracks: &mut Vec<Track>, pitch: f64, step: f64, min_agreement: f64) {
    let now = rows.len();
    let mut cursors = [0; 2];
    for group in 0..row.groups.len() {
        let sequence = row.sequence(group);
        let (lo, hi) = edge_span(sequence);
        let mut best = (0.0, usize::MAX, 0.0);
        for skip in 1..=now.min(2) {
            let old = &rows[now - skip];
            let cursor = &mut cursors[skip - 1];
            while *cursor < old.groups.len() && edge_span(old.sequence(*cursor)).1 < lo {
                *cursor += 1;
            }
            for prev in *cursor..old.groups.len() {
                let earlier = old.sequence(prev);
                if earlier[0].t > hi {
                    break;
                }
                let id = old.groups[prev].track;
                if tracks[id].last().row != now - skip {
                    continue;
                }
                let agreement = affinity(earlier, sequence, pitch * skip as f64, step);
                let rank = agreement * if skip == 1 { 1.0 } else { 0.92 };
                if agreement >= min_agreement && rank > best.0 {
                    best = (rank, id, agreement);
                }
            }
        }
        let current = Observation { row: now, group };
        let id = if best.1 == usize::MAX {
            tracks.push(Track { first: current, rest: Vec::new(), agreement: 0.0 });
            tracks.len() - 1
        } else {
            tracks[best.1].rest.push(current);
            tracks[best.1].agreement += best.2;
            best.1
        };
        row.groups[group].track = id;
    }
}

fn observation<'a>(rows: &'a [Row], at: Observation) -> (&'a Row, &'a [Edge]) {
    let row = &rows[at.row];
    (row, row.sequence(at.group))
}

fn median(values: &mut [f64]) -> f64 {
    values.sort_unstable_by(f64::total_cmp);
    values[values.len() / 2]
}

// The initial stripe direction comes from the repeatedly observed outside edges,
// robust to a few scan lines whose endpoint runs were lost to clipping or blur.
fn initial_slopes(rows: &[Row], track: &Track) -> [f64; 2] {
    let mut left = [0.0; 28];
    let mut right = [0.0; 28];
    let n = track.len().min(8);
    let mut count = 0;
    for a in 0..n {
        let (r, ea) = observation(rows, track.at(a * (track.len() - 1) / (n - 1)));
        let (la, ra) = edge_span(ea);
        for b in a + 1..n {
            let (q, eb) = observation(rows, track.at(b * (track.len() - 1) / (n - 1)));
            let (lb, rb) = edge_span(eb);
            left[count] = (lb - la) / (q.s - r.s);
            right[count] = (rb - ra) / (q.s - r.s);
            count += 1;
        }
    }
    [median(&mut left[..count]).clamp(-0.65, 0.65), median(&mut right[..count]).clamp(-0.65, 0.65)]
}

struct Probe {
    seed: Edge,
    left: f64,
    right: f64,
    search: f64,
}

fn response(image: Image<'_>, frame: Frame, probe: &Probe, t: f64, s: f64) -> Option<f64> {
    let a = frame.index(t - probe.left, s);
    let b = frame.index(t + probe.right, s);
    let x_max = (image.width - 1) as f64;
    let y_max = (image.height - 1) as f64;
    if [a, b].iter().any(|&[x, y]| x < 0.0 || x > x_max || y < 0.0 || y > y_max) {
        return None;
    }
    Some(((sample(image, b[0], b[1]) - sample(image, a[0], a[1])) * probe.seed.sign as f32) as f64)
}

#[derive(Default)]
struct Fit {
    n: f64,
    s: f64,
    t: f64,
    ss: f64,
    st: f64,
}

impl Fit {
    fn add(&mut self, s: f64, t: f64) {
        self.n += 1.0;
        self.s += s;
        self.t += t;
        self.ss += s * s;
        self.st += s * t;
    }

    fn slope(&self) -> f64 {
        (self.n * self.st - self.s * self.t) / (self.n * self.ss - self.s * self.s)
    }
}

struct Tracer<'a> {
    image: Image<'a>,
    frame: Frame,
    deadline: f64,
    seed_s: f64,
    step: f64,
    across: Option<(f64, f64)>,
    retail: bool,
}

impl Tracer<'_> {
    fn end(&self, probe: &Probe, limit: f64, direction: f64, slope: f64, threshold: f64, fit: &mut Fit) -> Option<[f64; 2]> {
        let mut last = [probe.seed.t, self.seed_s];
        let mut velocity = slope;
        let mut misses = 0;
        let count = ((limit - self.seed_s).abs() / self.step) as usize;
        let end_misses = if self.retail { 3 } else { 2 };
        for i in 1..=count {
            if i % 16 == 1 && perf_counter() >= self.deadline {
                return None;
            }
            let s = self.seed_s + direction * self.step * i as f64;
            let ds = s - last[1];
            let prediction = last[0] + velocity * ds;
            let mut best = (prediction, f64::NEG_INFINITY, 0.0);
            for offset in [0.0, -0.5, 0.5, -1.0, 1.0] {
                let t = prediction + offset * probe.search;
                if self.across.is_some_and(|(lo, hi)| t - probe.left < lo || t + probe.right > hi) {
                    if self.retail && offset == 0.0 {
                        return None;
                    }
                    continue;
                }
                let strength = match response(self.image, self.frame, probe, t, s) {
                    Some(strength) => strength,
                    None if self.retail && offset == 0.0 => return None,
                    None if self.retail => continue,
                    None => 0.0,
                };
                let rank = strength - offset.abs() * threshold * 0.45;
                if rank > best.1 {
                    best = (t, rank, strength);
                }
            }
            if best.2 >= threshold {
                velocity = (0.78 * velocity + 0.22 * (best.0 - last[0]) / ds).clamp(-0.75, 0.75);
                last = [best.0, s];
                fit.add(s - self.seed_s, best.0 - probe.seed.t);
                misses = 0;
            } else {
                misses += 1;
                if misses == end_misses {
                    break;
                }
            }
        }
        // A retry must see the edge disappear inside the sampled window.
        if self.retail && misses != end_misses {
            return None;
        }
        Some([last[0] + velocity * direction * self.step * 0.5, last[1] + direction * self.step * 0.5])
    }
}

struct Support {
    anchor: f64,
    slope: f64,
    top: [f64; 2],
    bottom: [f64; 2],
    contrast: f64,
}

#[derive(Clone, Copy)]
struct Rail {
    slope: f64,
    offset: f64,
}

impl Rail {
    fn agrees(self, point: [f64; 2], tolerance: f64) -> bool {
        (point[1] - (self.offset + self.slope * point[0])).abs() <= tolerance
    }

    fn meet(self, seed_s: f64, t: f64, slope: f64) -> [f64; 2] {
        let t = (t + slope * (self.offset - seed_s)) / (1.0 - slope * self.slope);
        [t, self.offset + self.slope * t]
    }
}

fn rail(support: &[Support], point: impl Fn(&Support) -> [f64; 2], width: f64) -> Option<Rail> {
    let mut slopes = [0.0; MAX_PROBES * (MAX_PROBES - 1) / 2];
    let mut n = 0;
    for (i, a) in support.iter().enumerate() {
        let a = point(a);
        for b in &support[i + 1..] {
            let b = point(b);
            if (b[0] - a[0]).abs() > 0.25 * width {
                slopes[n] = (b[1] - a[1]) / (b[0] - a[0]);
                n += 1;
            }
        }
    }
    if n == 0 {
        return None;
    }
    let slope = median(&mut slopes[..n]);
    if slope.abs() > 0.85 {
        return None;
    }
    let mut offsets = [0.0; MAX_PROBES];
    for (offset, item) in offsets.iter_mut().zip(support) {
        let [t, s] = point(item);
        *offset = s - slope * t;
    }
    Some(Rail { slope, offset: median(&mut offsets[..support.len()]) })
}

fn side_slope(probes: impl Iterator<Item = f64>) -> f64 {
    let mut slopes = [0.0; 5];
    let mut n = 0;
    for slope in probes.take(slopes.len()) {
        slopes[n] = slope;
        n += 1;
    }
    median(&mut slopes[..n])
}

fn refine(image: Image<'_>, deadline: f64, frame: Frame, rows: &[Row], track: &Track, pitch: f64, step: f64, window: Option<&RecoveryWindow>) -> Option<Candidate> {
    let retail = window.is_some_and(|window| window.retail);
    let (first, _) = observation(rows, track.first);
    let (last, _) = observation(rows, track.last());
    let span = last.s - first.s;
    let (reference, edges) = observation(rows, track.at(track.len() / 2));
    let (lo, hi) = edge_span(edges);
    let width = hi - lo;
    if !retail && span < 0.045 * width {
        return None;
    }
    let slopes = initial_slopes(rows, track);
    let extension = (0.30 * width + 2.0 * pitch).min(1.1 * span + 2.0 * pitch);
    let radius = frame.dy.abs() * frame.rx + frame.dx.abs() * frame.ry;
    let (upper, lower) = window.map_or(
        ((first.s - extension).max(-radius), (last.s + extension).min(radius)),
        |window| (window.along.0.max(-radius), window.along.1.min(radius)),
    );
    let fine_step = step.max((lower - upper) / 384.0);
    let tracer = Tracer { image, frame, deadline, seed_s: reference.s, step: fine_step, across: window.map(|window| window.across), retail };
    let mut support = Vec::new();
    let n = edges.len().min(MAX_PROBES);
    for k in 0..n {
        let i = k * (edges.len() - 1) / (n - 1);
        let edge = edges[i];
        let left_gap = edge.t - edges[i.saturating_sub(1)].t;
        let right_gap = edges[(i + 1).min(edges.len() - 1)].t - edge.t;
        let (left, right) = if i == 0 { (right_gap, right_gap) } else if i + 1 == edges.len() { (left_gap, left_gap) } else { (left_gap, right_gap) };
        let probe = Probe {
            seed: edge,
            left: (0.45 * left).clamp(0.40, 1.55 * step),
            right: (0.45 * right).clamp(0.40, 1.55 * step),
            search: (left.min(right) * 0.40).clamp(0.28, 0.85 * tracer.step),
        };
        let contrast = response(image, frame, &probe, edge.t, reference.s).unwrap_or(0.0);
        let (min_seed, min_trace) = if retail { (5.0, 3.0) } else { (10.0, 7.0) };
        if contrast < min_seed {
            continue;
        }
        let threshold = (contrast * 0.29).max(min_trace);
        let ratio = (edge.t - lo) / width;
        let slope = slopes[0] + ratio * (slopes[1] - slopes[0]);
        let mut fit = Fit::default();
        fit.add(0.0, 0.0);
        let ends = tracer.end(&probe, upper, -1.0, slope, threshold, &mut fit).and_then(|top| {
            tracer.end(&probe, lower, 1.0, slope, threshold, &mut fit).map(|bottom| (top, bottom))
        });
        let Some((top, bottom)) = ends else {
            if !retail || perf_counter() >= deadline {
                return None;
            }
            continue;
        };
        // A probe that still sees its stripe at a search limit did not find an end.
        if (upper > -radius && top[1] <= upper + 0.6 * fine_step)
            || (lower < radius && bottom[1] >= lower - 0.6 * fine_step)
        {
            continue;
        }
        if tracer.across.is_some_and(|(lo, hi)| {
            let guard = probe.left.max(probe.right) + fine_step;
            [top[0], bottom[0]].into_iter().any(|t| t <= lo + guard || t >= hi - guard)
        }) {
            continue;
        }
        let length = bottom[1] - top[1];
        let (min_length, min_samples) = if retail {
            ((span * 0.68).max(5.5), (0.72 * length / fine_step).max(7.0))
        } else if window.is_some() {
            ((span * 0.68).max(3.0 * fine_step), (0.72 * length / fine_step).max(5.0))
        } else {
            ((span * 0.56).max(2.0 * tracer.step), 4.0)
        };
        if length >= min_length && fit.n >= min_samples {
            support.push(Support { anchor: edge.t, slope: fit.slope(), top, bottom, contrast: contrast.min(edge.contrast as f64) });
        }
    }
    if support.len() < 6 || support.len() * 5 < n * 3 {
        return None;
    }
    let top = rail(&support, |p| p.top, width)?;
    let bottom = rail(&support, |p| p.bottom, width)?;
    let mut tolerance = 1.2 * tracer.step + 0.55 * pitch;
    let min_support = if window.is_some() { (2 * n).div_ceil(3).max(6) } else { n.div_ceil(2).max(6) };
    if window.is_some() {
        let mut inliers = support.iter().filter(|p| top.agrees(p.top, tolerance) && bottom.agrees(p.bottom, tolerance));
        let broad = inliers.next().zip(inliers.next_back()).is_some_and(|(first, last)| {
            last.anchor - first.anchor >= 0.76 * width && inliers.count() + 2 >= min_support
        });
        if !broad {
            // A straight quad approximates a curved end. Only a densely linked track
            // earns this allowance, and both fitted rails still need broad signed support.
            tolerance += (0.18 * span).min(0.08 * width);
        }
    }
    support.retain(|p| top.agrees(p.top, tolerance) && bottom.agrees(p.bottom, tolerance));
    if support.len() < min_support {
        return None;
    }
    if retail && support.windows(2).any(|pair| {
        let [a, b] = [&pair[0], &pair[1]];
        let gap = 0.2 * (b.anchor - a.anchor);
        b.top[0] - a.top[0] < gap || b.bottom[0] - a.bottom[0] < gap
    }) {
        return None;
    }
    let left = support.first()?.anchor;
    let right = support.last()?.anchor;
    if right - left < 0.76 * width {
        return None;
    }
    let dl = side_slope(support.iter().map(|p| p.slope));
    let dr = side_slope(support.iter().rev().map(|p| p.slope));
    let tl = top.meet(reference.s, left, dl);
    let tr = top.meet(reference.s, right, dr);
    let bl = bottom.meet(reference.s, left, dl);
    let br = bottom.meet(reference.s, right, dr);
    if tr[0] - tl[0] < 0.45 * width || br[0] - bl[0] < 0.45 * width || bl[1] - tl[1] < 2.0 || br[1] - tr[1] < 2.0 {
        return None;
    }
    let corners = [tl, tr, br, bl].map(|[t, s]| {
        let [x, y] = frame.index(t, s);
        [(x + 0.5).clamp(0.0, image.width as f64), (y + 0.5).clamp(0.0, image.height as f64)]
    });
    for i in 0..4 {
        let [a, b, c] = [corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4]];
        let turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
        if turn <= 0.0 {
            return None;
        }
    }
    let agreement = track.agreement / (track.len() - 1) as f64;
    let contrast = support.iter().map(|p| p.contrast).sum::<f64>() / support.len() as f64;
    let fill = track.len() as f64 / (track.last().row - track.first.row + 1) as f64;
    let score = agreement * fill * (support.len() as f64 / n as f64)
        * (1.0 + contrast / 30.0).ln()
        * (edges.len() as f64).ln()
        * (1.0 + span / pitch).ln();
    Some(Candidate { corners, score })
}

fn add_candidate(out: &mut Vec<Candidate>, candidate: Candidate) {
    if out.len() < 256 {
        out.push(candidate);
    } else if let Some((i, weakest)) = out.iter().enumerate().min_by(|a, b| a.1.score.total_cmp(&b.1.score)) {
        if candidate.score > weakest.score {
            out[i] = candidate;
        }
    }
}

pub(crate) fn detect(image: Image<'_>, deadline: f64) -> Vec<Candidate> {
    let mut out = Vec::new();
    if image.width < MIN_EDGES || image.height < MIN_EDGES {
        return out;
    }
    let size = image.width.max(image.height) as f64;
    let step = (size / 1280.0).max(1.0);
    let pitch = (image.width as f64 * image.height as f64 / (125_000.0 * step)).max(2.5 * step).max(size / 650.0);
    let mut samples = Vec::new();
    // Interleave orthogonal and diagonal directions so useful coverage arrives early.
    for angle in [0, 6, 3, 9, 1, 7, 4, 10, 2, 8, 5, 11] {
        let theta = angle as f64 * std::f64::consts::PI / 12.0;
        let (dy, dx) = theta.sin_cos();
        let frame = Frame { dx, dy, rx: (image.width - 1) as f64 * 0.5, ry: (image.height - 1) as f64 * 0.5 };
        let radius = dy.abs() * frame.rx + dx.abs() * frame.ry;
        let extent = (radius / pitch) as i32;
        let mut rows = Vec::new();
        let mut tracks = Vec::new();
        for line in -extent..=extent {
            if perf_counter() >= deadline {
                return out;
            }
            let mut row = scan(image, frame, line as f64 * pitch, step, &mut samples);
            link(&rows, &mut row, &mut tracks, pitch, step, 0.0);
            rows.push(row);
        }
        let mut ranked = Vec::new();
        for (id, track) in tracks.iter().enumerate() {
            if track.len() < MIN_ROWS {
                continue;
            }
            let (_, middle) = observation(&rows, track.at(track.len() / 2));
            ranked.push((track.agreement * (middle.len() as f64).ln(), id));
        }
        ranked.sort_unstable_by(|a, b| b.0.total_cmp(&a.0).then(a.1.cmp(&b.1)));
        for (_, id) in ranked.into_iter().take(MAX_REFINEMENTS) {
            if perf_counter() >= deadline {
                return out;
            }
            if let Some(candidate) = refine(image, deadline, frame, &rows, &tracks[id], pitch, step, None) {
                add_candidate(&mut out, candidate);
            }
        }
    }
    out
}

struct RecoveryWindow {
    across: (f64, f64),
    along: (f64, f64),
    core_t: (f64, f64),
    core_s: (f64, f64),
    retail: bool,
}

impl RecoveryWindow {
    fn new(frame: Frame, hint: [[f64; 2]; 4], retail: bool) -> Option<Self> {
        let [[tl, s_tl], [tr, s_tr], [br, s_br], [bl, s_bl]] = hint.map(|point| project(frame, point));
        let core_t = (0.5 * (tl + bl), 0.5 * (tr + br));
        let core_s = (0.5 * (s_tl + s_tr), 0.5 * (s_bl + s_br));
        let width = core_t.1 - core_t.0;
        let height = core_s.1 - core_s.0;
        if width < 8.0 || height < 5.0 {
            return None;
        }
        let pad_t = (0.22 * width + 0.12 * height).max(6.0);
        let pad_s = (0.36 * height + 0.10 * width).max(8.0);
        Some(Self {
            across: (tl.min(bl) - pad_t, tr.max(br) + pad_t),
            along: (s_tl.min(s_tr) - pad_s, s_bl.max(s_br) + pad_s),
            core_t,
            core_s,
            retail,
        })
    }

    fn association(&self, frame: Frame, candidate: &Candidate) -> Option<f64> {
        let [[tl, s_tl], [tr, s_tr], [br, s_br], [bl, s_bl]] = candidate.corners.map(|point| project(frame, point));
        let across = overlap(self.core_t, (0.5 * (tl + bl), 0.5 * (tr + br)));
        let along = overlap(self.core_s, (0.5 * (s_tl + s_tr), 0.5 * (s_bl + s_br)));
        (across >= 0.62 && along >= 0.54).then_some(across * along)
    }
}

fn project(frame: Frame, [x, y]: [f64; 2]) -> [f64; 2] {
    // Both hint and output are in pixel-edge coordinates; Frame indexes centers.
    let (x, y) = (x - 0.5 - frame.rx, y - 0.5 - frame.ry);
    [x * frame.dx + y * frame.dy, -x * frame.dy + y * frame.dx]
}

fn overlap(a: (f64, f64), b: (f64, f64)) -> f64 {
    (a.1.min(b.1) - a.0.max(b.0)).max(0.0) / (a.1 - a.0).max(b.1 - b.0)
}

pub(crate) fn recover(image: Image<'_>, hint: [[f64; 2]; 4], deadline: f64) -> Option<Candidate> {
    recover_with_scan(image, hint, deadline, false)
}

pub(crate) fn recover_retail(image: Image<'_>, hint: [[f64; 2]; 4], deadline: f64) -> Option<Candidate> {
    recover(image, hint, deadline).or_else(|| recover_with_scan(image, hint, deadline, true))
}

fn recover_with_scan(image: Image<'_>, hint: [[f64; 2]; 4], deadline: f64, retail: bool) -> Option<Candidate> {
    const LEGACY_STEP: f64 = 0.85;
    const MAX_ROWS: f64 = 80.0;
    const MAX_COLUMNS: f64 = 8192.0;
    const MAX_LOCAL_REFINEMENTS: usize = 6;

    if image.width.min(image.height) < MIN_EDGES || perf_counter() >= deadline
        || hint.iter().flatten().any(|value| !value.is_finite())
    {
        return None;
    }
    // Tensor supplies cyclic corners with the first and opposite edge across
    // the bars. The longest side need not be the direction to scan.
    let [a, b, c, d] = hint;
    let dx = (b[0] - a[0]) + (c[0] - d[0]);
    let dy = (b[1] - a[1]) + (c[1] - d[1]);
    let length = dx.hypot(dy);
    if !length.is_finite() || length < 16.0 {
        return None;
    }
    let frame = Frame { dx: dx / length, dy: dy / length, rx: (image.width - 1) as f64 * 0.5, ry: (image.height - 1) as f64 * 0.5 };
    let mut window = RecoveryWindow::new(frame, hint, retail)?;
    let t_radius = frame.dx.abs() * frame.rx + frame.dy.abs() * frame.ry;
    let s_radius = frame.dy.abs() * frame.rx + frame.dx.abs() * frame.ry;
    window.across = (window.across.0.max(-t_radius), window.across.1.min(t_radius));
    window.along = (window.along.0.max(-s_radius), window.along.1.min(s_radius));
    let width = window.across.1 - window.across.0;
    let height = window.along.1 - window.along.0;
    let step = if retail { 0.625 } else { LEGACY_STEP };
    if width < 8.0 || width > MAX_COLUMNS * LEGACY_STEP || height < 6.0 {
        return None;
    }
    // The retail retry interleaves rows but requires five instead of four.
    // Every other retail row is still at least three original pixels apart,
    // giving three rows with independent bilinear sample support.
    let (min_pitch, min_rows) = if retail { (1.5, 5) } else { (3.0, 4) };
    let pitch = (height / (MAX_ROWS - 1.0)).max(min_pitch);
    let count = (height / pitch).floor() as usize + 1;
    let start = 0.5 * (window.along.0 + window.along.1 - (count - 1) as f64 * pitch);
    let mut samples = Vec::new();
    let mut rows = Vec::with_capacity(count);
    let mut tracks = Vec::new();
    for line in 0..count {
        if perf_counter() >= deadline {
            return None;
        }
        let s = start + line as f64 * pitch;
        let mut row = if let Some((lo, hi)) = frame.interval(s) {
            scan_interval(image, frame, s, step, (lo.max(window.across.0), hi.min(window.across.1)), &mut samples, retail)
        } else {
            Row { s, edges: Vec::new(), groups: Vec::new() }
        };
        link(&rows, &mut row, &mut tracks, pitch, step, 0.71);
        rows.push(row);
    }

    let mut ranked = Vec::new();
    for track in &tracks {
        if track.len() < min_rows || track.len() * 5 < (track.last().row - track.first.row + 1) * 4 {
            continue;
        }
        let agreement = track.agreement / (track.len() - 1) as f64;
        let (_, middle) = observation(&rows, track.at(track.len() / 2));
        let across = overlap(window.core_t, edge_span(middle));
        let along = overlap(window.core_s, (rows[track.first.row].s - 0.5 * pitch, rows[track.last().row].s + 0.5 * pitch));
        if agreement >= 0.76 && across >= 0.58 && along >= 0.37 {
            ranked.push((track.agreement * (middle.len() as f64).ln() * across * along, track));
        }
    }
    ranked.sort_unstable_by(|a, b| b.0.total_cmp(&a.0).then(a.1.first.row.cmp(&b.1.first.row)).then(a.1.first.group.cmp(&b.1.first.group)));
    let mut best = None;
    for (_, track) in ranked.into_iter().take(MAX_LOCAL_REFINEMENTS) {
        if perf_counter() >= deadline {
            break;
        }
        if let Some(candidate) = refine(image, deadline, frame, &rows, track, pitch, step, Some(&window)) {
            if let Some(association) = window.association(frame, &candidate) {
                let strength = association * candidate.score;
                if best.as_ref().is_none_or(|&(score, _)| strength > score) {
                    best = Some((strength, candidate));
                }
            }
        }
    }
    best.map(|(_, candidate)| candidate)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flat_field_has_no_stripe_tracks() {
        let pixels = [124; 64 * 48];
        let image = Image { pixels: &pixels, width: 64, height: 48, stride: 64 };
        assert!(detect(image, perf_counter() + 30.0).is_empty());
    }

    fn test_frame(width: usize, height: usize, angle: f64) -> Frame {
        let (dy, dx) = angle.sin_cos();
        Frame { dx, dy, rx: (width - 1) as f64 * 0.5, ry: (height - 1) as f64 * 0.5 }
    }

    fn quad(frame: Frame, [lo, hi, top, bottom]: [f64; 4]) -> [[f64; 2]; 4] {
        [[lo, top], [hi, top], [hi, bottom], [lo, bottom]].map(|[t, s]| {
            let [x, y] = frame.index(t, s);
            [x + 0.5, y + 0.5]
        })
    }

    fn paint(image: &mut [u8], width: usize, frame: Frame, [lo, hi, top, bottom]: [f64; 4], curve: f64) {
        // Alternating runs with nonuniform widths, independent of any symbology.
        let dark = [(0.00, 0.06), (0.10, 0.18), (0.27, 0.33), (0.39, 0.44), (0.52, 0.62), (0.66, 0.72), (0.77, 0.82), (0.87, 0.91), (0.95, 1.00)];
        for (i, pixel) in image.iter_mut().enumerate() {
            let [t, s] = project(frame, [(i % width) as f64 + 0.5, (i / width) as f64 + 0.5]);
            let u = (t - lo) / (hi - lo);
            let bend = curve * (1.0 - (2.0 * u - 1.0).powi(2));
            if (top + bend..bottom + 0.65 * bend).contains(&s) && dark.iter().any(|&(a, b)| (a..b).contains(&u)) {
                *pixel = 38;
            }
        }
    }

    fn close_corners(candidate: Candidate, expected: [[f64; 2]; 4], tolerance: f64) -> bool {
        candidate.corners.iter().zip(expected).all(|(&[x, y], [u, v])| (x - u).hypot(y - v) < tolerance)
    }

    #[test]
    fn local_scans_correct_inexact_hint_with_curved_ends() {
        let (width, height) = (204, 172);
        let frame = test_frame(width, height, 0.37);
        let body = [-35.0, 29.0, -49.0, 48.0];
        let mut pixels = vec![218; width * height];
        paint(&mut pixels, width, frame, body, 9.0);
        let image = Image { pixels: &pixels, width, height, stride: width };
        let hint = quad(test_frame(width, height, 0.49), [-23.0, 30.0, -55.0, 39.0]);
        let candidate = recover(image, hint, perf_counter() + 30.0).expect("recover the measured stripe body");
        assert!(close_corners(candidate, quad(frame, body), 12.0), "{:?}", candidate.corners);
    }

    #[test]
    fn retail_scans_resolve_short_dim_tilted_bars() {
        let (width, height) = (100, 72);
        let frame = test_frame(width, height, 0.135);
        let body = [-20.0, 20.0, -5.0, 5.0];
        let mut pixels = vec![218; width * height];
        paint(&mut pixels, width, frame, body, 0.0);
        for pixel in &mut pixels {
            if *pixel == 38 {
                *pixel = 205;
            }
        }
        let image = Image { pixels: &pixels, width, height, stride: width };
        let hint = quad(test_frame(width, height, 0.16), [-23.0, 22.0, -6.5, 6.0]);
        let deadline = perf_counter() + 30.0;
        assert!(recover(image, hint, deadline).is_none());
        let candidate = recover_retail(image, hint, deadline).expect("find the dim but separately measured bars");
        assert!(close_corners(candidate, quad(frame, body), 2.75), "{:?}", candidate.corners);
        assert!(recover_retail(image, hint, perf_counter()).is_none());
    }

    #[test]
    fn retail_scans_reject_dim_stripes_without_observed_ends() {
        let (width, height) = (100, 72);
        let frame = test_frame(width, height, 0.135);
        let mut pixels = vec![218; width * height];
        paint(&mut pixels, width, frame, [-20.0, 20.0, -60.0, 60.0], 0.0);
        for pixel in &mut pixels {
            if *pixel == 38 {
                *pixel = 205;
            }
        }
        let image = Image { pixels: &pixels, width, height, stride: width };
        let hint = quad(frame, [-23.0, 22.0, -6.5, 6.0]);
        assert!(recover_retail(image, hint, perf_counter() + 30.0).is_none());
    }

    #[test]
    fn local_scans_reject_flat_field_long_edge_and_expired_hint() {
        let (width, height) = (118, 110);
        let frame = test_frame(width, height, 0.31);
        let body = [-33.0, 31.0, -35.0, 39.0];
        let hint = quad(frame, body);
        let mut pixels = vec![218; width * height];
        let deadline = perf_counter() + 30.0;
        let image = Image { pixels: &pixels, width, height, stride: width };
        assert!(recover(image, hint, deadline).is_none());
        for row in pixels.chunks_exact_mut(width) {
            row[..width / 2].fill(38);
        }
        let image = Image { pixels: &pixels, width, height, stride: width };
        assert!(recover(image, hint, deadline).is_none());
        pixels.fill(218);
        paint(&mut pixels, width, frame, body, 0.0);
        let image = Image { pixels: &pixels, width, height, stride: width };
        assert!(recover(image, hint, perf_counter()).is_none());
    }

    #[test]
    fn local_scans_keep_neighboring_bodies_separate() {
        let (width, height) = (240, 160);
        let frame = test_frame(width, height, 0.29);
        let bodies = [[-79.0, -17.0, -27.0, 28.0], [3.0, 64.0, -32.0, 25.0]];
        let mut pixels = vec![218; width * height];
        for body in bodies {
            paint(&mut pixels, width, frame, body, 0.0);
        }
        let image = Image { pixels: &pixels, width, height, stride: width };
        let deadline = perf_counter() + 30.0;
        for (body, hint) in bodies.into_iter().zip([[-72.0, -8.0, -32.0, 30.0], [-4.0, 61.0, -27.0, 30.0]]) {
            let candidate = recover(image, quad(frame, hint), deadline).expect("recover only the hinted body");
            assert!(close_corners(candidate, quad(frame, body), 5.0), "{:?}", candidate.corners);
        }
        // Each body is in the search window, but neither explains this broad hint.
        assert!(recover(image, quad(frame, [-90.0, 77.0, -33.0, 34.0]), deadline).is_none());
    }
}
