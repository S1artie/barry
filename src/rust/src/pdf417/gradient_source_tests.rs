// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors.
//! Independent antialiased strips isolate physical normal and guard admission from dense fitting, correction and payload. Reuse, unknown samples and deadline checks must not turn old or incomplete bytes into evidence.
//! Physical guard strips: no decoder, component trace, or reader-generated modules.
use super::{framing_oriented, BarSeed, Framing, TrackedSeed};
use crate::algorithm::BarryGray;
use crate::execution::MatrixImage;
use crate::pdf417::orientation::source_normal;

// Literal pinned-writer prefixes, including the following black module that
// closes the guard's final space. These are not derived from reader tables.
const FULL: &str = "111111110101010001";
const SIDE_0: &str = "11001000101";
const SIDE_1: &str = "11101000101";
const SIDE_2: &str = "11101100101";
const SIDE_9: &str = "11110110101";
const SIDE_13: &str = "11000110101";
const SIZE: usize = 192;
const STRIDE: usize = SIZE + 7;
const HALF_LENGTH: f64 = 42.;
const ORIGIN: [f64; 2] = [88.25, 96.75];

struct Strip {
    pixels: Vec<u8>,
    normal: [f64; 2],
    pitch: f64,
    inverted: bool,
}

impl Strip {
    /// Area-sample independent physical strip rectangles on a 4-by-4 lattice with poisoned padding and a minimal final row.
    fn new(rows: &[&str], angle: f64, pitch: f64, inverted: bool) -> Self {
        let normal = [angle.cos(), angle.sin()];
        // Independent area coverage of physical rectangles on a 4x4 lattice.
        // Poisoned row padding and a minimally sized final row exercise source
        // indexing without supplying fictitious white pixels around the image.
        let mut pixels = vec![19; STRIDE * (SIZE - 1) + SIZE];
        for y in 0..SIZE {
            for x in 0..SIZE {
                let mut ink = 0;
                for sy in 0..4 {
                    for sx in 0..4 {
                        let dx = x as f64 + (sx as f64 + 0.5) / 4. - ORIGIN[0];
                        let dy = y as f64 + (sy as f64 + 0.5) / 4. - ORIGIN[1];
                        let u = (dx * normal[0] + dy * normal[1]) / pitch;
                        let v = -dx * normal[1] + dy * normal[0];
                        if u >= 0. && v >= -HALF_LENGTH && v < HALF_LENGTH {
                            let row = ((v + HALF_LENGTH) * rows.len() as f64
                                / (2. * HALF_LENGTH)) as usize;
                            if rows[row].as_bytes().get(u.floor() as usize) == Some(&b'1') {
                                ink += 1;
                            }
                        }
                    }
                }
                let value = 224 - 192 * ink / 16;
                pixels[y * STRIDE + x] = if inverted { 256 - value } else { value } as u8;
            }
        }
        Self { pixels, normal, pitch, inverted }
    }

    /// Borrow test pixels with explicit width, height and byte stride; no copy or padding synthesis is performed.
    fn image(&self) -> MatrixImage<'_> {
        MatrixImage {
            pixels: BarryGray::new(&self.pixels),
            width: SIZE as i64,
            height: SIZE as i64,
            stride: STRIDE as i64,
        }
    }

    /// Construct an original cardinal contact on the physical strip with explicit longitudinal displacement.
    fn contact(&self, bits: &str, longitudinal: f64) -> TrackedSeed {
        let axis = usize::from(self.normal[1].abs() > self.normal[0].abs());
        let cross = 1 - axis;
        let point = [
            ORIGIN[0] - self.normal[1] * longitudinal,
            ORIGIN[1] + self.normal[0] * longitudinal,
        ];
        let mut raw = point;
        raw[cross] = point[cross].floor() + 0.5;
        raw[axis] = (point[axis]
            - self.normal[cross] * (raw[cross] - point[cross]) / self.normal[axis])
            .round();
        let mut cardinal = [0.; 2];
        cardinal[axis] = self.normal[axis].signum();
        let first_run = bits.bytes().take_while(|&b| b == b'1').count();
        let (s, c) = 0.055f64.sin_cos();
        TrackedSeed {
            observation: BarSeed {
                point: raw,
                direction: cardinal,
                width: (first_run as f64 * self.pitch / self.normal[axis].abs()).round(),
                threshold: 128.,
                inverted: self.inverted,
            },
            lineage: 1,
            direction: [
                c * self.normal[0] - s * self.normal[1],
                s * self.normal[0] + c * self.normal[1],
            ],
            span: 12.,
        }
    }

    /// Replace source bytes in the same allocation so cached address or prior orientation cannot stand in for current evidence.
    fn replace(&mut self, other: &Self) {
        // Preserve the allocation, dimensions, and stride across source changes.
        self.pixels.copy_from_slice(&other.pixels);
        self.normal = other.normal;
        self.pitch = other.pitch;
        self.inverted = other.inverted;
    }

    /// Shift valid source pixel intensities without changing padding or physical module geometry.
    fn brighten(&mut self, offset: i16) {
        for y in 0..SIZE {
            for x in 0..SIZE {
                self.pixels[y * STRIDE + x] =
                    (i16::from(self.pixels[y * STRIDE + x]) + offset) as u8;
            }
        }
    }
}

/// Assert finite unit local source orientation facing the independent physical strip normal.
fn physical_normal(strip: &Strip, seed: TrackedSeed) -> [f64; 2] {
    let normal = source_normal(strip.image(), seed, f64::INFINITY)
        .expect("an observed physical bar edge has a source normal").direction;
    assert!(normal.iter().all(|v| v.is_finite()));
    assert!((normal[0].hypot(normal[1]) - 1.).abs() < 1e-12);
    // This is a broad geometric direction check, not a pin on a particular
    // tensor/eigenvector result. Exact guard observations below are decisive.
    let alignment = normal[0] * strip.normal[0] + normal[1] * strip.normal[1];
    assert!(alignment > 0.95,
        "source normal {normal:?} does not face physical bar normal {:?}", strip.normal);
    assert!(normal[0] * seed.observation.direction[0]
        + normal[1] * seed.observation.direction[1] > 0.);
    normal
}

/// Observe framing using only rendered strip bytes and their independently checked source normal.
fn observed(strip: &Strip, seed: TrackedSeed) -> Framing {
    framing_oriented(strip.image(), seed, physical_normal(strip, seed), f64::INFINITY)
}

/// Regression: rotated fractional antialiased full and rap guards keep exact identity.
#[test]
fn rotated_fractional_antialiased_full_and_rap_guards_keep_exact_identity() {
    // Both cardinal axes and signs, both slopes about them, both physical
    // polarities, fractional module widths, and first bars of 2, 4, and 8X.
    for (bits, expected) in [
        (FULL, Framing::Full),
        (SIDE_13, Framing::Side { index: 13 }),
        (SIDE_9, Framing::Side { index: 9 }),
    ] {
        for quarter in 0..4 {
            for offset in [-0.43, 0., 0.43] {
                for inverted in [false, true] {
                    let angle = quarter as f64 * std::f64::consts::FRAC_PI_2 + offset;
                    let pitch = if quarter % 2 == 0 { 2.375 } else { 3.25 };
                    let strip = Strip::new(&[bits], angle, pitch, inverted);
                    let seed = strip.contact(bits, 0.);
                    assert_eq!(observed(&strip, seed), expected,
                        "angle={angle}, pitch={pitch}, inverted={inverted}, guard={bits}");
                }
            }
        }
    }
}

/// Regression: continuous leading edge observes each original rap row.
#[test]
fn continuous_leading_edge_observes_each_original_rap_row() {
    // The same straight leading edge is shared by three rows; the exact RAP,
    // including its changing first-bar width, must come from the contacted row.
    for angle in [0.27, std::f64::consts::FRAC_PI_2 + 0.27] {
        for inverted in [false, true] {
            let strip = Strip::new(&[SIDE_0, SIDE_1, SIDE_2], angle, 3.25, inverted);
            for (row, bits) in [SIDE_0, SIDE_1, SIDE_2].into_iter().enumerate() {
                let seed = strip.contact(bits, (row as f64 - 1.) * 28.);
                assert_eq!(observed(&strip, seed), Framing::Side { index: row as u8 },
                    "row={row}, angle={angle}, inverted={inverted}");
            }
        }
    }
}

/// Regression: brightness threshold and polarity remain source properties.
#[test]
fn brightness_threshold_and_polarity_remain_source_properties() {
    for (bits, expected) in [(FULL, Framing::Full), (SIDE_9, Framing::Side { index: 9 })] {
        for inverted in [false, true] {
            let mut strip = Strip::new(&[bits], 0.43, 3.25, inverted);
            let seed = strip.contact(bits, 0.);
            assert_eq!(observed(&strip, seed), expected);
            for offset in [-23i16, 19] {
                strip.brighten(offset);
                let mut shifted = seed;
                shifted.observation.threshold += f64::from(offset);
                assert_eq!(observed(&strip, shifted), expected,
                    "additive brightness/threshold offset {offset}, inverted={inverted}");
                strip.brighten(-offset);
            }
            let normal = physical_normal(&strip, seed);
            for threshold in [0., 255.] {
                let mut wrong = seed;
                wrong.observation.threshold = threshold;
                assert_eq!(framing_oriented(strip.image(), wrong, normal, f64::INFINITY),
                    Framing::Unobserved, "one source class has no entering boundary");
            }
            let mut opposite = seed;
            opposite.observation.inverted = !inverted;
            assert_eq!(framing_oriented(strip.image(), opposite, normal, f64::INFINITY),
                Framing::Unobserved, "an exiting edge cannot prove opposite-polarity entry");
            assert_eq!(observed(&strip, seed), expected);
        }
    }
}

/// Regression: original cardinal sign faces the normal but reverse entry is not a guard.
#[test]
fn original_cardinal_sign_faces_the_normal_but_reverse_entry_is_not_a_guard() {
    for quarter in 0..4 {
        for inverted in [false, true] {
            let strip = Strip::new(&[FULL],
                quarter as f64 * std::f64::consts::FRAC_PI_2 + 0.43, 3.25, inverted);
            let seed = strip.contact(FULL, 0.);
            assert_eq!(observed(&strip, seed), Framing::Full);
            let mut reversed = seed;
            for value in &mut reversed.observation.direction {
                *value = -*value;
            }
            let normal = source_normal(strip.image(), reversed, f64::INFINITY).unwrap().direction;
            assert!(normal[0] * strip.normal[0] + normal[1] * strip.normal[1] < -0.95);
            assert_eq!(framing_oriented(strip.image(), reversed, normal, f64::INFINITY),
                Framing::Unobserved, "looking back into quiet source cannot read this guard");
        }
    }
}

/// Regression: reused allocation reads current bytes not prior guard or orientation.
#[test]
fn reused_allocation_reads_current_bytes_not_prior_guard_or_orientation() {
    let mut strip = Strip::new(&[FULL], 0.12, 3.25, false);
    let original = strip.contact(FULL, 0.);
    assert_eq!(observed(&strip, original), Framing::Full);

    let missing_guard = Strip::new(&["111111110000000000"], 0.12, 3.25, false);
    strip.replace(&missing_guard);
    assert_eq!(observed(&strip, original), Framing::Unobserved,
        "the physical leading bar survives but its subsequent guard does not");

    strip.pixels.fill(224);
    assert!(source_normal(strip.image(), original, f64::INFINITY).is_none(),
        "uniform current bytes cannot reuse the former bar direction");
    assert_eq!(framing_oriented(strip.image(), original, [1., 0.], f64::INFINITY),
        Framing::Unobserved);

    let replacement = Strip::new(&[SIDE_13], std::f64::consts::FRAC_PI_2 + 0.43, 3.25, true);
    strip.replace(&replacement);
    let seed = strip.contact(SIDE_13, 0.);
    assert_eq!(observed(&strip, seed), Framing::Side { index: 13 });

    let recovered = Strip::new(&[FULL], 0.12, 3.25, false);
    strip.replace(&recovered);
    assert_eq!(observed(&strip, original), Framing::Full);
}

/// Regression: unknown or threshold equal guard modules supply no evidence.
#[test]
fn unknown_or_threshold_equal_guard_modules_supply_no_evidence() {
    for (bits, expected, clip_modules, ambiguous_modules) in [
        (FULL, Framing::Full, 16., [9., 15.]),
        (SIDE_0, Framing::Side { index: 0 }, 9., [8., 5.]),
    ] {
        for inverted in [false, true] {
            let strip = Strip::new(&[bits], 0., 3.25, inverted);
            let seed = strip.contact(bits, 0.);
            let normal = physical_normal(&strip, seed);
            assert_eq!(framing_oriented(strip.image(), seed, normal, f64::INFINITY), expected);
            let mut clipped = strip.image();
            clipped.width = (ORIGIN[0] + clip_modules * strip.pitch).floor() as i64;
            assert_eq!(framing_oriented(clipped, seed, normal, f64::INFINITY),
                Framing::Unobserved, "outside source cannot stand for the final white module");

            // Test ambiguity in both a physically black and a white module.
            // A four-pixel plateau covers both bilinear source taps, not just
            // an integer address that continuous sampling might never visit.
            for module in ambiguous_modules {
                let mut pixels = strip.pixels.clone();
                let left = (ORIGIN[0] + module * strip.pitch).floor() as usize;
                for y in 0..SIZE {
                    for x in left..left + 4 {
                        pixels[y * STRIDE + x] = 128;
                    }
                }
                let ambiguous = MatrixImage { pixels: BarryGray::new(&pixels), ..strip.image() };
                assert_eq!(framing_oriented(ambiguous, seed, normal, f64::INFINITY),
                    Framing::Unobserved,
                    "threshold equality at module {module} is neither polarity's evidence");
            }
            assert_eq!(observed(&strip, seed), expected);
        }
    }
}

/// Regression: completed guard survives unknown tail without inventing missing modules.
#[test]
fn completed_guard_survives_unknown_tail_without_inventing_missing_modules() {
    for (bits, expected, visible_modules) in [
        (FULL, Framing::Full, 17.75),
        (SIDE_0, Framing::Side { index: 0 }, 10.75),
    ] {
        for inverted in [false, true] {
            let strip = Strip::new(&[bits], 0., 3.25, inverted);
            let seed = strip.contact(bits, 0.);
            let normal = physical_normal(&strip, seed);
            let mut clipped = strip.image();
            // The guard and its closing transition are observed; the next
            // transition is outside this source, not a white continuation.
            clipped.width = (ORIGIN[0] + visible_modules * strip.pitch).floor() as i64;
            assert_eq!(framing_oriented(clipped, seed, normal, f64::INFINITY), expected,
                "later unknown pixels must not erase an already complete physical guard");
        }
    }
}

/// Regression: threshold equal tail cannot close a guard in either physical polarity.
#[test]
fn threshold_equal_tail_cannot_close_a_guard_in_either_physical_polarity() {
    for inverted in [false, true] {
        let mut strip = Strip::new(&[FULL], 0., 3.25, inverted);
        let seed = strip.contact(FULL, 0.);
        let normal = physical_normal(&strip, seed);
        assert_eq!(observed(&strip, seed), Framing::Full);
        let first = (ORIGIN[0] + 17. * strip.pitch).floor() as usize;
        for y in 0..SIZE {
            strip.pixels[y * STRIDE + first..y * STRIDE + SIZE].fill(128);
        }
        assert_eq!(framing_oriented(strip.image(), seed, normal, f64::INFINITY),
            Framing::Unobserved,
            "threshold-equal continuation is not an observed black closing transition");
    }
}

/// Regression: absent or directionally ambiguous local source has no bar normal.
#[test]
fn absent_or_directionally_ambiguous_local_source_has_no_bar_normal() {
    let mut strip = Strip::new(&[FULL], 0., 3.25, false);
    let mut seed = strip.contact(FULL, 0.);
    strip.pixels.fill(128);
    // Non-image padding is deliberately different from every valid pixel.
    for y in 0..SIZE - 1 {
        strip.pixels[y * STRIDE + SIZE..(y + 1) * STRIDE].fill(19);
    }
    for point in [[0.5, 0.5], [SIZE as f64 - 0.5, 0.5],
        [0.5, SIZE as f64 - 0.5], [SIZE as f64 - 0.5, SIZE as f64 - 0.5], ORIGIN] {
        seed.observation.point = point;
        for direction in [[1., 0.], [-1., 0.], [0., 1.], [0., -1.]] {
            seed.observation.direction = direction;
            assert!(source_normal(strip.image(), seed, f64::INFINITY).is_none(),
                "uniform source at {point:?} must not acquire a border/padding direction");
        }
    }

    // A centred physical square has no preferred bar normal. Its symmetric
    // horizontal and vertical edges cannot choose an arbitrary guard proposal.
    strip.pixels.fill(32);
    let centre = [SIZE / 2, SIZE / 2];
    for y in centre[1] - 1..=centre[1] + 1 {
        for x in centre[0] - 1..=centre[0] + 1 {
            strip.pixels[y * STRIDE + x] = 224;
        }
    }
    seed.observation.point = [centre[0] as f64 + 0.5, centre[1] as f64 + 0.5];
    seed.observation.direction = [1., 0.];
    assert!(source_normal(strip.image(), seed, f64::INFINITY).is_none());

    let empty = MatrixImage { pixels: BarryGray::new(&[]), ..strip.image() };
    assert!(source_normal(empty, seed, f64::INFINITY).is_none());
    seed.observation.point = [-20., -20.];
    assert!(source_normal(strip.image(), seed, f64::INFINITY).is_none());

    // A real vertical edge cannot be signed by a perpendicular raw direction.
    let recovered = Strip::new(&[FULL], 0., 3.25, false);
    seed = recovered.contact(FULL, 0.);
    seed.observation.direction = [0., 1.];
    assert!(source_normal(recovered.image(), seed, f64::INFINITY).is_none());
    assert_eq!(observed(&recovered, recovered.contact(FULL, 0.)), Framing::Full);
}

/// Regression: expired or undefined deadlines never become evidence and recovery is clean.
#[test]
fn expired_or_undefined_deadlines_never_become_evidence_and_recovery_is_clean() {
    for (bits, expected) in [(FULL, Framing::Full), (SIDE_0, Framing::Side { index: 0 })] {
        for inverted in [false, true] {
            let strip = Strip::new(&[bits], -0.43, 3.25, inverted);
            let seed = strip.contact(bits, 0.);
            for deadline in [f64::NEG_INFINITY, f64::NAN] {
                assert!(source_normal(strip.image(), seed, deadline).is_none());
                assert_eq!(framing_oriented(strip.image(), seed, strip.normal, deadline),
                    Framing::Unobserved);
            }
            let normal = physical_normal(&strip, seed);
            assert_eq!(framing_oriented(strip.image(), seed, normal, f64::INFINITY), expected);
            for deadline in [f64::NEG_INFINITY, f64::NAN] {
                assert!(source_normal(strip.image(), seed, deadline).is_none());
                assert_eq!(framing_oriented(strip.image(), seed, normal, deadline),
                    Framing::Unobserved, "previous successful evidence cannot bypass expiry");
            }
            assert_eq!(observed(&strip, seed), expected);
        }
    }
}

/// Regression: requested subtype admits only its physical guard and can be reenabled.
#[test]
fn requested_subtype_admits_only_its_physical_guard_and_can_be_reenabled() {
    use crate::{Pdf417Subtype, Pdf417SubtypeSet};
    let pdf = Pdf417SubtypeSet::EMPTY.with(Pdf417Subtype::Standard);
    let micro = Pdf417SubtypeSet::EMPTY.with(Pdf417Subtype::MicroPdf417);
    for (bits, expected, enabled, disabled) in [
        (FULL, Framing::Full, pdf, micro),
        (SIDE_0, Framing::Side { index: 0 }, micro, pdf),
        (SIDE_13, Framing::Side { index: 13 }, micro, pdf),
    ] {
        for angle in [0.43, std::f64::consts::FRAC_PI_2 - 0.43] {
            for inverted in [false, true] {
                let strip = Strip::new(&[bits], angle, 3.25, inverted);
                let seed = strip.contact(bits, 0.);
                let normal = physical_normal(&strip, seed);
                for requested in [enabled, disabled, Pdf417SubtypeSet::EMPTY, enabled] {
                    let mut side_pitch = 0.;
                    let admitted = super::framing_requested(
                        strip.image(), seed, normal, f64::INFINITY, requested, &mut side_pitch,
                    );
                    assert_eq!(
                        admitted,
                        if requested == enabled { expected } else { Framing::Unobserved },
                        "guard={bits}, angle={angle}, inverted={inverted}, requested={requested:?}",
                    );
                    if matches!(admitted, Framing::Side { .. }) {
                        assert!((side_pitch - 3.25).abs() < 0.2, "measured pitch: {side_pitch}");
                    } else {
                        assert_eq!(side_pitch, 0.);
                    }
                }
            }
        }
    }
}
