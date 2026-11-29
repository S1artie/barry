// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT AND Apache-2.0
// Copyright (c) 2026 Barry contributors.
//! A shared start/stop and directed quiet frame admits one whole physical
//! grammar: interleaved bar/space digit pairs or IATA bar-only digits.
//! Subtype and length affect eligibility, never the physical interpretation.
//! Structurally verified but ineligible bodies still exclude contained reads.
use crate::algorithm::*;
use crate::options::{ItfOptions, ItfSubtype};

const LEGACY_RUN_LIMIT: i64 = 801;
const IATA_RUN_LIMIT: i64 = 819;

/// Directed run spans of complete but ineligible bodies. The shortest has 17
/// black/white runs and needs a separating white run before the next body.
#[derive(Debug, Clone, Copy)]
pub(crate) struct ItfRejectedSpans {
    spans: [(u16, u16); 46],
    count: u8,
    pub(crate) ambiguous_grammar: bool,
}

impl ItfRejectedSpans {
    pub(crate) const EMPTY: Self = Self {
        spans: [(0, 0); 46], count: 0, ambiguous_grammar: false,
    };

    pub(crate) fn clear(&mut self) {
        self.count = 0;
        self.ambiguous_grammar = false;
    }

    pub(crate) fn as_slice(&self) -> &[(u16, u16)] {
        &self.spans[..self.count as usize]
    }

    fn push(&mut self, start: i64, end: i64) {
        self.spans[self.count as usize] = (start as u16, end as u16);
        self.count += 1;
    }
}

#[derive(Clone, Copy)]
struct Body {
    end: i64,
    length: usize,
    error: f64,
}

#[derive(Clone, Copy)]
struct Start {
    index: i64,
    module: f64,
    bias: f64,
    error: f64,
}

#[derive(Clone, Copy)]
enum Grammar { Interleaved, Iata }

const ITF_WIDTH_RESIDUAL_LIMIT: f64 = 0.65;

/// Check fitted guard sides for original ink where the nearly across-bar
/// rays require quiet. An oblique decoding ray can cross out of the printed
/// body early, turning paper beside the bars into an apparent quiet run.
/// Only strong, repeated ink on the same side contradicts the original runs;
/// unavailable pixels and isolated dark marks do not.
pub(crate) fn iata_quiet_contradicted(
    image: MatrixImage<'_>, corners: &[f64], first_edge: usize, digits: usize, deadline: f64,
) -> Option<bool> {
    let a = first_edge;
    let b = (a + 1) % 4;
    let c = (a + 2) % 4;
    let d = (a + 3) % 4;
    let at = |i, j, t| [
        corners[2 * i] + t * (corners[2 * j] - corners[2 * i]),
        corners[2 * i + 1] + t * (corners[2 * j + 1] - corners[2 * i + 1]),
    ];
    let nominal = (9 + 14 * digits) as f64;
    let mut contradicted: [Option<[f64; 2]>; 2] = [None, None];
    for fraction in [0.5, 0.25, 0.75, 0.375, 0.625] {
        if perf_counter() >= deadline { return None; }
        let left = at(a, d, fraction);
        let right = at(b, c, fraction);
        let dx = (right[0] - left[0]) / nominal;
        let dy = (right[1] - left[1]) / nominal;
        for (side, p, sign) in [(0, left, 1.0), (1, right, -1.0)] {
            let sample = |module: f64| {
                let offset = sign * module;
                let (mut value, mut valid) = ([0.0], [0]);
                barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
                    p[0] + offset * dx, p[1] + offset * dy, &mut value, &mut valid, 0);
                (valid[0] != 0).then_some(value[0])
            };
            let mut dark: f64 = 255.0;
            let mut light: f64 = 0.0;
            for position in [0.5, 1.5, 2.5, 3.5, 4.5, 5.5] {
                if let Some(v) = sample(position) {
                    dark = dark.min(v);
                    light = light.max(v);
                }
            }
            let quiet = [-0.65, -0.95, -1.25, -1.55, -1.85, -2.15, -2.45].map(sample);
            for &v in quiet.iter().flatten() {
                dark = dark.min(v);
                light = light.max(v);
            }
            if light - dark < 20.0 { continue; }
            let cutoff = dark + 0.35 * (light - dark);
            let ink = |module| sample(module).is_some_and(|v| v < cutoff);
            // A narrow printed bar need not occupy most of the quiet
            // span. Three consecutive observed subsamples distinguish it
            // from a clipped point or an isolated dark sample.
            let printed = quiet.windows(3).any(|span|
                span.iter().all(|v| v.is_some_and(|v| v < cutoff)));
            let crosses_guard = quiet[1].is_some_and(|v| v < cutoff) && ink(-0.5) && ink(0.35);
            if printed || crosses_guard {
                if let Some(prior) = contradicted[side] {
                    if (p[0] - prior[0]).powi(2) + (p[1] - prior[1]).powi(2) > 4.0 {
                        return Some(true);
                    }
                } else {
                    contradicted[side] = Some(p);
                }
            }
        }
    }
    Some(false)
}

/// Return the five-element wide-bit mask for decimal digit 0..=9; invalid digits return zero.
pub fn itf_pattern(digit: i64) -> i64 {
    if (digit < 0_i64) || (digit > 9_i64) {
        return 0_i64;
    }
    if digit < 5_i64 {
        if digit < 2_i64 {
            if digit == 0_i64 {
                return 12_i64;
            }
            return 17_i64;
        }
        if digit == 2_i64 {
            return 18_i64;
        }
        if digit == 3_i64 {
            return 3_i64;
        }
        return 20_i64;
    }
    if digit < 7_i64 {
        if digit == 5_i64 {
            return 5_i64;
        }
        return 6_i64;
    }
    if digit == 7_i64 {
        return 24_i64;
    }
    if digit == 8_i64 {
        return 9_i64;
    }
    return 10_i64;
}

/// Reusable ITFDecoder state. Scratch belongs to this owner and is overwritten between calls;
/// result fields must be consumed only after the corresponding recognition/refinement succeeds.
#[derive(Debug)]
pub struct ITFDecoder {
    options: ItfOptions,
    pub(crate) rejected: ItfRejectedSpans,
    /// Reusable accepted payload text; empty after reset or failed recognition.
    pub text: String,
    /// Canonical format label for the accepted result; interpret only after successful recognition.
    pub symbology: String,
    /// Inclusive first black run index of the accepted body; -1 after reset/no result.
    pub start_run: i64,
    /// Inclusive last black run index of the accepted body; -1 after reset/no result.
    pub end_run: i64,
    /// Dimensionless accepted fit cost; run decoders reset to 1e30 before searching.
    pub error: f64,
    /// Accepted encoded body length in nominal modules, excluding quiet; zero after reset.
    pub total_modules: i64,
    interleaved_digits: [u8; 128],
    iata_digits: [u8; 81],
    /// Reusable local run observations in the matcher's normalized width units.
    pub _observed: crate::buffers::F64Buffer,
    /// Most recently fitted decimal digit 0..=9.
    pub _digit: i64,
    /// Single-digit fitted narrow width in input run units.
    pub _digit_narrow: f64,
    /// Single-digit fitted wide width in input run units.
    pub _digit_wide: f64,
    /// Dimensionless single-digit fit cost.
    pub _digit_cost: f64,
    /// Decoded bars digit (first member of the interleaved pair).
    pub _black_digit: i64,
    /// Decoded spaces digit (second member of the interleaved pair).
    pub _white_digit: i64,
    /// Fitted narrow width in the input run-width unit.
    pub _narrow: f64,
    /// Fitted wide width in the input run-width unit.
    pub _wide: f64,
    /// Alternating black/white ink bias relative to local narrow/module width.
    pub _bias: f64,
    /// Dimensionless local match cost, meaningful after successful matching.
    pub _cost: f64,
    /// Dimensionless terminal-guard fit contribution.
    pub _stop_cost: f64,
}

impl ITFDecoder {
    /// Set validated request policy, including for source-boundary reruns.
    pub(crate) fn set_options(&mut self, options: ItfOptions) {
        self.options = options;
    }

    /// Construct reusable scratch independently of caller length bounds.
    pub fn new() -> Self {
        Self {
            options: ItfOptions::default(),
            rejected: ItfRejectedSpans::EMPTY,
            text: String::with_capacity(128),
            symbology: String::with_capacity(11),
            start_run: -1,
            end_run: -1,
            error: 1e30,
            total_modules: 0,
            interleaved_digits: [0; 128],
            iata_digits: [0; 81],
            _observed: crate::buffers::filled_f64(0.0, 5),
            _digit: -1,
            _digit_narrow: 0.0,
            _digit_wide: 0.0,
            _digit_cost: 1e30,
            _black_digit: -1,
            _white_digit: -1,
            _narrow: 0.0,
            _wide: 0.0,
            _bias: 0.0,
            _cost: 1e30,
            _stop_cost: 1e30,
        }
    }

    /// Fit the five scratch widths to each two-wide digit pattern; retain only a separated low-residual narrow/wide fit.
    pub fn _match_digit(&mut self) -> bool {
        let mut best: f64 = 1e+30_f64;
        let mut second: f64 = 1e+30_f64;
        let mut best_digit: i64 = -1_i64;
        let mut best_narrow: f64 = 0.0_f64;
        let mut best_wide: f64 = 0.0_f64;
        let mut digit: i64 = 0_i64;
        while digit < 10_i64 {
            let pattern: i64 = itf_pattern(digit);
            let mut narrow: f64 = 0.0_f64;
            let mut wide: f64 = 0.0_f64;
            let mut i: i64 = 0_i64;
            for i in 0_i64..5_i64 {
                let value: f64 = to_f64(&(to_f64(&(self._observed[crate::numeric::checked_scratch_index(i)]))));
                if ((pattern >> i) & 1_i64) != 0_i64 {
                    wide += value;
                } else {
                    narrow += value;
                }
            }
            narrow /= 3.0_f64;
            wide /= 2.0_f64;
            if (narrow > 0.0_f64) && (wide >= (1.8_f64 * narrow)) && (wide <= (3.4_f64 * narrow)) {
                let mut cost: f64 = 0.0_f64;
                let mut valid: bool = true;
                i = 0_i64;
                for i in 0_i64..5_i64 {
                    let mut expected: f64 = narrow;
                    if ((pattern >> i) & 1_i64) != 0_i64 {
                        expected = wide;
                    }
                    let residual: f64 = ((to_f64(&(to_f64(&(self._observed[crate::numeric::checked_scratch_index(i)])))) - expected) as f64) / (narrow as f64);
                    if (residual).abs() > ITF_WIDTH_RESIDUAL_LIMIT {
                        valid = false;
                    }
                    cost += residual * residual;
                }
                cost /= 5.0_f64;
                if valid {
                    if cost < best {
                        second = best;
                        best = cost;
                        best_digit = digit;
                        best_narrow = narrow;
                        best_wide = wide;
                    } else if cost < second {
                        second = cost;
                    }
                }
            }
            digit += 1_i64;
        }
        if (best_digit < 0_i64) || (best > 0.1_f64) || ((second - best) < 0.05_f64) {
            return false;
        }
        { let __barry_value = best_digit; self._digit = __barry_value; };
        { let __barry_value = best_narrow; self._digit_narrow = __barry_value; };
        { let __barry_value = best_wide; self._digit_wide = __barry_value; };
        { let __barry_value = best; self._digit_cost = __barry_value; };
        return true;
    }

    /// Separate ten alternating runs into bar/space digits, compensate ink, and require compatible scales before publishing both digits.
    pub fn _match_pair(&mut self, runs: &[f64], position: i64, initial: f64, previous: f64, reference_bias: f64) -> bool {
        let mut black_sum: f64 = 0.0_f64;
        let mut white_sum: f64 = 0.0_f64;
        let mut i: i64 = 0_i64;
        for i in 0_i64..5_i64 {
            black_sum += to_f64(&(runs[crate::numeric::checked_scratch_index(position + (2_i64 * i))]));
            white_sum += to_f64(&(runs[crate::numeric::checked_scratch_index((position + (2_i64 * i)) + 1_i64)]));
        }
        let ink: f64 = ((black_sum - white_sum) as f64) / (10.0_f64 as f64);
        i = 0_i64;
        for i in 0_i64..5_i64 {
            { let __barry_value = to_f64(&(runs[crate::numeric::checked_scratch_index(position + (2_i64 * i))])) - ink; let __barry_index = crate::numeric::checked_scratch_index(i); self._observed[__barry_index] = __barry_value; };
        }
        if !self._match_digit() {
            return false;
        }
        let black_digit: i64 = self._digit;
        let black_narrow: f64 = self._digit_narrow;
        let black_wide: f64 = self._digit_wide;
        let cost: f64 = self._digit_cost;
        i = 0_i64;
        for i in 0_i64..5_i64 {
            { let __barry_value = to_f64(&(runs[crate::numeric::checked_scratch_index((position + (2_i64 * i)) + 1_i64)])) + ink; let __barry_index = crate::numeric::checked_scratch_index(i); self._observed[__barry_index] = __barry_value; };
        }
        if !self._match_digit() {
            return false;
        }
        let narrow: f64 = ((black_narrow + self._digit_narrow) as f64) / (2.0_f64 as f64);
        let wide: f64 = ((black_wide + self._digit_wide) as f64) / (2.0_f64 as f64);
        if (narrow < (0.5_f64 * initial)) || (narrow > (2.0_f64 * initial)) || (narrow < (0.65_f64 * previous)) || (narrow > (1.55_f64 * previous)) || (((black_narrow - self._digit_narrow)).abs() > (0.25_f64 * narrow)) || (((black_wide - self._digit_wide)).abs() > (0.5_f64 * narrow)) || ((ink).abs() > (0.45_f64 * narrow)) || ((((((ink as f64) / (narrow as f64)) - reference_bias)).abs()) > 0.25_f64) {
            return false;
        }
        { let __barry_value = black_digit; self._black_digit = __barry_value; };
        { let __barry_value = self._digit; self._white_digit = __barry_value; };
        { let __barry_value = narrow; self._narrow = __barry_value; };
        { let __barry_value = wide; self._wide = __barry_value; };
        { let __barry_value = (ink as f64) / (narrow as f64); self._bias = __barry_value; };
        let disagreement: f64 = ((black_narrow - self._digit_narrow) as f64) / (narrow as f64);
        { let __barry_value = (((cost + self._digit_cost) as f64) / (2.0_f64 as f64)) + (((disagreement * disagreement) as f64) / (4.0_f64 as f64)); self._cost = __barry_value; };
        return self._cost <= 0.1_f64;
    }

    /// Fit one IATA digit: two wide bars, three narrow bars and five narrow
    /// spaces. Unlike interleaved pairs, mean bar/space widths cannot give ink
    /// bias because the two polarities encode different numbers of wide runs.
    fn match_iata(&mut self, group: &[f64], initial: f64, previous: f64, reference_bias: f64) -> bool {
        let mut white_sum = 0.0;
        let mut white_min = f64::INFINITY;
        let mut white_max: f64 = 0.0;
        for pair in group.chunks_exact(2) {
            let white = pair[1];
            white_sum += white;
            white_min = white_min.min(white);
            white_max = white_max.max(white);
        }
        let white = white_sum / 5.0;

        let mut black = [group[0], group[2], group[4], group[6], group[8]];
        black.sort_unstable_by(f64::total_cmp);
        let black_narrow = (black[0] + black[1] + black[2]) / 3.0;
        let module = (black_narrow + white) * 0.5;
        let ink = (black_narrow - white) * 0.5;
        let bias = ink / module;
        if module < 0.5 * initial || module > 2.0 * initial
            || module < 0.65 * previous || module > 1.55 * previous
            || bias.abs() > 0.45 || (bias - reference_bias).abs() > 0.25
            || (white_max - white).max(white - white_min) > ITF_WIDTH_RESIDUAL_LIMIT * module
        {
            return false;
        }
        let mut white_cost = 0.0;
        for (index, pair) in group.chunks_exact(2).enumerate() {
            let error = (pair[1] - white) / module;
            white_cost += error * error;
            self._observed[index] = pair[0] - ink;
        }
        white_cost /= 5.0;
        if white_cost > 0.1 || !self._match_digit() {
            return false;
        }
        self._narrow = module;
        self._bias = bias;
        self._cost = (white_cost + self._digit_cost) * 0.5;
        true
    }

    /// Validate wide-bar/narrow-space/narrow-bar framing and following quiet against initial/previous narrow scales; store stop cost on success.
    pub fn _match_stop(&mut self, runs: &[f64], position: i64, initial: f64, previous: f64, bias: f64) -> bool {
        let module: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 1_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(position + 2_i64)]))) as f64) / (2.0_f64 as f64);
        let ink: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(position + 2_i64)])) - to_f64(&(runs[crate::numeric::checked_scratch_index(position + 1_i64)]))) as f64) / (2.0_f64 as f64);
        if (module < (0.5_f64 * initial)) || (module > (2.0_f64 * initial)) || (module < (0.65_f64 * previous)) || (module > (1.55_f64 * previous)) || ((ink).abs() > (0.45_f64 * module)) || ((((((ink as f64) / (module as f64)) - bias)).abs()) > 0.25_f64) {
            return false;
        }
        let wide: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(position)])) - ink) as f64) / (module as f64);
        if (wide < 1.8_f64) || (wide > 3.4_f64) || (to_f64(&(runs[crate::numeric::checked_scratch_index(position + 3_i64)])) < (2.5_f64 * module)) {
            return false;
        }
        let difference: f64 = ((ink as f64) / (module as f64)) - bias;
        { let __barry_value = difference * difference; self._stop_cost = __barry_value; };
        return true;
    }

    /// Test the framing pattern and preceding white quiet run; successful fits leave scale/bias scratch for the body walk.
    pub fn _try_start(&mut self, runs: &[f64], start: i64) -> bool {
        let black: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 2_i64)]))) as f64) / (2.0_f64 as f64);
        let white: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + 1_i64)])) + to_f64(&(runs[crate::numeric::checked_scratch_index(start + 3_i64)]))) as f64) / (2.0_f64 as f64);
        let initial: f64 = ((black + white) as f64) / (2.0_f64 as f64);
        let ink: f64 = ((black - white) as f64) / (2.0_f64 as f64);
        let mut guard_cost: f64 = 0.0_f64;
        let mut valid: bool = (initial > 0.0_f64) && ((ink).abs() <= (0.45_f64 * initial)) && (to_f64(&(runs[crate::numeric::checked_scratch_index(start - 1_i64)])) >= (2.5_f64 * initial));
        let mut i: i64 = 0_i64;
        while valid && (i < 4_i64) {
            let mut expected: f64 = black;
            if ({ let __barry_left: i64 = i; let __barry_right: i64 = 2_i64; let __barry_remainder = __barry_left % __barry_right; if __barry_remainder != 0 && ((__barry_remainder < 0) != (__barry_right < 0)) { __barry_remainder + __barry_right } else { __barry_remainder } }) == 1_i64 {
                expected = white;
            }
            let residual: f64 = ((to_f64(&(runs[crate::numeric::checked_scratch_index(start + i)])) - expected) as f64) / (initial as f64);
            if (residual).abs() > 0.4_f64 {
                valid = false;
            }
            guard_cost += ((residual * residual) as f64) / (4.0_f64 as f64);
            i += 1_i64;
        }
        if (!valid) || (guard_cost > 0.06_f64) {
            return false;
        }
        { let __barry_value = initial; self._narrow = __barry_value; };
        { let __barry_value = (ink as f64) / (initial as f64); self._bias = __barry_value; };
        { let __barry_value = guard_cost; self._cost = __barry_value; };
        return true;
    }

    /// Validate the counted prefix before recognition: reject nonpositive or nonfinite widths and any format-specific magnitude limit.
    pub fn _valid_runs(&self, runs: &[f64], count: i64) -> bool {
        let mut i: i64 = 0_i64;
        while i < count {
            let value: f64 = to_f64(&(runs[crate::numeric::checked_scratch_index(i)]));
            if !((value > 0.0_f64) && ((value - value) == 0.0_f64)) {
                return false;
            }
            i += 1_i64;
        }
        return true;
    }

    /// Source-backed commitment is deliberately stricter than run decoding:
    /// a data-wide space can masquerade as the 2.5-module cropped quiet.
    /// Bits 1/2 identify ambiguous preceding/following quiet, respectively.
    /// Boundary flags refer to this candidate's directed quiet, not merely
    /// to some endpoint of the sampled line touching the image.
    /// Wider observed quiet distinguishes this ambiguity; it does not prove
    /// completeness when earlier printing has been erased from the source.
    /// Exercise quiet ambiguity using independent constructed evidence; assertions cover acceptance and retained result state.
    pub(crate) fn quiet_ambiguity(
        runs: &[f64], start: i64, end: i64,
        preceding_source_boundary: bool, following_source_boundary: bool,
    ) -> u8 {
        let mut widest_white = 0.0_f64;
        let mut index = start + 5;
        while index < end - 2 {
            widest_white = widest_white.max(runs[index as usize]);
            index += 2;
        }
        let mut ambiguous = 0;
        if !preceding_source_boundary {
            let black = (runs[start as usize] + runs[(start + 2) as usize]) / 2.0;
            let white = (runs[(start + 1) as usize] + runs[(start + 3) as usize]) / 2.0;
            let module = (black + white) / 2.0;
            // Subpixel threshold interpolation can make an internal space
            // slightly wider than another data-wide space. Retain the
            // ordinary decoder's admitted per-run width uncertainty.
            if runs[(start - 1) as usize] <= widest_white + ITF_WIDTH_RESIDUAL_LIMIT * module {
                ambiguous |= 1;
            }
        }
        if !following_source_boundary {
            let module = (runs[(end - 1) as usize] + runs[end as usize]) / 2.0;
            if runs[(end + 1) as usize] <= widest_white + ITF_WIDTH_RESIDUAL_LIMIT * module {
                ambiguous |= 2;
            }
        }
        ambiguous
    }

    /// A run-slice boundary is not a source-image boundary. In particular, a
    /// cropped wide space followed by four narrow runs can be an internal
    /// digit pair or a legal cropped quiet zone and start guard. Callers that
    /// crop profiles inside an image must resolve that ambiguity from the
    /// original source before committing the candidate.
    /// Decode alternating widths with counted, inclusive black endpoints.
    #[cfg(test)]
    pub fn decode_runs(&mut self, runs: &[f64], count: i64, first_black: bool) -> bool {
        self.decode_runs_before(runs, count, first_black, f64::INFINITY)
    }

    pub(crate) fn decode_runs_before(
        &mut self, runs: &[f64], count: i64, first_black: bool, deadline: f64,
    ) -> bool {
        self.decode_runs_with_source(runs, count, first_black, None, deadline)
    }

    /// Rerun under the same deadline when the original source must resolve quiet.
    pub(crate) fn decode_source_runs(
        &mut self, runs: &[f64], count: i64, first_black: bool,
        preceding_source_boundary: bool, following_source_boundary: bool, deadline: f64,
    ) -> bool {
        self.decode_runs_with_source(runs, count, first_black,
            Some((preceding_source_boundary, following_source_boundary)), deadline)
    }

    fn decode_runs_with_source(
        &mut self, runs: &[f64], count: i64, first_black: bool,
        source: Option<(bool, bool)>, deadline: f64,
    ) -> bool {
        self.text.clear();
        self.symbology.clear();
        self.start_run = -1;
        self.end_run = -1;
        self.error = 1e30;
        self.total_modules = 0;
        self.rejected.clear();
        let limit = if self.options.subtypes.contains(ItfSubtype::Iata2Of5) {
            IATA_RUN_LIMIT
        } else { LEGACY_RUN_LIMIT };
        if !(19..=limit).contains(&count) || count as usize > runs.len()
            || self.options.subtypes.is_empty() || !self._valid_runs(runs, count)
        {
            return false;
        }
        let finite = deadline.is_finite();
        let mut start = if first_black { 2 } else { 1 };
        while start + 17 < count {
            if finite && perf_counter() >= deadline { break; }
            if !self._try_start(runs, start) {
                start += 2;
                continue;
            }
            let frame = Start { index: start, module: self._narrow, bias: self._bias, error: self._cost };
            let interleaved = if count <= LEGACY_RUN_LIMIT {
                self.walk(runs, count, frame, Grammar::Interleaved, deadline)
            } else { None };
            let iata = self.walk(runs, count, frame, Grammar::Iata, deadline);
            if finite && perf_counter() >= deadline { break; }

            let has_quiet = |body: &Body| source.is_none_or(|(first, last)|
                Self::quiet_ambiguity(runs, start, body.end,
                    first && start == 1, last && body.end == count - 2) == 0);
            let (candidate, subtype) = match (interleaved.filter(has_quiet), iata.filter(has_quiet)) {
                (Some(a), Some(b)) => {
                    let end = a.end.max(b.end);
                    self.rejected.push(start, end);
                    // On the source pass a shorter fit can lose its apparent
                    // quiet; revisit both endpoints, not only the union.
                    self.rejected.ambiguous_grammar |= source.is_none();
                    start = end + 2;
                    continue;
                }
                (Some(body), None) => {
                    let subtype = if body.length == 14 && self.interleaved_digits[..14]
                        .iter().enumerate().map(|(i, &d)| u32::from(d) * if i % 2 == 0 { 3 } else { 1 })
                        .sum::<u32>() % 10 == 0
                    { ItfSubtype::Itf14 } else { ItfSubtype::Standard };
                    (body, subtype)
                }
                (None, Some(body)) => (body, ItfSubtype::Iata2Of5),
                (None, None) => {
                    start += 2;
                    continue;
                }
            };
            if !self.options.accepts(subtype, candidate.length) {
                self.rejected.push(start, candidate.end);
            } else if candidate.error < self.error {
                let digits = if subtype == ItfSubtype::Iata2Of5 {
                    &self.iata_digits[..candidate.length]
                } else { &self.interleaved_digits[..candidate.length] };
                self.text.clear();
                self.text.extend(digits.iter().map(|d| char::from(b'0' + d)));
                self.symbology.clear();
                self.symbology.push_str(if subtype == ItfSubtype::Standard { "ITF" } else { subtype.as_str() });
                self.start_run = start;
                self.end_run = candidate.end;
                self.error = candidate.error;
            }
            start = candidate.end + 2;
        }
        self.start_run >= 0
    }

    /// Walk one physical grammar to its last contiguous group. An apparent
    /// stop followed by another valid data group is not the end of the body.
    fn walk(&mut self, runs: &[f64], count: i64, start: Start, grammar: Grammar, deadline: f64) -> Option<Body> {
        let (digits_per_group, max) = match grammar {
            Grammar::Interleaved => (2, self.interleaved_digits.len()),
            Grammar::Iata => (1, self.iata_digits.len()),
        };
        let mut position = start.index + 4;
        let mut length = 0;
        let mut error = start.error;
        let mut previous = start.module;
        let mut bias = start.bias;
        let finite = deadline.is_finite();
        while position + 3 < count {
            if finite && perf_counter() >= deadline { return None; }
            let stop = if length != 0 && self._match_stop(runs, position, start.module, previous, bias) {
                Some(Body { length, end: position + 2,
                    error: (error + self._stop_cost) / (length / digits_per_group + 2) as f64 })
            } else { None };
            if length == max || position + 9 >= count { return stop; }
            let fits = match grammar {
                Grammar::Interleaved => self._match_pair(runs, position, start.module, previous, start.bias),
                Grammar::Iata => self.match_iata(&runs[position as usize..position as usize + 10],
                    start.module, previous, start.bias),
            };
            if !fits { return stop; }
            match grammar {
                Grammar::Interleaved => {
                    self.interleaved_digits[length] = self._black_digit as u8;
                    self.interleaved_digits[length + 1] = self._white_digit as u8;
                }
                Grammar::Iata => self.iata_digits[length] = self._digit as u8,
            }
            length += digits_per_group;
            error += self._cost;
            previous = self._narrow;
            bias = self._bias;
            position += 10;
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::ITFDecoder;
    use crate::{ItfOptions, ItfSubtype, ItfSubtypeSet};

    // Independent narrow/wide literals, not the production bit-pattern table.
    const DIGITS: [&str; 10] = [
        "nnwwn", "wnnnw", "nwnnw", "wwnnn", "nnwnw",
        "wnwnn", "nwwnn", "nnnww", "wnnwn", "nwnwn",
    ];

    /// Build independent ITF runs from narrow/wide literals, not the production pattern table.
    fn encoded(text: &str, scale: f64, ratio: f64) -> Vec<f64> {
        assert!(text.len() >= 2 && text.len() % 2 == 0);
        let mut runs = vec![10.0 * scale, scale, scale, scale, scale];
        for pair in text.as_bytes().chunks_exact(2) {
            let bars = DIGITS[(pair[0] - b'0') as usize].as_bytes();
            let spaces = DIGITS[(pair[1] - b'0') as usize].as_bytes();
            for index in 0..5 {
                runs.push(scale * if bars[index] == b'w' { ratio } else { 1.0 });
                runs.push(scale * if spaces[index] == b'w' { ratio } else { 1.0 });
            }
        }
        runs.extend([ratio * scale, scale, scale, 10.0 * scale]);
        runs
    }

    // Printed widths from the independent Zint 2.15.0 IATA controls. The
    // constant describes the five bars and five narrow spaces of each digit.
    const IATA_WIDTHS: [&[u8; 10]; 10] = [
        b"1111313111", b"3111111131", b"1131111131", b"3131111111", b"1111311131",
        b"3111311111", b"1131311111", b"1111113131", b"3111113111", b"1131113111",
    ];

    fn iata_runs(text: &str) -> Vec<f64> {
        let mut runs = vec![10., 1., 1., 1., 1.];
        for digit in text.bytes() {
            runs.extend(IATA_WIDTHS[(digit - b'0') as usize].iter().map(|&w| f64::from(w - b'0')));
        }
        runs.extend([3., 1., 1., 10.]);
        runs
    }

    #[test]
    fn itf_iata_requires_independent_guard_and_bar_only_grammar() {
        let mut decoder = ITFDecoder::new();
        for text in ["7", "0012", "00123", "10012345000017"] {
            let valid = iata_runs(text);
            assert!(decoder.decode_runs(&valid, valid.len() as i64, false));
            assert_eq!((decoder.text.as_str(), decoder.symbology.as_str()), (text, "IATA_2_OF_5"));
            assert_eq!((decoder.start_run, decoder.end_run), (1, valid.len() as i64 - 2));
        }
        let valid = iata_runs("00123");
        for (index, value) in [(0, 2.49), (1, 3.), (6, 3.), (9, 1.),
            (valid.len() - 4, 1.), (valid.len() - 1, 2.49)]
        {
            let mut malformed = valid.clone();
            malformed[index] = value;
            assert!(!decoder.decode_runs(&malformed, malformed.len() as i64, false),
                "malformed run {index} read as {:?}", decoder.text);
            assert!(decoder.rejected.as_slice().is_empty());
        }
        assert!(!decoder.decode_runs_before(&valid, valid.len() as i64, false, 0.0));
        assert!(decoder.text.is_empty());
        assert!(decoder.decode_runs(&valid, valid.len() as i64, false));
        assert_eq!(decoder.text, "00123");
    }

    #[test]
    fn itf_iata_retains_79_80_and_printed_check_digit_81_in_bounded_runs() {
        let mut decoder = ITFDecoder::new();
        let data = "0123456789".repeat(8);
        let printed = data.clone() + "0";
        for (count, text) in [(799, &data[..79]), (809, data.as_str()), (819, printed.as_str())] {
            let runs = iata_runs(text);
            assert_eq!(runs.len(), count);
            assert!(decoder.decode_runs(&runs, count as i64, false));
            assert_eq!(decoder.text, text);
            let mut missing_end = runs;
            missing_end[count - 1] = 2.49;
            assert!(!decoder.decode_runs(&missing_end, count as i64, false));
            assert!(decoder.text.is_empty());
        }
        let too_long = iata_runs(&(printed + "5"));
        assert!(!decoder.decode_runs(&too_long, too_long.len() as i64, false));
    }

    #[test]
    fn itf_disallowed_enclosing_length_does_not_hide_independent_iata() {
        let mut decoder = ITFDecoder::new();
        decoder.set_options(ItfOptions::new(ItfSubtypeSet::ALL, Some(5), Some(5)).unwrap());
        let mut runs = encoded("10012345000017", 1., 3.);
        let rejected_end = runs.len() - 2;
        let second_start = runs.len();
        let mut separate = iata_runs("00123");
        separate[1] += 0.1;
        separate[3] -= 0.1;
        *runs.last_mut().unwrap() += separate[0];
        runs.extend_from_slice(&separate[1..]);
        assert!(decoder.decode_runs(&runs, runs.len() as i64, false));
        assert_eq!(decoder.rejected.as_slice(), &[(1, rejected_end as u16)]);
        assert_eq!(decoder.start_run, second_start as i64);
        assert_eq!(decoder.text, "00123");
    }

    #[test]
    /// Exercise complete body disambiguates an internal start without error or length priors using independent constructed evidence; assertions cover acceptance and retained result state.
    fn complete_body_disambiguates_an_internal_start_without_error_or_length_priors() {
        let mut decoder = ITFDecoder::new();
        for scale in [0.25, 1.0, 4.25] {
            for ratio in [2.5, 3.0] {
                let mut full = encoded("3612", scale, ratio);
                // A physically admissible, slightly imperfect outer guard.
                // The internal candidate has zero residual, but is not a
                // second symbol when the enclosing body is observable.
                full[1] += 0.1 * scale;
                full[3] -= 0.1 * scale;
                assert!(decoder._try_start(&full, 11));
                assert!(decoder.decode_runs(&full, full.len() as i64, false));
                assert_eq!(decoder.text, "3612");
                assert_eq!((decoder.start_run, decoder.end_run), (1, 27));
                assert!(decoder.error > 0.0);

                // The exact same source runs, detached at a wide space, are
                // indistinguishable from a legal cropped "12". Only source
                // evidence outside this slice can reject the false suffix.
                let detached = &full[10..];
                assert!(decoder.decode_runs(detached, detached.len() as i64, false));
                assert_eq!(decoder.text, "12");
                assert_eq!(decoder.error, 0.0);
                assert!(decoder.decode_runs(&full, full.len() as i64, false));
                assert_eq!(decoder.text, "3612");

                let mut leading_black = vec![scale];
                leading_black.extend_from_slice(&full);
                assert!(decoder.decode_runs(&leading_black, leading_black.len() as i64, true));
                assert_eq!((decoder.text.as_str(), decoder.start_run), ("3612", 2));
            }
        }
    }

    #[test]
    /// Exercise complete body disambiguates an internal stop but a profile edge cannot using independent constructed evidence; assertions cover acceptance and retained result state.
    fn complete_body_disambiguates_an_internal_stop_but_a_profile_edge_cannot() {
        let mut decoder = ITFDecoder::new();
        for scale in [0.25, 1.0, 4.25] {
            for ratio in [2.5, 3.0] {
                let full = encoded("121234", scale, ratio);
                // The second pair starts wide-bar/narrow-space/narrow-bar/
                // wide-space. A profile ending there manufactures an exact
                // stop guard and cropped quiet zone for the first pair.
                assert!(decoder._match_stop(&full, 15, scale, scale, 0.0));
                let detached = &full[..19];
                assert!(decoder.decode_runs(detached, detached.len() as i64, false));
                assert_eq!(decoder.text, "12");
                assert_eq!((decoder.start_run, decoder.end_run), (1, 17));
                assert!(decoder.decode_runs(&full, full.len() as i64, false));
                assert_eq!(decoder.text, "121234");
                assert_eq!((decoder.start_run, decoder.end_run), (1, 37));
            }
        }
    }

    #[test]
    /// Exercise complete guard rejection preserves cropped ink scale and reuse contracts using independent constructed evidence; assertions cover acceptance and retained result state.
    fn complete_guard_rejection_preserves_cropped_ink_scale_and_reuse_contracts() {
        let mut decoder = ITFDecoder::new();
        for scale in [0.25, 1.0, 4.25] {
            for ink in [-0.2, 0.0, 0.2] {
                let mut good = encoded("00", scale, 3.0);
                good[0] = 2.5 * scale;
                let last = good.len() - 1;
                good[last] = 2.5 * scale;
                for (index, run) in good.iter_mut().enumerate().take(last).skip(1) {
                    *run += scale * if index % 2 == 1 { ink } else { -ink };
                }
                assert!(decoder.decode_runs(&good, good.len() as i64, false));
                assert_eq!(decoder.text, "00");
                let retained = decoder.text.clone();
                for index in [0, 1, 2, 3, 4, last - 3, last - 2, last - 1, last] {
                    let mut bad = good.clone();
                    bad[index] = if index == 0 || index == last {
                        2.49 * scale
                    } else {
                        6.0 * scale
                    };
                    assert!(!decoder.decode_runs(&bad, bad.len() as i64, false));
                    assert_eq!((decoder.text.as_str(), decoder.start_run, decoder.end_run), ("", -1, -1));
                    assert!(decoder.decode_runs(&good, good.len() as i64, false));
                    assert_eq!(decoder.text, retained);
                }
                let mut reversed = good.clone();
                reversed.reverse();
                assert!(!decoder.decode_runs(&reversed, reversed.len() as i64, false));
                reversed.reverse();
                assert!(decoder.decode_runs(&reversed, reversed.len() as i64, false));
                assert_eq!(decoder.text, "00");
            }
        }

        for (text, kind) in [
            ("10012345000017", "ITF_14"),
            ("10012345000018", "ITF"),
            ("00000000000000", "ITF_14"),
            ("00000000000001", "ITF"),
            ("00", "ITF"),
        ] {
            let runs = encoded(text, 1.0, 3.0);
            assert!(decoder.decode_runs(&runs, runs.len() as i64, false));
            assert_eq!((decoder.text.as_str(), decoder.symbology.as_str()), (text, kind));
        }
    }

    /// Initialize an independent physical-line fixture and its task state.
    fn begin_line(
        kernel: &mut crate::algorithm::RegionDecoderKernel,
        records: &crate::algorithm::RecordPool,
        length: f64,
    ) {
        kernel.line_text.clear();
        kernel.line_kind.clear();
        kernel.line_error = f64::INFINITY;
        kernel.line_a = 0.0;
        kernel.line_b = 0.0;
        kernel.sample_count = length.ceil() as i64 + 1;
        kernel.valid.fill(1);
        for task in 40..50 {
            let mut result = kernel.numerics.wave.results.get(records, task).borrow_mut();
            result.reset();
            result.complete = true;
        }
    }

    /// Install one directed threshold interpretation and its cumulative source-axis edges.
    fn install_run_row(
        kernel: &mut crate::algorithm::RegionDecoderKernel,
        records: &crate::algorithm::RecordPool,
        mode: i64,
        runs: &[f64],
        reverse_source: bool,
    ) -> f64 {
        let mut input = kernel.run_inputs.get(records, mode).borrow_mut();
        input.count = runs.len() as i64;
        input.first_black = false;
        input.complete = true;
        input.edges[0] = 0.0;
        for index in 0..runs.len() {
            let width = runs[if reverse_source { runs.len() - 1 - index } else { index }];
            input.runs[index] = width;
            input.reverse_runs[runs.len() - 1 - index] = width;
            input.edges[index + 1] = input.edges[index] + width;
        }
        let task = 40 + mode * 2 + i64::from(reverse_source);
        let mut output = kernel.numerics.wave.results.get(records, task).borrow_mut();
        let directed = if reverse_source { &input.reverse_runs } else { &input.runs };
        kernel.numerics.pattern_lane.execute(directed, input.count, false, crate::algorithm::FAMILY_ITF,
            kernel.numerics.requested, kernel.numerics.retail_subtypes,
            kernel.numerics.itf_options, f64::INFINITY, &mut output);
        assert!(output.complete);
        output.error
    }

    #[test]
    /// Exercise physical line consumer prefers complete body over lower error prefix or suffix using independent constructed evidence; assertions cover acceptance and retained result state.
    fn physical_line_consumer_prefers_complete_body_over_lower_error_prefix_or_suffix() {
        use crate::algorithm::{RecordPool, RegionDecoderKernel, FAMILY_ITF};
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        for (text, suffix, kind) in [
            ("3612", true, "ITF"),
            ("121234", false, "ITF"),
            ("36123412341235", true, "ITF_14"),
        ] {
            let mut full = encoded(text, 1.0, 3.0);
            if suffix {
                full[1] += 0.1;
                full[3] -= 0.1;
            } else {
                full[25] += 0.1;
                full[27] -= 0.1;
            }
            // Two threshold interpretations of one physical sample axis.
            // Erased preceding/following bars become one white run, exactly
            // as run evidence does; both rows start at zero and end at the
            // same source coordinate. No synthetic payload/error is injected.
            let mut partial;
            if suffix {
                partial = vec![full[..11].iter().sum()];
                partial.extend_from_slice(&full[11..]);
            } else {
                partial = full[..18].to_vec();
                partial.push(full[18..].iter().sum());
            }
            let length: f64 = full.iter().sum();
            assert_eq!(length, partial.iter().sum::<f64>());
            for reverse_source in [false, true] {
                for full_first in [false, true] {
                    begin_line(&mut kernel, &records, length);
                    let full_mode = if full_first { 0 } else { 1 };
                    let full_error = install_run_row(&mut kernel, &records, full_mode, &full, reverse_source);
                    let partial_error = install_run_row(&mut kernel, &records, 1 - full_mode, &partial, reverse_source);
                    assert!(partial_error < full_error);
                    kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
                        f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
                    assert_eq!((kernel.line_text.as_str(), kernel.line_kind.as_str()), (text, kind));
                    assert_eq!((kernel.line_a, kernel.line_b), (17.0, length - 3.0));
                    assert_eq!(kernel.line_error, full_error);
                }
            }
        }
    }

    #[test]
    fn itf_rejected_body_suppresses_other_threshold_suffix_in_both_directions() {
        use crate::algorithm::{RecordPool, RegionDecoderKernel, FAMILY_ITF};
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let runs = encoded("36123412341235", 1.0, 3.0);
        let mut suffix = vec![runs[..11].iter().sum()];
        suffix.extend_from_slice(&runs[11..]);
        let length = runs.iter().sum();
        let selection = crate::SymbologySelection::from_words(0x40000, 15, 0, 7, 0, 13, 7, 3, 127, 1).unwrap();
        kernel.set_symbologies(selection);
        for reverse in [false, true] {
            begin_line(&mut kernel, &records, length);
            let full_error = install_run_row(&mut kernel, &records, 0, &runs, reverse);
            let suffix_error = install_run_row(&mut kernel, &records, 1, &suffix, reverse);
            assert!(full_error > suffix_error);
            kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
                f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
            assert!(kernel.line_text.is_empty(), "contained suffix: {}", kernel.line_text);
            let task = 40 + i64::from(reverse);
            assert_eq!(kernel.numerics.wave.results.get(&records, task).borrow().rejected.as_slice(),
                &[(1, (runs.len() - 2) as u16)]);
        }
    }

    #[test]
    fn itf_iata_public_gray_exact_bounds_geometry_and_owner_reuse() {
        use crate::{DecodeOptions, ExecutionOptions, LocalizationOptions, LocalizationStop, Region,
            RegionDecoder, ScanOptions, Scanner, SymbologySelection};
        // Lossless row representation of the independently rendered
        // itf-iata-00123 named bitmap (width 594, bars on rows [12, 122)).
        let (width, height) = (594, 134);
        let stride = width as usize;
        let mut pixels = vec![255u8; (width * height) as usize];
        let mut x = 0;
        for (index, run) in iata_runs("00123").into_iter().enumerate() {
            let end = x + (6. * run) as usize;
            if index % 2 != 0 {
                for y in 12..122 {
                    pixels[y * width as usize + x..y * width as usize + end].fill(0);
                }
            }
            x = end;
        }
        assert_eq!(x, width as usize);
        let body = Region { left: 60, top: 12, right: 534, bottom: 122,
            corners: [60., 12., 534., 12., 534., 122., 60., 122.] };
        let mut reference = None;
        let participants = std::thread::available_parallelism().map_or(1, |n| n.get().min(2));
        for count in 1..=participants {
            let execution = ExecutionOptions { max_participants: count };
            let mut scanner = Scanner::with_execution_options(execution).unwrap();
            let mut decoder = RegionDecoder::with_execution_options(execution).unwrap();
            let mut geometry = None;
            for (subtypes, min, max, budget_ms, expected) in [
                (2, 0, -1, 0, true), (2, 5, 5, 0, true), (2, 5, -1, 0, true),
                (2, 0, 5, 0, true), (2, 6, -1, 0, false), (2, 0, 4, 0, false),
                (2, 0, 0, 0, false), (1, 0, -1, 0, false), (0, 0, -1, 0, false),
                (2, 0, -1, 1, false), (2, 0, -1, 0, true),
            ] {
                let symbologies = SymbologySelection::from_words(0x40000, 15, 0, subtypes, min, max, 7, 3, 127, 1);
                assert!(symbologies.is_some());
                let whole = scanner.scan_gray(&pixels, width, height, stride,
                    ScanOptions { budget_ms, symbologies, ..ScanOptions::default() }).unwrap();
                let supplied = decoder.decode_regions_gray(&pixels, width, height, stride,
                    std::slice::from_ref(&body), DecodeOptions { budget_ms, symbologies }).unwrap();
                assert_eq!(supplied.localization_ms, 0.0);
                for result in [&whole, &supplied] {
                    if expected {
                        let [barcode] = result.barcodes.as_slice() else {
                            panic!("expected a single read: {:?}", result.barcodes);
                        };
                        assert_eq!((&*barcode.text, &*barcode.symbology), ("00123", "ITF"));
                        assert_eq!(barcode.itf_info.unwrap().subtype, ItfSubtype::Iata2Of5);
                        assert!(barcode.votes >= 2 && barcode.scanlines >= barcode.votes);
                    } else {
                        assert!(result.barcodes.is_empty(), "unexpected {result:?}");
                    }
                    if budget_ms == 1 { assert_eq!(result.stop_reason, LocalizationStop::Deadline); }
                }
                if expected && min == 0 && max == -1 {
                    let pair = (whole.barcodes, supplied.barcodes);
                    if let Some(reference) = &reference { assert_eq!(&pair, reference); }
                    else { reference = Some(pair); }
                }
                if subtypes == 2 && budget_ms == 0 {
                    let regions = scanner.find_regions_gray(&pixels, width, height, stride,
                        LocalizationOptions { symbologies, ..LocalizationOptions::default() }).unwrap().regions;
                    assert!(!regions.is_empty());
                    if let Some(geometry) = &geometry { assert_eq!(&regions, geometry); }
                    else { geometry = Some(regions); }
                }
            }
        }
    }

    #[test]
    /// Exercise physical line consumer preserves equal disjoint crossing and tie precedence using independent constructed evidence; assertions cover acceptance and retained result state.
    fn physical_line_consumer_preserves_equal_disjoint_crossing_and_tie_precedence() {
        use crate::algorithm::{RecordPool, RegionDecoderKernel, FAMILY_ITF};
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        for second_start in [10.0, 45.0, 15.0] {
            for tied in [false, true] {
                for reverse_source in [false, true] {
                    for swapped in [false, true] {
                        let mut first = encoded("00", 1.0, 3.0);
                        let mut second = encoded("98", 1.0, 3.0);
                        let last = first.len() - 1;
                        first[last] = 82.0 - 37.0;
                        second[0] = second_start;
                        second[last] = 82.0 - (second_start + 27.0);
                        if !tied {
                            second[1] += 0.1;
                            second[3] -= 0.1;
                        }
                        begin_line(&mut kernel, &records, 82.0);
                        let first_mode = i64::from(swapped);
                        let first_error = install_run_row(&mut kernel, &records, first_mode, &first, reverse_source);
                        let second_error = install_run_row(&mut kernel, &records, 1 - first_mode, &second, reverse_source);
                        if tied {
                            assert_eq!(first_error, second_error);
                        } else {
                            assert!(first_error < second_error);
                        }
                        kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
                            f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
                        let expected = if tied && swapped { "98" } else { "00" };
                        assert_eq!(kernel.line_text, expected);
                    }
                }
            }
        }
    }

    #[test]
    /// Exercise contained interpretation cannot reenter through a third distinct body using independent constructed evidence; assertions cover acceptance and retained result state.
    fn contained_interpretation_cannot_reenter_through_a_third_distinct_body() {
        use crate::algorithm::{RecordPool, RegionDecoderKernel, FAMILY_ITF};
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let mut full = encoded("3612", 1.0, 3.0);
        full[1] += 0.1;
        full[3] -= 0.1;
        let last = full.len() - 1;
        full[last] = 42.0;
        let mut suffix = vec![full[..11].iter().sum()];
        suffix.extend_from_slice(&full[11..]);
        let mut distinct = encoded("98", 1.0, 3.0);
        distinct[0] = 60.0;
        distinct[1] += 0.05;
        distinct[3] -= 0.05;
        let rows = [&full, &suffix, &distinct];
        for order in [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]] {
            begin_line(&mut kernel, &records, 97.0);
            let mut errors = [0.0; 3];
            for (mode, index) in order.into_iter().enumerate() {
                errors[index] = install_run_row(&mut kernel, &records, mode as i64, rows[index], false);
            }
            assert!(errors[1] < errors[2] && errors[2] < errors[0]);
            kernel._consume_patterns(&records, FAMILY_ITF, 0, kernel.sample_count,
                f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
            assert_eq!(kernel.line_text, "98");
            assert_eq!((kernel.line_a, kernel.line_b), (60.0, 87.0));
        }
    }

    #[test]
    /// Exercise enclosing interpretation must pass ordinary source and completion admission using independent constructed evidence; assertions cover acceptance and retained result state.
    fn enclosing_interpretation_must_pass_ordinary_source_and_completion_admission() {
        use crate::algorithm::{RecordPool, RegionDecoderKernel, FAMILY_ITF};
        let mut records = RecordPool::new();
        let mut kernel = RegionDecoderKernel::new(&mut records);
        let mut full = encoded("3612", 1.0, 3.0);
        full[1] += 0.1;
        full[3] -= 0.1;
        let mut suffix = vec![full[..11].iter().sum()];
        suffix.extend_from_slice(&full[11..]);
        let length: f64 = full.iter().sum();

        begin_line(&mut kernel, &records, length);
        install_run_row(&mut kernel, &records, 0, &full, false);
        install_run_row(&mut kernel, &records, 1, &suffix, false);
        kernel.valid[17] = 0;
        kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
            f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
        assert_eq!(kernel.line_text, "12");

        begin_line(&mut kernel, &records, length);
        install_run_row(&mut kernel, &records, 0, &suffix, false);
        install_run_row(&mut kernel, &records, 1, &full, false);
        kernel.numerics.wave.results.get(&records, 42).borrow_mut().complete = false;
        kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
            f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
        assert_eq!(kernel.line_text, "12");

        begin_line(&mut kernel, &records, length);
        install_run_row(&mut kernel, &records, 0, &full, false);
        install_run_row(&mut kernel, &records, 1, &suffix, false);
        kernel._consume_patterns(&records, FAMILY_ITF, 7, kernel.sample_count,
            f64::NEG_INFINITY, f64::INFINITY, f64::INFINITY);
        assert_eq!(kernel.line_text, "3612");
    }

    #[test]
    /// Exercise source quiet compares both guards with actual white data runs using independent constructed evidence; assertions cover acceptance and retained result state.
    fn source_quiet_compares_both_guards_with_actual_white_data_runs() {
        for scale in [0.25, 1.0, 4.25] {
            let mut runs = encoded("984206", scale, 3.0);
            let end = runs.len() as i64 - 2;
            let last = runs.len() - 1;
            for (left, right, expected) in [
                (2.5, 10.0, 1), (10.0, 2.5, 2), (3.0, 3.0, 3),
                (10.0, 10.0, 0),
            ] {
                runs[0] = left * scale;
                runs[last] = right * scale;
                assert!(ITFDecoder::new().decode_runs(&runs, runs.len() as i64, false));
                assert_eq!(ITFDecoder::quiet_ambiguity(&runs, 1, end, false, false), expected);
                assert_eq!(ITFDecoder::quiet_ambiguity(&runs, 1, end, true, false), expected & 2);
                assert_eq!(ITFDecoder::quiet_ambiguity(&runs, 1, end, false, true), expected & 1);
                assert_eq!(ITFDecoder::quiet_ambiguity(&runs, 1, end, true, true), 0);
            }
        }
    }

    #[test]
    /// Exercise rejecting an ambiguous winner preserves an independent later body using independent constructed evidence; assertions cover acceptance and retained result state.
    fn rejecting_an_ambiguous_winner_preserves_an_independent_later_body() {
        let mut first = encoded("12", 1.0, 3.0);
        first[0] = 3.0;
        let second = encoded("98", 1.0, 3.0);
        let last = first.len() - 1;
        first[last] += second[0];
        first.extend_from_slice(&second[1..]);
        let mut decoder = ITFDecoder::new();
        assert!(decoder.decode_runs(&first, first.len() as i64, false));
        assert_eq!(decoder.text, "12");
        assert!(decoder.decode_source_runs(&first, first.len() as i64, false,
            false, false, f64::INFINITY));
        assert_eq!(decoder.text, "98");
        // The cropped allowance belongs only to this candidate's outer quiet.
        assert!(decoder.decode_source_runs(&first, first.len() as i64, false,
            true, false, f64::INFINITY));
        assert_eq!(decoder.text, "12");
    }
}

// This module intentionally uses only the pre-existing public API and its own
// pixel writer. It can be appended unchanged to an earlier source snapshot to
// demonstrate the source-crop regression, without the new quiet helper.
#[cfg(all(test, not(target_arch = "wasm32")))]
mod itf_source_pixels {
    use crate::{Region, RegionDecoder};

    const DIGITS: [&str; 10] = [
        "nnwwn", "wnnnw", "nwnnw", "wwnnn", "nnwnw",
        "wnwnn", "nwwnn", "nnnww", "wnnwn", "nwnwn",
    ];
    const HEIGHT: usize = 128;

    /// Build independent integer-pixel ITF widths with explicit module and quiet sizes.
    fn widths(text: &str, module: usize, quiet: usize) -> Vec<usize> {
        let mut runs = vec![quiet, module, module, module, module];
        for pair in text.as_bytes().chunks_exact(2) {
            let black = DIGITS[(pair[0] - b'0') as usize].as_bytes();
            let white = DIGITS[(pair[1] - b'0') as usize].as_bytes();
            for index in 0..5 {
                runs.push(module * if black[index] == b'w' { 3 } else { 1 });
                runs.push(module * if white[index] == b'w' { 3 } else { 1 });
            }
        }
        runs.extend([3 * module, module, module, quiet]);
        runs
    }

    /// Render alternating run widths into a separate gray image buffer and return its row width.
    fn pixels(runs: &[usize]) -> (Vec<u8>, usize) {
        let width = runs.iter().sum();
        let mut pixels = vec![255; width * HEIGHT];
        let mut x = 0;
        for (index, &length) in runs.iter().enumerate() {
            if index % 2 == 1 {
                for y in 24..104 {
                    pixels[y * width + x..y * width + x + length].fill(0);
                }
            }
            x += length;
        }
        (pixels, width)
    }

    /// Mirror each complete source row in place for reversed-axis coverage.
    fn mirror(pixels: &mut [u8], width: usize) {
        for row in pixels.chunks_exact_mut(width) {
            row.reverse();
        }
    }

    /// Construct a source-pixel supplied region, reflecting its x bounds when reversed.
    fn region(width: usize, left: usize, right: usize, reversed: bool) -> Region {
        let (left, right) = if reversed { (width - right, width - left) } else { (left, right) };
        Region {
            left: 0, top: 0, right: 0, bottom: 0,
            corners: [left as f64, 24.0, right as f64, 24.0,
                right as f64, 104.0, left as f64, 104.0],
        }
    }

    #[test]
    /// Exercise supplied region recovers complete source body instead of internal suffix using independent constructed evidence; assertions cover acceptance and retained result state.
    fn supplied_region_recovers_complete_source_body_instead_of_internal_suffix() {
        let runs = widths("3612", 8, 80);
        let left: usize = runs[..11].iter().sum();
        let right: usize = runs[..runs.len() - 1].iter().sum();
        let (original, width) = pixels(&runs);
        let mut decoder = RegionDecoder::new();
        for reversed in [false, true] {
            let mut pixels = original.clone();
            if reversed { mirror(&mut pixels, width); }
            // The supplied body starts at an internal four-narrow pattern.
            // Even the ordinary 2x learned-axis profile misses the true start.
            let result = decoder.decode_regions_gray(&pixels, width as u32,
                HEIGHT as u32, width, &[region(width, left, right, reversed)], crate::DecodeOptions::default()).unwrap();
            assert_eq!(result.localization_ms, 0.0);
            assert_eq!(result.barcodes.len(), 1, "{result:?}");
            assert_eq!((result.barcodes[0].text.as_str(), result.barcodes[0].symbology.as_str()),
                ("3612", "ITF"), "{result:?}");
            let retained = result.clone();
            let empty = decoder.decode_regions_gray(&pixels, width as u32,
                HEIGHT as u32, width, &[], crate::DecodeOptions::default()).unwrap();
            assert!(empty.barcodes.is_empty());
            assert_eq!(result, retained);
        }
    }

    #[test]
    /// Exercise supplied region withholds internal suffix when source prefix is not valid using independent constructed evidence; assertions cover acceptance and retained result state.
    fn supplied_region_withholds_internal_suffix_when_source_prefix_is_not_valid() {
        let runs = widths("3612", 8, 80);
        let left: usize = runs[..11].iter().sum();
        let right: usize = runs[..runs.len() - 1].iter().sum();
        let (mut original, width) = pixels(&runs);
        let corrupt_end: usize = runs[..10].iter().sum();
        for y in 24..104 {
            original[y * width + runs[0]..y * width + corrupt_end].fill(0);
        }
        let mut decoder = RegionDecoder::new();
        for reversed in [false, true] {
            let mut pixels = original.clone();
            if reversed { mirror(&mut pixels, width); }
            let result = decoder.decode_regions_gray(&pixels, width as u32,
                HEIGHT as u32, width, &[region(width, left, right, reversed)], crate::DecodeOptions::default()).unwrap();
            assert!(result.barcodes.is_empty(), "{result:?}");
        }
    }

    #[test]
    /// Exercise supplied source cropped quiet and ordinary complete bodies remain accepted using independent constructed evidence; assertions cover acceptance and retained result state.
    fn supplied_source_cropped_quiet_and_ordinary_complete_bodies_remain_accepted() {
        let mut decoder = RegionDecoder::new();
        for (text, module, quiet) in [("00", 7, 19), ("984206", 8, 80),
            ("10012345000017", 4, 40)]
        {
            // Below one data-wide space even after pixel-centre/sampling-phase
            // losses. Exact 2.5-module evidence is covered separately through
            // production sample_rows.
            let runs = widths(text, module, quiet);
            let (original, width) = pixels(&runs);
            for reversed in [false, true] {
                let mut pixels = original.clone();
                if reversed { mirror(&mut pixels, width); }
                let result = decoder.decode_regions_gray(&pixels, width as u32,
                    HEIGHT as u32, width, &[region(width, quiet, width - quiet, reversed)], crate::DecodeOptions::default()).unwrap();
                assert_eq!(result.barcodes.len(), 1, "{text} {reversed}: {result:?}");
                assert_eq!(result.barcodes[0].text, text, "{result:?}");
                assert_eq!(result.barcodes[0].symbology, "ITF", "{result:?}");
                assert_eq!(result.barcodes[0].itf_info.unwrap().subtype,
                    if text.len() == 14 { crate::ItfSubtype::Itf14 } else { crate::ItfSubtype::Standard },
                    "{result:?}");
            }
        }
    }

    #[test]
    /// Exercise one source boundary cannot authorize the other interior cropped quiet using independent constructed evidence; assertions cover acceptance and retained result state.
    fn one_source_boundary_cannot_authorize_the_other_interior_cropped_quiet() {
        let mut runs = widths("00", 7, 18);
        let body_right: usize = runs[..runs.len() - 1].iter().sum();
        // Printing beyond the short right quiet makes that quiet interior,
        // although the opposite endpoint really does reach the source edge.
        runs.extend([7, 70]);
        let (original, width) = pixels(&runs);
        let mut decoder = RegionDecoder::new();
        for reversed in [false, true] {
            let mut pixels = original.clone();
            if reversed { mirror(&mut pixels, width); }
            let result = decoder.decode_regions_gray(&pixels, width as u32,
                HEIGHT as u32, width, &[region(width, 18, body_right, reversed)], crate::DecodeOptions::default()).unwrap();
            assert!(result.barcodes.is_empty(), "{result:?}");
        }
    }
}
