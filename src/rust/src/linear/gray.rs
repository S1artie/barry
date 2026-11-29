// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Image-side retail recovery. Only measured transition spacing reaches the
//! run-width decoder; no digit identity participates in extracting edges.

use super::ean::EANDecoder;
use crate::clock::perf_counter;
use crate::options::EanUpcSubtypeSet;

// Same width-residual units as binary retail: mean squared digit error in
// modules, plus a quarter of the normalized guard residual. Above this
// (~0.21 module RMS without a guard penalty) require a third physical line.
pub(crate) const STRONG_WIDTH_RESIDUAL: f64 = 0.045;

const MAX_SAMPLES: usize = 2048;
const MIN_CONTRAST: f64 = 9.;

#[derive(Debug)]
pub(crate) struct RetailEdgeRecovery {
    decoder: EANDecoder,
    samples: Box<[f64]>,
    slopes: Box<[f64]>,
    edges: Vec<f64>,
    runs: Vec<f64>,
    pub(crate) text: String,
    pub(crate) kind: String,
    pub(crate) start: f64,
    pub(crate) end: f64,
    pub(crate) error: f64,
    pub(crate) reverse: bool,
    pub(crate) terminal_pitch: f64,
}

impl RetailEdgeRecovery {
    pub(crate) fn new() -> Self {
        Self {
            decoder: EANDecoder::new(), samples: vec![0.; MAX_SAMPLES].into_boxed_slice(),
            slopes: vec![0.; MAX_SAMPLES].into_boxed_slice(),
            edges: Vec::with_capacity(MAX_SAMPLES + 1), runs: Vec::with_capacity(MAX_SAMPLES),
            text: String::new(), kind: String::new(), start: 0., end: 0.,
            error: f64::INFINITY, reverse: false, terminal_pitch: 0.,
        }
    }

    /// The caller passes only the contiguous, bilinearly observed part of the
    /// ray. Positions returned here are relative to that slice.
    pub(crate) fn decode(&mut self, profile: &[f64], nominal_count: usize,
        subtypes: EanUpcSubtypeSet, deadline: f64,
    ) -> bool {
        self.text.clear();
        self.kind.clear();
        self.error = f64::INFINITY;
        if subtypes == EanUpcSubtypeSet::EMPTY || profile.len() < 35 || perf_counter() >= deadline {
            return false;
        }
        self.decoder.set_subtypes(subtypes);
        {
            let samples = &mut self.samples[..profile.len()];
            let last = samples.len() - 1;
            samples[0] = profile[0];
            samples[last] = profile[last];
            for (output, source) in samples[1..last].iter_mut().zip(profile.windows(3)) {
                *output = (source[0] + 2. * source[1] + source[2]) * 0.25;
            }
            if levels(samples, last / 2, last).1 < MIN_CONTRAST { return false; }
        }

        // The nominal ray covers about twice the proposal width. Try two
        // illumination scales for that ray, not a scale per digit or candidate.
        for divisor in [42, 27] {
            let radius = (nominal_count / divisor).clamp(6, 80);
            let first_black = extract_edges(&self.samples[..profile.len()], radius, &mut self.edges, deadline);
            if let Some(black) = first_black {
                if !self.consider_edges(profile, nominal_count, black, deadline) {
                    return false;
                }
            }
        }

        // A narrow space can retain an alternating slope even if its light
        // level never reaches the adaptive midpoint. Only on a midpoint miss,
        // try sharpening measured slopes at enabled proposal-derived scales.
        if self.text.is_empty() {
            use crate::options::EanUpcSubtype::{Ean8, Ean13, UpcA, UpcE};
            let long = subtypes.contains(Ean13) || subtypes.contains(UpcA);
            for (enabled, modules) in [(long, 95.), (subtypes.contains(Ean8), 67.), (subtypes.contains(UpcE), 51.)] {
                if !enabled || perf_counter() >= deadline { continue; }
                let pitch = nominal_count as f64 / (2. * modules);
                if let Some(black) = slope_edges(profile, pitch, &mut self.samples[..profile.len()],
                    &mut self.slopes[..profile.len()], &mut self.edges, deadline)
                {
                    if !self.consider_edges(profile, nominal_count, black, deadline) {
                        return false;
                    }
                }
            }
        }
        if perf_counter() >= deadline {
            self.text.clear();
            self.kind.clear();
        }
        !self.text.is_empty()
    }

    // False means competing credible interpretations, rather than a miss.
    fn consider_edges(&mut self, samples: &[f64], nominal_count: usize,
        first_black: bool, deadline: f64,
    ) -> bool {
        self.runs.clear();
        self.runs.extend(self.edges.windows(2).map(|p| p[1] - p[0]));
        let count = self.runs.len();
        let mut black = first_black;
        for reverse in [false, true] {
            if reverse {
                self.runs.reverse();
                black ^= count % 2 == 0;
            }
            if !self.decoder.decode_measured_edges(&self.runs, black, deadline) {
                continue;
            }
            let decoder = &self.decoder;
            let short = matches!(decoder.symbology.as_str(), "EAN_8" | "UPC_E");
            // The short forms have fewer independent digit widths; retain
            // the tighter final width residual used by binary retail.
            if decoder.error > if short { 0.055 } else { 0.075 } { continue; }
            let terminal = if decoder.symbology == "UPC_E" { 6 } else { 3 };
            let (begin, end) = (decoder.start_run as usize, decoder.end_run as usize + 1);
            let (a, b, left_guard, right_guard) = if reverse {
                (count - end, count - begin, terminal, 3)
            } else {
                (begin, end, 3, terminal)
            };
            let start = self.edges[a];
            let end = self.edges[b];
            if end - start < 0.275 * (nominal_count - 1) as f64 { continue; }
            let left_pitch = (self.edges[a + left_guard] - start) / left_guard as f64;
            let right_pitch = (end - self.edges[b - right_guard]) / right_guard as f64;
            let quiet = if short { 5. } else { 3.75 };
            if !quiet_observed(samples, &self.edges, a, 1, left_pitch, quiet)
                || !quiet_observed(samples, &self.edges, b, -1, right_pitch, quiet)
            {
                continue;
            }
            let pitch = if reverse { left_pitch } else { right_pitch };
            if !self.text.is_empty() && (self.text != decoder.text || self.kind != decoder.symbology
                || self.reverse != reverse || (start - self.start).abs() > left_pitch
                || (end - self.end).abs() > right_pitch)
            {
                // A second extraction from this ray is not a second vote.
                // Disagreeing credible interpretations make the ray unusable.
                self.text.clear();
                self.kind.clear();
                return false;
            }
            if decoder.error < self.error {
                self.text.clone_from(&decoder.text);
                self.kind.clone_from(&decoder.symbology);
                self.start = start;
                self.end = end;
                self.error = decoder.error;
                self.reverse = reverse;
                self.terminal_pitch = pitch;
            }
        }
        true
    }
}

/// An image-side high-boost stencil localizes weak slopes displaced by blur.
/// A peak must still have a same-direction brightness difference on the
/// original ray: sharpening overshoot is not evidence for a new transition.
fn slope_edges(profile: &[f64], pitch: f64, work: &mut [f64], slopes: &mut [f64],
    edges: &mut Vec<f64>, deadline: f64,
) -> Option<bool> {
    let last = profile.len() - 1;
    let tap = 0.19 * pitch;
    for (i, dst) in work.iter_mut().enumerate() {
        let x = i as f64;
        *dst = (sample(profile, x - 2. * tap) + 4. * sample(profile, x - tap)
            + 6. * profile[i] + 4. * sample(profile, x + tap)
            + sample(profile, x + 2. * tap)) / 16.;
    }
    for (i, dst) in slopes.iter_mut().enumerate() {
        *dst = work[(i + 1).min(last)] - work[i.saturating_sub(1)];
    }
    let reach = 0.58 * pitch;
    boost_slopes(slopes, work, reach, 2.5);
    boost_slopes(work, slopes, reach, 1.375);

    edges.clear();
    edges.push(0.);
    let probe = 0.48 * pitch;
    let radius = (2. * pitch).ceil() as usize;
    let mut previous = 0_f64;
    let mut first_black = false;
    for i in 1..last {
        if i % 64 == 0 && perf_counter() >= deadline { return None; }
        let slope = slopes[i];
        let sign = if slope > 0. { 1. } else { -1. };
        let peak = slope * sign;
        let before = slopes[i - 1] * sign;
        let after = slopes[i + 1] * sign;
        if peak == 0. || peak < before || peak <= after { continue; }
        let x = i as f64 + (0.5 * (before - after) / (before - 2. * peak + after));
        if x < probe || x + probe > last as f64 { continue; }
        let observed = sign * (sample(profile, x + probe) - sample(profile, x - probe));
        if observed < 2.5 || observed < 0.055 * levels(profile, i, radius).1 { continue; }
        if previous == 0. {
            first_black = slope > 0.;
        } else if previous.signum() == sign {
            if peak <= previous.abs() { continue; }
            edges.pop();
        }
        edges.push(x);
        previous = slope;
    }
    edges.push(last as f64);
    (edges.len() >= 36).then_some(first_black)
}

fn boost_slopes(src: &[f64], output: &mut [f64], reach: f64, gain: f64) {
    for (i, (&value, output)) in src.iter().zip(output).enumerate() {
        let x = i as f64;
        *output = value + gain * (2. * value - sample(src, x - reach) - sample(src, x + reach));
    }
}

fn levels(samples: &[f64], at: usize, radius: usize) -> (f64, f64) {
    let (lo, hi) = samples[at.saturating_sub(radius)..(at + radius + 1).min(samples.len())]
        .iter().fold((255_f64, 0_f64), |(lo, hi), &p| (lo.min(p), hi.max(p)));
    ((lo + hi) * 0.5, hi - lo)
}

fn extract_edges(samples: &[f64], radius: usize, edges: &mut Vec<f64>, deadline: f64) -> Option<bool> {
    edges.clear();
    edges.push(0.);
    let mut polarity = None;
    let mut first_black = false;
    let mut last_delta = 0.;
    let mut crossing = None;
    let step = radius / 2;
    let mut left = levels(samples, 0, radius);
    // Interpolate overlapping local extrema windows. They follow illumination
    // changes without moving the threshold at every single source sample.
    for (block, chunk) in samples.chunks(step).enumerate() {
        if block % 8 == 0 && perf_counter() >= deadline { return None; }
        let base = block * step;
        let right = levels(samples, (base + step).min(samples.len() - 1), radius);
        let inv_step = 1. / step as f64;
        for (i, &value) in chunk.iter().enumerate() {
            let fraction = i as f64 * inv_step;
            let contrast = left.1 + (right.1 - left.1) * fraction;
            let delta = value - (left.0 + (right.0 - left.0) * fraction);
            let black = delta < 0.;
            let x = (base + i) as f64;
            if let Some(previous) = polarity {
                if black == previous {
                    crossing = None;
                } else {
                    if (last_delta < 0.) == previous && delta != last_delta {
                        crossing = Some(x - delta / (delta - last_delta));
                    }
                    // A transition must leave the noise band, but its edge is
                    // recorded at the subpixel midpoint crossing, not the band.
                    if contrast >= MIN_CONTRAST && delta.abs() >= (contrast * 0.09).max(2.) {
                        if let Some(edge) = crossing.take() {
                            edges.push(edge);
                            polarity = Some(black);
                        }
                    }
                }
            } else if contrast >= MIN_CONTRAST && delta.abs() >= (contrast * 0.09).max(2.) {
                first_black = black;
                polarity = Some(black);
            }
            last_delta = delta;
        }
        left = right;
    }
    edges.push((samples.len() - 1) as f64);
    (edges.len() >= 36).then_some(first_black)
}

fn sample(samples: &[f64], x: f64) -> f64 {
    let x = x.clamp(0., (samples.len() - 1) as f64);
    let i = x as usize;
    if i == samples.len() - 1 { return samples[i]; }
    samples[i] + (samples[i + 1] - samples[i]) * (x - i as f64)
}

fn quiet_observed(samples: &[f64], edges: &[f64], side: usize, inward: isize,
    pitch: f64, quiet: f64,
) -> bool {
    let start = edges[side];
    let inner = edges[(side as isize + inward) as usize];
    let next = edges[(side as isize + 2 * inward) as usize];
    let far = start - inward as f64 * quiet * pitch;
    if far < 0. || far > (samples.len() - 1) as f64 { return false; }
    let dark = sample(samples, (start + inner) * 0.5);
    let light = sample(samples, (inner + next) * 0.5);
    if light - dark < MIN_CONTRAST * 0.5 { return false; }
    // Check pixels beyond the outer edge's blur shoulder through the required
    // quiet width. A transition that never cleared hysteresis cannot turn a
    // dark or unobserved flank into quiet evidence.
    let minimum = dark + 0.35 * (light - dark);
    (2..=(2. * quiet).floor() as usize).all(|half| {
        let x = start - inward as f64 * (half as f64 * 0.5) * pitch;
        sample(samples, x) > minimum
    }) && sample(samples, far) > minimum
}
