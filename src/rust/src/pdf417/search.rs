// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Profile extrema and unfinished runs survive tile yields; two physical facings share one measured run. Closing image borders are not fabricated white samples. The dedicated caller-provided tile must survive all advances.
//! Resumable, source-only bar observations on the two original cardinal axes.
//!
//! A seed is a bounded monochrome run, not evidence of any particular symbol.
//! Its two directed contacts share one acquisition; framing and longitudinal
//! geometry belong to the caller. No borrowed image is retained. The caller
//! preserves a dedicated sample tile across advances, including seed yields.
use super::sampling::{profile_masks, sample_source_interval};
use crate::execution::MatrixImage;

const TILE: usize = 4096;
const GROUP: usize = 64;
const PROFILE_STEP: usize = 3;

/// One observed bounded monochrome source run, expressed as a directed contact rather than a symbol hypothesis.
#[derive(Clone, Copy, Debug)]
pub(super) struct BarSeed {
    /// Directed contact position `[x,y]` in original-image pixels.
    pub point: [f64; 2],
    /// Unit facing vector in original-image `[x,y]` coordinates; cardinal for raw observations and physical normal for tracked/tensor support.
    pub direction: [f64; 2],
    /// Measured run width in pixels; test raster widths count valid grayscale pixels, not stride padding.
    pub width: f64,
    /// Local strict grayscale cutoff in byte-intensity units; half-integer values are retained.
    pub threshold: f64,
    /// True when the observed foreground is physically light under the local threshold.
    pub inverted: bool,
}

/// An actual source contact plus closed-track lineage and longitudinal support.
#[derive(Clone, Copy, Debug)]
pub(super) struct TrackedSeed {
    /// Original measured cardinal contact, preserving its own width, threshold and polarity.
    pub observation: BarSeed,
    // Nonzero source-contact lineage, independent of observation threshold.
    /// Nonzero contact-stream identity; independent of threshold and never a fitted component identifier.
    #[cfg(test)]
    pub lineage: u32,
    // Physical normal facing the original cardinal observation direction.
    /// Unit facing vector in original-image `[x,y]` coordinates; cardinal for raw observations and physical normal for tracked/tensor support.
    pub direction: [f64; 2],
    // Absolute separation of the two original source profiles, in pixels.
    /// Absolute first-to-last original profile separation in pixels; zero means no longitudinal support.
    pub span: f64,
}

/// Outcome of one bounded cardinal acquisition advance; partial work remains in the search owner.
#[derive(Clone, Copy, Debug)]
pub(super) enum SearchStep {
    /// One admitted measured contact; a second facing may remain pending.
    Seed(BarSeed),
    /// Bounded work finished; resume with the same source and preserved scratch.
    Progress,
    /// All configured source work is exhausted; not a statement that no barcode exists.
    Complete,
    /// Original absolute deadline reached; pending acquisition/closure state is retained internally.
    Deadline,
}

/// Resumable original-cardinal acquisition cursors; caller owns and preserves its sample tile.
pub(super) struct BarSearch {
    // 0: original rows, 1: original columns, 2: complete.
    axis: u8,
    profile: usize,
    position: usize,
    tile_start: usize,
    tile_end: usize,
    cutoff: i16,
    profile_low: i16,
    profile_high: i16,
    run_start: usize,
    run_dark: bool,
    last_sample: i16,
    opposite: Option<BarSeed>,
}

impl BarSearch {
    /// Initialize original-row acquisition with empty contrast/run history and no pending opposite contact.
    pub(super) fn new() -> Self {
        Self {
            axis: 0,
            profile: 0,
            position: 0,
            tile_start: 0,
            tile_end: 0,
            cutoff: 0,
            profile_low: 255,
            profile_high: 0,
            run_start: 0,
            run_dark: false,
            last_sample: 0,
            opposite: None,
        }
    }

    /// Discard acquisition cursors and pending contacts before a different source is used; caller retains the allocated tile.
    pub(super) fn reset(&mut self) {
        *self = Self::new();
    }

    // Acquisition cursor only; callers cannot change the configured cuts.
    /// Return acquisition axis (rows=0, columns=1, finished=2) and original profile index; not a configurable scan stride.
    pub(super) fn location(&self) -> (u8, usize) {
        (self.axis, self.profile)
    }

    /// Discard the unclosed final run and reset contrast history before moving three pixels to the next original profile.
    fn finish_profile(&mut self, image: MatrixImage<'_>) {
        // The final run has no observed closing contact. In particular, the
        // image boundary must never stand in for a white sample.
        self.position = 0;
        self.tile_start = 0;
        self.tile_end = 0;
        self.cutoff = 0;
        self.profile_low = 255;
        self.profile_high = 0;
        self.run_start = 0;
        self.run_dark = false;
        self.last_sample = 0;
        self.profile += PROFILE_STEP;
        let across = if self.axis == 0 {
            image.height as usize
        } else {
            image.width as usize
        };
        if self.profile >= across {
            self.axis += 1;
            self.profile = 0;
        }
    }

    /// Construct a directed measured contact in pixel coordinates, retaining half-integer threshold and physical polarity.
    fn seed(&self, position: usize, direction: f64, width: usize, dark: bool) -> BarSeed {
        let coordinate = self.profile as f64 + 0.5;
        BarSeed {
            point: if self.axis == 0 {
                [position as f64, coordinate]
            } else {
                [coordinate, position as f64]
            },
            direction: if self.axis == 0 {
                [direction, 0.]
            } else {
                [0., direction]
            },
            width: width as f64,
            threshold: self.cutoff as f64 * 0.5,
            inverted: !dark,
        }
    }

    /// Consume at most one 4096-sample source tile, or return one admitted contact.
    /// `scratch` has at least 4096 elements, preserved between advances.
    pub(super) fn advance(
        &mut self,
        image: MatrixImage<'_>,
        scratch: &mut [i16],
        deadline: f64,
        admit: impl Fn(BarSeed) -> bool,
    ) -> SearchStep {
        if expired(deadline) {
            return SearchStep::Deadline;
        }
        if let Some(seed) = self.opposite.take() {
            return SearchStep::Seed(seed);
        }
        if self.axis == 2 {
            return SearchStep::Complete;
        }
        debug_assert!(scratch.len() >= TILE);

        let mut length = if self.axis == 0 {
            image.width as usize
        } else {
            image.height as usize
        };
        if self.position >= length {
            self.finish_profile(image);
            if self.axis == 2 {
                return SearchStep::Complete;
            }
            length = if self.axis == 0 {
                image.width as usize
            } else {
                image.height as usize
            };
        }

        if self.position == self.tile_end {
            let coordinate = self.profile as f64 + 0.5;
            let (origin, direction) = if self.axis == 0 {
                ([0., coordinate], [1., 0.])
            } else {
                ([coordinate, 0.], [0., 1.])
            };
            let count = TILE.min(length - self.position);
            let mut low = self.profile_low;
            let mut high = self.profile_high;
            if expired(deadline) {
                return SearchStep::Deadline;
            }
            // Each group's exit check also admits the next bounded group.
            for at in (0..count).step_by(GROUP) {
                let end = (at + GROUP).min(count);
                let (a, b) = sample_source_interval(
                    image,
                    origin,
                    direction,
                    0.,
                    self.position + at,
                    &mut scratch[at..end],
                );
                low = low.min(a);
                high = high.max(b);
                if expired(deadline) {
                    return SearchStep::Deadline;
                }
            }
            // Extrema belong to the whole observed profile, not just this
            // tile. Earlier contrast must survive arbitrarily many flat tiles.
            // No unseen sample, padding byte, or outside white enters them.
            self.profile_low = low;
            self.profile_high = high;
            self.cutoff = low + high;
            self.tile_start = self.position;
            self.tile_end = self.position + count;
            if self.position != 0 {
                self.run_dark = self.last_sample * 2 < self.cutoff;
            }
        }

        while self.position < self.tile_end {
            if expired(deadline) {
                return SearchStep::Deadline;
            }
            let count = GROUP.min(self.tile_end - self.position);
            let offset = self.position - self.tile_start;
            let (black, valid) = profile_masks(&scratch[offset..offset + count], self.cutoff);
            if expired(deadline) {
                return SearchStep::Deadline;
            }
            let mut run_start = self.run_start;
            let mut run_dark = if self.position == 0 {
                black & 1 != 0
            } else {
                self.run_dark
            };
            let mut transitions = (black ^ ((black << 1) | u64::from(run_dark))) & valid;
            while transitions != 0 {
                let at = transitions.trailing_zeros() as usize;
                let end = self.position + at;
                let start = run_start;
                let dark = run_dark;
                run_start = end;
                run_dark = black & (1u64 << at) != 0;
                transitions &= transitions - 1;
                // A boundary-touching first run lacks its entering contact.
                // Integer-grid widths >= 1.75 are precisely widths >= 2.
                if start != 0 && end - start >= 2 {
                    let width = end - start;
                    let entering = self.seed(start, 1., width, dark);
                    let opposite = self.seed(end, -1., width, dark);
                    let entering_admitted = admit(entering);
                    let opposite_admitted = admit(opposite);
                    if !entering_admitted && !opposite_admitted {
                        continue;
                    }
                    if expired(deadline) {
                        return SearchStep::Deadline;
                    }
                    self.run_start = run_start;
                    self.run_dark = run_dark;
                    self.opposite = (entering_admitted && opposite_admitted).then_some(opposite);
                    self.last_sample = scratch[offset + at];
                    // The transition pixel is already consumed and is the
                    // first sample of the newly opened run.
                    self.position = end + 1;
                    return SearchStep::Seed(if entering_admitted { entering } else { opposite });
                }
            }
            self.run_start = run_start;
            self.run_dark = run_dark;
            self.last_sample = scratch[offset + count - 1];
            self.position += count;
        }
        if self.position == length {
            self.finish_profile(image);
        }
        if expired(deadline) {
            SearchStep::Deadline
        } else if self.axis == 2 {
            SearchStep::Complete
        } else {
            SearchStep::Progress
        }
    }
}

/// Compare the caller's absolute clock deadline without granting a fresh budget.
#[inline]
fn expired(deadline: f64) -> bool {
    crate::clock::perf_counter() >= deadline
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::image::BarryGray;

    /// Borrow test pixels with explicit width, height and byte stride; no copy or padding synthesis is performed.
    fn image(pixels: &[u8], width: usize, height: usize, stride: usize) -> MatrixImage<'_> {
        MatrixImage {
            pixels: BarryGray::new(pixels),
            width: width as i64,
            height: height as i64,
            stride: stride as i64,
        }
    }

    /// Drive resumable acquisition and collect observations for independent support/lifecycle assertions.
    fn collect(search: &mut BarSearch, source: MatrixImage<'_>) -> Vec<BarSeed> {
        collect_admitted(search, source, |_| true, false)
    }

    /// Collect only predicate-admitted contacts while optionally interrupting acquisition to exercise cursor/scratch preservation.
    fn collect_admitted(
        search: &mut BarSearch,
        source: MatrixImage<'_>,
        admit: impl Fn(BarSeed) -> bool,
        interrupt: bool,
    ) -> Vec<BarSeed> {
        let mut workspace = [-1; 90 + TILE];
        let mut seeds = Vec::new();
        loop {
            if interrupt {
                assert!(matches!(
                    search.advance(source, &mut workspace[90..], f64::NEG_INFINITY, &admit),
                    SearchStep::Deadline,
                ));
            }
            match search.advance(source, &mut workspace[90..], f64::INFINITY, &admit) {
                SearchStep::Seed(seed) => seeds.push(seed),
                SearchStep::Progress => {}
                SearchStep::Complete => break,
                SearchStep::Deadline => panic!("unlimited source observation interrupted"),
            }
            // The fitter may reuse its first 90 entries, while the disjoint
            // source tile remains intact through every seed and opposite seed.
            workspace[..90].fill(-317);
        }
        seeds
    }

    /// Compare observed pixel point, direction, width, threshold and polarity with explicit independent expectations.
    fn assert_seed(
        seed: &BarSeed,
        point: [f64; 2],
        direction: [f64; 2],
        width: f64,
        threshold: f64,
        inverted: bool,
    ) {
        assert_eq!(seed.point, point);
        assert_eq!(seed.direction, direction);
        assert_eq!(seed.width, width);
        assert_eq!(seed.threshold, threshold);
        assert_eq!(seed.inverted, inverted);
    }

    /// Regression: physical contacts in both axes and both polarities.
    #[test]
    fn physical_contacts_in_both_axes_and_both_polarities() {
        for inverted in [false, true] {
            let background = if inverted { 0 } else { 255 };
            let foreground = 255 - background;
            let mut pixels = vec![background; 13 * 10];
            for y in 2..6 {
                pixels[y * 13 + 3..y * 13 + 7].fill(foreground);
            }
            let seeds = collect(&mut BarSearch::new(), image(&pixels, 13, 10, 13));
            assert_eq!(seeds.len(), 6);
            assert_seed(&seeds[0], [3., 3.5], [1., 0.], 4., 127.5, inverted);
            assert_seed(&seeds[1], [7., 3.5], [-1., 0.], 4., 127.5, inverted);
            assert_seed(&seeds[2], [3.5, 2.], [0., 1.], 4., 127.5, inverted);
            assert_seed(&seeds[3], [3.5, 6.], [0., -1.], 4., 127.5, inverted);
            assert_seed(&seeds[4], [6.5, 2.], [0., 1.], 4., 127.5, inverted);
            assert_seed(&seeds[5], [6.5, 6.], [0., -1.], 4., 127.5, inverted);
        }
    }

    /// Regression: bounded light runs and thin runs preserve real transitions.
    #[test]
    fn bounded_light_runs_and_thin_runs_preserve_real_transitions() {
        let pixels = [0, 0, 255, 255, 255, 0, 255, 255, 0, 0, 0, 0, 255, 255, 255];
        let seeds = collect(&mut BarSearch::new(), image(&pixels, 15, 1, 15));
        assert_eq!(seeds.len(), 6);
        for (pair, &(start, end, inverted)) in
            seeds
                .chunks_exact(2)
                .zip(&[(2., 5., true), (6., 8., true), (8., 12., false)])
        {
            assert_seed(
                &pair[0],
                [start, 0.5],
                [1., 0.],
                end - start,
                127.5,
                inverted,
            );
            assert_seed(
                &pair[1],
                [end, 0.5],
                [-1., 0.],
                end - start,
                127.5,
                inverted,
            );
        }
    }

    /// Regression: exact half threshold and strict dark comparison.
    #[test]
    fn exact_half_threshold_and_strict_dark_comparison() {
        for (pixels, threshold, start, end) in [
            ([13, 13, 10, 11, 11, 12, 13, 13], 11.5, 2., 5.),
            ([12, 12, 10, 10, 11, 12, 12, 12], 11., 2., 4.),
        ] {
            let seeds = collect(&mut BarSearch::new(), image(&pixels, 8, 1, 8));
            assert_eq!(seeds.len(), 2);
            assert_seed(
                &seeds[0],
                [start, 0.5],
                [1., 0.],
                end - start,
                threshold,
                false,
            );
            assert_seed(
                &seeds[1],
                [end, 0.5],
                [-1., 0.],
                end - start,
                threshold,
                false,
            );
        }
    }

    /// Regression: padded stride with no final row padding observes only pixels.
    #[test]
    fn padded_stride_with_no_final_row_padding_observes_only_pixels() {
        let (width, height, stride) = (10, 7, 17);
        let mut pixels = vec![0; (height - 1) * stride + width];
        for y in 0..height {
            pixels[y * stride..y * stride + width].fill(255);
        }
        for y in 2..5 {
            pixels[y * stride + 3..y * stride + 6].fill(0);
        }
        let seeds = collect(&mut BarSearch::new(), image(&pixels, width, height, stride));
        assert_eq!(seeds.len(), 4);
        assert_seed(&seeds[0], [3., 3.5], [1., 0.], 3., 127.5, false);
        assert_seed(&seeds[1], [6., 3.5], [-1., 0.], 3., 127.5, false);
        assert_seed(&seeds[2], [3.5, 2.], [0., 1.], 3., 127.5, false);
        assert_seed(&seeds[3], [3.5, 5.], [0., -1.], 3., 127.5, false);
    }

    /// Regression: runs cross masks tiles and seed yields with preserved scratch.
    #[test]
    fn runs_cross_masks_tiles_and_seed_yields_with_preserved_scratch() {
        let mut pixels = vec![255; 12325];
        for &(start, end) in &[(61, 68), (4093, 4101), (4200, 12300)] {
            pixels[start..end].fill(0);
        }
        let runs = [
            (61, 68, false),
            (68, 4093, true),
            (4093, 4101, false),
            (4101, 4200, true),
            (4200, 12300, false),
        ];
        for vertical in [false, true] {
            let source = if vertical {
                image(&pixels, 1, pixels.len(), 1)
            } else {
                image(&pixels, pixels.len(), 1, pixels.len())
            };
            let seeds = collect(&mut BarSearch::new(), source);
            assert_eq!(seeds.len(), runs.len() * 2);
            for (pair, &(start, end, inverted)) in seeds.chunks_exact(2).zip(&runs) {
                let (a, b, forward, reverse) = if vertical {
                    ([0.5, start as f64], [0.5, end as f64], [0., 1.], [0., -1.])
                } else {
                    ([start as f64, 0.5], [end as f64, 0.5], [1., 0.], [-1., 0.])
                };
                assert_seed(&pair[0], a, forward, (end - start) as f64, 127.5, inverted);
                assert_seed(&pair[1], b, reverse, (end - start) as f64, 127.5, inverted);
            }
        }
    }

    /// Regression: uniform tiles still observe contacts exactly on tile boundaries.
    #[test]
    fn uniform_tiles_still_observe_contacts_exactly_on_tile_boundaries() {
        let mut pixels = vec![255; TILE * 3];
        pixels[TILE..TILE * 2].fill(0);
        let seeds = collect(
            &mut BarSearch::new(),
            image(&pixels, pixels.len(), 1, pixels.len()),
        );
        assert_eq!(seeds.len(), 2);
        assert_seed(&seeds[0], [4096., 0.5], [1., 0.], 4096., 127.5, false);
        assert_seed(&seeds[1], [8192., 0.5], [-1., 0.], 4096., 127.5, false);
    }

    /// Regression: earlier observed contrast survives flat tiles and later gray values.
    #[test]
    fn earlier_observed_contrast_survives_flat_tiles_and_later_gray_values() {
        let mut pixels = vec![255; TILE * 3 + 50];
        let end = pixels.len() - 10;
        pixels[32..64].fill(0);
        pixels[TILE..end].fill(64);
        pixels[TILE * 3 + 10..TILE * 3 + 20].fill(96);
        let seeds = collect(
            &mut BarSearch::new(),
            image(&pixels, pixels.len(), 1, pixels.len()),
        );
        assert_eq!(seeds.len(), 6);
        for (pair, &(start, end, inverted)) in
            seeds
                .chunks_exact(2)
                .zip(&[(32, 64, false), (64, TILE, true), (TILE, end, false)])
        {
            assert_seed(
                &pair[0],
                [start as f64, 0.5],
                [1., 0.],
                (end - start) as f64,
                127.5,
                inverted,
            );
            assert_seed(
                &pair[1],
                [end as f64, 0.5],
                [-1., 0.],
                (end - start) as f64,
                127.5,
                inverted,
            );
        }
    }

    /// Regression: each original profile resets its observed extrema.
    #[test]
    fn each_original_profile_resets_its_observed_extrema() {
        let pixels = [
            200, 200, 100, 100, 100, 200, 200, 200, 200, 200, 100, 100, 100, 200, 200, 200, 30, 30,
            10, 10, 30, 30, 30, 30, 30, 30, 10, 10, 30, 30, 30, 30,
        ];
        let seeds = collect(&mut BarSearch::new(), image(&pixels, 8, 4, 8));
        assert_eq!(seeds.len(), 4);
        assert_seed(&seeds[0], [2., 0.5], [1., 0.], 3., 150., false);
        assert_seed(&seeds[1], [5., 0.5], [-1., 0.], 3., 150., false);
        assert_seed(&seeds[2], [2., 3.5], [1., 0.], 2., 20., false);
        assert_seed(&seeds[3], [4., 3.5], [-1., 0.], 2., 20., false);
    }

    /// Regression: absolute deadline preserves pending contact and reset discards old source.
    #[test]
    fn absolute_deadline_preserves_pending_contact_and_reset_discards_old_source() {
        let pixels = [255, 255, 0, 0, 0, 255, 255, 255];
        let source = image(&pixels, 8, 1, 8);
        let mut search = BarSearch::new();
        let mut scratch = [-1; TILE];
        let first = match search.advance(source, &mut scratch, f64::INFINITY, |_| true) {
            SearchStep::Seed(seed) => seed,
            step => panic!("expected observed entering contact, got {step:?}"),
        };
        assert_seed(&first, [2., 0.5], [1., 0.], 3., 127.5, false);
        assert!(matches!(
            search.advance(source, &mut scratch, crate::clock::perf_counter() - 1., |_| true),
            SearchStep::Deadline
        ));
        let opposite = match search.advance(source, &mut scratch, f64::INFINITY, |_| true) {
            SearchStep::Seed(seed) => seed,
            step => panic!("expected retained opposite contact, got {step:?}"),
        };
        assert_seed(&opposite, [5., 0.5], [-1., 0.], 3., 127.5, false);
        loop {
            match search.advance(source, &mut scratch, f64::INFINITY, |_| true) {
                SearchStep::Progress => {}
                SearchStep::Complete => break,
                step => panic!("unexpected observation after the last bounded run: {step:?}"),
            }
        }

        search.reset();
        assert!(matches!(
            search.advance(source, &mut scratch, f64::INFINITY, |_| true),
            SearchStep::Seed(_)
        ));
        // Reset while the old source still has a queued opposite contact.
        search.reset();
        let other = [0, 255, 255, 255, 255, 0];
        let seeds = collect(&mut search, image(&other, 1, 6, 1));
        assert_eq!(seeds.len(), 2);
        assert_seed(&seeds[0], [0.5, 1.], [0., 1.], 4., 127.5, true);
        assert_seed(&seeds[1], [0.5, 5.], [0., -1.], 4., 127.5, true);
    }

    /// Regression: future absolute deadline interrupts actual source work.
    #[test]
    fn future_absolute_deadline_interrupts_actual_source_work() {
        let pixels: Vec<u8> = (0..65535)
            .map(|x| if x / 2 % 2 == 0 { 255 } else { 0 })
            .collect();
        let source = image(&pixels, pixels.len(), 1, pixels.len());
        let mut search = BarSearch::new();
        let mut scratch = [-1; TILE];
        let deadline = crate::clock::perf_counter() + 0.0001;
        loop {
            match search.advance(source, &mut scratch, deadline, |_| true) {
                SearchStep::Seed(_) | SearchStep::Progress => {}
                SearchStep::Deadline => break,
                // Fast machines may finish a source first. Continue real
                // source work without extending or restarting its deadline.
                SearchStep::Complete => search.reset(),
            }
        }
        assert!(crate::clock::perf_counter() >= deadline);
        search.reset();
        let small = [255, 255, 0, 0, 255, 255];
        let seeds = collect(&mut search, image(&small, 6, 1, 6));
        assert_eq!(seeds.len(), 2);
        assert_seed(&seeds[0], [2., 0.5], [1., 0.], 2., 127.5, false);
        assert_seed(&seeds[1], [4., 0.5], [-1., 0.], 2., 127.5, false);
    }

    /// Regression: excluded returns preserve admitted runs across packets tiles and profile contrast.
    #[test]
    fn excluded_returns_preserve_admitted_runs_across_packets_tiles_and_profile_contrast() {
        let (width, height, stride) = (8320, 7, 8331);
        let mut pixels = vec![7; (height - 1) * stride + width];
        for y in 0..height {
            for x in 0..width {
                pixels[y * stride + x] = if x % 8 < 4 { 16 } else { 240 };
            }
            pixels[y * stride + 4020..y * stride + 4180].fill(240);
            pixels[y * stride + 4092..y * stride + 4102].fill(16);
            // Excluded source still changes the next tile's observed cutoff.
            pixels[y * stride + 5000] = 2;
        }
        let source = image(&pixels, width, height, stride);
        let admit = |seed: BarSeed| seed.direction[1] == 0.
            && ((66. ..128.).contains(&seed.point[0]) || (4030. ..4170.).contains(&seed.point[0]));
        let expected: Vec<_> = collect(&mut BarSearch::new(), source)
            .into_iter().filter(|seed| admit(*seed)).collect();
        let actual = collect_admitted(&mut BarSearch::new(), source, admit, true);
        /// Serialize observation floating-point bits and lineage for exact uninterrupted/interrupted comparison.
        fn signature(seed: &BarSeed) -> ([u64; 2], [u64; 2], u64, u64, bool) {
            (seed.point.map(f64::to_bits), seed.direction.map(f64::to_bits),
             seed.width.to_bits(), seed.threshold.to_bits(), seed.inverted)
        }
        assert_eq!(actual.iter().map(signature).collect::<Vec<_>>(),
            expected.iter().map(signature).collect::<Vec<_>>());
        let entering = actual.iter().find(|seed| seed.point == [4092., 0.5] && seed.direction == [1., 0.]).unwrap();
        assert_seed(entering, [4092., 0.5], [1., 0.], 10., 121., false);
        let opposite = actual.iter().find(|seed| seed.point == [4102., 0.5] && seed.direction == [-1., 0.]).unwrap();
        assert_seed(opposite, [4102., 0.5], [-1., 0.], 10., 121., false);
    }

    /// Regression: admitting only the opposite facing does not queue or duplicate it.
    #[test]
    fn admitting_only_the_opposite_facing_does_not_queue_or_duplicate_it() {
        let pixels = [240, 240, 16, 16, 240, 240];
        let source = image(&pixels, 6, 1, 6);
        let actual = collect_admitted(&mut BarSearch::new(), source,
            |seed| seed.direction[0] < 0., true);
        assert_eq!(actual.len(), 1);
        assert_seed(&actual[0], [4., 0.5], [-1., 0.], 2., 128., false);
    }
}
