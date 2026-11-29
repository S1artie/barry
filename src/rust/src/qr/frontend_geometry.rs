// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Pixel evidence specific to the physical QR layouts, independent of payload decoding.

use super::{BarryGray, QRFrontend, QrSourceIdentity, QrSubtype, QrSubtypeSet, perf_counter, quad_homography};
use crate::qr::{matrix::physical, numerics::barry_core__qr_sample_point};

const MODEL_1: QrSubtypeSet = QrSubtypeSet::EMPTY.with(QrSubtype::Model1);
const MODEL_2: QrSubtypeSet = QrSubtypeSet::EMPTY.with(QrSubtype::Model2);
const MICRO: QrSubtypeSet = QrSubtypeSet::EMPTY.with(QrSubtype::MicroQr);
const FULL: QrSubtypeSet = MODEL_1.with(QrSubtype::Model2);
const MICRO_SIZES: [i64; 4] = [11, 13, 15, 17];

pub(super) fn intersection(a: QrSubtypeSet, b: QrSubtypeSet) -> QrSubtypeSet {
    QrSubtypeSet::from_bits(a.bits() & b.bits()).expect("intersection of valid QR masks")
}

pub(super) fn valid_identity(identity: QrSourceIdentity) -> Option<QrSubtype> {
    if identity.valid() { QrSubtype::from_id(identity.subtype as u8) } else { None }
}

pub(super) fn valid_size(size: i64) -> bool {
    MICRO_SIZES.contains(&size) || ((21..=177).contains(&size) && (size - 21) % 4 == 0)
}

#[derive(Clone, Copy)]
pub(super) struct GridImage<'a> {
    pixels: BarryGray<'a>,
    width: i64,
    height: i64,
    stride: i64,
}

impl<'a> GridImage<'a> {
    pub(super) fn new(pixels: BarryGray<'a>, width: i64, height: i64, stride: i64) -> Self {
        Self { pixels, width, height, stride }
    }

    fn sample(self, h: &[f64], u: f64, v: f64) -> Option<f64> {
        let [x, y] = project(h, u, v)?;
        let mut value = [0.0];
        let mut valid = [0];
        barry_core__qr_sample_point(self.pixels, self.width, self.height, self.stride,
            x, y, &mut value, &mut valid, 0);
        (valid[0] != 0).then_some(value[0])
    }

    fn signal(self, h: &[f64], u: f64, v: f64, levels: Levels) -> Option<f64> {
        let value = self.sample(h, u, v)?;
        Some(if levels.polarity == 0 { levels.threshold - value } else { value - levels.threshold })
    }

    fn inside(self, x: f64, y: f64) -> bool {
        x >= 0.0 && y >= 0.0 && x <= self.width as f64 && y <= self.height as f64
    }
}

#[derive(Clone, Copy)]
struct Levels {
    threshold: f64,
    contrast: f64,
    polarity: i64,
}

impl Levels {
    fn cell(self, image: GridImage<'_>, h: &[f64], x: i64, y: i64) -> i64 {
        match image.signal(h, x as f64 + 0.5, y as f64 + 0.5, self) {
            Some(value) if value.abs() >= 2.0_f64.max(self.contrast * 0.025) => i64::from(value > 0.0),
            _ => -1,
        }
    }
}

fn project(h: &[f64], u: f64, v: f64) -> Option<[f64; 2]> {
    let w = 1.0 + h[6] * u + h[7] * v;
    if !w.is_finite() || w < 1e-5 {
        return None;
    }
    let x = (h[0] * u + h[1] * v + h[2]) / w;
    let y = (h[3] * u + h[4] * v + h[5]) / w;
    (x.is_finite() && y.is_finite()).then_some([x, y])
}

fn projected_square(h: &[f64], side: f64) -> Option<[f64; 8]> {
    let mut corners = [0.0; 8];
    for (i, (u, v)) in [(0.0, 0.0), (side, 0.0), (side, side), (0.0, side)].into_iter().enumerate() {
        corners[2 * i..][..2].copy_from_slice(&project(h, u, v)?);
    }
    Some(corners)
}

// In each of these side-length ranges the two models share their finder/timing
// layout. Sample the version/format and the fixed model-specific modules before
// considering the requested set; missing observations are not matches.
fn full_models(size: i64, mut cell: impl FnMut(i64, i64) -> i64) -> QrSubtypeSet {
    if size > 73 {
        return MODEL_2;
    }
    let format = physical::full_format(size, &mut cell)
        .or_else(|| physical::full_format(size, |x, y| cell(y, x)))
        .map(|(subtype, _)| subtype);
    let (extension_known, extension_errors) = physical::model1_extensions(size, &mut cell);
    if size == 21 {
        // V1 has a single four-module extension. It cannot on its own exclude
        // Model 2, whose arbitrary data may happen to contain that pattern.
        return match format {
            Some(QrSubtype::Model1) if extension_errors < 3 => MODEL_1,
            Some(QrSubtype::Model1) => QrSubtypeSet::EMPTY,
            Some(QrSubtype::Model2) => MODEL_2,
            _ if extension_errors >= 3 => MODEL_2,
            _ => FULL,
        };
    }
    let extension_count = 4 + 16 * physical::extension_origins(size).count() as i64;
    let extension_seen = extension_known * 4 >= 3 * extension_count;
    let model1 = extension_seen && extension_errors * 5 <= extension_known;
    let (alignment_known, alignment_errors) = physical::model2_alignments(size, &mut cell);
    let model2 = alignment_known >= 20 && alignment_errors * 6 <= alignment_known;
    let version2 = physical::model2_version(size, &mut cell);
    if version2 && (!model1 || format != Some(QrSubtype::Model1)) {
        return MODEL_2;
    }
    match (model1, model2, format) {
        (true, true, Some(QrSubtype::Model1)) => MODEL_1,
        (true, true, Some(QrSubtype::Model2)) => MODEL_2,
        (true, true, _) => FULL,
        (true, false, _) => MODEL_1,
        (false, true, _) => MODEL_2,
        (false, false, Some(QrSubtype::Model1)) => MODEL_1,
        (false, false, Some(QrSubtype::Model2)) => MODEL_2,
        (false, false, _) if extension_seen && extension_errors * 4 >= extension_known => MODEL_2,
        _ => FULL,
    }
}

/// Find an observed directed threshold crossing, relative to a module boundary.
fn crossing(image: GridImage<'_>, h: &[f64], levels: Levels, u: f64, v: f64,
    du: f64, dv: f64, before_dark: bool) -> Option<(f64, [f64; 2])> {
    let direction = if before_dark { 1.0 } else { -1.0 };
    let mut pos = -0.64;
    let mut previous = direction * image.signal(h, u + du * pos, v + dv * pos, levels)?;
    let first = previous;
    let mut best: Option<f64> = None;
    for i in 1..=8 {
        let next = -0.64 + 0.16 * f64::from(i);
        let sample = direction * image.signal(h, u + du * next, v + dv * next, levels)?;
        if previous >= 0.0 && sample < 0.0 {
            let edge = pos + (next - pos) * previous / (previous - sample);
            if best.is_none_or(|last| edge.abs() < last.abs()) {
                best = Some(edge);
            }
        }
        pos = next;
        previous = sample;
    }
    if first.min(-previous) < 3.0_f64.max(levels.contrast * 0.09) {
        return None;
    }
    let offset = best?;
    Some((offset, project(h, u + du * offset, v + dv * offset)?))
}

/// Collect only physical threshold crossings from the finder boundary.
fn finder_edges(frontend: &mut QRFrontend, image: GridImage<'_>, h: &[f64],
    levels: Levels, ox: f64, oy: f64) {
    for t in [1.75, 3.5, 5.25] {
        for (u, v, du, dv) in [(ox, oy + t, -1.0, 0.0), (ox + 7.0, oy + t, 1.0, 0.0),
            (ox + t, oy, 0.0, -1.0), (ox + t, oy + 7.0, 0.0, 1.0)] {
            if let Some((_, [x, y])) = crossing(image, h, levels, u, v, du, dv, true) {
                frontend._control(u, v, x, y);
            }
        }
    }
}

#[derive(Clone, Copy)]
struct Track {
    // Actual threshold crossings of module boundaries 7 through size inclusive.
    edges: [f64; 11],
    size: i64,
    slope: f64,
}

fn across(t: f64, slope: f64) -> f64 {
    0.5 + (t - 6.5) * slope
}

fn track_axes(vertical: bool, along: f64, normal: f64) -> (f64, f64) {
    if vertical { (normal, along) } else { (along, normal) }
}

fn timing_track(image: GridImage<'_>, h: &[f64], levels: Levels, vertical: bool, slope: f64,
    deadline: f64) -> Option<Track> {
    let sample = |t| {
        let (u, v) = track_axes(vertical, t, across(t, slope));
        image.signal(h, u, v, levels)
    };
    let mut previous_pos = 6.5;
    let mut previous_value = sample(previous_pos)?;
    let margin = 3.0_f64.max(levels.contrast * 0.10);
    if previous_value < margin {
        return None;
    }
    let mut dark = true;
    let mut edges = [0.0; 11];
    let mut count = 0;
    let mut pitch = 1.0;
    // Schmitt-level evidence avoids treating near-threshold chatter as runs.
    // The edge position is interpolated on the actual projected source track.
    for i in 1..=148 {
        if i % 16 == 1 && perf_counter() >= deadline {
            return None;
        }
        let t = 6.5 + f64::from(i) * 0.125;
        let Some(value) = sample(t) else {
            // A crop can remove most, but not all, of the quiet zone. The
            // terminal dark-to-light step and quiet samples must still exist.
            let size = 6 + count as i64;
            return (!dark && MICRO_SIZES.contains(&size) && previous_value <= -margin
                && previous_pos - edges[count - 1] >= 0.22 * pitch)
                .then_some(Track { edges, size, slope });
        };
        if dark != (value >= 0.0) && value.abs() >= margin {
            if count == edges.len() {
                return None;
            }
            // t may follow a sample in the threshold dead zone. Retain the
            // latest point that was still on the previous side of the edge.
            let fraction = previous_value / (previous_value - value);
            let edge = previous_pos + (t - previous_pos) * fraction;
            if count == 0 {
                if !(6.7..=7.65).contains(&edge) {
                    return None;
                }
            } else {
                let run = edge - edges[count - 1];
                if run < 0.53 * pitch || run > 1.55 * pitch {
                    return None;
                }
                pitch = 0.5 * (pitch + run);
            }
            edges[count] = edge;
            count += 1;
            dark = !dark;
        }
        if dark == (value >= 0.0) {
            previous_value = value;
            previous_pos = t;
        }
        if count == 0 {
            if t > 7.75 {
                return None;
            }
        } else if t - edges[count - 1] > 1.66 * pitch {
            let size = 6 + count as i64;
            return (!dark && MICRO_SIZES.contains(&size) && value <= -margin)
                .then_some(Track { edges, size, slope });
        }
    }
    None
}

/// Locate a physical step from a darker interior into the quiet zone. Probe
/// the actual observed light level, never pad the image at a clipped margin.
fn micro_body_edge(image: GridImage<'_>, h: &[f64], levels: Levels,
    u: f64, v: f64, du: f64, dv: f64) -> Option<[f64; 2]> {
    const STEP: f64 = 0.125;
    const FIRST: f64 = -0.875;
    let mut samples = [0.0; 17];
    let mut count = 0;
    for (i, sample) in samples.iter_mut().enumerate() {
        let offset = FIRST + i as f64 * STEP;
        let Some(value) = image.signal(h, u + offset * du, v + offset * dv, levels) else {
            break;
        };
        *sample = value;
        count += 1;
    }
    if count < 8 {
        return None;
    }
    let after = samples[count - 1];
    let previous_after = samples[count - 2];
    let margin = (levels.contrast * 0.17).max(12.0);
    if after > -margin || previous_after > -margin || (after - previous_after).abs() > margin {
        return None;
    }
    let stable_light = (after + previous_after) * 0.5;
    let i = (0..count - 2).rev().find(|&i| samples[i] > stable_light + margin)?;
    let inner = samples[i.saturating_sub(3)..=i].iter().copied().fold(samples[i], f64::max);
    let threshold = (inner + stable_light) * 0.5;
    let i = (0..count - 1).rev().find(|&i| samples[i] >= threshold && samples[i + 1] < threshold)?;
    let ratio = (samples[i] - threshold) / (samples[i] - samples[i + 1]);
    let offset = FIRST + (i as f64 + ratio) * STEP;
    if offset.abs() > 0.78 || FIRST + (count - 1) as f64 * STEP - offset < 0.15 {
        return None;
    }
    project(h, u + offset * du, v + offset * dv)
}

#[derive(Clone, Copy)]
struct OutlineLine {
    normal: [f64; 2],
    c: f64,
}

fn dot(a: [f64; 2], b: [f64; 2]) -> f64 {
    a[0] * b[0] + a[1] * b[1]
}

fn line_intersection(a: OutlineLine, b: OutlineLine) -> Option<[f64; 2]> {
    let determinant = a.normal[0] * b.normal[1] - a.normal[1] * b.normal[0];
    (determinant.abs() >= 0.25).then(||
        [(a.c * b.normal[1] - a.normal[1] * b.c) / determinant,
         (a.normal[0] * b.c - a.c * b.normal[0]) / determinant])
}

/// Fit a source-space outline, rejecting interior data-edge outliers by
/// requiring a separated consensus. Refit its inliers without extrapolating
/// the central finder shape.
fn outline_line(points: &[[f64; 2]], length: f64, pitch: f64) -> Option<OutlineLine> {
    let tolerance = (pitch * 0.14).clamp(0.45, 1.2);
    let mut best = None;
    for (i, &first) in points.iter().enumerate() {
        for &second in &points[i + 1..] {
            let dx = second[0] - first[0];
            let dy = second[1] - first[1];
            let span = dx.hypot(dy);
            if span < length * 0.27 {
                continue;
            }
            let normal = [-dy / span, dx / span];
            let c = dot(normal, first);
            let mut inliers = 0;
            let mut error = 0.0;
            for &p in points {
                let residual = (dot(normal, p) - c).abs();
                if residual <= tolerance {
                    inliers += 1;
                    error += residual * residual;
                }
            }
            if best.is_none_or(|(count, cost, _)| inliers > count || (inliers == count && error < cost)) {
                best = Some((inliers, error, OutlineLine { normal, c }));
            }
        }
    }
    let (support, _, seed) = best?;
    if support < 2 || support * 2 < points.len() {
        return None;
    }
    let tangent = [seed.normal[1], -seed.normal[0]];
    let (mut sum_u, mut sum_v, mut sum_uu, mut sum_uv) = (0.0, 0.0, 0.0, 0.0);
    for &p in points {
        let v = dot(seed.normal, p) - seed.c;
        if v.abs() <= tolerance {
            let u = dot(tangent, p);
            sum_u += u;
            sum_v += v;
            sum_uu += u * u;
            sum_uv += u * v;
        }
    }
    let n = support as f64;
    let slope = (n * sum_uv - sum_u * sum_v) / (n * sum_uu - sum_u * sum_u);
    let normal = [seed.normal[0] - slope * tangent[0], seed.normal[1] - slope * tangent[1]];
    let c = seed.c + (sum_v - slope * sum_u) / n;
    (c.is_finite() && slope.is_finite()).then_some(OutlineLine { normal, c })
}

/// Measure four sides in the seed's search bands. The whole-body side probes
/// look for paper; the finder probes instead see its one-module separator.
fn outline_quad(image: GridImage<'_>, h: &[f64], size: i64, levels: Levels,
    finder_only: bool, deadline: f64) -> Option<[f64; 8]> {
    let n = size as f64;
    let base = projected_square(h, n)?;
    let mut sides = [OutlineLine { normal: [0.0; 2], c: 0.0 }; 4];
    for (side, line) in sides.iter_mut().enumerate() {
        if perf_counter() >= deadline {
            return None;
        }
        let i = 2 * side;
        let j = (i + 2) % 8;
        let length = (base[i] - base[j]).hypot(base[i + 1] - base[j + 1]);
        let mut points = [[0.0; 2]; 17];
        let mut count = 0;
        for t in 0..size {
            if finder_only {
                if t == 0 || t == size - 1 {
                    continue;
                }
            } else if (side == 0 || side == 3) && (t == 7 || (t >= 8 && t % 2 != 0)) {
                continue;
            }
            let k = t as f64 + 0.5;
            let (u, v, du, dv) = match side {
                0 => (k, 0.0, 0.0, -1.0),
                1 => (n, k, 1.0, 0.0),
                2 => (k, n, 0.0, 1.0),
                _ => (0.0, k, -1.0, 0.0),
            };
            let p = if finder_only {
                crossing(image, h, levels, u, v, du, dv, true).map(|(_, p)| p)
            } else {
                micro_body_edge(image, h, levels, u, v, du, dv)
            };
            if let Some(p) = p {
                points[count] = p;
                count += 1;
            }
        }
        if finder_only && count < 3 {
            return None;
        }
        *line = outline_line(&points[..count], length, length / n)?;
    }
    let mut corners = [0.0; 8];
    for i in 0..4 {
        let p = line_intersection(sides[(i + 3) % 4], sides[i])?;
        corners[2 * i..][..2].copy_from_slice(&p);
    }
    Some(corners)
}

fn micro_patterns(image: GridImage<'_>, h: &[f64], size: i64, levels: Levels) -> Option<(i64, i64)> {
    let cell = |x, y| levels.cell(image, h, x, y);
    let mut errors = 0;
    let mut known = 0;
    for y in 0_i64..8 {
        for x in 0_i64..8 {
            let bit = cell(x, y);
            if bit >= 0 {
                let r = (x - 3).abs().max((y - 3).abs());
                let expected = i64::from(matches!(r, 0 | 1 | 3));
                errors += i64::from(bit != expected);
                known += 1;
            }
        }
    }
    if known < 59 || errors > 8 {
        return None;
    }
    for vertical in [false, true] {
        let track = |t| if vertical { cell(0, t) } else { cell(t, 0) };
        let mut misses = 0;
        for t in 8..size {
            let bit = track(t);
            misses += i64::from(bit != 1 - t % 2);
        }
        if misses > i64::from(size >= 15) || track(size - 1) != 1 {
            return None;
        }
        errors += misses;
        known += size - 8;
    }
    Some((known, errors))
}

fn micro_cells(image: GridImage<'_>, h: &[f64], size: i64, levels: Levels) -> Option<(i64, i64)> {
    let n = size as f64;
    let corners = projected_square(h, n)?;
    if !corners.chunks_exact(2).all(|p| image.inside(p[0], p[1])) {
        return None;
    }
    let quiet = |u, v| image.signal(h, u, v, levels)
        .map(|value| value < -(levels.contrast * 0.08).max(3.0));
    for vertical in [false, true] {
        // A short quiet zone is permissible only where cropping actually
        // removes the samples. Visible dark beyond a timing end contradicts it.
        let (u, v) = track_axes(vertical, n + 0.23, 0.5);
        if quiet(u, v) != Some(true) {
            return None;
        }
        let (u, v) = track_axes(vertical, n + 1.45, 0.5);
        if quiet(u, v) == Some(false) {
            return None;
        }
    }
    // A timing prefix with more modules on its far side is not another Micro.
    let mut outside = 0;
    for i in [2, size / 2, size - 2] {
        let t = i as f64 + 0.5;
        outside += i64::from(quiet(n + 0.23, t) == Some(true))
            + i64::from(quiet(t, n + 0.23) == Some(true));
    }
    if outside < 5 {
        return None;
    }
    micro_patterns(image, h, size, levels)
}

impl QRFrontend {
    pub(super) fn requested_geometry(&self) -> QrSubtypeSet {
        if self.source_hint.is_empty() { self.subtypes } else { intersection(self.subtypes, self.source_hint) }
    }

    fn levels(&self) -> Levels {
        Levels { threshold: self.threshold, contrast: self.contrast, polarity: self.polarity }
    }

    pub(super) fn full_subtypes(&self, image: GridImage<'_>, deadline: f64) -> QrSubtypeSet {
        if perf_counter() >= deadline {
            return QrSubtypeSet::EMPTY;
        }
        let levels = self.levels();
        full_models(self.size, |x, y| levels.cell(image, &self.homography, x, y))
    }

    pub(super) fn refine_model1(&mut self, image: GridImage<'_>, deadline: f64) {
        let size = self.size;
        let n = size as f64;
        let levels = self.levels();
        let base: [f64; 9] = self.homography[..9].try_into().expect("QR pose storage");
        self.control_count = 0;
        for (x, y) in [(0.0, 0.0), (n - 7.0, 0.0), (0.0, n - 7.0)] {
            if self._expired(deadline) {
                return;
            }
            finder_edges(self, image, &base, levels, x, y);
        }
        let mut distal = 0;
        // The lower-right black corner module and the dark outer extensions
        // have known light neighbors. Prefer these controls at the otherwise
        // unconstrained far corner, saving space for both timing tracks.
        let step = (physical::extension_origins(size).count() / 3).max(1);
        for t in std::iter::once(n - 0.5)
            .chain(physical::extension_origins(size).step_by(step).take(3).map(|i| i as f64 + 2.0)) {
            if self._expired(deadline) {
                return;
            }
            for (u, v, du, dv, before_dark) in [(n, t, 1.0, 0.0, true), (t, n, 0.0, 1.0, true),
                (n - 1.0, t, 1.0, 0.0, false), (t, n - 1.0, 0.0, 1.0, false)] {
                if let Some((_, [x, y])) = crossing(image, &base, levels, u, v, du, dv, before_dark) {
                    self._control(u, v, x, y);
                    distal += 1;
                }
            }
        }
        if distal < 3 {
            return;
        }
        for t in (8..size - 8).step_by(((size - 16) / 6).max(1) as usize) {
            if self.control_count >= 64 || self._expired(deadline) {
                break;
            }
            let t0 = t as f64;
            for (u, v, du, dv) in [(t0, 6.5, 1.0, 0.0), (6.5, t0, 0.0, 1.0)] {
                if let Some((_, [x, y])) = crossing(image, &base, levels, u, v, du, dv, t % 2 != 0) {
                    self._control(u, v, x, y);
                }
            }
        }
        if self.control_count < 16 || self._expired(deadline) {
            return;
        }
        if !self._solve() || projected_square(&self.homography, n).is_none()
            || self.full_subtypes(image, deadline) != MODEL_1 {
            self.homography[..9].copy_from_slice(&base);
        }
    }

    pub(super) fn micro_structure(&mut self, image: GridImage<'_>, deadline: f64) -> bool {
        if self._expired(deadline) || !MICRO_SIZES.contains(&self.size) {
            return false;
        }
        let Some((known, errors)) = micro_cells(image, &self.homography, self.size, self.levels()) else {
            return false;
        };
        self.structure_count = known;
        self.structure_error = errors as f64 / known as f64;
        self.geometry_subtypes = MICRO;
        !self._expired(deadline)
    }

    pub(super) fn fit_micro_anchor(&mut self, image: GridImage<'_>, anchor: usize, deadline: f64) -> bool {
        let base = anchor * 8;
        let [x, y, pitch, _, threshold, polarity, contrast, _]: [f64; 8] =
            self.finders[base..][..8].try_into().expect("QR finder record");
        let polarity = polarity as i64;
        // Even a cached positive status does not retain the fit for this anchor:
        // QRSourceFinder scratch may contain a different, more recent finder.
        let fit = self.source_finder.fit(&mut self.numerics, image.pixels, image.width, image.height,
            image.stride, x, y, pitch, threshold, polarity, deadline);
        if self._expired(deadline) {
            return false;
        }
        self.finder_source_states[anchor] = fit;
        self.finder_source_revisions[anchor] = self.finder_revisions[anchor] + 1;
        if fit != 1 {
            return false;
        }
        let Some(mut corners) = projected_square(&self.source_finder.homography, 7.0) else {
            return false;
        };
        self.threshold = threshold;
        self.contrast = contrast;
        self.polarity = polarity;
        let levels = self.levels();
        // The connected center is a reliable nomination, but quantization of
        // its small contour can tilt a long ray into the adjacent data row.
        // Take the timing axes from original-pixel outer finder edges when
        // all four have separated, coherent measurements.
        if let Some(observed) = outline_quad(image, &self.source_finder.homography,
            7, levels, true, deadline) {
            corners = observed;
        }
        let finder_error = self.source_finder.fit_error;
        let mut best: Option<(f64, i64, usize, [f64; 9])> = None;
        for origin in 0..4 {
            let finder = rotated_quad(&corners, origin);
            let mut projected = [0.0; 9];
            if !quad_homography(&finder, 7.0, 7.0, &mut projected, deadline) {
                continue;
            }
            // The 7-module fit can exaggerate small pixel errors when extended
            // to 17 modules; use a local affine seed as a second extrapolation.
            let parallelogram = [
                (finder[2] + finder[4] - finder[0] - finder[6]) / 14.0,
                (finder[6] + finder[4] - finder[0] - finder[2]) / 14.0,
                (3.0 * finder[0] + finder[2] + finder[6] - finder[4]) * 0.25,
                (finder[3] + finder[5] - finder[1] - finder[7]) / 14.0,
                (finder[7] + finder[5] - finder[1] - finder[3]) / 14.0,
                (3.0 * finder[1] + finder[3] + finder[7] - finder[5]) * 0.25,
                0.0, 0.0, 1.0,
            ];
            for seed in [projected, parallelogram] {
                if self._expired(deadline) {
                    return false;
                }
                let Some(horizontal) = track_candidates(image, &seed, levels, false, deadline) else {
                    continue;
                };
                let Some(vertical) = track_candidates(image, &seed, levels, true, deadline) else {
                    continue;
                };
                if horizontal.size != vertical.size {
                    continue;
                }
                self.size = horizontal.size;
                self.control_count = 0;
                finder_edges(self, image, &seed, levels, 0.0, 0.0);
                if self.control_count < 8 {
                    continue;
                }
                for (vertical, t) in [(false, horizontal), (true, vertical)] {
                    for i in 0..(t.size - 6) as usize {
                        let pos = t.edges[i];
                        let (su, sv) = track_axes(vertical, pos, across(pos, t.slope));
                        let (u, v) = track_axes(vertical, (i + 7) as f64, 0.5);
                        if let Some([x, y]) = project(&seed, su, sv) {
                            self._control(u, v, x, y);
                        }
                        if i > 1 && i % 2 == 0 {
                            let mid = 0.5 * (pos + t.edges[i - 1]);
                            let (u, v) = track_axes(vertical, (i + 6) as f64 + 0.5, 0.0);
                            let (su, sv) = track_axes(vertical, mid, across(mid, t.slope) - 0.5);
                            let (du, dv) = track_axes(vertical, 0.0, -1.0);
                            if let Some((_, [x, y])) = crossing(image, &seed, levels, su, sv, du, dv, true) {
                                self._control(u, v, x, y);
                            }
                        }
                    }
                }
                if !self._solve() || micro_patterns(image, &self.homography, self.size, levels).is_none() {
                    continue;
                }
                let base: [f64; 9] = self.homography[..9].try_into().expect("QR pose storage");
                let mut outline = self.refine_micro_outline(image, deadline);
                if outline && !self.micro_structure(image, deadline) {
                    self.homography[..9].copy_from_slice(&base);
                    outline = false;
                }
                if !outline && !self.micro_structure(image, deadline) {
                    continue;
                }
                let score = self.micro_score(image) + if outline { 0.0 } else { 0.02 };
                let fit = self.homography[..9].try_into().expect("QR pose storage");
                match best {
                    Some((old, size, old_origin, _)) if (old - score).abs() < 0.025
                        && (size != self.size || old_origin != origin) => return false,
                    Some((old, ..)) if old <= score => (),
                    _ => best = Some((score, self.size, origin, fit)),
                }
            }
        }
        let Some((score, size, _, fit)) = best else { return false };
        self.size = size;
        self.homography[..9].copy_from_slice(&fit);
        if !self.micro_structure(image, deadline) {
            return false;
        }
        self.source_error = finder_error + score;
        !self._expired(deadline) && self._body()
    }

    /// Refit from four observed outline lines before requiring quiet beyond
    /// the extrapolated far corner. No decoded metadata defines these edges.
    fn refine_micro_outline(&mut self, image: GridImage<'_>, deadline: f64) -> bool {
        let n = self.size as f64;
        let Some(corners) = outline_quad(image, &self.homography, self.size,
            self.levels(), false, deadline) else { return false };
        quad_homography(&corners, n, n, &mut self.homography, deadline)
    }

    fn micro_score(&self, image: GridImage<'_>) -> f64 {
        let levels = self.levels();
        let h = &self.homography;
        let valid = physical::micro_format(self.size, |x, y| levels.cell(image, h, x, y))
            .or_else(|| physical::micro_format(self.size, |x, y| levels.cell(image, h, y, x))).is_some();
        self.structure_error + if valid { 0.0 } else { 0.04 }
    }

    pub(super) fn fit_micro_quad(&mut self, image: GridImage<'_>, corners: &[f64], deadline: f64) -> bool {
        let mut best: Option<(f64, i64, usize, Levels, [f64; 9])> = None;
        for origin in 0..4 {
            let oriented = rotated_quad(corners, origin);
            for size in MICRO_SIZES {
                if self._expired(deadline) {
                    return false;
                }
                let n = size as f64;
                if !quad_homography(&oriented, n, n, &mut self.homography, deadline) {
                    continue;
                }
                let sample = |x, y| image.sample(&self.homography, x, y);
                let (mut dark, mut light) = (0.0, 0.0);
                let mut complete = true;
                for (u, v, d) in [(2.5, 2.5, true), (3.5, 3.5, true), (4.5, 4.5, true),
                    (1.5, 3.5, false), (3.5, 1.5, false), (5.5, 3.5, false)] {
                    let Some(value) = sample(u, v) else { complete = false; break };
                    if d { dark += value; } else { light += value; }
                }
                let contrast = (light - dark).abs() / 3.0;
                if !complete || contrast < 24.0 {
                    continue;
                }
                self.size = size;
                self.contrast = contrast;
                self.threshold = (dark + light) / 6.0;
                self.polarity = i64::from(dark > light);
                if self.micro_structure(image, deadline) {
                    let score = self.micro_score(image);
                    if let Some((old, old_size, old_origin, ..)) = best {
                        if (old - score).abs() < 0.025 && (size != old_size || origin != old_origin) {
                            return false;
                        }
                        if old <= score { continue; }
                    }
                    let h = self.homography[..9].try_into().expect("QR pose storage");
                    best = Some((score, size, origin, self.levels(), h));
                }
            }
        }
        let Some((score, size, _, levels, h)) = best else { return false };
        self.size = size;
        self.threshold = levels.threshold;
        self.contrast = levels.contrast;
        self.polarity = levels.polarity;
        self.homography[..9].copy_from_slice(&h);
        self.source_error = score;
        self.micro_structure(image, deadline) && self._body()
    }

    pub(super) fn micro_grid_points(&mut self, row: i64, offset: f64, deadline: f64) -> i64 {
        let mut count = 0;
        for x in 0..self.size {
            for (du, dv) in [(0.0, 0.0), (-offset, 0.0), (offset, 0.0), (0.0, -offset), (0.0, offset)] {
                self.points[count] = x as f64 + 0.5 + du;
                self.points[count + 1] = row as f64 + 0.5 + dv;
                count += 2;
            }
        }
        let n = count as i64 / 2;
        if self.numerics.project_points(&self.homography, &mut self.points, n, deadline) { n } else { -1 }
    }
}

fn track_candidates(image: GridImage<'_>, seed: &[f64], levels: Levels, vertical: bool,
    deadline: f64) -> Option<Track> {
    for slope in [0.0, -0.048, 0.048, -0.09, 0.09] {
        if let Some(track) = timing_track(image, seed, levels, vertical, slope, deadline) {
            return Some(track);
        }
    }
    None
}

pub(super) fn rotated_quad(corners: &[f64], origin: usize) -> [f64; 8] {
    std::array::from_fn(|i| corners[(2 * origin + i) % 8])
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::algorithm::{RecordPool, qr_source_expected};

    const SIDE: i64 = 169;
    const LIMIT: f64 = f64::INFINITY;

    fn render(size: i64, corners: &[f64; 8], inverted: bool,
        cell: impl Fn(i64, i64) -> i64) -> Vec<u8> {
        let mut h = [0.0; 9];
        assert!(quad_homography(corners, size as f64, size as f64, &mut h, LIMIT));
        let mut data = vec![0; (SIDE * SIDE) as usize];
        for y in 0..SIDE {
            for x in 0..SIDE {
                let (px, py) = (x as f64 + 0.5, y as f64 + 0.5);
                let (a, b, c) = (h[0] - px * h[6], h[1] - px * h[7], px - h[2]);
                let (d, e, f) = (h[3] - py * h[6], h[4] - py * h[7], py - h[5]);
                let denominator = a * e - b * d;
                let (u, v) = ((c * e - b * f) / denominator, (a * f - d * c) / denominator);
                let bit = if u >= 0.0 && v >= 0.0 && u < size as f64 && v < size as f64 {
                    cell(u as i64, v as i64)
                } else {
                    0
                };
                let gray = match bit { 1 => 18, 0 => 238, _ => 128 };
                data[(y * SIDE + x) as usize] = if inverted { 255 - gray } else { gray };
            }
        }
        data
    }

    fn micro_cell(x: i64, y: i64) -> i64 {
        if x <= 7 && y <= 7 {
            let r = (x - 3).abs().max((y - 3).abs());
            i64::from(matches!(r, 0 | 1 | 3))
        } else if x == 0 || y == 0 {
            1 - (x + y) % 2
        } else {
            // No usable format header or payload in this geometric witness.
            -1
        }
    }

    #[test]
    fn micro_timing_axes_follow_the_outer_finder_not_the_center_estimate() {
        let quad = [12.0, 12.0, 114.0, 12.0, 114.0, 114.0, 12.0, 114.0];
        let bytes = render(17, &quad, false, |x, y| {
            // Ink in the next data row and column must not be counted as timing.
            if y == 1 && x >= 8 { i64::from(matches!(x, 8 | 9 | 13 | 15)) }
            else if x == 1 && y >= 8 { i64::from(matches!(y, 9 | 14 | 16)) }
            else { micro_cell(x, y) }
        });
        let image = GridImage::new(BarryGray::new(&bytes), SIDE, SIDE, SIDE);
        let levels = Levels { threshold: 128.0, contrast: 220.0, polarity: 0 };
        let (s, c) = 5.0_f64.to_radians().sin_cos();
        let seed = [6.0 * c, -6.0 * s, 33.0 - 21.0 * (c - s),
            6.0 * s, 6.0 * c, 33.0 - 21.0 * (s + c), 0.0, 0.0, 1.0];
        let finder = outline_quad(image, &seed, 7, levels, true, LIMIT).unwrap();
        let mut refined = [0.0; 9];
        assert!(quad_homography(&finder, 7.0, 7.0, &mut refined, LIMIT));
        for vertical in [false, true] {
            assert_eq!(track_candidates(image, &refined, levels, vertical, LIMIT).map(|t| t.size), Some(17));
        }
    }

    #[test]
    fn micro_geometry_uses_both_original_tracks_and_a_finite_extent() {
        let mut records = RecordPool::new();
        let mut qr = QRFrontend::new(&mut records);
        let quad = [117.0, 18.0, 146.0, 112.0, 61.0, 141.0, 23.0, 48.0];
        for (index, size) in MICRO_SIZES.into_iter().enumerate() {
            let bytes = render(size, &quad, index % 2 == 1, micro_cell);
            let image = GridImage::new(BarryGray::new(&bytes), SIDE, SIDE, SIDE);
            assert!(qr.fit_micro_quad(image, &rotated_quad(&quad, index), LIMIT));
            assert_eq!((qr.size, qr.geometry_subtypes), (size, MICRO));
            assert!(!qr.fit_micro_quad(image, &quad, f64::NEG_INFINITY));
            qr._reset();
        }
        let bytes = render(13, &quad, false, |x, y| {
            if y == 0 && x >= 8 { 0 } else { micro_cell(x, y) }
        });
        assert!(!qr.fit_micro_quad(GridImage::new(BarryGray::new(&bytes), SIDE, SIDE, SIDE), &quad, LIMIT));
        let clipped = [-1.0, 16.0, 81.0, 16.0, 81.0, 94.0, -1.0, 94.0];
        let bytes = render(13, &clipped, false, micro_cell);
        assert!(!qr.fit_micro_quad(GridImage::new(BarryGray::new(&bytes), SIDE, SIDE, SIDE), &clipped, LIMIT));
    }

    #[test]
    fn source_locates_headerless_micro_and_rejects_a_lone_finder() {
        let quad = [24.0, 28.0, 102.0, 28.0, 102.0, 106.0, 24.0, 106.0];
        let mut records = RecordPool::new();
        let mut qr = QRFrontend::new(&mut records);
        let bytes = render(13, &quad, false, micro_cell);
        let pixels = BarryGray::new(&bytes);
        qr.set_subtypes(MICRO);
        assert_eq!(qr.locate(&records, pixels, SIDE, SIDE, SIDE, LIMIT, 8), 1);
        let region = qr.regions.get(&records, 0).borrow();
        assert_eq!(region.qr_subtypes, MICRO);
        assert_eq!(region.matrix_size, 13);
        let corner_error = (0..4).map(|turn| region.corners.iter().zip(rotated_quad(&quad, turn))
            .map(|(a, b)| (a - b).abs()).fold(0.0, f64::max)).fold(f64::INFINITY, f64::min);
        eprintln!("headerless Micro source: maximum coordinate error {corner_error:.4} px");
        assert!(corner_error < 2.5, "fitted {:?}, reference {quad:?}", region.corners);
        drop(region);
        // The body still has three genuinely observed quiet pixels on the
        // right and bottom, half a module here, after this visible frame crop.
        let clipped = GridImage::new(pixels, 105, 109, SIDE);
        assert!(qr.fit_micro_quad(clipped, &quad, LIMIT));
        assert_eq!(qr.locate(&records, pixels, 105, 109, SIDE, LIMIT, 8), 1);
        qr.set_subtypes(MODEL_2);
        assert_eq!(qr.locate(&records, pixels, SIDE, SIDE, SIDE, LIMIT, 8), 0);
        qr.set_subtypes(MICRO);
        let bytes = render(13, &quad, true, |x, y| {
            if x < 8 && y < 8 { micro_cell(x, y) } else { 0 }
        });
        assert_eq!(qr.locate(&records, BarryGray::new(&bytes), SIDE, SIDE, SIDE, LIMIT, 8), 0);
    }

    #[test]
    fn model1_extension_proof_does_not_require_format_or_payload() {
        let size = 25;
        let model1 = |x, y| {
            if (23..=24).contains(&x) && (23..=24).contains(&y) {
                return i64::from(x == 24 && y == 24);
            }
            if (13..=16).contains(&x) && y >= 23 {
                return y - 23;
            }
            if (13..=16).contains(&y) && x >= 23 {
                return x - 23;
            }
            qr_source_expected(x, y, size)
        };
        assert_eq!(full_models(size, model1), MODEL_1);
        assert_eq!(full_models(21, |_, _| -1), FULL);
        let quad = [18.0, 18.0, 143.0, 18.0, 143.0, 143.0, 18.0, 143.0];
        let mut records = RecordPool::new();
        let mut qr = QRFrontend::new(&mut records);
        let bytes = render(size, &quad, false, model1);
        let pixels = BarryGray::new(&bytes);
        qr.set_subtypes(MODEL_2);
        assert_eq!(qr.locate(&records, pixels, SIDE, SIDE, SIDE, LIMIT, 8), 0);
        qr.set_subtypes(MODEL_1);
        assert_eq!(qr.locate(&records, pixels, SIDE, SIDE, SIDE, LIMIT, 8), 1);
        let region = qr.regions.get(&records, 0).borrow();
        assert_eq!(region.qr_subtypes, MODEL_1);
        assert_eq!(region.matrix_size, size);
    }
}
