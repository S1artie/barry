// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Direct gray retail decoding correlates guard templates, assembles geometric
//! envelopes, screens digit costs, then evaluates parity/checksum-constrained readings.
//! Envelope rows contain eight scalars: error, module count, outer start/end, and the
//! four inner digit-span endpoints. Positions are profile sample indices, not source
//! pixels. Cached geometry is revalidated on current samples; it is not a cached payload.
//! Scratch is allocated once, including explicitly f32 digit costs whose fold order matters.
//! Absolute perf_counter deadlines are propagated through phases; finish_deadline is an
//! existing caller budget boundary, not a fresh duration for each hypothesis.

//! Retail gray admission excludes disabled module envelopes before correlation
//! and cache revalidation. Prefix-independent minima/right digits initialize at
//! the first enabled prefix; UPC-E can acquire its own legal guards without a
//! standard-retail pass. Numeric folds and physical evidence remain unchanged.
// One-time import of authenticated adapted Rust; recognition arithmetic preserved.
use crate::algorithm::*;
use super::ean::{EAN13_PARITIES, opposite_parity_is_stronger};

/// Return the ordered f32 maximum while explicitly preserving NaN propagation and signed-zero addition behavior.
pub fn gray_max32(a: f32, b: f32) -> f32 {
    if a > b {
        return a;
    }
    if b > a {
        return b;
    }
    if a != a {
        return a;
    }
    if b != b {
        return b;
    }
    if a == f32((0.0_f64) as f64) {
        return f32_add(a, b);
    }
    return b;
}

/// Linearly interpolate at a profile sample coordinate, clamping to 0..count-1. Caller supplies a nonempty valid counted prefix.
pub fn gray_sample(profile: &[f64], count: i64, coordinate: f64) -> f64 {
    let clipped: f64 = maximum(0.0_f64, minimum(to_f64(&((count - 1_i64))), coordinate));
    let lower: i64 = to_i64(&(clipped));
    let fraction: f64 = clipped - to_f64(&(lower));
    return (to_f64(&(profile[crate::numeric::checked_scratch_index(lower)])) * (1.0_f64 - fraction)) + (to_f64(&(profile[crate::numeric::checked_scratch_index(minimum(lower + 1_i64, count - 1_i64))])) * fraction);
}

/// Reverse only the counted profile prefix in place; the unused tail is untouched.
pub fn gray_reverse(profile: &mut [f64], count: i64) {
    for i in 0_i64..({ let __barry_left: i64 = count; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } }) {
        let other: i64 = (count - 1_i64) - i;
        let value: f64 = to_f64(&(profile[crate::numeric::checked_scratch_index(i)]));
        { let __barry_value = to_f64(&(profile[crate::numeric::checked_scratch_index(other)])); let __barry_index = crate::numeric::checked_scratch_index(i); profile[__barry_index] = __barry_value; };
        { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(other); profile[__barry_index] = __barry_value; };
    }
}

/// Reusable GrayProfileKernel state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct GrayProfileKernel {
    /// Reusable accepted payload text; empty after reset or failed recognition.
    pub text: String,
    /// Canonical format label for the accepted result; interpret only after successful recognition.
    pub symbology: String,
    /// Accepted body start in directed profile sample coordinates.
    pub start: f64,
    /// Accepted body end in directed profile sample coordinates.
    pub end: f64,
    /// Logical direction of the winner, independent of sorted profile endpoints.
    pub(crate) winner_reverse: bool,
    /// Dimensionless accepted fit cost; run decoders reset to 1e30 before searching.
    pub error: f64,
    /// Dimensionless strongest physical reading evidence, including unaccepted hypotheses.
    pub last_evidence_error: f64,
    /// Eight-scalar geometry row for the last accepted gray reading.
    pub last_match_envelope: crate::buffers::F64Buffer,
    /// Reusable ranked eight-scalar envelope rows from screening.
    pub last_envelopes: crate::buffers::F64Buffer,
    /// Number of populated ranked envelope rows.
    pub last_envelope_count: i64,
    /// Reusable eight-scalar geometry rows for current-sample revalidation; no payload cache.
    pub cache: crate::buffers::F64Buffer,
    /// Number of cached geometry rows; zero invalidates the cache.
    pub cache_count: i64,
    /// Reusable eight-scalar candidate geometry rows for this profile.
    pub envelopes: crate::buffers::F64Buffer,
    /// Number of populated candidate geometry rows.
    pub envelope_count: i64,
    /// Reusable unranked envelope/guard work rows.
    pub raw: crate::buffers::F64Buffer,
    /// Reusable ranking/gradient score scratch; interpretation belongs to the current phase.
    pub scores: crate::buffers::F64Buffer,
    /// Reusable stable-order permutation indices.
    pub indices: crate::buffers::I64Buffer,
    /// Fixed merge/order workspace for stable ranking.
    pub order_work: crate::buffers::I64Buffer,
    /// Reusable dimensionless guard correlation errors or temporary gray extrema.
    pub guard_scores: crate::buffers::F64Buffer,
    /// Reusable guard contrast amplitudes in gray-level units.
    pub guard_amplitudes: crate::buffers::F64Buffer,
    /// Four-scalar guard rows: sample position, sample width, error, amplitude.
    pub guards: crate::buffers::F64Buffer,
    /// Populated guard counts for each guard kind.
    pub guard_counts: crate::buffers::I64Buffer,
    /// Retained outer-guard rows for a later short-retail pass.
    pub outer_guards: crate::buffers::F64Buffer,
    /// Retained guard counts; -1 denotes unavailable outer-guard acquisition.
    pub outer_guard_counts: crate::buffers::I64Buffer,
    /// Reusable f32 sampled gray/template observations.
    pub observed: crate::buffers::F32Buffer,
    /// Reusable f32 digit-template correlation costs; preserve evaluation order.
    pub costs: crate::buffers::F32Buffer,
    /// Reusable f32 left-family minima across warp models.
    pub left_minima: crate::buffers::F32Buffer,
    /// Reusable prefix-independent right-half minima.
    pub right_minima: crate::buffers::F32Buffer,
    /// Reusable gray sample copy for contrast quantiles; source profile is not reordered.
    pub sorted_profile: crate::buffers::F64Buffer,
    /// Selected best digit values for the active reading.
    pub best_digits: crate::buffers::I64Buffer,
    /// Selected runner digit values for the active reading.
    pub second_digits: crate::buffers::I64Buffer,
    /// Dimensionless f32 best digit costs for the active reading.
    pub best_costs: crate::buffers::F32Buffer,
    /// Dimensionless f32 runner costs for the active reading.
    pub second_costs: crate::buffers::F32Buffer,
    /// Dimensionless costs of bounded checksum hypotheses.
    pub hyp_errors: crate::buffers::F64Buffer,
    /// Numeric decimal values of bounded checksum hypotheses.
    pub hyp_values: crate::buffers::I64Buffer,
    /// Number of populated checksum hypotheses.
    pub hyp_count: i64,
    /// Dimensionless best and distinct-runner reading costs.
    pub winners: crate::buffers::F64Buffer,
    /// Retained best reading text across current envelopes/directions.
    pub winner_text: String,
    /// Retained distinct runner reading text; repeated identical readings are not rivals.
    pub runner_text: String,
    /// Eight-scalar geometry row associated with the best reading.
    pub winner_geometry: crate::buffers::F64Buffer,
    /// Absolute perf_counter work deadline, possibly advanced to the existing finish boundary.
    pub active_deadline: f64,
    /// Absolute deadline retained for the current profile phase.
    pub profile_deadline: f64,
    /// Reusable guard-position candidates in profile sample units.
    pub guard_positions: crate::buffers::F64Buffer,
    /// Reusable guard widths in profile sample units.
    pub guard_widths: crate::buffers::F64Buffer,
    /// Dimensionless guard costs for bounded cache shifts.
    pub revalidation_errors: crate::buffers::F64Buffer,
    /// Gray-level guard amplitudes for bounded cache shifts.
    pub revalidation_amplitudes: crate::buffers::F64Buffer,
    /// Reusable f32 reading-statistic scratch.
    pub energies: crate::buffers::F32Buffer,
    /// Reusable f32 screening cost scratch.
    pub screen_scores: crate::buffers::F32Buffer,
}

impl GrayProfileKernel {
    /// Test whether the 67- or 95-module envelope has any requested canonical retail interpretation.
    fn modules_enabled(numerics: &DecodeNumerics, modules: i64) -> bool {
        use crate::options::EanUpcSubtype;
        numerics.requested.has_retail() && (if modules == 67 {
            numerics.retail_subtypes.contains(EanUpcSubtype::Ean8)
        } else {
            numerics.retail_subtypes.contains(EanUpcSubtype::Ean13)
                || numerics.retail_subtypes.contains(EanUpcSubtype::UpcA)
        })
    }

    /// Construct the owner and allocate its bounded reusable scratch; no input is retained.
    pub fn new() -> Self {
        let mut __field_text = String::new();
        let mut __field_symbology = String::new();
        let mut __field_start = 0.0;
        let mut __field_end = 0.0;
        let mut __field_error = 0.0;
        let mut __field_last_evidence_error = 0.0;
        let mut __field_last_match_envelope: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_last_envelopes: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_last_envelope_count = 0;
        let mut __field_cache: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_cache_count = 0;
        let mut __field_envelopes: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_envelope_count = 0;
        let mut __field_raw: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_scores: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_indices: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_order_work: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_guard_scores: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_guard_amplitudes: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_guards: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_guard_counts: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_outer_guards: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_outer_guard_counts: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_observed: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_costs: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_left_minima: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_right_minima: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_sorted_profile: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_best_digits: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_second_digits: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_best_costs: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_second_costs: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_hyp_errors: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_hyp_values: crate::buffers::I64Buffer = crate::buffers::empty_i64();
        let mut __field_hyp_count = 0;
        let mut __field_winners: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_winner_text = String::new();
        let mut __field_runner_text = String::new();
        let mut __field_winner_geometry: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_active_deadline = 0.0;
        let mut __field_profile_deadline = 0.0;
        let mut __field_guard_positions: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_guard_widths: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_revalidation_errors: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_revalidation_amplitudes: crate::buffers::F64Buffer = crate::buffers::empty_f64();
        let mut __field_energies: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        let mut __field_screen_scores: crate::buffers::F32Buffer = crate::buffers::empty_f32();
        '__ctor_29: {
            __field_text = "".to_string();
            __field_symbology = "".to_string();
            __field_start = 0.0_f64;
            __field_end = 0.0_f64;
            __field_error = f64::INFINITY;
            __field_last_evidence_error = f64::INFINITY;
            __field_last_match_envelope = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_last_envelopes = crate::buffers::filled_f64(0.0_f64, usize::try_from(640_i64).expect("negative capacity"));
            __field_last_envelope_count = 0_i64;
            __field_cache = crate::buffers::filled_f64(0.0_f64, usize::try_from(640_i64).expect("negative capacity"));
            __field_cache_count = 0_i64;
            __field_envelopes = crate::buffers::filled_f64(0.0_f64, usize::try_from(640_i64).expect("negative capacity"));
            __field_envelope_count = 0_i64;
            __field_raw = crate::buffers::filled_f64(0.0_f64, usize::try_from(2359296_i64).expect("negative capacity"));
            __field_scores = crate::buffers::filled_f64(0.0_f64, usize::try_from(294912_i64).expect("negative capacity"));
            __field_indices = crate::buffers::filled_i64(0_i64, usize::try_from(294912_i64).expect("negative capacity"));
            __field_order_work = crate::buffers::filled_i64(0_i64, usize::try_from(294912_i64).expect("negative capacity"));
            __field_guard_scores = crate::buffers::filled_f64(0.0_f64, usize::try_from(36864_i64).expect("negative capacity"));
            __field_guard_amplitudes = crate::buffers::filled_f64(0.0_f64, usize::try_from(36864_i64).expect("negative capacity"));
            __field_guards = crate::buffers::filled_f64(0.0_f64, usize::try_from(640_i64).expect("negative capacity"));
            __field_guard_counts = crate::buffers::filled_i64(0_i64, usize::try_from(3_i64).expect("negative capacity"));
            __field_outer_guards = crate::buffers::filled_f64(0.0_f64, usize::try_from(384_i64).expect("negative capacity"));
            __field_outer_guard_counts = crate::buffers::filled_i64(0_i64, usize::try_from(2_i64).expect("negative capacity"));
            let _i: i64;
            for i in 0_i64..2_i64 {
                { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(i); __field_outer_guard_counts[__barry_index] = __barry_value; };
            }
            __field_observed = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(2184_i64).expect("negative capacity"));
            __field_costs = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(37440_i64).expect("negative capacity"));
            __field_left_minima = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(1872_i64).expect("negative capacity"));
            __field_right_minima = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(78_i64).expect("negative capacity"));
            __field_sorted_profile = crate::buffers::filled_f64(0.0_f64, usize::try_from(2048_i64).expect("negative capacity"));
            __field_best_digits = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_second_digits = crate::buffers::filled_i64(0_i64, usize::try_from(12_i64).expect("negative capacity"));
            __field_best_costs = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(12_i64).expect("negative capacity"));
            __field_second_costs = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(12_i64).expect("negative capacity"));
            __field_hyp_errors = crate::buffers::filled_f64(0.0_f64, usize::try_from(1680_i64).expect("negative capacity"));
            __field_hyp_values = crate::buffers::filled_i64(0_i64, usize::try_from(1680_i64).expect("negative capacity"));
            __field_hyp_count = 0_i64;
            __field_winners = crate::buffers::filled_f64(0.0_f64, usize::try_from(2_i64).expect("negative capacity"));
            for i in 0_i64..2_i64 {
                { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(i); __field_winners[__barry_index] = __barry_value; };
            }
            __field_winner_text = "".to_string();
            __field_runner_text = "".to_string();
            __field_winner_geometry = crate::buffers::filled_f64(0.0_f64, usize::try_from(8_i64).expect("negative capacity"));
            __field_active_deadline = 0.0_f64;
            __field_profile_deadline = 0.0_f64;
            __field_guard_positions = crate::buffers::filled_f64(0.0_f64, usize::try_from(36864_i64).expect("negative capacity"));
            __field_guard_widths = crate::buffers::filled_f64(0.0_f64, usize::try_from(36864_i64).expect("negative capacity"));
            __field_revalidation_errors = crate::buffers::filled_f64(0.0_f64, usize::try_from(5_i64).expect("negative capacity"));
            __field_revalidation_amplitudes = crate::buffers::filled_f64(0.0_f64, usize::try_from(5_i64).expect("negative capacity"));
            __field_energies = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(78_i64).expect("negative capacity"));
            __field_screen_scores = crate::buffers::filled_f32(f32(0.0_f64), usize::try_from(78_i64).expect("negative capacity"));
        }
        GrayProfileKernel {
            text: __field_text,
            symbology: __field_symbology,
            start: __field_start,
            end: __field_end,
            winner_reverse: false,
            error: __field_error,
            last_evidence_error: __field_last_evidence_error,
            last_match_envelope: __field_last_match_envelope,
            last_envelopes: __field_last_envelopes,
            last_envelope_count: __field_last_envelope_count,
            cache: __field_cache,
            cache_count: __field_cache_count,
            envelopes: __field_envelopes,
            envelope_count: __field_envelope_count,
            raw: __field_raw,
            scores: __field_scores,
            indices: __field_indices,
            order_work: __field_order_work,
            guard_scores: __field_guard_scores,
            guard_amplitudes: __field_guard_amplitudes,
            guards: __field_guards,
            guard_counts: __field_guard_counts,
            outer_guards: __field_outer_guards,
            outer_guard_counts: __field_outer_guard_counts,
            observed: __field_observed,
            costs: __field_costs,
            left_minima: __field_left_minima,
            right_minima: __field_right_minima,
            sorted_profile: __field_sorted_profile,
            best_digits: __field_best_digits,
            second_digits: __field_second_digits,
            best_costs: __field_best_costs,
            second_costs: __field_second_costs,
            hyp_errors: __field_hyp_errors,
            hyp_values: __field_hyp_values,
            hyp_count: __field_hyp_count,
            winners: __field_winners,
            winner_text: __field_winner_text,
            runner_text: __field_runner_text,
            winner_geometry: __field_winner_geometry,
            active_deadline: __field_active_deadline,
            profile_deadline: __field_profile_deadline,
            guard_positions: __field_guard_positions,
            guard_widths: __field_guard_widths,
            revalidation_errors: __field_revalidation_errors,
            revalidation_amplitudes: __field_revalidation_amplitudes,
            energies: __field_energies,
            screen_scores: __field_screen_scores,
        }
    }

    /// Invalidate cached envelope population without reallocating its storage.
    pub fn clear_cache(&mut self) {
        { let __barry_value = 0_i64; self.cache_count = __barry_value; };
        { let __barry_value = 0_i64; self.last_envelope_count = __barry_value; };
    }

    /// Populate three nearby scale variants around the last matched envelope midpoint for later source-profile revalidation.
    pub fn cache_match_scales(&mut self) {
        let _i: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let mut midpoint: f64 = 0.0_f64;
        let mut scale: f64 = 0.0_f64;
        let mut value: f64 = 0.0_f64;
        let match_start: f64 = to_f64(&(to_f64(&(self.last_match_envelope[crate::numeric::checked_scratch_index(2_i64)]))));
        let match_end: f64 = to_f64(&(to_f64(&(self.last_match_envelope[crate::numeric::checked_scratch_index(3_i64)]))));
        midpoint = (match_start + match_end) * 0.5_f64;
        for i in 0_i64..3_i64 {
            scale = 0.98_f64 + (0.02_f64 * to_f64(&(i)));
            for j in 0_i64..8_i64 {
                value = to_f64(&(to_f64(&(self.last_match_envelope[crate::numeric::checked_scratch_index(j)]))));
                if j >= 2_i64 {
                    value = midpoint + ((value - midpoint) * scale);
                }
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((i * 8_i64) + j); self.cache[__barry_index] = __barry_value; };
            }
        }
        { let __barry_value = 3_i64; self.cache_count = __barry_value; };
    }

    /// Correlate one guard kind over its permitted profile-position window, rank stably, and retain bounded guard candidates before the absolute deadline.
    pub fn _acquire(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, contrast: f64, kind: i64, deadline: f64, upce: bool, retain_outer: bool) -> bool { let mut low: f64 = 0.0_f64;
    let mut high: f64 = 0.0_f64;
    let mut threshold: f64 = 0.0_f64;
    let mut limit: i64 = 0_i64;
    let mut offset: i64 = 0_i64;
    let mut first: i64 = 0_i64;
    let mut total: i64 = 0_i64;
    let mut selected: i64 = 0_i64;
    let mut lower: i64 = 0_i64;
    let mut upper: i64 = 0_i64;
    let mut middle: i64 = 0_i64;
    let mut positions: i64 = 0_i64;
    let _i: i64 = 0_i64;
    low = 0.1_f64;
    high = 0.45_f64;
    limit = 48_i64;
    offset = 0_i64;
    threshold = 0.28_f64;
    if kind == 1_i64 {
        low = 0.3_f64;
        high = 0.7_f64;
        limit = 64_i64;
        offset = 192_i64;
        threshold = 0.36_f64;
        if upce {
            low = 0.4_f64;
            high = 0.9_f64;
        }
    } else if kind == 2_i64 {
        low = 0.55_f64;
        high = 0.9_f64;
        offset = 448_i64;
    }
    lower = 0_i64;
    upper = 1024_i64;
    while lower < upper {
        middle = { let __barry_left: i64 = lower + upper; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        if to_f64(&(numerics.position_fraction(middle))) < low {
            lower = middle + 1_i64;
        } else {
            upper = middle;
        }
    }
    first = lower;
    upper = 1024_i64;
    while lower < upper {
        middle = { let __barry_left: i64 = lower + upper; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        if to_f64(&(numerics.position_fraction(middle))) <= high {
            lower = middle + 1_i64;
        } else {
            upper = middle;
        }
    }
    positions = lower - first;
    total = 36_i64 * positions;
    { let __barry_arg_0 = count; let __barry_arg_1 = first; let __barry_arg_2 = positions; numerics.guard_layout(__barry_arg_0, __barry_arg_1, __barry_arg_2, &mut self.guard_positions, &mut self.guard_widths) };
    if !{ let __barry_arg_1 = count; let __barry_arg_2 = kind; let __barry_arg_5 = total; let __barry_arg_6 = maximum(12.0_f64, 0.24_f64 * contrast); let __barry_arg_7 = minimum(263.0_f64, 3.5_f64 * contrast); let __barry_arg_10 = deadline; numerics.guard_scores(&*profile, __barry_arg_1, __barry_arg_2, &self.guard_positions, &self.guard_widths, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut self.guard_scores, &mut self.guard_amplitudes, __barry_arg_10) } {
        return false;
    }
    total = { let __barry_arg_4 = total; let __barry_arg_5 = threshold; let __barry_arg_6 = deadline; numerics.guard_candidates(&mut self.guard_scores, &mut self.guard_amplitudes, &mut self.guard_positions, &mut self.guard_widths, __barry_arg_4, __barry_arg_5, __barry_arg_6) };
    if total < 0_i64 {
        return false;
    }
    if !{ let __barry_arg_1 = total; let __barry_arg_4 = deadline; numerics.stable_order(&self.guard_scores, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    selected = { let __barry_arg_5 = total; let __barry_arg_6 = threshold; let __barry_arg_8 = offset; let __barry_arg_9 = limit; numerics.guard_select(&self.guard_scores, &self.guard_amplitudes, &self.guard_positions, &self.guard_widths, &self.indices, __barry_arg_5, __barry_arg_6, &mut self.guards, __barry_arg_8, __barry_arg_9) };
    { let __barry_value = selected; let __barry_index = crate::numeric::checked_scratch_index(kind); self.guard_counts[__barry_index] = __barry_value; };
    if retain_outer && (kind != 1_i64) {
        let slot: i64 = { let __barry_left: i64 = kind; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
        for i in 0_i64..(selected * 4_i64) {
            { let __barry_value = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(offset + i)])))); let __barry_index = crate::numeric::checked_scratch_index((slot * 192_i64) + i); self.outer_guards[__barry_index] = __barry_value; };
        }
        { let __barry_value = selected; let __barry_index = crate::numeric::checked_scratch_index(slot); self.outer_guard_counts[__barry_index] = __barry_value; };
    }
    return selected > 0_i64; }

    /// Join compatible outer/middle guards into enabled 67/95-module envelopes, rank and suppress near-duplicate geometry into at most 80 rows.
    pub fn _envelopes(&mut self, numerics: &mut DecodeNumerics, count: i64, deadline: f64) -> bool { let mut population: i64 = 0_i64;
    let _format_index: i64 = 0_i64;
    let mut modules: i64 = 0_i64;
    let mut digits: i64 = 0_i64;
    let _ci: i64 = 0_i64;
    let mut c: i64 = 0_i64;
    let _ai: i64 = 0_i64;
    let mut a: i64 = 0_i64;
    let _bi: i64 = 0_i64;
    let mut b: i64 = 0_i64;
    let mut base: i64 = 0_i64;
    let _rank: i64 = 0_i64;
    let _old: i64 = 0_i64;
    let mut ob: i64 = 0_i64;
    let _j: i64 = 0_i64;
    let mut band: f64 = 0.0_f64;
    let mut left_start: f64 = 0.0_f64;
    let mut wl: f64 = 0.0_f64;
    let mut gl: f64 = 0.0_f64;
    let mut right_start: f64 = 0.0_f64;
    let mut wr: f64 = 0.0_f64;
    let mut gr: f64 = 0.0_f64;
    let mut end: f64 = 0.0_f64;
    let mut span: f64 = 0.0_f64;
    let mut error: f64 = 0.0_f64;
    let mut da: f64 = 0.0_f64;
    let mut db: f64 = 0.0_f64;
    let mut scale: f64 = 0.0_f64;
    let mut duplicate: bool = false;
    population = 0_i64;
    for format_index in 0_i64..2_i64 {
        if !Self::modules_enabled(numerics, if format_index == 0 { 95 } else { 67 }) { continue; }
        modules = 95_i64;
        digits = 6_i64;
        if format_index == 1_i64 {
            modules = 67_i64;
            digits = 4_i64;
        }
        band = 7.0_f64 * to_f64(&(digits));
        for ci in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(1_i64)])))) {
            if perf_counter() >= deadline {
                return false;
            }
            c = 192_i64 + (ci * 4_i64);
            let c_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c)]))));
            let c_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 1_i64)]))));
            let c_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 2_i64)]))));
            let c_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 3_i64)]))));
            for ai in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(0_i64)])))) {
                a = ai * 4_i64;
                let a_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a)]))));
                let a_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 1_i64)]))));
                let a_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 2_i64)]))));
                let a_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 3_i64)]))));
                left_start = a_position + (3.0_f64 * a_width);
                wl = ((c_position - left_start) as f64) / (band as f64);
                if (wl <= 0.0_f64) || (!((0.72_f64 < ((wl as f64) / (a_width as f64))) && (((wl as f64) / (a_width as f64)) < 1.38_f64))) || (!((0.72_f64 < ((wl as f64) / (c_width as f64))) && (((wl as f64) / (c_width as f64)) < 1.38_f64))) {
                    continue;
                }
                gl = ((wl as f64) / ((0.5_f64 * (a_width + c_width)) as f64)) - 1.0_f64;
                if (gl).abs() > 0.16_f64 {
                    continue;
                }
                for bi in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(2_i64)])))) {
                    b = 448_i64 + (bi * 4_i64);
                    let b_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b)]))));
                    let b_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 1_i64)]))));
                    let b_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 2_i64)]))));
                    let b_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 3_i64)]))));
                    right_start = c_position + (5.0_f64 * c_width);
                    wr = ((b_position - right_start) as f64) / (band as f64);
                    if (wr <= 0.0_f64) || (!((0.72_f64 < ((wr as f64) / (b_width as f64))) && (((wr as f64) / (b_width as f64)) < 1.38_f64))) || (!((0.72_f64 < ((wr as f64) / (c_width as f64))) && (((wr as f64) / (c_width as f64)) < 1.38_f64))) || (!((0.55_f64 < ((wl as f64) / (wr as f64))) && (((wl as f64) / (wr as f64)) < 1.82_f64))) {
                        continue;
                    }
                    gr = ((wr as f64) / ((0.5_f64 * (b_width + c_width)) as f64)) - 1.0_f64;
                    end = b_position + (3.0_f64 * b_width);
                    span = end - a_position;
                    if ((gr).abs() > 0.16_f64) || (!(((0.275_f64 * to_f64(&((count - 1_i64)))) < span) && (span < (0.99_f64 * to_f64(&((count - 1_i64))))))) || (maximum(maximum(a_amplitude, b_amplitude), c_amplitude) > (4.0_f64 * minimum(minimum(a_amplitude, b_amplitude), c_amplitude))) {
                        continue;
                    }
                    error = (((((a_error + c_error) + b_error) as f64) / (3.0_f64 as f64)) + (gl * gl)) + (gr * gr);
                    base = population * 8_i64;
                    { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(base); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = to_f64(&(modules)); let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = a_position; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = end; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = left_start; let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = c_position; let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = right_start; let __barry_index = crate::numeric::checked_scratch_index(base + 6_i64); self.raw[__barry_index] = __barry_value; };
                    { let __barry_value = b_position; let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.raw[__barry_index] = __barry_value; };
                    da = ((a_position as f64) / (to_f64(&((count - 1_i64))) as f64)) - 0.25_f64;
                    db = ((end as f64) / (to_f64(&((count - 1_i64))) as f64)) - 0.75_f64;
                    { let __barry_value = error + (6.0_f64 * ((da * da) + (db * db))); let __barry_index = crate::numeric::checked_scratch_index(population); self.scores[__barry_index] = __barry_value; };
                    population += 1_i64;
                }
            }
        }
    }
    if !{ let __barry_arg_1 = population; let __barry_arg_4 = deadline; numerics.stable_order(&self.scores, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
    for rank in 0_i64..population {
        if (({ let __barry_left: i64 = rank; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        let candidate_index: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(rank)]))));
        base = candidate_index * 8_i64;
        let candidate_modules: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 1_i64)]))));
        let candidate_start: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 2_i64)]))));
        let candidate_end: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 3_i64)]))));
        let candidate_center: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 5_i64)]))));
        scale = ((candidate_end - candidate_start) as f64) / (candidate_modules as f64);
        duplicate = false;
        for old in 0_i64..self.envelope_count {
            ob = old * 8_i64;
            let old_modules: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(ob + 1_i64)]))));
            let old_start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(ob + 2_i64)]))));
            let old_end: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(ob + 3_i64)]))));
            let old_center: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(ob + 5_i64)]))));
            if (candidate_modules == old_modules) && (maximum(maximum(((candidate_start - old_start)).abs(), ((candidate_end - old_end)).abs()), ((candidate_center - old_center)).abs()) < (0.8_f64 * scale)) {
                duplicate = true;
            }
        }
        if !duplicate {
            for j in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + j)])))); let __barry_index = crate::numeric::checked_scratch_index((self.envelope_count * 8_i64) + j); self.envelopes[__barry_index] = __barry_value; };
            }
            self.envelope_count += 1_i64;
            if self.envelope_count == 80_i64 {
                break;
            }
        }
    }
    return self.envelope_count > 0_i64; }

    /// Refit cached guards against this profile using bounded position shifts; copy only geometrically compatible, currently supported envelopes.
    pub fn _revalidate(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, contrast: f64, deadline: f64) { let _row: i64 = 0_i64;
    let mut base: i64 = 0_i64;
    let _j: i64 = 0_i64;
    let _kind: i64 = 0_i64;
    let mut first: i64 = 0_i64;
    let mut last: i64 = 0_i64;
    let mut modules: i64 = 0_i64;
    let _shift_index: i64 = 0_i64;
    let mut error: f64 = 0.0_f64;
    let mut width: f64 = 0.0_f64;
    let mut best: f64 = 0.0_f64;
    let mut chosen_error: f64 = 0.0_f64;
    let mut chosen_amplitude: f64 = 0.0_f64;
    let mut chosen_position: f64 = 0.0_f64;
    let mut shift: f64 = 0.0_f64;
    let _position: f64 = 0.0_f64;
    let mut score: f64 = 0.0_f64;
    let mut threshold: f64 = 0.0_f64;
    let mut band: f64 = 0.0_f64;
    let mut left_scale: f64 = 0.0_f64;
    let mut right_scale: f64 = 0.0_f64;
    let mut gl: f64 = 0.0_f64;
    let mut gr: f64 = 0.0_f64;
    let mut valid: bool = false;
    { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
    for row in 0_i64..self.cache_count {
        base = row * 8_i64;
        if !Self::modules_enabled(numerics, self.cache[(base + 1) as usize] as i64) { continue; }
        for j in 0_i64..8_i64 {
            { let __barry_value = to_f64(&(to_f64(&(self.cache[crate::numeric::checked_scratch_index(base + j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.raw[__barry_index] = __barry_value; };
        }
        error = 0.0_f64;
        valid = true;
        for kind in 0_i64..3_i64 {
            if perf_counter() >= deadline {
                { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
                return;
            }
            first = 2_i64;
            last = 4_i64;
            modules = 3_i64;
            if kind == 1_i64 {
                first = 5_i64;
                last = 6_i64;
                modules = 5_i64;
            } else if kind == 2_i64 {
                first = 7_i64;
                last = 3_i64;
            }
            let guard_first: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(first)]))));
            let guard_last: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(last)]))));
            width = ((guard_last - guard_first) as f64) / (to_f64(&(modules)) as f64);
            best = f64::INFINITY;
            chosen_error = f64::INFINITY;
            chosen_amplitude = 0.0_f64;
            chosen_position = guard_first;
            for shift_index in 0_i64..5_i64 {
                shift = (-0.5_f64) + (0.25_f64 * to_f64(&(shift_index)));
                { let __barry_value = guard_first + (width * shift); let __barry_index = crate::numeric::checked_scratch_index(shift_index); self.guard_positions[__barry_index] = __barry_value; };
                { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(shift_index); self.guard_widths[__barry_index] = __barry_value; };
            }
            if !{ let __barry_arg_1 = count; let __barry_arg_2 = kind; let __barry_arg_5 = 5_i64; let __barry_arg_6 = maximum(12.0_f64, 0.24_f64 * contrast); let __barry_arg_7 = minimum(263.0_f64, 3.5_f64 * contrast); let __barry_arg_10 = deadline; numerics.guard_scores(&*profile, __barry_arg_1, __barry_arg_2, &self.guard_positions, &self.guard_widths, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut self.revalidation_errors, &mut self.revalidation_amplitudes, __barry_arg_10) } {
                { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
                return;
            }
            for shift_index in 0_i64..5_i64 {
                shift = (-0.5_f64) + (0.25_f64 * to_f64(&(shift_index)));
                score = to_f64(&(to_f64(&(self.revalidation_errors[crate::numeric::checked_scratch_index(shift_index)])))) + (0.002_f64 * (shift).abs());
                if (shift_index == 0_i64) || (score < best) {
                    best = score;
                    chosen_error = to_f64(&(to_f64(&(self.revalidation_errors[crate::numeric::checked_scratch_index(shift_index)]))));
                    chosen_amplitude = to_f64(&(to_f64(&(self.revalidation_amplitudes[crate::numeric::checked_scratch_index(shift_index)]))));
                    chosen_position = to_f64(&(to_f64(&(self.guard_positions[crate::numeric::checked_scratch_index(shift_index)]))));
                }
            }
            threshold = 0.28_f64;
            if kind == 1_i64 {
                threshold = 0.36_f64;
            }
            if chosen_error > threshold {
                valid = false;
            }
            error += chosen_error;
            { let __barry_value = width; let __barry_index = crate::numeric::checked_scratch_index(kind); self.guard_scores[__barry_index] = __barry_value; };
            { let __barry_value = chosen_amplitude; let __barry_index = crate::numeric::checked_scratch_index(kind); self.guard_amplitudes[__barry_index] = __barry_value; };
            { let __barry_value = chosen_position; let __barry_index = crate::numeric::checked_scratch_index(first); self.raw[__barry_index] = __barry_value; };
            { let __barry_value = chosen_position + (to_f64(&(modules)) * width); let __barry_index = crate::numeric::checked_scratch_index(last); self.raw[__barry_index] = __barry_value; };
        }
        let envelope_modules: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(1_i64)]))));
        let left_first: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(4_i64)]))));
        let left_last: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(5_i64)]))));
        let right_first: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(6_i64)]))));
        let right_last: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(7_i64)]))));
        let width_a: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(0_i64)]))));
        let width_c: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(1_i64)]))));
        let width_b: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(2_i64)]))));
        let amplitude_a: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(0_i64)]))));
        let amplitude_c: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(1_i64)]))));
        let amplitude_b: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(2_i64)]))));
        band = (envelope_modules - 11.0_f64) * 0.5_f64;
        left_scale = ((left_last - left_first) as f64) / (band as f64);
        right_scale = ((right_last - right_first) as f64) / (band as f64);
        gl = ((left_scale as f64) / ((0.5_f64 * (width_a + width_c)) as f64)) - 1.0_f64;
        gr = ((right_scale as f64) / ((0.5_f64 * (width_b + width_c)) as f64)) - 1.0_f64;
        if ((gl).abs() > 0.16_f64) || ((gr).abs() > 0.16_f64) || (!(((0.55_f64 * right_scale) < left_scale) && (left_scale < (1.82_f64 * right_scale)))) || (maximum(maximum(amplitude_a, amplitude_c), amplitude_b) > (4.0_f64 * minimum(minimum(amplitude_a, amplitude_c), amplitude_b))) {
            valid = false;
        }
        if valid {
            { let __barry_value = (((error as f64) / (3.0_f64 as f64)) + (gl * gl)) + (gr * gr); let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.raw[__barry_index] = __barry_value; };
            for j in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index((self.envelope_count * 8_i64) + j); self.envelopes[__barry_index] = __barry_value; };
            }
            self.envelope_count += 1_i64;
        }
    } }

    /// Reject envelopes whose sampled guard dark/light pattern lacks present contrast; compact survivors in place.
    pub fn _visible(&mut self, profile: &[f64], count: i64, contrast: f64) {
        let mut kept: i64 = 0_i64;
        let _row: i64 = 0_i64;
        let mut base: i64 = 0_i64;
        let _kind: i64 = 0_i64;
        let mut first: i64 = 0_i64;
        let mut last: i64 = 0_i64;
        let mut modules: i64 = 0_i64;
        let _j: i64 = 0_i64;
        let _k: i64 = 0_i64;
        let mut strength: f64 = 0.0_f64;
        let mut width: f64 = 0.0_f64;
        let mut low: f64 = 0.0_f64;
        let mut high: f64 = 0.0_f64;
        let mut coordinate: f64 = 0.0_f64;
        let mut value: f64 = 0.0_f64;
        kept = 0_i64;
        for row in 0_i64..self.envelope_count {
            base = row * 8_i64;
            strength = f64::INFINITY;
            for kind in 0_i64..3_i64 {
                first = 2_i64;
                last = 4_i64;
                modules = 3_i64;
                if kind == 1_i64 {
                    first = 5_i64;
                    last = 6_i64;
                    modules = 5_i64;
                } else if kind == 2_i64 {
                    first = 7_i64;
                    last = 3_i64;
                }
                let guard_first: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + first)]))));
                let guard_last: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + last)]))));
                width = ((guard_last - guard_first) as f64) / (to_f64(&(modules)) as f64);
                for j in 0_i64..modules {
                    low = f64::INFINITY;
                    high = -f64::INFINITY;
                    for k in 0_i64..3_i64 {
                        coordinate = guard_first + (width * (((to_f64(&(j)) + 0.5_f64) - 0.3_f64) + (0.3_f64 * to_f64(&(k)))));
                        value = { let __barry_arg_1 = count; let __barry_arg_2 = coordinate; gray_sample(&*profile, __barry_arg_1, __barry_arg_2) };
                        low = minimum(low, value);
                        high = maximum(high, value);
                    }
                    { let __barry_value = low; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_scores[__barry_index] = __barry_value; };
                    { let __barry_value = high; let __barry_index = crate::numeric::checked_scratch_index(j); self.guard_amplitudes[__barry_index] = __barry_value; };
                }
                let low_0: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(0_i64)]))));
                let low_1: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(1_i64)]))));
                let low_2: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(2_i64)]))));
                let high_1: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(1_i64)]))));
                if kind == 1_i64 {
                    let high_0: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(0_i64)]))));
                    let high_2: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(2_i64)]))));
                    let high_4: f64 = to_f64(&(to_f64(&(self.guard_amplitudes[crate::numeric::checked_scratch_index(4_i64)]))));
                    let low_3: f64 = to_f64(&(to_f64(&(self.guard_scores[crate::numeric::checked_scratch_index(3_i64)]))));
                    strength = minimum(minimum(strength, ((high_0 + high_2) * 0.5_f64) - low_1), ((high_2 + high_4) * 0.5_f64) - low_3);
                } else {
                    strength = minimum(minimum(strength, high_1 - low_0), high_1 - low_2);
                }
            }
            if strength >= maximum(2.5_f64, contrast * 0.02_f64) {
                for j in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + j)])))); let __barry_index = crate::numeric::checked_scratch_index((kept * 8_i64) + j); self.envelopes[__barry_index] = __barry_value; };
                }
                kept += 1_i64;
            }
        }
        { let __barry_value = kept; self.envelope_count = __barry_value; };
    }

    /// Rank envelopes by inexpensive digit minima across warp models before full reading; preserve stable score ordering and deadline checks.
    pub fn _screen(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, deadline: f64) -> bool { let mut ranked: i64 = 0_i64;
    let _format_index: i64 = 0_i64;
    let mut modules: i64 = 0_i64;
    let mut digits: i64 = 0_i64;
    let _row: i64 = 0_i64;
    let mut base: i64 = 0_i64;
    let _side: i64 = 0_i64;
    let _warp: i64 = 0_i64;
    let _digit: i64 = 0_i64;
    let _j: i64 = 0_i64;
    let mut value: f64 = 0.0_f64;
    ranked = 0_i64;
    for format_index in 0_i64..2_i64 {
        if !Self::modules_enabled(numerics, if format_index == 0 { 95 } else { 67 }) { continue; }
        modules = 95_i64;
        digits = 6_i64;
        if format_index == 1_i64 {
            modules = 67_i64;
            digits = 4_i64;
        }
        for row in 0_i64..self.envelope_count {
            base = row * 8_i64;
            if to_i64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 1_i64)])))) != modules {
                continue;
            }
            if perf_counter() >= deadline {
                return false;
            }
            let mut total: f32 = f32((0.0_f64) as f64);
            for side in 0_i64..2_i64 {
                let mut best_sum: f32 = f32((0.0_f64) as f64);
                if !{ let __barry_arg_1 = count; let __barry_arg_3 = base; let __barry_arg_4 = side; let __barry_arg_5 = digits; let __barry_arg_6 = 0_i64; let __barry_arg_7 = 13_i64; let __barry_arg_10 = deadline; numerics.digit_observations(&*profile, __barry_arg_1, &self.envelopes, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut self.observed, &mut self.energies, __barry_arg_10) } {
                    return false;
                }
                if !{ let __barry_arg_2 = 13_i64 * digits; let __barry_arg_3 = digits; let __barry_arg_4 = side; let __barry_arg_5 = true; let __barry_arg_6 = 0_i64; let __barry_arg_7 = 0.0_f64; let __barry_arg_8 = 0.0_f64; let __barry_arg_10 = deadline; numerics.digit_correlations(&self.observed, &self.energies, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.screen_scores, __barry_arg_10) } {
                    return false;
                }
                for warp in 0_i64..13_i64 {
                    let mut current_sum: f32 = f32((0.0_f64) as f64);
                    for digit in 0_i64..digits {
                        current_sum = f32_add(current_sum, f32((to_f64(&(self.screen_scores[crate::numeric::checked_scratch_index((warp * digits) + digit)]))) as f64));
                    }
                    best_sum = gray_max32(best_sum, current_sum);
                }
                total = f32_add(total, best_sum);
            }
            let envelope_error: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base)]))));
            { let __barry_value = to_f64(&(f32_sub(f32((1.0_f64) as f64), f32_div(total, f32((to_f64(&((2_i64 * digits)))) as f64))))) + (0.02_f64 * envelope_error); let __barry_index = crate::numeric::checked_scratch_index(ranked); self.scores[__barry_index] = __barry_value; };
            for j in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + j)])))); let __barry_index = crate::numeric::checked_scratch_index((ranked * 8_i64) + j); self.raw[__barry_index] = __barry_value; };
            }
            ranked += 1_i64;
        }
    }
    if !{ let __barry_arg_1 = ranked; let __barry_arg_4 = deadline; numerics.stable_order(&self.scores, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    { let __barry_value = minimum(16_i64, ranked); self.last_envelope_count = __barry_value; };
    for row in 0_i64..self.last_envelope_count {
        let ranked_index: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(row)]))));
        for j in 0_i64..8_i64 {
            value = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index((ranked_index * 8_i64) + j)]))));
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((row * 8_i64) + j); self.last_envelopes[__barry_index] = __barry_value; };
            { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index((row * 8_i64) + j); self.envelopes[__barry_index] = __barry_value; };
        }
    }
    { let __barry_value = self.last_envelope_count; self.envelope_count = __barry_value; };
    return true; }

    /// Sample and correlate both digit halves (one for UPC-E) into reusable f32 cost scratch, enforcing contrast-relative amplitude bounds.
    pub fn _costs(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, row: i64, contrast: f64, deadline: f64) -> bool { let mut base: i64 = 0_i64;
    let mut digits: i64 = 0_i64;
    let _side: i64 = 0_i64;
    base = row * 8_i64;
    digits = 6_i64;
    if to_i64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 1_i64)])))) == 67_i64 {
        digits = 4_i64;
    }
    let mut sides: i64 = 2_i64;
    if to_i64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 1_i64)])))) == 51_i64 {
        sides = 1_i64;
    }
    let minimum_amplitude: f64 = maximum(12.0_f64, contrast * 0.25_f64);
    let maximum_amplitude: f64 = minimum(272.0_f64, 3.5_f64 * contrast);
    for side in 0_i64..sides {
        if !{ let __barry_arg_1 = count; let __barry_arg_3 = base; let __barry_arg_4 = side; let __barry_arg_5 = digits; let __barry_arg_6 = 0_i64; let __barry_arg_7 = 13_i64; let __barry_arg_10 = deadline; numerics.digit_observations(&*profile, __barry_arg_1, &self.envelopes, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, &mut self.observed, &mut self.energies, __barry_arg_10) } {
            return false;
        }
        if !{ let __barry_arg_2 = 13_i64 * digits; let __barry_arg_3 = digits; let __barry_arg_4 = side; let __barry_arg_5 = false; let __barry_arg_6 = 0_i64; let __barry_arg_7 = minimum_amplitude; let __barry_arg_8 = maximum_amplitude; let __barry_arg_10 = deadline; numerics.digit_correlations(&self.observed, &self.energies, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, __barry_arg_7, __barry_arg_8, &mut self.costs, __barry_arg_10) } {
            return false;
        }
    }
    return true; }

    /// Prepare the left-half family minima for one model/direction in its fixed 156-value scratch segment.
    pub fn _cache_left_minima(&mut self, numerics: &mut DecodeNumerics, reverse: bool, model: i64) { { let __barry_arg_1 = reverse; let __barry_arg_2 = 0_i64; let __barry_arg_3 = model; let __barry_arg_4 = 6_i64; let __barry_arg_5 = 2_i64; let __barry_arg_7 = model * 156_i64; numerics.digit_minima(&self.costs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.left_minima, __barry_arg_7) }; }

    /// Format the numeric reading with leading zeros: eight digits for 67 modules, thirteen otherwise.
    pub fn _reading_text(&self, value: i64, modules: i64) -> String {
        let length = if modules == 67 { 8 } else { 13 };
        format!("{value:0>length$}")
    }

    /// Accumulate this admissible reading against the current winner and distinct runner; do not count repeated interpretations as independent evidence.
    fn _accept(&mut self, error: f64, text: String, row: i64, reverse: bool) {
        let _j: i64 = 0_i64;
        if text == self.winner_text.clone() {
            if error < to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)])))) {
                { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.winners[__barry_index] = __barry_value; };
                self.winner_reverse = reverse;
                for j in 0_i64..8_i64 {
                    { let __barry_value = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index((row * 8_i64) + j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.winner_geometry[__barry_index] = __barry_value; };
                }
            }
            return;
        }
        if text == self.runner_text.clone() {
            if error >= to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(1_i64)])))) {
                return;
            }
            { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.winners[__barry_index] = __barry_value; };
        }
        if (error < to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)]))))) || ((error == to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)]))))) && (text < self.winner_text.clone())) {
            { let __barry_value = self.winner_text.clone(); self.runner_text = __barry_value; };
            { let __barry_value = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)])))); let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.winners[__barry_index] = __barry_value; };
            { let __barry_value = text; self.winner_text = __barry_value; };
            { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.winners[__barry_index] = __barry_value; };
            self.winner_reverse = reverse;
            for j in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index((row * 8_i64) + j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.winner_geometry[__barry_index] = __barry_value; };
            }
        } else if (error < to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(1_i64)]))))) || ((error == to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(1_i64)]))))) && (text < self.runner_text.clone())) {
            { let __barry_value = text; self.runner_text = __barry_value; };
            { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.winners[__barry_index] = __barry_value; };
        }
    }

    // The right half and its warp are prefix independent. Initialize its
    // scratch on the first enabled prefix, then restore it for later prefixes.
    // This stays at the original point between left digits and reading_stats.
    /// Prepare prefix-independent right-half digit/warp scratch once, then restore it for subsequent eligible prefixes.
    fn right_reading(&mut self, numerics: &mut DecodeNumerics, reverse: bool,
        model: i64, digits: i64, modules: i64, prepare: bool) {
        if modules != 95 || prepare {
            numerics.reading_digits(&self.costs, reverse, 1, model,
                self.indices[model as usize], digits, 0, &mut self.best_digits,
                &mut self.second_digits, &mut self.best_costs, &mut self.second_costs, digits);
            if modules == 95 {
                for j in 0..digits {
                    self.indices[(12 + model * 12 + j) as usize] = self.best_digits[(digits + j) as usize];
                    self.indices[(18 + model * 12 + j) as usize] = self.second_digits[(digits + j) as usize];
                    self.right_minima[(model * 6 + j) as usize] = self.best_costs[(digits + j) as usize];
                    self.screen_scores[(model * 6 + j) as usize] = self.second_costs[(digits + j) as usize];
                }
            }
        } else {
            for j in 0..digits {
                self.best_digits[(digits + j) as usize] = self.indices[(12 + model * 12 + j) as usize];
                self.second_digits[(digits + j) as usize] = self.indices[(18 + model * 12 + j) as usize];
                self.best_costs[(digits + j) as usize] = self.right_minima[(model * 6 + j) as usize];
                self.second_costs[(digits + j) as usize] = self.screen_scores[(model * 6 + j) as usize];
            }
        }
    }

    /// Evaluate parity prefixes and warp models for one envelope/direction. Admit bounded runner corrections only with checksum and physical evidence.
    /// Propagate absolute work/finish deadlines instead of granting a new budget per prefix.
    pub fn _read(&mut self, numerics: &mut DecodeNumerics, row: i64, reverse: bool, deadline: f64, finish_deadline: f64) -> bool { let mut modules: i64 = 0_i64;
    let mut prefixes: i64 = 0_i64;
    let _model: i64 = 0_i64;
    let mut chosen: i64 = 0_i64;
    let _digit: i64 = 0_i64;
    let _prefix: i64 = 0_i64;
    let mut parity: i64 = 0_i64;
    let mut families: i64 = 1_i64;
    let mut strong: i64 = 0_i64;
    let mut checksum: i64 = 0_i64;
    let mut value: i64 = 0_i64;
    let mut first_digit: i64 = 0_i64;
    let mut weight: i64 = 0_i64;
    let mut difference: i64 = 0_i64;
    let mut power: i64 = 0_i64;
    let _exponent: i64 = 0_i64;
    let _i: i64 = 0_i64;
    let mut raw_best: f64 = 0.0_f64;
    let mut evidence_best: f64 = 0.0_f64;
    let mut evidence: f64 = 0.0_f64;
    let mut best: f32 = f32((0.0_f64) as f64);
    let mut worst: f32 = f32((0.0_f64) as f64);
    let mut first_cost: f32 = f32((0.0_f64) as f64);
    let mut second_cost: f32 = f32((0.0_f64) as f64);
    let mut right_possible: bool = false;
    let mut reading: bool = false;
    let mut text: String = "".to_string();
    modules = to_i64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index((row * 8_i64) + 1_i64)]))));
    let mut digits: i64 = 6_i64;
    prefixes = 10_i64;
    let _j: i64 = 0_i64;
    if modules == 67_i64 {
        digits = 4_i64;
        prefixes = 1_i64;
    }
    // Preparation belongs to the first eligible interpretation, not prefix zero.
    // In the all-supported path this is still zero and every fold stays ordered.
    let first_prefix = if modules == 95 && !numerics.retail_subtypes.contains(crate::options::EanUpcSubtype::UpcA) { 1 } else { 0 };
    if modules == 95 && !numerics.retail_subtypes.contains(crate::options::EanUpcSubtype::Ean13) { prefixes = 1; }
    let restricted_parity = modules == 95 && (first_prefix != 0 || prefixes != 10);
    { let __barry_value = 0_i64; self.hyp_count = __barry_value; };
    raw_best = f64::INFINITY;
    evidence_best = f64::INFINITY;
    right_possible = false;
    for model in 0_i64..12_i64 {
        { let __barry_arg_1 = reverse; let __barry_arg_2 = 1_i64; let __barry_arg_3 = model; let __barry_arg_4 = digits; let __barry_arg_5 = 1_i64; let __barry_arg_7 = 0_i64; numerics.digit_minima(&self.costs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.right_minima, __barry_arg_7) };
        chosen = { let __barry_arg_1 = 0_i64; let __barry_arg_2 = digits; let __barry_arg_3 = 1_i64; let __barry_arg_4 = 0_i64; numerics.reading_warp(&self.right_minima, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
        { let __barry_value = chosen; let __barry_index = crate::numeric::checked_scratch_index(model); self.indices[__barry_index] = __barry_value; };
        worst = f32((0.0_f64) as f64);
        for digit in 0_i64..digits {
            best = f32((to_f64(&(self.right_minima[crate::numeric::checked_scratch_index((chosen * digits) + digit)]))) as f64);
            worst = gray_max32(worst, best);
        }
        if worst <= f32((0.32_f64) as f64) {
            right_possible = true;
        }
    }
    if !right_possible {
        return true;
    }
    for prefix in first_prefix..prefixes {
        if perf_counter() >= deadline {
            return false;
        }
        parity = 0_i64;
        if modules == 95_i64 {
            for digit in 0_i64..digits {
                parity |= to_i64(&(numerics.parity_bit(prefix, digit))) << digit;
            }
        }
        for model in 0_i64..12_i64 {
            if (modules == 95_i64) && (prefix == first_prefix) {
                self._cache_left_minima(numerics, reverse, model);
            } else if modules == 67_i64 {
                { let __barry_arg_1 = reverse; let __barry_arg_2 = 0_i64; let __barry_arg_3 = model; let __barry_arg_4 = digits; let __barry_arg_5 = 1_i64; let __barry_arg_7 = model * 156_i64; numerics.digit_minima(&self.costs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, &mut self.left_minima, __barry_arg_7) };
            }
            families = 1_i64;
            if modules == 95_i64 {
                families = 2_i64;
            }
            chosen = { let __barry_arg_1 = model * 156_i64; let __barry_arg_2 = digits; let __barry_arg_3 = families; let __barry_arg_4 = parity; numerics.reading_warp(&self.left_minima, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
            if restricted_parity {
                let base = (model * 156 + chosen * 12) as usize;
                if opposite_parity_is_stronger(EAN13_PARITIES[prefix as usize], 0.12,
                    |digit, family| f64::from(self.left_minima[base + 2 * digit + family]))
                {
                    if prefix == first_prefix {
                        self.right_reading(numerics, reverse, model, digits, modules, true);
                    }
                    continue;
                }
            }
            { let __barry_arg_1 = reverse; let __barry_arg_2 = 0_i64; let __barry_arg_3 = model; let __barry_arg_4 = chosen.clone(); let __barry_arg_5 = digits; let __barry_arg_6 = parity; let __barry_arg_11 = 0_i64; numerics.reading_digits(&self.costs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut self.best_digits, &mut self.second_digits, &mut self.best_costs, &mut self.second_costs, __barry_arg_11) };
            self.right_reading(numerics, reverse, model, digits, modules, prefix == first_prefix);
            { let __barry_arg_2 = 2_i64 * digits; numerics.reading_stats(&self.best_costs, &self.second_costs, __barry_arg_2, &mut self.energies) };
            worst = f32((to_f64(&(self.energies[crate::numeric::checked_scratch_index(1_i64)]))) as f64);
            strong = to_i64(&(to_f64(&(self.energies[crate::numeric::checked_scratch_index(2_i64)]))));
            checksum = prefix;
            value = prefix;
            for j in 0_i64..(2_i64 * digits) {
                first_digit = to_i64(&(to_i64(&(self.best_digits[crate::numeric::checked_scratch_index(j)]))));
                weight = 1_i64;
                if ({ let __barry_left: i64 = j; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    weight = 3_i64;
                }
                checksum += first_digit * weight;
                value = (value * 10_i64) + first_digit;
            }
            let mean: f32 = f32((to_f64(&(self.energies[crate::numeric::checked_scratch_index(0_i64)]))) as f64);
            raw_best = minimum(raw_best, to_f64(&(mean)));
            if (mean > f32((0.115_f64) as f64)) || (worst > f32((0.32_f64) as f64)) || (strong < ((2_i64 * digits) - 3_i64)) {
                continue;
            }
            evidence_best = minimum(evidence_best, to_f64(&(mean)));
            if ({ let __barry_left: i64 = checksum; let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                { let __barry_value = to_f64(&(mean)); let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_errors[__barry_index] = __barry_value; };
                { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_values[__barry_index] = __barry_value; };
                self.hyp_count += 1_i64;
            }
            for j in 0_i64..(2_i64 * digits) {
                second_cost = f32((to_f64(&(self.second_costs[crate::numeric::checked_scratch_index(j)]))) as f64);
                first_cost = f32((to_f64(&(self.best_costs[crate::numeric::checked_scratch_index(j)]))) as f64);
                let extra: f64 = to_f64(&(f32_sub(second_cost, first_cost)));
                weight = 1_i64;
                if ({ let __barry_left: i64 = j; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64 {
                    weight = 3_i64;
                }
                let runner_digit: i64 = to_i64(&(to_i64(&(self.second_digits[crate::numeric::checked_scratch_index(j)]))));
                let winner_digit: i64 = to_i64(&(to_i64(&(self.best_digits[crate::numeric::checked_scratch_index(j)]))));
                difference = runner_digit - winner_digit;
                if (extra > 0.025_f64) || (second_cost > f32((0.16_f64) as f64)) || (({ let __barry_left: i64 = checksum + (difference * weight); let __barry_right: i64 = 10_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) != 0_i64) {
                    continue;
                }
                power = 1_i64;
                for _exponent in 0_i64..(((2_i64 * digits) - j) - 1_i64) {
                    power *= 10_i64;
                }
                { let __barry_value = to_f64(&(f32_add(mean, f32((((extra as f64) / (to_f64(&((2_i64 * digits))) as f64))) as f64)))); let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_errors[__barry_index] = __barry_value; };
                { let __barry_value = value + (difference * power); let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_values[__barry_index] = __barry_value; };
                self.hyp_count += 1_i64;
            }
        }
    }
    let envelope_error: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(row * 8_i64)]))));
    evidence = evidence_best + (0.12_f64 * envelope_error);
    { let __barry_value = minimum(self.last_evidence_error, evidence); self.last_evidence_error = __barry_value; };
    reading = false;
    for i in 0_i64..self.hyp_count {
        let hypothesis_error: f64 = to_f64(&(to_f64(&(self.hyp_errors[crate::numeric::checked_scratch_index(i)]))));
        if hypothesis_error <= (raw_best + 0.01_f64) {
            reading = true;
            let hypothesis_value: i64 = to_i64(&(to_i64(&(self.hyp_values[crate::numeric::checked_scratch_index(i)]))));
            text = self._reading_text(hypothesis_value, modules);
            self._accept(hypothesis_error + (0.12_f64 * envelope_error), text, row, reverse);
        }
    }
    if f64_isfinite(deadline) && (reading || (evidence < 0.05_f64)) {
        { let __barry_value = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.01_f64)); self.active_deadline = __barry_value; };
    }
    return true; }

    /// Try the profile and its reverse with the same work/finish boundaries, retaining the strongest evidence; reversal mutates the counted prefix.
    pub fn decode_profile(&mut self, numerics: &mut DecodeNumerics, profile: &mut [f64], count: i64, mut deadline: f64, reuse_cache: bool, finish_deadline: f64) -> bool { let mut accepted: bool = { let __barry_arg_1 = count; let __barry_arg_2 = deadline; let __barry_arg_3 = reuse_cache; let __barry_arg_4 = finish_deadline; let __barry_arg_5 = true; self.decode(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
    let mut evidence_error: f64 = self.last_evidence_error;
    if f64_isfinite(deadline) && (evidence_error < 0.05_f64) {
        deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.015_f64));
    }
    if !accepted {
        accepted = { let __barry_arg_1 = count; let __barry_arg_2 = deadline; let __barry_arg_3 = finish_deadline; let __barry_arg_4 = true; self.decode_upce(numerics, &mut *profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
    }
    evidence_error = minimum(evidence_error, self.last_evidence_error);
    if f64_isfinite(deadline) && (evidence_error < 0.05_f64) {
        deadline = minimum(finish_deadline, maximum(deadline, perf_counter() + 0.015_f64));
    }
    { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.outer_guard_counts[__barry_index] = __barry_value; };
    { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.outer_guard_counts[__barry_index] = __barry_value; };
    { let __barry_value = deadline; self.profile_deadline = __barry_value; };
    return accepted; }

    /// Validate a finite 512..=2048-sample retail profile, acquire/revalidate guards, rank envelopes, and publish only a separated canonical winner.
    /// False includes expiry, insufficient contrast, missing physical guards, or ambiguous readings; scratch/cache may still have been refreshed.
    pub fn decode(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, deadline: f64, reuse_cache: bool, finish_deadline: f64, retain_outer: bool) -> bool { { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.outer_guard_counts[__barry_index] = __barry_value; };
    { let __barry_value = -1_i64; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.outer_guard_counts[__barry_index] = __barry_value; };
    let _j: i64 = 0_i64;
    let _i: i64 = 0_i64;
    let mut i8: i64 = 0_i64;
    let mut i92: i64 = 0_i64;
    let _kind: i64 = 0_i64;
    let _row: i64 = 0_i64;
    let _direction: i64 = 0_i64;
    let mut p8: f64 = 0.0_f64;
    let mut p92: f64 = 0.0_f64;
    let mut low: f64 = 0.0_f64;
    let mut high: f64 = 0.0_f64;
    let mut contrast: f64 = 0.0_f64;
    { let __barry_value = "".to_string(); self.text = __barry_value; };
    { let __barry_value = "".to_string(); self.symbology = __barry_value; };
    { let __barry_value = 0.0_f64; self.start = __barry_value; };
    { let __barry_value = 0.0_f64; self.end = __barry_value; };
    { let __barry_value = f64::INFINITY; self.error = __barry_value; };
    { let __barry_value = f64::INFINITY; self.last_evidence_error = __barry_value; };
    { let __barry_value = 0_i64; self.last_envelope_count = __barry_value; };
    { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
    { let __barry_value = "".to_string(); self.winner_text = __barry_value; };
    { let __barry_value = "".to_string(); self.runner_text = __barry_value; };
    { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.winners[__barry_index] = __barry_value; };
    { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.winners[__barry_index] = __barry_value; };
    { let __barry_value = deadline; self.active_deadline = __barry_value; };
    for j in 0_i64..8_i64 {
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(j); self.last_match_envelope[__barry_index] = __barry_value; };
    }
    if !Self::modules_enabled(numerics, 95) && !Self::modules_enabled(numerics, 67) { return false; }
    if (perf_counter() >= deadline) || (count < 512_i64) || (count > 2048_i64) {
        return false;
    }
    for i in 0_i64..count {
        if !f64_isfinite(to_f64(&(profile[crate::numeric::checked_scratch_index(i)]))) {
            return false;
        }
        { let __barry_value = to_f64(&(profile[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.sorted_profile[__barry_index] = __barry_value; };
    }
    if !{ let __barry_arg_1 = count; let __barry_arg_4 = deadline; numerics.stable_order(&self.sorted_profile, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    p8 = 0.08_f64 * to_f64(&((count - 1_i64)));
    p92 = 0.92_f64 * to_f64(&((count - 1_i64)));
    i8 = to_i64(&(p8));
    i92 = to_i64(&(p92));
    let index_low: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i8)]))));
    let index_low_next: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i8 + 1_i64)]))));
    let index_high: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i92)]))));
    let index_high_next: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i92 + 1_i64)]))));
    let low_before: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_low)]))));
    let low_after: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_low_next)]))));
    let high_before: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_high)]))));
    let high_after: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_high_next)]))));
    low = low_before + ((p8 - to_f64(&(i8))) * (low_after - low_before));
    high = high_before + ((p92 - to_f64(&(i92))) * (high_after - high_before));
    contrast = high - low;
    if contrast < 18.0_f64 {
        return false;
    }
    // Reuse predicts geometry only. Every retained guard must still correlate
    // with this line; an earlier physical line cannot donate payload evidence.
    if reuse_cache && (self.cache_count > 0_i64) {
        { let __barry_arg_1 = count; let __barry_arg_2 = contrast; let __barry_arg_3 = deadline; self._revalidate(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3) };
    }
    if self.envelope_count == 0_i64 {
        for kind in 0_i64..3_i64 {
            if !{ let __barry_arg_1 = count; let __barry_arg_2 = contrast; let __barry_arg_3 = kind; let __barry_arg_4 = deadline; let __barry_arg_5 = false; let __barry_arg_6 = retain_outer; self._acquire(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
                return false;
            }
        }
        if !self._envelopes(numerics, count, deadline) {
            return false;
        }
    }
    { let __barry_arg_1 = count; let __barry_arg_2 = contrast; self._visible(&*profile, __barry_arg_1, __barry_arg_2) };
    if (self.envelope_count == 0_i64) || (!{ let __barry_arg_1 = count; let __barry_arg_2 = deadline; self._screen(numerics, &*profile, __barry_arg_1, __barry_arg_2) }) {
        return false;
    }
    { let __barry_value = self.last_envelope_count; self.cache_count = __barry_value; };
    for i in 0_i64..(self.cache_count * 8_i64) {
        { let __barry_value = to_f64(&(to_f64(&(self.last_envelopes[crate::numeric::checked_scratch_index(i)])))); let __barry_index = crate::numeric::checked_scratch_index(i); self.cache[__barry_index] = __barry_value; };
    }
    for row in 0_i64..self.envelope_count {
        if !{ let __barry_arg_1 = count; let __barry_arg_2 = row; let __barry_arg_3 = contrast; let __barry_arg_4 = self.active_deadline; self._costs(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        for direction in 0_i64..2_i64 {
            if !self._read(numerics, row, direction == 1_i64, self.active_deadline, finish_deadline) {
                return false;
            }
        }
    }
    let winner_error: f64 = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)]))));
    let runner_error: f64 = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(1_i64)]))));
    if (perf_counter() >= self.active_deadline) || (self.winner_text.clone() == "".to_string()) || ((runner_error - winner_error) < 0.012_f64) {
        return false;
    }
    { let __barry_value = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)])))); self.error = __barry_value; };
    { let __barry_value = self.winner_text.clone(); self.text = __barry_value; };
    { let __barry_value = "EAN_13".to_string(); self.symbology = __barry_value; };
    if self.text.len() == 8 {
        self.symbology = "EAN_8".to_string();
    } else if self.text.starts_with('0') {
        self.text.remove(0);
        self.symbology = "UPC_A".to_string();
    }
    for j in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.last_match_envelope[__barry_index] = __barry_value; };
    }
    { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(2_i64)])))); self.start = __barry_value; };
    { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(3_i64)])))); self.end = __barry_value; };
    return true; }

    /// Join independently acquired UPC-E guards into 51-module envelopes; rank and deduplicate into at most 32 retained rows.
    pub fn _upce_envelopes(&mut self, numerics: &mut DecodeNumerics, count: i64, deadline: f64) -> bool { let mut population: i64 = 0_i64;
    let mut base: i64;
    let mut end: f64;
    for ai in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(0_i64)])))) {
        let a: i64 = ai * 4_i64;
        let a_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a)]))));
        let a_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 1_i64)]))));
        let a_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 2_i64)]))));
        let a_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(a + 3_i64)]))));
        for ci in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(1_i64)])))) {
            if perf_counter() >= deadline {
                return false;
            }
            let c: i64 = 192_i64 + (ci * 4_i64);
            let c_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c)]))));
            let c_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 1_i64)]))));
            let c_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 2_i64)]))));
            let c_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(c + 3_i64)]))));
            let digit_start: f64 = a_position + (3.0_f64 * a_width);
            let width: f64 = ((c_position - digit_start) as f64) / (42.0_f64 as f64);
            if (width <= 0.0_f64) || (!((0.72_f64 < ((width as f64) / (a_width as f64))) && (((width as f64) / (a_width as f64)) < 1.38_f64))) || (!((0.72_f64 < ((width as f64) / (c_width as f64))) && (((width as f64) / (c_width as f64)) < 1.38_f64))) {
                continue;
            }
            let drift: f64 = ((width as f64) / ((0.5_f64 * (a_width + c_width)) as f64)) - 1.0_f64;
            if (drift).abs() > 0.16_f64 {
                continue;
            }
            for bi in 0_i64..to_i64(&(to_i64(&(self.guard_counts[crate::numeric::checked_scratch_index(2_i64)])))) {
                let b: i64 = 448_i64 + (bi * 4_i64);
                let b_position: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b)]))));
                let b_width: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 1_i64)]))));
                let b_error: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 2_i64)]))));
                let b_amplitude: f64 = to_f64(&(to_f64(&(self.guards[crate::numeric::checked_scratch_index(b + 3_i64)]))));
                let tail: f64 = ((b_position - c_position) as f64) / (3.0_f64 as f64);
                if (tail <= 0.0_f64) || (!((0.72_f64 < ((tail as f64) / (b_width as f64))) && (((tail as f64) / (b_width as f64)) < 1.38_f64))) || (!((0.72_f64 < ((tail as f64) / (c_width as f64))) && (((tail as f64) / (c_width as f64)) < 1.38_f64))) || ((((((tail as f64) / (width as f64)) - 1.0_f64)).abs()) > 0.25_f64) {
                    continue;
                }
                end = b_position + (3.0_f64 * b_width);
                if !(((0.275_f64 * to_f64(&((count - 1_i64)))) < (end - a_position)) && ((end - a_position) < (0.99_f64 * to_f64(&((count - 1_i64)))))) {
                    continue;
                }
                if maximum(maximum(a_amplitude, b_amplitude), c_amplitude) > (4.0_f64 * minimum(minimum(a_amplitude, b_amplitude), c_amplitude)) {
                    continue;
                }
                let error: f64 = ((((a_error + b_error) + c_error) as f64) / (3.0_f64 as f64)) + (drift * drift);
                base = population * 8_i64;
                { let __barry_value = error; let __barry_index = crate::numeric::checked_scratch_index(base); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = 51.0_f64; let __barry_index = crate::numeric::checked_scratch_index(base + 1_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = a_position; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = end; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = digit_start; let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = c_position; let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = c_position + (5.0_f64 * c_width); let __barry_index = crate::numeric::checked_scratch_index(base + 6_i64); self.raw[__barry_index] = __barry_value; };
                { let __barry_value = b_position; let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.raw[__barry_index] = __barry_value; };
                let da: f64 = ((a_position as f64) / (to_f64(&((count - 1_i64))) as f64)) - 0.25_f64;
                let db: f64 = ((end as f64) / (to_f64(&((count - 1_i64))) as f64)) - 0.75_f64;
                { let __barry_value = error + (6.0_f64 * ((da * da) + (db * db))); let __barry_index = crate::numeric::checked_scratch_index(population); self.scores[__barry_index] = __barry_value; };
                population += 1_i64;
            }
        }
    }
    if !{ let __barry_arg_1 = population; let __barry_arg_4 = deadline; numerics.stable_order(&self.scores, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
    for rank in 0_i64..population {
        if (({ let __barry_left: i64 = rank; let __barry_right: i64 = 256_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 0_i64) && (perf_counter() >= deadline) {
            return false;
        }
        let index: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(rank)]))));
        base = index * 8_i64;
        let start: f64 = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 2_i64)]))));
        end = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + 3_i64)]))));
        let module: f64 = ((end - start) as f64) / (51.0_f64 as f64);
        let mut duplicate: bool = false;
        for old in 0_i64..self.envelope_count {
            let old_start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index((old * 8_i64) + 2_i64)]))));
            let old_end: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index((old * 8_i64) + 3_i64)]))));
            if maximum(((start - old_start)).abs(), ((end - old_end)).abs()) < (0.8_f64 * module) {
                duplicate = true;
            }
        }
        if !duplicate {
            for j in 0_i64..8_i64 {
                { let __barry_value = to_f64(&(to_f64(&(self.raw[crate::numeric::checked_scratch_index(base + j)])))); let __barry_index = crate::numeric::checked_scratch_index((self.envelope_count * 8_i64) + j); self.envelopes[__barry_index] = __barry_value; };
            }
            self.envelope_count += 1_i64;
            if self.envelope_count == 32_i64 {
                break;
            }
        }
    }
    return self.envelope_count > 0_i64; }

    /// Require five local modules of available quiet sampling on each side and compare source gray levels with guard evidence.
    pub fn _upce_quiet(&self, profile: &[f64], count: i64, row: i64) -> bool {
        let base: i64 = row * 8_i64;
        let start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 2_i64)]))));
        let end: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 3_i64)]))));
        let digit_start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 4_i64)]))));
        let terminal: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 5_i64)]))));
        let right_guard: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 7_i64)]))));
        let left: f64 = ((terminal - digit_start) as f64) / (42.0_f64 as f64);
        let right: f64 = maximum(((end - right_guard) as f64) / (3.0_f64 as f64), ((to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 6_i64)])))) - terminal) as f64) / (5.0_f64 as f64));
        if ((start - (5.0_f64 * left)) < 0.0_f64) || ((end + (5.0_f64 * right)) > to_f64(&((count - 1_i64)))) {
            return false;
        }
        let white: f64 = (({ let __barry_arg_1 = count; let __barry_arg_2 = start + (1.5_f64 * left); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) } + { let __barry_arg_1 = count; let __barry_arg_2 = terminal + (0.5_f64 * right); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) }) as f64) / (2.0_f64 as f64);
        let black: f64 = ((({ let __barry_arg_1 = count; let __barry_arg_2 = start + (0.5_f64 * left); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) } + { let __barry_arg_1 = count; let __barry_arg_2 = start + (2.5_f64 * left); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) }) + { let __barry_arg_1 = count; let __barry_arg_2 = end - (0.5_f64 * right); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) }) as f64) / (3.0_f64 as f64);
        if (white - black) < 12.0_f64 {
            return false;
        }
        for j in 0_i64..4_i64 {
            let offset: f64 = 1.5_f64 + to_f64(&(j));
            if ({ let __barry_arg_1 = count; let __barry_arg_2 = start - (offset * left); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) } < (white - (0.35_f64 * (white - black)))) {
                return false;
            }
            if ({ let __barry_arg_1 = count; let __barry_arg_2 = end + (offset * right); gray_sample(&*profile, __barry_arg_1, __barry_arg_2) } < (white - (0.35_f64 * (white - black)))) {
                return false;
            }
        }
        return true;
    }

    /// Derive the digit parity family from number system, check digit, and digit position using the UPC-E parity table.
    pub fn _upce_family(&self, numerics: &mut DecodeNumerics, ns: i64, check: i64, digit: i64) -> i64 { let mut family: i64 = 1_i64 - to_i64(&(numerics.parity_bit(check, digit)));
    if (check == 0_i64) && (digit >= 3_i64) {
        family = 0_i64;
    }
    if ns == 1_i64 {
        family = 1_i64 - family;
    }
    return family; }

    /// Score UPC-E parity hypotheses and expanded checksums within one physical envelope, retaining local evidence and distinct alternatives.
    fn _read_upce(&mut self, numerics: &mut DecodeNumerics, row: i64, deadline: f64, reverse: bool) -> bool { let mut raw_best: f64 = f64::INFINITY;
    let mut evidence: f64 = f64::INFINITY;
    let _ns: i64 = 0_i64;
    let _check: i64 = 0_i64;
    let _digit: i64 = 0_i64;
    let _model: i64 = 0_i64;
    let _exponent: i64 = 0_i64;
    let _i: i64 = 0_i64;
    let mut parity: i64 = 0_i64;
    let mut first_cost: f32 = f32((0.0_f64) as f64);
    let mut second_cost: f32 = f32((0.0_f64) as f64);
    { let __barry_value = 0_i64; self.hyp_count = __barry_value; };
    for ns in 0_i64..2_i64 {
        for check in 0_i64..10_i64 {
            if perf_counter() >= deadline {
                return false;
            }
            parity = 0_i64;
            for digit in 0_i64..6_i64 {
                parity |= self._upce_family(numerics, ns, check, digit) << digit;
            }
            for model in 0_i64..12_i64 {
                if (ns == 0_i64) && (check == 0_i64) {
                    self._cache_left_minima(numerics, false, model);
                }
                let chosen: i64 = { let __barry_arg_1 = model * 156_i64; let __barry_arg_2 = 6_i64; let __barry_arg_3 = 2_i64; let __barry_arg_4 = parity; numerics.reading_warp(&self.left_minima, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) };
                { let __barry_arg_1 = false; let __barry_arg_2 = 0_i64; let __barry_arg_3 = model; let __barry_arg_4 = chosen; let __barry_arg_5 = 6_i64; let __barry_arg_6 = parity; let __barry_arg_11 = 0_i64; numerics.reading_digits(&self.costs, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6, &mut self.best_digits, &mut self.second_digits, &mut self.best_costs, &mut self.second_costs, __barry_arg_11) };
                { let __barry_arg_2 = 6_i64; numerics.reading_stats(&self.best_costs, &self.second_costs, __barry_arg_2, &mut self.energies) };
                let worst: f32 = f32((to_f64(&(self.energies[crate::numeric::checked_scratch_index(1_i64)]))) as f64);
                let strong: i64 = to_i64(&(to_f64(&(self.energies[crate::numeric::checked_scratch_index(2_i64)]))));
                let mut value: i64 = ns;
                for digit in 0_i64..6_i64 {
                    value = (value * 10_i64) + to_i64(&(to_i64(&(self.best_digits[crate::numeric::checked_scratch_index(digit)]))));
                }
                value = (value * 10_i64) + check;
                let mean: f32 = f32((to_f64(&(self.energies[crate::numeric::checked_scratch_index(0_i64)]))) as f64);
                raw_best = minimum(raw_best, to_f64(&(mean)));
                if (mean > f32((0.085_f64) as f64)) || (worst > f32((0.28_f64) as f64)) || (strong < 4_i64) {
                    continue;
                }
                evidence = minimum(evidence, to_f64(&(mean)));
                if upce_checksum(value) == 0_i64 {
                    { let __barry_value = to_f64(&(mean)); let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_errors[__barry_index] = __barry_value; };
                    { let __barry_value = value; let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_values[__barry_index] = __barry_value; };
                    self.hyp_count += 1_i64;
                }
                for digit in 0_i64..6_i64 {
                    second_cost = f32((to_f64(&(self.second_costs[crate::numeric::checked_scratch_index(digit)]))) as f64);
                    first_cost = f32((to_f64(&(self.best_costs[crate::numeric::checked_scratch_index(digit)]))) as f64);
                    let extra: f64 = to_f64(&(f32_sub(second_cost, first_cost)));
                    if (extra > 0.025_f64) || (second_cost > f32((0.16_f64) as f64)) {
                        continue;
                    }
                    let mut power: i64 = 10_i64;
                    for _exponent in 0_i64..(5_i64 - digit) {
                        power *= 10_i64;
                    }
                    let runner_digit: i64 = to_i64(&(to_i64(&(self.second_digits[crate::numeric::checked_scratch_index(digit)]))));
                    let winner_digit: i64 = to_i64(&(to_i64(&(self.best_digits[crate::numeric::checked_scratch_index(digit)]))));
                    let alternative: i64 = value + ((runner_digit - winner_digit) * power);
                    if upce_checksum(alternative) == 0_i64 {
                        { let __barry_value = to_f64(&(f32_add(mean, f32((((extra as f64) / (6.0_f64 as f64))) as f64)))); let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_errors[__barry_index] = __barry_value; };
                        { let __barry_value = alternative; let __barry_index = crate::numeric::checked_scratch_index(self.hyp_count); self.hyp_values[__barry_index] = __barry_value; };
                        self.hyp_count += 1_i64;
                    }
                }
            }
        }
    }
    let envelope_error: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(row * 8_i64)]))));
    { let __barry_value = minimum(self.last_evidence_error, evidence + (0.12_f64 * envelope_error)); self.last_evidence_error = __barry_value; };
    for i in 0_i64..self.hyp_count {
        let hypothesis_error: f64 = to_f64(&(to_f64(&(self.hyp_errors[crate::numeric::checked_scratch_index(i)]))));
        if hypothesis_error <= (raw_best + 0.01_f64) {
            let hypothesis_value: i64 = to_i64(&(to_i64(&(self.hyp_values[crate::numeric::checked_scratch_index(i)]))));
            let text: String = self._reading_text(hypothesis_value, 67_i64);
            self._accept(hypothesis_error + (0.12_f64 * envelope_error), text, row, reverse);
        }
    }
    return true; }

    /// Validate and read UPC-E profiles in both directions with independently legal guards; reuse outer geometry only when requested.
    pub fn decode_upce(&mut self, numerics: &mut DecodeNumerics, profile: &mut [f64], count: i64, deadline: f64, _finish_deadline: f64, reuse_outer: bool) -> bool { { let __barry_value = "".to_string(); self.text = __barry_value; };
    { let __barry_value = "".to_string(); self.symbology = __barry_value; };
    { let __barry_value = 0.0_f64; self.start = __barry_value; };
    { let __barry_value = 0.0_f64; self.end = __barry_value; };
    { let __barry_value = f64::INFINITY; self.error = __barry_value; };
    { let __barry_value = f64::INFINITY; self.last_evidence_error = __barry_value; };
    if !reuse_outer {
        { let __barry_value = 0_i64; self.last_envelope_count = __barry_value; };
    }
    { let __barry_value = 0_i64; self.envelope_count = __barry_value; };
    { let __barry_value = 0_i64; self.hyp_count = __barry_value; };
    { let __barry_value = "".to_string(); self.winner_text = __barry_value; };
    { let __barry_value = "".to_string(); self.runner_text = __barry_value; };
    { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(0_i64); self.winners[__barry_index] = __barry_value; };
    { let __barry_value = f64::INFINITY; let __barry_index = crate::numeric::checked_scratch_index(1_i64); self.winners[__barry_index] = __barry_value; };
    { let __barry_value = deadline; self.active_deadline = __barry_value; };
    let _j: i64;
    for j in 0_i64..8_i64 {
        { let __barry_value = 0.0_f64; let __barry_index = crate::numeric::checked_scratch_index(j); self.last_match_envelope[__barry_index] = __barry_value; };
    }
    for kind in 0_i64..3_i64 {
        { let __barry_value = 0_i64; let __barry_index = crate::numeric::checked_scratch_index(kind); self.guard_counts[__barry_index] = __barry_value; };
    }
    if !numerics.requested.has_retail()
        || !numerics.retail_subtypes.contains(crate::options::EanUpcSubtype::UpcE) { return false; }
    if (perf_counter() >= deadline) || (count < 512_i64) || (count > 2048_i64) {
        return false;
    }
    for i in 0_i64..count {
        if !f64_isfinite(to_f64(&(profile[crate::numeric::checked_scratch_index(i)]))) {
            return false;
        }
        { let __barry_value = to_f64(&(profile[crate::numeric::checked_scratch_index(i)])); let __barry_index = crate::numeric::checked_scratch_index(i); self.sorted_profile[__barry_index] = __barry_value; };
    }
    if !{ let __barry_arg_1 = count; let __barry_arg_4 = deadline; numerics.stable_order(&self.sorted_profile, __barry_arg_1, &mut self.indices, &mut self.order_work, __barry_arg_4) } {
        return false;
    }
    let p8: f64 = 0.08_f64 * to_f64(&((count - 1_i64)));
    let p92: f64 = 0.92_f64 * to_f64(&((count - 1_i64)));
    let i8: i64 = to_i64(&(p8));
    let i92: i64 = to_i64(&(p92));
    let index_low: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i8)]))));
    let index_low_next: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i8 + 1_i64)]))));
    let index_high: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i92)]))));
    let index_high_next: i64 = to_i64(&(to_i64(&(self.indices[crate::numeric::checked_scratch_index(i92 + 1_i64)]))));
    let low_before: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_low)]))));
    let low_after: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_low_next)]))));
    let high_before: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_high)]))));
    let high_after: f64 = to_f64(&(to_f64(&(self.sorted_profile[crate::numeric::checked_scratch_index(index_high_next)]))));
    let low: f64 = low_before + ((p8 - to_f64(&(i8))) * (low_after - low_before));
    let high: f64 = high_before + ((p92 - to_f64(&(i92))) * (high_after - high_before));
    let contrast: f64 = high - low;
    if contrast < 18.0_f64 {
        return false;
    }
    if !{ let __barry_arg_1 = count; let __barry_arg_2 = contrast; let __barry_arg_3 = false; let __barry_arg_4 = deadline; let __barry_arg_5 = reuse_outer; self._upce_direction(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) } {
        return false;
    }
    { let __barry_arg_1 = count; gray_reverse(&mut *profile, __barry_arg_1) };
    let reversed_complete: bool = { let __barry_arg_1 = count; let __barry_arg_2 = contrast; let __barry_arg_3 = true; let __barry_arg_4 = deadline; let __barry_arg_5 = false; self._upce_direction(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5) };
    { let __barry_arg_1 = count; gray_reverse(&mut *profile, __barry_arg_1) };
    if !reversed_complete {
        return false;
    }
    let winner_error: f64 = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(0_i64)]))));
    let runner_error: f64 = to_f64(&(to_f64(&(self.winners[crate::numeric::checked_scratch_index(1_i64)]))));
    if (perf_counter() >= deadline) || (self.winner_text.clone() == "".to_string()) || ((runner_error - winner_error) < 0.012_f64) {
        return false;
    }
    { let __barry_value = self.winner_text.clone(); self.text = __barry_value; };
    { let __barry_value = "UPC_E".to_string(); self.symbology = __barry_value; };
    { let __barry_value = winner_error; self.error = __barry_value; };
    for j in 0_i64..8_i64 {
        { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(j)])))); let __barry_index = crate::numeric::checked_scratch_index(j); self.last_match_envelope[__barry_index] = __barry_value; };
    }
    { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(2_i64)])))); self.start = __barry_value; };
    { let __barry_value = to_f64(&(to_f64(&(self.winner_geometry[crate::numeric::checked_scratch_index(3_i64)])))); self.end = __barry_value; };
    return true; }

    /// Acquire or reuse outer guards for one directed UPC-E profile, then assemble and read its legal envelopes before deadline.
    pub fn _upce_direction(&mut self, numerics: &mut DecodeNumerics, profile: &[f64], count: i64, contrast: f64, reverse: bool, deadline: f64, reuse_outer: bool) -> bool { let _kind: i64 = 0_i64;
    for kind in 0_i64..3_i64 {
        if perf_counter() >= deadline {
            return false;
        }
        if reuse_outer && (!reverse) && (kind != 1_i64) && (to_i64(&(to_i64(&(self.outer_guard_counts[crate::numeric::checked_scratch_index({ let __barry_left: i64 = kind; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } })])))) >= 0_i64) {
            let slot: i64 = { let __barry_left: i64 = kind; let __barry_right: i64 = 2_i64; let __barry_quotient = __barry_left / __barry_right; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_quotient - 1 } else { __barry_quotient } };
            let selected: i64 = to_i64(&(to_i64(&(self.outer_guard_counts[crate::numeric::checked_scratch_index(slot)]))));
            let mut offset: i64 = 0_i64;
            if kind == 2_i64 {
                offset = 448_i64;
            }
            for i in 0_i64..(selected * 4_i64) {
                { let __barry_value = to_f64(&(to_f64(&(self.outer_guards[crate::numeric::checked_scratch_index((slot * 192_i64) + i)])))); let __barry_index = crate::numeric::checked_scratch_index(offset + i); self.guards[__barry_index] = __barry_value; };
            }
            { let __barry_value = selected; let __barry_index = crate::numeric::checked_scratch_index(kind); self.guard_counts[__barry_index] = __barry_value; };
            if selected == 0_i64 {
                return perf_counter() < deadline;
            }
        } else if !{ let __barry_arg_1 = count; let __barry_arg_2 = contrast; let __barry_arg_3 = kind; let __barry_arg_4 = deadline; let __barry_arg_5 = true; let __barry_arg_6 = false; self._acquire(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4, __barry_arg_5, __barry_arg_6) } {
            return perf_counter() < deadline;
        }
    }
    if !self._upce_envelopes(numerics, count, deadline) {
        return perf_counter() < deadline;
    }
    for row in 0_i64..self.envelope_count {
        if perf_counter() >= deadline {
            return false;
        }
        if !{ let __barry_arg_1 = count; let __barry_arg_2 = row; self._upce_quiet(&*profile, __barry_arg_1, __barry_arg_2) } {
            continue;
        }
        if !{ let __barry_arg_1 = count; let __barry_arg_2 = row; let __barry_arg_3 = contrast; let __barry_arg_4 = deadline; self._costs(numerics, &*profile, __barry_arg_1, __barry_arg_2, __barry_arg_3, __barry_arg_4) } {
            return false;
        }
        let base: i64 = row * 8_i64;
        let old_start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 2_i64)]))));
        let old_end: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 3_i64)]))));
        let old_digit_start: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 4_i64)]))));
        let old_terminal: f64 = to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 5_i64)]))));
        let module_left: f64 = ((old_terminal - old_digit_start) as f64) / (42.0_f64 as f64);
        let module_right: f64 = maximum(((old_end - to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 7_i64)]))))) as f64) / (3.0_f64 as f64), ((to_f64(&(to_f64(&(self.envelopes[crate::numeric::checked_scratch_index(base + 6_i64)])))) - old_terminal) as f64) / (5.0_f64 as f64));
        if reverse {
            let start: f64 = to_f64(&((count - 1_i64))) - old_end;
            let end: f64 = to_f64(&((count - 1_i64))) - old_start;
            { let __barry_value = start; let __barry_index = crate::numeric::checked_scratch_index(base + 2_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = end; let __barry_index = crate::numeric::checked_scratch_index(base + 3_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = start + (3.0_f64 * module_right); let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = start + (6.0_f64 * module_right); let __barry_index = crate::numeric::checked_scratch_index(base + 5_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = end - (6.0_f64 * module_left); let __barry_index = crate::numeric::checked_scratch_index(base + 6_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = end - (3.0_f64 * module_left); let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.envelopes[__barry_index] = __barry_value; };
        } else {
            { let __barry_value = old_start + (3.0_f64 * module_left); let __barry_index = crate::numeric::checked_scratch_index(base + 4_i64); self.envelopes[__barry_index] = __barry_value; };
            { let __barry_value = old_end - (3.0_f64 * module_right); let __barry_index = crate::numeric::checked_scratch_index(base + 7_i64); self.envelopes[__barry_index] = __barry_value; };
        }
        if !self._read_upce(numerics, row, deadline, reverse) {
            return false;
        }
    }
    return true; }
}
