// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Geometry discovery and row sampling are separate from correction: only source-supported guards, row indicators and RAP progression establish a candidate. Pixel coordinates always refer to the borrowed original image. Fixed owner scratch is reused across calls; original absolute deadlines flow through acquisition, fitting and decoding.
//! Source-only stacked-barcode search and borrowed-image sampling.
use super::bilinear::{bilinear_masks, sample_column, sample_row};
use super::closed_tracks::{ClosedSearch, ClosedStep, REPRESENTATIVES};
use super::decoder::Pdf417Decoder;
use super::search::{BarSeed, TrackedSeed};
use super::tables::{CENTRE_RAP, MICRO_LAYOUTS, RUNS, SIDE_RAP, START, STOP};
use super::{Pdf417Candidate, Pdf417Status};
use crate::algorithm::*;
use crate::execution::MatrixImage;
use crate::{Pdf417Subtype, Pdf417SubtypeSet, Pdf417Variant};

const TRACK: usize = 8192;
const MAX_CANDIDATES: usize = 128;
const MAX_COMPONENTS: usize = 512;

/// Source-only guard evidence; no correction or decoded payload participates.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Framing {
    /// Observed Full start guard.
    Full,
    /// Observed side RAP with its normative catalogue index.
    Side { index: u8 },
    /// No complete admissible guard was observed.
    Unobserved,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum EdgeFit {
    Original,
    MicroStraight,
    MicroLocalContrast,
}

/// Internal scheduler result separating immediately continuable work from cooperative yields and terminal states.
enum SourceUnit {
    /// Another bounded internal unit may proceed.
    Continue,
    /// Return control to the owner before more source work.
    Yield,
    /// Terminal stop or completed acquisition for this scheduling call.
    Done,
}

const EMPTY: Pdf417Candidate = Pdf417Candidate {
    corners: [0.; 8],
    sampling_corners: [0.; 8],
    variant: Pdf417Variant::Full,
    rows: 0,
    columns: 0,
    error_correction_level: None,
    error_correction_codewords: 0,
    micro_layout: None,
    inverted: false,
    fit_error: 0.,
};

/// Dense-fitting seed: original-image contact, facing, module pitch, polarity and local threshold.
#[derive(Clone, Copy, Default)]
struct Seed {
    x: f64,
    y: f64,
    dx: f64,
    dy: f64,
    pitch: f64,
    inverted: bool,
    guard_modules: u8,
    threshold: f64,
}

/// Fitted physical bar endpoints with residual in pixels and observed sample count.
#[derive(Clone, Copy, Default)]
struct Edge {
    top: [f64; 2],
    bottom: [f64; 2],
    rms: f64,
    samples: usize,
}

/// Threshold-local memo of observed top/bottom slopes. Positive pitch distinguishes cached failure from an unused entry.
#[derive(Clone, Copy, Default)]
struct SlopeMemo {
    // Positive pitches distinguish an observed None from an empty entry.
    pitch: f64,
    slopes: Option<[f64; 2]>,
}

/// Threshold-dependent fitting memoization. Eviction only repeats source work.
#[derive(Clone, Copy, Default)]
struct BarComponent {
    edge: Edge,
    direction: [f64; 2],
    along: [f64; 2],
    length: f64,
    slopes: [SlopeMemo; 2],
    threshold: f64,
    pitch: f64,
    inverted: bool,
    accepted: bool,
}

/// Borrowed original grayscale image paired with a local threshold; no pixel storage is copied.
#[derive(Clone, Copy)]
struct Source<'a> {
    image: MatrixImage<'a>,
    threshold: f64,
}
impl<'a> std::ops::Deref for Source<'a> {
    type Target = MatrixImage<'a>;
    /// Expose the borrowed grayscale image while keeping threshold state alongside it.
    fn deref(&self) -> &Self::Target {
        &self.image
    }
}

/// Every variable-sized numerical workspace is allocated once by the owner.
pub(crate) struct PixelScratch {
    track: Box<[[f64; 2]; TRACK]>,
    // The source tile survives fitting: structural row observations use only
    // the first ninety entries, and the search owns the disjoint suffix.
    row_ids: Box<[i16; 90 + 4096]>,
    row_aux: [i16; 90],
    samples: usize,
    accepted_candidate: Option<Pdf417Candidate>,
    subtypes: Pdf417SubtypeSet,
    clip_a: [f64; 32],
    clip_b: [f64; 32],
}
impl PixelScratch {
    /// Allocate fixed numerical/candidate storage once; later image calls reuse buffers and retain no image borrow.
    pub(crate) fn new() -> Self {
        Self {
            track: Box::new([[0.; 2]; TRACK]),
            row_ids: Box::new([-1; 90 + 4096]),
            row_aux: [-1; 90],
            samples: 0,
            accepted_candidate: None,
            subtypes: Pdf417SubtypeSet::ALL,
            clip_a: [0.; 32],
            clip_b: [0.; 32],
        }
    }
    /// Apply standalone subtype selection before structural parsing or correction.
    pub(super) fn allows_variant(&self, variant: Pdf417Variant) -> bool {
        self.subtypes.contains(variant.subtype())
    }

    /// Gate the Full/Compact start or Micro RAP before admitting fitting work.
    fn allows_guard(&self, modules: usize) -> bool {
        self.subtypes.contains(if modules == 17 {
            Pdf417Subtype::Standard
        } else {
            Pdf417Subtype::MicroPdf417
        })
    }

    /// Invalidate the previously accepted geometry without clearing reusable numerical buffers.
    pub(crate) fn clear_candidate(&mut self) {
        self.accepted_candidate = None;
    }

    /// Try local structural parsing around the supplied original-image corners without whole-image search.
    fn probe_region(
        &mut self,
        image: MatrixImage<'_>,
        corners: &[f64; 8],
        context_scale: f64,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        if self.subtypes.is_empty() {
            return None;
        }
        let source = region_source(image, corners, deadline)?;
        for orientation in 0..4 {
            let q = std::array::from_fn(|axis| corners[(axis + 2 * orientation) % 8]);
            for inverted in [false, true] {
                if let Some(candidate) = self.supplied(source, q, inverted, context_scale, deadline)
                {
                    return Some(candidate);
                }
                if expired(deadline) {
                    return None;
                }
            }
        }
        None
    }
}

/// Compare the caller's absolute clock deadline without granting a fresh budget.
#[inline]
fn expired(deadline: f64) -> bool {
    crate::clock::perf_counter() >= deadline
}
/// Sample original grayscale bytes bilinearly in pixel-centre coordinates; outside support returns `None`.
#[inline]
fn gray_raw(image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
    let mut value = [0.];
    let mut valid = [0];
    barry_core__qr_sample_point(
        image.pixels,
        image.width,
        image.height,
        image.stride,
        x,
        y,
        &mut value,
        &mut valid,
        0,
    );
    if valid[0] == 0 {
        None
    } else {
        Some(value[0])
    }
}

/// Read the borrowed image without changing its locally estimated threshold.
#[inline]
fn gray(image: Source<'_>, x: f64, y: f64) -> Option<f64> {
    gray_raw(image.image, x, y)
}

// Each bit identifies one authoritative side RAP whose module is black.
// Intersecting these masks rejects impossible prefixes without a second catalogue.
/// Build per-module masks of normative side RAPs so impossible observed prefixes can be rejected incrementally.
const fn side_module_masks() -> [u64; 10] {
    let mut masks = [0; 10];
    let mut module = 0;
    while module < 10 {
        let mut index = 0;
        while index < SIDE_RAP.len() {
            if SIDE_RAP[index] & (1 << (9 - module)) != 0 {
                masks[module] |= 1u64 << index;
            }
            index += 1;
        }
        module += 1;
    }
    masks
}
const SIDE_MODULE_MASKS: [u64; 10] = side_module_masks();
const ALL_SIDE_RAPS: u64 = (1u64 << SIDE_RAP.len()) - 1;

/// Test all standalone PDF417 subtypes with a supplied physical source normal.
#[cfg(test)]
fn framing_oriented(
    image: MatrixImage<'_>,
    tracked: TrackedSeed,
    normal: [f64; 2],
    deadline: f64,
) -> Framing {
    framing_requested(image, tracked, normal, deadline, Pdf417SubtypeSet::ALL, &mut 0.)
}

/// Observe only requested subtype guards along the local source normal before admitting dense fitting.
fn framing_requested(
    image: MatrixImage<'_>,
    tracked: TrackedSeed,
    normal: [f64; 2],
    deadline: f64,
    subtypes: Pdf417SubtypeSet,
    side_pitch: &mut f64,
) -> Framing {
    let raw = tracked.observation;
    if deadline.is_nan()
        || subtypes.is_empty()
        || expired(deadline)
        || image.width <= 0
        || image.height <= 0
        || image.stride < image.width
        || !raw.width.is_finite()
        || raw.width <= 0.
        || !raw.point.iter().chain(raw.direction.iter()).all(|v| v.is_finite())
        || !raw.threshold.is_finite()
        || !(0. ..255.).contains(&raw.threshold)
        || !normal.iter().all(|v| v.is_finite())
    {
        return Framing::Unobserved;
    }
    // A minimal final row is sufficient; a missing source byte is never white.
    let source_len = (image.height - 1)
        .checked_mul(image.stride)
        .and_then(|offset| offset.checked_add(image.width))
        .and_then(|length| usize::try_from(length).ok());
    if !matches!(source_len, Some(length) if length <= image.pixels.len()) {
        return Framing::Unobserved;
    }
    // source_normal supplies a unit vector; do not normalize it a second time.
    let direction = normal;
    if direction[0] * raw.direction[0] + direction[1] * raw.direction[1] <= 0. {
        return Framing::Unobserved;
    }
    let source = Source { image, threshold: raw.threshold };
    let radius = (raw.width / 8.).max(1.75) * 1.2;
    let Some(origin) = boundary_until::<true>(
        source, raw.point, direction, radius, raw.inverted, true, deadline,
    ) else {
        return Framing::Unobserved;
    };
    // Before the first transition use the original contact ray bound. Once
    // its width is observed, the guard window needs no separate width pass.
    let mut total = (raw.width * 48.).ceil().max(128.) as usize;
    let mut at = 0;
    let mut edge_count = 0;
    let mut last = true;
    while at < total {
        if expired(deadline) {
            return Framing::Unobserved;
        }
        let count = (total - at).min(64);
        let (black, valid) = bilinear_masks(
            image, origin, direction, at, 1., 0.5, count, raw.threshold, raw.inverted,
        );
        let mask = if count == 64 { u64::MAX } else { (1u64 << count) - 1 };
        let first_unknown = ((!valid) & mask).trailing_zeros() as usize;
        let mut changes = (black ^ ((black << 1) | u64::from(last))) & valid & mask;
        while changes != 0 {
            let offset = changes.trailing_zeros() as usize;
            if offset >= first_unknown {
                return Framing::Unobserved;
            }
            let edge = (at + offset + 1) as f64 * 0.5 - 0.25;
            edge_count += 1;
            if edge_count == 1 {
                let window = (edge * 6.).max(42.);
                total = total.min(((window * 2.).ceil() as usize).saturating_sub(1));
            } else if edge_count == 6 && subtypes.contains(Pdf417Subtype::MicroPdf417) {
                let framing = source_guard::<false>(
                    source, origin, direction, edge, total as f64 * 0.5, raw.inverted, deadline,
                );
                if !matches!(framing, Framing::Unobserved) {
                    *side_pitch = edge / 10.;
                    return framing;
                }
            } else if edge_count == 8 && subtypes.contains(Pdf417Subtype::Standard) {
                return source_guard::<true>(
                    source, origin, direction, edge, total as f64 * 0.5, raw.inverted, deadline,
                );
            }
            changes &= changes - 1;
        }
        if first_unknown < count {
            return Framing::Unobserved;
        }
        last = black & (1u64 << (count - 1)) != 0;
        at += count;
    }
    Framing::Unobserved
}

/// Classify observed guard transitions as Full or exact side RAP; missing or ambiguous modules supply no framing evidence.
fn source_guard<const FULL: bool>(
    source: Source<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    edge: f64,
    last_sample: f64,
    inverted: bool,
    deadline: f64,
) -> Framing {
    let modules = if FULL { 17 } else { 10 };
    let pitch = edge / modules as f64;
    if pitch < 1.75 {
        return Framing::Unobserved;
    }
    let mut candidates = ALL_SIDE_RAPS;
    for module in 0..modules {
        if module % 8 == 0 && expired(deadline) {
            return Framing::Unobserved;
        }
        let distance = (module as f64 + 0.5) * pitch;
        let Some(value) = gray(
            source,
            origin[0] + direction[0] * distance,
            origin[1] + direction[1] * distance,
        ) else {
            return Framing::Unobserved;
        };
        // Threshold equality is neither physical polarity's module evidence.
        if value == source.threshold {
            return Framing::Unobserved;
        }
        let black = (value < source.threshold) != inverted;
        if FULL {
            if black != (START & (1 << (16 - module)) != 0) {
                return Framing::Unobserved;
            }
        } else {
            let mask = SIDE_MODULE_MASKS[module];
            candidates &= if black { mask } else { !mask };
            if candidates == 0 {
                return Framing::Unobserved;
            }
        }
    }
    // Inverted mask classification alone can call threshold equality black.
    // Require actual strict black support for the closing transition. One
    // following half-pixel probe can resolve an equality at a real edge, but
    // never skip unknown source or extend the admitted observation window.
    let mut closed = false;
    for distance in [edge + 0.25, edge + 0.75] {
        if distance > last_sample {
            break;
        }
        let Some(value) = gray(
            source,
            origin[0] + direction[0] * distance,
            origin[1] + direction[1] * distance,
        ) else {
            break;
        };
        if value == source.threshold {
            continue;
        }
        closed = (value < source.threshold) != inverted;
        break;
    }
    if !closed || expired(deadline) {
        return Framing::Unobserved;
    }
    if FULL {
        Framing::Full
    } else {
        Framing::Side { index: candidates.trailing_zeros() as u8 }
    }
}

#[cfg(test)]
#[path = "gradient_source_tests.rs"]
mod gradient_source_tests;

/// Estimate a local threshold from projected source levels and borrow the original image; invalid/expired geometry yields no source.
fn region_source<'a>(image: MatrixImage<'a>, q: &[f64; 8], deadline: f64) -> Option<Source<'a>> {
    let mut h = [0.; 9];
    if !crate::projective::quad_homography(q, 1., 1., &mut h, deadline) {
        return None;
    }
    let mut low = 255f64;
    let mut high = 0f64;
    for y in 0..11 {
        if expired(deadline) {
            return None;
        }
        for x in 0..11 {
            let p = map(&h, (x as f64 + 0.5) / 11., (y as f64 + 0.5) / 11.);
            if let Some(v) = gray_raw(image, p[0], p[1]) {
                low = low.min(v);
                high = high.max(v);
            }
        }
    }
    if high - low < 64. {
        None
    } else {
        Some(Source {
            image,
            threshold: (low + high) * 0.5,
        })
    }
}
/// Apply the local strict threshold and physical polarity; unknown source remains unknown.
#[inline]
fn dark(image: Source<'_>, x: f64, y: f64, inverted: bool) -> Option<bool> {
    gray(image, x, y).map(|v| (v < image.threshold) != inverted)
}
/// Project module/row coordinates through the supplied homography into original image pixels.
fn map(h: &[f64; 9], u: f64, v: f64) -> [f64; 2] {
    let mut p = [u, v];
    barry_core__qr_project_point(h, 0, &mut p, 0);
    p
}
/// Project one logical point and classify only a valid source sample.
fn bit(image: Source<'_>, h: &[f64; 9], u: f64, v: f64, inverted: bool) -> Option<bool> {
    let p = map(h, u, v);
    dark(image, p[0], p[1], inverted)
}
/// Accumulate the requested consecutive module centres into bits; any unknown centre aborts the observation.
fn pattern(
    image: Source<'_>,
    h: &[f64; 9],
    x: f64,
    y: f64,
    n: usize,
    inverted: bool,
) -> Option<u32> {
    let mut result = 0;
    for k in 0..n {
        result = (result << 1) | bit(image, h, x + k as f64 + 0.5, y, inverted)? as u32;
    }
    Some(result)
}

/// Sample one exact-length pattern in a linked component's already fitted
/// primary coordinate system. DataBar owns pose, separator and layout checks.
pub(crate) fn projected_pattern(
    image: MatrixImage<'_>, h: &[f64; 9], x: f64, y: f64, count: usize, threshold: f64,
) -> Option<u32> {
    if count == 0 || count > 32 {
        return None;
    }
    pattern(Source { image, threshold }, h, x, y, count, false)
}

/// Classify a short projected strip using its own observed ink and paper.
/// All centres must be inside the borrowed source, with measurable separation.
fn local_pattern<'a, const N: usize>(
    image: Source<'a>,
    h: &[f64; 9],
    x: f64,
    y: f64,
    inverted: bool,
) -> Option<(Source<'a>, u32)> {
    let mut samples = [0.; N];
    let (mut low, mut high) = (255f64, 0f64);
    for (k, sample) in samples.iter_mut().enumerate() {
        let p = map(h, x + k as f64 + 0.5, y);
        *sample = gray(image, p[0], p[1])?;
        low = low.min(*sample);
        high = high.max(*sample);
    }
    if high - low < 48. {
        return None;
    }
    let image = Source { threshold: (low + high) * 0.5, ..image };
    let mut bits = 0;
    for sample in samples {
        bits = (bits << 1) | u32::from((sample < image.threshold) != inverted);
    }
    Some((image, bits))
}

/// Check all required RAPs and quiet on one and the same projected row.
fn micro_local_row(
    image: Source<'_>, h: &[f64; 9], w: usize, y: f64, left: u32, right: u32,
    centre: Option<(usize, u32)>, inverted: bool,
) -> bool {
    local_pattern::<10>(image, h, 0., y, inverted).is_some_and(|(s, bits)| {
        bits == left && quiet(s, h, 0., y, 1., -1., inverted)
    }) && local_pattern::<11>(image, h, (w - 11) as f64, y, inverted).is_some_and(|(s, bits)| {
        bits == (right << 1 | 1) && quiet(s, h, w as f64, y, 1., 1., inverted)
    }) && centre.is_none_or(|(x, rap)| {
        local_pattern::<10>(image, h, x as f64, y, inverted).is_some_and(|(_, bits)| bits == rap)
    })
}

/// CC-B has MicroPDF row framing but its exact first word is the Composite
/// linkage marker, not a standalone MicroPDF mode. This checks framing and
/// the marker on two separated source profiles, not payload or ECC.
pub(crate) fn has_composite_linkage(image: MatrixImage<'_>, candidate: &Pdf417Candidate, deadline: f64) -> bool {
    if candidate.variant != Pdf417Variant::Micro || candidate.columns < 2 || expired(deadline) {
        return false;
    }
    let Some(layout) = candidate.micro_layout.and_then(|i| MICRO_LAYOUTS.get(usize::from(i))) else {
        return false;
    };
    let columns = usize::from(candidate.columns);
    let w = width(candidate.variant, columns);
    let mut map = [0.; 9];
    if !crate::projective::quad_homography(&candidate.sampling_corners, w as f64,
        f64::from(candidate.rows), &mut map, deadline) {
        return false;
    }
    let Some(source) = region_source(image, &candidate.sampling_corners, deadline) else { return false; };
    let side = |address| u32::from(SIDE_RAP[usize::from(address)]);
    let centre = (columns >= 3).then(|| (data_x(candidate.variant, columns, columns - 2) - 10,
        u32::from(CENTRE_RAP[usize::from(layout.centre_rap)])));
    let word_x = data_x(candidate.variant, columns, 0) as f64;
    [0.28, 0.72].into_iter().all(|y| !expired(deadline)
        && micro_local_row(source, &map, w, y, side(layout.left_rap), side(layout.right_rap),
            centre, candidate.inverted)
        && local_pattern::<17>(source, &map, word_x, y, candidate.inverted)
            .and_then(|(_, bits)| exact_word(bits, usize::from(layout.cluster))) == Some(920))
}

/// Estimate the threshold at a forecast edge from actual foreground and background samples.
fn edge_source(
    image: Source<'_>, p: [f64; 2], across: [f64; 2], span: f64, entering: bool, inverted: bool,
) -> Option<Source<'_>> {
    let x = across[0] * span;
    let y = across[1] * span;
    let a = gray(image, p[0] - x, p[1] - y)?;
    let b = gray(image, p[0] + x, p[1] + y)?;
    if if entering != inverted { a - b < 48. } else { b - a < 48. } {
        return None;
    }
    Some(Source { threshold: (a + b) * 0.5, ..image })
}
/// Require observed outward light support, rather than treating out-of-image samples as quiet space.
fn quiet(
    image: Source<'_>,
    h: &[f64; 9],
    edge: f64,
    y: f64,
    modules: f64,
    outward: f64,
    inverted: bool,
) -> bool {
    // Raster phase displaces the observed ink boundary from the fitted edge.
    // Measure the white run from that source transition; never from white fill.
    let mut previous = None;
    let mut boundary = None;
    let mut nearest = f64::INFINITY;
    for i in 0..=12 {
        let offset = -0.75 + i as f64 * 0.125;
        let current = bit(image, h, edge + outward * offset, y, inverted);
        if previous == Some(true) && current == Some(false) {
            let observed = offset - 0.0625;
            if observed.abs() < nearest {
                nearest = observed.abs();
                boundary = Some(observed);
            }
        }
        previous = current;
    }
    let Some(boundary) = boundary else {
        return false;
    };
    for k in 0..8 {
        let offset = boundary + modules * (k as f64 + 0.5) / 8.;
        if bit(image, h, edge + outward * offset, y, inverted) != Some(false) {
            return false;
        }
    }
    true
}
/// Return total horizontal module count including variant-specific framing; columns count data codewords.
pub(crate) fn width(variant: Pdf417Variant, columns: usize) -> usize {
    match variant {
        Pdf417Variant::Full => 17 * (columns + 4) + 1,
        Pdf417Variant::Compact => 17 * (columns + 2) + 1,
        Pdf417Variant::Micro => 17 * columns + 21 + if columns >= 3 { 10 } else { 0 },
    }
}
/// Return the module offset of a data codeword, skipping variant-specific indicators and RAPs.
fn data_x(variant: Pdf417Variant, columns: usize, column: usize) -> usize {
    if variant != Pdf417Variant::Micro {
        34 + 17 * column
    } else {
        10 + 17 * column
            + if (columns == 3 && column >= 1) || (columns == 4 && column >= 2) {
                10
            } else {
                0
            }
    }
}
/// Look up an exact 17-module pattern in the specified row cluster; unmatched patterns return `None`.
fn exact_word(bits: u32, cluster: usize) -> Option<u16> {
    super::tables::lookup(cluster, bits)
}
/// Try the three normative clusters for an exact pattern, returning cluster and codeword together.
fn any_word(bits: u32) -> Option<(usize, u16)> {
    for cluster in 0..3 {
        if let Some(v) = exact_word(bits, cluster) {
            return Some((cluster, v));
        }
    }
    None
}

/// Check source transitions and codeword structure at a proposed grid cell without recovering payload.
fn grid_cell(image: Source<'_>, h: &[f64; 9], x: f64, y: f64, inverted: bool) -> bool {
    let bits = match pattern(image, h, x, y, 17, inverted) {
        Some(b) => b,
        None => return false,
    };
    if bits & 0x10000 == 0 || bits & 1 != 0 {
        return false;
    }
    let mut transitions = 0;
    let mut run = 1;
    let mut previous = true;
    for k in (0..16).rev() {
        let b = (bits >> k) & 1 != 0;
        if b != previous {
            if run > 6 {
                return false;
            }
            transitions += 1;
            run = 1;
            previous = b;
        } else {
            run += 1;
        }
    }
    transitions == 7 && run <= 6
}

/// Verify the variant-specific far edge and its quiet support in original source pixels.
fn terminal_signature(
    image: Source<'_>,
    middle: [f64; 2],
    direction: [f64; 2],
    end: f64,
    pitch: f64,
    variant: Pdf417Variant,
    inverted: bool,
) -> bool {
    let wanted = match variant {
        Pdf417Variant::Full => 9,
        Pdf417Variant::Compact => 1,
        Pdf417Variant::Micro => 7,
    };
    let mut previous = true;
    let mut entered = false;
    let mut transitions = 0;
    let mut distance = 0.125;
    let mut extent = 0.;
    while distance < pitch * 30. {
        let t = end - distance;
        let b = match dark(
            image,
            middle[0] + direction[0] * t,
            middle[1] + direction[1] * t,
            inverted,
        ) {
            Some(v) => v,
            None => return false,
        };
        // The 0.5-pixel search brackets this edge; its midpoint can be
        // outside the final bar. Observe that bar before counting transitions.
        if !entered {
            if !b {
                if distance > 0.5 {
                    return false;
                }
                distance += 0.25;
                continue;
            }
            entered = true;
        }
        if b != previous {
            transitions += 1;
            previous = b;
            if transitions == wanted {
                extent = distance - 0.125;
                break;
            }
        }
        distance += 0.25;
    }
    if extent <= 0. {
        return false;
    }
    if variant == Pdf417Variant::Compact {
        return extent / pitch >= 0.65 && extent / pitch <= 1.4;
    }
    let modules = if variant == Pdf417Variant::Full {
        18
    } else {
        11
    };
    let measured = extent / modules as f64;
    if !(0.65..=1.4).contains(&(measured / pitch)) {
        return false;
    }
    let mut bits = 0u32;
    for k in 0..modules {
        let t = end - extent + (k as f64 + 0.5) * measured;
        let b = match dark(
            image,
            middle[0] + direction[0] * t,
            middle[1] + direction[1] * t,
            inverted,
        ) {
            Some(v) => v,
            None => return false,
        };
        bits = (bits << 1) | b as u32;
    }
    if variant == Pdf417Variant::Full {
        bits == STOP
    } else {
        bits & 1 != 0 && SIDE_RAP.contains(&((bits >> 1) as u16))
    }
}

/// Unique nearest normalized eight-run pattern. A tie is an erasure, never a payload search.
fn observed_word(
    image: Source<'_>,
    h: &[f64; 9],
    x: f64,
    y: f64,
    cluster: usize,
    inverted: bool,
    deadline: f64,
) -> Option<u16> {
    if let Some(v) = exact_word(pattern(image, h, x, y, 17, inverted)?, cluster) {
        return Some(v);
    }
    observed_runs(image, h, x, y, cluster, inverted, deadline)
}

fn observed_runs(
    image: Source<'_>, h: &[f64; 9], x: f64, y: f64, cluster: usize, inverted: bool,
    deadline: f64,
) -> Option<u16> {
    let mut runs = [0f64; 8];
    let mut count = 0usize;
    let mut previous = true;
    for i in 0..136 {
        let b = bit(image, h, x + (i as f64 + 0.5) / 8., y, inverted)?;
        if i == 0 && !b {
            return None;
        }
        if b != previous {
            count += 1;
            previous = b;
        }
        if count >= 8 {
            return None;
        }
        runs[count] += 0.125;
    }
    if count != 7 {
        return None;
    }
    let mut best = f64::INFINITY;
    let mut chosen = None;
    let mut tied = false;
    for value in 0..929 {
        if value % 64 == 0 && expired(deadline) {
            return None;
        }
        let mut sum = 0.;
        let mut maximum = 0f64;
        for r in 0..8 {
            let d = runs[r] - RUNS[cluster][value][r] as f64;
            sum += d * d;
            maximum = maximum.max(d.abs());
        }
        if maximum > 0.55 || sum > 8. * 0.24 * 0.24 {
            continue;
        }
        if sum + 1e-9 < best {
            best = sum;
            chosen = Some(value as u16);
            tied = false;
        } else if (sum - best).abs() <= 1e-9 {
            tied = true;
        }
    }
    if tied {
        None
    } else {
        chosen
    }
}

// Locate a black/white outer boundary close to the prediction, retaining subpixel geometry.
/// Find a nearby entering/exiting threshold boundary without a finite deadline.
fn boundary(
    image: Source<'_>,
    p: [f64; 2],
    d: [f64; 2],
    radius: f64,
    inverted: bool,
    entering: bool,
) -> Option<[f64; 2]> {
    boundary_until::<false>(image, p, d, radius, inverted, entering, f64::INFINITY)
}

/// Search the bounded quarter-pixel neighbourhood for the closest requested crossing; preserve leftmost ties and unknown support.
fn boundary_until<const CLOCKED: bool>(
    image: Source<'_>,
    p: [f64; 2],
    d: [f64; 2],
    radius: f64,
    inverted: bool,
    entering: bool,
    deadline: f64,
) -> Option<[f64; 2]> {
    if CLOCKED && (deadline.is_nan() || expired(deadline)) {
        return None;
    }
    let step = 0.5;
    let n = (2. * radius / step).ceil() as usize;
    if n == 0 {
        return None;
    }
    let middle = ((radius / step).floor() as usize).min(n);
    let coordinate = |index: usize| -radius + index as f64 * step;
    let row = if d[1] == 0. {
        if !(p[1] >= 0. && p[1] < image.height as f64) {
            return None;
        }
        let y = (p[1] - 0.5).min((image.height - 1) as f64).max(0.);
        (y == y.floor()).then_some(y as usize)
    } else {
        None
    };
    let column = if d[0] == 0. {
        if !(p[0] >= 0. && p[0] < image.width as f64) {
            return None;
        }
        let x = (p[0] - 0.5).min((image.width - 1) as f64).max(0.);
        (x == x.floor()).then_some(x as usize)
    } else {
        None
    };
    let sample = |t: f64| {
        let x = p[0] + d[0] * t;
        let y = p[1] + d[1] * t;
        if let Some(row) = row {
            sample_row(image.image, x, row)
        } else if let Some(column) = column {
            sample_column(image.image, y, column)
        } else {
            gray(image, x, y)
        }
    };
    let initial = sample(coordinate(middle));
    let (mut left, mut right) = (middle, middle);
    let (mut left_value, mut right_value) = (initial, initial);
    let mut best = None;
    let mut best_index = usize::MAX;
    let mut distance = f64::INFINITY;
    let mut intervals = 0usize;
    while left != 0 || right < n {
        if CLOCKED {
            if intervals % 16 == 0 && expired(deadline) {
                return None;
            }
            intervals += 1;
        }
        let left_bound = if left != 0 {
            (-coordinate(left)).max(0.)
        } else {
            f64::INFINITY
        };
        let right_bound = if right < n {
            coordinate(right).max(0.)
        } else {
            f64::INFINITY
        };
        // Every crossing lies inside its observed sample interval. Visit
        // nearest intervals first; retain all possible equal-distance ties.
        if left_bound.min(right_bound) > distance {
            break;
        }
        let (index, previous_t, previous, t, current) = if left_bound <= right_bound {
            let index = left - 1;
            let previous_t = coordinate(index);
            let previous = sample(previous_t);
            let pair = (index, previous_t, previous, coordinate(left), left_value);
            left = index;
            left_value = previous;
            pair
        } else {
            let index = right;
            let t = coordinate(index + 1);
            let current = sample(t);
            let pair = (index, coordinate(index), right_value, t, current);
            right += 1;
            right_value = current;
            pair
        };
        if let (Some(previous), Some(current)) = (previous, current) {
            let a = (previous < image.threshold) != inverted;
            let b = (current < image.threshold) != inverted;
            if a != b && b == entering {
                let fraction = (image.threshold - previous) / (current - previous);
                let edge = previous_t + fraction * (t - previous_t);
                let next_distance = edge.abs();
                if next_distance < distance || (next_distance == distance && index < best_index) {
                    best = Some([p[0] + d[0] * edge, p[1] + d[1] * edge]);
                    best_index = index;
                    distance = next_distance;
                }
            }
        }
    }
    if CLOCKED && expired(deadline) {
        return None;
    }
    best
}

// Estimate the physical row direction from observed top/bottom transitions. A projective
// bar track is not assumed perpendicular to the row, even for very short Micro layouts.
/// Derive along-bar and across-bar unit axes from measured endpoints rather than assuming perpendicular projective rows.
fn bar_axes(left: Edge, seed: Seed) -> Option<([f64; 2], [f64; 2])> {
    let span = (left.bottom[0] - left.top[0]).hypot(left.bottom[1] - left.top[1]);
    if span < 6. {
        return None;
    }
    let along = [
        (left.bottom[0] - left.top[0]) / span,
        (left.bottom[1] - left.top[1]) / span,
    ];
    let mut across = [along[1], -along[0]];
    if across[0] * seed.dx + across[1] * seed.dy < 0. {
        across = [-across[0], -across[1]];
    }
    Some((along, across))
}

/// Estimate a top or bottom boundary slope from local source transitions in the measured bar axes.
fn initial_edge_slope(
    image: Source<'_>,
    left: Edge,
    seed: Seed,
    along: [f64; 2],
    across: [f64; 2],
    side: usize,
) -> Option<f64> {
    let origin = if side == 0 { left.top } else { left.bottom };
    let second = if seed.guard_modules == 17 { 6.5 } else { 1.5 };
    let mut initial = [[0.; 2]; 2];
    for (i, x) in [0.4, second].iter().enumerate() {
        let p = [
            origin[0] + across[0] * x * seed.pitch,
            origin[1] + across[1] * x * seed.pitch,
        ];
        initial[i] = boundary(
            image,
            p,
            along,
            (x * 0.8 + 1.) * seed.pitch,
            seed.inverted,
            side == 0,
        )?;
    }
    let delta = [initial[1][0] - initial[0][0], initial[1][1] - initial[0][1]];
    let denominator = delta[0] * across[0] + delta[1] * across[1];
    if denominator < seed.pitch * 0.5 {
        return None;
    }
    let slope = (delta[0] * along[0] + delta[1] * along[1]) / denominator;
    (slope.abs() <= 1.5).then_some(slope)
}

/// Fit observed top and bottom boundary slopes under the original absolute deadline.
fn body_slopes(
    image: Source<'_>, left: Edge, seed: Seed, along: [f64; 2], across: [f64; 2], deadline: f64,
) -> Option<[f64; 2]> {
    let mut slopes = [0.; 2];
    for side in 0..2 {
        let origin = if side == 0 { left.top } else { left.bottom };
        let slope = initial_edge_slope(image, left, seed, along, across, side)?;
        let (mut st, mut su, mut stt, mut stu, mut count) = (0., 0., 0., 0., 0.);
        let extent = if seed.guard_modules == 17 { 17 } else { 10 };
        for k in 0..extent * 2 {
            if expired(deadline) {
                return None;
            }
            let t = (k as f64 + 0.5) * seed.pitch * 0.5;
            let p = [
                origin[0] + (across[0] + along[0] * slope) * t,
                origin[1] + (across[1] + along[1] * slope) * t,
            ];
            if let Some(q) = boundary(image, p, along, seed.pitch * 0.65, seed.inverted, side == 0)
            {
                let x = q[0] - origin[0];
                let y = q[1] - origin[1];
                let t = x * across[0] + y * across[1];
                let u = x * along[0] + y * along[1];
                st += t;
                su += u;
                stt += t * t;
                stu += t * u;
                count += 1.;
            }
        }
        let det = count * stt - st * st;
        if count < 3. || det < seed.pitch * seed.pitch {
            return None;
        }
        slopes[side] = (count * stu - st * su) / det;
    }
    Some(slopes)
}

/// Orient a source row ray in the measured left-edge basis.
fn row_direction(along: [f64; 2], across: [f64; 2], slope: f64) -> [f64; 2] {
    let result = [across[0] + along[0] * slope, across[1] + along[1] * slope];
    let norm = result[0].hypot(result[1]);
    [result[0] / norm, result[1] / norm]
}

/// Observe the original quarter-pixel sequence in fixed numerical groups.
/// A later unknown sample must not erase nine already finished transitions.
fn observe_guard_edges(
    image: Source<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    pitch: f64,
    inverted: bool,
    edges: &mut [f64; 10],
    deadline: f64,
) -> Option<usize> {
    // Positive source samples strictly below the original observation window.
    let total = (((pitch * 24.) * 4.).ceil() as usize).saturating_sub(1);
    let mut at = 0;
    let mut edge_count = 0;
    let mut last = true;
    while at < total && edge_count < 9 {
        if expired(deadline) {
            return None;
        }
        let count = (total - at).min(64);
        let (black, valid) = bilinear_masks(
            image.image,
            origin,
            direction,
            at,
            1.,
            0.25,
            count,
            image.threshold,
            inverted,
        );
        let mask = if count == 64 {
            u64::MAX
        } else {
            (1u64 << count) - 1
        };
        let first_unknown = ((!valid) & mask).trailing_zeros() as usize;
        let mut changes = (black ^ ((black << 1) | u64::from(last))) & valid & mask;
        while changes != 0 && edge_count < 9 {
            let offset = changes.trailing_zeros() as usize;
            if offset >= first_unknown {
                return None;
            }
            edges[edge_count] = (at + offset + 1) as f64 * 0.25 - 0.125;
            edge_count += 1;
            changes &= changes - 1;
        }
        if edge_count == 9 {
            break;
        }
        if first_unknown < count {
            return None;
        }
        last = black & (1u64 << (count - 1)) != 0;
        at += count;
    }
    Some(edge_count)
}

/// Measure a dark run from quarter-pixel threshold crossings, stopping on unknown source or deadline.
fn observe_bar_width(
    image: Source<'_>,
    origin: [f64; 2],
    direction: [f64; 2],
    inverted: bool,
    deadline: f64,
) -> Option<f64> {
    let mut at = 0;
    loop {
        if expired(deadline) {
            return None;
        }
        let (black, valid) = bilinear_masks(
            image.image,
            origin,
            direction,
            at,
            0.25,
            0.5,
            64,
            image.threshold,
            inverted,
        );
        let first_unknown = (!valid).trailing_zeros() as usize;
        let first_white = ((!black) & valid).trailing_zeros() as usize;
        if first_unknown < first_white {
            return None;
        }
        if first_white < 64 {
            let index = at + first_white;
            if index == 0 {
                return None;
            }
            let t = (index as f64 + 0.25) * 0.5;
            // The two authoritative source values preserve the original
            // interpolated crossing, including a run crossing numerical groups.
            let last = gray(
                image,
                origin[0] + direction[0] * (t - 0.5),
                origin[1] + direction[1] * (t - 0.5),
            )?;
            let value = gray(
                image,
                origin[0] + direction[0] * t,
                origin[1] + direction[1] * t,
            )?;
            return Some(t - 0.5 + 0.5 * (image.threshold - last) / (value - last));
        }
        at += 64;
    }
}

impl PixelScratch {
    /// Compare quadrilateral intersection using reusable clipping scratch so nearby observations can share one body.
    fn same_body(&mut self, a: &Pdf417Candidate, b: &Pdf417Candidate) -> bool {
        let intersection = barry_core__cnn_intersection_area(
            &a.corners,
            &b.corners,
            &mut self.clip_a,
            &mut self.clip_b,
        );
        if intersection <= 0.0 {
            return false;
        }
        let aa = barry_core__cnn_area(&a.corners, 4);
        let ab = barry_core__cnn_area(&b.corners, 4);
        let intersection = intersection.min(aa.min(ab));
        let union = aa + ab - intersection;
        union > 0.0 && intersection >= 0.70 * union
    }
    /// Accumulate centred along/across moments from the retained track prefix for line fitting.
    fn track_sums(
        &self,
        count: usize,
        center: [f64; 2],
        across: [f64; 2],
        along: [f64; 2],
        sums: &mut [f64; 5],
        deadline: f64,
    ) -> bool {
        for i in 0..count {
            if i % 128 == 0 && expired(deadline) {
                return false;
            }
            let q = self.track[i];
            let x = q[0] as f64 - center[0];
            let y = q[1] as f64 - center[1];
            let t = x * along[0] + y * along[1];
            let u = x * across[0] + y * across[1];
            sums[0] += t;
            sums[1] += u;
            sums[2] += t * t;
            sums[3] += t * u;
            sums[4] += u * u;
        }
        true
    }
    /// Follow the requested bar boundary into fixed track scratch and fit its observed extent; no image ownership escapes.
    fn trace(
        &mut self,
        image: Source<'_>,
        seed: Seed,
        entering: bool,
        deadline: f64,
    ) -> Option<Edge> {
        let across = [seed.dx, seed.dy];
        let along = [-seed.dy, seed.dx];
        let center = boundary(
            image,
            [seed.x, seed.y],
            across,
            seed.pitch * 1.2,
            seed.inverted,
            entering,
        )?;
        self.samples = 0;
        let mut ends = [center; 2];
        let mut sums = [0.; 5];
        for side in 0..2 {
            let sign = if side == 0 { -1. } else { 1. };
            let mut p = center;
            let mut velocity = [along[0] * sign, along[1] * sign];
            let mut misses = 0usize;
            for n in 0..((image.width + image.height) * 2) as usize {
                if n % 32 == 0 && expired(deadline) {
                    return None;
                }
                let predicted = [p[0] + velocity[0], p[1] + velocity[1]];
                if let Some(q) = boundary(
                    image,
                    predicted,
                    across,
                    seed.pitch * 0.6 + 0.75,
                    seed.inverted,
                    entering,
                ) {
                    let jump =
                        ((q[0] - predicted[0]).powi(2) + (q[1] - predicted[1]).powi(2)).sqrt();
                    if jump > seed.pitch * 0.7 {
                        break;
                    }
                    velocity[0] = 0.8 * velocity[0] + 0.2 * (q[0] - p[0]);
                    velocity[1] = 0.8 * velocity[1] + 0.2 * (q[1] - p[1]);
                    p = q;
                    misses = 0;
                    // Flush complete longitudinal tiles into bounded regression sufficient statistics.
                    self.track[self.samples % TRACK] = q;
                    self.samples += 1;
                    ends[side] = q;
                    if self.samples % TRACK == 0
                        && !self.track_sums(TRACK, center, across, along, &mut sums, deadline)
                    {
                        return None;
                    }
                } else {
                    misses += 1;
                    p = predicted;
                    if misses >= 2 {
                        break;
                    }
                }
            }
        }
        if self.samples < 8 {
            return None;
        }
        if !self.track_sums(
            self.samples % TRACK,
            center,
            across,
            along,
            &mut sums,
            deadline,
        ) {
            return None;
        }
        let [st, su, stt, stu, suu] = sums;
        // Orthogonal regression in the seed coordinate system avoids steep-line singularities.
        let n = self.samples as f64;
        let det = n * stt - st * st;
        if det < 1e-6 {
            return None;
        }
        let slope = (n * stu - st * su) / det;
        let intercept = (su - slope * st) / n;
        let error =
            (suu + intercept * intercept * n + slope * slope * stt + 2. * intercept * slope * st
                - 2. * intercept * su
                - 2. * slope * stu)
                .max(0.);
        let rms = (error / n).sqrt() / seed.pitch;
        if rms > 0.35 {
            return None;
        }
        for side in 0..2 {
            let t = (ends[side][0] - center[0]) * along[0]
                + (ends[side][1] - center[1]) * along[1]
                + if side == 0 { -0.5 } else { 0.5 };
            let u = intercept + slope * t;
            ends[side] = [
                center[0] + along[0] * t + across[0] * u,
                center[1] + along[1] * t + across[1] * u,
            ];
        }
        Some(Edge {
            top: ends[0],
            bottom: ends[1],
            rms,
            samples: self.samples,
        })
    }

    /// Trace a confirmed outer edge against one straight model, so a late
    /// crossing on the adjoining label edge cannot turn the tracker.
    fn trace_straight(
        image: Source<'_>, seed: Seed, entering: bool, local_contrast: bool, deadline: f64,
    ) -> Option<Edge> {
        let across = [seed.dx, seed.dy];
        let along = [-seed.dy, seed.dx];
        let center = boundary_until::<true>(
            image, [seed.x, seed.y], across, seed.pitch * 1.2, seed.inverted, entering, deadline,
        )?;
        let radius = seed.pitch * 0.35 + 0.5;
        let mut samples = 1;
        let mut ends = [0.; 2];
        let mut misses = [0; 2];
        let (mut st, mut su, mut stt, mut stu, mut suu) = (0., 0., 0., 0., 0.);
        let model = |count: usize, st, su, stt, stu| {
            let n = count as f64;
            let det = n * stt - st * st;
            if det < 1e-6 {
                (0., 0.)
            } else {
                let slope = (n * stu - st * su) / det;
                ((su - slope * st) / n, slope)
            }
        };
        let point = |t, u| {
            [center[0] + along[0] * t + across[0] * u, center[1] + along[1] * t + across[1] * u]
        };
        for distance in 1..((image.width + image.height) * 2) as usize {
            if distance % 32 == 1 && expired(deadline) {
                return None;
            }
            if misses == [2; 2] {
                break;
            }
            let (offset, slope) = model(samples, st, su, stt, stu);
            for side in 0..2 {
                if misses[side] == 2 {
                    continue;
                }
                let t = if side == 0 { -(distance as f64) } else { distance as f64 };
                let predicted = offset + slope * t;
                let p = point(t, predicted);
                let source = if local_contrast {
                    edge_source(image, p, across, seed.pitch * 0.5, entering, seed.inverted)
                } else {
                    Some(image)
                };
                let hit = source
                    .and_then(|s| boundary(s, p, across, radius, seed.inverted, entering))
                    .map(|q| (q[0] - center[0]) * across[0] + (q[1] - center[1]) * across[1])
                    .filter(|&u| (u - predicted).abs() <= radius);
                let Some(u) = hit else {
                    misses[side] += 1;
                    continue;
                };
                misses[side] = 0;
                ends[side] = t;
                samples += 1;
                st += t;
                su += u;
                stt += t * t;
                stu += t * u;
                suu += u * u;
            }
        }
        if samples < 8 || expired(deadline) {
            return None;
        }
        let n = samples as f64;
        let (offset, slope) = model(samples, st, su, stt, stu);
        let error = (suu + offset * offset * n + slope * slope * stt + 2. * offset * slope * st
            - 2. * offset * su - 2. * slope * stu).max(0.);
        let rms = (error / n).sqrt() / seed.pitch;
        if rms > 0.35 {
            return None;
        }
        let top = ends[0] - 0.5;
        let bottom = ends[1] + 0.5;
        Some(Edge {
            top: point(top, offset + slope * top),
            bottom: point(bottom, offset + slope * bottom),
            rms,
            samples,
        })
    }

    /// Infer a stacked layout from projected structural samples: row indicators or Micro RAP progression constrain dimensions before payload correction.
    fn infer(
        &mut self,
        image: Source<'_>,
        q: [f64; 8],
        inverted: bool,
        hint: Option<(Pdf417Variant, usize)>,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        if crate::canonical_corners(&q).is_err() {
            return None;
        }
        let horizontal =
            ((q[2] - q[0]).hypot(q[3] - q[1]) + (q[4] - q[6]).hypot(q[5] - q[7])) * 0.5;
        let vertical = ((q[6] - q[0]).hypot(q[7] - q[1]) + (q[4] - q[2]).hypot(q[5] - q[3])) * 0.5;
        if horizontal < 35. || vertical < 6. {
            return None;
        }
        let mut found = None;
        // Width/layout hypotheses are structural and never consult data payloads or RS.
        for variant in [
            Pdf417Variant::Full,
            Pdf417Variant::Compact,
            Pdf417Variant::Micro,
        ] {
            if !self.allows_variant(variant) {
                continue;
            }
            let max = if variant == Pdf417Variant::Micro {
                4
            } else {
                30
            };
            for columns in 1..=max {
                if hint.map_or(false, |h| h != (variant, columns)) {
                    continue;
                }
                if expired(deadline) {
                    return None;
                }
                let w = width(variant, columns);
                let pitch = horizontal / w as f64;
                if pitch < 1.75 {
                    continue;
                }
                let mut h = [0.; 9];
                if !crate::projective::quad_homography(&q, w as f64, 1., &mut h, deadline) {
                    return None;
                }
                let margin = pitch / vertical * 0.5;
                if [0.5, w as f64 - 0.5].iter().any(|&x| {
                    let end_quiet = bit(image, &h, x, -margin, inverted) == Some(false)
                        && bit(image, &h, x, 1. + margin, inverted) == Some(false);
                    if end_quiet || variant != Pdf417Variant::Micro {
                        return !end_quiet;
                    }
                    [(-margin, margin), (1. + margin, 1. - margin)].iter().any(|&(y, inner)| {
                        let p = map(&h, x, y);
                        let a = map(&h, x, inner);
                        let Some(light) = gray(image, p[0], p[1]) else { return true };
                        let Some(ink) = gray(image, a[0], a[1]) else { return true };
                        if inverted { ink - light < 48. } else { light - ink < 48. }
                    })
                }) {
                    continue;
                }
                let mut contrast_support = 0;
                for band in 0..8 {
                    let y = (band as f64 + 0.5) / 8.;
                    let a = map(&h, 0.5, y);
                    let b = map(&h, -0.5, y);
                    if let (Some(black), Some(white)) =
                        (gray(image, a[0], a[1]), gray(image, b[0], b[1]))
                    {
                        if if inverted {
                            black - white >= 64.
                        } else {
                            white - black >= 64.
                        } {
                            contrast_support += 1;
                        }
                    }
                }
                if contrast_support < 6 {
                    continue;
                }
                // A constrained fit already has an observed guard at its seed
                // row. Requiring the middle row again would reject otherwise
                // eligible grids with a damaged middle RAP/start.
                if hint.is_none() {
                    let probe = 0.503;
                    let guard = pattern(
                        image,
                        &h,
                        0.,
                        probe,
                        if variant == Pdf417Variant::Micro {
                            10
                        } else {
                            17
                        },
                        inverted,
                    );
                    if variant != Pdf417Variant::Micro && guard != Some(START) {
                        continue;
                    }
                    if variant == Pdf417Variant::Micro
                        && !guard.map_or(false, |p| SIDE_RAP.contains(&(p as u16)))
                    {
                        continue;
                    }
                }
                if variant == Pdf417Variant::Micro {
                    for (layout_id, layout) in MICRO_LAYOUTS.iter().enumerate() {
                        if layout.columns as usize != columns {
                            continue;
                        }
                        let rows = layout.rows as usize;
                        let mut good = 0;
                        let mut bad = 0;
                        let mut error = 0.;
                        for row in 0..rows {
                            if expired(deadline) {
                                return None;
                            }
                            let y = (row as f64 + 0.5) / rows as f64;
                            let left = SIDE_RAP[(layout.left_rap as usize + row) % 52] as u32;
                            let right = SIDE_RAP[(layout.right_rap as usize + row) % 52] as u32;
                            let mut ok = pattern(image, &h, 0., y, 10, inverted) == Some(left)
                                && pattern(image, &h, (w - 11) as f64, y, 10, inverted)
                                    == Some(right)
                                && bit(image, &h, w as f64 - 0.5, y, inverted) == Some(true);
                            if ok && columns >= 3 {
                                let cx = 10 + 17 * if columns == 3 { 1 } else { 2 };
                                ok &= pattern(image, &h, cx as f64, y, 10, inverted)
                                    == Some(
                                        CENTRE_RAP[(layout.centre_rap as usize + row) % 52] as u32,
                                    );
                            }
                            ok = ok
                                && quiet(image, &h, 0., y, 1., -1., inverted)
                                && quiet(image, &h, w as f64, y, 1., 1., inverted);
                            if !ok {
                                let centre = (columns >= 3).then(|| {
                                    (10 + 17 * if columns == 3 { 1 } else { 2 },
                                     CENTRE_RAP[(layout.centre_rap as usize + row) % 52] as u32)
                                });
                                ok = micro_local_row(image, &h, w, y, left, right, centre, inverted);
                            }
                            if ok {
                                good += 1;
                            } else {
                                bad += 1;
                            }
                            // Further rows cannot remove a contradiction or
                            // supply more than all remaining good observations.
                            if bad * 5 > rows || bad > rows - 8.min(rows) {
                                break;
                            }
                            let grid = (0..columns)
                                .filter(|&c| {
                                    grid_cell(
                                        image,
                                        &h,
                                        data_x(variant, columns, c) as f64,
                                        y,
                                        inverted,
                                    )
                                })
                                .count();
                            // Unreliable data cells affect fit ranking, never structural eligibility.
                            error += (columns - grid) as f64 / (columns as f64) * 0.1;
                            error += if ok { 0. } else { 1. };
                        }
                        if good < 8.min(rows) || bad * 5 > rows {
                            continue;
                        }
                        let c = Pdf417Candidate {
                            corners: crate::canonical_corners(&q).ok()?,
                            sampling_corners: q,
                            variant,
                            rows: layout.rows,
                            columns: columns as u16,
                            error_correction_level: None,
                            error_correction_codewords: layout.parity,
                            micro_layout: Some(layout_id as u8),
                            inverted,
                            fit_error: error / rows as f64,
                        };
                        if found.is_some() {
                            return None;
                        }
                        found = Some(c);
                    }
                } else {
                    let count = (vertical * 1.5).ceil() as usize;
                    let count = count.max(24);
                    let mut good = 0;
                    let mut bad = 0;
                    let mut grid_residual = 0.;
                    let mut upper = None;
                    let mut lower = None;
                    let mut ecc = None;
                    let mut observed_columns = None;
                    let mut min_row = usize::MAX;
                    let mut max_row = 0;
                    let mut clusters = 0u8;
                    self.row_ids[..90].fill(-1);
                    self.row_aux[..90].fill(-1);
                    for i in 0..count {
                        if i % 32 == 0 && expired(deadline) {
                            return None;
                        }
                        let y = (i as f64 + 0.5) / count as f64;
                        if pattern(image, &h, 0., y, 17, inverted) != Some(START) {
                            continue;
                        }
                        let (cluster, value) =
                            match pattern(image, &h, 17., y, 17, inverted).and_then(any_word) {
                                Some(v) => v,
                                None => continue,
                            };
                        let row = 3 * (value as usize / 30) + cluster;
                        if row >= 90 {
                            bad += 1;
                            continue;
                        }
                        let remainder = value as usize % 30;
                        let consistent = match cluster {
                            0 => agree(&mut upper, remainder),
                            1 => agree(&mut lower, remainder % 3) && agree(&mut ecc, remainder / 3),
                            _ => agree(&mut observed_columns, remainder + 1),
                        };
                        if !consistent {
                            bad += 1;
                            continue;
                        }
                        let end_ok = if variant == Pdf417Variant::Full {
                            let right =
                                pattern(image, &h, (34 + 17 * columns) as f64, y, 17, inverted)
                                    .and_then(|p| exact_word(p, cluster));
                            let remainder = match cluster {
                                0 => Some(columns - 1),
                                1 => upper,
                                _ => ecc.zip(lower).map(|(e, r)| 3 * e + r),
                            };
                            let expected = remainder.map(|r| 30 * (row / 3) + r);
                            expected.is_some()
                                && right.map(|v| v as usize) == expected
                                && pattern(image, &h, (51 + 17 * columns) as f64, y, 18, inverted)
                                    == Some(STOP)
                        } else {
                            bit(image, &h, (w - 1) as f64 + 0.5, y, inverted) == Some(true)
                        };
                        if !end_ok
                            || !quiet(image, &h, 0., y, 1.5, -1., inverted)
                            || !quiet(image, &h, w as f64, y, 1.5, 1., inverted)
                        {
                            bad += 1;
                            continue;
                        }
                        let grid = (0..columns)
                            .filter(|&c| {
                                grid_cell(
                                    image,
                                    &h,
                                    data_x(variant, columns, c) as f64,
                                    y,
                                    inverted,
                                )
                            })
                            .count();
                        grid_residual += (columns - grid) as f64 / columns as f64 * 0.1;
                        let position = (y * 32767.).round() as i16;
                        if self.row_ids[row] < 0 {
                            self.row_ids[row] = position;
                        }
                        self.row_aux[row] = position;
                        good += 1;
                        min_row = min_row.min(row);
                        max_row = max_row.max(row);
                        clusters |= 1 << cluster;
                    }
                    let (upper, lower, ecc, observed_columns) =
                        match (upper, lower, ecc, observed_columns) {
                            (Some(a), Some(b), Some(c), Some(d)) => (a, b, c, d),
                            _ => continue,
                        };
                    let rows = upper * 3 + lower + 1;
                    if !(3..=90).contains(&rows)
                        || columns != observed_columns
                        || rows * columns > 928
                        || ecc > 8
                        || rows * columns <= (2usize << ecc)
                        || clusters != 7
                        || min_row != 0
                        || max_row + 1 != rows
                        || good < 8
                        || good * 5 < count * 4
                        || bad * 5 > count
                    {
                        continue;
                    }
                    // Verify row progression and independently measured row pitch, without square cells.
                    let mut monotonic = true;
                    for row in 0..rows {
                        if self.row_ids[row] >= 0 {
                            for position in [self.row_ids[row], self.row_aux[row]] {
                                let predicted = position as f64 / 32767. * rows as f64;
                                if (row as f64 + 0.5 - predicted).abs() > 1.25 {
                                    monotonic = false;
                                }
                            }
                        }
                    }
                    if !monotonic {
                        continue;
                    }
                    let c = Pdf417Candidate {
                        corners: crate::canonical_corners(&q).ok()?,
                        sampling_corners: q,
                        variant,
                        rows: rows as u16,
                        columns: columns as u16,
                        error_correction_level: Some(ecc as u8),
                        error_correction_codewords: (2usize << ecc) as u16,
                        micro_layout: None,
                        inverted,
                        fit_error: (bad as f64 + grid_residual) / count as f64,
                    };
                    if found.is_some() {
                        return None;
                    }
                    found = Some(c);
                }
            }
        }
        found
    }

    /// Trace the seed's entering bar edge, then refine its source-supported body geometry.
    fn refine_seed(
        &mut self,
        image: Source<'_>,
        seed: Seed,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        let left = self.trace(image, seed, true, deadline)?;
        self.refine_edge(image, seed, left, deadline)
    }

    /// Derive the body direction from measured edge support before directed structural refinement.
    fn refine_edge(
        &mut self,
        image: Source<'_>,
        seed: Seed,
        left: Edge,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        let (along, across) = bar_axes(left, seed)?;
        let [top, bottom] = body_slopes(image, left, seed, along, across, deadline)?;
        let direction = row_direction(along, across, (top + bottom) * 0.5);
        self.refine_directed_edge(image, seed, left, direction, EdgeFit::Original, deadline)
    }

    /// Fit the opposite framing and row extent in the measured direction, retaining source-supported sampling corners.
    fn refine_directed_edge(
        &mut self,
        image: Source<'_>,
        seed: Seed,
        left: Edge,
        direction: [f64; 2],
        fit: EdgeFit,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        let dx = direction[0];
        let dy = direction[1];
        // Keep the source-supported row that admitted this seed. The body
        // middle may be one of the structurally tolerated damaged rows.
        let longitudinal = [left.bottom[0] - left.top[0], left.bottom[1] - left.top[1]];
        let fraction = (((seed.x - left.top[0]) * longitudinal[0]
            + (seed.y - left.top[1]) * longitudinal[1])
            / (longitudinal[0] * longitudinal[0] + longitudinal[1] * longitudinal[1]))
            .clamp(0., 1.);
        let middle = [
            left.top[0] + longitudinal[0] * fraction,
            left.top[1] + longitudinal[1] * fraction,
        ];
        // A ray cannot re-enter the rectangular source after its far boundary.
        // Do not scan unknown space in every overlapping column-width band.
        let mut source_end = f64::INFINITY;
        for (origin, direction, size) in
            [(middle[0], dx, image.width), (middle[1], dy, image.height)]
        {
            if direction > 0. {
                source_end = source_end.min((size as f64 - origin) / direction);
            } else if direction < 0. {
                source_end = source_end.min(-origin / direction);
            }
        }
        // Recover pitch along the independently fitted physical row direction.
        let mut edges = [0.; 10];
        let edge_count = observe_guard_edges(
            image,
            middle,
            [dx, dy],
            seed.pitch,
            seed.inverted,
            &mut edges,
            deadline,
        )?;
        if edge_count < 6 {
            return None;
        }
        let mut answer: Option<Pdf417Candidate> = None;
        for micro in [false, true] {
            if (fit != EdgeFit::Original && !micro) || !self.allows_guard(if micro { 10 } else { 17 }) {
                continue;
            }
            let pitch = if micro {
                edges[5] / 10.
            } else if edge_count >= 8 {
                edges[7] / 17.
            } else {
                0.
            };
            if pitch < 1.75 {
                continue;
            }
            let expected = if micro { 10 } else { 17 };
            let mut bits = 0u32;
            for k in 0..expected {
                bits = (bits << 1)
                    | dark(
                        image,
                        middle[0] + dx * (k as f64 + 0.5) * pitch,
                        middle[1] + dy * (k as f64 + 0.5) * pitch,
                        seed.inverted,
                    )? as u32;
            }
            if if micro {
                !SIDE_RAP.contains(&(bits as u16))
            } else {
                bits != START
            } {
                continue;
            }
            for columns in 1..=if micro { 4 } else { 30 } {
                let variants = if micro {
                    &[Pdf417Variant::Micro][..]
                } else {
                    &[Pdf417Variant::Full, Pdf417Variant::Compact][..]
                };
                for &variant in variants {
                    let w = width(variant, columns);
                    // A projective row need not retain its left-edge pitch across its width.
                    // Search every possible quiet-backed terminal edge in a bounded width band.
                    let nominal = pitch * w as f64;
                    let first = (nominal * 0.82).max(pitch * 25.);
                    let last = (nominal * 1.18).min(source_end);
                    let terminal_source = if fit == EdgeFit::MicroLocalContrast {
                        if first >= last {
                            continue;
                        }
                        let (mut low, mut high) = (255f64, 0f64);
                        let mut t = first - 11. * pitch;
                        let limit = (last + pitch).min(source_end);
                        while t < limit {
                            if expired(deadline) {
                                return None;
                            }
                            if let Some(v) = gray(image, middle[0] + dx * t, middle[1] + dy * t) {
                                low = low.min(v);
                                high = high.max(v);
                            }
                            t += pitch * 0.5;
                        }
                        if high - low < 48. {
                            continue;
                        }
                        Source { threshold: (low + high) * 0.5, ..image }
                    } else {
                        image
                    };
                    let mut t = first;
                    let mut previous =
                        dark(terminal_source, middle[0] + dx * t, middle[1] + dy * t, seed.inverted);
                    while t < last {
                        if expired(deadline) {
                            return None;
                        }
                        t += 0.5;
                        let current =
                            dark(terminal_source, middle[0] + dx * t, middle[1] + dy * t, seed.inverted);
                        let terminal = previous == Some(true) && current == Some(false);
                        previous = current;
                        if !terminal {
                            continue;
                        }
                        let actual = t - 0.25;
                        let fitted_pitch = actual / w as f64;
                        let support = if micro { 0.8 } else { 1.4 };
                        let valid_quiet = (1..=4).all(|i| {
                            dark(
                                terminal_source,
                                middle[0] + dx * (actual + support * fitted_pitch * i as f64 / 4.),
                                middle[1] + dy * (actual + support * fitted_pitch * i as f64 / 4.),
                                seed.inverted,
                            ) == Some(false)
                        });
                        if !valid_quiet {
                            continue;
                        }
                        if !terminal_signature(
                            terminal_source,
                            middle,
                            [dx, dy],
                            actual,
                            pitch,
                            variant,
                            seed.inverted,
                        ) {
                            continue;
                        }
                        let right_seed = Seed {
                            x: middle[0] + dx * actual,
                            y: middle[1] + dy * actual,
                            dx,
                            dy,
                            pitch: fitted_pitch,
                            inverted: seed.inverted,
                            guard_modules: seed.guard_modules,
                            threshold: terminal_source.threshold,
                        };
                        let right = if fit != EdgeFit::Original {
                            Self::trace_straight(
                                terminal_source, right_seed, false,
                                fit == EdgeFit::MicroLocalContrast, deadline,
                            )
                        } else {
                            self.trace(terminal_source, right_seed, false, deadline)
                        };
                        let right = match right {
                            Some(v) => v,
                            None => continue,
                        };
                        if right.samples < 8 {
                            continue;
                        }
                        let q = [
                            left.top[0],
                            left.top[1],
                            right.top[0],
                            right.top[1],
                            right.bottom[0],
                            right.bottom[1],
                            left.bottom[0],
                            left.bottom[1],
                        ];
                        if let Some(mut candidate) =
                            self.infer(image, q, seed.inverted, Some((variant, columns)), deadline)
                        {
                            if candidate.variant != variant || candidate.columns as usize != columns
                            {
                                continue;
                            }
                            candidate.fit_error += (left.rms + right.rms) * 0.5;
                            if let Some(a) = answer {
                                if a.variant != candidate.variant
                                    || a.rows != candidate.rows
                                    || a.columns != candidate.columns
                                    || a.error_correction_level != candidate.error_correction_level
                                    || !self.same_body(&a, &candidate)
                                {
                                    return None;
                                }
                            } else {
                                answer = Some(candidate);
                            }
                        }
                    }
                }
            }
        }
        answer
    }

    /// Inspect a supplied local quadrilateral with projective profiles; this does not launch whole-image acquisition.
    fn supplied(
        &mut self,
        image: Source<'_>,
        q: [f64; 8],
        inverted: bool,
        context_scale: f64,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        // Supplied callers retain local context; learned seeds may extend one span.
        for fraction in [0.5, 0.33, 0.67] {
            let left = [
                q[0] + fraction * (q[6] - q[0]),
                q[1] + fraction * (q[7] - q[1]),
            ];
            let right = [
                q[2] + fraction * (q[4] - q[2]),
                q[3] + fraction * (q[5] - q[3]),
            ];
            let length = (right[0] - left[0]).hypot(right[1] - left[1]);
            if length < 35. {
                continue;
            }
            let d = [(right[0] - left[0]) / length, (right[1] - left[1]) / length];
            let context = (length * context_scale).max(4.);
            let mut t = -context;
            let mut last = None;
            while t <= context {
                if expired(deadline) {
                    return None;
                }
                let b = dark(image, left[0] + d[0] * t, left[1] + d[1] * t, inverted);
                if last == Some(false) && b == Some(true) {
                    let origin = t - 0.25;
                    let mut previous = true;
                    let mut runs = [0.; 8];
                    let mut count = 0;
                    let mut step = 0.25;
                    let mut edge = 0.;
                    while step < length * 0.6 && count < 8 {
                        let v = dark(
                            image,
                            left[0] + d[0] * (origin + step),
                            left[1] + d[1] * (origin + step),
                            inverted,
                        );
                        match v {
                            None => break,
                            Some(v) => {
                                if v != previous {
                                    runs[count] = step - 0.125 - edge;
                                    edge = step - 0.125;
                                    count += 1;
                                    previous = v;
                                }
                            }
                        }
                        step += 0.25;
                    }
                    for n in [8usize, 6usize] {
                        if !self.allows_guard(if n == 8 { 17 } else { 10 }) {
                            continue;
                        }
                        if count < n {
                            continue;
                        }
                        let sum: f64 = runs[..n].iter().sum();
                        let modules = if n == 8 { 17 } else { 10 };
                        let pitch = sum / modules as f64;
                        if pitch < 1.75 {
                            continue;
                        }
                        let mut bits = 0u32;
                        for k in 0..modules {
                            let u = origin + (k as f64 + 0.5) * pitch;
                            bits = (bits << 1)
                                | dark(image, left[0] + d[0] * u, left[1] + d[1] * u, inverted)?
                                    as u32;
                        }
                        if (n == 8 && bits == START)
                            || (n == 6 && SIDE_RAP.contains(&(bits as u16)))
                        {
                            let seed = Seed {
                                x: left[0] + d[0] * origin,
                                y: left[1] + d[1] * origin,
                                dx: d[0],
                                dy: d[1],
                                pitch,
                                inverted,
                                guard_modules: modules as u8,
                                threshold: image.threshold,
                            };
                            if let Some(candidate) = self.refine_seed(image, seed, deadline) {
                                return Some(candidate);
                            }
                        }
                    }
                }
                last = b;
                t += 0.5;
            }
        }
        self.infer(image, q, inverted, None, deadline)
    }
}
/// Initialize an absent structural value or require equality with the value already observed.
fn agree(slot: &mut Option<usize>, value: usize) -> bool {
    match *slot {
        Some(v) => v == value,
        None => {
            *slot = Some(value);
            true
        }
    }
}

/// Owner of resumable source localization, bounded candidates and primitive region publication.
pub(crate) struct Pdf417Frontend {
    /// Primitive region slots published in the shared record pool; their reachable prefix follows count.
    pub regions: RegionSlots,
    /// Number of currently reachable published candidates, bounded by the configured limit and fixed storage.
    pub count: usize,
    /// Localization stop sentinel: 0 no stop, 1 deadline, 2 region limit, 3 work/storage limit.
    pub stop_code: i64,
    /// True only after acquisition has finished (or no PDF417 subtype is requested), not merely after a yield.
    pub complete: bool,
    candidates: Box<[Pdf417Candidate; MAX_CANDIDATES]>,
    pixel: PixelScratch,
    deadline: f64,
    max_regions: usize,
    search: ClosedSearch,
    source_regions: super::source_regions::SourceRegions,
    components: Box<[BarComponent; MAX_COMPONENTS]>,
    component_count: usize,
    next_component: usize,
    component_axis: usize,
    component_profile: f64,
    pending_seeds: [Option<TrackedSeed>; REPRESENTATIVES],
    pending_framing: [Framing; REPRESENTATIVES],
    pending_normals: [[f64; 2]; REPRESENTATIVES],
    pending_side_pitch: [f64; REPRESENTATIVES],
    pending_inspect: usize,
    pending_next: usize,
}
impl Pdf417Frontend {
    /// Allocate fixed numerical/candidate storage once; later image calls reuse buffers and retain no image borrow.
    pub(crate) fn new(records: &mut RecordPool) -> Self {
        Self {
            regions: barry_core__cnn_region_slots(records, 128),
            count: 0,
            stop_code: 0,
            complete: false,
            candidates: Box::new([EMPTY; MAX_CANDIDATES]),
            pixel: PixelScratch::new(),
            deadline: f64::INFINITY,
            max_regions: 128,
            search: ClosedSearch::new(),
            source_regions: super::source_regions::SourceRegions::new(),
            components: Box::new([BarComponent::default(); MAX_COMPONENTS]),
            component_count: 0,
            next_component: 0,
            component_axis: 2,
            component_profile: f64::NAN,
            pending_seeds: [None; REPRESENTATIVES],
            pending_framing: [Framing::Unobserved; REPRESENTATIVES],
            pending_normals: [[0.; 2]; REPRESENTATIVES],
            pending_side_pitch: [0.; REPRESENTATIVES],
            pending_inspect: REPRESENTATIVES,
            pending_next: REPRESENTATIVES,
        }
    }
    /// Select the next call's hypotheses; start_locate resets progress, not policy.
    pub(crate) fn set_subtypes(&mut self, subtypes: Pdf417SubtypeSet) {
        self.pixel.subtypes = subtypes;
    }

    /// Borrow the reachable candidate prefix; later owner mutation invalidates this view.
    pub(crate) fn candidates(&self) -> &[Pdf417Candidate] {
        &self.candidates[..self.count]
    }

    /// Mirror the reachable primitive prefix into the owner's geometry view.
    /// Its region slots are copied separately; no source state/IDs are shared.
    pub(crate) fn copy_published_candidates(&mut self, candidates: &[Pdf417Candidate]) {
        assert!(self.count <= candidates.len() && candidates.len() <= MAX_CANDIDATES,
            "PDF417 published snapshot prefix regressed");
        self.candidates[self.count..candidates.len()]
            .copy_from_slice(&candidates[self.count..]);
        self.count = candidates.len();
    }

    /// Publish a structurally observed body into bounded record/candidate storage, suppressing duplicate body geometry.
    fn publish_candidate(
        &mut self,
        records: &RecordPool,
        image: MatrixImage<'_>,
        candidate: Pdf417Candidate,
    ) -> bool {
        if !self.pixel.allows_variant(candidate.variant) {
            return false;
        }
        if self.candidates[..self.count]
            .iter()
            .any(|c| self.pixel.same_body(c, &candidate))
        {
            return false;
        }
        if self.count == 128 {
            self.stop_code = 3;
            return true;
        }
        if self.count == self.max_regions {
            self.stop_code = 2;
            return true;
        }
        let region = self.regions.get(records, self.count as i64);
        let normalized: [f64; 8] = std::array::from_fn(|axis| candidate.corners[axis] / 320.);
        if barry_core__cnn_finalize(
            region,
            &normalized,
            1.,
            1.,
            0.,
            0.,
            image.width,
            image.height,
            true,
        ) {
            let mut r = region.borrow_mut();
            r.quality = candidate.fit_error;
            r.score = 1. / (1. + candidate.fit_error);
            r.support = 1;
            self.candidates[self.count] = candidate;
            self.count += 1;
        }
        false
    }

    /// Try local structural parsing around the supplied original-image corners without whole-image search.
    pub(crate) fn probe_region(
        &mut self,
        records: &RecordPool,
        image: MatrixImage<'_>,
        corners: &[f64; 8],
        deadline: f64,
    ) {
        if self.pixel.subtypes.is_empty() || self.stop_code != 0 || expired(deadline) {
            return;
        }
        if let Some(candidate) = self.pixel.probe_region(image, corners, 1., deadline) {
            let intersection = barry_core__cnn_intersection_area(
                corners,
                &candidate.corners,
                &mut self.pixel.clip_a,
                &mut self.pixel.clip_b,
            );
            if intersection >= 0.8 * barry_core__cnn_area(corners, 4) {
                self.publish_candidate(records, image, candidate);
            }
        }
        if expired(deadline) {
            self.stop_code = 1;
        }
    }

    /// Reset acquisition and reachable candidates for a new image; retain the original deadline and requested region cap.
    pub(crate) fn start_locate(&mut self, deadline: f64, max_regions: usize) {
        self.count = 0;
        self.stop_code = 0;
        self.complete = self.pixel.subtypes.is_empty();
        self.deadline = deadline;
        self.max_regions = max_regions.min(128);
        self.search.reset();
        self.source_regions.reset();
        self.component_count = 0;
        self.next_component = 0;
        self.component_axis = 2;
        self.component_profile = f64::NAN;
        self.clear_pending();
    }

    /// Discard all representative seeds and framing cues from the previous closed group.
    fn clear_pending(&mut self) {
        self.pending_seeds = [None; REPRESENTATIVES];
        self.pending_framing = [Framing::Unobserved; REPRESENTATIVES];
        self.pending_inspect = REPRESENTATIVES;
        self.pending_next = REPRESENTATIVES;
    }

    /// Expire threshold-dependent fit memos as cardinal acquisition moves past their supported profiles or changes axis.
    fn retire_components(&mut self, bar: BarSeed) {
        let axis = usize::from(bar.direction[0] == 0.);
        let coordinate = 1 - axis;
        let profile = bar.point[coordinate];
        if axis != self.component_axis {
            self.component_count = 0;
            self.next_component = 0;
        } else if profile != self.component_profile {
            let mut live = 0;
            for index in 0..self.component_count {
                let edge = self.components[index].edge;
                if profile <= edge.top[coordinate].max(edge.bottom[coordinate]) + 0.75 {
                    if live != index {
                        self.components[live] = self.components[index];
                    }
                    live += 1;
                }
            }
            if live != self.component_count {
                self.component_count = live;
                self.next_component = live % MAX_COMPONENTS;
            }
        }
        self.component_axis = axis;
        self.component_profile = profile;
    }

    /// Associate an admitted physical contact with reusable component fitting state and refine its source-supported body.
    fn refine_bar(
        &mut self,
        image: MatrixImage<'_>,
        tracked: TrackedSeed,
        guard_normal: Option<[f64; 2]>,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        let bar = tracked.observation;
        let source = Source {
            image,
            threshold: bar.threshold,
        };
        let seed = Seed {
            x: bar.point[0],
            y: bar.point[1],
            dx: tracked.direction[0],
            dy: tracked.direction[1],
            pitch: (bar.width / 8.).max(1.75),
            inverted: bar.inverted,
            guard_modules: 17,
            threshold: bar.threshold,
        };
        self.retire_components(bar);
        let cached = self.components[..self.component_count]
            .iter()
            .position(|c| {
                if c.direction != bar.direction
                    || c.inverted != bar.inverted
                    || c.threshold != bar.threshold
                {
                    return false;
                }
                let p = [bar.point[0] - c.edge.top[0], bar.point[1] - c.edge.top[1]];
                let along = p[0] * c.along[0] + p[1] * c.along[1];
                let distance = (p[0] * c.along[1] - p[1] * c.along[0]).abs();
                along >= 0.5 && along <= c.length - 0.5 && distance <= 0.75
            });
        let (index, mut left, trace_pitch) = if let Some(index) = cached {
            let c = self.components[index];
            if c.accepted {
                return None;
            }
            (index, c.edge, c.pitch)
        } else {
            let edge = self.pixel.trace(source, seed, true, deadline).or_else(|| {
                let [dx, dy] = guard_normal?;
                if expired(deadline) {
                    return None;
                }
                let oriented = Seed { dx, dy, ..seed };
                PixelScratch::trace_straight(source, oriented, true, false, deadline).or_else(|| {
                    if [dx, dy] == [seed.dx, seed.dy] || expired(deadline) {
                        return None;
                    }
                    self.pixel.trace(source, oriented, true, deadline)
                })
            })?;
            let d = [edge.bottom[0] - edge.top[0], edge.bottom[1] - edge.top[1]];
            let length = d[0].hypot(d[1]);
            let index = self.next_component;
            self.components[index] = BarComponent {
                edge,
                direction: bar.direction,
                threshold: bar.threshold,
                along: [d[0] / length, d[1] / length],
                length,
                slopes: [SlopeMemo::default(); 2],
                pitch: seed.pitch,
                inverted: bar.inverted,
                accepted: false,
            };
            self.component_count = (self.component_count + 1).min(MAX_COMPONENTS);
            self.next_component = (index + 1) % MAX_COMPONENTS;
            (index, edge, seed.pitch)
        };
        let longitudinal = [left.bottom[0] - left.top[0], left.bottom[1] - left.top[1]];
        let length = longitudinal[0].hypot(longitudinal[1]);
        if length < 6. {
            return None;
        }
        let along = [longitudinal[0] / length, longitudinal[1] / length];
        let mut across = [along[1], -along[0]];
        if across[0] * seed.dx + across[1] * seed.dy < 0. {
            across = [-across[0], -across[1]];
        }
        let fraction = (((seed.x - left.top[0]) * longitudinal[0]
            + (seed.y - left.top[1]) * longitudinal[1])
            / (length * length))
            .clamp(0., 1.);
        let p = [
            left.top[0] + longitudinal[0] * fraction,
            left.top[1] + longitudinal[1] * fraction,
        ];
        let p = boundary(source, p, across, seed.pitch * 1.2, seed.inverted, true)?;
        // Measure the actual normal first-bar width. The cardinal chord can
        // instead be limited by a short physical row at an oblique angle.
        let normal_width = observe_bar_width(source, p, across, seed.inverted, deadline)?;
        // Even the larger pitch hypothesis cannot reach a viable ten-module
        // guard when its complete original quarter-pixel window is this short.
        if normal_width / 4. * 24. <= 10. * 1.75 {
            return None;
        }
        let absolute_rms = left.rms * trace_pitch;
        // A full start has an eight-module first bar; every side RAP has a
        // two-to-four-module first bar with a continuous two-module core.
        for (hypothesis, (guard_modules, first_bar_modules)) in
            [(17, 8.), (10, 4.)].into_iter().enumerate()
        {
            if !self.pixel.allows_guard(guard_modules as usize) {
                continue;
            }
            let pitch = normal_width / first_bar_modules;
            // This hypothesis must reach even the shortest legal ten-module
            // guard inside its unchanged 24-pitch observation window.
            if pitch * 24. <= 10. * 1.75 {
                continue;
            }
            left.rms = absolute_rms / pitch;
            if left.rms > 0.35 {
                continue;
            }
            let seed = Seed {
                pitch,
                guard_modules,
                ..seed
            };
            // Tip slopes belong to the component, but the PDF417 ray must pass
            // through the supported row at this contact. Keep the same
            // quarter-pixel fitting scale; the final guard pitch is measured anew.
            let direction_pitch = (pitch * 4.).round() * 0.25;
            let direction_seed = Seed {
                pitch: direction_pitch,
                ..seed
            };
            let memo = self.components[index].slopes[hypothesis];
            let slopes = if memo.pitch == direction_pitch {
                memo.slopes
            } else {
                let slopes = body_slopes(source, left, direction_seed, along, across, deadline);
                if !expired(deadline) {
                    self.components[index].slopes[hypothesis] = SlopeMemo {
                        pitch: direction_pitch,
                        slopes,
                    };
                }
                slopes
            };
            let Some([top, bottom]) = slopes else {
                continue;
            };
            // Projective row lines share a vanishing point. Their slope in
            // this basis varies affinely with the intersection on the left edge.
            let slope = if guard_modules == 17 {
                top + (bottom - top) * fraction
            } else {
                (top + bottom) * 0.5
            };
            let direction = row_direction(along, across, slope);
            if let Some(candidate) = self
                .pixel
                .refine_directed_edge(source, seed, left, direction, EdgeFit::Original, deadline)
            {
                self.components[index].accepted = true;
                return Some(candidate);
            }
        }
        None
    }

    /// Retry a verified side RAP using its observed pitch to constrain both
    /// outer edges, then estimate the direction of this physical row.
    fn refine_micro_bar(
        &mut self,
        image: MatrixImage<'_>,
        bar: BarSeed,
        normal: [f64; 2],
        pitch: f64,
        deadline: f64,
    ) -> Option<Pdf417Candidate> {
        if expired(deadline) {
            return None;
        }
        let source = Source { image, threshold: bar.threshold };
        let seed = Seed {
            x: bar.point[0],
            y: bar.point[1],
            dx: normal[0],
            dy: normal[1],
            pitch,
            inverted: bar.inverted,
            guard_modules: 10,
            threshold: bar.threshold,
        };
        for fit in [EdgeFit::MicroStraight, EdgeFit::MicroLocalContrast] {
            if expired(deadline) {
                return None;
            }
            let Some(left) = PixelScratch::trace_straight(
                source, seed, true, fit == EdgeFit::MicroLocalContrast, deadline,
            ) else {
                continue;
            };
            let Some((along, across)) = bar_axes(left, seed) else { continue };
            let Some([top, bottom]) = body_slopes(source, left, seed, along, across, deadline)
                else { continue };
            let length = (left.bottom[0] - left.top[0]).hypot(left.bottom[1] - left.top[1]);
            let fraction = (((seed.x - left.top[0]) * along[0] + (seed.y - left.top[1]) * along[1])
                / length).clamp(0., 1.);
            let direction = row_direction(along, across, top + (bottom - top) * fraction);
            if let Some(candidate) = self.pixel.refine_directed_edge(source, seed, left, direction, fit, deadline) {
                return Some(candidate);
            }
        }
        None
    }

    /// Advance resumable localization under the stored original deadline; caller yields do not extend that budget.
    pub(crate) fn advance_locate(
        &mut self,
        records: &RecordPool,
        image: MatrixImage<'_>,
        deadline: f64,
        admit_until: f64,
    ) -> bool {
        for _ in 0..64 {
            match self.advance_source_unit(records, image, deadline, admit_until) {
                SourceUnit::Continue => {}
                SourceUnit::Yield => return false,
                SourceUnit::Done => return true,
            }
        }
        false
    }

    /// Prepare gradient proposals, inspect closed-group guards, then fit admitted representatives in bounded source units. A varied side-RAP sequence is required before Micro fitting.
    #[inline]
    fn advance_source_unit(
        &mut self,
        records: &RecordPool,
        image: MatrixImage<'_>,
        deadline: f64,
        admit_until: f64,
    ) -> SourceUnit {
        if self.complete || self.stop_code != 0 {
            return SourceUnit::Done;
        }
        let deadline = deadline.min(self.deadline);
        if expired(deadline) {
            self.stop_code = 1;
            return SourceUnit::Done;
        }
        if expired(admit_until) {
            return SourceUnit::Yield;
        }
        if !self.source_regions.ready() {
            return match self.source_regions.advance(image, deadline) {
                super::source_regions::RegionStep::Progress => SourceUnit::Yield,
                super::source_regions::RegionStep::Complete => SourceUnit::Continue,
                super::source_regions::RegionStep::Deadline => {
                    self.stop_code = 1;
                    SourceUnit::Done
                }
            };
        }
        while self.pending_inspect < self.pending_seeds.len()
            && self.pending_seeds[self.pending_inspect].is_none()
        {
            self.pending_inspect += 1;
        }
        if self.pending_inspect < self.pending_seeds.len() {
            let index = self.pending_inspect;
            self.pending_inspect += 1;
            if let Some(bar) = self.pending_seeds[index] {
                // Observe one actual representative per bounded source unit. Keep
                // its cue and original seed until the whole group is inspected;
                // dense fitting cannot establish this admission evidence.
                let normal = match super::orientation::source_normal(image, bar, deadline) {
                    Some(normal) if normal.dominant || bar.span < 3. => Some(normal.direction),
                    _ if bar.span >= 3. => Some(bar.direction),
                    _ => None,
                };
                self.pending_framing[index] = if let Some(normal) = normal {
                    self.pending_normals[index] = normal;
                    framing_requested(
                        image, bar, normal, deadline, self.pixel.subtypes,
                        &mut self.pending_side_pitch[index],
                    )
                } else {
                    Framing::Unobserved
                };
            }
            if expired(deadline) {
                self.stop_code = 1;
            }
            return if self.stop_code != 0 { SourceUnit::Done } else { SourceUnit::Continue };
        }
        if self.pending_next == 0 && self.pending_framing[..2].contains(&Framing::Full) {
            if let (Some(first), Some(second)) = (
                self.pending_seeds[0].as_ref(), self.pending_seeds[1].as_ref(),
            ) {
                // Preserve the initial two observations' original Full fitting
                // hints, but only after closed-group guard evidence is finished.
                // Later representatives retain their whole-track support.
                let axis = usize::from(first.observation.direction[0] == 0.);
                let along = second.observation.point[axis] - first.observation.point[axis];
                let across = second.observation.point[1 - axis] - first.observation.point[1 - axis];
                let length = along.hypot(across);
                if length > 0. {
                    let facing = if across * first.observation.direction[axis] < 0. { -1. } else { 1. };
                    let mut direction = first.observation.direction;
                    direction[axis] = facing * across / length;
                    direction[1 - axis] = -facing * along / length;
                    for index in 0..2 {
                        if self.pending_framing[index] == Framing::Full {
                            if let Some(seed) = self.pending_seeds[index].as_mut() {
                                seed.direction = direction;
                                seed.span = across.abs();
                            }
                        }
                    }
                }
            }
        }
        let first_side = self.pending_framing.iter().find_map(|framing| match framing {
            Framing::Side { index } => Some(*index),
            _ => None,
        });
        let varied_side = first_side.is_some_and(|first| {
            self.pending_framing
                .iter()
                .any(|framing| matches!(framing, Framing::Side { index } if *index != first))
        });
        while self.pending_next < self.pending_seeds.len() {
            let index = self.pending_next;
            self.pending_next += 1;
            let bar = self.pending_seeds[index].take();
            let admitted = match self.pending_framing[index] {
                Framing::Full => true,
                Framing::Side { .. } => varied_side,
                Framing::Unobserved => false,
            };
            if let Some(bar) = bar.filter(|_| admitted) {
                if expired(deadline) {
                    self.stop_code = 1;
                    return SourceUnit::Done;
                }
                let guard_normal = (self.pending_framing[index] == Framing::Full)
                    .then(|| self.pending_normals[index]);
                let candidate = self.refine_bar(image, bar, guard_normal, deadline).or_else(|| {
                    if !matches!(self.pending_framing[index], Framing::Side { .. }) {
                        return None;
                    }
                    self.refine_micro_bar(
                        image, bar.observation, self.pending_normals[index],
                        self.pending_side_pitch[index], deadline,
                    )
                });
                if let Some(candidate) = candidate {
                    if self.publish_candidate(records, image, candidate) {
                        return SourceUnit::Done;
                    }
                }
                if expired(deadline) {
                    self.stop_code = 1;
                }
                return if self.stop_code != 0 { SourceUnit::Done } else { SourceUnit::Yield };
            }
        }
        self.clear_pending();
        let source_regions = &self.source_regions;
        match self
            .search
            .advance(image, &mut self.pixel.row_ids[90..], deadline, |seed| source_regions.admits_bar(seed))
        {
            ClosedStep::Closed(seeds) => {
                // As in the original tracker, an isolated profile supplies no
                // longitudinal support. Other independently supported groups
                // remain eligible; this says nothing about barcode absence.
                if seeds[0].as_ref().is_some_and(|seed| seed.span == 0.) {
                    return SourceUnit::Continue;
                }
                self.pending_seeds = seeds;
                self.pending_inspect = 0;
                self.pending_next = 0;
                SourceUnit::Continue
            }
            ClosedStep::Progress => SourceUnit::Yield,
            ClosedStep::Complete => {
                self.complete = true;
                SourceUnit::Done
            }
            ClosedStep::Deadline => {
                self.stop_code = 1;
                SourceUnit::Done
            }
            ClosedStep::WorkLimit => {
                self.stop_code = 3;
                SourceUnit::Done
            }
        }
    }
}

impl Pdf417Decoder {
    /// Source parsing policy is independent of scalar correction and payload state.
    pub(crate) fn set_subtypes(&mut self, subtypes: Pdf417SubtypeSet) {
        self.clear_result();
        self.pixel.subtypes = subtypes;
    }

    /// Revalidate a generic proposal against an already observed stacked grid.
    /// Neither correction nor payload comparison participates in this proof.
    pub(crate) fn source_matches(
        &mut self,
        image: MatrixImage<'_>,
        proposed: &[f64; 8],
        observed: &[f64; 8],
        variant: Pdf417Variant,
        rows: u16,
        columns: u16,
        deadline: f64,
    ) -> bool {
        if !self.pixel.allows_variant(variant) {
            return false;
        }
        let Some(candidate) = self.pixel.probe_region(image, proposed, 0.08, deadline) else {
            return false;
        };
        if candidate.variant != variant || candidate.rows != rows || candidate.columns != columns {
            return false;
        }
        let intersection = barry_core__cnn_intersection_area(
            &candidate.corners,
            observed,
            &mut self.pixel.clip_a,
            &mut self.pixel.clip_b,
        );
        let union = barry_core__cnn_area(&candidate.corners, 4) + barry_core__cnn_area(observed, 4)
            - intersection;
        union > 0. && intersection >= 0.7 * union
    }

    /// Borrow geometry only for the last accepted sampled decode; absence means no accepted candidate is retained.
    pub(crate) fn sampled_candidate(&self) -> Option<&Pdf417Candidate> {
        self.pixel.accepted_candidate.as_ref()
    }
    /// Sample three within-row phases into fixed words/erasures; conflicting or absent observations become erasures before correction under the same deadline.
    pub(crate) fn decode_candidate(
        &mut self,
        image: MatrixImage<'_>,
        candidate: &Pdf417Candidate,
        deadline: f64,
    ) -> Pdf417Status {
        self.clear_result();
        if !self.pixel.allows_variant(candidate.variant) {
            return Pdf417Status::NotFound;
        }
        if super::decoder::layout_data_count(candidate).is_none() {
            return Pdf417Status::NotFound;
        }
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        let image = match region_source(image, &candidate.sampling_corners, deadline) {
            Some(v) => v,
            None => {
                return if expired(deadline) {
                    Pdf417Status::Deadline
                } else {
                    Pdf417Status::NotFound
                }
            }
        };
        let rows = candidate.rows as usize;
        let columns = candidate.columns as usize;
        if rows == 0 || columns == 0 || rows * columns > 928 {
            return Pdf417Status::NotFound;
        }
        let cluster_start = if candidate.variant == Pdf417Variant::Micro {
            let id = match candidate.micro_layout {
                Some(i) if (i as usize) < MICRO_LAYOUTS.len() => i as usize,
                _ => return Pdf417Status::NotFound,
            };
            let layout = MICRO_LAYOUTS[id];
            if layout.rows != candidate.rows || layout.columns != candidate.columns {
                return Pdf417Status::NotFound;
            }
            layout.cluster as usize
        } else {
            if rows < 3 || rows > 90 || columns > 30 {
                return Pdf417Status::NotFound;
            }
            0
        };
        let mut h = [0.; 9];
        let w = width(candidate.variant, columns);
        if !crate::projective::quad_homography(
            &candidate.sampling_corners,
            w as f64,
            rows as f64,
            &mut h,
            deadline,
        ) {
            return if expired(deadline) {
                Pdf417Status::Deadline
            } else {
                Pdf417Status::NotFound
            };
        }
        let mut status = self.sample_candidate_words(image, &h, candidate, cluster_start, false, deadline);
        if status == Pdf417Status::NotFound && candidate.variant == Pdf417Variant::Micro {
            status = self.sample_candidate_words(image, &h, candidate, cluster_start, true, deadline);
        }
        if status == Pdf417Status::Accepted {
            self.pixel.accepted_candidate = Some(*candidate);
        }
        status
    }

    fn sample_candidate_words(
        &mut self, image: Source<'_>, h: &[f64; 9], candidate: &Pdf417Candidate,
        cluster_start: usize, local_contrast: bool, deadline: f64,
    ) -> Pdf417Status {
        let rows = candidate.rows as usize;
        let columns = candidate.columns as usize;
        self.word_count = rows * columns;
        self.erasure_count = 0;
        for row in 0..rows {
            if expired(deadline) {
                return Pdf417Status::Deadline;
            }
            let cluster = (cluster_start + row) % 3;
            for col in 0..columns {
                let index = row * columns + col;
                let x = data_x(candidate.variant, columns, col) as f64;
                let mut selected = None;
                let mut conflict = false;
                for phase in [0.5, 0.35, 0.65] {
                    let y = row as f64 + phase;
                    let observation = if local_contrast {
                        local_pattern::<17>(image, h, x, y, candidate.inverted).and_then(|(s, bits)| {
                            exact_word(bits, cluster).or_else(|| {
                                observed_runs(s, h, x, y, cluster, candidate.inverted, deadline)
                            })
                        })
                    } else {
                        observed_word(image, h, x, y, cluster, candidate.inverted, deadline)
                    };
                    if let Some(v) = observation {
                        if let Some(old) = selected {
                            if old != v {
                                conflict = true;
                            }
                        } else {
                            selected = Some(v);
                        }
                    }
                }
                if conflict || selected.is_none() {
                    self.words[index] = 0;
                    self.erasures[self.erasure_count] = index as u16;
                    self.erasure_count += 1;
                } else {
                    self.words[index] = selected.unwrap();
                }
            }
        }
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        self.decode_loaded(candidate, deadline)
    }
    /// Validate supplied pixel corners, try four local orientations and both polarities, then decode structurally inferred candidates without global search.
    pub(crate) fn decode_region(
        &mut self,
        image: MatrixImage<'_>,
        corners: &[f64; 8],
        deadline: f64,
    ) -> Pdf417Status {
        self.clear_result();
        if self.pixel.subtypes.is_empty() {
            return Pdf417Status::NotFound;
        }
        if expired(deadline) {
            return Pdf417Status::Deadline;
        }
        if crate::canonical_corners(corners).is_err() {
            return Pdf417Status::NotFound;
        }
        let source = match region_source(image, corners, deadline) {
            Some(v) => v,
            None => {
                return if expired(deadline) {
                    Pdf417Status::Deadline
                } else {
                    Pdf417Status::NotFound
                }
            }
        };
        // Supplied quadrilaterals stay local: projective profiles only, never the image search.
        for orientation in 0..4 {
            let mut q = [0.; 8];
            for k in 0..4 {
                q[2 * k] = corners[2 * ((k + orientation) % 4)];
                q[2 * k + 1] = corners[2 * ((k + orientation) % 4) + 1];
            }
            for inverted in [false, true] {
                if let Some(candidate) = self.pixel.supplied(source, q, inverted, 0.08, deadline) {
                    let status = self.decode_candidate(image, &candidate, deadline);
                    if status != Pdf417Status::NotFound {
                        return status;
                    }
                }
                if expired(deadline) {
                    return Pdf417Status::Deadline;
                }
            }
        }
        Pdf417Status::NotFound
    }
}

impl std::fmt::Debug for Pdf417Frontend {
    /// Report scalar localization state without exposing image or workspace contents.
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Pdf417Frontend")
            .field("count", &self.count)
            .field("stop_code", &self.stop_code)
            .field("complete", &self.complete)
            .finish()
    }
}

#[cfg(test)]
mod sampling_tests {
    use super::*;

    /// Unbatched quarter-pixel transition oracle for grouped guard observation regressions.
    fn scalar_guard_edges(
        image: Source<'_>,
        origin: [f64; 2],
        direction: [f64; 2],
        pitch: f64,
        inverted: bool,
        edges: &mut [f64; 10],
    ) -> Option<usize> {
        let mut count = 0;
        let mut last = true;
        let mut t = 0.25;
        while t < pitch * 24. && count < 9 {
            let black = dark(
                image,
                origin[0] + direction[0] * t,
                origin[1] + direction[1] * t,
                inverted,
            )?;
            if black != last {
                edges[count] = t - 0.125;
                count += 1;
                last = black;
            }
            t += 0.25;
        }
        Some(count)
    }

    /// Regression: grouped guard edges preserve transitions limits and finished prefix before unknown.
    #[test]
    fn grouped_guard_edges_preserve_transitions_limits_and_finished_prefix_before_unknown() {
        let (width, height, stride) = (83usize, 71usize, 89usize);
        let pixels: Vec<_> = (0..stride * (height - 1) + width)
            .map(|i| ((i * 73 + i / stride * 29) % 256) as u8)
            .collect();
        let image = MatrixImage {
            pixels: BarryGray::new(&pixels),
            width: width as i64,
            height: height as i64,
            stride: stride as i64,
        };
        for angle in 0..32 {
            let theta = angle as f64 * std::f64::consts::PI / 16.;
            let direction = [theta.cos(), theta.sin()];
            for origin in [[0.5, 0.5], [41.125, 35.875], [82.5, 70.5], [-0.125, 30.]] {
                for pitch in [
                    (1f64 / 96.).next_down(),
                    1. / 96.,
                    (1f64 / 96.).next_up(),
                    1.75,
                    2.1,
                    10.13,
                    100.,
                ] {
                    for threshold in [0., 63.25, 127.5, 201.75, 255.] {
                        for inverted in [false, true] {
                            let source = Source { image, threshold };
                            let mut expected = [0.; 10];
                            let mut actual = [0.; 10];
                            let count = scalar_guard_edges(
                                source,
                                origin,
                                direction,
                                pitch,
                                inverted,
                                &mut expected,
                            );
                            assert_eq!(
                                observe_guard_edges(
                                    source,
                                    origin,
                                    direction,
                                    pitch,
                                    inverted,
                                    &mut actual,
                                    f64::INFINITY
                                ),
                                count
                            );
                            if let Some(count) = count {
                                for i in 0..count {
                                    assert_eq!(actual[i].to_bits(), expected[i].to_bits());
                                }
                            }
                        }
                    }
                }
            }
        }
        for width in [13usize, 21] {
            let pixels: Vec<_> = (0..width)
                .map(|x| if x / 2 % 2 == 0 { 0 } else { 255 })
                .collect();
            let source = Source {
                image: MatrixImage {
                    pixels: BarryGray::new(&pixels),
                    width: width as i64,
                    height: 1,
                    stride: width as i64,
                },
                threshold: 127.5,
            };
            let mut edges = [0.; 10];
            assert_eq!(
                observe_guard_edges(
                    source,
                    [0.5, 0.5],
                    [1., 0.],
                    2.,
                    false,
                    &mut edges,
                    f64::INFINITY
                ),
                if width == 21 { Some(9) } else { None }
            );
        }
    }

    /// Unbatched quarter-pixel run-width oracle for grouped mask/crossing regressions.
    fn scalar_bar_width(
        image: Source<'_>,
        origin: [f64; 2],
        direction: [f64; 2],
        inverted: bool,
    ) -> Option<f64> {
        let mut last = gray(
            image,
            origin[0] + direction[0] * 0.125,
            origin[1] + direction[1] * 0.125,
        )?;
        if (last < image.threshold) == inverted {
            return None;
        }
        let mut t = 0.625;
        loop {
            let value = gray(
                image,
                origin[0] + direction[0] * t,
                origin[1] + direction[1] * t,
            )?;
            if (value < image.threshold) == inverted {
                return Some(t - 0.5 + 0.5 * (image.threshold - last) / (value - last));
            }
            last = value;
            t += 0.5;
        }
    }

    /// Regression: grouped bar width preserves crossing bits polarity unknown and group boundaries.
    #[test]
    fn grouped_bar_width_preserves_crossing_bits_polarity_unknown_and_group_boundaries() {
        let (width, height, stride) = (281usize, 97usize, 293usize);
        let mut pixels = vec![245u8; stride * (height - 1) + width];
        for y in 0..height {
            for x in 5..200 {
                pixels[y * stride + x] = (17 + (x / 37 + y / 11) % 29) as u8;
            }
        }
        let image = MatrixImage {
            pixels: BarryGray::new(&pixels),
            width: width as i64,
            height: height as i64,
            stride: stride as i64,
        };
        for angle in 0..32 {
            let theta = angle as f64 * std::f64::consts::PI / 16.;
            let direction = [theta.cos(), theta.sin()];
            for origin in [
                [5., 48.5],
                [37.25, 40.875],
                [199.75, 70.5],
                [270., 0.5],
                [-0.125, 30.],
            ] {
                for threshold in [0., 17.25, 31.5, 127.5, 240.25, 255.] {
                    for inverted in [false, true] {
                        let source = Source { image, threshold };
                        let expected =
                            scalar_bar_width(source, origin, direction, inverted).map(f64::to_bits);
                        assert_eq!(
                            observe_bar_width(source, origin, direction, inverted, f64::INFINITY)
                                .map(f64::to_bits),
                            expected
                        );
                    }
                }
            }
        }
        assert_eq!(
            observe_bar_width(
                Source {
                    image,
                    threshold: 127.5
                },
                [5., 48.5],
                [1., 0.],
                false,
                crate::clock::perf_counter() - 1.
            ),
            None
        );
    }

    /// Observe the entire bounded boundary neighbourhood independently to check closest-crossing selection and tie order.
    fn full_boundary_oracle(
        image: Source<'_>,
        p: [f64; 2],
        d: [f64; 2],
        radius: f64,
        inverted: bool,
        entering: bool,
    ) -> Option<[f64; 2]> {
        let count = (4. * radius).ceil() as usize;
        let samples: Vec<_> = (0..=count)
            .map(|index| {
                let t = -radius + index as f64 * 0.5;
                (t, gray(image, p[0] + d[0] * t, p[1] + d[1] * t))
            })
            .collect();
        let mut chosen = None;
        let mut distance = f64::INFINITY;
        for pair in samples.windows(2) {
            let [(a, Some(previous)), (b, Some(current))] = pair else {
                continue;
            };
            let before = (*previous < image.threshold) != inverted;
            let after = (*current < image.threshold) != inverted;
            if before == after || after != entering {
                continue;
            }
            let fraction = (image.threshold - previous) / (current - previous);
            let edge = a + fraction * (b - a);
            if edge.abs() < distance {
                chosen = Some([p[0] + d[0] * edge, p[1] + d[1] * edge]);
                distance = edge.abs();
            }
        }
        chosen
    }

    /// Regression: closest boundary matches full observations and keeps leftmost ties.
    #[test]
    fn closest_boundary_matches_full_observations_and_keeps_leftmost_ties() {
        let (width, height, stride) = (19usize, 17usize, 23usize);
        for kind in 0..5 {
            let mut pixels = vec![0u8; stride * (height - 1) + width];
            for y in 0..height {
                for x in 0..width {
                    pixels[y * stride + x] = match kind {
                        0 => {
                            if x / 2 % 2 == 0 {
                                0
                            } else {
                                255
                            }
                        }
                        1 => {
                            if (x + y) % 2 == 0 {
                                0
                            } else {
                                255
                            }
                        }
                        2 => ((x * 37 + y * 11) % 256) as u8,
                        3 => 0,
                        _ => 255,
                    };
                }
            }
            let image = MatrixImage {
                pixels: crate::algorithm::BarryGray::new(&pixels),
                width: width as i64,
                height: height as i64,
                stride: stride as i64,
            };
            for angle in 0..32 {
                let a = angle as f64 * std::f64::consts::PI / 16.;
                let direction = [a.cos(), a.sin()];
                for point in [[9.5, 8.5], [-0.5, 0.], [18.75, 16.5], [4.125, 6.875]] {
                    for radius in [0.5, 0.75, 1.75, 4.3, 10.25] {
                        for threshold in [0., 63.5, 127.5, 255.] {
                            let source = Source { image, threshold };
                            for inverted in [false, true] {
                                for entering in [false, true] {
                                    let expected = full_boundary_oracle(
                                        source, point, direction, radius, inverted, entering,
                                    );
                                    let actual = boundary(
                                        source, point, direction, radius, inverted, entering,
                                    );
                                    assert_eq!(actual.map(|q| q.map(f64::to_bits)),
                                        expected.map(|q| q.map(f64::to_bits)),
                                        "pattern={kind} angle={angle} point={point:?} radius={radius} threshold={threshold} polarity={inverted} entering={entering}");
                                }
                            }
                        }
                    }
                }
            }
        }
        let mut pixels = vec![255u8; 24 * 16];
        for row in pixels.chunks_exact_mut(24) {
            row[10..12].fill(0);
            row[14..16].fill(0);
        }
        let source = Source {
            image: MatrixImage {
                pixels: crate::algorithm::BarryGray::new(&pixels),
                width: 24,
                height: 16,
                stride: 24,
            },
            threshold: 127.5,
        };
        assert_eq!(
            boundary(source, [12., 8.5], [1., 0.], 4., false, true),
            Some([10., 8.5])
        );
    }
}
