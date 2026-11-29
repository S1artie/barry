// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Source-backed stripe-height refinement tracks contrast edges away from a decoded
//! axis, fits common bar-tip lines, and constructs a convex source-image quadrilateral.
//! The across-axis profile has 256 columns; tracking advances in half-pixel height steps.
//! Validity masks distinguish observed white tips from out-of-image/censored samples.
//! Guard tracks may retain physically extended retail tips. Fixed track and fit scratch
//! is reused; no inferred payload supplies missing source contrast. Deadlines stay absolute.

// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;

/// Reusable StripeHeightKernel state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct StripeHeightKernel {
    /// Reusable 256-column source gray profile, then track-fit ordinate scratch.
    pub values: crate::buffers::F64Buffer,
    /// Source-pixel x/y origins passed to row sampling.
    pub origins: crate::buffers::F64Buffer,
    /// Source-pixel x/y increment per profile sample.
    pub deltas: crate::buffers::F64Buffer,
    /// Per-sample observation mask; zero means outside valid source evidence.
    pub sample_valid: crate::buffers::I64Buffer,
    /// Reusable gray-level flank samples, ten entries per track.
    pub flank_values: crate::buffers::F64Buffer,
    /// Per-flank source validity flags; zero is not observed white.
    pub flank_valid: crate::buffers::I64Buffer,
    /// Reusable left-flank validity scratch.
    pub valid_left: crate::buffers::I64Buffer,
    /// Reusable right-flank validity scratch.
    pub valid_right: crate::buffers::I64Buffer,
    /// Reusable ranking/gradient score scratch; interpretation belongs to the current phase.
    pub scores: crate::buffers::F64Buffer,
    /// Reusable sorted gray values or signed track-end steps for robust fitting.
    pub ordered: crate::buffers::F64Buffer,
    /// Selected stripe-edge profile columns, or normalized seed centers in the seed kernel.
    pub centers: crate::buffers::I64Buffer,
    /// Current tracked profile-column indices.
    pub positions: crate::buffers::I64Buffer,
    /// Signed tracking-step endpoints; opposite-sign encoding marks censored exits until compaction.
    pub ends: crate::buffers::I64Buffer,
    /// Per-track gray-level contrast floor.
    pub minimum_contrast: crate::buffers::F64Buffer,
    /// Eight source-pixel x/y corner scalars before canonical ordering.
    pub fitted: crate::buffers::F64Buffer,
    /// Eight source-pixel x/y corner scalars after canonical ordering.
    pub corners: crate::buffers::F64Buffer,
    /// Clipped inclusive source-pixel left bound.
    pub left: i64,
    /// Clipped inclusive source-pixel top bound.
    pub top: i64,
    /// Clipped exclusive source-pixel right bound.
    pub right: i64,
    /// Clipped exclusive source-pixel bottom bound.
    pub bottom: i64,
    /// Source-pixel x displacement along the left quad side.
    pub height_lx: f64,
    /// Source-pixel y displacement along the left quad side.
    pub height_ly: f64,
    /// Source-pixel x displacement along the right quad side.
    pub height_rx: f64,
    /// Source-pixel y displacement along the right quad side.
    pub height_ry: f64,
    /// Current across-line source-pixel x origin.
    pub height_left_x: f64,
    /// Current across-line source-pixel y origin.
    pub height_left_y: f64,
    /// Current across-line source-pixel x span.
    pub height_delta_x: f64,
    /// Current across-line source-pixel y span.
    pub height_delta_y: f64,
    /// Retail module count for guard-aware tracking; zero selects generic stripes.
    pub height_modules: i64,
    pub(crate) inverted: bool,
    /// Whether retained height support is source-censored rather than an observed tip termination.
    pub height_censored: bool,
}

impl StripeHeightKernel {
    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new() -> Self {
        let mut __field_values: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_origins: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_deltas: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_sample_valid: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_flank_values: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_flank_valid: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_valid_left: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_valid_right: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_scores: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_ordered: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_centers: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_positions: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_ends: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_minimum_contrast: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_fitted: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_corners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_left = 0;
        let mut __field_top = 0;
        let mut __field_right = 0;
        let mut __field_bottom = 0;
        let mut __field_height_lx = 0.0;
        let mut __field_height_ly = 0.0;
        let mut __field_height_rx = 0.0;
        let mut __field_height_ry = 0.0;
        let mut __field_height_left_x = 0.0;
        let mut __field_height_left_y = 0.0;
        let mut __field_height_delta_x = 0.0;
        let mut __field_height_delta_y = 0.0;
        let mut __field_height_modules = 0;
        let mut __field_height_censored = false;
        '__ctor_30: {
            __field_values = crate::buffers::filled_f64(0.0_f64, usize::try_from(32768_i64).expect("negative capacity"));
            __field_origins = crate::buffers::filled_f64(0.0_f64, usize::try_from(256_i64).expect("negative capacity"));
            __field_deltas = crate::buffers::filled_f64(0.0_f64, usize::try_from(256_i64).expect("negative capacity"));
            __field_sample_valid = crate::buffers::filled_i64(0_i64, usize::try_from(32768_i64).expect("negative capacity"));
            __field_flank_values = crate::buffers::filled_f64(0.0_f64, usize::try_from(1280_i64).expect("negative capacity"));
            __field_flank_valid = crate::buffers::filled_i64(0_i64, usize::try_from(1280_i64).expect("negative capacity"));
            __field_valid_left = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_valid_right = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_scores = crate::buffers::filled_f64(0.0_f64, usize::try_from(512_i64).expect("negative capacity"));
            __field_ordered = crate::buffers::filled_f64(0.0_f64, usize::try_from(256_i64).expect("negative capacity"));
            __field_centers = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_positions = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_ends = crate::buffers::filled_i64(0_i64, usize::try_from(128_i64).expect("negative capacity"));
            __field_minimum_contrast = crate::buffers::filled_f64(0.0_f64, usize::try_from(128_i64).expect("negative capacity"));
            __field_fitted = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_corners = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_left = 0_i64;
            __field_top = 0_i64;
            __field_right = 0_i64;
            __field_bottom = 0_i64;
            __field_height_lx = 0.0_f64;
            __field_height_ly = 0.0_f64;
            __field_height_rx = 0.0_f64;
            __field_height_ry = 0.0_f64;
            __field_height_left_x = 0.0_f64;
            __field_height_left_y = 0.0_f64;
            __field_height_delta_x = 0.0_f64;
            __field_height_delta_y = 0.0_f64;
            __field_height_modules = 0_i64;
            __field_height_censored = false;
        }
        StripeHeightKernel {
            values: __field_values,
            origins: __field_origins,
            deltas: __field_deltas,
            sample_valid: __field_sample_valid,
            flank_values: __field_flank_values,
            flank_valid: __field_flank_valid,
            valid_left: __field_valid_left,
            valid_right: __field_valid_right,
            scores: __field_scores,
            ordered: __field_ordered,
            centers: __field_centers,
            positions: __field_positions,
            ends: __field_ends,
            minimum_contrast: __field_minimum_contrast,
            fitted: __field_fitted,
            corners: __field_corners,
            left: __field_left,
            top: __field_top,
            right: __field_right,
            bottom: __field_bottom,
            height_lx: __field_height_lx,
            height_ly: __field_height_ly,
            height_rx: __field_height_rx,
            height_ry: __field_height_ry,
            height_left_x: __field_height_left_x,
            height_left_y: __field_height_left_y,
            height_delta_x: __field_height_delta_x,
            height_delta_y: __field_height_delta_y,
            height_modules: __field_height_modules,
            inverted: false,
            height_censored: __field_height_censored,
        }
    }

    /// Interpolate the across-body source line at a dimensionless height fraction; publish its source-pixel origin and delta.
    pub fn _height_line(&mut self, quad: &[f64], fraction: f64) {
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)])) + (fraction * self.height_lx); self.height_left_x = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)])) + (fraction * self.height_ly); self.height_left_y = __barry_value; };
        { let __barry_value = (to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + (fraction * self.height_rx)) - self.height_left_x; self.height_delta_x = __barry_value; };
        { let __barry_value = (to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + (fraction * self.height_ry)) - self.height_left_y; self.height_delta_y = __barry_value; };
    }

    /// Smooth the 256-column center profile and select separated negative-gradient minima; return the number of candidate track centers.
    pub fn _edge_starts(&mut self) -> i64 {
        { let __barry_value = to_f64(&(self.values[crate::numeric::checked_scratch_index(0_i64)])); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.ordered[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(self.values[crate::numeric::checked_scratch_index(255_i64)])); let __barry_index = crate::numeric::checked_scratch_index(255_i64); self.ordered[__barry_index] = __barry_value; };
        let _column: i64;
        for column in 1_i64..255_i64 {
            { let __barry_value = ((0.25_f64 * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(column - 1_i64)]))))) + (0.5_f64 * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(column)])))))) + (0.25_f64 * to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(column + 1_i64)]))))); let __barry_index = crate::numeric::checked_scratch_index(column); self.ordered[__barry_index] = __barry_value; };
        }
        for column in 0_i64..255_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(column + 1_i64)])))) - to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(column)])))); let __barry_index = crate::numeric::checked_scratch_index(column); self.scores[__barry_index] = __barry_value; };
        }
        let mut selected: i64 = 0_i64;
        for position in 2_i64..255_i64 {
            let gradient: f64 = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(position - 1_i64)]))));
            if (gradient < to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(position - 2_i64)]))))) && (gradient <= to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(position)]))))) && (gradient < (-2.0_f64)) {
                if (selected > 0_i64) && ((position - to_i64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(selected - 1_i64)]))))) < 3_i64) {
                    if gradient < to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(to_i64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(selected - 1_i64)])))) - 1_i64)])))) {
                        { let __barry_value = to_i64(&(position)); let __barry_index = crate::numeric::checked_scratch_index(selected - 1_i64); self.centers[__barry_index] = __barry_value; };
                    }
                } else {
                    { let __barry_value = to_i64(&(position)); let __barry_index = crate::numeric::checked_scratch_index(selected); self.centers[__barry_index] = __barry_value; };
                    selected += 1_i64;
                }
            }
        }
        return selected;
    }

    fn _orient_flanks(&mut self, count: usize) {
        if !self.inverted { return; }
        let limit = count * 10;
        for pair in self.flank_values[..limit].chunks_exact_mut(2) {
            pair.swap(0, 1);
        }
        for pair in self.flank_valid[..limit].chunks_exact_mut(2) {
            pair.swap(0, 1);
        }
    }

    /// Track valid flank contrast in the signed height direction, checking the original deadline.
    /// Separate observed tip endings from censored source exits; return retained track count, zero for insufficient evidence or expiry.
    pub(crate) fn _track(&mut self, numerics: &mut DecodeNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, quad: &[f64], tracks: i64, step_size: f64, maximum_steps: i64, step: i64, deadline: f64, source_censor_extent: bool) -> i64 { { let __barry_value = false; self.height_censored = __barry_value; };
    let _i: i64;
    for i in 0_i64..tracks {
        { let __barry_value = to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.positions[__barry_index] = __barry_value; };
        { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(i); self.ends[__barry_index] = __barry_value; };
    }
    for row in 1_i64..(maximum_steps + 1_i64) {
        if (({ let __barry_left: i64 = row; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return 0_i64;
        }
        { let __barry_arg_1 = 0.5_f64 + (to_f64(&((step * row))) * step_size); self._height_line(&*quad, __barry_arg_1) };
        if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = self.height_left_x; let __barry_arg_5 = self.height_left_y; let __barry_arg_6 = self.height_delta_x; let __barry_arg_7 = self.height_delta_y; let __barry_arg_9 = tracks; let __barry_arg_12 = deadline; numerics.height_flanks(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, &self.positions, __barry_arg_9, &mut self.flank_values, &mut self.flank_valid, __barry_arg_12) } {
            return 0_i64;
        }
        self._orient_flanks(tracks as usize);
        let any_live: bool = { let __barry_arg_5 = tracks; let __barry_arg_6 = row; let __barry_arg_7 = step; numerics.height_step(&mut self.positions, &mut self.ends, &self.minimum_contrast, &self.flank_values, &self.flank_valid, __barry_arg_5, __barry_arg_6, __barry_arg_7) };
        if !any_live {
            break;
        }
    }
    let mut observed_tracks: i64 = 0_i64;
    let mut minimum_column: i64 = 0_i64;
    let mut maximum_column: i64 = 0_i64;
    let mut censored: i64 = 0_i64;
    let mut censored_minimum: i64 = 0_i64;
    let mut censored_maximum: i64 = 0_i64;
    let mut tick: i64;
    for i in 0_i64..tracks {
        tick = to_i64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index(i)]))));
        if (tick * step) < 0_i64 {
            tick = (-tick) - step;
            if tick == (step * maximum_steps) {
                continue;
            }
            if censored == 0_i64 {
                censored_minimum = to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)]))));
                censored_maximum = to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)]))));
            } else {
                censored_minimum = minimum(censored_minimum, to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))));
                censored_maximum = maximum(censored_maximum, to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))));
            }
            censored += 1_i64;
        } else if tick != (step * maximum_steps) {
            if observed_tracks == 0_i64 {
                minimum_column = to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)]))));
                maximum_column = to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)]))));
            } else {
                minimum_column = minimum(minimum_column, to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))));
                maximum_column = maximum(maximum_column, to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))));
            }
            observed_tracks += 1_i64;
        }
    }
    let mut minimum_tracks: i64 = 8_i64;
    if self.height_modules != 0_i64 {
        minimum_tracks = 4_i64;
    }
    // A source exit is not a visible white tip. Use its extent only through the
    // explicit censored path, with enough tracks spanning the decoded body.
    let use_censored: bool = (observed_tracks < minimum_tracks) || ((self.height_modules != 0_i64) && ((((to_f64(&((maximum_column - minimum_column))) * 1.05_f64) as f64) / (255.0_f64 as f64)) < 0.4_f64));
    if use_censored {
        { let __barry_value = (censored >= minimum_tracks) && ((self.height_modules == 0_i64) || ((((to_f64(&((censored_maximum - censored_minimum))) * 1.05_f64) as f64) / (255.0_f64 as f64)) >= 0.4_f64)); self.height_censored = __barry_value; };
        if (!source_censor_extent) || (!self.height_censored) {
            return 0_i64;
        }
    }
    let mut retained: i64 = 0_i64;
    for i in 0_i64..tracks {
        tick = to_i64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index(i)]))));
        let is_censored: bool = (tick * step) < 0_i64;
        if is_censored {
            tick = (-tick) - step;
        }
        if (is_censored == use_censored) && (tick != (step * maximum_steps)) {
            { let __barry_value = to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(retained); self.positions[__barry_index] = __barry_value; };
            { let __barry_value = tick; let __barry_index = crate::numeric::checked_scratch_index(retained); self.ends[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(tick)); let __barry_index = crate::numeric::checked_scratch_index(retained); self.ordered[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(retained); self.values[__barry_index] = __barry_value; };
            retained += 1_i64;
        }
    }
    { let __barry_arg_1 = retained; barry_core__pd_sort(&mut self.ordered, __barry_arg_1) };
    return retained; }

    /// Fit a common tip line from bounded track ends, rejecting continuing stripes rather than following neighboring printing.
    pub fn _tip_line(&mut self, tracks: i64, step_size: f64, step: i64, guarded: bool) {
        let _i: i64;
        for i in 0_i64..tracks {
            { let __barry_value = (-0.025_f64) + (((1.05_f64 * (to_f64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))) - 0.5_f64)) as f64) / (255.0_f64 as f64)); let __barry_index = crate::numeric::checked_scratch_index(i); self.scores[__barry_index] = __barry_value; };
            { let __barry_value = 0.5_f64 + ((to_f64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index(i)])))) + (0.5_f64 * to_f64(&(step)))) * step_size); let __barry_index = crate::numeric::checked_scratch_index(128_i64 + i); self.scores[__barry_index] = __barry_value; };
        }
        if guarded {
            let mut pairs: i64 = 0_i64;
            for i in 0_i64..tracks {
                for j in (i + 1_i64)..tracks {
                    let dx: f64 = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(j)])))) - to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(i)]))));
                    if (dx).abs() > 1e-09_f64 {
                        { let __barry_value = ((to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(128_i64 + j)])))) - to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(128_i64 + i)]))))) as f64) / (dx as f64); let __barry_index = crate::numeric::checked_scratch_index(pairs); self.ordered[__barry_index] = __barry_value; };
                        pairs += 1_i64;
                    }
                }
            }
            let mut guarded_slope: f64 = 0.0_f64;
            let mut middle: i64;
            if pairs > 0_i64 {
                { let __barry_arg_1 = pairs; barry_core__pd_sort(&mut self.ordered, __barry_arg_1) };
                middle = { let __barry_left: i64 = pairs; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
                guarded_slope = to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))));
                if ({ let __barry_left: i64 = pairs; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    guarded_slope = ((to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle - 1_i64)])))) + to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))))) as f64) / (2.0_f64 as f64);
                }
            }
            for i in 0_i64..tracks {
                { let __barry_value = to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(128_i64 + i)])))) - (guarded_slope * to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(i)]))))); let __barry_index = crate::numeric::checked_scratch_index(i); self.ordered[__barry_index] = __barry_value; };
            }
            { let __barry_arg_1 = tracks; barry_core__pd_sort(&mut self.ordered, __barry_arg_1) };
            middle = { let __barry_left: i64 = tracks; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let mut guarded_intercept: f64 = to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))));
            if ({ let __barry_left: i64 = tracks; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                guarded_intercept = ((to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle - 1_i64)])))) + to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))))) as f64) / (2.0_f64 as f64);
            }
            { let __barry_value = guarded_intercept; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.fitted[__barry_index] = __barry_value; };
            { let __barry_value = guarded_intercept + guarded_slope; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.fitted[__barry_index] = __barry_value; };
            return;
        }
        // A stripe can continue into nearby lettering or a dirt mark after the
        // common bar tip. Such a continuation is still real contrast, but is
        // not evidence that the entire barcode body extends to that point.
        // Fit the majority of observed tips, rather than an outer percentile
        // of all tracks (including those rejected by the slope fit).
        //
        // The repeated median also prevents a few long continuations at one
        // end of the scanline from rotating the tip line. Both medians use
        // existing scratch; at most 128 tracks and 127 slopes per track.
        let mut slopes = 0_i64;
        for i in 0_i64..tracks {
            let mut pairs = 0_i64;
            for j in 0_i64..tracks {
                let dx = self.scores[j as usize] - self.scores[i as usize];
                if dx.abs() > 1e-09_f64 {
                    self.ordered[pairs as usize] =
                        (self.scores[128 + j as usize] - self.scores[128 + i as usize]) / dx;
                    pairs += 1;
                }
            }
            if pairs > 0 {
                barry_core__pd_sort(&mut self.ordered, pairs);
                self.scores[384 + slopes as usize] =
                    barry_core__stripe_percentile(&self.ordered, pairs, 0.5);
                slopes += 1;
            }
        }
        let mut slope = 0.0_f64;
        if slopes > 0 {
            for i in 0_i64..slopes {
                self.ordered[i as usize] = self.scores[384 + i as usize];
            }
            barry_core__pd_sort(&mut self.ordered, slopes);
            slope = barry_core__stripe_percentile(&self.ordered, slopes, 0.5);
        }
        for i in 0_i64..tracks {
            self.ordered[i as usize] =
                self.scores[128 + i as usize] - slope * self.scores[i as usize];
        }
        barry_core__pd_sort(&mut self.ordered, tracks);
        let intercept = barry_core__stripe_percentile(&self.ordered, tracks, 0.5);
        self.fitted[0] = intercept;
        self.fitted[1] = intercept + slope;
    }

    /// Estimate the tip-line shear from the retained tracks for one side; the returned value is used in quadrilateral interpolation.
    pub fn _tip_shear(&mut self, tracks: i64, step_size: f64, step: i64, side: i64) -> f64 {
        let mut count: i64 = 0_i64;
        for i in 0_i64..tracks {
            let initial: f64 = to_f64(&(to_f64(&(self.values[crate::numeric::checked_scratch_index(i)]))));
            let units: f64 = ((-0.025_f64) + (((1.05_f64 * (initial - 0.5_f64)) as f64) / (255.0_f64 as f64))) * to_f64(&(self.height_modules));
            let mut group: bool = units <= 2.75_f64;
            if side != 0_i64 {
                group = units >= (to_f64(&(self.height_modules)) - 5.75_f64);
            }
            let delta_v: f64 = (to_f64(&(to_i64(&(self.ends[crate::numeric::checked_scratch_index(i)])))) + (0.5_f64 * to_f64(&(step)))) * step_size;
            if group && ((delta_v).abs() > step_size) {
                { let __barry_value = (((to_f64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)])))) - initial) * ((1.05_f64 as f64) / (255.0_f64 as f64))) as f64) / (delta_v as f64); let __barry_index = crate::numeric::checked_scratch_index(count); self.ordered[__barry_index] = __barry_value; };
                count += 1_i64;
            }
        }
        if count == 0_i64 {
            return 0.0_f64;
        }
        { let __barry_arg_1 = count; barry_core__pd_sort(&mut self.ordered, __barry_arg_1) };
        let middle: i64 = { let __barry_left: i64 = count; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        let mut result: f64 = to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))));
        if ({ let __barry_left: i64 = count; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
            result = ((to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle - 1_i64)])))) + to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(middle)]))))) as f64) / (2.0_f64 as f64);
        }
        return result;
    }

    /// Intersect the interpolated body side with the fitted tip/shear and write one fitted source-pixel corner; false rejects invalid geometry.
    pub fn _tip_corner(&mut self, quad: &[f64], start: f64, end: f64, shear: f64, side: i64, index: i64) -> bool {
        let slope: f64 = end - start;
        let denominator: f64 = 1.0_f64 - (shear * slope);
        if (denominator).abs() < 1e-09_f64 {
            return false;
        }
        let u: f64 = ((to_f64(&(side)) + (shear * (start - 0.5_f64))) as f64) / (denominator as f64);
        let v: f64 = start + (slope * u);
        let left_x: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)])) + (v * self.height_lx);
        let left_y: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)])) + (v * self.height_ly);
        let right_x: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + (v * self.height_rx);
        let right_y: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + (v * self.height_ry);
        { let __barry_value = left_x + (u * (right_x - left_x)); let __barry_index = crate::numeric::checked_scratch_index(index); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = left_y + (u * (right_y - left_y)); let __barry_index = crate::numeric::checked_scratch_index(index + 1_i64); self.fitted[__barry_index] = __barry_value; };
        return true;
    }

    /// Validate finite convex nondegenerate fitted corners, canonicalize winding/start corner, and clip floor/ceil bounds to image dimensions.
    pub fn _finish(&mut self, width: i64, height: i64) -> bool {
        let mut positive: bool = true;
        let mut negative: bool = true;
        let mut signed: f64 = 0.0_f64;
        let mut first: i64 = 0_i64;
        let _i: i64;
        let mut j: i64;
        for i in 0_i64..4_i64 {
            j = { let __barry_left: i64 = i + 1_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let k: i64 = { let __barry_left: i64 = i + 2_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            let x: f64 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(i * 2_i64)]))));
            let y: f64 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)]))));
            if (!f64_isfinite(x)) || (!f64_isfinite(y)) {
                return false;
            }
            let cross: f64 = ((to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(j * 2_i64)])))) - x) * (to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((k * 2_i64) + 1_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])))))) - ((to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])))) - y) * (to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(k * 2_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(j * 2_i64)]))))));
            positive = positive && (cross > 0.0_f64);
            negative = negative && (cross < 0.0_f64);
            if (y < to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))))) || ((y == to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((first * 2_i64) + 1_i64)]))))) && (x < to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(first * 2_i64)])))))) {
                first = i;
            }
        }
        if (!positive) && (!negative) {
            return false;
        }
        for i in 1_i64..3_i64 {
            signed += ((to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(i * 2_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(0_i64)]))))) * (to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(((i + 1_i64) * 2_i64) + 1_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(1_i64)])))))) - ((to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(1_i64)]))))) * (to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index((i + 1_i64) * 2_i64)])))) - to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(0_i64)]))))));
        }
        signed *= 0.5_f64;
        if (signed).abs() <= 1e-09_f64 {
            return false;
        }
        for i in 0_i64..4_i64 {
            j = { let __barry_left: i64 = first + i; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            if signed < 0.0_f64 {
                j = { let __barry_left: i64 = (first - i) + 4_i64; let __barry_right: i64 = 4_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } };
            }
            { let __barry_value = to_f64(&(self.fitted[crate::numeric::checked_scratch_index(j * 2_i64)])); let __barry_index = crate::numeric::checked_scratch_index(i * 2_i64); self.corners[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(self.fitted[crate::numeric::checked_scratch_index((j * 2_i64) + 1_i64)])); let __barry_index = crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64); self.corners[__barry_index] = __barry_value; };
        }
        let mut xmin: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(0_i64)]))));
        let mut xmax: f64 = xmin;
        let mut ymin: f64 = to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(1_i64)]))));
        let mut ymax: f64 = ymin;
        for i in 1_i64..4_i64 {
            xmin = minimum(xmin, to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(i * 2_i64)])))));
            xmax = maximum(xmax, to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index(i * 2_i64)])))));
            ymin = minimum(ymin, to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])))));
            ymax = maximum(ymax, to_f64(&(to_f64(&(self.corners[crate::numeric::checked_scratch_index((i * 2_i64) + 1_i64)])))));
        }
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(floor(xmin))))); self.left = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(floor(ymin))))); self.top = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(width, to_i64(&(ceil(xmax))))); self.right = __barry_value; };
        { let __barry_value = maximum(0_i64, minimum(height, to_i64(&(ceil(ymax))))); self.bottom = __barry_value; };
        return (self.left < self.right) && (self.top < self.bottom);
    }

    /// Find supported sampling fractions from source-height evidence and write into caller scratch; return the populated count before the absolute deadline.
    pub(crate) fn recovery_fractions(&mut self, numerics: &mut DecodeNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, quad: &[f64], angle: f64, deadline: f64, fractions: &mut [f64]) -> i64 { let _row: i64 = 0_i64;
    let lx: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(6_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)]));
    let ly: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(7_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)]));
    let rx: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(4_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)]));
    let ry: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(5_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)]));
    let mut ax: f64 = (((to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + to_f64(&(quad[crate::numeric::checked_scratch_index(4_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(6_i64)]))) * 0.5_f64;
    let mut ay: f64 = (((to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + to_f64(&(quad[crate::numeric::checked_scratch_index(5_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(7_i64)]))) * 0.5_f64;
    if angle != 0.0_f64 {
        let c: f64 = cos(angle);
        let s: f64 = sin(angle);
        let rotated: f64 = (ax * c) - (ay * s);
        ay = (ax * s) + (ay * c);
        ax = rotated;
    }
    let length: f64 = sqrt((ax * ax) + (ay * ay));
    let normal: f64 = 0.5_f64 * (sqrt((lx * lx) + (ly * ly)) + sqrt((rx * rx) + (ry * ry)));
    for row in 0_i64..128_i64 {
        if (({ let __barry_left: i64 = row; let __barry_right: i64 = 16_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return 0_i64;
        }
        let mut fraction: f64 = (-0.25_f64) + (to_f64(&(row)) * ((1.5_f64 as f64) / (127.0_f64 as f64)));
        if row == 127_i64 {
            fraction = 1.25_f64;
        }
        let center_x: f64 = ((to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)])) + (fraction * lx)) + (to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + (fraction * rx))) * 0.5_f64;
        let center_y: f64 = ((to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)])) + (fraction * ly)) + (to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + (fraction * ry))) * 0.5_f64;
        { let __barry_value = (center_x - ax) - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(row * 2_i64); self.origins[__barry_index] = __barry_value; };
        { let __barry_value = (center_y - ay) - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index((row * 2_i64) + 1_i64); self.origins[__barry_index] = __barry_value; };
        { let __barry_value = ((2.0_f64 as f64) / (255.0_f64 as f64)) * ax; let __barry_index = crate::numeric::checked_scratch_index(row * 2_i64); self.deltas[__barry_index] = __barry_value; };
        { let __barry_value = ((2.0_f64 as f64) / (255.0_f64 as f64)) * ay; let __barry_index = crate::numeric::checked_scratch_index((row * 2_i64) + 1_i64); self.deltas[__barry_index] = __barry_value; };
    }
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_6 = 128_i64; let __barry_arg_7 = 256_i64; let __barry_arg_10 = deadline; numerics.sample_rows(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.origins, &self.deltas, __barry_arg_6, __barry_arg_7, &mut self.values, &mut self.sample_valid, __barry_arg_10) } {
        return 0_i64;
    }
    let dx: f64 = maximum(((2.0_f64 * length) as f64) / (255.0_f64 as f64), 0.001_f64);
    let dy: f64 = maximum(((1.5_f64 * normal) as f64) / (127.0_f64 as f64), 0.001_f64);
    if !{ let __barry_arg_2 = dx; let __barry_arg_3 = dy; let __barry_arg_8 = deadline; numerics.recovery_scores(&self.values, &self.sample_valid, __barry_arg_2, __barry_arg_3, &mut self.valid_left, &mut self.valid_right, &mut self.ordered, &mut self.scores, __barry_arg_8) } {
        return 0_i64;
    }
    for row in 0_i64..128_i64 {
        { let __barry_value = -to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(row)])))); let __barry_index = crate::numeric::checked_scratch_index(row); self.ordered[__barry_index] = __barry_value; };
    }
    if !{ let __barry_arg_1 = 128_i64; let __barry_arg_4 = deadline; numerics.stable_order(&self.ordered, __barry_arg_1, &mut self.positions, &mut self.valid_left, __barry_arg_4) } {
        return 0_i64;
    }
    if perf_counter() >= deadline {
        return 0_i64;
    }
    let mut count: i64 = 0_i64;
    for i in 0_i64..128_i64 {
        let selected: i64 = to_i64(&(to_i64(&(self.positions[crate::numeric::checked_scratch_index(i)]))));
        if (to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(selected)])))) <= 0.0_f64) || (count == 16_i64) {
            break;
        }
        let mut base: f64 = (-0.25_f64) + (to_f64(&(selected)) * ((1.5_f64 as f64) / (127.0_f64 as f64)));
        if selected == 127_i64 {
            base = 1.25_f64;
        }
        { let __barry_value = base; let __barry_index = crate::numeric::checked_scratch_index(count); fractions[__barry_index] = __barry_value; };
        count += 1_i64;
    }
    { let __barry_value = 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(count); fractions[__barry_index] = __barry_value; };
    { let __barry_value = 0.1_f64; let __barry_index = crate::numeric::checked_scratch_index(count + 1_i64); fractions[__barry_index] = __barry_value; };
    { let __barry_value = 0.9_f64; let __barry_index = crate::numeric::checked_scratch_index(count + 2_i64); fractions[__barry_index] = __barry_value; };
    return count + 3_i64; }

    /// Refine the supplied eight-scalar source-pixel quad using valid center/flank samples and common tip fits.
    /// `modules == 0` disables retail guard-specific tracking. Censored tips need the permitted fallback rather than fabricated white evidence.
    /// False leaves no promise of a complete fitted result; all sampling shares the supplied absolute deadline.
    pub(crate) fn refine(&mut self, numerics: &mut DecodeNumerics, pixels: BarryGray, width: i64, height: i64, stride: i64, quad: &[f64], deadline: f64, modules: i64, use_learned_censored: bool, fallback: &[f64], initial_tracks: i64) -> bool { if perf_counter() >= deadline {
        return false;
    }
    let lx: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(6_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)]));
    let ly: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(7_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)]));
    let rx: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(4_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)]));
    let ry: f64 = to_f64(&(quad[crate::numeric::checked_scratch_index(5_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)]));
    let body_height: f64 = maximum(sqrt((lx * lx) + (ly * ly)), sqrt((rx * rx) + (ry * ry)));
    let ax: f64 = (((to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)]))) + to_f64(&(quad[crate::numeric::checked_scratch_index(4_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(6_i64)]))) * 0.5_f64;
    let ay: f64 = (((to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) - to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)]))) + to_f64(&(quad[crate::numeric::checked_scratch_index(5_i64)]))) - to_f64(&(quad[crate::numeric::checked_scratch_index(7_i64)]))) * 0.5_f64;
    let across: f64 = sqrt((ax * ax) + (ay * ay));
    if (!f64_isfinite(body_height + across)) || (minimum(body_height, across) < 3.0_f64) {
        return false;
    }
    { let __barry_value = lx; self.height_lx = __barry_value; };
    { let __barry_value = ly; self.height_ly = __barry_value; };
    { let __barry_value = rx; self.height_rx = __barry_value; };
    { let __barry_value = ry; self.height_ry = __barry_value; };
    { let __barry_value = modules; self.height_modules = __barry_value; };
    let step_size: f64 = (0.5_f64 as f64) / (body_height as f64);
    let maximum_steps: i64 = to_i64(&(ceil(4.0_f64 * maximum(body_height, across))));
    { let __barry_arg_1 = 0.5_f64; self._height_line(&*quad, __barry_arg_1) };
    { let __barry_value = (self.height_left_x - (0.025_f64 * self.height_delta_x)) - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.origins[__barry_index] = __barry_value; };
    { let __barry_value = (self.height_left_y - (0.025_f64 * self.height_delta_y)) - 0.5_f64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.origins[__barry_index] = __barry_value; };
    { let __barry_value = ((1.05_f64 as f64) / (255.0_f64 as f64)) * self.height_delta_x; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.deltas[__barry_index] = __barry_value; };
    { let __barry_value = ((1.05_f64 as f64) / (255.0_f64 as f64)) * self.height_delta_y; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.deltas[__barry_index] = __barry_value; };
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_6 = 1_i64; let __barry_arg_7 = 256_i64; let __barry_arg_10 = deadline; numerics.sample_rows(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &self.origins, &self.deltas, __barry_arg_6, __barry_arg_7, &mut self.values, &mut self.sample_valid, __barry_arg_10) } {
        return false;
    }
    if self.inverted {
        for value in &mut self.values[..256] { *value = 255. - *value; }
    }
    for column in 0_i64..256_i64 {
        if to_i64(&(to_i64(&(self.sample_valid[crate::numeric::checked_scratch_index(column)])))) == 0_i64 {
            return false;
        }
        { let __barry_value = to_f64(&(self.values[crate::numeric::checked_scratch_index(column)])); let __barry_index = crate::numeric::checked_scratch_index(column); self.ordered[__barry_index] = __barry_value; };
    }
    if perf_counter() >= deadline {
        return false;
    }
    { let __barry_arg_1 = 256_i64; barry_core__pd_sort(&mut self.ordered, __barry_arg_1) };
    let black: f64 = { let __barry_arg_1 = 256_i64; let __barry_arg_2 = 0.1_f64; barry_core__stripe_percentile(&self.ordered, __barry_arg_1, __barry_arg_2) };
    let white: f64 = { let __barry_arg_1 = 256_i64; let __barry_arg_2 = 0.8_f64; barry_core__stripe_percentile(&self.ordered, __barry_arg_1, __barry_arg_2) };
    if (white - black) < 12.0_f64 {
        return false;
    }
    let starts: i64 = self._edge_starts();
    let _i: i64;
    for i in 0_i64..starts {
        { let __barry_value = to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.positions[__barry_index] = __barry_value; };
    }
    if !{ let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_4 = self.height_left_x; let __barry_arg_5 = self.height_left_y; let __barry_arg_6 = self.height_delta_x; let __barry_arg_7 = self.height_delta_y; let __barry_arg_9 = starts; let __barry_arg_12 = deadline; numerics.height_flanks(__barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, &self.positions, __barry_arg_9, &mut self.flank_values, &mut self.flank_valid, __barry_arg_12) } {
        return false;
    }
    self._orient_flanks(starts as usize);
    let mut tracks: i64 = 0_i64;
    let mut position: i64;
    for i in 0_i64..starts {
        position = to_i64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)]))));
        let contrast: f64 = to_f64(&(to_f64(&(self.flank_values[crate::numeric::checked_scratch_index(i * 10_i64)])))) - to_f64(&(to_f64(&(self.flank_values[crate::numeric::checked_scratch_index((i * 10_i64) + 1_i64)]))));
        let observed: bool = (to_i64(&(to_i64(&(self.flank_valid[crate::numeric::checked_scratch_index(i * 10_i64)])))) != 0_i64) && (to_i64(&(to_i64(&(self.flank_valid[crate::numeric::checked_scratch_index((i * 10_i64) + 1_i64)])))) != 0_i64);
        if (contrast >= 8.0_f64) && observed {
            { let __barry_value = to_i64(&(position)); let __barry_index = crate::numeric::checked_scratch_index(tracks); self.centers[__barry_index] = __barry_value; };
            { let __barry_value = to_f64(&(maximum(4.0_f64, 0.2_f64 * contrast))); let __barry_index = crate::numeric::checked_scratch_index(tracks); self.minimum_contrast[__barry_index] = __barry_value; };
            tracks += 1_i64;
        }
    }
    if tracks < initial_tracks {
        return false;
    }
    if modules != 0_i64 {
        let mut guarded_tracks: i64 = 0_i64;
        for i in 0_i64..tracks {
            position = to_i64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)]))));
            let units: f64 = ((-0.025_f64) + (((1.05_f64 * (to_f64(&(position)) - 0.5_f64)) as f64) / (255.0_f64 as f64))) * to_f64(&(modules));
            let mut distance: f64 = to_f64(&(minimum((units).abs(), ((units - 2.0_f64)).abs())));
            if modules == 51_i64 {
                distance = minimum(distance, minimum(((units - 46.0_f64)).abs(), minimum(((units - 48.0_f64)).abs(), ((units - 50.0_f64)).abs())));
            } else if modules == 67_i64 {
                distance = minimum(distance, minimum(((units - 32.0_f64)).abs(), minimum(((units - 34.0_f64)).abs(), minimum(((units - 64.0_f64)).abs(), ((units - 66.0_f64)).abs()))));
            } else {
                distance = minimum(distance, minimum(((units - 46.0_f64)).abs(), minimum(((units - 48.0_f64)).abs(), minimum(((units - 92.0_f64)).abs(), ((units - 94.0_f64)).abs()))));
            }
            if distance <= 0.75_f64 {
                guarded_tracks += 1_i64;
            }
            { let __barry_value = distance; let __barry_index = crate::numeric::checked_scratch_index(i); self.scores[__barry_index] = __barry_value; };
        }
        let mut tolerance: f64 = 0.75_f64;
        if guarded_tracks < 4_i64 {
            tolerance = 1.5_f64;
        }
        guarded_tracks = 0_i64;
        for i in 0_i64..tracks {
            position = to_i64(&(to_i64(&(self.centers[crate::numeric::checked_scratch_index(i)]))));
            if to_f64(&(to_f64(&(self.scores[crate::numeric::checked_scratch_index(i)])))) <= tolerance {
                { let __barry_value = to_i64(&(position)); let __barry_index = crate::numeric::checked_scratch_index(guarded_tracks); self.centers[__barry_index] = __barry_value; };
                { let __barry_value = to_f64(&(self.minimum_contrast[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(guarded_tracks); self.minimum_contrast[__barry_index] = __barry_value; };
                guarded_tracks += 1_i64;
            }
        }
        if guarded_tracks < 4_i64 {
            return false;
        }
        tracks = guarded_tracks;
    }
    let first_tracks: i64 = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = tracks; let __barry_arg_6 = step_size; let __barry_arg_7 = maximum_steps; let __barry_arg_8 = -1_i64; let __barry_arg_9 = deadline; let __barry_arg_10 = !use_learned_censored; self._track(numerics, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*quad, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10) };
    let mut a0: f64 = 0.0_f64;
    let mut a1: f64 = 0.0_f64;
    let mut first: f64 = 0.0_f64;
    let mut a_left_shear: f64 = 0.0_f64;
    let mut a_right_shear: f64 = 0.0_f64;
    if first_tracks == 0_i64 {
        if (!use_learned_censored) || (!self.height_censored) {
            return false;
        }
    } else {
        first = { let __barry_arg_1 = first_tracks; let __barry_arg_2 = 0.05_f64; barry_core__stripe_percentile(&self.ordered, __barry_arg_1, __barry_arg_2) };
        if self.height_censored {
            a0 = 0.5_f64 + ((to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(0_i64)])))) - 2.0_f64) * step_size);
            a1 = a0;
        } else {
            self._tip_line(first_tracks, step_size, -1_i64, modules != 0_i64);
            a0 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(0_i64)]))));
            a1 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(1_i64)]))));
        }
        if modules != 0_i64 {
            a_left_shear = self._tip_shear(first_tracks, step_size, -1_i64, 0_i64);
            a_right_shear = self._tip_shear(first_tracks, step_size, -1_i64, 1_i64);
        }
    }
    let last_tracks: i64 = { let __barry_arg_0 = pixels.clone(); let __barry_arg_1 = width; let __barry_arg_2 = height; let __barry_arg_3 = stride; let __barry_arg_5 = tracks; let __barry_arg_6 = step_size; let __barry_arg_7 = maximum_steps; let __barry_arg_8 = 1_i64; let __barry_arg_9 = deadline; let __barry_arg_10 = !use_learned_censored; self._track(numerics, __barry_arg_0, __barry_arg_1, __barry_arg_2, __barry_arg_3, &*quad, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, __barry_arg_9, __barry_arg_10) };
    let mut b0: f64 = 0.0_f64;
    let mut b1: f64 = 0.0_f64;
    let mut b_left_shear: f64 = 0.0_f64;
    let mut b_right_shear: f64 = 0.0_f64;
    if last_tracks == 0_i64 {
        if (!use_learned_censored) || (!self.height_censored) || (first_tracks == 0_i64) {
            return false;
        }
    } else {
        let last: f64 = { let __barry_arg_1 = last_tracks; let __barry_arg_2 = 0.95_f64; barry_core__stripe_percentile(&self.ordered, __barry_arg_1, __barry_arg_2) };
        if (first_tracks > 0_i64) && ((last - first) < 3.0_f64) {
            return false;
        }
        if self.height_censored {
            b0 = 0.5_f64 + ((to_f64(&(to_f64(&(self.ordered[crate::numeric::checked_scratch_index(last_tracks - 1_i64)])))) + 2.0_f64) * step_size);
            b1 = b0;
        } else {
            self._tip_line(last_tracks, step_size, 1_i64, modules != 0_i64);
            b0 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(0_i64)]))));
            b1 = to_f64(&(to_f64(&(self.fitted[crate::numeric::checked_scratch_index(1_i64)]))));
        }
        if (first_tracks > 0_i64) && (minimum(b0 - a0, b1 - a1) <= 0.0_f64) {
            return false;
        }
        if modules != 0_i64 {
            b_left_shear = self._tip_shear(last_tracks, step_size, 1_i64, 0_i64);
            b_right_shear = self._tip_shear(last_tracks, step_size, 1_i64, 1_i64);
        }
    }
    if first_tracks == 0_i64 {
        for i in 0_i64..4_i64 {
            { let __barry_value = fallback[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.fitted[__barry_index] = __barry_value; };
        }
    } else if modules != 0_i64 {
        if !{ let __barry_arg_1 = a0; let __barry_arg_2 = a1; let __barry_arg_3 = a_left_shear; let __barry_arg_4 = 0_i64; let __barry_arg_5 = 0_i64; self._tip_corner(&*quad, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = a0; let __barry_arg_2 = a1; let __barry_arg_3 = a_right_shear; let __barry_arg_4 = 1_i64; let __barry_arg_5 = 2_i64; self._tip_corner(&*quad, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
    } else {
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)])) + (a0 * lx); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)])) + (a0 * ly); let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + (a1 * rx); let __barry_index = crate::numeric::checked_scratch_index(2_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + (a1 * ry); let __barry_index = crate::numeric::checked_scratch_index(3_i64); self.fitted[__barry_index] = __barry_value; };
    }
    if last_tracks == 0_i64 {
        for i in 4_i64..8_i64 {
            { let __barry_value = fallback[crate::numeric::checked_scratch_index(i)]; let __barry_index = crate::numeric::checked_scratch_index(i); self.fitted[__barry_index] = __barry_value; };
        }
    } else if modules != 0_i64 {
        if !{ let __barry_arg_1 = b0; let __barry_arg_2 = b1; let __barry_arg_3 = b_right_shear; let __barry_arg_4 = 1_i64; let __barry_arg_5 = 4_i64; self._tip_corner(&*quad, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
        if !{ let __barry_arg_1 = b0; let __barry_arg_2 = b1; let __barry_arg_3 = b_left_shear; let __barry_arg_4 = 0_i64; let __barry_arg_5 = 6_i64; self._tip_corner(&*quad, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
            return false;
        }
    } else {
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(2_i64)])) + (b1 * rx); let __barry_index = crate::numeric::checked_scratch_index(4_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(3_i64)])) + (b1 * ry); let __barry_index = crate::numeric::checked_scratch_index(5_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(0_i64)])) + (b0 * lx); let __barry_index = crate::numeric::checked_scratch_index(6_i64); self.fitted[__barry_index] = __barry_value; };
        { let __barry_value = to_f64(&(quad[crate::numeric::checked_scratch_index(1_i64)])) + (b0 * ly); let __barry_index = crate::numeric::checked_scratch_index(7_i64); self.fitted[__barry_index] = __barry_value; };
    }
    if !self._finish(width, height) {
        return false;
    }
    return perf_counter() < deadline; }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    /// Exercise tip consensus rejects one sided contrast continuations using independent constructed evidence; assertions cover acceptance and retained result state.
    fn tip_consensus_rejects_one_sided_contrast_continuations() {
        // Independent measured tracks on an oblique physical bar-tip line.
        // Four stripes continue past that line into adjacent dark printing.
        for step in [-1_i64, 1_i64] {
            let mut kernel = StripeHeightKernel::new();
            for i in 0..24 {
                kernel.positions[i] = 8 + 8 * i as i64;
                kernel.ends[i] = step * (50 + i as i64);
                if i < 4 {
                    kernel.ends[i] += step * 40;
                }
            }
            kernel._tip_line(24, 0.005, step, false);
            let x = -0.025 + 1.05 * (8.0 - 0.5) / 255.0;
            let y = 0.5 + (step as f64 * 50.5) * 0.005;
            let slope = step as f64 * 0.005 / (8.0 * 1.05 / 255.0);
            let intercept = y - slope * x;
            assert!((kernel.fitted[0] - intercept).abs() < 1e-10);
            assert!((kernel.fitted[1] - intercept - slope).abs() < 1e-10);
        }
    }

    #[test]
    /// Exercise tip consensus uses full bounded track scratch using independent constructed evidence; assertions cover acceptance and retained result state.
    fn tip_consensus_uses_full_bounded_track_scratch() {
        let mut kernel = StripeHeightKernel::new();
        for i in 0..128 {
            kernel.positions[i] = 2 * i as i64;
            kernel.ends[i] = 40;
            if i % 7 == 0 {
                kernel.ends[i] = 90;
            }
        }
        kernel._tip_line(128, 0.01, 1, false);
        assert!((kernel.fitted[0] - 0.905).abs() < 1e-12);
        assert!((kernel.fitted[1] - 0.905).abs() < 1e-12);
    }

    #[cfg(not(target_arch = "wasm32"))]
    /// Invoke source-backed height refinement on the constructed image storage.
    fn refine_pixels(
        pixels: &[u8], quad: &[f64; 8], modules: i64, learned_censored: bool,
    ) -> (bool, StripeHeightKernel) {
        let mut records = crate::pipeline::pool::RecordPool::new();
        let mut numerics = DecodeNumerics::new(&mut records);
        let owner = crate::execution::ExecutionOwner::new(2);
        owner.bind_numerics(&mut numerics);
        let mut kernel = StripeHeightKernel::new();
        let result = owner.with_call(|| kernel.refine(
            &mut numerics, BarryGray::new(pixels), 512, 192, 512, quad,
            f64::INFINITY, modules, learned_censored, &[0.0; 8], 12,
        ));
        numerics.close(&records);
        (result, kernel)
    }

    #[cfg(not(target_arch = "wasm32"))]
    /// Render independent bars with observed or source-censored tips and neighboring continuations.
    fn physical_stripes(censored: bool) -> Vec<u8> {
        let mut pixels = vec![245; 512 * 192];
        for stripe in 0..37 {
            let top = if censored { 0 } else if stripe < 5 { 40 } else { 64 };
            let bottom = if stripe < 5 { 152 } else { 128 };
            for y in top..bottom {
                for x in (32 + 12 * stripe)..(38 + 12 * stripe) {
                    pixels[y * 512 + x] = 15;
                }
            }
        }
        pixels
    }

    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    /// Exercise source stripes fit common tips not neighboring printing using independent constructed evidence; assertions cover acceptance and retained result state.
    fn source_stripes_fit_common_tips_not_neighboring_printing() {
        let pixels = physical_stripes(false);
        let (accepted, kernel) = refine_pixels(
            &pixels, &[32.0, 40.0, 480.0, 40.0, 480.0, 152.0, 32.0, 152.0],
            0, false,
        );
        assert!(accepted);
        for corner in 0..4 {
            let expected_y = if corner < 2 { 64.0 } else { 128.0 };
            assert!((kernel.corners[corner * 2 + 1] - expected_y).abs() < 1.5);
        }
    }

    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    /// Exercise observed guards keep their physical extended tips using independent constructed evidence; assertions cover acceptance and retained result state.
    fn observed_guards_keep_their_physical_extended_tips() {
        let mut pixels = vec![245; 512 * 192];
        // Six physical guard stripes and unrelated shorter body stripes.
        // There is deliberately no encoded value or decoder template here.
        for unit in [0, 2, 6, 12, 18, 24, 30, 36, 40, 46, 48, 54, 60, 66, 72, 78, 84, 88, 92, 94] {
            let guard = matches!(unit, 0 | 2 | 46 | 48 | 92 | 94);
            let top = if guard { 58 } else { 70 };
            let bottom = if guard { 134 } else { 122 };
            for y in top..bottom {
                for x in (40 + 4 * unit)..(44 + 4 * unit) {
                    pixels[y * 512 + x] = 15;
                }
            }
        }
        let (accepted, kernel) = refine_pixels(
            &pixels, &[40.0, 48.0, 420.0, 48.0, 420.0, 144.0, 40.0, 144.0],
            95, false,
        );
        assert!(accepted);
        for corner in 0..4 {
            let expected_y = if corner < 2 { 58.0 } else { 134.0 };
            assert!((kernel.corners[corner * 2 + 1] - expected_y).abs() < 1.5);
        }
    }

    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    /// Exercise censored and invalid source samples are not white tip evidence using independent constructed evidence; assertions cover acceptance and retained result state.
    fn censored_and_invalid_source_samples_are_not_white_tip_evidence() {
        let quad = [32.0, 40.0, 480.0, 40.0, 480.0, 152.0, 32.0, 152.0];
        // All top tips are outside the image. With no valid learned fallback
        // this must not manufacture a visible contrast termination there.
        assert!(!refine_pixels(&physical_stripes(true), &quad, 0, true).0);
        assert!(!refine_pixels(&vec![245; 512 * 192], &quad, 0, false).0);
        // The center scanline itself is invalid; clamped pixel values cannot
        // supply quiet-zone/stripe evidence outside the source.
        let outside = [-32.0, 40.0, 480.0, 40.0, 480.0, 152.0, -32.0, 152.0];
        assert!(!refine_pixels(&physical_stripes(false), &outside, 0, false).0);
    }
}
