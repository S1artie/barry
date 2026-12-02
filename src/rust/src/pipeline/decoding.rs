// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Decoder policy retains an exact requested set across record/frame resets.
//! Disabled work is excluded before gray sampling, pattern publication, matrix
//! alternates, stacked parsing and conflict/source bookkeeping. Retail guards
//! and prefix-independent digit caches remain shared physical evidence;
//! canonical prefix/checksum interpretations are selected before winners.
//!
//! Regions supply original-image pixel coordinates, never proof of a payload.
//! Direction/coherence hints route work; admission separately checks enabled
//! formats, prior physical bodies, and source coverage. Only accepted decoder
//! outputs enter the canonical overlap/error conflict policy.
//!
//! Numeric scratch and record banks are constructed once: at most 128 regions,
//! 2048 samples per ray, and 21 supporting lines. Counted prefixes, not buffer
//! lengths, identify live data. Worker waves must drain before these arrays or
//! the borrowed gray image can be reused; panic paths abort and drain as well.
//! Deadlines are absolute `perf_counter` seconds. Finite admission slices can
//! finish early without expiring the original public call; infinity is retained
//! through unlimited passes. Accepted evidence may finish within that original
//! deadline, never by resetting a new public clock.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use crate::aztec::source::{Candidate as AztecCandidate, Decoder as AztecDecoder,
    Frontend as AztecFrontend};
use crate::aztec::Payload as AztecPayload;
use crate::databar::source::{Decoded as DataBarDecoded, Decoder as DataBarDecoder,
    Frontend as DataBarFrontend};
use crate::dotcode::source::{Candidate as DotCodeCandidate, Decoder as DotCodeDecoder,
    Frontend as DotCodeFrontend};
use crate::hanxin::{Decoder as HanXinDecoder, source::{Candidate as HanXinCandidate,
    Frontend as HanXinFrontend}};
use crate::linear::supplement::{self, Probe, Terminal};
use crate::options::{EanUpcSubtype, ItfOptions, ItfSubtype, SupplementPolicy, Symbology, SymbologySet};
use crate::maxicode::source::{Candidate as MaxiCodeCandidate, Decoder as MaxiCodeDecoder,
    Frontend as MaxiCodeFrontend};
use crate::pdf417::{Pdf417Candidate, Pdf417Decoder, Pdf417Status};

/// Finalize eight image-pixel corners through the model's `/320` convention.
/// `raw` must have eight writable doubles; dimensions are source pixels.
/// This geometry helper alone neither validates a payload nor commits a result.
pub fn barry_core__pd_body(target: &RefCell<CNNRegion>, corners: &[f64], raw: &mut [f64], width: i64, height: i64) {
    for i in 0_i64..8_i64 {
        { let __barry_value = (to_f64(&(corners[crate::numeric::checked_scratch_index(i)])) as f64) / (320.0_f64 as f64); let __barry_index = crate::numeric::checked_scratch_index(i); raw[__barry_index] = __barry_value; };
    }
    { let __barry_arg_0 = target; let __barry_arg_2 = 1.0_f64; let __barry_arg_3 = 1.0_f64; let __barry_arg_4 = 0.0_f64; let __barry_arg_5 = 0.0_f64; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = false; barry_core__cnn_finalize(__barry_arg_0, &*raw, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) };
}

#[derive(Clone, Copy)]
struct RejectedItfRay {
    origin: [f64; 2],
    unit: [f64; 2],
    length: f64,
}

impl RejectedItfRay {
    const EMPTY: Self = Self { origin: [0.; 2], unit: [0.; 2], length: 0. };

    /// The enclosing source ray must cross both guard sides of the shorter
    /// fitted body. Overlap on the scan axis alone would reject a separate
    /// barcode printed above or below it.
    fn encloses(self, corners: &[f64], body_axis: [f64; 2], first_edge: usize) -> bool {
        let [ux, uy] = self.unit;
        let along = body_axis[0] * ux + body_axis[1] * uy;
        if along * along < 0.933 * (body_axis[0] * body_axis[0] + body_axis[1] * body_axis[1]) {
            return false;
        }
        for edge in [(first_edge + 1) % 4, (first_edge + 3) % 4] {
            let next = (edge + 1) % 4;
            let ax = corners[2 * edge] - self.origin[0];
            let ay = corners[2 * edge + 1] - self.origin[1];
            let bx = corners[2 * next] - self.origin[0];
            let by = corners[2 * next + 1] - self.origin[1];
            let a = ux * ay - uy * ax;
            let b = ux * by - uy * bx;
            if a.min(b) > 0.0 || a.max(b) < 0.0 { return false; }
            let t = if a == b { 0.5 } else { a / (a - b) };
            let crossing = (ax + t * (bx - ax)) * ux + (ay + t * (by - ay)) * uy;
            if crossing < -2.0 || crossing > self.length + 2.0 { return false; }
        }
        true
    }
}

/// Reusable payload decoder, canonical result owner, and per-frame admission state.
///
/// All slot IDs refer to its construction pool. Mutable fields are internal
/// scratch exposed within the core, not independently configurable API options.
/// Only `slots[..count]` are current results; a nonzero count may accompany a
/// deadline/capacity/work-limit partial result.
pub struct RegionDecoderKernel {
    requested: crate::options::SymbologySet,
    retail: crate::options::EanUpcOptions,
    itf: ItfOptions,
    pdf417_subtypes: crate::Pdf417SubtypeSet,
    databar_subtypes: crate::DataBarSubtypeSet,
    pdf417: Option<Box<Pdf417Decoder>>,
    aztec: AztecDecoder,
    maxicode: MaxiCodeDecoder,
    databar: DataBarDecoder,
    dotcode: Box<DotCodeDecoder>,
    han_xin: Box<HanXinDecoder>,
    /// Bound sampling/pattern/matrix execution lanes and their numeric scratch.
    pub numerics: DecodeNumerics,
    /// Retail grayscale matcher and reusable scale/profile caches.
    pub gray: GrayProfileKernel,
    /// Source-observed stripe-height and recovery-fraction fitter.
    pub stripe_height: StripeHeightKernel,
    /// Constructor-allocated run-evidence input slots used by threshold/direction jobs.
    pub run_inputs: RunInputSlots,
    /// Per-region routing hints: 0 uncertain, 1 linear-like, 2 matrix-like.
    pub family_hints: crate::buffers::I64Buffer,
    /// Eight image-pixel corners per remembered source, capacity 128 bodies.
    pub source_corners: crate::buffers::F64Buffer,
    /// Live source-corner prefix count, `0..=128`, reset per frame.
    pub source_read_count: i64,
    /// Proposed/observed corner pairs: 16 doubles per memoized coverage miss.
    pub source_miss_pairs: crate::buffers::F64Buffer,
    /// Coverage-miss layout tags: QR version/model, DM zero, or negative PDF variant.
    pub source_miss_versions: crate::buffers::I64Buffer,
    /// Observed module-row counts paired with coverage misses.
    pub source_miss_rows: crate::buffers::I64Buffer,
    /// Observed module-column counts paired with coverage misses.
    pub source_miss_columns: crate::buffers::I64Buffer,
    /// Live coverage-miss memo count, `0..=128`.
    pub source_miss_count: i64,
    /// Inclusive first linear phase; normal full interval starts at zero.
    pub phase_start: i64,
    /// Exclusive linear phase end; normal full interval ends at three.
    pub phase_end: i64,
    /// Two sampler-origin coordinates, with pixel-center half-offset removed.
    pub sample_origins: crate::buffers::F64Buffer,
    /// Two image-pixel deltas per sample along the current ray.
    pub sample_deltas: crate::buffers::F64Buffer,
    /// Gradient second moments `(xx, xy, yy)` for direction/coherence.
    pub moments: crate::buffers::F64Buffer,
    /// Up to 128 entries of eight corners plus three cached source moments.
    pub direction_cache: crate::buffers::F64Buffer,
    /// Number of live exact-corner direction-cache entries.
    pub direction_cache_count: i64,
    /// Up to 128 exact ray keys `(origin x/y, delta x/y, sample count)` for misses.
    pub binary_miss_cache: crate::buffers::F64Buffer,
    /// Number of live complete binary-miss entries.
    pub binary_miss_count: i64,
    /// Current profile is eligible for exact-ray miss caching after completion.
    pub binary_miss_eligible: bool,
    /// Frame-local original-source extents of complete but ineligible bodies.
    itf_rejected_rays: [RejectedItfRay; 128],
    itf_rejected_count: usize,
    /// Fixed bank of 128 accepted-result slots; only `count` is live.
    pub slots: BarcodeSlots,
    /// Current validated-result count, bounded by `record_limit`.
    pub count: i64,
    /// Latest decode stage ended with stop code zero, not merely a payload match.
    pub complete: bool,
    /// Stop reason: 0 complete, 1 original deadline, 2 record cap, 3 bounded work.
    pub stop_code: i64,
    /// Current output cap; constructor/default supplied decoding uses 128.
    pub record_limit: i64,
    /// Require source-observed height rather than the learned-height fallback.
    pub require_source_extent: bool,
    /// Staged linear record uses observed stripe-height refinement.
    pub fit_refined: bool,
    retail_rejected: bool,
    /// Fixed 2048-double sampled gray profile; only `sample_count` is live.
    pub profile: crate::buffers::F64Buffer,
    /// Parallel sample-validity flags; zero marks unavailable source sampling.
    pub valid: crate::buffers::I64Buffer,
    /// Eight image-pixel corners reordered to the preferred sampling axis.
    pub quad: crate::buffers::F64Buffer,
    /// Eight corners for the currently tested axis of the reordered quadrilateral.
    pub oriented: crate::buffers::F64Buffer,
    /// Eight-double finalization/refinement scratch; coordinate scale is call-specific.
    pub raw: crate::buffers::F64Buffer,
    /// Pool region holding finalized result geometry.
    pub fit_region: RegionId,
    /// First pool region for body comparisons and fallback fitting.
    pub body_a: RegionId,
    /// Second pool region for body comparisons.
    pub body_b: RegionId,
    /// First fixed polygon clipping bank for overlap/area tests.
    pub clip_a: crate::buffers::F64Buffer,
    /// Second fixed polygon clipping bank for overlap/area tests.
    pub clip_b: crate::buffers::F64Buffer,
    /// Fixed current phase's region-index queue, ordered by decreasing coherence.
    pub pending: crate::buffers::I64Buffer,
    /// Fixed unresolved region-index queue for the next phase.
    pub next_pending: crate::buffers::I64Buffer,
    /// Per-region gradient coherence used for ordering and grayscale routing.
    pub coherences: crate::buffers::F64Buffer,
    /// Per-region sticky incomplete-service marks; zero means no retained limit.
    pub limited: crate::buffers::I64Buffer,
    /// Per-result replacement marks used while compacting overlap conflicts.
    pub overlap_marks: crate::buffers::I64Buffer,
    /// Six doubles per support line: fraction, two pixel endpoints, and residual.
    pub support: crate::buffers::F64Buffer,
    terminals: [Option<Terminal>; 21],
    line_terminal: Option<Terminal>,
    inverted_lines: [bool; 21],
    line_inverted: bool,
    /// Reused text slots for up to 21 successful sampled lines.
    pub texts: Vec<String>,
    /// Reused canonical format-name slots parallel to `texts`.
    pub kinds: Vec<String>,
    /// Two pixel-center coordinates for each of up to 21 independently sampled rays.
    pub centers: crate::buffers::F64Buffer,
    /// Up to 21 sampling fractions across a body; recovery may extend beyond `[0, 1]`.
    pub fractions: crate::buffers::F64Buffer,
    /// Up to six angular sampling corrections in radians.
    pub angles: crate::buffers::F64Buffer,
    /// Staging/sort-swap barcode record, separate from the accepted slot prefix.
    pub record: BarcodeId,
    /// Preferred source-gradient direction in radians; valid only with `has_direction`.
    pub direction: f64,
    /// Whether moment strength/coherence supports use of `direction`.
    pub has_direction: bool,
    /// Current normalized anisotropy from gradient moments; zero after reset.
    pub coherence: f64,
    /// Live samples on the current ray; initial acquisition is 512 through 2048.
    pub sample_count: i64,
    /// Current ray's public pixel-centered x origin.
    pub origin_x: f64,
    /// Current ray's public pixel-centered y origin.
    pub origin_y: f64,
    /// Signed image-pixel x step per sample, retained during context extension.
    pub delta_x: f64,
    /// Signed image-pixel y step per sample, retained during context extension.
    pub delta_y: f64,
    /// Current half-ray x extent in image pixels.
    pub axis_x: f64,
    /// Current half-ray y extent in image pixels.
    pub axis_y: f64,
    /// Current accepted line text; cleared before each binary line attempt.
    pub line_text: String,
    /// Current canonical line format; empty means no accepted line interpretation.
    pub line_kind: String,
    /// Start of accepted line body in sample-index coordinates along the ray.
    pub line_a: f64,
    /// End of accepted line body in sample-index coordinates along the ray.
    pub line_b: f64,
    /// Current line fit residual; binary attempts begin with a large rejection sentinel.
    pub line_error: f64,
    /// Current region attempt exhausted its admitted work or accepted a fitted result.
    pub region_complete: bool,
    /// Recovery observed enough stripe tracks to permit a directional gray pass.
    pub recovery_has_stripes: bool,
}

impl std::fmt::Debug for RegionDecoderKernel {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("RegionDecoderKernel")
            .field("requested", &self.requested)
            .field("count", &self.count)
            .field("stop_code", &self.stop_code)
            .finish_non_exhaustive()
    }
}

impl RegionDecoderKernel {
    /// Retain the exact requested set across resets and update dependent policies.
    pub(crate) fn set_symbologies(&mut self, selection: crate::options::SymbologySelection) {
        let requested = selection.effective_families();
        self.requested = requested;
        self.retail = selection.ean_upc;
        self.itf = selection.itf;
        self.numerics.set_symbologies(requested, self.retail.subtypes, self.itf);
        self.numerics.set_qr_subtypes(selection.active_qr());
        self.pdf417_subtypes = selection.active_pdf417();
        self.databar_subtypes = selection.active_databar();
        self.databar.set_options(self.databar_subtypes, selection.databar_read_linked_component);
        self.gray.cache_count = 0;
        if let Some(pdf417) = self.pdf417.as_deref_mut() { pdf417.set_subtypes(self.pdf417_subtypes); }
    }

    /// Admit a finished actor-retained matrix output into canonical records under a
    /// `1..=128` cap. Disabled families return before geometry/conflict bookkeeping;
    /// accepted complete outputs remember the proposal as well as refined geometry.
    pub(crate) fn commit_source_matrix(&mut self, records: &RecordPool,
        result: &RefCell<MatrixJobResult>, source_corners: &[f64],
        width: i64, height: i64, max_records: i64) {
        if (result.borrow().family == 1 && !self.requested.has_datamatrix())
            || (result.borrow().family == 0 && !self.requested.has_qr()) { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self._commit_matrix_result(records, result, width, height);
        if result.borrow().complete && result.borrow().accepted {
            self._remember_source(source_corners);
        }
    }

    /// Allocate bounded numeric/profile/support banks and pool records once.
    /// All thirteen formats have bounded storage; defaults select the complete
    /// set, with zero records and a 128-record bank cap.
    pub fn new(records: &mut RecordPool) -> Self {
        let mut __field_numerics: DecodeNumerics;
        let mut __field_gray: GrayProfileKernel;
        let mut __field_stripe_height: StripeHeightKernel;
        let __field_run_inputs: RunInputSlots;
        let mut __field_family_hints: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_source_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_source_read_count = 0;
        let mut __field_source_miss_pairs: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_source_miss_versions: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_source_miss_rows: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_source_miss_columns: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_source_miss_count = 0;
        let mut __field_phase_start = 0;
        let mut __field_phase_end = 0;
        let mut __field_sample_origins: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_sample_deltas: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_moments: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_direction_cache: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_direction_cache_count = 0;
        let mut __field_binary_miss_cache: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_binary_miss_count = 0;
        let mut __field_binary_miss_eligible = false;
        let __field_slots: BarcodeSlots;
        let mut __field_count = 0;
        let mut __field_complete = false;
        let mut __field_stop_code = 0;
        let mut __field_record_limit = 0;
        let mut __field_require_source_extent = false;
        let mut __field_fit_refined = false;
        let mut __field_profile: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_valid: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_quad: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_oriented: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_raw: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_fit_region: RegionId;
        let mut __field_body_a: RegionId;
        let mut __field_body_b: RegionId;
        let mut __field_clip_a: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_clip_b: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_pending: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_next_pending: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_coherences: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_limited: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_overlap_marks: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_support: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_texts = Vec::<String>::new();
        let mut __field_kinds = Vec::<String>::new();
        let mut __field_centers: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_fractions: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_angles: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_record: BarcodeId;
        let mut __field_direction = 0.0;
        let mut __field_has_direction = false;
        let mut __field_coherence = 0.0;
        let mut __field_sample_count = 0;
        let mut __field_origin_x = 0.0;
        let mut __field_origin_y = 0.0;
        let mut __field_delta_x = 0.0;
        let mut __field_delta_y = 0.0;
        let mut __field_axis_x = 0.0;
        let mut __field_axis_y = 0.0;
        let mut __field_line_text = String::new();
        let mut __field_line_kind = String::new();
        let mut __field_line_a = 0.0;
        let mut __field_line_b = 0.0;
        let mut __field_line_error = 0.0;
        let mut __field_region_complete = false;
        let mut __field_recovery_has_stripes = false;
        '__ctor_35: {
            __field_numerics = DecodeNumerics::new(records);
            __field_gray = GrayProfileKernel::new();
            __field_stripe_height = StripeHeightKernel::new();
            __field_run_inputs = decode_run_inputs(records);
            __field_family_hints = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_source_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(1024_i64).expect("negative capacity"));
            __field_source_read_count = 0_i64;
            __field_source_miss_pairs = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_source_miss_versions = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_source_miss_rows = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_source_miss_columns = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_source_miss_count = 0_i64;
            __field_phase_start = 0_i64;
            __field_phase_end = 3_i64;
            __field_sample_origins = crate::buffers::filled_f64(0.0_f64, usize::try_from(2_i64).expect("negative capacity"));
            __field_sample_deltas = crate::buffers::filled_f64(0.0_f64, usize::try_from(2_i64).expect("negative capacity"));
            __field_moments = crate::buffers::filled_f64(0.0_f64, usize::try_from(3_i64).expect("negative capacity"));
            __field_direction_cache = crate::buffers::filled_f64(0.0_f64, usize::try_from(1408_i64).expect("negative capacity"));
            __field_direction_cache_count = 0_i64;
            __field_binary_miss_cache = crate::buffers::filled_f64(0.0_f64, usize::try_from(640_i64).expect("negative capacity"));
            __field_binary_miss_count = 0_i64;
            __field_binary_miss_eligible = false;
            __field_slots = barry_core__pd_slots(records);
            __field_count = 0_i64;
            __field_complete = true;
            __field_stop_code = 0_i64;
            __field_record_limit = 128_i64;
            __field_require_source_extent = false;
            __field_fit_refined = false;
            __field_profile = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_valid = crate::buffers::filled_i64(0_i64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_quad = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_oriented = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_raw = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_fit_region = records.region();
            __field_body_a = records.region();
            __field_body_b = records.region();
            __field_clip_a = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_clip_b = crate::buffers::filled_f64(0.0_f64, usize::try_from(32_i64).expect("negative capacity"));
            __field_pending = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_next_pending = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_coherences = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_limited = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_overlap_marks = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_support = crate::buffers::filled_f64(0.0_f64, usize::try_from(126_i64).expect("negative capacity"));
            __field_texts = vec![String::new(); 21];
            __field_kinds = vec![String::new(); 21];
            __field_centers = crate::buffers::filled_f64(0.0_f64, usize::try_from(42_i64).expect("negative capacity"));
            __field_fractions = crate::buffers::filled_f64(0.0_f64, usize::try_from(21_i64).expect("negative capacity"));
            __field_angles = crate::buffers::filled_f64(0.0_f64, usize::try_from(6_i64).expect("negative capacity"));
            __field_record = records.barcode();
            __field_direction = 0.0_f64;
            __field_has_direction = false;
            __field_coherence = 0.0_f64;
            __field_sample_count = 0_i64;
            __field_origin_x = 0.0_f64;
            __field_origin_y = 0.0_f64;
            __field_delta_x = 0.0_f64;
            __field_delta_y = 0.0_f64;
            __field_axis_x = 0.0_f64;
            __field_axis_y = 0.0_f64;
            __field_line_text = "".to_string();
            __field_line_kind = "".to_string();
            __field_line_a = 0.0_f64;
            __field_line_b = 0.0_f64;
            __field_line_error = 0.0_f64;
            __field_region_complete = true;
            __field_recovery_has_stripes = false;
        }
        for index in 0..__field_slots.len() {
            let mut slot = __field_slots.get(records, index as i64).borrow_mut();
            slot.enable_pdf417();
            slot.enable_aztec();
            slot.enable_maxicode();
            slot.enable_databar();
            slot.enable_dotcode();
            slot.enable_han_xin();
        }
        {
            let mut slot = __field_record.get(records).borrow_mut();
            slot.enable_pdf417();
            slot.enable_aztec();
            slot.enable_maxicode();
            slot.enable_databar();
            slot.enable_dotcode();
            slot.enable_han_xin();
        }
        RegionDecoderKernel {
            requested: crate::options::SymbologySet::ALL,
            retail: crate::options::EanUpcOptions::default(),
            itf: ItfOptions::default(),
            pdf417_subtypes: crate::Pdf417SubtypeSet::ALL,
            databar_subtypes: crate::DataBarSubtypeSet::ALL,
            itf_rejected_rays: [RejectedItfRay::EMPTY; 128],
            itf_rejected_count: 0,
            pdf417: Some(Box::new(Pdf417Decoder::new())),
            aztec: AztecDecoder::new(),
            maxicode: MaxiCodeDecoder::new(),
            databar: DataBarDecoder::new(),
            dotcode: Box::new(DotCodeDecoder::new()),
            han_xin: Box::new(HanXinDecoder::new()),
            numerics: __field_numerics,
            gray: __field_gray,
            stripe_height: __field_stripe_height,
            run_inputs: __field_run_inputs,
            family_hints: __field_family_hints,
            source_corners: __field_source_corners,
            source_read_count: __field_source_read_count,
            source_miss_pairs: __field_source_miss_pairs,
            source_miss_versions: __field_source_miss_versions,
            source_miss_rows: __field_source_miss_rows,
            source_miss_columns: __field_source_miss_columns,
            source_miss_count: __field_source_miss_count,
            phase_start: __field_phase_start,
            phase_end: __field_phase_end,
            sample_origins: __field_sample_origins,
            sample_deltas: __field_sample_deltas,
            moments: __field_moments,
            direction_cache: __field_direction_cache,
            direction_cache_count: __field_direction_cache_count,
            binary_miss_cache: __field_binary_miss_cache,
            binary_miss_count: __field_binary_miss_count,
            binary_miss_eligible: __field_binary_miss_eligible,
            slots: __field_slots,
            count: __field_count,
            complete: __field_complete,
            stop_code: __field_stop_code,
            record_limit: __field_record_limit,
            require_source_extent: __field_require_source_extent,
            fit_refined: __field_fit_refined,
            retail_rejected: false,
            profile: __field_profile,
            valid: __field_valid,
            quad: __field_quad,
            oriented: __field_oriented,
            raw: __field_raw,
            fit_region: __field_fit_region,
            body_a: __field_body_a,
            body_b: __field_body_b,
            clip_a: __field_clip_a,
            clip_b: __field_clip_b,
            pending: __field_pending,
            next_pending: __field_next_pending,
            coherences: __field_coherences,
            limited: __field_limited,
            overlap_marks: __field_overlap_marks,
            support: __field_support,
            terminals: [None; 21],
            line_terminal: None,
            inverted_lines: [false; 21],
            line_inverted: false,
            texts: __field_texts,
            kinds: __field_kinds,
            centers: __field_centers,
            fractions: __field_fractions,
            angles: __field_angles,
            record: __field_record,
            direction: __field_direction,
            has_direction: __field_has_direction,
            coherence: __field_coherence,
            sample_count: __field_sample_count,
            origin_x: __field_origin_x,
            origin_y: __field_origin_y,
            delta_x: __field_delta_x,
            delta_y: __field_delta_y,
            axis_x: __field_axis_x,
            axis_y: __field_axis_y,
            line_text: __field_line_text,
            line_kind: __field_line_kind,
            line_a: __field_line_a,
            line_b: __field_line_b,
            line_error: __field_line_error,
            region_complete: __field_region_complete,
            recovery_has_stripes: __field_recovery_has_stripes,
        }
    }

    /// Clear counted results and frame-local memo prefixes without changing
    /// selection, slot membership, or scratch capacities.
    pub fn reset_records(&mut self) {
        if let Some(pdf417) = self.pdf417.as_deref_mut() { pdf417.clear_result(); }
        self.maxicode.grid.result.clear();
        self.maxicode.text.clear();
        self.databar.reset();
        self.dotcode.reset();
        self.han_xin.reset();
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = 0_i64; self.source_read_count = __barry_value; };
        { let __barry_value = 0_i64; self.source_miss_count = __barry_value; };
        { let __barry_value = 0_i64; self.direction_cache_count = __barry_value; };
        { let __barry_value = 0_i64; self.binary_miss_count = __barry_value; };
        self.itf_rejected_count = 0;
        { let __barry_value = false; self.binary_miss_eligible = __barry_value; };
        self.numerics.matrix_lane.begin_frame();
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = true; self.complete = __barry_value; };
    }

    /// Stage the serial decoder's accepted PDF417 metadata and sampled geometry,
    /// then apply canonical overlap policy; a successful commit invalidates misses.
    fn commit_pdf417_result(&mut self, records: &RecordPool, image: MatrixImage<'_>) {
        let pdf417 = self.pdf417.as_deref().expect("disabled PDF417 decoder");
        let candidate = pdf417.sampled_candidate().expect("missing accepted PDF417 geometry");
        assert!(candidate.fit_error.is_finite() && candidate.fit_error >= 0.0);
        let corners = candidate.corners;
        let fit_error = candidate.fit_error;
        barry_core__pd_body(self.fit_region.get(records), &corners, &mut self.raw, image.width, image.height);
        let pdf417 = self.pdf417.as_deref().expect("disabled PDF417 decoder");
        self.stage_pdf417_result(records, &pdf417.result,
            std::str::from_utf8(&pdf417.text[..pdf417.text_len]).expect("invalid PDF417 UTF8"), fit_error);
        if self._commit_record(records) { self.source_miss_count = 0; }
    }

    /// Retire a finished PDF417 actor snapshot under the current format/cap policy.
    /// Requires finite nonnegative fit residual and a `1..=128` cap; accepted
    /// source corners are remembered independently of refined result geometry.
    pub(crate) fn commit_source_pdf417(&mut self, records: &RecordPool,
        candidate: &Pdf417Candidate, metadata: &crate::pdf417::Pdf417Record,
        text: &str, width: i64, height: i64, max_records: i64) {
        assert!(self.pdf417_subtypes.contains(candidate.variant.subtype()) && candidate.variant == metadata.variant,
            "ineligible PDF417 source candidate reached retirement");
        assert!((1..=128).contains(&max_records));
        assert!(candidate.fit_error.is_finite() && candidate.fit_error >= 0.0);
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw, width, height);
        self.stage_pdf417_result(records, metadata, text, candidate.fit_error);
        if self._commit_record(records) { self.source_miss_count = 0; }
        self._remember_source(&candidate.corners);
    }

    /// Publish a finished actor's independent Aztec output through the same
    /// physical overlap rule used for serial and supplied recognition.
    pub(crate) fn commit_source_aztec(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: AztecCandidate, payload: &AztecPayload, corrections: usize, max_records: i64) {
        if !self.requested.has_aztec() { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
            image.width, image.height);
        self.stage_aztec_result(records, candidate, payload, corrections);
        self._commit_record(records);
    }

    fn stage_aztec_result(&self, records: &RecordPool, candidate: AztecCandidate,
        payload: &AztecPayload, corrections: usize) {
        let text = if payload.has_text { &payload.text[..] } else { "" };
        self.stage_observed_record(records, "AZTEC", text, candidate.fit_error);
        let mut target = self.record.get(records).borrow_mut();
        target.clear_pdf417();
        target.clear_maxicode();
        target.aztec.as_deref_mut().expect("missing enabled Aztec slot")
            .set(candidate.mode, payload, corrections);
    }

    fn decode_aztec_candidate(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: AztecCandidate, deadline: f64) {
        if let Some(corrections) = self.aztec.decode(image, candidate, deadline) {
            barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
                image.width, image.height);
            self.stage_aztec_result(records, candidate, &self.aztec.grid.payload, corrections);
            self._commit_record(records);
        }
    }

    /// Consume a monotonic fitted source prefix in the unbound scan path.
    pub(crate) fn decode_aztec_candidates(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        source: &AztecFrontend, first: usize, deadline: f64, max_records: i64) -> i64 {
        if !self.requested.has_aztec() { return self.count; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self.stop_code = 0;
        for index in first..source.count() {
            if perf_counter() >= deadline { break; }
            self.decode_aztec_candidate(records, image, source.candidate(index), deadline);
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    /// Every enabled Aztec attempt first proves its own finder/mode in the
    /// supplied quad. No QR/DM/linear read or coverage memo is consulted or set.
    fn decode_aztec_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, region_count: i64, deadline: f64) {
        if !self.requested.has_aztec() { return; }
        for index in 0..region_count {
            if perf_counter() >= deadline { break; }
            let corners = {
                let source = regions.get(records, index).borrow();
                std::array::from_fn(|corner| source.corners[corner])
            };
            if let Some(candidate) = self.aztec.supplied(image, &corners, deadline) {
                self.decode_aztec_candidate(records, image, candidate, deadline);
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    /// Retire an attached actor's complete MaxiCode result through the common
    /// physical overlap and strict fit-improvement policy.
    pub(crate) fn commit_source_maxicode(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: MaxiCodeCandidate, result: &crate::maxicode::Record, text: &str, max_records: i64) {
        if !self.requested.has_maxicode() { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
            image.width, image.height);
        self.stage_maxicode_result(records, result, text, candidate.fit_error);
        self._commit_record(records);
    }

    fn stage_maxicode_result(&self, records: &RecordPool, result: &crate::maxicode::Record,
        text: &str, fit_error: f64) {
        assert!((2..=6).contains(&result.mode), "unfinished MaxiCode result");
        self.stage_observed_record(records, "MAXICODE", if result.has_text { text } else { "" },
            fit_error);
        let mut target = self.record.get(records).borrow_mut();
        target.clear_pdf417();
        target.clear_aztec();
        target.maxicode.as_deref_mut().expect("missing enabled MaxiCode slot").copy_from(result);
    }

    fn decode_maxicode_candidate(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: MaxiCodeCandidate, deadline: f64) {
        if self.maxicode.decode(image, candidate, deadline).is_some() {
            barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
                image.width, image.height);
            self.stage_maxicode_result(records, &self.maxicode.grid.result, &self.maxicode.text,
                candidate.fit_error);
            self._commit_record(records);
        }
    }

    /// Consume only the new fitted prefix from an unbound search.
    pub(crate) fn decode_maxicode_candidates(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        source: &MaxiCodeFrontend, first: usize, deadline: f64, max_records: i64) -> i64 {
        if !self.requested.has_maxicode() { return self.count; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self.stop_code = 0;
        for index in first..source.count() {
            if perf_counter() >= deadline { break; }
            self.decode_maxicode_candidate(records, image, source.candidate(index), deadline);
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    /// Fit supplied corners in the family's own bounded context. Neither a
    /// failed fit nor a failed payload proves coverage for another family.
    fn decode_maxicode_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, region_count: i64, deadline: f64) {
        if !self.requested.has_maxicode() { return; }
        for index in 0..region_count {
            if perf_counter() >= deadline { break; }
            let corners = {
                let source = regions.get(records, index).borrow();
                std::array::from_fn(|corner| source.corners[corner])
            };
            if let Some(candidate) = self.maxicode.supplied(image, &corners, deadline) {
                self.decode_maxicode_candidate(records, image, candidate, deadline);
                if self.stop_code == 2 { break; }
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    fn stage_databar_result(&self, records: &RecordPool, result: &DataBarDecoded) {
        assert!(crate::DataBarLayout::from_wire(result.info.header.layout)
            .is_some_and(|layout| layout.matches(self.databar_subtypes)),
            "ineligible DataBar fit reached staging");
        self.stage_observed_record(records, "GS1_DATABAR", result.text(), result.fit_error);
        let mut slot = self.record.get(records).borrow_mut();
        slot.votes = i64::from(result.votes);
        slot.scanlines = i64::from(result.scanlines);
        slot.clear_pdf417();
        slot.clear_aztec();
        slot.clear_maxicode();
        slot.databar.as_deref_mut().expect("missing enabled DataBar slot").copy_from(&result.info);
    }

    pub(crate) fn commit_source_databar(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        result: &DataBarDecoded, max_records: i64) {
        if !self.requested.has_databar() { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), &result.corners, &mut self.raw,
            image.width, image.height);
        self.stage_databar_result(records, result);
        self._commit_record(records);
    }

    pub(crate) fn decode_databar_candidates(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        source: &DataBarFrontend, first: usize, deadline: f64, max_records: i64) -> i64 {
        if !self.requested.has_databar() { return self.count; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self.stop_code = 0;
        for index in first..source.count() {
            if perf_counter() >= deadline { break; }
            if self.databar.decode(image, source.candidate(index), deadline) {
                self.commit_local_databar(records, image);
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    fn commit_local_databar(&mut self, records: &RecordPool, image: MatrixImage<'_>) {
        let result = self.databar.result().expect("unstaged DataBar result");
        barry_core__pd_body(self.fit_region.get(records), &result.corners, &mut self.raw,
            image.width, image.height);
        self.stage_databar_result(records, result);
        self._commit_record(records);
    }

    fn decode_databar_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, count: i64, deadline: f64) {
        if !self.requested.has_databar() { return; }
        for index in 0..count {
            if perf_counter() >= deadline || self.stop_code == 2 { break; }
            let corners = {
                let region = regions.get(records, index).borrow();
                std::array::from_fn(|corner| region.corners[corner])
            };
            if self.databar.supplied(image, &corners, deadline) {
                self.commit_local_databar(records, image);
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    /// Retire a complete attached actor result with the canonical spatial rule.
    pub(crate) fn commit_source_dotcode(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        corners: &[f64; 8], fit_error: f64, result: &crate::dotcode::Record, text: &str, max_records: i64) {
        if !self.requested.has_dotcode() { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), corners, &mut self.raw,
            image.width, image.height);
        self.stage_dotcode_result(records, result, text, fit_error);
        self._commit_record(records);
    }

    fn stage_dotcode_result(&self, records: &RecordPool, result: &crate::dotcode::Record,
        text: &str, fit_error: f64) {
        assert!(result.rows != 0, "unfinished DotCode result");
        self.stage_observed_record(records, "DOTCODE", if result.has_text { text } else { "" }, fit_error);
        let mut target = self.record.get(records).borrow_mut();
        target.clear_pdf417();
        target.clear_aztec();
        target.clear_maxicode();
        target.dotcode.as_deref_mut().expect("missing enabled DotCode slot").copy_from(result);
    }

    fn decode_dotcode_candidate(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: DotCodeCandidate, deadline: f64) {
        if self.dotcode.decode(image, candidate, deadline).is_some() {
            barry_core__pd_body(self.fit_region.get(records), &self.dotcode.corners, &mut self.raw,
                image.width, image.height);
            self.stage_dotcode_result(records, &self.dotcode.grid.result, &self.dotcode.text,
                candidate.fit_error);
            self._commit_record(records);
        }
    }

    /// Consume only the unseen fitted prefix in an unbound scan.
    pub(crate) fn decode_dotcode_candidates(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        source: &DotCodeFrontend, first: usize, deadline: f64, max_records: i64) -> i64 {
        if !self.requested.has_dotcode() { return self.count; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self.stop_code = 0;
        for index in first..source.count() {
            if perf_counter() >= deadline || self.stop_code == 2 { break; }
            self.decode_dotcode_candidate(records, image, source.candidate(index), deadline);
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    fn decode_dotcode_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, count: i64, deadline: f64) {
        if !self.requested.has_dotcode() { return; }
        for index in 0..count {
            if perf_counter() >= deadline || self.stop_code == 2 { break; }
            let corners = {
                let region = regions.get(records, index).borrow();
                std::array::from_fn(|corner| region.corners[corner])
            };
            if let Some(candidate) = self.dotcode.supplied(image, &corners, deadline) {
                self.decode_dotcode_candidate(records, image, candidate, deadline);
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    /// Retire only a fully parsed Han Xin result; geometry cannot substitute for payload.
    pub(crate) fn commit_source_han_xin(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: HanXinCandidate, result: &crate::hanxin::Record, text: &str, max_records: i64) {
        if !self.requested.has_han_xin() { return; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
            image.width, image.height);
        self.stage_han_xin_result(records, result, text, candidate.fit_error);
        self._commit_record(records);
    }

    fn stage_han_xin_result(&self, records: &RecordPool, result: &crate::hanxin::Record,
        text: &str, fit_error: f64) {
        assert!(result.symbol.is_some(), "unfinished Han Xin record");
        self.stage_observed_record(records, "HAN_XIN", text, fit_error);
        let mut target = self.record.get(records).borrow_mut();
        target.clear_pdf417();
        target.clear_aztec();
        target.clear_maxicode();
        target.han_xin.as_deref_mut().expect("missing enabled Han Xin slot").copy_from(result);
    }

    fn decode_han_xin_candidate(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        candidate: HanXinCandidate, deadline: f64) {
        if self.han_xin.decode(image, candidate, deadline).is_some() {
            barry_core__pd_body(self.fit_region.get(records), &candidate.corners, &mut self.raw,
                image.width, image.height);
            self.stage_han_xin_result(records, &self.han_xin.result, &self.han_xin.text,
                candidate.fit_error);
            self._commit_record(records);
        }
    }

    pub(crate) fn decode_han_xin_candidates(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        source: &HanXinFrontend, first: usize, deadline: f64, max_records: i64) -> i64 {
        if !self.requested.has_han_xin() { return self.count; }
        assert!((1..=128).contains(&max_records));
        self.record_limit = max_records;
        self.stop_code = 0;
        for index in first..source.count() {
            if perf_counter() >= deadline || self.stop_code == 2 { break; }
            self.decode_han_xin_candidate(records, image, source.candidate(index), deadline);
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    fn decode_han_xin_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, count: i64, deadline: f64) {
        if !self.requested.has_han_xin() { return; }
        for index in 0..count {
            if perf_counter() >= deadline || self.stop_code == 2 { break; }
            let corners = {
                let region = regions.get(records, index).borrow();
                std::array::from_fn(|corner| region.corners[corner])
            };
            if let Some(candidate) = self.han_xin.supplied(image, &corners, deadline) {
                self.decode_han_xin_candidate(records, image, candidate, deadline);
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    /// Copy accepted PDF417 bytes/metadata into the reusable staging record and
    /// clear other-family sentinels. This prepares, but does not commit, a result.
    fn stage_pdf417_result(&self, records: &RecordPool,
        metadata: &crate::pdf417::Pdf417Record, text: &str, fit_error: f64) {
            assert!(metadata.present, "unfinished PDF417 result");
            assert!(self.pdf417_subtypes.contains(metadata.variant.subtype()),
                "ineligible PDF417 variant reached staging");
            self.stage_observed_record(records, "PDF417", text, fit_error);
            let mut target = self.record.get(records).borrow_mut();
            target.clear_aztec();
            target.clear_maxicode();
            target.pdf417.as_deref_mut().expect("missing enabled PDF417 slot").copy_from(metadata);
    }

    fn stage_observed_record(&self, records: &RecordPool, symbology: &str,
        text: &str, fit_error: f64) {
            assert!(fit_error.is_finite() && fit_error >= 0.);
            let geometry = self.fit_region.get(records).borrow();
            let mut target = self.record.get(records).borrow_mut();
            target.clear_datamatrix();
            target.clear_databar();
            target.clear_dotcode();
            target.clear_han_xin();
            target.ean_upc_info = None;
            target.itf_info = None;
            target.qr_version = 0;
            target.qr_subtype = 0;
            target.qr_size = 0;
            target.qr_level = -1;
            target.qr_mask = -1;
            target.qr_corrected_codewords = 0;
            target.qr_fnc1 = 0;
            target.qr_application_indicator = -1;
            target.qr_sequence_index = -1;
            target.qr_sequence_count = 0;
            target.qr_sequence_parity = -1;
            target.text.clear();
            target.text.push_str(text);
            target.symbology.clear();
            target.symbology.push_str(symbology);
            target.left = geometry.left;
            target.top = geometry.top;
            target.right = geometry.right;
            target.bottom = geometry.bottom;
            target.corners[..8].copy_from_slice(&geometry.corners[..8]);
            target.votes = 1;
            target.scanlines = 0;
            target.fit_error = fit_error;
    }

    /// Decode newly source-fitted PDF candidates in order under the original
    /// deadline, retaining accepted partials and distinguishing not-found from
    /// deadline/work/capacity stops. Disabled stacked formats do no work.
    pub(crate) fn decode_pdf417_candidates(&mut self, records: &RecordPool,
        image: MatrixImage<'_>, candidates: &[Pdf417Candidate], deadline: f64,
        max_records: i64) -> i64 {
        if !self.requested.has_pdf417() { return self.count; }
        assert!((1..=128).contains(&max_records), "invalid PDF417 record limit");
        self.record_limit = max_records;
        self.stop_code = 0;
        for candidate in candidates {
            assert!(self.pdf417_subtypes.contains(candidate.variant.subtype()),
                "ineligible PDF417 fit reached sequential decoder");
            if perf_counter() >= deadline { self.stop_code = 1; break; }
            let status = self.pdf417.as_deref_mut().expect("missing enabled PDF417 decoder")
                .decode_candidate(image, candidate, deadline);
            match status {
                Pdf417Status::Accepted => {
                    self.commit_pdf417_result(records, image);
                    self._remember_source(&candidate.corners);
                    if self.stop_code == 2 { break; }
                }
                Pdf417Status::NotFound => {}
                Pdf417Status::Deadline => { self.stop_code = 1; break; }
                Pdf417Status::WorkLimit => { self.stop_code = 3; }
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
        self.count
    }

    /// Try supplied quadrilaterals through PDF417 source fitting and decoding.
    /// Exact remembered proposals are skipped; accepted results still pass the
    /// common conflict policy rather than counting geometry as success.
    fn decode_pdf417_regions(&mut self, records: &RecordPool, image: MatrixImage<'_>,
        regions: RegionSlots, region_count: i64, deadline: f64) {
        if !self.requested.has_pdf417() { return; }
        for index in 0..region_count {
            if perf_counter() >= deadline { self.stop_code = 1; break; }
            let corners = {
                let source = regions.get(records, index).borrow();
                std::array::from_fn(|corner| source.corners[corner])
            };
            if self._source_read(&corners) { continue; }
            let status = self.pdf417.as_deref_mut().expect("missing enabled PDF417 decoder")
                .decode_region(image, &corners, deadline);
            match status {
                Pdf417Status::Accepted => {
                    self.commit_pdf417_result(records, image);
                    self._remember_source(&corners);
                    if self.stop_code == 2 { break; }
                }
                Pdf417Status::NotFound => {}
                Pdf417Status::Deadline => { self.stop_code = 1; break; }
                Pdf417Status::WorkLimit => { self.stop_code = 3; }
            }
        }
        if perf_counter() >= deadline { self.stop_code = 1; }
        self.complete = self.stop_code == 0;
    }

    /// Test exact equality of eight image-pixel coordinates against the live
    /// remembered-source prefix; requires an eight-element input slice.
    pub fn _source_read(&self, corners: &[f64]) -> bool {
        for i in 0_i64..self.source_read_count {
            let mut equal: bool = true;
            for j in 0_i64..8_i64 {
                if to_f64(&(to_f64(&(self.source_corners[crate::numeric::checked_scratch_index((i * 8_i64) + j)])))) != to_f64(&(corners[crate::numeric::checked_scratch_index(j)])) {
                    equal = false;
                    break;
                }
            }
            if equal {
                return true;
            }
        }
        return false;
    }

    /// Remember one unique eight-coordinate proposal unless all 128 entries are
    /// occupied. The fixed bank never grows and does not dedup by payload text.
    pub fn _remember_source(&mut self, corners: &[f64]) {
        if (self.source_read_count == 128_i64) || {  self._source_read(&*corners) } {
            return;
        }
        for i in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index((self.source_read_count * 8_i64) + i); self.source_corners[__barry_index] = __barry_value; };
        }
        self.source_read_count += 1_i64;
    }

    /// Estimate a direction from source gradient moments, reusing exact-corner
    /// moments for ordinary regions and denser sampling for recovery.
    /// False means unavailable/expired evidence, not a negative payload decode.
    pub(crate) fn _direction(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, q: &[f64], recovery: bool, deadline: f64, remember: bool) -> bool {
        { let __barry_value = false; self.has_direction = __barry_value; };
        { let __barry_value = 0.0_f64; self.coherence = __barry_value; };
        if (width < 3_i64) || (height < 3_i64) || (perf_counter() >= deadline) {
            return false;
        }
        let mut cached: bool = false;
        let _j: i64;
        if !recovery {
            for i in 0_i64..self.direction_cache_count {
                let mut equal: bool = true;
                for j in 0_i64..8_i64 {
                    if to_f64(&(to_f64(&(self.direction_cache[crate::numeric::checked_scratch_index((i * 11_i64) + j)])))) != to_f64(&(q[crate::numeric::checked_scratch_index(j)])) {
                        equal = false;
                        break;
                    }
                }
                if equal {
                    for j in 0_i64..3_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.direction_cache[crate::numeric::checked_scratch_index(((i * 11_i64) + 8_i64) + j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.moments[__barry_index] = __barry_value; };
                    }
                    cached = true;
                    break;
                }
            }
        }
        if cached && (perf_counter() >= deadline) {
            return false;
        }
        if !cached {
            let mut rows: i64 = 24_i64;
            let mut columns: i64 = 40_i64;
            if recovery {
                rows = 128_i64;
                columns = 256_i64;
            }
            if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = rows; let __barry_arg_6 = columns; let __barry_arg_7 = recovery; let __barry_arg_9 = deadline; self.numerics.source_moments(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*q, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut self.moments, __barry_arg_9) } {
                return false;
            }
            if (!recovery) && remember && (self.direction_cache_count < 128_i64) {
                for j in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(q[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index((self.direction_cache_count * 11_i64) + j); self.direction_cache[__barry_index] = __barry_value; };
                }
                for j in 0_i64..3_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index(((self.direction_cache_count * 11_i64) + 8_i64) + j); self.direction_cache[__barry_index] = __barry_value; };
                }
                self.direction_cache_count += 1_i64;
            }
        }
        let xx: f64 = to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(0_i64)]))));
        let xy: f64 = to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(1_i64)]))));
        let yy: f64 = to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(2_i64)]))));
        if (xx + yy) >= 1000.0_f64 {
            { let __barry_value = (f64_hypot(xx - yy, 2.0_f64 * xy) as f64) / ((xx + yy) as f64); self.coherence = __barry_value; };
            if (self.coherence > 0.0_f64) && (recovery || (self.coherence >= 0.18_f64)) {
                { let __barry_value = true; self.has_direction = __barry_value; };
                { let __barry_value = 0.5_f64 * f64_atan2(2.0_f64 * xy, xx - yy); self.direction = __barry_value; };
            }
        }
        return true;
    }

    /// Reorder four image-pixel corners to the preferred across-bar axis and
    /// consistent dominant-axis sign, using direction advice when available.
    pub fn _orient(&mut self, q: &[f64]) {
        let mut ax: f64 = ((to_f64(&(q[crate::numeric::checked_scratch_index(2_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index(4_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(0_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(6_i64)]));
        let mut ay: f64 = ((to_f64(&(q[crate::numeric::checked_scratch_index(3_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index(5_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(1_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(7_i64)]));
        let bx: f64 = ((to_f64(&(q[crate::numeric::checked_scratch_index(4_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index(6_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(0_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(2_i64)]));
        let by: f64 = ((to_f64(&(q[crate::numeric::checked_scratch_index(5_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index(7_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(1_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(3_i64)]));
        let mut swap: bool = f64_hypot(bx, by) > f64_hypot(ax, ay);
        if self.has_direction {
            let nx: f64 = cos(self.direction);
            let ny: f64 = sin(self.direction);
            swap = (((((bx * nx) + (by * ny))).abs() as f64) / (f64_hypot(bx, by) as f64)) > (((((ax * nx) + (ay * ny))).abs() as f64) / (f64_hypot(ax, ay) as f64));
        }
        let mut shift: i64 = 0_i64;
        if swap {
            shift = 1_i64;
        }
        ax = ((to_f64(&(q[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = shift + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = shift + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(shift * 2_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = shift + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64)]));
        ay = ((to_f64(&(q[crate::numeric::checked_scratch_index((({ let __barry_left: i64 = shift + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64) + 1_i64)])) + to_f64(&(q[crate::numeric::checked_scratch_index((({ let __barry_left: i64 = shift + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64) + 1_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index((shift * 2_i64) + 1_i64)]))) - to_f64(&(q[crate::numeric::checked_scratch_index((({ let __barry_left: i64 = shift + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64) + 1_i64)]));
        if (((ax).abs() >= (ay).abs()) && (ax < 0.0_f64)) || (((ax).abs() < (ay).abs()) && (ay < 0.0_f64)) {
            shift = { let __barry_left: i64 = shift + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        }
        for i in 0_i64..4_i64 {
            { let __barry_value = to_f64(&(q[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = shift + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64)])); let __barry_index = crate::numeric::checked_scratch_index(i * 2_i64); self.quad[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(q[crate::numeric::checked_scratch_index((({ let __barry_left: i64 = shift + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64); self.quad[__barry_index] = __barry_value; };
        }
    }

    /// Sample a rotated ray at a body fraction into fixed profile/valid banks.
    /// Fractions interpolate the side edges, angle is radians, and public
    /// pixel-center origins lose `0.5` only at the sampler boundary.
    pub(crate) fn _sample(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, fraction: f64, angle: f64, deadline: f64) -> bool {
        { let __barry_value = false; self.binary_miss_eligible = __barry_value; };
        let x0: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
        let y0: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
        let x1: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)]))));
        let y1: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)]))));
        let x2: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)]))));
        let y2: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)]))));
        let x3: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))));
        let y3: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))));
        let lx: f64 = x0 + (fraction * (x3 - x0));
        let ly: f64 = y0 + (fraction * (y3 - y0));
        let rx: f64 = x1 + (fraction * (x2 - x1));
        let ry: f64 = y1 + (fraction * (y2 - y1));
        let mut ax: f64 = (((x1 + x2) - x0) - x3) * 0.5_f64;
        let mut ay: f64 = (((y1 + y2) - y0) - y3) * 0.5_f64;
        let rotated: f64 = (ax * cos(angle)) - (ay * sin(angle));
        ay = (ax * sin(angle)) + (ay * cos(angle));
        ax = rotated;
        { let __barry_value = ax; self.axis_x = __barry_value; };
        { let __barry_value = ay; self.axis_y = __barry_value; };
        { let __barry_value = maximum(512_i64, minimum(2048_i64, to_i64(&(ceil(f64_hypot(ax, ay) * 3.0_f64))))); self.sample_count = __barry_value; };
        { let __barry_value = ((lx + rx) * 0.5_f64) - ax; self.origin_x = __barry_value; };
        { let __barry_value = ((ly + ry) * 0.5_f64) - ay; self.origin_y = __barry_value; };
        { let __barry_value = (((((lx + rx) * 0.5_f64) + ax) - self.origin_x) as f64) / (to_f64(&((self.sample_count - 1_i64))) as f64); self.delta_x = __barry_value; };
        { let __barry_value = (((((ly + ry) * 0.5_f64) + ay) - self.origin_y) as f64) / (to_f64(&((self.sample_count - 1_i64))) as f64); self.delta_y = __barry_value; };
        { let __barry_value = self.origin_x - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.sample_origins[__barry_index] = __barry_value; };
        { let __barry_value = self.origin_y - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.sample_origins[__barry_index] = __barry_value; };
        { let __barry_value = self.delta_x; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.sample_deltas[__barry_index] = __barry_value; };
        { let __barry_value = self.delta_y; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.sample_deltas[__barry_index] = __barry_value; };
        { let __barry_value = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_6 = 1_i64; let __barry_arg_7 = self.sample_count; let __barry_arg_10 = deadline; self.numerics.sample_rows(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.sample_origins, &self.sample_deltas, __barry_arg_6, __barry_arg_7, &mut self.profile, &mut self.valid, __barry_arg_10) }; self.binary_miss_eligible = __barry_value; };
        return self.binary_miss_eligible;
    }

    /// Parameter interval of the actual bilinear source rectangle on this
    /// ray. Public geometry is pixel-centred; sample_rows consumes origin-.5.
    fn _source_line_interval(&self, width: i64, height: i64) -> (f64, f64) {
        let mut first = f64::NEG_INFINITY;
        let mut last = f64::INFINITY;
        for (origin, delta, bound) in [
            (self.origin_x - 0.5, self.delta_x, (width - 1) as f64),
            (self.origin_y - 0.5, self.delta_y, (height - 1) as f64),
        ] {
            if !origin.is_finite() || !delta.is_finite() || bound < 0.0 {
                return (1.0, 0.0);
            }
            if delta == 0.0 {
                if origin < 0.0 || origin > bound {
                    return (1.0, 0.0);
                }
            } else {
                let a = -origin / delta;
                let b = (bound - origin) / delta;
                first = first.max(a.min(b));
                last = last.min(a.max(b));
            }
        }
        (first, last)
    }

    /// One bounded acquisition, not another public scan. Retain all previously
    /// observed bodies, the exact source ray and its sample density. If the
    /// 2048-element arena has no room, ambiguity remains a rejection.
    fn _extend_line_context(
        &mut self, pixels: BarryGray, width: i64, height: i64, stride: i64,
        sides: u8, deadline: f64,
    ) -> bool {
        if perf_counter() >= deadline {
            return false;
        }
        let (first, last) = self._source_line_interval(width, height);
        if first > last {
            return false;
        }
        let capacity = 2048 - self.sample_count;
        let need_left = if sides & 1 != 0 { (-first).ceil().max(0.0) as i64 } else { 0 };
        let need_right = if sides & 2 != 0 {
            (last - (self.sample_count - 1) as f64).ceil().max(0.0) as i64
        } else { 0 };
        let mut left = need_left.min(if need_right > 0 { capacity / 2 } else { capacity });
        let right = need_right.min(capacity - left);
        left = need_left.min(capacity - right);
        if left + right == 0 {
            return false;
        }
        self.origin_x -= left as f64 * self.delta_x;
        self.origin_y -= left as f64 * self.delta_y;
        self.sample_count += left + right;
        self.sample_origins[0] = self.origin_x - 0.5;
        self.sample_origins[1] = self.origin_y - 0.5;
        self.sample_deltas[0] = self.delta_x;
        self.sample_deltas[1] = self.delta_y;
        self.numerics.sample_rows(pixels, width, height, stride,
            &self.sample_origins, &self.sample_deltas, 1, self.sample_count,
            &mut self.profile, &mut self.valid, deadline)
    }

    /// Reinterpret an otherwise empty ray with ITF-only contrast correction.
    /// A three-tap correction or a bounded motion kernel uses the original
    /// samples and the same physical ray; neither supplies a separate vote.
    fn _line_itf_contrast(
        &mut self, records: &RecordPool, start: i64, stop: i64, nominal_count: i64,
        source_first: f64, source_last: f64, deadline: f64,
    ) -> bool {
        if stop - start < 16 {
            return true;
        }
        let step = self.delta_x.hypot(self.delta_y);
        let radius = (1.2 / step).round().clamp(1.0, 6.0) as usize;
        let span = start as usize..stop as usize;
        let motion = if self.has_direction && self.itf.subtypes.contains(ItfSubtype::Iata2Of5) {
            crate::linear::iata_motion::admit(&self.profile[span.clone()], step)
        } else {
            None
        };
        if motion.is_some() {
            // The stripe-height arena is idle during ray matching. Keep an
            // original profile there only when it can feed a motion kernel.
            self.stripe_height.values[span.clone()].copy_from_slice(&self.profile[span.clone()]);
        }
        let profile = &mut self.profile[start as usize..stop as usize];
        let last = profile[profile.len() - 1];
        let mut left = [profile[0]; 6];
        // Keep the few left samples needed by the three-tap correction.
        for i in 0..profile.len() {
            let sample = profile[i];
            let previous = left[i % radius];
            left[i % radius] = sample;
            let next = profile.get(i + radius).copied().unwrap_or(last);
            profile[i] = 2.2 * sample - 0.6 * (previous + next);
        }

        let requested = self.numerics.requested;
        self.numerics.set_symbologies(SymbologySet::EMPTY.with(Symbology::Itf),
            self.retail.subtypes, self.itf);
        let mut complete = true;
        for pass in 0..2 {
            if pass != 0 {
                let Some(width) = motion else { break; };
                if !crate::linear::iata_motion::compensate(&self.stripe_height.values[span.clone()],
                    &mut self.profile[span.clone()], width, deadline)
                {
                    complete = false;
                    break;
                }
            }
            complete = self.numerics.run_evidence(records, &self.profile, self.sample_count,
                nominal_count, start, stop, self.run_inputs, deadline);
            if !complete { break; }
            self.numerics.begin_patterns(records, self.run_inputs, deadline);
            complete = self.numerics.await_patterns(records, FAMILY_ITF);
            self._consume_patterns(records, FAMILY_ITF, start, nominal_count,
                source_first, source_last, deadline);
            self.numerics.end_patterns(records, true);
            if !complete || !self.line_kind.is_empty() { break; }
        }
        self.numerics.set_symbologies(requested, self.retail.subtypes, self.itf);
        complete
    }

    /// Decode one physical ray across enabled threshold/direction families.
    ///
    /// A complete exact-ray miss may be memoized. Ambiguous ITF quiet context may
    /// trigger one same-density extension, never another public scan. Every wave
    /// drains before resampling so workers cannot read overwritten evidence.
    pub(crate) fn _line(
        &mut self, records: &RecordPool, pixels: BarryGray,
        width: i64, height: i64, stride: i64, deadline: f64,
    ) -> bool {
        self.line_text.clear();
        self.line_kind.clear();
        self.line_terminal = None;
        self.line_inverted = false;
        self.line_error = 1e30;
        if !self.requested.has_linear() { return false; }
        let eligible = self.binary_miss_eligible && self.requested == self.numerics.requested;
        self.binary_miss_eligible = false;
        if eligible {
            if perf_counter() >= deadline {
                return false;
            }
            for i in 0..self.binary_miss_count {
                let base = (i * 5) as usize;
                if self.binary_miss_cache[base] == self.origin_x
                    && self.binary_miss_cache[base + 1] == self.origin_y
                    && self.binary_miss_cache[base + 2] == self.delta_x
                    && self.binary_miss_cache[base + 3] == self.delta_y
                    && self.binary_miss_cache[base + 4] == self.sample_count as f64
                {
                    return false;
                }
            }
        }
        // Context is additional source evidence, not a change in density or
        // learned body-size/threshold-window policy.
        let nominal_count = self.sample_count;
        let mut complete = true;
        for acquisition in 0..2 {
            let mut start = 0;
            let mut stop = self.sample_count;
            while start < stop && self.valid[start as usize] == 0 {
                start += 1;
            }
            while stop > start && self.valid[(stop - 1) as usize] == 0 {
                stop -= 1;
            }
            if stop - start < 2 {
                return false;
            }
            if !self.numerics.run_evidence(records, &self.profile,
                self.sample_count, nominal_count, start, stop, self.run_inputs, deadline)
            {
                return false;
            }
            let (source_first, source_last) = self._source_line_interval(width, height);
            self.numerics.begin_patterns(records, self.run_inputs, deadline);
            let mut context_sides = 0;
            for family in [0, 1, 3, 2, 4] {
                let family_complete = self.numerics.await_patterns(records, family);
                context_sides |= self._consume_patterns(records, family, start,
                    nominal_count, source_first, source_last, deadline);
                if !self.line_kind.is_empty() {
                    break;
                }
                if !family_complete || perf_counter() >= deadline {
                    complete = false;
                    break;
                }
            }
            // Drain before resampling or overwriting any row/result storage.
            self.numerics.end_patterns(records, true);
            if !self.line_kind.is_empty() || !complete {
                break;
            }
            if acquisition == 0 && context_sides != 0
                && self._extend_line_context(pixels.clone(), width, height, stride,
                    context_sides, deadline)
            {
                continue;
            }
            if self.numerics.requested.contains(Symbology::Itf) && perf_counter() < deadline {
                complete = self._line_itf_contrast(records, start, stop, nominal_count,
                    source_first, source_last, deadline);
            }
            break;
        }
        if eligible && complete && self.line_kind.is_empty()
            && self.binary_miss_count < 128 && perf_counter() < deadline
        {
            let base = (self.binary_miss_count * 5) as usize;
            self.binary_miss_cache[base] = self.origin_x;
            self.binary_miss_cache[base + 1] = self.origin_y;
            self.binary_miss_cache[base + 2] = self.delta_x;
            self.binary_miss_cache[base + 3] = self.delta_y;
            self.binary_miss_cache[base + 4] = self.sample_count as f64;
            self.binary_miss_count += 1;
        }
        !self.line_kind.is_empty()
    }

    /// Revalidate accepted and rejected ITF extents against directed original
    /// image quiet. Return physical left/right context requirements.
    fn _source_itf_pattern(
        &mut self, records: &RecordPool, task: i64, start: i64,
        source_first: f64, source_last: f64, deadline: f64,
    ) -> u8 {
        let mut result = self.numerics.wave.results.get(records, task).borrow_mut();
        if !result.complete || (!result.accepted && result.rejected.as_slice().is_empty()) {
            return 0;
        }
        let input = self.run_inputs.get(records, (task % 10) / 2).borrow();
        let reverse = task % 2 == 1;
        let count = input.count;
        let last_sample = start as f64 + input.edges[count as usize];
        // Adjacent valid samples may lie less than one sample inside the
        // rectangle. An arbitrary in-image profile endpoint may not qualify.
        let left_boundary = start as f64 >= source_first
            && (start as f64) - source_first < 1.0;
        let right_boundary = last_sample <= source_last
            && source_last - last_sample < 1.0;
        let directed = if reverse { &input.reverse_runs } else { &input.runs };
        let (first, last) = if reverse { (right_boundary, left_boundary) }
            else { (left_boundary, right_boundary) };
        let quiet = |a, b| ITFDecoder::quiet_ambiguity(directed, a, b,
            first && a == 1, last && b == count - 2);
        let mut ambiguous = if result.accepted { quiet(result.start_run, result.end_run) } else { 0 };
        for &(a, b) in result.rejected.as_slice() {
            ambiguous |= quiet(i64::from(a), i64::from(b));
        }
        if ambiguous == 0 && !result.rejected.ambiguous_grammar {
            self._retain_rejected_itf_rays(&result.rejected, &input, reverse, start);
            return 0;
        }
        let mut context = 0;
        if (ambiguous & if reverse { 2 } else { 1 }) != 0 && !left_boundary {
            context |= 1;
        }
        if (ambiguous & if reverse { 1 } else { 2 }) != 0 && !right_boundary {
            context |= 2;
        }
        let decoder = &mut self.numerics.pattern_lane.itf;
        let first_black = if reverse {
            input.first_black != (count % 2 == 0)
        } else { input.first_black };
        result.accepted = decoder.decode_source_runs(directed, count, first_black, first, last, deadline);
        result.rejected = decoder.rejected;
        if deadline.is_finite() && perf_counter() >= deadline {
            result.complete = false;
            return context;
        }
        result.text.clone_from(&decoder.text);
        result.symbology.clone_from(&decoder.symbology);
        result.start_run = decoder.start_run;
        result.end_run = decoder.end_run;
        result.error = decoder.error;
        result.module_count = decoder.total_modules;
        self._retain_rejected_itf_rays(&result.rejected, &input, reverse, start);
        context
    }

    /// Normalize completed family outputs onto the same physical sample axis,
    /// reject invalid/too-short spans, then choose minimum residual with stable
    /// first-result ties. Enclosing ITF bodies suppress contained interpretations
    /// before ranking; return any additional source-context side requirements.
    pub(crate) fn _consume_patterns(
        &mut self, records: &RecordPool, family: i64, start: i64,
        nominal_count: i64, source_first: f64, source_last: f64, deadline: f64,
    ) -> u8 {
        // Normalize every admitted result to the same physical sample axis
        // before choosing among threshold/direction interpretations.
        let mut eligible = [false; 10];
        let mut starts = [0.0; 10];
        let mut ends = [0.0; 10];
        let mut context_sides = 0;
        for task in (family * 10_i64)..((family * 10_i64) + 10_i64) {
            if family == FAMILY_ITF {
                context_sides |= self._source_itf_pattern(records, task, start,
                    source_first, source_last, deadline);
            }
            let result: &RefCell<DecodeRunResult> = self.numerics.wave.results.get(records, task);
            if !result.borrow().complete {
                break;
            }
            if !result.borrow().accepted {
                continue;
            }
            let row: &RefCell<DecodeRunInput> = self.run_inputs.get(records, { let __barry_left: i64 = { let __barry_left: i64 = task; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
            let run_count: i64 = row.borrow().count;
            let admitted = result.borrow();
            if (admitted.symbology == "UPC_E" || admitted.symbology == "EAN_8") && admitted.error > 0.055_f64 {
                continue;
            }
            let mut a_run: i64 = admitted.start_run;
            let mut b_run: i64 = admitted.end_run;
            if ({ let __barry_left: i64 = task; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 {
                a_run = (run_count - 1_i64) - admitted.end_run;
                b_run = (run_count - 1_i64) - admitted.start_run;
            }
            let a: f64 = to_f64(&(row.borrow().edges[crate::numeric::checked_scratch_index(a_run)]));
            let b: f64 = to_f64(&(row.borrow().edges[crate::numeric::checked_scratch_index(b_run + 1_i64)]));
            if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(start + barry_core__cnn_round(a))])))) == 0_i64) || (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(start + barry_core__cnn_round(b))])))) == 0_i64) {
                continue;
            }
            if (b - a) < (0.275_f64 * (nominal_count - 1) as f64) {
                continue;
            }
            let index = (task - family * 10_i64) as usize;
            eligible[index] = true;
            starts[index] = to_f64(&(start)) + a;
            ends[index] = to_f64(&(start)) + b;
        }
        for index in 0..10 {
            if !eligible[index] {
                continue;
            }
            let result = self.numerics.wave.results.get(records, family * 10_i64 + index as i64).borrow();
            if family == FAMILY_ITF {
                // A complete enclosing guard/body/quiet interpretation is
                // stronger evidence than an internal prefix or suffix with a
                // lower residual. Remove contained interpretations before
                // residual ranking, so a third result cannot revive one by
                // changing commit order. Equal, disjoint and crossing spans
                // retain the ordinary residual and first-result tie rules.
                let mut contained = false;
                for other in 0..10 {
                    if !eligible[other] {
                        continue;
                    }
                    if starts[other] <= starts[index] && ends[other] >= ends[index]
                        && (starts[other] < starts[index] || ends[other] > ends[index])
                    {
                        contained = true;
                        break;
                    }
                }
                if contained || self._inside_rejected_itf(records, starts[index] - start as f64,
                    ends[index] - start as f64)
                {
                    continue;
                }
            }
            if (self.line_inverted && !result.inverted)
                || (self.line_inverted == result.inverted && result.error < self.line_error)
                || self.line_kind.is_empty()
            {
                self.line_inverted = result.inverted;
                self.line_text.clone_from(&result.text);
                self.line_kind.clone_from(&result.symbology);
                self.line_error = result.error;
                self.line_a = starts[index];
                self.line_b = ends[index];
                if family == FAMILY_EAN_UPC && self.retail.supplement != SupplementPolicy::Ignore {
                    let reverse = index % 2 == 1;
                    let guard_runs = if result.symbology == "UPC_E" { 6 } else { 3 };
                    let row = self.run_inputs.get(records, (index / 2) as i64).borrow();
                    let end = result.end_run as usize + 1;
                    let length = if reverse {
                        let low = row.count as usize - end;
                        row.edges[low + guard_runs] - row.edges[low]
                    } else {
                        row.edges[end] - row.edges[end - guard_runs]
                    };
                    self._retain_terminal(reverse, length / guard_runs as f64);
                }
            }
        }
        context_sides
    }

    fn _retain_rejected_itf_rays(&mut self, spans: &ItfRejectedSpans,
        row: &DecodeRunInput, reverse: bool, start: i64)
    {
        if spans.as_slice().is_empty() || self.itf_rejected_count == self.itf_rejected_rays.len() {
            return;
        }
        let step = f64_hypot(self.delta_x, self.delta_y);
        if step <= 0.0 { return; }
        let unit = [self.delta_x / step, self.delta_y / step];
        for &(a, b) in spans.as_slice() {
            let (a, b) = if reverse { (row.count - 1 - i64::from(b), row.count - i64::from(a)) }
                else { (i64::from(a), i64::from(b) + 1) };
            let at = start as f64 + row.edges[a as usize];
            let origin = [self.origin_x + self.delta_x * at, self.origin_y + self.delta_y * at];
            let length = (row.edges[b as usize] - row.edges[a as usize]) * step;
            // Threshold variants of the same physical ray contribute one
            // extent. Keep genuinely separate rays and later independent bodies.
            if self.itf_rejected_rays[..self.itf_rejected_count].iter().any(|ray|
                (ray.origin[0] - origin[0]).abs() < 1.0 && (ray.origin[1] - origin[1]).abs() < 1.0
                    && (ray.length - length).abs() < 1.0
                    && (ray.unit[0] - unit[0]).abs() * length < 1.0
                    && (ray.unit[1] - unit[1]).abs() * length < 1.0)
            {
                continue;
            }
            self.itf_rejected_rays[self.itf_rejected_count] = RejectedItfRay { origin, unit, length };
            self.itf_rejected_count += 1;
            if self.itf_rejected_count == self.itf_rejected_rays.len() { break; }
        }
    }

    /// A filtered body counts as source evidence, never as a read or vote.
    /// Threshold interpolation can move each crossing by a fraction of a
    /// sample: allow one sample at each boundary for the same physical extent.
    fn _inside_rejected_itf(&self, records: &RecordPool, first: f64, last: f64) -> bool {
        for index in 0..10_i64 {
            let candidate = self.numerics.wave.results.get(records, FAMILY_ITF * 10 + index).borrow();
            if !candidate.complete || candidate.rejected.as_slice().is_empty() { continue; }
            let row = self.run_inputs.get(records, index / 2).borrow();
            for &(a, b) in candidate.rejected.as_slice() {
                let (a, b) = if index % 2 == 0 { (i64::from(a), i64::from(b)) }
                    else { (row.count - 1 - i64::from(b), row.count - 1 - i64::from(a)) };
                if row.edges[a as usize] - 1.0 <= first && row.edges[b as usize + 1] + 1.0 >= last {
                    return true;
                }
            }
        }
        false
    }

    fn _retain_terminal(&mut self, reverse: bool, pitch: f64) {
        let coordinate = if reverse { self.line_a } else { self.line_b };
        let directed_pitch = if reverse { -pitch } else { pitch };
        self.line_terminal = Some(Terminal {
            end: [self.origin_x + self.delta_x * coordinate, self.origin_y + self.delta_y * coordinate],
            outward: [self.delta_x * directed_pitch, self.delta_y * directed_pitch],
        });
    }

    /// Regress matching guard endpoints against sampling fractions, then
    /// intersect the independent sides with the proposal's top/bottom edges.
    /// The result can seed source tracking without authorizing learned height.
    fn _fallback_fit(&mut self, records: &RecordPool, successes: i64, count: i64, text: &str, kind: &str, mean: f64, width: i64, height: i64) -> bool {
        let mut denominator: f64 = 0.0_f64;
        let mut centered: f64;
        let _i: i64;
        let mut support_fraction: f64;
        for i in 0_i64..successes {
            if (self.texts[crate::numeric::checked_scratch_index(i)] == text) && (self.kinds[crate::numeric::checked_scratch_index(i)] == kind) {
                support_fraction = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(i * 6_i64)]))));
                centered = support_fraction - mean;
                denominator += centered * centered;
            }
        }
        if denominator == 0.0_f64 {
            return false;
        }
        for side in 0_i64..2_i64 {
            let mut cx: f64 = 0.0_f64;
            let mut cy: f64 = 0.0_f64;
            let mut sx: f64 = 0.0_f64;
            let mut sy: f64 = 0.0_f64;
            for i in 0_i64..successes {
                if (self.texts[crate::numeric::checked_scratch_index(i)] == text) && (self.kinds[crate::numeric::checked_scratch_index(i)] == kind) {
                    support_fraction = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(i * 6_i64)]))));
                    centered = support_fraction - mean;
                    let x: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 1_i64) + (side * 2_i64))]))));
                    let y: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 2_i64) + (side * 2_i64))]))));
                    cx += x;
                    cy += y;
                    sx += centered * x;
                    sy += centered * y;
                }
            }
            cx /= to_f64(&(count));
            cy /= to_f64(&(count));
            sx /= denominator;
            sy /= denominator;
            for bottom in 0_i64..2_i64 {
                let mut a_index: i64 = 0_i64;
                let mut b_index: i64 = 2_i64;
                let mut corner: i64 = side;
                if bottom != 0_i64 {
                    a_index = 6_i64;
                    b_index = 4_i64;
                    corner = 3_i64 - side;
                }
                let edge_ax: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(a_index)]))));
                let edge_ay: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(a_index + 1_i64)]))));
                let dx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(b_index)])))) - edge_ax;
                let dy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(b_index + 1_i64)])))) - edge_ay;
                let cross: f64 = (sx * dy) - (sy * dx);
                if (cross).abs() < 1e-09_f64 {
                    return false;
                }
                let delta_x: f64 = edge_ax - cx;
                let delta_y: f64 = edge_ay - cy;
                let f: f64 = (((delta_x * dy) - (delta_y * dx)) as f64) / (cross as f64);
                let fit_x: f64 = cx + (f * sx);
                let fit_y: f64 = cy + (f * sy);
                { let __barry_value = fit_x; let __barry_index = crate::numeric::checked_scratch_index(corner * 2_i64); self.body_a.get(records).borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = fit_y; let __barry_index = crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64); self.body_a.get(records).borrow_mut().corners[__barry_index] = __barry_value; };
                { let __barry_value = (fit_x as f64) / (320.0_f64 as f64); let __barry_index = crate::numeric::checked_scratch_index(corner * 2_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = (fit_y as f64) / (320.0_f64 as f64); let __barry_index = crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64); self.raw[__barry_index] = __barry_value; };
            }
        }
        return { let __barry_arg_0 = self.fit_region.get(records); let __barry_arg_2 = 1.0_f64; let __barry_arg_3 = 1.0_f64; let __barry_arg_4 = 0.0_f64; let __barry_arg_5 = 0.0_f64; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = false; barry_core__cnn_finalize(__barry_arg_0, &self.raw, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) };
    }

    /// Expand observed stripe side edges to enclose agreeing guard endpoints,
    /// then revalidate all edges with the existing two-pixel tolerance.
    /// Reject nonfinite/degenerate intersections rather than publishing bad quads.
    fn _enclose_observed_guards(&mut self, successes: i64, text: &str, kind: &str, first: i64, width: i64, height: i64) -> bool {
        let second: i64 = { let __barry_left: i64 = first + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let third: i64 = { let __barry_left: i64 = first + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let fourth: i64 = { let __barry_left: i64 = first + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let top_x: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(second * 2_i64)])))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(first * 2_i64)]))));
        let top_y: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((second * 2_i64) + 1_i64)])))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))));
        let bottom_x: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(third * 2_i64)])))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(fourth * 2_i64)]))));
        let bottom_y: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((third * 2_i64) + 1_i64)])))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((fourth * 2_i64) + 1_i64)]))));
        let mut adjusted: bool = false;
        let mut dx: f64;
        let mut dy: f64;
        let mut edge_index: i64;
        let mut edge_x: f64;
        let mut edge_y: f64;
        let _i: i64;
        let mut next_index: i64;
        let mut origin_x: f64;
        let mut origin_y: f64;
        let _side: i64;
        for edge_offset in 0_i64..2_i64 {
            edge_index = { let __barry_left: i64 = (first + 1_i64) + (2_i64 * edge_offset); let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            next_index = { let __barry_left: i64 = edge_index + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            origin_x = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(edge_index * 2_i64)]))));
            origin_y = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((edge_index * 2_i64) + 1_i64)]))));
            edge_x = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(next_index * 2_i64)])))) - origin_x;
            edge_y = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((next_index * 2_i64) + 1_i64)])))) - origin_y;
            let mut minimum: f64 = 0.0_f64;
            for i in 0_i64..successes {
                if (self.texts[crate::numeric::checked_scratch_index(i)] == text) && (self.kinds[crate::numeric::checked_scratch_index(i)] == kind) {
                    for side in 0_i64..2_i64 {
                        dx = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 1_i64) + (side * 2_i64))])))) - origin_x;
                        dy = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 2_i64) + (side * 2_i64))])))) - origin_y;
                        minimum = crate::numeric::minimum(minimum, (edge_x * dy) - (edge_y * dx));
                    }
                }
            }
            if !f64_isfinite(minimum) {
                return false;
            }
            if minimum >= ((-2.0_f64) * f64_hypot(edge_x, edge_y)) {
                continue;
            }
            adjusted = true;
            for vertex in 0_i64..2_i64 {
                let mut corner: i64 = edge_index;
                if vertex != 0_i64 {
                    corner = next_index;
                }
                let relative: i64 = { let __barry_left: i64 = (corner - first) + 4_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                let mut axis_x: f64 = top_x;
                let mut axis_y: f64 = top_y;
                if relative >= 2_i64 {
                    axis_x = bottom_x;
                    axis_y = bottom_y;
                }
                let denominator: f64 = (edge_x * axis_y) - (edge_y * axis_x);
                if (!f64_isfinite(denominator)) || ((denominator).abs() < 1e-09_f64) {
                    return false;
                }
                let distance: f64 = (minimum as f64) / (denominator as f64);
                let x: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(corner * 2_i64)])))) + (distance * axis_x);
                let y: f64 = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64)])))) + (distance * axis_y);
                if (!f64_isfinite(x)) || (!f64_isfinite(y)) {
                    return false;
                }
                { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(corner * 2_i64); self.stripe_height.corners[__barry_index] = __barry_value; };
                { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index((corner * 2_i64) + 1_i64); self.stripe_height.corners[__barry_index] = __barry_value; };
            }
        }
        if adjusted {
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.stripe_height.fitted[__barry_index] = __barry_value; };
            }
            if !self.stripe_height._finish(width, height) {
                return false;
            }
        }
        for edge_index in 0_i64..4_i64 {
            next_index = { let __barry_left: i64 = edge_index + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            origin_x = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(edge_index * 2_i64)]))));
            origin_y = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((edge_index * 2_i64) + 1_i64)]))));
            edge_x = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(next_index * 2_i64)])))) - origin_x;
            edge_y = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index((next_index * 2_i64) + 1_i64)])))) - origin_y;
            let tolerance: f64 = (-2.0_f64) * f64_hypot(edge_x, edge_y);
            for i in 0_i64..successes {
                if (self.texts[crate::numeric::checked_scratch_index(i)] == text) && (self.kinds[crate::numeric::checked_scratch_index(i)] == kind) {
                    for side in 0_i64..2_i64 {
                        dx = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 1_i64) + (side * 2_i64))])))) - origin_x;
                        dy = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(((i * 6_i64) + 2_i64) + (side * 2_i64))])))) - origin_y;
                        let cross: f64 = (edge_x * dy) - (edge_y * dx);
                        if (!f64_isfinite(cross)) || (cross < tolerance) {
                            return false;
                        }
                    }
                }
            }
        }
        return true;
    }

    /// Fit the winning text/format's agreeing physical lines into a staged record.
    ///
    /// Prefer source-observed stripe tips; learned height is allowed only where
    /// the family/source-extent policy permits fallback. Geometry must enclose
    /// observed guards. Clear stale family metadata and record vote/line counts;
    /// canonical overlap/cap admission occurs separately in `_commit_record`.
    pub(crate) fn _fit(&mut self, records: &RecordPool, winner: i64, successes: i64,
        attempted: i64, width: i64, height: i64, pixels: BarryGray, stride: i64,
        deadline: f64, gray: bool, mut attachment_live: impl FnMut() -> bool) -> bool {
        { let __barry_value = false; self.fit_refined = __barry_value; };
        self.region_complete = false;
        self.retail_rejected = false;
        let text = self.texts[crate::numeric::checked_scratch_index(winner)].clone();
        let kind = self.kinds[crate::numeric::checked_scratch_index(winner)].clone();
        let itf_subtype = ItfSubtype::from_pattern_name(&kind);
        let mut count: i64 = 0_i64;
        let mut inverted_lines = 0;
        let mut mean: f64 = 0.0_f64;
        let mut error: f64 = 0.0_f64;
        let mut left_x: f64 = 0.0_f64;
        let mut left_y: f64 = 0.0_f64;
        let mut right_x: f64 = 0.0_f64;
        let mut right_y: f64 = 0.0_f64;
        let mut height_required = self.require_source_extent || kind == "CODE_39"
            || kind == "CODE_93" || itf_subtype.is_some();
        let _i: i64;
        for i in 0_i64..successes {
            if (self.texts[crate::numeric::checked_scratch_index(i)] == text) && (self.kinds[crate::numeric::checked_scratch_index(i)] == kind) {
                count += 1_i64;
                inverted_lines += usize::from(self.inverted_lines[i as usize]);
                let fraction_value: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index(i * 6_i64)]))));
                if (fraction_value < 0.0_f64) || (fraction_value > 1.0_f64) {
                    height_required = true;
                }
                let error_value: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 5_i64)]))));
                mean += fraction_value;
                error += error_value;
                let mut endpoint: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 1_i64)]))));
                left_x += endpoint;
                endpoint = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 2_i64)]))));
                left_y += endpoint;
                endpoint = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 3_i64)]))));
                right_x += endpoint;
                endpoint = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 4_i64)]))));
                right_y += endpoint;
            }
        }
        if inverted_lines != 0 {
            // Consistent original-source polarity is required across a fit.
            if inverted_lines != count as usize { return false; }
            height_required = true;
        }
        mean /= to_f64(&(count));
        left_x /= to_f64(&(count));
        left_y /= to_f64(&(count));
        right_x /= to_f64(&(count));
        right_y /= to_f64(&(count));
        let mut fallback_valid: bool = false;
        if !height_required {
            fallback_valid = self._fallback_fit(records, successes, count, &text, &kind, mean, width, height);
        }
        let mut observed: bool = false;
        let mut across_x: f64 = 0.0_f64;
        let mut across_y: f64 = 0.0_f64;
        // Learned proposal height is only a fallback, including for EAN-13.
        {
            across_x = right_x - left_x;
            across_y = right_y - left_y;
            let span: f64 = sqrt((across_x * across_x) + (across_y * across_y));
            if span > 1e-09_f64 {
                let normal_x: f64 = ((-across_y) as f64) / (span as f64);
                let normal_y: f64 = (across_x as f64) / (span as f64);
                let left_projection: f64 = ((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))))) * normal_x) + ((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))))) * normal_y);
                let right_projection: f64 = ((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)]))))) * normal_x) + ((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)]))))) * normal_y);
                let height_length: f64 = maximum(0.2_f64 * span, 0.5_f64 * ((left_projection).abs() + (right_projection).abs()));
                let height_x: f64 = height_length * normal_x;
                let height_y: f64 = height_length * normal_y;
                { let __barry_value = left_x - (0.5_f64 * height_x); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = left_y - (0.5_f64 * height_y); let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = right_x - (0.5_f64 * height_x); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = right_y - (0.5_f64 * height_y); let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = right_x + (0.5_f64 * height_x); let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = right_y + (0.5_f64 * height_y); let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = left_x + (0.5_f64 * height_x); let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = left_y + (0.5_f64 * height_y); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.raw[__barry_index] = __barry_value; };
                if itf_subtype == Some(ItfSubtype::Iata2Of5) {
                    // A projected IATA body need not have parallel guard
                    // sides. Seed their directions from agreeing physical
                    // rows; the stripe tracker must still observe both tips.
                    let mut seed = [0.0; 8];
                    seed.copy_from_slice(&self.raw);
                    if self._fallback_fit(records, successes, count, &text, &kind, mean, width, height) {
                        seed.copy_from_slice(&self.body_a.get(records).borrow().corners);
                    }
                    self.raw.copy_from_slice(&seed);
                }
                let mut modules: i64 = 0_i64;
                let mut initial_tracks: i64 = 12_i64;
                if let Some(subtype) = itf_subtype {
                    let digits = text.len() as i64;
                    let groups = if subtype == ItfSubtype::Iata2Of5 { digits } else { digits / 2 };
                    initial_tracks = (4 + 5 * groups).min(12);
                }
                if (kind == "EAN_13".to_string()) || (kind == "UPC_A".to_string()) {
                    modules = 95_i64;
                } else if kind == "UPC_E".to_string() {
                    modules = 51_i64;
                } else if kind == "EAN_8".to_string() {
                    modules = 67_i64;
                }
                self.stripe_height.inverted = inverted_lines != 0;
                observed = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = deadline; let __barry_arg_6 = modules; let __barry_arg_7 = fallback_valid; let __barry_arg_9 = initial_tracks; let __barry_guard_0 = self.body_a.get(records).borrow(); let __barry_owner_0 = &*__barry_guard_0; self.stripe_height.refine(&mut self.numerics, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.raw, __barry_arg_5, __barry_arg_6, __barry_arg_7, &__barry_owner_0.corners, __barry_arg_9) };
            }
        }
        if observed {
            let ax: f64 = ((to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(2_i64)])))) + to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(4_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(0_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(6_i64)]))));
            let ay: f64 = ((to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(3_i64)])))) + to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(5_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(1_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(7_i64)]))));
            let bx: f64 = ((to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(4_i64)])))) + to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(6_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(0_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(2_i64)]))));
            let by: f64 = ((to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(5_i64)])))) + to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(7_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(1_i64)]))))) - to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(3_i64)]))));
            let across_alignment: f64 = ((((ax * across_x) + (ay * across_y))).abs() as f64) / (maximum(1e-09_f64, f64_hypot(ax, ay)) as f64);
            let along_alignment: f64 = ((((bx * across_x) + (by * across_y))).abs() as f64) / (maximum(1e-09_f64, f64_hypot(bx, by)) as f64);
            let mut first_edge: i64 = 0_i64;
            if along_alignment > across_alignment {
                first_edge = 1_i64;
            }
            observed = self._enclose_observed_guards(successes, &text, &kind, first_edge, width, height);
            if observed && itf_subtype == Some(ItfSubtype::Iata2Of5) {
                let original: [f64; 8] = self.stripe_height.corners[..8].try_into().unwrap();
                let mut seed = original;
                seed.rotate_left(first_edge as usize * 2);
                if let Some(tips) = crate::linear::iata_tips::fit(
                    &MatrixImage { pixels, width, height, stride }, seed, text.len(), deadline,
                ) {
                    self.stripe_height.fitted.copy_from_slice(&tips);
                    let refined = if self.stripe_height._finish(width, height) {
                        let first = self.stripe_height.corners.chunks_exact(2)
                            .position(|corner| corner == &tips[..2]).expect("canonicalized original vertex") % 2;
                        self._enclose_observed_guards(successes, &text, &kind,
                            first as i64, width, height).then_some(first as i64)
                    } else {
                        None
                    };
                    if let Some(first) = refined {
                        first_edge = first;
                    } else {
                        self.stripe_height.fitted.copy_from_slice(&original);
                        observed = self.stripe_height._finish(width, height);
                    }
                }
            }
            if observed && itf_subtype.is_some() && self.itf_rejected_rays[..self.itf_rejected_count]
                .iter().any(|ray| ray.encloses(&self.stripe_height.corners, [across_x, across_y], first_edge as usize))
            {
                self.region_complete = true;
                return false;
            }
            if observed && itf_subtype == Some(ItfSubtype::Iata2Of5) {
                match crate::linear::itf::iata_quiet_contradicted(
                    MatrixImage { pixels, width, height, stride },
                    &self.stripe_height.corners, first_edge as usize, text.len(), deadline)
                {
                    Some(false) => {}
                    Some(true) => { self.region_complete = true; return false; }
                    None => return false,
                }
            }
        }
        if (!observed) && (!fallback_valid) {
            return false;
        }
        let subtype = EanUpcSubtype::from_name(&kind);
        let mut attachment = None;
        let mut completed = true;
        if let Some(subtype) = subtype {
            let policy = self.retail.supplement;
            if policy != SupplementPolicy::Ignore {
                let mut lines = [Terminal { end: [0.; 2], outward: [0.; 2] }; 21];
                let mut filled = 0;
                for i in 0..successes as usize {
                    if self.texts[i] == text && self.kinds[i] == kind {
                        if let Some(line) = self.terminals[i] {
                            lines[filled] = line;
                            filled += 1;
                        }
                    }
                }
                let fitting = self.fit_region.get(records).borrow();
                let primary_corners = if observed { &self.stripe_height.corners[..] } else { &fitting.corners[..] };
                attachment = supplement::resolve(Probe {
                    image: MatrixImage { pixels, width, height, stride },
                    primary_corners, subtype, primary: &text, support: &lines[..filled],
                    minimum_votes: if gray && error / count as f64 > 0.06 { 3 } else { 2 },
                }, &mut attachment_live).filter(|paired| {
                    if !policy.accepts(paired.digits().len()) { return false; }
                    for (normalized, &source) in self.raw.iter_mut().zip(paired.corners.iter()) {
                        *normalized = source / 320.;
                    }
                    barry_core__cnn_finalize(self.body_b.get(records), &self.raw, 1., 1., 0., 0.,
                        width, height, false)
                });
                completed = attachment_live();
                if !completed { attachment = None; }
                if attachment.is_none() && !policy.accepts(0) {
                    // Other bodies and symbologies remain eligible. A required
                    // miss is never a published or memoized fitted record.
                    self.retail_rejected = true;
                    return false;
                }
            }
        }
        self.record.get(records).borrow_mut().clear_datamatrix();
        self.record.get(records).borrow_mut().clear_pdf417();
        self.record.get(records).borrow_mut().clear_aztec();
        self.record.get(records).borrow_mut().clear_maxicode();
        self.record.get(records).borrow_mut().clear_databar();
        self.record.get(records).borrow_mut().clear_dotcode();
        self.record.get(records).borrow_mut().clear_han_xin();
        { let __barry_value = 0_i64; self.record.get(records).borrow_mut().qr_version = __barry_value; };
        { let __barry_value = -1_i64; self.record.get(records).borrow_mut().qr_level = __barry_value; };
        { let __barry_value = -1_i64; self.record.get(records).borrow_mut().qr_mask = __barry_value; };
        { let __barry_value = 0_i64; self.record.get(records).borrow_mut().qr_corrected_codewords = __barry_value; };
        { let __barry_value = 0_i64; self.record.get(records).borrow_mut().qr_fnc1 = __barry_value; };
        { let __barry_value = -1_i64; self.record.get(records).borrow_mut().qr_application_indicator = __barry_value; };
        { let __barry_value = -1_i64; self.record.get(records).borrow_mut().qr_sequence_index = __barry_value; };
        { let __barry_value = 0_i64; self.record.get(records).borrow_mut().qr_sequence_count = __barry_value; };
        { let __barry_value = -1_i64; self.record.get(records).borrow_mut().qr_sequence_parity = __barry_value; };
        {
            let mut record = self.record.get(records).borrow_mut();
            record.text.clone_from(&text);
            let digits = attachment.as_ref().map_or("", |paired| paired.digits());
            record.qr_subtype = 0;
            record.qr_size = 0;
            record.text.push_str(digits);
            record.ean_upc_info = subtype.map(|subtype| crate::EanUpcInfo {
                subtype, supplement_length: digits.len() as u8,
            });
            record.itf_info = itf_subtype.map(|subtype| {
                debug_assert!(self.itf.accepts(subtype, text.len()));
                crate::ItfInfo { subtype }
            });
            record.symbology.clear();
            let family = if record.ean_upc_info.is_some() { "EAN_UPC" }
                else if record.itf_info.is_some() { "ITF" } else { &kind };
            record.symbology.push_str(family);
        }
        { let __barry_value = count; self.record.get(records).borrow_mut().votes = __barry_value; };
        { let __barry_value = attempted; self.record.get(records).borrow_mut().scanlines = __barry_value; };
        { let __barry_value = (error as f64) / (to_f64(&(count)) as f64); self.record.get(records).borrow_mut().fit_error = __barry_value; };
        self.fit_refined = observed || attachment.is_some();
        if attachment.is_some() {
            let paired = self.body_b.get(records).borrow();
            let mut record = self.record.get(records).borrow_mut();
            record.left = paired.left;
            record.top = paired.top;
            record.right = paired.right;
            record.bottom = paired.bottom;
            record.corners[..8].copy_from_slice(&paired.corners[..8]);
        } else if observed {
            { let __barry_value = self.stripe_height.left.clone(); self.record.get(records).borrow_mut().left = __barry_value; };
            { let __barry_value = self.stripe_height.top.clone(); self.record.get(records).borrow_mut().top = __barry_value; };
            { let __barry_value = self.stripe_height.right.clone(); self.record.get(records).borrow_mut().right = __barry_value; };
            { let __barry_value = self.stripe_height.bottom.clone(); self.record.get(records).borrow_mut().bottom = __barry_value; };
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.stripe_height.corners[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.record.get(records).borrow_mut().corners[__barry_index] = __barry_value; };
            }
        } else {
            { let __barry_value = self.fit_region.get(records).borrow().left.clone(); self.record.get(records).borrow_mut().left = __barry_value; };
            { let __barry_value = self.fit_region.get(records).borrow().top.clone(); self.record.get(records).borrow_mut().top = __barry_value; };
            { let __barry_value = self.fit_region.get(records).borrow().right.clone(); self.record.get(records).borrow_mut().right = __barry_value; };
            { let __barry_value = self.fit_region.get(records).borrow().bottom.clone(); self.record.get(records).borrow_mut().bottom = __barry_value; };
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.fit_region.get(records).borrow().corners[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.record.get(records).borrow_mut().corners[__barry_index] = __barry_value; };
            }
        }
        self.region_complete = completed;
        return true;
    }

    /// Test early consensus for the current text/format using matching vote count,
    /// gray residual, strict majority, and the thorough-pass policy.
    pub fn _support_ready(&self, successes: i64, gray_mode: bool, thorough: bool) -> bool {
        let mut support_count: i64 = 0_i64;
        let mut support_error: f64 = 0.0_f64;
        for i in 0_i64..successes {
            if (self.texts[crate::numeric::checked_scratch_index(i)] == self.line_text.clone()) && (self.kinds[crate::numeric::checked_scratch_index(i)] == self.line_kind.clone()) {
                support_count += 1_i64;
                let reading_error: f64 = to_f64(&(to_f64(&(self.support[crate::numeric::checked_scratch_index((i * 6_i64) + 5_i64)]))));
                support_error += reading_error;
            }
        }
        let mut required: i64 = 2_i64;
        if gray_mode && (((support_error as f64) / (to_f64(&(support_count)) as f64)) > 0.06_f64) {
            required = 3_i64;
        }
        return (gray_mode && (support_count >= required) && ((support_count * 2_i64) > successes)) || ((!gray_mode) && (!thorough) && (support_count == 2_i64));
    }

    /// Append one accepted line at a caller-managed support index below 21.
    /// Store its body fraction, sample-to-pixel endpoints, text/format and residual.
    pub fn _append_line(&mut self, successes: i64, fraction: f64) {
        self.texts[crate::numeric::checked_scratch_index(successes)].clone_from(&self.line_text);
        self.kinds[crate::numeric::checked_scratch_index(successes)].clone_from(&self.line_kind);
        self.terminals[successes as usize] = self.line_terminal;
        self.inverted_lines[successes as usize] = self.line_inverted;
        { let __barry_value = fraction; let __barry_index = crate::numeric::checked_scratch_index(successes * 6_i64); self.support[__barry_index] = __barry_value; };
        let origin_x: f64 = self.origin_x;
        let origin_y: f64 = self.origin_y;
        let delta_x: f64 = self.delta_x;
        let delta_y: f64 = self.delta_y;
        let line_start: f64 = self.line_a;
        let line_end: f64 = self.line_b;
        { let __barry_value = origin_x + (delta_x * line_start); let __barry_index = crate::numeric::checked_scratch_index((successes * 6_i64) + 1_i64); self.support[__barry_index] = __barry_value; };
        { let __barry_value = origin_y + (delta_y * line_start); let __barry_index = crate::numeric::checked_scratch_index((successes * 6_i64) + 2_i64); self.support[__barry_index] = __barry_value; };
        { let __barry_value = origin_x + (delta_x * line_end); let __barry_index = crate::numeric::checked_scratch_index((successes * 6_i64) + 3_i64); self.support[__barry_index] = __barry_value; };
        { let __barry_value = origin_y + (delta_y * line_end); let __barry_index = crate::numeric::checked_scratch_index((successes * 6_i64) + 4_i64); self.support[__barry_index] = __barry_value; };
        { let __barry_value = self.line_error; let __barry_index = crate::numeric::checked_scratch_index((successes * 6_i64) + 5_i64); self.support[__barry_index] = __barry_value; };
    }

    /// Pick the first largest text/format vote group; require at least two and a
    /// strict majority, then fit. Returns 1 fitted, -1 consensus with failed fit,
    /// or 0 no consensus; does not commit to accepted slots.
    pub(crate) fn _binary_consensus(&mut self, records: &RecordPool, successes: i64, sampled: i64, width: i64, height: i64, pixels: BarryGray, stride: i64, deadline: f64) -> i64 {
        let mut winner: i64 = 0_i64;
        let mut best_count: i64 = 0_i64;
        for i in 0_i64..successes {
            let mut votes: i64 = 0_i64;
            for j in 0_i64..successes {
                if (self.texts[crate::numeric::checked_scratch_index(i)] == self.texts[crate::numeric::checked_scratch_index(j)]) && (self.kinds[crate::numeric::checked_scratch_index(i)] == self.kinds[crate::numeric::checked_scratch_index(j)]) {
                    votes += 1_i64;
                }
            }
            if votes > best_count {
                best_count = votes;
                winner = i;
            }
        }
        if (best_count >= 2_i64) && ((best_count * 2_i64) > successes) {
            let accepted = self._fit(records, winner, successes, sampled, width, height,
                pixels, stride, deadline, false, || perf_counter() < deadline);
            return if accepted { 1_i64 } else { -1_i64 };
        }
        return 0_i64;
    }

    /// Sample distinct binary rays across configured fractions/angles.
    /// Admission cutoff may extend after evidence, capped by `finish_deadline`
    /// (the original public clock). Repeated physical lines do not add votes.
    /// Returns the consensus fit status used by `_binary_consensus`.
    pub(crate) fn _binary_rows(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, line_count: i64, angle_count: i64, mut deadline: f64, finish_deadline: f64, thorough: bool) -> i64 {
        let mut sampled: i64 = 0_i64;
        let mut successes: i64 = 0_i64;
        let independent_advice: bool = (angle_count > 1_i64) && (to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(0_i64)])))) != 0.0_f64) && (to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(1_i64)])))) == 0.0_f64);
        for index in 0_i64..line_count {
            if perf_counter() >= deadline {
                break;
            }
            let fraction: f64 = to_f64(&(to_f64(&(self.fractions[crate::numeric::checked_scratch_index(index)]))));
            let previous_samples: i64 = sampled;
            for angle_index in 0_i64..angle_count {
                if (successes == 0_i64) && (!(independent_advice && (angle_index == 1_i64))) && (perf_counter() >= deadline) {
                    return self._binary_consensus(records, successes, sampled, width, height, pixels.clone(), stride, finish_deadline);
                }
                if !self._sample(pixels.clone(), width, height, stride, fraction, to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(angle_index)])))), finish_deadline) {
                    return 0_i64;
                }
                let cx: f64 = self.origin_x + self.axis_x;
                let cy: f64 = self.origin_y + self.axis_y;
                let length: f64 = f64_hypot(self.axis_x, self.axis_y);
                let ux: f64 = (self.axis_x as f64) / (length as f64);
                let uy: f64 = (self.axis_y as f64) / (length as f64);
                let mut duplicate: bool = false;
                for i in 0_i64..previous_samples {
                    let previous_x: f64 = to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index(i * 2_i64)]))));
                    let previous_y: f64 = to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]))));
                    if (((ux * (cy - previous_y)) - (uy * (cx - previous_x)))).abs() <= 2.0_f64 {
                        duplicate = true;
                    }
                }
                if duplicate {
                    continue;
                }
                if sampled == previous_samples {
                    { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(sampled * 2_i64); self.centers[__barry_index] = __barry_value; };
                    { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((sampled * 2_i64) + 1_i64); self.centers[__barry_index] = __barry_value; };
                    sampled += 1_i64;
                }
                if !self._line(records, pixels.clone(), width, height, stride, finish_deadline) {
                    continue;
                }
                self._append_line(successes, fraction);
                successes += 1_i64;
                if f64_isfinite(deadline) {
                    deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.01_f64));
                }
                if self._support_ready(successes, false, thorough) {
                    let accepted = self._fit(records, successes - 1, successes, sampled, width, height,
                        pixels, stride, finish_deadline, false, || perf_counter() < finish_deadline);
                    return if accepted { 1_i64 } else { -1_i64 };
                }
                break;
            }
        }
        return self._binary_consensus(records, successes, sampled, width, height, pixels.clone(), stride, finish_deadline);
    }

    /// Attempt one enabled linear region, optionally adding a directional gray
    /// recovery pass only when stripe evidence justified it. Keep first-pass
    /// incompleteness sticky; a routing hint alone cannot authorize a result.
    pub(crate) fn _region(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, q: &[f64], deadline: f64, thorough: bool, gray_mode: bool, finish_deadline: f64, recovery: bool) -> bool {
        if !self.requested.has_linear() || (gray_mode && !self.requested.has_retail()) {
            self.region_complete = true;
            return false;
        }
        { let __barry_value = false; self.recovery_has_stripes = __barry_value; };
        self.retail_rejected = false;
        let mut accepted: bool = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = deadline; let __barry_arg_6 = thorough; let __barry_arg_7 = gray_mode; let __barry_arg_8 = finish_deadline; let __barry_arg_9 = recovery; let __barry_arg_10 = false; self._region_pass(records, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*q, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10) };
        if !accepted && !gray_mode && self.retail_rejected {
            let remaining = self.requested.without(Symbology::EanUpc);
            if remaining.has_linear() && perf_counter() < deadline {
                // Continue the admitted lower-priority linear families in the
                // same region without re-admitting this rejected primary or
                // storing subset-only exact-ray misses for the next region.
                self.numerics.set_symbologies(remaining, self.retail.subtypes, self.itf);
                accepted = self._region_pass(records, pixels, width, height, stride, q,
                    deadline, thorough, false, finish_deadline, recovery, false);
                self.numerics.set_symbologies(self.requested, self.retail.subtypes, self.itf);
            }
        }
        if accepted || (!gray_mode) || (!recovery) || (!self.recovery_has_stripes) || (perf_counter() >= deadline) {
            return accepted;
        }
        let first_complete: bool = self.region_complete;
        { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = true; let __barry_arg_6 = deadline; let __barry_arg_7 = false; self._direction(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*q, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
        if !self.has_direction {
            { let __barry_value = first_complete && (perf_counter() < deadline); self.region_complete = __barry_value; };
            return false;
        }
        {  self._orient(&*q) };
        accepted = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = deadline; let __barry_arg_6 = thorough; let __barry_arg_7 = gray_mode; let __barry_arg_8 = finish_deadline; let __barry_arg_9 = recovery; let __barry_arg_10 = true; self._region_pass(records, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*q, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10) };
        if !accepted {
            { let __barry_value = first_complete && self.region_complete; self.region_complete = __barry_value; };
        }
        return accepted;
    }

    /// Run one binary/gray regional pass with fixed fraction/angle/support banks.
    ///
    /// Ordinary, thorough, recovery and directional-gray modes choose existing
    /// sampling schedules. Source validity, quiet zones, residuals and independent
    /// line consensus gate fitting. Evidence-based grace is always clamped to
    /// `finish_deadline`; a local slice is never a replacement public deadline.
    pub(crate) fn _region_pass(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, q: &[f64], mut deadline: f64, thorough: bool, gray_mode: bool, finish_deadline: f64, recovery: bool, directional_gray: bool) -> bool {
        { let __barry_value = false; self.region_complete = __barry_value; };
        if !self.requested.has_linear() || (gray_mode && !self.requested.has_retail()) {
            self.region_complete = true;
            return false;
        }
        let mut gray_fit_rejected: bool = false;
        if !directional_gray {
            { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = false; let __barry_arg_6 = deadline; let __barry_arg_7 = false; self._direction(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*q, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
            {  self._orient(&*q) };
        }
        // Schedules are body fractions, not source pixel rows. Thorough/gray
        // modes replace this initial schedule in the same fixed 21-line bank.
        let mut line_count: i64 = 3_i64;
        { let __barry_value = 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.fractions[__barry_index] = __barry_value; };
        { let __barry_value = 0.3_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.fractions[__barry_index] = __barry_value; };
        { let __barry_value = 0.7_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.fractions[__barry_index] = __barry_value; };
        if thorough {
            line_count = 7_i64;
            { let __barry_value = 0.35_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.65_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.2_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.8_f64; let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.1_f64; let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.9_f64; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.fractions[__barry_index] = __barry_value; };
        }
        if gray_mode {
            line_count = 7_i64;
            { let __barry_value = 0.49_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.51_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.47_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.53_f64; let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.4_f64; let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.fractions[__barry_index] = __barry_value; };
            { let __barry_value = 0.6_f64; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.fractions[__barry_index] = __barry_value; };
            self.gray.clear_cache();
        }
        let mut axes: i64 = 2_i64;
        if gray_mode && (!recovery) {
            axes = 1_i64;
        }
        for axis in 0_i64..axes {
            let _i: i64;
            for i in 0_i64..4_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.quad[crate::numeric::checked_scratch_index(({ let __barry_left: i64 = i + axis; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(i * 2_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.quad[crate::numeric::checked_scratch_index((({ let __barry_left: i64 = i + axis; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) * 2_i64) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64); self.oriented[__barry_index] = __barry_value; };
            }
            let mut angle_count: i64 = 1_i64;
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.angles[__barry_index] = __barry_value; };
            if thorough {
                angle_count = 5_i64;
                { let __barry_value = -0.0872664626_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = 0.0872664626_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = -0.1745329252_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = 0.1745329252_f64; let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.angles[__barry_index] = __barry_value; };
            }
            if recovery {
                angle_count = 5_i64;
                { let __barry_value = -0.034906585_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = 0.034906585_f64; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = -0.0698131701_f64; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.angles[__barry_index] = __barry_value; };
                { let __barry_value = 0.0698131701_f64; let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.angles[__barry_index] = __barry_value; };
            }
            let mut correction: f64 = 0.0_f64;
            if self.has_direction {
                let oriented_x0: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
                let oriented_y0: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
                let oriented_x1: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)]))));
                let oriented_y1: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)]))));
                let oriented_x2: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)]))));
                let oriented_y2: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)]))));
                let oriented_x3: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))));
                let oriented_y3: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))));
                let ex: f64 = (((oriented_x1 + oriented_x2) - oriented_x0) - oriented_x3) * 0.5_f64;
                let ey: f64 = (((oriented_y1 + oriented_y2) - oriented_y0) - oriented_y3) * 0.5_f64;
                let mut target_direction: f64 = self.direction;
                if directional_gray && (axis == 1_i64) {
                    target_direction += 1.5707963267948966_f64;
                }
                correction = ({ let __barry_left: f64 = (((target_direction - f64_atan2(ey, ex)) + 1.5707963267948966_f64)) as f64; let __barry_right: f64 = (3.141592653589793_f64) as f64; __barry_left - (__barry_left / __barry_right).floor() * __barry_right }) - 1.5707963267948966_f64;
            }
            // Direction is sampling advice, not decode admission. Preserve the
            // uncorrected recovery opportunity when the ordinary gray pass
            // also tries a gradient-corrected axis.
            if gray_mode {
                if !directional_gray {
                    if (correction).abs() < 0.06_f64 {
                        correction = 0.0_f64;
                    }
                    if recovery && (axis != 0_i64) {
                        correction = 0.0_f64;
                    }
                }
                { let __barry_value = correction; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.angles[__barry_index] = __barry_value; };
                angle_count = 1_i64;
                if recovery && (correction != 0.0_f64) && (!directional_gray) {
                    { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.angles[__barry_index] = __barry_value; };
                    angle_count = 2_i64;
                }
            } else if (correction).abs() > 0.04_f64 {
                let mut i: i64 = angle_count;
                while i > 0_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(i - 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.angles[__barry_index] = __barry_value; };
                    i -= 1 as i64;
                }
                { let __barry_value = correction; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.angles[__barry_index] = __barry_value; };
                angle_count += 1_i64;
            }
            let mut binary_status: i64;
            if (!gray_mode) && (!recovery) {
                binary_status = self._binary_rows(records, pixels.clone(), width, height, stride, line_count, angle_count, deadline, finish_deadline, thorough);
                if binary_status != 0_i64 {
                    return binary_status > 0_i64;
                }
                continue;
            }
            for angle_index in 0_i64..angle_count {
                if perf_counter() >= deadline {
                    return false;
                }
                if gray_mode && recovery {
                    self.gray.clear_cache();
                }
                if recovery {
                    line_count = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(angle_index)])))); let __barry_arg_6 = deadline; self.stripe_height.recovery_fractions(&mut self.numerics, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.oriented, __barry_arg_5, __barry_arg_6, &mut self.fractions) };
                    if line_count == 0_i64 {
                        return false;
                    }
                    if line_count > 3_i64 {
                        { let __barry_value = true; self.recovery_has_stripes = __barry_value; };
                    }
                }
                let mut sampled: i64 = 0_i64;
                let mut successes: i64 = 0_i64;
                for index in 0_i64..21_i64 {
                    if index >= line_count {
                        break;
                    }
                    if perf_counter() >= deadline {
                        break;
                    }
                    let fraction: f64 = to_f64(&(to_f64(&(self.fractions[crate::numeric::checked_scratch_index(index)]))));
                    if !self._sample(pixels.clone(), width, height, stride, fraction, to_f64(&(to_f64(&(self.angles[crate::numeric::checked_scratch_index(angle_index)])))), deadline) {
                        return false;
                    }
                    let cx: f64 = self.origin_x + self.axis_x;
                    let cy: f64 = self.origin_y + self.axis_y;
                    let length: f64 = f64_hypot(self.axis_x, self.axis_y);
                    let ux: f64 = (self.axis_x as f64) / (length as f64);
                    let uy: f64 = (self.axis_y as f64) / (length as f64);
                    let mut duplicate: bool = false;
                    for i in 0_i64..sampled {
                        let previous_x: f64 = to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index(i * 2_i64)]))));
                        let previous_y: f64 = to_f64(&(to_f64(&(self.centers[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]))));
                        if (((ux * (cy - previous_y)) - (uy * (cx - previous_x)))).abs() <= 2.0_f64 {
                            duplicate = true;
                        }
                    }
                    if duplicate {
                        continue;
                    }
                    { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(sampled * 2_i64); self.centers[__barry_index] = __barry_value; };
                    { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index((sampled * 2_i64) + 1_i64); self.centers[__barry_index] = __barry_value; };
                    sampled += 1_i64;
                    let mut accepted: bool = false;
                    if gray_mode {
                        if recovery {
                            accepted = { let __barry_arg_1 = self.sample_count; let __barry_arg_2 = deadline; let __barry_arg_3 = index != 0_i64; let __barry_arg_4 = finish_deadline; self.gray.decode_profile(&mut self.numerics, &mut self.profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
                            deadline = self.gray.profile_deadline.clone();
                        } else {
                            let upce_only = self.retail.subtypes.bits() == 8;
                            if upce_only {
                                accepted = self.gray.decode_upce(&mut self.numerics, &mut self.profile,
                                    self.sample_count, deadline, finish_deadline, false);
                            } else {
                            accepted = { let __barry_arg_1 = self.sample_count; let __barry_arg_2 = deadline; let __barry_arg_3 = index != 0_i64; let __barry_arg_4 = finish_deadline; let __barry_arg_5 = true; self.gray.decode(&mut self.numerics, &self.profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
                            }
                            if f64_isfinite(deadline) && (self.gray.last_evidence_error.clone() < 0.05_f64) {
                                deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.015_f64));
                            }
                        }
                        // A gray matcher hit is still provisional: residual and
                        // physically sampled quiet bounds gate support votes.
                        if accepted {
                            self.line_inverted = false;
                            { let __barry_value = self.gray.text.clone(); self.line_text = __barry_value; };
                            { let __barry_value = self.gray.symbology.clone(); self.line_kind = __barry_value; };
                            { let __barry_value = self.gray.start.clone(); self.line_a = __barry_value; };
                            { let __barry_value = self.gray.end.clone(); self.line_b = __barry_value; };
                            { let __barry_value = self.gray.error.clone(); self.line_error = __barry_value; };
                            if (self.line_error > 0.105_f64) || (((self.line_kind.clone() == "EAN_8".to_string()) || (self.line_kind.clone() == "UPC_E".to_string())) && (self.line_error > 0.055_f64)) || ((self.gray.last_evidence_error.clone() < 0.02_f64) && (self.line_error > 0.05_f64)) {
                                accepted = false;
                            }
                            let guard_start: f64 = to_f64(&(to_f64(&(self.gray.last_match_envelope[crate::numeric::checked_scratch_index(2_i64)]))));
                            let guard_end: f64 = to_f64(&(to_f64(&(self.gray.last_match_envelope[crate::numeric::checked_scratch_index(3_i64)]))));
                            let guard_left_inner: f64 = to_f64(&(to_f64(&(self.gray.last_match_envelope[crate::numeric::checked_scratch_index(4_i64)]))));
                            let guard_right_inner: f64 = to_f64(&(to_f64(&(self.gray.last_match_envelope[crate::numeric::checked_scratch_index(7_i64)]))));
                            let mut quiet_modules: f64 = 3.75_f64;
                            if self.line_kind.clone() == "UPC_E".to_string() {
                                quiet_modules = 5.0_f64;
                            }
                            let quiet_a: f64 = guard_start - (((quiet_modules * (guard_left_inner - guard_start)) as f64) / (3.0_f64 as f64));
                            let quiet_b: f64 = guard_end + (((quiet_modules * (guard_end - guard_right_inner)) as f64) / (3.0_f64 as f64));
                            let first: i64 = to_i64(&(floor(quiet_a)));
                            let last: i64 = to_i64(&(ceil(quiet_b)));
                            if (first < 0_i64) || (last >= self.sample_count) {
                                accepted = false;
                            } else if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(first)])))) == 0_i64) || (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(last)])))) == 0_i64) {
                                accepted = false;
                            }
                            // Evidence can extend this local admission cutoff,
                            // but finish_deadline remains the original call limit.
                            if accepted {
                                self.line_terminal = None;
                                if self.retail.supplement != SupplementPolicy::Ignore {
                                    let reverse = self.gray.winner_reverse;
                                    let pitch = (if reverse { guard_left_inner - guard_start }
                                        else { guard_end - guard_right_inner }) / 3.;
                                    self._retain_terminal(reverse, pitch);
                                }
                                if f64_isfinite(deadline) {
                                    deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.025_f64));
                                }
                                if self.line_kind.clone() == "UPC_E".to_string() {
                                    self.gray.clear_cache();
                                } else {
                                    self.gray.cache_match_scales();
                                }
                            }
                        }
                    } else {
                        accepted = self._line(records, pixels.clone(), width, height, stride, finish_deadline);
                        if accepted && recovery && (self.line_error > 0.055_f64) {
                            accepted = false;
                        }
                    }
                    if !accepted {
                        continue;
                    }
                    if recovery && (successes == 0_i64) {
                        let normal_x: f64 = (((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))))) + to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)]))))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)]))))) * 0.5_f64;
                        let normal_y: f64 = (((to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))))) + to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)]))))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)]))))) * 0.5_f64;
                        let pitch: f64 = to_f64(&((((ux * normal_y) - (uy * normal_x))).abs()));
                        if f64_isfinite(pitch) && (pitch > 1e-09_f64) {
                            { let __barry_value = to_f64(&(maximum(-0.25_f64, minimum(1.25_f64, fraction - ((3.0_f64 as f64) / (pitch as f64)))))); let __barry_index = crate::numeric::checked_scratch_index(line_count); self.fractions[__barry_index] = __barry_value; };
                            { let __barry_value = to_f64(&(maximum(-0.25_f64, minimum(1.25_f64, fraction + ((3.0_f64 as f64) / (pitch as f64)))))); let __barry_index = crate::numeric::checked_scratch_index(line_count + 1_i64); self.fractions[__barry_index] = __barry_value; };
                            line_count += 2_i64;
                        }
                    }
                    self._append_line(successes, fraction);
                    successes += 1_i64;
                    if (!gray_mode) && f64_isfinite(deadline) {
                        deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.01_f64));
                    }
                    if self._support_ready(successes, gray_mode, thorough) {
                        accepted = self._fit(records, successes - 1, successes, sampled, width, height,
                            pixels, stride, finish_deadline, gray_mode, || perf_counter() < finish_deadline);
                        if gray_mode && recovery && (!accepted) {
                            gray_fit_rejected = true;
                            break;
                        }
                        return accepted;
                    }
                }
                if (!gray_mode) && (successes > 0_i64) {
                    binary_status = self._binary_consensus(records, successes, sampled, width, height, pixels.clone(), stride, finish_deadline);
                    if binary_status != 0_i64 {
                        return binary_status > 0_i64;
                    }
                }
            }
        }
        { let __barry_value = (perf_counter() < deadline) && (!gray_fit_rejected); self.region_complete = __barry_value; };
        return false;
    }

    /// Compare the two scratch bodies using angle modulo pi (within 15 degrees)
    /// and polygon IoU at least 0.7; payload equality is intentionally irrelevant.
    pub fn _same_body(&mut self, records: &RecordPool) -> bool {
        let angle_a: f64 = self.body_a.get(records).borrow().angle.clone();
        let angle_b: f64 = self.body_b.get(records).borrow().angle.clone();
        let difference: f64 = to_f64(&(((({ let __barry_left: f64 = (((angle_a - angle_b) + 1.5707963267948966_f64)) as f64; let __barry_right: f64 = (3.141592653589793_f64) as f64; __barry_left - (__barry_left / __barry_right).floor() * __barry_right }) - 1.5707963267948966_f64)).abs()));
        return (difference <= 0.2617993877991494_f64) && ({ let __barry_arg_0 = self.body_a.get(records); let __barry_arg_1 = self.body_b.get(records); barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64);
    }

    /// Commit the staged enabled record using physical overlap, not text dedup.
    ///
    /// At least half the smaller body's area is a conflict. An existing equal-
    /// or-lower residual wins; otherwise compact replaced records and append
    /// within `record_limit`. Returns whether stored; cap exhaustion sets code 2.
    pub fn _commit_record(&mut self, records: &RecordPool) -> bool {
        assert!(self.requested.allows_name(&self.record.get(records).borrow().symbology),
            "disabled decoder record reached conflict policy");
        let area: f64 = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = self.record.get(records).borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__cnn_area(&__barry_owner_0.corners, __barry_arg_1) };
        let _i: i64;
        let mut previous: &RefCell<PortableBarcode>;
        for i in 0_i64..self.count {
            previous = self.slots.get(records, i);
            let previous_area: f64 = { let __barry_arg_1 = 4_i64; let __barry_guard_0 = previous.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__cnn_area(&__barry_owner_0.corners, __barry_arg_1) };
            let smaller: f64 = minimum(area, previous_area);
            let intersection: f64 = minimum(smaller, { let __barry_guard_0 = self.record.get(records).borrow(); let __barry_owner_0 = &*__barry_guard_0; let __barry_guard_1 = previous.borrow(); let __barry_owner_1 = &*__barry_guard_1; barry_core__cnn_intersection_area(&__barry_owner_0.corners, &__barry_owner_1.corners, &mut self.clip_a, &mut self.clip_b) });
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.overlap_marks[__barry_index] = __barry_value; };
            if intersection >= (0.5_f64 * smaller) {
                if previous.borrow().fit_error <= self.record.get(records).borrow().fit_error.clone() {
                    return false;
                }
                { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.overlap_marks[__barry_index] = __barry_value; };
            }
        }
        let mut kept: i64 = 0_i64;
        let mut destination: &RefCell<PortableBarcode>;
        for i in 0_i64..self.count {
            if to_i64(&(to_i64(&(self.overlap_marks[crate::numeric::checked_scratch_index(i)])))) == 0_i64 {
                if kept != i {
                    destination = self.slots.get(records, kept);
                    previous = self.slots.get(records, i);
                    barry_core__pd_copy(destination, previous);
                }
                kept += 1_i64;
            }
        }
        if kept == self.record_limit {
            { let __barry_value = 2_i64; self.stop_code = __barry_value; };
            return false;
        }
        destination = self.slots.get(records, kept);
        barry_core__pd_copy(destination, self.record.get(records));
        { let __barry_value = kept + 1_i64; self.count = __barry_value; };
        return true;
    }

    /// Convert only a complete accepted enabled matrix output into separate staged
    /// text/bytes/metadata and finalized pixel geometry, then apply conflict
    /// policy. Invalid accepted geometry panics; unfinished outputs never commit.
    pub fn _commit_matrix_result(&mut self, records: &RecordPool, result: &RefCell<MatrixJobResult>, width: i64, height: i64) {
        if (result.borrow().family == 1 && !self.requested.has_datamatrix())
            || (result.borrow().family == 0 && !self.requested.has_qr()) { return; }
        if !result.borrow().complete {
            return;
        }
        if result.borrow().stop_code == 2_i64 {
            { let __barry_value = 2_i64; self.stop_code = __barry_value; };
        } else if (result.borrow().stop_code == 3_i64) && (self.stop_code == 0_i64) {
            { let __barry_value = 3_i64; self.stop_code = __barry_value; };
        }
        if !result.borrow().accepted {
            return;
        }
        let _j: i64;
        for j in 0_i64..8_i64 {
            { let __barry_value = (to_f64(&(result.borrow().corners[crate::numeric::checked_scratch_index(j)])) as f64) / (320.0_f64 as f64); let __barry_index = crate::numeric::checked_scratch_index(j); self.raw[__barry_index] = __barry_value; };
        }
        if !{ let __barry_arg_0 = self.fit_region.get(records); let __barry_arg_2 = 1.0_f64; let __barry_arg_3 = 1.0_f64; let __barry_arg_4 = 0.0_f64; let __barry_arg_5 = 0.0_f64; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = false; barry_core__cnn_finalize(__barry_arg_0, &self.raw, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8) } {
            panic!("{}", "invalid matrix result geometry".to_string());
        }
        self.record.get(records).borrow_mut().clear_pdf417();
        self.record.get(records).borrow_mut().clear_aztec();
        self.record.get(records).borrow_mut().clear_maxicode();
        self.record.get(records).borrow_mut().clear_databar();
        self.record.get(records).borrow_mut().clear_dotcode();
        self.record.get(records).borrow_mut().clear_han_xin();
        {
            let mut record = self.record.get(records).borrow_mut();
            record.ean_upc_info = None;
            record.itf_info = None;
            let result = result.borrow();
            record.qr_subtype = result.qr_subtype;
            record.qr_size = result.qr_size;
        }
        self.record.get(records).borrow_mut().text.clone_from(&result.borrow().text);
        self.record.get(records).borrow_mut().symbology.clear();
        self.record.get(records).borrow_mut().symbology.push_str(
            if result.borrow().family == 1_i64 { "DATA_MATRIX" } else { "QR_CODE" });
        { let __barry_value = self.fit_region.get(records).borrow().left.clone(); self.record.get(records).borrow_mut().left = __barry_value; };
        { let __barry_value = self.fit_region.get(records).borrow().top.clone(); self.record.get(records).borrow_mut().top = __barry_value; };
        { let __barry_value = self.fit_region.get(records).borrow().right.clone(); self.record.get(records).borrow_mut().right = __barry_value; };
        { let __barry_value = self.fit_region.get(records).borrow().bottom.clone(); self.record.get(records).borrow_mut().bottom = __barry_value; };
        for j in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.fit_region.get(records).borrow().corners[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.record.get(records).borrow_mut().corners[__barry_index] = __barry_value; };
        }
        { let __barry_value = 1_i64; self.record.get(records).borrow_mut().votes = __barry_value; };
        { let __barry_value = 0_i64; self.record.get(records).borrow_mut().scanlines = __barry_value; };
        { let __barry_value = result.borrow().fit_error; self.record.get(records).borrow_mut().fit_error = __barry_value; };
        self.record.get(records).borrow_mut().clear_datamatrix();
        { let __barry_value = result.borrow().dm_payload_length; self.record.get(records).borrow_mut().dm_payload_length = __barry_value; };
        for j in 0_i64..result.borrow().dm_payload_length {
            { let __barry_value = to_i64(&(result.borrow().dm_payload[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(j); self.record.get(records).borrow_mut().dm_payload[__barry_index] = __barry_value; };
        }
        { let __barry_value = result.borrow().dm_has_text; self.record.get(records).borrow_mut().dm_has_text = __barry_value; };
        { let __barry_value = result.borrow().dm_rows; self.record.get(records).borrow_mut().dm_rows = __barry_value; };
        { let __barry_value = result.borrow().dm_columns; self.record.get(records).borrow_mut().dm_columns = __barry_value; };
        { let __barry_value = result.borrow().dm_eci; self.record.get(records).borrow_mut().dm_eci = __barry_value; };
        { let __barry_value = result.borrow().dm_gs1; self.record.get(records).borrow_mut().dm_gs1 = __barry_value; };
        { let __barry_value = result.borrow().dm_corrected_codewords; self.record.get(records).borrow_mut().dm_corrected_codewords = __barry_value; };
        { let __barry_value = result.borrow().dm_macro; self.record.get(records).borrow_mut().dm_macro = __barry_value; };
        { let __barry_value = result.borrow().dm_sequence_index; self.record.get(records).borrow_mut().dm_sequence_index = __barry_value; };
        { let __barry_value = result.borrow().dm_sequence_count; self.record.get(records).borrow_mut().dm_sequence_count = __barry_value; };
        { let __barry_value = result.borrow().dm_sequence_file_id; self.record.get(records).borrow_mut().dm_sequence_file_id = __barry_value; };
        { let __barry_value = result.borrow().dm_reader_programming; self.record.get(records).borrow_mut().dm_reader_programming = __barry_value; };
        { let __barry_value = result.borrow().dm_fnc1_position; self.record.get(records).borrow_mut().dm_fnc1_position = __barry_value; };
        { let __barry_value = result.borrow().dm_application_indicator; self.record.get(records).borrow_mut().dm_application_indicator = __barry_value; };
        { let __barry_value = result.borrow().qr_version; self.record.get(records).borrow_mut().qr_version = __barry_value; };
        { let __barry_value = result.borrow().qr_level; self.record.get(records).borrow_mut().qr_level = __barry_value; };
        { let __barry_value = result.borrow().qr_mask; self.record.get(records).borrow_mut().qr_mask = __barry_value; };
        { let __barry_value = result.borrow().qr_corrected_codewords; self.record.get(records).borrow_mut().qr_corrected_codewords = __barry_value; };
        { let __barry_value = result.borrow().qr_fnc1; self.record.get(records).borrow_mut().qr_fnc1 = __barry_value; };
        { let __barry_value = result.borrow().qr_application_indicator; self.record.get(records).borrow_mut().qr_application_indicator = __barry_value; };
        { let __barry_value = result.borrow().qr_sequence_index; self.record.get(records).borrow_mut().qr_sequence_index = __barry_value; };
        { let __barry_value = result.borrow().qr_sequence_count; self.record.get(records).borrow_mut().qr_sequence_count = __barry_value; };
        { let __barry_value = result.borrow().qr_sequence_parity; self.record.get(records).borrow_mut().qr_sequence_parity = __barry_value; };
        for j in 0_i64..98_i64 {
            { let __barry_value = to_f64(&(result.borrow().qr_warp[crate::numeric::checked_scratch_index(j)])); let __barry_index = crate::numeric::checked_scratch_index(j); self.record.get(records).borrow_mut().qr_warp[__barry_index] = __barry_value; };
        }
        if self._commit_record(records) {
            { let __barry_value = 0_i64; self.source_miss_count = __barry_value; };
        }
    }

    /// Check matrix routing selection and canonical same-body eligibility.
    /// Selection 0 is all; 1 matrix-like, 2 non-matrix-like, 3 uncertain, 4 linear-
    /// like. Generic remembered proposals and already covered bodies are skipped;
    /// this predicate alone does not sample or decode a new payload.
    pub fn _matrix_region_pending(&mut self, records: &RecordPool, width: i64, height: i64, source: &RefCell<CNNRegion>, hint: i64, selection: i64) -> bool {
        if !self.requested.has_qr() && !self.requested.has_datamatrix() { return false; }
        if matches!(source.borrow().matrix_origin,
            AZTEC_ORIGIN | MAXICODE_ORIGIN | DATABAR_ORIGIN | DOTCODE_ORIGIN | HAN_XIN_ORIGIN) { return false; }
        if (selection == 1_i64) && (hint != 2_i64) {
            return false;
        }
        if (selection == 2_i64) && (hint == 2_i64) {
            return false;
        }
        if (selection == 3_i64) && (hint != 0_i64) {
            return false;
        }
        if (selection == 4_i64) && (hint != 1_i64) {
            return false;
        }
        let generic: bool = (source.borrow().matrix_size == 0_i64) && (source.borrow().matrix_rows == 0_i64) && (source.borrow().matrix_columns == 0_i64);
        if generic && { let __barry_guard_0 = source.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._source_read(&__barry_owner_0.corners) } {
            return false;
        }
        { let __barry_arg_0 = self.body_a.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = source.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
        for i in 0_i64..self.count {
            let previous: &RefCell<PortableBarcode> = self.slots.get(records, i);
            if matches!(previous.borrow().symbology.as_str(), "DATA_MATRIX" | "AZTEC" | "MAXICODE") {
                continue;
            }
            { let __barry_arg_0 = self.body_b.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = previous.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
            if self._same_body(records) || ((previous.borrow().symbology.clone() == "QR_CODE".to_string()) && ({ let __barry_arg_0 = self.body_a.get(records); let __barry_arg_1 = self.body_b.get(records); barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64)) {
                return false;
            }
        }
        return true;
    }

    /// Apply pending/routing checks, then prove generic proposal coverage against
    /// accepted source grids before admission. Covered corners are remembered;
    /// noncovered independent bodies remain eligible even with equal payloads.
    pub(crate) fn matrix_region_admitted(&mut self, records: &RecordPool,
        image: MatrixImage<'_>, source: &RefCell<CNNRegion>, hint: i64, selection: i64,
        deadline: f64) -> bool {
        if !self._matrix_region_pending(records, image.width, image.height, source, hint, selection) {
            return false;
        }
        let generic = {
            let source = source.borrow();
            source.matrix_size == 0 && source.matrix_rows == 0 && source.matrix_columns == 0
        };
        if generic && self._covered_matrix_region(records, image.pixels, image.width,
            image.height, image.stride, &source.borrow().corners, deadline) {
            self._remember_source(&source.borrow().corners);
            return false;
        }
        true
    }

    /// Copy the QR subsequence's measured identity, corners and warp into fixed caller banks.
    pub(crate) fn copy_known_qr_sources(records: &RecordPool, slots: BarcodeSlots, count: i64,
        corners: &mut [f64], identities: &mut [crate::pipeline::records::QrSourceIdentity], warps: &mut [f64]) -> i64 {
        let mut known_count = 0;
        for index in 0..count {
            let known = slots.get(records, index).borrow();
            if known.symbology != "QR_CODE" { continue; }
            let slot = known_count as usize;
            corners[slot * 8..(slot + 1) * 8].copy_from_slice(&known.corners[..8]);
            identities[slot] = known.qr_identity();
            warps[slot * 98..(slot + 1) * 98].copy_from_slice(&known.qr_warp[..98]);
            known_count += 1;
        }
        known_count
    }

    /// Count routing/body-eligible matrix jobs for fair later-service admission,
    /// using the current region hints without executing their payload decoders.
    pub fn _pending_matrix_regions(&mut self, records: &RecordPool, width: i64, height: i64, regions: RegionSlots, region_count: i64, selection: i64) -> i64 {
        let mut pending: i64 = 0_i64;
        for i in 0_i64..region_count {
            if self._matrix_region_pending(records, width, height, regions.get(records, i), to_i64(&(to_i64(&(self.family_hints[crate::numeric::checked_scratch_index(i)])))), selection) {
                pending += 1_i64;
            }
        }
        return pending;
    }

    /// Snapshot admitted matrix jobs into a bounded worker wave and retire in
    /// source order. Finite cumulative shares reserve `pending` other services;
    /// unlimited jobs retain infinity. Selection must be `0..=4`, pending
    /// `0..=128`; invalid dispatch panics.
    ///
    /// Drain before collecting already-finished independent partials, and on unwind
    /// abort/drain before resuming the panic. No worker may outlive gray storage.
    pub(crate) fn decode_matrix_regions(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots, region_count: i64, deadline: f64, max_records: i64, selection: i64, pending: i64) -> i64 {
        if !self.requested.has_qr() && !self.requested.has_datamatrix() { return self.count; }
        let _barry_matrix_unwind = self.numerics.__barry_execution.as_ref().expect("decoding execution is unbound").unwind_scope(); let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        if (selection < 0_i64) || (selection > 4_i64) || (pending < 0_i64) || (pending > 128_i64) {
            panic!("{}", "invalid matrix region dispatch".to_string());
        }
        { let __barry_value = max_records; self.record_limit = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = true; self.complete = __barry_value; };
        let mut jobs: i64 = 0_i64;
        self.numerics.matrix_wave.reset(records, 0_i64);
        let _i: i64;
        for i in 0_i64..region_count {
            let source: &RefCell<CNNRegion> = regions.get(records, i);
            if !self.matrix_region_admitted(records,
                MatrixImage { pixels, width, height, stride }, source,
                to_i64(&(to_i64(&(self.family_hints[crate::numeric::checked_scratch_index(i)])))), selection, deadline) {
                continue;
            }
            if perf_counter() >= deadline {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                { let __barry_value = false; self.complete = __barry_value; };
                return self.count;
            }
            let destination: &RefCell<CNNRegion> = self.numerics.matrix_wave.regions.get(records, jobs);
            barry_core__cnn_copy(destination, source);
            { let __barry_value = source.borrow().matrix_family; let __barry_index = crate::numeric::checked_scratch_index(jobs); self.numerics.matrix_wave.families[__barry_index] = __barry_value; };
            jobs += 1_i64;
        }
        { let __barry_value = jobs; self.numerics.matrix_wave.count = __barry_value; };
        if jobs == 0_i64 {
            { let __barry_value = perf_counter() < deadline; self.complete = __barry_value; };
            if !self.complete {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            }
            return self.count;
        }
        // Snapshot canonical QR models before dispatch; worker assembly cannot
        // borrow or mutate owner result cells while this wave is running.
        self.numerics.matrix_wave.known_count = Self::copy_known_qr_sources(records, self.slots,
            self.count, &mut self.numerics.matrix_wave.known_corners,
            &mut self.numerics.matrix_wave.known_identities, &mut self.numerics.matrix_wave.known_warps);
        // Cumulative cutoffs preserve job order and reserve later services.
        // No division of infinity is performed for unlimited public calls.
        let admission_started: f64 = perf_counter();
        let finite_admission: bool = f64_isfinite(deadline) && (admission_started < deadline);
        let mut admission_divisor: f64 = 1.0_f64;
        if finite_admission {
            admission_divisor = to_f64(&((jobs * (pending + 1_i64))));
        }
        for i in 0_i64..jobs {
            let mut admission: f64 = deadline;
            if finite_admission {
                admission = minimum(deadline, admission_started + ((((deadline - admission_started) * to_f64(&((i + 1_i64)))) as f64) / (admission_divisor as f64)));
            }
            { let __barry_value = admission; let __barry_index = crate::numeric::checked_scratch_index(i); self.numerics.matrix_wave.admit_until[__barry_index] = __barry_value; };
        }
        self.numerics.begin_matrix(records, pixels.clone(), width, height, stride, deadline);
        let image = MatrixImage { pixels, width, height, stride };
        let mut processed: i64 = 0_i64;
        for i in 0_i64..jobs {
            if !self.numerics.await_matrix(records, image, i) {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                break;
            }
            let result: &RefCell<MatrixJobResult> = self.numerics.matrix_wave.results.get(records, i);
            if !result.borrow().complete {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                break;
            }
            processed = i + 1_i64;
            self._commit_matrix_result(records, result, width, height);
            if result.borrow().accepted {
                let completed_source: &RefCell<CNNRegion> = self.numerics.matrix_wave.regions.get(records, i);
                { let __barry_guard_0 = completed_source.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._remember_source(&__barry_owner_0.corners) };
            }
            if self.stop_code == 2_i64 {
                break;
            }
        }
        // Awaiting a prefix can stop at expiry/capacity while later jobs have
        // already finished. Drain readers before examining their independent partials.
        self.numerics.end_matrix(records, None, true);
        for i in processed..jobs {
            let pending_result: &RefCell<MatrixJobResult> = self.numerics.matrix_wave.results.get(records, i);
            self._commit_matrix_result(records, pending_result, width, height);
            if pending_result.borrow().complete && pending_result.borrow().accepted {
                let pending_source: &RefCell<CNNRegion> = self.numerics.matrix_wave.regions.get(records, i);
                { let __barry_guard_0 = pending_source.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._remember_source(&__barry_owner_0.corners) };
            }
        }
        if perf_counter() >= deadline {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
        }
        { let __barry_value = self.stop_code == 0_i64; self.complete = __barry_value; };
        return self.count;
    })); match outcome { Ok(result) => result, Err(failure) => { self.numerics.__barry_execution.as_mut().expect("decoding execution is unbound").abort_matrix(); let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| self.numerics.end_matrix(records, None, true))); std::panic::resume_unwind(failure) } } }

    /// Match a complete proposed/observed/layout tuple in the bounded miss memo.
    fn _source_missed(&self, proposed: &[f64], observed: &[f64], version: i64, rows: i64, columns: i64) -> bool {
        for j in 0..self.source_miss_count as usize {
            if self.source_miss_versions[j] == version
                && self.source_miss_rows[j] == rows
                && self.source_miss_columns[j] == columns
                && (0..8).all(|k| self.source_miss_pairs[j * 16 + k] == proposed[k]
                    && self.source_miss_pairs[j * 16 + 8 + k] == observed[k])
            {
                return true;
            }
        }
        false
    }

    /// Memoize a completed coverage miss only while time remains and capacity
    /// exists; deadline-interrupted comparisons must not become negative evidence.
    fn _remember_source_miss(&mut self, proposed: &[f64], observed: &[f64], version: i64, rows: i64, columns: i64, deadline: f64) {
        if self.source_miss_count >= 128 || self.numerics.matrix_lane.stop_code == 1 || perf_counter() >= deadline {
            return;
        }
        let j = self.source_miss_count as usize;
        for k in 0..8 {
            self.source_miss_pairs[j * 16 + k] = proposed[k];
            self.source_miss_pairs[j * 16 + 8 + k] = observed[k];
        }
        self.source_miss_versions[j] = version;
        self.source_miss_rows[j] = rows;
        self.source_miss_columns[j] = columns;
        self.source_miss_count += 1;
    }

    /// Determine whether accepted QR/DM/PDF source evidence explains this generic
    /// proposal, using image-space overlap or family grid/source checks.
    /// Cache complete misses by both geometries and layout, not by payload text.
    pub(crate) fn _covered_matrix_region(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], deadline: f64) -> bool {
        if self.count == 0_i64 {
            return false;
        }
        { let __barry_arg_0 = self.body_a.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; barry_core__pd_body(__barry_arg_0, &*corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
        for i in 0_i64..self.count {
            let record: &RefCell<PortableBarcode> = self.slots.get(records, i);
            if record.borrow().symbology == "PDF417" {
                let (observed, variant, rows, columns) = {
                    let record = record.borrow();
                    let metadata = record.pdf417.as_deref().expect("missing committed PDF417 metadata");
                    (std::array::from_fn(|axis| record.corners[axis]), metadata.variant, metadata.rows, metadata.columns)
                };
                if !self.pdf417_subtypes.contains(variant.subtype()) { continue; }
                // Negative tags distinguish stacked layouts from QR versions
                // and Data Matrix's zero version in the existing bounded memo.
                let version = match variant {
                    crate::Pdf417Variant::Full => -1,
                    crate::Pdf417Variant::Compact => -2,
                    crate::Pdf417Variant::Micro => -3,
                };
                if self._source_missed(corners, &observed, version, rows as i64, columns as i64) {
                    continue;
                }
                let grid_columns = crate::pdf417::frontend::width(variant, columns as usize) as i64;
                // Stacked cells need not expose the matrix families' second
                // gradient axis inside a learned proposal. Retain the fitted
                // lattice's source-edge/unexplained-content proof.
                if self.numerics.matrix_lane.source_matches_grid(
                    pixels, width, height, stride, corners, &observed,
                    rows as i64, grid_columns, false, deadline,
                ) {
                    return true;
                }
                let proposed = std::array::from_fn(|axis| corners[axis]);
                if self.pdf417.as_deref_mut().expect("disabled committed PDF417 decoder").source_matches(
                    MatrixImage { pixels, width, height, stride }, &proposed, &observed,
                    variant, rows, columns, deadline,
                ) {
                    return true;
                }
                self._remember_source_miss(corners, &observed, version, rows as i64, columns as i64, deadline);
                continue;
            }
            let mut version: i64 = 0_i64;
            let mut rows: i64 = 0_i64;
            let mut columns: i64 = 0_i64;
            if record.borrow().symbology.clone() == "DATA_MATRIX".to_string() {
                if (self.body_a.get(records).borrow().right.clone() <= record.borrow().left) || (self.body_a.get(records).borrow().left.clone() >= record.borrow().right) || (self.body_a.get(records).borrow().bottom.clone() <= record.borrow().top) || (self.body_a.get(records).borrow().top.clone() >= record.borrow().bottom) {
                    continue;
                }
                rows = record.borrow().dm_rows;
                columns = record.borrow().dm_columns;
            } else if record.borrow().symbology.clone() == "QR_CODE".to_string() {
                let identity = record.borrow().qr_identity();
                version = 3 * identity.version + identity.subtype;
                rows = identity.size;
                columns = identity.size;
                { let __barry_arg_0 = self.body_b.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = record.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
                if ({ let __barry_arg_0 = self.body_a.get(records); let __barry_arg_1 = self.body_b.get(records); barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64) {
                    return true;
                }
            } else {
                continue;
            }
            if {
                let record = record.borrow();
                self._source_missed(corners, &record.corners, version, rows, columns)
            } {
                continue;
            }
            let matrix = &mut self.numerics.matrix_lane;
            let mut matched: bool = false;
            if record.borrow().symbology.clone() == "DATA_MATRIX".to_string() {
                matched = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_6 = rows; let __barry_arg_7 = columns; let __barry_arg_8 = deadline; let __barry_guard_0 = record.borrow(); let __barry_owner_0 = &*__barry_guard_0; matrix.source_matches_grid(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*corners, &__barry_owner_0.corners, __barry_arg_6, __barry_arg_7, true, __barry_arg_8) };
            } else {
                let record = record.borrow();
                matched = matrix.source_matches(pixels, width, height, stride, corners, &record.corners,
                    record.qr_identity(), &record.qr_warp, 0, deadline);
            }
            if matched {
                return true;
            }
            let record = record.borrow();
            self._remember_source_miss(corners, &record.corners, version, rows, columns, deadline);
        }
        return false;
    }

    /// Initialize per-region hints/limits and stable decreasing-coherence order.
    /// With no linear formats, avoid direction sampling entirely. Generic source
    /// coverage may suppress redundant work, but hints only route later decoders.
    pub(crate) fn prepare_regions(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots, region_count: i64, deadline: f64) -> bool {
        if !self.requested.has_linear() {
            for i in 0..region_count {
                self.pending[i as usize] = i;
                self.limited[i as usize] = 0;
                self.coherences[i as usize] = 0.0;
                self.family_hints[i as usize] = 2;
            }
            if perf_counter() >= deadline {
                self.stop_code = 1;
                self.complete = false;
                return false;
            }
            return true;
        }
        for i in 0_i64..region_count {
            if perf_counter() >= deadline {
                { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                { let __barry_value = false; self.complete = __barry_value; };
                return false;
            }
            { let __barry_value = to_i64(&(i)); let __barry_index = crate::numeric::checked_scratch_index(i); self.pending[__barry_index] = __barry_value; };
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.limited[__barry_index] = __barry_value; };
            let input_region: &RefCell<CNNRegion> = regions.get(records, i);
            let mut hint: i64 = 0_i64;
            let mut coherence: f64 = 0.0_f64;
            let generic: bool = (input_region.borrow().matrix_size == 0_i64) && (input_region.borrow().matrix_rows == 0_i64) && (input_region.borrow().matrix_columns == 0_i64);
            if generic && ({ let __barry_guard_0 = input_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._source_read(&__barry_owner_0.corners) } || { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = deadline; let __barry_guard_0 = input_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._covered_matrix_region(records, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &__barry_owner_0.corners, __barry_arg_5) }) {
                { let __barry_guard_0 = input_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._remember_source(&__barry_owner_0.corners) };
                hint = 2_i64;
            } else {
                { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = false; let __barry_arg_6 = deadline; let __barry_arg_7 = true; let __barry_guard_0 = input_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._direction(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &__barry_owner_0.corners, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
                coherence = self.coherence;
                if (to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(0_i64)])))) + to_f64(&(to_f64(&(self.moments[crate::numeric::checked_scratch_index(2_i64)]))))) >= 1000.0_f64 {
                    if coherence <= 0.5_f64 {
                        hint = 2_i64;
                    } else if coherence >= 0.8_f64 {
                        hint = 1_i64;
                    }
                }
            }
            { let __barry_value = coherence; let __barry_index = crate::numeric::checked_scratch_index(i); self.coherences[__barry_index] = __barry_value; };
            { let __barry_value = hint; let __barry_index = crate::numeric::checked_scratch_index(i); self.family_hints[__barry_index] = __barry_value; };
            let mut j: i64 = i;
            while (j > 0_i64) && (to_f64(&(to_f64(&(self.coherences[crate::numeric::checked_scratch_index(to_i64(&(to_i64(&(self.pending[crate::numeric::checked_scratch_index(j - 1_i64)])))))])))) < coherence) {
                { let __barry_value = to_i64(&(to_i64(&(self.pending[crate::numeric::checked_scratch_index(j - 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.pending[__barry_index] = __barry_value; };
                j -= 1_i64;
            }
            { let __barry_value = to_i64(&(i)); let __barry_index = crate::numeric::checked_scratch_index(j); self.pending[__barry_index] = __barry_value; };
        }
        if perf_counter() >= deadline {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            { let __barry_value = false; self.complete = __barry_value; };
            return false;
        }
        return true;
    }

    /// Decode a supplied counted geometry bank from a fresh logical result set.
    /// Fit enabled Aztec, PDF, MaxiCode and DataBar bodies before matrix-preferred, linear and
    /// remaining matrix passes under one deadline and supplied-count output cap.
    /// Explicitly empty format selection clears results without image work.
    pub(crate) fn decode(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots, region_count: i64, deadline: f64, require_source_extent: bool) -> i64 {
        self.reset_records();
        if self.requested.is_empty() || region_count == 0 {
            self.complete = perf_counter() < deadline;
            self.stop_code = if self.complete { 0 } else { 1 };
            return self.count;
        }
        self.record_limit = region_count;
        let image = MatrixImage { pixels, width, height, stride };
        self.decode_aztec_regions(records, image, regions, region_count, deadline);
        if self.stop_code != 1 && self.stop_code != 2 {
            self.decode_pdf417_regions(records, image, regions, region_count, deadline);
        }
        if self.stop_code != 1 && self.stop_code != 2 {
            self.decode_maxicode_regions(records, image, regions, region_count, deadline);
        }
        if self.stop_code != 1 && self.stop_code != 2 {
            self.decode_databar_regions(records, image, regions, region_count, deadline);
        }
        if self.stop_code != 1 && self.stop_code != 2 {
            self.decode_dotcode_regions(records, image, regions, region_count, deadline);
        }
        if self.stop_code != 1 && self.stop_code != 2 {
            self.decode_han_xin_regions(records, image, regions, region_count, deadline);
        }
        let mut stop = self.stop_code;
        if stop == 1 || stop == 2
            || !(self.requested.has_linear() || self.requested.has_qr() || self.requested.has_datamatrix()) {
            self._sort_records(records);
            return self.count;
        }
        if !self.prepare_regions(records, pixels.clone(), width, height, stride, regions, region_count, deadline) {
            self._sort_records(records);
            return self.count;
        }
        self.decode_matrix_regions(records, pixels.clone(), width, height, stride, regions, region_count, deadline, region_count, 1_i64, i64::from(self.requested.has_linear()));
        stop = merge_recognition_stops(stop, self.stop_code);
        if (stop != 1_i64) && (stop != 2_i64) {
            self.decode_into(records, pixels.clone(), width, height, stride, regions, region_count, deadline, require_source_extent, false, region_count, true, false, 0_i64, 2_i64);
            stop = merge_recognition_stops(stop, self.stop_code);
        }
        if (stop != 1_i64) && (stop != 2_i64) {
            self.decode_matrix_regions(records, pixels.clone(), width, height, stride, regions, region_count, deadline, region_count, 2_i64, 0_i64);
            stop = merge_recognition_stops(stop, self.stop_code);
        }
        { let __barry_value = stop; self.stop_code = __barry_value; };
        { let __barry_value = stop == 0_i64; self.complete = __barry_value; };
        self._sort_records(records);
        return self.count;
    }

    /// Count enabled remaining linear/retail services for one region, from
    /// `phase` through the exclusive configured end, for finite-share accounting.
    pub fn _region_opportunities(&self, index: i64, phase: i64, gray_phase: i64) -> i64 {
        if !self.requested.has_linear() { return 0; }
        let mut opportunities: i64 = 0_i64;
        for future_phase in phase..self.phase_end {
            opportunities += 1_i64;
            if self.requested.has_retail() && (((future_phase == gray_phase) && (to_f64(&(to_f64(&(self.coherences[crate::numeric::checked_scratch_index(index)])))) >= 0.5_f64)) || (future_phase == 2_i64)) {
                opportunities += 1_i64;
            }
        }
        return opportunities;
    }

    /// Run configured linear phases into the existing canonical result bank.
    ///
    /// Phase zero is the short initial binary opportunity; later finite phases
    /// divide remaining original time among eligible regional/matrix services.
    /// Infinity uses the same ordering without finite cutoffs. Skip remembered/
    /// covered bodies, preserve unresolved indices in fixed queues, and apply
    /// independent-line fitting before commit. Recovery can stop after its first
    /// accepted body; original deadline expiry outranks bounded-work status.
    pub(crate) fn decode_into(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, regions: RegionSlots, region_count: i64, deadline: f64, require_source_extent: bool, reset_count: bool, max_records: i64, primary: bool, full_scan: bool, pending_services: i64, pending_matrix_selection: i64) -> i64 {
        let _i: i64 = 0_i64;
        if reset_count {
            self.reset_records();
        }
        { let __barry_value = max_records; self.record_limit = __barry_value; };
        let continuing: bool = !primary;
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = true; self.complete = __barry_value; };
        { let __barry_value = require_source_extent; self.require_source_extent = __barry_value; };
        if !self.requested.has_linear() {
            self.require_source_extent = false;
            return self.count;
        }
        if !self.prepare_regions(records, pixels.clone(), width, height, stride, regions, region_count, deadline) {
            { let __barry_value = false; self.require_source_extent = __barry_value; };
            return self.count;
        }
        // A matrix-like hint offers enabled matrix work first; its own admission
        // checks, source validation and conflict policy still decide acceptance.
        if full_scan && primary && (self.phase_start == 0_i64) {
            let mut matrix_preferred: bool = false;
            for i in 0_i64..region_count {
                if to_i64(&(to_i64(&(self.family_hints[crate::numeric::checked_scratch_index(i)])))) == 2_i64 {
                    matrix_preferred = true;
                }
            }
            if matrix_preferred {
                self.decode_matrix_regions(records, pixels.clone(), width, height, stride, regions, region_count, deadline, max_records, 1_i64, pending_services);
                if (self.stop_code == 1_i64) || (self.stop_code == 2_i64) {
                    { let __barry_value = false; self.require_source_extent = __barry_value; };
                    return self.count;
                }
            }
        }
        let mut pending_count: i64 = region_count;
        let mut finished_fit: bool = false;
        // Unlimited execution uses the existing early gray opportunity; finite
        // calls defer it so the initial short binary wave serves all regions.
        let mut gray_phase: i64 = 0_i64;
        if f64_isfinite(deadline) {
            gray_phase = 1_i64;
        }
        for phase in self.phase_start..self.phase_end {
            if full_scan && (self.count > 0_i64) && (!primary) {
                break;
            }
            let mut services_remaining: i64 = 0_i64;
            let _position: i64;
            if (phase != 0_i64) && f64_isfinite(deadline) {
                for position in 0_i64..pending_count {
                    services_remaining += self._region_opportunities(to_i64(&(to_i64(&(self.pending[crate::numeric::checked_scratch_index(position)])))), phase, gray_phase);
                }
            }
            let mut unresolved: i64 = 0_i64;
            for position in 0_i64..pending_count {
                if perf_counter() >= deadline {
                    break;
                }
                let index: i64 = to_i64(&(to_i64(&(self.pending[crate::numeric::checked_scratch_index(position)]))));
                let gray_admitted: bool = self.requested.has_retail() && (((phase == gray_phase) && (to_f64(&(to_f64(&(self.coherences[crate::numeric::checked_scratch_index(index)])))) >= 0.5_f64)) || (phase == 2_i64));
                let active_region: &RefCell<CNNRegion> = regions.get(records, index);
                if matches!(active_region.borrow().matrix_origin,
                    AZTEC_ORIGIN | MAXICODE_ORIGIN | DATABAR_ORIGIN | DOTCODE_ORIGIN | HAN_XIN_ORIGIN) { continue; }
                let mut opportunities: i64 = 0_i64;
                if (phase != 0_i64) && f64_isfinite(deadline) {
                    opportunities = self._region_opportunities(index, phase, gray_phase);
                }
                if { let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._source_read(&__barry_owner_0.corners) } {
                    { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self.limited[__barry_index] = __barry_value; };
                    services_remaining -= opportunities;
                    continue;
                }
                if continuing || (phase == 2_i64) || (self.count > 0_i64) {
                    let mut covered: bool = false;
                    { let __barry_arg_0 = self.body_a.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
                    for i in 0_i64..self.count {
                        let covered_record: &RefCell<PortableBarcode> = self.slots.get(records, i);
                        if matches!(covered_record.borrow().symbology.as_str(), "DATA_MATRIX" | "AZTEC" | "MAXICODE") {
                            continue;
                        }
                        if (!continuing) && (phase != 2_i64) && (covered_record.borrow().symbology.clone() != "QR_CODE".to_string()) {
                            continue;
                        }
                        { let __barry_arg_0 = self.body_b.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = covered_record.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
                        let matrix_match: bool = (covered_record.borrow().symbology.clone() == "QR_CODE".to_string()) && ({ let __barry_arg_0 = self.body_a.get(records); let __barry_arg_1 = self.body_b.get(records); barry_core__cnn_iou(__barry_arg_0, __barry_arg_1, &mut self.clip_a, &mut self.clip_b) } >= 0.7_f64);
                        if matrix_match || self._same_body(records) {
                            covered = true;
                            break;
                        }
                    }
                    if covered {
                        { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self.limited[__barry_index] = __barry_value; };
                        services_remaining -= opportunities;
                        continue;
                    }
                }
                // Slice controls admission only. The separate original deadline
                // is passed as finish_deadline so useful evidence may finish
                // without granting this body a new public clock.
                let mut slice_deadline: f64 = deadline;
                let mut services: i64 = 1_i64;
                if f64_isfinite(deadline) {
                    let mut slice_seconds: f64 = 0.005_f64;
                    if phase != 0_i64 {
                        services = maximum(1_i64, services_remaining);
                        if pending_matrix_selection != 0_i64 {
                            services += self._pending_matrix_regions(records, width, height, regions, region_count, pending_matrix_selection);
                        }
                    }
                    let slice_started: f64 = perf_counter();
                    if phase != 0_i64 {
                        slice_seconds = ((deadline - slice_started) as f64) / (to_f64(&(services)) as f64);
                    }
                    slice_deadline = minimum(deadline, slice_started + slice_seconds);
                }
                let mut accepted: bool = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = slice_deadline; let __barry_arg_6 = phase != 0_i64; let __barry_arg_7 = false; let __barry_arg_8 = deadline; let __barry_arg_9 = phase == 2_i64; let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._region(records, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &__barry_owner_0.corners, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9) };
                if (phase != 0_i64) && (!self.region_complete) {
                    { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self.limited[__barry_index] = __barry_value; };
                }
                let mut duplicate: bool = false;
                if (!accepted) && gray_admitted && ((deadline - perf_counter()) >= 0.025_f64) {
                    { let __barry_arg_0 = self.body_a.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
                    for i in 0_i64..self.count {
                        let previous_record: &RefCell<PortableBarcode> = self.slots.get(records, i);
                        if matches!(previous_record.borrow().symbology.as_str(), "DATA_MATRIX" | "AZTEC" | "MAXICODE") {
                            continue;
                        }
                        { let __barry_arg_0 = self.body_b.get(records); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_guard_0 = previous_record.borrow(); let __barry_owner_0 = &*__barry_guard_0; barry_core__pd_body(__barry_arg_0, &__barry_owner_0.corners, &mut self.raw, __barry_arg_3, __barry_arg_4) };
                        if self._same_body(records) {
                            duplicate = true;
                        }
                    }
                    if !duplicate {
                        let mut gray_deadline: f64 = deadline;
                        if f64_isfinite(deadline) {
                            let gray_started: f64 = perf_counter();
                            gray_deadline = minimum(deadline, gray_started + minimum(0.035_f64, ((deadline - gray_started) as f64) / (to_f64(&(maximum(1_i64, services - 1_i64))) as f64)));
                        }
                        accepted = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = gray_deadline; let __barry_arg_6 = false; let __barry_arg_7 = true; let __barry_arg_8 = deadline; let __barry_arg_9 = phase == 2_i64; let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._region(records, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &__barry_owner_0.corners, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9) };
                        if !self.region_complete {
                            { let __barry_value = 1_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self.limited[__barry_index] = __barry_value; };
                        }
                    }
                }
                if opportunities > 0_i64 {
                    services_remaining -= 1_i64 + to_i64(&(gray_admitted));
                }
                if !accepted {
                    { let __barry_value = index; let __barry_index = crate::numeric::checked_scratch_index(unresolved); self.next_pending[__barry_index] = __barry_value; };
                    unresolved += 1_i64;
                    continue;
                }
                if opportunities > 0_i64 {
                    services_remaining -= (opportunities - 1_i64) - to_i64(&(gray_admitted));
                }
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(index); self.limited[__barry_index] = __barry_value; };
                if self.region_complete {
                    { let __barry_guard_0 = active_region.borrow(); let __barry_owner_0 = &*__barry_guard_0; self._remember_source(&__barry_owner_0.corners) };
                }
                // Fitting proves a payload/body candidate, not ownership of an
                // output slot; overlapping accepted records can still beat it.
                let committed: bool = self._commit_record(records);
                if full_scan && (!primary) && f64_isfinite(deadline) && committed && self.fit_refined {
                    finished_fit = true;
                    break;
                }
                if self.stop_code == 2_i64 {
                    break;
                }
                if full_scan && (!primary) {
                    break;
                }
            }
            pending_count = unresolved;
            for i in 0_i64..unresolved {
                { let __barry_value = to_i64(&(to_i64(&(self.next_pending[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.pending[__barry_index] = __barry_value; };
            }
            if (self.stop_code == 2_i64) || finished_fit {
                break;
            }
        }
        // Preserve exhausted regional work even if other regions succeeded.
        // Actual public-clock expiry takes precedence over that partial reason.
        for i in 0_i64..region_count {
            if (to_i64(&(to_i64(&(self.limited[crate::numeric::checked_scratch_index(i)])))) != 0_i64) && (self.stop_code == 0_i64) {
                { let __barry_value = 3_i64; self.stop_code = __barry_value; };
            }
        }
        if perf_counter() >= deadline {
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
        }
        { let __barry_value = self.stop_code == 0_i64; self.complete = __barry_value; };
        { let __barry_value = false; self.require_source_extent = __barry_value; };
        return self.count;
    }

    /// Stable in-place result ordering by top, left, then text; reuse the staging
    /// record as swap storage and preserve all copied family metadata.
    pub fn _sort_records(&self, records: &RecordPool) {
        for i in 1_i64..self.count {
            let mut j = i;
            while j > 0_i64 {
                let a: &RefCell<PortableBarcode> = self.slots.get(records, j - 1_i64);
                let b: &RefCell<PortableBarcode> = self.slots.get(records, j);
                let before: bool = (b.borrow().top < a.borrow().top) || ((b.borrow().top == a.borrow().top) && ((b.borrow().left < a.borrow().left) || ((b.borrow().left == a.borrow().left) && (b.borrow().text.clone() < a.borrow().text.clone()))));
                if !before {
                    break;
                }
                barry_core__pd_copy(self.record.get(records), a);
                barry_core__pd_copy(a, b);
                barry_core__pd_copy(b, self.record.get(records));
                j -= 1_i64;
            }
        }
    }
}

/// Counted supplied geometry is scanner-retained reusable scratch, never an image.

pub struct BarryRegionInputs {
    /// Fixed constructor-allocated 128-region bank; only caller-counted entries live.
    pub(crate) slots: RegionSlots,
}

impl BarryRegionInputs {
    /// Reserve 128 supplied-geometry records in the scanner's originating pool.
    pub fn new(records: &mut RecordPool) -> Self {
        Self { slots: barry_core__cnn_region_slots(records, 128) }
    }
    /// Copy one four-corner pixel quadrilateral and reset source-sampling hints.
    /// `index` must be below 128; slice copying owns the coordinates, not pixels.
    /// Public validation occurs before this scratch setter; it does not decode.
    pub fn set(&mut self, records: &RecordPool, index: usize, corners: &[f64; 8]) {
        let slot = self.slots.get(records, index as i64);
        let mut region = slot.borrow_mut();
        region.corners.copy_from_slice(corners);
        region.matrix_family = 0;
        region.matrix_rows = 0;
        region.matrix_columns = 0;
        region.matrix_size = 0;
        region.qr_subtypes = crate::QrSubtypeSet::EMPTY;
        region.matrix_origin = 0;
        region.matrix_polarity = 0;
        region.matrix_threshold = 127.5;
        region.matrix_contrast = 255.;
        region.matrix_error = 0.;
    }
}

/// Decode `region_count` validated supplied quadrilaterals from borrowed gray bytes.
///
/// Dimensions are pixels, stride is bytes, and deadline is the original absolute
/// seconds cutoff (`INFINITY` for unlimited). Count must fit the 128-slot input
/// bank. Returns the accepted prefix in `decoder.slots`, with partial/stop status
/// on the decoder; borrowed pixels are no longer read after the call returns.
///
/// Caller validation requires positive dimensions, `stride >= width`, and at
/// least `(height - 1) * stride + width` bytes: final-row padding is not required.
pub fn region_decode(records: &RecordPool, decoder: &mut RegionDecoderKernel, inputs: &BarryRegionInputs,
                     pixels: &[u8], width: i64, height: i64, stride: i64,
                     region_count: usize, deadline: f64) -> i64 {
    let view = BarryGray::new(pixels);
    decoder.decode(records, view, width, height, stride, inputs.slots, region_count as i64, deadline, false)
}

/// Geometry regressions separate source-observed body extents from learned hints.
#[cfg(all(test, not(target_arch = "wasm32")))]
mod geometry_tests {
    use super::*;

    /// Agreeing EAN lines must refine to actual guard tips even when the learned
    /// proposal includes excess paper; a payload vote alone does not fix geometry.
    #[test]
    fn ean13_uses_observed_guard_tips_instead_of_learned_height() {
        let mut pixels = vec![245_u8; 512 * 256];
        for module in 0..95 {
            let guard = [0, 2, 46, 48, 92, 94].contains(&module);
            if guard || module % 2 == 0 {
                let bottom = if guard { 205 } else { 190 };
                for y in 90..bottom {
                    for x in (64 + module * 4)..(68 + module * 4) {
                        pixels[y * 512 + x] = 15;
                    }
                }
            }
        }
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let owner = crate::execution::ExecutionOwner::new(2);
        owner.bind_numerics(&mut kernel.numerics);
        kernel.require_source_extent = false;
        kernel.oriented.copy_from_slice(&[64., 40., 444., 40., 444., 240., 64., 240.]);
        // Two already agreeing physical lines, with independently observed
        // guard endpoints. Learned height deliberately includes extra paper.
        for (i, fraction) in [0.4_f64, 0.6_f64].into_iter().enumerate() {
            kernel.texts[i] = "4006381333931".into();
            kernel.kinds[i] = "EAN_13".into();
            kernel.support[i * 6] = fraction;
            kernel.support[i * 6 + 1] = 64.;
            kernel.support[i * 6 + 2] = 40. + fraction * 200.;
            kernel.support[i * 6 + 3] = 444.;
            kernel.support[i * 6 + 4] = 40. + fraction * 200.;
            kernel.support[i * 6 + 5] = 0.01;
        }
        assert!(owner.with_call(|| kernel._fit(&records, 0, 2, 2, 512, 256,
            BarryGray::new(&pixels), 512, f64::INFINITY, false, || true)));
        kernel.numerics.close(&records);
        assert!(kernel.fit_refined);
        let result = kernel.record.get(&records).borrow();
        let expected = [64., 90., 444., 90., 444., 205., 64., 205.];
        for (actual, expected) in result.corners.iter().zip(expected) {
            assert!((actual - expected).abs() <= 5., "{:?}", result.corners);
        }
    }
}

/// Real sampled ITF evidence at truncated-profile and physical-image boundaries.
#[cfg(all(test, not(target_arch = "wasm32")))]
mod itf_line_context_tests {
    use super::*;

    // Independent literal run widths for "3612": narrow=8, wide=24.
    const FULL: [usize; 29] = [
        80, 8, 8, 8, 8,
        24, 8, 24, 24, 8, 24, 8, 8, 8, 8,
        24, 8, 8, 24, 8, 8, 8, 8, 24, 24,
        24, 8, 8, 80,
    ];
    // "00": narrow=7; pixel-centred outer quiet=18-.5=2.5 modules.
    const CROPPED: [usize; 19] = [
        18, 7, 7, 7, 7, 7, 7, 7, 7, 21, 21, 21, 21, 7, 7, 21, 7, 7, 18,
    ];

    /// Render literal run widths into bars with real quiet/background pixels.
    fn image(runs: &[usize]) -> (Vec<u8>, i64) {
        let width: usize = runs.iter().sum();
        let mut pixels = vec![255; width * 128];
        let mut x = 0;
        for (index, &length) in runs.iter().enumerate() {
            if index % 2 == 1 {
                for y in 24..104 {
                    pixels[y * width + x..y * width + x + length].fill(0);
                }
            }
            x += length;
        }
        (pixels, width as i64)
    }

    /// Sample the chosen physical ray in either direction with explicit density,
    /// preserving the pixel-center convention used by production context growth.
    fn sample(
        kernel: &mut RegionDecoderKernel, pixels: &[u8], width: i64,
        left: f64, right: f64, count: i64, reverse: bool,
    ) {
        kernel.origin_x = if reverse { right } else { left } + 0.5;
        kernel.origin_y = 64.5;
        kernel.delta_x = (right - left) / (count - 1) as f64
            * if reverse { -1.0 } else { 1.0 };
        kernel.delta_y = 0.0;
        kernel.sample_count = count;
        kernel.sample_origins[0] = kernel.origin_x - 0.5;
        kernel.sample_origins[1] = kernel.origin_y - 0.5;
        kernel.sample_deltas[0] = kernel.delta_x;
        kernel.sample_deltas[1] = kernel.delta_y;
        kernel.binary_miss_eligible = kernel.numerics.sample_rows(
            BarryGray::new(pixels), width, 128, width,
            &kernel.sample_origins, &kernel.sample_deltas, 1, count,
            &mut kernel.profile, &mut kernel.valid, f64::INFINITY);
        assert!(kernel.binary_miss_eligible);
    }

    /// Additional context must recover the enclosing body without changing sample
    /// density or ray direction, and report physical endpoints in either direction.
    #[test]
    fn real_profile_extends_same_ray_and_keeps_density_for_both_directions() {
        let (pixels, width) = image(&FULL);
        let cut: usize = FULL[..10].iter().sum();
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let owner = crate::execution::ExecutionOwner::new(2);
        owner.bind_numerics(&mut kernel.numerics);
        owner.with_call(|| for reverse in [false, true] {
            let count = (width - 1 - cut as i64) * 4 + 1;
            sample(&mut kernel, &pixels, width, cut as f64, (width - 1) as f64, count, reverse);
            let delta = kernel.delta_x;
            assert!(kernel._line(&records, BarryGray::new(&pixels),
                width, 128, width, f64::INFINITY));
            assert_eq!((kernel.line_text.as_str(), kernel.line_kind.as_str()), ("3612", "ITF"));
            assert!(kernel.sample_count > count && kernel.sample_count <= 2048);
            assert_eq!(kernel.delta_x.to_bits(), delta.to_bits());
            let a = kernel.origin_x - 0.5 + kernel.line_a * kernel.delta_x;
            let b = kernel.origin_x - 0.5 + kernel.line_b * kernel.delta_x;
            assert!((a.min(b) - 79.5).abs() < 0.75, "{a} {b}");
            assert!((a.max(b) - (width as f64 - 80.5)).abs() < 0.75, "{a} {b}");
        });
        kernel.numerics.close(&records);
    }

    /// Full scratch or expiry must withhold ambiguous results, yet leave the same
    /// owner usable for a subsequent valid complete call.
    #[test]
    fn unresolved_full_arena_and_expired_deadline_withhold_then_owner_is_reusable() {
        let (pixels, width) = image(&FULL);
        let cut: usize = FULL[..10].iter().sum();
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let owner = crate::execution::ExecutionOwner::new(2);
        owner.bind_numerics(&mut kernel.numerics);
        owner.with_call(|| for reverse in [false, true] {
            sample(&mut kernel, &pixels, width, cut as f64, (width - 1) as f64, 2048, reverse);
            assert!(!kernel._line(&records, BarryGray::new(&pixels),
                width, 128, width, f64::INFINITY));
            assert!(kernel.line_text.is_empty());
            assert_eq!(kernel.sample_count, 2048);
            sample(&mut kernel, &pixels, width, 0.0, (width - 1) as f64, 1024, reverse);
            assert!(!kernel._line(&records, BarryGray::new(&pixels), width, 128, width, 0.0));
            assert!(kernel.line_text.is_empty());
            sample(&mut kernel, &pixels, width, 0.0, (width - 1) as f64, 1024, reverse);
            assert!(kernel._line(&records, BarryGray::new(&pixels),
                width, 128, width, f64::INFINITY));
            assert_eq!(kernel.line_text, "3612");
        });
        kernel.numerics.close(&records);
    }

    /// Only actual source boundaries permit the exact cropped quiet-zone rule;
    /// no context expansion should be needed for this independent literal body.
    #[test]
    fn actual_pixel_boundary_allows_exact_two_and_a_half_module_quiet() {
        let (pixels, width) = image(&CROPPED);
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let owner = crate::execution::ExecutionOwner::new(2);
        owner.bind_numerics(&mut kernel.numerics);
        owner.with_call(|| for reverse in [false, true] {
            let count = (width - 1) * 4 + 1;
            sample(&mut kernel, &pixels, width, 0.0, (width - 1) as f64, count, reverse);
            assert!(kernel._line(&records, BarryGray::new(&pixels),
                width, 128, width, f64::INFINITY));
            assert_eq!((kernel.line_text.as_str(), kernel.line_kind.as_str()), ("00", "ITF"));
            assert_eq!(kernel.sample_count, count);
        });
        kernel.numerics.close(&records);
    }
}

/// Requested-format policy must hold before sampling and result bookkeeping.
#[cfg(all(test, not(target_arch = "wasm32")))]
mod requested_policy_tests {
    use super::*;
    use crate::options::{Symbology, SymbologySet};

    /// Empty/expired reuse clears visible results but retains exact selection and
    /// never touches disabled grayscale work, even with invalid physical geometry.
    #[test]
    fn empty_and_expired_reuse_preserves_requested_set_without_image_work() {
        let mut records = RecordPool::new();
        let mut decoder = RegionDecoderKernel::new(&mut records);
        let inputs = BarryRegionInputs::new(&mut records);
        decoder.set_symbologies(SymbologySet::EMPTY.into());
        decoder.count = 3;
        decoder.source_read_count = 2;
        decoder.gray.sorted_profile[0] = 99.;
        assert_eq!(decoder.decode(&records, BarryGray::new(&[255]), 1, 1, 1,
            inputs.slots, 0, f64::INFINITY, false), 0);
        assert!(decoder.complete);
        assert_eq!(decoder.source_read_count, 0);
        assert_eq!(decoder.gray.sorted_profile[0], 99.);
        assert!(decoder.requested.is_empty());
        assert_eq!(decoder.decode(&records, BarryGray::new(&[255]), 1, 1, 1,
            inputs.slots, 0, 0., false), 0);
        assert!(!decoder.complete);
        assert_eq!(decoder.stop_code, 1);
        let enabled = SymbologySet::EMPTY.with(Symbology::Code128);
        decoder.set_symbologies(enabled.into());
        decoder.reset_records();
        assert_eq!(decoder.requested, enabled);
        assert_eq!(decoder.numerics.requested, enabled);
        // A disabled gray phase cannot sample even invalid physical geometry.
        assert!(!decoder._region(&records, BarryGray::new(&[]), 0, 0, 0, &[],
            f64::INFINITY, true, true, f64::INFINITY, false));
        assert!(decoder.region_complete);
        assert_eq!(decoder.gray.sorted_profile[0], 99.);
        assert_eq!(decoder._region_opportunities(0, 0, 0), decoder.phase_end);
    }

    /// Disabled transported DM output must return before inspecting malformed
    /// corners or altering source/conflict/capacity state.
    #[test]
    fn disabled_transported_matrix_never_marks_source_or_enters_conflicts() {
        let mut records = RecordPool::new();
        let mut decoder = RegionDecoderKernel::new(&mut records);
        decoder.set_symbologies(SymbologySet::EMPTY.with(Symbology::QrCode).into());
        let mut result = MatrixJobResult::new();
        result.family = 1;
        result.complete = true;
        result.accepted = true;
        result.stop_code = 2;
        // Malformed disabled geometry must not be inspected by conflict policy.
        result.corners.fill(f64::NAN);
        decoder.commit_source_matrix(&records, &RefCell::new(result), &[f64::NAN; 8], 80, 80, 1);
        assert_eq!((decoder.count, decoder.source_read_count, decoder.stop_code), (0, 0, 0));
    }
}
