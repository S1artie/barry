// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Composite proposal routing, not payload recognition.
//!
//! Learned linear views and independently source-fitted bodies share an original
//! absolute `perf_counter` deadline in seconds (infinity means unlimited).
//! Classification changes service order; it is not admission or decode success.
//! Merge priority and geometric dedup are deterministic, using fixed region and
//! clipping scratch. Published corners/bounds remain in original-image pixels.
//! Integer constants wrapped in inherited `unsafe` blocks are only action tags;
//! actual borrowed image lifetime is enforced by actor drain/retirement.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::aztec::source::{Frontend as AztecFrontend, Progress as AztecProgress};
use crate::maxicode::source::{Frontend as MaxiCodeFrontend, Progress as MaxiCodeProgress};
use crate::databar::source::{Constituents as DataBarConstituents, Frontend as DataBarFrontend,
    Progress as DataBarProgress};
use crate::dotcode::source::{DotOnly, Frontend as DotCodeFrontend, Progress as DotCodeProgress};
use crate::hanxin::source::{Frontend as HanXinFrontend, Progress as HanXinProgress};
use crate::pdf417::Pdf417Frontend;

#[path = "parallel.rs"]
pub(crate) mod parallel;
use parallel::SourceActors;
use crate::options::FrameMode;
use crate::{SymbologySelection, SymbologySet};

/// No preferred family, including source-fitted PDF417 geometry.
pub const UNCERTAIN: i64 = 0_i64;

/// Learned region routed as linear-like; not a decoded format assertion.
pub const LINEAR_LIKE: i64 = 1_i64;

/// Region routed as matrix-like; payload validation remains required.
pub const MATRIX_LIKE: i64 = 2_i64;

/// Terminal localization action, with status retained on the coordinator.
pub const LOCALIZATION_DONE: i64 = 0_i64;

/// Request one learned primary view and require a matching reply.
pub const LINEAR_VIEW: i64 = 1_i64;

/// Serial QR source opportunity has yielded its current proposal prefix.
pub const MATRIX_READY: i64 = 2_i64;

/// Serial Data Matrix opportunity has yielded its current proposal prefix.
pub const DATA_MATRIX_READY: i64 = 3_i64;

/// PDF/source scheduling turn has advanced; it need not contain a decoded result.
pub const PDF417_READY: i64 = 4;

/// One canonically reachable actor-retained decoder output is ready to commit.
pub const SOURCE_READY: i64 = 5;

/// Serial Aztec source opportunity has yielded its current proposal prefix.
pub(crate) const AZTEC_READY: i64 = 6;
/// A fitted Aztec body, not eligible for the QR/DM matrix wave (QR uses 0..=3).
pub(crate) const AZTEC_ORIGIN: i64 = 4;

/// Serial MaxiCode source opportunity has yielded its current proposal prefix.
pub(crate) const MAXICODE_READY: i64 = 7;
/// A fitted MaxiCode body, not eligible for the QR/DM matrix wave.
pub(crate) const MAXICODE_ORIGIN: i64 = 5;

/// Serial DataBar source opportunity has yielded its current proposal prefix.
pub(crate) const DATABAR_READY: i64 = 8;
/// A fitted DataBar body, not eligible for legacy linear or matrix waves.
pub(crate) const DATABAR_ORIGIN: i64 = 6;

/// Serial DotCode source opportunity has yielded its current proposal prefix.
pub(crate) const DOTCODE_READY: i64 = 9;
/// Fitted DotCode lattice, not eligible for another family decoder.
pub(crate) const DOTCODE_ORIGIN: i64 = 7;

/// Serial Han Xin source opportunity has yielded its current proposal prefix.
pub(crate) const HAN_XIN_READY: i64 = 10;
/// Finder/structure-supported Han Xin geometry, independent of message eligibility.
pub(crate) const HAN_XIN_ORIGIN: i64 = 8;

pub(crate) fn aztec_source_status(progress: AztecProgress) -> (bool, i64) {
    match progress {
        AztecProgress::Pending => (false, 0),
        AztecProgress::Done => (true, 0),
        AztecProgress::Deadline => (true, 1),
        AztecProgress::WorkLimit => (true, 3),
    }
}

pub(crate) fn maxicode_source_status(progress: MaxiCodeProgress) -> (bool, i64) {
    match progress {
        MaxiCodeProgress::Pending => (false, 0),
        MaxiCodeProgress::Done => (true, 0),
        MaxiCodeProgress::Deadline => (true, 1),
        MaxiCodeProgress::WorkLimit => (true, 3),
    }
}

pub(crate) fn databar_source_status(progress: DataBarProgress) -> (bool, i64) {
    match progress {
        DataBarProgress::Pending => (false, 0),
        DataBarProgress::Done => (true, 0),
        DataBarProgress::Deadline => (true, 1),
        DataBarProgress::WorkLimit => (true, 3),
    }
}

pub(crate) fn dotcode_source_status(progress: DotCodeProgress) -> (bool, i64) {
    match progress {
        DotCodeProgress::Pending => (false, 0),
        DotCodeProgress::Done => (true, 0),
        DotCodeProgress::Deadline => (true, 1),
        DotCodeProgress::WorkLimit => (true, 3),
    }
}

pub(crate) fn han_xin_source_status(progress: HanXinProgress) -> (bool, i64) {
    match progress {
        HanXinProgress::Pending => (false, 0),
        HanXinProgress::Done => (true, 0),
        HanXinProgress::Deadline => (true, 1),
        HanXinProgress::WorkLimit => (true, 3),
    }
}

fn constituent_match(component: &[f64; 8], other: &CNNRegion, a: &mut [f64], b: &mut [f64]) -> bool {
    let intersection = barry_core__cnn_intersection_area(component, &other.corners, a, b);
    if intersection <= 0. { return false; }
    let a = barry_core__cnn_area(component, 4);
    let b = barry_core__cnn_area(&other.corners, 4);
    let intersection = intersection.min(a.min(b));
    // Learned proposals may cover only a strip of a real component. Require
    // strong coverage of that observed component, never of the union envelope.
    intersection >= 0.70 * (a + b - intersection) || intersection >= 0.90 * b
}

fn pixel_span(quad: &[f64], y: usize, width: usize, margin: f64) -> (usize, usize) {
    let y = y as f64 + 0.5;
    let mut left = f64::INFINITY;
    let mut right = f64::NEG_INFINITY;
    for i in 0..4 {
        let j = (i + 1) % 4;
        let a = quad[2 * i + 1];
        let b = quad[2 * j + 1];
        let min_y = a.min(b);
        let max_y = a.max(b);
        if margin == 0. {
            if y >= min_y && y < max_y {
                let x = quad[2 * i] + (y - a) * (quad[2 * j] - quad[2 * i]) / (b - a);
                left = left.min(x);
                right = right.max(x);
            }
        } else if y + margin >= min_y && y - margin <= max_y {
            // Intersect the edge with the narrow vertical tolerance band as
            // well as using the existing horizontal subpixel tolerance.
            let x0 = quad[2 * i];
            let x1 = quad[2 * j];
            let (lo, hi) = if a == b {
                (x0.min(x1), x0.max(x1))
            } else {
                let slope = (x1 - x0) / (b - a);
                let x = x0 + ((y - margin).max(min_y) - a) * slope;
                let z = x0 + ((y + margin).min(max_y) - a) * slope;
                (x.min(z), x.max(z))
            };
            left = left.min(lo);
            right = right.max(hi);
        }
    }
    if left >= right { return (0, 0); }
    (((left - 0.5 - margin).ceil() as usize).min(width),
        (((right - 0.5 + margin).floor() + 1.) as usize).min(width))
}

/// The bbox test avoids sampling unrelated supported regions. Unlike this
/// preflight, attribution itself uses the separate convex component quads.
fn proposal_crosses(quad: &[f64; 8], proposal: &CNNRegion) -> bool {
    let minmax = |axis| quad.iter().skip(axis).step_by(2).fold(
        (f64::INFINITY, f64::NEG_INFINITY), |(lo, hi), &value| (lo.min(value), hi.max(value)));
    let (left, right) = minmax(0);
    let (top, bottom) = minmax(1);
    left < proposal.right as f64 && right > proposal.left as f64
        && top < proposal.bottom as f64 && bottom > proposal.top as f64
}

#[derive(Clone, Copy)]
struct InkLevels {
    threshold: f64,
    contrast: f64,
    invert: u8,
    smooth_paper: bool,
}

/// Measure the polarity-adjusted tonal span inside a source-fitted body.
/// A weak span cannot establish ownership of a learned proposal.
fn source_ink_levels(quad: &[f64; 8], image: MatrixImage<'_>, inverted: bool) -> Option<InkLevels> {
    let invert = if inverted { u8::MAX } else { 0 };
    let (mut lo, mut hi) = (u8::MAX, u8::MIN);
    for row in 1..8 {
        let v = f64::from(row) / 8.;
        for column in 1..8 {
            let u = f64::from(column) / 8.;
            let pos = |axis| {
                let a = quad[axis] + u * (quad[axis + 2] - quad[axis]);
                let b = quad[axis + 6] + u * (quad[axis + 4] - quad[axis + 6]);
                a + v * (b - a)
            };
            let (x, y) = (pos(0).floor() as i64, pos(1).floor() as i64);
            if (0..image.width).contains(&x) && (0..image.height).contains(&y) {
                let pixel = image.pixels.as_slice()[(y * image.stride + x) as usize] ^ invert;
                lo = lo.min(pixel);
                hi = hi.max(pixel);
            }
        }
    }
    if hi <= lo || hi - lo < 16 { return None; }
    Some(InkLevels { threshold: (f64::from(lo) + f64::from(hi)) * 0.5,
        contrast: f64::from(hi - lo), invert, smooth_paper: false })
}

fn proposal_area(proposal: &CNNRegion) -> usize {
    (proposal.right - proposal.left) as usize * (proposal.bottom - proposal.top) as usize
}

/// In a uniformly sampled crop no bars can support a learned proposal.
/// Check the full visible bbox so even a possible edge symbol is kept.
fn flat_proposal(proposal: &CNNRegion, image: MatrixImage<'_>, deadline: f64,
    remaining_pixels: &mut usize) -> bool {
    let area = proposal_area(proposal);
    if area == 0 || area > *remaining_pixels { return false; }
    let bytes = image.pixels.as_slice();
    let (left, right, stride) = (proposal.left as usize, proposal.right as usize, image.stride as usize);
    let sample = bytes[proposal.top as usize * stride + left];
    for y in proposal.top as usize..proposal.bottom as usize {
        if perf_counter() >= deadline { return false; }
        *remaining_pixels -= right - left;
        if bytes[y * stride + left..y * stride + right].iter().any(|&pixel| pixel != sample) {
            return false;
        }
    }
    true
}

/// Drop a learned quad only when a source fit accounts for its observed ink
/// and its visible exterior is unmarked paper.
fn attributed_proposal(candidates: [Option<&[f64; 8]>; 3], levels: InkLevels,
    proposal: &CNNRegion, image: MatrixImage<'_>, deadline: f64, remaining_pixels: &mut usize) -> bool {
    let area = proposal_area(proposal);
    if area == 0 || area > *remaining_pixels { return false; }
    *remaining_pixels -= area;
    let width = image.width as usize;
    let stride = image.stride as usize;
    let bytes = image.pixels.as_slice();
    let floor = (levels.threshold + 0.125 * levels.contrast) as u8;
    let dark = levels.threshold as u8;
    let mut lightest = u8::MIN;
    let mut darkest = u8::MAX;
    // Smooth paper applies only to one independently fitted DotCode quad.
    // Keep the previous row's proposal and covered span for its vertical check.
    let mut previous = (0, 0, (0, 0));
    let mut supported_rows = 0;
    for y in proposal.top as usize..proposal.bottom as usize {
        if perf_counter() >= deadline { return false; }
        let (left, right) = pixel_span(&proposal.corners, y, width, 0.);
        if left == right {
            previous = (0, 0, (0, 0));
            continue;
        }
        let row = &bytes[y * stride..y * stride + width];
        let mut spans = candidates.map(|quad| quad.map_or((0, 0), |q| pixel_span(q, y, width, 0.75)));
        let covered = spans[0];
        let mut blank = |start: usize, end: usize| {
            for x in start..end {
                let pixel = row[x] ^ levels.invert;
                if pixel <= floor { return false; }
                if levels.smooth_paper {
                    let (lo, hi, (inside_lo, inside_hi)) = previous;
                    if x > start && row[x].abs_diff(row[x - 1]) > 6
                        || lo <= x && x < hi && !(inside_lo <= x && x < inside_hi)
                            && row[x].abs_diff(bytes[(y - 1) * stride + x]) > 6 { return false; }
                } else {
                    lightest = lightest.max(pixel);
                    darkest = darkest.min(pixel);
                    if lightest - darkest > 8 { return false; }
                }
            }
            true
        };
        spans.sort_unstable_by_key(|&(start, _)| start);
        let mut until = left;
        let mut supported = false;
        for (start, end) in spans {
            let start = start.max(until);
            let end = end.min(right);
            if start >= end { continue; }
            if !blank(until, start) { return false; }
            if supported_rows < 2 && !supported {
                supported = row[start..end].iter().any(|&pixel| pixel ^ levels.invert < dark);
            }
            until = end;
        }
        if !blank(until, right) { return false; }
        previous = (left, right, covered);
        supported_rows += usize::from(supported);
    }
    supported_rows >= 2
}

fn databar_explains_proposal(components: &DataBarConstituents, proposal: &CNNRegion,
    image: MatrixImage<'_>, deadline: f64, remaining_pixels: &mut usize) -> bool {
    let quads = [Some(&components.primary), components.upper.as_ref(), components.separator.as_ref()];
    if !quads.iter().flatten().any(|quad| proposal_crosses(quad, proposal)) { return false; }
    let levels = InkLevels { threshold: components.threshold, contrast: components.contrast,
        invert: 0, smooth_paper: false };
    attributed_proposal(quads, levels, proposal, image, deadline, remaining_pixels)
}

fn dotcode_explains_proposal(records: &RecordPool, regions: RegionSlots, count: usize,
    proposal: &CNNRegion, image: MatrixImage<'_>, deadline: f64, remaining_pixels: &mut usize) -> bool {
    (0..count).any(|i| {
        if perf_counter() >= deadline { return false; }
        let body = regions.get(records, i as i64).borrow();
        let corners = std::array::from_fn(|k| body.corners[k]);
        proposal_crosses(&corners, proposal)
            && source_ink_levels(&corners, image, body.matrix_polarity == -1).is_some_and(|mut levels| {
                levels.smooth_paper = true;
                attributed_proposal([Some(&corners), None, None], levels, proposal, image, deadline, remaining_pixels)
            })
    })
}

/// Deadline outranks output capacity, which outranks bounded source work.
pub(crate) fn merge_recognition_stops(a: i64, b: i64) -> i64 {
    match (a, b) {
        (0, stop) | (stop, 0) => stop,
        _ => a.min(b),
    }
}

/// Sequencer for bounded family proposals and deterministic image-space merging.
///
/// Geometry count and completion describe search only. Exact requested formats
/// gate services before work; hints choose routing but do not admit a payload.
pub struct LocalizationCoordinator {
    /// Exact enabled format set for the current operation.
    pub(crate) requested: SymbologySet,
    selection: SymbologySelection,
    /// Private family actors bound to the workspace's execution owner.
    pub(crate) sources: SourceActors,
    source_ready: Option<usize>,
    /// Optional reusable PDF417 source storage; per-call requests govern admission.
    pub pdf417: Option<Box<Pdf417Frontend>>,
    /// Whether the enabled PDF417 source has exhausted its scheduled work.
    pub pdf417_done: bool,
    pdf417_next: bool,
    pdf417_primary_probed: [bool; 128],
    pub(crate) aztec: AztecFrontend,
    aztec_regions: RegionSlots,
    aztec_count: usize,
    pub(crate) aztec_done: bool,
    aztec_next: bool,
    pub(crate) maxicode: MaxiCodeFrontend,
    maxicode_regions: RegionSlots,
    maxicode_count: usize,
    pub(crate) maxicode_done: bool,
    maxicode_next: bool,
    pub(crate) databar: DataBarFrontend,
    databar_regions: RegionSlots,
    databar_constituents: Box<[DataBarConstituents; 128]>,
    databar_count: usize,
    pub(crate) databar_done: bool,
    databar_next: bool,
    pub(crate) dotcode: Box<DotCodeFrontend>,
    dotcode_regions: RegionSlots,
    dotcode_count: usize,
    pub(crate) dotcode_done: bool,
    dotcode_next: bool,
    pub(crate) han_xin: Box<HanXinFrontend>,
    han_xin_regions: RegionSlots,
    han_xin_count: usize,
    pub(crate) han_xin_done: bool,
    han_xin_next: bool,
    dot_only: DotOnly,
    dot_only_pixels: usize,
    /// QR source frontend and source classification scratch.
    pub matrix: QRFrontend,
    /// Data Matrix source frontend and retained geometry.
    pub datamatrix: DataMatrixFrontend,
    /// Fixed 128-slot merged proposal bank; only `count` entries are live.
    pub slots: RegionSlots,
    /// Fixed bank holding the latest complete learned-view snapshot.
    pub linear_regions: RegionSlots,
    /// One pool record used to swap sorted proposals without allocation.
    pub temporary: RegionId,
    /// Parallel routing tags for the merged proposal prefix.
    pub hints: crate::buffers::I64Buffer,
    /// Eight-double whole-frame quadrilateral in image pixels.
    pub frame: crate::buffers::F64Buffer,
    /// First fixed 32-double polygon clipping scratch bank for IoU.
    pub clip_a: crate::buffers::F64Buffer,
    /// Second fixed 32-double polygon clipping scratch bank for IoU.
    pub clip_b: crate::buffers::F64Buffer,
    /// Merged proposal count, not a validated decode count.
    pub count: i64,
    /// Live learned-view snapshot count, at most 128.
    pub linear_count: i64,
    /// Published QR source prefix length, at most 128.
    pub matrix_count: i64,
    /// Published Data Matrix source prefix length, at most 128.
    pub datamatrix_count: i64,
    /// Data Matrix source exhaustion or disabled-family marker.
    pub datamatrix_done: bool,
    /// Serial Data Matrix frontend has received its initial frame setup.
    pub datamatrix_started: bool,
    /// Next serial matrix family: zero Data Matrix, one QR.
    pub matrix_family_next: i64,
    /// Serial QR frontend has received its initial frame setup.
    pub matrix_started: bool,
    /// Whether serial scheduling prefers a matrix opportunity next.
    pub matrix_next: bool,
    /// Caller merged-output cap in `1..=128`; constructor default is 32.
    pub max_regions: i64,
    /// Original absolute deadline in seconds; positive infinity is unlimited.
    pub deadline: f64,
    /// Whole-frame routing preference: uncertain, linear-like, or matrix-like.
    pub hint: i64,
    /// Whole-frame routing classification has been initialized for this call.
    pub started: bool,
    /// QR source exhaustion or disabled-family marker.
    pub matrix_done: bool,
    /// Learned-view exhaustion or disabled-linear marker.
    pub linear_done: bool,
    /// Reserve a later linear decode service in finite admission calculations.
    pub reserve_linear_work: bool,
    /// A learned-view action is outstanding and must receive exactly one reply.
    pub awaiting: bool,
    /// Search ended with stop code zero, not a claim that payloads were decoded.
    pub complete: bool,
    /// Search stop code: 0 complete, 1 deadline, 2 capacity, 3 bounded work.
    pub stop_code: i64,
    /// Sticky merged-output-cap observation.
    pub capacity_limited: bool,
    /// Sticky bounded-source-work observation.
    pub work_limited: bool,
    /// Accumulated measured localization intervals in milliseconds.
    pub localization_ms: f64,
}

impl std::fmt::Debug for LocalizationCoordinator {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("LocalizationCoordinator")
            .field("requested", &self.requested)
            .field("count", &self.count)
            .field("stop_code", &self.stop_code)
            .finish_non_exhaustive()
    }
}

impl LocalizationCoordinator {
    /// Construct fixed proposal/hint/clipping banks and supported source owners.
    /// The default requested set is all formats supported by this workspace.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_matrix: QRFrontend;
        let mut __field_datamatrix: DataMatrixFrontend;
        let __field_slots: RegionSlots;
        let __field_linear_regions: RegionSlots;
        let mut __field_temporary: RegionId;
        let mut __field_hints: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_frame: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_clip_a: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_clip_b: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_count = 0;
        let mut __field_linear_count = 0;
        let mut __field_matrix_count = 0;
        let mut __field_datamatrix_count = 0;
        let mut __field_datamatrix_done = false;
        let mut __field_datamatrix_started = false;
        let mut __field_matrix_family_next = 0;
        let mut __field_matrix_started = false;
        let mut __field_matrix_next = false;
        let mut __field_max_regions = 0;
        let mut __field_deadline = 0.0;
        let mut __field_hint = 0;
        let mut __field_started = false;
        let mut __field_matrix_done = false;
        let mut __field_linear_done = false;
        let mut __field_reserve_linear_work = false;
        let mut __field_awaiting = false;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_capacity_limited = false;
        let mut __field_work_limited = false;
        let mut __field_localization_ms = 0.0;
        '__ctor_32: {
            __field_matrix = QRFrontend::new(records);
            __field_datamatrix = DataMatrixFrontend::new(records);
            __field_slots = barry_core__cnn_region_slots(records, 128_i64);
            __field_linear_regions = barry_core__cnn_region_slots(records, 128_i64);
            __field_temporary = records.region();
            __field_hints = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_frame = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_clip_a = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_clip_b = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_count = 0_i64;
            __field_linear_count = 0_i64;
            __field_matrix_count = 0_i64;
            __field_datamatrix_count = 0_i64;
            __field_datamatrix_done = false;
            __field_datamatrix_started = false;
            __field_matrix_family_next = 0_i64;
            __field_matrix_started = false;
            __field_matrix_next = true;
            __field_max_regions = 32_i64;
            __field_deadline = 0.0_f64;
            __field_hint = unsafe { UNCERTAIN };
            __field_started = false;
            __field_matrix_done = false;
            __field_linear_done = false;
            __field_reserve_linear_work = false;
            __field_awaiting = false;
            __field_complete = false;
            __field_stop_code = 0_i64;
            __field_capacity_limited = false;
            __field_work_limited = false;
            __field_localization_ms = 0.0_f64;
        }
        LocalizationCoordinator {
            requested: SymbologySet::ALL,
            selection: SymbologySelection::default(),
            sources: SourceActors::new(),
            source_ready: None,
            pdf417: Some(Box::new(Pdf417Frontend::new(records))),
            pdf417_done: false,
            pdf417_next: true,
            pdf417_primary_probed: [false; 128],
            aztec: AztecFrontend::new(),
            aztec_regions: barry_core__cnn_region_slots(records, 128),
            aztec_count: 0,
            aztec_done: false,
            aztec_next: true,
            maxicode: MaxiCodeFrontend::new(),
            maxicode_regions: barry_core__cnn_region_slots(records, 128),
            maxicode_count: 0,
            maxicode_done: false,
            maxicode_next: true,
            databar: DataBarFrontend::new(),
            databar_regions: barry_core__cnn_region_slots(records, 128),
            databar_constituents: vec![DataBarConstituents::default(); 128].into_boxed_slice()
                .try_into().unwrap_or_else(|_| unreachable!()),
            databar_count: 0,
            databar_done: false,
            databar_next: true,
            dotcode: Box::new(DotCodeFrontend::new()),
            dotcode_regions: barry_core__cnn_region_slots(records, 128),
            dotcode_count: 0,
            dotcode_done: false,
            dotcode_next: true,
            han_xin: Box::new(HanXinFrontend::new()),
            han_xin_regions: barry_core__cnn_region_slots(records, 128),
            han_xin_count: 0,
            han_xin_done: false,
            han_xin_next: true,
            matrix: __field_matrix,
            datamatrix: __field_datamatrix,
            slots: __field_slots,
            linear_regions: __field_linear_regions,
            temporary: __field_temporary,
            hints: __field_hints,
            frame: __field_frame,
            clip_a: __field_clip_a,
            clip_b: __field_clip_b,
            count: __field_count,
            linear_count: __field_linear_count,
            matrix_count: __field_matrix_count,
            datamatrix_count: __field_datamatrix_count,
            datamatrix_done: __field_datamatrix_done,
            datamatrix_started: __field_datamatrix_started,
            matrix_family_next: __field_matrix_family_next,
            matrix_started: __field_matrix_started,
            matrix_next: __field_matrix_next,
            max_regions: __field_max_regions,
            dot_only: DotOnly::new(),
            dot_only_pixels: 0,
            deadline: __field_deadline,
            hint: __field_hint,
            started: __field_started,
            matrix_done: __field_matrix_done,
            linear_done: __field_linear_done,
            reserve_linear_work: __field_reserve_linear_work,
            awaiting: __field_awaiting,
            complete: __field_complete,
            stop_code: __field_stop_code,
            capacity_limited: __field_capacity_limited,
            work_limited: __field_work_limited,
            localization_ms: __field_localization_ms,
        }
    }

    /// Bind private actors to the execution owner once, before a frame starts.
    pub(crate) fn attach_sources(&mut self, client: crate::execution::FrameClient) {
        self.sources.attach(client);
    }

    /// Replace exact format selection after retirement and hide all prior
    /// published geometry/status without reallocating the retained banks.
    pub(crate) fn set_symbologies(&mut self, selection: SymbologySelection) {
        self.sources.clear();
        let requested = selection.effective_families();
        self.selection = selection;
        self.matrix.set_subtypes(selection.active_qr());
        self.databar.set_subtypes(selection.active_databar());
        self.requested = requested;
        self.count = 0;
        self.linear_count = 0;
        self.matrix_count = 0;
        self.datamatrix_count = 0;
        self.matrix.count = 0;
        self.datamatrix.count = 0;
        self.aztec.reset();
        self.aztec_count = 0;
        self.aztec_done = !requested.has_aztec();
        self.aztec_next = !self.aztec_done;
        self.maxicode.reset();
        self.maxicode_count = 0;
        self.maxicode_done = !requested.has_maxicode();
        self.maxicode_next = !self.maxicode_done;
        self.databar.reset();
        self.databar_count = 0;
        self.databar_done = !requested.has_databar();
        self.databar_next = !self.databar_done;
        self.dotcode.reset();
        self.dotcode_count = 0;
        self.dotcode_done = !requested.has_dotcode();
        self.dotcode_next = !self.dotcode_done;
        self.han_xin.reset();
        self.han_xin_count = 0;
        self.han_xin_done = !requested.has_han_xin();
        self.han_xin_next = !self.han_xin_done;
        self.source_ready = None;
        self.awaiting = false;
        self.started = false;
        self.complete = true;
        self.stop_code = 0;
        self.capacity_limited = false;
        self.work_limited = false;
        self.localization_ms = 0.;
        if let Some(pdf) = self.pdf417.as_deref_mut() {
            pdf.set_subtypes(selection.active_pdf417());
            pdf.count = 0;
        }
    }

    /// Activate sources for localize/scan mode; supplied-geometry mode stays idle.
    pub(crate) fn begin_sources(&mut self, mode: FrameMode) {
        self.sources.begin(mode, self.selection);
    }

    /// Consume the single reachable actor output through canonical decoder
    /// admission. Panics if no ready family was announced.
    pub(crate) fn commit_source_ready(&mut self, records: &RecordPool,
        decoder: &mut RegionDecoderKernel, image: MatrixImage<'_>, max_records: i64) {
        let family = self.source_ready.take().expect("missing reachable source result");
        self.sources.commit(family, records, decoder, image, max_records);
    }
    /// Retire and dispatch ready source work before another learned-proposal
    /// decode wave. Never steal speculative localization from pending owner work.
    pub(crate) fn poll_ready_sources(&mut self, records: &RecordPool,
        decoder: &mut RegionDecoderKernel, image: MatrixImage<'_>) -> bool {
        if !self.sources.attached() { return false; }
        let mut ready = self.sources.advance(!self.linear_done, self.reserve_linear_work,
            Some((records, &mut *decoder, image, self.deadline)));
        if ready.is_none() {
            self.sources.drive_ready();
            ready = self.sources.advance(!self.linear_done, self.reserve_linear_work,
                Some((records, &mut *decoder, image, self.deadline)));
        }
        self.refresh_source_geometry(records);
        self.source_ready = ready;
        ready.is_some()
    }

    /// Reset one search with an original-clock deadline and `1..=128` output cap.
    /// Invalid caps panic. Disabled families begin exhausted and reserve no work.
    pub fn start(&mut self, deadline: f64, max_regions: i64) {
        if (max_regions < 1_i64) || (max_regions > 128_i64) {
            panic!("{}", "invalid canonical localization limits".to_string());
        }
        { let __barry_value = deadline; self.deadline = __barry_value; };
        { let __barry_value = max_regions; self.max_regions = __barry_value; };
        self.dot_only_pixels = 512 * 1024;
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = 0_i64; self.linear_count = __barry_value; };
        { let __barry_value = 0_i64; self.matrix_count = __barry_value; };
        { let __barry_value = 0_i64; self.datamatrix_count = __barry_value; };
        { let __barry_value = !self.requested.has_datamatrix(); self.datamatrix_done = __barry_value; };
        { let __barry_value = false; self.datamatrix_started = __barry_value; };
        { let __barry_value = 0_i64; self.matrix_family_next = __barry_value; };
        { let __barry_value = false; self.matrix_started = __barry_value; };
        { let __barry_value = true; self.matrix_next = __barry_value; };
        { let __barry_value = unsafe { UNCERTAIN }; self.hint = __barry_value; };
        { let __barry_value = false; self.started = __barry_value; };
        { let __barry_value = !self.requested.has_qr(); self.matrix_done = __barry_value; };
        { let __barry_value = !self.requested.has_linear(); self.linear_done = __barry_value; };
        { let __barry_value = false; self.reserve_linear_work = __barry_value; };
        { let __barry_value = false; self.awaiting = __barry_value; };
        { let __barry_value = false; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = false; self.capacity_limited = __barry_value; };
        { let __barry_value = false; self.work_limited = __barry_value; };
        { let __barry_value = 0.0_f64; self.localization_ms = __barry_value; };
        self.source_ready = None;
        self.aztec.reset();
        self.aztec_count = 0;
        self.aztec_done = !self.requested.has_aztec();
        self.aztec_next = !self.aztec_done;
        self.maxicode.reset();
        self.maxicode_count = 0;
        self.maxicode_done = !self.requested.has_maxicode();
        self.maxicode_next = !self.maxicode_done;
        self.databar.reset();
        self.databar_count = 0;
        self.databar_done = !self.requested.has_databar();
        self.databar.retain_unpaired_evidence(!self.sources.attached()
            && !self.databar_done && self.requested.has_linear());
        self.databar_next = !self.databar_done;
        self.dotcode.reset();
        self.dotcode_count = 0;
        self.dotcode_done = !self.requested.has_dotcode();
        self.dotcode_next = !self.dotcode_done;
        self.han_xin.reset();
        self.han_xin_count = 0;
        self.han_xin_done = !self.requested.has_han_xin();
        self.han_xin_next = !self.han_xin_done;
        if self.sources.attached() {
            self.matrix.count = 0;
            self.datamatrix.count = 0;
            if let Some(pdf) = self.pdf417.as_deref_mut() { pdf.count = 0; }
        }
        self.pdf417_done = !self.requested.has_pdf417();
        self.pdf417_next = !self.pdf417_done;
        self.pdf417_primary_probed.fill(false);
        if !self.pdf417_done && !self.sources.attached() {
            let started = perf_counter();
            self.pdf417.as_deref_mut().expect("missing enabled PDF source").start_locate(deadline, 128);
            self.localization_ms += (perf_counter() - started) * 1000.0;
        }
    }

    /// Merge a source stop code into sticky partial state; unknown codes panic.
    pub fn _observe_stop(&mut self, stop: i64) {
        if stop == 1_i64 {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
        } else if stop == 2_i64 {
            { let __barry_value = true; self.capacity_limited = __barry_value; };
        } else if stop == 3_i64 {
            { let __barry_value = true; self.work_limited = __barry_value; };
        } else if stop != 0_i64 {
            panic!("{}", "unknown localization stop code".to_string());
        }
    }

    fn finish_status(&mut self) {
        if self.stop_code == 1 || perf_counter() >= self.deadline {
            self.stop_code = 1;
        } else if self.capacity_limited {
            self.stop_code = 2;
        } else if self.work_limited {
            self.stop_code = 3;
        }
        self.complete = self.stop_code == 0;
    }

    /// Rebuild merged geometry in DM, QR, learned, PDF, Aztec, MaxiCode, then DataBar precedence.
    ///
    /// IoU at least 0.7 suppresses coincident proposals. Fitted bodies may
    /// replace approximate learned quads but not an earlier trusted body.
    /// Enforce the caller cap, then sort by top/left/angle using one swap record.
    /// No payload decoder runs here, so geometric dedup is not decode dedup.
    pub fn _rebuild(&mut self, records: &RecordPool) {
        { let __barry_value = 0_i64; self.count = __barry_value; };
        let _i: i64;
        for i in 0_i64..self.datamatrix_count {
            if self.count == self.max_regions {
                { let __barry_value = true; self.capacity_limited = __barry_value; };
                break;
            }
            let dm_destination: &RefCell<CNNRegion> = self.slots.get(records, self.count);
            let dm_source: &RefCell<CNNRegion> = self.datamatrix.regions.get(records, i);
            barry_core__cnn_copy(dm_destination, dm_source);
            { let __barry_value = 1_i64; dm_destination.borrow_mut().matrix_family = __barry_value; };
            { let __barry_value = unsafe { MATRIX_LIKE }; let __barry_index = crate::numeric::checked_scratch_index(self.count); self.hints[__barry_index] = __barry_value; };
            self.count += 1_i64;
        }
        let mut j: i64;
        for i in 0_i64..self.matrix_count {
            let qr_source: &RefCell<CNNRegion> = self.matrix.regions.get(records, i);
            let mut same_matrix: bool = false;
            for j in 0_i64..self.count {
                let owned_matrix: &RefCell<CNNRegion> = self.slots.get(records, j);
                if ({ let __barry_arg_0 = qr_source; let __barry_arg_1 = owned_matrix; barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64) {
                    same_matrix = true;
                    break;
                }
            }
            if same_matrix {
                continue;
            }
            if self.count == self.max_regions {
                { let __barry_value = true; self.capacity_limited = __barry_value; };
                break;
            }
            let matrix_destination: &RefCell<CNNRegion> = self.slots.get(records, self.count);
            let matrix_source: &RefCell<CNNRegion> = self.matrix.regions.get(records, i);
            barry_core__cnn_copy(matrix_destination, matrix_source);
            { let __barry_value = unsafe { MATRIX_LIKE }; let __barry_index = crate::numeric::checked_scratch_index(self.count); self.hints[__barry_index] = __barry_value; };
            self.count += 1_i64;
        }
        let matrix_slots: i64 = self.count;
        for i in 0_i64..self.linear_count {
            let candidate: &RefCell<CNNRegion> = self.linear_regions.get(records, i);
            let mut coincident: bool = false;
            for j in 0_i64..matrix_slots {
                let matrix_region: &RefCell<CNNRegion> = self.slots.get(records, j);
                if ({ let __barry_arg_0 = candidate; let __barry_arg_1 = matrix_region; barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64) {
                    coincident = true;
                    break;
                }
            }
            if coincident {
                continue;
            }
            if self.count == self.max_regions {
                { let __barry_value = true; self.capacity_limited = __barry_value; };
                break;
            }
            let linear_destination: &RefCell<CNNRegion> = self.slots.get(records, self.count);
            barry_core__cnn_copy(linear_destination, candidate);
            { let __barry_value = unsafe { LINEAR_LIKE }; let __barry_index = crate::numeric::checked_scratch_index(self.count); self.hints[__barry_index] = __barry_value; };
            self.count += 1_i64;
        }
        let source_banks = [
            self.pdf417.as_ref().map(|pdf| (pdf.regions, pdf.count, UNCERTAIN, false)),
            Some((self.aztec_regions, self.aztec_count, MATRIX_LIKE, false)),
            Some((self.maxicode_regions, self.maxicode_count, MATRIX_LIKE, false)),
            Some((self.databar_regions, self.databar_count, UNCERTAIN, true)),
            Some((self.dotcode_regions, self.dotcode_count, MATRIX_LIKE, false)),
            Some((self.han_xin_regions, self.han_xin_count, MATRIX_LIKE, false)),
        ];
        for (slots, count, hint, databar) in source_banks.into_iter().flatten() {
            for index in 0..count {
                let candidate = slots.get(records, index as i64);
                let mut trusted_conflict = false;
                let mut learned_conflicts = 0_u128;
                for previous in 0..self.count {
                    if databar {
                        let earlier = self.slots.get(records, previous).borrow();
                        let components = &self.databar_constituents[index];
                        let previous_hint = self.hints[previous as usize];
                        let matched = if previous_hint == LINEAR_LIKE {
                            constituent_match(&components.primary, &earlier, &mut self.clip_a, &mut self.clip_b)
                        } else if previous_hint == UNCERTAIN && earlier.matrix_origin != DATABAR_ORIGIN
                            && components.associated_upper {
                            components.upper.as_ref().is_some_and(|upper|
                                constituent_match(upper, &earlier, &mut self.clip_a, &mut self.clip_b))
                        } else { false };
                        if matched {
                            learned_conflicts |= 1_u128 << previous;
                            continue;
                        }
                    }
                    if barry_core__cnn_iou(candidate, self.slots.get(records, previous),
                        &mut self.clip_a, &mut self.clip_b) >= 0.70 {
                        if self.hints[previous as usize] != LINEAR_LIKE {
                            trusted_conflict = true;
                            break;
                        }
                        learned_conflicts |= 1_u128 << previous;
                    }
                }
                if trusted_conflict { continue; }
                // A source-fitted body refines coincident learned proposals;
                // an approximate CNN quad must not suppress its observed edges.
                let mut retained = 0;
                for previous in 0..self.count {
                    if learned_conflicts & (1_u128 << previous) != 0 { continue; }
                    if retained != previous {
                        barry_core__cnn_copy(self.slots.get(records, retained),
                            self.slots.get(records, previous));
                        self.hints[retained as usize] = self.hints[previous as usize];
                    }
                    retained += 1;
                }
                self.count = retained;
                if self.count == self.max_regions {
                    self.capacity_limited = true;
                    break;
                }
                barry_core__cnn_copy(self.slots.get(records, self.count), candidate);
                self.hints[self.count as usize] = hint;
                self.count += 1;
            }
        }
        for i in 1_i64..self.count {
            j = i;
            while j > 0_i64 {
                let a: &RefCell<CNNRegion> = self.slots.get(records, j - 1_i64);
                let b: &RefCell<CNNRegion> = self.slots.get(records, j);
                if (a.borrow().top < b.borrow().top) || ((a.borrow().top == b.borrow().top) && ((a.borrow().left < b.borrow().left) || ((a.borrow().left == b.borrow().left) && (a.borrow().angle <= b.borrow().angle)))) {
                    break;
                }
                let hint: i64 = to_i64(&(to_i64(&(self.hints[crate::numeric::checked_scratch_index(j - 1_i64)]))));
                barry_core__cnn_copy(self.temporary.get(records), a);
                barry_core__cnn_copy(a, b);
                barry_core__cnn_copy(b, self.temporary.get(records));
                { let __barry_value = to_i64(&(to_i64(&(self.hints[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index(j - 1_i64); self.hints[__barry_index] = __barry_value; };
                { let __barry_value = hint; let __barry_index = crate::numeric::checked_scratch_index(j); self.hints[__barry_index] = __barry_value; };
                j -= 1_i64;
            }
        }
    }

    /// A learned line proposal is not a bar body when all of its marked
    /// pixels are accounted for by individually bounded, round components.
    /// This optional local proof does not gate any independent family actor.
    pub(crate) fn retain_linear_ink(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        slots: RegionSlots, count: i64) -> i64 {
        if !self.requested.has_dotcode() || !self.requested.has_linear() || count == 0
            || self.dot_only_pixels == 0 || perf_counter() >= self.deadline { return count; }
        let mut retained = 0;
        for index in 0..count {
            let slot = slots.get(records, index);
            let discard = {
                let proposal = slot.borrow();
                let corners = std::array::from_fn(|i| proposal.corners[i]);
                self.dot_only.proves(image, &corners, self.deadline, &mut self.dot_only_pixels)
            };
            if discard { continue; }
            if retained != index {
                barry_core__cnn_copy(slots.get(records, retained), slot);
            }
            retained += 1;
        }
        retained
    }

    /// Skip only speculative linear recovery when the entire original frame
    /// is proven to contain isolated round ink and background, not bars.
    pub(crate) fn has_only_round_ink(&mut self, image: MatrixImage<'_>) -> bool {
        self.requested.has_dotcode() && self.linear_count == 0
            && self.dot_only.proves_frame(image, self.deadline, &mut self.dot_only_pixels)
    }

    /// After the source wave, retire learned jobs whose entire ink is already
    /// explained by a fitted DotCode rectangle. Preserve other source/body jobs.
    pub(crate) fn reconcile_scan_dotcode(&mut self, records: &RecordPool, image: MatrixImage<'_>) {
        if self.dotcode_count == 0 { return; }
        let mut pixels_left = 2 * 1024 * 1024;
        let mut retained = 0;
        for i in 0..self.linear_count {
            let slot = self.linear_regions.get(records, i);
            if dotcode_explains_proposal(records, self.dotcode_regions, self.dotcode_count,
                &slot.borrow(), image, self.deadline, &mut pixels_left) { continue; }
            if retained != i {
                barry_core__cnn_copy(self.linear_regions.get(records, retained), slot);
            }
            retained += 1;
        }
        self.linear_count = retained;
    }

    /// Reconcile the final Find Regions snapshot against original constituent
    /// ink and linkage. Scan admission and independent fitted bodies are unchanged.
    fn reconcile_learned_proposals(&mut self, records: &RecordPool, image: MatrixImage<'_>) {
        let mut remaining_pixels = 2 * 1024 * 1024;
        let mut composite_banks = 0_u128;
        if self.requested.has_databar() {
            if let Some(pdf) = self.pdf417.as_ref() {
                for (i, candidate) in pdf.candidates().iter().enumerate() {
                    if crate::pdf417::frontend::has_composite_linkage(image, candidate, self.deadline) {
                        composite_banks |= 1_u128 << i;
                    }
                }
            }
        }
        let mut retained = 0;
        for index in 0..self.count {
            let slot = self.slots.get(records, index);
            if self.hints[index as usize] == LINEAR_LIKE {
                let proposal = slot.borrow();
                if self.requested.has_dotcode() && self.dot_only_pixels != 0 && perf_counter() < self.deadline {
                    let corners = std::array::from_fn(|i| proposal.corners[i]);
                    if self.dot_only.proves(image, &corners, self.deadline, &mut self.dot_only_pixels) { continue; }
                }
                let mut owns_ink = |components: &DataBarConstituents| databar_explains_proposal(components, &proposal,
                    image, self.deadline, &mut remaining_pixels);
                let explained_by_databar = self.databar_constituents[..self.databar_count].iter()
                    .chain(self.databar.incomplete_rows()).any(&mut owns_ink)
                    || self.sources.any_incomplete_databar(owns_ink);
                let explained_by_micro = !explained_by_databar && self.pdf417.as_ref().is_some_and(|pdf|
                    pdf.candidates().iter().any(|candidate| {
                        candidate.variant == crate::Pdf417Variant::Micro
                            && perf_counter() < self.deadline
                            && proposal_crosses(&candidate.corners, &proposal)
                            && source_ink_levels(&candidate.corners, image, candidate.inverted).is_some_and(|levels|
                                attributed_proposal([Some(&candidate.corners), None, None], levels,
                                    &proposal, image, self.deadline, &mut remaining_pixels))
                    }));
                if explained_by_databar || explained_by_micro
                    || flat_proposal(&proposal, image, self.deadline, &mut remaining_pixels) {
                    continue;
                }
                if dotcode_explains_proposal(records, self.dotcode_regions, self.dotcode_count,
                    &proposal, image, self.deadline, &mut remaining_pixels) { continue; }
                // Mixed matrix scenes can have independent fitted bodies plus
                // enlarged learned quads of the same ink. Leave any unexplained
                // ink or nonuniform outside background eligible for publication.
                if self.dotcode_count != 0 && [
                    (self.datamatrix.regions, self.datamatrix_count, 1),
                    (self.matrix.regions, self.matrix_count, -1),
                ].into_iter().any(|(regions, count, inverted_polarity)| (0..count).any(|i| {
                    if perf_counter() >= self.deadline { return false; }
                    let body = regions.get(records, i).borrow();
                    let corners = std::array::from_fn(|k| body.corners[k]);
                    proposal_crosses(&corners, &proposal)
                        && source_ink_levels(&corners, image, body.matrix_polarity == inverted_polarity)
                            .is_some_and(|levels| attributed_proposal([Some(&corners), None, None],
                                levels, &proposal, image, self.deadline, &mut remaining_pixels))
                })) { continue; }
            }
            if composite_banks != 0 && self.hints[index as usize] == UNCERTAIN {
                let region = slot.borrow();
                if region.matrix_origin != DATABAR_ORIGIN && self.pdf417.as_ref().is_some_and(|pdf| {
                    let mut banks = composite_banks;
                    while banks != 0 {
                        let i = banks.trailing_zeros();
                        if region.corners[..8] == pdf.regions.get(records, i64::from(i)).borrow().corners[..8] {
                            return true;
                        }
                        banks &= banks - 1;
                    }
                    false
                }) { continue; }
            }
            if retained != index {
                barry_core__cnn_copy(self.slots.get(records, retained), slot);
                self.hints[retained as usize] = self.hints[index as usize];
            }
            retained += 1;
        }
        self.count = retained;
    }

    /// Replace the complete learned snapshot for an outstanding view.
    /// Validate count/range, preserve PDF probe marks by matching old corners
    /// before overwriting slots, accumulate milliseconds, and rebuild geometry.
    pub fn accept_linear(&mut self, records: &RecordPool, regions: RegionSlots, count: i64, stop: i64, done: bool, elapsed_ms: f64) {
        if (!self.awaiting) || (count < 0_i64) || (count > 128_i64) || (count > (regions.len() as i64)) {
            panic!("{}", "invalid canonical linear-view reply".to_string());
        }
        let mut next_probed = [false; 128];
        if self.pdf417.is_some() {
            // Match the complete old snapshot before any slot is overwritten:
            // primary fine views can replace or reorder the learned geometry.
            for i in 0..count {
                let source = regions.get(records, i).borrow();
                for previous in 0..self.linear_count {
                    if !self.pdf417_primary_probed[previous as usize] { continue; }
                    let old = self.linear_regions.get(records, previous).borrow();
                    if (0..8).all(|corner| source.corners[corner] == old.corners[corner]) {
                        next_probed[i as usize] = true;
                        break;
                    }
                }
            }
        }
        for i in 0_i64..count {
            let destination: &RefCell<CNNRegion> = self.linear_regions.get(records, i);
            let source: &RefCell<CNNRegion> = regions.get(records, i);
            barry_core__cnn_copy(destination, source);
        }
        self.pdf417_primary_probed = next_probed;
        { let __barry_value = count; self.linear_count = __barry_value; };
        { let __barry_value = done || (stop == 1_i64) || (stop == 2_i64); self.linear_done = __barry_value; };
        { let __barry_value = false; self.awaiting = __barry_value; };
        { let __barry_value = true; self.matrix_next = __barry_value; };
        self.pdf417_next = true;
        self.aztec_next = !self.aztec_done;
        self.maxicode_next = !self.maxicode_done;
        self.databar_next = !self.databar_done;
        self.dotcode_next = !self.dotcode_done;
        self.localization_ms += elapsed_ms;
        self._observe_stop(stop);
        self._rebuild(records);
    }

    /// Probe each new learned body for PDF417 only once. Attached execution queues
    /// copied corners; serial execution probes under the unchanged public deadline.
    pub(crate) fn probe_pdf417_primary(&mut self, records: &RecordPool, image: MatrixImage<'_>) {
        if !self.requested.has_pdf417() { return; }
        if self.sources.attached() {
            for index in 0..self.linear_count {
                if self.pdf417_primary_probed[index as usize] { continue; }
                let region = self.linear_regions.get(records, index).borrow();
                self.sources.seed_pdf417(std::array::from_fn(|axis| region.corners[axis]));
                self.pdf417_primary_probed[index as usize] = true;
            }
            return;
        }
        let Some(pdf417) = self.pdf417.as_deref_mut() else { return; };
        if pdf417.stop_code != 0
            || self.pdf417_primary_probed[..self.linear_count as usize].iter().all(|&probed| probed) {
            return;
        }
        let started = perf_counter();
        let previous_count = pdf417.count;
        for index in 0..self.linear_count {
            if self.pdf417_primary_probed[index as usize] { continue; }
            let corners = {
                let region = self.linear_regions.get(records, index).borrow();
                std::array::from_fn(|axis| region.corners[axis])
            };
            self.pdf417_primary_probed[index as usize] = true;
            pdf417.probe_region(records, image, &corners, self.deadline);
            if pdf417.stop_code != 0 {
                break;
            }
        }
        let changed = pdf417.count != previous_count;
        let stop = pdf417.stop_code;
        self.localization_ms += (perf_counter() - started) * 1000.;
        if stop != 0 {
            self.pdf417_done = true;
            self._observe_stop(if stop == 2 { 3 } else { stop });
        }
        if changed {
            self._rebuild(records);
        }
    }


    /// Advance one search service or request a learned view.
    /// A missing view reply panics. Whole-frame classification changes ordering;
    /// QR/DM admission uses remaining original-deadline shares, whereas PDF keeps
    /// its bounded full-deadline quantum. Returns geometry/action tags, not success.
    pub(crate) fn advance(&mut self, records: &RecordPool, pixels: BarryGray, width: i64,
        height: i64, stride: i64, decoder: Option<&mut RegionDecoderKernel>) -> i64 {
        if self.awaiting {
            panic!("{}", "missing canonical linear-view reply".to_string());
        }
        if (perf_counter() >= self.deadline) || (self.stop_code == 1_i64) {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = false; self.complete = __barry_value; };
            return unsafe { LOCALIZATION_DONE };
        }
        if self.sources.attached() {
            return self.advance_parallel(records, MatrixImage { pixels, width, height, stride }, decoder);
        }
        let image = MatrixImage { pixels, width, height, stride };
        self.probe_pdf417_primary(records, image);
        let mut started: f64;
        if !self.started {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(width)); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(width)); let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(height)); let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.frame[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(height)); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.frame[__barry_index] = __barry_value; };
            if self.requested.has_qr() {
                started = perf_counter();
                self.hint = self.matrix.classify_region(pixels, width, height, stride, &self.frame, self.deadline);
                self.localization_ms += (perf_counter() - started) * 1000.;
            }
            { let __barry_value = true; self.started = __barry_value; };
            { let __barry_value = self.hint != unsafe { LINEAR_LIKE }; self.matrix_next = __barry_value; };
        }
        // Reopen bounded source work when the other serial services are exhausted.
        if !self.aztec_next && !self.maxicode_next && !self.databar_next && !self.dotcode_next && !self.han_xin_next
            && self.linear_done && self.matrix_done && self.datamatrix_done && self.pdf417_done {
            self.aztec_next = !self.aztec_done;
            self.maxicode_next = !self.maxicode_done;
            self.databar_next = !self.databar_done;
            self.dotcode_next = !self.dotcode_done;
            self.han_xin_next = !self.han_xin_done;
        }
        if self.aztec_next || self.maxicode_next || self.databar_next || self.dotcode_next || self.han_xin_next {
            let started = perf_counter();
            let opportunities = i64::from(!self.aztec_done) + i64::from(!self.maxicode_done)
                + i64::from(!self.databar_done)
                + i64::from(!self.dotcode_done)
                + i64::from(!self.han_xin_done)
                + i64::from(!self.linear_done) + i64::from(!self.matrix_done)
                + i64::from(!self.datamatrix_done) + i64::from(!self.pdf417_done)
                + i64::from(self.reserve_linear_work);
            let admit_until = parallel::matrix_admit_until(started, self.deadline, opportunities);
            if self.aztec_next {
                let (done, stop) = aztec_source_status(self.aztec.advance(image, self.deadline, admit_until));
                self.aztec_done = done;
                self.aztec_next = false;
                let count = self.aztec.count();
                for index in self.aztec_count..count {
                    parallel::aztec_geometry(self.aztec_regions.get(records, index as i64),
                        self.aztec.candidate(index), image);
                }
                self.localization_ms += (perf_counter() - started) * 1000.;
                self._observe_stop(stop);
                if self.aztec_count != count {
                    self.aztec_count = count;
                    self._rebuild(records);
                }
                return AZTEC_READY;
            }
            if self.maxicode_next {
                let (done, stop) = maxicode_source_status(self.maxicode.advance(image, self.deadline, admit_until));
                self.maxicode_done = done;
                self.maxicode_next = false;
                let count = self.maxicode.count();
                for index in self.maxicode_count..count {
                    parallel::maxicode_geometry(self.maxicode_regions.get(records, index as i64),
                        self.maxicode.candidate(index), image);
                }
                self.localization_ms += (perf_counter() - started) * 1000.;
                self._observe_stop(stop);
                if self.maxicode_count != count {
                    self.maxicode_count = count;
                    self._rebuild(records);
                }
                return MAXICODE_READY;
            }
            if self.han_xin_next && !self.databar_next && !self.dotcode_next {
                let (done, stop) = han_xin_source_status(self.han_xin.advance(image, self.deadline, admit_until));
                self.han_xin_done = done;
                self.han_xin_next = false;
                let count = self.han_xin.count();
                for index in self.han_xin_count..count {
                    parallel::han_xin_geometry(self.han_xin_regions.get(records, index as i64),
                        self.han_xin.candidate(index), image);
                }
                self.localization_ms += (perf_counter() - started) * 1000.;
                self._observe_stop(stop);
                if self.han_xin_count != count {
                    self.han_xin_count = count;
                    self._rebuild(records);
                }
                return HAN_XIN_READY;
            }
            if !self.databar_next {
                let (done, stop) = dotcode_source_status(self.dotcode.advance(image, self.deadline, admit_until));
                self.dotcode_done = done;
                self.dotcode_next = false;
                let count = self.dotcode.count();
                for index in self.dotcode_count..count {
                    parallel::dotcode_geometry(self.dotcode_regions.get(records, index as i64),
                        self.dotcode.candidate(index), image);
                }
                self.localization_ms += (perf_counter() - started) * 1000.;
                self._observe_stop(stop);
                if self.dotcode_count != count {
                    self.dotcode_count = count;
                    self._rebuild(records);
                }
                return DOTCODE_READY;
            }
            let (done, stop) = databar_source_status(self.databar.advance(image, self.deadline, admit_until));
            self.databar_done = done;
            self.databar_next = false;
            let count = self.databar.count();
            for index in self.databar_count..count {
                let candidate = self.databar.candidate(index);
                parallel::databar_geometry(self.databar_regions.get(records, index as i64), candidate, image);
                self.databar_constituents[index] = candidate.constituents();
            }
            self.localization_ms += (perf_counter() - started) * 1000.;
            self._observe_stop(stop);
            if self.databar_count != count {
                self.databar_count = count;
                self._rebuild(records);
            }
            return DATABAR_READY;
        }
        if !self.pdf417_done && (self.pdf417_next
            || (self.linear_done && self.matrix_done && self.datamatrix_done)) {
            let started = perf_counter();
            let pdf417 = self.pdf417.as_deref_mut().expect("missing enabled PDF417 frontend");
            let previous_count = pdf417.count;
            self.pdf417_done = pdf417.advance_locate(records, image, self.deadline, self.deadline);
            let count_changed = pdf417.count != previous_count;
            let stop_code = pdf417.stop_code;
            self.pdf417_next = false;
            if self.linear_done && self.matrix_done && self.datamatrix_done {
                self.aztec_next = !self.aztec_done;
                self.maxicode_next = !self.maxicode_done;
                self.databar_next = !self.databar_done;
                self.dotcode_next = !self.dotcode_done;
                self.han_xin_next = !self.han_xin_done;
            }
            self.localization_ms += (perf_counter() - started) * 1000.0;
            if self.pdf417_done {
                self._observe_stop(if stop_code == 2 { 3 } else { stop_code });
            }
            if count_changed { self._rebuild(records); }
            return PDF417_READY;
        }
        if self.matrix_next || self.linear_done {
            started = perf_counter();
            let opportunities = 1 + i64::from(!self.linear_done)
                + i64::from(!self.datamatrix_done && !self.matrix_done)
                + i64::from(!self.aztec_done)
                + i64::from(!self.maxicode_done)
                + i64::from(!self.databar_done)
                + i64::from(!self.dotcode_done)
                + i64::from(!self.han_xin_done)
                + i64::from(self.reserve_linear_work);
            let admit_until = parallel::matrix_admit_until(started, self.deadline, opportunities);
            if (!self.datamatrix_done) && ((self.matrix_family_next == 0_i64) || self.matrix_done) {
                if !self.datamatrix_started {
                    self.datamatrix.start_locate(pixels.clone(), width, height, stride, self.deadline, 128_i64, admit_until);
                    { let __barry_value = true; self.datamatrix_started = __barry_value; };
                }
                let previous_dm_count: i64 = self.datamatrix_count;
                while (!self.datamatrix_done) && (self.datamatrix_count == previous_dm_count) && (perf_counter() < admit_until) {
                    { let __barry_value = self.datamatrix.advance_locate(records, pixels.clone(), width, height, stride, self.deadline, admit_until); self.datamatrix_done = __barry_value; };
                    { let __barry_value = self.datamatrix.count.clone(); self.datamatrix_count = __barry_value; };
                }
                { let __barry_value = 1_i64; self.matrix_family_next = __barry_value; };
                { let __barry_value = false; self.matrix_next = __barry_value; };
                self.pdf417_next = true;
                self.aztec_next = !self.aztec_done;
                self.maxicode_next = !self.maxicode_done;
                self.databar_next = !self.databar_done;
                self.dotcode_next = !self.dotcode_done;
                self.han_xin_next = !self.han_xin_done;
                self.localization_ms += (perf_counter() - started) * 1000.0_f64;
                if self.datamatrix_done {
                    let mut dm_stop: i64 = self.datamatrix.stop_code.clone();
                    if dm_stop == 2_i64 {
                        dm_stop = 3_i64;
                    }
                    self._observe_stop(dm_stop);
                }
                if self.datamatrix_count != previous_dm_count {
                    self._rebuild(records);
                }
                return unsafe { DATA_MATRIX_READY };
            }
            if !self.matrix_done {
                if !self.matrix_started {
                    self.matrix.start_locate(pixels.clone(), width, height, stride, self.deadline, 128_i64, admit_until);
                    { let __barry_value = true; self.matrix_started = __barry_value; };
                }
                { let __barry_value = self.matrix.advance_locate(records, pixels.clone(), width, height, stride, self.deadline, admit_until); self.matrix_done = __barry_value; };
                { let __barry_value = self.matrix.count.clone(); self.matrix_count = __barry_value; };
                { let __barry_value = 0_i64; self.matrix_family_next = __barry_value; };
                { let __barry_value = false; self.matrix_next = __barry_value; };
                self.pdf417_next = true;
                self.aztec_next = !self.aztec_done;
                self.maxicode_next = !self.maxicode_done;
                self.databar_next = !self.databar_done;
                self.dotcode_next = !self.dotcode_done;
                self.han_xin_next = !self.han_xin_done;
                self.localization_ms += (perf_counter() - started) * 1000.0_f64;
                if self.matrix_done {
                    self._observe_stop(self.matrix.stop_code.clone());
                }
                self._rebuild(records);
                return unsafe { MATRIX_READY };
            }
        }
        if !self.linear_done {
            { let __barry_value = true; self.awaiting = __barry_value; };
            return unsafe { LINEAR_VIEW };
        }
        if !self.matrix_done || !self.datamatrix_done || !self.pdf417_done || !self.aztec_done
            || !self.maxicode_done || !self.databar_done || !self.dotcode_done || !self.han_xin_done {
            panic!("matrix opportunity was not consumed");
        }
        self.finish_status();
        return unsafe { LOCALIZATION_DONE };
    }

    /// Poll/drive actor work without letting speculative source work displace a
    /// pending learned view. Canonical ready decode outputs take priority; logical
    /// completion still requires the caller's final reader drain.
    fn advance_parallel(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        mut decoder: Option<&mut RegionDecoderKernel>) -> i64 {
        if !self.started {
            if self.requested.has_qr() {
                let _interval = self.sources.localization_scope();
                self.frame[..8].copy_from_slice(&[0., 0., image.width as f64, 0.,
                    image.width as f64, image.height as f64, 0., image.height as f64]);
                let started = perf_counter();
                self.hint = self.matrix.classify_region(image.pixels, image.width, image.height,
                    image.stride, &self.frame, self.deadline);
                self.localization_ms += (perf_counter() - started) * 1000.;
            }
            self.started = true;
        }
        self.probe_pdf417_primary(records, image);
        let ready = self.sources.advance(!self.linear_done, self.reserve_linear_work,
            decoder.as_deref_mut().map(|decoder| (records, decoder, image, self.deadline)));
        self.refresh_source_status();
        if let Some(family) = ready {
            self.refresh_source_geometry(records);
            self.source_ready = Some(family);
            return SOURCE_READY;
        }
        if !self.linear_done && !self.sources.has_pending_seeds() {
            // A ready decoder can use the owner, but a speculative whole-source
            // quantum must not displace an already pending learned view.
            self.sources.drive_ready();
        } else {
            self.sources.drive();
        }
        let ready = self.sources.advance(!self.linear_done, self.reserve_linear_work,
            decoder.as_deref_mut().map(|decoder| (records, decoder, image, self.deadline)));
        self.refresh_source_geometry(records);
        if let Some(family) = ready {
            self.source_ready = Some(family);
            return SOURCE_READY;
        }
        if !self.linear_done && !self.sources.has_pending_seeds() {
            self.awaiting = true;
            return LINEAR_VIEW;
        }
        if !self.sources.finished() { return PDF417_READY; }
        self.refresh_source_status();
        self.finish_status();
        LOCALIZATION_DONE
    }

    /// Merge actor source exhaustion/stop observations in fixed family order.
    fn refresh_source_status(&mut self) {
        for family in 0..parallel::FAMILIES {
            let (done, stop) = self.sources.status(family);
            match family {
                0 => self.datamatrix_done = done,
                1 => self.matrix_done = done,
                2 => self.pdf417_done = done,
                3 => self.aztec_done = done,
                4 => self.maxicode_done = done,
                5 => self.databar_done = done,
                6 => self.dotcode_done = done,
                7 => self.han_xin_done = done,
                _ => unreachable!(),
            }
            self._observe_stop(stop);
        }
    }

    /// Publish newly visible actor geometry, synchronize source prefix counts,
    /// and rebuild only when a prefix changes; never turn proposals into results.
    pub(crate) fn refresh_source_geometry(&mut self, records: &RecordPool) {
        self.refresh_source_status();
        let previous_pdf_count = self.pdf417.as_ref().map_or(0, |pdf| pdf.count);
        let counts = self.sources.publish(records,
            [Some(self.datamatrix.regions), Some(self.matrix.regions),
                self.pdf417.as_ref().map(|pdf| pdf.regions), Some(self.aztec_regions),
                Some(self.maxicode_regions), Some(self.databar_regions), Some(self.dotcode_regions),
                Some(self.han_xin_regions)],
            &mut self.databar_constituents);
        if let Some(pdf) = self.pdf417.as_deref_mut() { self.sources.copy_pdf_candidates(pdf); }
        let changed = self.datamatrix_count != counts[0] as i64
            || self.matrix_count != counts[1] as i64
            || self.aztec_count != counts[3]
            || self.maxicode_count != counts[4]
            || self.databar_count != counts[5]
            || self.dotcode_count != counts[6]
            || self.han_xin_count != counts[7]
            || self.pdf417.as_ref().is_some_and(|pdf| pdf.count != previous_pdf_count);
        self.datamatrix_count = counts[0] as i64;
        self.matrix_count = counts[1] as i64;
        self.aztec_count = counts[3];
        self.maxicode_count = counts[4];
        self.databar_count = counts[5];
        self.dotcode_count = counts[6];
        self.han_xin_count = counts[7];
        self.datamatrix.count = counts[0] as i64;
        self.matrix.count = counts[1] as i64;
        if changed { self._rebuild(records); }
    }
}

/// Learned localizer plus composite search, sharing the search's output slots.
#[derive(Debug)]
pub struct PortableCompositeLocalizer {
    /// Learned primary-view generator; recovery is handled by full scanning.
    pub linear: CNNLocalizer,
    /// Family-routing, merge, and source-actor sequencing state.
    pub search: LocalizationCoordinator,
    /// Alias of `search.slots`, not a copied or separate record bank.
    pub slots: RegionSlots,
    /// Latest live merged-geometry count.
    pub count: i64,
    /// Latest localization finished without deadline/capacity/work exhaustion.
    pub complete: bool,
    /// Latest 0 complete / 1 deadline / 2 capacity / 3 work-limit code.
    pub stop_code: i64,
}

impl PortableCompositeLocalizer {
    /// Construct learned and composite owners in one fixed-membership record pool.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_linear: CNNLocalizer;
        let mut __field_search: LocalizationCoordinator;
        let __field_slots: RegionSlots;
        let mut __field_count = 0;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        '__ctor_33: {
            __field_linear = CNNLocalizer::new(records);
            __field_search = LocalizationCoordinator::new(records);
            __field_slots = __field_search.slots;
            __field_count = 0_i64;
            __field_complete = false;
            __field_stop_code = 0_i64;
        }
        PortableCompositeLocalizer {
            linear: __field_linear,
            search: __field_search,
            slots: __field_slots,
            count: __field_count,
            complete: __field_complete,
            stop_code: __field_stop_code,
        }
    }

    /// Drive localization only for a borrowed gray frame, with dimensions in
    /// pixels and stride in bytes. Drain every source reader before returning
    /// the geometry count; no payload decoding is performed.
    pub(crate) fn locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        self.search.start(deadline, max_regions);
        self.search.begin_sources(FrameMode::Localize);
        self.linear.begin_primary();
        loop {
            let action: i64 = self.search.advance(records, pixels.clone(), width, height, stride, None);
            if action == unsafe { LOCALIZATION_DONE } {
                break;
            }
            if action == unsafe { LINEAR_VIEW } {
                let _interval = self.search.sources.localization_scope();
                let started: f64 = perf_counter();
                let count = self.linear.primary_step(records, pixels, width, height, stride, deadline, max_regions);
                self.search.accept_linear(records, self.linear.slots, count, self.linear.stop_code,
                    self.linear.primary_done, (perf_counter() - started) * 1000.);
            }
        }
        if self.search.sources.attached() {
            self.search.sources.drain_geometry();
            self.search.refresh_source_geometry(records);
        }
        self.search.reconcile_learned_proposals(records, MatrixImage { pixels, width, height, stride });
        self.search.finish_status();
        self.search.sources.retire();
        { let __barry_value = self.search.count.clone(); self.count = __barry_value; };
        { let __barry_value = self.search.complete.clone(); self.complete = __barry_value; };
        { let __barry_value = self.search.stop_code.clone(); self.stop_code = __barry_value; };
        return self.count;
    }
}

/// Find image-space proposals with existing workspace storage.
///
/// The caller supplies validated gray extent/stride, an absolute seconds deadline
/// (`INFINITY` for unlimited), and a `1..=128` cap. Returns the counted prefix in
/// `workspace.localizer.slots`, with partial status on the workspace. The borrowed
/// pixels are no longer read on return; regions do not imply successful decoding.
///
/// Validated input has positive dimensions, `stride >= width`, and at least
/// `(height - 1) * stride + width` gray bytes, without requiring final-row padding.
pub fn workspace_find_regions(records: &RecordPool, workspace: &mut PortableWorkspace, pixels: &[u8],
                              width: i64, height: i64, stride: i64,
                              deadline: f64, max_regions: i64) -> i64 {
    let view = BarryGray::new(pixels);
    workspace.find_regions(records, view, width, height, stride, deadline, max_regions)
}

/// Regressions for learned-snapshot replacement and independent source fitting.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::pdf417::test_images::{self, Raster, VECTORS};
    use crate::pdf417::{Pdf417Decoder, Pdf417Status};
    use crate::Region;

    #[test]
    fn databar_proposal_merge_preserves_ink_outside_the_constituents() {
        let mut pixels = [255; 16 * 10];
        for y in 1..9 {
            pixels[y * 16 + 4] = 0;
            pixels[y * 16 + 6] = 0;
        }
        let components = DataBarConstituents {
            primary: [3., 5., 8., 5., 8., 9., 3., 9.],
            upper: Some([3., 1., 8., 1., 8., 4., 3., 4.]),
            separator: Some([3., 4., 8., 4., 8., 5., 3., 5.]),
            associated_upper: true, threshold: 127.5, contrast: 255.,
        };
        let proposal = RefCell::new(CNNRegion::new());
        let raw = [2., 1., 12., 1., 12., 9., 2., 9.].map(|value| value / 320.);
        assert!(barry_core__cnn_finalize(&proposal, &raw, 1., 1., 0., 0., 16, 10, true));
        let proposal = proposal.borrow();
        let explains = |pixels: &[u8]| databar_explains_proposal(&components, &proposal,
            MatrixImage { pixels: BarryGray::new(pixels), width: 16, height: 10, stride: 16 },
            f64::INFINITY, &mut 512);
        assert!(explains(&pixels));
        // Independent low-contrast ink inside the learned proposal but outside
        // the fitted components: it is not claimed by the DataBar candidate.
        pixels[6 * 16 + 10] = 227;
        assert!(!explains(&pixels));
    }

    #[test]
    fn clipped_flat_and_inverted_micro_proposals_require_original_pixel_evidence() {
        let proposal = RefCell::new(CNNRegion::new());
        let raw = [-4., 0., 16., 0., 16., 10., -4., 10.].map(|value| value / 320.);
        assert!(barry_core__cnn_finalize(&proposal, &raw, 1., 1., 0., 0., 16, 10, true));
        let proposal = proposal.borrow();
        let inspect = |pixels: &[u8], attributes: bool| {
            let image = MatrixImage { pixels: BarryGray::new(pixels), width: 16, height: 10, stride: 16 };
            if !attributes {
                return flat_proposal(&proposal, image, f64::INFINITY, &mut 160);
            }
            let micro = [2., 0.6, 10., 0.6, 10., 9.4, 2., 9.4];
            let levels = source_ink_levels(&micro, image, true).expect("light ink on dark paper");
            attributed_proposal([Some(&micro), None, None], levels, &proposal,
                image, f64::INFINITY, &mut 160)
        };
        let mut pixels = [0; 160];
        assert!(inspect(&pixels, false));
        for y in 0..10 {
            pixels[y * 16 + 5] = 255;
        }
        assert!(!inspect(&pixels, false));
        assert!(inspect(&pixels, true));
        pixels[9 * 16 + 13] = 35;
        assert!(!inspect(&pixels, true));
    }

    /// Borrow a test raster without changing its padded-row stride.
    fn image(raster: &Raster) -> MatrixImage<'_> {
        MatrixImage {
            pixels: BarryGray::new(&raster.pixels),
            width: raster.width as i64,
            height: raster.height as i64,
            stride: raster.stride as i64,
        }
    }

    /// Deliver a complete learned snapshot then trigger its PDF source probes,
    /// including the fixed model-coordinate conversion used by production code.
    fn primary_snapshot(
        search: &mut LocalizationCoordinator,
        records: &RecordPool,
        slots: RegionSlots,
        raster: &Raster,
        regions: &[Region],
    ) {
        for (index, region) in regions.iter().enumerate() {
            let raw = region.corners.map(|coordinate| coordinate / 320.);
            assert!(barry_core__cnn_finalize(
                slots.get(records, index as i64), &raw, 1., 1., 0., 0.,
                raster.width as i64, raster.height as i64, true,
            ));
        }
        search.awaiting = true;
        search.accept_linear(records, slots, regions.len() as i64, 0, false, 0.);
        search.probe_pdf417_primary(records, image(raster));
    }

    /// Require both fitted source geometry and a real payload decode, preventing
    /// an approximate learned quad alone from satisfying this regression.
    fn assert_writer_body(
        search: &LocalizationCoordinator,
        records: &RecordPool,
        raster: &Raster,
        body: &Region,
    ) {
        let frontend = search.pdf417.as_deref().unwrap();
        assert_eq!(frontend.candidates().len(), 1);
        let candidate = &frontend.candidates()[0];
        assert!(test_images::body_iou(&candidate.corners, body) >= 0.90);
        let published = frontend.regions.get(records, 0).borrow();
        let corners = std::array::from_fn(|axis| published.corners[axis]);
        assert!(test_images::body_iou(&corners, body) >= 0.90);
        let mut decoder = Pdf417Decoder::new();
        assert_eq!(
            decoder.decode_candidate(image(raster), candidate, f64::INFINITY),
            Pdf417Status::Accepted,
        );
        assert_eq!(&decoder.result.payload[..decoder.result.payload_len], VECTORS[0].payload);
        assert_eq!(decoder.result.variant, VECTORS[0].variant);
    }

    /// Fine-view replacement/reordering must probe genuinely new geometry while
    /// retaining old negative probe marks, including repeated workspace reuse.
    #[test]
    fn fresh_fine_primary_pose_is_probed_after_source_negative_snapshot() {
        let (raster, body) = test_images::pdf(0);
        let negative = test_images::rectangle(
            body.left as usize, 16, body.right as usize,
            16 + (body.bottom - body.top) as usize,
        );
        let mut records = RecordPool::new();
        let mut search = LocalizationCoordinator::new(&mut records);
        let slots = barry_core__cnn_region_slots(&mut records, 2);

        // Exercise reuse as well as the coarse-to-fine snapshot transition.
        for _ in 0..2 {
            search.start(f64::INFINITY, 128);
            primary_snapshot(&mut search, &records, slots, &raster, &[negative.clone()]);
            assert!(search.pdf417.as_deref().unwrap().candidates().is_empty());
            primary_snapshot(&mut search, &records, slots, &raster, &[negative.clone()]);
            assert!(search.pdf417.as_deref().unwrap().candidates().is_empty());

            // A new first slot overwrites the old negative slot; matching must
            // use the complete previous snapshot, not partially copied slots.
            primary_snapshot(
                &mut search, &records, slots, &raster, &[body.clone(), negative.clone()],
            );
            assert_writer_body(&search, &records, &raster, &body);
            primary_snapshot(
                &mut search, &records, slots, &raster, &[negative.clone(), body.clone()],
            );
            primary_snapshot(
                &mut search, &records, slots, &raster, &[negative.clone(), body.clone()],
            );
            assert_writer_body(&search, &records, &raster, &body);
        }
    }

}
