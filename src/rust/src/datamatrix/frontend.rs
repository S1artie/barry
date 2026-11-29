// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Image-to-ECC200 frontend with resumable source discovery and bounded hypotheses.
//! Image coordinates are pixel x/y (right/down); projective symbol coordinates span
//! 0..144 on both axes regardless of module count. Source discovery uses a frame
//! whose longest side is at most 640 pixels. Contrast and thresholds use gray levels.
//! Scratch belongs to this scanner and is reused, not a stable result snapshot.
//! Admission cutoffs yield cooperatively; the original absolute perf_counter deadline
//! remains an upper bound when advancing a scan. Localization is not payload proof.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Canonicalize four pixel x/y corners into destination[0..8], starting at minimum y/x with positive winding; reject short, nonfinite, tiny or nonconvex input. Destination requires eight elements and can be partially written on rejection.
pub fn barry_core__dm_canonical(source: &[f64], destination: &mut [f64]) -> bool {
    if (source.len() as i64) < 8_i64 {
        return false;
    }
    let mut start: i64 = 0_i64;
    let mut signed: f64 = 0.0_f64;
    let _i: i64 = 0_i64;
    let mut j: i64;
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let x: f64 = to_f64(&(source[crate::numeric::checked_scratch_index(2_i64 * i)]));
        let y: f64 = to_f64(&(source[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]));
        if (!f64_isfinite(x)) || (!f64_isfinite(y)) {
            return false;
        }
        signed += (x * to_f64(&(source[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)]))) - (y * to_f64(&(source[crate::numeric::checked_scratch_index(2_i64 * j)])));
        if (y < to_f64(&(source[crate::numeric::checked_scratch_index((2_i64 * start) + 1_i64)]))) || ((y == to_f64(&(source[crate::numeric::checked_scratch_index((2_i64 * start) + 1_i64)]))) && (x < to_f64(&(source[crate::numeric::checked_scratch_index(2_i64 * start)])))) {
            start = i;
        }
    }
    if (!f64_isfinite(signed)) || ((signed).abs() < 8.0_f64) {
        return false;
    }
    let direction: i64 = if signed > 0.0_f64 { 1_i64 } else { -1_i64 };
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = start + (direction * i); let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        { let __barry_value = to_f64(&(source[crate::numeric::checked_scratch_index(2_i64 * j)])); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); destination[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(source[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); destination[__barry_index] = __barry_value; };
    }
    for i in 0_i64..4_i64 {
        j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let k: i64 = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let ax: f64 = to_f64(&(destination[crate::numeric::checked_scratch_index(2_i64 * j)])) - to_f64(&(destination[crate::numeric::checked_scratch_index(2_i64 * i)]));
        let ay: f64 = to_f64(&(destination[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])) - to_f64(&(destination[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]));
        let bx: f64 = to_f64(&(destination[crate::numeric::checked_scratch_index(2_i64 * k)])) - to_f64(&(destination[crate::numeric::checked_scratch_index(2_i64 * j)]));
        let by: f64 = to_f64(&(destination[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])) - to_f64(&(destination[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)]));
        let cross: f64 = (ax * by) - (ay * bx);
        let length_squared: f64 = (ax * ax) + (ay * ay);
        if (!f64_isfinite(cross)) || (!f64_isfinite(length_squared)) || (cross <= 1.0_f64) || (length_squared < 9.0_f64) {
            return false;
        }
    }
    return true;
}

/// Scanner-retained ECC200 discovery/classification/decoding state. Not a shareable result container; mutable scratch and resumable cursors belong to one scanner operation.
#[derive(Debug)]
pub struct DataMatrixFrontend {
    /// Reusable projection and image-sampling backend.
    pub numerics: QRNumerics,
    /// Reusable ECC200 source/border numerical backend.
    pub source_numerics: DmNumerics,
    /// Independent matrix/payload validator; its output is overwritten by the next attempt.
    pub decoder: DmMatrixDecoder,
    /// Reusable grid-transition fitting workspace.
    pub grid_refiner: DataMatrixGridRefiner,
    /// Record-pool slots containing the published localization prefix.
    pub regions: RegionSlots,
    /// Published per-region module row counts. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub source_rows: crate::buffers::I64Buffer,
    /// Published per-region module column counts. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub source_columns: crate::buffers::I64Buffer,
    /// Current canonical pixel-space interleaved x/y quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub corners: crate::buffers::F64Buffer,
    /// Current coarse pixel-space quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub proposal: crate::buffers::F64Buffer,
    /// Physical-L pixel-space quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub l_proposal: crate::buffers::F64Buffer,
    /// Physical-L border support measurements. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub l_supports: crate::buffers::F64Buffer,
    /// Saved unrefined pixel-space quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub coarse_proposal: crate::buffers::F64Buffer,
    /// Oriented pixel-space quadrilateral for projection. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub oriented: crate::buffers::F64Buffer,
    /// Winning pixel-space quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub best_corners: crate::buffers::F64Buffer,
    /// Downsampled discovery gray frame. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub frame: crate::buffers::F64Buffer,
    /// Source-row run endpoints. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub ends: crate::buffers::I64Buffer,
    /// Run left x extents in discovery pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub run_left: crate::buffers::I64Buffer,
    /// Run right x extents in discovery pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub run_right: crate::buffers::I64Buffer,
    /// Run row indices in discovery pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub run_y: crate::buffers::I64Buffer,
    /// Union-find run parent indices. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub parent: crate::buffers::I64Buffer,
    /// Accumulated component pixel areas. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub area: crate::buffers::I64Buffer,
    /// Component root-to-selected-slot mapping. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub root_slot: crate::buffers::I64Buffer,
    /// Selected observation/component indices or flags. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub selected: crate::buffers::I64Buffer,
    /// Areas of selected components. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub selected_area: crate::buffers::I64Buffer,
    /// Per-component per-row minimum x extent. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub row_left: crate::buffers::I64Buffer,
    /// Per-component per-row maximum x extent. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub row_right: crate::buffers::I64Buffer,
    /// Pixel-space candidate convex-hull points. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub hull_points: crate::buffers::F64Buffer,
    /// Indices into convex-hull point storage. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub hull: crate::buffers::I64Buffer,
    /// Interleaved x/y sampling points. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub points: crate::buffers::F64Buffer,
    /// Sampled gray-level observations. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub values: crate::buffers::F64Buffer,
    /// Per-sample validity flags. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub valid: crate::buffers::I64Buffer,
    /// Source gray-level extrema and threshold scratch. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub levels: crate::buffers::F64Buffer,
    /// Border disagreement, threshold, contrast and polarity tuple. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub border_state: crate::buffers::F64Buffer,
    /// Line-fitting observation state. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub fit_state: crate::buffers::F64Buffer,
    /// Refined physical-L quadrilateral. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub l_refined: crate::buffers::F64Buffer,
    /// Refined L candidate module dimensions. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub l_refine_shapes: crate::buffers::I64Buffer,
    /// Refined L candidate fitting state. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub l_refine_state: crate::buffers::F64Buffer,
    /// Catalog layout IDs; -1 marks a skipped hypothesis. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub catalog_layouts: crate::buffers::I64Buffer,
    /// Prefix offsets delimiting concatenated catalog sample sets. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub catalog_offsets: crate::buffers::I64Buffer,
    /// Four border metrics per catalog hypothesis. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub catalog_states: crate::buffers::F64Buffer,
    /// Nine projective coefficients per catalog hypothesis. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub catalog_homographies: crate::buffers::F64Buffer,
    /// Catalog-specific physical-border joint estimates. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub catalog_joints: crate::buffers::F64Buffer,
    /// Transition-support votes per clock hypothesis. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub clock_votes: crate::buffers::I64Buffer,
    /// First supported transition positions. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub clock_first: crate::buffers::F64Buffer,
    /// Last supported transition positions. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub clock_last: crate::buffers::F64Buffer,
    /// Integer clock-voting scratch. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub clock_work: crate::buffers::I64Buffer,
    /// Nine coefficients mapping normalized symbol coordinates to pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub homography: crate::buffers::F64Buffer,
    /// Saved winning nine-coefficient projective mapping. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub best_homography: crate::buffers::F64Buffer,
    /// Fitted border-line coefficients. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub lines: crate::buffers::F64Buffer,
    /// Observed normal-track offsets in pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub offsets: crate::buffers::F64Buffer,
    /// Observed along-edge positions in pixels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub alongs: crate::buffers::F64Buffer,
    /// Ordered border support scratch. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub ordered: crate::buffers::F64Buffer,
    /// Row-major sampled modules: 0 background, 1 foreground, -1 unknown. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub matrix: crate::buffers::I64Buffer,
    /// Row-major module mean gray levels. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub gray: crate::buffers::F64Buffer,
    /// Per-module valid-sample evidence. Reusable internal scratch; only the active count/prefix is meaningful, and contents change during processing.
    pub evidence: crate::buffers::I64Buffer,
    /// Published region count, bounded by the requested limit and 128 slots.
    pub count: i64,
    /// Current symbol height in modules; zero when no result is exposed.
    pub rows: i64,
    /// Current symbol width in modules; zero when no result is exposed.
    pub columns: i64,
    /// Current foreground/background contrast in gray levels.
    pub contrast: f64,
    /// Current dimensionless border-fit disagreement.
    pub fit_error: f64,
    /// Current gray-level decision threshold.
    pub threshold: f64,
    /// Whether processing has not stopped prematurely; does not by itself indicate decode success.
    pub complete: bool,
    /// Stop reason: zero normally, one for deadline exhaustion; frontend also uses two for its fitted-candidate cap.
    pub stop_code: i64,
    /// Number of occupied run slots in source connectivity scratch.
    pub run_count: i64,
    /// Number of selected source components.
    pub component_count: i64,
    /// Downsampled discovery-frame width in pixels, at most 640.
    pub source_width: i64,
    /// Downsampled discovery-frame height in pixels, at most 640.
    pub source_height: i64,
    /// Foreground polarity: zero dark, one light.
    pub polarity: i64,
    /// Whether discovery has finished or terminally stopped (not necessarily complete).
    pub source_done: bool,
    /// Original absolute perf_counter deadline captured by start_locate.
    pub source_deadline: f64,
    /// Original image width in pixels, fixed across resumptions.
    pub source_image_width: i64,
    /// Original image height in pixels, fixed across resumptions.
    pub source_image_height: i64,
    /// Original image row stride in bytes.
    pub source_stride: i64,
    /// Clamped published region limit in 0..128.
    pub source_limit: i64,
    /// Resumable source-preparation phase cursor; stages below seven precede classification.
    pub source_stage: i64,
    /// Next discovery-frame row to process.
    pub source_row: i64,
    /// Cursor within the active bounded source work phase.
    pub source_index: i64,
    /// Active source polarity/threshold pass.
    pub source_pass: i64,
    /// Start of the preceding row run range for connectivity.
    pub source_previous_start: i64,
    /// End of the preceding row run range for connectivity.
    pub source_previous_stop: i64,
    /// Run-admission progress within the current source pass.
    pub source_run_admissions: i64,
    /// Next selected component slot to classify.
    pub source_slot: i64,
    /// Count of accepted fitted candidates; discovery stops at 32.
    pub source_fitted: i64,
    /// Whether a component classification is pending across resumptions.
    pub source_candidate_active: bool,
    /// Gray-level threshold for the active source pass.
    pub source_threshold: f64,
    /// Initial source threshold; reset default is 127.5 gray levels.
    pub source_baseline_threshold: f64,
    /// Cursor selecting baseline/histogram threshold alternatives.
    pub source_threshold_mode: i64,
    /// Whether histogram-derived threshold alternatives are available.
    pub source_thresholds_ready: bool,
    /// Histogram global threshold in gray levels; reset default 127.5.
    pub source_global_threshold: f64,
    /// Dark-side histogram threshold in gray levels; reset default 127.5.
    pub source_dark_threshold: f64,
    /// Light-side histogram threshold in gray levels; reset default 127.5.
    pub source_light_threshold: f64,
    /// Polarity of the last published source candidate.
    pub source_last_polarity: i64,
    /// Next layout/orientation hypothesis in the bounded classification search.
    pub classify_cursor: i64,
    /// Whether refined proposal geometry is available.
    pub classify_refined_available: bool,
    /// Whether physical-L geometry is available.
    pub classify_l_available: bool,
    /// Hypothesis cursor limit: reset 240, or 226 when the L path is enabled.
    pub classify_limit: i64,
    /// Fragment candidate slot; -1 means none.
    pub classify_fragment_slot: i64,
    /// Fragment clock hypothesis; -1 means none.
    pub classify_fragment_clock: i64,
    /// Number of valid fitted border-support observations.
    pub support_count: i64,
    /// Selected L clock corner; -1 means absent.
    pub l_clock_corner: i64,
    /// Estimated left solid-border depth in proposal geometry.
    pub l_depth_left: f64,
    /// Estimated bottom solid-border depth in proposal geometry.
    pub l_depth_bottom: f64,
    /// Winning dimensionless border error; initial rejection bound 0.181.
    pub classify_best_error: f64,
    /// Winning module rows; zero means no winning layout.
    pub classify_best_rows: i64,
    /// Winning module columns; zero means no winning layout.
    pub classify_best_columns: i64,
    /// Winning contrast in gray levels.
    pub classify_best_contrast: f64,
    /// Winning threshold in gray levels; reset default 127.5.
    pub classify_best_threshold: f64,
    /// Winning dark/light foreground polarity.
    pub classify_best_polarity: i64,
    /// Permanent closed state; subsequent processing is invalid.
    pub closed: bool,
}

impl DataMatrixFrontend {
    /// Allocate zeroed floating-point scratch once for frontend construction.
    #[inline(always)]
    fn zeros_f64(count: usize) -> crate::buffers::F64Buffer {
        crate::buffers::filled_f64(0.0, count)
    }

    /// Allocate zeroed integer scratch once for frontend construction.
    #[inline(always)]
    fn zeros_i64(count: usize) -> crate::buffers::I64Buffer {
        crate::buffers::filled_i64(0, count)
    }

    /// Construct the reusable workspace and initialize empty output/progress state; allocation occurs here rather than per hypothesis.
    pub fn new(records: &mut RecordPool) -> Self {
        Self {
            numerics: QRNumerics::new(),
            source_numerics: DmNumerics::new(),
            decoder: DmMatrixDecoder::new(),
            grid_refiner: DataMatrixGridRefiner::new(),
            regions: barry_core__cnn_region_slots(records, 128_i64),
            source_rows: Self::zeros_i64(usize::try_from(128_i64).expect("negative capacity")),
            source_columns: Self::zeros_i64(usize::try_from(128_i64).expect("negative capacity")),
            corners: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            proposal: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            l_proposal: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            l_supports: Self::zeros_f64(usize::try_from(48_i64).expect("negative capacity")),
            coarse_proposal: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            oriented: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            best_corners: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            frame: Self::zeros_f64(usize::try_from(409600_i64).expect("negative capacity")),
            ends: Self::zeros_i64(usize::try_from(642_i64).expect("negative capacity")),
            run_left: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            run_right: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            run_y: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            parent: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            area: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            root_slot: Self::zeros_i64(usize::try_from(65536_i64).expect("negative capacity")),
            selected: Self::zeros_i64(usize::try_from(128_i64).expect("negative capacity")),
            selected_area: Self::zeros_i64(usize::try_from(128_i64).expect("negative capacity")),
            row_left: Self::zeros_i64(usize::try_from(81920_i64).expect("negative capacity")),
            row_right: Self::zeros_i64(usize::try_from(81920_i64).expect("negative capacity")),
            hull_points: Self::zeros_f64(usize::try_from(2564_i64).expect("negative capacity")),
            hull: Self::zeros_i64(usize::try_from(2564_i64).expect("negative capacity")),
            points: Self::zeros_f64(usize::try_from(34752_i64).expect("negative capacity")),
            values: Self::zeros_f64(usize::try_from(2048_i64).expect("negative capacity")),
            valid: Self::zeros_i64(usize::try_from(2048_i64).expect("negative capacity")),
            levels: Self::zeros_f64(usize::try_from(2_i64).expect("negative capacity")),
            border_state: Self::zeros_f64(usize::try_from(4_i64).expect("negative capacity")),
            fit_state: Self::zeros_f64(usize::try_from(2_i64).expect("negative capacity")),
            l_refined: Self::zeros_f64(usize::try_from(8_i64).expect("negative capacity")),
            l_refine_shapes: Self::zeros_i64(usize::try_from(4_i64).expect("negative capacity")),
            l_refine_state: Self::zeros_f64(usize::try_from(12_i64).expect("negative capacity")),
            catalog_layouts: Self::zeros_i64(usize::try_from(30_i64).expect("negative capacity")),
            catalog_offsets: Self::zeros_i64(usize::try_from(31_i64).expect("negative capacity")),
            catalog_states: Self::zeros_f64(usize::try_from(120_i64).expect("negative capacity")),
            catalog_homographies: Self::zeros_f64(usize::try_from(270_i64).expect("negative capacity")),
            catalog_joints: Self::zeros_f64(usize::try_from(60_i64).expect("negative capacity")),
            clock_votes: Self::zeros_i64(usize::try_from(1025_i64).expect("negative capacity")),
            clock_first: Self::zeros_f64(usize::try_from(1025_i64).expect("negative capacity")),
            clock_last: Self::zeros_f64(usize::try_from(1025_i64).expect("negative capacity")),
            clock_work: Self::zeros_i64(usize::try_from(1026_i64).expect("negative capacity")),
            homography: Self::zeros_f64(usize::try_from(9_i64).expect("negative capacity")),
            best_homography: Self::zeros_f64(usize::try_from(9_i64).expect("negative capacity")),
            lines: Self::zeros_f64(usize::try_from(12_i64).expect("negative capacity")),
            offsets: Self::zeros_f64(usize::try_from(24_i64).expect("negative capacity")),
            alongs: Self::zeros_f64(usize::try_from(24_i64).expect("negative capacity")),
            ordered: Self::zeros_f64(usize::try_from(4_i64).expect("negative capacity")),
            matrix: Self::zeros_i64(usize::try_from(20736_i64).expect("negative capacity")),
            gray: Self::zeros_f64(usize::try_from(20736_i64).expect("negative capacity")),
            evidence: Self::zeros_i64(usize::try_from(20736_i64).expect("negative capacity")),
            count: 0_i64,
            rows: 0_i64,
            columns: 0_i64,
            contrast: 0.0_f64,
            fit_error: 0.0_f64,
            threshold: 127.5_f64,
            complete: true,
            stop_code: 0_i64,
            run_count: 0_i64,
            component_count: 0_i64,
            source_width: 0_i64,
            source_height: 0_i64,
            polarity: 0_i64,
            source_done: true,
            source_deadline: 0.0_f64,
            source_image_width: 0_i64,
            source_image_height: 0_i64,
            source_stride: 0_i64,
            source_limit: 0_i64,
            source_stage: 0_i64,
            source_row: 0_i64,
            source_index: 0_i64,
            source_pass: 0_i64,
            source_previous_start: 0_i64,
            source_previous_stop: 0_i64,
            source_run_admissions: 0_i64,
            source_slot: 0_i64,
            source_fitted: 0_i64,
            source_candidate_active: false,
            source_threshold: 127.5_f64,
            source_baseline_threshold: 127.5_f64,
            source_threshold_mode: 0_i64,
            source_thresholds_ready: false,
            source_global_threshold: 127.5_f64,
            source_dark_threshold: 127.5_f64,
            source_light_threshold: 127.5_f64,
            source_last_polarity: 0_i64,
            classify_cursor: 0_i64,
            classify_refined_available: false,
            classify_l_available: false,
            classify_limit: 240_i64,
            classify_fragment_slot: -1_i64,
            classify_fragment_clock: -1_i64,
            support_count: 0_i64,
            l_clock_corner: -1_i64,
            l_depth_left: 0.0_f64,
            l_depth_bottom: 0.0_f64,
            classify_best_error: 0.181_f64,
            classify_best_rows: 0_i64,
            classify_best_columns: 0_i64,
            classify_best_contrast: 0.0_f64,
            classify_best_threshold: 127.5_f64,
            classify_best_polarity: 0_i64,
            closed: false,
        }
    }

    /// Reset per-operation progress and decoder output without reallocating workspace; panic after close.
    pub fn _reset(&mut self) {
        if self.closed {
            panic!("{}", "Data Matrix frontend is closed".to_string());
        }
        { let __barry_value = 0_i64; self.count = __barry_value; };
        { let __barry_value = 0_i64; self.rows = __barry_value; };
        { let __barry_value = 0_i64; self.columns = __barry_value; };
        { let __barry_value = 0.0_f64; self.contrast = __barry_value; };
        { let __barry_value = 0.0_f64; self.fit_error = __barry_value; };
        { let __barry_value = true; self.complete = __barry_value; };
        { let __barry_value = 0_i64; self.stop_code = __barry_value; };
        { let __barry_value = 0_i64; self.run_count = __barry_value; };
        { let __barry_value = 0_i64; self.component_count = __barry_value; };
        { let __barry_value = 0_i64; self.polarity = __barry_value; };
        { let __barry_value = true; self.source_done = __barry_value; };
        { let __barry_value = 0_i64; self.source_stage = __barry_value; };
        { let __barry_value = 0_i64; self.source_row = __barry_value; };
        { let __barry_value = 0_i64; self.source_index = __barry_value; };
        { let __barry_value = 0_i64; self.source_pass = __barry_value; };
        { let __barry_value = 127.5_f64; self.source_baseline_threshold = __barry_value; };
        { let __barry_value = 0_i64; self.source_threshold_mode = __barry_value; };
        { let __barry_value = false; self.source_thresholds_ready = __barry_value; };
        { let __barry_value = 127.5_f64; self.source_global_threshold = __barry_value; };
        { let __barry_value = 127.5_f64; self.source_dark_threshold = __barry_value; };
        { let __barry_value = 127.5_f64; self.source_light_threshold = __barry_value; };
        { let __barry_value = 0_i64; self.support_count = __barry_value; };
        { let __barry_value = -1_i64; self.l_clock_corner = __barry_value; };
        { let __barry_value = 0.0_f64; self.l_depth_left = __barry_value; };
        { let __barry_value = 0.0_f64; self.l_depth_bottom = __barry_value; };
        { let __barry_value = 0_i64; self.source_previous_start = __barry_value; };
        { let __barry_value = 0_i64; self.source_previous_stop = __barry_value; };
        { let __barry_value = 0_i64; self.source_run_admissions = __barry_value; };
        { let __barry_value = 0_i64; self.source_slot = __barry_value; };
        { let __barry_value = 0_i64; self.source_fitted = __barry_value; };
        { let __barry_value = false; self.source_candidate_active = __barry_value; };
        { let __barry_value = 0_i64; self.source_last_polarity = __barry_value; };
        self._reset_classification();
        for i in 0_i64..8_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
        }
        self.decoder._reset_output();
        { let __barry_value = true; self.decoder.complete = __barry_value; };
        { let __barry_value = 0_i64; self.decoder.stop_code = __barry_value; };
        { let __barry_value = 0_i64; self.decoder.error_code = __barry_value; };
    }

    /// Check the active absolute deadline and record incomplete/stop state when exhausted.
    pub fn _expired(&mut self, deadline: f64) -> bool {
        if perf_counter() >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return true;
        }
        return false;
    }

    /// Restore classification cursors and absent best-layout defaults while retaining buffers.
    pub fn _reset_classification(&mut self) {
        { let __barry_value = 0_i64; self.classify_cursor = __barry_value; };
        { let __barry_value = false; self.classify_refined_available = __barry_value; };
        { let __barry_value = false; self.classify_l_available = __barry_value; };
        { let __barry_value = 240_i64; self.classify_limit = __barry_value; };
        { let __barry_value = -1_i64; self.classify_fragment_slot = __barry_value; };
        { let __barry_value = -1_i64; self.classify_fragment_clock = __barry_value; };
        { let __barry_value = 0.181_f64; self.classify_best_error = __barry_value; };
        { let __barry_value = 0_i64; self.classify_best_rows = __barry_value; };
        { let __barry_value = 0_i64; self.classify_best_columns = __barry_value; };
        { let __barry_value = 0.0_f64; self.classify_best_contrast = __barry_value; };
        { let __barry_value = 127.5_f64; self.classify_best_threshold = __barry_value; };
        { let __barry_value = 0_i64; self.classify_best_polarity = __barry_value; };
        let _i: i64;
        for i in 0_i64..4_i64 {
            { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.l_refine_shapes[__barry_index] = __barry_value; };
        }
        for i in 0_i64..12_i64 {
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.l_refine_state[__barry_index] = __barry_value; };
        }
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.l_refine_state[__barry_index] = __barry_value; };
        { let __barry_value = 1.0_f64; let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.l_refine_state[__barry_index] = __barry_value; };
    }

    /// Initialize a new coarse proposal and enable the optional physical-L hypothesis path.
    pub fn _prepare_classification(&mut self, with_l: bool) {
        self._reset_classification();
        { let __barry_value = with_l; self.classify_l_available = __barry_value; };
        { let __barry_value = if with_l { 226_i64 } else { 240_i64 }; self.classify_limit = __barry_value; };
        for i in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.coarse_proposal[__barry_index] = __barry_value; };
        }
    }

    /// Distinguish terminal absolute-deadline exhaustion from cooperative admission cutoff; only the former marks incomplete.
    pub fn _admitted(&mut self, deadline: f64, admit_until: f64) -> bool {
        let now: f64 = perf_counter();
        if now >= deadline {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = 1_i64; self.stop_code = __barry_value; };
            return false;
        }
        return now < admit_until;
    }

    /// Validate borrowed grayscale span with byte stride at least width; final-row padding is not required and invalid spans panic.
    pub(crate) fn _image(&self, pixels: BarryGray, width: i64, height: i64, stride: i64) {
        if (width < 1_i64) || (height < 1_i64) || (stride < width) || ((pixels.len() as i64) < width) || ((height - 1_i64) > ({ let __barry_left: i64 = pixels.len() as i64 - width; let __barry_right: i64 = stride; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })) {
            panic!("{}", "invalid grayscale image span".to_string());
        }
    }

    /// Find a source run component root and compress its parent path in scanner-retained scratch.
    pub fn _root(&mut self, mut index: i64) -> i64 {
        let mut root: i64 = to_i64(&(to_i64(&(self.parent[crate::numeric::checked_scratch_index(index)]))));
        while to_i64(&(to_i64(&(self.parent[crate::numeric::checked_scratch_index(root)])))) != root {
            root = to_i64(&(to_i64(&(self.parent[crate::numeric::checked_scratch_index(root)]))));
        }
        while to_i64(&(to_i64(&(self.parent[crate::numeric::checked_scratch_index(index)])))) != root {
            let following: i64 = to_i64(&(to_i64(&(self.parent[crate::numeric::checked_scratch_index(index)]))));
            { let __barry_value = root; let __barry_index = crate::numeric::checked_scratch_index(index); self.parent[__barry_index] = __barry_value; };
            index = following;
        }
        return root;
    }

    /// Advance bounded source-frame sampling, run grouping and component preparation; retain cursors when admission yields.
    pub(crate) fn _advance_source(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64) -> bool {
        let sw: i64 = self.source_width;
        let sh: i64 = self.source_height;
        let mut admitted: i64 = 0_i64;
        let mut y: i64 = 0_i64;
        while self.source_stage < 7_i64 {
            if admitted >= 16_i64 {
                return false;
            }
            admitted += 1_i64;
            if !self._admitted(deadline, admit_until) {
                return false;
            }
            let stop: i64;
            if self.source_stage == 0_i64 {
                y = self.source_row;
                if y >= sh {
                    { let __barry_value = 1_i64; self.source_stage = __barry_value; };
                    continue;
                }
                let sx: f64 = (to_f64(&(width)) as f64) / (to_f64(&(sw)) as f64);
                let sy: f64 = (to_f64(&(height)) as f64) / (to_f64(&(sh)) as f64);
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = sx * 0.5_f64; let __barry_arg_5 = (to_f64(&(y)) + 0.5_f64) * sy; let __barry_arg_6 = sx; let __barry_arg_7 = 0.0_f64; let __barry_arg_8 = sw; let __barry_arg_11 = deadline; self.numerics.sample_line(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.values, &mut self.valid, __barry_arg_11) } {
                    self._expired(deadline);
                    return false;
                }
                if !{ let __barry_arg_1 = sw; let __barry_arg_3 = y * sw; let __barry_arg_4 = deadline; self.source_numerics.store_row(&self.values, __barry_arg_1, &mut self.frame, __barry_arg_3, __barry_arg_4) } {
                    self._expired(deadline);
                    return false;
                }
                self.source_row += 1_i64;
            } else if self.source_stage == 1_i64 {
                if !{ let __barry_arg_1 = sw * sh; let __barry_arg_3 = deadline; self.source_numerics.extrema(&self.frame, __barry_arg_1, &mut self.levels, __barry_arg_3) } {
                    self._expired(deadline);
                    return false;
                }
                let low: f64 = to_f64(&(to_f64(&(self.levels[crate::numeric::checked_scratch_index(0_i64)]))));
                let high: f64 = to_f64(&(to_f64(&(self.levels[crate::numeric::checked_scratch_index(1_i64)]))));
                if (high - low) < 20.0_f64 {
                    { let __barry_value = true; self.source_done = __barry_value; };
                    return false;
                }
                { let __barry_value = (high + low) * 0.5_f64; self.source_threshold = __barry_value; };
                { let __barry_value = self.source_threshold; self.source_baseline_threshold = __barry_value; };
                { let __barry_value = self.source_threshold; self.threshold = __barry_value; };
                { let __barry_value = 2_i64; self.source_stage = __barry_value; };
                { let __barry_value = 0_i64; self.source_row = __barry_value; };
            } else if self.source_stage == 2_i64 {
                y = self.source_row;
                if y >= sh {
                    { let __barry_value = 3_i64; self.source_stage = __barry_value; };
                    { let __barry_value = 0_i64; self.source_index = __barry_value; };
                    { let __barry_value = 0_i64; self.component_count = __barry_value; };
                    continue;
                }
                let n: i64 = { let __barry_arg_1 = y * sw; let __barry_arg_2 = sw; let __barry_arg_3 = self.source_threshold; let __barry_arg_5 = deadline; let __barry_arg_6 = self.source_pass; self.source_numerics.row_runs(&self.frame, __barry_arg_1, __barry_arg_2, __barry_arg_3, &mut self.ends, __barry_arg_5, __barry_arg_6) };
                if n < 0_i64 {
                    self._expired(deadline);
                    return false;
                }
                if (self.source_run_admissions + n) > 65536_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 2_i64; self.stop_code = __barry_value; };
                    { let __barry_value = true; self.source_done = __barry_value; };
                    return false;
                }
                self.source_run_admissions += n;
                let current_start: i64 = self.run_count;
                let mut cursor: i64 = self.source_previous_start;
                let _j: i64 = 0_i64;
                for j in 0_i64..n {
                    let left: i64 = to_i64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index(2_i64 * j)]))));
                    let right: i64 = to_i64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)]))));
                    let index: i64 = self.run_count;
                    { let __barry_value = left; let __barry_index = crate::numeric::checked_scratch_index(index); self.run_left[__barry_index] = __barry_value; };
                    { let __barry_value = right; let __barry_index = crate::numeric::checked_scratch_index(index); self.run_right[__barry_index] = __barry_value; };
                    { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index(index); self.run_y[__barry_index] = __barry_value; };
                    { let __barry_value = index; let __barry_index = crate::numeric::checked_scratch_index(index); self.parent[__barry_index] = __barry_value; };
                    { let __barry_value = right - left; let __barry_index = crate::numeric::checked_scratch_index(index); self.area[__barry_index] = __barry_value; };
                    let left_contact: i64 = if left == 0_i64 { 1_i64 } else { 0_i64 };
                    let right_contact: i64 = if right == sw { 2_i64 } else { 0_i64 };
                    let top_contact: i64 = if y == 0_i64 { 4_i64 } else { 0_i64 };
                    let bottom_contact: i64 = if y == (sh - 1_i64) { 8_i64 } else { 0_i64 };
                    { let __barry_value = ((left_contact | right_contact) | top_contact) | bottom_contact; let __barry_index = crate::numeric::checked_scratch_index(index); self.root_slot[__barry_index] = __barry_value; };
                    self.run_count += 1_i64;
                    while (cursor < self.source_previous_stop) && (to_i64(&(to_i64(&(self.run_right[crate::numeric::checked_scratch_index(cursor)])))) < left) {
                        cursor += 1_i64;
                    }
                    let mut p: i64 = cursor;
                    let mut a: i64 = index;
                    while (p < self.source_previous_stop) && (to_i64(&(to_i64(&(self.run_left[crate::numeric::checked_scratch_index(p)])))) <= right) {
                        let mut b: i64 = self._root(p);
                        if a != b {
                            if b < a {
                                let __swap_tmp = a.clone();
                                a = b.clone();
                                b = __swap_tmp;
                            }
                            { let __barry_value = a; let __barry_index = crate::numeric::checked_scratch_index(b); self.parent[__barry_index] = __barry_value; };
                            { let __barry_value = to_i64(&(to_i64(&(self.area[crate::numeric::checked_scratch_index(a)])))) + to_i64(&(to_i64(&(self.area[crate::numeric::checked_scratch_index(b)])))); let __barry_index = crate::numeric::checked_scratch_index(a); self.area[__barry_index] = __barry_value; };
                            { let __barry_value = to_i64(&(to_i64(&(self.root_slot[crate::numeric::checked_scratch_index(a)])))) | to_i64(&(to_i64(&(self.root_slot[crate::numeric::checked_scratch_index(b)])))); let __barry_index = crate::numeric::checked_scratch_index(a); self.root_slot[__barry_index] = __barry_value; };
                        }
                        p += 1_i64;
                    }
                }
                { let __barry_value = current_start; self.source_previous_start = __barry_value; };
                { let __barry_value = self.run_count; self.source_previous_stop = __barry_value; };
                self.source_row += 1_i64;
            } else if self.source_stage == 3_i64 {
                stop = minimum(self.run_count, self.source_index + 128_i64);
                let selected_count: i64 = { let __barry_arg_3 = self.source_index; let __barry_arg_4 = stop - self.source_index; let __barry_arg_5 = self.run_count; let __barry_arg_8 = self.component_count; let __barry_arg_9 = deadline; self.source_numerics.components(&mut self.parent, &self.area, &self.root_slot, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.selected, &mut self.selected_area, __barry_arg_8, __barry_arg_9) };
                if selected_count < 0_i64 {
                    self._expired(deadline);
                    return false;
                }
                { let __barry_value = selected_count; self.component_count = __barry_value; };
                { let __barry_value = stop; self.source_index = __barry_value; };
                if self.source_index == self.run_count {
                    { let __barry_value = 4_i64; self.source_stage = __barry_value; };
                    { let __barry_value = 0_i64; self.source_index = __barry_value; };
                }
            } else if self.source_stage == 4_i64 {
                stop = minimum(self.run_count, self.source_index + 256_i64);
                if !{ let __barry_arg_1 = self.source_index; let __barry_arg_2 = stop - self.source_index; let __barry_arg_3 = self.run_count; let __barry_arg_4 = deadline; self.source_numerics.clear_slots(&mut self.root_slot, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
                    self._expired(deadline);
                    return false;
                }
                { let __barry_value = stop; self.source_index = __barry_value; };
                if self.source_index == self.run_count {
                    { let __barry_value = 5_i64; self.source_stage = __barry_value; };
                    { let __barry_value = 0_i64; self.source_index = __barry_value; };
                }
            } else if self.source_stage == 5_i64 {
                if self.source_index >= self.component_count {
                    { let __barry_value = 6_i64; self.source_stage = __barry_value; };
                    { let __barry_value = 0_i64; self.source_index = __barry_value; };
                    continue;
                }
                let slot: i64 = self.source_index;
                { let __barry_value = slot; let __barry_index = crate::numeric::checked_scratch_index(to_i64(&(to_i64(&(self.selected[crate::numeric::checked_scratch_index(slot)]))))); self.root_slot[__barry_index] = __barry_value; };
                if !{ let __barry_arg_2 = slot; let __barry_arg_3 = sh; let __barry_arg_4 = sw; let __barry_arg_5 = deadline; self.source_numerics.prepare_rows(&mut self.row_left, &mut self.row_right, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
                    self._expired(deadline);
                    return false;
                }
                { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(512_i64 + slot); self.ends[__barry_index] = __barry_value; };
                self.source_index += 1_i64;
            } else {
                stop = minimum(self.run_count, self.source_index + 256_i64);
                if !{ let __barry_arg_5 = self.source_index; let __barry_arg_6 = stop - self.source_index; let __barry_arg_7 = self.run_count; let __barry_arg_8 = sh; let __barry_arg_9 = sw; let __barry_arg_12 = deadline; self.source_numerics.aggregate_rows(&self.parent, &self.root_slot, &self.run_y, &self.run_left, &self.run_right, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, &mut self.row_left, &mut self.row_right, __barry_arg_12) } {
                    self._expired(deadline);
                    return false;
                }
                { let __barry_value = stop; self.source_index = __barry_value; };
                if self.source_index == self.run_count {
                    { let __barry_value = 7_i64; self.source_stage = __barry_value; };
                    { let __barry_value = 0_i64; self.source_slot = __barry_value; };
                    { let __barry_value = false; self.source_candidate_active = __barry_value; };
                }
            }
        }
        return true;
    }

    /// Return the signed cross product of three hull points for convex-hull orientation.
    pub fn _cross(&self, a: i64, b: i64, c: i64) -> f64 {
        let ax: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * b)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))));
        let ay: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * b) + 1_i64)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)]))));
        let bx: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * c)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * b)]))));
        let by: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * c) + 1_i64)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * b) + 1_i64)]))));
        return (ax * by) - (ay * bx);
    }

    /// Build a convex component quadrilateral from row extents and map it back to original-image pixels.
    pub fn _component_quad(&mut self, slot: i64, width: i64, height: i64, deadline: f64) -> bool {
        { let __barry_value = 0_i64; self.support_count = __barry_value; };
        let sw: i64 = self.source_width;
        let sh: i64 = self.source_height;
        let mut n: i64 = 0_i64;
        let mut previous_left: i64 = sw;
        let mut previous_right: i64 = 0_i64;
        let _y: i64 = 0_i64;
        for y in 0_i64..(sh + 1_i64) {
            if (({ let __barry_left: i64 = y; let __barry_right: i64 = 64_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired(deadline) {
                return false;
            }
            let mut left: i64 = sw;
            let mut right: i64 = 0_i64;
            if y < sh {
                left = to_i64(&(to_i64(&(self.row_left[crate::numeric::checked_scratch_index((slot * 640_i64) + y)]))));
                right = to_i64(&(to_i64(&(self.row_right[crate::numeric::checked_scratch_index((slot * 640_i64) + y)]))));
            }
            let low: i64 = minimum(left, previous_left);
            let high: i64 = maximum(right, previous_right);
            if low < high {
                { let __barry_value = ((to_f64(&(low)) * to_f64(&(width))) as f64) / (to_f64(&(sw)) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); self.hull_points[__barry_index] = __barry_value; };
                { let __barry_value = ((to_f64(&(y)) * to_f64(&(height))) as f64) / (to_f64(&(sh)) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); self.hull_points[__barry_index] = __barry_value; };
                n += 1_i64;
                { let __barry_value = ((to_f64(&(high)) * to_f64(&(width))) as f64) / (to_f64(&(sw)) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * n); self.hull_points[__barry_index] = __barry_value; };
                { let __barry_value = ((to_f64(&(y)) * to_f64(&(height))) as f64) / (to_f64(&(sh)) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * n) + 1_i64); self.hull_points[__barry_index] = __barry_value; };
                n += 1_i64;
            }
            previous_left = left;
            previous_right = right;
        }
        if n < 4_i64 {
            return false;
        }
        let mut used: i64 = 0_i64;
        let _i: i64 = 0_i64;
        for i in 0_i64..n {
            while (used >= 2_i64) && (self._cross(to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(used - 2_i64)])))), to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(used - 1_i64)])))), i) <= 0.0_f64) {
                used -= 1_i64;
            }
            { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(used); self.hull[__barry_index] = __barry_value; };
            used += 1_i64;
        }
        let lower: i64 = used + 1_i64;
        let mut i: i64 = n - 2_i64;
        while i > (-1_i64) {
            while (used >= lower) && (self._cross(to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(used - 2_i64)])))), to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(used - 1_i64)])))), i) <= 0.0_f64) {
                used -= 1_i64;
            }
            { let __barry_value = i; let __barry_index = crate::numeric::checked_scratch_index(used); self.hull[__barry_index] = __barry_value; };
            used += 1_i64;
            i -= 1 as i64;
        }
        used -= 1_i64;
        { let __barry_value = used; self.support_count = __barry_value; };
        if used < 4_i64 {
            return false;
        }
        let mut tolerance: f64 = 0.0_f64;
        let mut a: i64;
        let mut b: i64;
        let _j: i64;
        for side in 0_i64..4_i64 {
            if self._expired(deadline) {
                return false;
            }
            if side == 0_i64 {
                tolerance = 1.25_f64 * maximum((to_f64(&(width)) as f64) / (to_f64(&(sw)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(sh)) as f64));
            }
            let mut best_length: f64 = 0.0_f64;
            let mut best_support: f64 = 0.0_f64;
            let mut selected: i64 = -1_i64;
            let mut dx: f64;
            let mut dy: f64;
            for i in 0_i64..used {
                a = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(i)]))));
                b = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index({ let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = used; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })]))));
                dx = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * b)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))));
                dy = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * b) + 1_i64)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)]))));
                let mut length: f64 = 0.0_f64;
                if side == 0_i64 {
                    length = sqrt((dx * dx) + (dy * dy));
                    { let __barry_value = length; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.gray[__barry_index] = __barry_value; };
                } else {
                    length = to_f64(&(to_f64(&(self.gray[crate::numeric::checked_scratch_index(2_i64 * i)]))));
                }
                if length <= 0.0_f64 {
                    continue;
                }
                let mut distinct: bool = true;
                for j in 0_i64..side {
                    if ((((dy * to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * j)]))))) - (dx * to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * j) + 1_i64)])))))) as f64) / (length as f64)) > 0.98_f64 {
                        distinct = false;
                        break;
                    }
                }
                if distinct {
                    let mut support: f64 = 0.0_f64;
                    if side == 0_i64 {
                        let nx: f64 = (dy as f64) / (length as f64);
                        let ny: f64 = ((-dx) as f64) / (length as f64);
                        let constant: f64 = (nx * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))))) + (ny * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)])))));
                        let mut first_along: f64 = 1e+300_f64;
                        let mut last_along: f64 = -1e+300_f64;
                        for k in 0_i64..used {
                            let p: i64 = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(k)]))));
                            let px: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * p)]))));
                            let py: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)]))));
                            if ((((nx * px) + (ny * py)) - constant)).abs() <= tolerance {
                                let along: f64 = (((dx * px) + (dy * py)) as f64) / (length as f64);
                                first_along = minimum(first_along, along);
                                last_along = maximum(last_along, along);
                            }
                        }
                        support = last_along - first_along;
                        { let __barry_value = support; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.gray[__barry_index] = __barry_value; };
                    } else {
                        support = to_f64(&(to_f64(&(self.gray[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
                    }
                    if support > best_support {
                        best_support = support;
                        best_length = length;
                        selected = i;
                    }
                }
            }
            if selected < 0_i64 {
                return false;
            }
            a = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(selected)]))));
            b = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index({ let __barry_left: i64 = selected + 1_i64; let __barry_right: i64 = used; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })]))));
            dx = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * b)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))));
            dy = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * b) + 1_i64)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)]))));
            { let __barry_value = (dy as f64) / (best_length as f64); let __barry_index = crate::numeric::checked_scratch_index(3_i64 * side); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = ((-dx) as f64) / (best_length as f64); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * side) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = (((dy * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))))) - (dx * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)])))))) as f64) / (best_length as f64); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * side) + 2_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(selected)); let __barry_index = crate::numeric::checked_scratch_index(side); self.ordered[__barry_index] = __barry_value; };
        }
        for i in 0_i64..4_i64 {
            let mut first: i64 = 0_i64;
            for j in 1_i64..4_i64 {
                if to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(j)])))) < to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(first)])))) {
                    first = j;
                }
            }
            { let __barry_value = to_f64(&(first)); let __barry_index = crate::numeric::checked_scratch_index(i); self.offsets[__barry_index] = __barry_value; };
            { let __barry_value = 1e+300_f64; let __barry_index = crate::numeric::checked_scratch_index(first); self.ordered[__barry_index] = __barry_value; };
        }
        for i in 0_i64..4_i64 {
            a = to_i64(&(to_f64(&(self.offsets[crate::numeric::checked_scratch_index({ let __barry_left: i64 = i + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })]))));
            b = to_i64(&(to_f64(&(self.offsets[crate::numeric::checked_scratch_index(i)]))));
            let ax: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * a)]))));
            let ay: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * a) + 1_i64)]))));
            let ac: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * a) + 2_i64)]))));
            let bx: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * b)]))));
            let by: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * b) + 1_i64)]))));
            let bc: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * b) + 2_i64)]))));
            let determinant: f64 = (ax * by) - (ay * bx);
            if (determinant).abs() < 0.1_f64 {
                return false;
            }
            { let __barry_value = (((ac * by) - (ay * bc)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
            { let __barry_value = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
        }
        return barry_core__dm_canonical(&self.oriented, &mut self.proposal);
    }

    /// Infer a physical solid-border L proposal from component support and image observations.
    pub(crate) fn _component_l(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        { let __barry_value = -1_i64; self.l_clock_corner = __barry_value; };
        { let __barry_value = 0.0_f64; self.l_depth_left = __barry_value; };
        { let __barry_value = 0.0_f64; self.l_depth_bottom = __barry_value; };
        let used: i64 = self.support_count;
        if used < 3_i64 {
            return false;
        }
        let scale: f64 = maximum((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64));
        let mut low_x: f64 = 1e+300_f64;
        let mut high_x: f64 = -1e+300_f64;
        let mut low_y: f64 = 1e+300_f64;
        let mut high_y: f64 = -1e+300_f64;
        let _k: i64;
        let mut p: i64;
        let mut px: f64;
        let mut py: f64;
        for k in 0_i64..used {
            p = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(k)]))));
            px = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * p)]))));
            py = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)]))));
            low_x = minimum(low_x, px);
            high_x = maximum(high_x, px);
            low_y = minimum(low_y, py);
            high_y = maximum(high_y, py);
        }
        let minimum: f64 = maximum(6.0_f64 * scale, 0.08_f64 * maximum(high_x - low_x, high_y - low_y));
        let mut count: i64 = 0_i64;
        let mut a: i64;
        let mut along: f64;
        let mut b: i64;
        let mut base: i64;
        let mut constant: f64;
        let mut first: f64;
        let _i: i64;
        let _j: i64;
        let mut last: f64;
        let mut nx: f64;
        let mut ny: f64;
        for i in 0_i64..used {
            if self._expired(deadline) {
                return false;
            }
            a = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(i)]))));
            b = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index({ let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = used; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })]))));
            let dx: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * b)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))));
            let dy: f64 = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * b) + 1_i64)])))) - to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)]))));
            let length: f64 = sqrt((dx * dx) + (dy * dy));
            if length <= 0.0_f64 {
                continue;
            }
            nx = (dy as f64) / (length as f64);
            ny = ((-dx) as f64) / (length as f64);
            constant = (nx * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * a)]))))) + (ny * to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * a) + 1_i64)])))));
            first = 1e+300_f64;
            last = -1e+300_f64;
            for k in 0_i64..used {
                p = to_i64(&(to_i64(&(self.hull[crate::numeric::checked_scratch_index(k)]))));
                px = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index(2_i64 * p)]))));
                py = to_f64(&(to_f64(&(self.hull_points[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)]))));
                if ((((nx * px) + (ny * py)) - constant)).abs() <= (1.25_f64 * scale) {
                    along = ((-ny) * px) + (nx * py);
                    first = crate::numeric::minimum(first, along);
                    last = maximum(last, along);
                }
            }
            let span: f64 = last - first;
            if span < minimum {
                continue;
            }
            let mut position: i64 = -1_i64;
            for j in 0_i64..count {
                base = j * 6_i64;
                if ((nx * to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base)]))))) + (ny * to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 1_i64)])))))) > 0.98_f64 {
                    if span > (to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 4_i64)])))) - to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 3_i64)]))))) {
                        position = j;
                    } else {
                        position = -2_i64;
                    }
                    break;
                }
            }
            if position == (-2_i64) {
                continue;
            }
            if position < 0_i64 {
                if count < 8_i64 {
                    position = count;
                    count += 1_i64;
                } else {
                    position = 0_i64;
                    for j in 1_i64..8_i64 {
                        if (to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((j * 6_i64) + 4_i64)])))) - to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((j * 6_i64) + 3_i64)]))))) < (to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((position * 6_i64) + 4_i64)])))) - to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((position * 6_i64) + 3_i64)]))))) {
                            position = j;
                        }
                    }
                    if span <= (to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((position * 6_i64) + 4_i64)])))) - to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index((position * 6_i64) + 3_i64)]))))) {
                        continue;
                    }
                }
            }
            base = position * 6_i64;
            { let __barry_value = nx; let __barry_index = crate::numeric::checked_scratch_index(base); self.l_supports[__barry_index] = __barry_value; };
            { let __barry_value = ny; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.l_supports[__barry_index] = __barry_value; };
            { let __barry_value = constant; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.l_supports[__barry_index] = __barry_value; };
            { let __barry_value = first; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.l_supports[__barry_index] = __barry_value; };
            { let __barry_value = last; let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.l_supports[__barry_index] = __barry_value; };
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.l_supports[__barry_index] = __barry_value; };
        }
        for i in 0_i64..count {
            if self._expired(deadline) {
                return false;
            }
            base = i * 6_i64;
            { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.alongs[__barry_index] = __barry_value; };
            nx = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base)]))));
            ny = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 1_i64)]))));
            constant = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 2_i64)]))));
            first = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 3_i64)]))));
            last = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(base + 4_i64)]))));
            for probe in 0_i64..3_i64 {
                let mut depth: f64 = 0.75_f64 * scale;
                if probe == 1_i64 {
                    depth = 0.5_f64 * (((nx).abs() * (((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64)) + 1.0_f64)) + ((ny).abs() * (((to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64)) + 1.0_f64)));
                } else if probe == 2_i64 {
                    depth = (1.25_f64 * scale) + (0.5_f64 * ((nx).abs() + (ny).abs()));
                }
                for k in 0_i64..32_i64 {
                    along = first + ((last - first) * (0.08_f64 + (((0.84_f64 * to_f64(&(k))) as f64) / (31.0_f64 as f64))));
                    px = (nx * constant) - (ny * along);
                    py = (ny * constant) + (nx * along);
                    { let __barry_value = px + (nx * depth); let __barry_index = crate::numeric::checked_scratch_index(4_i64 * k); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = py + (ny * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * k) + 1_i64); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = px - (nx * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * k) + 2_i64); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = py - (ny * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * k) + 3_i64); self.points[__barry_index] = __barry_value; };
                }
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 64_i64; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                    self._expired(deadline);
                    return false;
                }
                let mut known: i64 = 0_i64;
                let mut quiet: i64 = 0_i64;
                let mut ink: i64 = 0_i64;
                for k in 0_i64..32_i64 {
                    if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(2_i64 * k)])))) == 0_i64) || (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])))) == 0_i64) {
                        continue;
                    }
                    known += 1_i64;
                    let mut outside: bool = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * k)])))) < self.source_threshold;
                    let mut inside: bool = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])))) < self.source_threshold;
                    if self.source_pass != 0_i64 {
                        outside = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * k)])))) >= self.source_threshold;
                        inside = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])))) >= self.source_threshold;
                    }
                    if !outside {
                        quiet += 1_i64;
                    }
                    if inside {
                        ink += 1_i64;
                    }
                }
                if (known >= 24_i64) && ((quiet * 4_i64) >= (known * 3_i64)) && ((ink * 4_i64) >= (known * 3_i64)) {
                    { let __barry_value = (to_f64(&(crate::numeric::minimum(quiet, ink))) as f64) / (to_f64(&(known)) as f64); let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.l_supports[__barry_index] = __barry_value; };
                    { let __barry_value = depth; let __barry_index = crate::numeric::checked_scratch_index(i); self.alongs[__barry_index] = __barry_value; };
                    break;
                }
            }
        }
        let mut best: f64 = 0.0_f64;
        let mut found: bool = false;
        let mut best_depth_a: f64 = 0.0_f64;
        let mut best_depth_b: f64 = 0.0_f64;
        let mut best_normal_x: f64 = 0.0_f64;
        let mut best_normal_y: f64 = 0.0_f64;
        for i in 0_i64..count {
            if self._expired(deadline) {
                return false;
            }
            a = i * 6_i64;
            let qa: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a + 5_i64)]))));
            if qa == 0.0_f64 {
                continue;
            }
            let ax: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a)]))));
            let ay: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a + 1_i64)]))));
            let ac: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a + 2_i64)]))));
            let alo: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a + 3_i64)]))));
            let ahi: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(a + 4_i64)]))));
            for j in (i + 1_i64)..count {
                b = j * 6_i64;
                let qb: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b + 5_i64)]))));
                if qb == 0.0_f64 {
                    continue;
                }
                let bx: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b)]))));
                let by: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b + 1_i64)]))));
                let bc: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b + 2_i64)]))));
                if (((ax * bx) + (ay * by))).abs() > 0.5_f64 {
                    continue;
                }
                let determinant: f64 = (ax * by) - (ay * bx);
                let cx: f64 = (((ac * by) - (ay * bc)) as f64) / (determinant as f64);
                let cy: f64 = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64);
                let blo: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b + 3_i64)]))));
                let bhi: f64 = to_f64(&(to_f64(&(self.l_supports[crate::numeric::checked_scratch_index(b + 4_i64)]))));
                let ca: f64 = ((-ay) * cx) + (ax * cy);
                let cb: f64 = ((-by) * cx) + (bx * cy);
                let near_a: f64 = to_f64(&(crate::numeric::minimum(((alo - ca)).abs(), ((ahi - ca)).abs())));
                let near_b: f64 = to_f64(&(crate::numeric::minimum(((blo - cb)).abs(), ((bhi - cb)).abs())));
                if (near_a > maximum(2.0_f64 * scale, 0.2_f64 * (ahi - alo))) || (near_b > maximum(2.0_f64 * scale, 0.2_f64 * (bhi - blo))) {
                    continue;
                }
                let far_a: f64 = if ((alo - ca)).abs() > ((ahi - ca)).abs() { alo } else { ahi };
                let far_b: f64 = if ((blo - cb)).abs() > ((bhi - cb)).abs() { blo } else { bhi };
                let va: f64 = far_a - ca;
                let vb: f64 = far_b - cb;
                let score: f64 = ((((va * vb)).abs() * crate::numeric::minimum(qa, qb)) as f64) / (((1.0_f64 + ((near_a as f64) / ((ahi - alo) as f64))) + ((near_b as f64) / ((bhi - blo) as f64))) as f64);
                if score <= best {
                    continue;
                }
                { let __barry_value = cx; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = cy; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = cx - (ay * va); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = cy + (ax * va); let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = (cx - (ay * va)) - (by * vb); let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = (cy + (ax * va)) + (bx * vb); let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = cx - (by * vb); let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = cy + (bx * vb); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.oriented[__barry_index] = __barry_value; };
                if barry_core__dm_canonical(&self.oriented, &mut self.best_corners) {
                    for k in 0_i64..8_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(k)])))); let __barry_index = crate::numeric::checked_scratch_index(k); self.l_proposal[__barry_index] = __barry_value; };
                    }
                    let mut nearest: f64 = 1e+300_f64;
                    for k in 0_i64..4_i64 {
                        let delta_x: f64 = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(2_i64 * k)])))) - cx;
                        let delta_y: f64 = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index((2_i64 * k) + 1_i64)])))) - cy;
                        let distance: f64 = (delta_x * delta_x) + (delta_y * delta_y);
                        if distance < nearest {
                            nearest = distance;
                            { let __barry_value = { let __barry_left: i64 = k + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; self.l_clock_corner = __barry_value; };
                        }
                    }
                    best = score;
                    found = true;
                    best_depth_a = to_f64(&(to_f64(&(self.alongs[crate::numeric::checked_scratch_index(i)]))));
                    best_depth_b = to_f64(&(to_f64(&(self.alongs[crate::numeric::checked_scratch_index(j)]))));
                    best_normal_x = ax;
                    best_normal_y = ay;
                }
            }
        }
        if !found {
            return false;
        }
        self._orient_l(false);
        let left_dx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))));
        let left_dy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))));
        let bottom_dx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)]))));
        let bottom_dy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)]))));
        let left_length: f64 = sqrt((left_dx * left_dx) + (left_dy * left_dy));
        let bottom_length: f64 = sqrt((bottom_dx * bottom_dx) + (bottom_dy * bottom_dy));
        let left_alignment: f64 = (((left_dy * best_normal_x) - (left_dx * best_normal_y)) as f64) / (left_length as f64);
        let bottom_alignment: f64 = (((bottom_dy * best_normal_x) - (bottom_dx * best_normal_y)) as f64) / (bottom_length as f64);
        if left_alignment >= bottom_alignment {
            { let __barry_value = best_depth_a; self.l_depth_left = __barry_value; };
            { let __barry_value = best_depth_b; self.l_depth_bottom = __barry_value; };
        } else {
            { let __barry_value = best_depth_b; self.l_depth_left = __barry_value; };
            { let __barry_value = best_depth_a; self.l_depth_bottom = __barry_value; };
        }
        return true;
    }

    /// Check fragmented L support against observed image evidence before admitting its geometry.
    pub(crate) fn _prove_fragment_l(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        let scale: f64 = maximum((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64));
        let _edge: i64 = 0_i64;
        let _probe: i64 = 0_i64;
        let _track: i64 = 0_i64;
        for edge in 2_i64..4_i64 {
            let following: i64 = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let x: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(2_i64 * edge)]))));
            let y: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index((2_i64 * edge) + 1_i64)]))));
            let dx: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(2_i64 * following)])))) - x;
            let dy: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)])))) - y;
            let length: f64 = sqrt((dx * dx) + (dy * dy));
            if length < (6.0_f64 * scale) {
                return false;
            }
            let nx: f64 = (dy as f64) / (length as f64);
            let ny: f64 = ((-dx) as f64) / (length as f64);
            let mut proved: bool = false;
            for probe in 0_i64..3_i64 {
                if self._expired(deadline) {
                    return false;
                }
                let mut depth: f64 = 0.75_f64 * scale;
                if probe == 1_i64 {
                    depth = 0.5_f64 * (((nx).abs() * (((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64)) + 1.0_f64)) + ((ny).abs() * (((to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64)) + 1.0_f64)));
                } else if probe == 2_i64 {
                    depth = (1.25_f64 * scale) + (0.5_f64 * ((nx).abs() + (ny).abs()));
                }
                for track in 0_i64..32_i64 {
                    let fraction: f64 = 0.08_f64 + (((0.84_f64 * to_f64(&(track))) as f64) / (31.0_f64 as f64));
                    let px: f64 = x + (fraction * dx);
                    let py: f64 = y + (fraction * dy);
                    { let __barry_value = px + (nx * depth); let __barry_index = crate::numeric::checked_scratch_index(4_i64 * track); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = py + (ny * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * track) + 1_i64); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = px - (nx * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * track) + 2_i64); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = py - (ny * depth); let __barry_index = crate::numeric::checked_scratch_index((4_i64 * track) + 3_i64); self.points[__barry_index] = __barry_value; };
                }
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 64_i64; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                    self._expired(deadline);
                    return false;
                }
                let mut known: i64 = 0_i64;
                let mut quiet: i64 = 0_i64;
                let mut ink: i64 = 0_i64;
                let mut contrast: i64 = 0_i64;
                for track in 0_i64..32_i64 {
                    if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(2_i64 * track)])))) == 0_i64) || (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index((2_i64 * track) + 1_i64)])))) == 0_i64) {
                        continue;
                    }
                    known += 1_i64;
                    let outside: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(2_i64 * track)]))));
                    let inside: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index((2_i64 * track) + 1_i64)]))));
                    if ((outside - inside)).abs() >= 24.0_f64 {
                        contrast += 1_i64;
                    }
                    let mut outside_ink: bool = outside < self.source_threshold;
                    let mut inside_ink: bool = inside < self.source_threshold;
                    if self.source_pass != 0_i64 {
                        outside_ink = outside >= self.source_threshold;
                        inside_ink = inside >= self.source_threshold;
                    }
                    if !outside_ink {
                        quiet += 1_i64;
                    }
                    if inside_ink {
                        ink += 1_i64;
                    }
                }
                if (known >= 24_i64) && (contrast >= 24_i64) && ((quiet * 4_i64) >= (known * 3_i64)) && ((ink * 4_i64) >= (known * 3_i64)) {
                    proved = true;
                    break;
                }
            }
            if !proved {
                return false;
            }
        }
        return true;
    }

    /// Search bounded component fragments for L-shaped proposals under shared deadline/admission limits.
    pub(crate) fn _fragment_l(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64, max_components: i64) -> i64 {
        let scale: f64 = maximum((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64));
        let tolerance: f64 = 1.25_f64 * scale;
        let mut admitted: i64 = 0_i64;
        let _i: i64 = 0_i64;
        let _arm: i64 = 0_i64;
        while self.classify_fragment_slot < self.component_count {
            if (admitted >= max_components) || (!self._admitted(deadline, admit_until)) {
                return 0_i64;
            }
            let slot: i64 = self.classify_fragment_slot;
            self.classify_fragment_slot += 1_i64;
            admitted += 1_i64;
            if slot == self.source_slot {
                continue;
            }
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.l_proposal[__barry_index] = __barry_value; };
            }
            { let __barry_value = self.classify_fragment_clock; self.l_clock_corner = __barry_value; };
            self._orient_l(false);
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.l_refined[__barry_index] = __barry_value; };
            }
            let mut low_x: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
            let mut high_x: f64 = low_x;
            let mut low_y: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
            let mut high_y: f64 = low_y;
            for i in 1_i64..4_i64 {
                low_x = minimum(low_x, to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * i)])))));
                high_x = maximum(high_x, to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * i)])))));
                low_y = minimum(low_y, to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))));
                high_y = maximum(high_y, to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))));
            }
            let minimum: f64 = maximum(6.0_f64 * scale, 0.08_f64 * maximum(high_x - low_x, high_y - low_y));
            let x: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))));
            let y: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))));
            let optical_common: i64 = { let __barry_left: i64 = self.classify_fragment_clock + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let search_x: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(2_i64 * optical_common)]))));
            let search_y: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index((2_i64 * optical_common) + 1_i64)]))));
            let mut extended: bool = false;
            for arm in 0_i64..2_i64 {
                let endpoint: i64 = if arm == 0_i64 { 0_i64 } else { 2_i64 };
                let search_corner: i64 = { let __barry_left: i64 = (endpoint + self.classify_fragment_clock) + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                let mut dx: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(2_i64 * search_corner)])))) - search_x;
                let mut dy: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index((2_i64 * search_corner) + 1_i64)])))) - search_y;
                let length: f64 = sqrt((dx * dx) + (dy * dy));
                dx /= length;
                dy /= length;
                if !{ let __barry_arg_3 = slot; let __barry_arg_4 = self.source_width; let __barry_arg_5 = self.source_height; let __barry_arg_6 = width; let __barry_arg_7 = height; let __barry_arg_8 = search_x; let __barry_arg_9 = search_y; let __barry_arg_10 = dx; let __barry_arg_11 = dy; let __barry_arg_12 = length; let __barry_arg_13 = tolerance; let __barry_arg_15 = deadline; self.source_numerics.fragment_support(&self.row_left, &self.row_right, &mut self.ends, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, __barry_arg_12, __barry_arg_13, &mut self.fit_state, __barry_arg_15) } {
                    self._expired(deadline);
                    return -1_i64;
                }
                let first: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(0_i64)]))));
                let last: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(1_i64)]))));
                if ((last - first) < minimum) || (last <= (length + tolerance)) {
                    continue;
                }
                { let __barry_value = search_x + (dx * last); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * endpoint); self.l_refined[__barry_index] = __barry_value; };
                { let __barry_value = search_y + (dy * last); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * endpoint) + 1_i64); self.l_refined[__barry_index] = __barry_value; };
                extended = true;
            }
            if !extended {
                continue;
            }
            { let __barry_value = (to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(0_i64)])))) + to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(4_i64)]))))) - x; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.l_refined[__barry_index] = __barry_value; };
            { let __barry_value = (to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(1_i64)])))) + to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(5_i64)]))))) - y; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.l_refined[__barry_index] = __barry_value; };
            if !{  barry_core__dm_canonical(&self.l_refined, &mut self.proposal) } {
                continue;
            }
            if !self._prove_fragment_l(pixels.clone(), width, height, stride, deadline) {
                if !self.complete {
                    return -1_i64;
                }
                continue;
            }
            if !{  barry_core__dm_canonical(&self.l_refined, &mut self.l_proposal) } {
                continue;
            }
            let mut nearest: f64 = 1e+300_f64;
            for i in 0_i64..4_i64 {
                let delta_x: f64 = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(2_i64 * i)])))) - x;
                let delta_y: f64 = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))) - y;
                let distance: f64 = (delta_x * delta_x) + (delta_y * delta_y);
                if distance < nearest {
                    nearest = distance;
                    { let __barry_value = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; self.l_clock_corner = __barry_value; };
                }
            }
            let next_slot: i64 = self.classify_fragment_slot;
            let original_clock: i64 = self.classify_fragment_clock;
            self._reset_classification();
            { let __barry_value = next_slot; self.classify_fragment_slot = __barry_value; };
            { let __barry_value = original_clock; self.classify_fragment_clock = __barry_value; };
            { let __barry_value = true; self.classify_l_available = __barry_value; };
            { let __barry_value = 226_i64; self.classify_limit = __barry_value; };
            return 1_i64;
        }
        return -1_i64;
    }

    /// Observe edge-normal tracks and fit proposal lines, optionally inferring polarity or using inner-edge observations.
    pub(crate) fn _refit(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, infer_polarity: bool, inner: bool) -> bool {
        let _edge: i64 = 0_i64;
        let _track: i64 = 0_i64;
        let _i: i64 = 0_i64;
        if inner {
            if (self.source_width <= 0_i64) || (self.source_height <= 0_i64) {
                return false;
            }
            { let __barry_value = 1_i64 - self.source_pass; self.polarity = __barry_value; };
        }
        let mut previous: i64;
        for edge in 0_i64..4_i64 {
            if self._expired(deadline) {
                return false;
            }
            let following: i64 = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            previous = { let __barry_left: i64 = edge + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let mut x: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * edge)]))));
            let mut y: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * edge) + 1_i64)]))));
            let mut dx: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * following)])))) - x;
            let mut dy: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)])))) - y;
            let length: f64 = sqrt((dx * dx) + (dy * dy));
            let side_x: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * previous)])))) - x;
            let side_y: f64 = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * previous) + 1_i64)])))) - y;
            let side_length: f64 = sqrt((side_x * side_x) + (side_y * side_y));
            if minimum(length, side_length) < 6.0_f64 {
                return false;
            }
            dx /= length;
            dy /= length;
            let nx: f64 = dy;
            let ny: f64 = -dx;
            let mut radius: f64 = maximum(3.0_f64, 0.14_f64 * side_length);
            if inner {
                let scale: f64 = maximum((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64));
                let inset: f64 = (1.25_f64 * scale) + (0.5_f64 * ((nx).abs() + (ny).abs()));
                radius *= 0.5_f64;
                x -= nx * (radius + inset);
                y -= ny * (radius + inset);
            }
            let samples: i64 = minimum(2048_i64, maximum(49_i64, to_i64(&(ceil(4.0_f64 * radius))) + 1_i64));
            let mut count: i64 = 0_i64;
            let mut dark_quiet: i64 = 0_i64;
            let mut light_quiet: i64 = 0_i64;
            let mut foreground: i64 = 0_i64;
            for track in 0_i64..24_i64 {
                let along: f64 = (0.06_f64 + (((0.88_f64 * (to_f64(&(track)) + (0.23_f64 * to_f64(&(({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })))))) as f64) / (23.46_f64 as f64))) * length;
                { let __barry_value = along; let __barry_index = crate::numeric::checked_scratch_index(track); self.alongs[__barry_index] = __barry_value; };
            }
            let mut start: i64 = 0_i64;
            while start < 24_i64 {
                let tracks: i64 = minimum(24_i64 - start, { let __barry_left: i64 = 2048_i64; let __barry_right: i64 = samples; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                let observations: i64 = tracks * samples;
                if !{ let __barry_arg_0 = x; let __barry_arg_1 = y; let __barry_arg_2 = dx; let __barry_arg_3 = dy; let __barry_arg_4 = nx; let __barry_arg_5 = ny; let __barry_arg_7 = start; let __barry_arg_8 = tracks; let __barry_arg_9 = radius; let __barry_arg_10 = samples; let __barry_arg_12 = deadline; self.source_numerics.refit_tracks(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &self.alongs, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, &mut self.points, __barry_arg_12) } {
                    self._expired(deadline);
                    return false;
                }
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = observations; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                    self._expired(deadline);
                    return false;
                }
                count = { let __barry_arg_2 = samples; let __barry_arg_3 = start; let __barry_arg_4 = tracks; let __barry_arg_5 = radius; let __barry_arg_6 = self.polarity; let __barry_arg_7 = infer_polarity && (edge == 0_i64); let __barry_arg_8 = inner; let __barry_arg_9 = self.source_threshold; let __barry_arg_10 = dark_quiet; let __barry_arg_11 = light_quiet; let __barry_arg_14 = count; let __barry_arg_16 = deadline; self.source_numerics.refit_observations(&self.values, &self.valid, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, &mut self.offsets, &mut self.alongs, __barry_arg_14, &mut self.border_state, __barry_arg_16) };
                if count < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                    return false;
                }
                dark_quiet = to_i64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(0_i64)]))));
                light_quiet = to_i64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(1_i64)]))));
                start += tracks;
            }
            if infer_polarity && (edge == 0_i64) {
                { let __barry_value = if dark_quiet > light_quiet { 1_i64 } else { 0_i64 }; self.polarity = __barry_value; };
            }
            if inner {
                foreground = if self.source_pass == 0_i64 { dark_quiet } else { light_quiet };
                if (foreground * 6_i64) < (24_i64 * 5_i64) {
                    return false;
                }
            }
            if count < 5_i64 {
                return false;
            }
            let tolerance: f64 = maximum(0.9_f64, 0.002_f64 * side_length);
            let status: i64 = { let __barry_arg_2 = count; let __barry_arg_3 = length; let __barry_arg_4 = tolerance; let __barry_arg_6 = deadline; self.source_numerics.fit_support(&self.offsets, &self.alongs, __barry_arg_2, __barry_arg_3, __barry_arg_4, &mut self.fit_state, __barry_arg_6) };
            if status <= 0_i64 {
                if status < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                }
                return false;
            }
            let slope: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(0_i64)]))));
            let intercept: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(1_i64)]))));
            { let __barry_value = nx - (slope * dx); let __barry_index = crate::numeric::checked_scratch_index(3_i64 * edge); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = ny - (slope * dy); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = (((nx - (slope * dx)) * (x + ((dx * length) * 0.5_f64))) + ((ny - (slope * dy)) * (y + ((dy * length) * 0.5_f64)))) + intercept; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 2_i64); self.lines[__barry_index] = __barry_value; };
        }
        for i in 0_i64..4_i64 {
            previous = { let __barry_left: i64 = i + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let ax: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * previous)]))));
            let ay: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * previous) + 1_i64)]))));
            let ac: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * previous) + 2_i64)]))));
            let bx: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * i)]))));
            let by: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * i) + 1_i64)]))));
            let bc: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * i) + 2_i64)]))));
            let determinant: f64 = (ax * by) - (ay * bx);
            if (determinant).abs() < 0.1_f64 {
                return false;
            }
            { let __barry_value = (((ac * by) - (ay * bc)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
            { let __barry_value = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
        }
        return barry_core__dm_canonical(&self.oriented, &mut self.proposal);
    }

    /// Refit the two solid L borders from image tracks rather than accepting coarse component extents.
    pub(crate) fn _refit_l_solid(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        if (self.l_depth_left <= 0.0_f64) || (self.l_depth_bottom <= 0.0_f64) {
            return false;
        }
        self._orient_l(false);
        let _edge: i64 = 0_i64;
        let _track: i64 = 0_i64;
        let _i: i64 = 0_i64;
        let mut dx: f64;
        let mut dy: f64;
        let mut following: i64;
        let mut length: f64;
        let mut nx: f64;
        let mut ny: f64;
        let mut x: f64;
        let mut y: f64;
        for edge in 0_i64..4_i64 {
            following = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            x = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * edge)]))));
            y = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * edge) + 1_i64)]))));
            dx = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * following)])))) - x;
            dy = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)])))) - y;
            length = sqrt((dx * dx) + (dy * dy));
            if length < 6.0_f64 {
                return false;
            }
            nx = (dy as f64) / (length as f64);
            ny = ((-dx) as f64) / (length as f64);
            { let __barry_value = nx; let __barry_index = crate::numeric::checked_scratch_index(3_i64 * edge); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = ny; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = (nx * x) + (ny * y); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 2_i64); self.lines[__barry_index] = __barry_value; };
        }
        for edge in 2_i64..4_i64 {
            if self._expired(deadline) {
                return false;
            }
            following = { let __barry_left: i64 = edge + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            x = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * edge)]))));
            y = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * edge) + 1_i64)]))));
            dx = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * following)])))) - x;
            dy = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * following) + 1_i64)])))) - y;
            length = sqrt((dx * dx) + (dy * dy));
            dx /= length;
            dy /= length;
            nx = dy;
            ny = -dx;
            let mut radius: f64 = 0.0_f64;
            if edge == 2_i64 {
                radius = self.l_depth_bottom;
            } else {
                radius = self.l_depth_left;
            }
            let samples: i64 = minimum(2048_i64, maximum(49_i64, to_i64(&(ceil(4.0_f64 * radius))) + 1_i64));
            for track in 0_i64..24_i64 {
                let along: f64 = (0.06_f64 + (((0.88_f64 * (to_f64(&(track)) + (0.23_f64 * to_f64(&(({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })))))) as f64) / (23.46_f64 as f64))) * length;
                { let __barry_value = along; let __barry_index = crate::numeric::checked_scratch_index(track); self.alongs[__barry_index] = __barry_value; };
            }
            let mut count: i64 = 0_i64;
            let mut start: i64 = 0_i64;
            let mut dark_quiet: i64 = 0_i64;
            let mut light_quiet: i64 = 0_i64;
            while start < 24_i64 {
                let tracks: i64 = minimum(24_i64 - start, { let __barry_left: i64 = 2048_i64; let __barry_right: i64 = samples; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                let observations: i64 = tracks * samples;
                if !{ let __barry_arg_0 = x; let __barry_arg_1 = y; let __barry_arg_2 = dx; let __barry_arg_3 = dy; let __barry_arg_4 = nx; let __barry_arg_5 = ny; let __barry_arg_7 = start; let __barry_arg_8 = tracks; let __barry_arg_9 = radius; let __barry_arg_10 = samples; let __barry_arg_12 = deadline; self.source_numerics.refit_tracks(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &self.alongs, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, &mut self.points, __barry_arg_12) } {
                    self._expired(deadline);
                    return false;
                }
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = observations; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                    self._expired(deadline);
                    return false;
                }
                count = { let __barry_arg_2 = samples; let __barry_arg_3 = start; let __barry_arg_4 = tracks; let __barry_arg_5 = radius; let __barry_arg_6 = self.source_pass; let __barry_arg_7 = false; let __barry_arg_8 = false; let __barry_arg_9 = self.source_threshold; let __barry_arg_10 = dark_quiet; let __barry_arg_11 = light_quiet; let __barry_arg_14 = count; let __barry_arg_16 = deadline; self.source_numerics.refit_observations(&self.values, &self.valid, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, __barry_arg_11, &mut self.offsets, &mut self.alongs, __barry_arg_14, &mut self.border_state, __barry_arg_16) };
                if count < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                    return false;
                }
                dark_quiet = to_i64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(0_i64)]))));
                light_quiet = to_i64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(1_i64)]))));
                start += tracks;
            }
            if count < 5_i64 {
                return false;
            }
            let status: i64 = { let __barry_arg_2 = count; let __barry_arg_3 = length; let __barry_arg_4 = maximum(0.9_f64, 0.002_f64 * length); let __barry_arg_6 = deadline; self.source_numerics.fit_support(&self.offsets, &self.alongs, __barry_arg_2, __barry_arg_3, __barry_arg_4, &mut self.fit_state, __barry_arg_6) };
            if status <= 0_i64 {
                if status < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                }
                return false;
            }
            let slope: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(0_i64)]))));
            let intercept: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(1_i64)]))));
            { let __barry_value = nx - (slope * dx); let __barry_index = crate::numeric::checked_scratch_index(3_i64 * edge); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = ny - (slope * dy); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = (((nx - (slope * dx)) * (x + ((dx * length) * 0.5_f64))) + ((ny - (slope * dy)) * (y + ((dy * length) * 0.5_f64)))) + intercept; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 2_i64); self.lines[__barry_index] = __barry_value; };
        }
        for i in 0_i64..4_i64 {
            let previous: i64 = { let __barry_left: i64 = i + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let ax: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * previous)]))));
            let ay: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * previous) + 1_i64)]))));
            let ac: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * previous) + 2_i64)]))));
            let bx: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64 * i)]))));
            let by: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * i) + 1_i64)]))));
            let bc: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index((3_i64 * i) + 2_i64)]))));
            let determinant: f64 = (ax * by) - (ay * bx);
            if (determinant).abs() < 0.1_f64 {
                return false;
            }
            { let __barry_value = (((ac * by) - (ay * bc)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
            { let __barry_value = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
        }
        if !{  barry_core__dm_canonical(&self.oriented, &mut self.proposal) } {
            return false;
        }
        let rotation: i64 = { let __barry_left: i64 = self.l_clock_corner + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        for i in 0_i64..4_i64 {
            let j: i64 = { let __barry_left: i64 = i + rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * i)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * j); self.l_refined[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64); self.l_refined[__barry_index] = __barry_value; };
        }
        return true;
    }

    /// Fit the solid-border joint while preserving the selected refined/coarse L hypothesis.
    pub(crate) fn _refit_l_joint(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, refined: bool, deadline: f64) -> bool {
        if self._expired(deadline) {
            return false;
        }
        if refined {
            let mut independent: bool = false;
            let _coordinate: i64 = 0_i64;
            let _rotation: i64 = 0_i64;
            let _corner: i64 = 0_i64;
            let mut candidate: i64 = 0_i64;
            for coordinate in 0_i64..8_i64 {
                if to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(coordinate)])))) != to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(coordinate)])))) {
                    independent = true;
                }
            }
            if independent {
                let mut best_distance: f64 = 1e+300_f64;
                let mut matched_rotation: i64 = 0_i64;
                for rotation in 0_i64..4_i64 {
                    let mut distance: f64 = 0.0_f64;
                    for corner in 0_i64..4_i64 {
                        if corner == self.l_clock_corner {
                            continue;
                        }
                        candidate = { let __barry_left: i64 = corner + rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                        let delta_x: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(2_i64 * corner)])))) - to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(2_i64 * candidate)]))));
                        let delta_y: f64 = to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index((2_i64 * corner) + 1_i64)])))) - to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index((2_i64 * candidate) + 1_i64)]))));
                        distance += (delta_x * delta_x) + (delta_y * delta_y);
                    }
                    if distance < best_distance {
                        best_distance = distance;
                        matched_rotation = rotation;
                    }
                }
                candidate = { let __barry_left: i64 = self.l_clock_corner + matched_rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(2_i64 * candidate)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * self.l_clock_corner); self.l_refined[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index((2_i64 * candidate) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * self.l_clock_corner) + 1_i64); self.l_refined[__barry_index] = __barry_value; };
                return barry_core__dm_canonical(&self.l_refined, &mut self.proposal);
            }
        }
        self._orient_l(refined);
        let scale: f64 = maximum((to_f64(&(width)) as f64) / (to_f64(&(self.source_width)) as f64), (to_f64(&(height)) as f64) / (to_f64(&(self.source_height)) as f64));
        let _edge: i64 = 0_i64;
        let _track: i64 = 0_i64;
        let _i: i64 = 0_i64;
        for edge in 0_i64..2_i64 {
            if self._expired(deadline) {
                return false;
            }
            let anchor: i64 = if edge == 0_i64 { 0_i64 } else { 2_i64 };
            let x: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64 * anchor)]))));
            let y: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index((2_i64 * anchor) + 1_i64)]))));
            let mut dx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)])))) - x;
            let mut dy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)])))) - y;
            let length: f64 = sqrt((dx * dx) + (dy * dy));
            let sx: f64 = x - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))));
            let sy: f64 = y - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))));
            let side_length: f64 = sqrt((sx * sx) + (sy * sy));
            if minimum(length, side_length) < 6.0_f64 {
                return false;
            }
            dx /= length;
            dy /= length;
            let nx: f64 = if edge == 0_i64 { dy } else { -dy };
            let ny: f64 = if edge == 0_i64 { -dx } else { dx };
            let radius: f64 = maximum(3.0_f64, 0.14_f64 * side_length);
            let tolerance: f64 = (1.25_f64 * scale) + (0.5_f64 * ((nx).abs() + (ny).abs()));
            let samples: i64 = minimum(2048_i64, maximum(49_i64, to_i64(&(ceil(4.0_f64 * radius))) + 1_i64));
            for track in 0_i64..24_i64 {
                let along: f64 = (0.06_f64 + (((0.88_f64 * (to_f64(&(track)) + (0.23_f64 * to_f64(&(({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } })))))) as f64) / (23.46_f64 as f64))) * length;
                { let __barry_value = along; let __barry_index = crate::numeric::checked_scratch_index(track); self.alongs[__barry_index] = __barry_value; };
            }
            let mut start: i64 = 0_i64;
            while start < 24_i64 {
                let tracks: i64 = minimum(24_i64 - start, { let __barry_left: i64 = 2048_i64; let __barry_right: i64 = samples; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } });
                let observations: i64 = tracks * samples;
                if !{ let __barry_arg_0 = x; let __barry_arg_1 = y; let __barry_arg_2 = dx; let __barry_arg_3 = dy; let __barry_arg_4 = nx; let __barry_arg_5 = ny; let __barry_arg_7 = start; let __barry_arg_8 = tracks; let __barry_arg_9 = radius; let __barry_arg_10 = samples; let __barry_arg_12 = deadline; self.source_numerics.refit_tracks(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &self.alongs, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10, &mut self.points, __barry_arg_12) } {
                    self._expired(deadline);
                    return false;
                }
                if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = observations; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                    self._expired(deadline);
                    return false;
                }
                if !{ let __barry_arg_2 = samples; let __barry_arg_3 = start; let __barry_arg_4 = tracks; let __barry_arg_6 = length; let __barry_arg_7 = radius; let __barry_arg_8 = self.source_pass; let __barry_arg_9 = tolerance; let __barry_arg_14 = deadline; self.source_numerics.clock_votes(&self.values, &self.valid, __barry_arg_2, __barry_arg_3, __barry_arg_4, &self.alongs, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, &mut self.clock_votes, &mut self.clock_first, &mut self.clock_last, &mut self.clock_work, __barry_arg_14) } {
                    self._expired(deadline);
                    return false;
                }
                start += tracks;
            }
            if !{ let __barry_arg_3 = length; let __barry_arg_4 = radius; let __barry_arg_5 = tolerance; let __barry_arg_7 = deadline; self.source_numerics.clock_support(&self.clock_votes, &self.clock_first, &self.clock_last, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.fit_state, __barry_arg_7) } {
                self._expired(deadline);
                return false;
            }
            let slope: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(0_i64)]))));
            let normal_x: f64 = nx - (slope * dx);
            let normal_y: f64 = ny - (slope * dy);
            let constant: f64 = (normal_x * x) + (normal_y * y);
            { let __barry_value = normal_x; let __barry_index = crate::numeric::checked_scratch_index(3_i64 * edge); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = normal_y; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = constant; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 2_i64); self.lines[__barry_index] = __barry_value; };
        }
        let ax: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(0_i64)]))));
        let ay: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(1_i64)]))));
        let ac: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(2_i64)]))));
        let bx: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64)]))));
        let by: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(4_i64)]))));
        let bc: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(5_i64)]))));
        let determinant: f64 = (ax * by) - (ay * bx);
        if (determinant).abs() < 0.1_f64 {
            return false;
        }
        if !refined {
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.l_refined[__barry_index] = __barry_value; };
            }
        }
        let joint_x: f64 = (((ac * by) - (ay * bc)) as f64) / (determinant as f64);
        let joint_y: f64 = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64);
        { let __barry_value = joint_x; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * self.l_clock_corner); self.l_refined[__barry_index] = __barry_value; };
        { let __barry_value = joint_y; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * self.l_clock_corner) + 1_i64); self.l_refined[__barry_index] = __barry_value; };
        return barry_core__dm_canonical(&self.l_refined, &mut self.proposal);
    }

    /// Map the normalized 144-by-144 symbol frame to the currently oriented image quadrilateral.
    pub fn _homography(&mut self, deadline: f64) -> bool {
        return { let __barry_arg_1 = 144.0_f64; let __barry_arg_2 = 144.0_f64; let __barry_arg_4 = deadline; quad_homography(&self.oriented, __barry_arg_1, __barry_arg_2, &mut self.homography, __barry_arg_4) };
    }

    /// Sample expected region borders and return disagreement (1 on failure); update threshold/polarity only with contrast at least 24 gray levels.
    pub(crate) fn _border(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, rows: i64, columns: i64, deadline: f64) -> f64 {
        let count: i64 = { let __barry_arg_0 = rows; let __barry_arg_1 = columns; let __barry_arg_4 = deadline; self.source_numerics.border_points(__barry_arg_0, __barry_arg_1, &mut self.points, &mut self.matrix, __barry_arg_4) };
        if count < 0_i64 {
            return 1.0_f64;
        }
        if !{ let __barry_arg_2 = count; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
            return 1.0_f64;
        }
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = count; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
            return 1.0_f64;
        }
        if !{ let __barry_arg_3 = count; let __barry_arg_5 = deadline; let __barry_arg_6 = rows; let __barry_arg_7 = columns; self.source_numerics.border_metrics(&self.values, &self.valid, &self.matrix, __barry_arg_3, &mut self.border_state, __barry_arg_5, __barry_arg_6, __barry_arg_7) } {
            return 1.0_f64;
        }
        if to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(2_i64)])))) >= 24.0_f64 {
            { let __barry_value = to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(1_i64)])))); self.threshold = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(2_i64)])))); self.contrast = __barry_value; };
            { let __barry_value = to_i64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(3_i64)])))); self.polarity = __barry_value; };
        }
        return to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(0_i64)]))));
    }

    /// Batch planned border samples under shared or per-layout homographies; return the number of completed hypothesis sets.
    pub(crate) fn _catalog(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, sets: i64, homography_stride: i64, deadline: f64) -> i64 {
        let mut observed: bool = false;
        let _i: i64 = 0_i64;
        for i in 0_i64..sets {
            if to_i64(&(to_i64(&(self.catalog_layouts[crate::numeric::checked_scratch_index(i)])))) >= 0_i64 {
                observed = true;
                break;
            }
        }
        if !observed {
            for i in 0_i64..sets {
                if self._expired(deadline) {
                    return i;
                }
            }
            return sets;
        }
        let total: i64 = { let __barry_arg_1 = sets; let __barry_arg_5 = deadline; self.source_numerics.catalog_points(&self.catalog_layouts, __barry_arg_1, &mut self.points, &mut self.matrix, &mut self.catalog_offsets, __barry_arg_5) };
        if total < 0_i64 {
            self._expired(deadline);
            return 0_i64;
        }
        if total > 0_i64 {
            let mut sampled: bool = false;
            if homography_stride == 0_i64 {
                sampled = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 0_i64; let __barry_arg_7 = sets; let __barry_arg_11 = deadline; self.numerics.sample_projected_sets(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.homography, __barry_arg_5, &self.catalog_offsets, __barry_arg_7, &mut self.points, &mut self.gray, &mut self.evidence, __barry_arg_11) };
            } else {
                sampled = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = 9_i64; let __barry_arg_7 = sets; let __barry_arg_11 = deadline; self.numerics.sample_projected_sets(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.catalog_homographies, __barry_arg_5, &self.catalog_offsets, __barry_arg_7, &mut self.points, &mut self.gray, &mut self.evidence, __barry_arg_11) };
            }
            if !sampled {
                self._expired(deadline);
                return 0_i64;
            }
        }
        let mut completed: i64 = { let __barry_arg_5 = sets; let __barry_arg_7 = deadline; self.source_numerics.catalog_metrics(&self.gray, &self.evidence, &self.matrix, &self.catalog_layouts, &self.catalog_offsets, __barry_arg_5, &mut self.catalog_states, __barry_arg_7) };
        if completed < 0_i64 {
            completed = 0_i64;
        }
        if completed < sets {
            self._expired(deadline);
        }
        return completed;
    }

    /// Plan at most 30 layouts under a budget, marking physically incompatible sizes -1 rather than sampling them.
    pub fn _plan_catalog(&mut self, layout: i64, w: f64, h: f64, budget: i64, deadline: f64, admit_until: f64) -> i64 {
        let mut planned: i64 = 0_i64;
        while (planned < 30_i64) && (planned < budget) && ((layout + planned) < 30_i64) {
            if (planned > 0_i64) && (!self._admitted(deadline, admit_until)) {
                break;
            }
            let index: i64 = layout + planned;
            let rows: i64 = dm_layout(index, 0_i64);
            let columns: i64 = dm_layout(index, 1_i64);
            let ratio: f64 = ((w * to_f64(&(rows))) as f64) / (maximum(1e-09_f64, h * to_f64(&(columns))) as f64);
            let mut selected: i64 = index;
            if (ratio < 0.45_f64) || (ratio > 2.2_f64) || ((minimum((w as f64) / (to_f64(&(columns)) as f64), (h as f64) / (to_f64(&(rows)) as f64))) < 0.8_f64) {
                selected = -1_i64;
            }
            { let __barry_value = selected; let __barry_index = crate::numeric::checked_scratch_index(planned); self.catalog_layouts[__barry_index] = __barry_value; };
            planned += 1_i64;
        }
        return planned;
    }

    /// Read a four-value catalog metric record and update photometric state only when contrast is sufficient.
    pub fn _catalog_error(&mut self, index: i64) -> f64 {
        let offset: i64 = 4_i64 * index;
        let contrast: f64 = to_f64(&(to_f64(&(self.catalog_states[crate::numeric::checked_scratch_index(offset + 2_i64)]))));
        if contrast >= 24.0_f64 {
            { let __barry_value = to_f64(&(to_f64(&(self.catalog_states[crate::numeric::checked_scratch_index(offset + 1_i64)])))); self.threshold = __barry_value; };
            { let __barry_value = contrast; self.contrast = __barry_value; };
            { let __barry_value = to_i64(&(to_f64(&(self.catalog_states[crate::numeric::checked_scratch_index(offset + 3_i64)])))); self.polarity = __barry_value; };
        }
        return to_f64(&(to_f64(&(self.catalog_states[crate::numeric::checked_scratch_index(offset)]))));
    }

    /// Apply border-error acceptance and deterministic error/contrast tie-breaking to a layout hypothesis.
    pub fn _wins_classification(&self, error: f64, physical: bool) -> bool {
        return (error < 0.181_f64) && (physical || (error < self.classify_best_error) || ((error == self.classify_best_error) && (self.classify_best_rows != 0_i64) && (self.contrast > self.classify_best_contrast)));
    }

    /// Validate alternating clock-border support for a particular layout and homography slot.
    pub(crate) fn _clock_detail(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, rows: i64, columns: i64, homography_slot: i64, deadline: f64) -> bool {
        let mut count: i64 = { let __barry_arg_0 = rows; let __barry_arg_1 = columns; let __barry_arg_4 = deadline; self.source_numerics.border_points(__barry_arg_0, __barry_arg_1, &mut self.points, &mut self.matrix, __barry_arg_4) };
        if count < 0_i64 {
            self._expired(deadline);
            return false;
        }
        let _i: i64 = 0_i64;
        for i in 0_i64..columns {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired(deadline) {
                return false;
            }
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index(6_i64 * i)])))) - ((18.0_f64 as f64) / (to_f64(&(columns)) as f64)); let __barry_index = crate::numeric::checked_scratch_index(6_i64 * i); self.points[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((6_i64 * i) + 4_i64)])))) + ((18.0_f64 as f64) / (to_f64(&(columns)) as f64)); let __barry_index = crate::numeric::checked_scratch_index((6_i64 * i) + 4_i64); self.points[__barry_index] = __barry_value; };
        }
        let mut point: i64;
        for i in 0_i64..rows {
            if (({ let __barry_left: i64 = i; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired(deadline) {
                return false;
            }
            point = (3_i64 * columns) + (3_i64 * i);
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((2_i64 * point) + 1_i64)])))) - ((18.0_f64 as f64) / (to_f64(&(rows)) as f64)); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * point) + 1_i64); self.points[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((2_i64 * point) + 5_i64)])))) + ((18.0_f64 as f64) / (to_f64(&(rows)) as f64)); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * point) + 5_i64); self.points[__barry_index] = __barry_value; };
        }
        count = 3_i64 * (rows + columns);
        if homography_slot >= 0_i64 {
            for i in 0_i64..9_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.lines[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.catalog_homographies[crate::numeric::checked_scratch_index((9_i64 * homography_slot) + i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
            }
        }
        let mut sampled: bool = { let __barry_arg_2 = count; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) };
        if sampled {
            sampled = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = count; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) };
        }
        if homography_slot >= 0_i64 {
            for i in 0_i64..9_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
            }
        }
        if !sampled {
            self._expired(deadline);
            return false;
        }
        let mut start: i64 = 0_i64;
        let _edge: i64 = 0_i64;
        let _band: i64 = 0_i64;
        for edge in 0_i64..2_i64 {
            let cells: i64 = if edge == 0_i64 { columns } else { rows };
            let mut blacks: i64 = 0_i64;
            let mut whites: i64 = 0_i64;
            let mut black_error: i64 = 0_i64;
            let mut white_error: i64 = 0_i64;
            for i in 0_i64..cells {
                if (({ let __barry_left: i64 = i; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && self._expired(deadline) {
                    return false;
                }
                point = start + (3_i64 * i);
                let mut ink: i64 = 0_i64;
                let mut quiet: i64 = 0_i64;
                for band in 0_i64..3_i64 {
                    if to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(point + band)])))) == 0_i64 {
                        continue;
                    }
                    let value: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(point + band)]))));
                    let mut observed_ink: bool = value < self.threshold;
                    if self.polarity != 0_i64 {
                        observed_ink = value > self.threshold;
                    }
                    if observed_ink {
                        ink += 1_i64;
                    } else {
                        quiet += 1_i64;
                    }
                }
                if to_i64(&(to_i64(&(self.matrix[crate::numeric::checked_scratch_index(point)])))) != 0_i64 {
                    blacks += 1_i64;
                    if ink < 2_i64 {
                        black_error += 1_i64;
                    }
                } else {
                    whites += 1_i64;
                    if quiet < 2_i64 {
                        white_error += 1_i64;
                    }
                }
            }
            let error: f64 = (((0.5_f64 * to_f64(&(black_error))) as f64) / (to_f64(&(blacks)) as f64)) + (((0.5_f64 * to_f64(&(white_error))) as f64) / (to_f64(&(whites)) as f64));
            if error >= 0.181_f64 {
                return false;
            }
            start += 3_i64 * cells;
        }
        return !self._expired(deadline);
    }

    /// Retain winning dimensions, geometry and photometric evidence in best-candidate scratch.
    pub(crate) fn _store_classification(&mut self, rows: i64, columns: i64, error: f64, homography_slot: i64, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) {
        if !self._clock_detail(pixels.clone(), width, height, stride, rows, columns, homography_slot, deadline) {
            return;
        }
        { let __barry_value = error; self.classify_best_error = __barry_value; };
        { let __barry_value = rows; self.classify_best_rows = __barry_value; };
        { let __barry_value = columns; self.classify_best_columns = __barry_value; };
        { let __barry_value = self.contrast; self.classify_best_contrast = __barry_value; };
        { let __barry_value = self.threshold; self.classify_best_threshold = __barry_value; };
        { let __barry_value = self.polarity; self.classify_best_polarity = __barry_value; };
        let _i: i64 = 0_i64;
        for i in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.best_corners[__barry_index] = __barry_value; };
        }
        for i in 0_i64..9_i64 {
            let mut coefficient: f64 = 0.0_f64;
            if homography_slot < 0_i64 {
                coefficient = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)]))));
            } else {
                coefficient = to_f64(&(to_f64(&(self.catalog_homographies[crate::numeric::checked_scratch_index((9_i64 * homography_slot) + i)]))));
            }
            { let __barry_value = coefficient; let __barry_index = crate::numeric::checked_scratch_index(i); self.best_homography[__barry_index] = __barry_value; };
        }
    }

    /// Store a hypothesis only when it passes the classification acceptance/tie-breaking rule.
    pub(crate) fn _remember_classification(&mut self, rows: i64, columns: i64, error: f64, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, physical: bool) {
        if self._wins_classification(error, physical) {
            self._store_classification(rows, columns, error, -1_i64, pixels.clone(), width, height, stride, deadline);
        }
    }

    /// Retain dimensions/error for a supported L layout hypothesis.
    pub fn _remember_l_layout(&mut self, rows: i64, columns: i64, error: f64) {
        if (error >= 1.0_f64) || (self.polarity != self.source_pass) {
            return;
        }
        let mut slot: i64 = -1_i64;
        for i in 0_i64..2_i64 {
            if (to_i64(&(to_i64(&(self.l_refine_shapes[crate::numeric::checked_scratch_index(2_i64 * i)])))) == rows) && (to_i64(&(to_i64(&(self.l_refine_shapes[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])))) == columns) {
                slot = i;
            }
        }
        if slot < 0_i64 {
            slot = if to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(0_i64)])))) >= to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(6_i64)])))) { 0_i64 } else { 1_i64 };
        }
        let base: i64 = 6_i64 * slot;
        let previous: f64 = to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base)]))));
        if (error > previous) || ((error == previous) && (self.contrast <= to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 1_i64)])))))) {
            return;
        }
        { let __barry_value = rows; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * slot); self.l_refine_shapes[__barry_index] = __barry_value; };
        { let __barry_value = columns; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * slot) + 1_i64); self.l_refine_shapes[__barry_index] = __barry_value; };
        { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(base); self.l_refine_state[__barry_index] = __barry_value; };
        { let __barry_value = self.contrast; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.l_refine_state[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.l_refine_state[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.l_refine_state[__barry_index] = __barry_value; };
    }

    /// Copy the selected coarse/refined L geometry into the orientation workspace.
    pub fn _orient_l(&mut self, refined: bool) {
        let rotation: i64 = { let __barry_left: i64 = self.l_clock_corner + 3_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
        let _i: i64 = 0_i64;
        for i in 0_i64..4_i64 {
            let j: i64 = { let __barry_left: i64 = i + rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let x: f64 = if refined { to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(2_i64 * j)])))) } else { to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))) };
            let y: f64 = if refined { to_f64(&(to_f64(&(self.l_refined[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) } else { to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))) };
            { let __barry_value = x; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
            { let __barry_value = y; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
        }
    }

    /// Refine L geometry using clock evidence while honoring hypothesis admission and the original deadline.
    pub(crate) fn _refine_l_clock(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64) {
        let rows: i64 = self.classify_best_rows;
        let columns: i64 = self.classify_best_columns;
        let threshold: f64 = self.classify_best_threshold;
        let polarity: i64 = self.classify_best_polarity;
        let _i: i64 = 0_i64;
        let _edge: i64 = 0_i64;
        let _track: i64 = 0_i64;
        let _j: i64 = 0_i64;
        for i in 0_i64..9_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.best_homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
        }
        for edge in 0_i64..2_i64 {
            if !self._admitted(deadline, admit_until) {
                return;
            }
            let clock_cells: i64 = if edge == 0_i64 { columns } else { rows };
            let black_cells: i64 = { let __barry_left: i64 = clock_cells; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let cells: i64 = minimum(8_i64, black_cells);
            let tracks: i64 = 3_i64 * cells;
            let mut distance: f64;
            let mut fraction: f64;
            let mut p: i64;
            for track in 0_i64..tracks {
                let cell: i64 = { let __barry_left: i64 = ({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) * black_cells; let __barry_right: i64 = cells; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                fraction = if ({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 { 0.375_f64 } else { if ({ let __barry_left: i64 = track; let __barry_right: i64 = 3_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 { 0.5_f64 } else { 0.625_f64 } };
                for j in 0_i64..17_i64 {
                    distance = 0.75_f64 - (0.09375_f64 * to_f64(&(j)));
                    p = (17_i64 * track) + j;
                    if edge == 0_i64 {
                        { let __barry_value = ((144.0_f64 * ((2.0_f64 * to_f64(&(cell))) + fraction)) as f64) / (to_f64(&(columns)) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.points[__barry_index] = __barry_value; };
                        { let __barry_value = (((-distance) * 144.0_f64) as f64) / (to_f64(&(rows)) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.points[__barry_index] = __barry_value; };
                    } else {
                        { let __barry_value = 144.0_f64 + (((distance * 144.0_f64) as f64) / (to_f64(&(columns)) as f64)); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.points[__barry_index] = __barry_value; };
                        { let __barry_value = ((144.0_f64 * (((2.0_f64 * to_f64(&(cell))) + 1.0_f64) + fraction)) as f64) / (to_f64(&(rows)) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.points[__barry_index] = __barry_value; };
                    }
                }
            }
            let count: i64 = 17_i64 * tracks;
            if !{ let __barry_arg_2 = count; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                self._expired(deadline);
                return;
            }
            if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = count; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                self._expired(deadline);
                return;
            }
            let x: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(2_i64 * edge)]))));
            let y: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index((2_i64 * edge) + 1_i64)]))));
            let mut dx: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(2_i64 * (edge + 1_i64))])))) - x;
            let mut dy: f64 = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index((2_i64 * (edge + 1_i64)) + 1_i64)])))) - y;
            let length: f64 = sqrt((dx * dx) + (dy * dy));
            dx /= length;
            dy /= length;
            let nx: f64 = dy;
            let ny: f64 = -dx;
            let mut used: i64 = 0_i64;
            for track in 0_i64..tracks {
                let mut nearest: f64 = 1e+300_f64;
                let mut cross_x: f64 = 0.0_f64;
                let mut cross_y: f64 = 0.0_f64;
                let mut found: bool = false;
                for j in 1_i64..17_i64 {
                    p = (17_i64 * track) + j;
                    if (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(p - 1_i64)])))) == 0_i64) || (to_i64(&(to_i64(&(self.valid[crate::numeric::checked_scratch_index(p)])))) == 0_i64) {
                        continue;
                    }
                    let before: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(p - 1_i64)]))));
                    let after: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(p)]))));
                    let quiet: bool = if polarity == 0_i64 { before >= threshold } else { before <= threshold };
                    let ink: bool = if polarity == 0_i64 { after < threshold } else { after > threshold };
                    if (!quiet) || (!ink) || (before == after) {
                        continue;
                    }
                    fraction = ((threshold - before) as f64) / ((after - before) as f64);
                    distance = ((0.75_f64 - (0.09375_f64 * (to_f64(&((j - 1_i64))) + fraction)))).abs();
                    if distance < nearest {
                        nearest = distance;
                        cross_x = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index(2_i64 * (p - 1_i64))])))) + (fraction * (to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index(2_i64 * p)])))) - to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index(2_i64 * (p - 1_i64))]))))));
                        cross_y = to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((2_i64 * (p - 1_i64)) + 1_i64)])))) + (fraction * (to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64)])))) - to_f64(&(to_f64(&(self.points[crate::numeric::checked_scratch_index((2_i64 * (p - 1_i64)) + 1_i64)]))))));
                        found = true;
                    }
                }
                if found {
                    { let __barry_value = ((cross_x - x) * dx) + ((cross_y - y) * dy); let __barry_index = crate::numeric::checked_scratch_index(used); self.alongs[__barry_index] = __barry_value; };
                    { let __barry_value = ((cross_x - x) * nx) + ((cross_y - y) * ny); let __barry_index = crate::numeric::checked_scratch_index(used); self.offsets[__barry_index] = __barry_value; };
                    used += 1_i64;
                }
            }
            let status: i64 = { let __barry_arg_2 = used; let __barry_arg_3 = length; let __barry_arg_4 = maximum(0.9_f64, 0.002_f64 * length); let __barry_arg_6 = deadline; self.source_numerics.fit_support(&self.offsets, &self.alongs, __barry_arg_2, __barry_arg_3, __barry_arg_4, &mut self.fit_state, __barry_arg_6) };
            if status <= 0_i64 {
                if status < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                }
                return;
            }
            let slope: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(0_i64)]))));
            let intercept: f64 = to_f64(&(to_f64(&(self.fit_state[crate::numeric::checked_scratch_index(1_i64)]))));
            { let __barry_value = nx - (slope * dx); let __barry_index = crate::numeric::checked_scratch_index(3_i64 * edge); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = ny - (slope * dy); let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 1_i64); self.lines[__barry_index] = __barry_value; };
            { let __barry_value = (((nx - (slope * dx)) * (x + ((dx * length) * 0.5_f64))) + ((ny - (slope * dy)) * (y + ((dy * length) * 0.5_f64)))) + intercept; let __barry_index = crate::numeric::checked_scratch_index((3_i64 * edge) + 2_i64); self.lines[__barry_index] = __barry_value; };
        }
        if !self._admitted(deadline, admit_until) {
            return;
        }
        let ax: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(0_i64)]))));
        let ay: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(1_i64)]))));
        let ac: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(2_i64)]))));
        let bx: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(3_i64)]))));
        let by: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(4_i64)]))));
        let bc: f64 = to_f64(&(to_f64(&(self.lines[crate::numeric::checked_scratch_index(5_i64)]))));
        let determinant: f64 = (ax * by) - (ay * bx);
        if (determinant).abs() < 0.1_f64 {
            return;
        }
        for i in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.oriented[__barry_index] = __barry_value; };
        }
        { let __barry_value = (((ac * by) - (ay * bc)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.oriented[__barry_index] = __barry_value; };
        { let __barry_value = (((ax * bc) - (ac * bx)) as f64) / (determinant as f64); let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.oriented[__barry_index] = __barry_value; };
        if (!{  barry_core__dm_canonical(&self.oriented, &mut self.proposal) }) || (!self._homography(deadline)) {
            return;
        }
        let error: f64 = self._border(pixels.clone(), width, height, stride, rows, columns, deadline);
        if self.polarity == polarity {
            self._remember_classification(rows, columns, error, pixels.clone(), width, height, stride, deadline, true);
        }
    }

    /// Enumerate bounded L-derived layout/orientation hypotheses, retaining a resumable classification cursor.
    pub(crate) fn _classify_l(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64, max_hypotheses: i64) -> bool {
        let mut admitted: i64 = 0_i64;
        let _i: i64 = 0_i64;
        let _j: i64 = 0_i64;
        while self.classify_cursor < 226_i64 {
            if !self._admitted(deadline, admit_until) {
                return self._finish_classification();
            }
            if admitted >= max_hypotheses {
                return false;
            }
            let cursor: i64 = self.classify_cursor;
            if cursor == 30_i64 {
                if self.classify_best_rows != 0_i64 {
                    self._refine_l_clock(pixels.clone(), width, height, stride, deadline, admit_until);
                    for i in 0_i64..8_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.l_refined[__barry_index] = __barry_value; };
                    }
                    { let __barry_value = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * self.l_clock_corner); self.l_refined[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(to_f64(&(self.best_corners[crate::numeric::checked_scratch_index(3_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * self.l_clock_corner) + 1_i64); self.l_refined[__barry_index] = __barry_value; };
                    { let __barry_value = {  barry_core__dm_canonical(&self.l_refined, &mut self.proposal) }; self.classify_refined_available = __barry_value; };
                } else {
                    { let __barry_value = self._refit_l_joint(pixels.clone(), width, height, stride, false, deadline); self.classify_refined_available = __barry_value; };
                }
                if !self.classify_refined_available {
                    admitted += 1_i64;
                    { let __barry_value = 60_i64; self.classify_cursor = __barry_value; };
                    continue;
                }
            }
            if (cursor == 60_i64) && (self.classify_best_rows != 0_i64) {
                { let __barry_value = 226_i64; self.classify_cursor = __barry_value; };
                self._refine_l_clock(pixels.clone(), width, height, stride, deadline, admit_until);
                return self._finish_classification();
            }
            let mut columns: i64;
            let completed: i64;
            let mut error: f64;
            let layout: i64;
            let mut planned: i64;
            let mut rows: i64;
            let mut selected: i64;
            if cursor < 60_i64 {
                layout = { let __barry_left: i64 = cursor; let __barry_right: i64 = 30_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                if layout == 0_i64 {
                    self._orient_l(cursor >= 30_i64);
                    if !self._homography(deadline) {
                        admitted += 1_i64;
                        { let __barry_value = if cursor == 0_i64 { 30_i64 } else { 60_i64 }; self.classify_cursor = __barry_value; };
                        continue;
                    }
                }
                let wx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
                let wy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
                let hx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
                let hy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
                let w: f64 = sqrt((wx * wx) + (wy * wy));
                let h: f64 = sqrt((hx * hx) + (hy * hy));
                planned = self._plan_catalog(layout, w, h, max_hypotheses - admitted, deadline, admit_until);
                admitted += planned;
                completed = self._catalog(pixels.clone(), width, height, stride, planned, 0_i64, deadline);
                for i in 0_i64..completed {
                    selected = to_i64(&(to_i64(&(self.catalog_layouts[crate::numeric::checked_scratch_index(i)]))));
                    if selected < 0_i64 {
                        continue;
                    }
                    rows = dm_layout(selected, 0_i64);
                    columns = dm_layout(selected, 1_i64);
                    error = self._catalog_error(i);
                    if self.polarity != self.source_pass {
                        continue;
                    }
                    self._remember_l_layout(rows, columns, error);
                    self._remember_classification(rows, columns, error, pixels.clone(), width, height, stride, deadline, false);
                }
                self.classify_cursor += completed;
                if completed < planned {
                    return self._finish_classification();
                }
                continue;
            }
            let slot: i64 = { let __barry_left: i64 = cursor - 60_i64; let __barry_right: i64 = 83_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let trial: i64 = { let __barry_left: i64 = cursor - 60_i64; let __barry_right: i64 = 83_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            rows = to_i64(&(to_i64(&(self.l_refine_shapes[crate::numeric::checked_scratch_index(2_i64 * slot)]))));
            columns = to_i64(&(to_i64(&(self.l_refine_shapes[crate::numeric::checked_scratch_index((2_i64 * slot) + 1_i64)]))));
            if rows == 0_i64 {
                admitted += 1_i64;
                { let __barry_value = 60_i64 + ((slot + 1_i64) * 83_i64); self.classify_cursor = __barry_value; };
                continue;
            }
            let base: i64 = 6_i64 * slot;
            if (trial == 0_i64) || (trial == 49_i64) || (trial == 74_i64) {
                { let __barry_value = to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 2_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.l_refine_state[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 3_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.l_refine_state[__barry_index] = __barry_value; };
            }
            let mut side: i64 = 7_i64;
            let mut half: i64 = 3_i64;
            let mut step: f64 = 0.5_f64;
            let mut stage_start: i64 = 0_i64;
            let mut stage_stop: i64 = 49_i64;
            if trial >= 74_i64 {
                side = 3_i64;
                half = 1_i64;
                step = 0.03125_f64;
                stage_start = 74_i64;
                stage_stop = 83_i64;
            } else if trial >= 49_i64 {
                side = 5_i64;
                half = 2_i64;
                step = 0.125_f64;
                stage_start = 49_i64;
                stage_stop = 74_i64;
            }
            layout = dm_size_index(rows, columns);
            planned = 0_i64;
            let mut joint_x: f64;
            let mut joint_y: f64;
            while (planned < 30_i64) && ((((planned + 1_i64) * 6_i64) * (rows + columns)) <= 17376_i64) && ((admitted + planned) < max_hypotheses) && ((trial + planned) < stage_stop) {
                if (planned > 0_i64) && (!self._admitted(deadline, admit_until)) {
                    break;
                }
                let position: i64 = (trial + planned) - stage_start;
                let du: f64 = ((to_f64(&((({ let __barry_left: i64 = position; let __barry_right: i64 = side; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) - half))) * step) as f64) / (to_f64(&(rows)) as f64);
                let dv: f64 = ((to_f64(&((({ let __barry_left: i64 = position; let __barry_right: i64 = side; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) - half))) * step) as f64) / (to_f64(&(columns)) as f64);
                self._orient_l(false);
                joint_x = (to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 4_i64)])))) + (du * (to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))))))) + (dv * (to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(4_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)]))))));
                joint_y = (to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 5_i64)])))) + (du * (to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))))))) + (dv * (to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(5_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)]))))));
                { let __barry_value = joint_x; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = joint_y; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = joint_x; let __barry_index = crate::numeric::checked_scratch_index(2_i64 * planned); self.catalog_joints[__barry_index] = __barry_value; };
                { let __barry_value = joint_y; let __barry_index = crate::numeric::checked_scratch_index((2_i64 * planned) + 1_i64); self.catalog_joints[__barry_index] = __barry_value; };
                selected = -1_i64;
                if ({  barry_core__dm_canonical(&self.oriented, &mut self.proposal) } && self._homography(deadline)) {
                    selected = layout;
                    for j in 0_i64..9_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index((9_i64 * planned) + j); self.catalog_homographies[__barry_index] = __barry_value; };
                    }
                }
                { let __barry_value = selected; let __barry_index = crate::numeric::checked_scratch_index(planned); self.catalog_layouts[__barry_index] = __barry_value; };
                planned += 1_i64;
            }
            admitted += planned;
            completed = self._catalog(pixels.clone(), width, height, stride, planned, 9_i64, deadline);
            for i in 0_i64..completed {
                if to_i64(&(to_i64(&(self.catalog_layouts[crate::numeric::checked_scratch_index(i)])))) < 0_i64 {
                    continue;
                }
                error = self._catalog_error(i);
                if self.polarity != self.source_pass {
                    continue;
                }
                joint_x = to_f64(&(to_f64(&(self.catalog_joints[crate::numeric::checked_scratch_index(2_i64 * i)]))));
                joint_y = to_f64(&(to_f64(&(self.catalog_joints[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
                let previous: f64 = to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base)]))));
                if (error < previous) || ((error == previous) && (self.contrast > to_f64(&(to_f64(&(self.l_refine_state[crate::numeric::checked_scratch_index(base + 1_i64)])))))) {
                    { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(base); self.l_refine_state[__barry_index] = __barry_value; };
                    { let __barry_value = self.contrast; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.l_refine_state[__barry_index] = __barry_value; };
                    { let __barry_value = joint_x; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.l_refine_state[__barry_index] = __barry_value; };
                    { let __barry_value = joint_y; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.l_refine_state[__barry_index] = __barry_value; };
                }
                if self._wins_classification(error, false) {
                    self._orient_l(false);
                    { let __barry_value = joint_x; let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.oriented[__barry_index] = __barry_value; };
                    { let __barry_value = joint_y; let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.oriented[__barry_index] = __barry_value; };
                    self._store_classification(rows, columns, error, i, pixels.clone(), width, height, stride, deadline);
                }
            }
            self.classify_cursor += completed;
            if completed < planned {
                return self._finish_classification();
            }
        }
        if self.classify_best_rows != 0_i64 {
            self._refine_l_clock(pixels.clone(), width, height, stride, deadline, admit_until);
            return self._finish_classification();
        }
        if self.classify_fragment_slot >= 0_i64 {
            { let __barry_value = false; self.classify_l_available = __barry_value; };
            { let __barry_value = 480_i64; self.classify_cursor = __barry_value; };
            { let __barry_value = 481_i64; self.classify_limit = __barry_value; };
            return false;
        }
        { let __barry_value = false; self.classify_l_available = __barry_value; };
        { let __barry_value = 0_i64; self.classify_cursor = __barry_value; };
        { let __barry_value = 481_i64; self.classify_limit = __barry_value; };
        return false;
    }

    /// Compare general and L-derived layout hypotheses; false can mean yielded work rather than terminal rejection.
    pub(crate) fn _classify(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64, max_hypotheses: i64) -> bool {
        if self.classify_l_available {
            return self._classify_l(pixels.clone(), width, height, stride, deadline, admit_until, max_hypotheses);
        }
        let mut admitted: i64 = 0_i64;
        let _i: i64 = 0_i64;
        while self.classify_cursor < self.classify_limit {
            if !self._admitted(deadline, admit_until) {
                return self._finish_classification();
            }
            if admitted >= max_hypotheses {
                return false;
            }
            if self.classify_cursor == 480_i64 {
                if self.classify_best_rows != 0_i64 {
                    { let __barry_value = self.classify_limit; self.classify_cursor = __barry_value; };
                    break;
                }
                if self.classify_fragment_slot < 0_i64 {
                    { let __barry_value = 0_i64; self.classify_fragment_slot = __barry_value; };
                    let optical: bool = self.classify_fragment_clock >= 0_i64;
                    if !optical {
                        { let __barry_value = self.l_clock_corner; self.classify_fragment_clock = __barry_value; };
                    }
                    for i in 0_i64..8_i64 {
                        { let __barry_value = to_f64(&((if optical { to_f64(&(self.l_refined[crate::numeric::checked_scratch_index(i)])) } else { to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])) }))); let __barry_index = crate::numeric::checked_scratch_index(i); self.best_corners[__barry_index] = __barry_value; };
                        { let __barry_value = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.coarse_proposal[__barry_index] = __barry_value; };
                    }
                }
                let fragment: i64 = self._fragment_l(pixels.clone(), width, height, stride, deadline, admit_until, max_hypotheses - admitted);
                if fragment < 0_i64 {
                    { let __barry_value = self.classify_limit; self.classify_cursor = __barry_value; };
                }
                return false;
            }
            let variant: i64 = { let __barry_left: i64 = self.classify_cursor; let __barry_right: i64 = 120_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            if (self.classify_cursor == 240_i64) && (self.classify_best_rows != 0_i64) {
                { let __barry_value = self.classify_limit; self.classify_cursor = __barry_value; };
                break;
            }
            if (self.classify_cursor == 120_i64) || (self.classify_cursor == 240_i64) || (self.classify_cursor == 360_i64) {
                if variant == 2_i64 {
                    { let __barry_value = self._refit_l_solid(pixels.clone(), width, height, stride, deadline); self.classify_refined_available = __barry_value; };
                    if self.classify_refined_available {
                        { let __barry_value = self.l_clock_corner; self.classify_fragment_clock = __barry_value; };
                        { let __barry_value = self._refit_l_joint(pixels.clone(), width, height, stride, true, deadline); self.classify_refined_available = __barry_value; };
                    }
                } else {
                    for i in 0_i64..8_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.proposal[__barry_index] = __barry_value; };
                    }
                    let inner: bool = variant == 3_i64;
                    { let __barry_value = self._refit(pixels.clone(), width, height, stride, deadline, !inner, inner); self.classify_refined_available = __barry_value; };
                    if inner && (!self.classify_refined_available) && self.complete {
                        let mut independent: bool = false;
                        for i in 0_i64..8_i64 {
                            if to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(i)])))) != to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))) {
                                independent = true;
                            }
                        }
                        if independent {
                            for i in 0_i64..8_i64 {
                                { let __barry_value = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.proposal[__barry_index] = __barry_value; };
                            }
                            { let __barry_value = self._refit(pixels.clone(), width, height, stride, deadline, false, true); self.classify_refined_available = __barry_value; };
                        }
                    }
                }
                if !self.classify_refined_available {
                    admitted += 1_i64;
                    { let __barry_value = (variant + 1_i64) * 120_i64; self.classify_cursor = __barry_value; };
                    continue;
                }
            }
            let rotation: i64 = { let __barry_left: i64 = { let __barry_left: i64 = self.classify_cursor; let __barry_right: i64 = 120_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }; let __barry_right: i64 = 30_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let layout: i64 = { let __barry_left: i64 = self.classify_cursor; let __barry_right: i64 = 30_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            if layout == 0_i64 {
                for i in 0_i64..4_i64 {
                    let j: i64 = { let __barry_left: i64 = i + rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                    if variant == 0_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
                        { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
                    } else {
                        { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
                        { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
                    }
                }
                if !self._homography(deadline) {
                    admitted += 1_i64;
                    { let __barry_value = (({ let __barry_left: i64 = self.classify_cursor; let __barry_right: i64 = 30_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) + 1_i64) * 30_i64; self.classify_cursor = __barry_value; };
                    continue;
                }
            }
            let wx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(2_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
            let wy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(3_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
            let hx: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(6_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(0_i64)]))));
            let hy: f64 = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(7_i64)])))) - to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(1_i64)]))));
            let w: f64 = sqrt((wx * wx) + (wy * wy));
            let h: f64 = sqrt((hx * hx) + (hy * hy));
            let planned: i64 = self._plan_catalog(layout, w, h, max_hypotheses - admitted, deadline, admit_until);
            admitted += planned;
            let completed: i64 = self._catalog(pixels.clone(), width, height, stride, planned, 0_i64, deadline);
            for i in 0_i64..completed {
                let selected: i64 = to_i64(&(to_i64(&(self.catalog_layouts[crate::numeric::checked_scratch_index(i)]))));
                if selected < 0_i64 {
                    continue;
                }
                let rows: i64 = dm_layout(selected, 0_i64);
                let columns: i64 = dm_layout(selected, 1_i64);
                let error: f64 = self._catalog_error(i);
                self._remember_classification(rows, columns, error, pixels.clone(), width, height, stride, deadline, false);
            }
            self.classify_cursor += completed;
            if completed < planned {
                return self._finish_classification();
            }
        }
        self._expired(deadline);
        return self._finish_classification();
    }

    /// Commit the winning layout, homography and photometry, then canonicalize its pixel corners; false means no usable winner.
    pub fn _finish_classification(&mut self) -> bool {
        if self.classify_best_rows == 0_i64 {
            return false;
        }
        { let __barry_value = self.classify_best_rows; self.rows = __barry_value; };
        { let __barry_value = self.classify_best_columns; self.columns = __barry_value; };
        { let __barry_value = self.classify_best_error; self.fit_error = __barry_value; };
        { let __barry_value = self.classify_best_contrast; self.contrast = __barry_value; };
        { let __barry_value = self.classify_best_threshold; self.threshold = __barry_value; };
        { let __barry_value = self.classify_best_polarity; self.polarity = __barry_value; };
        for i in 0_i64..9_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.best_homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
        }
        return barry_core__dm_canonical(&self.best_corners, &mut self.corners);
    }

    /// Suppress nearby duplicate geometry and copy accepted localization metadata into the next record-pool slot; this does not prove a payload.
    pub fn _publish(&mut self, records: &RecordPool, width: i64, height: i64) -> bool {
        let mut cx: f64 = 0.0_f64;
        let mut cy: f64 = 0.0_f64;
        let mut low_x: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(0_i64)]))));
        let mut high_x: f64 = low_x;
        let mut low_y: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(1_i64)]))));
        let mut high_y: f64 = low_y;
        let _i: i64;
        for i in 0_i64..4_i64 {
            let x: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(2_i64 * i)]))));
            let y: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)]))));
            cx += x * 0.25_f64;
            cy += y * 0.25_f64;
            low_x = minimum(low_x, x);
            high_x = maximum(high_x, x);
            low_y = minimum(low_y, y);
            high_y = maximum(high_y, y);
        }
        for s in 0_i64..self.count {
            let other: &RefCell<CNNRegion> = self.regions.get(records, s);
            let mut ox: f64 = 0.0_f64;
            let mut oy: f64 = 0.0_f64;
            for i in 0_i64..4_i64 {
                ox += to_f64(&(other.borrow().corners[crate::numeric::checked_scratch_index(2_i64 * i)])) * 0.25_f64;
                oy += to_f64(&(other.borrow().corners[crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64)])) * 0.25_f64;
            }
            let tolerance: f64 = 0.2_f64 * minimum(high_x - low_x, high_y - low_y);
            if (((cx - ox)).abs() < tolerance) && (((cy - oy)).abs() < tolerance) {
                return false;
            }
        }
        let region: &RefCell<CNNRegion> = self.regions.get(records, self.count);
        for i in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); region.borrow_mut().corners[__barry_index] = __barry_value; };
        }
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(low_x))))); region.borrow_mut().left = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(low_y))))); region.borrow_mut().top = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(high_x))))); region.borrow_mut().right = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(high_y))))); region.borrow_mut().bottom = __barry_value; };
        { let __barry_value = f64_atan2(to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(3_i64)])))) - to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(1_i64)])))), to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(2_i64)])))) - to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(0_i64)]))))); region.borrow_mut().angle = __barry_value; };
        { let __barry_value = 1_i64; region.borrow_mut().support = __barry_value; };
        { let __barry_value = 1.0_f64 - self.fit_error; region.borrow_mut().score = __barry_value; };
        { let __barry_value = self.contrast; region.borrow_mut().quality = __barry_value; };
        { let __barry_value = 0_i64; region.borrow_mut().specialist = __barry_value; };
        { let __barry_value = 1_i64; region.borrow_mut().matrix_family = __barry_value; };
        { let __barry_value = self.rows; region.borrow_mut().matrix_rows = __barry_value; };
        { let __barry_value = self.columns; region.borrow_mut().matrix_columns = __barry_value; };
        { let __barry_value = 0_i64; region.borrow_mut().matrix_size = __barry_value; };
        { let __barry_value = 0_i64; region.borrow_mut().matrix_origin = __barry_value; };
        { let __barry_value = self.polarity; region.borrow_mut().matrix_polarity = __barry_value; };
        { let __barry_value = self.threshold; region.borrow_mut().matrix_threshold = __barry_value; };
        { let __barry_value = self.contrast; region.borrow_mut().matrix_contrast = __barry_value; };
        { let __barry_value = self.fit_error; region.borrow_mut().matrix_error = __barry_value; };
        { let __barry_value = self.rows; let __barry_index = crate::numeric::checked_scratch_index(self.count); self.source_rows[__barry_index] = __barry_value; };
        { let __barry_value = self.columns; let __barry_index = crate::numeric::checked_scratch_index(self.count); self.source_columns[__barry_index] = __barry_value; };
        self.count += 1_i64;
        return true;
    }

    /// Reset discovery and capture the original image layout/deadline; clamp requested regions to 0..128 and prepare the at-most-640-pixel source frame.
    pub(crate) fn start_locate(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64, _admit_until: f64) {
        self._reset();
        { let __barry_value = deadline; self.source_deadline = __barry_value; };
        if self._expired(deadline) {
            return;
        }
        self._image(pixels.clone(), width, height, stride);
        { let __barry_value = width; self.source_image_width = __barry_value; };
        { let __barry_value = height; self.source_image_height = __barry_value; };
        { let __barry_value = stride; self.source_stride = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(128_i64, max_regions)); self.source_limit = __barry_value; };
        let longest: i64 = maximum(width, height);
        { let __barry_value = if longest <= 640_i64 { width } else { maximum(1_i64, { let __barry_left: i64 = width * 640_i64; let __barry_right: i64 = longest; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) }; self.source_width = __barry_value; };
        { let __barry_value = if longest <= 640_i64 { height } else { maximum(1_i64, { let __barry_left: i64 = height * 640_i64; let __barry_right: i64 = longest; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) }; self.source_height = __barry_value; };
        { let __barry_value = self.source_limit == 0_i64; self.source_done = __barry_value; };
    }

    /// Expose the last published localization geometry, or zero geometry when the visible prefix is empty.
    pub fn _visible_prefix(&mut self, records: &RecordPool) {
        let _i: i64;
        if self.count == 0_i64 {
            { let __barry_value = 0_i64; self.rows = __barry_value; };
            { let __barry_value = 0_i64; self.columns = __barry_value; };
            { let __barry_value = 0.0_f64; self.contrast = __barry_value; };
            { let __barry_value = 0.0_f64; self.fit_error = __barry_value; };
            { let __barry_value = 0_i64; self.polarity = __barry_value; };
            for i in 0_i64..8_i64 {
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
            }
        } else {
            let last: &RefCell<CNNRegion> = self.regions.get(records, self.count - 1_i64);
            { let __barry_value = to_i64(&(to_i64(&(self.source_rows[crate::numeric::checked_scratch_index(self.count - 1_i64)])))); self.rows = __barry_value; };
            { let __barry_value = to_i64(&(to_i64(&(self.source_columns[crate::numeric::checked_scratch_index(self.count - 1_i64)])))); self.columns = __barry_value; };
            { let __barry_value = last.borrow().quality; self.contrast = __barry_value; };
            { let __barry_value = 1.0_f64 - last.borrow().score; self.fit_error = __barry_value; };
            { let __barry_value = self.source_last_polarity; self.polarity = __barry_value; };
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(last.borrow().corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
            }
        }
    }

    /// Select the next distinct threshold/polarity discovery pass and reset its cursors without extending the deadline.
    pub fn _next_source_pass(&mut self, deadline: f64) -> bool {
        let mut mode: i64 = self.source_threshold_mode;
        let mut next_pass: i64 = -1_i64;
        let mut threshold: f64 = self.source_threshold;
        let mut global_level: f64 = 0.0_f64;
        let mut dark_level: f64 = 0.0_f64;
        let mut light_level: f64 = 0.0_f64;
        if self.source_pass == 0_i64 {
            if mode < 2_i64 {
                next_pass = 1_i64;
            } else {
                global_level = self.source_global_threshold;
                light_level = self.source_light_threshold;
                if (light_level != self.source_baseline_threshold) && (light_level != global_level) {
                    next_pass = 1_i64;
                    threshold = light_level;
                }
            }
        }
        if next_pass < 0_i64 {
            if (self.count > 0_i64) || (mode == 2_i64) {
                return false;
            }
            if !self.source_thresholds_ready {
                let status: i64 = { let __barry_arg_1 = self.source_width * self.source_height; let __barry_arg_2 = self.source_baseline_threshold; let __barry_arg_5 = deadline; self.source_numerics.source_thresholds(&self.frame, __barry_arg_1, __barry_arg_2, &mut self.clock_work, &mut self.border_state, __barry_arg_5) };
                if status < 0_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 1_i64; self.stop_code = __barry_value; };
                    return false;
                }
                if status == 0_i64 {
                    return false;
                }
                { let __barry_value = to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(0_i64)])))); self.source_global_threshold = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(1_i64)])))); self.source_dark_threshold = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.border_state[crate::numeric::checked_scratch_index(2_i64)])))); self.source_light_threshold = __barry_value; };
                { let __barry_value = true; self.source_thresholds_ready = __barry_value; };
            }
            global_level = self.source_global_threshold;
            if (mode == 0_i64) && (global_level != self.source_baseline_threshold) {
                mode = 1_i64;
                next_pass = 0_i64;
                threshold = global_level;
            } else {
                mode = 2_i64;
                dark_level = self.source_dark_threshold;
                light_level = self.source_light_threshold;
                if (dark_level != self.source_baseline_threshold) && (dark_level != global_level) {
                    next_pass = 0_i64;
                    threshold = dark_level;
                } else if (light_level != self.source_baseline_threshold) && (light_level != global_level) {
                    next_pass = 1_i64;
                    threshold = light_level;
                } else {
                    return false;
                }
            }
        }
        { let __barry_value = mode; self.source_threshold_mode = __barry_value; };
        { let __barry_value = next_pass; self.source_pass = __barry_value; };
        { let __barry_value = threshold; self.source_threshold = __barry_value; };
        if mode != 0_i64 {
            { let __barry_value = threshold; self.threshold = __barry_value; };
        }
        { let __barry_value = 2_i64; self.source_stage = __barry_value; };
        { let __barry_value = 0_i64; self.source_row = __barry_value; };
        { let __barry_value = 0_i64; self.source_index = __barry_value; };
        { let __barry_value = 0_i64; self.source_previous_start = __barry_value; };
        { let __barry_value = 0_i64; self.source_previous_stop = __barry_value; };
        { let __barry_value = 0_i64; self.run_count = __barry_value; };
        { let __barry_value = 0_i64; self.component_count = __barry_value; };
        return true;
    }

    /// Resume source discovery against the same image layout, capping the supplied deadline by the original one. Return source_done; published prefixes remain visible on yield/expiry.
    pub(crate) fn advance_locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, mut deadline: f64, admit_until: f64) -> bool {
        if self.closed {
            panic!("{}", "Data Matrix frontend is closed".to_string());
        }
        if self.source_done {
            return true;
        }
        self._image(pixels.clone(), width, height, stride);
        if (width != self.source_image_width) || (height != self.source_image_height) || (stride != self.source_stride) {
            panic!("{}", "changed Data Matrix source image layout".to_string());
        }
        deadline = minimum(deadline, self.source_deadline);
        while !self.source_done {
            if !self._admitted(deadline, admit_until) {
                if !self.complete {
                    { let __barry_value = true; self.source_done = __barry_value; };
                }
                break;
            }
            if self.count >= self.source_limit {
                { let __barry_value = true; self.source_done = __barry_value; };
                break;
            }
            if self.source_stage < 7_i64 {
                if !self._advance_source(pixels.clone(), width, height, stride, deadline, admit_until) {
                    if !self.complete {
                        { let __barry_value = true; self.source_done = __barry_value; };
                    }
                    break;
                }
            }
            if self.source_slot >= self.component_count {
                if self._next_source_pass(deadline) {
                    continue;
                }
                { let __barry_value = true; self.source_done = __barry_value; };
                break;
            }
            if !self.source_candidate_active {
                if !self._admitted(deadline, admit_until) {
                    continue;
                }
                if self.source_fitted >= 32_i64 {
                    { let __barry_value = false; self.complete = __barry_value; };
                    { let __barry_value = 2_i64; self.stop_code = __barry_value; };
                    { let __barry_value = true; self.source_done = __barry_value; };
                    break;
                }
                { let __barry_value = self.source_pass; self.polarity = __barry_value; };
                let general: bool = self._component_quad(self.source_slot, width, height, deadline);
                let physical_l: bool = self._component_l(pixels.clone(), width, height, stride, deadline);
                if (!general) && (!physical_l) {
                    self.source_slot += 1_i64;
                    break;
                }
                if !general {
                    for i in 0_i64..8_i64 {
                        { let __barry_value = to_f64(&(to_f64(&(self.l_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.proposal[__barry_index] = __barry_value; };
                    }
                }
                self._prepare_classification(physical_l);
                { let __barry_value = true; self.source_candidate_active = __barry_value; };
            }
            let accepted: bool = self._classify(pixels.clone(), width, height, stride, deadline, admit_until, 30_i64);
            if (!accepted) && (self.classify_cursor < self.classify_limit) && self.complete {
                break;
            }
            if accepted && self._publish(records, width, height) {
                self.source_fitted += 1_i64;
                { let __barry_value = self.polarity; self.source_last_polarity = __barry_value; };
            }
            self.source_slot += 1_i64;
            { let __barry_value = false; self.source_candidate_active = __barry_value; };
            break;
        }
        if self._expired(deadline) {
            { let __barry_value = true; self.source_done = __barry_value; };
        }
        self._visible_prefix(records);
        return self.source_done;
    }

    /// Drive resumable localization to completion/stop and return the published region count, not a decoded-symbol count.
    pub(crate) fn locate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, max_regions: i64) -> i64 {
        self.start_locate(pixels.clone(), width, height, stride, deadline, max_regions, f64::INFINITY);
        while !self.source_done {
            self.advance_locate(records, pixels.clone(), width, height, stride, deadline, f64::INFINITY);
        }
        return self.count;
    }

    /// Project five samples per module (center and axial offsets), average valid evidence and mark low-contrast/missing samples -1 for erasure-aware decoding.
    pub(crate) fn _sample_matrix(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64) -> bool {
        let _column: i64;
        let mut p: i64;
        let _row: i64;
        for row in 0_i64..self.rows {
            if self._expired(deadline) {
                return false;
            }
            for column in 0_i64..self.columns {
                for sample in 0_i64..5_i64 {
                    let du: f64 = if sample == 1_i64 { -0.19_f64 } else { if sample == 2_i64 { 0.19_f64 } else { 0.0_f64 } };
                    let dv: f64 = if sample == 3_i64 { -0.19_f64 } else { if sample == 4_i64 { 0.19_f64 } else { 0.0_f64 } };
                    p = (column * 5_i64) + sample;
                    { let __barry_value = ((((to_f64(&(column)) + 0.5_f64) + du) * 144.0_f64) as f64) / (to_f64(&(self.columns)) as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * p); self.points[__barry_index] = __barry_value; };
                    { let __barry_value = ((((to_f64(&(row)) + 0.5_f64) + dv) * 144.0_f64) as f64) / (to_f64(&(self.rows)) as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * p) + 1_i64); self.points[__barry_index] = __barry_value; };
                }
            }
            if !{ let __barry_arg_2 = self.columns * 5_i64; let __barry_arg_3 = deadline; self.numerics.project_points(&self.homography, &mut self.points, __barry_arg_2, __barry_arg_3) } {
                self._expired(deadline);
                return false;
            }
            if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = self.columns * 5_i64; let __barry_arg_8 = deadline; self.numerics.sample_points(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, &mut self.values, &mut self.valid, __barry_arg_8) } {
                self._expired(deadline);
                return false;
            }
            if !{ let __barry_arg_2 = self.columns; let __barry_arg_5 = row * self.columns; let __barry_arg_6 = deadline; self.numerics.sample_means(&self.values, &self.valid, __barry_arg_2, &mut self.gray, &mut self.evidence, __barry_arg_5, __barry_arg_6) } {
                self._expired(deadline);
                return false;
            }
        }
        for row in 0_i64..self.rows {
            if self._expired(deadline) {
                return false;
            }
            for column in 0_i64..self.columns {
                p = (row * self.columns) + column;
                let value: f64 = to_f64(&(to_f64(&(self.gray[crate::numeric::checked_scratch_index(p)]))));
                let mut bit: i64 = if value < self.threshold { 1_i64 } else { 0_i64 };
                if self.polarity != 0_i64 {
                    bit = if value > self.threshold { 1_i64 } else { 0_i64 };
                }
                if (to_i64(&(to_i64(&(self.evidence[crate::numeric::checked_scratch_index(p)])))) == 0_i64) || (((value - self.threshold)).abs() < (0.035_f64 * self.contrast)) {
                    bit = -1_i64;
                }
                { let __barry_value = bit; let __barry_index = crate::numeric::checked_scratch_index(p); self.matrix[__barry_index] = __barry_value; };
            }
        }
        return true;
    }

    /// Decode sampled bits, trying bounded local threshold biases only for placement/RS failures; clear output if the original deadline expires.
    pub fn _decode_sampled_matrix(&mut self, deadline: f64) -> bool {
        let mut success: bool = { let __barry_arg_1 = self.rows; let __barry_arg_2 = self.columns; let __barry_arg_3 = deadline; self.decoder.decode_matrix(&self.matrix, __barry_arg_1, __barry_arg_2, __barry_arg_3) };
        if (!success) && self.decoder.complete.clone() && ((self.decoder.error_code.clone() == 2_i64) || (self.decoder.error_code.clone() == 4_i64)) && (!self._expired(deadline)) {
            if !{ let __barry_arg_2 = self.rows; let __barry_arg_3 = self.columns; let __barry_arg_5 = deadline; self.numerics.grid_thresholds(&self.gray, &self.evidence, __barry_arg_2, __barry_arg_3, &mut self.points, __barry_arg_5) } {
                self._expired(deadline);
            } else {
                for attempt in 0_i64..3_i64 {
                    let bias: f64 = to_f64(&((attempt - 1_i64))) * 0.08_f64;
                    let changed: i64 = { let __barry_arg_2 = self.rows; let __barry_arg_3 = self.columns; let __barry_arg_5 = bias; let __barry_arg_6 = self.threshold; let __barry_arg_7 = self.contrast; let __barry_arg_8 = self.polarity != 0_i64; let __barry_arg_10 = deadline; self.numerics.grid_bits(&self.gray, &self.evidence, __barry_arg_2, __barry_arg_3, &self.points, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.matrix, __barry_arg_10) };
                    if changed < 0_i64 {
                        self._expired(deadline);
                        break;
                    }
                    if self._expired(deadline) {
                        break;
                    }
                    if changed == 0_i64 {
                        continue;
                    }
                    success = { let __barry_arg_1 = self.rows; let __barry_arg_2 = self.columns; let __barry_arg_3 = deadline; self.decoder.decode_matrix(&self.matrix, __barry_arg_1, __barry_arg_2, __barry_arg_3) };
                    if success || (!self.decoder.complete.clone()) {
                        break;
                    }
                }
            }
        }
        if !self.decoder.complete.clone() {
            { let __barry_value = false; self.complete = __barry_value; };
            { let __barry_value = self.decoder.stop_code.clone(); self.stop_code = __barry_value; };
        }
        if self._expired(deadline) {
            self.decoder._reset_output();
            { let __barry_value = false; self.decoder.complete = __barry_value; };
            { let __barry_value = 1_i64; self.decoder.stop_code = __barry_value; };
            { let __barry_value = 9_i64; self.decoder.error_code = __barry_value; };
            return false;
        }
        return success;
    }

    /// Sample and decode, then allow at most two grid-refinement/resampling attempts for structural or RS failure; every attempt still requires independent matrix validation.
    pub(crate) fn _sample_and_decode(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, deadline: f64, admit_until: f64) -> bool {
        if !self._sample_matrix(pixels.clone(), width, height, stride, deadline) {
            return false;
        }
        if self._decode_sampled_matrix(deadline) {
            return true;
        }
        for _attempt in 0_i64..2_i64 {
            if (!self.complete) || (!self.decoder.complete.clone()) || ((self.decoder.error_code.clone() != 2_i64) && (self.decoder.error_code.clone() != 4_i64)) || (!self._admitted(deadline, admit_until)) {
                return false;
            }
            if !{ let __barry_arg_0 = &mut self.numerics; let __barry_arg_1 = &self.source_numerics; let __barry_arg_2 = pixels.clone(); let __barry_arg_3 = width; let __barry_arg_4 = height; let __barry_arg_5 = stride; let __barry_arg_7 = self.rows; let __barry_arg_8 = self.columns; let __barry_arg_9 = self.polarity; let __barry_arg_12 = deadline; self.grid_refiner.refine(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &self.matrix, __barry_arg_7, __barry_arg_8, __barry_arg_9, &self.homography, &mut self.best_homography, __barry_arg_12) } {
                self._expired(deadline);
                return false;
            }
            let _i: i64;
            for i in 0_i64..9_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.best_homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
            }
            for i in 0_i64..4_i64 {
                let u: f64 = if (i == 1_i64) || (i == 2_i64) { 144.0_f64 } else { 0.0_f64 };
                let v: f64 = if i >= 2_i64 { 144.0_f64 } else { 0.0_f64 };
                let denominator: f64 = ((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(6_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(7_i64)])))) * v)) + 1.0_f64;
                { let __barry_value = ((((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(0_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(1_i64)])))) * v)) + to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(2_i64)]))))) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.best_corners[__barry_index] = __barry_value; };
                { let __barry_value = ((((to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(3_i64)])))) * u) + (to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(4_i64)])))) * v)) + to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(5_i64)]))))) as f64) / (denominator as f64); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.best_corners[__barry_index] = __barry_value; };
            }
            if !{  barry_core__dm_canonical(&self.best_corners, &mut self.corners) } {
                return false;
            }
            if !self._sample_matrix(pixels.clone(), width, height, stride, deadline) {
                return false;
            }
            if self._decode_sampled_matrix(deadline) {
                return true;
            }
        }
        return false;
    }

    /// Decode explicit candidate geometry and photometry under the caller deadline/admission cutoff; candidate evidence is not itself payload validation.
    pub(crate) fn decode_candidate(&mut self, records: &RecordPool, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], rows: i64, columns: i64, polarity: i64, threshold: f64, contrast: f64, fit_error: f64, deadline: f64, admit_until: f64) -> bool {
        if self.closed {
            panic!("{}", "Data Matrix frontend is closed".to_string());
        }
        let mut supplied: bool = (corners.len() as i64) >= 8_i64;
        let _i: i64 = 0_i64;
        if supplied {
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.oriented[__barry_index] = __barry_value; };
            }
        }
        self._reset();
        if !self._admitted(deadline, admit_until) {
            return false;
        }
        self._image(pixels.clone(), width, height, stride);
        if (!supplied) || (dm_size_index(rows, columns) < 0_i64) || ((polarity != 0_i64) && (polarity != 1_i64)) || (!f64_isfinite(threshold)) || (threshold < 0.0_f64) || (threshold > 255.0_f64) || (!f64_isfinite(contrast)) || (contrast < 24.0_f64) || (contrast > 255.0_f64) || (!f64_isfinite(fit_error)) || (fit_error < 0.0_f64) || (fit_error >= 0.181_f64) {
            { let __barry_value = 1_i64; self.decoder.error_code = __barry_value; };
            return false;
        }
        if !{  barry_core__dm_canonical(&self.oriented, &mut self.proposal) } {
            { let __barry_value = 1_i64; self.decoder.error_code = __barry_value; };
            return false;
        }
        for i in 0_i64..8_i64 {
            if to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(i)])))) != to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(i)])))) {
                { let __barry_value = 1_i64; self.decoder.error_code = __barry_value; };
                return false;
            }
            { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.coarse_proposal[__barry_index] = __barry_value; };
        }
        let mut best_error: f64 = 0.181_f64;
        let mut best_contrast: f64 = 0.0_f64;
        for rotation in 0_i64..4_i64 {
            if !self._admitted(deadline, admit_until) {
                break;
            }
            for i in 0_i64..4_i64 {
                let j: i64 = { let __barry_left: i64 = i + rotation; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
                { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index(2_i64 * j)])))); let __barry_index = crate::numeric::checked_scratch_index(2_i64 * i); self.oriented[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(to_f64(&(self.proposal[crate::numeric::checked_scratch_index((2_i64 * j) + 1_i64)])))); let __barry_index = crate::numeric::checked_scratch_index((2_i64 * i) + 1_i64); self.oriented[__barry_index] = __barry_value; };
            }
            if !self._homography(deadline) {
                continue;
            }
            let error: f64 = self._border(pixels.clone(), width, height, stride, rows, columns, deadline);
            if self.polarity != polarity {
                continue;
            }
            if (error < best_error) || ((error == best_error) && (best_error < 0.181_f64) && (self.contrast > best_contrast)) {
                best_error = error;
                best_contrast = self.contrast;
                for i in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.oriented[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.best_corners[__barry_index] = __barry_value; };
                }
                for i in 0_i64..9_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.best_homography[__barry_index] = __barry_value; };
                }
            }
        }
        if best_error < 0.181_f64 {
            { let __barry_value = rows; self.rows = __barry_value; };
            { let __barry_value = columns; self.columns = __barry_value; };
            { let __barry_value = threshold; self.threshold = __barry_value; };
            { let __barry_value = contrast; self.contrast = __barry_value; };
            { let __barry_value = polarity; self.polarity = __barry_value; };
            { let __barry_value = best_error; self.fit_error = __barry_value; };
            for i in 0_i64..9_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.best_homography[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.homography[__barry_index] = __barry_value; };
            }
            let success: bool = ({  barry_core__dm_canonical(&self.best_corners, &mut self.corners) } && self._sample_and_decode(pixels.clone(), width, height, stride, deadline, admit_until));
            if success && (!self._expired(deadline)) {
                return true;
            }
            self.decoder._reset_output();
        }
        self._visible_prefix(records);
        if (!self.complete) || (!self.decoder.complete.clone()) || (!self._admitted(deadline, admit_until)) {
            return false;
        }
        if self.closed {
            panic!("{}", "Data Matrix frontend is closed".to_string());
        }
        supplied = (self.coarse_proposal.len() as i64) >= 8_i64;
        if supplied {
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.coarse_proposal[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.oriented[__barry_index] = __barry_value; };
            }
        }
        return self._decode_copied_region(pixels.clone(), width, height, stride, supplied, deadline, admit_until);
    }

    /// Copy supplied pixel-space corners before classifying and decoding; borrowed caller geometry is not retained.
    pub(crate) fn decode_region(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, corners: &[f64], deadline: f64, admit_until: f64) -> bool {
        if self.closed {
            panic!("{}", "Data Matrix frontend is closed".to_string());
        }
        let supplied: bool = (corners.len() as i64) >= 8_i64;
        let _i: i64 = 0_i64;
        if supplied {
            for i in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(corners[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.oriented[__barry_index] = __barry_value; };
            }
        }
        return self._decode_copied_region(pixels.clone(), width, height, stride, supplied, deadline, admit_until);
    }

    /// Classify copied geometry and run sampling/decoding, distinguishing supplied from discovered regions.
    pub(crate) fn _decode_copied_region(&mut self, pixels: BarryGray, width: i64, height: i64, stride: i64, supplied: bool, deadline: f64, admit_until: f64) -> bool {
        let _i: i64 = 0_i64;
        self._reset();
        if !self._admitted(deadline, admit_until) {
            return false;
        }
        self._image(pixels.clone(), width, height, stride);
        if (!supplied) || (!{  barry_core__dm_canonical(&self.oriented, &mut self.proposal) }) {
            return false;
        }
        self._prepare_classification(false);
        let mut success: bool = self._classify(pixels.clone(), width, height, stride, deadline, admit_until, 480_i64) && self._sample_and_decode(pixels.clone(), width, height, stride, deadline, admit_until);
        if success && self._expired(deadline) {
            self.decoder._reset_output();
            { let __barry_value = false; self.decoder.complete = __barry_value; };
            { let __barry_value = 1_i64; self.decoder.stop_code = __barry_value; };
            { let __barry_value = 9_i64; self.decoder.error_code = __barry_value; };
            success = false;
        }
        if !success {
            self._expired(deadline);
            { let __barry_value = 0_i64; self.rows = __barry_value; };
            { let __barry_value = 0_i64; self.columns = __barry_value; };
            { let __barry_value = 0.0_f64; self.contrast = __barry_value; };
            { let __barry_value = 0.0_f64; self.fit_error = __barry_value; };
            { let __barry_value = 0_i64; self.polarity = __barry_value; };
            for i in 0_i64..8_i64 {
                { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(i); self.corners[__barry_index] = __barry_value; };
            }
        }
        return success;
    }

    /// Permanently close this backend; frontend/decoder output is reset where applicable. Further processing is invalid.
    pub fn close(&mut self) {
        if !self.closed {
            self._reset();
            self.numerics.close();
            self.source_numerics.close();
            self.decoder.close();
            { let __barry_value = 0_i64; self.count = __barry_value; };
            { let __barry_value = 0_i64; self.rows = __barry_value; };
            { let __barry_value = 0_i64; self.columns = __barry_value; };
            { let __barry_value = true; self.closed = __barry_value; };
        }
    }
}
